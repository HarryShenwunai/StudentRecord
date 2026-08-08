"""Repository for application settings."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from infrastructure.persistence.orm_models import AppSetting


class SettingsRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def get(self, key: str) -> str | None:
        row = self.session.get(AppSetting, key)
        return row.value if row is not None else None

    def set(self, key: str, value: str) -> AppSetting:
        row = self.session.get(AppSetting, key)
        if row is None:
            row = AppSetting(key=key, value=value)
            self.session.add(row)
        else:
            row.value = value
        return row

    def all(self) -> list[AppSetting]:
        return list(self.session.scalars(select(AppSetting).order_by(AppSetting.key)))
