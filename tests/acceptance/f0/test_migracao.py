"""Migração e restrições do banco (R13 a R15): steps locais."""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from decimal import Decimal
from typing import Any

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from pytest_bdd import given, parsers, scenarios, then, when
from sqlalchemy import Connection, insert, text
from sqlalchemy import Enum as SAEnum
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.repositories import companies as companies_repo
from app.repositories.models import Base, CompanyRow
from tests.acceptance.conftest import ScenarioState
from tests.conftest import TEST_NOW, _alembic

scenarios("f0/migracao.feature")


@pytest.fixture
def mig() -> dict[str, Any]:
    """Estado do cenário: tabelas e tipos listados, diferenças encontradas."""
    return {}


def _alembic_run(run: Callable[..., Any], engine: AsyncEngine, action: str, revision: str) -> None:
    async def _go() -> None:
        async with engine.begin() as conn:
            await conn.run_sync(_alembic, action, revision)

    run(_go())


def _scalars(run: Callable[..., Any], engine: AsyncEngine, sql: str) -> list[Any]:
    async def _go() -> list[Any]:
        async with engine.connect() as conn:
            return list((await conn.execute(text(sql))).scalars())

    return run(_go())


def _tables(run: Callable[..., Any], engine: AsyncEngine) -> set[str]:
    rows = _scalars(
        run,
        engine,
        "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
        " AND tablename <> 'alembic_version'",
    )
    return set(rows)


@given(parsers.parse("um banco de migração vazio"))
def _given_1(migrations_engine: AsyncEngine, run: Callable[..., Any]) -> None:
    assert _tables(run, migrations_engine) == set()


@given(parsers.parse('um banco de migração na revisão "{revisao}"'))
def _given_2(revisao: str, migrations_engine: AsyncEngine, run: Callable[..., Any]) -> None:
    _alembic_run(run, migrations_engine, "upgrade", revisao)


@given(parsers.parse("um banco de migração que já subiu e desceu"))
def _given_3(migrations_engine: AsyncEngine, run: Callable[..., Any]) -> None:
    _alembic_run(run, migrations_engine, "upgrade", "head")
    _alembic_run(run, migrations_engine, "downgrade", "base")


@when(parsers.parse('a migração sobe até "{revisao}"'))
def _when_4(revisao: str, migrations_engine: AsyncEngine, run: Callable[..., Any]) -> None:
    _alembic_run(run, migrations_engine, "upgrade", revisao)


@when(parsers.parse('a migração desce até "{revisao}"'))
def _when_5(revisao: str, migrations_engine: AsyncEngine, run: Callable[..., Any]) -> None:
    _alembic_run(run, migrations_engine, "downgrade", revisao)


@when(parsers.parse("os modelos ORM são comparados com o banco"))
def _when_6(mig: dict[str, Any], migrations_engine: AsyncEngine, run: Callable[..., Any]) -> None:
    def _compare(connection: Connection) -> list[Any]:
        ctx = MigrationContext.configure(connection, opts={"compare_type": True})
        return list(compare_metadata(ctx, Base.metadata))

    async def _go() -> list[Any]:
        async with migrations_engine.connect() as conn:
            return await conn.run_sync(_compare)

    mig["diff"] = run(_go())


@when(parsers.parse("os tipos enum do banco são listados"))
def _when_7(mig: dict[str, Any], migrations_engine: AsyncEngine, run: Callable[..., Any]) -> None:
    async def _go() -> dict[str, list[str]]:
        async with migrations_engine.connect() as conn:
            result = await conn.execute(
                text(
                    "SELECT t.typname, e.enumlabel FROM pg_type t"
                    " JOIN pg_enum e ON e.enumtypid = t.oid"
                    " JOIN pg_namespace n ON n.oid = t.typnamespace"
                    " WHERE n.nspname = 'public' ORDER BY t.typname, e.enumsortorder"
                )
            )
            found: dict[str, list[str]] = {}
            for name, label in result:
                found.setdefault(name, []).append(label)
            return found

    mig["enums"] = run(_go())


