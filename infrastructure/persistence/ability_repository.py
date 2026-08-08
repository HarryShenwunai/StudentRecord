"""Repository for versioned ability dimensions, mappings and snapshots."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from infrastructure.persistence.orm_models import (
    AbilityDimension,
    AbilityDimensionVersion,
    AbilitySnapshot,
    KnowledgeAbilityMapping,
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex}"


class AbilityRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def add_dimension(self, row: dict[str, Any]) -> dict[str, Any]:
        value = dict(row)
        value.setdefault("id", _id("ability-dimension"))
        value.setdefault("created_at", _now())
        self.session.add(AbilityDimension(**_filtered(AbilityDimension, value)))
        self.session.flush()
        return value

    def get_dimension(self, dimension_id: str) -> dict[str, Any] | None:
        row = self.session.get(AbilityDimension, dimension_id)
        return _as_dict(row)

    def list_dimensions(self) -> list[dict[str, Any]]:
        return [_as_dict(row) for row in self.session.scalars(select(AbilityDimension).order_by(AbilityDimension.code))]

    def preset_readiness(self, expected_codes: Iterable[str]) -> dict[str, Any]:
        """Return real seven-dimension activation/mapping readiness facts."""
        expected_codes = tuple(expected_codes)
        dimensions = {row["code"]: row for row in self.list_dimensions()}
        missing_dimensions: list[str] = []
        missing_mappings: list[str] = []
        for code in expected_codes:
            dimension = dimensions.get(code)
            if dimension is None:
                missing_dimensions.append(code)
                continue
            active_versions = [
                version for version in self.list_dimension_versions(status="ACTIVE")
                if version["dimension_id"] == dimension["id"]
            ]
            if not active_versions:
                missing_dimensions.append(code)
                continue
            if not any(
                self.list_mappings(dimension_version_id=version["id"], status="APPROVED")
                for version in active_versions
            ):
                missing_mappings.append(code)
        return {
            "required": len(tuple(expected_codes)),
            "missing_dimensions": missing_dimensions,
            "missing_mappings": missing_mappings,
            "ready": not missing_dimensions and not missing_mappings,
        }

    def add_dimension_version(self, row: dict[str, Any]) -> dict[str, Any]:
        value = dict(row)
        value.setdefault("id", _id("ability-dimension-version"))
        value.setdefault("status", "DRAFT")
        value.setdefault("created_at", _now())
        self.session.add(AbilityDimensionVersion(**_filtered(AbilityDimensionVersion, value)))
        self.session.flush()
        return value

    def get_dimension_version(self, version_id: str) -> dict[str, Any] | None:
        row = self.session.get(AbilityDimensionVersion, version_id)
        return _as_dict(row)

    def list_dimension_versions(self, *, status: str | None = None) -> list[dict[str, Any]]:
        stmt = select(AbilityDimensionVersion).order_by(AbilityDimensionVersion.dimension_id, AbilityDimensionVersion.version_no)
        if status is not None:
            stmt = stmt.where(AbilityDimensionVersion.status == status)
        return [_as_dict(row) for row in self.session.scalars(stmt)]

    def update_dimension_version(self, version_id: str, **changes: Any) -> dict[str, Any]:
        row = self.session.get(AbilityDimensionVersion, version_id)
        if row is None:
            raise KeyError(version_id)
        for name, value in changes.items():
            if name in _columns(AbilityDimensionVersion) and name != "id":
                setattr(row, name, value)
        self.session.flush()
        return _as_dict(row)

    def add_mapping(self, row: dict[str, Any]) -> dict[str, Any]:
        value = dict(row)
        value.setdefault("id", _id("knowledge-ability-mapping"))
        value.setdefault("mapping_version", 1)
        value.setdefault("status", "PENDING_APPROVAL")
        value.setdefault("created_at", _now())
        self.session.add(KnowledgeAbilityMapping(**_filtered(KnowledgeAbilityMapping, value)))
        self.session.flush()
        return value

    def get_mapping(self, mapping_id: str) -> dict[str, Any] | None:
        row = self.session.get(KnowledgeAbilityMapping, mapping_id)
        return _as_dict(row)

    def list_mappings(self, *, dimension_version_id: str | None = None, status: str | None = None) -> list[dict[str, Any]]:
        stmt = select(KnowledgeAbilityMapping).order_by(KnowledgeAbilityMapping.knowledge_point_id)
        if dimension_version_id is not None:
            stmt = stmt.where(KnowledgeAbilityMapping.dimension_version_id == dimension_version_id)
        if status is not None:
            stmt = stmt.where(KnowledgeAbilityMapping.status == status)
        return [_as_dict(row) for row in self.session.scalars(stmt)]

    def approve_mapping(self, mapping_id: str, *, approved_by: str) -> dict[str, Any]:
        row = self.session.get(KnowledgeAbilityMapping, mapping_id)
        if row is None:
            raise KeyError(mapping_id)
        row.status = "APPROVED"
        row.approved_by = approved_by
        row.approved_at = _now()
        self.session.flush()
        return _as_dict(row)

    def add_snapshot(self, row: dict[str, Any]) -> dict[str, Any]:
        value = dict(row)
        value.setdefault("id", _id("ability-snapshot"))
        value.setdefault("calculated_at", _now())
        if isinstance(value.get("calculated_at"), datetime):
            value["calculated_at"] = value["calculated_at"].isoformat()
        value.setdefault("idempotency_key", f"ability:{value['student_id']}:{value['dimension_version_id']}:{value['calculated_at']}")
        value.setdefault("status", "INSUFFICIENT_EVIDENCE")
        self.session.add(AbilitySnapshot(**_filtered(AbilitySnapshot, value)))
        self.session.flush()
        return value

    def get_snapshot(self, snapshot_id: str) -> dict[str, Any] | None:
        return _as_dict(self.session.get(AbilitySnapshot, snapshot_id))

    def get_snapshot_by_key(self, key: str) -> dict[str, Any] | None:
        return _as_dict(self.session.scalar(select(AbilitySnapshot).where(AbilitySnapshot.idempotency_key == key)))

    def list_snapshots(self, *, student_id: str | None = None, dimension_version_id: str | None = None) -> list[dict[str, Any]]:
        stmt = select(AbilitySnapshot).order_by(AbilitySnapshot.calculated_at)
        if student_id is not None:
            stmt = stmt.where(AbilitySnapshot.student_id == student_id)
        if dimension_version_id is not None:
            stmt = stmt.where(AbilitySnapshot.dimension_version_id == dimension_version_id)
        return [_as_dict(row) for row in self.session.scalars(stmt)]


def _columns(cls) -> set[str]:
    return {column.name for column in cls.__table__.columns}


def _filtered(cls, value: dict[str, Any]) -> dict[str, Any]:
    return {name: item for name, item in value.items() if name in _columns(cls)}


def _as_dict(row: Any) -> dict[str, Any] | None:
    if row is None:
        return None
    value = {column.name: getattr(row, column.name) for column in row.__table__.columns}
    if "interval_lower" in value:
        value["interval"] = (
            (value.get("interval_lower"), value.get("interval_upper"))
            if value.get("interval_lower") is not None and value.get("interval_upper") is not None
            else None
        )
    return value
