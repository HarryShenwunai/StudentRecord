"""Repository for the classic student/homework/defect/catalog tables."""

from __future__ import annotations

from typing import Iterable

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from infrastructure.persistence.orm_models import Defect, Homework, KnowledgePoint, Student


class ClassicRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def replace_app_data(self, data) -> None:
        """Explicit import/restore operation with deterministic upsert/delete."""
        self.sync_app_data(data, delete_missing=True)

    def sync_app_data(self, data, *, delete_missing: bool = False) -> None:
        """Persist domain rows using per-aggregate upsert/delete methods.

        Web/CLI mutation paths use ``delete_missing=False`` and issue explicit
        deletes from their services.  ``delete_missing=True`` is reserved for
        an explicit JSON import/restore where the supplied snapshot is the
        complete source of truth.
        """
        for row in data.students:
            self.upsert_student(row)
        for row in data.homeworks:
            self.upsert_homework(row)
        for row in data.defects:
            self.upsert_defect(row)
        for row in data.knowledge_points:
            self.upsert_knowledge_point(row)
        if delete_missing:
            self._delete_missing(Student, {row.id for row in data.students})
            self._delete_missing(Homework, {row.id for row in data.homeworks})
            self._delete_missing(Defect, {row.id for row in data.defects})
            self._delete_missing(KnowledgePoint, {row.id for row in data.knowledge_points})

    def upsert_student(self, row) -> Student:
        return self._upsert(Student, row.id, {
            "name": row.name, "create_time": row.create_time or "", "comment": row.comment or "",
            "created_by": row.created_by or "", "grade": row.grade or "", "birth_date": row.birth_date or "",
            "gender": row.gender or "",
        })

    def upsert_homework(self, row) -> Homework:
        return self._upsert(Homework, row.id, {
            "stu_id": row.stu_id, "date": row.date or "", "content": row.content or "",
            "accuracy": float(row.accuracy), "performance": row.performance or "", "module_name": row.module_name or "",
        })

    def upsert_defect(self, row) -> Defect:
        return self._upsert(Defect, row.id, {
            "stu_id": row.stu_id, "module_name": row.module_name or "", "reason": row.reason or "",
            "freq": int(row.freq), "suggestion": row.suggestion or "", "progress": row.progress or "Not started",
        })

    def upsert_knowledge_point(self, row) -> KnowledgePoint:
        return self._upsert(KnowledgePoint, row.id, {
            "name": row.name, "category": row.category or "", "note": row.note or "",
            "create_time": row.create_time or "", "parent_id": row.parent_id or "",
        })

    def delete_student(self, student_id: str) -> bool:
        return self._delete(Student, student_id)

    def delete_homework(self, homework_id: str) -> bool:
        return self._delete(Homework, homework_id)

    def delete_defect(self, defect_id: str) -> bool:
        return self._delete(Defect, defect_id)

    def delete_knowledge_point(self, knowledge_point_id: str) -> bool:
        return self._delete(KnowledgePoint, knowledge_point_id)

    def list_students(self) -> list[Student]:
        return list(self.session.scalars(select(Student).order_by(Student.id)))

    def get_student_option(self, student_id: str) -> dict[str, str] | None:
        """Return a presentation-safe student option without leaking ORM rows."""
        row = self.session.get(Student, student_id)
        return {"id": row.id, "name": row.name} if row is not None else None

    def list_student_options(self) -> list[dict[str, str]]:
        return [
            {"id": row.id, "name": row.name}
            for row in self.session.scalars(select(Student).order_by(Student.name, Student.id))
        ]

    def list_homework(self, *, stu_id: str | None = None) -> list[Homework]:
        statement = select(Homework).order_by(Homework.date, Homework.id)
        if stu_id is not None:
            statement = statement.where(Homework.stu_id == stu_id)
        return list(self.session.scalars(statement))

    def list_defects(self, *, stu_id: str | None = None) -> list[Defect]:
        statement = select(Defect).order_by(Defect.id)
        if stu_id is not None:
            statement = statement.where(Defect.stu_id == stu_id)
        return list(self.session.scalars(statement))

    def list_knowledge_points(self) -> list[KnowledgePoint]:
        return list(self.session.scalars(select(KnowledgePoint).order_by(KnowledgePoint.id)))

    def get_knowledge_point_option(self, knowledge_point_id: str) -> dict[str, str] | None:
        row = self.session.get(KnowledgePoint, knowledge_point_id)
        return {"id": row.id, "name": row.name} if row is not None else None

    def list_knowledge_point_options(self) -> list[dict[str, str]]:
        return [
            {"id": row.id, "name": row.name}
            for row in self.session.scalars(select(KnowledgePoint).order_by(KnowledgePoint.name, KnowledgePoint.id))
        ]

    def load_app_data(self):
        from models import AppData, DefectModule, HomeWorkRecord, KnowledgePoint as KnowledgePointDTO, Student as StudentDTO

        return AppData(
            students=[
                StudentDTO(
                    id=row.id, name=row.name, create_time=row.create_time,
                    comment=row.comment, created_by=row.created_by, grade=row.grade,
                    birth_date=row.birth_date, gender=row.gender,
                )
                for row in self.session.scalars(select(Student).order_by(Student.id))
            ],
            homeworks=[
                HomeWorkRecord(
                    id=row.id, stu_id=row.stu_id, date=row.date, content=row.content,
                    accuracy=float(row.accuracy), performance=row.performance,
                    module_name=row.module_name,
                )
                for row in self.session.scalars(select(Homework).order_by(Homework.id))
            ],
            defects=[
                DefectModule(
                    id=row.id, stu_id=row.stu_id, module_name=row.module_name,
                    reason=row.reason, freq=int(row.freq), suggestion=row.suggestion,
                    progress=row.progress,
                )
                for row in self.session.scalars(select(Defect).order_by(Defect.id))
            ],
            knowledge_points=[
                KnowledgePointDTO(
                    id=row.id, name=row.name, category=row.category,
                    note=row.note, create_time=row.create_time, parent_id=row.parent_id,
                )
                for row in self.session.scalars(select(KnowledgePoint).order_by(KnowledgePoint.id))
            ],
        )

    def _upsert(self, model, row_id: str, values: dict):
        row = self.session.get(model, row_id)
        if row is None:
            row = model(id=row_id, **values)
            self.session.add(row)
        else:
            for key, value in values.items():
                setattr(row, key, value)
        return row

    def _delete(self, model, row_id: str) -> bool:
        result = self.session.execute(delete(model).where(model.id == row_id))
        return result.rowcount == 1

    def _delete_missing(self, model, ids: set[str]) -> None:
        if ids:
            self.session.execute(delete(model).where(~model.id.in_(ids)))
        else:
            self.session.execute(delete(model))
