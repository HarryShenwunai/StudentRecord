"""Input format validation for auth-related fields."""

from __future__ import annotations

import re
from typing import List, Optional, Sequence, Tuple

from auth.permissions import ALL_PERMISSIONS, VALID_ROLES

_USERNAME_RE = re.compile(r"^[A-Za-z0-9_]{3,32}$")
_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")
_MIN_PASSWORD_LEN = 8
_MAX_EMAIL_LEN = 254
_MAX_DISPLAY_NAME_LEN = 32


def validate_username(username: str) -> Tuple[bool, str]:
    text = (username or "").strip()
    if not text:
        return False, "用户名不能为空"
    if not _USERNAME_RE.match(text):
        return False, "用户名须为 3~32 位字母、数字或下划线"
    return True, text


def validate_email(email: str) -> Tuple[bool, str]:
    text = (email or "").strip()
    if not text:
        return False, "邮箱不能为空"
    if len(text) > _MAX_EMAIL_LEN:
        return False, "邮箱过长"
    if not _EMAIL_RE.match(text):
        return False, "邮箱格式不正确"
    return True, text.lower()


def validate_display_name(name: str) -> Tuple[bool, str]:
    text = (name or "").strip()
    if not text:
        return False, "称呼不能为空"
    if len(text) > _MAX_DISPLAY_NAME_LEN:
        return False, "称呼过长（最多 {0} 字）".format(_MAX_DISPLAY_NAME_LEN)
    return True, text


def validate_password(password: str, *, confirm: Optional[str] = None) -> Tuple[bool, str]:
    if password is None:
        return False, "密码不能为空"
    if len(password) < _MIN_PASSWORD_LEN:
        return False, "密码至少 {0} 位".format(_MIN_PASSWORD_LEN)
    if len(password) > 128:
        return False, "密码过长"
    has_letter = any(c.isalpha() for c in password)
    has_digit = any(c.isdigit() for c in password)
    if not (has_letter and has_digit):
        return False, "密码须同时包含字母和数字"
    if confirm is not None and password != confirm:
        return False, "两次输入的密码不一致"
    return True, password


def validate_role(role: str) -> Tuple[bool, str]:
    text = (role or "").strip().lower()
    if text not in VALID_ROLES:
        return False, "角色无效，可选：admin / teacher / parent"
    return True, text


def validate_permission_codes(codes: Sequence[str]) -> Tuple[bool, str, List[str]]:
    cleaned: List[str] = []
    seen = set()
    for raw in codes:
        code = (raw or "").strip()
        if not code:
            continue
        if code not in ALL_PERMISSIONS:
            return False, "未知权限码：{0}".format(code), []
        if code not in seen:
            seen.add(code)
            cleaned.append(code)
    return True, "", cleaned


def validate_student_ids(ids: Sequence[str]) -> Tuple[bool, str, List[str]]:
    cleaned: List[str] = []
    seen = set()
    for raw in ids:
        sid = (raw or "").strip()
        if not sid:
            continue
        if len(sid) > 64:
            return False, "学号过长：{0}".format(sid), []
        if sid not in seen:
            seen.add(sid)
            cleaned.append(sid)
    return True, "", cleaned
