"""Unit tests for student service (README §7.1)."""

from __future__ import annotations

from models import AppData, Student
from services.student_service import (
    add_student,
    batch_import_students,
    can_mutate_student,
    list_students,
    search_students_by_name,
)


def test_add_student_success():
    data = AppData()
    ok, msg, student = add_student(data, "S001", "Alice", "good", created_by="UteacherA")
    assert ok is True
    assert student is not None
    assert student.id == "S001"
    assert student.name == "Alice"
    assert student.created_by == "UteacherA"
    assert len(data.students) == 1
    assert "成功" in msg or "已新增" in msg


def test_can_mutate_student_rules():
    owned = Student(
        id="S1", name="A", create_time="t", comment="", created_by="Ua"
    )
    legacy = Student(id="S2", name="B", create_time="t", comment="", created_by="")
    assert can_mutate_student("admin", "Ux", owned) is True
    assert can_mutate_student("teacher", "Ua", owned) is True
    assert can_mutate_student("teacher", "Ub", owned) is False
    assert can_mutate_student("teacher", "Ub", legacy) is True


def test_batch_import_sets_created_by():
    data = AppData()
    text = "S010,Carol\nS011,Dave\n"
    ok_count, fail_count, _, added = batch_import_students(
        data, text, created_by="Uimporter"
    )
    assert ok_count == 2
    assert fail_count == 0
    assert all(s.created_by == "Uimporter" for s in added)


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