@then(parsers.parse("existem exatamente as tabelas do modelo de dados:"))
def _then_8(
    datatable: list[list[str]], migrations_engine: AsyncEngine, run: Callable[..., Any]
) -> None:
    esperadas = {linha[0] for linha in datatable[1:]}
    assert _tables(run, migrations_engine) == esperadas


@then(parsers.parse("não resta nenhuma tabela do projeto"))
def _then_9(migrations_engine: AsyncEngine, run: Callable[..., Any]) -> None:
    assert _tables(run, migrations_engine) == set()


@then(parsers.parse("não resta nenhum tipo enum do projeto"))
def _then_10(migrations_engine: AsyncEngine, run: Callable[..., Any]) -> None:
    rows = _scalars(
        run,
        migrations_engine,
        "SELECT t.typname FROM pg_type t JOIN pg_namespace n ON n.oid = t.typnamespace"
        " WHERE n.nspname = 'public' AND t.typtype = 'e'",
    )
    assert rows == []


@then(parsers.parse("existem {n:d} tabelas do projeto"))
def _then_11(n: int, migrations_engine: AsyncEngine, run: Callable[..., Any]) -> None:
    assert len(_tables(run, migrations_engine)) == n


@then(parsers.parse("nenhuma diferença é encontrada"))
def _then_12(mig: dict[str, Any]) -> None:
    assert mig["diff"] == []


@then(
    parsers.parse("cada tipo enum do banco tem exatamente os valores do enum Python correspondente")
)
def _then_13(mig: dict[str, Any]) -> None:
    python: dict[str, list[str]] = {}
    for table in Base.metadata.tables.values():
        for column in table.columns:
            if isinstance(column.type, SAEnum) and column.type.enum_class is not None:
                python[column.type.name] = [m.value for m in column.type.enum_class]
    assert mig["enums"] == python


