"""Casos extras da fila de revisão contra o Postgres (spec 08, R20; plano T8-38).

Ordem, filtro por importação, cinco evidências com redação, paginação e elegibilidade.
Sem rede; dados fictícios (domínios `.example`, CNPJs de `tests/fixtures/cnpj.py`).
"""

from __future__ import annotations

import io
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.clock import FrozenClock
from app.core.settings import Settings
from app.domain.deps import Deps
from app.domain.enums import (
    ContactType,
    DomainLinkStatus,
    DomainSource,
    Eligibility,
    ImportStatus,
    SuppressionReason,
)
from app.domain.models import ReviewDecisionRow
from app.repositories import suppression as suppression_repo
from app.repositories.models import CompanyDomainRow, CompanyRow, ImportRow
from app.services.ingestion.importer import import_review_decisions
from app.services.review.applier import apply_decisions
from app.services.review.columns import REVIEW_QUEUE_COLUMNS
from app.services.review.decisions import apply_review_decisions
from app.services.review.queue import iter_review_queue
from tests.acceptance.t8 import factories as f
from tests.acceptance.t8._banco import em_tx
from tests.fixtures.cnpj import CnpjFactory

Run = Callable[..., Any]
Sf = async_sessionmaker[AsyncSession]


class Cenario:
    def __init__(
        self, run: Run, sf: Sf, clock: FrozenClock, settings: Settings, cnpjs: CnpjFactory
    ) -> None:
        self.run, self.sf, self.now = run, sf, clock.now()
        self.pepper = settings.pepper
        self.cnpjs = cnpjs

    def importacao(self) -> UUID:
        return f.new_import(self.run, self.sf, now=self.now)

    def empresa(
        self,
        nome: str,
        *,
        import_id: UUID,
        eligibility: Eligibility = Eligibility.ELIGIBLE,
    ) -> Any:
        return f.new_company(
            self.run,
            self.sf,
            now=self.now,
            name=nome,
            cnpj=self.cnpjs.numeric(),
            import_id=import_id,
            eligibility=eligibility,
        )

    def vinculo_em_revisao(self, empresa: Any, fqdn: str) -> Any:
        return f.new_link(
            self.run,
            self.sf,
            now=self.now,
            company_id=empresa.id,
            fqdn=fqdn,
            status=DomainLinkStatus.REVIEW_REQUIRED,
            source=DomainSource.HEURISTIC,
        )

    def evidencia(
        self, vinculo: Any, url: str, trecho: str, quando: datetime | None = None
    ) -> UUID:
        evidencia_id = f.link_evidence(
            self.run,
            self.sf,
            now=self.now,
            link=vinculo,
            source_url=url,
            excerpt=trecho,
        )
        if quando is not None:
            f.set_evidence(self.run, self.sf, evidence_id=evidencia_id, captured_at=quando)
        return evidencia_id

    def contato_de_site(self, valor: str, fqdn: str) -> None:
        f.site_contact(
            self.run,
            self.sf,
            now=self.now,
            valor=valor,
            fqdn=fqdn,
            pepper=self.pepper,
            with_evidence=False,
        )

    def suprime(self, valor: str) -> None:
        async def _suprime() -> None:
            async with self.sf() as s, s.begin():
                await suppression_repo.add_suppression(
                    s,
                    contact_type=ContactType.EMAIL,
                    normalized_value=valor,
                    reason=SuppressionReason.OPPOSITION,
                    pepper=self.pepper,
                    now=self.now,
                )

        self.run(_suprime())

    def fila(self, *, import_id: UUID | None = None, page_size: int = 10) -> list[dict[str, str]]:
        async def _colhe() -> list[tuple[str, ...]]:
            return [
                linha
                async for linha in iter_review_queue(
                    self.sf, import_id=import_id, page_size=page_size
                )
            ]

        linhas: list[tuple[str, ...]] = self.run(_colhe())
        return [dict(zip(REVIEW_QUEUE_COLUMNS, linha, strict=True)) for linha in linhas]


@pytest.fixture
def c(
    run: Run,
    session_factory: Sf,
    clock: FrozenClock,
    settings: Settings,
    cnpj_factory: CnpjFactory,
) -> Cenario:
    return Cenario(run, session_factory, clock, settings, cnpj_factory)


def test_ordem_por_cnpj_dominio_e_id_do_vinculo(c: Cenario) -> None:
    imp = c.importacao()
    empresas = [c.empresa(f"E{i}", import_id=imp) for i in range(3)]
    c.vinculo_em_revisao(empresas[0], "zeta.example")
    c.vinculo_em_revisao(empresas[0], "alfa.example")
    c.vinculo_em_revisao(empresas[2], "meio.example")

    linhas = c.fila()

    esperado = sorted(
        [
            (empresas[0].cnpj, "alfa.example"),
            (empresas[0].cnpj, "zeta.example"),
            (empresas[2].cnpj, "meio.example"),
        ]
    )
    assert [(x["cnpj"], x["dominio"]) for x in linhas] == esperado


