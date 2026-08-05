"""Acceptance tests for wrong-notebook: storage, API, AI, worker, frontend contract."""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from io import BytesIO
from typing import Any, Dict, List, Optional
from unittest.mock import MagicMock

import pytest

from auth.service import DEFAULT_ADMIN_PASSWORD, DEFAULT_ADMIN_USERNAME
from db.factory import create_backend
from models import AppData, Student
from services import object_storage_service, wrong_notebook_service
from services.object_storage_service import ObjectStorageError
from services.wrong_notebook_ai_service import render_safe_markdown, validate_markdown_output
from services.wrong_notebook_worker import (
    process_job,
    retry_delay_seconds,
    run_cleanup_batch,
)
from web_app import create_app


@pytest.fixture
def wn_env(monkeypatch):
    monkeypatch.setenv("WRONG_NOTEBOOK_ENABLED", "1")
    monkeypatch.setenv("R2_ENDPOINT_URL", "https://example.r2.cloudflarestorage.com")
    monkeypatch.setenv("R2_ACCESS_KEY_ID", "ak")
    monkeypatch.setenv("R2_SECRET_ACCESS_KEY", "sk")
    monkeypatch.setenv("R2_BUCKET", "wn-test")
    object_storage_service._reset_client_for_tests()
    yield
    object_storage_service._reset_client_for_tests()


@pytest.fixture
def client(tmp_path, wn_env, monkeypatch):
    data_file = str(tmp_path / "wn_web.json")
    app = create_app(data_path=data_file, database_url="memory://")
    app.config["TESTING"] = True
    with app.test_client() as c:
        login = c.post(
            "/login",
            data={
                "username": DEFAULT_ADMIN_USERNAME,
                "password": DEFAULT_ADMIN_PASSWORD,
            },
            follow_redirects=True,
        )
        assert login.status_code == 200
        # Seed a student for uploads.
        c.post(
            "/students",
            data={"action": "add", "stu_id": "S001", "name": "Alice", "comment": ""},
            follow_redirects=True,
        )
        yield c
    if os.path.exists(data_file):
        try:
            os.remove(data_file)
        except OSError:
            pass


def test_webp_magic_and_range_body_closed():
    assert object_storage_service.is_webp_magic(
        b"RIFF\x00\x00\x00\x00WEBP...."
    )
    assert not object_storage_service.is_webp_magic(b"not-webp")

    body = MagicMock()
    body.read.return_value = b"RIFF....WEBP...."
    client = MagicMock()
    client.get_object.return_value = {"Body": body}
    data = object_storage_service.read_object_prefix(
        "k.webp", client=client, max_bytes=12
    )
    assert data.startswith(b"RIFF")
    body.close.assert_called_once()


def test_presign_put_headers(wn_env):
    client = MagicMock()
    client.generate_presigned_url.return_value = "https://upload.example/put"
    put = object_storage_service.generate_presigned_put("k.webp", client=client)
    assert put.upload_url.startswith("https://")
    assert put.headers["Content-Type"] == "image/webp"
    assert put.headers["If-None-Match"] == "*"


def test_confirm_webp_rejects_bad_type(wn_env):
    client = MagicMock()
    client.head_object.return_value = {
        "ContentType": "image/png",
        "ContentLength": 100,
        "ETag": '"abc"',
    }
    with pytest.raises(ObjectStorageError) as exc:
        object_storage_service.confirm_webp_object(
            "k.webp", expected_bytes=100, client=client
        )
    assert exc.value.code == object_storage_service.ERR_INVALID_CONTENT_TYPE


def test_confirm_upload_idempotent_after_ai_progress():
    store = create_backend("memory://")
    store.create_wrong_notebook_upload(
        entry_id="wn-a",
        stu_id="S001",
        created_by="u1",
        client_request_id="aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
        object_key="wrong-notebook/2026/08/wn-a.webp",
        original_filename="a.jpg",
        image_bytes=1000,
    )
    store.confirm_wrong_notebook_upload("wn-a", success=True)
    claimed = store.claim_wrong_notebook_job("lease")
    assert claimed is not None
    store.complete_wrong_notebook_job(
        "wn-a",
        generation=1,
        lease_token="lease",
        ai_markdown="# 题目转录\n\nok",
        ai_model="m",
        prompt_version="wn-v1",
    )
    again = store.confirm_wrong_notebook_upload("wn-a", success=True)
    assert again is not None
    assert again.upload_status == "ready"
    assert again.ai_status == "done"


