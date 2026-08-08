"""学生作业与知识缺漏管理系统 – 命令行入口。"""

from __future__ import annotations

import atexit
import os
import sys
from typing import Optional, Tuple

from models import PROGRESS_DISPLAY, VALID_PROGRESS, AppData, normalize_progress, progress_label
from application.services.legacy_compat import (
    defect_service,
    export_service,
    homework_service,
    knowledge_point_service,
    stats_service,
    student_service,
)
from application.persistence_runtime import build_assessment_store
from application.services.media_service import ClassicDataQueryService
from application.feature_flags import validate_feature_flags
from application.services import classic_app_service
from db.factory import create_backend, normalize_database_url
from storage import DEFAULT_DATA_FILE, ensure_data_file, load_data, save_data
from utils import (
    parse_date,
    parse_freq,
    pause,
    print_error,
    print_ok,
    prompt,
    today_str,
)


DATA: AppData = AppData()
DATA_PATH: str = DEFAULT_DATA_FILE
BACKEND = None
_dirty: bool = False


def _setup_console_encoding() -> None:
    """尽量让 Windows 控制台正确显示中文。"""
    if sys.platform != "win32":
        return
    for stream in (sys.stdout, sys.stderr, sys.stdin):
        try:
            stream.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
        except Exception:
            pass


def _mark_dirty() -> None:
    global _dirty
    _dirty = True


def _refresh_data() -> AppData:
    """Refresh the short-lived CLI projection before each menu iteration."""
    global DATA
    if BACKEND is None:
        return DATA
    fresh = ClassicDataQueryService(BACKEND).load()
    DATA.students[:] = fresh.students
    DATA.homeworks[:] = fresh.homeworks
    DATA.defects[:] = fresh.defects
    DATA.knowledge_points[:] = fresh.knowledge_points
    return DATA


def _autosave() -> None:
    """变更成功后自动保存。"""
    global _dirty
    try:
        if BACKEND is not None:
            if getattr(BACKEND, "_last_command_data_id", None) == id(DATA):
                BACKEND._last_command_data_id = None
                _dirty = False
                return
            classic_app_service.persist_app_data(BACKEND, DATA)
        else:
            save_data(DATA, DATA_PATH)
        _dirty = False
    except OSError as exc:
        print_error("自动保存失败：{0}".format(exc))


def _save_on_exit() -> None:
    """退出时保存，避免数据丢失。"""
    global _dirty
    if _dirty:
        try:
            if BACKEND is not None:
                classic_app_service.persist_app_data(BACKEND, DATA)
            else:
                save_data(DATA, DATA_PATH)
            _dirty = False
        except Exception:
            pass


def print_menu() -> None:
    """显示中文编号主菜单。"""
    print()
    print("=" * 48)
    print("  学生作业与知识缺漏管理系统")
    print("=" * 48)
    print("1. 新增学生")
    print("2. 查询/列出学生")
    print("3. 录入作业记录")
    print("4. 记录知识缺漏")
    print("5. 查询学生历史（姓名；可选日期/知识点）")
    print("6. 学习情况总结（含正确率趋势；可选证据分析）")
    print("7. 导出学习总结（TXT/CSV）")
    print("8. 批量导入学生")
    print("9. 作业正确率趋势（同菜单6，仅打印趋势）")
    print("10. 管理知识点/模块目录")
    print("11. 与数据库同步（JSON ↔ PostgreSQL）")
    print("12. 题目级作业 / 证据分析（需 feature flag）")
    print("13. 退出")
    print("-" * 48)


def handle_add_student() -> None:
    """菜单1：新增学生。"""
    print("\n【新增学生】")
    stu_id = prompt("学号（如 S001）：")
    name = prompt("姓名：")
    comment = prompt("备注（可空）：")
    ok, msg, _ = classic_app_service.add_student(BACKEND, DATA, stu_id, name, comment)
    if ok:
        print_ok(msg)
        _mark_dirty()
        _autosave()
    else:
        print_error(msg)


