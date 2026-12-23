"""Decisão de elegibilidade da etapa REGISTRY (spec 02 Parte I, R12)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.domain.enums import Eligibility, RegistryStatus, Step
from app.services.registry import status
from app.services.registry.status import RegistryDecision, decide_eligibility

pytestmark = pytest.mark.t2

T0 = datetime(2026, 12, 23, 12, 0, 0, tzinfo=UTC)


def test_active_record_is_eligible_and_proposes_free_domain() -> None:
    decisao = decide_eligibility(RegistryStatus.ACTIVE, company_created_at=T0, last_load_at=T0)

    esperado = RegistryDecision(Eligibility.ELIGIBLE, Step.DOMAIN_FREE, "registry.active", None)
    assert decisao == esperado


@pytest.mark.parametrize(
    "situacao",
    [RegistryStatus.SUSPENDED, RegistryStatus.UNFIT, RegistryStatus.CLOSED, RegistryStatus.VOID],
)
def test_inactive_record_is_ineligible_and_ends_without_cost(situacao: RegistryStatus) -> None:
    decisao = decide_eligibility(situacao, company_created_at=T0, last_load_at=T0)

    assert decisao == RegistryDecision(Eligibility.INELIGIBLE, None, "registry.inactive", None)


def test_missing_record_without_any_load_is_snapshot_missing() -> None:
    decisao = decide_eligibility(None, company_created_at=T0, last_load_at=None)

    assert decisao == RegistryDecision(None, None, None, "REGISTRY_SNAPSHOT_MISSING")


def test_company_created_after_last_load_is_load_stale() -> None:
    decisao = decide_eligibility(
        None, company_created_at=T0 + timedelta(seconds=1), last_load_at=T0
    )

    assert decisao == RegistryDecision(None, None, None, "REGISTRY_LOAD_STALE")


def test_company_created_before_last_load_is_not_in_registry() -> None:
    decisao = decide_eligibility(None, company_created_at=T0 - timedelta(hours=1), last_load_at=T0)

    esperado = RegistryDecision(Eligibility.NOT_IN_REGISTRY, None, "registry.not_found", None)
    assert decisao == esperado


def test_company_created_exactly_at_last_load_is_not_in_registry() -> None:
    decisao = decide_eligibility(None, company_created_at=T0, last_load_at=T0)

    esperado = RegistryDecision(Eligibility.NOT_IN_REGISTRY, None, "registry.not_found", None)
    assert decisao == esperado


@pytest.mark.parametrize(
    "situacao",
    [RegistryStatus.ACTIVE, RegistryStatus.SUSPENDED],
)
def test_dates_do_not_matter_when_record_exists(situacao: RegistryStatus) -> None:
    decisao = decide_eligibility(
        situacao, company_created_at=T0 + timedelta(days=1), last_load_at=None
    )

    assert decisao.error_code is None
    assert decisao.eligibility is not None


def test_active_with_no_load_date_is_still_eligible() -> None:
    decisao = decide_eligibility(RegistryStatus.ACTIVE, company_created_at=T0, last_load_at=None)

    assert decisao.eligibility is Eligibility.ELIGIBLE
    assert decisao.next_step is Step.DOMAIN_FREE


def test_map_status_code_is_not_created_in_this_phase() -> None:
    assert not hasattr(status, "map_status_code")
