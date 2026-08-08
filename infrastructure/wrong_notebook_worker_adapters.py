"""Infrastructure adapters for the wrong-notebook worker ports.

Legacy R2/Vision clients live behind these adapters during migration.  The
application worker service receives only the small ports below and never
imports presentation-era ``services`` modules itself.
"""

from __future__ import annotations

from typing import Any


class LegacyWrongNotebookStoragePort:
    def presigned_get(self, object_key: str, *, expires_in: int, client: Any = None) -> str:
        from services import object_storage_service

        return object_storage_service.generate_presigned_get(
            object_key, expires_in=expires_in, client=client,
        )

    def delete_object(self, object_key: str, *, client: Any = None) -> None:
        from services import object_storage_service

        object_storage_service.delete_object(object_key, client=client)


class LegacyWrongNotebookAIPort:
    def transcribe_from_image_url(self, backend: Any, image_url: str, *, school_grade: str = "") -> Any:
        from services import wrong_notebook_ai_service

        return wrong_notebook_ai_service.transcribe_from_image_url(
            backend, image_url, school_grade=school_grade,
        )


def build_wrong_notebook_worker_ports() -> tuple[LegacyWrongNotebookStoragePort, LegacyWrongNotebookAIPort]:
    return LegacyWrongNotebookStoragePort(), LegacyWrongNotebookAIPort()


def build_wrong_notebook_media_storage() -> Any:
    from infrastructure.object_storage import LocalPrivateStorage

    return LocalPrivateStorage()
