"""Shared time-based teacher access key (60s TOTP-style)."""

from __future__ import annotations

import hashlib
import hmac
import os
import struct
import time
from typing import Optional, Tuple

STEP_SECONDS = 60
CODE_DIGITS = 6


def _secret_bytes() -> bytes:
    raw = (os.environ.get("TEACHER_ACCESS_SECRET") or "").strip()
    if not raw:
        raw = (os.environ.get("FLASK_SECRET_KEY") or "student-homework-local-dev").strip()
    return hashlib.sha256(raw.encode("utf-8")).digest()


def _hotp(secret: bytes, counter: int) -> str:
    msg = struct.pack(">Q", counter)
    digest = hmac.new(secret, msg, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code_int = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(code_int % (10**CODE_DIGITS)).zfill(CODE_DIGITS)


def time_counter(now: Optional[float] = None) -> int:
    ts = int(now if now is not None else time.time())
    return ts // STEP_SECONDS


def seconds_remaining(now: Optional[float] = None) -> int:
    ts = int(now if now is not None else time.time())
    return STEP_SECONDS - (ts % STEP_SECONDS)


def current_code(now: Optional[float] = None) -> str:
    """Return the 6-digit code for the current 60s window."""
    return _hotp(_secret_bytes(), time_counter(now))


def verify_code(raw: Optional[str], now: Optional[float] = None) -> Tuple[bool, str]:
    """
    Verify a teacher access key.

    Accepts current window and ±1 adjacent windows for clock skew.
    """
    text = (raw or "").strip().replace(" ", "")
    if not text:
        return False, "通行 Key 无效或已过期"
    if not text.isdigit() or len(text) != CODE_DIGITS:
        return False, "通行 Key 无效或已过期"
    secret = _secret_bytes()
    counter = time_counter(now)
    for delta in (0, -1, 1):
        if hmac.compare_digest(text, _hotp(secret, counter + delta)):
            return True, ""
    return False, "通行 Key 无效或已过期"
