"""Small transaction boundary abstraction for application services."""

from __future__ import annotations

from collections.abc import Callable
from typing import Protocol, Self


class UnitOfWork(Protocol):
    def commit(self) -> None: ...
    def rollback(self) -> None: ...
    def __enter__(self) -> Self: ...
    def __exit__(self, exc_type, exc, traceback) -> None: ...


class MemoryUnitOfWork:
    """Test UoW that executes registered callbacks only on commit."""

    def __init__(self) -> None:
        self._commit_callbacks: list[Callable[[], None]] = []
        self._rollback_callbacks: list[Callable[[], None]] = []
        self.committed = False
        self.rolled_back = False

    def on_commit(self, callback: Callable[[], None]) -> None:
        self._commit_callbacks.append(callback)

    def on_rollback(self, callback: Callable[[], None]) -> None:
        self._rollback_callbacks.append(callback)

    def commit(self) -> None:
        for callback in self._commit_callbacks:
            callback()
        self.committed = True

    def rollback(self) -> None:
        for callback in self._rollback_callbacks:
            callback()
        self.rolled_back = True

    def __enter__(self) -> Self:
        return self

    def __exit__(self, exc_type, exc, traceback) -> None:
        if exc_type is None:
            self.commit()
        else:
            self.rollback()
