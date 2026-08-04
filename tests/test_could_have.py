"""Unit tests for Could-have features: export, batch import, trend."""

from __future__ import annotations

import os

from models import AppData
from services import export_service, stats_service
from services.homework_service import add_homework
from services.student_service import add_student, batch_import_students, batch_import_students_from_file


def _seed_alice() -> AppData:
    data = AppData()
    add_student(data, "S001", "Alice", "note")
    add_homework(data, "S001", "2026-07-01", "HW1", 0.5, module_name="HW1")
    add_homework(data, "S001", "2026-07-02", "HW2", 0.6, module_name="HW2")
    add_homework(data, "S001", "2026-07-03", "HW3", 0.8, module_name="HW3")
    return data


def test_batch_import_students_success_and_duplicate():
    data = AppData()
    text = "id,name,comment\nS001,Alice,a\nS002,Bob\nS001,Dup,x\n"
    ok_count, fail_count, messages, added = batch_import_students(data, text)
    assert ok_count == 2
    assert fail_count == 1
    assert len(added) == 2
    assert len(data.students) == 2
    assert any("已存在" in r.message for r in messages)


def test_batch_import_from_file(tmp_path):
    path = tmp_path / "students.csv"
    path.write_text("S010,Carol,备注\nS011,Dave\n", encoding="utf-8")
    data = AppData()
    ok_count, fail_count, _, added = batch_import_students_from_file(data, str(path))
    assert ok_count == 2
    assert fail_count == 0
    assert {s.id for s in added} == {"S010", "S011"}


def test_export_summary_txt_and_csv(tmp_path):
    data = _seed_alice()
    ok, _, summaries = stats_service.summary_by_name(data, "Alice")
    assert ok

    txt_path = str(tmp_path / "out.txt")
    ok_t, msg_t = export_service.export_summaries(summaries, txt_path, fmt="txt")
    assert ok_t
    assert os.path.isfile(txt_path)
    content = open(txt_path, encoding="utf-8").read()
    assert "Alice" in content
    assert "平均正确率" in content

    csv_path = str(tmp_path / "out.csv")
    ok_c, msg_c = export_service.export_summaries(summaries, csv_path, fmt="csv")
    assert ok_c
    csv_body = open(csv_path, encoding="utf-8").read()
    assert "stu_id" in csv_body
    assert "S001" in csv_body
    assert "Alice" in csv_body


def test_homework_accuracy_trend_improving():
    data = _seed_alice()
    homeworks = [h for h in data.homeworks if h.stu_id == "S001"]
    trend = stats_service.homework_accuracy_trend(homeworks, n=3)
    assert trend["direction"] == "improving"
    assert trend["count"] == 3
    assert trend["accuracies"] == [0.5, 0.6, 0.8]
    assert "上升" in trend["label"]


def test_homework_accuracy_trend_insufficient():
    data = AppData()
    add_student(data, "S001", "Alice")
    add_homework(data, "S001", "2026-07-01", "Only", 0.9, module_name="Only")
    trend = stats_service.homework_accuracy_trend(data.homeworks, n=3)
    assert trend["direction"] == "insufficient"


def test_trend_by_name():
    data = _seed_alice()
    ok, msg, results = stats_service.trend_by_name(data, "Alice", n=3)
    assert ok is True
    assert len(results) == 1
    assert results[0]["trend"]["direction"] == "improving"


def test_learning_summary_includes_trend():
    data = _seed_alice()
    ok, _, summaries = stats_service.summary_by_name(data, "Alice", n=3)
    assert ok is True
    assert len(summaries) == 1
    trend = summaries[0]["trend"]
    assert trend["direction"] == "improving"
    assert trend["count"] == 3
    assert "上升" in trend["label"]
