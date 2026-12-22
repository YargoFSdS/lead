"""Verificador de supressão sobre o Postgres (spec 08, §5.4, R26).

Recebe o valor já normalizado e calcula o hash por dentro. O valor e o hash só existem em memória
durante a chamada: nada é logado nem posto em exceção. Erro do repositório sempre propaga.
"""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.hashing import value_hash
from app.domain.enums import ContactType
from app.repositories import suppression as suppression_repo


class PostgresSuppressionChecker:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession], *, pepper: bytes) -> None:
        self._session_factory = session_factory
        self._pepper = pepper

    async def is_suppressed(self, contact_type: ContactType, normalized_value: str) -> bool:
        digest = value_hash(normalized_value, self._pepper)
        async with self._session_factory() as session:
            found = await suppression_repo.suppressed_hashes(session, contact_type, [digest])
        return digest in found

    async def filter_suppressed(
        self, items: Sequence[tuple[ContactType, str]]
    ) -> set[tuple[ContactType, str]]:
        by_type: dict[ContactType, set[str]] = {}
        for contact_type, value in items:
            by_type.setdefault(contact_type, set()).add(value)
        if not by_type:
            return set()
        suppressed: set[tuple[ContactType, str]] = set()
        async with self._session_factory() as session:
            for contact_type, values in by_type.items():
                by_hash = {value_hash(v, self._pepper): v for v in values}
                found = await suppression_repo.suppressed_hashes(
                    session, contact_type, list(by_hash)
                )
                suppressed.update((contact_type, by_hash[h]) for h in found if h in by_hash)
        return suppressed
