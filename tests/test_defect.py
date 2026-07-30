"""Unit tests for defect service and stats (README §7.1)."""

from __future__ import annotations

from models import AppData
from services.defect_service import add_defect
from services.homework_service import add_homework
from services.stats_service import average_accuracy, learning_summary, top_weak_module_by_freq
from services.student_service import add_student


def _with_student() -> AppData:
    data = AppData()
    add_student(data, "S001", "Alice")
    return data


def test_add_defect_success():
    data = _with_student()
    ok, msg, record = add_defect(
        data, "S001", "Division", "careless", 3, "practice", "Not started"
    )
    assert ok is True
    assert record is not None
    assert record.freq == 3
    assert "已记录" in msg


def test_add_defect_nonexistent_stu_id_rejected():
    data = AppData()
    ok, msg, _ = add_defect(data, "S999", "Division", "x", 1)
    assert ok is False
    assert "不存在" in msg


def test_negative_freq_rejected():
    data = _with_student()
    ok, msg, _ = add_defect(data, "S001", "Division", "x", -1)
    assert ok is False
    assert "负" in msg or "频次" in msg


def test_invalid_progress_rejected():
    data = _with_student()
    ok, msg, _ = add_defect(data, "S001", "Division", "x", 1, progress="Done")
    assert ok is False
    assert "进度" in msg
    assert "未开始" in msg
    assert "改进中" in msg
    assert "已掌握" in msg


def test_chinese_progress_accepted():
    data = _with_student()
    ok, _, record = add_defect(
        data, "S001", "Division", "x", 1, progress="改进中"
    )
    assert ok is True
    assert record is not None
    assert record.progress == "Improving"


def test_average_accuracy_calculation():
    data = _with_student()
    add_homework(data, "S001", "2026-07-01", "A", 0.8, module_name="A")
    add_homework(data, "S001", "2026-07-02", "B", 0.6, module_name="B")
    avg = average_accuracy(data.homeworks)
    assert avg is not None
    assert abs(avg - 0.7) < 1e-9


def test_most_frequent_defect_module():
    data = _with_student()
    add_defect(data, "S001", "Division", "a", 3)
    add_defect(data, "S001", "Logic", "b", 1)
    top = top_weak_module_by_freq(data.defects)
    assert top is not None
    assert top[0] == "Division"
    assert top[1] == 3


def test_learning_summary_for_alice_e2e_numbers():
    data = _with_student()
    add_homework(data, "S001", "2026-07-01", "HW1", 0.8, module_name="HW1")
    add_homework(data, "S001", "2026-07-02", "HW2", 0.6, module_name="HW2")
    add_defect(data, "S001", "Division", "weak", 3)
    add_defect(data, "S001", "Logic", "weak", 1)
    summary = learning_summary(data, data.students[0])
    assert abs(summary["average_accuracy"] - 0.7) < 1e-9
    assert summary["top_weak_module"] == "Division"
