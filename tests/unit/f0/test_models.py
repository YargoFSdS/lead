"""Modelos de valor (spec 00, §5.4.1)."""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import pytest
from pydantic import ValidationError

from app.domain.enums import (
    ContactOrigin,
    ContactType,
    Department,
    EvidenceKind,
    EvidenceSourceType,
    FetchStatus,
    IdentityBasis,
    MatchDecision,
    Step,
    StepOutcome,
)
from app.domain.models import (
    ContactClassification,
    ContactScoreInput,
    Evidence,
    ExtractedContact,
    FetchedPage,
    JobEstimate,
    JobOptions,
    MatchResult,
    ReviewDecisionReport,
    ReviewDecisionRow,
    ReviewRowOutcome,
    StepContext,
    StepResult,
)

NOW = datetime(2026, 1, 1, tzinfo=UTC)


def _score_kwargs() -> dict[str, Any]:
    return {
        "contact_type": ContactType.EMAIL,
        "origin": None,
        "has_evidence": False,
        "suppressed": False,
        "identity_basis": IdentityBasis.IMPORTED,
        "published_on_company_domain": False,
        "check_status": None,
        "check_expires_at": None,
        "now": NOW,
        "department": Department.UNKNOWN,
        "department_confidence": 0.5,
    }


def test_readme_match_result_example_validates() -> None:
    result = MatchResult.model_validate(
        {
            "candidate_id": "dom_001",
            "decision": "REVIEW_REQUIRED",
            "confidence": 0.65,
            "evidence_ids": ["ev_001", "ev_002"],
            "reasons": ["Nome compatível", "CNPJ não localizado"],
            "conflicts": [],
        }
    )
    assert result.decision is MatchDecision.REVIEW_REQUIRED
    assert result.evidence_ids == ("ev_001", "ev_002")


def test_match_result_extra_field_is_rejected() -> None:
    with pytest.raises(ValidationError):
        MatchResult.model_validate(
            {"candidate_id": "d", "decision": "REJECTED", "confidence": 0.1, "x": 1}
        )


def test_match_result_confidence_above_one_is_rejected() -> None:
    with pytest.raises(ValidationError):
        MatchResult(candidate_id="d", decision=MatchDecision.REJECTED, confidence=1.5)


def test_evidence_excerpt_over_300_chars_is_rejected() -> None:
    kwargs: dict[str, Any] = {
        "id": "ev_001",
        "kind": EvidenceKind.CITY_STATE,
        "source_type": EvidenceSourceType.PAGE_TEXT,
        "source_url": "https://a.com.br",
        "captured_at": NOW,
    }
    Evidence(excerpt="x" * 300, **kwargs)
    with pytest.raises(ValidationError):
        Evidence(excerpt="x" * 301, **kwargs)


def test_model_is_immutable() -> None:
    result = MatchResult(candidate_id="d", decision=MatchDecision.REJECTED, confidence=0.1)
    with pytest.raises(ValidationError):
        result.confidence = 0.2  # type: ignore[misc]


def test_fetched_page_needs_js_defaults_false() -> None:
    page = FetchedPage(
        requested_url="https://a.com.br",
        final_url="https://a.com.br",
        status=FetchStatus.OK,
        fetched_at=NOW,
    )
    assert page.needs_js is False


def test_contact_classification_rejects_looks_personal() -> None:
    with pytest.raises(ValidationError):
        ContactClassification.model_validate(
            {"department": "UNKNOWN", "confidence": 0.5, "looks_personal": True}
        )


def test_extracted_contact_optional_fields_and_defaults() -> None:
    contact = ExtractedContact(
        type=ContactType.EMAIL,
        normalized_value="a@b.com.br",
        page_url="https://b.com.br",
        page_kind=None,
        source_type=EvidenceSourceType.PAGE_TEXT,
        structured_hint="sales",
        site_registrable_domain="b.com.br",
    )
    assert contact.page_kind is None
    assert contact.structured_hint == "sales"
    assert contact.site_registrable_domain == "b.com.br"
    assert contact.looks_personal is False
    assert contact.deobfuscated is False


@pytest.mark.parametrize(
    "missing",
    [
        "contact_type",
        "origin",
        "has_evidence",
        "suppressed",
        "identity_basis",
        "published_on_company_domain",
        "check_status",
        "check_expires_at",
        "now",
        "department",
        "department_confidence",
    ],
)
def test_contact_score_input_requires_each_mandatory_field(missing: str) -> None:
    kwargs = _score_kwargs()
    del kwargs[missing]
    with pytest.raises(ValidationError):
        ContactScoreInput(**kwargs)


def test_contact_score_input_accepts_registry_origin() -> None:
    data = ContactScoreInput(**{**_score_kwargs(), "origin": ContactOrigin.REGISTRY})
    assert data.origin is ContactOrigin.REGISTRY
    assert data.looks_personal is False
    assert data.deobfuscated is False


def test_contact_score_input_department_confidence_above_one_is_rejected() -> None:
    with pytest.raises(ValidationError):
        ContactScoreInput(**{**_score_kwargs(), "department_confidence": 1.5})


def test_step_context_attempt_zero_is_rejected() -> None:
    from uuid import uuid4

    with pytest.raises(ValidationError):
        StepContext(
            job_id=uuid4(),
            job_item_id=uuid4(),
            company_id=uuid4(),
            step=Step.REGISTRY,
            options=JobOptions(),
            attempt=0,
        )


def test_job_options_defaults_are_false() -> None:
    options = JobOptions()
    assert (options.search_enabled, options.llm_enabled, options.email_verification_enabled) == (
        False,
        False,
        False,
    )


def test_review_row_outcome_rejects_unknown_result() -> None:
    with pytest.raises(ValidationError):
        ReviewRowOutcome(line=2, result="outro")  # type: ignore[arg-type]


def test_review_decision_row_line_below_two_is_rejected() -> None:
    with pytest.raises(ValidationError):
        ReviewDecisionRow(line=1, company_domain_id="x", decision_raw="")


def test_review_decision_report_holds_outcomes() -> None:
    report = ReviewDecisionReport(
        applied=1,
        unchanged=0,
        skipped=0,
        rejected=0,
        outcomes=(ReviewRowOutcome(line=2, result="applied"),),
    )
    assert report.outcomes[0].reason is None


def test_step_result_unknown_counter_is_rejected() -> None:
    with pytest.raises(ValidationError):
        StepResult(outcome=StepOutcome.DONE, counters={"x.y": 1})


def test_step_result_known_counter_is_accepted() -> None:
    result = StepResult(outcome=StepOutcome.DONE, counters={"registry.active": 1})
    assert result.next_step is None
    assert result.counters == {"registry.active": 1}


def test_job_estimate_is_immutable() -> None:
    estimate = JobEstimate(
        companies=1,
        by_step={Step.REGISTRY: 1},
        estimated_cost_usd={"total": Decimal("0")},
        assumptions=(),
    )
    with pytest.raises(ValidationError):
        estimate.companies = 2  # type: ignore[misc]
