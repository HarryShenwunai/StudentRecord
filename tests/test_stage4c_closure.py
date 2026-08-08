"""Stage 4C closure checks for runtime gates, media safety and Vision bytes."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json

import pytest

from application.errors import ConflictError, ForbiddenError
from application.services.capability_service import (
    FeatureAvailabilityQueryService,
    FeatureGroupConfigCommandService,
    FeatureReadinessCommandService,
)
from application.services.media_service import (
    ManualMediaReviewCommandService,
    MediaRetentionCleanupCommandService,
    PrivateMediaCommandService,
    PrivateMediaQueryService,
)
from application.services.vision_service import ConfiguredVisionBytesAdapter
from application.services.worker_heartbeat_service import WorkerHeartbeatService
from infrastructure.object_storage import LocalPrivateStorage, ObjectStorageError
from infrastructure.persistence.orm_models import PrivateMediaObject
from web_app import create_app


PNG = b"\x89PNG\r\n\x1a\n" + b"x" * 32


def test_media_query_expiry_is_read_only_and_cleanup_is_explicit(tmp_path):
    app = create_app(database_url="memory://")
    backend = app.config["DB_BACKEND"]
    user = backend.get_user_by_username("admin")
    storage = LocalPrivateStorage(tmp_path / "private")
    media = PrivateMediaCommandService(backend, storage=storage).store_image(
        owner_id=user.id, scope="user", scope_id=None, data=PNG, mime_type="image/png",
    )
    with backend.uow_factory() as uow:
        row = uow.session.get(PrivateMediaObject, media["id"])
        row.retention_until = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
        uow.commit()
    assert PrivateMediaQueryService(backend, storage=storage).metadata(media["id"]) is None
    with backend.uow_factory() as uow:
        assert uow.repositories.media.get(media["id"])["status"] == "ACTIVE"
        uow.rollback()
    assert MediaRetentionCleanupCommandService(backend, storage=storage).cleanup_expired() == 1
    with pytest.raises(ObjectStorageError):
        storage.read_bytes(media["object_key"])


def test_manual_review_owner_authorization_is_application_owned(tmp_path):
    app = create_app(database_url="memory://")
    backend = app.config["DB_BACKEND"]
    user = backend.get_user_by_username("admin")
    storage = LocalPrivateStorage(tmp_path / "private")
    service = ManualMediaReviewCommandService(backend, storage=storage)
    draft = service.create_notebook_draft(
        owner_id=user.id, student_id="s1", data=PNG, mime_type="image/png", filename="page.png",
    )
    with pytest.raises(ForbiddenError):
        service.update_draft(draft["id"], actor_id="other-teacher", markdown="nope")


def test_configured_vision_adapter_sends_bytes_data_url_only():
    app = create_app(database_url="memory://")
    backend = app.config["DB_BACKEND"]
    backend.set_setting("photo_grade.api_base_url", "https://vision.example/v1")
    backend.set_setting("photo_grade.api_model", "beta-v1")
    backend.set_setting("photo_grade.api_key", "secret")

    class Response:
        status_code = 200

        def json(self):
            return {"choices": [{"message": {"content": "# 建议\n\n复核"}}]}

    class Client:
        def __init__(self):
            self.payload = None

        def post(self, endpoint, *, headers, json):
            self.payload = json
            assert endpoint.endswith("/chat/completions")
            assert headers["Authorization"] == "Bearer secret"
            return Response()

        def close(self):
            return None

    client = Client()
    text = ConfiguredVisionBytesAdapter(backend, client=client).transcribe_from_image_bytes(PNG, mime_type="image/png")
    assert "复核" in text
    encoded = json.dumps(client.payload, ensure_ascii=False)
    assert "file://" not in encoded and "private-media" not in encoded
    assert "data:image/png;base64," in encoded


def test_feature_group_uses_persisted_readiness_and_worker_heartbeat():
    app = create_app(database_url="memory://")
    backend = app.config["DB_BACKEND"]
    initial = FeatureAvailabilityQueryService(backend).get("assessment_mastery")
    assert initial["available"] is False
    admin = backend.get_user_by_username("admin")
    FeatureReadinessCommandService(backend).install_builtin_policy_model(actor_id=admin.id)
    WorkerHeartbeatService(backend.uow_factory).touch("mastery", "it-stage4c", "test")
    row = FeatureGroupConfigCommandService(backend).set_group(
        "assessment_mastery", enabled=True, actor_id=admin.id,
    )
    assert row["enabled"] is True
    assert FeatureAvailabilityQueryService(backend).get("assessment_mastery")["available"] is True


def test_wrong_notebook_heartbeat_cannot_satisfy_mastery_readiness():
    app = create_app(database_url="memory://")
    backend = app.config["DB_BACKEND"]
    admin = backend.get_user_by_username("admin")
    FeatureReadinessCommandService(backend).install_builtin_policy_model(actor_id=admin.id)
    WorkerHeartbeatService(backend.uow_factory).touch("wrong_notebook", "wn-only", "test")
    with pytest.raises(ConflictError):
        FeatureGroupConfigCommandService(backend).set_group(
            "assessment_mastery", enabled=True, actor_id=admin.id,
        )
    WorkerHeartbeatService(backend.uow_factory).touch("mastery", "mastery-stage4d", "test")
    FeatureGroupConfigCommandService(backend).set_group(
        "assessment_mastery", enabled=True, actor_id=admin.id,
    )
    assert FeatureAvailabilityQueryService(backend).get("assessment_mastery")["available"] is True


@pytest.mark.parametrize("status", ["QUEUED", "RUNNING", "FAILED_RETRYABLE", "DEAD_LETTER"])
def test_parent_processing_state_precedes_pending_teacher_review(status):
    app = create_app(database_url="memory://")
    backend = app.config["DB_BACKEND"]
    from application.services.parent_workspace_service import ParentWorkspaceQueryService

    service = ParentWorkspaceQueryService(backend, classic_data=backend.load_app_data(), backend=backend)
    service._classic_student = lambda _student_id: {"id": "s", "name": "学生", "grade": ""}
    service._recent_work = lambda _student_id: []
    service._ability = lambda _student_id: []
    service._wrong_notebook = lambda _student_id: []
    service.diagnoses.list = lambda **_kwargs: [{"id": "d", "status": "PENDING_REVIEW"}]
    service.diagnoses.parent_projection = lambda _student_id: []
    service.interventions.list = lambda **_kwargs: []
    service._evidence = lambda _student_id: ([], {"status": status, "copy": "处理暂时延迟，教师端已收到提醒", "calculated_at": None, "has_new_evidence_processing": True})
    workspace = service.get("s")
    assert workspace.processing_status == status
    assert workspace.processing_copy == "处理暂时延迟，教师端已收到提醒"


def test_parent_waiting_review_only_overrides_stable_state():
    app = create_app(database_url="memory://")
    backend = app.config["DB_BACKEND"]
    from application.services.parent_workspace_service import ParentWorkspaceQueryService

    service = ParentWorkspaceQueryService(backend, classic_data=backend.load_app_data(), backend=backend)
    service._classic_student = lambda _student_id: {"id": "s", "name": "学生", "grade": ""}
    service._recent_work = lambda _student_id: []
    service._ability = lambda _student_id: []
    service._wrong_notebook = lambda _student_id: []
    service.diagnoses.list = lambda **_kwargs: [{"id": "d", "status": "PENDING_REVIEW"}]
    service.diagnoses.parent_projection = lambda _student_id: []
    service.interventions.list = lambda **_kwargs: []
    service._evidence = lambda _student_id: ([], {"status": "READY", "copy": None, "calculated_at": None, "has_new_evidence_processing": False})
    workspace = service.get("s")
    assert workspace.processing_status == "WAITING_TEACHER_CONFIRMATION"
