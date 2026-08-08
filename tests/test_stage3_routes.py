"""Permission and JSON smoke tests for Stage 3 HTTP adapters."""

from __future__ import annotations

from auth.service import DEFAULT_ADMIN_PASSWORD, DEFAULT_ADMIN_USERNAME
from application.services.diagnosis_service import DiagnosisReviewCommandService
from application.services.intervention_service import InterventionCommandService
from models import Student, KnowledgePoint
from web_app import create_app


def _admin_client(tmp_path):
    app = create_app(data_path=str(tmp_path / "data.json"), database_url="memory://")
    app.config["TESTING"] = True
    with app.config["DB_BACKEND"]._uow() as uow:
        assert uow.repositories is not None
        uow.repositories.classic.upsert_student(Student(id="s1", name="Test student", create_time=""))
        uow.repositories.classic.upsert_knowledge_point(KnowledgePoint(id="kp1", name="Fractions"))
        uow.commit()
    client = app.test_client()
    response = client.post(
        "/login", data={"username": DEFAULT_ADMIN_USERNAME, "password": DEFAULT_ADMIN_PASSWORD},
        follow_redirects=True,
    )
    assert response.status_code == 200
    return app, client


def test_diagnosis_and_intervention_json_routes(tmp_path):
    app, client = _admin_client(tmp_path)
    store = app.config["ASSESSMENT_STORE"]
    observation = DiagnosisReviewCommandService(store).record_observation({
        "student_id": "s1", "observation_date": "2026-01-01", "observation_type": "ERROR",
    }, actor_id="admin")
    diagnosis = DiagnosisReviewCommandService(store).create_pending_diagnosis(
        observation["id"], "MISCONCEPTION", concept="fractions", actor_id="admin"
    )
    detail = client.get(f"/diagnoses/{diagnosis['id']}", headers={"Accept": "application/json"})
    assert detail.status_code == 200
    assert detail.get_json()["status"] == "PENDING_REVIEW"
    confirmed = client.post(
        f"/diagnoses/{diagnosis['id']}/confirm", json={}, headers={"Accept": "application/json"}
    )
    assert confirmed.status_code == 200
    assert confirmed.get_json()["status"] == "CONFIRMED"
    created = client.post(
        "/interventions", json={"student_id": "s1", "plan": "practice"},
        headers={"Accept": "application/json"},
    )
    assert created.status_code == 200
    intervention_id = created.get_json()["id"]
    listed = client.get("/interventions?student_id=s1", headers={"Accept": "application/json"})
    assert listed.status_code == 200 and listed.get_json()["interventions"][0]["id"] == intervention_id
