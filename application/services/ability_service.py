"""Versioned seven-dimension ability aggregation and read projections."""

from __future__ import annotations

from datetime import datetime, timezone
from statistics import median
from typing import Any, Iterable
import hashlib
import random

from application.errors import ConflictError, NotFoundError, ValidationError


PRESET_ABILITY_DIMENSIONS: tuple[tuple[str, str], ...] = (
    ("basic_computation", "基础计算"),
    ("conceptual_understanding", "概念理解"),
    ("strategy_problem_solving", "策略与问题解决"),
    ("mathematical_representation", "数学表示与建模"),
    ("mathematical_expression", "数学表达"),
    ("checking_verification", "检查与验证"),
    ("integrated_challenge", "综合挑战"),
)


def _factory(target):
    return getattr(target, "uow_factory", target)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class AbilityDimensionCommandService:
    def __init__(self, target) -> None:
        self.uow_factory = _factory(target)

    def seed_presets(self, *, actor_id: str = "system") -> list[dict[str, Any]]:
        with self.uow_factory() as uow:
            assert uow.repositories is not None
            repo = uow.repositories.ability
            existing = {row["code"]: row for row in repo.list_dimensions()}
            result = []
            for code, name in PRESET_ABILITY_DIMENSIONS:
                dimension = existing.get(code)
                if dimension is None:
                    dimension = repo.add_dimension({"code": code, "name": name})
                    version = repo.add_dimension_version({
                        "dimension_id": dimension["id"], "version_no": 1,
                        "status": "DRAFT",
                    })
                    dimension["version"] = version
                result.append(dimension)
            uow.commit()
            return result

    def create_mapping(self, *, dimension_version_id: str, knowledge_point_id: str,
                       weight: float, actor_id: str) -> dict[str, Any]:
        if not 0 < float(weight) <= 1:
            raise ValidationError("mapping weight must be between 0 and 1")
        with self.uow_factory() as uow:
            assert uow.repositories is not None
            if uow.repositories.ability.get_dimension_version(dimension_version_id) is None:
                raise NotFoundError("dimension version not found")
            knowledge_points = uow.repositories.classic.list_knowledge_point_options()
            if knowledge_points and uow.repositories.classic.get_knowledge_point_option(knowledge_point_id) is None:
                raise ValidationError("knowledge point not found")
            row = uow.repositories.ability.add_mapping({
                "dimension_version_id": dimension_version_id,
                "knowledge_point_id": knowledge_point_id, "weight": float(weight),
                "status": "PENDING_APPROVAL",
            })
            uow.repositories.audit.record(
                actor_id=actor_id, action="ABILITY_MAPPING_PROPOSED",
                entity_type="knowledge_ability_mapping", entity_id=row["id"], after=row,
            )
            uow.commit()
            return row

    def approve_mapping(self, mapping_id: str, *, actor_id: str) -> dict[str, Any]:
        with self.uow_factory() as uow:
            assert uow.repositories is not None
            row = uow.repositories.ability.get_mapping(mapping_id)
            if row is None:
                raise NotFoundError("mapping not found")
            result = uow.repositories.ability.approve_mapping(mapping_id, approved_by=actor_id)
            uow.repositories.audit.record(
                actor_id=actor_id, action="ABILITY_MAPPING_APPROVED",
                entity_type="knowledge_ability_mapping", entity_id=mapping_id,
                before=row, after=result,
            )
            uow.commit()
            return result

    def approve_dimension_version(self, version_id: str, *, actor_id: str) -> dict[str, Any]:
        with self.uow_factory() as uow:
            assert uow.repositories is not None
            version = uow.repositories.ability.get_dimension_version(version_id)
            if version is None:
                raise NotFoundError("dimension version not found")
            mappings = uow.repositories.ability.list_mappings(dimension_version_id=version_id)
            if not mappings:
                raise ValidationError("dimension version requires an approved knowledge mapping")
            if any(mapping.get("status") != "APPROVED" for mapping in mappings):
                raise ValidationError("all knowledge mappings require administrator approval")
            result = uow.repositories.ability.update_dimension_version(
                version_id, status="ACTIVE", approved_by=actor_id, approved_at=_now(), effective_from=_now()
            )
            uow.repositories.audit.record(
                actor_id=actor_id, action="ABILITY_DIMENSION_VERSION_APPROVED",
                entity_type="ability_dimension_version", entity_id=version_id,
                before=version, after=result,
            )
            uow.commit()
            return result


class AbilityConfigurationQueryService:
    """Administrator-facing projection for dimension and mapping setup."""

    def __init__(self, target) -> None:
        self.uow_factory = _factory(target)

    def get(self) -> dict[str, Any]:
        with self.uow_factory() as uow:
            assert uow.repositories is not None
            dimensions = uow.repositories.ability.list_dimensions()
            versions = uow.repositories.ability.list_dimension_versions()
            mappings = uow.repositories.ability.list_mappings()
            knowledge_points = uow.repositories.classic.list_knowledge_point_options()
            uow.rollback()
        names = {row["id"]: row["name"] for row in knowledge_points}
        for mapping in mappings:
            mapping["knowledge_point_name"] = names.get(mapping["knowledge_point_id"], "未命名知识点")
        versions_by_dimension: dict[str, list[dict[str, Any]]] = {}
        for version in versions:
            versions_by_dimension.setdefault(version["dimension_id"], []).append(version)
        for dimension in dimensions:
            dimension["versions"] = versions_by_dimension.get(dimension["id"], [])
            for version in dimension["versions"]:
                version["mappings"] = [
                    mapping for mapping in mappings
                    if mapping["dimension_version_id"] == version["id"]
                ]
        return {"dimensions": dimensions, "mappings": mappings, "knowledge_points": knowledge_points}


