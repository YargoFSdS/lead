"""Entradas de score para a varredura de pureza e limites (spec 05, §7.2 e §9). Sem dado real."""

from __future__ import annotations

import functools
import itertools
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from app.domain.enums import (
    ContactOrigin,
    ContactType,
    Department,
    EmailCheckStatus,
    IdentityBasis,
    PhoneCheckStatus,
)
from app.domain.models import ContactScoreInput
from app.services.scoring.score import score_breakdown, score_contact

NOW = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)
CONFIDENCES: tuple[float, ...] = (0.0, 0.5, 0.69, 0.7, 0.95)
EXPECTED_COUNT = 3_870_720
MAX_VIOLATIONS = 20

_VALIDITY: tuple[datetime | None, ...] = (NOW + timedelta(days=1), NOW - timedelta(days=1), None)
_CHECKS: tuple[EmailCheckStatus | PhoneCheckStatus | None, ...] = (
    None,
    *EmailCheckStatus,
    *PhoneCheckStatus,
)
_ORIGINS: tuple[ContactOrigin | None, ...] = (None, *ContactOrigin)
_DEPARTMENTS: tuple[Department, ...] = tuple(Department)
_EVIDENCE = (False, True)
_FLAGS = (False, True)


def iter_score_inputs() -> Iterator[ContactScoreInput]:
    """Produto cartesiano de todas as combinações válidas de entrada (3.870.720)."""
    combinations = itertools.product(
        ContactType,
        _ORIGINS,
        _EVIDENCE,
        _FLAGS,  # suppressed
        IdentityBasis,
        _FLAGS,  # published_on_company_domain
        _CHECKS,
        _VALIDITY,
        _DEPARTMENTS,
        CONFIDENCES,
        _FLAGS,  # looks_personal
        _FLAGS,  # deobfuscated
    )
    for (
        contact_type,
        origin,
        has_evidence,
        suppressed,
        identity_basis,
        published,
        check_status,
        check_expires_at,
        department,
        confidence,
        looks_personal,
        deobfuscated,
    ) in combinations:
        yield ContactScoreInput.model_construct(
            contact_type=contact_type,
            origin=origin,
            has_evidence=has_evidence,
            suppressed=suppressed,
            identity_basis=identity_basis,
            published_on_company_domain=published,
            check_status=check_status,
            check_expires_at=check_expires_at,
            now=NOW,
            department=department,
            department_confidence=confidence,
            looks_personal=looks_personal,
            deobfuscated=deobfuscated,
        )


@dataclass(frozen=True)
class SweepReport:
    count: int
    violations: tuple[str, ...]  # guarda só as primeiras MAX_VIOLATIONS


def _check(entrada: ContactScoreInput, out: list[str]) -> None:
    """Confere R20 numa entrada e acumula violações em `out` (até MAX_VIOLATIONS)."""
    total = score_contact(entrada)
    breakdown = score_breakdown(entrada)
    if not isinstance(total, int) or total != breakdown.total:
        _add(out, f"contact: score_contact={total!r} breakdown.total={breakdown.total!r}", entrada)
    t = breakdown.total
    if not isinstance(t, int) or not 0 <= t <= 100:
        _add(out, f"range: total={t!r}", entrada)
    caps = (
        ("identidade", breakdown.identity, 30),
        ("publicação", breakdown.publication, 30),
        ("entregabilidade", breakdown.deliverability, 25),
        ("departamento", breakdown.department, 15),
    )
    for nome, pontos, teto in caps:
        if not isinstance(pontos, int) or not 0 <= pontos <= teto:
            _add(out, f"caps: {nome}={pontos!r} fora de 0..{teto}", entrada)
    if breakdown.zero_reason is None and breakdown.cap is None:
        soma = breakdown.identity + breakdown.publication + breakdown.deliverability
        soma += breakdown.department
        if t != soma:
            _add(out, f"sum: total={t} soma={soma}", entrada)
    if breakdown.version != "score-v1":
        _add(out, f"version: {breakdown.version!r}", entrada)


def _add(out: list[str], etiqueta: str, entrada: ContactScoreInput) -> None:
    if len(out) < MAX_VIOLATIONS:
        out.append(f"{etiqueta} entrada={entrada!r}")


@functools.cache
def sweep() -> SweepReport:
    """Uma passada pelo produto inteiro. Não captura exceção: NotImplementedError sobe."""
    violations: list[str] = []
    count = 0
    for entrada in iter_score_inputs():
        _check(entrada, violations)
        count += 1
    return SweepReport(count=count, violations=tuple(violations))