def handle_list_students() -> None:
    """菜单2：查询或列出学生。"""
    print("\n【查询/列出学生】")
    print("直接回车 = 列出全部；输入姓名 = 模糊查询")
    keyword = prompt("姓名关键字：")
    if keyword:
        students = student_service.search_students_by_name(DATA, keyword)
        if not students:
            print("未找到匹配学生。")
            return
    else:
        students = student_service.list_students(DATA)
        if not students:
            print("当前没有学生记录。")
            return

    print("\n{0:<10} {1:<12} {2:<22} {3}".format("学号", "姓名", "创建时间", "备注"))
    print("-" * 60)
    for s in students:
        print(
            "{0:<10} {1:<12} {2:<22} {3}".format(
                s.id, s.name, s.create_time, s.comment or "无"
            )
        )


def handle_add_homework() -> None:
    """菜单3：录入作业记录。"""
    print("\n【录入作业记录】")
    stu_id = prompt("学号：")
    date_raw = prompt("日期（年-月-日，如 2026-07-01；回车=今天）：")
    if not date_raw:
        date_raw = today_str()
    content = prompt("作业内容/范围（可空）：")
    module_name = _prompt_module_name_from_catalog()
    if module_name is None:
        return
    acc_raw = prompt("正确率（0~1，如 0.8 或 3/4）：")
    performance = prompt("表现备注（可空）：")

    ok, msg, _ = classic_app_service.add_homework(
        BACKEND, DATA,
        stu_id,
        date_raw,
        content,
        acc_raw,
        performance,
        module_name=module_name,
    )
    if ok:
        print_ok(msg)
        _mark_dirty()
        _autosave()
    else:
        print_error(msg)


def _prompt_module_name_from_catalog() -> Optional[str]:
    """搜索/列出知识点目录，选择已有项或输入新名称。返回名称或 None（取消）。"""
    print("知识点目录：回车列出全部；输入关键字可搜索（匹配名称与父层）；也可稍后直接输入新名称。")
    keyword = prompt("搜索关键字：")
    matches = knowledge_point_service.search_knowledge_points(DATA, keyword)
    if matches:
        print("\n{0:<4} {1:<36} {2}".format("编号", "层级路径", "备注"))
        print("-" * 60)
        for idx, item in enumerate(matches, start=1):
            path = knowledge_point_service.display_path(DATA, item)
            print(
                "{0:<4} {1:<36} {2}".format(
                    idx, path, item.note or "—"
                )
            )
        print()
        choice = prompt("请选择编号，或直接输入新的知识点/模块名：")
        if not choice:
            print_error("知识点/模块名不能为空")
            return None
        if choice.isdigit():
            num = int(choice)
            if 1 <= num <= len(matches):
                return matches[num - 1].name
            print_error("编号无效")
            return None
        return choice

    if keyword:
        print("目录中无匹配「{0}」的项。".format(keyword))
    else:
        print("目录暂无知识点。")
    name = prompt("请输入新的知识点/模块名（将自动登记到目录）：")
    if not name:
        print_error("知识点/模块名不能为空")
        return None
    return name


def handle_add_defect() -> None:
    """菜单4：记录知识缺漏。"""
    print("\n【记录知识缺漏】")
    stu_id = prompt("学号：")
    module_name = _prompt_module_name_from_catalog()
    if module_name is None:
        return
    reason = prompt("原因说明（可空）：")
    freq_raw = prompt("错误频次（非负整数）：")
    suggestion = prompt("强化建议（可空）：")
    print("进度选项：1=未开始  2=改进中  3=已掌握（回车默认为未开始）")
    prog_raw = prompt("请选择进度：")

    ok_f, freq, err = parse_freq(freq_raw)
    if not ok_f or freq is None:
        print_error(err)
        return

    if prog_raw.strip() == "":
        progress = "Not started"
    else:
        progress = normalize_progress(prog_raw)
    if progress not in VALID_PROGRESS:
        chinese_opts = " / ".join(PROGRESS_DISPLAY[p] for p in VALID_PROGRESS)
        print_error("进度无效，可选：{0}".format(chinese_opts))
        return

    ok, msg, _ = classic_app_service.add_defect(
        BACKEND, DATA,
        stu_id,
        module_name,
        reason,
        freq,
        suggestion,
        progress,
    )
    if ok:
        print_ok(msg)
        _mark_dirty()
        _autosave()
    else:
        print_error(msg)


