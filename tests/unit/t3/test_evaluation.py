"""Métricas e amostra rotulada: R51 (contas) e R52 (formato). Sem rede, sem banco.

A impressão digital das regras (R53) fica em `test_rules_fingerprint.py` (T3-48).
"""

import asyncio
import logging
from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from decimal import Decimal
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock
from uuid import UUID

import pytest

from app.core.errors import PermanentError
from app.domain.deps import Deps
from app.domain.enums import CompanyDomainState, DecidedBy, DomainLinkStatus
from app.services.domain_discovery import evaluation
from app.services.domain_discovery.evaluation import (
    EvalLink,
    GoldenRow,
    compute_report,
    evaluate_domains,
    load_golden,
)

CONFIRMED = DomainLinkStatus.CONFIRMED
RULE = DecidedBy.RULE
LLM = DecidedBy.LLM
HUMAN = DecidedBy.HUMAN


def _cnpj(n: int) -> str:
    return f"{n:014d}"


def _empresas(quantidade: int) -> dict[str, UUID]:
    return {_cnpj(i): UUID(int=i) for i in range(1, quantidade + 1)}


def _linha(line: int, n: int, expected: str | None) -> GoldenRow:
    return GoldenRow(line=line, cnpj=_cnpj(n), expected_domain=expected)


def _vinculo(n: int, fqdn: str, *, decided_by: DecidedBy | None = RULE) -> EvalLink:
    return EvalLink(company_id=UUID(int=n), fqdn=fqdn, status=CONFIRMED, decided_by=decided_by)


# ---------- compute_report (R51) ----------


def test_denominadores_zero_dao_precision_none_coverage_e_review_zero() -> None:
    report = compute_report([], {}, [], {}, Decimal("0"))

    assert report.total == 0
    assert report.auto_confirmed == 0
    assert report.precision is None
    assert report.coverage == 0.0
    assert report.review_fraction == 0.0


def test_sem_confirmados_automaticos_precision_e_none_mas_total_conta() -> None:
    empresas = _empresas(2)
    rows = [_linha(2, 1, "dominio1.example"), _linha(3, 2, None)]

    report = compute_report(rows, empresas, [], {}, Decimal("0"))

    assert report.total == 2
    assert report.auto_confirmed == 0
    assert report.precision is None
    assert report.coverage == 0.0


def test_cinco_confirmados_quatro_corretos_dao_precisao_oito_decimos() -> None:
    empresas = _empresas(5)
    rows = [_linha(i + 1, i, f"dominio{i}.example") for i in range(1, 6)]
    links = [_vinculo(i, f"www.dominio{i}.example") for i in range(1, 5)]
    links.append(_vinculo(5, "errado.example"))

    report = compute_report(rows, empresas, links, {}, Decimal("0"))

    assert report.auto_confirmed == 5
    assert report.auto_confirmed_correct == 4
    assert report.precision == pytest.approx(0.8)
    assert report.coverage == pytest.approx(0.8)


def test_mesmo_dominio_registravel_em_website_e_email_conta_uma_vez() -> None:
    empresas = _empresas(1)
    rows = [_linha(2, 1, "dominio1.example")]
    links = [
        _vinculo(1, "www.dominio1.example"),
        _vinculo(1, "contato.dominio1.example"),
    ]

    report = compute_report(rows, empresas, links, {}, Decimal("0"))

    assert report.auto_confirmed == 1
    assert report.auto_confirmed_correct == 1
    assert report.precision == 1.0


def test_vinculo_humano_fica_fora_dos_automaticos() -> None:
    empresas = _empresas(1)
    rows = [_linha(2, 1, "dominio1.example")]
    links = [_vinculo(1, "dominio1.example", decided_by=HUMAN)]

    report = compute_report(rows, empresas, links, {}, Decimal("0"))

    assert report.auto_confirmed == 0
    assert report.precision is None


def test_llm_conta_como_automatico() -> None:
    empresas = _empresas(1)
    rows = [_linha(2, 1, "dominio1.example")]
    links = [_vinculo(1, "dominio1.example", decided_by=LLM)]

    report = compute_report(rows, empresas, links, {}, Decimal("0"))

    assert report.auto_confirmed == 1
    assert report.auto_confirmed_correct == 1


def test_confirmado_em_linha_sem_dominio_esperado_e_erro() -> None:
    empresas = _empresas(1)
    rows = [_linha(2, 1, None)]
    links = [_vinculo(1, "qualquer.example")]

    report = compute_report(rows, empresas, links, {}, Decimal("0"))

    assert report.auto_confirmed == 1
    assert report.auto_confirmed_correct == 0
    assert report.precision == 0.0
    assert report.coverage == 0.0


