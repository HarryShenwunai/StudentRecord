"""Photo grading: count red-pen ticks/crosses via a vision chat API."""

from __future__ import annotations

import base64
import json
import re
from dataclasses import asdict, dataclass
from typing import Any, Dict, Optional, Tuple

from db.base import StoreBackend
from services import settings_service

ALLOWED_MIME = {
    "image/jpeg": "jpeg",
    "image/jpg": "jpeg",
    "image/png": "png",
    "image/webp": "webp",
    "image/gif": "gif",
}

# Extension fallback when content-type is missing/generic.
EXT_MIME = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".gif": "image/gif",
}

MAX_IMAGE_BYTES = 5 * 1024 * 1024
MAX_IMAGES = 10

GRADE_PROMPT = (
    "你是阅卷助手。图片是教师已用红笔批改的试卷。"
    "请数出红笔勾（对）与叉（错）的数量。"
    "只输出一个 JSON 对象，不要 Markdown，字段如下：\n"
    '{"correct": <对题数整数>, "wrong": <错题数整数>, '
    '"total": <总数整数>, "accuracy": <0到1的小数>, '
    '"notes": "<简短中文说明>"}\n'
    "要求：total = correct + wrong；"
    "若 total>0 则 accuracy = correct/total（保留最多4位小数）；"
    "若看不清红笔标记，仍尽量估计并在 notes 说明。"
)


@dataclass
class PhotoGradeResult:
    correct: int
    wrong: int
    total: int
    accuracy: float
    notes: str

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    def summary_line(self) -> str:
        base = "拍照判卷：对 {0} / 错 {1} / 共 {2}".format(
            self.correct, self.wrong, self.total
        )
        notes = (self.notes or "").strip()
        if notes:
            return "{0}。{1}".format(base, notes)
        return base

    def accuracy_str(self) -> str:
        """Compact accuracy string for form prefill."""
        if self.total > 0:
            return "{0}/{1}".format(self.correct, self.total)
        acc = float(self.accuracy)
        if abs(acc - round(acc, 2)) < 1e-9:
            return "{0:g}".format(round(acc, 2))
        return "{0:.4f}".format(acc).rstrip("0").rstrip(".")


def validate_image(
    raw: bytes,
    content_type: str = "",
    filename: str = "",
) -> Tuple[bool, str, str]:
    """
    Validate upload bytes.

    Returns (ok, error_or_empty, mime_type).
    """
    if not raw:
        return False, "请上传试卷图片", ""
    if len(raw) > MAX_IMAGE_BYTES:
        return (
            False,
            "图片过大（上限 {0} MB）".format(MAX_IMAGE_BYTES // (1024 * 1024)),
            "",
        )

    mime = (content_type or "").split(";")[0].strip().lower()
    if mime in ("", "application/octet-stream"):
        name = (filename or "").lower()
        for ext, mapped in EXT_MIME.items():
            if name.endswith(ext):
                mime = mapped
                break
    if mime == "image/jpg":
        mime = "image/jpeg"
    if mime not in ALLOWED_MIME:
        return False, "仅支持 JPEG / PNG / WebP / GIF 图片", ""
    return True, "", mime


def _extract_json_object(text: str) -> Optional[Dict[str, Any]]:
    raw = (text or "").strip()
    if not raw:
        return None
    # Strip common markdown fences.
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", raw, re.IGNORECASE)
    if fence:
        raw = fence.group(1).strip()
    try:
        data = json.loads(raw)
        if isinstance(data, dict):
            return data
    except json.JSONDecodeError:
        pass
    start = raw.find("{")
    end = raw.rfind("}")
    if start >= 0 and end > start:
        try:
            data = json.loads(raw[start : end + 1])
            if isinstance(data, dict):
                return data
        except json.JSONDecodeError:
            return None
    return None


def parse_grade_payload(payload: Dict[str, Any]) -> Tuple[bool, str, Optional[PhotoGradeResult]]:
    """Normalize model JSON into PhotoGradeResult."""
    try:
        correct = int(payload.get("correct", 0))
        wrong = int(payload.get("wrong", 0))
    except (TypeError, ValueError):
        return False, "识别结果缺少有效的对/错数量", None

    if correct < 0 or wrong < 0:
        return False, "对/错数量不能为负数", None

    total_raw = payload.get("total")
    if total_raw is None or total_raw == "":
        total = correct + wrong
    else:
        try:
            total = int(total_raw)
        except (TypeError, ValueError):
            return False, "识别结果的总数无效", None
        if total < 0:
            return False, "总数不能为负数", None
        if total != correct + wrong:
            # Prefer explicit marks; reconcile total to sum of marks.
            total = correct + wrong

    acc_raw = payload.get("accuracy")
    if total == 0:
        accuracy = 0.0
    elif acc_raw is None or acc_raw == "":
        accuracy = correct / total
    else:
        try:
            accuracy = float(acc_raw)
        except (TypeError, ValueError):
            accuracy = correct / total
        if accuracy < 0 or accuracy > 1:
            accuracy = correct / total

    notes = str(payload.get("notes") or "").strip()
    return True, "ok", PhotoGradeResult(
        correct=correct,
        wrong=wrong,
        total=total,
        accuracy=round(accuracy, 4),
        notes=notes,
    )


def _assistant_text_from_response(body: Dict[str, Any]) -> str:
    choices = body.get("choices") or []
    if not choices:
        return ""
    message = choices[0].get("message") or {}
    content = message.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, dict) and block.get("type") == "text":
                parts.append(str(block.get("text") or ""))
            elif isinstance(block, str):
                parts.append(block)
        return "\n".join(parts)
    return str(content or "")


