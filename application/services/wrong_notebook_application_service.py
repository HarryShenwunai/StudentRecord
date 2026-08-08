"""Application facade for wrong-notebook commands and read queries."""

from __future__ import annotations

from services import wrong_notebook_service as _legacy

DEFAULT_PAGE_SIZE = _legacy.DEFAULT_PAGE_SIZE
is_enabled = _legacy.is_enabled
parse_page = _legacy.parse_page
list_entries = _legacy.list_entries
get_entry_for_user = _legacy.get_entry_for_user
entry_view_model = _legacy.entry_view_model
status_payloads = _legacy.status_payloads
worker_heartbeat_fresh = _legacy.worker_heartbeat_fresh
image_redirect_url = _legacy.image_redirect_url


def issue_upload(*args, **kwargs):
    return _legacy.issue_upload(*args, **kwargs)


def confirm_upload(*args, **kwargs):
    return _legacy.confirm_upload(*args, **kwargs)


def edit_markdown(*args, **kwargs):
    return _legacy.edit_markdown(*args, **kwargs)


def retry_ai(*args, **kwargs):
    return _legacy.retry_ai(*args, **kwargs)


def apply_ai(*args, **kwargs):
    return _legacy.apply_ai(*args, **kwargs)


def soft_delete(*args, **kwargs):
    return _legacy.soft_delete(*args, **kwargs)


def reconcile_orphans(*args, **kwargs):
    return _legacy.reconcile_orphans(*args, **kwargs)


def mark_student_notebook_deleted(*args, **kwargs):
    return _legacy.mark_student_notebook_deleted(*args, **kwargs)