def test_confirm_service_keeps_issued_on_transient_storage():
    store = create_backend("memory://")
    store.create_wrong_notebook_upload(
        entry_id="wn-t",
        stu_id="S001",
        created_by="u1",
        client_request_id="bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb",
        object_key="wrong-notebook/2026/08/wn-t.webp",
        original_filename="t.jpg",
        image_bytes=1000,
    )

    class Boom:
        def head_object(self, **_kwargs):
            raise ObjectStorageError(
                object_storage_service.ERR_TEMPORARY, "timeout"
            )

    with pytest.raises(wrong_notebook_service.WrongNotebookError) as exc:
        wrong_notebook_service.confirm_upload(
            store, "wn-t", storage_client=Boom()
        )
    assert exc.value.status == 503
    entry = store.get_wrong_notebook_entry("wn-t")
    assert entry is not None
    assert entry.upload_status == "issued"
    assert entry.deleted_at is None


def test_cleanup_claim_blocks_confirm_resurrect():
    store = create_backend("memory://")
    store.create_wrong_notebook_upload(
        entry_id="wn-old",
        stu_id="S001",
        created_by="u1",
        client_request_id="cccccccc-cccc-cccc-cccc-cccccccccccc",
        object_key="wrong-notebook/2026/08/wn-old.webp",
        original_filename="old.jpg",
        image_bytes=1000,
    )
    stored = store._wrong_notebook["wn-old"]
    stored.created_at = datetime.now(timezone.utc) - timedelta(hours=48)
    claimed = store.claim_wrong_notebook_cleanup("cln")
    assert claimed is not None
    assert claimed.deleted_at is not None
    assert claimed.upload_status == "failed"
    blocked = store.confirm_wrong_notebook_upload("wn-old", success=True)
    assert blocked is None
    with pytest.raises(wrong_notebook_service.WrongNotebookError) as exc:
        wrong_notebook_service.confirm_upload(store, "wn-old")
    assert exc.value.status in (404, 409)


def test_cleanup_failure_backs_off():
    store = create_backend("memory://")
    store.create_wrong_notebook_upload(
        entry_id="wn-c",
        stu_id="S001",
        created_by="u1",
        client_request_id="dddddddd-dddd-dddd-dddd-dddddddddddd",
        object_key="wrong-notebook/2026/08/wn-c.webp",
        original_filename="c.jpg",
        image_bytes=1000,
    )
    store.soft_delete_wrong_notebook_entry("wn-c")
    claimed = store.claim_wrong_notebook_cleanup("cln2")
    assert claimed is not None
    assert store.finish_wrong_notebook_cleanup(
        "wn-c", success=False, lease_token="cln2", retry_delay_seconds=30
    )
    entry = store.get_wrong_notebook_entry("wn-c")
    assert entry is not None
    assert entry.object_delete_attempts == 1
    assert entry.cleanup_lease_token == ""
    assert entry.next_cleanup_at is not None
    assert entry.next_cleanup_at > datetime.now(timezone.utc)


def test_ai_complete_bumps_version_when_writing_markdown():
    store = create_backend("memory://")
    store.create_wrong_notebook_upload(
        entry_id="wn-v",
        stu_id="S001",
        created_by="u1",
        client_request_id="eeeeeeee-eeee-eeee-eeee-eeeeeeeeeeee",
        object_key="wrong-notebook/2026/08/wn-v.webp",
        original_filename="v.jpg",
        image_bytes=1000,
    )
    store.confirm_wrong_notebook_upload("wn-v", success=True)
    claimed = store.claim_wrong_notebook_job("lv")
    done = store.complete_wrong_notebook_job(
        "wn-v",
        generation=1,
        lease_token="lv",
        ai_markdown="# 题目转录\n\nbody",
        ai_model="m",
        prompt_version="wn-v1",
    )
    assert done is not None
    assert done.version == 2
    # Concurrent edit with stale version must 409.
    conflict = store.update_wrong_notebook_markdown(
        "wn-v", markdown="stale", version=1
    )
    assert conflict is None


def test_retry_delay_backoff_shape():
    d1 = retry_delay_seconds(1)
    d2 = retry_delay_seconds(2)
    assert 30 <= d1 <= 36
    assert 120 <= d2 <= 144


def test_validate_and_safe_render_markdown():
    ok, err, cleaned = validate_markdown_output("# 题目转录\n\n内容足够长一些")
    assert ok is True
    assert err == ""
    assert cleaned.startswith("# 题目转录")
    html = render_safe_markdown("# 题目转录\n\n<script>alert(1)</script>")
    assert "<script>" not in html.lower()


