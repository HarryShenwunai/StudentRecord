"""Should-have: query by date range / knowledge point."""

from __future__ import annotations

from models import AppData, HomeWorkRecord
from services.defect_service import add_defect
from services.homework_service import add_homework, filter_homeworks
from services.stats_service import build_student_history, learning_summary
from services.student_service import add_student


def _seed() -> AppData:
    data = AppData()
    add_student(data, "S001", "Alice")
    add_homework(
        data,
        "S001",
        "2026-07-01",
        "Division drill",
        0.8,
        module_name="Division",
    )
    add_homework(
        data,
        "S001",
        "2026-07-15",
        "Logic quiz",
        0.6,
        module_name="Logic",
    )
    add_homework(
        data,
        "S001",
        "2026-08-01",
        "Division review",
        0.9,
        module_name="Division",
    )
    add_defect(data, "S001", "Division", "weak", 3)
    add_defect(data, "S001", "Logic", "weak", 1)
    return data


def test_filter_homeworks_by_date_range():
    data = _seed()
    rows = filter_homeworks(data, stu_id="S001", date_from="2026-07-01", date_to="2026-07-31")
    assert len(rows) == 2
    assert {h.content for h in rows} == {"Division drill", "Logic quiz"}


def test_filter_homeworks_by_module_name():
    data = _seed()
    rows = filter_homeworks(data, stu_id="S001", knowledge_point="division")
    assert len(rows) == 2
    assert all("division" in h.module_name.lower() for h in rows)


def test_filter_homeworks_falls_back_to_content():
    data = AppData()
    add_student(data, "S001", "Alice")
    # Simulate legacy record: no module_name, keyword only in content.
    data.homeworks.append(
        HomeWorkRecord(
            id="HW1",
            stu_id="S001",
            date="2026-07-01",
            content="Division drill",
            accuracy=0.8,
            performance="",
            module_name="",
        )
    )
    rows = filter_homeworks(data, stu_id="S001", knowledge_point="division")
    assert len(rows) == 1
    assert rows[0].content == "Division drill"


def test_history_applies_date_and_knowledge():
    data = _seed()
    student = data.students[0]
    hist = build_student_history(
        data,
        student,
        date_from="2026-07-01",
        date_to="2026-07-31",
        knowledge_point="Division",
    )
    assert len(hist["homeworks"]) == 1
    assert hist["homeworks"][0].content == "Division drill"
    assert hist["homeworks"][0].module_name == "Division"
    assert len(hist["defects"]) == 1
    assert hist["defects"][0].module_name == "Division"


def test_summary_respects_knowledge_filter():
    data = _seed()
    summary = learning_summary(data, data.students[0], knowledge_point="Logic")
    assert summary["homework_count"] == 1
    assert abs(summary["average_accuracy"] - 0.6) < 1e-9
    assert summary["top_weak_module"] == "Logic"
    assert summary["top_weak_freq"] == 1
