"""App-level settings (key/value), not part of business JSON backup."""

from __future__ import annotations

import os
from typing import Dict, Optional, Tuple

from db.base import StoreBackend

# Photo-grade vision API settings stored in app_settings.
KEY_API_BASE_URL = "photo_grade.api_base_url"
KEY_API_MODEL = "photo_grade.api_model"
KEY_API_KEY = "photo_grade.api_key"

ENV_API_BASE_URL = "PHOTO_GRADE_API_BASE_URL"
ENV_API_MODEL = "PHOTO_GRADE_API_MODEL"
ENV_API_KEY = "PHOTO_GRADE_API_KEY"


def mask_secret(value: str) -> str:
    """Return a masked display form; empty stays empty."""
    raw = (value or "").strip()
    if not raw:
        return ""
    if len(raw) <= 8:
        return "*" * len(raw)
    return raw[:3] + ("*" * (len(raw) - 7)) + raw[-4:]


def _db_get(backend: StoreBackend, key: str) -> str:
    try:
        val = backend.get_setting(key)
    except Exception:  # noqa: BLE001
        return ""
    return (val or "").strip() if val is not None else ""


def get_photo_grade_config(backend: StoreBackend) -> Dict[str, str]:
    """
    Resolve photo-grade API config.

    Read order per field: database → environment variable → empty.
    """
    base = _db_get(backend, KEY_API_BASE_URL) or (
        os.environ.get(ENV_API_BASE_URL) or ""
    ).strip()
    model = _db_get(backend, KEY_API_MODEL) or (
        os.environ.get(ENV_API_MODEL) or ""
    ).strip()
    api_key = _db_get(backend, KEY_API_KEY) or (
        os.environ.get(ENV_API_KEY) or ""
    ).strip()
    return {
        "api_base_url": base,
        "api_model": model,
        "api_key": api_key,
    }


def photo_grade_config_ready(cfg: Dict[str, str]) -> bool:
    return bool(
        (cfg.get("api_base_url") or "").strip()
        and (cfg.get("api_model") or "").strip()
        and (cfg.get("api_key") or "").strip()
    )


def get_photo_grade_settings_for_form(backend: StoreBackend) -> Dict[str, str]:
    """Values for the admin form (API key masked; has_api_key flag as string)."""
    cfg = get_photo_grade_config(backend)
    # Prefer DB-stored URL/model for form display (env still used at runtime if DB empty).
    db_url = _db_get(backend, KEY_API_BASE_URL)
    db_model = _db_get(backend, KEY_API_MODEL)
    db_key = _db_get(backend, KEY_API_KEY)
    display_url = db_url or cfg.get("api_base_url") or ""
    display_model = db_model or cfg.get("api_model") or ""
    key_source = db_key or cfg.get("api_key") or ""
    return {
        "api_base_url": display_url,
        "api_model": display_model,
        "api_key_masked": mask_secret(key_source),
        "has_api_key": "1" if key_source else "0",
        "from_env_url": "1" if (not db_url and display_url) else "0",
        "from_env_model": "1" if (not db_model and display_model) else "0",
        "from_env_key": "1" if (not db_key and key_source) else "0",
    }


def save_photo_grade_settings(
    backend: StoreBackend,
    api_base_url: str,
    api_model: str,
    api_key: str,
) -> Tuple[bool, str]:
    """
    Persist photo-grade settings.

    Empty ``api_key`` keeps the existing database key unchanged.
    """
    url = (api_base_url or "").strip()
    model = (api_model or "").strip()
    key_in = (api_key or "").strip()

    if not url:
        return False, "请填写 API Base URL"
    if not model:
        return False, "请填写模型名称"

    try:
        backend.set_setting(KEY_API_BASE_URL, url)
        backend.set_setting(KEY_API_MODEL, model)
        if key_in:
            backend.set_setting(KEY_API_KEY, key_in)
        elif not _db_get(backend, KEY_API_KEY):
            # Allow saving URL/model when key only exists via env; do not require DB key.
            pass
        return True, "拍照判卷 API 设置已保存"
    except Exception as exc:  # noqa: BLE001
        return False, "保存失败：{0}".format(exc)


def resolve_chat_completions_url(api_base_url: str) -> str:
    """Normalize base URL to a chat/completions endpoint."""
    base = (api_base_url or "").strip().rstrip("/")
    if not base:
        return ""
    if base.endswith("/chat/completions"):
        return base
    return base + "/chat/completions"
