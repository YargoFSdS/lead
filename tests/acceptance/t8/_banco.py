"""Consultas de teste da T8: cada uma abre a própria sessão por `t8.session_factory`."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from sqlalchemy import Text, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.models import Base


def em_tx[T](
    run: Callable[..., Any],
    sf: Callable[[], Any],
    fn: Callable[[AsyncSession], Awaitable[T]],
) -> T:
    """Roda `fn(session)` numa transação própria (commit ao fim, rollback se falhar)."""

    async def _roda() -> T:
        async with sf() as sessao, sessao.begin():
            return await fn(sessao)

    resultado: T = run(_roda())
    return resultado


def contar(run: Callable[..., Any], sf: Callable[[], Any], modelo: Any, *where: Any) -> int:
    """Número de linhas de `modelo` que casam com as condições (sem condição = todas)."""

    async def _conta(sessao: AsyncSession) -> int:
        consulta = select(func.count()).select_from(modelo)
        if where:
            consulta = consulta.where(*where)
        return int((await sessao.execute(consulta)).scalar_one())

    return em_tx(run, sf, _conta)


def retrato(run: Callable[..., Any], sf: Callable[[], Any]) -> str:
    """Texto de todas as colunas de todas as tabelas, em ordem estável (prova de que nada mudou)."""

    async def _retrato(sessao: AsyncSession) -> str:
        partes: list[str] = []
        for tabela in Base.metadata.sorted_tables:
            colunas = [cast(coluna, Text) for coluna in tabela.c]
            linhas = (await sessao.execute(select(*colunas).order_by(*colunas))).all()
            partes.append(f"[{tabela.name}]")
            partes.extend(
                "|".join("" if valor is None else str(valor) for valor in linha) for linha in linhas
            )
        return "\n".join(partes)

    return em_tx(run, sf, _retrato)
