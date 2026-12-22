"""Score do contato: score_breakdown (spec 05, §6.3 R12–R21 e §8 test_score.py).

Só `score_breakdown` é testado aqui. `score_contact` continua stub até a T5-13.
Sem banco, rede ou relógio: o `now` entra pela entrada.
"""

from __future__ import annotations

import dataclasses
import inspect
import itertools
import time
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from pydantic import ValidationError

import app.services.scoring.score as score_module
from app.domain.enums import (
    ContactOrigin,
    ContactType,
    Department,
    EmailCheckStatus,
    IdentityBasis,
    PhoneCheckStatus,
)
from app.domain.models import ContactScoreInput
from app.services.scoring.model import ContactScore, ScoreCap, ZeroReason
from app.services.scoring.score import score_breakdown

NOW = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)
UM_DIA = timedelta(days=1)


def _base(**mudancas: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "contact_type": ContactType.EMAIL,
        "origin": ContactOrigin.SITE,
        "has_evidence": True,
        "suppressed": False,
        "identity_basis": IdentityBasis.NONE,
        "published_on_company_domain": False,
        "check_status": None,
        "check_expires_at": None,
        "now": NOW,
        "department": Department.UNKNOWN,
        "department_confidence": 0.0,
    }
    base.update(mudancas)
    return base


def entrada(**mudancas: Any) -> ContactScoreInput:
    return ContactScoreInput(**_base(**mudancas))


TUDO_A_FAVOR: dict[str, Any] = {
    "identity_basis": IdentityBasis.CNPJ_EXACT,
    "published_on_company_domain": True,
    "check_status": EmailCheckStatus.DELIVERABLE,
    "check_expires_at": NOW + UM_DIA,
    "department": Department.SALES,
    "department_confidence": 0.95,
}


def a_favor(**mudancas: Any) -> ContactScoreInput:
    return entrada(**{**TUDO_A_FAVOR, **mudancas})


def _zeradas(r: ContactScore) -> bool:
    return (r.identity, r.publication, r.deliverability, r.department) == (0, 0, 0, 0)


# ---------- R12: composição ----------


def test_everything_in_favor_scores_100_with_full_parcels() -> None:
    r = score_breakdown(a_favor())

    assert (r.total, r.identity, r.publication, r.deliverability, r.department) == (
        100,
        30,
        30,
        25,
        15,
    )
    assert r.zero_reason is None
    assert r.cap is None
    assert r.version == "score-v1"


# ---------- R13: identidade ----------


@pytest.mark.parametrize(
    ("basis", "pontos"),
    [
        (IdentityBasis.CNPJ_EXACT, 30),
        (IdentityBasis.HUMAN_REVIEW, 30),
        (IdentityBasis.IMPORTED, 30),
        (IdentityBasis.CNPJ_ROOT, 25),
        (IdentityBasis.TWO_SIGNALS, 20),
        (IdentityBasis.LLM_CORROBORATED, 15),
        (IdentityBasis.NONE, 0),
    ],
)
def test_identity_points_follow_identity_basis(basis: IdentityBasis, pontos: int) -> None:
    assert score_breakdown(entrada(identity_basis=basis)).identity == pontos


# ---------- R14: publicação por origem ----------


@pytest.mark.parametrize(
    ("origin", "published", "has_evidence", "looks_personal", "pontos"),
    [
        (ContactOrigin.SITE, True, True, False, 30),
        (ContactOrigin.SITE, False, True, False, 20),
        (ContactOrigin.IMPORT, False, True, False, 20),
        (ContactOrigin.REGISTRY, False, True, False, 15),
        (ContactOrigin.SITE, True, True, True, 20),
        (ContactOrigin.SITE, False, True, True, 10),
        (ContactOrigin.IMPORT, False, True, True, 10),
        (ContactOrigin.REGISTRY, False, True, True, 5),
    ],
)
def test_publication_points_follow_origin_and_looks_personal(
    origin: ContactOrigin,
    published: bool,
    has_evidence: bool,
    looks_personal: bool,
    pontos: int,
) -> None:
    r = score_breakdown(
        entrada(
            origin=origin,
            published_on_company_domain=published,
            has_evidence=has_evidence,
            looks_personal=looks_personal,
        )
    )

    assert r.publication == pontos


