"""Domínio compartilhado por limiar de raízes (spec 03, R26, R27; plano T3-25).

Repositório e leitura de `is_shared` trocados por dublês com `monkeypatch`: nenhum banco.
"""

from __future__ import annotations

import uuid
from typing import Any, cast

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import EmailDomainKind, SharedReason
from app.services.domain_discovery import shared_domains
from app.services.domain_discovery.views import RegistryView
from tests.conftest import TEST_NOW

THRESHOLD = 5


class _Recorder:
    """Dublê de `domains.mark_shared` e `domains.count_linked_roots`."""

    def __init__(self, roots: int, *, is_shared: bool = False) -> None:
        self.roots = roots
        self.is_shared = is_shared
        self.marks: list[SharedReason] = []
        self.count_calls = 0

    async def count_linked_roots(self, session: Any, domain_id: uuid.UUID) -> int:
        self.count_calls += 1
        return self.roots

    async def mark_shared(
        self, session: Any, domain_id: uuid.UUID, reason: SharedReason, *, now: Any
    ) -> list[uuid.UUID]:
        self.marks.append(reason)
        return []


@pytest.fixture
def session() -> AsyncSession:
    return cast(AsyncSession, object())


@pytest.fixture
def recorder(monkeypatch: pytest.MonkeyPatch) -> _Recorder:
    rec = _Recorder(0)

    async def is_shared(session: Any, domain_id: uuid.UUID) -> bool:
        return rec.is_shared

    monkeypatch.setattr(shared_domains, "_is_shared", is_shared)
    monkeypatch.setattr(shared_domains.domains_repo, "count_linked_roots", rec.count_linked_roots)
    monkeypatch.setattr(shared_domains.domains_repo, "mark_shared", rec.mark_shared)
    return rec


def _registry(count: int | None) -> RegistryView:
    return RegistryView(
        email_domain="exemplo.example",
        email_domain_kind=EmailDomainKind.CORPORATE,
        email_domain_root_count=count,
    )


async def test_cinco_raizes_com_limiar_cinco_nao_marca(
    session: AsyncSession, recorder: _Recorder
) -> None:
    recorder.roots = THRESHOLD
    marcou = await shared_domains.apply_root_threshold(
        session, uuid.uuid4(), threshold=THRESHOLD, now=TEST_NOW
    )
    assert marcou is False
    assert recorder.marks == []


async def test_seis_raizes_com_limiar_cinco_marca_uma_vez_com_link_root_count(
    session: AsyncSession, recorder: _Recorder
) -> None:
    recorder.roots = THRESHOLD + 1
    marcou = await shared_domains.apply_root_threshold(
        session, uuid.uuid4(), threshold=THRESHOLD, now=TEST_NOW
    )
    assert marcou is True
    assert recorder.marks == [SharedReason.LINK_ROOT_COUNT]


async def test_dominio_ja_compartilhado_nao_marca_de_novo(
    session: AsyncSession, recorder: _Recorder
) -> None:
    recorder.roots = THRESHOLD + 3
    recorder.is_shared = True
    marcou = await shared_domains.apply_root_threshold(
        session, uuid.uuid4(), threshold=THRESHOLD, now=TEST_NOW
    )
    assert marcou is False
    assert recorder.marks == []


async def test_registro_sem_contagem_nao_marca(session: AsyncSession, recorder: _Recorder) -> None:
    marcou = await shared_domains.apply_registry_root_count(
        session, uuid.uuid4(), _registry(None), threshold=THRESHOLD, now=TEST_NOW
    )
    assert marcou is False
    assert recorder.marks == []


async def test_sem_registro_nao_marca(session: AsyncSession, recorder: _Recorder) -> None:
    marcou = await shared_domains.apply_registry_root_count(
        session, uuid.uuid4(), None, threshold=THRESHOLD, now=TEST_NOW
    )
    assert marcou is False
    assert recorder.marks == []


async def test_contagem_do_cadastro_igual_ao_limiar_nao_marca(
    session: AsyncSession, recorder: _Recorder
) -> None:
    marcou = await shared_domains.apply_registry_root_count(
        session, uuid.uuid4(), _registry(THRESHOLD), threshold=THRESHOLD, now=TEST_NOW
    )
    assert marcou is False
    assert recorder.marks == []


async def test_contagem_do_cadastro_acima_do_limiar_marca_com_registry_root_count(
    session: AsyncSession, recorder: _Recorder
) -> None:
    marcou = await shared_domains.apply_registry_root_count(
        session, uuid.uuid4(), _registry(THRESHOLD + 1), threshold=THRESHOLD, now=TEST_NOW
    )
    assert marcou is True
    assert recorder.marks == [SharedReason.REGISTRY_ROOT_COUNT]
