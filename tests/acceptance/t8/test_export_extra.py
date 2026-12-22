"""Casos extras da exportação de contatos contra o Postgres (spec 08, R12, R13, R17).

T8-35: leitura de uma página (`load_page`). T8-37: supressão, falha na segunda página,
chamadas ao verificador e arquivo de referência. Sem rede; dados fictícios.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.clock import FrozenClock
from app.core.settings import Settings
from app.domain.enums import (
    ContactOrigin,
    ContactType,
    Department,
    DomainLinkKind,
    DomainLinkStatus,
    DomainSource,
    Eligibility,
    EvidenceKind,
    PhoneLineType,
    SuppressionReason,
)
from app.repositories import contacts as contacts_repo
from app.repositories import domains as domains_repo
from app.repositories import suppression as suppression_repo
from app.repositories.types import ContactUpsert
from app.services.compliance.checker import PostgresSuppressionChecker
from app.services.export.columns import CONTACT_EXPORT_COLUMNS
from app.services.export.contacts import (
    ContactExportFilters,
    ExportStats,
    iter_contact_rows,
    load_page,
)
from app.services.export.csv_stream import encode_csv
from app.services.export.rows import Candidate
from tests.acceptance.t8 import factories as f
from tests.acceptance.t8.fakes import FakeScore
from tests.fixtures.cnpj import VALID_NUMERIC_BRANCH, VALID_NUMERIC_HEAD, CnpjFactory

OURO = Path(__file__).resolve().parents[2] / "fixtures" / "t8" / "export" / "contatos_esperado.csv"

Run = Callable[..., Any]
Sf = async_sessionmaker[AsyncSession]


class Cenario:
    def __init__(
        self, run: Run, sf: Sf, clock: FrozenClock, settings: Settings, cnpjs: CnpjFactory
    ) -> None:
        self.run, self.sf, self.now = run, sf, clock.now()
        self.pepper = settings.pepper
        self.cnpjs = cnpjs
        self.import_id: UUID = f.new_import(run, sf, now=self.now)

    def empresa(
        self,
        nome: str = "Alfa Ltda",
        *,
        eligibility: Eligibility = Eligibility.ELIGIBLE,
        import_id: UUID | None = None,
        cnpj: str | None = None,
    ) -> Any:
        return f.new_company(
            self.run,
            self.sf,
            now=self.now,
            name=nome,
            cnpj=cnpj or self.cnpjs.numeric(),
            import_id=import_id or self.import_id,
            eligibility=eligibility,
        )

    def contato(self, empresa: Any, valor: str, origin: ContactOrigin) -> None:
        f.company_contact(
            self.run,
            self.sf,
            now=self.now,
            valor=valor,
            company_id=empresa.id,
            origin=origin,
            pepper=self.pepper,
        )

    def vinculo(
        self,
        empresa: Any,
        fqdn: str,
        status: DomainLinkStatus = DomainLinkStatus.CONFIRMED,
        source: DomainSource = DomainSource.INFORMED,
    ) -> Any:
        return f.new_link(
            self.run,
            self.sf,
            now=self.now,
            company_id=empresa.id,
            fqdn=fqdn,
            status=status,
            source=source,
        )

    def site(self, valor: str, fqdn: str, **kw: Any) -> tuple[UUID | None, UUID | None]:
        return f.site_contact(
            self.run, self.sf, now=self.now, valor=valor, fqdn=fqdn, pepper=self.pepper, **kw
        )

    def pagina(
        self,
        filtros: ContactExportFilters | None = None,
        *,
        after: str | None = None,
        page_size: int = 10,
    ) -> tuple[list[Candidate], str | None]:
        async def _p() -> tuple[list[Candidate], str | None]:
            async with self.sf() as s, s.begin():
                return await load_page(
                    s, filtros or ContactExportFilters(), after_cnpj=after, page_size=page_size
                )

        return self.run(_p())  # type: ignore[no-any-return]


@pytest.fixture
def c(
    run: Run,
    session_factory: Sf,
    clock: FrozenClock,
    settings: Settings,
    cnpj_factory: CnpjFactory,
) -> Cenario:
    return Cenario(run, session_factory, clock, settings, cnpj_factory)


def valores(cands: list[Candidate]) -> set[str]:
    return {x.value for x in cands}


def test_so_empresa_eligible_e_contatos_da_empresa(c: Cenario) -> None:
    ok = c.empresa("Ok")
    c.contato(ok, "ok@alfa.example", ContactOrigin.IMPORT)
    c.contato(ok, "+552122223333", ContactOrigin.REGISTRY)
    for i, el in enumerate(
        (Eligibility.PENDING, Eligibility.INELIGIBLE, Eligibility.NOT_IN_REGISTRY)
    ):
        outra = c.empresa(f"Outra{i}", eligibility=el)
        c.contato(outra, f"x{i}@beta.example", ContactOrigin.IMPORT)
    cands, cursor = c.pagina()
    assert valores(cands) == {"ok@alfa.example", "+552122223333"}
    assert {x.origin for x in cands} == {ContactOrigin.IMPORT, ContactOrigin.REGISTRY}
    assert all(x.links == () and x.domain_fqdn is None for x in cands)
    assert all(not x.domain_is_shared and x.evidence_id is None for x in cands)
    assert cursor == ok.cnpj


def test_contato_de_site_so_com_vinculo_confirmed(c: Cenario) -> None:
    emp = c.empresa()
    link = c.vinculo(emp, "alfa.example")
    _, ev = c.site("contato@alfa.example", "alfa.example")
    cands, _ = c.pagina()
    assert len(cands) == 1
    cand = cands[0]
    assert cand.domain_fqdn == "alfa.example"
    assert cand.domain_registrable == "alfa.example"
    assert cand.evidence_id == ev
    assert cand.evidence_url == "https://alfa.example/contato"
    assert cand.evidence_captured_at == c.now
    assert len(cand.links) == 1
    assert cand.links[0].kind is DomainLinkKind.WEBSITE
    assert cand.links[0].source is DomainSource.INFORMED
    assert link.id is not None


@pytest.mark.parametrize(
    "status",
    [DomainLinkStatus.CANDIDATE, DomainLinkStatus.REVIEW_REQUIRED, DomainLinkStatus.REJECTED],
)
def test_vinculo_nao_confirmado_nao_exporta(c: Cenario, status: DomainLinkStatus) -> None:
    emp = c.empresa()
    c.vinculo(emp, "alfa.example", status)
    c.site("contato@alfa.example", "alfa.example")
    cands, _ = c.pagina()
    assert cands == []


def test_dominio_compartilhado_vem_marcado(c: Cenario) -> None:
    emp = c.empresa()
    f.mark_shared(c.run, c.sf, now=c.now, fqdn="alfa.example")
    c.vinculo(emp, "alfa.example")  # a fábrica grava CONFIRMED por SQL de teste
    c.site("contato@alfa.example", "alfa.example")
    cands, _ = c.pagina()
    assert len(cands) == 1
    assert cands[0].domain_is_shared is True


def test_dois_vinculos_do_mesmo_dominio_um_candidato(c: Cenario) -> None:
    emp = c.empresa()
    c.vinculo(emp, "alfa.example", source=DomainSource.INFORMED)
    c.vinculo(emp, "alfa.example", source=DomainSource.IMPORT_EMAIL)
    c.site("contato@alfa.example", "alfa.example")
    cands, _ = c.pagina()
    assert len(cands) == 1
    assert {v.kind for v in cands[0].links} == {DomainLinkKind.WEBSITE, DomainLinkKind.EMAIL}


def test_evidencias_do_vinculo_em_evidence_kinds(c: Cenario) -> None:
    emp = c.empresa()
    link = c.vinculo(emp, "alfa.example")
    for kind, url in (
        (EvidenceKind.CNPJ_EXACT, "https://alfa.example/a"),
        (EvidenceKind.NAME_MATCH, "https://alfa.example/b"),
    ):
        f.link_evidence(
            c.run, c.sf, now=c.now, link=link, source_url=url, excerpt="trecho", kind=kind
        )
    c.site("contato@alfa.example", "alfa.example")
    cands, _ = c.pagina()
    assert cands[0].links[0].evidence_kinds == {EvidenceKind.CNPJ_EXACT, EvidenceKind.NAME_MATCH}


def test_verificacao_do_contato(c: Cenario) -> None:
    emp = c.empresa()
    c.contato(emp, "+552122223333", ContactOrigin.IMPORT)
    c.contato(emp, "sem@alfa.example", ContactOrigin.IMPORT)
    f.contact_check(
        c.run,
        c.sf,
        now=c.now,
        valor="+552122223333",
        status="FORMAT_VALID",
        pepper=c.pepper,
        line_type=PhoneLineType.FIXED,
    )
    cands, _ = c.pagina()
    por = {x.value: x for x in cands}
    tel = por["+552122223333"]
    assert tel.check_status == "FORMAT_VALID"
    assert tel.check_line_type is PhoneLineType.FIXED
    assert tel.check_checked_at == c.now
    sem = por["sem@alfa.example"]
    assert (sem.check_status, sem.check_line_type) == (None, None)
    assert (sem.check_checked_at, sem.check_expires_at) == (None, None)


def test_mesmo_contato_de_dominio_para_duas_empresas(c: Cenario) -> None:
    a, b = c.empresa("A"), c.empresa("B")
    c.vinculo(a, "alfa.example")
    c.vinculo(b, "alfa.example")
    c.site("contato@alfa.example", "alfa.example")
    cands, _ = c.pagina()
    assert {x.cnpj for x in cands} == {a.cnpj, b.cnpj}
    assert len(cands) == 2


def test_filtros(c: Cenario) -> None:
    outro_import = f.new_import(c.run, c.sf, now=c.now)
    a = c.empresa("A")
    b = c.empresa("B", import_id=outro_import)
    c.contato(a, "a@alfa.example", ContactOrigin.IMPORT)
    c.contato(a, "+552122223333", ContactOrigin.REGISTRY)
    c.contato(b, "b@beta.example", ContactOrigin.IMPORT)
    c.vinculo(a, "alfa.example")
    c.site(
        "pessoa@alfa.example",
        "alfa.example",
        looks_personal=True,
        department=Department.HUMAN_RESOURCES,
    )

    def pega(**kw: Any) -> set[str]:
        return valores(c.pagina(ContactExportFilters(**kw))[0])

    assert pega(import_id=c.import_id) == {"a@alfa.example", "+552122223333", "pessoa@alfa.example"}
    assert pega(import_id=outro_import) == {"b@beta.example"}
    assert pega(types=frozenset({ContactType.EMAIL})) == {
        "a@alfa.example",
        "b@beta.example",
        "pessoa@alfa.example",
    }
    assert pega(departments=frozenset({Department.HUMAN_RESOURCES})) == {"pessoa@alfa.example"}
    assert pega(origins=frozenset({ContactOrigin.REGISTRY})) == {"+552122223333"}
    assert pega(include_personal=False) == {"a@alfa.example", "+552122223333", "b@beta.example"}


def test_paginacao_por_cnpj(c: Cenario) -> None:
    emps = [c.empresa(f"E{i}") for i in range(5)]
    for e in emps:
        c.contato(e, f"x{e.cnpj}@alfa.example", ContactOrigin.IMPORT)
    ordem = sorted(e.cnpj for e in emps)
    p1, k1 = c.pagina(page_size=2)
    p2, k2 = c.pagina(after=k1, page_size=2)
    p3, k3 = c.pagina(after=k2, page_size=2)
    assert (k1, k2, k3) == (ordem[1], ordem[3], ordem[4])
    assert [len(p1), len(p2), len(p3)] == [2, 2, 1]
    assert [x.cnpj for x in p1 + p2 + p3] == ordem
    assert c.pagina(after=k3, page_size=2) == ([], None)


def test_empresa_sem_contato_conta_para_o_cursor(c: Cenario) -> None:
    emps = [c.empresa(f"E{i}") for i in range(2)]
    ordem = sorted(e.cnpj for e in emps)
    cands, cursor = c.pagina(page_size=2)
    assert cands == []
    assert cursor == ordem[1]


@pytest.mark.parametrize("tamanho", [0, 1001])
def test_page_size_fora_da_faixa(c: Cenario, tamanho: int) -> None:
    with pytest.raises(ValueError):  # noqa: PT011
        c.pagina(page_size=tamanho)


def test_numero_de_comandos_nao_depende_do_tamanho_da_pagina(c: Cenario) -> None:
    c.vinculo(c.empresa("Zero"), "alfa.example")
    c.site("contato@alfa.example", "alfa.example")

    def conta(**kw: Any) -> int:
        contagem = [0]

        def _antes(*_a: Any) -> None:
            contagem[0] += 1

        sync_engine = c.sf.kw["bind"].sync_engine
        event.listen(sync_engine, "before_cursor_execute", _antes)
        try:
            c.pagina(**kw)
        finally:
            event.remove(sync_engine, "before_cursor_execute", _antes)
        return contagem[0]

    uma = conta(page_size=1)
    for i in range(29):
        e = c.empresa(f"E{i}")
        c.contato(e, f"x{i}@alfa.example", ContactOrigin.IMPORT)
        c.vinculo(e, f"d{i}.example")
        c.site(f"y@d{i}.example", f"d{i}.example")
    trinta = conta(page_size=30)
    assert uma == trinta
    assert uma > 0


# ---------- T8-37: exportação de ponta a ponta ----------


class VerificadorEspiao:
    """`SuppressionChecker` que não suprime nada, anota as chamadas e pode falhar na N-ésima."""

    def __init__(self, falha_na: int | None = None) -> None:
        self.chamadas: list[list[tuple[Any, str]]] = []
        self.falha_na = falha_na

    async def filter_suppressed(self, pares: Any) -> set[tuple[Any, str]]:
        self.chamadas.append(list(pares))
        if self.falha_na == len(self.chamadas):
            raise RuntimeError("falha do verificador")
        return set()


def exporta(
    c: Cenario,
    checker: Any,
    *,
    filtros: ContactExportFilters | None = None,
    page_size: int = 10,
    scorer: Any = None,
    stats: ExportStats | None = None,
    linhas: list[tuple[str, ...]] | None = None,
) -> list[tuple[str, ...]]:
    saida = linhas if linhas is not None else []

    async def _go() -> None:
        async for linha in iter_contact_rows(
            c.sf,
            checker,
            scorer or FakeScore(),
            FrozenClock(c.now),
            filtros or ContactExportFilters(),
            stats if stats is not None else ExportStats(),
            page_size=page_size,
        ):
            saida.append(linha)

    c.run(_go())
    return saida


def test_d8_4_evidencia_compartilhada_redigida_de_ponta_a_ponta(c: Cenario) -> None:
    emp = c.empresa("Alfa")
    c.vinculo(emp, "alfa.example")
    primeiro, segundo = "primeiro@alfa.example", "segundo@alfa.example"
    _, evidencia = c.site(primeiro, "alfa.example")
    assert evidencia is not None
    f.set_evidence(
        c.run,
        c.sf,
        evidence_id=evidencia,
        source_url=f"https://alfa.example/c/{primeiro}",
        excerpt=f"Fale com {primeiro}",
    )

    async def _segundo() -> None:
        async with c.sf() as s, s.begin():
            dominio = await domains_repo.get_or_create_domain(s, "alfa.example")
            await contacts_repo.upsert_contact(
                s,
                ContactUpsert(
                    type=ContactType.EMAIL,
                    normalized_value=segundo,
                    origin=ContactOrigin.SITE,
                    domain_id=dominio.id,
                    evidence_id=evidencia,
                ),
                pepper=c.pepper,
                now=c.now,
            )

    c.run(_segundo())

    async def _suprime() -> None:
        async with c.sf() as s, s.begin():
            await suppression_repo.add_suppression(
                s,
                contact_type=ContactType.EMAIL,
                normalized_value=primeiro,
                reason=SuppressionReason.OPPOSITION,
                pepper=c.pepper,
                now=c.now,
            )

    c.run(_suprime())
    stats = ExportStats()
    checker = PostgresSuppressionChecker(c.sf, pepper=c.pepper)
    linhas = exporta(c, checker, stats=stats)

    cab = list(CONTACT_EXPORT_COLUMNS)
    assert len(linhas) == 1
    linha = dict(zip(cab, linhas[0], strict=True))
    assert linha["valor"] == segundo
    assert linha["url_evidencia"] == ""
    assert linha["evidencia_em"] != ""
    corpo = "\n".join(",".join(x) for x in linhas)
    assert "about:suprimido" not in corpo
    assert "[suprimido]" not in corpo
    assert primeiro not in corpo
    assert stats.excluded.get("missing_evidence", 0) == 0


def test_falha_na_segunda_pagina_sobe_depois_das_linhas_da_primeira(c: Cenario) -> None:
    for i in range(30):
        c.contato(c.empresa(f"E{i}"), f"x{i}@alfa.example", ContactOrigin.IMPORT)
    checker = VerificadorEspiao(falha_na=2)
    linhas: list[tuple[str, ...]] = []
    with pytest.raises(RuntimeError, match="falha do verificador"):
        exporta(c, checker, page_size=10, linhas=linhas)
    assert len(linhas) == 10
    assert len(checker.chamadas) == 2


def test_pagina_sem_pares_nao_chama_o_verificador(c: Cenario) -> None:
    for i in range(3):
        c.empresa(f"E{i}")
    checker = VerificadorEspiao()
    assert exporta(c, checker) == []
    assert checker.chamadas == []


def test_pagina_com_pares_chama_o_verificador_uma_vez(c: Cenario) -> None:
    for i in range(3):
        e = c.empresa(f"E{i}")
        c.contato(e, f"x{i}@alfa.example", ContactOrigin.IMPORT)
        c.contato(e, "+552122223333", ContactOrigin.REGISTRY)
    checker = VerificadorEspiao()
    linhas = exporta(c, checker, page_size=10)
    assert len(linhas) == 6
    assert len(checker.chamadas) == 1
    assert len(checker.chamadas[0]) == 4  # pares distintos (tipo, valor)


def test_arquivo_de_referencia(c: Cenario) -> None:
    alfa = c.empresa("Alfa Ltda", cnpj=VALID_NUMERIC_HEAD)
    beta = c.empresa('Beta, "Comércio" ME', cnpj=VALID_NUMERIC_BRANCH)
    c.contato(alfa, "ok@alfa.example", ContactOrigin.IMPORT)
    c.contato(alfa, "+552122223333", ContactOrigin.REGISTRY)
    c.contato(beta, "=cmd@beta.example", ContactOrigin.IMPORT)
    c.vinculo(alfa, "alfa.example")
    c.site("contato@alfa.example", "alfa.example")
    c.site(
        "rh@alfa.example",
        "alfa.example",
        looks_personal=True,
        department=Department.HUMAN_RESOURCES,
        confidence=0.8,
    )
    f.contact_check(
        c.run,
        c.sf,
        now=c.now,
        valor="+552122223333",
        status="FORMAT_VALID",
        pepper=c.pepper,
        line_type=PhoneLineType.FIXED,
    )
    f.contact_check(
        c.run, c.sf, now=c.now, valor="ok@alfa.example", status="SYNTAX_INVALID", pepper=c.pepper
    )
    scorer = FakeScore(modo="confiança")
    linhas = exporta(
        c, VerificadorEspiao(), filtros=ContactExportFilters(include_invalid=True), scorer=scorer
    )

    async def _corpo() -> bytes:
        async def _it() -> Any:
            for linha in linhas:
                yield linha

        return b"".join([b async for b in encode_csv(CONTACT_EXPORT_COLUMNS, _it())])

    corpo = asyncio.run(_corpo())
    assert corpo == OURO.read_bytes()
