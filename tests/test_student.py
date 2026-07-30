"""Unit tests for student service (README §7.1)."""

from __future__ import annotations

from models import AppData
from services.student_service import add_student, list_students, search_students_by_name


def test_add_student_success():
    data = AppData()
    ok, msg, student = add_student(data, "S001", "Alice", "good")
    assert ok is True
    assert student is not None
    assert student.id == "S001"
    assert student.name == "Alice"
    assert len(data.students) == 1
    assert "成功" in msg or "已新增" in msg


def test_add_student_duplicate_id_rejected():
    data = AppData()
    ok1, _, _ = add_student(data, "S001", "Alice")
    assert ok1 is True
    ok2, msg, student = add_student(data, "S001", "Bob")
    assert ok2 is False
    assert student is None
    assert "已存在" in msg
    assert len(data.students) == 1
    assert data.students[0].name == "Alice"


def test_add_student_empty_name_rejected():
    data = AppData()
    ok, msg, _ = add_student(data, "S001", "   ")
    assert ok is False
    assert "不能为空" in msg
    assert data.students == []


def test_add_student_empty_id_rejected():
    data = AppData()
    ok, msg, _ = add_student(data, "", "Alice")
    assert ok is False
    assert "不能为空" in msg


def test_search_and_list_students():
    data = AppData()
    add_student(data, "S001", "Alice")
    add_student(data, "S002", "Bob")
    add_student(data, "S003", "Alicia")
    assert len(list_students(data)) == 3
    found = search_students_by_name(data, "ali")
    names = {s.name for s in found}
    assert names == {"Alice", "Alicia"}
