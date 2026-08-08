"""SQLAlchemy compatibility backend for ``DATABASE_URL=memory://``.

Classic service APIs remain source-compatible with ``MemoryBackend`` while
their state is loaded and committed through the shared UoW/repository bundle.
The inherited dicts are a deliberately narrow compatibility cache for legacy
tests and callers; they are not the persistence authority.
"""

from __future__ import annotations

import copy
from typing import Optional, Sequence

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from application.unit_of_work import SqlAlchemyUnitOfWork
from db.base import UserRecord
from db.memory_store import MemoryBackend, _utcnow
from infrastructure.persistence.orm_models import Base
from infrastructure.persistence.session import create_engine_from_url, get_session_factory
from infrastructure.persistence.schema_readiness import check_schema_readiness, missing_columns, missing_tables
from infrastructure.persistence.errors import SchemaNotReadyError
from models import AppData, WrongNotebookEntry


class SqlAlchemyBackend(MemoryBackend):
    """SQLAlchemy backend used for SQLite tests and migrated PostgreSQL."""

    # Commands using this backend must validate all cross-table references;
    # isolated assessment-store fakes opt into an explicit compatibility mode.
    def __init__(self, database_url: str = "memory://", *, create_schema: bool | None = None) -> None:
        super().__init__()
        self.database_url = database_url
        self._engine = create_engine_from_url(database_url)
        self._session_factory = get_session_factory(self._engine)
        if create_schema is None:
            create_schema = database_url in ("memory://", "mem://") or database_url.startswith("sqlite")
        if create_schema:
            Base.metadata.create_all(self._engine)
        else:
            absent = tuple(missing_tables(self._engine)) + tuple(missing_columns(self._engine))
            if absent:
                self._engine.dispose()
                raise SchemaNotReadyError(absent, database_url)
        self._load_orm_state()

    def ensure_schema(self) -> None:
        """Create schema only for SQLite; PostgreSQL is migration-owned."""
        if self.database_url in ("memory://", "mem://") or self.database_url.startswith("sqlite"):
            Base.metadata.create_all(self._engine)

    def schema_ready(self) -> bool:
        """Return whether all unified metadata tables are available."""
        try:
            with self._uow() as uow:
                assert uow.repositories is not None
                uow.session.execute(text("SELECT 1"))
                ready = check_schema_readiness(self._engine)
                uow.rollback()
            return ready
        except SQLAlchemyError:
            return False

    def load_app_data(self) -> AppData:
        with self._uow() as uow:
            assert uow.repositories is not None
            value = uow.repositories.classic.load_app_data()
            uow.rollback()
        # Compatibility cache is updated only from this fresh read.
        super().save_app_data(value)
        return value

    def _fresh_user_record(self, uow, row) -> UserRecord | None:
        if row is None:
            return None
        repos = uow.repositories
        assert repos is not None
        return UserRecord(
            id=row.id, username=row.username, password_hash=row.password_hash,
            role=row.role, is_active=row.is_active, created_at=row.created_at,
            email=row.email, display_name=row.display_name or "",
            permissions=repos.auth.permissions(row.id),
            linked_student_ids=repos.auth.linked_students(row.id),
        )

    def get_user_by_id(self, user_id: str) -> UserRecord | None:
        with self._uow() as uow:
            assert uow.repositories is not None
            record = self._fresh_user_record(uow, uow.repositories.auth.get_by_id(user_id))
            uow.rollback()
            return record

    def get_user_by_username(self, username: str) -> UserRecord | None:
        with self._uow() as uow:
            assert uow.repositories is not None
            record = self._fresh_user_record(uow, uow.repositories.auth.get_by_username(username))
            uow.rollback()
            return record

    def get_user_by_email(self, email: str) -> UserRecord | None:
        with self._uow() as uow:
            assert uow.repositories is not None
            record = self._fresh_user_record(uow, uow.repositories.auth.get_by_email(email))
            uow.rollback()
            return record

    def list_users(self):
        with self._uow() as uow:
            assert uow.repositories is not None
            records = [self._fresh_user_record(uow, row) for row in uow.repositories.auth.list_users()]
            uow.rollback()
            return [record for record in records if record is not None]

    def get_setting(self, key: str) -> str | None:
        with self._uow() as uow:
            assert uow.repositories is not None
            value = uow.repositories.settings.get(key)
            uow.rollback()
            return value

    def save_app_data(self, data: AppData) -> None:
        super().save_app_data(data)
        with self._uow() as uow:
            assert uow.repositories is not None
            uow.repositories.classic.replace_app_data(self._data)
            uow.commit()

    def persist_app_data(self, data: AppData) -> None:
        """Row-level mutation path used by Web/CLI application services."""
        with self._uow() as uow:
            assert uow.repositories is not None
            uow.repositories.classic.sync_app_data(data)
            uow.commit()
        # This compatibility method is retained for explicit import callers;
        # ordinary commands use ``persist_app_changes`` below.  Keep the cache
        # update after a successful commit so rollback cannot leak state.
        super().save_app_data(data)

    def persist_app_changes(self, before: AppData, after: AppData) -> None:
        """Apply only rows changed by one classic command in one UoW.

        ``AppData`` remains a compatibility DTO at the edge.  We diff it
        against the command's snapshot and issue aggregate-level upserts and
        deletes, so a stale process cannot overwrite rows changed by another
        process.  JSON import/restore is the only caller allowed to replace a
        complete projection.
        """
        with self._uow() as uow:
            assert uow.repositories is not None
            repo = uow.repositories.classic
            for attr, upsert_name, delete_name in (
                ("students", "upsert_student", "delete_student"),
                ("homeworks", "upsert_homework", "delete_homework"),
                ("defects", "upsert_defect", "delete_defect"),
                ("knowledge_points", "upsert_knowledge_point", "delete_knowledge_point"),
            ):
                old_rows = {str(row.id): row for row in getattr(before, attr)}
                new_rows = {str(row.id): row for row in getattr(after, attr)}
                for row_id in old_rows.keys() - new_rows.keys():
                    getattr(repo, delete_name)(row_id)
                upsert = getattr(repo, upsert_name)
                for row_id, row in new_rows.items():
                    if row_id not in old_rows or row != old_rows[row_id]:
                        upsert(row)
            uow.commit()
        # Update this process's compatibility projection only after commit.
        super().save_app_data(after)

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
        record = super().create_user(
            user_id, username, password_hash, role, created_at,
            permissions, linked_student_ids, is_active, email, display_name,
        )
        self._persist_user(record)
        return record

    def update_user(self, user_id: str, *, password_hash: Optional[str] = None, role: Optional[str] = None,
                    is_active: Optional[bool] = None, permissions: Optional[Sequence[str]] = None,
                    linked_student_ids: Optional[Sequence[str]] = None, email: Optional[str] = None,
                    display_name: Optional[str] = None) -> Optional[UserRecord]:
        record = super().update_user(
            user_id, password_hash=password_hash, role=role, is_active=is_active,
            permissions=permissions, linked_student_ids=linked_student_ids,
            email=email, display_name=display_name,
        )
        if record is not None:
            self._persist_user(record)
        return record

    def delete_user(self, user_id: str) -> bool:
        deleted = super().delete_user(user_id)
        if deleted:
            with self._uow() as uow:
                assert uow.repositories is not None
                uow.repositories.auth.delete_user(user_id)
                uow.commit()
        return deleted

    def set_setting(self, key: str, value: str) -> None:
        super().set_setting(key, value)
        with self._uow() as uow:
            assert uow.repositories is not None
            uow.repositories.settings.set(key, value)
            uow.commit()

    # Wrong-notebook mutations keep the tested state machine but persist each
    # resulting row through its ORM repository.
    @property
    def _repository_state_machine(self) -> bool:
        return not (self.database_url in ("memory://", "mem://") or self.database_url.startswith("sqlite"))

    def get_wrong_notebook_entry(self, entry_id: str):
        # Reads always come from the shared SQLAlchemy authority.  The
        # inherited dict remains a compatibility cache for legacy mutation
        # tests, but worker/application-service commits must be visible to
        # callers immediately on both SQLite and PostgreSQL.
        with self._uow() as uow:
            assert uow.repositories is not None
            value = uow.repositories.wrong_notebook.get(entry_id)
            uow.rollback()
            return value

    def list_wrong_notebook_entries(self, **kwargs):
        if self._repository_state_machine:
            with self._uow() as uow:
                assert uow.repositories is not None
                value = uow.repositories.wrong_notebook.list(
                    stu_ids=kwargs.get("stu_ids"), ai_status=kwargs.get("ai_status"),
                    include_deleted=kwargs.get("include_deleted", False),
                    limit=kwargs.get("limit", 20), offset=kwargs.get("offset", 0),
                )
                uow.rollback()
                if kwargs.get("light"):
                    for entry in value:
                        entry.markdown = ""
                        entry.ai_markdown = ""
                return value
        return super().list_wrong_notebook_entries(**kwargs)

    def count_wrong_notebook_entries(self, **kwargs):
        if self._repository_state_machine:
            with self._uow() as uow:
                assert uow.repositories is not None
                value = uow.repositories.wrong_notebook.count(
                    stu_ids=kwargs.get("stu_ids"), ai_status=kwargs.get("ai_status"),
                    include_deleted=kwargs.get("include_deleted", False),
                    created_by=kwargs.get("created_by"), active_only=kwargs.get("active_only", False),
                )
                uow.rollback()
                return value
        return super().count_wrong_notebook_entries(**kwargs)

    def get_wrong_notebook_statuses(self, entry_ids):
        if self._repository_state_machine:
            return [entry for entry in (self.get_wrong_notebook_entry(eid) for eid in entry_ids) if entry is not None]
        return super().get_wrong_notebook_statuses(entry_ids)

    def create_wrong_notebook_upload(self, **kwargs):
        if self._repository_state_machine:
            with self._uow() as uow:
                assert uow.repositories is not None
                entry = uow.repositories.wrong_notebook.create_upload(**kwargs)
                uow.commit()
                return entry
        entry = super().create_wrong_notebook_upload(**kwargs)
        self._persist_wrong(entry)
        return entry

    def confirm_wrong_notebook_upload(self, entry_id: str, **kwargs):
        if self._repository_state_machine:
            with self._uow() as uow:
                assert uow.repositories is not None
                entry = uow.repositories.wrong_notebook.confirm_upload(entry_id, **kwargs)
                uow.commit()
                return entry
        entry = super().confirm_wrong_notebook_upload(entry_id, **kwargs)
        if entry is not None:
            self._persist_wrong(entry)
        return entry

    def update_wrong_notebook_markdown(self, entry_id: str, **kwargs):
        if self._repository_state_machine:
            with self._uow() as uow:
                assert uow.repositories is not None
                entry = uow.repositories.wrong_notebook.update_markdown(entry_id, **kwargs)
                uow.commit()
                return entry
        entry = super().update_wrong_notebook_markdown(entry_id, **kwargs)
        if entry is not None:
            self._persist_wrong(entry)
        return entry

    def retry_wrong_notebook_ai(self, entry_id: str):
        if self._repository_state_machine:
            with self._uow() as uow:
                assert uow.repositories is not None
                entry = uow.repositories.wrong_notebook.retry_ai(entry_id)
                uow.commit()
                return entry
        entry = super().retry_wrong_notebook_ai(entry_id)
        if entry is not None:
            self._persist_wrong(entry)
        return entry

    def apply_wrong_notebook_ai(self, entry_id: str, **kwargs):
        if self._repository_state_machine:
            with self._uow() as uow:
                assert uow.repositories is not None
                entry = uow.repositories.wrong_notebook.apply_ai(entry_id, **kwargs)
                uow.commit()
                return entry
        entry = super().apply_wrong_notebook_ai(entry_id, **kwargs)
        if entry is not None:
            self._persist_wrong(entry)
        return entry

    def soft_delete_wrong_notebook_entry(self, entry_id: str):
        if self._repository_state_machine:
            with self._uow() as uow:
                assert uow.repositories is not None
                entry = uow.repositories.wrong_notebook.soft_delete(entry_id)
                uow.commit()
                return entry
        entry = super().soft_delete_wrong_notebook_entry(entry_id)
        if entry is not None:
            self._persist_wrong(entry)
        return entry

    def claim_wrong_notebook_job(self, lease_token: str):
        if self._repository_state_machine:
            with self._uow() as uow:
                assert uow.repositories is not None
                entry = uow.repositories.wrong_notebook.claim_job(lease_token)
                uow.commit()
                return entry
        entry = super().claim_wrong_notebook_job(lease_token)
        if entry is not None:
            self._persist_wrong(entry)
        return entry

    def complete_wrong_notebook_job(self, entry_id: str, **kwargs):
        if self._repository_state_machine:
            with self._uow() as uow:
                assert uow.repositories is not None
                entry = uow.repositories.wrong_notebook.complete_job(entry_id, **kwargs)
                uow.commit()
                return entry
        entry = super().complete_wrong_notebook_job(entry_id, **kwargs)
        if entry is not None:
            self._persist_wrong(entry)
        return entry

    def fail_wrong_notebook_job(self, entry_id: str, **kwargs):
        if self._repository_state_machine:
            with self._uow() as uow:
                assert uow.repositories is not None
                entry = uow.repositories.wrong_notebook.fail_job(entry_id, **kwargs)
                uow.commit()
                return entry
        entry = super().fail_wrong_notebook_job(entry_id, **kwargs)
        if entry is not None:
            self._persist_wrong(entry)
        return entry

    def recover_wrong_notebook_leases(self) -> int:
        if self._repository_state_machine:
            with self._uow() as uow:
                assert uow.repositories is not None
                value = uow.repositories.wrong_notebook.recover_leases()
                uow.commit()
                return value
        changed = super().recover_wrong_notebook_leases()
        if changed:
            self._persist_all_wrong()
        return changed

    def claim_wrong_notebook_cleanup(self, lease_token: str, **kwargs):
        if self._repository_state_machine:
            with self._uow() as uow:
                assert uow.repositories is not None
                entry = uow.repositories.wrong_notebook.claim_cleanup(lease_token, **kwargs)
                uow.commit()
                return entry
        entry = super().claim_wrong_notebook_cleanup(lease_token, **kwargs)
        if entry is not None:
            self._persist_wrong(entry)
        return entry

    def finish_wrong_notebook_cleanup(self, entry_id: str, **kwargs) -> bool:
        if self._repository_state_machine:
            with self._uow() as uow:
                assert uow.repositories is not None
                value = uow.repositories.wrong_notebook.finish_cleanup(entry_id, **kwargs)
                uow.commit()
                return value
        before = self._wrong_notebook.get(entry_id)
        ok = super().finish_wrong_notebook_cleanup(entry_id, **kwargs)
        if ok:
            if entry_id in self._wrong_notebook:
                self._persist_wrong(self._wrong_notebook[entry_id])
            elif before is not None:
                with self._uow() as uow:
                    # No generic delete method is needed by application code;
                    # this operation remains repository-owned.
                    from sqlalchemy import delete
                    from infrastructure.persistence.orm_models import WrongNotebookEntry as Row
                    uow.session.execute(delete(Row).where(Row.id == entry_id))
                    uow.commit()
        return ok

    def mark_orphaned_wrong_notebook_entries(self, stu_ids=None) -> int:
        if self._repository_state_machine:
            with self._uow() as uow:
                assert uow.repositories is not None
                value = uow.repositories.wrong_notebook.mark_orphaned(stu_ids)
                uow.commit()
                return value
        count = super().mark_orphaned_wrong_notebook_entries(stu_ids)
        if count:
            self._persist_all_wrong()
        return count

    def migrate_wrong_notebook_permissions(self) -> int:
        count = super().migrate_wrong_notebook_permissions()
        if count:
            for record in self._users.values():
                self._persist_user(record)
        return count

    def close(self) -> None:
        self._engine.dispose()

    def _uow(self) -> SqlAlchemyUnitOfWork:
        return SqlAlchemyUnitOfWork(self._session_factory, engine=self._engine)

    @property
    def uow_factory(self):
        """Composition hook for application services sharing this backend."""
        return self._uow

    def _persist_user(self, record: UserRecord) -> None:
        with self._uow() as uow:
            assert uow.repositories is not None
            uow.repositories.auth.upsert(
                user_id=record.id, username=record.username, password_hash=record.password_hash,
                role=record.role, is_active=record.is_active, created_at=record.created_at,
                email=record.email, display_name=record.display_name,
                permissions=record.permissions, linked_student_ids=record.linked_student_ids,
            )
            uow.commit()

    def _persist_wrong(self, entry: WrongNotebookEntry) -> None:
        with self._uow() as uow:
            assert uow.repositories is not None
            uow.repositories.wrong_notebook.upsert(entry)
            uow.commit()

    def _persist_all_wrong(self) -> None:
        for entry in list(self._wrong_notebook.values()):
            self._persist_wrong(entry)

    def _load_orm_state(self) -> None:
        with self._uow() as uow:
            assert uow.repositories is not None
            self._data = uow.repositories.classic.load_app_data()
            for row in uow.repositories.auth.list_users():
                record = UserRecord(
                    id=row.id, username=row.username, password_hash=row.password_hash,
                    role=row.role, is_active=row.is_active, created_at=row.created_at,
                    email=row.email, display_name=row.display_name or "",
                    permissions=uow.repositories.auth.permissions(row.id),
                    linked_student_ids=uow.repositories.auth.linked_students(row.id),
                )
                self._users[record.id] = record
                self._by_username[record.username.lower()] = record.id
                if record.email:
                    self._by_email[record.email.lower()] = record.id
            self._settings = {row.key: row.value for row in uow.repositories.settings.all()}
            for entry in uow.repositories.wrong_notebook.list(include_deleted=True, limit=100000):
                self._wrong_notebook[entry.id] = entry
                self._wn_idempotency[(entry.created_by, entry.client_request_id)] = entry.id
            uow.rollback()
