"""Verificador de supressão sobre o Postgres (spec 08, §5.4).

Nesta etapa os métodos são stubs; a lógica entra nas tarefas seguintes da T8.
"""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.domain.enums import ContactType


class PostgresSuppressionChecker:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession], *, pepper: bytes) -> None:
        self._session_factory = session_factory
        self._pepper = pepper

    async def is_suppressed(self, contact_type: ContactType, normalized_value: str) -> bool:
        raise NotImplementedError("T8: is_suppressed")

    async def filter_suppressed(
        self, items: Sequence[tuple[ContactType, str]]
    ) -> set[tuple[ContactType, str]]:
        raise NotImplementedError("T8: filter_suppressed")
