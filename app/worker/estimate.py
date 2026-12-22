"""Estimativa de job (spec 07, R17 e R18).

Somente leitura: não cria job, item, reserva nem uso. As contagens saem de um `GROUP BY` sobre a
subconsulta do universo (as primeiras `max_companies` empresas do lote na ordem de semeadura),
nunca empresa a empresa.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.sql import Subquery

from app.domain.constants import OPERATION_MATCH, OPERATION_SEARCH, OPERATION_VERIFY
from app.domain.deps import Deps
from app.domain.enums import CompanyDomainState, Eligibility, Step
from app.domain.models import JobEstimate, JobOptions
from app.repositories.models import CompanyRow

_CENTAVO = Decimal("0.01")
_ZERO = Decimal("0.00")
_PREMISSA_TARIFAS = "tarifas de config/tariffs.toml"
_PREMISSA_TETO = "{n} empresas ainda sem passada gratuita contadas como busca (teto)"
_PREMISSA_NAO_CONFIRMADOS = "e-mails de domínios ainda não confirmados não entram na conta"

Contagens = Mapping[tuple[Eligibility, CompanyDomainState], int]


@dataclass(frozen=True, slots=True)
class _Totais:
    empresas: int
    teto: int  # sem passada gratuita ainda: contadas como busca (R17)
    esgotada: int  # ELIGIBLE com FREE_EXHAUSTED
    em_revisao: int  # ELIGIBLE com REVIEW_REQUIRED


def _totais(contagens: Contagens) -> _Totais:
    teto = sum(
        n
        for (elegibilidade, dominio), n in contagens.items()
        if elegibilidade is Eligibility.PENDING
        or (elegibilidade is Eligibility.ELIGIBLE and dominio is CompanyDomainState.PENDING)
    )
    return _Totais(
        empresas=sum(contagens.values()),
        teto=teto,
        esgotada=contagens.get((Eligibility.ELIGIBLE, CompanyDomainState.FREE_EXHAUSTED), 0),
        em_revisao=contagens.get((Eligibility.ELIGIBLE, CompanyDomainState.REVIEW_REQUIRED), 0),
    )


def _parcela(valor: Decimal) -> Decimal:
    return valor.quantize(_CENTAVO, rounding=ROUND_HALF_UP)


def _universo(import_id: UUID, max_companies: int | None) -> Subquery:
    """Subconsulta do universo, na mesma ordem da semeadura (R3, 00 §5.6)."""
    ordenadas = (
        select(CompanyRow.eligibility, CompanyRow.domain_state)
        .where(CompanyRow.import_id == import_id)
        .order_by(CompanyRow.cnpj_root, CompanyRow.is_head.desc(), CompanyRow.cnpj)
    )
    if max_companies is not None:
        ordenadas = ordenadas.limit(max_companies)
    return ordenadas.subquery("universo")


async def _contagens(deps: Deps, import_id: UUID, max_companies: int | None) -> Contagens:
    universo = _universo(import_id, max_companies)
    consulta = (
        select(universo.c.eligibility, universo.c.domain_state, func.count().label("n"))
        .select_from(universo)
        .group_by(universo.c.eligibility, universo.c.domain_state)
    )
    async with deps.session_factory() as session:
        linhas = (await session.execute(consulta)).all()
    return {(linha.eligibility, linha.domain_state): int(linha.n) for linha in linhas}


async def estimate_job(
    deps: Deps, *, import_id: UUID, max_companies: int | None, options: JobOptions
) -> JobEstimate:
    totais = _totais(await _contagens(deps, import_id, max_companies))
    settings = deps.settings
    hoje: date = deps.clock.now().date()
    tarifas = deps.tariffs

    # S: passada gratuita esgotada ou ainda não feita (teto); só conta com busca habilitada
    empresas_busca = totais.esgotada + totais.teto if options.search_enabled else 0
    # L: empresas em revisão que vão ao matcher de IA
    empresas_ia = totais.em_revisao if options.llm_enabled else 0
    # DOMAIN_PAID = S + L; a parcela de IA cobra uma chamada por empresa que chega a essa etapa
    passos_pagos = empresas_busca + empresas_ia

    custo_busca = _ZERO
    if options.search_enabled:
        unidade = tarifas.unit_cost(settings.search_provider, OPERATION_SEARCH, hoje)
        custo_busca = _parcela(unidade * empresas_busca * settings.max_searches_per_company)

    custo_ia = _ZERO
    if options.llm_enabled:
        unidade = tarifas.unit_cost(settings.llm_provider, OPERATION_MATCH, hoje)
        custo_ia = _parcela(unidade * passos_pagos)

    # VALIDATE_PAID ainda não é contado: a verificação de e-mails entra em T7-27
    validar_pagos = 0
    custo_verificacao = _ZERO
    if options.email_verification_enabled:
        unidade = tarifas.unit_cost(settings.email_verifier_provider, OPERATION_VERIFY, hoje)
        custo_verificacao = _parcela(unidade * validar_pagos)

    premissas = [f"{settings.max_searches_per_company} busca por empresa"]
    if options.search_enabled and totais.teto > 0:
        premissas.append(_PREMISSA_TETO.format(n=totais.teto))
    premissas.append(_PREMISSA_TARIFAS)
    if passos_pagos > 0 and options.email_verification_enabled:
        premissas.append(_PREMISSA_NAO_CONFIRMADOS)

    return JobEstimate(
        companies=totais.empresas,
        by_step={Step.DOMAIN_PAID: passos_pagos, Step.VALIDATE_PAID: validar_pagos},
        estimated_cost_usd={
            "search": custo_busca,
            "llm": custo_ia,
            "email_verification": custo_verificacao,
            "total": custo_busca + custo_ia + custo_verificacao,
        },
        assumptions=tuple(premissas),
    )
