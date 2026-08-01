"""Auth service: login, users, permissions, parent links."""

from __future__ import annotations

import logging
import os
import re
import uuid
from typing import List, Optional, Sequence, Tuple

from auth.passwords import hash_password, verify_password
from auth.permissions import (
    PARENT_FORBIDDEN,
    sanitize_permissions,
    defaults_for_role,
)
from auth.teacher_key import verify_code as verify_teacher_access_key
from auth.validation import (
    validate_display_name,
    validate_email,
    validate_password,
    validate_permission_codes,
    validate_role,
    validate_student_ids,
    validate_username,
)
from db.base import StoreBackend, UserRecord
from utils import now_str

DEFAULT_ADMIN_USERNAME = "admin"
DEFAULT_ADMIN_PASSWORD = "Admin123!"
# Env var that overrides the built-in seed-admin password on first boot.
SEED_ADMIN_PASSWORD_ENV = "SEED_ADMIN_PASSWORD"

_logger = logging.getLogger(__name__)

_LOCAL_PART_RE = re.compile(r"[^A-Za-z0-9_]+")


def greeting_name(user: Optional[UserRecord]) -> str:
    """Prefer display_name, then email local-part, then username."""
    if user is None:
        return ""
    name = (user.display_name or "").strip()
    if name:
        return name
    email = (user.email or "").strip()
    if email and "@" in email:
        return email.split("@", 1)[0]
    return user.username


def _username_base_from_email(email: str) -> str:
    local = email.split("@", 1)[0]
    cleaned = _LOCAL_PART_RE.sub("_", local).strip("_")
    if not cleaned:
        cleaned = "user"
    if cleaned[0].isdigit():
        cleaned = "u_" + cleaned
    if len(cleaned) < 3:
        cleaned = (cleaned + "xxx")[:3]
    if len(cleaned) > 32:
        cleaned = cleaned[:32]
    return cleaned


