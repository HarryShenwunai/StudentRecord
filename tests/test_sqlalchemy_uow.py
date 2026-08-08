"""Focused checks for the unified SQLAlchemy transaction boundary."""

from __future__ import annotations

from datetime import datetime, timezone

from application.services.assessment_service import AssessmentService
from application.services.outbox_service import OutboxService
from application.unit_of_work import SqlAlchemyUnitOfWork
from infrastructure.persistence.orm_models import Base, CurriculumVersion
from infrastructure.persistence.session import create_engine_from_url, get_session_factory
from infrastructure.persistence.sqlalchemy_assessment_store import SqlAlchemyAssessmentStore
from infrastructure.persistence.errors import SchemaNotReadyError


def test_uow_owns_session_and_repository_bundle():
    engine = create_engine_from_url("memory://")
    Base.metadata.create_all(engine)
    uow = SqlAlchemyUnitOfWork(get_session_factory(engine), engine=engine)
    with uow:
        assert uow.repositories is not None
        uow.session.add(CurriculumVersion(id="cv", name="cv", version="1", status="ACTIVE"))
    with uow:
        assert uow.repositories is not None
        assert uow.session.get(CurriculumVersion, "cv") is not None
        uow.rollback()
    uow.dispose()


def test_normalized_assessment_facts_survive_store_restart(tmp_path):
    url = f"sqlite+pysqlite:///{tmp_path / 'assessment.db'}"
    store = SqlAlchemyAssessmentStore(url)
    service = AssessmentService(store)
    assessment = service.create_assessment(
        "restart", [{"prompt": "p", "max_score": 1, "kp_mappings": [{"kp_id": "kp", "weight": 1}]}],
        "cv", "teacher",
    )
    attempt = service.submit_attempt(
        assessment["id"], "S1", datetime.now(timezone.utc), "INDEPENDENT"
    )
    service.mark_response(attempt["id"], assessment["item_ids"][0], 1, 1, "TEACHER_CONFIRMED", 0, None, "teacher")
    store.close()

    reopened = SqlAlchemyAssessmentStore(url)
    assert assessment["id"] in reopened.assessments
    assert assessment["item_ids"][0] in reopened.assessment_items
    assert attempt["id"] in reopened.attempts
    assert reopened.responses
    reopened.close()


def test_postgres_backend_path_never_calls_create_all(monkeypatch):
    """PG construction is readiness-only; migrations own all DDL."""
    import db.sqlalchemy_store as module

    engine = create_engine_from_url("memory://")
    monkeypatch.setattr(module, "create_engine_from_url", lambda _url: engine)
    monkeypatch.setattr(module, "missing_tables", lambda _engine: ())
    monkeypatch.setattr(module.SqlAlchemyBackend, "_load_orm_state", lambda self: None)
    monkeypatch.setattr(
        module.Base.metadata,
        "create_all",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("PG create_all")),
    )
    backend = module.SqlAlchemyBackend("postgresql://user:pass@db/app", create_schema=False)
    backend.close()


def test_factory_reports_missing_pg_migrations(monkeypatch):
    import db.factory as factory

    def fail(*_args, **_kwargs):
        raise SchemaNotReadyError(("assessments",), "postgresql://user:pass@db/app")

    monkeypatch.setattr(factory, "SqlAlchemyBackend", fail)
    backend, error = factory.try_create_backend("postgresql://user:pass@db/app")
    assert backend is None
    assert error is not None
    assert "Alembic" in error and "assessments" in error


def test_core_facts_restart_without_payload_bridge(tmp_path):
    url = f"sqlite+pysqlite:///{tmp_path / 'payload-delete.db'}"
    store = SqlAlchemyAssessmentStore(url)
    service = AssessmentService(store)
    assessment = service.create_assessment(
        "payload-delete",
        [{"prompt": "p", "max_score": 2, "kp_mappings": [{"kp_id": "kp", "weight": 1}]}],
        "cv", "teacher",
    )
    attempt = service.submit_attempt(
        assessment["id"], "S1", datetime.now(timezone.utc), "INDEPENDENT"
    )
    service.mark_response(
        attempt["id"], assessment["item_ids"][0], 1, 2, "TEACHER_CONFIRMED", 0,
        [{"criterion_code": "accuracy", "score": 1, "maximum_score": 2}], "teacher",
    )
    event = store.claim_events(1, "test", 30)[0]
    assert OutboxService(store).process_one(event, "test")
    engine = store._engine
    store.close()
    with engine.begin() as connection:
        connection.exec_driver_sql("DELETE FROM assessment_payloads")

    reopened = SqlAlchemyAssessmentStore(url)
    assert reopened.assessments and reopened.assessment_items and reopened.attempts
    assert reopened.responses and reopened.outbox
    response = next(iter(reopened.responses.values()))
    assert response.get("rubrics")
    assert reopened.mastery_snapshots
    snapshot = next(iter(reopened.mastery_snapshots.values()))
    assert snapshot.get("contributions")
    reopened.close()