@pytest.mark.parametrize(
    ("origin", "pontos"),
    [(ContactOrigin.IMPORT, 20), (ContactOrigin.REGISTRY, 15)],
)
def test_published_on_company_domain_is_ignored_for_import_and_registry(
    origin: ContactOrigin, pontos: int
) -> None:
    r = score_breakdown(entrada(origin=origin, published_on_company_domain=True))

    assert r.publication == pontos


@pytest.mark.parametrize(
    ("origin", "pontos"),
    [(ContactOrigin.IMPORT, 20), (ContactOrigin.REGISTRY, 15)],
)
def test_import_and_registry_do_not_require_evidence(origin: ContactOrigin, pontos: int) -> None:
    r = score_breakdown(entrada(origin=origin, has_evidence=False))

    assert r.publication == pontos


def test_publication_is_never_negative_in_any_origin_combination() -> None:
    origens = (ContactOrigin.SITE, ContactOrigin.IMPORT, ContactOrigin.REGISTRY)
    combinacoes = itertools.product(origens, (False, True), (False, True), (False, True))

    for origin, published, looks, evidence in combinacoes:
        r = score_breakdown(
            entrada(
                origin=origin,
                published_on_company_domain=published,
                looks_personal=looks,
                has_evidence=evidence,
            )
        )
        assert 0 <= r.publication <= 30


@pytest.mark.parametrize(
    "mudancas",
    [
        {"origin": ContactOrigin.SITE, "published_on_company_domain": True},
        {"origin": ContactOrigin.SITE, "published_on_company_domain": False},
        {"origin": ContactOrigin.IMPORT},
        {"origin": ContactOrigin.REGISTRY, "looks_personal": True},
    ],
)
def test_deobfuscated_does_not_change_the_score(mudancas: dict[str, Any]) -> None:
    sem = score_breakdown(entrada(**mudancas, deobfuscated=False))
    com = score_breakdown(entrada(**mudancas, deobfuscated=True))

    assert sem == com


# ---------- R15: entregabilidade ----------


@pytest.mark.parametrize(
    ("contact_type", "status", "pontos"),
    [
        (ContactType.EMAIL, EmailCheckStatus.DELIVERABLE, 25),
        (ContactType.EMAIL, EmailCheckStatus.CATCH_ALL, 10),
        (ContactType.EMAIL, EmailCheckStatus.UNKNOWN, 5),
        (ContactType.EMAIL, EmailCheckStatus.NOT_CHECKED, 0),
        (ContactType.EMAIL, EmailCheckStatus.TEMPORARY_ERROR, 0),
        (ContactType.PHONE, PhoneCheckStatus.FORMAT_VALID, 15),
        (ContactType.PHONE, PhoneCheckStatus.UNKNOWN, 5),
    ],
)
def test_deliverability_points_follow_check_status(
    contact_type: ContactType, status: Any, pontos: int
) -> None:
    r = score_breakdown(
        entrada(
            contact_type=contact_type,
            check_status=status,
            check_expires_at=NOW + UM_DIA,
        )
    )

    assert r.deliverability == pontos
    assert r.cap is None


@pytest.mark.parametrize(
    ("contact_type", "status"),
    [
        (ContactType.EMAIL, EmailCheckStatus.UNDELIVERABLE),
        (ContactType.EMAIL, EmailCheckStatus.SYNTAX_INVALID),
        (ContactType.EMAIL, EmailCheckStatus.DOMAIN_INVALID),
        (ContactType.PHONE, PhoneCheckStatus.INVALID),
    ],
)
def test_invalid_check_scores_zero_and_caps_the_total(
    contact_type: ContactType, status: Any
) -> None:
    r = score_breakdown(
        entrada(contact_type=contact_type, check_status=status, check_expires_at=NOW + UM_DIA)
    )

    assert r.deliverability == 0
    assert r.cap is ScoreCap.INVALID_CHECK


