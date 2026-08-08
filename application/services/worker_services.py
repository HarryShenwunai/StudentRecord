"""Application services used by the mastery worker process."""

from __future__ import annotations

from datetime import datetime, timezone
from copy import deepcopy
import re
import uuid
from typing import Any, Iterable, Mapping

from application.errors import LeaseLostError, NotFoundError
from application.services.mastery_service import rebuild_for_response


class ClaimWorkService:
    """Claim outbox work and recover abandoned leases."""

    def __init__(self, uow_factory, *, max_attempts: int = 5, store: Any | None = None) -> None:
        self.uow_factory = uow_factory
        self.max_attempts = max_attempts
        self.store = store

    def claim(self, *, limit: int, worker_id: str, lease_seconds: int) -> list[dict[str, Any]]:
        with self.uow_factory() as uow:
            assert uow.repositories is not None
            uow.repositories.outbox.recover_expired()
            rows = uow.repositories.outbox.claim_batch(limit, worker_id, lease_seconds)
            uow.commit()
            # Optional compatibility cache used by report/status projections.
            for row in rows:
                if self.store is not None and hasattr(self.store, "outbox"):
                    self.store.outbox[str(row["id"])] = dict(row)
            return [dict(row) for row in rows]


class _MasteryRepositoryWriter:
    """Adapter passed to the calculator; persistence remains repository-owned."""

    def __init__(self, repository: Any) -> None:
        self.repository = repository

    def save_model_run(self, key: str, row: Mapping[str, Any]) -> None:
        self.repository.save_model_run(key, dict(row))

    def save_snapshot(self, key: tuple[str, str], row: Mapping[str, Any]) -> None:
        self.repository.save_snapshot(key, dict(row))


class _NormalizedFactStore:
    """Plain fact projection consumed by the domain mastery calculator."""

    def __init__(self, facts: Mapping[str, Any]) -> None:
        self.assessments = facts.get("assessments", {})
        self.assessment_items = facts.get("assessment_items", {})
        self.attempts = facts.get("attempts", {})
        self.responses = facts.get("responses", {})
        self.model_runs = facts.get("model_runs", {})
        self.mastery_snapshots = facts.get("mastery_snapshots", {})

    def new_id(self, prefix: str) -> str:
        return f"{prefix}-{uuid.uuid4().hex}"


class ProcessMasteryEventService:
    """Process one leased event and settle it atomically."""

    def __init__(self, uow_factory, *, store: Any | None = None, policy=None, model_def=None,
                 ability_service: Any | None = None) -> None:
        self.uow_factory = uow_factory
        self.store = store
        self.policy = policy
        self.model_def = model_def
        self.ability_service = ability_service

    def process(self, event: Mapping[str, Any], *, worker_id: str) -> list[Any]:
        cache = None
        if self.store is not None:
            cache = {
                name: deepcopy(getattr(self.store, name))
                for name in ("model_runs", "mastery_snapshots", "outbox")
                if hasattr(self.store, name)
            }
        try:
            with self.uow_factory() as uow:
                assert uow.repositories is not None
                if not uow.repositories.outbox.lease_valid(str(event["id"]), worker_id):
                    raise LeaseLostError("outbox lease is no longer held")
                results: list[Any] = []
                if str(event.get("event_type")) == "RESPONSE_CHANGED":
                    if self.store is None:
                        raise RuntimeError("mastery fact store is not configured")
                    facts = uow.repositories.mastery.load_facts()
                    fact_store = _NormalizedFactStore(facts)
                    writer = _MasteryRepositoryWriter(uow.repositories.mastery)
                    results = rebuild_for_response(
                        fact_store, event, writer=writer,
                        policy=self.policy, model_def=self.model_def,
                    )
                    if self.ability_service is not None:
                        attempt_id = None
                        payload = event.get("payload") or {}
                        if isinstance(payload, str):
                            import json
                            try:
                                payload = json.loads(payload)
                            except ValueError:
                                payload = {}
                        response = fact_store.responses.get(payload.get("response_id") or event.get("aggregate_id"), {})
                        attempt = fact_store.attempts.get(response.get("attempt_id"), {})
                        student_id = attempt.get("student_id")
                        if student_id:
                            results.extend(self.ability_service.aggregate_in_uow(uow, str(student_id)))
                if not uow.repositories.outbox.lease_valid(str(event["id"]), worker_id):
                    raise LeaseLostError("outbox lease expired during processing")
                if not uow.repositories.outbox.mark_done(str(event["id"]), worker_id):
                    raise LeaseLostError("outbox lease was lost before completion")
                uow.commit()
                if self.store is not None and hasattr(self.store, "outbox"):
                    cached = self.store.outbox.get(str(event["id"]))
                    if cached is not None:
                        cached.update({"status": "DONE", "processed_at": datetime.now(timezone.utc), "lease_token": "", "lease_until": None})
                if self.store is not None and 'fact_store' in locals():
                    # Compatibility/report caches are projections only;
                    # normalized repository rows above are authoritative.
                    self.store.model_runs.update(fact_store.model_runs)
                    self.store.mastery_snapshots.update(fact_store.mastery_snapshots)
                return results
        except Exception:
            if self.store is not None and cache is not None:
                for name, value in cache.items():
                    setattr(self.store, name, value)
            raise


class RetryDeadLetterService:
    """Explicitly requeue failed work with an auditable operator action."""

    def __init__(self, uow_factory) -> None:
        self.uow_factory = uow_factory

    def retry(self, event_id: str, *, actor_id: str, request_id: str | None = None):
        with self.uow_factory() as uow:
            assert uow.repositories is not None
            row = uow.repositories.outbox.get(event_id)
            if row is None:
                raise NotFoundError("outbox event not found")
            if row.status != "DEAD_LETTER":
                return False
            receipt = uow.repositories.outbox.retry_dead_letter(
                event_id, actor_id=actor_id, request_id=request_id,
                audit=uow.repositories.audit,
            )
            if receipt is None:
                return None
            uow.commit()
            return receipt

    def retry_many(self, event_ids: Iterable[str], *, actor_id: str, request_id: str | None = None):
        with self.uow_factory() as uow:
            assert uow.repositories is not None
            receipts = uow.repositories.outbox.retry_dead_letters(
                [str(event_id) for event_id in event_ids],
                actor_id=actor_id, request_id=request_id,
                audit=uow.repositories.audit,
            )
            uow.commit()
            return receipts


def sanitize_error(error: BaseException | str) -> str:
    """Keep queue failures actionable without persisting stack traces/secrets."""
    raw = str(error).replace("\r", " ").replace("\n", " ")
    raw = re.sub(r"https?://\S+", "<url>", raw)
    return raw[:500]
