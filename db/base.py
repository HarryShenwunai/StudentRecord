"""Backend protocol shared by PostgreSQL and in-memory stores."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Protocol, Sequence

from models import AppData


@dataclass
class UserRecord:
    id: str
    username: str
    password_hash: str
    role: str
    is_active: bool
    created_at: str
    email: Optional[str] = None
    display_name: str = ""
    permissions: List[str] = field(default_factory=list)
    linked_student_ids: List[str] = field(default_factory=list)

    def to_public_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "username": self.username,
            "role": self.role,
            "is_active": self.is_active,
            "created_at": self.created_at,
            "email": self.email,
            "display_name": self.display_name,
            "permissions": list(self.permissions),
            "linked_student_ids": list(self.linked_student_ids),
        }


class StoreBackend(Protocol):
    """Persistence for AppData + auth tables."""

    def ensure_schema(self) -> None: ...

    def load_app_data(self) -> AppData: ...

    def save_app_data(self, data: AppData) -> None: ...

    def business_row_count(self) -> int: ...

    def count_users(self) -> int: ...

    def get_user_by_id(self, user_id: str) -> Optional[UserRecord]: ...

    def get_user_by_username(self, username: str) -> Optional[UserRecord]: ...

    def get_user_by_email(self, email: str) -> Optional[UserRecord]: ...

    def list_users(self) -> List[UserRecord]: ...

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
    ) -> UserRecord: ...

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
    ) -> Optional[UserRecord]: ...

    def delete_user(self, user_id: str) -> bool: ...

    def get_setting(self, key: str) -> Optional[str]: ...

    def set_setting(self, key: str, value: str) -> None: ...

    def close(self) -> None: ...
