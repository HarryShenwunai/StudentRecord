"""Export learning summaries to TXT / CSV."""

from __future__ import annotations

import csv
import os
from typing import Any, Dict, List, Tuple


def _format_accuracy(value) -> str:
    if value is None:
        return ""
    return "{0:.6f}".format(float(value)).rstrip("0").rstrip(".")


def _format_delta(value) -> str:
    if value is None:
        return ""
    return "{0:+.4f}".format(float(value))


def _cohort_block(summary: Dict[str, Any]) -> List[str]:
    cohort = summary.get("cohort") or {}
    lines: List[str] = []
    grade = cohort.get("grade") or ""
    status = cohort.get("cohort_status") or "no_grade"
    lines.append("年级：{0}".format(grade or "未设置"))
    if status != "ok":
        lines.append(
            "同年级对比：{0}".format(
                cohort.get("cohort_message") or "暂不可用"
            )
        )
        return lines
    lines.append("同年级有效人数：{0}".format(cohort.get("cohort_size") or 0))
    cavg = cohort.get("cohort_avg_accuracy")
    if cavg is None:
        lines.append("年级平均正确率：—")
    else:
        lines.append(
            "年级平均正确率：{0:.4f}（约 {1:.0%}）".format(cavg, cavg)
        )
    delta = cohort.get("vs_cohort_delta")
    if delta is None:
        lines.append("相对年级均值差：—")
    else:
        lines.append("相对年级均值差：{0:+.4f}".format(float(delta)))
    band = cohort.get("cohort_band")
    lines.append("年级分位档：{0}".format(band or "—"))
    return lines


def render_summary_txt(summaries: List[Dict[str, Any]]) -> str:
    """Render one or more learning summaries as plain Chinese text."""
    lines: List[str] = []
    for summary in summaries:
        student = summary["student"]
        lines.append("=== {0}（学号 {1}）学习情况 ===".format(student.name, student.id))
        lines.append("作业条数：{0}".format(summary["homework_count"]))
        lines.append("缺漏条数：{0}".format(summary["defect_count"]))
        avg = summary["average_accuracy"]
        if avg is None:
            lines.append("平均正确率：暂无作业数据")
        else:
            lines.append(
                "平均正确率：{0:.4f}（约 {1:.0%}）".format(avg, avg)
            )
        mastery = summary.get("mastery_rate")
        if mastery is None:
            lines.append("教师标记完成率：暂无缺漏数据")
        else:
            lines.append("教师标记完成率：{0:.0%}".format(mastery))
        if summary["top_weak_module"]:
            lines.append(
                "最弱知识点：{0}（累计频次 {1}）".format(
                    summary["top_weak_module"], summary["top_weak_freq"]
                )
            )
        else:
            lines.append("最弱知识点：暂无缺漏数据")
        weak_top = summary.get("weak_top_k") or []
        if weak_top:
            parts = [
                "{0}({1})".format(w["module_name"], w["total_freq"])
                for w in weak_top
            ]
            lines.append("弱项 Top-K：{0}".format("、".join(parts)))
        tags = summary.get("attention_tags") or []
        lines.append("关注标签：{0}".format("、".join(tags) if tags else "无"))
        lines.extend(_cohort_block(summary))
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def render_summary_csv(summaries: List[Dict[str, Any]]) -> str:
    """Render summaries as CSV text (UTF-8, with header)."""
    from io import StringIO

    buf = StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "stu_id",
            "name",
            "grade",
            "homework_count",
            "defect_count",
            "average_accuracy",
            "mastery_rate",
            "top_weak_module",
            "top_weak_freq",
            "attention_tags",
            "cohort_status",
            "cohort_size",
            "cohort_avg_accuracy",
            "vs_cohort_delta",
            "cohort_band",
        ]
    )
    for summary in summaries:
        student = summary["student"]
        cohort = summary.get("cohort") or {}
        tags = summary.get("attention_tags") or []
        writer.writerow(
            [
                student.id,
                student.name,
                getattr(student, "grade", "") or "",
                summary["homework_count"],
                summary["defect_count"],
                _format_accuracy(summary["average_accuracy"]),
                _format_accuracy(summary.get("mastery_rate")),
                summary["top_weak_module"] or "",
                summary["top_weak_freq"] if summary["top_weak_module"] else "",
                "|".join(tags),
                cohort.get("cohort_status") or "",
                cohort.get("cohort_size") if cohort else "",
                _format_accuracy(cohort.get("cohort_avg_accuracy")),
                _format_delta(cohort.get("vs_cohort_delta")),
                cohort.get("cohort_band") or "",
            ]
        )
    return buf.getvalue()


def export_summaries(
    summaries: List[Dict[str, Any]],
    path: str,
    fmt: str = "txt",
) -> Tuple[bool, str]:
    """
    Write summaries to ``path`` as TXT or CSV.

    ``fmt`` may be ``txt`` / ``csv`` (case-insensitive). Returns (ok, message).
    """
    if not summaries:
        return False, "没有可导出的总结数据"
    if not path or not str(path).strip():
        return False, "导出路径不能为空"

    kind = (fmt or "txt").strip().lower()
    if kind not in ("txt", "csv"):
        return False, "导出格式仅支持 txt 或 csv"

    out_path = str(path).strip()
    # Auto-append extension when missing
    root, ext = os.path.splitext(out_path)
    if not ext:
        out_path = "{0}.{1}".format(out_path, kind)
    elif ext.lower() not in (".txt", ".csv"):
        # keep user path but still write chosen format content
        pass

    try:
        content = render_summary_txt(summaries) if kind == "txt" else render_summary_csv(summaries)
        parent = os.path.dirname(os.path.abspath(out_path))
        if parent and not os.path.isdir(parent):
            os.makedirs(parent, exist_ok=True)
        with open(out_path, "w", encoding="utf-8", newline="") as fh:
            fh.write(content)
    except OSError as exc:
        return False, "导出失败：{0}".format(exc)

    return True, "已导出到 {0}".format(out_path)
