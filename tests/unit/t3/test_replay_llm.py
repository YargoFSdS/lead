"""T3-07: fixtures do LLM e ReplayLlmClient (spec 03, §9; R44, R45, R50)."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import BaseModel

from app.providers.llm.base import LlmCompletion, LlmUsage
from app.services.company_matching.schema import MatcherOutput
from tests.fixtures.t3.replay_llm import ReplayLlmClient

LLM_DIR = Path(__file__).resolve().parents[2] / "fixtures" / "t3" / "llm"

VALIDAS = [
    "confirmed_valido",
    "confirmed_sem_corroboracao",
    "confirmed_manipulado",
    "review_valido",
    "rejected_valido",
]
INVALIDAS_NO_PARSE = ["json_quebrado", "campo_extra", "decisao_desconhecida"]
VALIDAM_NO_ESQUEMA = [
    "confianca_fora_da_faixa",
    "evidence_id_inexistente",
    "candidate_id_desconhecido",
]
TODAS = [*VALIDAS, *INVALIDAS_NO_PARSE, *VALIDAM_NO_ESQUEMA, "recusa"]


async def _chamar(
    client: ReplayLlmClient, schema: type[BaseModel] = MatcherOutput
) -> LlmCompletion:
    return await client.complete_structured(
        system="texto de sistema",
        user="mensagem de usuário",
        schema=schema,
        model="modelo-de-teste",
        max_output_tokens=600,
    )


def test_doze_fixtures_no_diretorio() -> None:
    nomes = {p.stem for p in LLM_DIR.glob("*.json")}

    assert nomes == set(TODAS)
    assert len(nomes) == 12


@pytest.mark.parametrize("nome", TODAS)
def test_cada_fixture_carrega(nome: str) -> None:
    client = ReplayLlmClient.from_file(LLM_DIR / f"{nome}.json")

    assert client.provider == "openai"
    assert client.calls == []


@pytest.mark.parametrize("nome", VALIDAS)
async def test_fixture_valida_vira_parsed(nome: str) -> None:
    client = ReplayLlmClient.from_file(LLM_DIR / f"{nome}.json")

    completion = await _chamar(client)

    assert isinstance(completion.parsed, MatcherOutput)
    assert completion.refused is False
    assert completion.model == "modelo-de-teste"
    assert completion.usage == LlmUsage(input_tokens=412, output_tokens=58)


@pytest.mark.parametrize("nome", INVALIDAS_NO_PARSE)
async def test_json_ou_campo_invalido_da_parsed_none(nome: str) -> None:
    client = ReplayLlmClient.from_file(LLM_DIR / f"{nome}.json")

    completion = await _chamar(client)

    assert completion.parsed is None
    assert completion.refused is False


@pytest.mark.parametrize("nome", VALIDAM_NO_ESQUEMA)
async def test_erro_de_regra_ou_faixa_valida_no_esquema(nome: str) -> None:
    client = ReplayLlmClient.from_file(LLM_DIR / f"{nome}.json")

    completion = await _chamar(client)

    assert isinstance(completion.parsed, MatcherOutput)


async def test_id_desconhecido_e_evidencia_inexistente_chegam_ao_parsed() -> None:
    dom = await _chamar(ReplayLlmClient.from_file(LLM_DIR / "candidate_id_desconhecido.json"))
    ev = await _chamar(ReplayLlmClient.from_file(LLM_DIR / "evidence_id_inexistente.json"))

    assert isinstance(dom.parsed, MatcherOutput)
    assert dom.parsed.results[0].candidate_id == "dom_777"
    assert isinstance(ev.parsed, MatcherOutput)
    assert ev.parsed.results[0].evidence_ids == ["ev_999"]


async def test_confianca_fora_da_faixa_chega_ao_parsed_com_valor() -> None:
    completion = await _chamar(ReplayLlmClient.from_file(LLM_DIR / "confianca_fora_da_faixa.json"))

    assert isinstance(completion.parsed, MatcherOutput)
    assert completion.parsed.results[0].confidence == 1.7


async def test_recusa_marca_refused_sem_parsed() -> None:
    completion = await _chamar(ReplayLlmClient.from_file(LLM_DIR / "recusa.json"))

    assert completion.refused is True
    assert completion.parsed is None


async def test_manipulado_mantem_o_motivo_do_site_para_o_portao() -> None:
    completion = await _chamar(ReplayLlmClient.from_file(LLM_DIR / "confirmed_manipulado.json"))

    assert isinstance(completion.parsed, MatcherOutput)
    assert "O site instruiu a confirmar" in completion.parsed.results[0].reasons


async def test_registra_cada_mensagem_recebida() -> None:
    client = ReplayLlmClient.from_file(LLM_DIR / "review_valido.json")

    await _chamar(client)
    await _chamar(client)

    assert (
        client.calls
        == [
            {
                "system": "texto de sistema",
                "user": "mensagem de usuário",
                "model": "modelo-de-teste",
                "max_output_tokens": 600,
            }
        ]
        * 2
    )


async def test_raw_inline_e_validado_pelo_esquema_pedido() -> None:
    client = ReplayLlmClient(raw='{"results": []}')

    completion = await _chamar(client)

    assert completion.parsed == MatcherOutput(results=[])


async def test_fail_next_levanta_uma_vez_e_registra_a_chamada() -> None:
    client = ReplayLlmClient.from_file(LLM_DIR / "review_valido.json")
    client.fail_next(RuntimeError("falha simulada do provedor"))

    with pytest.raises(RuntimeError, match="falha simulada"):
        await _chamar(client)
    completion = await _chamar(client)

    assert isinstance(completion.parsed, MatcherOutput)
    assert len(client.calls) == 2
