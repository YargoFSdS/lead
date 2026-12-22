"""Fábrica do EmailVerifier (spec 00 §5.9; spec 06 §5.5, D6-3 e D6-4)."""

import httpx

from app.core.errors import ConfigError
from app.core.settings import Settings
from app.domain.ports import EmailVerifier
from app.providers.email.millionverifier import MillionVerifierEmailVerifier


def build_email_verifier(settings: Settings) -> EmailVerifier:
    """Cria o verificador pago. O cliente HTTP é por processo e não é fechado (D6-3)."""
    if settings.email_verifier_provider == "millionverifier":
        client = httpx.AsyncClient(
            follow_redirects=False,
            trust_env=False,
            limits=httpx.Limits(
                max_connections=20, max_keepalive_connections=10, keepalive_expiry=30.0
            ),
        )
        return MillionVerifierEmailVerifier(
            api_key=settings.millionverifier_api_key.get_secret_value(), client=client
        )
    raise ConfigError(
        "provedor de verificação de e-mail desconhecido", error_code="CONFIG_EMAIL_VERIFIER"
    )