def _prompt_parent_for_new_kp() -> Tuple[Optional[str], Optional[str]]:
    """
    为新建知识点选择父级。

    Returns (parent_id_or_empty, error_or_none).
    error_or_none 非空表示用户取消/出错；成功时 parent_id 可为 ""。
    """
    print("父级：回车 = 顶层；输入关键字可搜索选择已有父层。")
    print("命名示例：父层「小学(加减)」，子层「加减(G1)」「加减(G2)」")
    keyword = prompt("父级搜索关键字（回车=无父级）：")
    if not keyword:
        return "", None

    matches = knowledge_point_service.search_knowledge_points(DATA, keyword)
    if not matches:
        print("未找到匹配的父级。可先新建父层，再建子层。")
        create = prompt("是否现在新建父层「{0}」？(y/N)：".format(keyword))
        if create.strip().lower() in ("y", "yes", "是"):
            ok, msg, parent = classic_app_service.add_knowledge_point(BACKEND, DATA, keyword)
            if not ok or parent is None:
                print_error(msg)
                return None, msg
            print_ok(msg)
            _mark_dirty()
            _autosave()
            return parent.id, None
        return None, "已取消"

    print("\n{0:<4} {1}".format("编号", "层级路径"))
    print("-" * 40)
    for idx, item in enumerate(matches, start=1):
        print(
            "{0:<4} {1}".format(
                idx, knowledge_point_service.display_path(DATA, item)
            )
        )
    print()
    choice = prompt("请选择父级编号（回车取消）：")
    if not choice:
        return None, "已取消"
    if choice.isdigit():
        num = int(choice)
        if 1 <= num <= len(matches):
            return matches[num - 1].id, None
    print_error("编号无效")
    return None, "编号无效"


def handle_knowledge_points() -> None:
    """菜单10：管理知识点/模块目录。"""
    print("\n【管理知识点/模块目录】")
    print("1. 列出/搜索")
    print("2. 新建知识点（可指定父级）")
    sub = prompt("请选择：")
    if sub == "1":
        print("直接回车 = 按层级列出全部；输入关键字 = 模糊搜索（含父层名）")
        keyword = prompt("关键字：")
        items = knowledge_point_service.search_knowledge_points(DATA, keyword)
        if not items:
            print("未找到匹配的知识点。")
            return
        print("\n{0:<36} {1:<22} {2}".format("层级路径", "创建时间", "备注"))
        print("-" * 70)
        for item in items:
            label = knowledge_point_service.indent_label(DATA, item)
            path = knowledge_point_service.display_path(DATA, item)
            shown = label if not keyword else path
            print(
                "{0:<36} {1:<22} {2}".format(
                    shown,
                    item.create_time or "—",
                    item.note or "无",
                )
            )
    elif sub == "2":
        print("命名示例：父「小学(加减)」；子「加减(G1)」「加减(G2)」")
        name = prompt("知识点/模块名：")
        parent_id, err = _prompt_parent_for_new_kp()
        if err is not None:
            if err != "已取消":
                print_error(err)
            return
        note = prompt("备注（可空）：")
        category = prompt("标签/备注类（可空）：")
        ok, msg, _ = classic_app_service.add_knowledge_point(
            BACKEND, DATA,
            name,
            category=category,
            note=note,
            parent_id=parent_id or "",
        )
        if ok:
            print_ok(msg)
            _mark_dirty()
            _autosave()
        else:
            print_error(msg)
    else:
        print_error("无效选项，请输入 1 或 2")