class AuthService:
    """High-level auth operations over a StoreBackend."""

    def __init__(self, backend: StoreBackend) -> None:
        self.backend = backend

    def ensure_seed_admin(self) -> Optional[UserRecord]:
        """Create default admin if no users exist.

        Initial password comes from ``SEED_ADMIN_PASSWORD`` when set;
        otherwise the built-in default is used and a warning is logged
        urging an immediate password change.
        """
        if self.backend.count_users() > 0:
            return None
        password = (os.environ.get(SEED_ADMIN_PASSWORD_ENV) or "").strip()
        using_default = not password
        if using_default:
            password = DEFAULT_ADMIN_PASSWORD
        ok, user, err = self.create_user(
            DEFAULT_ADMIN_USERNAME,
            password,
            "admin",
            permissions=defaults_for_role("admin"),
            linked_student_ids=[],
        )
        if not ok or user is None:
            raise RuntimeError(err or "无法创建默认管理员")
        if using_default:
            _logger.warning(
                "已用内置默认密码创建种子管理员 %s；请立即登录修改密码，"
                "或在首次启动前通过 %s 环境变量指定初始密码。",
                DEFAULT_ADMIN_USERNAME,
                SEED_ADMIN_PASSWORD_ENV,
            )
        return user

    def _unique_username_from_email(self, email: str) -> str:
        base = _username_base_from_email(email)
        candidate = base
        n = 0
        while self.backend.get_user_by_username(candidate) is not None:
            n += 1
            suffix = str(n)
            truncated = base[: max(1, 32 - len(suffix))]
            candidate = truncated + suffix
        return candidate

    def authenticate(
        self,
        login: str,
        password: str,
    ) -> Tuple[bool, str, Optional[UserRecord]]:
        ident = (login or "").strip()
        if not ident or not password:
            return False, "账号或密码错误", None

        user: Optional[UserRecord] = None
        if "@" in ident:
            ok_e, email_or_err = validate_email(ident)
            if not ok_e:
                return False, "账号或密码错误", None
            user = self.backend.get_user_by_email(email_or_err)
        if user is None:
            ok_u, username_or_err = validate_username(ident)
            if ok_u:
                user = self.backend.get_user_by_username(username_or_err)
            elif "@" not in ident:
                return False, "账号或密码错误", None

        if user is None or not user.is_active:
            return False, "账号或密码错误", None
        if not verify_password(password, user.password_hash):
            return False, "账号或密码错误", None
        return True, "登录成功", user

    def register_with_email(
        self,
        email: str,
        password: str,
        display_name: str,
        confirm_password: Optional[str] = None,
        access_key: Optional[str] = None,
    ) -> Tuple[bool, Optional[UserRecord], str]:
        """Public self-registration: teacher role only; requires dynamic access key."""
        ok_k, err_k = verify_teacher_access_key(access_key)
        if not ok_k:
            return False, None, err_k or "通行 Key 无效或已过期"
        ok_e, email_clean = validate_email(email)
        if not ok_e:
            return False, None, email_clean
        ok_n, name_clean = validate_display_name(display_name)
        if not ok_n:
            return False, None, name_clean
        ok_p, password_clean = validate_password(password, confirm=confirm_password)
        if not ok_p:
            return False, None, password_clean

        if self.backend.get_user_by_email(email_clean) is not None:
            return False, None, "该邮箱已被注册"

        username = self._unique_username_from_email(email_clean)
        role = "teacher"
        perms = defaults_for_role(role)
        user_id = "U" + uuid.uuid4().hex[:12]
        try:
            user = self.backend.create_user(
                user_id=user_id,
                username=username,
                password_hash=hash_password(password_clean),
                role=role,
                created_at=now_str(),
                permissions=perms,
                linked_student_ids=[],
                is_active=True,
                email=email_clean,
                display_name=name_clean,
            )
        except ValueError as exc:
            return False, None, str(exc)
        return True, user, "注册成功"

    def create_user(
        self,
        username: str,
        password: str,
        role: str,
        permissions: Optional[Sequence[str]] = None,
        linked_student_ids: Optional[Sequence[str]] = None,
        confirm_password: Optional[str] = None,
        email: Optional[str] = None,
        display_name: str = "",
    ) -> Tuple[bool, Optional[UserRecord], str]:
        ok_u, username_clean = validate_username(username)
        if not ok_u:
            return False, None, username_clean
        ok_p, password_clean = validate_password(password, confirm=confirm_password)
        if not ok_p:
            return False, None, password_clean
        ok_r, role_clean = validate_role(role)
        if not ok_r:
            return False, None, role_clean

        email_clean: Optional[str] = None
        if email is not None and str(email).strip():
            ok_e, email_clean = validate_email(str(email))
            if not ok_e:
                return False, None, email_clean
            if self.backend.get_user_by_email(email_clean) is not None:
                return False, None, "该邮箱已被注册"

        name_clean = (display_name or "").strip()
        if name_clean:
            ok_n, name_clean = validate_display_name(name_clean)
            if not ok_n:
                return False, None, name_clean

        if permissions is None:
            perms = defaults_for_role(role_clean)
        else:
            ok_codes, err, cleaned = validate_permission_codes(permissions)
            if not ok_codes:
                return False, None, err
            perms = sanitize_permissions(role_clean, cleaned)

        links: List[str] = []
        if linked_student_ids is not None:
            ok_ids, err, links = validate_student_ids(linked_student_ids)
            if not ok_ids:
                return False, None, err
        if role_clean != "parent":
            links = []

        if self.backend.get_user_by_username(username_clean) is not None:
            return False, None, "用户名已存在"

        user_id = "U" + uuid.uuid4().hex[:12]
        try:
            user = self.backend.create_user(
                user_id=user_id,
                username=username_clean,
                password_hash=hash_password(password_clean),
                role=role_clean,
                created_at=now_str(),
                permissions=perms,
                linked_student_ids=links,
                is_active=True,
                email=email_clean,
                display_name=name_clean,
            )
        except ValueError as exc:
            return False, None, str(exc)
        return True, user, "已创建用户 {0}".format(username_clean)

    def update_user_permissions(
        self,
        actor: UserRecord,
        target_id: str,
        permissions: Sequence[str],
        role: Optional[str] = None,
        linked_student_ids: Optional[Sequence[str]] = None,
        is_active: Optional[bool] = None,
        new_password: Optional[str] = None,
        confirm_password: Optional[str] = None,
    ) -> Tuple[bool, str, Optional[UserRecord]]:
        if "users.manage" not in actor.permissions:
            return False, "无用户管理权限", None
        target = self.backend.get_user_by_id(target_id)
        if target is None:
            return False, "用户不存在", None

        new_role = target.role
        if role is not None:
            ok_r, role_clean = validate_role(role)
            if not ok_r:
                return False, role_clean, None
            new_role = role_clean

        ok_codes, err, cleaned = validate_permission_codes(permissions)
        if not ok_codes:
            return False, err, None
        perms = sanitize_permissions(new_role, cleaned)

        # Prevent removing last admin manage capability / locking self out.
        if target.id == actor.id and "users.manage" not in perms:
            return False, "不能移除自己的用户管理权限", None
        if target.role == "admin" and "users.manage" not in perms:
            admins = [
                u
                for u in self.backend.list_users()
                if u.role == "admin" and u.is_active and "users.manage" in u.permissions
            ]
            if len(admins) <= 1:
                return False, "不能移除最后一位管理员的用户管理权限", None

        if is_active is False and target.id == actor.id:
            return False, "不能停用当前登录账号", None
        if is_active is False and target.role == "admin":
            active_admins = [
                u
                for u in self.backend.list_users()
                if u.role == "admin" and u.is_active and u.id != target.id
            ]
            if not active_admins:
                return False, "不能停用最后一位管理员", None

        links = None
        if linked_student_ids is not None:
            ok_ids, err, links = validate_student_ids(linked_student_ids)
            if not ok_ids:
                return False, err, None
            if new_role != "parent":
                links = []

        password_hash = None
        if new_password:
            ok_p, pwd = validate_password(new_password, confirm=confirm_password)
            if not ok_p:
                return False, pwd, None
            password_hash = hash_password(pwd)

        updated = self.backend.update_user(
            target_id,
            password_hash=password_hash,
            role=new_role,
            is_active=is_active,
            permissions=perms,
            linked_student_ids=links,
        )
        return True, "用户已更新", updated

    def change_own_password(
        self,
        user: UserRecord,
        current_password: str,
        new_password: str,
        confirm_password: Optional[str] = None,
    ) -> Tuple[bool, str]:
        """Let a logged-in user change their own password (verify current first)."""
        if user is None or not user.is_active:
            return False, "未登录或账号已停用"
        if not current_password:
            return False, "请输入当前密码"
        if not verify_password(current_password, user.password_hash):
            return False, "当前密码不正确"
        ok_p, pwd = validate_password(new_password, confirm=confirm_password)
        if not ok_p:
            return False, pwd
        if verify_password(pwd, user.password_hash):
            return False, "新密码不能与当前密码相同"
        updated = self.backend.update_user(user.id, password_hash=hash_password(pwd))
        if updated is None:
            return False, "用户不存在"
        return True, "密码已修改"

    def delete_user_account(
        self,
        actor: UserRecord,
        target_id: str,
    ) -> Tuple[bool, str]:
        """
        Delete a user account. Requires ``users.manage``.

        Cannot delete self or the last active admin with manage permission.
        """
        if "users.manage" not in actor.permissions:
            return False, "无用户管理权限"
        target = self.backend.get_user_by_id(target_id)
        if target is None:
            return False, "用户不存在"
        if target.id == actor.id:
            return False, "不能删除当前登录账号"
        if target.role == "admin" and "users.manage" in target.permissions and target.is_active:
            other_admins = [
                u
                for u in self.backend.list_users()
                if u.id != target.id
                and u.role == "admin"
                and u.is_active
                and "users.manage" in u.permissions
            ]
            if not other_admins:
                return False, "不能删除最后一位有效管理员"
        if not self.backend.delete_user(target_id):
            return False, "删除失败"
        return True, "已删除用户 {0}".format(target.username)

    def unlink_student(self, student_id: str) -> int:
        """Remove ``student_id`` from all parent link lists. Returns unlink count."""
        sid = (student_id or "").strip()
        if not sid:
            return 0
        count = 0
        for user in self.backend.list_users():
            if sid not in user.linked_student_ids:
                continue
            new_links = [x for x in user.linked_student_ids if x != sid]
            self.backend.update_user(user.id, linked_student_ids=new_links)
            count += 1
        return count

    def user_has_perm(self, user: Optional[UserRecord], code: str) -> bool:
        if user is None or not user.is_active:
            return False
        if user.role == "parent" and code in PARENT_FORBIDDEN:
            return False
        if code in user.permissions:
            return True
        # Unsanitized legacy rows: trend.read still grants summary.read.
        if code == "summary.read" and "trend.read" in user.permissions:
            return True
        return False

    def parent_allowed_student_ids(self, user: Optional[UserRecord]) -> Optional[List[str]]:
        """Return linked student ids for parents; None means no scope limit."""
        if user is None:
            return None
        if user.role != "parent":
            return None
        return list(user.linked_student_ids)
