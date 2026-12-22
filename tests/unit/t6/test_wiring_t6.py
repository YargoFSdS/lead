"""Montagem dos handlers da T6 (spec 00 §5.9 e §5.10; P2, P13)."""

from __future__ import annotations

from typing import Any, cast

from app.domain.enums import Step
from app.services.email_validation import free_handler, paid_handler
from app.services.email_validation.free_handler import ValidateFreeHandler
from app.services.email_validation.paid_handler import ValidatePaidHandler


def test_free_build_handler_devolve_o_handler_real() -> None:
    handler = free_handler.build_handler(cast(Any, object()))
    assert isinstance(handler, ValidateFreeHandler)
    assert handler.step is Step.VALIDATE_FREE


def test_paid_build_handler_devolve_o_handler_real() -> None:
    handler = paid_handler.build_handler(cast(Any, object()))
    assert isinstance(handler, ValidatePaidHandler)
    assert handler.step is Step.VALIDATE_PAID
