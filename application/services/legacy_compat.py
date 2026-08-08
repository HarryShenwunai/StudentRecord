"""Explicit application-layer adapters for legacy classic helpers.

The Flask/CLI process adapters import this module rather than the historical
``services`` package directly.  The underlying helpers remain isolated here
until each command is replaced by a native UoW service.
"""

from services import (
    defect_service,
    export_service,
    homework_service,
    knowledge_point_service,
    photo_grade_service,
    settings_service,
    stats_service,
    student_service,
    wrong_notebook_service,
)
from services.photo_grade_service import PhotoGradeResult
from services.wrong_notebook_service import WrongNotebookError

__all__ = [
    "defect_service",
    "export_service",
    "homework_service",
    "knowledge_point_service",
    "photo_grade_service",
    "settings_service",
    "stats_service",
    "student_service",
    "wrong_notebook_service",
    "PhotoGradeResult",
    "WrongNotebookError",
]