def _read_optional_filters() -> Optional[Tuple[Optional[str], Optional[str], Optional[str]]]:
    """读取可选的日期范围与知识点筛选条件。"""
    print("可选筛选（直接回车跳过）：")
    date_from_raw = prompt("起始日期（年-月-日，如 2026-07-01）：")
    date_to_raw = prompt("结束日期（年-月-日，如 2026-07-31）：")
    kp = prompt("知识点关键字：")

    date_from: Optional[str] = None
    date_to: Optional[str] = None

    if date_from_raw:
        ok, parsed, err = parse_date(date_from_raw)
        if not ok:
            print_error(err)
            return None
        date_from = parsed
    if date_to_raw:
        ok, parsed, err = parse_date(date_to_raw)
        if not ok:
            print_error(err)
            return None
        date_to = parsed

    knowledge = kp if kp else None
    return date_from, date_to, knowledge


def handle_query_history() -> None:
    """菜单5：查询学生历史（可筛选）。"""
    print("\n【查询学生历史】")
    name = prompt("学生姓名（或学号）：")
    if not name:
        print_error("姓名不能为空")
        return

    filters = _read_optional_filters()
    if filters is None:
        return
    date_from, date_to, knowledge = filters

    students = student_service.search_students_by_name(DATA, name)
    by_id = student_service.find_student_by_id(DATA, name)
    if by_id is not None and by_id not in students:
        students.append(by_id)
    if not students:
        print_error("未找到学生：{0}".format(name))
        return

    for student in students:
        history = stats_service.build_student_history(
            DATA,
            student,
            date_from=date_from,
            date_to=date_to,
            knowledge_point=knowledge,
        )
        print("\n--- 学生：{0}（学号 {1}）---".format(student.name, student.id))
        print("作业记录（{0}条）：".format(len(history["homeworks"])))
        if not history["homeworks"]:
            print("  （无）")
        else:
            for h in history["homeworks"]:
                content_part = h.content or "（无内容）"
                module_part = h.module_name or "（无知识点）"
                print(
                    "  [{0}] 知识点={1} 内容={2} 正确率={3:.2f} 表现={4}".format(
                        h.date,
                        module_part,
                        content_part,
                        h.accuracy,
                        h.performance or "无",
                    )
                )
        print("知识缺漏（{0}条）：".format(len(history["defects"])))
        if not history["defects"]:
            print("  （无）")
        else:
            for d in history["defects"]:
                print(
                    "  [{0}] 频次={1} 进度={2} 原因={3}".format(
                        d.module_name,
                        d.freq,
                        progress_label(d.progress),
                        d.reason or "无",
                    )
                )


def handle_learning_summary() -> None:
    """菜单6：学习情况总结（含正确率趋势）。"""
    print("\n【学习情况总结】")
    name = prompt("学生姓名（或学号）：")
    if not name:
        print_error("姓名不能为空")
        return

    filters = _read_optional_filters()
    if filters is None:
        return
    date_from, date_to, knowledge = filters

    n_raw = prompt("趋势窗口 n（回车=3）：").strip()
    try:
        n = int(n_raw) if n_raw else 3
    except ValueError:
        n = 3
    if n < 1:
        n = 3

    ok, msg, summaries = stats_service.summary_by_name(
        DATA,
        name,
        date_from=date_from,
        date_to=date_to,
        knowledge_point=knowledge,
        n=n,
    )
    if not ok:
        print_error(msg)
        return

    for summary in summaries:
        student = summary["student"]
        print("\n=== {0}（学号 {1}）学习情况 ===".format(student.name, student.id))
        print("作业条数：{0}".format(summary["homework_count"]))
        print("缺漏条数：{0}".format(summary["defect_count"]))
        avg = summary["average_accuracy"]
        if avg is None:
            print("平均正确率：暂无作业数据")
        else:
            print("平均正确率：{0:.4f}（约 {1:.0%}）".format(avg, avg))
        if summary["top_weak_module"]:
            print(
                "最弱知识点：{0}（累计频次 {1}）".format(
                    summary["top_weak_module"], summary["top_weak_freq"]
                )
            )
        else:
            print("最弱知识点：暂无缺漏数据")
        mastery = summary.get("mastery_rate")
        if mastery is None:
            print("教师标记完成率：暂无缺漏数据")
        else:
            print("教师标记完成率：{0:.0%}".format(mastery))
        trend = summary.get("trend") or {}
        print("正确率趋势（经典描述性变化）：{0}".format(trend.get("label") or "无"))
        for h in trend.get("records") or []:
            print(
                "  [{0}] {1}（{2}）正确率={3:.4f}".format(
                    h.date,
                    h.module_name or "（无知识点）",
                    h.content or "无内容",
                    h.accuracy,
                )
            )


