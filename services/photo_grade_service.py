"""Photo grading: count red-pen ticks/crosses via a vision chat API."""

from __future__ import annotations

import base64
import json
import re
from dataclasses import asdict, dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple

from db.base import StoreBackend
from services import settings_service
from utils import accuracy_from_counts, format_accuracy_pct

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
ANALYSIS_MAX_CHARS = 800
# Wall-clock budget for one /photo-grade request (leave headroom for Gunicorn).
PHOTO_GRADE_WALL_SECONDS = 90.0
# Per-image HTTP timeout; keep below wall and worker timeout.
PHOTO_GRADE_HTTP_TIMEOUT = 45.0
PHOTO_GRADE_TIMEOUT_MSG = "处理超时，请减少张数或稍后重试"

VALID_MODES = ("accuracy", "wrong_analysis", "wrong_hints")

MODE_LABELS = {
    "accuracy": "统计正确率",
    "wrong_analysis": "分析错题",
    "wrong_hints": "错题思路提示",
}

_COUNT_JSON = (
    '{"correct": <对题数整数>, "wrong": <错题数整数>, '
    '"total": <总数整数>, "accuracy": <0到1的小数>, '
    '"notes": "<简短中文说明>"'
)

_COUNT_RULES = (
    "要求：total = correct + wrong；"
    "若 total>0 则 accuracy = correct/total（保留最多4位小数）；"
    "若看不清红笔标记，仍尽量估计并在 notes 说明。"
)


def _prompt_accuracy(school_grade: str = "") -> str:
    grade_line = _grade_line(school_grade)
    return (
        "你是阅卷助手。图片是教师已用红笔批改的试卷。"
        "请数出红笔勾（对）与叉（错）的数量。"
        "{0}"
        "只输出一个 JSON 对象，不要 Markdown，字段如下：\n"
        "{1}}}\n"
        "{2}"
    ).format(grade_line, _COUNT_JSON, _COUNT_RULES)


def _prompt_wrong_analysis(school_grade: str = "") -> str:
    grade_line = _grade_line(school_grade)
    return (
        "你是阅卷助手。图片是教师已用红笔批改的试卷。"
        "请数出红笔勾（对）与叉（错）的数量，并简要分析错题（红叉）可能的错因与涉及知识点。"
        "{0}"
        "只输出一个 JSON 对象，不要 Markdown，字段如下：\n"
        '{1}, "analysis": "<错题分析，中文，简洁>"}}\n'
        "{2}"
        "analysis 针对错题；若无明显错题可写「未见明显错题」。"
    ).format(grade_line, _COUNT_JSON, _COUNT_RULES)


def _prompt_wrong_hints(school_grade: str = "") -> str:
    grade_line = _grade_line(school_grade)
    return (
        "你是阅卷助手。图片是教师已用红笔批改的试卷。"
        "请数出红笔勾（对）与叉（错）的数量，并为错题（红叉）给出简短解题思路提示（勿直接完整写答案）。"
        "{0}"
        "只输出一个 JSON 对象，不要 Markdown，字段如下：\n"
        '{1}, "analysis": "<错题思路提示，中文，简洁>"}}\n'
        "{2}"
        "analysis 给出思路提示；若无明显错题可写「未见明显错题」。"
    ).format(grade_line, _COUNT_JSON, _COUNT_RULES)


PROMPTS = {
    "accuracy": _prompt_accuracy,
    "wrong_analysis": _prompt_wrong_analysis,
    "wrong_hints": _prompt_wrong_hints,
}


def _grade_line(school_grade: str) -> str:
    text = (school_grade or "").strip()
    if not text:
        return ""
    return "学生年级：{0}。请按该年级常见题型与表述难度来说明。".format(text)


def normalize_mode(raw: Optional[str]) -> Tuple[bool, str, str]:
    """
    Normalize mode to whitelist value.

    Returns (ok, mode, error_message).
    Empty → accuracy. Invalid → fallback accuracy with ok=False.
    """
    text = (raw or "").strip()
    if not text:
        return True, "accuracy", ""
    if text in VALID_MODES:
        return True, text, ""
    return False, "accuracy", "功能模式无效，已回退为统计正确率"


def truncate_analysis(text: str, limit: int = ANALYSIS_MAX_CHARS) -> str:
    """Hard-truncate analysis / performance text for session and forms."""
    raw = (text or "").strip()
    if len(raw) <= limit:
        return raw
    if limit <= 1:
        return "…"
    return raw[: limit - 1] + "…"


def format_vision_api_error(status_code: int, body: str) -> str:
    """Map common vision API HTTP errors to teacher-readable Chinese."""
    detail = (body or "").strip()
    lowered = detail.lower()
    if "image_url" in lowered or "expected text" in lowered:
        return "当前模型或接口不支持图片，请在设置中改用视觉模型"
    clipped = detail[:300] if detail else "无详情"
    return "视觉 API 返回错误 {0}：{1}".format(status_code, clipped)


def build_prompt(mode: str, school_grade: str = "") -> str:
    """Return the vision prompt for a normalized mode."""
    _, mode_n, _ = normalize_mode(mode)
    builder = PROMPTS.get(mode_n, _prompt_accuracy)
    return builder(school_grade or "")


