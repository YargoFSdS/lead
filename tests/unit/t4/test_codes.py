"""R10: códigos de falha do fetcher, tabela para FetchStatus e retentabilidade. Sem rede."""

from __future__ import annotations

from dataclasses import FrozenInstanceError
from datetime import UTC, datetime

import pytest

from app.domain.enums import FetchStatus
from app.domain.fetching import RETRYABLE_HTTP_STATUSES
from app.domain.models import FetchedPage
from app.providers.http.codes import (
    FETCH_STATUS_BY_CODE,
    FetchCode,
    FetchOutcome,
    code_is_retryable,
)

# Tabela normativa de R10 (spec 04 §6.1): código -> (FetchStatus, retentável).
# HTTP_STATUS fica de fora: a retentabilidade depende do status HTTP (teste à parte).
R10_TABLE: list[tuple[FetchCode, FetchStatus, bool]] = [
    (FetchCode.INVALID_URL, FetchStatus.BLOCKED_SSRF, False),
    (FetchCode.SCHEME_NOT_ALLOWED, FetchStatus.BLOCKED_SSRF, False),
    (FetchCode.CREDENTIALS_IN_URL, FetchStatus.BLOCKED_SSRF, False),
    (FetchCode.HOST_NOT_ALLOWED, FetchStatus.BLOCKED_SSRF, False),
    (FetchCode.PORT_NOT_ALLOWED, FetchStatus.BLOCKED_SSRF, False),
    (FetchCode.ADDRESS_BLOCKED, FetchStatus.BLOCKED_SSRF, False),
    (FetchCode.ADDRESS_MISMATCH, FetchStatus.BLOCKED_SSRF, False),
    (FetchCode.ROBOTS_DISALLOWED, FetchStatus.BLOCKED_ROBOTS, False),
    (FetchCode.ROBOTS_DELAY_EXCEEDED, FetchStatus.BLOCKED_ROBOTS, False),
    (FetchCode.DNS_ERROR, FetchStatus.NETWORK_ERROR, True),
    (FetchCode.CONNECT_ERROR, FetchStatus.NETWORK_ERROR, True),
    (FetchCode.PROTOCOL_ERROR, FetchStatus.NETWORK_ERROR, True),
    (FetchCode.DNS_NOT_FOUND, FetchStatus.NETWORK_ERROR, False),
    (FetchCode.TLS_ERROR, FetchStatus.NETWORK_ERROR, False),
    (FetchCode.TIMEOUT, FetchStatus.TIMEOUT, True),
    (FetchCode.ROBOTS_UNAVAILABLE, FetchStatus.TIMEOUT, True),
    (FetchCode.TOO_MANY_REDIRECTS, FetchStatus.TOO_MANY_REDIRECTS, False),
    (FetchCode.RESPONSE_TOO_LARGE, FetchStatus.TOO_LARGE, False),
    (FetchCode.MIME_NOT_ALLOWED, FetchStatus.UNSUPPORTED_MIME, False),
    (FetchCode.ENCODING_NOT_ALLOWED, FetchStatus.UNSUPPORTED_MIME, False),
]


def test_tabela_cobre_os_21_codigos() -> None:
    assert set(FETCH_STATUS_BY_CODE) == set(FetchCode)
    assert len(FetchCode) == 21


def test_tabela_usa_so_valores_de_fetchstatus() -> None:
    assert all(isinstance(v, FetchStatus) for v in FETCH_STATUS_BY_CODE.values())


@pytest.mark.parametrize(("code", "status", "retryable"), R10_TABLE)
def test_linha_da_tabela_r10(code: FetchCode, status: FetchStatus, retryable: bool) -> None:
    assert FETCH_STATUS_BY_CODE.get(code) == status
    assert code_is_retryable(code, None) is retryable


def test_http_status_codigo_de_mapeamento() -> None:
    assert FETCH_STATUS_BY_CODE.get(FetchCode.HTTP_STATUS) == FetchStatus.HTTP_ERROR


@pytest.mark.parametrize("http_status", sorted(RETRYABLE_HTTP_STATUSES))
def test_http_status_retentavel(http_status: int) -> None:
    assert code_is_retryable(FetchCode.HTTP_STATUS, http_status) is True


@pytest.mark.parametrize("http_status", [401, 403, 404, 410, None])
def test_http_status_definitivo(http_status: int | None) -> None:
    assert code_is_retryable(FetchCode.HTTP_STATUS, http_status) is False


def _falha(text: str | None = None) -> FetchOutcome:
    pagina = FetchedPage(
        requested_url="https://exemplo.test/",
        final_url="https://exemplo.test/",
        status=FetchStatus.TIMEOUT,
        text=text,
        fetched_at=datetime(2026, 12, 22, tzinfo=UTC),
    )
    return FetchOutcome(page=pagina, code=FetchCode.TIMEOUT)


def test_fetchoutcome_e_imutavel() -> None:
    desfecho = _falha()
    with pytest.raises(FrozenInstanceError):
        desfecho.code = FetchCode.DNS_ERROR  # type: ignore[misc]


def test_repr_de_falha_nao_traz_texto() -> None:
    desfecho = _falha(text=None)
    assert desfecho.page.text is None
    assert "text='" not in repr(desfecho)
