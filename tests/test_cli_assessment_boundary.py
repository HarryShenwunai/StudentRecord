"""CLI assessment commands stay on the application/write boundary."""

from __future__ import annotations

from models import AppData, KnowledgePoint, Student
from infrastructure.persistence.orm_models import CurriculumVersion


def test_cli_assessment_writes_queue_without_inline_mastery(monkeypatch):
    import main
    from infrastructure.persistence.sqlalchemy_assessment_store import SqlAlchemyAssessmentStore

    store = SqlAlchemyAssessmentStore("memory://")
    with store._uow() as uow:
        uow.repositories.classic.upsert_student(Student("S-CLI", "CLI Student", "2026-01-01"))
        uow.repositories.classic.upsert_knowledge_point(KnowledgePoint("KP-CLI", "CLI KP"))
        uow.session.add(CurriculumVersion(id="legacy-v1", name="Legacy", version="legacy-v1", status="ACTIVE"))
        uow.commit()
    data = AppData(
        students=[Student("S-CLI", "CLI Student", "2026-01-01")],
        knowledge_points=[KnowledgePoint("KP-CLI", "CLI KP")],
    )
    output: list[str] = []
    monkeypatch.setattr(main, "DATA", data)
    monkeypatch.setattr(main, "BACKEND", store)
    monkeypatch.setattr(main, "build_assessment_store", lambda _url=None, *, backend=None: store)
    monkeypatch.setattr(main, "prompt", lambda _message: "1")
    monkeypatch.setattr(main, "print_ok", output.append)
    monkeypatch.setenv("ASSESSMENT_V2_ENABLED", "1")
    monkeypatch.setenv("MASTERY_SHADOW_ENABLED", "1")
    monkeypatch.setenv("EVIDENCE_VIEW_ENABLED", "1")

    main.handle_assessment_evidence()

    assert output == ["作答已保存；证据已进入计算队列"]
    assert store.outbox
    assert all(event.get("status") == "QUEUED" for event in store.outbox.values())
    assert not store.mastery_snapshots
    store.close()
