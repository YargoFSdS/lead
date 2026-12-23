"""Avaliação de domínios contra o golden (R51, R52). Spec 00, §5.9; spec 03, §6.8."""

import csv
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import PermanentError
from app.core.logging import get_logger
from app.core.normalize import CnpjError, normalize_cnpj, registrable_domain
from app.domain.constants import OPERATION_MATCH, OPERATION_SEARCH
from app.domain.deps import Deps
from app.domain.enums import CompanyDomainState, DecidedBy, DomainLinkStatus
from app.domain.models import EvalReport
from app.repositories.companies import get_company_by_cnpj
from app.repositories.models import (
    CompanyDomainRow,
    CompanyRow,
    DomainRow,
    JobItemRow,
    ProviderUsageRow,
)

logger = get_logger(__name__)


async def evaluate_domains(deps: Deps, *, golden: Path) -> EvalReport:
    """Mede o que está no banco (R51). Não roda etapa, não chama provedor, não grava nada."""
    rows = load_golden(golden)
    async with deps.session_factory() as session, session.begin():
        company_ids, links, states, cost = await _ler_banco(session, [row.cnpj for row in rows])
    for row in rows:
        if row.cnpj not in company_ids:
            # Só a linha: o CNPJ da amostra não vai para o log.
            logger.info("eval.company_missing", extra={"line": row.line})
    return compute_report(rows, company_ids, links, states, cost)


@dataclass(frozen=True, slots=True)
class GoldenRow:
    line: int
    cnpj: str
    expected_domain: str | None


@dataclass(frozen=True, slots=True)
class EvalLink:
    """Vínculo já lido para a avaliação (sem sessão). `fqdn` é o FQDN gravado no vínculo."""

    company_id: UUID
    fqdn: str
    status: DomainLinkStatus
    decided_by: DecidedBy | None


async def _ler_banco(
    session: AsyncSession, cnpjs: Sequence[str]
) -> tuple[dict[str, UUID], list[EvalLink], dict[UUID, CompanyDomainState], Decimal]:
    """Lê, só em leitura, o que `compute_report` precisa das empresas que existem no banco."""
    company_ids: dict[str, UUID] = {}
    for cnpj in dict.fromkeys(cnpjs):
        company = await get_company_by_cnpj(session, cnpj)
        if company is not None:
            company_ids[cnpj] = company.id
    ids = list(company_ids.values())
    if not ids:
        return company_ids, [], {}, Decimal(0)

    link_rows = (
        await session.execute(
            select(
                CompanyDomainRow.company_id,
                CompanyDomainRow.status,
                CompanyDomainRow.decided_by,
                DomainRow.fqdn,
            )
            .join(DomainRow, DomainRow.id == CompanyDomainRow.domain_id)
            .where(CompanyDomainRow.company_id.in_(ids))
        )
    ).all()
    links = [
        EvalLink(
            company_id=row.company_id,
            fqdn=row.fqdn,
            status=row.status,
            decided_by=row.decided_by,
        )
        for row in link_rows
    ]

    state_rows = (
        await session.execute(
            select(CompanyRow.id, CompanyRow.domain_state).where(CompanyRow.id.in_(ids))
        )
    ).all()
    states = {row.id: row.domain_state for row in state_rows}

    # R51: custo de busca e matcher dos jobs que têm item de empresa de `total`.
    job_ids = select(JobItemRow.job_id).where(JobItemRow.company_id.in_(ids))
    cost_sum: Decimal | None = (
        await session.execute(
            select(
                func.sum(
                    func.coalesce(
                        ProviderUsageRow.actual_cost_usd, ProviderUsageRow.estimated_cost_usd
                    )
                )
            ).where(
                ProviderUsageRow.operation.in_((OPERATION_SEARCH, OPERATION_MATCH)),
                ProviderUsageRow.job_id.in_(job_ids),
            )
        )
    ).scalar_one()
    cost = Decimal(0) if cost_sum is None else Decimal(cost_sum)
    return company_ids, links, states, cost


