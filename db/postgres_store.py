"""PostgreSQL backend with parameterized queries only."""

from __future__ import annotations

import functools
import logging
import os
import threading
from typing import Any, Callable, List, Optional, Sequence, TypeVar

from db.base import UserRecord
from models import (
    AppData,
    DefectModule,
    HomeWorkRecord,
    KnowledgePoint,
    Student,
    WrongNotebookEntry,
)
from services import knowledge_point_service
from storage import clean_data

_logger = logging.getLogger(__name__)
_SCHEMA_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "schema.sql")

_T = TypeVar("_T")


def _db_op(method: Callable[..., _T]) -> Callable[..., _T]:
    """Ensure a live connection; retry once on OperationalError.

    Holds the backend lock for the whole operation: the single shared
    connection (and its transaction) must never be used concurrently by
    the gthread worker threads. Non-operational failures roll back so a
    half-finished multi-statement write cannot poison later commits.
    """

    @functools.wraps(method)
    def wrapper(self: "PostgresBackend", *args: Any, **kwargs: Any) -> _T:
        with self._lock:
            self._ensure_conn()
            try:
                return method(self, *args, **kwargs)
            except self._psycopg.OperationalError:
                self._ensure_conn(force=True)
                return method(self, *args, **kwargs)
            except Exception:
                try:
                    self._conn.rollback()
                except Exception:
                    pass
                raise

    return wrapper


