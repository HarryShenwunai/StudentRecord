"""Tests for deepened learning summary and grade cohort compare."""

from __future__ import annotations

from models import AppData, DefectModule
from services import export_service, stats_service
from services.defect_service import add_defect
from services.homework_service import add_homework
from services.student_service import add_student


def _seed_grade_cohort() -> AppData:
    data = AppData()
    # Three peers in 三年级 with homework; one without homework (excluded from mean).
    add_student(data, "A", "甲", grade="三年级")
    add_student(data, "B", "乙", grade="三年级")
    add_student(data, "C", "丙", grade="三年级")
    add_student(data, "D", "丁", grade="三年级")  # no homework
    add_student(data, "E", "戊", grade="四年级")
    add_homework(data, "A", "2026-07-01", "t", 0.5, module_name="加法")
    add_homework(data, "A", "2026-07-02", "t", 0.6, module_name="加法")
    add_homework(data, "B", "2026-07-01", "t", 0.8, module_name="加法")
    add_homework(data, "C", "2026-07-01", "t", 0.9, module_name="加法")
    add_homework(data, "E", "2026-07-01", "t", 0.4, module_name="加法")
    add_defect(
        data, "A", "加法", "错", 4, progress="Not started", suggestion=""
    )
    add_defect(
        data, "A", "减法", "慢", 1, progress="Improving", suggestion=""
    )
    return data


def test_learning_summary_deep_metrics():
    data = _seed_grade_cohort()
    student = data.students[0]
    summary = stats_service.learning_summary(data, student)
    assert summary["homework_count"] == 2
    assert abs(summary["average_accuracy"] - 0.55) < 1e-9
    assert summary["mastery_rate"] == 0.0
    assert summary["progress_distribution"]["Not started"] == 1
    assert summary["progress_distribution"]["Improving"] == 1
    assert summary["weak_top_k"][0]["module_name"] == "加法"
    assert "高频未开始" in summary["attention_tags"]
    assert "改进中可推进" in summary["attention_tags"]
    assert summary["strategy_hints"]
    assert len(summary["accuracy_series"]) == 2


def test_cohort_compare_ok_and_anonymous():
    data = _seed_grade_cohort()
    student_a = data.students[0]
    cohort = stats_service.grade_cohort_compare(data, student_a)
    assert cohort["cohort_status"] == "ok"
    assert cohort["cohort_size"] == 3  # D excluded
    # means: A=0.55, B=0.8, C=0.9 → avg = (0.55+0.8+0.9)/3
    expected_avg = (0.55 + 0.8 + 0.9) / 3
    assert abs(cohort["cohort_avg_accuracy"] - expected_avg) < 1e-9
    assert abs(cohort["vs_cohort_delta"] - (0.55 - expected_avg)) < 1e-9
    assert cohort["cohort_band"] == "后25%"
    # No peer names in cohort dict
    dumped = str(cohort)
    assert "乙" not in dumped
    assert "丙" not in dumped


def test_cohort_insufficient_and_no_grade():
    data = AppData()
    add_student(data, "S1", "Alone", grade="一年级")
    add_homework(data, "S1", "2026-07-01", "t", 0.7, module_name="x")
    cohort = stats_service.grade_cohort_compare(data, data.students[0])
    assert cohort["cohort_status"] == "insufficient"
    assert "样本不足" in cohort["cohort_message"]

    add_student(data, "S2", "NoGrade")
    add_homework(data, "S2", "2026-07-01", "t", 0.5, module_name="x")
    cohort2 = stats_service.grade_cohort_compare(data, data.students[1])
    assert cohort2["cohort_status"] == "no_grade"


def test_grade_attention_list_filter():
    data = _seed_grade_cohort()
    payload = stats_service.grade_attention_list(data, grade="三年级")
    assert payload["count"] >= 1
    assert all(r["grade"] == "三年级" for r in payload["rows"])
    ids = {r["stu_id"] for r in payload["rows"]}
    assert "A" in ids


def test_trend_respects_window_and_filters():
    data = AppData()
    add_student(data, "S1", "T")
    add_homework(data, "S1", "2026-07-01", "a", 0.4, module_name="加法")
    add_homework(data, "S1", "2026-07-02", "b", 0.5, module_name="减法")
    add_homework(data, "S1", "2026-07-03", "c", 0.6, module_name="加法")
    add_homework(data, "S1", "2026-07-04", "d", 0.7, module_name="加法")
    ok, _, results = stats_service.trend_by_name(
        data, "T", n=2, knowledge_point="加法"
    )
    assert ok
    trend = results[0]["trend"]
    assert trend["count"] == 2
    assert trend["accuracies"] == [0.6, 0.7]
    assert trend["direction"] == "improving"


def test_export_includes_cohort_columns(tmp_path):
    data = _seed_grade_cohort()
    ok, _, summaries = stats_service.summary_by_name(data, "甲")
    assert ok
    csv_path = str(tmp_path / "out.csv")
    ok_c, _ = export_service.export_summaries(summaries, csv_path, fmt="csv")
    assert ok_c
    body = open(csv_path, encoding="utf-8").read()
    assert "cohort_avg_accuracy" in body
    assert "vs_cohort_delta" in body
    txt = export_service.render_summary_txt(summaries)
    assert "同年级" in txt or "年级" in txt
