"""Supressão (stub da Fase 0; T8 substitui). Spec 00, §5.9."""

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.settings import Settings
from app.domain.ports import SuppressionChecker
from app.providers.fakes import FakeSuppressionChecker


def build_suppression_checker(
    settings: Settings, *, session_factory: async_sessionmaker[AsyncSession]
) -> SuppressionChecker:
    return FakeSuppressionChecker()