def handle_assessment_evidence() -> None:
    """菜单12：题目级作业创建 / 证据分析入口（与 Web 共用应用服务）。"""
    from application.feature_flags import assessment_v2_enabled, evidence_view_enabled
    from application.services.assessment_command_service import AssessmentCommandService
    from application.services.evidence_query_service import EvidenceQueryService
    from datetime import datetime, timezone

    print("\n【题目级作业 / 证据分析】")
    if not assessment_v2_enabled():
        print_error("ASSESSMENT_V2_ENABLED 未开启")
        return
    # Reuse the process composition root's backend/UoW.  Building a second
    # assessment engine here would split ``memory://`` into two stores and
    # make CLI writes invisible to the worker and Web readers.
    _refresh_data()
    store = build_assessment_store(backend=BACKEND)
    commands = AssessmentCommandService(store)
    queries = EvidenceQueryService(store)
    print("1. 创建示例题目作业并评分")
    print("2. 查看证据快照（需先有作答）")
    choice = prompt("选择：").strip()
    if choice == "1":
        if not DATA.students:
            print_error("请先新增学生")
            return
        student = DATA.students[0]
        kp = DATA.knowledge_points[0].id if DATA.knowledge_points else "kp-demo"
        assessment = commands.create_assessment(
            "CLI 示例作业",
            [{"prompt": "示例题1", "max_score": 1.0, "kp_mappings": [{"kp_id": kp, "weight": 1.0}]}],
            "legacy-v1",
            teacher_id="cli",
        )
        attempt = commands.submit_attempt(
            assessment["id"], student.id, datetime.now(timezone.utc), "INDEPENDENT"
        )
        item_id = assessment["item_ids"][0]
        receipt = commands.score_attempt(
            attempt["id"],
            [{
                "assessment_item_id": item_id,
                "score": 1.0,
                "maximum_score": 1.0,
                "verification_status": "TEACHER_CONFIRMED",
                "row_version": 0,
                "rubrics": None,
            }],
            actor_id="cli",
            assessment_id=assessment["id"],
        )
        # Mastery calculation belongs to the worker process.  This command
        # only reports the durable write and queued evidence receipt.
        print_ok("作答已保存；证据已进入计算队列")
    elif choice == "2":
        if not evidence_view_enabled():
            print_error("EVIDENCE_VIEW_ENABLED 未开启")
            return
        if not DATA.students:
            print_error("请先新增学生")
            return
        report = queries.teacher_report(DATA.students[0].id)
        snapshots = report.get("snapshots") or []
        if not snapshots:
            print("暂无已完成的证据快照，请等待 Worker 处理队列")
            return
        for snap in snapshots:
            print(
                "  {0}: {1} mean={2}".format(
                    snap["knowledge_point_id"],
                    snap["status"],
                    snap.get("mastery_mean"),
                )
            )
    else:
        print_error("无效选项")


