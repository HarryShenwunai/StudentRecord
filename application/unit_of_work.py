"""Small transaction boundary abstraction for application services."""

from __future__ import annotations

from collections.abc import Callable
from typing import Protocol

from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from infrastructure.persistence.assessment_repository import AssessmentRepository
from infrastructure.persistence.auth_repository import AuthRepository
from infrastructure.persistence.classic_repository import ClassicRepository
from infrastructure.persistence.mastery_repository import MasteryRepository
from infrastructure.persistence.outbox_repository import OutboxRepository
from infrastructure.persistence.payload_repository import PayloadRepository
from infrastructure.persistence.session import create_engine_from_url, get_session_factory
from infrastructure.persistence.schema_readiness import missing_columns, missing_tables
from infrastructure.persistence.errors import SchemaNotReadyError
from infrastructure.persistence.settings_repository import SettingsRepository
from infrastructure.persistence.wrong_notebook_repository import WrongNotebookRepository
from infrastructure.persistence.worker_heartbeat_repository import WorkerHeartbeatRepository
from infrastructure.persistence.audit_repository import AuditRepository
from infrastructure.persistence.diagnosis_repository import DiagnosisRepository
from infrastructure.persistence.ability_repository import AbilityRepository
from infrastructure.persistence.intervention_repository import InterventionRepository
from infrastructure.persistence.mastery_override_repository import MasteryOverrideRepository
from infrastructure.persistence.capability_repository import CapabilityPreferenceRepository
from infrastructure.persistence.media_repository import PrivateMediaRepository
from infrastructure.persistence.feature_group_repository import FeatureGroupRepository
from infrastructure.persistence.manual_media_review_repository import ManualMediaReviewRepository
from infrastructure.persistence.schema_repository import SchemaRepository


class RepositoryBundle:
    """Repositories sharing the transaction owned by one UoW.

    Repositories intentionally receive a session from the UoW; callers never
    construct sessions or engines themselves.  Additional classic repositories
    can be added as optional attributes without changing the transaction API.
    """

    def __init__(self, session: Session) -> None:
        self.assessment = AssessmentRepository(session)
        self.classic = ClassicRepository(session)
        self.auth = AuthRepository(session)
        self.settings = SettingsRepository(session)
        self.wrong_notebook = WrongNotebookRepository(session)
        self.mastery = MasteryRepository(session)
        self.outbox = OutboxRepository(session)
        self.payload = PayloadRepository(session)
        self.worker_heartbeats = WorkerHeartbeatRepository(session)
        self.audit = AuditRepository(session)
        self.diagnosis = DiagnosisRepository(session)
        self.ability = AbilityRepository(session)
        self.interventions = InterventionRepository(session)
        self.mastery_overrides = MasteryOverrideRepository(session)
        self.capabilities = CapabilityPreferenceRepository(session)
        self.media = PrivateMediaRepository(session)
        self.feature_groups = FeatureGroupRepository(session)
        self.manual_reviews = ManualMediaReviewRepository(session)
        self.schema = SchemaRepository(session)

    @property
    def assessment_repository(self) -> AssessmentRepository:
        return self.assessment

    @property
    def classic_repository(self) -> ClassicRepository:
        return self.classic

    @property
    def auth_repository(self) -> AuthRepository:
        return self.auth

    @property
    def settings_repository(self) -> SettingsRepository:
        return self.settings

    @property
    def wrong_notebook_repository(self) -> WrongNotebookRepository:
        return self.wrong_notebook

    @property
    def mastery_repository(self) -> MasteryRepository:
        return self.mastery

    @property
    def outbox_repository(self) -> OutboxRepository:
        return self.outbox

    @property
    def worker_heartbeat_repository(self) -> WorkerHeartbeatRepository:
        return self.worker_heartbeats

    @property
    def audit_repository(self) -> AuditRepository:
        return self.audit

    @property
    def diagnosis_repository(self) -> DiagnosisRepository:
        return self.diagnosis

    @property
    def ability_repository(self) -> AbilityRepository:
        return self.ability

    @property
    def intervention_repository(self) -> InterventionRepository:
        return self.interventions

    @property
    def mastery_override_repository(self) -> MasteryOverrideRepository:
        return self.mastery_overrides

    @property
    def capability_repository(self) -> CapabilityPreferenceRepository:
        return self.capabilities

    @property
    def media_repository(self) -> PrivateMediaRepository:
        return self.media

    @property
    def feature_group_repository(self) -> FeatureGroupRepository:
        return self.feature_groups

    @property
    def manual_media_review_repository(self) -> ManualMediaReviewRepository:
        return self.manual_reviews

    @property
    def schema_repository(self) -> SchemaRepository:
        return self.schema


