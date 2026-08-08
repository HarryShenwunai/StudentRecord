"""Repository-owned migration/readiness probes.

The only raw SQL in this module is the Alembic version lookup.  Application
services consume the returned facts and never inspect ``alembic_version``
directly.
"""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session


class SchemaRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def alembic_head(self) -> str | None:
        try:
            value = self.session.execute(
                text("SELECT version_num FROM alembic_version ORDER BY version_num DESC")
            ).scalars().first()
            return str(value) if value else None
        except SQLAlchemyError:
            # SQLite/memory test stores are metadata-bootstrapped and do not
            # run Alembic.  They are marked current by the composition root,
            # never by an environment assertion.
            return None
