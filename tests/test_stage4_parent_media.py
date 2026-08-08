"""Focused acceptance checks for the parent read model and private media port."""

from __future__ import annotations

import pytest

from application.errors import ConflictError
from application.services.capability_service import (
    CAPABILITY_MEDIA,
    CapabilityPreferenceCommandService,
    FeatureGroupConfigCommandService,
)
from application.services.media_service import (
    ManualMediaReviewCommandService,
    PrivateMediaCommandService,
    PrivateMediaQueryService,
)
from infrastructure.object_storage import LocalPrivateStorage, ObjectStorageError
from models import AppData, Student
from application.services.parent_workspace_service import ParentWorkspaceQueryService
from web_app import create_app


PNG = b"\x89PNG\r\n\x1a\n" + b"x" * 32


def test_local_private_storage_round_trip_and_path_guard(tmp_path):
    storage = LocalPrivateStorage(tmp_path)
    stored = storage.put_bytes(PNG, mime_type="image/png", retention_days=2)
    assert stored.object_key.startswith("private/")
    assert storage.read_bytes(stored.object_key) == PNG
    with pytest.raises(ObjectStorageError):
        storage.read_bytes("../outside.png")
    with pytest.raises(ObjectStorageError):
        storage.put_bytes(b"not-an-image", mime_type="image/png")
    storage.delete(stored.object_key)
    with pytest.raises(ObjectStorageError):
        storage.read_bytes(stored.object_key)


def test_capability_choice_and_media_metadata_use_uow():
    app = create_app(database_url="memory://")
    backend = app.config["DB_BACKEND"]
    user = backend.get_user_by_username("admin")
    assert user is not None
    pref = CapabilityPreferenceCommandService(backend).choose(user.id, CAPABILITY_MEDIA, "local")
    assert pref["choice"] == "local"
    storage = LocalPrivateStorage()
    media = PrivateMediaCommandService(backend, storage=storage).store_image(
        owner_id=user.id, scope="user", scope_id=None, data=PNG, mime_type="image/png"
    )
    row, data = PrivateMediaQueryService(backend, storage=storage).get(media["id"], owner_id=user.id)
    assert row["backend"] == "local" and data == PNG
    PrivateMediaCommandService(backend, storage=storage).soft_delete(media["id"], owner_id=user.id)
    assert PrivateMediaQueryService(backend, storage=storage).metadata(media["id"]) is None


def test_feature_group_dependency_gate_and_parent_scope(tmp_path):
    app = create_app(database_url="memory://", data_path=str(tmp_path / "data.json"))
    app.config["TESTING"] = True
    backend = app.config["DB_BACKEND"]
    auth = app.config["AUTH_SERVICE"]
    app.config["APP_DATA"].students.append(type("Student", (), {"id": "P-S1", "name": "One", "grade": "G1"})())
    # Persisting a dynamically shaped student is not required for the parent
    # read view; the linked scope is supplied by the user record.
    ok, parent, _ = auth.create_user("pstage4", "Parent123", "parent", linked_student_ids=["P-S1"])
    assert ok and parent is not None
    with pytest.raises(ConflictError):
        FeatureGroupConfigCommandService(backend).set_group("ability_profile", enabled=True, actor_id="admin")
    FeatureGroupConfigCommandService(backend).set_group("parent_workspace", enabled=True, actor_id="admin")
    client = app.test_client()
    client.post("/login", data={"username": "pstage4", "password": "Parent123"})
    response = client.get("/parent")
    assert response.status_code == 200
    assert response.headers["Cache-Control"].startswith("no-store")
    assert client.get("/parent/children/OTHER").status_code == 404


def test_manual_media_draft_confirm_is_two_step_and_parent_safe(tmp_path):
    app = create_app(database_url="memory://")
    backend = app.config["DB_BACKEND"]
    user = backend.get_user_by_username("admin")
    assert user is not None
    data = backend.load_app_data()
    data.students.append(Student(id="manual-s1", name="Manual child", create_time="2026-01-01"))
    backend.save_app_data(data)
    storage = LocalPrivateStorage(tmp_path / "private")
    service = ManualMediaReviewCommandService(backend, storage=storage)
    draft = service.create_photo_draft(
        owner_id=user.id, student_id="manual-s1", data=PNG, mime_type="image/png",
        date="2026-02-01", module_name="Fractions", correct=3, wrong=1, total=4,
        notes="teacher note",
    )
    assert draft["status"] == "PENDING_REVIEW"
    with backend.uow_factory() as uow:
        assert uow.repositories.classic.list_homework(stu_id="manual-s1") == []
        uow.rollback()
    confirmed = service.confirm(draft["id"], reviewer_id=user.id)
    assert confirmed["status"] == "CONFIRMED"
    with backend.uow_factory() as uow:
        assert len(uow.repositories.classic.list_homework(stu_id="manual-s1")) == 1
        assert uow.repositories.manual_reviews.get(draft["id"])["ai_markdown"] is None
        uow.rollback()


def test_manual_reject_and_ai_suggestion_remain_pending(tmp_path):
    app = create_app(database_url="memory://")
    backend = app.config["DB_BACKEND"]
    user = backend.get_user_by_username("admin")
    assert user is not None
    data = backend.load_app_data()
    data.students.append(Student(id="manual-s2", name="Manual child", create_time="2026-01-01"))
    backend.save_app_data(data)
    service = ManualMediaReviewCommandService(
        backend, storage=LocalPrivateStorage(tmp_path / "private")
    )
    draft = service.create_notebook_draft(
        owner_id=user.id, student_id="manual-s2", data=PNG, mime_type="image/png",
        filename="page.png", markdown="教师草稿",
    )

    class FakeVision:
        def transcribe_from_image_bytes(self, data, *, mime_type):
            assert data == PNG and mime_type == "image/png"
            return "AI 建议（待复核）"

    pending = service.request_ai_suggestion(draft["id"], actor_id=user.id, vision_port=FakeVision())
    assert pending["ai_status"] == "PENDING_REVIEW"
    assert pending["ai_markdown"] == "AI 建议（待复核）"
    # Rejected drafts never enter the parent projection.
    rejected = service.reject(draft["id"], reviewer_id=user.id, reason="请补充说明")
    assert rejected["status"] == "REJECTED"
    workspace = ParentWorkspaceQueryService(backend, classic_data=backend.load_app_data()).get("manual-s2")
    assert workspace.wrong_notebook == []