def test_cnpj_ausente_do_banco_fica_fora_de_total_e_de_tudo() -> None:
    empresas = _empresas(1)
    rows = [_linha(2, 1, "dominio1.example"), _linha(3, 9, "fora.example")]
    links = [_vinculo(1, "dominio1.example"), _vinculo(9, "fora.example")]
    states = {UUID(int=1): CompanyDomainState.REVIEW_REQUIRED}

    report = compute_report(rows, empresas, links, states, Decimal("0"))

    assert report.total == 1
    assert report.auto_confirmed == 1
    assert report.review_fraction == 1.0


def test_review_fraction_conta_so_review_required_de_total() -> None:
    empresas = _empresas(4)
    rows = [_linha(i + 1, i, None) for i in range(1, 5)]
    states = {
        UUID(int=1): CompanyDomainState.REVIEW_REQUIRED,
        UUID(int=2): CompanyDomainState.CONFIRMED,
        UUID(int=3): CompanyDomainState.NOT_FOUND,
        UUID(int=4): CompanyDomainState.REVIEW_REQUIRED,
    }

    report = compute_report(rows, empresas, [], states, Decimal("0"))

    assert report.review_fraction == pytest.approx(0.5)


def test_coverage_usa_so_empresas_com_dominio_esperado() -> None:
    empresas = _empresas(3)
    rows = [
        _linha(2, 1, "dominio1.example"),
        _linha(3, 2, None),
        _linha(4, 3, "dominio3.example"),
    ]
    links = [_vinculo(1, "dominio1.example"), _vinculo(2, "sem-dono.example")]

    report = compute_report(rows, empresas, links, {}, Decimal("0"))

    assert report.coverage == pytest.approx(0.5)


def test_custo_passa_como_decimal_sem_arredondar() -> None:
    report = compute_report([], {}, [], {}, Decimal("0.0123456"))

    assert report.cost_usd == Decimal("0.0123456")


# ---------- load_golden (R52) ----------


def _golden(tmp_path: Path, texto: str, nome: str = "golden.csv") -> Path:
    caminho = tmp_path / nome
    caminho.write_bytes(texto.encode("utf-8"))
    return caminho


def test_load_golden_le_cnpj_normalizado_e_dominio_registravel(tmp_path: Path) -> None:
    caminho = _golden(
        tmp_path,
        "cnpj,expected_domain\n"
        "11.222.333/0001-81,www.Empresa-Exemplo.example\n"
        "22.333.444/0001-81,loja.empresa-exemplo.example\n",
    )

    linhas = load_golden(caminho)

    assert linhas == [
        GoldenRow(line=2, cnpj="11222333000181", expected_domain="empresa-exemplo.example"),
        GoldenRow(line=3, cnpj="22333444000181", expected_domain="empresa-exemplo.example"),
    ]


def test_load_golden_dominio_vazio_vira_none(tmp_path: Path) -> None:
    caminho = _golden(tmp_path, "cnpj,expected_domain\n22.333.444/0001-81,\n")

    linhas = load_golden(caminho)

    assert linhas[0].expected_domain is None


def test_load_golden_ignora_coluna_a_mais(tmp_path: Path) -> None:
    caminho = _golden(
        tmp_path,
        "nome,cnpj,expected_domain,obs\nExemplo,11.222.333/0001-81,empresa-exemplo.example,x\n",
    )

    linhas = load_golden(caminho)

    assert linhas == [
        GoldenRow(line=2, cnpj="11222333000181", expected_domain="empresa-exemplo.example"),
    ]


def test_load_golden_aceita_bom(tmp_path: Path) -> None:
    caminho = tmp_path / "golden.csv"
    caminho.write_bytes(
        "\ufeffcnpj,expected_domain\n11.222.333/0001-81,empresa-exemplo.example\n".encode()
    )

    linhas = load_golden(caminho)

    assert linhas[0].cnpj == "11222333000181"


def test_load_golden_so_cabecalho_devolve_lista_vazia(tmp_path: Path) -> None:
    caminho = _golden(tmp_path, "cnpj,expected_domain\n")

    assert load_golden(caminho) == []


