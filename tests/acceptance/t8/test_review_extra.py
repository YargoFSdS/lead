"""Casos extras da fila de revisão contra o Postgres (spec 08, R20; plano T8-38).

Ordem, filtro por importação, cinco evidências com redação, paginação e elegibilidade.
Sem rede; dados fictícios (domínios `.example`, CNPJs de `tests/fixtures/cnpj.py`).
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.clock import FrozenClock
from app.core.settings import Settings
from app.domain.enums import (
    ContactType,
    DomainLinkStatus,
    DomainSource,
    Eligibility,
    SuppressionReason,
)
from app.repositories import suppression as suppression_repo
from app.services.review.columns import REVIEW_QUEUE_COLUMNS
from app.services.review.queue import iter_review_queue
from tests.acceptance.t8 import factories as f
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
