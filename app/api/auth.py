"""Autenticação por chave de API (spec 08, §6 R1). Não loga; a chave nunca sai daqui."""

from __future__ import annotations

import hashlib
import hmac

from app.api.errors import ApiError, api_error


def _digest(value: str | None) -> bytes:
    # surrogatepass: texto com substitutos soltos não pode levantar UnicodeError.
    return hashlib.sha256((value or "").encode("utf-8", errors="surrogatepass")).digest()


def check_api_key(received: str | None, configured: str) -> None:
    """Levanta `API_UNAUTHORIZED` se a chave recebida não confere.

    Compara resumos SHA-256 em tempo constante, sempre uma vez, antes de decidir.
    Chave configurada vazia recusa tudo (falha fechada).
    """
    iguais = hmac.compare_digest(_digest(received), _digest(configured))
    if not configured or received is None or not iguais:
        raise _unauthorized()


def _unauthorized() -> ApiError:
    return api_error("API_UNAUTHORIZED")
