"""T8-27: verificador de supressão (R26), sem banco."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import Any

import pytest

from app.core.hashing import value_hash
from app.core.settings import Settings
from app.domain.enums import ContactType
from app.domain.ports import SuppressionChecker
from app.repositories import suppression as repo
from app.services.compliance.checker import PostgresSuppressionChecker
from app.services.compliance.suppression import build_suppression_checker
from tests.unit.t8._dubles import FakeSessionFactory

PEPPER = b"pimenta-secreta-de-teste-0123456789"
EMAIL = "contato@empresa-alfa.example"
EMAIL2 = "vendas@empresa-alfa.example"
EMAIL3 = "rh@empresa-alfa.example"
PHONE = "+552133334444"


class Spy:
    def __init__(self, suppressed: set[str] | None = None, error: Exception | None = None) -> None:
        self.suppressed = suppressed or set()
        self.error = error
        self.calls: list[tuple[ContactType, list[str]]] = []

    async def __call__(
        self, session: Any, contact_type: ContactType, hashes: Sequence[str]
    ) -> set[str]:
        self.calls.append((contact_type, list(hashes)))
        if self.error is not None:
            raise self.error
        return {h for h in hashes if h in self.suppressed}


def _make(
    monkeypatch: pytest.MonkeyPatch, spy: Spy
) -> tuple[PostgresSuppressionChecker, FakeSessionFactory]:
    monkeypatch.setattr(repo, "suppressed_hashes", spy)
    factory = FakeSessionFactory()
    return PostgresSuppressionChecker(factory, pepper=PEPPER), factory  # type: ignore[arg-type]


async def test_is_suppressed_true_e_consulta_com_hash(monkeypatch: pytest.MonkeyPatch) -> None:
    h = value_hash(EMAIL, PEPPER)
    spy = Spy({h})
    checker, _ = _make(monkeypatch, spy)
    assert await checker.is_suppressed(ContactType.EMAIL, EMAIL) is True
    assert spy.calls == [(ContactType.EMAIL, [h])]


async def test_is_suppressed_false_com_conjunto_vazio(monkeypatch: pytest.MonkeyPatch) -> None:
    checker, _ = _make(monkeypatch, Spy())
    assert await checker.is_suppressed(ContactType.EMAIL, EMAIL) is False


async def test_mesmo_valor_como_phone_consulta_phone(monkeypatch: pytest.MonkeyPatch) -> None:
    spy = Spy()
    checker, _ = _make(monkeypatch, spy)
    await checker.is_suppressed(ContactType.PHONE, EMAIL)
    assert spy.calls == [(ContactType.PHONE, [value_hash(EMAIL, PEPPER)])]


async def test_filter_vazio_nao_consulta_nem_abre_sessao(monkeypatch: pytest.MonkeyPatch) -> None:
    spy = Spy()
    checker, factory = _make(monkeypatch, spy)
    assert await checker.filter_suppressed([]) == set()
    assert spy.calls == []
    assert factory.sessions == []


async def test_tres_emails_uma_consulta(monkeypatch: pytest.MonkeyPatch) -> None:
    spy = Spy({value_hash(EMAIL2, PEPPER)})
    checker, _ = _make(monkeypatch, spy)
    items = [(ContactType.EMAIL, v) for v in (EMAIL, EMAIL2, EMAIL3)]
    assert await checker.filter_suppressed(items) == {(ContactType.EMAIL, EMAIL2)}
    assert len(spy.calls) == 1
    assert spy.calls[0][0] is ContactType.EMAIL
    assert len(spy.calls[0][1]) == 3


async def test_emails_e_telefones_duas_consultas(monkeypatch: pytest.MonkeyPatch) -> None:
    spy = Spy({value_hash(EMAIL, PEPPER), value_hash(PHONE, PEPPER)})
    checker, _ = _make(monkeypatch, spy)
    items = [(ContactType.EMAIL, EMAIL), (ContactType.PHONE, PHONE), (ContactType.EMAIL, EMAIL2)]
    out = await checker.filter_suppressed(items)
    assert out == {(ContactType.EMAIL, EMAIL), (ContactType.PHONE, PHONE)}
    assert sorted(c[0] for c in spy.calls) == [ContactType.EMAIL, ContactType.PHONE]
    assert all(isinstance(v, tuple) and len(v) == 2 for v in out)


async def test_item_repetido_um_par(monkeypatch: pytest.MonkeyPatch) -> None:
    spy = Spy({value_hash(EMAIL, PEPPER)})
    checker, _ = _make(monkeypatch, spy)
    out = await checker.filter_suppressed([(ContactType.EMAIL, EMAIL)] * 3)
    assert out == {(ContactType.EMAIL, EMAIL)}


async def test_erro_do_repositorio_propaga(monkeypatch: pytest.MonkeyPatch) -> None:
    checker, _ = _make(monkeypatch, Spy(error=RuntimeError("falha")))
    with pytest.raises(RuntimeError):
        await checker.is_suppressed(ContactType.EMAIL, EMAIL)
    with pytest.raises(RuntimeError):
        await checker.filter_suppressed([(ContactType.EMAIL, EMAIL)])


async def test_erro_da_fabrica_de_sessao_propaga(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(repo, "suppressed_hashes", Spy())

    def boom() -> Any:
        raise ConnectionError("sem banco")

    checker = PostgresSuppressionChecker(boom, pepper=PEPPER)  # type: ignore[arg-type]
    with pytest.raises(ConnectionError):
        await checker.is_suppressed(ContactType.EMAIL, EMAIL)
    with pytest.raises(ConnectionError):
        await checker.filter_suppressed([(ContactType.EMAIL, EMAIL)])


async def test_sem_log_e_repr_sem_pepper(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    checker, _ = _make(monkeypatch, Spy({value_hash(EMAIL, PEPPER)}))
    with caplog.at_level(logging.DEBUG):
        await checker.is_suppressed(ContactType.EMAIL, EMAIL)
        await checker.filter_suppressed([(ContactType.EMAIL, EMAIL)])
    assert caplog.records == []
    text = repr(checker)
    assert PEPPER.decode() not in text
    assert repr(PEPPER) not in text


def test_satisfaz_o_protocolo(monkeypatch: pytest.MonkeyPatch) -> None:
    checker, _ = _make(monkeypatch, Spy())
    typed: SuppressionChecker = checker
    assert typed is checker


async def test_fabrica_devolve_verificador_postgres_com_o_pepper_das_settings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = Settings(_env_file=None, suppression_pepper="pepper-das-settings-0123456789abcdef")
    spy = Spy({value_hash(EMAIL, settings.pepper)})
    monkeypatch.setattr(repo, "suppressed_hashes", spy)
    factory = FakeSessionFactory()

    checker = build_suppression_checker(settings, session_factory=factory)  # type: ignore[arg-type]

    assert isinstance(checker, PostgresSuppressionChecker)
    assert await checker.is_suppressed(ContactType.EMAIL, EMAIL) is True
    assert spy.calls == [(ContactType.EMAIL, [value_hash(EMAIL, settings.pepper)])]
    assert value_hash(EMAIL, PEPPER) != value_hash(EMAIL, settings.pepper)
