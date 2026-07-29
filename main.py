"""学生作业与知识缺漏管理系统 – 命令行入口。"""

from __future__ import annotations

import atexit
import sys
from typing import Optional, Tuple

from models import PROGRESS_DISPLAY, VALID_PROGRESS, AppData, normalize_progress, progress_label
from services import defect_service, homework_service, stats_service, student_service
from storage import DEFAULT_DATA_FILE, ensure_data_file, load_data, save_data
from utils import (
    parse_accuracy,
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


def _autosave() -> None:
    """变更成功后自动保存。"""
    global _dirty
    try:
        save_data(DATA, DATA_PATH)
        _dirty = False
    except OSError as exc:
        print_error("自动保存失败：{0}".format(exc))


def _save_on_exit() -> None:
    """退出时保存，避免数据丢失。"""
    global _dirty
    if _dirty:
        try:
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
    print("6. 学习情况总结")
    print("7. 退出")
    print("-" * 48)


def handle_add_student() -> None:
    """菜单1：新增学生。"""
    print("\n【新增学生】")
    stu_id = prompt("学号（如 S001）：")
    name = prompt("姓名：")
    comment = prompt("备注（可空）：")
    ok, msg, _ = student_service.add_student(DATA, stu_id, name, comment)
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
    content = prompt("作业内容/范围：")
    acc_raw = prompt("正确率（0到1之间，如 0.8）：")
    performance = prompt("表现备注（可空）：")

    ok_acc, accuracy, err = parse_accuracy(acc_raw)
    if not ok_acc or accuracy is None:
        print_error(err)
        return

    ok, msg, _ = homework_service.add_homework(
        DATA, stu_id, date_raw, content, accuracy, performance
    )
    if ok:
        print_ok(msg)
        _mark_dirty()
        _autosave()
    else:
        print_error(msg)


def handle_add_defect() -> None:
    """菜单4：记录知识缺漏。"""
    print("\n【记录知识缺漏】")
    stu_id = prompt("学号：")
    module_name = prompt("知识点/模块名：")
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

    ok, msg, _ = defect_service.add_defect(
        DATA,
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
                print(
                    "  [{0}] {1} 正确率={2:.2f} 表现={3}".format(
                        h.date, h.content, h.accuracy, h.performance or "无"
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
    """菜单6：学习情况总结。"""
    print("\n【学习情况总结】")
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


def main() -> None:
    """加载数据、运行菜单循环，退出时确保保存。"""
    global DATA, DATA_PATH

    _setup_console_encoding()

    # 可选：python main.py [数据文件路径]
    if len(sys.argv) > 1:
        DATA_PATH = sys.argv[1]

    print("正在加载数据：{0}".format(DATA_PATH))
    ensure_data_file(DATA_PATH)
    DATA = load_data(DATA_PATH)
    print(
        "已加载：学生 {0} 人，作业 {1} 条，缺漏 {2} 条".format(
            len(DATA.students), len(DATA.homeworks), len(DATA.defects)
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
    }

    try:
        while True:
            try:
                print_menu()
                choice = prompt("请选择操作（1-7）：")
                if choice == "7":
                    print("正在保存并退出...")
                    _save_on_exit()
                    print("再见！")
                    break
                handler = handlers.get(choice)
                if handler is None:
                    print_error("无效选项，请输入 1-7")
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
