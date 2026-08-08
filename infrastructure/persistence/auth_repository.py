"""Repository for users, permissions, and parent/student links."""

from __future__ import annotations

from typing import Iterable

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from infrastructure.persistence.orm_models import ParentStudent, User, UserPermission


class AuthRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def list_users(self) -> list[User]:
        return list(self.session.scalars(select(User).order_by(User.username)))

    def get_by_id(self, user_id: str) -> User | None:
        return self.session.get(User, user_id)

    def get_by_username(self, username: str) -> User | None:
        return self.session.scalar(
            select(User).where(func.lower(User.username) == username.lower())
        )

    def get_by_email(self, email: str) -> User | None:
        return self.session.scalar(
            select(User).where(func.lower(User.email) == email.lower())
        )

    def upsert(
        self,
        *,
        user_id: str,
        username: str,
        password_hash: str,
        role: str,
        is_active: bool,
        created_at: str,
        email: str | None,
        display_name: str,
        permissions: Iterable[str],
        linked_student_ids: Iterable[str],
    ) -> User:
        row = self.session.get(User, user_id)
        if row is None:
            row = User(id=user_id, username=username, password_hash=password_hash, role=role,
                       is_active=is_active, created_at=created_at, email=email,
                       display_name=display_name or "")
            self.session.add(row)
        else:
            row.username = username
            row.password_hash = password_hash
            row.role = role
            row.is_active = is_active
            row.created_at = created_at
            row.email = email
            row.display_name = display_name or ""
        self.session.execute(delete(UserPermission).where(UserPermission.user_id == user_id))
        self.session.execute(delete(ParentStudent).where(ParentStudent.user_id == user_id))
        self.session.add_all([UserPermission(user_id=user_id, perm_code=code) for code in sorted(set(permissions))])
        self.session.add_all([ParentStudent(user_id=user_id, student_id=student_id) for student_id in sorted(set(linked_student_ids))])
        return row

    def permissions(self, user_id: str) -> list[str]:
        return list(self.session.scalars(select(UserPermission.perm_code).where(UserPermission.user_id == user_id)))

    def linked_students(self, user_id: str) -> list[str]:
        return list(self.session.scalars(select(ParentStudent.student_id).where(ParentStudent.user_id == user_id)))

    def delete_user(self, user_id: str) -> bool:
        self.session.execute(delete(UserPermission).where(UserPermission.user_id == user_id))
        self.session.execute(delete(ParentStudent).where(ParentStudent.user_id == user_id))
        result = self.session.execute(delete(User).where(User.id == user_id))
        return result.rowcount == 1

    def unlink_student(self, student_id: str) -> int:
        """Remove one student from every parent link in this UoW."""
        result = self.session.execute(
            delete(ParentStudent).where(ParentStudent.student_id == student_id)
        )
        return int(result.rowcount or 0)
