"""Web + application acceptance for evidence analysis first slice."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from application.services.assessment_service import AssessmentService
from application.services.legacy_migration import migrate_legacy_homework
from application.services.mastery_service import (
    parent_evidence_report,
    rebuild_student_knowledge,
    teacher_evidence_report,
)
from application.services.outbox_service import OutboxService
from infrastructure.persistence.memory_assessment_store import MemoryAssessmentStore
from models import HomeWorkRecord, KnowledgePoint, Student
from web_app import create_app


@pytest.fixture()
def flags_on(monkeypatch):
    monkeypatch.setenv("ASSESSMENT_V2_ENABLED", "1")
    monkeypatch.setenv("MASTERY_SHADOW_ENABLED", "1")
    monkeypatch.setenv("EVIDENCE_VIEW_ENABLED", "1")


@pytest.fixture()
def app(tmp_path, flags_on):
    data_file = tmp_path / "data.json"
    data_file.write_text(
        '{"students":[],"homeworks":[],"defects":[],"knowledge_points":[]}',
        encoding="utf-8",
    )
    application = create_app(data_path=str(data_file), database_url="memory://")
    application.config["TESTING"] = True
    return application


@pytest.fixture()
def client(app):
    return app.test_client()


def _login(client, username="admin", password="Admin123!"):
    return client.post(
        "/login",
        data={"username": username, "password": password},
        follow_redirects=True,
    )


def test_assessments_404_when_flag_off(tmp_path, monkeypatch):
    monkeypatch.setenv("ASSESSMENT_V2_ENABLED", "0")
    data_file = tmp_path / "data.json"
    data_file.write_text(
        '{"students":[],"homeworks":[],"defects":[],"knowledge_points":[]}',
        encoding="utf-8",
    )
    app = create_app(data_path=str(data_file), database_url="memory://")
    app.config["TESTING"] = True
    client = app.test_client()
    _login(client)
    assert client.get("/assessments").status_code == 404


def test_teacher_assessment_flow_and_evidence_tab(client, app):
    _login(client)
    # seed student via service layer on APP_DATA
    data = app.config["APP_DATA"]
    data.students.append(
        Student(id="S1", name="甲同学", create_time="", comment="", created_by="admin")
    )
    store = app.config["ASSESSMENT_STORE"]
    with app.config["DB_BACKEND"].uow_factory() as uow:
        uow.repositories.classic.upsert_student(
            Student(id="S1", name="甲同学", create_time="", comment="", created_by="admin")
        )
        uow.repositories.classic.upsert_knowledge_point(
            KnowledgePoint(id="kp-add", name="加法")
        )
        uow.commit()
    svc = AssessmentService(store)
    assessment = svc.create_assessment(
        "单元测",
        [
            {
                "prompt": "1+1",
                "max_score": 1.0,
                "kp_mappings": [{"kp_id": "kp-add", "weight": 1.0}],
            }
        ],
        "legacy-v1",
        teacher_id="admin",
    )
    day1 = datetime(2026, 1, 1, tzinfo=timezone.utc)
    day2 = datetime(2026, 1, 8, tzinfo=timezone.utc)
    a1 = svc.submit_attempt(assessment["id"], "S1", day1, "INDEPENDENT")
    svc.mark_response(
        a1["id"], assessment["item_ids"][0], 0.2, 1.0, "TEACHER_CONFIRMED", 0, None, "admin"
    )
    # second item for distinct_item_count
    assessment2 = svc.create_assessment(
        "单元测2",
        [
            {
                "prompt": "2+2",
                "max_score": 1.0,
                "kp_mappings": [{"kp_id": "kp-add", "weight": 1.0}],
            }
        ],
        "legacy-v1",
        teacher_id="admin",
    )
    a2 = svc.submit_attempt(assessment2["id"], "S1", day2, "INDEPENDENT")
    svc.mark_response(
        a2["id"],
        assessment2["item_ids"][0],
        0.3,
        1.0,
        "TEACHER_CONFIRMED",
        0,
        None,
        "admin",
    )
    outbox = OutboxService(store)
    for event in store.claim_events(10, "t", 60):
        outbox.process_one(event, "t")

    resp = client.get("/assessments")
    assert resp.status_code == 200
    assert "题目级作业".encode("utf-8") in resp.data or b"Item" in resp.data

    classic = client.get("/summary?name=甲同学&analysis_version=classic")
    assert classic.status_code == 200
    assert b"summary-block" in classic.data or "个体指标".encode("utf-8") in classic.data

    evidence = client.get("/summary?name=甲同学&analysis_version=evidence")
    assert evidence.status_code == 200
    body = evidence.data.decode("utf-8")
    assert "证据" in body or "Evidence" in body
    # insufficient evidence must not be framed as weakness-only without the chip
    assert "INSUFFICIENT_EVIDENCE" in body or "证据不足" in body or "Insufficient" in body


def test_parent_scope_blocks_other_students(client, app):
    auth = app.config["AUTH_SERVICE"]
    ok, parent, msg = auth.create_user(
        "parent_ev",
        "Parent123",
        "parent",
        linked_student_ids=["S1"],
    )
    assert ok, msg
    data = app.config["APP_DATA"]
    data.students.extend(
        [
            Student(id="S1", name="甲同学", create_time="", comment="", created_by="admin"),
            Student(id="S2", name="乙同学", create_time="", comment="", created_by="admin"),
        ]
    )
    _login(client, "parent_ev", "Parent123")
    ok_resp = client.get("/summary?name=甲同学&analysis_version=evidence")
    assert ok_resp.status_code == 200
    assert "no-store" in (ok_resp.headers.get("Cache-Control") or "")
    blocked = client.get("/summary?name=乙同学&analysis_version=evidence")
    assert blocked.status_code == 200
    text = blocked.get_data(as_text=True)
    assert "乙同学（学号 S2）" not in text
    assert parent is not None


def test_parent_dto_omits_weights():
    store = MemoryAssessmentStore()
    svc = AssessmentService(store)
    assessment = svc.create_assessment(
        "t",
        [{"prompt": "p", "max_score": 1.0, "kp_mappings": [{"kp_id": "k1", "weight": 1.0}]}],
        "legacy-v1",
        "t",
    )
    attempt = svc.submit_attempt(
        assessment["id"], "S1", datetime.now(timezone.utc), "INDEPENDENT"
    )
    svc.mark_response(
        attempt["id"], assessment["item_ids"][0], 1.0, 1.0, "TEACHER_CONFIRMED", 0, None, "t"
    )
    OutboxService(store).process_one(store.claim_events(1, "w", 30)[0], "w")
    report = parent_evidence_report("S1", store)
    blob = str(report)
    assert "mapping_weight" not in blob
    assert "validity_weight" not in blob
    assert "context_weight" not in blob
    teacher = teacher_evidence_report("S1", store)
    assert teacher["snapshots"]
    assert "effective_evidence_weight" in teacher["snapshots"][0]


def test_legacy_migrate_idempotent_and_reconcile():
    store = MemoryAssessmentStore()
    hw = HomeWorkRecord(
        id="H1",
        stu_id="S1",
        date="2026-01-02",
        content="练习",
        accuracy=0.8,
        performance="",
        module_name="加法",
    )
    curriculum = {"id": "legacy-v1", "knowledge_points": {"加法": "kp-add"}}
    a1 = migrate_legacy_homework(hw, curriculum, store)
    a2 = migrate_legacy_homework(hw, curriculum, store)
    assert a1["id"] == a2["id"]
    assert len(store.migration_map) == 1
    assert len(store.responses) == 1
    response = next(iter(store.responses.values()))
    assert response["evidence_granularity"] == "ASSESSMENT_SUMMARY"
    assert abs(response["score"] - 0.8) < 1e-9


def test_outbox_idempotent_process():
    store = MemoryAssessmentStore()
    svc = AssessmentService(store)
    assessment = svc.create_assessment(
        "t",
        [{"prompt": "p", "max_score": 1.0, "kp_mappings": [{"kp_id": "k1", "weight": 1.0}]}],
        "legacy-v1",
        "t",
    )
    day = datetime.now(timezone.utc)
    attempt = svc.submit_attempt(assessment["id"], "S1", day, "INDEPENDENT")
    svc.mark_response(
        attempt["id"], assessment["item_ids"][0], 1.0, 1.0, "TEACHER_CONFIRMED", 0, None, "t"
    )
    outbox = OutboxService(store)
    events = store.claim_events(5, "w1", 30)
    assert events
    assert outbox.process_one(events[0], "w1") is True
    # second claim should not re-get processed event
    again = store.claim_events(5, "w2", 30)
    assert again == []
    snap1, _ = rebuild_student_knowledge("S1", "k1", day, store)
    snap2, run2 = rebuild_student_knowledge("S1", "k1", day, store)
    assert snap1["mastery_mean"] == snap2["mastery_mean"]
    assert run2["idempotency_key"]


def test_insufficient_not_listed_as_needs_support():
    store = MemoryAssessmentStore()
    store.mastery_snapshots[("S1", "k-weakish")] = {
        "status": "INSUFFICIENT_EVIDENCE",
        "mastery_mean": 0.1,
        "calculated_at": datetime.now(timezone.utc),
    }
    store.mastery_snapshots[("S1", "k-support")] = {
        "status": "NEEDS_SUPPORT",
        "mastery_mean": 0.2,
        "calculated_at": datetime.now(timezone.utc),
    }
    report = parent_evidence_report("S1", store)
    assert all(r["status"] != "INSUFFICIENT_EVIDENCE" for r in report["needs_support"])
    assert any(r["status"] == "INSUFFICIENT_EVIDENCE" for r in report["insufficient"])


def test_mastery_rate_label_i18n():
    from i18n.messages import MESSAGES

    assert MESSAGES["zh"]["summary.mastery"] == "教师标记完成率"
    assert "completion" in MESSAGES["en"]["summary.mastery"].lower() or "marked" in MESSAGES["en"]["summary.mastery"].lower()


def test_no_dual_write_on_autosave(tmp_path, monkeypatch):
    monkeypatch.setenv("ASSESSMENT_V2_ENABLED", "0")
    data_file = tmp_path / "data.json"
    data_file.write_text(
        '{"students":[],"homeworks":[],"defects":[],"knowledge_points":[]}',
        encoding="utf-8",
    )
    app = create_app(data_path=str(data_file), database_url="memory://")
    app.config["TESTING"] = True
    before = data_file.read_text(encoding="utf-8")
    client = app.test_client()
    _login(client)
    client.post(
        "/students",
        data={"id": "SX", "name": "新同学", "comment": ""},
        follow_redirects=True,
    )
    # With DB backend, JSON path must not be continuously rewritten by dual_write.
    after = data_file.read_text(encoding="utf-8")
    assert after == before or "SX" not in after