@dataclass
class PhotoGradeResult:
    correct: int
    wrong: int
    total: int
    accuracy: float
    notes: str
    analysis: str = ""
    mode: str = "accuracy"

    def __post_init__(self) -> None:
        # Normalize once so page display and homework submit share the same text.
        self.notes = truncate_analysis(str(self.notes or ""))
        self.analysis = truncate_analysis(str(self.analysis or ""))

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
        """Compact accuracy string for form prefill (parseable by ``parse_accuracy``)."""
        if self.total > 0:
            return "{0}/{1}".format(self.correct, self.total)
        acc = float(self.accuracy)
        if abs(acc - round(acc, 2)) < 1e-9:
            return "{0:g}".format(round(acc, 2))
        return "{0:.4f}".format(acc).rstrip("0").rstrip(".")

    def accuracy_display(self) -> str:
        """Teacher-facing accuracy, e.g. ``3/4（75%）``."""
        pct = format_accuracy_pct(self.accuracy)
        if self.total > 0:
            return "{0}/{1}（{2}）".format(self.correct, self.total, pct)
        return pct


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


def parse_grade_payload(
    payload: Dict[str, Any],
    *,
    mode: str = "accuracy",
) -> Tuple[bool, str, Optional[PhotoGradeResult]]:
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
        accuracy = accuracy_from_counts(correct, wrong)
    else:
        try:
            accuracy = float(acc_raw)
        except (TypeError, ValueError):
            accuracy = accuracy_from_counts(correct, wrong)
        if accuracy < 0 or accuracy > 1:
            accuracy = accuracy_from_counts(correct, wrong)

    notes = str(payload.get("notes") or "").strip()
    analysis = str(payload.get("analysis") or "").strip()
    _, mode_n, _ = normalize_mode(mode)
    return True, "ok", PhotoGradeResult(
        correct=correct,
        wrong=wrong,
        total=total,
        accuracy=round(accuracy, 4),
        notes=notes,
        analysis=analysis,
        mode=mode_n,
    )


def aggregate_results(
    ok_results: Sequence[PhotoGradeResult],
) -> Optional[PhotoGradeResult]:
    """
    Sum counts from successful results only (server-side).

    Returns None when there are no successful items.
    """
    items = [r for r in ok_results if r is not None]
    if not items:
        return None

    correct = sum(int(r.correct) for r in items)
    wrong = sum(int(r.wrong) for r in items)
    total = correct + wrong
    accuracy = accuracy_from_counts(correct, wrong)

    note_bits: List[str] = []
    for r in items:
        bit = (r.notes or "").strip()
        if bit:
            note_bits.append(bit)
    notes = "共 {0} 张成功".format(len(items))
    if note_bits:
        joined = "；".join(note_bits)
        if len(joined) > 200:
            joined = joined[:199] + "…"
        notes = "{0}。{1}".format(notes, joined)

    analysis_bits: List[str] = []
    for idx, r in enumerate(items, start=1):
        bit = (r.analysis or "").strip()
        if bit:
            analysis_bits.append("【第{0}张】{1}".format(idx, bit))
    analysis = "\n".join(analysis_bits)

    mode = items[0].mode if items else "accuracy"
    _, mode_n, _ = normalize_mode(mode)
    # PhotoGradeResult.__post_init__ truncates notes/analysis once for display==submit.
    return PhotoGradeResult(
        correct=correct,
        wrong=wrong,
        total=total,
        accuracy=accuracy,
        notes=notes,
        analysis=analysis,
        mode=mode_n,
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
    mode: str = "accuracy",
    school_grade: str = "",
    client: Any = None,
    timeout: float = PHOTO_GRADE_HTTP_TIMEOUT,
) -> Tuple[bool, str, Optional[PhotoGradeResult]]:
    """
    Validate image, call configured vision API, parse red-pen counts.

    ``client`` may be an httpx.Client (for tests); otherwise a one-shot client is used.
    ``mode`` / ``school_grade`` should already be normalized by the caller when possible.
    """
    ok, err, mime = validate_image(raw, content_type=content_type, filename=filename)
    if not ok:
        return False, err, None

    _, mode_n, _ = normalize_mode(mode)
    grade_text = (school_grade or "").strip()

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
    prompt = build_prompt(mode_n, grade_text)
    payload = {
        "model": cfg["api_model"],
        "temperature": 0,
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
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
        return False, format_vision_api_error(resp.status_code, resp.text or ""), None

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
    return parse_grade_payload(parsed, mode=mode_n)


def draft_from_result(result: PhotoGradeResult) -> Dict[str, str]:
    """Build session draft for homework form prefill (no stu_id / module_name)."""
    performance = result.summary_line()
    analysis = truncate_analysis(result.analysis or "")
    if analysis:
        performance = "{0}\n{1}".format(performance, analysis)
    # Keep session payload bounded even if notes were long.
    performance = truncate_analysis(performance, ANALYSIS_MAX_CHARS)
    return {
        "accuracy": result.accuracy_str(),
        "content": "",
        "performance": performance,
    }
