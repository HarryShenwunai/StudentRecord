"""Legacy dict store retained for isolated domain tests.

``DATABASE_URL=memory://`` is wired to ``SqlAlchemyBackend``; this module is
not the production memory backend.
"""

from __future__ import annotations

import copy
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Sequence, Tuple

from db.base import UserRecord
from models import AppData, WrongNotebookEntry
from storage import clean_data
from services import knowledge_point_service


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class MemoryBackend:
    """Thread-unsafe in-process store (sufficient for Flask tests).

    Wrong-notebook rows are held separately from AppData and survive
    ``save_app_data`` (mirrors PostgreSQL isolation from student rebuilds).
    Not suitable for production multi-process workers.
    """

    def __init__(self) -> None:
        self._data = AppData()
        self._users: Dict[str, UserRecord] = {}
        self._by_username: Dict[str, str] = {}
        self._by_email: Dict[str, str] = {}
        self._settings: Dict[str, str] = {}
        self._wrong_notebook: Dict[str, WrongNotebookEntry] = {}
        self._wn_idempotency: Dict[Tuple[str, str], str] = {}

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

    # --- Wrong notebook ---

    MAX_AI_ATTEMPTS = 3
    ACTIVE_AI_STATUSES = frozenset({"waiting_upload", "pending", "processing"})

    def _clone_wn(
        self, entry: WrongNotebookEntry, *, light: bool = False
    ) -> WrongNotebookEntry:
        cloned = copy.deepcopy(entry)
        if light:
            cloned.markdown = ""
            cloned.ai_markdown = ""
        return cloned

    def _touch(self, entry: WrongNotebookEntry) -> None:
        entry.updated_at = _utcnow()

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
    ) -> WrongNotebookEntry:
        key = (created_by, client_request_id)
        existing_id = self._wn_idempotency.get(key)
        if existing_id is not None:
            return self._clone_wn(self._wrong_notebook[existing_id])
        if any(e.object_key == object_key for e in self._wrong_notebook.values()):
            raise ValueError("object_key already exists")
        now = _utcnow()
        entry = WrongNotebookEntry(
            id=entry_id,
            stu_id=stu_id,
            created_by=created_by,
            client_request_id=client_request_id,
            object_key=object_key,
            original_filename=original_filename or "",
            image_mime="image/webp",
            image_bytes=int(image_bytes),
            image_width=int(image_width),
            image_height=int(image_height),
            upload_status="issued",
            ai_status="waiting_upload",
            next_attempt_at=now,
            created_at=now,
            updated_at=now,
        )
        self._wrong_notebook[entry_id] = entry
        self._wn_idempotency[key] = entry_id
        return self._clone_wn(entry)

    def get_wrong_notebook_entry(
        self, entry_id: str
    ) -> Optional[WrongNotebookEntry]:
        entry = self._wrong_notebook.get(entry_id)
        return self._clone_wn(entry) if entry else None

    def list_wrong_notebook_entries(
        self,
        *,
        stu_ids: Optional[Sequence[str]] = None,
        ai_status: Optional[str] = None,
        include_deleted: bool = False,
        limit: int = 20,
        offset: int = 0,
        light: bool = False,
    ) -> List[WrongNotebookEntry]:
        rows = list(self._wrong_notebook.values())
        if not include_deleted:
            rows = [e for e in rows if e.deleted_at is None]
        if stu_ids is not None:
            allowed = set(stu_ids)
            if not allowed:
                return []
            rows = [e for e in rows if e.stu_id in allowed]
        if ai_status:
            rows = [e for e in rows if e.ai_status == ai_status]
        rows.sort(
            key=lambda e: (
                e.created_at or datetime.min.replace(tzinfo=timezone.utc),
                e.id,
            ),
            reverse=True,
        )
        limit = max(1, min(int(limit), 50))
        offset = max(0, int(offset))
        return [
            self._clone_wn(e, light=light) for e in rows[offset : offset + limit]
        ]

    def count_wrong_notebook_entries(
        self,
        *,
        stu_ids: Optional[Sequence[str]] = None,
        ai_status: Optional[str] = None,
        include_deleted: bool = False,
        created_by: Optional[str] = None,
        active_only: bool = False,
    ) -> int:
        rows = list(self._wrong_notebook.values())
        if not include_deleted:
            rows = [e for e in rows if e.deleted_at is None]
        if stu_ids is not None:
            allowed = set(stu_ids)
            if not allowed:
                return 0
            rows = [e for e in rows if e.stu_id in allowed]
        if ai_status:
            rows = [e for e in rows if e.ai_status == ai_status]
        if created_by:
            rows = [e for e in rows if e.created_by == created_by]
        if active_only:
            rows = [e for e in rows if e.ai_status in self.ACTIVE_AI_STATUSES]
        return len(rows)

    def get_wrong_notebook_statuses(
        self, entry_ids: Sequence[str]
    ) -> List[WrongNotebookEntry]:
        out: List[WrongNotebookEntry] = []
        for eid in entry_ids:
            entry = self._wrong_notebook.get(eid)
            if entry is not None:
                out.append(self._clone_wn(entry, light=True))
        return out

    def confirm_wrong_notebook_upload(
        self,
        entry_id: str,
        *,
        success: bool = True,
        object_etag: str = "",
        image_bytes: Optional[int] = None,
    ) -> Optional[WrongNotebookEntry]:
        entry = self._wrong_notebook.get(entry_id)
        if entry is None:
            return None
        # Idempotent: any ready upload (AI may already have progressed).
        if (
            success
            and entry.upload_status == "ready"
            and entry.deleted_at is None
        ):
            return self._clone_wn(entry)
        if success:
            if (
                entry.upload_status != "issued"
                or entry.ai_status != "waiting_upload"
                or entry.deleted_at is not None
                or entry.cleanup_lease_token
            ):
                return None
            entry.upload_status = "ready"
            entry.ai_status = "pending"
            entry.object_etag = object_etag or ""
            if image_bytes is not None:
                entry.image_bytes = int(image_bytes)
            entry.next_attempt_at = _utcnow()
            self._touch(entry)
            return self._clone_wn(entry)
        if entry.deleted_at is not None:
            return self._clone_wn(entry)
        if entry.upload_status not in ("issued", "failed"):
            return None
        entry.upload_status = "failed"
        entry.ai_status = "cancelled"
        entry.ai_generation += 1
        entry.lease_token = ""
        entry.lease_until = None
        entry.deleted_at = _utcnow()
        entry.next_cleanup_at = _utcnow()
        self._touch(entry)
        return self._clone_wn(entry)

    def update_wrong_notebook_markdown(
        self,
        entry_id: str,
        *,
        markdown: str,
        version: int,
    ) -> Optional[WrongNotebookEntry]:
        entry = self._wrong_notebook.get(entry_id)
        if entry is None or entry.deleted_at is not None:
            return None
        if entry.version != version:
            return None
        entry.markdown = markdown
        entry.markdown_source = "user"
        entry.version += 1
        self._touch(entry)
        return self._clone_wn(entry)

    def retry_wrong_notebook_ai(
        self, entry_id: str
    ) -> Optional[WrongNotebookEntry]:
        entry = self._wrong_notebook.get(entry_id)
        if entry is None or entry.deleted_at is not None:
            return None
        if entry.upload_status != "ready" or entry.ai_status not in ("failed", "done"):
            return None
        entry.ai_status = "pending"
        entry.ai_generation += 1
        entry.ai_attempts = 0
        entry.lease_token = ""
        entry.lease_until = None
        entry.ai_error_code = ""
        entry.ai_error_message = ""
        entry.next_attempt_at = _utcnow()
        self._touch(entry)
        return self._clone_wn(entry)

    def apply_wrong_notebook_ai(
        self,
        entry_id: str,
        *,
        version: int,
    ) -> Optional[WrongNotebookEntry]:
        entry = self._wrong_notebook.get(entry_id)
        if entry is None or entry.deleted_at is not None:
            return None
        if entry.version != version or not entry.ai_markdown:
            return None
        entry.markdown = entry.ai_markdown
        entry.markdown_source = "ai"
        entry.version += 1
        self._touch(entry)
        return self._clone_wn(entry)

    def soft_delete_wrong_notebook_entry(
        self, entry_id: str
    ) -> Optional[WrongNotebookEntry]:
        entry = self._wrong_notebook.get(entry_id)
        if entry is None or entry.deleted_at is not None:
            return None
        entry.deleted_at = _utcnow()
        entry.ai_status = "cancelled"
        entry.ai_generation += 1
        entry.lease_token = ""
        entry.lease_until = None
        entry.next_cleanup_at = _utcnow()
        self._touch(entry)
        return self._clone_wn(entry)

    def claim_wrong_notebook_job(
        self, lease_token: str
    ) -> Optional[WrongNotebookEntry]:
        now = _utcnow()
        candidates = [
            e
            for e in self._wrong_notebook.values()
            if e.upload_status == "ready"
            and e.ai_status == "pending"
            and e.deleted_at is None
            and (e.next_attempt_at is None or e.next_attempt_at <= now)
        ]
        candidates.sort(
            key=lambda e: (
                e.next_attempt_at or datetime.min.replace(tzinfo=timezone.utc),
                e.created_at or datetime.min.replace(tzinfo=timezone.utc),
            )
        )
        if not candidates:
            return None
        entry = candidates[0]
        entry.ai_status = "processing"
        entry.ai_attempts += 1
        entry.lease_token = lease_token
        entry.lease_until = now + timedelta(seconds=90)
        entry.ai_started_at = now
        self._touch(entry)
        return self._clone_wn(entry)

    def complete_wrong_notebook_job(
        self,
        entry_id: str,
        *,
        generation: int,
        lease_token: str,
        ai_markdown: str,
        ai_model: str,
        prompt_version: str,
    ) -> Optional[WrongNotebookEntry]:
        entry = self._wrong_notebook.get(entry_id)
        if entry is None or entry.deleted_at is not None:
            return None
        if (
            entry.ai_generation != generation
            or entry.lease_token != lease_token
            or entry.ai_status != "processing"
        ):
            return None
        entry.ai_status = "done"
        entry.ai_markdown = ai_markdown
        if entry.markdown_source in ("none", "ai"):
            entry.markdown = ai_markdown
            entry.markdown_source = "ai"
            entry.version += 1
        entry.ai_model = ai_model
        entry.prompt_version = prompt_version
        entry.ai_error_code = ""
        entry.ai_error_message = ""
        entry.lease_token = ""
        entry.lease_until = None
        entry.ai_completed_at = _utcnow()
        self._touch(entry)
        return self._clone_wn(entry)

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
    ) -> Optional[WrongNotebookEntry]:
        entry = self._wrong_notebook.get(entry_id)
        if entry is None or entry.deleted_at is not None:
            return None
        if (
            entry.ai_generation != generation
            or entry.lease_token != lease_token
            or entry.ai_status != "processing"
        ):
            return None
        msg = (error_message or "")[:500]
        code = (error_code or "")[:100]
        now = _utcnow()
        if retryable and entry.ai_attempts < self.MAX_AI_ATTEMPTS:
            entry.ai_status = "pending"
            entry.next_attempt_at = now + timedelta(
                seconds=max(0, int(retry_delay_seconds))
            )
        else:
            entry.ai_status = "failed"
            entry.ai_completed_at = now
        entry.ai_error_code = code
        entry.ai_error_message = msg
        entry.lease_token = ""
        entry.lease_until = None
        self._touch(entry)
        return self._clone_wn(entry)

    def recover_wrong_notebook_leases(self) -> int:
        now = _utcnow()
        count = 0
        for entry in self._wrong_notebook.values():
            if (
                entry.ai_status == "processing"
                and entry.deleted_at is None
                and entry.lease_until is not None
                and entry.lease_until < now
            ):
                if entry.ai_attempts < self.MAX_AI_ATTEMPTS:
                    entry.ai_status = "pending"
                    entry.next_attempt_at = now
                else:
                    entry.ai_status = "failed"
                    entry.ai_error_code = "worker_lost"
                    entry.ai_error_message = "识别任务租约过期"
                    entry.ai_completed_at = now
                entry.lease_token = ""
                entry.lease_until = None
                self._touch(entry)
                count += 1
            # Recover stuck cleanup leases.
            if (
                entry.cleanup_lease_token
                and entry.cleanup_lease_until is not None
                and entry.cleanup_lease_until < now
            ):
                entry.cleanup_lease_token = ""
                entry.cleanup_lease_until = None
                entry.next_cleanup_at = now
                self._touch(entry)
                count += 1
        return count

    def claim_wrong_notebook_cleanup(
        self,
        lease_token: str,
        *,
        issued_max_age_hours: int = 24,
    ) -> Optional[WrongNotebookEntry]:
        now = _utcnow()
        cutoff = now - timedelta(hours=max(1, int(issued_max_age_hours)))
        candidates: List[WrongNotebookEntry] = []
        for entry in self._wrong_notebook.values():
            if entry.cleanup_lease_token and (
                entry.cleanup_lease_until is None or entry.cleanup_lease_until >= now
            ):
                continue
            if entry.next_cleanup_at is not None and entry.next_cleanup_at > now:
                continue
            if entry.deleted_at is not None:
                candidates.append(entry)
            elif (
                entry.upload_status == "issued"
                and entry.created_at is not None
                and entry.created_at < cutoff
            ):
                candidates.append(entry)
        candidates.sort(
            key=lambda e: (
                e.next_cleanup_at
                or e.deleted_at
                or e.created_at
                or datetime.min.replace(tzinfo=timezone.utc),
                e.created_at or datetime.min.replace(tzinfo=timezone.utc),
            )
        )
        if not candidates:
            return None
        entry = candidates[0]
        # Soft-delete expired issued rows so confirm cannot resurrect them.
        if entry.deleted_at is None and entry.upload_status == "issued":
            entry.deleted_at = now
            entry.upload_status = "failed"
            entry.ai_status = "cancelled"
            entry.ai_generation += 1
            entry.lease_token = ""
            entry.lease_until = None
        entry.cleanup_lease_token = lease_token
        entry.cleanup_lease_until = now + timedelta(seconds=60)
        entry.next_cleanup_at = entry.cleanup_lease_until
        self._touch(entry)
        return self._clone_wn(entry, light=True)

    def finish_wrong_notebook_cleanup(
        self,
        entry_id: str,
        *,
        success: bool,
        lease_token: str = "",
        retry_delay_seconds: int = 60,
    ) -> bool:
        entry = self._wrong_notebook.get(entry_id)
        if entry is None:
            return False
        if lease_token and entry.cleanup_lease_token != lease_token:
            return False
        eligible = entry.deleted_at is not None or entry.upload_status in (
            "issued",
            "failed",
        )
        if not eligible:
            return False
        if success:
            self._wn_idempotency.pop(
                (entry.created_by, entry.client_request_id), None
            )
            del self._wrong_notebook[entry_id]
            return True
        entry.object_delete_attempts += 1
        entry.cleanup_lease_token = ""
        entry.cleanup_lease_until = None
        delay = max(1, int(retry_delay_seconds)) * max(1, entry.object_delete_attempts)
        entry.next_cleanup_at = _utcnow() + timedelta(seconds=min(delay, 3600))
        self._touch(entry)
        return True

    def mark_orphaned_wrong_notebook_entries(
        self, stu_ids: Optional[Sequence[str]] = None
    ) -> int:
        if stu_ids is not None:
            orphan_ids = set(stu_ids)
        else:
            valid = {s.id for s in self._data.students}
            orphan_ids = {
                e.stu_id
                for e in self._wrong_notebook.values()
                if e.deleted_at is None and e.stu_id not in valid
            }
        if not orphan_ids:
            return 0
        count = 0
        now = _utcnow()
        for entry in self._wrong_notebook.values():
            if entry.deleted_at is not None or entry.stu_id not in orphan_ids:
                continue
            entry.deleted_at = now
            entry.ai_status = "cancelled"
            entry.ai_generation += 1
            entry.lease_token = ""
            entry.lease_until = None
            entry.next_cleanup_at = now
            self._touch(entry)
            count += 1
        return count

    def migrate_wrong_notebook_permissions(self) -> int:
        """Grant wrong-notebook perms to existing role accounts (idempotent)."""
        from auth.permissions import sanitize_permissions

        added = 0
        for user in self._users.values():
            before = set(user.permissions)
            desired = list(user.permissions)
            if user.role in ("admin", "teacher", "parent"):
                if "wrong_notebook.read" not in desired:
                    desired.append("wrong_notebook.read")
            if user.role in ("admin", "teacher"):
                if "wrong_notebook.write" not in desired:
                    desired.append("wrong_notebook.write")
            cleaned = sanitize_permissions(user.role, desired)
            if set(cleaned) != before:
                user.permissions = cleaned
                added += len(set(cleaned) - before)
        return added
