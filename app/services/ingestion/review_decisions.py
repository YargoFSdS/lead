"""Leitura do CSV de decisões de revisão (spec 01 §6 R18 a R20; §8 test_review_decisions.py)."""

from __future__ import annotations

from app.domain.constants import REVIEW_MAX_ROWS
from app.domain.models import ReviewDecisionReport, ReviewDecisionRow
from app.services.ingestion.errors import IMPORT_TOO_MANY_ROWS, ImportFileError
from app.services.ingestion.rows import CsvRow


class InvalidReviewReport(ValueError):
    """Relatório inconsistente do aplicador (rejeitada sem motivo); sem dado de célula."""


def to_decision_row(row: CsvRow) -> ReviewDecisionRow:
    """Monta a linha crua (R18). A T1 não valida UUID nem valor de decisão: isso é da T8."""
    return ReviewDecisionRow(
        line=row.line,
        company_domain_id=row.cells.get("company_domain_id", "").strip(),
        decision_raw=row.cells.get("decisao", "").strip(),
        note=_note(row.cells.get("motivo_decisao", "")),
    )


def ensure_row_limit(count: int) -> None:
    """R20: a aplicação é uma transação única, então o limite é fixo antes do aplicador."""
    if count > REVIEW_MAX_ROWS:
        raise ImportFileError(IMPORT_TOO_MANY_ROWS)


def summarize(report: ReviewDecisionReport) -> tuple[int, int, list[dict[str, int | str]]]:
    """R19: devolve (aceitas, rejeitadas, [{line, reason}] das rejeitadas, na ordem)."""
    accepted = report.applied + report.unchanged + report.skipped
    rejected: list[dict[str, int | str]] = []
    for outcome in report.outcomes:
        if outcome.result != "rejected":
            continue
        if not outcome.reason:
            raise InvalidReviewReport(f"linha {outcome.line} rejeitada sem motivo")
        rejected.append({"line": outcome.line, "reason": outcome.reason})
    return accepted, report.rejected, rejected


# Teto de memória do motivo (a T8 rejeita acima de 500, REVIEW_NOTE_TOO_LONG; o corte fica acima).
_NOTE_MAX = 1000


def _note(raw: str) -> str | None:
    """Motivo (R18): strip, remove um apóstrofo inicial (posto contra fórmula); vazio vira None."""
    text = raw.strip()
    if text.startswith("'"):
        text = text[1:]
    return text[:_NOTE_MAX] or None
