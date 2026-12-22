"""Fábrica do EmailVerifier (stub da Fase 0; T6 substitui). Spec 00, §5.9."""

from app.core.settings import Settings
from app.domain.ports import EmailVerifier


def build_email_verifier(settings: Settings) -> EmailVerifier:
    raise NotImplementedError("T6: build_email_verifier")
