"""Escritas compartilhadas dos repositórios (R16 a R20, R26, R29 a R31, R33, R34): steps locais."""

from __future__ import annotations

import asyncio
import hashlib
from collections.abc import Callable
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from pytest_bdd import given, parsers, scenarios, then, when
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import FrozenClock
from app.core.hashing import value_hash
from app.domain.constants import JOB_ITEM_LEASE_SECONDS
from app.domain.enums import (
    CompanyDomainState,
    ContactOrigin,
    ContactType,
    EmailCheckStatus,
    EvidenceKind,
    EvidenceSourceType,
    ImportKind,
    JobItemStatus,
    JobStatus,
    Step,
    SuppressionReason,
)
from app.domain.models import JobOptions
from app.repositories import companies as companies_repo
from app.repositories import company_domains as links_repo
from app.repositories import contacts as contacts_repo
from app.repositories import domains as domains_repo
from app.repositories import evidence as evidence_repo
from app.repositories import imports as imports_repo
from app.repositories import job_items as items_repo
from app.repositories import jobs as jobs_repo
from app.repositories import provider_usage as usage_repo
from app.repositories import suppression as suppression_repo
from app.repositories.models import (
    CompanyDomainEvidenceRow,
    CompanyRow,
    ContactRow,
    EvidenceRow,
    ImportRow,
    JobRow,
    ProviderUsageRow,
    SuppressionRow,
)
from app.repositories.types import (
    CompanyUpsert,
    ContactCheckUpsert,
    ContactUpsert,
    EvidenceCreate,
    JobCreate,
    ProviderUsageCreate,
)
from tests.acceptance.conftest import (
    TEST_PEPPER,
    ScenarioState,
    contact_type_of,
    decide_for,
    ensure_import,
    find_item,
    propose_candidate,
    save_company_contact,
    save_site_contact,
    website_link,
)
from tests.conftest import TEST_NOW
from tests.fixtures.cnpj import CnpjFactory

scenarios("f0/repositorios.feature")


@given(parsers.parse('a empresa "{nome}" tem a cidade "{cidade}" e o estado de domínio {estado}'))
def _given_1(
    nome: str,
    cidade: str,
    estado: str,
    ctx: ScenarioState,
    db_session: AsyncSession,
    run: Callable[..., Any],
    clock: FrozenClock,
) -> None:
    cnpj = ctx.cnpjs[nome]
    import_id = run(companies_repo.get_company(db_session, ctx.companies[nome])).import_id
    run(
        companies_repo.upsert_company(
            db_session, CompanyUpsert(cnpj=cnpj, import_id=import_id, city=cidade), now=clock.now()
        )
    )
    # exceção permitida (spec §5.7): preparação de teste grava CONFIRMED direto
    run(
        companies_repo.set_domain_state(
            db_session, ctx.companies[nome], CompanyDomainState[estado], now=clock.now()
        )
    )


@when(
    parsers.parse(
        'a empresa de CNPJ "{cnpj}" é gravada de novo sem cidade e com o nome fantasia "{fantasia}"'
    )
)
def _when_2(
    cnpj: str,
    fantasia: str,
    db_session: AsyncSession,
    run: Callable[..., Any],
    clock: FrozenClock,
) -> None:
    existing = run(companies_repo.get_company_by_cnpj(db_session, cnpj))
    assert existing is not None
    run(
        companies_repo.upsert_company(
            db_session,
            CompanyUpsert(cnpj=cnpj, import_id=existing.import_id, trade_name=fantasia),
            now=clock.now(),
        )
    )


def _company(
    ctx: ScenarioState, db_session: AsyncSession, run: Callable[..., Any], nome: str
) -> Any:
    row = run(companies_repo.get_company(db_session, ctx.companies[nome]))
    assert row is not None
    return row


@then(parsers.parse('existe {n:d} empresa com o CNPJ "{cnpj}"'))
def _then_3(n: int, cnpj: str, db_session: AsyncSession, run: Callable[..., Any]) -> None:
    count = run(
        db_session.scalar(
            select(func.count()).select_from(CompanyRow).where(CompanyRow.cnpj == cnpj)
        )
    )
    assert count == n


