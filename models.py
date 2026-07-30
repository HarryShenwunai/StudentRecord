"""Data models for the Student Homework & Knowledge Gap System."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields
from typing import Any, Dict, List


# Stored values (JSON / internal) stay English for README compatibility.
VALID_PROGRESS = ("Not started", "Improving", "Mastered")

# Chinese labels shown to teachers in the CLI.
PROGRESS_DISPLAY = {
    "Not started": "未开始",
    "Improving": "改进中",
    "Mastered": "已掌握",
}

# Accept Chinese (or English) input and normalize to stored English values.
PROGRESS_INPUT_MAP = {
    "1": "Not started",
    "2": "Improving",
    "3": "Mastered",
    "未开始": "Not started",
    "改进中": "Improving",
    "已掌握": "Mastered",
    "Not started": "Not started",
    "Improving": "Improving",
    "Mastered": "Mastered",
}


def progress_label(value: str) -> str:
    """Return Chinese display label for a stored progress value."""
    return PROGRESS_DISPLAY.get(value, value or "未开始")


def normalize_progress(raw: str) -> str:
    """
    Normalize user/API progress text to a stored VALID_PROGRESS value.

    Returns empty string if unrecognized.
    """
    if raw is None:
        return ""
    text = str(raw).strip()
    if not text:
        return "Not started"
    return PROGRESS_INPUT_MAP.get(text, "")


@dataclass
class Student:
    """Student basic information."""

    id: str
    name: str
    create_time: str
    comment: str = ""
    created_by: str = ""  # creator user.id; empty = legacy unowned
    grade: str = ""  # whitelist short label; empty = no cohort compare
    birth_date: str = ""  # ISO YYYY-MM-DD; age derived at display time
    gender: str = ""  # 男 / 女 / 未填 / empty

    def to_dict(self) -> Dict[str, Any]:
        """Serialize to a plain dict."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Student":
        """Build a Student from a dict, ignoring unknown keys."""
        allowed = {f.name for f in fields(cls)}
        cleaned = {k: v for k, v in data.items() if k in allowed}
        for key in ("created_by", "grade", "birth_date", "gender"):
            cleaned.setdefault(key, "")
            if cleaned.get(key) is None:
                cleaned[key] = ""
        return cls(**cleaned)


@dataclass
class HomeWorkRecord:
    """Homework record linked to a student."""

    id: str
    stu_id: str
    date: str
    content: str
    accuracy: float
    performance: str = ""
    # Knowledge-point / module name (same naming as DefectModule). Old JSON
    # without this key loads as empty string.
    module_name: str = ""

    def to_dict(self) -> Dict[str, Any]:
        """Serialize to a plain dict."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "HomeWorkRecord":
        """Build a HomeWorkRecord from a dict, ignoring unknown keys."""
        allowed = {f.name for f in fields(cls)}
        cleaned = {k: v for k, v in data.items() if k in allowed}
        cleaned.setdefault("module_name", "")
        if cleaned.get("module_name") is None:
            cleaned["module_name"] = ""
        if "accuracy" in cleaned:
            cleaned["accuracy"] = float(cleaned["accuracy"])
        return cls(**cleaned)


@dataclass
class DefectModule:
    """Knowledge-gap / weak-module record linked to a student."""

    id: str
    stu_id: str
    module_name: str
    reason: str
    freq: int
    suggestion: str = ""
    progress: str = "Not started"

    def to_dict(self) -> Dict[str, Any]:
        """Serialize to a plain dict."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "DefectModule":
        """Build a DefectModule from a dict, ignoring unknown keys."""
        allowed = {f.name for f in fields(cls)}
        cleaned = {k: v for k, v in data.items() if k in allowed}
        if "freq" in cleaned:
            cleaned["freq"] = int(cleaned["freq"])
        return cls(**cleaned)


@dataclass
class KnowledgePoint:
    """Catalog entry for a reusable knowledge point / module name.

    Hierarchy uses ``parent_id`` (empty = top-level). Naming style may be
    ``名称(标签)``, e.g. parent ``小学(加减)`` with children ``加减(G1)``.
    ``category`` remains an optional free-text tag for backward compatibility.
    """

    id: str
    name: str
    category: str = ""
    note: str = ""
    create_time: str = ""
    parent_id: str = ""

    def to_dict(self) -> Dict[str, Any]:
        """Serialize to a plain dict."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "KnowledgePoint":
        """Build a KnowledgePoint from a dict, ignoring unknown keys."""
        allowed = {f.name for f in fields(cls)}
        cleaned = {k: v for k, v in data.items() if k in allowed}
        if "parent_id" in cleaned and cleaned["parent_id"] is None:
            cleaned["parent_id"] = ""
        return cls(**cleaned)


@dataclass
class AppData:
    """In-memory container for all persisted records."""

    students: List[Student] = field(default_factory=list)
    homeworks: List[HomeWorkRecord] = field(default_factory=list)
    defects: List[DefectModule] = field(default_factory=list)
    knowledge_points: List[KnowledgePoint] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        """Serialize the full dataset."""
        return {
            "students": [s.to_dict() for s in self.students],
            "homeworks": [h.to_dict() for h in self.homeworks],
            "defects": [d.to_dict() for d in self.defects],
            "knowledge_points": [k.to_dict() for k in self.knowledge_points],
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "AppData":
        """Build AppData from a JSON-compatible dict."""
        students = [Student.from_dict(x) for x in data.get("students", []) or []]
        homeworks = [HomeWorkRecord.from_dict(x) for x in data.get("homeworks", []) or []]
        defects = [DefectModule.from_dict(x) for x in data.get("defects", []) or []]
        knowledge_points = [
            KnowledgePoint.from_dict(x) for x in data.get("knowledge_points", []) or []
        ]
        return cls(
            students=students,
            homeworks=homeworks,
            defects=defects,
            knowledge_points=knowledge_points,
        )

    def empty(self) -> bool:
        """Return True if no records exist."""
        return (
            not self.students
            and not self.homeworks
            and not self.defects
            and not self.knowledge_points
        )
