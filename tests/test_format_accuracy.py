"""Tests for web-facing accuracy percent formatting helpers."""

from utils import format_accuracy_delta_pct, format_accuracy_pct
from services.photo_grade_service import PhotoGradeResult


def test_format_accuracy_pct():
    assert format_accuracy_pct(0.75) == "75%"
    assert format_accuracy_pct(0) == "0%"
    assert format_accuracy_pct(1) == "100%"
    assert format_accuracy_pct(None) == "—"


def test_format_accuracy_delta_pct():
    assert format_accuracy_delta_pct(0.05) == "+5%"
    assert format_accuracy_delta_pct(-0.1) == "-10%"
    assert format_accuracy_delta_pct(0) == "+0%"
    assert format_accuracy_delta_pct(None) == "—"


def test_photo_grade_accuracy_display():
    r = PhotoGradeResult(correct=3, wrong=1, total=4, accuracy=0.75, notes="")
    assert r.accuracy_str() == "3/4"
    assert r.accuracy_display() == "3/4（75%）"
