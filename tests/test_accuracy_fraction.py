"""Unit tests for accuracy parsing (decimal + fraction)."""

from __future__ import annotations

from models import AppData
from services.homework_service import add_homework
from services.student_service import add_student
from utils import accuracy_from_counts, parse_accuracy


def test_parse_accuracy_decimal():
    ok, value, err = parse_accuracy("0.8")
    assert ok and value == 0.8 and err == ""


def test_accuracy_from_counts():
    assert accuracy_from_counts(8, 2) == 0.8
    assert accuracy_from_counts(0, 0) == 0.0
    assert accuracy_from_counts(1, 2) == round(1 / 3, 4)
    assert accuracy_from_counts(3, 1) == 0.75


def test_parse_accuracy_fraction_half():
    ok, value, err = parse_accuracy("1/2")
    assert ok is True
    assert value == 0.5
    assert err == ""


def test_parse_accuracy_fraction_three_quarters():
    ok, value, err = parse_accuracy("3/4")
    assert ok is True
    assert value == 0.75


def test_parse_accuracy_fraction_rounds_to_six_decimals():
    ok, value, err = parse_accuracy("1/3")
    assert ok is True
    assert value == 0.333333
    assert err == ""


def test_parse_accuracy_denominator_zero():
    ok, value, err = parse_accuracy("1/0")
    assert ok is False
    assert value is None
    assert "分母" in err


def test_parse_accuracy_invalid_format():
    ok, value, err = parse_accuracy("abc")
    assert ok is False
    assert value is None
    assert "格式" in err

    ok2, _, err2 = parse_accuracy("1/2/3")
    assert ok2 is False
    assert "格式" in err2


def test_parse_accuracy_out_of_range_fraction():
    ok, value, err = parse_accuracy("5/4")
    assert ok is False
    assert value is None
    assert "0~1" in err


def test_add_homework_accepts_fraction_string():
    data = AppData()
    add_student(data, "S001", "Alice")
    ok, msg, record = add_homework(
        data, "S001", "2026-07-01", "Math", "2/5", module_name="Math"
    )
    assert ok is True
    assert record is not None
    assert record.accuracy == 0.4
    assert "已录入" in msg