def test_check_without_expiry_counts_as_valid() -> None:
    r = score_breakdown(entrada(check_status=EmailCheckStatus.DELIVERABLE, check_expires_at=None))

    assert r.deliverability == 25


def test_check_expiring_exactly_now_is_expired() -> None:
    r = score_breakdown(entrada(check_status=EmailCheckStatus.DELIVERABLE, check_expires_at=NOW))

    assert r.deliverability == 0


def test_check_expired_yesterday_scores_zero() -> None:
    r = score_breakdown(
        entrada(check_status=EmailCheckStatus.DELIVERABLE, check_expires_at=NOW - UM_DIA)
    )

    assert r.deliverability == 0


def test_expired_invalid_check_does_not_cap_and_keeps_normal_sum() -> None:
    # SITE sem publicação no domínio: 20 de publicação; verificação inválida vencida.
    r = score_breakdown(
        entrada(check_status=EmailCheckStatus.UNDELIVERABLE, check_expires_at=NOW - UM_DIA)
    )

    assert r.total == 20
    assert r.cap is None


def test_check_status_none_with_future_expiry_scores_zero() -> None:
    r = score_breakdown(entrada(check_status=None, check_expires_at=NOW + UM_DIA))

    assert r.deliverability == 0


@pytest.mark.parametrize(
    ("contact_type", "status"),
    [
        (ContactType.EMAIL, PhoneCheckStatus.FORMAT_VALID),
        (ContactType.EMAIL, PhoneCheckStatus.INVALID),
        (ContactType.EMAIL, PhoneCheckStatus.UNKNOWN),
        (ContactType.PHONE, EmailCheckStatus.DELIVERABLE),
        (ContactType.PHONE, EmailCheckStatus.UNDELIVERABLE),
        (ContactType.PHONE, EmailCheckStatus.UNKNOWN),
    ],
)
def test_cross_type_check_scores_zero_without_cap(contact_type: ContactType, status: Any) -> None:
    r = score_breakdown(
        entrada(contact_type=contact_type, check_status=status, check_expires_at=NOW + UM_DIA)
    )

    assert r.deliverability == 0
    assert r.cap is None


def test_check_status_keeps_its_enum_type_for_phone_unknown() -> None:
    # Caracterização do contrato: se falhar, o modelo da Fase 0 trocou o tipo (parar e reportar).
    assert type(entrada(check_status=PhoneCheckStatus.UNKNOWN).check_status) is PhoneCheckStatus


# ---------- R16: departamento ----------


@pytest.mark.parametrize(
    ("department", "confianca", "pontos"),
    [
        (Department.SALES, 0.95, 15),
        (Department.HUMAN_RESOURCES, 0.70, 15),
        (Department.FINANCE, 0.6999, 8),
        (Department.FINANCE, 0.69, 8),
        (Department.SALES, 1.0, 15),
        (Department.SALES, 0.0, 8),
        (Department.GENERAL, 0.95, 8),
        (Department.GENERAL, 0.0, 8),
        (Department.UNKNOWN, 0.0, 0),
        (Department.UNKNOWN, 0.95, 0),
    ],
)
def test_department_points_follow_specificity_and_confidence(
    department: Department, confianca: float, pontos: int
) -> None:
    r = score_breakdown(entrada(department=department, department_confidence=confianca))

    assert r.department == pontos


# ---------- R20: pureza e limites ----------


@pytest.mark.parametrize("valor", [-1.0, 2.0, float("nan")])
def test_confidence_out_of_range_is_rejected_by_the_model(valor: float) -> None:
    with pytest.raises(ValidationError):
        ContactScoreInput(**_base(department_confidence=valor))


@pytest.mark.parametrize("valor", [-1.0, 2.0, float("nan")])
def test_confidence_out_of_range_is_treated_as_zero_when_unvalidated(valor: float) -> None:
    dados = ContactScoreInput.model_construct(
        **_base(department=Department.SALES, department_confidence=valor)
    )

    assert score_breakdown(dados).department == 8


# ---------- R17: suprimido nunca pontua ----------