def handle_export_summary() -> None:
    """菜单7：导出学习总结为 TXT/CSV。"""
    print("\n【导出学习总结】")
    name = prompt("学生姓名（或学号）：")
    if not name:
        print_error("姓名不能为空")
        return

    filters = _read_optional_filters()
    if filters is None:
        return
    date_from, date_to, knowledge = filters

    ok, msg, summaries = stats_service.summary_by_name(
        DATA,
        name,
        date_from=date_from,
        date_to=date_to,
        knowledge_point=knowledge,
    )
    if not ok:
        print_error(msg)
        return

    fmt_raw = prompt("导出格式（txt / csv，回车=txt）：").lower()
    fmt = fmt_raw if fmt_raw in ("txt", "csv") else "txt"
    if fmt_raw and fmt_raw not in ("txt", "csv"):
        print_error("格式无效，已使用 txt")
        fmt = "txt"

    default_name = "summary_{0}.{1}".format(name.strip(), fmt)
    path = prompt("保存路径（回车={0}）：".format(default_name))
    if not path:
        path = default_name

    ok_ex, msg_ex = export_service.export_summaries(summaries, path, fmt=fmt)
    if ok_ex:
        print_ok(msg_ex)
    else:
        print_error(msg_ex)


def handle_batch_import_students() -> None:
    """菜单8：批量导入学生（CSV：学号,姓名[,备注]）。"""
    print("\n【批量导入学生】")
    print("格式：每行 学号,姓名[,备注]；首行可为表头 id,name,comment")
    print("方式：1=粘贴多行文本（单独一行 END 结束）  2=从文件导入")
    mode = prompt("请选择（1/2，回车=1）：") or "1"

    if mode == "2":
        path = prompt("CSV/TXT 文件路径：")
        ok_count, fail_count, messages, _ = classic_app_service.batch_import_students_from_file(
            BACKEND, DATA, path
        )
    else:
        print("请粘贴内容，输入单独一行 END 结束：")
        lines = []
        while True:
            try:
                line = input()
            except EOFError:
                break
            if line.strip() == "END":
                break
            lines.append(line)
        text = "\n".join(lines)
        ok_count, fail_count, messages, _ = classic_app_service.batch_import_students(
            BACKEND, DATA, text
        )

    for m in messages:
        print("  {0}".format(m))
    if ok_count:
        print_ok("成功导入 {0} 人（失败/无效 {1} 条）".format(ok_count, fail_count))
        _mark_dirty()
        _autosave()
    else:
        print_error("未导入任何学生（失败/无效 {0} 条）".format(fail_count))


def handle_homework_trend() -> None:
    """菜单9：正确率趋势（与菜单6同一服务；网页请用「学习总结」）。"""
    print("\n【作业正确率趋势】（与菜单6同一数据；网页统一在「学习总结」）")
    name = prompt("学生姓名（或学号）：")
    if not name:
        print_error("姓名不能为空")
        return

    filters = _read_optional_filters()
    if filters is None:
        return
    date_from, date_to, knowledge = filters

    n_raw = prompt("趋势窗口 n（回车=3）：").strip()
    try:
        n = int(n_raw) if n_raw else 3
    except ValueError:
        n = 3
    if n < 1:
        n = 3

    ok, msg, results = stats_service.trend_by_name(
        DATA,
        name,
        n=n,
        date_from=date_from,
        date_to=date_to,
        knowledge_point=knowledge,
    )
    if not ok:
        print_error(msg)
        return

    for item in results:
        student = item["student"]
        trend = item["trend"]
        print("\n=== {0}（学号 {1}）最近作业趋势 ===".format(student.name, student.id))
        print(trend["label"])
        if trend.get("deltas"):
            print(
                "逐次变化："
                + " → ".join("{0:+.4f}".format(d) for d in trend["deltas"])
            )
        if trend["records"]:
            for h in trend["records"]:
                print(
                    "  [{0}] {1}（{2}）正确率={3:.4f}".format(
                        h.date,
                        h.module_name or "（无知识点）",
                        h.content or "无内容",
                        h.accuracy,
                    )
                )