_GOLDEN_COLUMNS = ("cnpj", "expected_domain")


def _golden_invalid(line: int) -> PermanentError:
    # Só o número da linha: nunca o conteúdo (pode ser dado pessoal ou de empresa).
    return PermanentError(f"linha {line}", error_code="DOMAIN_GOLDEN_INVALID")


def _cell(record: list[str], index: int) -> str:
    return record[index].strip() if index < len(record) else ""


def load_golden(path: Path) -> list[GoldenRow]:
    """Lê a amostra rotulada (R52). Linha em branco é ignorada; erro de formato levanta.

    Cabeçalho inválido (ou arquivo vazio) é reportado como linha 1.
    """
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.reader(handle)
        header = next(reader, [])
        if not all(column in header for column in _GOLDEN_COLUMNS):
            raise _golden_invalid(1)
        cnpj_index = header.index("cnpj")
        domain_index = header.index("expected_domain")
        rows: list[GoldenRow] = []
        seen: set[str] = set()
        for record in reader:
            line = reader.line_num
            if not record:
                continue
            try:
                cnpj = normalize_cnpj(_cell(record, cnpj_index))
            except CnpjError:
                raise _golden_invalid(line) from None
            expected: str | None = None
            raw_domain = _cell(record, domain_index)
            if raw_domain:
                expected = registrable_domain(raw_domain)
                if expected is None:
                    raise _golden_invalid(line)
            if cnpj in seen:
                raise _golden_invalid(line)
            seen.add(cnpj)
            rows.append(GoldenRow(line=line, cnpj=cnpj, expected_domain=expected))
    return rows


def compute_report(
    rows: Sequence[GoldenRow],
    company_ids: Mapping[str, UUID],
    links: Sequence[EvalLink],
    states: Mapping[UUID, CompanyDomainState],
    cost: Decimal,
) -> EvalReport:
    """Calcula os sete campos da R51 a partir de dados já lidos (sem sessão, sem I/O).

    `rows`: linhas do golden (`load_golden`). `company_ids`: CNPJ normalizado -> `company_id`,
    só para as empresas que existem em `companies`; linha fora desse mapa não entra em nada.
    `links`: vínculos das empresas de `total` (qualquer estado). `states`: `domain_state` por
    `company_id`. `cost`: soma de `provider_usage` da R51 (`cost_usd`), já calculada por quem lê.
    """
    present = [row for row in rows if row.cnpj in company_ids]
    total = len(present)
    expected_by_company: dict[UUID, str | None] = {
        company_ids[row.cnpj]: row.expected_domain for row in present
    }

    # Pares distintos (empresa, domínio registrável) com CONFIRMED por RULE ou LLM.
    automatic: set[tuple[UUID, str]] = set()
    for link in links:
        if link.company_id not in expected_by_company:
            continue
        if link.status is not DomainLinkStatus.CONFIRMED:
            continue
        if link.decided_by not in (DecidedBy.RULE, DecidedBy.LLM):
            continue
        domain = registrable_domain(link.fqdn)
        if domain is not None:
            automatic.add((link.company_id, domain))

    correct = {
        (company_id, domain)
        for company_id, domain in automatic
        if expected_by_company[company_id] == domain
    }
    covered = {company_id for company_id, _ in correct}
    with_expected = [c for c, expected in expected_by_company.items() if expected is not None]
    covered_with_expected = sum(1 for c in with_expected if c in covered)
    review = sum(
        1
        for row in present
        if states.get(company_ids[row.cnpj]) is CompanyDomainState.REVIEW_REQUIRED
    )

    auto_confirmed = len(automatic)
    precision = len(correct) / auto_confirmed if auto_confirmed else None
    coverage = covered_with_expected / len(with_expected) if with_expected else 0.0
    review_fraction = review / total if total else 0.0
    return EvalReport(
        total=total,
        auto_confirmed=auto_confirmed,
        auto_confirmed_correct=len(correct),
        precision=precision,
        coverage=coverage,
        review_fraction=review_fraction,
        cost_usd=cost,
    )
