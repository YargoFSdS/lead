"""Idempotência de `POST /jobs` (spec 08, §6 R6, §8). Funções puras, sem banco."""

from __future__ import annotations

from decimal import Decimal
from uuid import UUID

import pytest

from app.api.errors import ApiError
from app.api.idempotency import (
    Fingerprint,
    Replay,
    decide,
    fingerprint,
    validate_idempotency_key,
)

IMPORT_ID = UUID("00000000-0000-4000-8000-000000000001")
OUTRO_IMPORT_ID = UUID("00000000-0000-4000-8000-000000000002")


def _fp(
    *,
    import_id: UUID = IMPORT_ID,
    max_companies: int | None = 5,
    budget: Decimal = Decimal("20"),
    search: bool = False,
    llm: bool = False,
    email: bool = False,
) -> Fingerprint:
    return fingerprint(
        import_id,
        max_companies,
        budget,
        search=search,
        llm=llm,
        email=email,
    )


# --- validação da chave ---------------------------------------------------------------


def test_chave_ausente_e_api_error_required() -> None:
    with pytest.raises(ApiError) as info:
        validate_idempotency_key(None)

    assert info.value.code == "API_IDEMPOTENCY_KEY_REQUIRED"
    assert info.value.status == 400


@pytest.mark.parametrize(
    "chave",
    ["", "chave com espaço", "a" * 129, "contato@empresa.example", "ç"],
)
def test_chave_malformada_e_api_error_invalid(chave: str) -> None:
    with pytest.raises(ApiError) as info:
        validate_idempotency_key(chave)

    assert info.value.code == "API_IDEMPOTENCY_KEY_INVALID"
    assert info.value.status == 400


@pytest.mark.parametrize("chave", ["pedido-001", "a" * 128, "A_b.c:d-9"])
def test_chave_valida_devolve_o_proprio_texto(chave: str) -> None:
    assert validate_idempotency_key(chave) == chave


def test_chave_com_quebra_de_linha_final_e_invalida() -> None:
    with pytest.raises(ApiError) as info:
        validate_idempotency_key("pedido-001\n")

    assert info.value.code == "API_IDEMPOTENCY_KEY_INVALID"


@pytest.mark.parametrize("chave", ["chave com espaço", "a" * 129, "contato@empresa.example", "ç"])
def test_mensagem_do_erro_nao_contem_a_chave_recebida(chave: str) -> None:
    with pytest.raises(ApiError) as info:
        validate_idempotency_key(chave)

    assert chave not in str(info.value)


# --- impressão digital ----------------------------------------------------------------


def test_orcamento_com_e_sem_centavos_tem_mesma_impressao() -> None:
    assert _fp(budget=Decimal("20")) == _fp(budget=Decimal("20.00"))


def test_orcamento_com_seis_casas_zeradas_tem_mesma_impressao() -> None:
    assert _fp(budget=Decimal("20")) == _fp(budget=Decimal("20.000000"))


def test_mesmos_campos_tem_mesma_impressao() -> None:
    assert _fp(search=True) == _fp(search=True)


def test_muda_import_id_gera_impressao_diferente() -> None:
    assert _fp() != _fp(import_id=OUTRO_IMPORT_ID)


def test_muda_max_companies_para_none_gera_impressao_diferente() -> None:
    assert _fp(max_companies=5) != _fp(max_companies=None)


def test_muda_budget_gera_impressao_diferente() -> None:
    assert _fp(budget=Decimal("20")) != _fp(budget=Decimal("21"))


@pytest.mark.parametrize("opcao", ["search", "llm", "email"])
def test_muda_qualquer_opcao_gera_impressao_diferente(opcao: str) -> None:
    ligada = _fp(**{opcao: True})

    assert ligada != _fp()


# --- decisão ---------------------------------------------------------------------------


def test_chave_nova_e_created() -> None:
    f = _fp()

    assert decide(True, f, None) is Replay.CREATED


def test_chave_existente_com_mesma_impressao_e_replay() -> None:
    f = _fp()

    assert decide(False, f, f) is Replay.REPLAY


def test_chave_existente_com_impressao_diferente_e_conflict() -> None:
    f = _fp()
    g = _fp(budget=Decimal("50"))

    assert decide(False, f, g) is Replay.CONFLICT


def test_chave_existente_sem_job_lido_e_conflict() -> None:
    assert decide(False, _fp(), None) is Replay.CONFLICT