class UnitOfWork(Protocol):
    def commit(self) -> None: ...
    def rollback(self) -> None: ...
    def __enter__(self) -> "UnitOfWork": ...
    def __exit__(self, exc_type, exc, traceback) -> None: ...


class SqlAlchemyUnitOfWork:
    """Own one SQLAlchemy session and its repository bundle.

    The session is created only when entering the context and is closed by the
    same object.  Application services should use ``repositories`` and call
    ``commit``/``rollback`` on this boundary; they should not import Session,
    Engine, or repository implementations directly.
    """

    def __init__(
        self,
        session_factory: sessionmaker[Session],
        *,
        engine: Engine | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._engine = engine
        self._session: Session | None = None
        self.repositories: RepositoryBundle | None = None
        self._finished = False

    @classmethod
    def from_url(cls, database_url: str) -> "SqlAlchemyUnitOfWork":
        engine = create_engine_from_url(database_url)
        if database_url.startswith(("postgres://", "postgresql://")):
            absent = tuple(missing_tables(engine)) + tuple(missing_columns(engine))
            if absent:
                engine.dispose()
                raise SchemaNotReadyError(tuple(absent), database_url)
        return cls(get_session_factory(engine), engine=engine)

    @property
    def session(self) -> Session:
        """Expose the current session to repository implementations only."""
        if self._session is None:
            raise RuntimeError("SqlAlchemyUnitOfWork must be entered first")
        return self._session

    def __enter__(self) -> "SqlAlchemyUnitOfWork":
        if self._session is not None:
            raise RuntimeError("SqlAlchemyUnitOfWork cannot be re-entered")
        self._session = self._session_factory()
        self.repositories = RepositoryBundle(self._session)
        self._finished = False
        return self

    def commit(self) -> None:
        self.session.commit()
        self._finished = True

    def rollback(self) -> None:
        self.session.rollback()
        self._finished = True

    def __exit__(self, exc_type, exc, traceback) -> None:
        if self._session is None:
            return
        try:
            if not self._finished:
                if exc_type is None:
                    self.commit()
                else:
                    self.rollback()
        finally:
            self._session.close()
            self._session = None
            self.repositories = None

    def dispose(self) -> None:
        """Release an engine created by :meth:`from_url` when appropriate."""
        if self._engine is not None:
            self._engine.dispose()


class MemoryUnitOfWork:
    """Test UoW that executes registered callbacks only on commit."""

    def __init__(self) -> None:
        self._commit_callbacks: list[Callable[[], None]] = []
        self._rollback_callbacks: list[Callable[[], None]] = []
        self.committed = False
        self.rolled_back = False

    def on_commit(self, callback: Callable[[], None]) -> None:
        self._commit_callbacks.append(callback)

    def on_rollback(self, callback: Callable[[], None]) -> None:
        self._rollback_callbacks.append(callback)

    def commit(self) -> None:
        for callback in self._commit_callbacks:
            callback()
        self.committed = True

    def rollback(self) -> None:
        for callback in self._rollback_callbacks:
            callback()
        self.rolled_back = True

    def __enter__(self) -> "MemoryUnitOfWork":
        return self

    def __exit__(self, exc_type, exc, traceback) -> None:
        if exc_type is None:
            self.commit()
        else:
            self.rollback()
