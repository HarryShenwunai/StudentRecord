"""Persistence-layer errors surfaced by readiness gates."""

from __future__ import annotations


class SchemaNotReadyError(RuntimeError):
    """Database is reachable but required migrations have not been applied."""

    def __init__(self, missing: tuple[str, ...], database_url: str = "") -> None:
        self.missing = tuple(missing)
        suffix = ", ".join(self.missing) or "unknown tables"
        super().__init__(
            "Database schema is not ready; apply Alembic migrations before starting "
            f"the application (missing: {suffix}). DATABASE_URL={_mask(database_url)}"
        )


def _mask(url: str) -> str:
    if not url:
        return "(unset)"
    if "@" not in url:
        return url
    prefix, suffix = url.rsplit("@", 1)
    if ":" in prefix:
        prefix = prefix.rsplit(":", 1)[0] + ":***"
    return prefix + "@" + suffix
