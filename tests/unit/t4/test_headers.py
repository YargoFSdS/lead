"""R9 e R10: cabeçalhos da requisição e Retry-After (sem rede)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.core.errors import ConfigError
from app.providers.http.headers import (
    RETRY_AFTER_MAX_SECONDS,
    parse_retry_after,
    request_headers,
    validate_user_agent,
)

NOW = datetime(2026, 12, 22, 12, 0, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    "valor", ["", "   ", "Bot\n", "Bot\x7f", "Bot\x00", "\tBot", " Bot", "Bot ", " Bot/1 "]
)
def test_user_agent_invalido_levanta_erro_de_configuracao(valor: str) -> None:
    with pytest.raises(ConfigError) as info:
        validate_user_agent(valor)
    assert info.value.code == "FETCH_USER_AGENT_NOT_CONFIGURED"
    assert info.value.retryable is False


def test_user_agent_valido_devolve_o_proprio_valor() -> None:
    assert validate_user_agent("LeadIntelBot/0.1 (+https://operador.example/bot)") == (
        "LeadIntelBot/0.1 (+https://operador.example/bot)"
    )


def test_cabecalhos_de_pagina_tem_exatamente_as_chaves_de_r9() -> None:
    cabecalhos = request_headers("Bot/1", "h.example", robots=False)
    assert cabecalhos == {
        "Host": "h.example",
        "User-Agent": "Bot/1",
        "Accept": "text/html,application/xhtml+xml;q=0.9",
        "Accept-Language": "pt-BR,pt;q=0.9,en;q=0.5",
        "Accept-Encoding": "gzip",
        "Connection": "close",
    }


def test_cabecalhos_de_robots_trocam_so_o_accept() -> None:
    pagina = request_headers("Bot/1", "h.example", robots=False)
    robots = request_headers("Bot/1", "h.example", robots=True)
    assert robots["Accept"] == "text/plain,*/*;q=0.1"
    assert {k: v for k, v in robots.items() if k != "Accept"} == {
        k: v for k, v in pagina.items() if k != "Accept"
    }


def test_retry_after_em_segundos_inteiros() -> None:
    assert parse_retry_after("120", now=NOW) == 120.0


def test_retry_after_acima_do_teto_vai_para_3600() -> None:
    assert RETRY_AFTER_MAX_SECONDS == 3600.0
    assert parse_retry_after("999999", now=NOW) == 3600.0


@pytest.mark.parametrize("valor", ["abc", "", None, "-5"])
def test_retry_after_invalido_vira_none(valor: str | None) -> None:
    assert parse_retry_after(valor, now=NOW) is None


def test_retry_after_data_http_no_futuro_vira_diferenca_em_segundos() -> None:
    futuro = NOW + timedelta(seconds=90)
    data = futuro.strftime("%a, %d %b %Y %H:%M:%S GMT")
    assert parse_retry_after(data, now=NOW) == 90.0


def test_retry_after_data_http_no_passado_vira_zero() -> None:
    passado = NOW - timedelta(seconds=90)
    data = passado.strftime("%a, %d %b %Y %H:%M:%S GMT")
    assert parse_retry_after(data, now=NOW) == 0.0


@pytest.mark.parametrize("valor", ["Bot\u00e9", "Bot\ud800", "Bot\u2603"])
def test_user_agent_nao_ascii_levanta_erro_de_configuracao(valor: str) -> None:
    with pytest.raises(ConfigError):
        validate_user_agent(valor)
