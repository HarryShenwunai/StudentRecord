"""PostgreSQL backend with parameterized queries only."""

from __future__ import annotations

import os
from typing import Any, List, Optional, Sequence

from db.base import UserRecord
from models import (
    AppData,
    DefectModule,
    HomeWorkRecord,
    KnowledgePoint,
    Student,
)
from services import knowledge_point_service
from storage import clean_data

_SCHEMA_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "schema.sql")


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
        # Short connect timeout so Railway boot fails fast into degraded mode
        # instead of hanging past the healthcheck window.
        self._conn = psycopg.connect(
            database_url,
            autocommit=False,
            connect_timeout=10,
        )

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
        self._conn.commit()

    def close(self) -> None:
        try:
            self._conn.close()
        except Exception:
            pass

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

    def count_users(self) -> int:
        with self._conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM users")
            row = cur.fetchone()
            return int(row[0]) if row else 0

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

    def list_users(self) -> List[UserRecord]:
        with self._conn.cursor() as cur:
            cur.execute(
                "SELECT {0} FROM users ORDER BY lower(username)".format(self._USER_COLS)
            )
            rows = cur.fetchall()
            return [self._row_to_user(cur, row) for row in rows]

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

    def delete_user(self, user_id: str) -> bool:
        with self._conn.cursor() as cur:
            cur.execute("DELETE FROM users WHERE id = %s", (user_id,))
            deleted = cur.rowcount > 0
        self._conn.commit()
        return deleted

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

    def set_setting(self, key: str, value: str) -> None:
        with self._conn.cursor() as cur:
            cur.execute(
                "INSERT INTO app_settings (key, value) VALUES (%s, %s) "
                "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
                (key, value),
            )
        self._conn.commit()
