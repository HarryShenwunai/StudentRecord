"""Ports shared by application media commands and storage adapters.

The application layer depends on these small contracts rather than on a
concrete Local/S3 implementation.  The composition root injects an adapter
at process startup; tests can provide an in-memory implementation directly.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol


class ObjectStorageError(Exception):
    """Sanitized, stable storage failure exposed at the application boundary."""

    def __init__(self, code: str, message: str) -> None:
        self.code = str(code)
        self.message = str(message)[:300]
        super().__init__(self.message)


@dataclass(frozen=True)
class StoredObject:
    object_key: str
    path: str
    mime_type: str
    size_bytes: int
    sha256: str
    retention_until: datetime | None = None


class ObjectStorage(Protocol):
    backend: str

    def put_bytes(
        self,
        data: bytes,
        *,
        mime_type: str,
        object_key: str | None = None,
        retention_days: int | None = None,
    ) -> StoredObject: ...

    def read_bytes(self, object_key: str, *, max_bytes: int | None = None) -> bytes: ...

    def delete(self, object_key: str) -> None: ...