class PostgresBackend:
    """Authoritative store backed by PostgreSQL (psycopg3)."""

    def __init__(self, database_url: str) -> None:
        try:
            import psycopg
        except ImportError as exc:  # pragma: no cover
            raise RuntimeError(
                "未安装 psycopg，请执行：pip install 'psycopg[binary]'"
            ) from exc
        self._psycopg = psycopg
        self._url = database_url
        # Guards the shared connection across gthread threads (RLock because
        # public methods call each other, e.g. create_user → get_user_by_id).
        self._lock = threading.RLock()
        # Short connect timeout so Railway boot fails fast into degraded mode
        # instead of hanging past the healthcheck window.
        self._conn = self._connect()

    def _connect(self) -> Any:
        """Open a connection with TCP keepalives for idle hosted Postgres."""
        return self._psycopg.connect(
            self._url,
            autocommit=False,
            connect_timeout=10,
            keepalives=1,
            keepalives_idle=30,
            keepalives_interval=10,
            keepalives_count=3,
        )

    def _close_conn(self) -> None:
        conn = getattr(self, "_conn", None)
        if conn is None:
            return
        try:
            conn.close()
        except Exception:
            pass

    def _ensure_conn(self, force: bool = False) -> None:
        """Reconnect if missing, closed, forced, or SELECT 1 probe fails."""
        conn = getattr(self, "_conn", None)
        needs = force or conn is None or bool(getattr(conn, "closed", 1))
        if not needs and conn is not None:
            try:
                with conn.cursor() as cur:
                    cur.execute("SELECT 1")
                return
            except Exception:
                needs = True
        if needs:
            self._close_conn()
            self._conn = self._connect()

    @_db_op
    def ensure_schema(self) -> None:
        with open(_SCHEMA_PATH, "r", encoding="utf-8") as f:
            sql = f.read()
        with self._conn.cursor() as cur:
            cur.execute(sql)
            # Migrations for existing databases created before email/display_name.
            cur.execute(
                "ALTER TABLE users ADD COLUMN IF NOT EXISTS email TEXT"
            )
            cur.execute(
                "ALTER TABLE users ADD COLUMN IF NOT EXISTS display_name TEXT NOT NULL DEFAULT ''"
            )
            cur.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_users_email_unique "
                "ON users (lower(email)) WHERE email IS NOT NULL"
            )
            # Migration: homework module_name (knowledge point) column.
            cur.execute(
                "ALTER TABLE homeworks ADD COLUMN IF NOT EXISTS "
                "module_name TEXT NOT NULL DEFAULT ''"
            )
            # Migration: student creator ownership.
            cur.execute(
                "ALTER TABLE students ADD COLUMN IF NOT EXISTS "
                "created_by TEXT NOT NULL DEFAULT ''"
            )
            # Migration: student demographics for grade cohort compare.
            cur.execute(
                "ALTER TABLE students ADD COLUMN IF NOT EXISTS "
                "grade TEXT NOT NULL DEFAULT ''"
            )
            cur.execute(
                "ALTER TABLE students ADD COLUMN IF NOT EXISTS "
                "birth_date TEXT NOT NULL DEFAULT ''"
            )
            cur.execute(
                "ALTER TABLE students ADD COLUMN IF NOT EXISTS "
                "gender TEXT NOT NULL DEFAULT ''"
            )
            # Migration: app_settings for photo-grade API etc.
            cur.execute(
                "CREATE TABLE IF NOT EXISTS app_settings ("
                "key TEXT PRIMARY KEY, "
                "value TEXT NOT NULL DEFAULT '')"
            )
            # Wrong-notebook: cleanup claim columns + list index (existing DBs).
            cur.execute(
                "ALTER TABLE wrong_notebook_entries "
                "ADD COLUMN IF NOT EXISTS next_cleanup_at TIMESTAMPTZ"
            )
            cur.execute(
                "ALTER TABLE wrong_notebook_entries "
                "ADD COLUMN IF NOT EXISTS cleanup_lease_token TEXT NOT NULL DEFAULT ''"
            )
            cur.execute(
                "ALTER TABLE wrong_notebook_entries "
                "ADD COLUMN IF NOT EXISTS cleanup_lease_until TIMESTAMPTZ"
            )
            cur.execute(
                "CREATE INDEX IF NOT EXISTS idx_wrong_notebook_created "
                "ON wrong_notebook_entries (created_at DESC, id DESC) "
                "WHERE deleted_at IS NULL"
            )
            cur.execute(
                "CREATE INDEX IF NOT EXISTS idx_wrong_notebook_cleanup "
                "ON wrong_notebook_entries (next_cleanup_at, created_at) "
                "WHERE deleted_at IS NOT NULL OR upload_status = 'issued'"
            )
            # One-shot auditable permission grant for existing role accounts.
            cur.execute(
                """
                INSERT INTO user_permissions (user_id, perm_code)
                SELECT u.id, 'wrong_notebook.read'
                FROM users u
                WHERE u.role IN ('admin', 'teacher', 'parent')
                  AND u.is_active IS TRUE
                ON CONFLICT DO NOTHING
                """
            )
            read_added = cur.rowcount
            cur.execute(
                """
                INSERT INTO user_permissions (user_id, perm_code)
                SELECT u.id, 'wrong_notebook.write'
                FROM users u
                WHERE u.role IN ('admin', 'teacher')
                  AND u.is_active IS TRUE
                ON CONFLICT DO NOTHING
                """
            )
            write_added = cur.rowcount
            if read_added or write_added:
                _logger.info(
                    "wrong_notebook.perm_migration read_added=%s write_added=%s",
                    read_added,
                    write_added,
                )
        self._conn.commit()

    def close(self) -> None:
        self._close_conn()

    @_db_op
    def business_row_count(self) -> int:
        with self._conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    (SELECT COUNT(*) FROM students)
                  + (SELECT COUNT(*) FROM homeworks)
                  + (SELECT COUNT(*) FROM defects)
                  + (SELECT COUNT(*) FROM knowledge_points)
                """
            )
            row = cur.fetchone()
            return int(row[0]) if row else 0

    @_db_op
    def load_app_data(self) -> AppData:
        with self._conn.cursor() as cur:
            cur.execute(
                "SELECT id, name, create_time, comment, created_by, "
                "grade, birth_date, gender "
                "FROM students ORDER BY id"
            )
            students = [
                Student(
                    id=r[0],
                    name=r[1],
                    create_time=r[2] or "",
                    comment=r[3] or "",
                    created_by=r[4] or "",
                    grade=r[5] or "",
                    birth_date=r[6] or "",
                    gender=r[7] or "",
                )
                for r in cur.fetchall()
            ]
            cur.execute(
                "SELECT id, stu_id, date, content, accuracy, performance, module_name "
                "FROM homeworks ORDER BY date, id"
            )
            homeworks = [
                HomeWorkRecord(
                    id=r[0],
                    stu_id=r[1],
                    date=r[2] or "",
                    content=r[3] or "",
                    accuracy=float(r[4]),
                    performance=r[5] or "",
                    module_name=r[6] or "",
                )
                for r in cur.fetchall()
            ]
            cur.execute(
                "SELECT id, stu_id, module_name, reason, freq, suggestion, progress "
                "FROM defects ORDER BY id"
            )
            defects = [
                DefectModule(
                    id=r[0],
                    stu_id=r[1],
                    module_name=r[2] or "",
                    reason=r[3] or "",
                    freq=int(r[4]),
                    suggestion=r[5] or "",
                    progress=r[6] or "Not started",
                )
                for r in cur.fetchall()
            ]
            cur.execute(
                "SELECT id, name, category, note, create_time, parent_id "
                "FROM knowledge_points ORDER BY name"
            )
            knowledge_points = [
                KnowledgePoint(
                    id=r[0],
                    name=r[1],
                    category=r[2] or "",
                    note=r[3] or "",
                    create_time=r[4] or "",
                    parent_id=r[5] or "",
                )
                for r in cur.fetchall()
            ]
        data = AppData(
            students=students,
            homeworks=homeworks,
            defects=defects,
            knowledge_points=knowledge_points,
        )
        cleaned = clean_data(data)
        knowledge_point_service.sync_catalog_from_defects(cleaned)
        return cleaned

    @_db_op
    def save_app_data(self, data: AppData) -> None:
        knowledge_point_service.sync_catalog_from_defects(data)
        cleaned = clean_data(data)
        with self._conn.cursor() as cur:
            # Clear children before parents due to FKs.
            cur.execute("DELETE FROM homeworks")
            cur.execute("DELETE FROM defects")
            cur.execute("DELETE FROM knowledge_points")
            cur.execute("DELETE FROM students")
            for s in cleaned.students:
                cur.execute(
                    "INSERT INTO students "
                    "(id, name, create_time, comment, created_by, "
                    "grade, birth_date, gender) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                    (
                        s.id,
                        s.name,
                        s.create_time,
                        s.comment,
                        getattr(s, "created_by", "") or "",
                        getattr(s, "grade", "") or "",
                        getattr(s, "birth_date", "") or "",
                        getattr(s, "gender", "") or "",
                    ),
                )
            for h in cleaned.homeworks:
                cur.execute(
                    "INSERT INTO homeworks "
                    "(id, stu_id, date, content, accuracy, performance, module_name) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s)",
                    (
                        h.id,
                        h.stu_id,
                        h.date,
                        h.content,
                        h.accuracy,
                        h.performance,
                        h.module_name,
                    ),
                )
            for d in cleaned.defects:
                cur.execute(
                    "INSERT INTO defects "
                    "(id, stu_id, module_name, reason, freq, suggestion, progress) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s)",
                    (
                        d.id,
                        d.stu_id,
                        d.module_name,
                        d.reason,
                        d.freq,
                        d.suggestion,
                        d.progress,
                    ),
                )
            for k in cleaned.knowledge_points:
                cur.execute(
                    "INSERT INTO knowledge_points "
                    "(id, name, category, note, create_time, parent_id) "
                    "VALUES (%s, %s, %s, %s, %s, %s)",
                    (k.id, k.name, k.category, k.note, k.create_time, k.parent_id),
                )
        self._conn.commit()

    def _load_user_extras(self, cur: Any, user_id: str) -> tuple:
        cur.execute(
            "SELECT perm_code FROM user_permissions WHERE user_id = %s ORDER BY perm_code",
            (user_id,),
        )
        perms = [r[0] for r in cur.fetchall()]
        cur.execute(
            "SELECT student_id FROM parent_students WHERE user_id = %s ORDER BY student_id",
            (user_id,),
        )
        links = [r[0] for r in cur.fetchall()]
        return perms, links

    def _row_to_user(self, cur: Any, row: Sequence[Any]) -> UserRecord:
        user_id = row[0]
        perms, links = self._load_user_extras(cur, user_id)
        email = row[6] if len(row) > 6 else None
        display_name = row[7] if len(row) > 7 else ""
        return UserRecord(
            id=user_id,
            username=row[1],
            password_hash=row[2],
            role=row[3],
            is_active=bool(row[4]),
            created_at=row[5] or "",
            email=email,
            display_name=display_name or "",
            permissions=perms,
            linked_student_ids=links,
        )

    _USER_COLS = (
        "id, username, password_hash, role, is_active, created_at, email, display_name"
    )

    @_db_op
    def count_users(self) -> int:
        with self._conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM users")
            row = cur.fetchone()
            return int(row[0]) if row else 0

    @_db_op
    def get_user_by_id(self, user_id: str) -> Optional[UserRecord]:
        with self._conn.cursor() as cur:
            cur.execute(
                "SELECT {0} FROM users WHERE id = %s".format(self._USER_COLS),
                (user_id,),
            )
            row = cur.fetchone()
            if not row:
                return None
            return self._row_to_user(cur, row)

    @_db_op
    def get_user_by_username(self, username: str) -> Optional[UserRecord]:
        with self._conn.cursor() as cur:
            cur.execute(
                "SELECT {0} FROM users WHERE lower(username) = lower(%s)".format(
                    self._USER_COLS
                ),
                (username,),
            )
            row = cur.fetchone()
            if not row:
                return None
            return self._row_to_user(cur, row)

    @_db_op
    def get_user_by_email(self, email: str) -> Optional[UserRecord]:
        with self._conn.cursor() as cur:
            cur.execute(
                "SELECT {0} FROM users WHERE email IS NOT NULL "
                "AND lower(email) = lower(%s)".format(self._USER_COLS),
                (email,),
            )
            row = cur.fetchone()
            if not row:
                return None
            return self._row_to_user(cur, row)

    @_db_op
    def list_users(self) -> List[UserRecord]:
        with self._conn.cursor() as cur:
            cur.execute(
                "SELECT {0} FROM users ORDER BY lower(username)".format(self._USER_COLS)
            )
            rows = cur.fetchall()
            return [self._row_to_user(cur, row) for row in rows]

    @_db_op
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
        email_clean = (email or "").strip() or None
        with self._conn.cursor() as cur:
            cur.execute(
                "INSERT INTO users "
                "(id, username, password_hash, role, is_active, created_at, email, display_name) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                (
                    user_id,
                    username,
                    password_hash,
                    role,
                    is_active,
                    created_at,
                    email_clean,
                    display_name or "",
                ),
            )
            for code in permissions:
                cur.execute(
                    "INSERT INTO user_permissions (user_id, perm_code) VALUES (%s, %s)",
                    (user_id, code),
                )
            for sid in linked_student_ids:
                cur.execute(
                    "INSERT INTO parent_students (user_id, student_id) VALUES (%s, %s)",
                    (user_id, sid),
                )
        self._conn.commit()
        user = self.get_user_by_id(user_id)
        assert user is not None
        return user

    @_db_op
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
        with self._conn.cursor() as cur:
            cur.execute("SELECT id FROM users WHERE id = %s", (user_id,))
            if cur.fetchone() is None:
                return None
            if password_hash is not None:
                cur.execute(
                    "UPDATE users SET password_hash = %s WHERE id = %s",
                    (password_hash, user_id),
                )
            if role is not None:
                cur.execute(
                    "UPDATE users SET role = %s WHERE id = %s",
                    (role, user_id),
                )
            if is_active is not None:
                cur.execute(
                    "UPDATE users SET is_active = %s WHERE id = %s",
                    (is_active, user_id),
                )
            if email is not None:
                email_clean = email.strip() or None
                cur.execute(
                    "UPDATE users SET email = %s WHERE id = %s",
                    (email_clean, user_id),
                )
            if display_name is not None:
                cur.execute(
                    "UPDATE users SET display_name = %s WHERE id = %s",
                    (display_name, user_id),
                )
            if permissions is not None:
                cur.execute(
                    "DELETE FROM user_permissions WHERE user_id = %s",
                    (user_id,),
                )
                for code in permissions:
                    cur.execute(
                        "INSERT INTO user_permissions (user_id, perm_code) VALUES (%s, %s)",
                        (user_id, code),
                    )
            if linked_student_ids is not None:
                cur.execute(
                    "DELETE FROM parent_students WHERE user_id = %s",
                    (user_id,),
                )
                for sid in linked_student_ids:
                    cur.execute(
                        "INSERT INTO parent_students (user_id, student_id) VALUES (%s, %s)",
                        (user_id, sid),
                    )
        self._conn.commit()
        return self.get_user_by_id(user_id)

    @_db_op
    def delete_user(self, user_id: str) -> bool:
        with self._conn.cursor() as cur:
            cur.execute("DELETE FROM users WHERE id = %s", (user_id,))
            deleted = cur.rowcount > 0
        self._conn.commit()
        return deleted

    @_db_op
    def get_setting(self, key: str) -> Optional[str]:
        with self._conn.cursor() as cur:
            cur.execute(
                "SELECT value FROM app_settings WHERE key = %s",
                (key,),
            )
            row = cur.fetchone()
            if not row:
                return None
            return row[0]

    @_db_op
    def set_setting(self, key: str, value: str) -> None:
        with self._conn.cursor() as cur:
            cur.execute(
                "INSERT INTO app_settings (key, value) VALUES (%s, %s) "
                "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
                (key, value),
            )
        self._conn.commit()

    # --- Wrong notebook row store ---

    MAX_AI_ATTEMPTS = 3
    ACTIVE_AI_STATUSES = ("waiting_upload", "pending", "processing")

    _WN_COLS = (
        "id, stu_id, created_by, client_request_id, object_key, original_filename, "
        "image_mime, image_bytes, image_width, image_height, object_etag, "
        "upload_status, ai_status, ai_generation, ai_attempts, lease_token, lease_until, "
        "next_attempt_at, ai_markdown, markdown, markdown_source, ai_model, prompt_version, "
        "ai_error_code, ai_error_message, version, ai_started_at, ai_completed_at, "
        "created_at, updated_at, deleted_at, object_delete_attempts, "
        "next_cleanup_at, cleanup_lease_token, cleanup_lease_until"
    )

    # List/status/quota projections: omit markdown bodies.
    _WN_LIGHT_COLS = (
        "id, stu_id, created_by, client_request_id, object_key, original_filename, "
        "image_mime, image_bytes, image_width, image_height, object_etag, "
        "upload_status, ai_status, ai_generation, ai_attempts, lease_token, lease_until, "
        "next_attempt_at, ''::text AS ai_markdown, ''::text AS markdown, markdown_source, "
        "ai_model, prompt_version, ai_error_code, ai_error_message, version, "
        "ai_started_at, ai_completed_at, created_at, updated_at, deleted_at, "
        "object_delete_attempts, next_cleanup_at, cleanup_lease_token, cleanup_lease_until"
    )

    _WN_RETURNING = (
        "id, stu_id, created_by, client_request_id, object_key, original_filename, "
        "image_mime, image_bytes, image_width, image_height, object_etag, "
        "upload_status, ai_status, ai_generation, ai_attempts, lease_token, lease_until, "
        "next_attempt_at, ai_markdown, markdown, markdown_source, ai_model, prompt_version, "
        "ai_error_code, ai_error_message, version, ai_started_at, ai_completed_at, "
        "created_at, updated_at, deleted_at, object_delete_attempts, "
        "next_cleanup_at, cleanup_lease_token, cleanup_lease_until"
    )

    def _row_to_wrong_notebook(self, row: Sequence[Any]) -> WrongNotebookEntry:
        return WrongNotebookEntry(
            id=row[0],
            stu_id=row[1],
            created_by=row[2],
            client_request_id=row[3],
            object_key=row[4],
            original_filename=row[5] or "",
            image_mime=row[6] or "image/webp",
            image_bytes=int(row[7]),
            image_width=int(row[8] or 0),
            image_height=int(row[9] or 0),
            object_etag=row[10] or "",
            upload_status=row[11],
            ai_status=row[12],
            ai_generation=int(row[13]),
            ai_attempts=int(row[14]),
            lease_token=row[15] or "",
            lease_until=row[16],
            next_attempt_at=row[17],
            ai_markdown=row[18] or "",
            markdown=row[19] or "",
            markdown_source=row[20] or "none",
            ai_model=row[21] or "",
            prompt_version=row[22] or "",
            ai_error_code=row[23] or "",
            ai_error_message=row[24] or "",
            version=int(row[25]),
            ai_started_at=row[26],
            ai_completed_at=row[27],
            created_at=row[28],
            updated_at=row[29],
            deleted_at=row[30],
            object_delete_attempts=int(row[31] or 0),
            next_cleanup_at=row[32] if len(row) > 32 else None,
            cleanup_lease_token=(row[33] or "") if len(row) > 33 else "",
            cleanup_lease_until=row[34] if len(row) > 34 else None,
        )

    def _fetch_wrong_notebook(
        self, cur: Any, entry_id: str
    ) -> Optional[WrongNotebookEntry]:
        cur.execute(
            "SELECT {0} FROM wrong_notebook_entries WHERE id = %s".format(
                self._WN_COLS
            ),
            (entry_id,),
        )
        row = cur.fetchone()
        if not row:
            return None
        return self._row_to_wrong_notebook(row)

    def _wn_filter_sql(
        self,
        *,
        stu_ids: Optional[Sequence[str]] = None,
        ai_status: Optional[str] = None,
        include_deleted: bool = False,
        created_by: Optional[str] = None,
        active_only: bool = False,
    ):
        clauses: List[str] = []
        params: List[Any] = []
        if not include_deleted:
            clauses.append("deleted_at IS NULL")
        if stu_ids is not None:
            ids = list(stu_ids)
            if not ids:
                return None, None
            clauses.append("stu_id = ANY(%s)")
            params.append(ids)
        if ai_status:
            clauses.append("ai_status = %s")
            params.append(ai_status)
        if created_by:
            clauses.append("created_by = %s")
            params.append(created_by)
        if active_only:
            clauses.append("ai_status = ANY(%s)")
            params.append(list(self.ACTIVE_AI_STATUSES))
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        return where, params

    @_db_op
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
        with self._conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO wrong_notebook_entries (
                    id, stu_id, created_by, client_request_id, object_key,
                    original_filename, image_mime, image_bytes, image_width,
                    image_height, upload_status, ai_status
                ) VALUES (
                    %s, %s, %s, %s, %s,
                    %s, 'image/webp', %s, %s,
                    %s, 'issued', 'waiting_upload'
                )
                ON CONFLICT (created_by, client_request_id) DO NOTHING
                RETURNING {0}
                """.format(self._WN_COLS),
                (
                    entry_id,
                    stu_id,
                    created_by,
                    client_request_id,
                    object_key,
                    original_filename or "",
                    image_bytes,
                    image_width,
                    image_height,
                ),
            )
            row = cur.fetchone()
            if row is None:
                cur.execute(
                    "SELECT {0} FROM wrong_notebook_entries "
                    "WHERE created_by = %s AND client_request_id = %s".format(
                        self._WN_COLS
                    ),
                    (created_by, client_request_id),
                )
                row = cur.fetchone()
                if row is None:
                    raise RuntimeError("错题本幂等创建失败：未找到已有记录")
        self._conn.commit()
        return self._row_to_wrong_notebook(row)

    @_db_op
    def get_wrong_notebook_entry(
        self, entry_id: str
    ) -> Optional[WrongNotebookEntry]:
        with self._conn.cursor() as cur:
            return self._fetch_wrong_notebook(cur, entry_id)

    @_db_op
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
        where, params = self._wn_filter_sql(
            stu_ids=stu_ids,
            ai_status=ai_status,
            include_deleted=include_deleted,
        )
        if where is None:
            return []
        assert params is not None
        limit = max(1, min(int(limit), 50))
        offset = max(0, int(offset))
        params = list(params)
        params.extend([limit, offset])
        cols = self._WN_LIGHT_COLS if light else self._WN_COLS
        sql = (
            "SELECT {0} FROM wrong_notebook_entries{1} "
            "ORDER BY created_at DESC, id DESC LIMIT %s OFFSET %s"
        ).format(cols, where)
        with self._conn.cursor() as cur:
            cur.execute(sql, params)
            return [self._row_to_wrong_notebook(r) for r in cur.fetchall()]

    @_db_op
    def count_wrong_notebook_entries(
        self,
        *,
        stu_ids: Optional[Sequence[str]] = None,
        ai_status: Optional[str] = None,
        include_deleted: bool = False,
        created_by: Optional[str] = None,
        active_only: bool = False,
    ) -> int:
        where, params = self._wn_filter_sql(
            stu_ids=stu_ids,
            ai_status=ai_status,
            include_deleted=include_deleted,
            created_by=created_by,
            active_only=active_only,
        )
        if where is None:
            return 0
        assert params is not None
        with self._conn.cursor() as cur:
            cur.execute(
                "SELECT COUNT(*) FROM wrong_notebook_entries{0}".format(where),
                params,
            )
            row = cur.fetchone()
        return int(row[0] if row else 0)

    @_db_op
    def get_wrong_notebook_statuses(
        self, entry_ids: Sequence[str]
    ) -> List[WrongNotebookEntry]:
        ids = [eid for eid in entry_ids if eid]
        if not ids:
            return []
        with self._conn.cursor() as cur:
            cur.execute(
                "SELECT {0} FROM wrong_notebook_entries WHERE id = ANY(%s)".format(
                    self._WN_LIGHT_COLS
                ),
                (list(ids),),
            )
            return [self._row_to_wrong_notebook(r) for r in cur.fetchall()]

    @_db_op
    def confirm_wrong_notebook_upload(
        self,
        entry_id: str,
        *,
        success: bool = True,
        object_etag: str = "",
        image_bytes: Optional[int] = None,
    ) -> Optional[WrongNotebookEntry]:
        with self._conn.cursor() as cur:
            existing = self._fetch_wrong_notebook(cur, entry_id)
            if existing is None:
                return None
            if (
                success
                and existing.upload_status == "ready"
                and existing.deleted_at is None
            ):
                return existing
            if success:
                if (
                    existing.upload_status != "issued"
                    or existing.ai_status != "waiting_upload"
                    or existing.deleted_at is not None
                    or existing.cleanup_lease_token
                ):
                    return None
                new_bytes = (
                    int(image_bytes)
                    if image_bytes is not None
                    else existing.image_bytes
                )
                cur.execute(
                    """
                    UPDATE wrong_notebook_entries
                    SET upload_status = 'ready',
                        ai_status = 'pending',
                        object_etag = %s,
                        image_bytes = %s,
                        next_attempt_at = NOW(),
                        updated_at = NOW()
                    WHERE id = %s
                      AND upload_status = 'issued'
                      AND ai_status = 'waiting_upload'
                      AND deleted_at IS NULL
                      AND cleanup_lease_token = ''
                    RETURNING {0}
                    """.format(self._WN_COLS),
                    (object_etag or "", new_bytes, entry_id),
                )
            else:
                if existing.deleted_at is not None:
                    return existing
                if existing.upload_status not in ("issued", "failed"):
                    return None
                cur.execute(
                    """
                    UPDATE wrong_notebook_entries
                    SET upload_status = 'failed',
                        ai_status = 'cancelled',
                        ai_generation = ai_generation + 1,
                        lease_token = '',
                        lease_until = NULL,
                        deleted_at = COALESCE(deleted_at, NOW()),
                        next_cleanup_at = COALESCE(next_cleanup_at, NOW()),
                        updated_at = NOW()
                    WHERE id = %s
                      AND deleted_at IS NULL
                      AND upload_status IN ('issued', 'failed')
                    RETURNING {0}
                    """.format(self._WN_COLS),
                    (entry_id,),
                )
            row = cur.fetchone()
        self._conn.commit()
        return self._row_to_wrong_notebook(row) if row else None

    @_db_op
    def update_wrong_notebook_markdown(
        self,
        entry_id: str,
        *,
        markdown: str,
        version: int,
    ) -> Optional[WrongNotebookEntry]:
        with self._conn.cursor() as cur:
            cur.execute(
                """
                UPDATE wrong_notebook_entries
                SET markdown = %s,
                    markdown_source = 'user',
                    version = version + 1,
                    updated_at = NOW()
                WHERE id = %s
                  AND version = %s
                  AND deleted_at IS NULL
                RETURNING {0}
                """.format(self._WN_COLS),
                (markdown, entry_id, version),
            )
            row = cur.fetchone()
        self._conn.commit()
        return self._row_to_wrong_notebook(row) if row else None

    @_db_op
    def retry_wrong_notebook_ai(
        self, entry_id: str
    ) -> Optional[WrongNotebookEntry]:
        with self._conn.cursor() as cur:
            cur.execute(
                """
                UPDATE wrong_notebook_entries
                SET ai_status = 'pending',
                    ai_generation = ai_generation + 1,
                    ai_attempts = 0,
                    lease_token = '',
                    lease_until = NULL,
                    ai_error_code = '',
                    ai_error_message = '',
                    next_attempt_at = NOW(),
                    updated_at = NOW()
                WHERE id = %s
                  AND deleted_at IS NULL
                  AND upload_status = 'ready'
                  AND ai_status IN ('failed', 'done')
                RETURNING {0}
                """.format(self._WN_COLS),
                (entry_id,),
            )
            row = cur.fetchone()
        self._conn.commit()
        return self._row_to_wrong_notebook(row) if row else None

    @_db_op
    def apply_wrong_notebook_ai(
        self,
        entry_id: str,
        *,
        version: int,
    ) -> Optional[WrongNotebookEntry]:
        with self._conn.cursor() as cur:
            cur.execute(
                """
                UPDATE wrong_notebook_entries
                SET markdown = ai_markdown,
                    markdown_source = 'ai',
                    version = version + 1,
                    updated_at = NOW()
                WHERE id = %s
                  AND version = %s
                  AND deleted_at IS NULL
                  AND ai_markdown <> ''
                RETURNING {0}
                """.format(self._WN_COLS),
                (entry_id, version),
            )
            row = cur.fetchone()
        self._conn.commit()
        return self._row_to_wrong_notebook(row) if row else None

    @_db_op
    def soft_delete_wrong_notebook_entry(
        self, entry_id: str
    ) -> Optional[WrongNotebookEntry]:
        with self._conn.cursor() as cur:
            cur.execute(
                """
                UPDATE wrong_notebook_entries
                SET deleted_at = NOW(),
                    ai_status = 'cancelled',
                    ai_generation = ai_generation + 1,
                    lease_token = '',
                    lease_until = NULL,
                    next_cleanup_at = COALESCE(next_cleanup_at, NOW()),
                    updated_at = NOW()
                WHERE id = %s
                  AND deleted_at IS NULL
                RETURNING {0}
                """.format(self._WN_COLS),
                (entry_id,),
            )
            row = cur.fetchone()
        self._conn.commit()
        return self._row_to_wrong_notebook(row) if row else None

    @_db_op
    def claim_wrong_notebook_job(
        self, lease_token: str
    ) -> Optional[WrongNotebookEntry]:
        with self._conn.cursor() as cur:
            cur.execute(
                """
                WITH candidate AS (
                    SELECT id
                    FROM wrong_notebook_entries
                    WHERE upload_status = 'ready'
                      AND ai_status = 'pending'
                      AND deleted_at IS NULL
                      AND next_attempt_at <= NOW()
                    ORDER BY next_attempt_at, created_at
                    FOR UPDATE SKIP LOCKED
                    LIMIT 1
                )
                UPDATE wrong_notebook_entries AS entry
                SET ai_status = 'processing',
                    ai_attempts = ai_attempts + 1,
                    lease_token = %s,
                    lease_until = NOW() + INTERVAL '90 seconds',
                    ai_started_at = NOW(),
                    updated_at = NOW()
                FROM candidate
                WHERE entry.id = candidate.id
                RETURNING entry.id, entry.stu_id, entry.created_by,
                    entry.client_request_id, entry.object_key,
                    entry.original_filename, entry.image_mime, entry.image_bytes,
                    entry.image_width, entry.image_height, entry.object_etag,
                    entry.upload_status, entry.ai_status, entry.ai_generation,
                    entry.ai_attempts, entry.lease_token, entry.lease_until,
                    entry.next_attempt_at, entry.ai_markdown, entry.markdown,
                    entry.markdown_source, entry.ai_model, entry.prompt_version,
                    entry.ai_error_code, entry.ai_error_message, entry.version,
                    entry.ai_started_at, entry.ai_completed_at, entry.created_at,
                    entry.updated_at, entry.deleted_at, entry.object_delete_attempts,
                    entry.next_cleanup_at, entry.cleanup_lease_token,
                    entry.cleanup_lease_until
                """,
                (lease_token,),
            )
            row = cur.fetchone()
        self._conn.commit()
        return self._row_to_wrong_notebook(row) if row else None

    @_db_op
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
        with self._conn.cursor() as cur:
            cur.execute(
                """
                UPDATE wrong_notebook_entries
                SET ai_status = 'done',
                    ai_markdown = %s,
                    markdown = CASE
                        WHEN markdown_source IN ('none', 'ai') THEN %s
                        ELSE markdown
                    END,
                    markdown_source = CASE
                        WHEN markdown_source IN ('none', 'ai') THEN 'ai'
                        ELSE markdown_source
                    END,
                    version = CASE
                        WHEN markdown_source IN ('none', 'ai') THEN version + 1
                        ELSE version
                    END,
                    ai_model = %s,
                    prompt_version = %s,
                    ai_error_code = '',
                    ai_error_message = '',
                    lease_token = '',
                    lease_until = NULL,
                    ai_completed_at = NOW(),
                    updated_at = NOW()
                WHERE id = %s
                  AND ai_generation = %s
                  AND lease_token = %s
                  AND ai_status = 'processing'
                  AND deleted_at IS NULL
                RETURNING {0}
                """.format(self._WN_COLS),
                (
                    ai_markdown,
                    ai_markdown,
                    ai_model,
                    prompt_version,
                    entry_id,
                    generation,
                    lease_token,
                ),
            )
            row = cur.fetchone()
        self._conn.commit()
        return self._row_to_wrong_notebook(row) if row else None

    @_db_op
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
        delay = max(0, int(retry_delay_seconds))
        msg = (error_message or "")[:500]
        code = (error_code or "")[:100]
        max_attempts = self.MAX_AI_ATTEMPTS
        with self._conn.cursor() as cur:
            if retryable:
                cur.execute(
                    """
                    UPDATE wrong_notebook_entries
                    SET ai_status = CASE
                            WHEN ai_attempts < %s THEN 'pending'
                            ELSE 'failed'
                        END,
                        next_attempt_at = CASE
                            WHEN ai_attempts < %s
                                THEN NOW() + (%s * INTERVAL '1 second')
                            ELSE next_attempt_at
                        END,
                        ai_error_code = %s,
                        ai_error_message = %s,
                        lease_token = '',
                        lease_until = NULL,
                        ai_completed_at = CASE
                            WHEN ai_attempts < %s THEN ai_completed_at
                            ELSE NOW()
                        END,
                        updated_at = NOW()
                    WHERE id = %s
                      AND ai_generation = %s
                      AND lease_token = %s
                      AND ai_status = 'processing'
                      AND deleted_at IS NULL
                    RETURNING {0}
                    """.format(self._WN_COLS),
                    (
                        max_attempts,
                        max_attempts,
                        delay,
                        code,
                        msg,
                        max_attempts,
                        entry_id,
                        generation,
                        lease_token,
                    ),
                )
            else:
                cur.execute(
                    """
                    UPDATE wrong_notebook_entries
                    SET ai_status = 'failed',
                        ai_error_code = %s,
                        ai_error_message = %s,
                        lease_token = '',
                        lease_until = NULL,
                        ai_completed_at = NOW(),
                        updated_at = NOW()
                    WHERE id = %s
                      AND ai_generation = %s
                      AND lease_token = %s
                      AND ai_status = 'processing'
                      AND deleted_at IS NULL
                    RETURNING {0}
                    """.format(self._WN_COLS),
                    (code, msg, entry_id, generation, lease_token),
                )
            row = cur.fetchone()
        self._conn.commit()
        return self._row_to_wrong_notebook(row) if row else None

    @_db_op
    def recover_wrong_notebook_leases(self) -> int:
        max_attempts = self.MAX_AI_ATTEMPTS
        with self._conn.cursor() as cur:
            cur.execute(
                """
                UPDATE wrong_notebook_entries
                SET ai_status = CASE
                        WHEN ai_attempts < %s THEN 'pending'
                        ELSE 'failed'
                    END,
                    ai_error_code = CASE
                        WHEN ai_attempts < %s THEN ai_error_code
                        ELSE 'worker_lost'
                    END,
                    ai_error_message = CASE
                        WHEN ai_attempts < %s THEN ai_error_message
                        ELSE '识别任务租约过期'
                    END,
                    next_attempt_at = CASE
                        WHEN ai_attempts < %s THEN NOW()
                        ELSE next_attempt_at
                    END,
                    lease_token = '',
                    lease_until = NULL,
                    ai_completed_at = CASE
                        WHEN ai_attempts < %s THEN ai_completed_at
                        ELSE NOW()
                    END,
                    updated_at = NOW()
                WHERE ai_status = 'processing'
                  AND deleted_at IS NULL
                  AND lease_until IS NOT NULL
                  AND lease_until < NOW()
                """,
                (max_attempts,) * 5,
            )
            count = cur.rowcount
            cur.execute(
                """
                UPDATE wrong_notebook_entries
                SET cleanup_lease_token = '',
                    cleanup_lease_until = NULL,
                    next_cleanup_at = NOW(),
                    updated_at = NOW()
                WHERE cleanup_lease_token <> ''
                  AND cleanup_lease_until IS NOT NULL
                  AND cleanup_lease_until < NOW()
                """
            )
            count += cur.rowcount
        self._conn.commit()
        return int(count)

    @_db_op
    def claim_wrong_notebook_cleanup(
        self,
        lease_token: str,
        *,
        issued_max_age_hours: int = 24,
    ) -> Optional[WrongNotebookEntry]:
        hours = max(1, int(issued_max_age_hours))
        with self._conn.cursor() as cur:
            cur.execute(
                """
                WITH candidate AS (
                    SELECT id
                    FROM wrong_notebook_entries
                    WHERE (
                            deleted_at IS NOT NULL
                            OR (
                                upload_status = 'issued'
                                AND deleted_at IS NULL
                                AND created_at < NOW() - (%s * INTERVAL '1 hour')
                            )
                          )
                      AND (next_cleanup_at IS NULL OR next_cleanup_at <= NOW())
                      AND (
                            cleanup_lease_token = ''
                            OR cleanup_lease_until IS NULL
                            OR cleanup_lease_until < NOW()
                          )
                    ORDER BY COALESCE(next_cleanup_at, deleted_at, created_at), created_at
                    FOR UPDATE SKIP LOCKED
                    LIMIT 1
                )
                UPDATE wrong_notebook_entries AS entry
                SET deleted_at = COALESCE(entry.deleted_at, NOW()),
                    upload_status = CASE
                        WHEN entry.upload_status = 'issued' THEN 'failed'
                        ELSE entry.upload_status
                    END,
                    ai_status = CASE
                        WHEN entry.deleted_at IS NULL THEN 'cancelled'
                        ELSE entry.ai_status
                    END,
                    ai_generation = CASE
                        WHEN entry.deleted_at IS NULL THEN entry.ai_generation + 1
                        ELSE entry.ai_generation
                    END,
                    lease_token = CASE
                        WHEN entry.deleted_at IS NULL THEN ''
                        ELSE entry.lease_token
                    END,
                    lease_until = CASE
                        WHEN entry.deleted_at IS NULL THEN NULL
                        ELSE entry.lease_until
                    END,
                    cleanup_lease_token = %s,
                    cleanup_lease_until = NOW() + INTERVAL '60 seconds',
                    next_cleanup_at = NOW() + INTERVAL '60 seconds',
                    updated_at = NOW()
                FROM candidate
                WHERE entry.id = candidate.id
                RETURNING entry.id, entry.stu_id, entry.created_by,
                    entry.client_request_id, entry.object_key,
                    entry.original_filename, entry.image_mime, entry.image_bytes,
                    entry.image_width, entry.image_height, entry.object_etag,
                    entry.upload_status, entry.ai_status, entry.ai_generation,
                    entry.ai_attempts, entry.lease_token, entry.lease_until,
                    entry.next_attempt_at, ''::text, ''::text,
                    entry.markdown_source, entry.ai_model, entry.prompt_version,
                    entry.ai_error_code, entry.ai_error_message, entry.version,
                    entry.ai_started_at, entry.ai_completed_at, entry.created_at,
                    entry.updated_at, entry.deleted_at, entry.object_delete_attempts,
                    entry.next_cleanup_at, entry.cleanup_lease_token,
                    entry.cleanup_lease_until
                """,
                (hours, lease_token),
            )
            row = cur.fetchone()
        self._conn.commit()
        return self._row_to_wrong_notebook(row) if row else None

    @_db_op
    def finish_wrong_notebook_cleanup(
        self,
        entry_id: str,
        *,
        success: bool,
        lease_token: str = "",
        retry_delay_seconds: int = 60,
    ) -> bool:
        delay = max(1, int(retry_delay_seconds))
        with self._conn.cursor() as cur:
            if success:
                if lease_token:
                    cur.execute(
                        """
                        DELETE FROM wrong_notebook_entries
                        WHERE id = %s
                          AND cleanup_lease_token = %s
                          AND (
                                deleted_at IS NOT NULL
                                OR upload_status IN ('issued', 'failed')
                          )
                        """,
                        (entry_id, lease_token),
                    )
                else:
                    cur.execute(
                        """
                        DELETE FROM wrong_notebook_entries
                        WHERE id = %s
                          AND (
                                deleted_at IS NOT NULL
                                OR upload_status IN ('issued', 'failed')
                          )
                        """,
                        (entry_id,),
                    )
                ok = cur.rowcount > 0
            else:
                if lease_token:
                    cur.execute(
                        """
                        UPDATE wrong_notebook_entries
                        SET object_delete_attempts = object_delete_attempts + 1,
                            cleanup_lease_token = '',
                            cleanup_lease_until = NULL,
                            next_cleanup_at = NOW() + (
                                LEAST(3600, %s * GREATEST(1, object_delete_attempts + 1))
                                * INTERVAL '1 second'
                            ),
                            updated_at = NOW()
                        WHERE id = %s
                          AND cleanup_lease_token = %s
                          AND (
                                deleted_at IS NOT NULL
                                OR upload_status IN ('issued', 'failed')
                          )
                        """,
                        (delay, entry_id, lease_token),
                    )
                else:
                    cur.execute(
                        """
                        UPDATE wrong_notebook_entries
                        SET object_delete_attempts = object_delete_attempts + 1,
                            cleanup_lease_token = '',
                            cleanup_lease_until = NULL,
                            next_cleanup_at = NOW() + (
                                LEAST(3600, %s * GREATEST(1, object_delete_attempts + 1))
                                * INTERVAL '1 second'
                            ),
                            updated_at = NOW()
                        WHERE id = %s
                          AND (
                                deleted_at IS NOT NULL
                                OR upload_status IN ('issued', 'failed')
                          )
                        """,
                        (delay, entry_id),
                    )
                ok = cur.rowcount > 0
        self._conn.commit()
        return ok

    @_db_op
    def mark_orphaned_wrong_notebook_entries(
        self, stu_ids: Optional[Sequence[str]] = None
    ) -> int:
        with self._conn.cursor() as cur:
            if stu_ids is not None:
                ids = list(stu_ids)
                if not ids:
                    return 0
                cur.execute(
                    """
                    UPDATE wrong_notebook_entries
                    SET deleted_at = NOW(),
                        ai_status = 'cancelled',
                        ai_generation = ai_generation + 1,
                        lease_token = '',
                        lease_until = NULL,
                        next_cleanup_at = COALESCE(next_cleanup_at, NOW()),
                        updated_at = NOW()
                    WHERE deleted_at IS NULL
                      AND stu_id = ANY(%s)
                    """,
                    (ids,),
                )
            else:
                cur.execute(
                    """
                    UPDATE wrong_notebook_entries AS e
                    SET deleted_at = NOW(),
                        ai_status = 'cancelled',
                        ai_generation = ai_generation + 1,
                        lease_token = '',
                        lease_until = NULL,
                        next_cleanup_at = COALESCE(next_cleanup_at, NOW()),
                        updated_at = NOW()
                    WHERE e.deleted_at IS NULL
                      AND NOT EXISTS (
                            SELECT 1 FROM students s WHERE s.id = e.stu_id
                      )
                    """
                )
            count = cur.rowcount
        self._conn.commit()
        return int(count)

    @_db_op
    def migrate_wrong_notebook_permissions(self) -> int:
        with self._conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO user_permissions (user_id, perm_code)
                SELECT u.id, 'wrong_notebook.read'
                FROM users u
                WHERE u.role IN ('admin', 'teacher', 'parent')
                  AND u.is_active IS TRUE
                ON CONFLICT DO NOTHING
                """
            )
            read_added = cur.rowcount
            cur.execute(
                """
                INSERT INTO user_permissions (user_id, perm_code)
                SELECT u.id, 'wrong_notebook.write'
                FROM users u
                WHERE u.role IN ('admin', 'teacher')
                  AND u.is_active IS TRUE
                ON CONFLICT DO NOTHING
                """
            )
            write_added = cur.rowcount
        self._conn.commit()
        total = int(read_added) + int(write_added)
        if total:
            _logger.info(
                "wrong_notebook.perm_migration read_added=%s write_added=%s",
                read_added,
                write_added,
            )
        return total