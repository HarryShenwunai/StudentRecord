"""Unit tests for homework service (README §7.1)."""

from __future__ import annotations

from models import AppData
from services.homework_service import add_homework
from services.student_service import add_student


def _with_student() -> AppData:
    data = AppData()
    add_student(data, "S001", "Alice")
    return data


def test_add_homework_success():
    data = _with_student()
    ok, msg, record = add_homework(
        data,
        "S001",
        "2026-07-01",
        "Math Ch1",
        0.8,
        "careful",
        module_name="分数加减",
    )
    assert ok is True
    assert record is not None
    assert record.accuracy == 0.8
    assert record.module_name == "分数加减"
    assert record.content == "Math Ch1"
    assert len(data.homeworks) == 1
    assert "已录入" in msg
    assert any(k.name == "分数加减" for k in data.knowledge_points)


def test_add_homework_nonexistent_stu_id_rejected():
    data = AppData()
    ok, msg, record = add_homework(
        data, "S999", "2026-07-01", "Math", 0.5, module_name="Math"
    )
    assert ok is False
    assert record is None
    assert "不存在" in msg
    assert data.homeworks == []


def test_accuracy_outside_range_rejected():
    data = _with_student()
    ok_high, msg_high, _ = add_homework(
        data, "S001", "2026-07-01", "Math", 1.5, module_name="Math"
    )
    assert ok_high is False
    assert "0~1" in msg_high or "正确率" in msg_high

    ok_low, msg_low, _ = add_homework(
        data, "S001", "2026-07-01", "Math", -0.1, module_name="Math"
    )
    assert ok_low is False
    assert "0~1" in msg_low or "正确率" in msg_low
    assert data.homeworks == []


def test_accuracy_boundary_accepted():
    data = _with_student()
    ok0, _, r0 = add_homework(
        data, "S001", "2026-07-01", "A", 0.0, module_name="A"
    )
    ok1, _, r1 = add_homework(
        data, "S001", "2026-07-02", "B", 1.0, module_name="B"
    )
    assert ok0 and ok1
    assert r0.accuracy == 0.0
    assert r1.accuracy == 1.0


def test_add_homework_empty_content_allowed():
    data = _with_student()
    ok, msg, record = add_homework(
        data, "S001", "2026-07-01", "  ", 0.5, module_name="除法"
    )
    assert ok is True
    assert record is not None
    assert record.content == ""
    assert record.module_name == "除法"
    assert "已录入" in msg


def test_add_homework_empty_module_name_rejected():
    data = _with_student()
    ok, msg, _ = add_homework(
        data, "S001", "2026-07-01", "练习", 0.5, module_name="  "
    )
    assert ok is False
    assert "不能为空" in msg
    assert data.homeworks == []
