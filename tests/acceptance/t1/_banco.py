"""Consultas ao banco dos steps da T1 (funções auxiliares, sem steps; spec 01 §7).

Toda leitura usa `populate_existing`: os steps conferem o que está gravado, não o que está na
memória da sessão do teste (o importador grava por outra sessão, na mesma conexão).
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from typing import Any

from sqlalchemy import Select, Text, cast, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import ImportKind
from app.repositories.models import (
    Base,
    CompanyDomainRow,
    CompanyRow,
    ContactRow,
    DomainRow,
    ImportRow,
)


class Banco:
    """Leituras do banco de um cenário, feitas pela sessão do teste."""

    def __init__(self, session: AsyncSession, run: Callable[..., Any]) -> None:
        self._session = session
        self._run = run

    def _execute(self, consulta: Select[Any]) -> Any:
        return self._run(self._session.execute(consulta.execution_options(populate_existing=True)))

    def _todos(self, consulta: Select[Any]) -> list[Any]:
        return list(self._execute(consulta).scalars().all())

    def empresas(self) -> list[CompanyRow]:
        return self._todos(select(CompanyRow).order_by(CompanyRow.cnpj))

    def empresa(self, cnpj: str) -> CompanyRow:
        achadas = self._todos(select(CompanyRow).where(CompanyRow.cnpj == cnpj))
        assert len(achadas) == 1, f"{len(achadas)} empresas com o CNPJ informado, não 1"
        return achadas[0]

    def importacoes(self, kind: ImportKind | None = None) -> list[ImportRow]:
        consulta = select(ImportRow)
        if kind is not None:
            consulta = consulta.where(ImportRow.kind == kind)
        return self._todos(consulta)

    def importacoes_por_nome(self, filename: str) -> list[ImportRow]:
        return self._todos(select(ImportRow).where(ImportRow.filename == filename))

    def contatos(self, company_id: uuid.UUID) -> list[ContactRow]:
        return self._todos(select(ContactRow).where(ContactRow.company_id == company_id))

    def vinculos(self, company_id: uuid.UUID) -> list[tuple[CompanyDomainRow, DomainRow]]:
        consulta = (
            select(CompanyDomainRow, DomainRow)
            .join(DomainRow, DomainRow.id == CompanyDomainRow.domain_id)
            .where(CompanyDomainRow.company_id == company_id)
        )
        return [(vinculo, dominio) for vinculo, dominio in self._execute(consulta).all()]

    def dominios(self, fqdn: str) -> list[DomainRow]:
        return self._todos(select(DomainRow).where(DomainRow.fqdn == fqdn))


def todo_texto(session: AsyncSession, run: Callable[..., Any]) -> str:
    """Todas as colunas de todas as tabelas, convertidas a texto e juntadas por quebra de linha.

    Consulta de colunas (não de entidades): não usa `populate_existing`, que é opção de ORM.
    """
    partes: list[str] = []
    for tabela in Base.metadata.sorted_tables:
        consulta = select(*[cast(coluna, Text) for coluna in tabela.c])
        for linha in run(session.execute(consulta)).all():
            partes.extend(valor for valor in linha if valor is not None)
    return "\n".join(partes)