def test_filtro_por_import_id_deixa_so_a_importacao_pedida(c: Cenario) -> None:
    primeira, segunda = c.importacao(), c.importacao()
    na_primeira = c.empresa("Primeira", import_id=primeira)
    na_segunda = c.empresa("Segunda", import_id=segunda)
    c.vinculo_em_revisao(na_primeira, "primeira.example")
    c.vinculo_em_revisao(na_segunda, "segunda.example")

    linhas = c.fila(import_id=primeira)

    assert [x["dominio"] for x in linhas] == ["primeira.example"]


def test_cinco_evidencias_saem_as_tres_mais_recentes_sem_a_redigida(c: Cenario) -> None:
    imp = c.importacao()
    empresa = c.empresa("Alfa", import_id=imp)
    vinculo = c.vinculo_em_revisao(empresa, "alfa.example")
    base: datetime = c.now
    for dias in range(1, 5):
        c.evidencia(
            vinculo, f"https://alfa.example/p{dias}", f"trecho {dias}", base + timedelta(days=dias)
        )
    # A mais recente traz o e-mail na URL; depois de suprimido, a evidência é redigida.
    c.evidencia(
        vinculo,
        "https://alfa.example/c/contato@alfa.example",
        "Fale com contato@alfa.example",
        base + timedelta(days=5),
    )

    # A supressão só varre as evidências do domínio de um contato apagado (R24).
    c.contato_de_site("contato@alfa.example", "alfa.example")
    c.suprime("contato@alfa.example")

    (linha,) = c.fila()
    assert linha["urls_evidencia"] == (
        "https://alfa.example/p4 | https://alfa.example/p3 | https://alfa.example/p2"
    )
    assert linha["trecho_evidencia"] == ""
    assert "about:suprimido" not in linha["urls_evidencia"]
    assert "[suprimido]" not in "".join(linha.values())


def test_page_size_um_percorre_todas_as_empresas(c: Cenario) -> None:
    imp = c.importacao()
    empresas = [c.empresa(f"E{i}", import_id=imp) for i in range(3)]
    for i, empresa in enumerate(empresas):
        c.vinculo_em_revisao(empresa, f"dom{i}.example")

    linhas = c.fila(page_size=1)

    assert sorted(x["cnpj"] for x in linhas) == sorted(e.cnpj for e in empresas)


def test_page_size_zero_levanta_value_error(c: Cenario) -> None:
    with pytest.raises(ValueError, match="page_size"):
        iter_review_queue(c.sf, import_id=None, page_size=0)


def test_empresa_nao_eligible_com_vinculo_em_revisao_aparece(c: Cenario) -> None:
    imp = c.importacao()
    empresa = c.empresa("Fora", import_id=imp, eligibility=Eligibility.INELIGIBLE)
    c.vinculo_em_revisao(empresa, "fora.example")

    linhas = c.fila()

    assert [x["dominio"] for x in linhas] == ["fora.example"]


# ---------- T8-39: decisões de revisão contra o Postgres (R21, R22) ----------


def _linha(
    n: int, link_id: UUID, decisao: str = "CONFIRMAR", nota: str | None = None
) -> ReviewDecisionRow:
    return ReviewDecisionRow(
        line=n, company_domain_id=str(link_id), decision_raw=decisao, note=nota
    )


def _aplica(c: Cenario, linhas: list[ReviewDecisionRow], *, commit: bool = True) -> Any:
    async def _fn(s: AsyncSession) -> Any:
        return await apply_decisions(s, linhas, now=c.now)

    if commit:
        return em_tx(c.run, c.sf, _fn)

    async def _sem_commit() -> Any:
        async with c.sf() as s:  # sem `begin`: ao fechar, a sessão desfaz
            return await _fn(s)

    return c.run(_sem_commit())


def _le_vinculo(c: Cenario, link_id: UUID) -> CompanyDomainRow:
    async def _fn(s: AsyncSession) -> CompanyDomainRow:
        return (
            await s.execute(select(CompanyDomainRow).where(CompanyDomainRow.id == link_id))
        ).scalar_one()

    return em_tx(c.run, c.sf, _fn)


def _estado(c: Cenario, company_id: UUID) -> Any:
    async def _fn(s: AsyncSession) -> Any:
        return (
            await s.execute(select(CompanyRow.domain_state).where(CompanyRow.id == company_id))
        ).scalar_one()

    return em_tx(c.run, c.sf, _fn)


def _grava_motivos(c: Cenario, link_id: UUID, motivos: list[str]) -> None:
    async def _fn(s: AsyncSession) -> None:
        await s.execute(
            update(CompanyDomainRow).where(CompanyDomainRow.id == link_id).values(reasons=motivos)
        )

    em_tx(c.run, c.sf, _fn)


