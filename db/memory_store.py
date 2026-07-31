"""In-memory store for tests and DATABASE_URL=memory://."""

from __future__ import annotations

import copy
from typing import Dict, List, Optional, Sequence

from db.base import UserRecord
from models import AppData
from storage import clean_data
from services import knowledge_point_service


class MemoryBackend:
    """Thread-unsafe in-process store (sufficient for Flask tests)."""

    def __init__(self) -> None:
        self._data = AppData()
        self._users: Dict[str, UserRecord] = {}
        self._by_username: Dict[str, str] = {}
        self._by_email: Dict[str, str] = {}
        self._settings: Dict[str, str] = {}

    def ensure_schema(self) -> None:
        return None

    def load_app_data(self) -> AppData:
        return copy.deepcopy(self._data)

    def save_app_data(self, data: AppData) -> None:
        knowledge_point_service.sync_catalog_from_defects(data)
        self._data = copy.deepcopy(clean_data(data))

    def business_row_count(self) -> int:
        d = self._data
        return (
            len(d.students)
            + len(d.homeworks)
            + len(d.defects)
            + len(d.knowledge_points)
        )

    def count_users(self) -> int:
        return len(self._users)

    def _hydrate(self, user: UserRecord) -> UserRecord:
        return UserRecord(
            id=user.id,
            username=user.username,
            password_hash=user.password_hash,
            role=user.role,
            is_active=user.is_active,
            created_at=user.created_at,
            email=user.email,
            display_name=user.display_name or "",
            permissions=list(user.permissions),
            linked_student_ids=list(user.linked_student_ids),
        )

    def get_user_by_id(self, user_id: str) -> Optional[UserRecord]:
        user = self._users.get(user_id)
        return self._hydrate(user) if user else None

    def get_user_by_username(self, username: str) -> Optional[UserRecord]:
        uid = self._by_username.get(username.lower())
        if not uid:
            return None
        return self.get_user_by_id(uid)

    def get_user_by_email(self, email: str) -> Optional[UserRecord]:
        uid = self._by_email.get(email.lower())
        if not uid:
            return None
        return self.get_user_by_id(uid)

    def list_users(self) -> List[UserRecord]:
        users = [self._hydrate(u) for u in self._users.values()]
        users.sort(key=lambda u: u.username.lower())
        return users

    def create_user(
        self,
        user_id: str,
        username: str,
        password_hash: str,
        role: str,
        created_at: str,
        permissions: Sequence[str],
        linked_student_ids: Sequence[str],
        is_active: bool = True,
        email: Optional[str] = None,
        display_name: str = "",
    ) -> UserRecord:
        if username.lower() in self._by_username:
            raise ValueError("用户名已存在")
        email_clean = (email or "").strip() or None
        if email_clean and email_clean.lower() in self._by_email:
            raise ValueError("邮箱已被注册")
        record = UserRecord(
            id=user_id,
            username=username,
            password_hash=password_hash,
            role=role,
            is_active=is_active,
            created_at=created_at,
            email=email_clean,
            display_name=display_name or "",
            permissions=list(permissions),
            linked_student_ids=list(linked_student_ids),
        )
        self._users[user_id] = record
        self._by_username[username.lower()] = user_id
        if email_clean:
            self._by_email[email_clean.lower()] = user_id
        return self._hydrate(record)

    def update_user(
        self,
        user_id: str,
        *,
        password_hash: Optional[str] = None,
        role: Optional[str] = None,
        is_active: Optional[bool] = None,
        permissions: Optional[Sequence[str]] = None,
        linked_student_ids: Optional[Sequence[str]] = None,
        email: Optional[str] = None,
        display_name: Optional[str] = None,
    ) -> Optional[UserRecord]:
        user = self._users.get(user_id)
        if user is None:
            return None
        if password_hash is not None:
            user.password_hash = password_hash
        if role is not None:
            user.role = role
        if is_active is not None:
            user.is_active = is_active
        if permissions is not None:
            user.permissions = list(permissions)
        if linked_student_ids is not None:
            user.linked_student_ids = list(linked_student_ids)
        if display_name is not None:
            user.display_name = display_name
        if email is not None:
            new_email = email.strip() or None
            if new_email:
                existing = self._by_email.get(new_email.lower())
                if existing and existing != user_id:
                    raise ValueError("邮箱已被注册")
            if user.email:
                self._by_email.pop(user.email.lower(), None)
            user.email = new_email
            if new_email:
                self._by_email[new_email.lower()] = user_id
        return self._hydrate(user)

    def delete_user(self, user_id: str) -> bool:
        user = self._users.pop(user_id, None)
        if user is None:
            return False
        self._by_username.pop(user.username.lower(), None)
        if user.email:
            self._by_email.pop(user.email.lower(), None)
        return True

    def get_setting(self, key: str) -> Optional[str]:
        if key not in self._settings:
            return None
        return self._settings[key]

    def set_setting(self, key: str, value: str) -> None:
        self._settings[key] = value

    def close(self) -> None:
        return None
