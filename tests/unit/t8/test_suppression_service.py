"""T8-28: serviço de supressão (R23 a R25), sem banco."""

from __future__ import annotations

import logging
from typing import Any

import pytest

from app.domain.enums import ContactType, SuppressionReason
from app.repositories import suppression as repo
from app.repositories.types import SuppressionOutcome
from app.services.compliance.suppression import InvalidContactValue, suppress_contact
from tests.unit.t8._dubles import NOW, FakeSessionFactory, make_deps

EMAIL = "contato@empresa-alfa.example"
PHONE = "+552133334444"
OUTCOME = SuppressionOutcome(
    created=True,
    contacts_deleted=2,
    checks_deleted=1,
    evidence_deleted=3,
    evidence_redacted=4,
)


class Spy:
    def __init__(self, error: Exception | None = None, outcome: SuppressionOutcome = OUTCOME):
        self.error = error
        self.outcome = outcome
        self.calls: list[dict[str, Any]] = []

    async def __call__(self, session: Any, **kwargs: Any) -> SuppressionOutcome:
        self.calls.append(kwargs)
        if self.error is not None:
            raise self.error
        return self.outcome


def _setup(monkeypatch: pytest.MonkeyPatch, spy: Spy) -> tuple[Any, FakeSessionFactory]:
    monkeypatch.setattr(repo, "add_suppression", spy)
    factory = FakeSessionFactory()
    return make_deps(session_factory=factory), factory


async def test_chama_uma_vez_com_valor_normalizado(monkeypatch: pytest.MonkeyPatch) -> None:
    spy = Spy()
    deps, factory = _setup(monkeypatch, spy)
    result = await suppress_contact(
        deps,
        contact_type=ContactType.EMAIL,
        raw_value=EMAIL,
        reason=SuppressionReason.OPPOSITION,
    )
    assert result is OUTCOME
    assert spy.calls == [
        {
            "contact_type": ContactType.EMAIL,
            "normalized_value": EMAIL,
            "reason": SuppressionReason.OPPOSITION,
            "pepper": deps.settings.pepper,
            "now": deps.clock.now(),
        }
    ]
    assert spy.calls[0]["now"] == NOW
    assert [(s.committed, s.rolled_back) for s in factory.sessions] == [(1, 0)]


@pytest.mark.parametrize("raw", ["Contato@Empresa-Alfa.Example", "  contato@empresa-alfa.example "])
async def test_email_variacoes(monkeypatch: pytest.MonkeyPatch, raw: str) -> None:
    spy = Spy()
    deps, _ = _setup(monkeypatch, spy)
    await suppress_contact(
        deps, contact_type=ContactType.EMAIL, raw_value=raw, reason=SuppressionReason.BLOCK
    )
    assert spy.calls[0]["normalized_value"] == EMAIL


@pytest.mark.parametrize("raw", ["(21) 3333-4444", "021 3333 4444"])
async def test_telefone_variacoes(monkeypatch: pytest.MonkeyPatch, raw: str) -> None:
    spy = Spy()
    deps, _ = _setup(monkeypatch, spy)
    await suppress_contact(
        deps, contact_type=ContactType.PHONE, raw_value=raw, reason=SuppressionReason.BLOCK
    )
    assert spy.calls[0]["normalized_value"] == PHONE


@pytest.mark.parametrize(
    ("contact_type", "raw"),
    [
        (ContactType.EMAIL, "sem-arroba.example"),
        (ContactType.EMAIL, "a@b"),
        (ContactType.PHONE, "12345"),
        (ContactType.PHONE, "telefone"),
    ],
)
async def test_valor_invalido(
    monkeypatch: pytest.MonkeyPatch, contact_type: ContactType, raw: str
) -> None:
    spy = Spy()
    deps, _ = _setup(monkeypatch, spy)
    with pytest.raises(InvalidContactValue) as info:
        await suppress_contact(
            deps, contact_type=contact_type, raw_value=raw, reason=SuppressionReason.BLOCK
        )
    assert spy.calls == []
    assert raw not in str(info.value)
    assert raw not in repr(info.value)


async def test_runtime_error_propaga_com_rollback(monkeypatch: pytest.MonkeyPatch) -> None:
    deps, factory = _setup(monkeypatch, Spy(error=RuntimeError("falha")))
    with pytest.raises(RuntimeError):
        await suppress_contact(
            deps,
            contact_type=ContactType.EMAIL,
            raw_value=EMAIL,
            reason=SuppressionReason.BLOCK,
        )
    assert [(s.committed, s.rolled_back) for s in factory.sessions] == [(0, 1)]


async def test_value_error_vira_invalid(monkeypatch: pytest.MonkeyPatch) -> None:
    deps, factory = _setup(monkeypatch, Spy(error=ValueError("valor de supressão inválido")))
    with pytest.raises(InvalidContactValue) as info:
        await suppress_contact(
            deps,
            contact_type=ContactType.EMAIL,
            raw_value=EMAIL,
            reason=SuppressionReason.BLOCK,
        )
    assert EMAIL not in str(info.value)
    assert [(s.committed, s.rolled_back) for s in factory.sessions] == [(0, 1)]


async def test_log_sem_valor(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    deps, _ = _setup(monkeypatch, Spy())
    with caplog.at_level(logging.DEBUG):
        await suppress_contact(
            deps,
            contact_type=ContactType.EMAIL,
            raw_value="  Contato@Empresa-Alfa.Example ",
            reason=SuppressionReason.OPPOSITION,
        )
    records = [r for r in caplog.records if r.getMessage() == "suppression.applied"]
    assert len(records) == 1
    r = records[0].__dict__
    assert r["contact_type"] == "EMAIL"
    assert r["reason"] == "OPPOSITION"
    assert r["already_suppressed"] is False
    assert (r["contacts_deleted"], r["checks_deleted"]) == (2, 1)
    assert (r["evidence_deleted"], r["evidence_redacted"]) == (3, 4)
    for rec in caplog.records:
        text = str(rec.__dict__) + rec.getMessage()
        assert "empresa-alfa" not in text.lower()
        assert "contato@" not in text.lower()
