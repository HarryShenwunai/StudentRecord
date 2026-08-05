"""Unit tests for wrong-notebook store methods and permissions."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from auth.permissions import (
    ALL_PERMISSIONS,
    PARENT_FORBIDDEN,
    PERMISSION_GROUPS,
    PERMISSION_LABELS,
    defaults_for_role,
    sanitize_permissions,
)
from db.factory import create_backend
from models import AppData, Student


def _store():
    return create_backend("memory://")


def _create_upload(store, **overrides):
    params = {
        "entry_id": "wn-1",
        "stu_id": "stu-1",
        "created_by": "user-1",
        "client_request_id": "11111111-1111-1111-1111-111111111111",
        "object_key": "wrong-notebook/2026/08/wn-1.webp",
        "original_filename": "shot.jpg",
        "image_bytes": 12000,
        "image_width": 800,
        "image_height": 600,
    }
    params.update(overrides)
    return store.create_wrong_notebook_upload(**params)


def test_wrong_notebook_permissions_defaults_and_groups():
    assert "wrong_notebook.read" in ALL_PERMISSIONS
    assert "wrong_notebook.write" in ALL_PERMISSIONS
    assert "wrong_notebook.read" in defaults_for_role("admin")
    assert "wrong_notebook.write" in defaults_for_role("admin")
    assert "wrong_notebook.read" in defaults_for_role("teacher")
    assert "wrong_notebook.write" in defaults_for_role("teacher")
    assert "wrong_notebook.read" in defaults_for_role("parent")
    assert "wrong_notebook.write" not in defaults_for_role("parent")
    assert "wrong_notebook.write" in PARENT_FORBIDDEN
    assert PERMISSION_LABELS["wrong_notebook.read"]
    assert PERMISSION_LABELS["wrong_notebook.write"]
    homework_group = next(g for g in PERMISSION_GROUPS if g[0] == "作业与缺漏")
    assert "wrong_notebook.read" in homework_group[1]
    assert "wrong_notebook.write" in homework_group[1]


def test_parent_cannot_keep_wrong_notebook_write():
    perms = sanitize_permissions(
        "parent",
        list(defaults_for_role("parent")) + ["wrong_notebook.write"],
    )
    assert "wrong_notebook.read" in perms
    assert "wrong_notebook.write" not in perms


def test_create_idempotent_by_client_request_id():
    store = _store()
    first = _create_upload(store)
    second = _create_upload(
        store,
        entry_id="wn-other",
        object_key="wrong-notebook/2026/08/other.webp",
    )
    assert first.id == second.id == "wn-1"
    assert first.object_key == second.object_key
    assert first.upload_status == "issued"
    assert first.ai_status == "waiting_upload"


def test_confirm_upload_and_idempotent_reconfirm():
    store = _store()
    _create_upload(store)
    confirmed = store.confirm_wrong_notebook_upload(
        "wn-1", success=True, object_etag='"abc"', image_bytes=11000
    )
    assert confirmed is not None
    assert confirmed.upload_status == "ready"
    assert confirmed.ai_status == "pending"
    assert confirmed.object_etag == '"abc"'
    assert confirmed.image_bytes == 11000
    again = store.confirm_wrong_notebook_upload("wn-1", success=True)
    assert again is not None
    assert again.ai_status == "pending"


def test_markdown_version_cas_and_apply_ai():
    store = _store()
    _create_upload(store)
    store.confirm_wrong_notebook_upload("wn-1", success=True)
    claimed = store.claim_wrong_notebook_job("lease-a")
    assert claimed is not None
    done = store.complete_wrong_notebook_job(
        "wn-1",
        generation=1,
        lease_token="lease-a",
        ai_markdown="# 题目转录\n\n答案",
        ai_model="vision-x",
        prompt_version="wn-v1",
    )
    assert done is not None
    assert done.markdown_source == "ai"
    assert done.markdown.startswith("# 题目转录")
    assert done.version == 2

    edited = store.update_wrong_notebook_markdown(
        "wn-1", markdown="手工内容", version=2
    )
    assert edited is not None
    assert edited.version == 3
    assert edited.markdown_source == "user"
    conflict = store.update_wrong_notebook_markdown(
        "wn-1", markdown="冲突", version=2
    )
    assert conflict is None

    store.retry_wrong_notebook_ai("wn-1")
    claimed2 = store.claim_wrong_notebook_job("lease-b")
    assert claimed2 is not None
    assert claimed2.ai_generation == 2
    store.complete_wrong_notebook_job(
        "wn-1",
        generation=2,
        lease_token="lease-b",
        ai_markdown="# 题目转录\n\n新稿",
        ai_model="vision-x",
        prompt_version="wn-v1",
    )
    entry = store.get_wrong_notebook_entry("wn-1")
    assert entry is not None
    assert entry.markdown == "手工内容"
    assert entry.version == 3  # user markdown unchanged; version not bumped
    assert entry.ai_markdown.startswith("# 题目转录")
    applied = store.apply_wrong_notebook_ai("wn-1", version=3)
    assert applied is not None
    assert applied.markdown_source == "ai"
    assert applied.markdown.startswith("# 题目转录")
    assert applied.version == 4


def test_claim_complete_cas_rejects_stale_lease():
    store = _store()
    _create_upload(store)
    store.confirm_wrong_notebook_upload("wn-1", success=True)
    claimed = store.claim_wrong_notebook_job("lease-old")
    assert claimed is not None
    stale = store.complete_wrong_notebook_job(
        "wn-1",
        generation=1,
        lease_token="wrong-token",
        ai_markdown="x",
        ai_model="m",
        prompt_version="wn-v1",
    )
    assert stale is None
    ok = store.complete_wrong_notebook_job(
        "wn-1",
        generation=1,
        lease_token="lease-old",
        ai_markdown="# 题目转录\nok",
        ai_model="m",
        prompt_version="wn-v1",
    )
    assert ok is not None
    assert ok.ai_status == "done"


def test_fail_retryable_then_exhausted():
    store = _store()
    _create_upload(store)
    store.confirm_wrong_notebook_upload("wn-1", success=True)
    # First call + up to 2 auto retries = 3 total attempts.
    for attempt, lease in enumerate(("l1", "l2", "l3"), start=1):
        claimed = store.claim_wrong_notebook_job(lease)
        assert claimed is not None
        assert claimed.ai_attempts == attempt
        updated = store.fail_wrong_notebook_job(
            "wn-1",
            generation=1,
            lease_token=lease,
            error_code="timeout",
            error_message="timed out",
            retryable=True,
            retry_delay_seconds=0,
        )
        assert updated is not None
        if attempt < 3:
            assert updated.ai_status == "pending"
        else:
            assert updated.ai_status == "failed"


def test_soft_delete_blocks_stale_complete_and_cleanup():
    store = _store()
    _create_upload(store)
    store.confirm_wrong_notebook_upload("wn-1", success=True)
    claimed = store.claim_wrong_notebook_job("lease-x")
    assert claimed is not None
    deleted = store.soft_delete_wrong_notebook_entry("wn-1")
    assert deleted is not None
    assert deleted.ai_status == "cancelled"
    assert deleted.deleted_at is not None
    blocked = store.complete_wrong_notebook_job(
        "wn-1",
        generation=1,
        lease_token="lease-x",
        ai_markdown="# 题目转录",
        ai_model="m",
        prompt_version="wn-v1",
    )
    assert blocked is None
    claimed = store.claim_wrong_notebook_cleanup("cleanup-lease")
    assert claimed is not None
    assert claimed.id == "wn-1"
    assert store.finish_wrong_notebook_cleanup(
        "wn-1", success=True, lease_token="cleanup-lease"
    ) is True
    assert store.get_wrong_notebook_entry("wn-1") is None


def test_save_app_data_does_not_drop_wrong_notebook_rows():
    store = _store()
    _create_upload(store)
    store.save_app_data(
        AppData(
            students=[
                Student(id="stu-1", name="Alice", create_time="2026-01-01"),
            ]
        )
    )
    entry = store.get_wrong_notebook_entry("wn-1")
    assert entry is not None
    assert entry.stu_id == "stu-1"


def test_mark_orphaned_wrong_notebook_entries():
    store = _store()
    _create_upload(store, stu_id="gone-stu")
    store.save_app_data(AppData(students=[]))
    n = store.mark_orphaned_wrong_notebook_entries()
    assert n == 1
    entry = store.get_wrong_notebook_entry("wn-1")
    assert entry is not None
    assert entry.deleted_at is not None
    assert entry.ai_status == "cancelled"


def test_recover_expired_leases():
    store = _store()
    _create_upload(store)
    store.confirm_wrong_notebook_upload("wn-1", success=True)
    claimed = store.claim_wrong_notebook_job("lease-z")
    assert claimed is not None
    # Force lease expiry on stored row.
    stored = store._wrong_notebook["wn-1"]
    stored.lease_until = datetime.now(timezone.utc) - timedelta(seconds=1)
    n = store.recover_wrong_notebook_leases()
    assert n == 1
    entry = store.get_wrong_notebook_entry("wn-1")
    assert entry is not None
    assert entry.ai_status == "pending"
    assert entry.lease_token == ""


def test_appdata_to_dict_excludes_wrong_notebook():
    payload = AppData().to_dict()
    assert "wrong_notebook" not in payload
    assert "wrong_notebook_entries" not in payload
    assert set(payload.keys()) == {
        "students",
        "homeworks",
        "defects",
        "knowledge_points",
    }


def test_confirm_upload_failure_marks_cleanup():
    store = _store()
    _create_upload(store)
    failed = store.confirm_wrong_notebook_upload("wn-1", success=False)
    assert failed is not None
    assert failed.upload_status == "failed"
    assert failed.ai_status == "cancelled"
    assert failed.deleted_at is not None