class AbilityAggregationService:
    """Aggregate completed mastery history without emitting a total score."""

    def __init__(self, target, *, seed: int = 17, sample_count: int = 256) -> None:
        self.uow_factory = _factory(target)
        self.seed = int(seed)
        self.sample_count = int(sample_count)

    def aggregate(self, student_id: str, *, dimension_version_id: str,
                  calculated_at: datetime | None = None) -> dict[str, Any]:
        calculated_at = calculated_at or datetime.now(timezone.utc)
        with self.uow_factory() as uow:
            assert uow.repositories is not None
            version = uow.repositories.ability.get_dimension_version(dimension_version_id)
            mappings = uow.repositories.ability.list_mappings(
                dimension_version_id=dimension_version_id, status="APPROVED"
            )
            if version is None or version.get("status") != "ACTIVE":
                mappings = []
            rows: list[dict[str, Any]] = []
            for mapping in mappings:
                rows.extend(
                    {
                        **snapshot,
                        "mapping_weight": float(mapping["weight"]),
                    }
                    for snapshot in uow.repositories.mastery.list_snapshot_history(
                        student_id=student_id, knowledge_point_id=mapping["knowledge_point_id"]
                    )
                    if snapshot.get("status") not in {"FAILED", "RUNNING"}
                )
            result = self._aggregate_rows(
                student_id, dimension_version_id, rows, calculated_at=calculated_at,
                mapping_count=len(mappings),
            )
            # Idempotency is based on immutable input history + policy seed.
            existing = uow.repositories.ability.get_snapshot_by_key(result["idempotency_key"])
            if existing is None:
                uow.repositories.ability.add_snapshot(result)
                uow.repositories.audit.record(
                    actor_id="worker", action="ABILITY_SNAPSHOT_CREATED",
                    entity_type="ability_snapshot", entity_id=result["id"], after=result,
                )
            else:
                result = existing
            uow.commit()
            return result

    def aggregate_in_uow(self, uow, student_id: str, *, calculated_at: datetime | None = None) -> list[dict[str, Any]]:
        """Generate applicable snapshots using a caller-owned worker UoW."""
        calculated_at = calculated_at or datetime.now(timezone.utc)
        assert uow.repositories is not None
        versions = uow.repositories.ability.list_dimension_versions(status="ACTIVE")
        results: list[dict[str, Any]] = []
        for version in versions:
            mappings = uow.repositories.ability.list_mappings(
                dimension_version_id=version["id"], status="APPROVED"
            )
            if not mappings:
                continue
            rows: list[dict[str, Any]] = []
            for mapping in mappings:
                rows.extend(
                    {**snapshot, "mapping_weight": float(mapping["weight"])}
                    for snapshot in uow.repositories.mastery.list_snapshot_history(
                        student_id=student_id, knowledge_point_id=mapping["knowledge_point_id"]
                    )
                )
            result = self._aggregate_rows(
                student_id, version["id"], rows,
                calculated_at=calculated_at, mapping_count=len(mappings),
            )
            if uow.repositories.ability.get_snapshot_by_key(result["idempotency_key"]) is None:
                uow.repositories.ability.add_snapshot(result)
                uow.repositories.audit.record(
                    actor_id="worker", action="ABILITY_SNAPSHOT_CREATED",
                    entity_type="ability_snapshot", entity_id=result["id"], after=result,
                )
            results.append(result)
        return results

    def aggregate_from_rows(self, student_id: str, dimension_version_id: str,
                            rows: Iterable[dict[str, Any]], *, calculated_at: datetime | None = None) -> dict[str, Any]:
        """Pure deterministic helper used by worker and focused tests."""
        rows = list(rows)
        if calculated_at is None:
            row_dates = [_date(row.get("calculated_at")) for row in rows]
            calculated_at = max((value for value in row_dates if value is not None), default=datetime(1970, 1, 1, tzinfo=timezone.utc))
        return self._aggregate_rows(
            student_id, dimension_version_id, rows,
            calculated_at=calculated_at,
            mapping_count=None,
        )

    def _aggregate_rows(self, student_id: str, dimension_version_id: str,
                        rows: list[dict[str, Any]], *, calculated_at: datetime,
                        mapping_count: int | None = None) -> dict[str, Any]:
        values = [float(row["mastery_mean"]) for row in rows if row.get("mastery_mean") is not None]
        mapped_count = len({row.get("knowledge_point_id") for row in rows})
        observed_count = len({row.get("knowledge_point_id") for row in rows if row.get("mastery_mean") is not None})
        coverage = observed_count / mapped_count if mapped_count else 0.0
        # Input rows can carry the declared mapping count for no-history KPs.
        required = max(
            int(mapping_count or 0),
            int(max((row.get("mapping_count", 0) for row in rows), default=0)),
            mapped_count,
        )
        if required:
            coverage = observed_count / required
        score: float | None = None
        lower: float | None = None
        upper: float | None = None
        if coverage >= 0.60 and values:
            weights = [float(row.get("mapping_weight", 1.0)) for row in rows if row.get("mastery_mean") is not None]
            total = sum(weights) or 1.0
            score = sum(value * weight for value, weight in zip(values, weights)) / total
            lower, upper = self._interval(values, student_id, dimension_version_id)
        dates = [_date(row.get("calculated_at")) for row in rows if _date(row.get("calculated_at"))]
        assessment_ids = {row.get("assessment_id") for row in rows if row.get("assessment_id")}
        declared_assessments = max(
            (int(row.get("distinct_assessment_count", 0)) for row in rows), default=0
        )
        assessment_count = max(len(assessment_ids), declared_assessments)
        trend = _theil_sen(rows) if _trend_eligible(rows, dates, assessment_count) else None
        volatility = _mad(values) if values else None
        input_material = repr(sorted((row.get("id"), row.get("mastery_mean"), row.get("calculated_at")) for row in rows))
        input_hash = hashlib.sha256(input_material.encode()).hexdigest()
        key = f"ability:{student_id}:{dimension_version_id}:{input_hash}:seed={self.seed}:n={self.sample_count}"
        return {
            "id": f"ability-snapshot-{hashlib.sha256(key.encode()).hexdigest()[:24]}",
            "student_id": student_id, "dimension_version_id": dimension_version_id,
            "calculated_at": calculated_at, "score": score,
            "interval_lower": lower, "interval_upper": upper,
            "interval": (lower, upper) if lower is not None and upper is not None else None,
            "coverage": coverage, "evidence_count": len(values),
            "assessment_count": assessment_count, "distinct_date_count": len(set(dates)),
            "trend": trend, "volatility_mad": volatility,
            "status": "READY" if score is not None else "INSUFFICIENT_EVIDENCE",
            "idempotency_key": key,
        }

    def _interval(self, values: list[float], student_id: str, dimension_version_id: str) -> tuple[float, float]:
        if len(values) == 1:
            return values[0], values[0]
        seed_material = f"{self.seed}:{student_id}:{dimension_version_id}:{len(values)}"
        rng = random.Random(int(hashlib.sha256(seed_material.encode()).hexdigest()[:16], 16))
        samples = []
        for _ in range(max(1, self.sample_count)):
            draw = [values[rng.randrange(len(values))] for _ in values]
            samples.append(sum(draw) / len(draw))
        samples.sort()
        lo = samples[max(0, int(len(samples) * 0.025) - 1)]
        hi = samples[min(len(samples) - 1, int(len(samples) * 0.975))]
        return lo, hi


