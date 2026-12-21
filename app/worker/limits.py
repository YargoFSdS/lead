"""Limites de taxa (stub da Fase 0; T7 substitui). Spec 00, §5.9."""

from app.core.clock import Clock
from app.core.settings import Settings
from app.domain.ports import RateLimits
from app.providers.fakes import FakeRateLimits


def build_rate_limits(settings: Settings, *, clock: Clock) -> RateLimits:
    return FakeRateLimits()
