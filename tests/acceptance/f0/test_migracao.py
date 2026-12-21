"""Migração e restrições do banco (R13 a R15): steps locais."""

from __future__ import annotations

import uuid
from collections.abc import Callable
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


@when(parsers.parse('um contato é inserido direto no banco com dono "{dono}"'))
def _when_15(dono: str) -> None:
    raise NotImplementedError('F0-26: um contato é inserido direto no banco com dono "{dono}"')


@when(parsers.parse('a operação inválida "{operacao}" é tentada direto no banco'))
def _when_16(operacao: str) -> None:
    raise NotImplementedError('F0-26: a operação inválida "{operacao}" é tentada direto no banco')


@then(parsers.parse("o banco recusa a operação por violação de restrição"))
def _then_17(ctx: ScenarioState) -> None:
    assert isinstance(ctx.error, IntegrityError)
