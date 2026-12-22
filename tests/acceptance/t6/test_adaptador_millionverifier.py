"""Adaptador do MillionVerifier (spec 06, §7.3, R18): quatro `@R18` ligados por nome (T6-16).

Sem rede e sem chave real: a chamada HTTP é interceptada pelo `respx` e a chave é a de teste.
O esqueleto de `verify` levanta `NotImplementedError("T6: MillionVerifierEmailVerifier.verify")`
até a T6-17 e a T6-18.
"""

from __future__ import annotations

import json
import re
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx
from pytest_bdd import given, parsers, scenario, then, when

from app.core.clock import FrozenClock
from app.core.errors import AppError
from app.core.tariffs import load_tariffs
from app.providers.email.millionverifier import MillionVerifierEmailVerifier
from app.providers.fakes import FakeBudgetGate
from tests.conftest import TEST_NOW

_FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "t6" / "millionverifier"
_CHAVE = "chave-de-teste-nao-real"
_URL_ADAPTADOR = "https://api.millionverifier.com/api/v3"
_PARAMETROS = frozenset({"api", "email", "timeout"})
_ROTA = r"^https://api\.millionverifier\.com/api/v3(\?.*)?$"


@pytest.fixture(autouse=True)
def _log(log_lines: list[str]) -> list[str]:
    return log_lines


@pytest.fixture
def estado() -> dict[str, Any]:
    return {}


@scenario(
    "t6/verificacao_email_paga.feature",
    "adaptador MillionVerifier traduz a resposta documentada",
)
def test_adaptador_millionverifier_traduz_a_resposta_documentada() -> None:
    """Esquema: cada fixture gravada vira o estado e a unidade cobrada da spec §5.6."""


@scenario(
    "t6/verificacao_email_paga.feature",
    "a chave do provedor e o endereço nunca vão para o log",
)
def test_a_chave_do_provedor_e_o_endereco_nunca_vao_para_o_log() -> None:
    """Requisição GET com a chave na query, sem chave nem e-mail no log."""


@scenario(
    "t6/verificacao_email_paga.feature",
    "resposta malformada do provedor não vira estado inventado",
)
def test_resposta_malformada_do_provedor_nao_vira_estado_inventado() -> None:
    """Corpo sem `result` vira falha temporária, nunca um estado."""


@scenario(
    "t6/verificacao_email_paga.feature",
    "falha da chamada vira o erro de provedor da classe certa",
)
def test_falha_da_chamada_vira_o_erro_de_provedor_da_classe_certa() -> None:
    """Esquema: timeout, 429, 503, 401 e 400 viram a classe e o código da spec §5.5."""


# --- Dado ----------------------------------------------------------------------------------------


@given(
    parsers.re(
        r'a resposta gravada "(?P<fixture>[^"]*)" do MillionVerifier para "(?P<email>[^"]*)"'
    )
)
def _dado_resposta_gravada(fixture: str, email: str, estado: dict[str, Any]) -> None:
    corpo = json.loads((_FIXTURES / fixture).read_text(encoding="utf-8"))
    estado["resposta"] = httpx.Response(200, json=corpo)
    estado["email"] = email


@given(parsers.re(r"que o MillionVerifier responde com (?P<resposta>.+)"))
def _dado_responde_com(resposta: str, estado: dict[str, Any]) -> None:
    if resposta == "tempo esgotado":
        estado["efeito"] = httpx.ReadTimeout("t")
        return
    casamento = re.fullmatch(r"HTTP (\d{3})", resposta)
    assert casamento is not None, f"resposta de teste desconhecida: {resposta}"
    estado["resposta"] = httpx.Response(int(casamento.group(1)))


# --- Quando --------------------------------------------------------------------------------------


@when(parsers.re(r'o adaptador MillionVerifier verifica "(?P<email>[^"]*)"'))
def _quando_adaptador_verifica(
    email: str,
    estado: dict[str, Any],
    run: Callable[[Awaitable[Any]], Any],
) -> None:
    gate = FakeBudgetGate(load_tariffs(), FrozenClock(TEST_NOW))
    with respx.mock(assert_all_mocked=True) as roteador:
        rota = roteador.get(url__regex=_ROTA)
        if "efeito" in estado:
            rota.mock(side_effect=estado["efeito"])
        else:
            rota.mock(return_value=estado["resposta"])
        run(_executa_verificacao(email, gate, estado))
        if rota.calls:
            estado["requisicao"] = rota.calls.last.request


async def _executa_verificacao(email: str, gate: FakeBudgetGate, estado: dict[str, Any]) -> None:
    cliente = httpx.AsyncClient()
    try:
        adaptador = MillionVerifierEmailVerifier(api_key=_CHAVE, client=cliente)
        try:
            async with gate.charge(
                job_id=None, provider="millionverifier", operation="verify"
            ) as cobranca:
                estado["cobranca"] = cobranca
                estado["resultado"] = await adaptador.verify(email)
        except AppError as erro:
            estado["erro"] = erro
    finally:
        await cliente.aclose()


# --- Então ---------------------------------------------------------------------------------------


@then(parsers.re(r"o resultado tem estado (?P<estado_esperado>\w+)"))
def _entao_resultado_tem_estado(estado_esperado: str, estado: dict[str, Any]) -> None:
    assert "resultado" in estado, "o adaptador não devolveu resultado"
    assert str(estado["resultado"].status) == estado_esperado


@then(parsers.re(r"o adaptador informa (?P<unidades>\d+) unidade cobrada"))
def _entao_informa_unidades(unidades: str, estado: dict[str, Any]) -> None:
    assert estado["cobranca"].actual_units == int(unidades)


_PADRAO_REQUISICAO = (
    r'a requisição foi um GET para "(?P<url>[^"]*)" '
    r'com os parâmetros "api", "email" e "timeout"'
)


@then(parsers.re(_PADRAO_REQUISICAO))
def _entao_requisicao_get(url: str, estado: dict[str, Any]) -> None:
    requisicao = estado.get("requisicao")
    assert requisicao is not None, "nenhuma requisição chegou ao provedor"
    assert requisicao.method == "GET"
    assert str(requisicao.url.copy_with(query=None)) == url
    assert set(requisicao.url.params.keys()) == _PARAMETROS


@then("a chave de API não aparece no log")
def _entao_chave_fora_do_log(log_lines: list[str]) -> None:
    assert not any(_CHAVE in linha for linha in log_lines)


@then(parsers.re(r'o texto "(?P<texto>[^"]*)" não aparece no log'))
def _entao_texto_fora_do_log(texto: str, log_lines: list[str]) -> None:
    assert not any(texto in linha for linha in log_lines)


@then(parsers.re(r'o adaptador falha de forma temporária com o código "(?P<codigo>[^"]*)"'))
def _entao_falha_temporaria(codigo: str, estado: dict[str, Any]) -> None:
    erro = estado.get("erro")
    assert isinstance(erro, AppError), "o adaptador não levantou erro de provedor"
    assert erro.retryable is True
    assert erro.code == codigo


@then(parsers.re(r'o adaptador levanta (?P<classe>\w+) com o código "(?P<codigo>[^"]*)"'))
def _entao_levanta_classe(classe: str, codigo: str, estado: dict[str, Any]) -> None:
    erro = estado.get("erro")
    assert type(erro).__name__ == classe
    assert erro.code == codigo
