"""JSON persistence with atomic writes."""

from __future__ import annotations

import json
import os
import tempfile
from typing import Optional

from models import AppData, DefectModule, HomeWorkRecord, KnowledgePoint, Student, VALID_PROGRESS
from services import knowledge_point_service


DEFAULT_DATA_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data.json")


def _empty_payload() -> dict:
    return {"students": [], "homeworks": [], "defects": [], "knowledge_points": []}


def clean_data(data: AppData) -> AppData:
    """Drop orphan homework/defect records and normalize field types."""
    valid_ids = {s.id for s in data.students if isinstance(s.id, str) and s.id.strip()}

    students = []
    for s in data.students:
        if not isinstance(s.id, str) or not s.id.strip():
            continue
        if not isinstance(s.name, str) or not s.name.strip():
            continue
        students.append(
            Student(
                id=s.id.strip(),
                name=s.name.strip(),
                create_time=str(s.create_time or ""),
                comment=str(s.comment or ""),
                created_by=str(getattr(s, "created_by", None) or ""),
                grade=str(getattr(s, "grade", None) or ""),
                birth_date=str(getattr(s, "birth_date", None) or ""),
                gender=str(getattr(s, "gender", None) or ""),
            )
        )
    valid_ids = {s.id for s in students}

    homeworks = []
    for h in data.homeworks:
        if h.stu_id not in valid_ids:
            continue
        try:
            accuracy = float(h.accuracy)
        except (TypeError, ValueError):
            continue
        if not (0.0 <= accuracy <= 1.0):
            continue
        homeworks.append(
            HomeWorkRecord(
                id=str(h.id),
                stu_id=h.stu_id,
                date=str(h.date or ""),
                content=str(h.content or ""),
                accuracy=accuracy,
                performance=str(h.performance or ""),
                module_name=str(getattr(h, "module_name", None) or ""),
            )
        )

    defects = []
    for d in data.defects:
        if d.stu_id not in valid_ids:
            continue
        try:
            freq = int(d.freq)
        except (TypeError, ValueError):
            continue
        if freq < 0:
            continue
        progress = d.progress if d.progress in VALID_PROGRESS else "Not started"
        defects.append(
            DefectModule(
                id=str(d.id),
                stu_id=d.stu_id,
                module_name=str(d.module_name or ""),
                reason=str(d.reason or ""),
                freq=freq,
                suggestion=str(d.suggestion or ""),
                progress=progress,
            )
        )

    knowledge_points = []
    seen_names = set()
    raw_kps = []
    for k in data.knowledge_points:
        name = str(k.name or "").strip()
        if not name:
            continue
        key = name.lower()
        if key in seen_names:
            continue
        seen_names.add(key)
        raw_kps.append(
            KnowledgePoint(
                id=str(k.id or ""),
                name=name,
                category=str(k.category or ""),
                note=str(k.note or ""),
                create_time=str(k.create_time or ""),
                parent_id=str(getattr(k, "parent_id", None) or ""),
            )
        )

    # Drop parent_id that points to a missing catalog entry (backward-safe).
    id_set = {k.id for k in raw_kps if k.id}
    for k in raw_kps:
        pid = (k.parent_id or "").strip()
        if pid and pid not in id_set:
            pid = ""
        if pid and pid == k.id:
            pid = ""
        knowledge_points.append(
            KnowledgePoint(
                id=k.id,
                name=k.name,
                category=k.category,
                note=k.note,
                create_time=k.create_time,
                parent_id=pid,
            )
        )

    return AppData(
        students=students,
        homeworks=homeworks,
        defects=defects,
        knowledge_points=knowledge_points,
    )


def load_data(path: Optional[str] = None) -> AppData:
    """Load data from JSON. Missing or empty files yield empty lists.

    Old files without ``knowledge_points`` remain loadable; unique defect
    module names are backfilled into the catalog in memory.
    """
    file_path = path or DEFAULT_DATA_FILE
    if not os.path.exists(file_path):
        return AppData()

    try:
        with open(file_path, "r", encoding="utf-8") as f:
            raw = f.read().strip()
            if not raw:
                return AppData()
            payload = json.loads(raw)
    except (OSError, json.JSONDecodeError, TypeError, ValueError):
        return AppData()

    if not isinstance(payload, dict):
        return AppData()

    for key in ("students", "homeworks", "defects", "knowledge_points"):
        if key not in payload or payload[key] is None:
            payload[key] = []
        if not isinstance(payload[key], list):
            payload[key] = []

    try:
        data = AppData.from_dict(payload)
    except (TypeError, ValueError, KeyError):
        return AppData()

    cleaned = clean_data(data)
    knowledge_point_service.sync_catalog_from_defects(cleaned)
    return cleaned


def save_data(data: AppData, path: Optional[str] = None) -> None:
    """Atomically save data to JSON (temp file + rename)."""
    file_path = path or DEFAULT_DATA_FILE
    directory = os.path.dirname(os.path.abspath(file_path)) or "."
    os.makedirs(directory, exist_ok=True)

    knowledge_point_service.sync_catalog_from_defects(data)
    cleaned = clean_data(data)
    payload = cleaned.to_dict()

    fd, tmp_path = tempfile.mkstemp(prefix=".data_", suffix=".tmp", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        # On Windows, replace target if it already exists
        if os.path.exists(file_path):
            os.replace(tmp_path, file_path)
        else:
            os.rename(tmp_path, file_path)
    except Exception:
        try:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        except OSError:
            pass
        raise


def ensure_data_file(path: Optional[str] = None) -> str:
    """Ensure the data file exists; create an empty one if missing. Return path."""
    file_path = path or DEFAULT_DATA_FILE
    if not os.path.exists(file_path):
        save_data(AppData(), file_path)
    return file_path
