"""Compatibility seam for classic AppData operations."""

from __future__ import annotations

from services import stats_service


def persist_app_data(backend, data) -> None:
    """Persist only to the configured authoritative backend."""
    backend.save_app_data(data)


def learning_summary(*args, **kwargs):
    return stats_service.learning_summary(*args, **kwargs)