@pytest.mark.parametrize(
    "mudancas",
    [
        {"suppressed": True},
        {"suppressed": True, "origin": ContactOrigin.IMPORT},
        {"suppressed": True, "origin": ContactOrigin.REGISTRY},
        {"suppressed": True, "looks_personal": True},
        {"suppressed": True, "origin": None},
    ],
    ids=["site", "import", "registry", "looks_personal", "sem_origem"],
)
def test_suppressed_always_scores_zero(mudancas: dict[str, Any]) -> None:
    r = score_breakdown(a_favor(**mudancas))

    assert r.total == 0
    assert _zeradas(r)
    assert r.zero_reason is ZeroReason.SUPPRESSED
    assert r.cap is None


# ---------- R18: sem origem nunca pontua ----------


def test_missing_origin_scores_zero() -> None:
    r = score_breakdown(a_favor(origin=None))

    assert r.total == 0
    assert _zeradas(r)
    assert r.zero_reason is ZeroReason.NO_ORIGIN


def test_site_without_evidence_scores_zero() -> None:
    r = score_breakdown(a_favor(origin=ContactOrigin.SITE, has_evidence=False))

    assert r.total == 0
    assert _zeradas(r)
    assert r.zero_reason is ZeroReason.NO_ORIGIN


def test_missing_origin_with_valid_undeliverable_has_no_cap() -> None:
    r = score_breakdown(
        a_favor(
            origin=None,
            check_status=EmailCheckStatus.UNDELIVERABLE,
            check_expires_at=NOW + UM_DIA,
        )
    )

    assert r.zero_reason is ZeroReason.NO_ORIGIN
    assert r.cap is None


@pytest.mark.parametrize(
    ("origin", "esperado"),
    [(ContactOrigin.IMPORT, 90), (ContactOrigin.REGISTRY, 85)],
)
def test_import_and_registry_score_without_evidence(origin: ContactOrigin, esperado: int) -> None:
    r = score_breakdown(a_favor(origin=origin, has_evidence=False))

    assert r.total == esperado
    assert r.zero_reason is None


# ---------- R19: teto por resultado inválido ----------


def test_invalid_check_caps_a_sum_above_25_at_25_keeping_parts() -> None:
    # identidade 30 + publicação 30 + entregabilidade 0 + departamento 15 = 75
    r = score_breakdown(
        a_favor(
            check_status=EmailCheckStatus.UNDELIVERABLE,
            check_expires_at=NOW + UM_DIA,
        )
    )

    assert r.total == 25
    assert (r.identity, r.publication, r.deliverability, r.department) == (30, 30, 0, 15)
    assert r.cap is ScoreCap.INVALID_CHECK


def test_invalid_check_below_25_keeps_sum_and_sets_cap() -> None:
    # só publicação em site: 20
    r = score_breakdown(
        entrada(check_status=EmailCheckStatus.UNDELIVERABLE, check_expires_at=NOW + UM_DIA)
    )

    assert r.total == 20
    assert r.cap is ScoreCap.INVALID_CHECK


# ---------- máximos por origem ----------


@pytest.mark.parametrize(
    ("contact_type", "origin", "looks_personal", "maximo"),
    [
        (ContactType.EMAIL, ContactOrigin.SITE, False, 100),
        (ContactType.EMAIL, ContactOrigin.IMPORT, False, 90),
        (ContactType.EMAIL, ContactOrigin.REGISTRY, False, 85),
        (ContactType.EMAIL, ContactOrigin.SITE, True, 90),
        (ContactType.EMAIL, ContactOrigin.IMPORT, True, 80),
        (ContactType.EMAIL, ContactOrigin.REGISTRY, True, 75),
        (ContactType.PHONE, ContactOrigin.SITE, False, 90),
        (ContactType.PHONE, ContactOrigin.IMPORT, False, 80),
        (ContactType.PHONE, ContactOrigin.REGISTRY, False, 75),
    ],
)
def test_maximum_score_per_origin(
    contact_type: ContactType, origin: ContactOrigin, looks_personal: bool, maximo: int
) -> None:
    if contact_type is ContactType.EMAIL:
        extra: dict[str, Any] = {}
    else:
        extra = {"check_status": PhoneCheckStatus.FORMAT_VALID}
    r = score_breakdown(
        a_favor(
            contact_type=contact_type,
            origin=origin,
            looks_personal=looks_personal,
            **extra,
        )
    )

    assert r.total == maximo


