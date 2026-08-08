"""Application-facing Vision port and isolated compatibility adapter.

The production composition root injects ``infrastructure.vision_adapter``.
This module intentionally contains no infrastructure imports; the small
adapter below exists for older callers/tests that imported this path directly.
It sends bounded image bytes only and keeps all secrets server-side.
"""

from __future__ import annotations

import base64
import os
from typing import Any, Protocol

from application.errors import ValidationError


MAX_VISION_BYTES = 50 * 1024 * 1024


class VisionBytesPort(Protocol):
    configured: bool

    def transcribe_from_image_bytes(self, data: bytes, *, mime_type: str = "image/png") -> str: ...


def _setting(backend: Any, key: str, env: str) -> str:
    try:
        value = backend.get_setting(key)
    except Exception:
        value = None
    return str(value or os.environ.get(env) or "").strip()


class ConfiguredVisionBytesAdapter:
    """Compatibility adapter used only when a caller has no composition root."""

    def __init__(self, backend: Any, *, client: Any | None = None, timeout: float = 60.0) -> None:
        self.backend = backend
        self.client = client
        self.timeout = float(timeout)

    def _config(self) -> dict[str, str]:
        return {
            "api_base_url": _setting(self.backend, "photo_grade.api_base_url", "PHOTO_GRADE_API_BASE_URL"),
            "api_model": _setting(self.backend, "photo_grade.api_model", "PHOTO_GRADE_API_MODEL"),
            "api_key": _setting(self.backend, "photo_grade.api_key", "PHOTO_GRADE_API_KEY"),
        }

    @property
    def configured(self) -> bool:
        cfg = self._config()
        return bool(cfg["api_base_url"] and cfg["api_model"] and cfg["api_key"])

    @staticmethod
    def _endpoint(base: str) -> str:
        value = (base or "").rstrip("/")
        return value if value.endswith("/chat/completions") else value + "/chat/completions"

    def check_connectivity(self) -> dict[str, bool]:
        if not self.configured:
            return {"ok": False}
        try:
            import httpx
            owns_client = self.client is None
            client = self.client or httpx.Client(timeout=min(self.timeout, 5.0))
            try:
                cfg = self._config()
                endpoint = self._endpoint(cfg["api_base_url"])
                if endpoint.endswith("/chat/completions"):
                    endpoint = endpoint[: -len("/chat/completions")] + "/models"
                response = client.get(
                    endpoint,
                    headers={"Authorization": f"Bearer {cfg['api_key']}"},
                )
                return {"ok": 200 <= int(getattr(response, "status_code", 500)) < 300}
            finally:
                if owns_client:
                    client.close()
        except Exception:
            return {"ok": False}

    def transcribe_from_image_bytes(self, data: bytes, *, mime_type: str = "image/png") -> str:
        if not data or len(data) > MAX_VISION_BYTES:
            raise ValidationError("图片超过 Vision 处理大小限制")
        cfg = self._config()
        if not (cfg["api_base_url"] and cfg["api_model"] and cfg["api_key"]):
            raise ValidationError("Vision 尚未配置，请联系管理员完成 API 设置")
        mime = (mime_type or "image/png").split(";", 1)[0].strip().lower()
        if not mime.startswith("image/"):
            raise ValidationError("Vision 仅支持图片 MIME 类型")
        payload = {
            "model": cfg["api_model"],
            "temperature": 0,
            "messages": [{"role": "user", "content": [
                {"type": "text", "text": "请识别图片中的数学错题，输出简洁 Markdown；不要臆测。"},
                {"type": "image_url", "image_url": {
                    "url": f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}"
                }},
            ]}],
        }
        try:
            import httpx
        except ImportError as exc:  # pragma: no cover
            raise ValidationError("Vision 依赖未安装，请联系管理员") from exc
        owns_client = self.client is None
        client = self.client or httpx.Client(timeout=self.timeout)
        try:
            response = client.post(
                self._endpoint(cfg["api_base_url"]),
                headers={"Authorization": f"Bearer {cfg['api_key']}", "Content-Type": "application/json"},
                json=payload,
            )
            if getattr(response, "status_code", 500) >= 400:
                raise ValidationError("Vision 服务暂时不可用，请稍后重试")
            try:
                body = response.json()
            except Exception:
                body = {}
            choices = body.get("choices") if isinstance(body, dict) else None
            content = ((choices[0] or {}).get("message", {}) if choices else {}).get("content", "")
            if isinstance(content, list):
                text = "\n".join(str(item.get("text", "")) for item in content if isinstance(item, dict))
            else:
                text = str(content or "")
            if not text.strip():
                raise ValidationError("Vision 未返回可复核建议")
            return text.strip()[:100_000]
        except ValidationError:
            raise
        except Exception as exc:
            raise ValidationError("Vision 服务暂时不可用，请稍后重试") from exc
        finally:
            if owns_client:
                try:
                    client.close()
                except Exception:
                    pass


def build_vision_port(backend: Any, *, adapter: VisionBytesPort | None = None) -> VisionBytesPort:
    return adapter or ConfiguredVisionBytesAdapter(backend)


__all__ = ["VisionBytesPort", "ConfiguredVisionBytesAdapter", "build_vision_port"]
