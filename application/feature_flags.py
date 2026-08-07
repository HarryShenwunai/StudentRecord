"""Runtime feature flags; functions deliberately re-read the environment."""

import os


def _env_flag(name: str, default: bool = False) -> bool:
    raw = (os.environ.get(name) or "").strip().lower()
    if not raw:
        return default
    return raw in {"1", "true", "yes", "on"}


def assessment_v2_enabled() -> bool:
    return _env_flag("ASSESSMENT_V2_ENABLED")


def mastery_shadow_enabled() -> bool:
    return _env_flag("MASTERY_SHADOW_ENABLED")


def evidence_view_enabled() -> bool:
    return _env_flag("EVIDENCE_VIEW_ENABLED")


# Function aliases preserve concise call sites while remaining monkeypatch-safe.
ASSESSMENT_V2_ENABLED = assessment_v2_enabled
MASTERY_SHADOW_ENABLED = mastery_shadow_enabled
EVIDENCE_VIEW_ENABLED = evidence_view_enabled
