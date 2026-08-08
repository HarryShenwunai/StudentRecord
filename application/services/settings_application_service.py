"""Application facade for persisted settings commands and queries."""

from __future__ import annotations

from services import settings_service as _legacy

get_photo_grade_config = _legacy.get_photo_grade_config
get_photo_grade_settings_for_form = _legacy.get_photo_grade_settings_for_form
photo_grade_config_ready = _legacy.photo_grade_config_ready


def save_photo_grade_settings(*args, **kwargs):
    return _legacy.save_photo_grade_settings(*args, **kwargs)