@pytest.mark.parametrize(
    ("texto", "linha_esperada"),
    [
        pytest.param("cnpj\n11.222.333/0001-81\n", 1, id="cabecalho-sem-coluna"),
        pytest.param("expected_domain\nempresa-exemplo.example\n", 1, id="cabecalho-sem-cnpj"),
        pytest.param("cnpj,expected_domain\n11.222.333/0001-82,\n", 2, id="cnpj-digito-errado"),
        pytest.param("cnpj,expected_domain\nabc,\n", 2, id="cnpj-invalido"),
        pytest.param(
            "cnpj,expected_domain\n11.222.333/0001-81,empresa-exemplo.example\n"
            "22.333.444/0001-81,dominio com espaco\n",
            3,
            id="dominio-recusado",
        ),
        pytest.param(
            "cnpj,expected_domain\n11.222.333/0001-81,\n11.222.333/0001-81,\n",
            3,
            id="cnpj-repetido-na-segunda-ocorrencia",
        ),
    ],
)
def test_load_golden_erro_de_formato_traz_so_o_numero_da_linha(
    tmp_path: Path, texto: str, linha_esperada: int
) -> None:
    caminho = _golden(tmp_path, texto)

    with pytest.raises(PermanentError) as excinfo:
        load_golden(caminho)

    assert excinfo.value.code == "DOMAIN_GOLDEN_INVALID"
    assert str(excinfo.value) == f"linha {linha_esperada}"


# ---------- evaluate_domains: só lê, sem provedor (R51) ----------


class _SessaoQueNaoEscreve:
    """Sessão dublê: qualquer escrita ou flush falha o teste."""

    def add(self, _obj: object) -> None:
        raise AssertionError("evaluate_domains não pode escrever")

    async def flush(self) -> None:
        raise AssertionError("evaluate_domains não pode dar flush")

    @asynccontextmanager
    async def begin(self) -> AsyncIterator[None]:
        yield None


def _fabrica_de_sessao() -> Callable[[], AbstractAsyncContextManager[_SessaoQueNaoEscreve]]:
    sessao = _SessaoQueNaoEscreve()

    @asynccontextmanager
    async def _abre() -> AsyncIterator[_SessaoQueNaoEscreve]:
        yield sessao

    return _abre


def _deps_com_provedores_espiados(session_factory: Any) -> Deps:
    return Deps(
        settings=MagicMock(),
        clock=MagicMock(),
        session_factory=session_factory,
        tariffs=MagicMock(),
        search=MagicMock(),
        matcher=MagicMock(),
        email_verifier=MagicMock(),
        fetcher=MagicMock(),
        dns=MagicMock(),
        classifier=MagicMock(),
        suppression=MagicMock(),
        budget=MagicMock(),
        rate_limits=MagicMock(),
        review_applier=MagicMock(),
    )


def test_evaluate_domains_nao_escreve_nem_toca_provedores(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def leitura_falsa(_session: object, _cnpjs: Sequence[str]) -> Any:
        return {"11222333000181": UUID(int=1)}, [], {}, Decimal("0")

    monkeypatch.setattr(evaluation, "_ler_banco", leitura_falsa)
    caminho = _golden(tmp_path, "cnpj,expected_domain\n11.222.333/0001-81,dominio1.example\n")
    deps = _deps_com_provedores_espiados(_fabrica_de_sessao())

    report = asyncio.run(evaluate_domains(deps, golden=caminho))

    assert report.total == 1
    for provedor in (deps.search, deps.matcher, deps.fetcher, deps.budget):
        assert provedor.mock_calls == []


def test_evaluate_domains_cnpj_ausente_loga_linha_sem_cnpj(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    async def leitura_falsa(_session: object, _cnpjs: Sequence[str]) -> Any:
        return {"11222333000181": UUID(int=1)}, [], {}, Decimal("0")

    monkeypatch.setattr(evaluation, "_ler_banco", leitura_falsa)
    caminho = _golden(
        tmp_path,
        "cnpj,expected_domain\n11.222.333/0001-81,dominio1.example\n22.333.444/0001-81,\n",
    )
    deps = _deps_com_provedores_espiados(_fabrica_de_sessao())

    with caplog.at_level(logging.INFO):
        report = asyncio.run(evaluate_domains(deps, golden=caminho))

    assert report.total == 1
    ausentes = [r for r in caplog.records if r.getMessage() == "eval.company_missing"]
    assert [getattr(r, "line", None) for r in ausentes] == [3]
    textos = " ".join(r.getMessage() + " " + str(r.__dict__) for r in caplog.records)
    assert "22333444000181" not in textos
    assert "22.333.444/0001-81" not in textos