@when(parsers.parse('outra linha de empresa com CNPJ "{cnpj}" é inserida direto no banco'))
def _when_14(
    cnpj: str, ctx: ScenarioState, db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    existing = run(companies_repo.get_company_by_cnpj(db_session, cnpj))
    assert existing is not None
    now = TEST_NOW

    async def _insert() -> None:
        async with db_session.begin_nested():
            await db_session.execute(
                insert(CompanyRow).values(
                    id=uuid.uuid4(),
                    cnpj=cnpj,
                    cnpj_root=cnpj[:8],
                    is_head=cnpj[8:12] == "0001",
                    import_id=existing.import_id,
                    created_at=now,
                    updated_at=now,
                )
            )

    try:
        run(_insert())
    except IntegrityError as exc:
        ctx.error = exc


_HASH = "a" * 64
_Op = Callable[[AsyncSession, ScenarioState], Awaitable[str]]


async def _one(session: AsyncSession, sql: str, **params: Any) -> Any:
    return (await session.execute(text(sql), params)).scalar_one()


async def _exec(session: AsyncSession, sql: str, **params: Any) -> None:
    await session.execute(text(sql), params)


def _company_id(ctx: ScenarioState) -> uuid.UUID:
    return next(iter(ctx.companies.values()))  # type: ignore[no-any-return]


async def _domain_id(session: AsyncSession) -> uuid.UUID:
    return await _one(session, "SELECT id FROM domains WHERE fqdn = 'empresa.example'")  # type: ignore[no-any-return]


async def _insert_contact(
    session: AsyncSession, company: uuid.UUID | None, domain: uuid.UUID | None, origin: str
) -> None:
    await _exec(
        session,
        "INSERT INTO contacts (id, company_id, domain_id, type, normalized_value, value_hash,"
        " origin, first_seen_at, last_seen_at) VALUES (:id, :c, :d, 'EMAIL', 'x@empresa.example',"
        " :h, :o, :t, :t)",
        id=uuid.uuid4(),
        c=company,
        d=domain,
        h=_HASH,
        o=origin,
        t=TEST_NOW,
    )


async def _insert_company(session: AsyncSession, cnpj: str, root: str) -> None:
    import_id = await _one(session, "SELECT import_id FROM companies LIMIT 1")
    await _exec(
        session,
        "INSERT INTO companies (id, cnpj, cnpj_root, is_head, import_id, created_at, updated_at)"
        " VALUES (:id, :cnpj, :root, true, :i, :t, :t)",
        id=uuid.uuid4(),
        cnpj=cnpj,
        root=root,
        i=import_id,
        t=TEST_NOW,
    )


async def _insert_job(session: AsyncSession, budget: str) -> uuid.UUID:
    job_id = uuid.uuid4()
    await _exec(
        session,
        "INSERT INTO jobs (id, import_id, options, budget_usd, created_at)"
        " VALUES (:id, (SELECT import_id FROM companies LIMIT 1), '{}'::jsonb, :b, :t)",
        id=job_id,
        b=Decimal(budget),
        t=TEST_NOW,
    )
    return job_id


async def _insert_domain(session: AsyncSession, fqdn: str) -> uuid.UUID:
    domain_id = uuid.uuid4()
    await _exec(
        session,
        "INSERT INTO domains (id, fqdn, registrable_domain) VALUES (:id, :f, 'empresa.example')",
        id=domain_id,
        f=fqdn,
    )
    return domain_id


async def _op_cnpj_lower(session: AsyncSession, ctx: ScenarioState) -> str:
    await _insert_company(session, "1a222333000181", "1a222333")
    return "ck_companies_cnpj_format"


async def _op_cnpj_root(session: AsyncSession, ctx: ScenarioState) -> str:
    await _insert_company(session, "99888777000100", "00000000")
    return "ck_companies_cnpj_root"


async def _op_fqdn_upper(session: AsyncSession, ctx: ScenarioState) -> str:
    await _insert_domain(session, "EMPRESA.EXAMPLE")
    return "ck_domains_fqdn_lower"


async def _op_phone_deliverable(session: AsyncSession, ctx: ScenarioState) -> str:
    await _exec(
        session,
        "INSERT INTO contact_checks (type, value_hash, status, provider, checked_at)"
        " VALUES ('PHONE', :h, 'DELIVERABLE', 'x', :t)",
        h=_HASH,
        t=TEST_NOW,
    )
    return "ck_contact_checks_status_by_type"


async def _op_email_mobile(session: AsyncSession, ctx: ScenarioState) -> str:
    await _exec(
        session,
        "INSERT INTO contact_checks (type, value_hash, status, line_type, provider, checked_at)"
        " VALUES ('EMAIL', :h, 'UNKNOWN', 'MOBILE', 'x', :t)",
        h=_HASH,
        t=TEST_NOW,
    )
    return "ck_contact_checks_line_type"


async def _op_negative_budget(session: AsyncSession, ctx: ScenarioState) -> str:
    await _insert_job(session, "-1")
    return "ck_jobs_money"


async def _op_item_repeated(session: AsyncSession, ctx: ScenarioState) -> str:
    job_id = await _insert_job(session, "1")
    for _ in range(2):
        await _exec(
            session,
            "INSERT INTO job_items (id, job_id, company_id, step, priority, created_at,"
            " updated_at) VALUES (:id, :j, :c, 'REGISTRY', 0, :t, :t)",
            id=uuid.uuid4(),
            j=job_id,
            c=_company_id(ctx),
            t=TEST_NOW,
        )
    return "uq_job_items_job_id_company_id_step"


async def _op_link_repeated(session: AsyncSession, ctx: ScenarioState) -> str:
    domain_id = await _insert_domain(session, "empresa.example")
    for _ in range(2):
        await _exec(
            session,
            "INSERT INTO company_domains (id, company_id, domain_id, kind, source, created_at,"
            " updated_at) VALUES (:id, :c, :d, 'WEBSITE', 'INFORMED', :t, :t)",
            id=uuid.uuid4(),
            c=_company_id(ctx),
            d=domain_id,
            t=TEST_NOW,
        )
    return "uq_company_domains_company_id_domain_id_kind"


async def _op_import_repeated(session: AsyncSession, ctx: ScenarioState) -> str:
    await _exec(
        session,
        "INSERT INTO imports (id, kind, filename, sha256, status, created_at)"
        " SELECT :id, kind, filename, sha256, status, :t FROM imports"
        " WHERE id = (SELECT import_id FROM companies LIMIT 1)",
        id=uuid.uuid4(),
        t=TEST_NOW,
    )
    return "uq_imports_kind_sha256"


async def _op_registry_kind_without_domain(session: AsyncSession, ctx: ScenarioState) -> str:
    await _exec(
        session,
        "INSERT INTO registry_records (cnpj, status, is_head, email_domain_kind, snapshot,"
        " loaded_at) VALUES ('99888777000100', 'ACTIVE', true, 'CORPORATE', '2026-11', :t)",
        t=TEST_NOW,
    )
    return "ck_registry_records_email_kind"


async def _op_registry_contact_domain_owner(session: AsyncSession, ctx: ScenarioState) -> str:
    await _insert_domain(session, "empresa.example")
    await _insert_contact(session, None, await _domain_id(session), "REGISTRY")
    return "ck_contacts_origin_owner"


_OPERATIONS: dict[str, _Op] = {
    "empresa com CNPJ em minúsculas": _op_cnpj_lower,
    "empresa com raiz diferente do CNPJ": _op_cnpj_root,
    "domínio com FQDN em maiúsculas": _op_fqdn_upper,
    "verificação de telefone com status DELIVERABLE": _op_phone_deliverable,
    "verificação de e-mail com tipo de linha MOBILE": _op_email_mobile,
    "job com orçamento negativo": _op_negative_budget,
    "item de job repetido para a mesma empresa e etapa": _op_item_repeated,
    "vínculo repetido de empresa, domínio e tipo": _op_link_repeated,
    "importação repetida do mesmo arquivo e tipo": _op_import_repeated,
    "registro da Receita com tipo de domínio e sem domínio": _op_registry_kind_without_domain,
    "contato de origem REGISTRY com dono domínio": _op_registry_contact_domain_owner,
}


def _attempt(ctx: ScenarioState, session: AsyncSession, run: Callable[..., Any], op: _Op) -> None:
    """Executa a operação num SAVEPOINT; guarda o IntegrityError e a restrição esperada."""

    async def _go() -> None:
        async with session.begin_nested():
            ctx.extra["constraint"] = await op(session, ctx)

    try:
        run(_go())
    except IntegrityError as exc:
        ctx.error = exc


@when(parsers.parse('um contato é inserido direto no banco com dono "{dono}"'))
def _when_15(
    dono: str, ctx: ScenarioState, db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    async def _op(session: AsyncSession, state: ScenarioState) -> str:
        domain = await _domain_id(session)
        if dono == "empresa e domínio":
            await _insert_contact(session, _company_id(state), domain, "IMPORT")
        else:
            assert dono == "nenhum"
            await _insert_contact(session, None, None, "SITE")
        return "ck_contacts_one_owner"

    _attempt(ctx, db_session, run, _op)


@when(parsers.parse('a operação inválida "{operacao}" é tentada direto no banco'))
def _when_16(
    operacao: str, ctx: ScenarioState, db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    _attempt(ctx, db_session, run, _OPERATIONS[operacao])


@then(parsers.parse("o banco recusa a operação por violação de restrição"))
def _then_17(ctx: ScenarioState) -> None:
    assert isinstance(ctx.error, IntegrityError)
    esperada = ctx.extra.get("constraint")
    if esperada is not None:
        assert esperada in str(ctx.error.orig)
