"""Unit tests for shared 60s teacher access key."""

from __future__ import annotations

import os

from auth.teacher_key import (
    STEP_SECONDS,
    current_code,
    seconds_remaining,
    time_counter,
    verify_code,
)


def test_current_code_verifies_in_window(monkeypatch):
    monkeypatch.setenv("TEACHER_ACCESS_SECRET", "unit-test-teacher-secret")
    now = 1_700_000_000.0
    code = current_code(now)
    assert len(code) == 6 and code.isdigit()
    ok, msg = verify_code(code, now)
    assert ok and msg == ""
    # Adjacent windows accepted
    assert verify_code(current_code(now - STEP_SECONDS), now)[0]
    assert verify_code(current_code(now + STEP_SECONDS), now)[0]


def test_wrong_and_empty_key_fail(monkeypatch):
    monkeypatch.setenv("TEACHER_ACCESS_SECRET", "unit-test-teacher-secret")
    now = 1_700_000_060.0
    assert not verify_code("", now)[0]
    assert not verify_code("abc123", now)[0]
    assert not verify_code("000000", now)[0]
    # Far from current window
    far = current_code(now + STEP_SECONDS * 5)
    assert not verify_code(far, now)[0]


def test_seconds_remaining_bounds():
    now = float(time_counter() * STEP_SECONDS + 12)
    rem = seconds_remaining(now)
    assert 1 <= rem <= STEP_SECONDS


def test_secret_from_env_differs(monkeypatch):
    monkeypatch.setenv("TEACHER_ACCESS_SECRET", "secret-a")
    a = current_code(1_700_000_000.0)
    monkeypatch.setenv("TEACHER_ACCESS_SECRET", "secret-b")
    b = current_code(1_700_000_000.0)
    assert a != b
