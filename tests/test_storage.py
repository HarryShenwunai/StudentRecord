"""Unit tests for storage load/save (README §7.1)."""

from __future__ import annotations

import json
import os

from models import AppData, DefectModule, HomeWorkRecord, Student
from services.defect_service import add_defect
from services.homework_service import add_homework
from services.student_service import add_student
from storage import clean_data, ensure_data_file, load_data, save_data


def test_load_missing_file_returns_empty(tmp_path):
    path = str(tmp_path / "missing.json")
    data = load_data(path)
    assert data.students == []
    assert data.homeworks == []
    assert data.defects == []
    assert data.knowledge_points == []


def test_load_empty_file_returns_empty(tmp_path):
    path = tmp_path / "empty.json"
    path.write_text("", encoding="utf-8")
    data = load_data(str(path))
    assert data.students == []
    assert data.homeworks == []
    assert data.defects == []
    assert data.knowledge_points == []


def test_load_empty_json_object(tmp_path):
    path = tmp_path / "obj.json"
    path.write_text("{}", encoding="utf-8")
    data = load_data(str(path))
    assert data.students == []
    assert data.homeworks == []
    assert data.defects == []
    assert data.knowledge_points == []


def test_save_then_load_roundtrip(tmp_path):
    path = str(tmp_path / "data.json")
    data = AppData()
    add_student(data, "S001", "Alice", "note")
    add_homework(data, "S001", "2026-07-01", "Math", 0.8, "ok", module_name="Math")
    add_defect(data, "S001", "Division", "careless", 3, "drill", "Improving")

    save_data(data, path)
    assert os.path.exists(path)

    loaded = load_data(path)
    assert len(loaded.students) == 1
    assert loaded.students[0].id == "S001"
    assert loaded.students[0].name == "Alice"
    assert len(loaded.homeworks) == 1
    assert loaded.homeworks[0].accuracy == 0.8
    assert loaded.homeworks[0].content == "Math"
    assert loaded.homeworks[0].module_name == "Math"
    assert len(loaded.defects) == 1
    assert loaded.defects[0].module_name == "Division"
    assert loaded.defects[0].freq == 3
    assert loaded.defects[0].progress == "Improving"

    # JSON structure check
    with open(path, "r", encoding="utf-8") as f:
        raw = json.load(f)
    assert set(raw.keys()) == {"students", "homeworks", "defects", "knowledge_points"}
    assert isinstance(raw["knowledge_points"], list)
    assert any(k["name"] == "Division" for k in raw["knowledge_points"])
    assert any(k["name"] == "Math" for k in raw["knowledge_points"])
    assert raw["homeworks"][0].get("module_name") == "Math"


def test_load_legacy_homework_without_module_name(tmp_path):
    path = str(tmp_path / "legacy.json")
    payload = {
        "students": [
            {
                "id": "S001",
                "name": "Alice",
                "create_time": "2026-07-01 00:00:00",
                "comment": "",
            }
        ],
        "homeworks": [
            {
                "id": "HW1",
                "stu_id": "S001",
                "date": "2026-07-01",
                "content": "旧作业",
                "accuracy": 0.5,
                "performance": "",
            }
        ],
        "defects": [],
        "knowledge_points": [],
    }
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False)

    loaded = load_data(path)
    assert len(loaded.homeworks) == 1
    assert loaded.homeworks[0].module_name == ""
    assert loaded.homeworks[0].content == "旧作业"
    data = AppData(
        students=[Student("S001", "Alice", "2026-07-01 00:00:00", "")],
        homeworks=[
            HomeWorkRecord("H1", "S001", "2026-07-01", "ok", 0.5, ""),
            HomeWorkRecord("H2", "S999", "2026-07-01", "orphan", 0.5, ""),
        ],
        defects=[
            DefectModule("D1", "S001", "Division", "", 1, "", "Not started"),
            DefectModule("D2", "S999", "Logic", "", 1, "", "Not started"),
        ],
    )
    cleaned = clean_data(data)
    assert len(cleaned.students) == 1
    assert len(cleaned.homeworks) == 1
    assert cleaned.homeworks[0].id == "H1"
    assert len(cleaned.defects) == 1
    assert cleaned.defects[0].id == "D1"


def test_atomic_save_creates_valid_json(tmp_path):
    path = str(tmp_path / "atomic.json")
    data = AppData()
    add_student(data, "S002", "Bob")
    save_data(data, path)
    # no leftover temp files
    leftovers = [p for p in os.listdir(str(tmp_path)) if p.endswith(".tmp")]
    assert leftovers == []
    loaded = load_data(path)
    assert loaded.students[0].name == "Bob"


def test_ensure_data_file_creates_empty_json(tmp_path):
    path = str(tmp_path / "created.json")
    assert not os.path.exists(path)
    returned = ensure_data_file(path)
    assert returned == path
    assert os.path.exists(path)
    loaded = load_data(path)
    assert loaded.students == []
    assert loaded.homeworks == []
    assert loaded.defects == []
    assert loaded.knowledge_points == []