def _vinculo_novo(c: Cenario, nome: str, fqdn: str) -> Any:
    empresa = c.empresa(nome, import_id=c.importacao())
    return empresa, c.vinculo_em_revisao(empresa, fqdn)


def test_nota_com_controles_e_dez_motivos_nao_levanta_value_error(c: Cenario) -> None:
    _, vinculo = _vinculo_novo(c, "Alfa", "alfa.example")
    _grava_motivos(c, vinculo.id, [f"motivo_{i}" for i in range(10)])

    relatorio = _aplica(c, [_linha(2, vinculo.id, nota="a\nb\tc\x00d")])

    assert relatorio.applied == 1
    motivos = list(_le_vinculo(c, vinculo.id).reasons)
    assert len(motivos) <= 10
    assert "manual_review" in motivos
    assert "manual_note: a b cd" in motivos
    assert not any(ch in m for m in motivos for ch in "\n\t\x00")

    # correção da própria decisão: rejeitar depois de confirmar, sem ValueError
    corrigido = _aplica(c, [_linha(2, vinculo.id, "REJEITAR", "corrigi\n")])
    assert corrigido.applied == 1
    final = _le_vinculo(c, vinculo.id)
    assert final.status == DomainLinkStatus.REJECTED
    assert len(final.reasons) <= 10
    assert final.reasons.count("manual_review") == 1
    assert sum(m.startswith("manual_note: ") for m in final.reasons) == 1


def test_nota_de_400_caracteres_grava_200(c: Cenario) -> None:
    _, vinculo = _vinculo_novo(c, "Alfa", "alfa.example")

    _aplica(c, [_linha(2, vinculo.id, nota="x" * 400)])

    notas = [m for m in _le_vinculo(c, vinculo.id).reasons if m.startswith("manual_note: ")]
    assert notas == ["manual_note: " + "x" * 200]


def test_reaplicar_o_mesmo_conjunto_nao_muda_datas(c: Cenario) -> None:
    _, vinculo = _vinculo_novo(c, "Alfa", "alfa.example")
    linhas = [_linha(2, vinculo.id, nota="ok")]
    _aplica(c, linhas)
    antes = _le_vinculo(c, vinculo.id)

    c.now = c.now + timedelta(hours=1)
    relatorio = _aplica(c, linhas)

    depois = _le_vinculo(c, vinculo.id)
    assert relatorio.unchanged == 1
    assert relatorio.applied == 0
    assert (depois.checked_at, depois.updated_at) == (antes.checked_at, antes.updated_at)


def test_tres_vinculos_de_tres_empresas_recalculam_tres_estados(c: Cenario) -> None:
    pares = [_vinculo_novo(c, f"E{i}", f"dom{i}.example") for i in range(3)]
    for empresa, _ in pares:
        assert _estado(c, empresa.id) == "REVIEW_REQUIRED"

    relatorio = _aplica(c, [_linha(i + 2, v.id) for i, (_, v) in enumerate(pares)])

    assert relatorio.applied == 3
    assert [_estado(c, e.id) for e, _ in pares] == ["CONFIRMED"] * 3


def test_a_funcao_nao_confirma(c: Cenario) -> None:
    empresa, vinculo = _vinculo_novo(c, "Alfa", "alfa.example")

    relatorio = _aplica(c, [_linha(2, vinculo.id)], commit=False)

    assert relatorio.applied == 1
    assert _le_vinculo(c, vinculo.id).status == DomainLinkStatus.REVIEW_REQUIRED
    assert _estado(c, empresa.id) == "REVIEW_REQUIRED"


def test_importador_da_t1_com_o_aplicador_real_grava_as_duas_decisoes(
    c: Cenario, deps: Deps
) -> None:
    imp = c.importacao()
    primeira = c.empresa("Alfa", import_id=imp)
    segunda = c.empresa("Beta", import_id=imp)
    vinculo_a = c.vinculo_em_revisao(primeira, "alfa-revisao.example")
    vinculo_b = c.vinculo_em_revisao(segunda, "beta-revisao.example")
    arquivo = f"company_domain_id,decisao\n{vinculo_a.id},CONFIRMAR\n{vinculo_b.id},REJEITAR\n"
    deps_reais = replace(deps, review_applier=apply_review_decisions)

    sumario = c.run(
        import_review_decisions(
            deps_reais, stream=io.BytesIO(arquivo.encode("utf-8")), filename="decisoes.csv"
        )
    )

    assert _le_vinculo(c, vinculo_a.id).status == DomainLinkStatus.CONFIRMED
    assert _le_vinculo(c, vinculo_b.id).status == DomainLinkStatus.REJECTED

    async def _status_da_importacao(s: AsyncSession) -> ImportStatus:
        return (
            await s.execute(select(ImportRow.status).where(ImportRow.id == sumario.import_id))
        ).scalar_one()

    assert em_tx(c.run, c.sf, _status_da_importacao) == ImportStatus.COMPLETED
