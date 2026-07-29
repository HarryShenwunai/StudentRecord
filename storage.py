"""JSON persistence with atomic writes."""

from __future__ import annotations

import json
import os
import tempfile
from typing import Optional

from models import AppData, DefectModule, HomeWorkRecord, Student, VALID_PROGRESS


DEFAULT_DATA_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data.json")


def _empty_payload() -> dict:
    return {"students": [], "homeworks": [], "defects": []}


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

    return AppData(students=students, homeworks=homeworks, defects=defects)


def load_data(path: Optional[str] = None) -> AppData:
    """Load data from JSON. Missing or empty files yield empty lists."""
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

    for key in ("students", "homeworks", "defects"):
        if key not in payload or payload[key] is None:
            payload[key] = []
        if not isinstance(payload[key], list):
            payload[key] = []

    try:
        data = AppData.from_dict(payload)
    except (TypeError, ValueError, KeyError):
        return AppData()

    return clean_data(data)


def save_data(data: AppData, path: Optional[str] = None) -> None:
    """Atomically save data to JSON (temp file + rename)."""
    file_path = path or DEFAULT_DATA_FILE
    directory = os.path.dirname(os.path.abspath(file_path)) or "."
    os.makedirs(directory, exist_ok=True)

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
