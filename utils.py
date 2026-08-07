"""Input helpers, validation, and ID/time utilities."""

from __future__ import annotations

import os
import random
import string
import sys
from datetime import datetime
from typing import Optional, Tuple


def load_dotenv_file(path: Optional[str] = None, *, override: bool = False) -> bool:
    """Load ``KEY=VALUE`` pairs from a local ``.env`` into ``os.environ``.

    Does not override keys already set in the process environment unless
    ``override`` is True. Returns True when the file existed and was read.
    """
    if path is None:
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
    if not os.path.isfile(path):
        return False
    try:
        with open(path, encoding="utf-8") as handle:
            for raw in handle:
                line = raw.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, _, value = line.partition("=")
                key = key.strip()
                if not key:
                    continue
                value = value.strip()
                if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                    value = value[1:-1]
                if override or key not in os.environ:
                    os.environ[key] = value
    except OSError:
        return False
    return True


def now_str() -> str:
    """Return current local time as YYYY-MM-DD HH:MM:SS."""
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def today_str() -> str:
    """Return today's date as YYYY-MM-DD."""
    return datetime.now().strftime("%Y-%m-%d")


def generate_id(prefix: str = "R") -> str:
    """Generate a unique-ish id: prefix + timestamp + random suffix."""
    stamp = datetime.now().strftime("%Y%m%d%H%M%S")
    suffix = "".join(random.choices(string.ascii_uppercase + string.digits, k=4))
    return "{0}{1}{2}".format(prefix, stamp, suffix)


def is_non_empty(value: Optional[str]) -> bool:
    """Return True if value is a non-empty string after strip."""
    return isinstance(value, str) and bool(value.strip())


def require_non_empty(value: Optional[str], field_name: str = "输入") -> Tuple[bool, str]:
    """Validate non-empty string. Returns (ok, error_message)."""
    if not is_non_empty(value):
        return False, "{0}不能为空".format(field_name)
    return True, ""


def parse_float(raw: str) -> Tuple[bool, Optional[float], str]:
    """Parse float without raising. Returns (ok, value, error)."""
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return False, None, "请输入数字"
    try:
        return True, float(str(raw).strip()), ""
    except (TypeError, ValueError):
        return False, None, "无效的数字格式"


def parse_int(raw: str) -> Tuple[bool, Optional[int], str]:
    """Parse int without raising. Returns (ok, value, error)."""
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return False, None, "请输入整数"
    try:
        text = str(raw).strip()
        # reject floats like 1.5
        if "." in text:
            return False, None, "无效的整数格式"
        return True, int(text), ""
    except (TypeError, ValueError):
        return False, None, "无效的整数格式"


def parse_accuracy(raw) -> Tuple[bool, Optional[float], str]:
    """Parse accuracy in [0, 1].

    Accepts decimals (``0.8``) and fractions (``1/2``, ``3/4``).
    Result is rounded to 6 decimal places. Returns (ok, value, error).
    """
    if isinstance(raw, bool):
        return False, None, "正确率格式无效"
    if isinstance(raw, (int, float)):
        value = float(raw)
    else:
        if raw is None:
            return False, None, "正确率格式无效"
        text = str(raw).strip()
        if not text:
            return False, None, "正确率格式无效"
        if "/" in text:
            parts = text.split("/")
            if len(parts) != 2:
                return False, None, "正确率格式无效"
            num_s, den_s = parts[0].strip(), parts[1].strip()
            if not num_s or not den_s:
                return False, None, "正确率格式无效"
            try:
                numerator = float(num_s)
                denominator = float(den_s)
            except (TypeError, ValueError):
                return False, None, "正确率格式无效"
            if denominator == 0.0:
                return False, None, "正确率分母不能为 0"
            value = numerator / denominator
        else:
            try:
                value = float(text)
            except (TypeError, ValueError):
                return False, None, "正确率格式无效"

    if value < 0.0 or value > 1.0:
        return False, None, "正确率必须在 0~1 之间"
    return True, round(value, 6), ""


def accuracy_from_counts(correct: int, wrong: int, *, decimals: int = 4) -> float:
    """Accuracy in [0, 1] from correct/wrong counts (``correct / (correct+wrong)``).

    Returns ``0.0`` when total is zero. Does not parse decimal/fraction strings;
    use ``parse_accuracy`` for those.
    """
    total = int(correct) + int(wrong)
    if total <= 0:
        return 0.0
    return round(int(correct) / total, decimals)


def format_accuracy_pct(value: Optional[float]) -> str:
    """Format accuracy in [0, 1] as a whole-number percent for web UI (e.g. ``75%``)."""
    if value is None:
        return "—"
    return "{0}%".format(int(round(float(value) * 100)))


def format_accuracy_delta_pct(value: Optional[float]) -> str:
    """Format an accuracy delta as signed percentage points (e.g. ``+5%``)."""
    if value is None:
        return "—"
    return "{0:+d}%".format(int(round(float(value) * 100)))


def parse_freq(raw: str) -> Tuple[bool, Optional[int], str]:
    """Parse frequency as non-negative int. Returns (ok, value, error)."""
    ok, value, err = parse_int(raw)
    if not ok or value is None:
        return False, None, err or "频次格式无效"
    if value < 0:
        return False, None, "错误频次不能为负数"
    return True, value, ""


def parse_date(raw: str) -> Tuple[bool, Optional[str], str]:
    """Validate YYYY-MM-DD date. Empty string is allowed as optional filter."""
    if raw is None:
        return False, None, "日期不能为空"
    text = str(raw).strip()
    if not text:
        return False, None, "日期不能为空"
    try:
        datetime.strptime(text, "%Y-%m-%d")
    except ValueError:
        return False, None, "日期格式应为年-月-日（例如 2026-07-01）"
    return True, text, ""


def prompt(message: str) -> str:
    """Print a Chinese prompt and return stripped user input.

    Re-raises EOFError / KeyboardInterrupt so the menu can exit cleanly
    instead of treating end-of-input as an empty (invalid) choice forever.
    """
    return input(message).strip()


def pause() -> None:
    """Wait for Enter before returning to menu.

    Skipped when stdin is not a TTY (piped / redirected input) so scripts
    do not stall or consume the next menu choice as the pause keypress.
    """
    if not sys.stdin.isatty():
        return
    try:
        input("按回车键返回菜单...")
    except (EOFError, KeyboardInterrupt):
        pass


def print_error(message: str) -> None:
    """Print a friendly error message."""
    print("[错误] {0}".format(message))


def print_ok(message: str) -> None:
    """Print a success message."""
    print("[成功] {0}".format(message))