# ---------- contrato do resultado ----------


def test_contact_score_is_immutable() -> None:
    r = score_breakdown(a_favor())

    with pytest.raises(dataclasses.FrozenInstanceError):
        r.total = 0  # type: ignore[misc]


def test_contact_score_has_no_contact_value_fields() -> None:
    nomes = [campo.name for campo in dataclasses.fields(ContactScore)]

    for trecho in ("value", "email", "phone", "domain"):
        assert not [nome for nome in nomes if trecho in nome]


def test_contact_score_input_has_no_contact_value_fields_except_boolean() -> None:
    nomes = list(ContactScoreInput.model_fields)

    for trecho in ("value", "email", "phone", "domain"):
        suspeitos = [nome for nome in nomes if trecho in nome]
        if trecho == "domain":
            assert suspeitos == ["published_on_company_domain"]
        else:
            assert suspeitos == []


def test_score_module_does_not_read_clock_or_log() -> None:
    fonte = inspect.getsource(score_module)

    assert "import time" not in fonte
    assert "import logging" not in fonte
    assert "datetime.now" not in fonte


def test_score_breakdown_does_not_read_the_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    def proibido(*_args: object, **_kwargs: object) -> float:
        raise AssertionError("score_breakdown leu o relógio")

    for nome in ("time", "monotonic", "perf_counter", "time_ns"):
        monkeypatch.setattr(time, nome, proibido)

    entradas = [a_favor(), a_favor(origin=None), a_favor(suppressed=True)]
    primeira = [score_breakdown(e) for e in entradas]
    segunda = [score_breakdown(e) for e in entradas]

    assert primeira == segunda


# ---------- varredura de invariantes ----------


def test_sweep_keeps_invariants_for_every_combination() -> None:
    origens: tuple[ContactOrigin | None, ...] = (None, *ContactOrigin)
    checks: tuple[EmailCheckStatus | PhoneCheckStatus | None, ...] = (
        None,
        *EmailCheckStatus,
        *PhoneCheckStatus,
    )
    validades: tuple[datetime | None, ...] = (NOW + UM_DIA, NOW - UM_DIA, None)
    departamentos = (Department.UNKNOWN, Department.GENERAL, Department.SALES)
    confiancas = (0.0, 0.5, 0.69, 0.7, 0.95)
    bools = (False, True)

    combinacoes = itertools.product(
        ContactType,
        origens,
        bools,  # has_evidence
        bools,  # suppressed
        IdentityBasis,
        bools,  # published_on_company_domain
        checks,
        validades,
        departamentos,
        confiancas,
        bools,  # looks_personal
        bools,  # deobfuscated
    )
    visitadas = 0
    for (
        contact_type,
        origin,
        has_evidence,
        suppressed,
        identity_basis,
        published,
        check_status,
        expires,
        department,
        confianca,
        looks_personal,
        deobfuscated,
    ) in combinacoes:
        dados = ContactScoreInput.model_construct(
            contact_type=contact_type,
            origin=origin,
            has_evidence=has_evidence,
            suppressed=suppressed,
            identity_basis=identity_basis,
            published_on_company_domain=published,
            check_status=check_status,
            check_expires_at=expires,
            now=NOW,
            department=department,
            department_confidence=confianca,
            looks_personal=looks_personal,
            deobfuscated=deobfuscated,
        )
        r = score_breakdown(dados)
        visitadas += 1

        assert 0 <= r.total <= 100
        assert 0 <= r.identity <= 30
        assert 0 <= r.publication <= 30
        assert 0 <= r.deliverability <= 25
        assert 0 <= r.department <= 15
        assert r.version == "score-v1"
        if r.zero_reason is None and r.cap is None:
            soma = r.identity + r.publication + r.deliverability + r.department
            assert r.total == soma

    assert visitadas == 2 * 4 * 2 * 2 * 7 * 2 * 12 * 3 * 3 * 5 * 2 * 2
