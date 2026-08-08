"""Configured, bytes-only Vision infrastructure adapter."""

from __future__ import annotations

import base64
from typing import Any

from application.errors import ValidationError
from services import settings_service

MAX_VISION_BYTES = 50 * 1024 * 1024


class ConfiguredVisionBytesAdapter:
    """Call the configured Vision endpoint with server-side image bytes."""

    def __init__(self, backend: Any, *, client: Any | None = None, timeout: float = 60.0) -> None:
        self.backend = backend
        self.client = client
        self.timeout = float(timeout)

    @property
    def configured(self) -> bool:
        return settings_service.photo_grade_config_ready(self._config())

    def check_connectivity(self) -> dict[str, bool]:
        """Perform a bounded health probe without sending an image or secret."""
        cfg = self._config()
        if not settings_service.photo_grade_config_ready(cfg):
            return {"ok": False}
        try:
            import httpx
            endpoint = settings_service.resolve_chat_completions_url(cfg["api_base_url"])
            if endpoint.endswith("/chat/completions"):
                endpoint = endpoint[: -len("/chat/completions")] + "/models"
            owns_client = self.client is None
            client = self.client or httpx.Client(timeout=min(self.timeout, 5.0))
            try:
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

    def _config(self) -> dict[str, str]:
        return settings_service.get_photo_grade_config(self.backend)

    def transcribe_from_image_bytes(self, data: bytes, *, mime_type: str = "image/png") -> str:
        if not data or len(data) > MAX_VISION_BYTES:
            raise ValidationError("图片超过 Vision 处理大小限制")
        cfg = self._config()
        if not settings_service.photo_grade_config_ready(cfg):
            raise ValidationError("Vision 尚未配置，请联系管理员完成 API 设置")
        endpoint = settings_service.resolve_chat_completions_url(cfg["api_base_url"])
        mime = (mime_type or "image/png").split(";", 1)[0].strip().lower()
        if not mime.startswith("image/"):
            raise ValidationError("Vision 仅支持图片 MIME 类型")
        encoded = base64.b64encode(data).decode("ascii")
        payload = {
            "model": cfg["api_model"],
            "temperature": 0,
            "messages": [{
                "role": "user",
                "content": [
                    {"type": "text", "text": "请识别图片中的数学错题，输出简洁 Markdown；不要臆测。"},
                    {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{encoded}"}},
                ],
            }],
        }
        headers = {"Authorization": f"Bearer {cfg['api_key']}", "Content-Type": "application/json"}
        try:
            import httpx
        except ImportError as exc:  # pragma: no cover
            raise ValidationError("Vision 依赖未安装，请联系管理员") from exc
        owns_client = self.client is None
        client = self.client or httpx.Client(timeout=self.timeout)
        try:
            response = client.post(endpoint, headers=headers, json=payload)
            if getattr(response, "status_code", 500) >= 400:
                raise ValidationError("Vision 服务暂时不可用，请稍后重试")
            try:
                body = response.json()
            except Exception:
                body = {}
            text = ""
            choices = body.get("choices") if isinstance(body, dict) else None
            if choices:
                message = (choices[0] or {}).get("message", {})
                content = message.get("content", "") if isinstance(message, dict) else ""
                if isinstance(content, list):
                    text = "\n".join(str(item.get("text", "")) for item in content if isinstance(item, dict))
                else:
                    text = str(content or "")
            text = text.strip()
            if not text:
                raise ValidationError("Vision 未返回可复核建议")
            return text[:100_000]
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


def build_vision_port(backend: Any) -> ConfiguredVisionBytesAdapter:
    return ConfiguredVisionBytesAdapter(backend)
