"""Schemas I da API (T8-16, spec 08 §5.2 blocos 3, 4 e 5 e Money/UsdAmount; §8 test_schemas.py).

Testes unitários puros: sem banco, sem rede. Os nomes são lidos do módulo dentro de cada
teste, para que a falta de um símbolo apareça como falha do próprio teste.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
from pydantic import TypeAdapter, ValidationError

from app.api import schemas
from app.domain.enums import (
    ContactOrigin,
    ContactType,
    ImportKind,
    ImportStatus,
    JobItemStatus,
    JobStatus,
    Step,
)

MENSAGEM_DINHEIRO = "Valor monetário inválido"


def _corpo(**extra: Any) -> dict[str, Any]:
    return {"import_id": str(uuid4()), **extra}


def _erros(exc: ValidationError) -> list[dict[str, Any]]:
    return exc.errors(include_input=False, include_url=False, include_context=False)


def _progresso_zero() -> dict[Step, dict[JobItemStatus, int]]:
    return {etapa: dict.fromkeys(JobItemStatus, 0) for etapa in Step}


def _status_job(**extra: Any) -> schemas.JobStatusResponse:
    base: dict[str, Any] = {
        "job_id": uuid4(),
        "import_id": uuid4(),
        "status": JobStatus.RUNNING,
        "options": schemas.JobOptionsIn(),
        "max_companies": None,
        "budget_usd": Decimal("20"),
        "reserved_usd": Decimal("0"),
        "spent_usd": Decimal("0"),
        "progress": _progresso_zero(),
        "counters": {},
        "cost_by_provider": [],
        "created_at": datetime(2026, 12, 22, 12, 0, tzinfo=UTC),
        "started_at": None,
        "finished_at": None,
    }
    base.update(extra)
    return schemas.JobStatusResponse(**base)


# ---------- JobCreateRequest: padrões e campos ----------


def test_job_create_request_padroes_sao_os_da_spec() -> None:
    pedido = schemas.JobCreateRequest(import_id=uuid4())

    assert pedido.max_companies is None
    assert pedido.budget_usd is None
    assert pedido.estimate_only is False
    assert pedido.options.search_enabled is False
    assert pedido.options.llm_enabled is False
    assert pedido.options.email_verification_enabled is False


def test_job_create_request_aceita_import_id_uuid_e_recusa_texto_que_nao_e_uuid() -> None:
    with pytest.raises(ValidationError):
        schemas.JobCreateRequest(import_id="nao-e-uuid")


def test_job_create_request_recusa_campo_extra() -> None:
    with pytest.raises(ValidationError) as exc:
        schemas.JobCreateRequest(**_corpo(campo_inventado=1))

    assert [e["type"] for e in _erros(exc.value)] == ["extra_forbidden"]


@pytest.mark.parametrize("valor", ["talvez", 1, None])
def test_estimate_only_recusa_o_que_nao_e_booleano_estrito(valor: object) -> None:
    with pytest.raises(ValidationError):
        schemas.JobCreateRequest(**_corpo(estimate_only=valor))


@pytest.mark.parametrize("opcao", ["search_enabled", "llm_enabled", "email_verification_enabled"])
def test_opcao_recusa_texto_no_lugar_de_booleano(opcao: str) -> None:
    with pytest.raises(ValidationError):
        schemas.JobCreateRequest(**_corpo(options={opcao: "sim"}))


def test_options_recusa_campo_inventado() -> None:
    with pytest.raises(ValidationError) as exc:
        schemas.JobCreateRequest(**_corpo(options={"opcao_inventada": True}))

    assert [e["type"] for e in _erros(exc.value)] == ["extra_forbidden"]


# ---------- Money: budget_usd de entrada ----------


@pytest.mark.parametrize(
    ("entrada", "esperado"),
    [
        ("0", Decimal("0")),
        ("0.5", Decimal("0.5")),
        ("20.00", Decimal("20.00")),
        ("999999.99", Decimal("999999.99")),
    ],
)
def test_budget_usd_aceita_texto_com_ate_duas_casas_ate_o_teto(
    entrada: str, esperado: Decimal
) -> None:
    pedido = schemas.JobCreateRequest(**_corpo(budget_usd=entrada))

    assert pedido.budget_usd == esperado


@pytest.mark.parametrize(
    "entrada",
    [
        10.5,
        10,
        "-1.00",
        "10.001",
        "abc",
        "NaN",
        "1e3",
        "1000000.00",
        "1000000",
        "9999999999.99",
        "",
        " 20.00 ",
    ],
    ids=repr,
)
def test_budget_usd_recusa_valor_invalido_sem_eco_do_valor(entrada: object) -> None:
    with pytest.raises(ValidationError) as exc:
        schemas.JobCreateRequest(**_corpo(budget_usd=entrada))

    erros = _erros(exc.value)
    assert erros, "deveria haver ao menos um erro"
    for erro in erros:
        assert erro["loc"][-1] == "budget_usd"
        if isinstance(entrada, str) and entrada:
            assert entrada not in erro["msg"]


def test_budget_usd_invalido_por_formato_tem_mensagem_fixa() -> None:
    with pytest.raises(ValidationError) as exc:
        schemas.JobCreateRequest(**_corpo(budget_usd="abc"))

    assert [e["msg"] for e in _erros(exc.value)] == [MENSAGEM_DINHEIRO]


# ---------- max_companies ----------


@pytest.mark.parametrize("valor", [0, -5, True, "3"], ids=repr)
def test_max_companies_recusa_zero_negativo_booleano_e_texto(valor: object) -> None:
    with pytest.raises(ValidationError):
        schemas.JobCreateRequest(**_corpo(max_companies=valor))


@pytest.mark.parametrize("valor", [1, 10_000_000])
def test_max_companies_aceita_os_limites(valor: int) -> None:
    pedido = schemas.JobCreateRequest(**_corpo(max_companies=valor))

    assert pedido.max_companies == valor


def test_max_companies_recusa_acima_do_teto() -> None:
    with pytest.raises(ValidationError):
        schemas.JobCreateRequest(**_corpo(max_companies=10_000_001))


# ---------- JobAcceptedResponse ----------


def test_job_accepted_response_serializa_budget_com_duas_casas() -> None:
    resposta = schemas.JobAcceptedResponse(
        job_id=uuid4(),
        status=JobStatus.QUEUED,
        import_id=uuid4(),
        max_companies=None,
        budget_usd=Decimal("9.2"),
        options=schemas.JobOptionsIn(),
        created_at=datetime(2026, 12, 22, 12, 0, tzinfo=UTC),
    )

    dados = json.loads(resposta.model_dump_json())

    assert dados["budget_usd"] == "9.20"


def test_created_at_com_fuso_utc_sai_com_sufixo_z() -> None:
    resposta = _status_job(created_at=datetime(2026, 12, 22, 12, 0, tzinfo=UTC))

    dados = json.loads(resposta.model_dump_json())

    assert dados["created_at"] == "2026-12-22T12:00:00Z"


# ---------- EstimatedCost e JobEstimateResponse ----------


def test_estimated_cost_serializa_parcelas_com_duas_casas() -> None:
    custo = schemas.EstimatedCost(
        search=Decimal("1.5"),
        llm=Decimal("0"),
        email_verification=Decimal("0.25"),
        total=Decimal("1.75"),
    )

    assert json.loads(custo.model_dump_json()) == {
        "search": "1.50",
        "llm": "0.00",
        "email_verification": "0.25",
        "total": "1.75",
    }


# ---------- UsdAmount (saída, 2 a 6 casas) ----------


@pytest.mark.parametrize(
    ("valor", "esperado"),
    [
        (Decimal("0.500000"), "0.50"),
        (Decimal("1.25"), "1.25"),
        (Decimal("0"), "0.00"),
        (Decimal("0E-6"), "0.00"),
        (Decimal("0.003900"), "0.0039"),
        (Decimal("0.005"), "0.005"),
        (Decimal("12.345678"), "12.345678"),
        (Decimal("0.0000001"), "0.00"),
    ],
)
def test_usd_amount_serializa_entre_duas_e_seis_casas(valor: Decimal, esperado: str) -> None:
    adaptador: TypeAdapter[Any] = TypeAdapter(schemas.UsdAmount)

    saida = adaptador.dump_python(valor, mode="json")

    assert saida == esperado
    assert "E" not in saida
    assert "e" not in saida


# ---------- JobStatusResponse ----------


def test_job_status_response_serializa_reservado_e_gasto_com_duas_a_seis_casas() -> None:
    resposta = _status_job(
        reserved_usd=Decimal("0.003900"),
        spent_usd=Decimal("0.011700"),
    )

    dados = json.loads(resposta.model_dump_json())

    assert dados["reserved_usd"] == "0.0039"
    assert dados["spent_usd"] == "0.0117"


def test_job_status_response_progresso_tem_as_seis_etapas_com_zeros() -> None:
    resposta = _status_job()

    assert list(resposta.progress) == list(Step)
    for etapa in Step:
        assert set(resposta.progress[etapa]) == set(JobItemStatus)
        assert all(v == 0 for v in resposta.progress[etapa].values())


def test_provider_cost_serializa_custos_com_duas_a_seis_casas() -> None:
    custo = schemas.ProviderCost(
        provider="brave",
        operation="search",
        units=3,
        estimated_cost_usd=Decimal("0.500000"),
        actual_cost_usd=Decimal("1.25"),
    )

    dados = json.loads(custo.model_dump_json())

    assert dados["estimated_cost_usd"] == "0.50"
    assert dados["actual_cost_usd"] == "1.25"


# ---------- JobCancelResponse ----------


def test_job_cancel_response_aceita_cancelled() -> None:
    resposta = schemas.JobCancelResponse(job_id=uuid4(), status="CANCELLED")

    assert json.loads(resposta.model_dump_json())["status"] == "CANCELLED"


def test_job_cancel_response_recusa_status_diferente_de_cancelled() -> None:
    with pytest.raises(ValidationError):
        schemas.JobCancelResponse(job_id=uuid4(), status="RUNNING")


def test_ids_de_resposta_sao_uuid() -> None:
    identificador = uuid4()

    resposta = schemas.JobCancelResponse(job_id=identificador, status="CANCELLED")

    assert isinstance(resposta.job_id, UUID)
    assert resposta.job_id == identificador


# ---------- HealthResponse (spec 08 §5.2 bloco 1) ----------


def test_health_response_serializa_somente_os_dois_campos_fixos() -> None:
    resposta = schemas.HealthResponse(status="ok", database="ok")

    assert resposta.model_dump() == {"status": "ok", "database": "ok"}


def test_health_response_degradado_com_banco_fora() -> None:
    resposta = schemas.HealthResponse(status="degraded", database="error")

    assert resposta.model_dump() == {"status": "degraded", "database": "error"}


def test_health_response_recusa_banco_fora_do_conjunto() -> None:
    with pytest.raises(ValidationError):
        schemas.HealthResponse(status="ok", database="down")


# ---------- ImportResponse e RejectedRowOut (spec 08 §5.2 bloco 2) ----------


def _linha_importacao(**extra: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "import_id": uuid4(),
        "kind": ImportKind.COMPANIES,
        "status": ImportStatus.COMPLETED,
        "filename": "clientes.csv",
        "sha256": "a" * 64,
        "row_count": 10,
        "accepted_count": 9,
        "rejected_count": 1,
        "already_imported": False,
        "rejected_report": [],
        "rejected_report_truncated": False,
        "registry_loaded": False,
        "created_at": datetime(2026, 12, 22, 12, 0, tzinfo=UTC),
    }
    base.update(extra)
    return base


def test_import_response_aceita_mil_itens_no_relatorio_de_rejeitados() -> None:
    relatorio = [{"line": i, "reason": "CNPJ_FORMAT"} for i in range(1, 1001)]

    resposta = schemas.ImportResponse(**_linha_importacao(rejected_report=relatorio))

    assert len(resposta.rejected_report) == 1000


def test_import_response_recusa_mais_de_mil_itens_no_relatorio_de_rejeitados() -> None:
    relatorio = [{"line": i, "reason": "CNPJ_FORMAT"} for i in range(1, 1002)]

    with pytest.raises(ValidationError):
        schemas.ImportResponse(**_linha_importacao(rejected_report=relatorio))


def test_rejected_row_out_recusa_campo_extra_com_conteudo_da_linha() -> None:
    with pytest.raises(ValidationError):
        schemas.RejectedRowOut(line=2, reason="CNPJ_FORMAT", conteudo="12345")


# ---------- ExportRequest (spec 08 §5.2 bloco 6, ADR-0005, D5) ----------


def _exportacao(**extra: Any) -> dict[str, Any]:
    return {"kind": "CONTACTS", **extra}


def test_export_contacts_padroes_sao_os_da_spec() -> None:
    pedido = schemas.ExportRequest(kind="CONTACTS")

    assert pedido.types is None
    assert pedido.departments is None
    assert pedido.min_score == 0
    assert pedido.include_invalid is False
    assert pedido.origins is None
    assert pedido.include_personal is True


def test_export_request_sem_kind_e_recusado() -> None:
    with pytest.raises(ValidationError):
        schemas.ExportRequest(**{})


def test_export_request_kind_fora_do_enum_e_recusado() -> None:
    with pytest.raises(ValidationError):
        schemas.ExportRequest(kind="EVERYTHING")


@pytest.mark.parametrize("valor", [101, -1, True], ids=repr)
def test_export_min_score_recusa_fora_da_faixa_e_booleano(valor: object) -> None:
    with pytest.raises(ValidationError):
        schemas.ExportRequest(**_exportacao(min_score=valor))


@pytest.mark.parametrize(
    "filtro",
    [
        {"departments": ["MARKETING"]},
        {"departments": []},
        {"types": []},
        {"origins": ["RECEITA"]},
        {"origins": []},
        {"include_personal": "nao"},
        {"include_personal": 0},
    ],
    ids=repr,
)
def test_export_contacts_recusa_filtro_invalido(filtro: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        schemas.ExportRequest(**_exportacao(**filtro))


def test_export_contacts_aceita_origens_site_e_registry() -> None:
    pedido = schemas.ExportRequest(**_exportacao(origins=["SITE", "REGISTRY"]))

    assert pedido.origins == [ContactOrigin.SITE, ContactOrigin.REGISTRY]


@pytest.mark.parametrize(
    "filtro",
    [
        {"types": ["EMAIL"]},
        {"departments": ["FINANCE"]},
        {"min_score": 50},
        {"include_invalid": True},
        {"origins": ["SITE"]},
        {"include_personal": False},
    ],
    ids=repr,
)
def test_export_review_queue_recusa_qualquer_filtro_de_contatos(filtro: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        schemas.ExportRequest(kind="REVIEW_QUEUE", **filtro)


def test_export_review_queue_aceita_import_id() -> None:
    identificador = uuid4()

    pedido = schemas.ExportRequest(kind="REVIEW_QUEUE", import_id=identificador)

    assert pedido.import_id == identificador


# ---------- SuppressionRequest e SuppressionResponse (spec 08 §5.2 bloco 7) ----------


def _supressao(**extra: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "type": "EMAIL",
        "value": "pessoa@empresa.example",
        "reason": "OPPOSITION",
    }
    base.update(extra)
    return base


@pytest.mark.parametrize("tamanho", [3, 320])
def test_supressao_aceita_valor_nos_limites_de_tamanho(tamanho: int) -> None:
    pedido = schemas.SuppressionRequest(**_supressao(value="a" * tamanho))

    assert len(pedido.value) == tamanho


@pytest.mark.parametrize("tamanho", [2, 321])
def test_supressao_recusa_valor_fora_dos_limites_de_tamanho(tamanho: int) -> None:
    with pytest.raises(ValidationError):
        schemas.SuppressionRequest(**_supressao(value="a" * tamanho))


def test_supressao_recusa_motivo_fora_do_enum() -> None:
    with pytest.raises(ValidationError):
        schemas.SuppressionRequest(**_supressao(reason="MOTIVO_INEXISTENTE"))


def test_supressao_recusa_tipo_cnpj() -> None:
    with pytest.raises(ValidationError):
        schemas.SuppressionRequest(**_supressao(type="CNPJ"))


def test_supressao_recusa_campo_extra() -> None:
    with pytest.raises(ValidationError):
        schemas.SuppressionRequest(**_supressao(campo_inventado=1))


def test_supressao_response_serializa_contagens_e_status_fixo() -> None:
    resposta = schemas.SuppressionResponse(
        type=ContactType.PHONE,
        status="SUPPRESSED",
        already_suppressed=False,
        deleted_contacts=2,
        deleted_checks=1,
        deleted_evidence=0,
        redacted_evidence=3,
    )

    assert json.loads(resposta.model_dump_json()) == {
        "type": "PHONE",
        "status": "SUPPRESSED",
        "already_suppressed": False,
        "deleted_contacts": 2,
        "deleted_checks": 1,
        "deleted_evidence": 0,
        "redacted_evidence": 3,
    }


def test_supressao_response_recusa_status_diferente_de_suppressed() -> None:
    with pytest.raises(ValidationError):
        schemas.SuppressionResponse(
            type=ContactType.EMAIL,
            status="DELETED",
            already_suppressed=False,
            deleted_contacts=0,
            deleted_checks=0,
            deleted_evidence=0,
            redacted_evidence=0,
        )