@then(parsers.parse('a cidade da empresa "{nome}" é "{cidade}"'))
def _then_4(
    nome: str, cidade: str, ctx: ScenarioState, db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    assert _company(ctx, db_session, run, nome).city == cidade


@then(parsers.parse('o nome fantasia da empresa "{nome}" é "{fantasia}"'))
def _then_5(
    nome: str, fantasia: str, ctx: ScenarioState, db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    assert _company(ctx, db_session, run, nome).trade_name == fantasia


@when(
    parsers.parse(
        'o candidato "{fqdn}" é proposto de novo com origem {source} para a empresa "{nome}"'
    )
)
def _when_6(
    fqdn: str,
    source: str,
    nome: str,
    ctx: ScenarioState,
    db_session: AsyncSession,
    run: Callable[..., Any],
) -> None:
    propose_candidate(ctx, nome, fqdn, source, db_session, run)


@when(
    parsers.parse(
        "uma decisão {decision} por {decided_by} é gravada para o "
        'vínculo da empresa "{nome}" com "{fqdn}"'
    )
)
def _when_7(
    decision: str,
    decided_by: str,
    nome: str,
    fqdn: str,
    ctx: ScenarioState,
    db_session: AsyncSession,
    run: Callable[..., Any],
    clock: FrozenClock,
) -> None:
    ctx.result = decide_for(ctx, nome, fqdn, decision, decided_by, db_session, run, clock.now())


@then(parsers.parse("a decisão não é aplicada"))
def _then_8(ctx: ScenarioState) -> None:
    assert ctx.result is False


@then(parsers.parse("a decisão é aplicada"))
def _then_9(ctx: ScenarioState) -> None:
    assert ctx.result is True


@given(parsers.parse('a evidência {kind} foi anexada ao vínculo da empresa "{nome}" com "{fqdn}"'))
def _given_10(
    kind: str,
    nome: str,
    fqdn: str,
    ctx: ScenarioState,
    db_session: AsyncSession,
    run: Callable[..., Any],
    clock: FrozenClock,
) -> None:
    link = website_link(ctx, nome, fqdn, db_session, run)
    evidence_id = run(
        evidence_repo.add_evidence(
            db_session,
            EvidenceCreate(
                domain_id=link.domain_id,
                company_id=link.company_id,
                source_type=EvidenceSourceType.PAGE_TEXT,
                kind=EvidenceKind(kind),
                source_url=f"https://{fqdn}/",
                excerpt=f"evidencia {kind}",
                captured_at=clock.now(),
            ),
            now=clock.now(),
        )
    )
    run(links_repo.attach_evidence(db_session, link.id, [evidence_id]))


def _sim(valor: str) -> bool:
    assert valor in ("sim", "não"), valor
    return valor == "sim"


def _save_check(
    email: str,
    status: str,
    provedor: str,
    expires_at: datetime | None,
    clock: FrozenClock,
    session: AsyncSession,
    run: Callable[..., Any],
) -> None:
    data = ContactCheckUpsert(
        type=ContactType.EMAIL,
        normalized_value=email,
        status=EmailCheckStatus(status),
        provider=provedor,
        expires_at=expires_at,
    )
    run(contacts_repo.upsert_contact_check(session, data, pepper=TEST_PEPPER, now=clock.now()))


@given(
    parsers.parse(
        'a verificação {status} do provedor "{provedor}" para o e-mail '
        '"{email}" válida por {n:d} dias'
    )
)
def _given_11(
    status: str,
    provedor: str,
    email: str,
    n: int,
    db_session: AsyncSession,
    run: Callable[..., Any],
    clock: FrozenClock,
) -> None:
    _save_check(email, status, provedor, clock.now() + timedelta(days=n), clock, db_session, run)


@when(
    parsers.parse(
        'a verificação {status} do provedor "{provedor}" é gravada para o e-mail "{email}"'
    )
)
def _when_12(
    status: str,
    provedor: str,
    email: str,
    db_session: AsyncSession,
    run: Callable[..., Any],
    clock: FrozenClock,
) -> None:
    _save_check(email, status, provedor, None, clock, db_session, run)


@then(parsers.parse('a verificação do e-mail "{email}" continua {status}'))
def _then_13(email: str, status: str, db_session: AsyncSession, run: Callable[..., Any]) -> None:
    row = run(
        contacts_repo.get_contact_check(
            db_session, ContactType.EMAIL, value_hash(email, TEST_PEPPER)
        )
    )
    assert row is not None
    assert row.status == status


@when(parsers.parse('o contato "{valor}" é gravado como importado para a empresa "{nome}"'))
def _when_14(
    valor: str, nome: str, ctx: ScenarioState, db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    ctx.result = save_company_contact(ctx, valor, nome, ContactOrigin.IMPORT, db_session, run)


@then(parsers.parse("a gravação do contato é recusada por supressão"))
def _then_15(ctx: ScenarioState) -> None:
    assert ctx.result is None


@when(parsers.parse('o valor "{valor}" é suprimido por {motivo}'))
def _when_16(valor: str, motivo: str, db_session: AsyncSession, run: Callable[..., Any]) -> None:
    run(
        suppression_repo.add_suppression(
            db_session,
            contact_type=contact_type_of(valor),
            normalized_value=valor,
            reason=SuppressionReason(motivo),
            pepper=TEST_PEPPER,
            now=TEST_NOW,
        )
    )


@then(parsers.parse("a lista de supressão tem {n:d} registro"))
def _then_17(n: int, db_session: AsyncSession, run: Callable[..., Any]) -> None:
    assert run(db_session.scalar(select(func.count()).select_from(SuppressionRow))) == n


@then(parsers.parse('nenhuma coluna da lista de supressão contém "{valor}"'))
def _then_18(valor: str, db_session: AsyncSession, run: Callable[..., Any]) -> None:
    rows = run(db_session.execute(select(SuppressionRow))).scalars().all()
    assert rows
    for row in rows:
        columns = (row.type, row.value_hash, row.reason, row.created_at)
        assert all(valor.lower() not in str(c).lower() for c in columns)


@then(parsers.parse("o motivo registrado para o valor suprimido é {motivo}"))
def _then_19(motivo: str, db_session: AsyncSession, run: Callable[..., Any]) -> None:
    row = run(db_session.execute(select(SuppressionRow))).scalar_one()
    assert row.reason == SuppressionReason(motivo)


@when(parsers.parse('o contato "{valor}" é gravado como do cadastro para a empresa "{nome}"'))
def _when_20(
    valor: str, nome: str, ctx: ScenarioState, db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    ctx.result = save_company_contact(ctx, valor, nome, ContactOrigin.REGISTRY, db_session, run)


@then(parsers.parse('a origem do contato "{valor}" da empresa "{nome}" é {source}'))
def _then_21(
    valor: str,
    nome: str,
    source: str,
    ctx: ScenarioState,
    db_session: AsyncSession,
    run: Callable[..., Any],
) -> None:
    origin = run(
        db_session.scalar(
            select(ContactRow.origin).where(
                ContactRow.company_id == ctx.companies[nome],
                ContactRow.normalized_value == valor,
            )
        )
    )
    assert origin == ContactOrigin(source)


@given(
    parsers.parse(
        'o contato "{valor}" publicado no domínio "{fqdn}" com pessoa '
        "física {pf} e desofuscado {des}"
    )
)
def _given_22(
    valor: str, fqdn: str, pf: str, des: str, db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    save_site_contact(valor, fqdn, db_session, run, looks_personal=_sim(pf), deobfuscated=_sim(des))


@when(
    parsers.parse(
        'o contato "{valor}" é publicado de novo no domínio "{fqdn}" '
        "com pessoa física {pf} e desofuscado {des}"
    )
)
def _when_23(
    valor: str, fqdn: str, pf: str, des: str, db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    save_site_contact(valor, fqdn, db_session, run, looks_personal=_sim(pf), deobfuscated=_sim(des))


@then(
    parsers.parse(
        'o contato "{valor}" do domínio "{fqdn}" está com pessoa física {pf} e desofuscado {des}'
    )
)
def _then_24(
    valor: str, fqdn: str, pf: str, des: str, db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    domain = run(domains_repo.get_domain_by_fqdn(db_session, fqdn))
    row = run(
        db_session.execute(
            select(ContactRow)
            .where(ContactRow.domain_id == domain.id, ContactRow.normalized_value == valor)
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    assert (row.looks_personal, row.deobfuscated) == (_sim(pf), _sim(des))


def _read_job(
    ctx: ScenarioState,
    db_session: AsyncSession,
    run: Callable[..., Any],
) -> tuple[Decimal, Decimal]:
    """`(reserved_usd, spent_usd)` do job do cenário, lido do banco."""
    stmt = select(JobRow.reserved_usd, JobRow.spent_usd).where(JobRow.id == ctx.job_id)

    async def _read() -> tuple[Decimal, Decimal]:
        factory = ctx.extra.get("factory")
        if factory is not None:
            async with factory() as other:
                reserved, spent = (await other.execute(stmt)).one()
        else:
            reserved, spent = (await db_session.execute(stmt)).one()
        return reserved, spent

    return run(_read())


@given(parsers.parse('um job em execução confirmado no banco com orçamento de "{valor}" dólares'))
def _given_25(
    valor: str,
    ctx: ScenarioState,
    committed_session_factory: Any,
    run: Callable[..., Any],
    clock: FrozenClock,
) -> None:
    ctx.extra["factory"] = committed_session_factory

    async def _setup() -> None:
        async with committed_session_factory() as s:
            import_id, _ = await imports_repo.create_import(
                s,
                kind=ImportKind.COMPANIES,
                filename="cenario.csv",
                sha256=hashlib.sha256(b"r18").hexdigest(),
                now=clock.now(),
            )
            data = JobCreate(import_id=import_id, options=JobOptions(), budget_usd=Decimal(valor))
            ctx.job_id, _ = await jobs_repo.create_job(s, data, now=clock.now())
            await jobs_repo.set_job_status(s, ctx.job_id, JobStatus.RUNNING, now=clock.now())
            await s.commit()

    run(_setup())


@when(parsers.parse('{n:d} reservas de "{valor}" dólares são tentadas ao mesmo tempo'))
def _when_26(n: int, valor: str, ctx: ScenarioState, run: Callable[..., Any]) -> None:
    factory = ctx.extra["factory"]

    async def _one() -> bool:
        async with factory() as s:
            ok = await jobs_repo.reserve_budget(s, ctx.job_id, Decimal(valor))
            await s.commit()
            return ok

    async def _all() -> list[bool]:
        return list(await asyncio.gather(*[_one() for _ in range(n)]))

    ctx.result = run(_all())


@then(parsers.parse("exatamente {n:d} reservas são aceitas"))
def _then_27(n: int, ctx: ScenarioState) -> None:
    assert sum(ctx.result) == n


@then(parsers.parse('o valor reservado do job é "{valor}"'))
def _then_28(
    valor: str, ctx: ScenarioState, db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    assert _read_job(ctx, db_session, run)[0] == Decimal(valor)


@given(parsers.parse('uma reserva aceita de "{valor}" dólares'))
def _given_29(
    valor: str, ctx: ScenarioState, db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    assert run(jobs_repo.reserve_budget(db_session, ctx.job_id, Decimal(valor))) is True
    ctx.extra["reserved"] = Decimal(valor)


@when(parsers.parse('a reserva é liquidada com custo real de "{valor}" dólares'))
def _when_30(
    valor: str, ctx: ScenarioState, db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    run(
        jobs_repo.settle_budget(
            db_session, ctx.job_id, reserved=ctx.extra["reserved"], actual=Decimal(valor)
        )
    )


@then(parsers.parse('o valor gasto do job é "{valor}"'))
def _then_31(
    valor: str, ctx: ScenarioState, db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    assert _read_job(ctx, db_session, run)[1] == Decimal(valor)


@when(parsers.parse('uma reserva de "{valor}" dólares é tentada'))
def _when_32(
    valor: str, ctx: ScenarioState, db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    ctx.result = run(jobs_repo.reserve_budget(db_session, ctx.job_id, Decimal(valor)))


@then(parsers.parse("a reserva é recusada"))
def _then_33(ctx: ScenarioState) -> None:
    assert ctx.result is False


@given(parsers.parse('uma cobrança de "{valor}" dólares que ficou sem liquidar'))
def _given_34(
    valor: str,
    ctx: ScenarioState,
    db_session: AsyncSession,
    run: Callable[..., Any],
    clock: FrozenClock,
) -> None:
    assert run(jobs_repo.reserve_budget(db_session, ctx.job_id, Decimal(valor))) is True
    ctx.extra["usage_id"] = run(
        usage_repo.record_usage(
            db_session,
            ProviderUsageCreate(
                job_id=ctx.job_id,
                provider="fake",
                operation="search",
                units=1,
                estimated_cost_usd=Decimal(valor),
            ),
            now=clock.now(),
        )
    )


@when(parsers.parse("as reservas órfãs são liquidadas"))
def _when_35(
    ctx: ScenarioState, db_session: AsyncSession, run: Callable[..., Any], clock: FrozenClock
) -> None:
    ctx.result = run(jobs_repo.settle_orphan_reservations(db_session, now=clock.now()))


@then(parsers.parse('o registro de uso da cobrança tem custo real de "{valor}" dólares'))
def _then_36(
    valor: str, ctx: ScenarioState, db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    actual = run(
        db_session.scalar(
            select(ProviderUsageRow.actual_cost_usd).where(
                ProviderUsageRow.id == ctx.extra["usage_id"]
            )
        )
    )
    assert actual == Decimal(valor)


@then(parsers.parse("existe {n:d} registro de uso para o job"))
def _then_37(n: int, ctx: ScenarioState, db_session: AsyncSession, run: Callable[..., Any]) -> None:
    count = run(
        db_session.scalar(
            select(func.count())
            .select_from(ProviderUsageRow)
            .where(ProviderUsageRow.job_id == ctx.job_id)
        )
    )
    assert count == n


@given(parsers.parse("um job em execução confirmado no banco com {n:d} itens {step} pendentes"))
def _given_38(
    n: int,
    step: str,
    ctx: ScenarioState,
    committed_session_factory: Any,
    run: Callable[..., Any],
    clock: FrozenClock,
    cnpj_factory: CnpjFactory,
) -> None:
    ctx.extra["factory"] = committed_session_factory

    async def _setup() -> None:
        async with committed_session_factory() as s:
            import_id, _ = await imports_repo.create_import(
                s,
                kind=ImportKind.COMPANIES,
                filename="cenario.csv",
                sha256=hashlib.sha256(b"r19").hexdigest(),
                now=clock.now(),
            )
            data = JobCreate(import_id=import_id, options=JobOptions(), budget_usd=Decimal("10"))
            ctx.job_id, _ = await jobs_repo.create_job(s, data, now=clock.now())
            await jobs_repo.set_job_status(s, ctx.job_id, JobStatus.RUNNING, now=clock.now())
            company_ids = []
            for _i in range(n):
                company_id, _ = await companies_repo.upsert_company(
                    s,
                    CompanyUpsert(cnpj=cnpj_factory.numeric(), import_id=import_id),
                    now=clock.now(),
                )
                company_ids.append(company_id)
            await items_repo.enqueue_items(s, ctx.job_id, company_ids, Step[step], now=clock.now())
            await s.commit()

    run(_setup())


@when(parsers.parse("dois workers reservam até {n:d} itens cada ao mesmo tempo"))
def _when_39(n: int, ctx: ScenarioState, run: Callable[..., Any], clock: FrozenClock) -> None:
    factory = ctx.extra["factory"]
    barrier = asyncio.Barrier(2)

    async def _worker() -> list[Any]:
        async with factory() as s:
            await barrier.wait()
            claimed = await items_repo.claim_items(s, now=clock.now(), limit=n, job_id=ctx.job_id)
            await asyncio.sleep(0.05)  # segura as travas: o outro worker precisa pular os itens
            await s.commit()
            return claimed

    async def _both() -> list[list[Any]]:
        return list(await asyncio.gather(_worker(), _worker()))

    ctx.extra["batches"] = run(_both())


@then(parsers.parse("os dois workers juntos reservaram {n:d} itens distintos"))
def _then_40(n: int, ctx: ScenarioState) -> None:
    ids = [c.id for batch in ctx.extra["batches"] for c in batch]
    assert len(set(ids)) == n


@then(parsers.parse("nenhum item foi reservado pelos dois"))
def _then_41(ctx: ScenarioState) -> None:
    first, second = ({c.id for c in batch} for batch in ctx.extra["batches"])
    assert not first & second


@when(parsers.parse("um worker reserva até {n:d} itens"))
def _when_42(
    n: int,
    ctx: ScenarioState,
    db_session: AsyncSession,
    run: Callable[..., Any],
    clock: FrozenClock,
) -> None:
    ctx.result = run(items_repo.claim_items(db_session, now=clock.now(), limit=n))


@then(parsers.parse('o item {step} da empresa "{nome}" foi reservado de novo'))
def _then_43(step: str, nome: str, ctx: ScenarioState) -> None:
    assert [(c.company_id, c.step) for c in ctx.result] == [(ctx.companies[nome], Step[step])]


@then(parsers.parse('o item {step} da empresa "{nome}" tem {n:d} tentativas'))
def _then_44(
    step: str,
    nome: str,
    n: int,
    ctx: ScenarioState,
    db_session: AsyncSession,
    run: Callable[..., Any],
) -> None:
    item = find_item(ctx, nome, step, db_session, run)
    assert item is not None
    assert item.attempt_count == n


@then(parsers.parse("nenhum item foi reservado"))
def _then_45(ctx: ScenarioState) -> None:
    assert ctx.result == []


@given(
    parsers.parse('o item {step} da empresa "{nome}" já foi reservado {n:d} vezes e a posse venceu')
)
def _given_46(
    step: str,
    nome: str,
    n: int,
    ctx: ScenarioState,
    db_session: AsyncSession,
    run: Callable[..., Any],
    clock: FrozenClock,
) -> None:
    run(
        items_repo.enqueue_items(
            db_session, ctx.job_id, [ctx.companies[nome]], Step[step], now=clock.now()
        )
    )
    for _ in range(n):
        claimed = run(items_repo.claim_items(db_session, now=clock.now(), limit=1))
        assert len(claimed) == 1
        clock.advance(timedelta(seconds=JOB_ITEM_LEASE_SECONDS + 1))


@when(parsers.parse("as posses esgotadas são encerradas"))
def _when_47(
    ctx: ScenarioState, db_session: AsyncSession, run: Callable[..., Any], clock: FrozenClock
) -> None:
    ctx.result = run(items_repo.fail_exhausted_leases(db_session, now=clock.now()))


@then(parsers.parse("o worker reservou {n:d} item"))
def _then_48(n: int, ctx: ScenarioState) -> None:
    assert len(ctx.result) == n


def _complete(
    ctx: ScenarioState,
    token: Any,
    outcome: str,
    proximo: str,
    n: str,
    chave: str,
    db_session: AsyncSession,
    run: Callable[..., Any],
    clock: FrozenClock,
) -> None:
    ctx.result = run(
        items_repo.complete_item(
            db_session,
            token,
            status=JobItemStatus[outcome],
            now=clock.now(),
            next_step=Step[proximo],
            counters={chave: int(n)},
        )
    )


@when(
    parsers.re(
        r"o item reservado é concluído como (?P<outcome>[A-Z_]+) "
        r"propondo (?P<proximo>[A-Z_]+) e somando (?P<n>\d+) em "
        r'"(?P<chave>[^"]+)"'
    )
)
def _when_49(
    outcome: str,
    proximo: str,
    n: str,
    chave: str,
    ctx: ScenarioState,
    db_session: AsyncSession,
    run: Callable[..., Any],
    clock: FrozenClock,
) -> None:
    _complete(ctx, ctx.extra["claimed"], outcome, proximo, n, chave, db_session, run, clock)


@then(parsers.parse("a conclusão é aceita"))
def _then_50(ctx: ScenarioState) -> None:
    assert ctx.result is True


@given(parsers.parse("outro worker reservou o item de novo"))
def _given_51(
    ctx: ScenarioState, db_session: AsyncSession, run: Callable[..., Any], clock: FrozenClock
) -> None:
    claimed = run(items_repo.claim_items(db_session, now=clock.now(), limit=1, job_id=ctx.job_id))
    assert len(claimed) == 1
    ctx.extra["reclaimed"] = claimed[0]


@when(
    parsers.re(
        r"o primeiro worker conclui o item como (?P<outcome>[A-Z_]+) "
        r"propondo (?P<proximo>[A-Z_]+) e somando (?P<n>\d+) em "
        r'"(?P<chave>[^"]+)"'
    )
)
def _when_52(
    outcome: str,
    proximo: str,
    n: str,
    chave: str,
    ctx: ScenarioState,
    db_session: AsyncSession,
    run: Callable[..., Any],
    clock: FrozenClock,
) -> None:
    _complete(ctx, ctx.extra["claimed"], outcome, proximo, n, chave, db_session, run, clock)


@then(parsers.parse("a conclusão é recusada"))
def _then_53(ctx: ScenarioState) -> None:
    assert ctx.result is False


@when(parsers.parse('o item reservado é devolvido à fila com o erro "{codigo}"'))
def _when_54(
    codigo: str,
    ctx: ScenarioState,
    db_session: AsyncSession,
    run: Callable[..., Any],
    clock: FrozenClock,
) -> None:
    ctx.result = run(
        items_repo.schedule_retry(
            db_session,
            ctx.extra["claimed"],
            next_retry_at=clock.now() + timedelta(seconds=30),
            error_code=codigo,
            now=clock.now(),
        )
    )


@then(parsers.parse("a devolução é aceita"))
def _then_55(ctx: ScenarioState) -> None:
    assert ctx.result is True


@when(parsers.parse("os itens pagos do job são estacionados"))
def _when_56(
    ctx: ScenarioState, db_session: AsyncSession, run: Callable[..., Any], clock: FrozenClock
) -> None:
    ctx.result = run(items_repo.park_paid_items(db_session, ctx.job_id, now=clock.now()))


@when(parsers.parse("os itens abertos do job são cancelados"))
def _when_57(
    ctx: ScenarioState, db_session: AsyncSession, run: Callable[..., Any], clock: FrozenClock
) -> None:
    ctx.result = run(items_repo.cancel_open_items(db_session, ctx.job_id, now=clock.now()))


@when(parsers.parse("a varredura de itens presos roda"))
def _when_58(
    ctx: ScenarioState, db_session: AsyncSession, run: Callable[..., Any], clock: FrozenClock
) -> None:
    parked = run(items_repo.park_paid_items(db_session, None, now=clock.now()))
    cancelled = run(items_repo.cancel_open_items(db_session, None, now=clock.now()))
    ctx.result = (parked, cancelled)


def _create_keyed_job(
    ctx: ScenarioState, chave: str, session: AsyncSession, run: Callable[..., Any], now: datetime
) -> tuple[Any, bool]:
    data = JobCreate(
        import_id=ensure_import(ctx, session, run, now),
        options=JobOptions(),
        budget_usd=Decimal("10.000000"),
        idempotency_key=chave,
    )
    return run(jobs_repo.create_job(session, data, now=now))  # type: ignore[no-any-return]


@given(parsers.parse('um job criado com a chave de idempotência "{chave}"'))
def _given_59(
    chave: str,
    ctx: ScenarioState,
    db_session: AsyncSession,
    run: Callable[..., Any],
    clock: FrozenClock,
) -> None:
    ctx.job_id, _ = _create_keyed_job(ctx, chave, db_session, run, clock.now())


@when(parsers.parse('outro job é criado com a chave de idempotência "{chave}"'))
def _when_60(
    chave: str,
    ctx: ScenarioState,
    db_session: AsyncSession,
    run: Callable[..., Any],
    clock: FrozenClock,
) -> None:
    ctx.result = _create_keyed_job(ctx, chave, db_session, run, clock.now())


@then(parsers.parse("existe {n:d} job no banco"))
def _then_61(n: int, db_session: AsyncSession, run: Callable[..., Any]) -> None:
    assert int(run(db_session.scalar(select(func.count()).select_from(JobRow))) or 0) == n


@then(parsers.parse("a criação devolve o job original"))
def _then_62(ctx: ScenarioState) -> None:
    assert ctx.result == (ctx.job_id, False)


_FILE_SHA = hashlib.sha256(b"arquivo do cenario").hexdigest()


def _create_import(
    run: Callable[..., Any], session: AsyncSession, kind: str, now: datetime
) -> tuple[Any, bool]:
    return run(
        imports_repo.create_import(
            session, kind=ImportKind(kind), filename="arquivo.csv", sha256=_FILE_SHA, now=now
        )
    )


@given(parsers.parse("uma importação {kind} criada para um arquivo"))
def _given_63(
    kind: str,
    ctx: ScenarioState,
    db_session: AsyncSession,
    run: Callable[..., Any],
    clock: FrozenClock,
) -> None:
    ctx.import_id, _ = _create_import(run, db_session, kind, clock.now())


@when(parsers.parse("outra importação {kind} é criada para o mesmo arquivo"))
def _when_64(
    kind: str,
    ctx: ScenarioState,
    db_session: AsyncSession,
    run: Callable[..., Any],
    clock: FrozenClock,
) -> None:
    ctx.result = _create_import(run, db_session, kind, clock.now())


def _count_imports(run: Callable[..., Any], session: AsyncSession) -> int:
    stmt = select(func.count()).select_from(ImportRow).where(ImportRow.sha256 == _FILE_SHA)
    return int(run(session.scalar(stmt)) or 0)


@then(parsers.parse("existe {n:d} importação para esse arquivo"))
def _then_65(n: int, db_session: AsyncSession, run: Callable[..., Any]) -> None:
    assert _count_imports(run, db_session) == n


@then(parsers.parse("existem {n:d} importações para esse arquivo"))
def _then_66(n: int, db_session: AsyncSession, run: Callable[..., Any]) -> None:
    assert _count_imports(run, db_session) == n


@then(parsers.parse("a criação devolve a importação original"))
def _then_67(ctx: ScenarioState) -> None:
    assert ctx.result == (ctx.import_id, False)


# ---------- ADR-0007: vínculos e evidências ----------


@then(parsers.parse('os motivos do vínculo da empresa "{nome}" com "{fqdn}" incluem "{motivo}"'))
def _then_adr7_1(
    nome: str,
    fqdn: str,
    motivo: str,
    ctx: ScenarioState,
    db_session: AsyncSession,
    run: Callable[..., Any],
) -> None:
    assert motivo in website_link(ctx, nome, fqdn, db_session, run).reasons


@when(
    parsers.parse(
        'uma evidência do domínio "{outro}" é anexada ao vínculo da empresa "{nome}" com "{fqdn}"'
    )
)
def _when_adr7_2(
    outro: str,
    nome: str,
    fqdn: str,
    ctx: ScenarioState,
    db_session: AsyncSession,
    run: Callable[..., Any],
    clock: FrozenClock,
) -> None:
    link = website_link(ctx, nome, fqdn, db_session, run)
    other = run(domains_repo.get_or_create_domain(db_session, outro))
    data = EvidenceCreate(
        domain_id=other.id,
        company_id=None,
        source_type=EvidenceSourceType.PAGE_TEXT,
        kind=EvidenceKind.CNPJ_EXACT,
        source_url=f"https://{outro}/",
        excerpt="trecho de teste",
        captured_at=clock.now(),
    )
    evidence_id = run(evidence_repo.add_evidence(db_session, data, now=clock.now()))
    try:
        run(links_repo.attach_evidence(db_session, link.id, [evidence_id]))
    except ValueError:
        ctx.extra["attach_refused"] = True
    else:
        ctx.extra["attach_refused"] = False


@then(parsers.parse("a anexação é recusada"))
def _then_adr7_3(ctx: ScenarioState) -> None:
    assert ctx.extra["attach_refused"] is True


@then(
    parsers.parse(
        'o número de evidências ligadas ao vínculo da empresa "{nome}" com "{fqdn}" é {n:d}'
    )
)
def _then_adr7_4(
    n: int,
    nome: str,
    fqdn: str,
    ctx: ScenarioState,
    db_session: AsyncSession,
    run: Callable[..., Any],
) -> None:
    link = website_link(ctx, nome, fqdn, db_session, run)
    count = run(
        db_session.scalar(
            select(func.count())
            .select_from(CompanyDomainEvidenceRow)
            .where(CompanyDomainEvidenceRow.company_domain_id == link.id)
        )
    )
    assert count == n


@given(
    parsers.parse(
        'a evidência de trecho "{trecho}" do contato "{valor}" está ligada ao vínculo '
        'da empresa "{nome}" com "{fqdn}"'
    )
)
def _given_adr7_5(
    trecho: str,
    valor: str,
    nome: str,
    fqdn: str,
    ctx: ScenarioState,
    db_session: AsyncSession,
    run: Callable[..., Any],
    clock: FrozenClock,
) -> None:
    link = website_link(ctx, nome, fqdn, db_session, run)
    data = EvidenceCreate(
        domain_id=link.domain_id,
        company_id=None,
        source_type=EvidenceSourceType.PAGE_TEXT,
        kind=EvidenceKind.CONTACT_PUBLISHED,
        source_url=f"https://{fqdn}/contato",
        excerpt=trecho,
        captured_at=clock.now(),
    )
    evidence_id = run(evidence_repo.add_evidence(db_session, data, now=clock.now()))
    contact = ContactUpsert(
        type=contact_type_of(valor),
        normalized_value=valor,
        origin=ContactOrigin.SITE,
        domain_id=link.domain_id,
        evidence_id=evidence_id,
    )
    run(contacts_repo.upsert_contact(db_session, contact, pepper=TEST_PEPPER, now=clock.now()))
    run(links_repo.attach_evidence(db_session, link.id, [evidence_id]))


@then(parsers.parse('o número de evidências do domínio "{fqdn}" é {n:d}'))
def _then_adr7_6(n: int, fqdn: str, db_session: AsyncSession, run: Callable[..., Any]) -> None:
    domain = run(domains_repo.get_domain_by_fqdn(db_session, fqdn))
    count = run(
        db_session.scalar(
            select(func.count()).select_from(EvidenceRow).where(EvidenceRow.domain_id == domain.id)
        )
    )
    assert count == n


@then(parsers.parse('nenhuma evidência do domínio "{fqdn}" contém "{valor}"'))
def _then_adr7_7(fqdn: str, valor: str, db_session: AsyncSession, run: Callable[..., Any]) -> None:
    domain = run(domains_repo.get_domain_by_fqdn(db_session, fqdn))
    excerpts = run(
        db_session.scalars(select(EvidenceRow.excerpt).where(EvidenceRow.domain_id == domain.id))
    ).all()
    assert all(valor not in e for e in excerpts)
