"""Export learning summaries to TXT / CSV."""

from __future__ import annotations

import csv
import os
from typing import Any, Dict, List, Tuple


def _format_accuracy(value) -> str:
    if value is None:
        return ""
    return "{0:.6f}".format(float(value)).rstrip("0").rstrip(".")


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
        if summary["top_weak_module"]:
            lines.append(
                "最弱知识点：{0}（累计频次 {1}）".format(
                    summary["top_weak_module"], summary["top_weak_freq"]
                )
            )
        else:
            lines.append("最弱知识点：暂无缺漏数据")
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
            "homework_count",
            "defect_count",
            "average_accuracy",
            "top_weak_module",
            "top_weak_freq",
        ]
    )
    for summary in summaries:
        student = summary["student"]
        writer.writerow(
            [
                student.id,
                student.name,
                summary["homework_count"],
                summary["defect_count"],
                _format_accuracy(summary["average_accuracy"]),
                summary["top_weak_module"] or "",
                summary["top_weak_freq"] if summary["top_weak_module"] else "",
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