def test_list_and_status_light_omit_markdown_bodies():
    store = create_backend("memory://")
    store.create_wrong_notebook_upload(
        entry_id="wn-l",
        stu_id="S001",
        created_by="u1",
        client_request_id="ffffffff-ffff-ffff-ffff-ffffffffffff",
        object_key="wrong-notebook/2026/08/wn-l.webp",
        original_filename="l.jpg",
        image_bytes=1000,
    )
    store.confirm_wrong_notebook_upload("wn-l", success=True)
    claimed = store.claim_wrong_notebook_job("ll")
    store.complete_wrong_notebook_job(
        "wn-l",
        generation=1,
        lease_token="ll",
        ai_markdown="# 题目转录\n\nsecret body",
        ai_model="m",
        prompt_version="wn-v1",
    )
    listed = store.list_wrong_notebook_entries(light=True)
    assert listed and listed[0].markdown == ""
    assert listed[0].ai_markdown == ""
    statuses = store.get_wrong_notebook_statuses(["wn-l"])
    assert statuses and statuses[0].markdown == ""
    full = store.get_wrong_notebook_entry("wn-l")
    assert full is not None
    assert "secret body" in full.markdown
    assert store.count_wrong_notebook_entries() == 1


def test_worker_process_job_transient_storage_retryable():
    store = create_backend("memory://")
    store.create_wrong_notebook_upload(
        entry_id="wn-w",
        stu_id="S001",
        created_by="u1",
        client_request_id="12121212-1212-1212-1212-121212121212",
        object_key="wrong-notebook/2026/08/wn-w.webp",
        original_filename="w.jpg",
        image_bytes=1000,
    )
    store.confirm_wrong_notebook_upload("wn-w", success=True)
    claimed = store.claim_wrong_notebook_job("lw")
    assert claimed is not None

    class TransientStorage:
        def generate_presigned_url(self, *_a, **_k):
            raise ObjectStorageError(
                object_storage_service.ERR_TEMPORARY, "down"
            )

    # Monkeypatch via storage client path used inside process_job.
    from services import object_storage_service as oss

    def _boom(*_a, **_k):
        raise ObjectStorageError(oss.ERR_TEMPORARY, "down")

    orig = oss.generate_presigned_get
    oss.generate_presigned_get = _boom  # type: ignore[assignment]
    try:
        process_job(store, claimed, storage_client=None)
    finally:
        oss.generate_presigned_get = orig  # type: ignore[assignment]
    entry = store.get_wrong_notebook_entry("wn-w")
    assert entry is not None
    assert entry.ai_status == "pending"


def test_worker_cleanup_batch_uses_claim(monkeypatch):
    store = create_backend("memory://")
    store.create_wrong_notebook_upload(
        entry_id="wn-x",
        stu_id="S001",
        created_by="u1",
        client_request_id="13131313-1313-1313-1313-131313131313",
        object_key="wrong-notebook/2026/08/wn-x.webp",
        original_filename="x.jpg",
        image_bytes=1000,
    )
    store.soft_delete_wrong_notebook_entry("wn-x")

    class FakeStorage:
        def delete_object(self, *_a, **_k):
            return None

    from services import object_storage_service as oss

    orig = oss.delete_object
    oss.delete_object = lambda *a, **k: None  # type: ignore[assignment]
    try:
        n = run_cleanup_batch(store)
    finally:
        oss.delete_object = orig  # type: ignore[assignment]
    assert n == 1
    assert store.get_wrong_notebook_entry("wn-x") is None


def test_api_upload_issue_and_status(client, wn_env, monkeypatch):
    class FakePut:
        upload_url = "https://r2.example/put"
        headers = {"Content-Type": "image/webp", "If-None-Match": "*"}
        expires_at = datetime.now(timezone.utc) + timedelta(minutes=10)

    monkeypatch.setattr(
        object_storage_service,
        "generate_presigned_put",
        lambda *a, **k: FakePut(),
    )
    monkeypatch.setattr(object_storage_service, "is_configured", lambda: True)

    resp = client.post(
        "/api/wrong-notebook/uploads",
        json={
            "stu_id": "S001",
            "original_filename": "shot.jpg",
            "image_bytes": 12000,
            "image_width": 800,
            "image_height": 600,
            "client_request_id": "14141414-1414-1414-1414-141414141414",
        },
    )
    assert resp.status_code == 201
    payload = resp.get_json()
    assert payload["entry_id"]
    assert payload["upload_url"]
    # Idempotent re-issue with same client_request_id.
    again = client.post(
        "/api/wrong-notebook/uploads",
        json={
            "stu_id": "S001",
            "original_filename": "shot.jpg",
            "image_bytes": 12000,
            "image_width": 800,
            "image_height": 600,
            "client_request_id": "14141414-1414-1414-1414-141414141414",
        },
    )
    assert again.status_code == 201
    assert again.get_json()["entry_id"] == payload["entry_id"]

    status = client.get(
        "/api/wrong-notebook/status?ids=" + payload["entry_id"]
    )
    assert status.status_code == 200
    items = status.get_json()["items"]
    assert items and items[0]["id"] == payload["entry_id"]
    assert items[0]["ai_status"] == "waiting_upload"


