"""CSV de decisões de revisão: funções puras (spec 01 §6 R18 a R20; §8)."""

from __future__ import annotations

from typing import Literal

import pytest

from app.domain.models import ReviewDecisionReport, ReviewDecisionRow, ReviewRowOutcome
from app.services.ingestion.errors import ImportFileError
from app.services.ingestion.review_decisions import (
    InvalidReviewReport,
    ensure_row_limit,
    summarize,
    to_decision_row,
)
from app.services.ingestion.rows import CsvRow


def test_to_decision_row_strips_spaces_and_maps_the_three_columns() -> None:
    row = CsvRow(
        2,
        {
            "company_domain_id": " abc ",
            "decisao": " CONFIRMAR ",
            "motivo_decisao": " site confere ",
        },
    )

    assert to_decision_row(row) == ReviewDecisionRow(
        line=2, company_domain_id="abc", decision_raw="CONFIRMAR", note="site confere"
    )


def test_missing_decision_column_becomes_empty_string() -> None:
    row = to_decision_row(CsvRow(3, {"company_domain_id": "abc"}))

    assert row.decision_raw == ""


def test_missing_company_domain_id_becomes_empty_string() -> None:
    row = to_decision_row(CsvRow(3, {"decisao": "CONFIRMAR"}))

    assert row.company_domain_id == ""


@pytest.mark.parametrize("cells", [{}, {"motivo_decisao": "   "}])
def test_missing_or_blank_note_becomes_none(cells: dict[str, str]) -> None:
    row = to_decision_row(CsvRow(4, {"company_domain_id": "abc", "decisao": "CONFIRMAR", **cells}))

    assert row.note is None


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("'=x", "=x"), ("''x", "'x"), ("'", None)],
)
def test_note_loses_only_one_leading_apostrophe(raw: str, expected: str | None) -> None:
    row = to_decision_row(CsvRow(5, {"company_domain_id": "abc", "motivo_decisao": raw}))

    assert row.note == expected


def test_company_domain_id_and_decision_never_lose_apostrophe() -> None:
    row = to_decision_row(CsvRow(6, {"company_domain_id": "'abc", "decisao": "'CONFIRMAR"}))

    assert row.company_domain_id == "'abc"
    assert row.decision_raw == "'CONFIRMAR"


def test_extra_column_does_not_reach_any_field() -> None:
    row = to_decision_row(
        CsvRow(7, {"company_domain_id": "abc", "decisao": "REJEITAR", "cnpj": "11222333000181"})
    )

    assert "11222333000181" not in row.model_dump().values()
    assert row.note is None


Result = Literal["applied", "unchanged", "skipped", "rejected"]


def _outcome(line: int, result: Result, reason: str | None = None) -> ReviewRowOutcome:
    return ReviewRowOutcome(line=line, result=result, reason=reason)


def test_summarize_counts_accepted_and_lists_rejected_rows() -> None:
    report = ReviewDecisionReport(
        applied=1,
        unchanged=1,
        skipped=1,
        rejected=1,
        outcomes=(
            _outcome(2, "applied"),
            _outcome(3, "unchanged"),
            _outcome(4, "skipped"),
            _outcome(5, "rejected", "REVIEW_INVALID_DECISION"),
        ),
    )

    assert summarize(report) == (3, 1, [{"line": 5, "reason": "REVIEW_INVALID_DECISION"}])


def test_summarize_only_skipped_is_all_accepted() -> None:
    report = ReviewDecisionReport(
        applied=0,
        unchanged=0,
        skipped=2,
        rejected=0,
        outcomes=(_outcome(2, "skipped"), _outcome(3, "skipped")),
    )

    assert summarize(report) == (2, 0, [])


def test_summarize_only_rejected_lists_every_row_in_order() -> None:
    report = ReviewDecisionReport(
        applied=0,
        unchanged=0,
        skipped=0,
        rejected=2,
        outcomes=(
            _outcome(2, "rejected", "REVIEW_INVALID_DECISION"),
            _outcome(3, "rejected", "REVIEW_INVALID_UUID"),
        ),
    )

    assert summarize(report) == (
        0,
        2,
        [
            {"line": 2, "reason": "REVIEW_INVALID_DECISION"},
            {"line": 3, "reason": "REVIEW_INVALID_UUID"},
        ],
    )


def test_fifty_thousand_rows_pass_the_limit() -> None:
    ensure_row_limit(50_000)


def test_fifty_thousand_and_one_rows_fail_with_too_many_rows() -> None:
    with pytest.raises(ImportFileError) as info:
        ensure_row_limit(50_001)

    assert info.value.code == "IMPORT_TOO_MANY_ROWS"


def test_summarize_rejects_a_rejected_outcome_without_reason_with_own_error() -> None:
    report = ReviewDecisionReport(
        applied=0,
        unchanged=0,
        skipped=0,
        rejected=1,
        outcomes=(_outcome(7, "rejected"),),
    )

    with pytest.raises(InvalidReviewReport) as exc:
        summarize(report)

    assert "7" in str(exc.value)


def test_note_is_capped_at_1000_characters() -> None:
    row = to_decision_row(CsvRow(7, {"company_domain_id": "abc", "motivo_decisao": "n" * 70_000}))

    assert row.note == "n" * 1000
    assert len(row.note) > 500  # a T8 ainda enxerga "mais de 500" e rejeita REVIEW_NOTE_TOO_LONG
