"""Composition-root persistence constructors.

Application services consume the returned ports/factories; this module is the
single infrastructure import used by process composition.
"""

from __future__ import annotations

from infrastructure.persistence.sqlalchemy_assessment_store import SqlAlchemyAssessmentStore


def build_assessment_store(database_url: str | None = None, *, backend=None) -> SqlAlchemyAssessmentStore:
    target = database_url or "memory://"
    if backend is not None:
        return SqlAlchemyAssessmentStore.from_backend(backend)
    return SqlAlchemyAssessmentStore.from_database_url(target)
