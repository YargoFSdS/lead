"""Paridade migração x ORM (spec 00 §5.6): `upgrade head` e `create_all` dão o mesmo banco."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from sqlalchemy import Connection, text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.repositories.models import Base
from tests.conftest import _alembic

SCHEMA_MIG = "parity_mig"
SCHEMA_ORM = "parity_orm"

QUERIES = {
    "constraints": (
        "SELECT conrelid::regclass::text || '.' || conname, pg_get_constraintdef(oid)"
        " FROM pg_constraint WHERE connamespace = '{s}'::regnamespace"
        " AND contype IN ('c', 'u', 'p', 'f')"
    ),
    "indexes": "SELECT indexname, indexdef FROM pg_indexes WHERE schemaname = '{s}'",
    "columns": (
        "SELECT table_name || '.' || column_name,"
        " data_type || '|' || udt_name || '|' || coalesce(character_maximum_length::text, '')"
        " || '|' || coalesce(numeric_precision::text, '') || ','"
        " || coalesce(numeric_scale::text, '') || '|' || is_nullable || '|'"
        " || coalesce(column_default, '') || '|' || is_identity || '|'"
        " || coalesce(identity_generation, '')"
        " FROM information_schema.columns WHERE table_schema = '{s}'"
    ),
    "enums": (
        "SELECT t.typname, string_agg(e.enumlabel, ',' ORDER BY e.enumsortorder)"
        " FROM pg_type t JOIN pg_enum e ON e.enumtypid = t.oid"
        " WHERE t.typnamespace = '{s}'::regnamespace GROUP BY t.typname"
    ),
}


def _create_all(sync_conn: Connection) -> None:
    Base.metadata.create_all(sync_conn)


def _snapshot(
    run: Callable[..., Any], engine: AsyncEngine, schema: str
) -> dict[str, dict[str, str]]:
    async def _go() -> dict[str, dict[str, str]]:
        out: dict[str, dict[str, str]] = {}
        async with engine.connect() as conn:
            for kind, sql in QUERIES.items():
                rows = (await conn.execute(text(sql.format(s=schema)))).all()
                out[kind] = {
                    str(k).replace(f"{schema}.", ""): str(v).replace(f"{schema}.", "")
                    for k, v in rows
                }
        return out

    return run(_go())


def test_migration_and_create_all_produce_the_same_schema(
    migrations_engine: AsyncEngine, run: Callable[..., Any]
) -> None:
    async def _build() -> None:
        async with migrations_engine.begin() as conn:
            for schema in (SCHEMA_MIG, SCHEMA_ORM):
                await conn.execute(text(f"DROP SCHEMA IF EXISTS {schema} CASCADE"))
                await conn.execute(text(f"CREATE SCHEMA {schema}"))
            await conn.execute(text(f"SET LOCAL search_path = {SCHEMA_MIG}"))
            await conn.run_sync(_alembic, "upgrade", "head")
            await conn.execute(text(f"SET LOCAL search_path = {SCHEMA_ORM}"))
            await conn.run_sync(_create_all)

    async def _drop() -> None:
        async with migrations_engine.begin() as conn:
            for schema in (SCHEMA_MIG, SCHEMA_ORM):
                await conn.execute(text(f"DROP SCHEMA IF EXISTS {schema} CASCADE"))

    try:
        run(_build())
        mig = _snapshot(run, migrations_engine, SCHEMA_MIG)
        orm = _snapshot(run, migrations_engine, SCHEMA_ORM)
    finally:
        run(_drop())

    # a tabela de controle do Alembic só existe do lado da migração
    for kind in ("constraints", "indexes", "columns"):
        mig[kind] = {k: v for k, v in mig[kind].items() if not k.startswith("alembic_version")}
    assert len(mig["columns"]) > 100  # a comparação não é vazia
    for kind in QUERIES:
        assert mig[kind] == orm[kind], kind


def test_downgrade_leaves_only_alembic_version_in_public(
    migrations_engine: AsyncEngine, run: Callable[..., Any]
) -> None:
    async def _cycle() -> tuple[list[str], list[str]]:
        async with migrations_engine.begin() as conn:
            await conn.run_sync(_alembic, "upgrade", "head")
            await conn.run_sync(_alembic, "downgrade", "base")
        async with migrations_engine.connect() as conn:
            classes = (
                await conn.execute(
                    text(
                        "SELECT relname FROM pg_class"
                        " WHERE relnamespace = 'public'::regnamespace ORDER BY relname"
                    )
                )
            ).scalars()
            types = (
                await conn.execute(
                    text(
                        "SELECT typname FROM pg_type t JOIN pg_enum e ON e.enumtypid = t.oid"
                        " WHERE t.typnamespace = 'public'::regnamespace"
                    )
                )
            ).scalars()
            return list(classes), list(types)

    classes, enum_types = run(_cycle())
    assert [c for c in classes if not c.startswith("alembic_version")] == []
    assert "alembic_version" in classes
    assert enum_types == []
