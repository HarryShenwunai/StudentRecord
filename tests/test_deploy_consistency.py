"""Deployment entrypoint consistency: Procfile(s) and railway.toml must agree.

Root-level files run from the repo root (hence ``--chdir student_homework_system``);
the student_homework_system/ variants run with that directory as app root.
Everything else — app factory, bind, workers, threads, worker class, timeout —
must stay identical so there is only one source of truth for runtime flags.
"""

from __future__ import annotations

import os
import re

APP_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO_ROOT = os.path.dirname(APP_ROOT)
CHDIR_FLAG = "--chdir student_homework_system"


def _read(path: str) -> str:
    with open(path, "r", encoding="utf-8") as fh:
        return fh.read()


def _procfile_command(path: str) -> str:
    for line in _read(path).splitlines():
        line = line.strip()
        if line.startswith("web:"):
            return line[len("web:"):].strip()
    raise AssertionError("no web process entry in {0}".format(path))


def _railway_start_command(path: str) -> str:
    match = re.search(r'startCommand\s*=\s*"([^"]+)"', _read(path))
    assert match, "no startCommand in {0}".format(path)
    return match.group(1).strip()


def _norm(cmd: str) -> str:
    return re.sub(r"\s+", " ", cmd).strip()


def test_root_procfile_matches_root_railway():
    proc = _procfile_command(os.path.join(REPO_ROOT, "Procfile"))
    rail = _railway_start_command(os.path.join(REPO_ROOT, "railway.toml"))
    assert _norm(proc) == _norm(rail)


def test_appdir_procfile_matches_appdir_railway():
    proc = _procfile_command(os.path.join(APP_ROOT, "Procfile"))
    rail = _railway_start_command(os.path.join(APP_ROOT, "railway.toml"))
    assert _norm(proc) == _norm(rail)


def test_root_and_appdir_commands_differ_only_by_chdir():
    root_cmd = _norm(_procfile_command(os.path.join(REPO_ROOT, "Procfile")))
    app_cmd = _norm(_procfile_command(os.path.join(APP_ROOT, "Procfile")))
    for cmd in (root_cmd, app_cmd):
        assert cmd.startswith("gunicorn ")
        assert "web_app:create_app()" in cmd
        assert "--bind 0.0.0.0:$PORT" in cmd
    assert CHDIR_FLAG in root_cmd
    assert "--chdir" not in app_cmd
    # Strip the only allowed difference; every other flag must match exactly.
    assert _norm(root_cmd.replace(CHDIR_FLAG, "")) == app_cmd


def test_railway_healthcheck_matches_app_route():
    for path in (
        os.path.join(REPO_ROOT, "railway.toml"),
        os.path.join(APP_ROOT, "railway.toml"),
    ):
        assert 'healthcheckPath = "/health"' in _read(path)