class AbilityAggregationQueryService:
    def __init__(self, target) -> None:
        self.uow_factory = _factory(target)

    def list(self, *, student_id: str, dimension_version_id: str | None = None) -> list[dict[str, Any]]:
        with self.uow_factory() as uow:
            assert uow.repositories is not None
            return uow.repositories.ability.list_snapshots(
                student_id=student_id, dimension_version_id=dimension_version_id
            )


class AbilityProfileQueryService(AbilityAggregationQueryService):
    """Safe workspace projection alias; no model parameters are exposed."""

    def list_profile(self, *, student_id: str) -> list[dict[str, Any]]:
        rows = self.list(student_id=student_id)
        return [
            {
                "id": row["id"], "student_id": row["student_id"],
                "dimension_version_id": row["dimension_version_id"],
                "score": row.get("score"), "interval_lower": row.get("interval_lower"),
                "interval_upper": row.get("interval_upper"), "coverage": row.get("coverage"),
                "status": row.get("status"), "trend": row.get("trend"),
                "volatility_mad": row.get("volatility_mad"),
            }
            for row in rows
        ]


def _date(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if value:
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
        except ValueError:
            return None
    return None


def _trend_eligible(rows: list[dict[str, Any]], dates: list[datetime | None], assessment_count: int) -> bool:
    actual = [item for item in dates if item is not None]
    if len(rows) < 6 or len(actual) < 6 or (max(actual) - min(actual)).days < 28:
        return False
    if assessment_count < 3:
        return False
    return True


def _theil_sen(rows: list[dict[str, Any]]) -> float | None:
    points = sorted((_date(row.get("calculated_at")), float(row["mastery_mean"])) for row in rows if _date(row.get("calculated_at")) and row.get("mastery_mean") is not None)
    slopes = []
    for index, (first_date, first_value) in enumerate(points):
        for second_date, second_value in points[index + 1:]:
            days = (second_date - first_date).total_seconds() / 86400.0
            if days:
                slopes.append((second_value - first_value) / days)
    return median(slopes) if slopes else None


def _mad(values: list[float]) -> float:
    center = median(values)
    return median([abs(value - center) for value in values])
