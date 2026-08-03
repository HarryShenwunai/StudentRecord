"""Lightweight frontend i18n (zh / en) — no Babel."""

from __future__ import annotations

from typing import Any, Mapping, Optional

from flask import session

from i18n.messages import MESSAGES

SUPPORTED_LANGS = ("zh", "en")
DEFAULT_LANG = "zh"


def normalize_lang(code: Optional[str]) -> str:
    raw = (code or "").strip().lower()
    if raw.startswith("zh"):
        return "zh"
    if raw.startswith("en"):
        return "en"
    return DEFAULT_LANG


def get_lang() -> str:
    return normalize_lang(session.get("lang"))


def set_lang(code: str) -> str:
    lang = normalize_lang(code)
    session["lang"] = lang
    return lang


def html_lang(lang: Optional[str] = None) -> str:
    code = lang or get_lang()
    return "zh-CN" if code == "zh" else "en"


def translate(key: str, lang: Optional[str] = None, **kwargs: Any) -> str:
    """Look up ``key`` in the active language; fall back to zh, then the key."""
    code = lang or get_lang()
    catalog: Mapping[str, str] = MESSAGES.get(code) or {}
    text = catalog.get(key)
    if text is None:
        text = (MESSAGES.get(DEFAULT_LANG) or {}).get(key)
    if text is None:
        text = key
    if kwargs:
        try:
            return text.format(**kwargs)
        except (KeyError, ValueError):
            return text
    return text


def make_t(lang: Optional[str] = None):
    """Return a template-friendly ``t(key, **kwargs)`` bound to ``lang``."""

    def t(key: str, **kwargs: Any) -> str:
        return translate(key, lang=lang, **kwargs)

    return t