def handle_db_sync() -> None:
    """菜单11：JSON ↔ PostgreSQL 双向同步。"""
    global DATA

    print("\n【与数据库同步】")
    print("需要环境变量 DATABASE_URL（postgresql://... 或测试用 memory://）。")
    print("账号与权限只存在数据库，不会写入 JSON。")
    from db.factory import create_backend, normalize_database_url
    from db.json_bridge import export_app_data_to_json, import_app_data_from_json

    url = normalize_database_url()
    if not url:
        print_error("未设置 DATABASE_URL，无法同步")
        return
    try:
        backend = create_backend(url)
    except Exception as exc:  # noqa: BLE001
        print_error("连接数据库失败：{0}".format(exc))
        return

    print("1. 导出：数据库 → JSON（覆盖本地文件）")
    print("2. 导入：JSON → 数据库（替换业务表）")
    sub = prompt("请选择（1/2，其他取消）：")
    try:
        if sub == "1":
            ok, msg = export_app_data_to_json(backend, DATA_PATH)
            if ok:
                DATA = load_data(DATA_PATH)
                print_ok(msg)
            else:
                print_error(msg)
        elif sub == "2":
            _autosave()
            ok, msg, data = import_app_data_from_json(backend, DATA_PATH)
            if ok:
                DATA = data
                print_ok(msg)
            else:
                print_error(msg)
        else:
            print("已取消。")
    finally:
        backend.close()


def main() -> None:
    """加载数据、运行菜单循环，退出时确保保存。"""
    global DATA, DATA_PATH, BACKEND

    _setup_console_encoding()

    try:
        validate_feature_flags()
    except ValueError as exc:
        print_error("feature flags disabled: {0}".format(exc))
        return

    # 可选：python main.py [数据文件路径]
    if len(sys.argv) > 1:
        DATA_PATH = sys.argv[1]

    print("正在加载数据：{0}".format(DATA_PATH))
    try:
        BACKEND = create_backend(normalize_database_url() or "memory://")
        DATA = ClassicDataQueryService(BACKEND).load()
    except Exception as exc:
        print_error("数据库就绪检查失败：{0}".format(exc))
        return
    print(
        "已加载：学生 {0} 人，作业 {1} 条，缺漏 {2} 条，知识点 {3} 个".format(
            len(DATA.students),
            len(DATA.homeworks),
            len(DATA.defects),
            len(DATA.knowledge_points),
        )
    )

    atexit.register(_save_on_exit)

    handlers = {
        "1": handle_add_student,
        "2": handle_list_students,
        "3": handle_add_homework,
        "4": handle_add_defect,
        "5": handle_query_history,
        "6": handle_learning_summary,
        "7": handle_export_summary,
        "8": handle_batch_import_students,
        "9": handle_homework_trend,
        "10": handle_knowledge_points,
        "11": handle_db_sync,
        "12": handle_assessment_evidence,
    }

    try:
        while True:
            try:
                _refresh_data()
                print_menu()
                choice = prompt("请选择操作（1-13）：")
                if choice == "13":
                    print("正在保存并退出...")
                    _save_on_exit()
                    print("再见！")
                    break
                handler = handlers.get(choice)
                if handler is None:
                    print_error("无效选项，请输入 1-13")
                    continue
                try:
                    handler()
                except EOFError:
                    print("\n输入结束，正在保存并退出...")
                    _save_on_exit()
                    break
                except KeyboardInterrupt:
                    print("\n操作已取消，返回菜单。")
                    _save_on_exit()
                    continue
                except Exception as exc:  # noqa: BLE001 – 菜单不崩溃
                    print_error("发生异常：{0}".format(exc))
                pause()
            except EOFError:
                print("\n输入结束，正在保存...")
                _save_on_exit()
                print("已保存，程序退出。")
                break
            except KeyboardInterrupt:
                print("\n检测到中断，正在保存...")
                _save_on_exit()
                print("已保存，程序退出。")
                break
    finally:
        _save_on_exit()


if __name__ == "__main__":
    main()
