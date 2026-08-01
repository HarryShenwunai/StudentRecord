"""Unit tests for PostgresBackend reconnect / keepalive helpers (no real PG)."""

from __future__ import annotations

import threading
from typing import Any, List, Optional
from unittest.mock import MagicMock

from db.postgres_store import PostgresBackend
from web_app import _is_db_operational_error, create_app


class OperationalError(Exception):
    """Stand-in for psycopg.OperationalError."""


class _FakeCursor:
    def __init__(self, conn: "_FakeConn") -> None:
        self._conn = conn

    def __enter__(self) -> "_FakeCursor":
        return self

    def __exit__(self, *args: Any) -> None:
        return None

    def execute(self, sql: str, params: Any = None) -> None:
        self._conn._on_execute(sql, params)

    def fetchone(self) -> Optional[tuple]:
        return self._conn._fetchone_result

    def fetchall(self) -> List[tuple]:
        return []


class _FakeConn:
    def __init__(self, *, closed: int = 0, fail_select: bool = False) -> None:
        self.closed = closed
        self.fail_select = fail_select
        self.close_calls = 0
        self._fetchone_result: Optional[tuple] = None

    def cursor(self) -> _FakeCursor:
        if self.closed:
            raise OperationalError("the connection is closed")
        return _FakeCursor(self)

    def _on_execute(self, sql: str, params: Any = None) -> None:
        if self.closed:
            raise OperationalError("the connection is closed")
        if self.fail_select and "SELECT 1" in sql:
            raise OperationalError("server closed the connection")
        # get_user_by_id style query — return no row by default
        self._fetchone_result = None

    def close(self) -> None:
        self.closed = 1
        self.close_calls += 1

    def commit(self) -> None:
        pass


class _FakePsycopg:
    OperationalError = OperationalError


def _make_backend(
    initial: Optional[_FakeConn] = None,
    *,
    connect_factory=None,
) -> PostgresBackend:
    backend = object.__new__(PostgresBackend)
    backend._psycopg = _FakePsycopg()
    backend._url = "postgresql://fake/db"
    backend._lock = threading.RLock()
    backend._conn = initial if initial is not None else _FakeConn()
    connect_calls: List[dict] = []
    backend._connect_calls = connect_calls  # type: ignore[attr-defined]

    def _connect() -> _FakeConn:
        kwargs = {
            "keepalives": 1,
            "keepalives_idle": 30,
            "keepalives_interval": 10,
            "keepalives_count": 3,
        }
        connect_calls.append(kwargs)
        if connect_factory is not None:
            return connect_factory()
        return _FakeConn()

    backend._connect = _connect  # type: ignore[method-assign]
    return backend


def test_connect_passes_keepalive_kwargs():
    """_connect should request TCP keepalives (verified via real method + mock psycopg)."""
    backend = object.__new__(PostgresBackend)
    backend._url = "postgresql://example/db"
    mock_psycopg = MagicMock()
    mock_conn = MagicMock()
    mock_psycopg.connect.return_value = mock_conn
    backend._psycopg = mock_psycopg

    result = PostgresBackend._connect(backend)

    assert result is mock_conn
    _, kwargs = mock_psycopg.connect.call_args
    assert kwargs["keepalives"] == 1
    assert kwargs["keepalives_idle"] == 30
    assert kwargs["keepalives_interval"] == 10
    assert kwargs["keepalives_count"] == 3
    assert kwargs["connect_timeout"] == 10
    assert kwargs["autocommit"] is False


def test_ensure_conn_reconnects_when_closed():
    closed = _FakeConn(closed=1)
    fresh = _FakeConn(closed=0)
    backend = _make_backend(closed, connect_factory=lambda: fresh)

    backend._ensure_conn()

    assert backend._conn is fresh
    assert len(backend._connect_calls) == 1  # type: ignore[attr-defined]
    assert closed.close_calls == 1


def test_ensure_conn_reconnects_when_select_probe_fails():
    stale = _FakeConn(closed=0, fail_select=True)
    fresh = _FakeConn(closed=0)
    backend = _make_backend(stale, connect_factory=lambda: fresh)

    backend._ensure_conn()

    assert backend._conn is fresh
    assert stale.close_calls == 1


def test_ensure_conn_force_always_reconnects():
    ok = _FakeConn(closed=0)
    fresh = _FakeConn(closed=0)
    backend = _make_backend(ok, connect_factory=lambda: fresh)

    backend._ensure_conn(force=True)

    assert backend._conn is fresh
    assert ok.close_calls == 1


def test_get_user_by_id_retries_once_after_operational_error():
    """Healthy probe, then body raises once → force reconnect → success."""
    user_row = (
        "u1",
        "admin",
        "hash",
        "admin",
        True,
        "2020-01-01",
        None,
        "",
    )
    attempts = {"cursor": 0}
    reconnects: List[_FakeConn] = []

    class ProbeOkThenFail(_FakeConn):
        def cursor(self) -> _FakeCursor:
            attempts["cursor"] += 1
            # 1st = SELECT 1 in _ensure_conn; 2nd = method body → fail
            if attempts["cursor"] == 2:
                raise OperationalError("the connection is closed")
            return _FakeCursor(self)

    def make_live() -> _FakeConn:
        conn = _FakeConn(closed=0)

        def on_execute(sql: str, params: Any = None) -> None:
            if "SELECT 1" in sql:
                conn._fetchone_result = (1,)
            elif "FROM users WHERE id" in sql:
                conn._fetchone_result = user_row
            else:
                conn._fetchone_result = None

        conn._on_execute = on_execute  # type: ignore[method-assign]
        return conn

    after = make_live()

    def reconnect_factory() -> _FakeConn:
        reconnects.append(after)
        return after

    backend = _make_backend(ProbeOkThenFail(closed=0), connect_factory=reconnect_factory)
    user = backend.get_user_by_id("u1")

    assert user is not None
    assert user.id == "u1"
    assert user.username == "admin"
    assert len(reconnects) == 1


def test_is_db_operational_error_by_name():
    assert _is_db_operational_error(OperationalError("closed"))
    assert not _is_db_operational_error(ValueError("nope"))


def test_before_request_degrades_on_persistent_db_error(tmp_path):
    """If get_user_by_id keeps raising OperationalError, redirect to login (no 500)."""
    data_file = str(tmp_path / "web_data.json")
    app = create_app(data_path=data_file, database_url="memory://")
    app.config["TESTING"] = True

    class BoomBackend:
        def get_user_by_id(self, user_id: str):
            raise OperationalError("the connection is closed")

    app.config["AUTH_SERVICE"].backend = BoomBackend()  # type: ignore[assignment]

    with app.test_client() as client:
        with client.session_transaction() as sess:
            sess["user_id"] = "someone"
        resp = client.get("/summary", follow_redirects=False)
        assert resp.status_code in (302, 303)
        assert "/login" in (resp.headers.get("Location") or "")
        # Session cleared
        with client.session_transaction() as sess:
            assert "user_id" not in sess
