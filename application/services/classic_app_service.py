"""Compatibility seam for classic AppData operations."""

from __future__ import annotations

import copy
from collections.abc import Callable
from typing import Any

from services import stats_service
from services import defect_service, homework_service, knowledge_point_service, student_service


def persist_app_data(backend, data) -> None:
    """Persist only to the configured authoritative backend."""
    persist = getattr(backend, "persist_app_data", None)
    if persist is not None:
        persist(data)
    else:
        # PostgreSQL/legacy adapters retain the established bulk-compatible
        # protocol until their row repositories are migrated.
        backend.save_app_data(data)


def execute_mutation(backend, data, handler: Callable[..., Any], *args, **kwargs):
    """Run one legacy-compatible command and persist it atomically.

    The legacy helpers operate on ``AppData`` in place.  A copy is used as the
    command working set so a failed repository transaction cannot leave the
    request's in-memory state ahead of the database.  The backend's
    ``persist_app_data`` owns the single UoW commit.
    """
    if backend is None:
        return handler(data, *args, **kwargs)
    working = copy.deepcopy(data)
    result = handler(working, *args, **kwargs)
    successful = bool(result and result[0]) if isinstance(result, tuple) else bool(result)
    if not successful:
        return result
    persist_changes = getattr(backend, "persist_app_changes", None)
    if persist_changes is not None:
        persist_changes(data, working)
    else:
        persist_app_data(backend, working)
    # The Flask/CLI adapters retain their historical ``autosave()`` call for
    # fallback stores; mark this command so the adapter does not commit twice.
    try:
        backend._last_command_data_id = id(data)
    except Exception:
        pass
    data.students[:] = working.students
    data.homeworks[:] = working.homeworks
    data.defects[:] = working.defects
    data.knowledge_points[:] = working.knowledge_points
    return result


def add_student(backend, data, *args, **kwargs):
    return execute_mutation(backend, data, student_service.add_student, *args, **kwargs)


def update_student(backend, data, *args, **kwargs):
    return execute_mutation(backend, data, student_service.update_student, *args, **kwargs)


def delete_student(backend, data, *args, **kwargs):
    return execute_mutation(backend, data, student_service.delete_student, *args, **kwargs)


def batch_import_students(backend, data, *args, **kwargs):
    return execute_mutation(backend, data, student_service.batch_import_students, *args, **kwargs)


def batch_import_students_from_file(backend, data, *args, **kwargs):
    return execute_mutation(
        backend, data, student_service.batch_import_students_from_file, *args, **kwargs
    )


def add_homework(backend, data, *args, **kwargs):
    return execute_mutation(backend, data, homework_service.add_homework, *args, **kwargs)


def update_homework(backend, data, *args, **kwargs):
    return execute_mutation(backend, data, homework_service.update_homework, *args, **kwargs)


def delete_homework(backend, data, *args, **kwargs):
    return execute_mutation(backend, data, homework_service.delete_homework, *args, **kwargs)


def add_defect(backend, data, *args, **kwargs):
    return execute_mutation(backend, data, defect_service.add_defect, *args, **kwargs)


def update_defect(backend, data, *args, **kwargs):
    return execute_mutation(backend, data, defect_service.update_defect, *args, **kwargs)


def delete_defect(backend, data, *args, **kwargs):
    return execute_mutation(backend, data, defect_service.delete_defect, *args, **kwargs)


def add_knowledge_point(backend, data, *args, **kwargs):
    return execute_mutation(backend, data, knowledge_point_service.add_knowledge_point, *args, **kwargs)


def update_knowledge_point(backend, data, *args, **kwargs):
    return execute_mutation(backend, data, knowledge_point_service.update_knowledge_point, *args, **kwargs)


def delete_knowledge_point(backend, data, *args, **kwargs):
    return execute_mutation(backend, data, knowledge_point_service.delete_knowledge_point, *args, **kwargs)


def learning_summary(*args, **kwargs):
    return stats_service.learning_summary(*args, **kwargs)
