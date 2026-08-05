"""Backend protocol shared by PostgreSQL and in-memory stores."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Protocol, Sequence

from models import AppData, WrongNotebookEntry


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
    """Persistence for AppData + auth tables + wrong-notebook rows."""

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

    # --- Wrong notebook (row-level; not part of AppData) ---

    def create_wrong_notebook_upload(
        self,
        *,
        entry_id: str,
        stu_id: str,
        created_by: str,
        client_request_id: str,
        object_key: str,
        original_filename: str,
        image_bytes: int,
        image_width: int = 0,
        image_height: int = 0,
    ) -> WrongNotebookEntry: ...

    def get_wrong_notebook_entry(
        self, entry_id: str
    ) -> Optional[WrongNotebookEntry]: ...

    def list_wrong_notebook_entries(
        self,
        *,
        stu_ids: Optional[Sequence[str]] = None,
        ai_status: Optional[str] = None,
        include_deleted: bool = False,
        limit: int = 20,
        offset: int = 0,
        light: bool = False,
    ) -> List[WrongNotebookEntry]: ...

    def count_wrong_notebook_entries(
        self,
        *,
        stu_ids: Optional[Sequence[str]] = None,
        ai_status: Optional[str] = None,
        include_deleted: bool = False,
        created_by: Optional[str] = None,
        active_only: bool = False,
    ) -> int: ...

    def get_wrong_notebook_statuses(
        self, entry_ids: Sequence[str]
    ) -> List[WrongNotebookEntry]: ...

    def confirm_wrong_notebook_upload(
        self,
        entry_id: str,
        *,
        success: bool = True,
        object_etag: str = "",
        image_bytes: Optional[int] = None,
    ) -> Optional[WrongNotebookEntry]: ...

    def update_wrong_notebook_markdown(
        self,
        entry_id: str,
        *,
        markdown: str,
        version: int,
    ) -> Optional[WrongNotebookEntry]: ...

    def retry_wrong_notebook_ai(
        self, entry_id: str
    ) -> Optional[WrongNotebookEntry]: ...

    def apply_wrong_notebook_ai(
        self,
        entry_id: str,
        *,
        version: int,
    ) -> Optional[WrongNotebookEntry]: ...

    def soft_delete_wrong_notebook_entry(
        self, entry_id: str
    ) -> Optional[WrongNotebookEntry]: ...

    def claim_wrong_notebook_job(
        self, lease_token: str
    ) -> Optional[WrongNotebookEntry]: ...

    def complete_wrong_notebook_job(
        self,
        entry_id: str,
        *,
        generation: int,
        lease_token: str,
        ai_markdown: str,
        ai_model: str,
        prompt_version: str,
    ) -> Optional[WrongNotebookEntry]: ...

    def fail_wrong_notebook_job(
        self,
        entry_id: str,
        *,
        generation: int,
        lease_token: str,
        error_code: str,
        error_message: str,
        retryable: bool = False,
        retry_delay_seconds: int = 10,
    ) -> Optional[WrongNotebookEntry]: ...

    def recover_wrong_notebook_leases(self) -> int: ...

    def claim_wrong_notebook_cleanup(
        self,
        lease_token: str,
        *,
        issued_max_age_hours: int = 24,
    ) -> Optional[WrongNotebookEntry]: ...

    def finish_wrong_notebook_cleanup(
        self,
        entry_id: str,
        *,
        success: bool,
        lease_token: str = "",
        retry_delay_seconds: int = 60,
    ) -> bool: ...

    def mark_orphaned_wrong_notebook_entries(
        self, stu_ids: Optional[Sequence[str]] = None
    ) -> int: ...

    def migrate_wrong_notebook_permissions(self) -> int: ...
