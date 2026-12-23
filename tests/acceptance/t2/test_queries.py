"""Leituras da T2 no banco (spec 02 Parte I, R19 passo 1, R20 e R12; plano T2-09).

Testes com banco, síncronos: cada um roda dentro da transação desfeita ao final (`db_session`).
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import ContactOrigin, ContactType, RegistryStatus, SharedReason
from app.repositories import contacts as contacts_repo
from app.repositories import domains as domains_repo
from app.repositories import registry as registry_repo
from app.repositories.models import CompanyRow
from app.repositories.types import ContactUpsert, RegistryRecordUpsert
from app.services.registry import queries
from tests.acceptance.conftest import TEST_PEPPER
from tests.conftest import TEST_NOW
from tests.fixtures.cnpj import CnpjFactory


@pytest.mark.R19
def test_load_imported_cnpjs_sem_empresa_devolve_conjunto_vazio(
    db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    assert run(queries.load_imported_cnpjs(db_session)) == set()


@pytest.mark.R19
def test_load_imported_cnpjs_atravessa_paginas_sem_perder_nem_repetir(
    db_session: AsyncSession,
    run: Callable[..., Any],
    make_company: Callable[..., CompanyRow],
    cnpj_factory: CnpjFactory,
) -> None:
    cnpjs = {cnpj_factory.numeric() for _ in range(5)}
    for cnpj in cnpjs:
        make_company(name="Exemplo Ltda", cnpj=cnpj)

    assert run(queries.load_imported_cnpjs(db_session, page_size=2)) == cnpjs


@pytest.mark.R12
def test_last_load_at_sem_registro_devolve_none(
    db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    assert run(queries.last_load_at(db_session)) is None


@pytest.mark.R12
def test_last_load_at_devolve_a_data_mais_recente(
    db_session: AsyncSession, run: Callable[..., Any], cnpj_factory: CnpjFactory
) -> None:
    def registro(now_offset: timedelta) -> None:
        row = RegistryRecordUpsert(
            cnpj=cnpj_factory.numeric(),
            status=RegistryStatus.ACTIVE,
            status_date=None,
            is_head=True,
            legal_nature_code=None,
            cnae_main=None,
            email_domain=None,
            email_domain_kind=None,
            snapshot="2026-12",
        )
        agora = TEST_NOW + now_offset
        run(registry_repo.bulk_upsert_registry_records(db_session, [row], now=agora))

    registro(timedelta(0))
    registro(timedelta(days=1))
    registro(timedelta(hours=-3))

    assert run(queries.last_load_at(db_session)) == TEST_NOW + timedelta(days=1)


@pytest.mark.R19
def test_shared_domain_fqdns_traz_so_os_marcados(
    db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    marcado = run(domains_repo.get_or_create_domain(db_session, "compartilhado.example"))
    run(
        domains_repo.mark_shared(
            db_session, marcado.id, SharedReason.REGISTRY_ROOT_COUNT, now=TEST_NOW
        )
    )
    run(domains_repo.get_or_create_domain(db_session, "comum.example"))

    assert run(queries.shared_domain_fqdns(db_session)) == frozenset({"compartilhado.example"})


@pytest.mark.R12
def test_count_registry_contacts_conta_por_tipo_so_origem_registry(
    db_session: AsyncSession,
    run: Callable[..., Any],
    make_company: Callable[..., CompanyRow],
) -> None:
    empresa = make_company(name="Exemplo Ltda")
    outra = make_company(name="Outra Ltda")

    def contato(valor: str, tipo: ContactType, origem: ContactOrigin, dona: CompanyRow) -> None:
        data = ContactUpsert(
            type=tipo,
            normalized_value=valor,
            origin=origem,
            company_id=dona.id,
        )
        run(contacts_repo.upsert_contact(db_session, data, pepper=TEST_PEPPER, now=TEST_NOW))

    contato("contato@exemplo.example", ContactType.EMAIL, ContactOrigin.REGISTRY, empresa)
    contato("+5548999990001", ContactType.PHONE, ContactOrigin.REGISTRY, empresa)
    contato("+5548999990002", ContactType.PHONE, ContactOrigin.REGISTRY, empresa)
    contato("importado@exemplo.example", ContactType.EMAIL, ContactOrigin.IMPORT, empresa)
    contato("outro@exemplo.example", ContactType.EMAIL, ContactOrigin.REGISTRY, outra)

    assert run(queries.count_registry_contacts(db_session, empresa.id)) == {
        ContactType.EMAIL: 1,
        ContactType.PHONE: 2,
    }


@pytest.mark.R12
def test_count_registry_contacts_sem_contato_registry_devolve_vazio(
    db_session: AsyncSession,
    run: Callable[..., Any],
    make_company: Callable[..., CompanyRow],
) -> None:
    empresa = make_company(name="Exemplo Ltda")

    assert run(queries.count_registry_contacts(db_session, empresa.id)) == {}