def test_feature_flag_hides_nav_and_404s_routes(tmp_path, monkeypatch):
    monkeypatch.setenv("WRONG_NOTEBOOK_ENABLED", "0")
    data_file = str(tmp_path / "wn_off.json")
    app = create_app(data_path=data_file, database_url="memory://")
    app.config["TESTING"] = True
    with app.test_client() as c:
        c.post(
            "/login",
            data={
                "username": DEFAULT_ADMIN_USERNAME,
                "password": DEFAULT_ADMIN_PASSWORD,
            },
            follow_redirects=True,
        )
        home = c.get("/")
        assert home.status_code == 200
        html = home.data.decode("utf-8")
        assert 'href="/wrong-notebook"' not in html
        assert c.get("/wrong-notebook").status_code == 404


def test_frontend_contract_list_and_detail(client, wn_env, monkeypatch):
    class FakePut:
        upload_url = "https://r2.example/put"
        headers = {"Content-Type": "image/webp", "If-None-Match": "*"}
        expires_at = datetime.now(timezone.utc) + timedelta(minutes=10)

    monkeypatch.setattr(
        object_storage_service,
        "generate_presigned_put",
        lambda *a, **k: FakePut(),
    )
    monkeypatch.setattr(object_storage_service, "is_configured", lambda: True)

    page = client.get("/wrong-notebook")
    assert page.status_code == 200
    html = page.data.decode("utf-8")
    assert 'id="wn-config"' in html
    assert "data-wn-upload" in html
    assert "data-wn-files" in html
    assert "data-wn-student" in html
    assert "data-wn-queue" in html
    assert "data-wn-tbody" in html
    assert "data-wn-live" in html
    assert "wrong_notebook.js" in html
    assert "wrong_notebook.css" in html

    # Create a ready entry for detail page.
    store = client.application.config["DB_BACKEND"]
    store.create_wrong_notebook_upload(
        entry_id="wn-detail",
        stu_id="S001",
        created_by="admin",
        client_request_id="15151515-1515-1515-1515-151515151515",
        object_key="wrong-notebook/2026/08/wn-detail.webp",
        original_filename="d.jpg",
        image_bytes=1000,
    )
    store.confirm_wrong_notebook_upload("wn-detail", success=True)
    detail = client.get("/wrong-notebook/wn-detail")
    assert detail.status_code == 200
    dhtml = detail.data.decode("utf-8")
    assert 'id="wn-detail-config"' in dhtml
    assert "data-wn-proof" in dhtml
    assert 'data-wn-tabs="desktop"' in dhtml
    assert 'data-wn-tabs="mobile"' in dhtml
    assert "data-wn-markdown" in dhtml
    assert "data-wn-edit-form" in dhtml


def test_permission_migration_grants_existing_roles():
    store = create_backend("memory://")
    from db.base import UserRecord

    store._users["t1"] = UserRecord(
        id="t1",
        username="teach",
        password_hash="x",
        role="teacher",
        is_active=True,
        created_at="2026-01-01",
        permissions=["homework.write"],
    )
    store._users["p1"] = UserRecord(
        id="p1",
        username="parent1",
        password_hash="x",
        role="parent",
        is_active=True,
        created_at="2026-01-01",
        permissions=["students.read"],
    )
    n = store.migrate_wrong_notebook_permissions()
    assert n >= 2
    assert "wrong_notebook.read" in store._users["t1"].permissions
    assert "wrong_notebook.write" in store._users["t1"].permissions
    assert "wrong_notebook.read" in store._users["p1"].permissions
    assert "wrong_notebook.write" not in store._users["p1"].permissions


@pytest.mark.skipif(
    not (os.environ.get("TEST_DATABASE_URL") or "").strip(),
    reason="Set TEST_DATABASE_URL for PostgreSQL SKIP LOCKED concurrency test",
)
def test_postgres_skip_locked_claim_concurrency():
    url = os.environ["TEST_DATABASE_URL"].strip()
    a = create_backend(url)
    b = create_backend(url)
    try:
        a.ensure_schema()
        # Isolate with unique request ids.
        rid = "16161616-1616-1616-1616-161616161616"
        eid = "wn-pg-conc"
        try:
            a.create_wrong_notebook_upload(
                entry_id=eid,
                stu_id="S001",
                created_by="pg-user",
                client_request_id=rid,
                object_key="wrong-notebook/2026/08/{0}.webp".format(eid),
                original_filename="c.jpg",
                image_bytes=1000,
            )
        except Exception:
            pass
        a.confirm_wrong_notebook_upload(eid, success=True)
        c1 = a.claim_wrong_notebook_job("lease-a")
        c2 = b.claim_wrong_notebook_job("lease-b")
        claimed = [x for x in (c1, c2) if x is not None]
        assert len(claimed) == 1
        assert claimed[0].id == eid
    finally:
        try:
            a.finish_wrong_notebook_cleanup(eid, success=True)
        except Exception:
            pass
        a.close()
        b.close()
