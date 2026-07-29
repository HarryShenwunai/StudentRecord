"""学生作业与知识缺漏管理系统 – Web 入口（Flask）。

复用现有 services / storage，不重复业务逻辑。
"""

from __future__ import annotations

import os
import sys
from typing import Any, Dict, List, Optional, Tuple

from flask import Flask, flash, redirect, render_template, request, url_for

from models import PROGRESS_DISPLAY, VALID_PROGRESS, AppData, normalize_progress, progress_label
from services import defect_service, homework_service, stats_service, student_service
from storage import DEFAULT_DATA_FILE, ensure_data_file, load_data, save_data
from utils import parse_accuracy, parse_date, parse_freq, today_str


def _setup_console_encoding() -> None:
    """尽量让 Windows 控制台正确显示中文。"""
    if sys.platform != "win32":
        return
    for stream in (sys.stdout, sys.stderr, sys.stdin):
        try:
            stream.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
        except Exception:
            pass


def create_app(data_path: Optional[str] = None) -> Flask:
    """创建 Flask 应用；可通过 data_path 指定数据文件（测试用）。"""
    app = Flask(__name__)
    app.secret_key = os.environ.get("FLASK_SECRET_KEY", "student-homework-local-dev")

    path = data_path or os.environ.get("DATA_FILE") or DEFAULT_DATA_FILE
    app.config["DATA_PATH"] = path
    ensure_data_file(path)
    app.config["APP_DATA"] = load_data(path)

    @app.context_processor
    def inject_globals() -> Dict[str, Any]:
        return {
            "progress_label": progress_label,
            "PROGRESS_DISPLAY": PROGRESS_DISPLAY,
            "VALID_PROGRESS": VALID_PROGRESS,
            "today": today_str(),
        }

    def get_data() -> AppData:
        return app.config["APP_DATA"]

    def autosave() -> None:
        try:
            save_data(get_data(), app.config["DATA_PATH"])
        except OSError as exc:
            flash("自动保存失败：{0}".format(exc), "error")

    def parse_optional_date_filters() -> Tuple[bool, Optional[str], Optional[str], str]:
        """解析可选日期筛选。返回 (ok, date_from, date_to, error)。"""
        date_from_raw = (request.values.get("date_from") or "").strip()
        date_to_raw = (request.values.get("date_to") or "").strip()
        date_from: Optional[str] = None
        date_to: Optional[str] = None
        if date_from_raw:
            ok, parsed, err = parse_date(date_from_raw)
            if not ok:
                return False, None, None, err
            date_from = parsed
        if date_to_raw:
            ok, parsed, err = parse_date(date_to_raw)
            if not ok:
                return False, None, None, err
            date_to = parsed
        return True, date_from, date_to, ""

    @app.route("/")
    def index():
        data = get_data()
        return render_template(
            "index.html",
            student_count=len(data.students),
            homework_count=len(data.homeworks),
            defect_count=len(data.defects),
        )

    @app.route("/students", methods=["GET", "POST"])
    def students():
        data = get_data()
        form_values: Dict[str, str] = {}

        if request.method == "POST" and request.form.get("action") == "add":
            stu_id = (request.form.get("stu_id") or "").strip()
            name = (request.form.get("name") or "").strip()
            comment = (request.form.get("comment") or "").strip()
            form_values = {"stu_id": stu_id, "name": name, "comment": comment}
            ok, msg, _ = student_service.add_student(data, stu_id, name, comment)
            if ok:
                autosave()
                flash(msg, "ok")
                return redirect(url_for("students"))
            flash(msg, "error")

        keyword = (request.values.get("q") or "").strip()
        if keyword:
            students_list = student_service.search_students_by_name(data, keyword)
        else:
            students_list = student_service.list_students(data)

        return render_template(
            "students.html",
            students=students_list,
            keyword=keyword,
            form_values=form_values,
        )

    @app.route("/homework", methods=["GET", "POST"])
    def homework():
        data = get_data()
        form_values: Dict[str, str] = {
            "stu_id": "",
            "date": today_str(),
            "content": "",
            "accuracy": "",
            "performance": "",
        }

        if request.method == "POST":
            stu_id = (request.form.get("stu_id") or "").strip()
            date_raw = (request.form.get("date") or "").strip() or today_str()
            content = (request.form.get("content") or "").strip()
            acc_raw = (request.form.get("accuracy") or "").strip()
            performance = (request.form.get("performance") or "").strip()
            form_values = {
                "stu_id": stu_id,
                "date": date_raw,
                "content": content,
                "accuracy": acc_raw,
                "performance": performance,
            }

            ok_acc, accuracy, err = parse_accuracy(acc_raw)
            if not ok_acc or accuracy is None:
                flash(err, "error")
            else:
                ok, msg, _ = homework_service.add_homework(
                    data, stu_id, date_raw, content, accuracy, performance
                )
                if ok:
                    autosave()
                    flash(msg, "ok")
                    return redirect(url_for("homework"))
                flash(msg, "error")

        return render_template(
            "homework.html",
            students=student_service.list_students(data),
            form_values=form_values,
        )

    @app.route("/defects", methods=["GET", "POST"])
    def defects():
        data = get_data()
        form_values: Dict[str, str] = {
            "stu_id": "",
            "module_name": "",
            "reason": "",
            "freq": "",
            "suggestion": "",
            "progress": "Not started",
        }

        if request.method == "POST":
            stu_id = (request.form.get("stu_id") or "").strip()
            module_name = (request.form.get("module_name") or "").strip()
            reason = (request.form.get("reason") or "").strip()
            freq_raw = (request.form.get("freq") or "").strip()
            suggestion = (request.form.get("suggestion") or "").strip()
            prog_raw = (request.form.get("progress") or "").strip()
            form_values = {
                "stu_id": stu_id,
                "module_name": module_name,
                "reason": reason,
                "freq": freq_raw,
                "suggestion": suggestion,
                "progress": prog_raw or "Not started",
            }

            ok_f, freq, err = parse_freq(freq_raw)
            if not ok_f or freq is None:
                flash(err, "error")
            else:
                progress = normalize_progress(prog_raw) if prog_raw else "Not started"
                if progress not in VALID_PROGRESS:
                    chinese_opts = " / ".join(PROGRESS_DISPLAY[p] for p in VALID_PROGRESS)
                    flash("进度无效，可选：{0}".format(chinese_opts), "error")
                else:
                    ok, msg, _ = defect_service.add_defect(
                        data,
                        stu_id,
                        module_name,
                        reason,
                        freq,
                        suggestion,
                        progress,
                    )
                    if ok:
                        autosave()
                        flash(msg, "ok")
                        return redirect(url_for("defects"))
                    flash(msg, "error")

        return render_template(
            "defects.html",
            students=student_service.list_students(data),
            form_values=form_values,
        )

    @app.route("/history", methods=["GET", "POST"])
    def history():
        data = get_data()
        name = (request.values.get("name") or "").strip()
        knowledge = (request.values.get("knowledge") or "").strip() or None
        results: List[Dict[str, Any]] = []
        searched = False

        if request.method == "POST" or name:
            searched = True
            if not name:
                flash("姓名不能为空", "error")
            else:
                ok_dates, date_from, date_to, err = parse_optional_date_filters()
                if not ok_dates:
                    flash(err, "error")
                else:
                    students_found = student_service.search_students_by_name(data, name)
                    by_id = student_service.find_student_by_id(data, name)
                    if by_id is not None and by_id not in students_found:
                        students_found.append(by_id)
                    if not students_found:
                        flash("未找到学生：{0}".format(name), "error")
                    else:
                        for student in students_found:
                            results.append(
                                stats_service.build_student_history(
                                    data,
                                    student,
                                    date_from=date_from,
                                    date_to=date_to,
                                    knowledge_point=knowledge,
                                )
                            )

        return render_template(
            "history.html",
            name=name,
            date_from=(request.values.get("date_from") or "").strip(),
            date_to=(request.values.get("date_to") or "").strip(),
            knowledge=(request.values.get("knowledge") or "").strip(),
            results=results,
            searched=searched,
        )

    @app.route("/summary", methods=["GET", "POST"])
    def summary():
        data = get_data()
        name = (request.values.get("name") or "").strip()
        knowledge = (request.values.get("knowledge") or "").strip() or None
        summaries: List[Dict[str, Any]] = []
        searched = False

        if request.method == "POST" or name:
            searched = True
            if not name:
                flash("姓名不能为空", "error")
            else:
                ok_dates, date_from, date_to, err = parse_optional_date_filters()
                if not ok_dates:
                    flash(err, "error")
                else:
                    ok, msg, summaries = stats_service.summary_by_name(
                        data,
                        name,
                        date_from=date_from,
                        date_to=date_to,
                        knowledge_point=knowledge,
                    )
                    if not ok:
                        flash(msg, "error")
                        summaries = []

        return render_template(
            "summary.html",
            name=name,
            date_from=(request.values.get("date_from") or "").strip(),
            date_to=(request.values.get("date_to") or "").strip(),
            knowledge=(request.values.get("knowledge") or "").strip(),
            summaries=summaries,
            searched=searched,
        )

    return app


def main() -> None:
    _setup_console_encoding()
    data_path = DEFAULT_DATA_FILE
    if len(sys.argv) > 1:
        data_path = sys.argv[1]

    app = create_app(data_path=data_path)
    print("数据文件：{0}".format(app.config["DATA_PATH"]))
    data = app.config["APP_DATA"]
    print(
        "已加载：学生 {0} 人，作业 {1} 条，缺漏 {2} 条".format(
            len(data.students), len(data.homeworks), len(data.defects)
        )
    )
    print("请在浏览器打开：http://127.0.0.1:5000")
    app.run(host="127.0.0.1", port=5000, debug=False)


if __name__ == "__main__":
    main()
