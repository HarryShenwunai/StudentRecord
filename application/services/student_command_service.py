"""Atomic student lifecycle commands shared by Web and CLI."""

from __future__ import annotations

from typing import Any

from application.errors import NotFoundError


def _factory(target):
    return getattr(target, "uow_factory", target)


class DeleteStudentCommandService:
    """Delete a student and dependent facts in one repository transaction.

    Classic compatibility DTOs are refreshed by the caller after commit; no
    route coordinates secondary user/notebook transactions anymore.
    """

    def __init__(self, target) -> None:
        self.uow_factory = _factory(target)

    def execute(self, student_id: str, *, actor_id: str | None = None) -> dict[str, Any]:
        sid = (student_id or "").strip()
        if not sid:
            raise NotFoundError("student not found")
        with self.uow_factory() as uow:
            assert uow.repositories is not None
            repo = uow.repositories.classic
            if repo.get_student_option(sid) is None:
                raise NotFoundError("student not found")
            homework_rows = repo.list_homework(stu_id=sid)
            defect_rows = repo.list_defects(stu_id=sid)
            for row in homework_rows:
                repo.delete_homework(row.id)
            for row in defect_rows:
                repo.delete_defect(row.id)
            deleted = repo.delete_student(sid)
            if not deleted:
                raise NotFoundError("student not found")
            unlinked = uow.repositories.auth.unlink_student(sid)
            notebook_count = uow.repositories.wrong_notebook.mark_orphaned([sid])
            media_rows = uow.repositories.media.list_for_scope("student", sid)
            for media in media_rows:
                uow.repositories.media.soft_delete(media["id"])
            uow.repositories.audit.record(
                actor_id=actor_id,
                action="STUDENT_DELETED",
                entity_type="student",
                entity_id=sid,
                after={
                    "homeworks_deleted": len(homework_rows),
                    "defects_deleted": len(defect_rows),
                    "parent_links_removed": unlinked,
                    "wrong_notebook_rows_deleted": notebook_count,
                    "media_soft_deleted": len(media_rows),
                },
            )
            uow.commit()
            return {
                "student_id": sid,
                "homeworks_deleted": len(homework_rows),
                "defects_deleted": len(defect_rows),
                "parent_links_removed": unlinked,
                "wrong_notebook_rows_deleted": notebook_count,
                "media_soft_deleted": len(media_rows),
            }

