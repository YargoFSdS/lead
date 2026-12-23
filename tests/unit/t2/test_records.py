"""Registro e sinal de domínio da lista do RadarLead (spec 02 Parte I, R18 e R20)."""

from __future__ import annotations

import dataclasses

import pytest

from app.domain.enums import EmailDomainKind, RegistryStatus
from app.services.registry.records import EmailSignal, build_record, clean_list_cell, email_signal

pytestmark = [pytest.mark.R18, pytest.mark.R20]

CORPORATE = EmailDomainKind.CORPORATE
FREE_PROVIDER = EmailDomainKind.FREE_PROVIDER
SHARED = EmailDomainKind.SHARED


def is_free(domain: str) -> bool:
    return domain == "webmail-gratis.example"


SHARED_DOMAINS = frozenset({"contabilidade.example"})


@pytest.mark.parametrize(
    ("entrada", "saida"),
    [
        (None, None),
        ("", None),
        ("   ", None),
        (" contato@empresa.example ", "contato@empresa.example"),
        ("'-x@empresa.example", "-x@empresa.example"),
        ("'+x@empresa.example", "+x@empresa.example"),
        ("'=1+1", "=1+1"),
        ("'@x", "@x"),
        ("''-x", "''-x"),
        ("'", "'"),
        ("'aspas", "'aspas"),
    ],
)
def test_clean_list_cell_removes_one_formula_guard_apostrophe(
    entrada: str | None, saida: str | None
) -> None:
    assert clean_list_cell(entrada) == saida


@pytest.mark.parametrize(
    ("celula", "esperado"),
    [
        (None, (None, None, False)),
        ("", (None, None, False)),
        ("sem-arroba.example", (None, None, True)),
        ("contato@semponto", (None, None, True)),
        ("a@b@empresa.example", (None, None, True)),
        ("Contato@Empresa.Example", ("empresa.example", CORPORATE, False)),
        ("contato@www.empresa.example", ("empresa.example", CORPORATE, False)),
        ("maria@webmail-gratis.example", ("webmail-gratis.example", FREE_PROVIDER, False)),
        ("fiscal@contabilidade.example", ("contabilidade.example", SHARED, False)),
    ],
)
def test_email_signal_table(
    celula: str | None, esperado: tuple[str | None, EmailDomainKind | None, bool]
) -> None:
    sinal = email_signal(celula, is_free_domain=is_free, shared_domains=SHARED_DOMAINS)

    assert sinal == EmailSignal(*esperado)


def test_email_signal_strips_formula_guard_before_reading_domain() -> None:
    sinal = email_signal(
        "'-x@empresa.example", is_free_domain=is_free, shared_domains=SHARED_DOMAINS
    )

    assert sinal.domain == "empresa.example"


def test_free_domain_that_is_also_shared_is_free_provider() -> None:
    sinal = email_signal(
        "maria@webmail-gratis.example",
        is_free_domain=is_free,
        shared_domains=frozenset({"webmail-gratis.example"}),
    )

    assert sinal.kind is FREE_PROVIDER


def test_build_record_without_email_has_no_domain_and_is_head() -> None:
    registro, sinal = build_record(
        cnpj="11222333000181",
        email_cell=None,
        snapshot="2026-12",
        is_free_domain=is_free,
        shared_domains=SHARED_DOMAINS,
    )

    assert registro.cnpj == "11222333000181"
    assert registro.status is RegistryStatus.ACTIVE
    assert registro.status_date is None
    assert registro.is_head is True
    assert registro.legal_nature_code is None
    assert registro.cnae_main is None
    assert registro.email_domain is None
    assert registro.email_domain_kind is None
    assert registro.snapshot == "2026-12"
    assert sinal == EmailSignal(None, None, False)


def test_build_record_branch_cnpj_is_not_head() -> None:
    registro, _ = build_record(
        cnpj="11222333000262",
        email_cell=None,
        snapshot="2026-12",
        is_free_domain=is_free,
        shared_domains=SHARED_DOMAINS,
    )

    assert registro.is_head is False


def test_build_record_with_alphanumeric_cnpj_reads_root_and_order_digits() -> None:
    registro, sinal = build_record(
        cnpj="A1B2C3D4000193",
        email_cell="contato@empresa.example",
        snapshot="2026-12",
        is_free_domain=is_free,
        shared_domains=SHARED_DOMAINS,
    )

    assert registro.is_head is True
    assert sinal == email_signal(
        "contato@empresa.example", is_free_domain=is_free, shared_domains=SHARED_DOMAINS
    )
    assert registro.email_domain == sinal.domain
    assert registro.email_domain_kind is sinal.kind


def test_build_record_with_invalid_email_keeps_no_domain() -> None:
    registro, sinal = build_record(
        cnpj="11222333000181",
        email_cell="sem-arroba.example",
        snapshot="2026-12",
        is_free_domain=is_free,
        shared_domains=SHARED_DOMAINS,
    )

    assert registro.email_domain is None
    assert registro.email_domain_kind is None
    assert sinal.invalid is True


def test_build_record_never_keeps_the_local_part_of_the_email() -> None:
    registro, _ = build_record(
        cnpj="11222333000181",
        email_cell="Fiscal.Marcador@Empresa.Example",
        snapshot="2026-12",
        is_free_domain=is_free,
        shared_domains=SHARED_DOMAINS,
    )

    valores = [str(getattr(registro, campo.name)) for campo in dataclasses.fields(registro)]
    assert registro.email_domain == "empresa.example"
    assert all("fiscal.marcador" not in valor for valor in valores)
