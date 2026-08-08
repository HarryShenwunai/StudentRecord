"""Create a store backend from DATABASE_URL."""

from __future__ import annotations

import os
import re
from typing import Any, Optional, Tuple
from urllib.parse import urlparse, unquote

from db.sqlalchemy_store import SqlAlchemyBackend
from infrastructure.persistence.errors import SchemaNotReadyError


class DatabaseConnectionError(RuntimeError):
    """Raised when PostgreSQL cannot be reached or authenticated."""


def normalize_database_url(url: Optional[str] = None) -> str:
    """Return trimmed URL from arg or env; empty if unset.

    Railway (and some Heroku-style plugins) may inject ``postgres://``;
    rewrite to ``postgresql://`` for psycopg compatibility.
    Remote hosts also get ``sslmode=require`` when missing (Railway needs SSL).
    """
    raw = url if url is not None else os.environ.get("DATABASE_URL", "")
    text = (raw or "").strip()
    if text.startswith("postgres://"):
        text = "postgresql://" + text[len("postgres://") :]
    if text.startswith("postgresql://") and "sslmode=" not in text.lower():
        host = (urlparse(text).hostname or "").lower()
        if host and host not in ("localhost", "127.0.0.1", "::1"):
            sep = "&" if "?" in text else "?"
            text = text + sep + "sslmode=require"
    return text


def is_memory_url(url: str) -> bool:
    text = (url or "").strip().lower()
    return text in ("memory", "memory://", "mem://")


def _mask_url(url: str) -> str:
    """Hide password in URL for display."""
    return re.sub(r":([^:@/]+)@", ":***@", url, count=1)


def explain_connection_failure(url: str, exc: BaseException) -> str:
    """Build a Chinese, actionable error message for PG connection failures."""
    parsed = urlparse(url)
    username = unquote(parsed.username or "") or "(未指定用户)"
    dbname = (parsed.path or "/").lstrip("/") or "(未指定库名)"
    host = parsed.hostname or "localhost"
    port = parsed.port or 5432
    masked = _mask_url(url)
    text = str(exc)
    lines = [
        "无法连接 PostgreSQL。",
        "连接串（密码已隐藏）：{0}".format(masked),
        "解析：用户={0} 主机={1} 端口={2} 数据库={3}".format(
            username, host, port, dbname
        ),
        "原始错误：{0}".format(text.splitlines()[0] if text else repr(exc)),
        "",
        "请检查：",
        "1) 用户名/密码是否为本机真实账号（README 里的 user:pass 只是占位符，不能直接用）",
        "2) 数据库是否已创建，例如：CREATE DATABASE homework;",
        "3) PostgreSQL 服务是否在 {0}:{1} 运行".format(host, port),
        "",
        "PowerShell 示例（请替换成你的账号）：",
        '  $env:DATABASE_URL = "postgresql://postgres:你的密码@localhost:5432/homework"',
        "本地快速试用（不连真实库）：",
        '  $env:DATABASE_URL = "memory://"',
    ]
    if username in ("user", "username", "your_user") or (
        parsed.password and unquote(parsed.password) in ("pass", "password", "your_password")
    ):
        lines.insert(
            5,
            "提示：当前连接串看起来仍是文档占位符，请改成你安装 PostgreSQL 时设置的用户与密码。",
        )
    return "\n".join(lines)


def create_backend(database_url: Optional[str] = None) -> Any:
    """
    Build a backend.

    - ``memory://`` → shared SQLite/SQLAlchemy backend (tests/local)
    - ``postgresql://...`` / ``postgres://...`` → PostgreSQL
    """
    url = normalize_database_url(database_url)
    if not url:
        raise ValueError("未配置 DATABASE_URL")
    if is_memory_url(url):
        return SqlAlchemyBackend(url)
    if url.startswith("postgres://") or url.startswith("postgresql://"):
        try:
            return SqlAlchemyBackend(url, create_schema=False)
        except SchemaNotReadyError as exc:
            raise DatabaseConnectionError(str(exc)) from exc
        except Exception as exc:  # noqa: BLE001 – surface as friendly error
            raise DatabaseConnectionError(explain_connection_failure(url, exc)) from exc
    raise ValueError(
        "不支持的 DATABASE_URL（请使用 postgresql://... 或 memory://）：{0}".format(
            url.split("@")[-1] if "@" in url else url
        )
    )


def try_create_backend(database_url: Optional[str] = None) -> Tuple[Any, Optional[str]]:
    """Return ``(backend, None)`` or ``(None, error_message)``."""
    try:
        return create_backend(database_url), None
    except DatabaseConnectionError as exc:
        return None, str(exc)
    except ValueError as exc:
        return None, str(exc)