def grade_image(
    backend: StoreBackend,
    raw: bytes,
    content_type: str = "",
    filename: str = "",
    *,
    client: Any = None,
    timeout: float = 60.0,
) -> Tuple[bool, str, Optional[PhotoGradeResult]]:
    """
    Validate image, call configured vision API, parse red-pen counts.

    ``client`` may be an httpx.Client (for tests); otherwise a one-shot client is used.
    """
    ok, err, mime = validate_image(raw, content_type=content_type, filename=filename)
    if not ok:
        return False, err, None

    cfg = settings_service.get_photo_grade_config(backend)
    if not settings_service.photo_grade_config_ready(cfg):
        return (
            False,
            "尚未配置视觉 API（管理员可在「拍照判卷设置」中填写，"
            "或设置环境变量 PHOTO_GRADE_API_BASE_URL / "
            "PHOTO_GRADE_API_MODEL / PHOTO_GRADE_API_KEY）",
            None,
        )

    endpoint = settings_service.resolve_chat_completions_url(cfg["api_base_url"])
    b64 = base64.b64encode(raw).decode("ascii")
    data_url = "data:{0};base64,{1}".format(mime, b64)
    payload = {
        "model": cfg["api_model"],
        "temperature": 0,
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": GRADE_PROMPT},
                    {
                        "type": "image_url",
                        "image_url": {"url": data_url},
                    },
                ],
            }
        ],
    }
    headers = {
        "Authorization": "Bearer {0}".format(cfg["api_key"]),
        "Content-Type": "application/json",
    }

    try:
        import httpx
    except ImportError:  # pragma: no cover
        return False, "未安装 httpx，请执行：pip install httpx", None

    owns_client = client is None
    http = client if client is not None else httpx.Client(timeout=timeout)
    try:
        resp = http.post(endpoint, headers=headers, json=payload)
    except Exception as exc:  # noqa: BLE001
        return False, "调用视觉 API 失败：{0}".format(exc), None
    finally:
        if owns_client:
            try:
                http.close()
            except Exception:  # noqa: BLE001
                pass

    if resp.status_code >= 400:
        detail = (resp.text or "")[:300]
        return (
            False,
            "视觉 API 返回错误 {0}：{1}".format(resp.status_code, detail or "无详情"),
            None,
        )

    try:
        body = resp.json()
    except Exception:  # noqa: BLE001
        return False, "视觉 API 响应不是有效 JSON", None

    if not isinstance(body, dict):
        return False, "视觉 API 响应格式无效", None

    text = _assistant_text_from_response(body)
    parsed = _extract_json_object(text)
    if parsed is None:
        return False, "未能从模型回复中解析 JSON 计数结果", None
    return parse_grade_payload(parsed)


def draft_from_result(result: PhotoGradeResult) -> Dict[str, str]:
    """Build session draft for homework form prefill (no stu_id / module_name)."""
    return {
        "accuracy": result.accuracy_str(),
        "content": "",
        "performance": result.summary_line(),
    }
