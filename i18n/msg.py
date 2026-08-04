"""Structured service messages (i18n keys + params).

``str(msg)`` / ``"…" in msg`` render Chinese so CLI and existing unit tests keep working.
Web views should flash via ``msg.text()`` (active session language) or ``flash_msg``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Mapping, Optional, Union

from i18n import translate

MsgLike = Union["Msg", str]


@dataclass(frozen=True)
class Msg:
    key: str
    params: Mapping[str, Any] = field(default_factory=dict)

    def text(self, lang: Optional[str] = None) -> str:
        resolved: Dict[str, Any] = {}
        for name, value in dict(self.params).items():
            if isinstance(value, Msg):
                resolved[name] = value.text(lang)
            else:
                resolved[name] = value
        return translate(self.key, lang=lang, **resolved)

    def __str__(self) -> str:
        return self.text("zh")

    def __contains__(self, item: object) -> bool:
        if not isinstance(item, str):
            return False
        return item in self.text("zh")


def as_text(message: MsgLike, lang: Optional[str] = None) -> str:
    if isinstance(message, Msg):
        return message.text(lang)
    return str(message)
