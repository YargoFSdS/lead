"""Decisões puras da validação gratuita (spec 06, §5.3, §6 R10, R11 e R13; §8)."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import phonenumbers
import pytest

from app.core.hashing import value_hash
from app.core.usage import validate_metadata
from app.domain.enums import ContactType, EmailCheckStatus, MxStatus
from app.services.email_validation.free_checks import (
    FreeDecision,
    collect_values,
    decide_free_status,
    email_check_expiry,
    is_fresh,
    is_mx_state_usable,
    is_paid_eligible,
)
from app.services.email_validation.syntax import EmailSyntax

NOW = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)
TTL = 90


def _check(
    status: EmailCheckStatus,
    *,
    expires_at: datetime | None = None,
    stage: str | None = None,
) -> Any:
    meta: dict[str, str] = {} if stage is None else {"stage": stage}
    return SimpleNamespace(status=status, expires_at=expires_at, metadata_minimized=meta)


# is_fresh (R11)


def test_is_fresh_sem_verificacao_e_falso() -> None:
    assert is_fresh(None, NOW) is False


def test_is_fresh_sem_validade_e_verdadeiro() -> None:
    assert is_fresh(_check(EmailCheckStatus.NOT_CHECKED), NOW) is True


def test_is_fresh_validade_igual_a_agora_e_falso() -> None:
    check = _check(EmailCheckStatus.NOT_CHECKED, expires_at=NOW)
    assert is_fresh(check, NOW) is False


def test_is_fresh_validade_um_segundo_depois_e_verdadeiro() -> None:
    check = _check(EmailCheckStatus.NOT_CHECKED, expires_at=NOW + timedelta(seconds=1))
    assert is_fresh(check, NOW) is True


# is_paid_eligible (R13)


def test_elegibilidade_sem_verificacao_e_falsa() -> None:
    assert is_paid_eligible(None, NOW) is False


def test_not_checked_free_passed_fresco_e_elegivel() -> None:
    check = _check(
        EmailCheckStatus.NOT_CHECKED,
        expires_at=NOW + timedelta(days=1),
        stage="free_passed",
    )
    assert is_paid_eligible(check, NOW) is True


def test_not_checked_free_passed_expirado_nao_e_elegivel() -> None:
    check = _check(
        EmailCheckStatus.NOT_CHECKED,
        expires_at=NOW - timedelta(seconds=1),
        stage="free_passed",
    )
    assert is_paid_eligible(check, NOW) is False


def test_not_checked_sem_stage_nao_e_elegivel() -> None:
    check = _check(EmailCheckStatus.NOT_CHECKED, expires_at=NOW + timedelta(days=1))
    assert is_paid_eligible(check, NOW) is False


def test_temporary_error_provider_expirado_e_elegivel() -> None:
    check = _check(
        EmailCheckStatus.TEMPORARY_ERROR,
        expires_at=NOW - timedelta(days=1),
        stage="provider",
    )
    assert is_paid_eligible(check, NOW) is True


def test_temporary_error_dns_nao_e_elegivel() -> None:
    check = _check(EmailCheckStatus.TEMPORARY_ERROR, expires_at=NOW, stage="dns")
    assert is_paid_eligible(check, NOW) is False


@pytest.mark.parametrize(
    "status",
    [
        EmailCheckStatus.SYNTAX_INVALID,
        EmailCheckStatus.DOMAIN_INVALID,
        EmailCheckStatus.DELIVERABLE,
        EmailCheckStatus.UNDELIVERABLE,
        EmailCheckStatus.CATCH_ALL,
        EmailCheckStatus.UNKNOWN,
    ],
)
def test_estado_final_fresco_nao_e_elegivel(status: EmailCheckStatus) -> None:
    check = _check(status, expires_at=NOW + timedelta(days=1), stage="free_passed")
    assert is_paid_eligible(check, NOW) is False


# is_mx_state_usable (R10)


def test_mx_has_mx_dentro_do_ttl_e_aproveitavel() -> None:
    checked = NOW - timedelta(days=89)
    assert is_mx_state_usable(MxStatus.HAS_MX, checked, NOW, TTL) is True


def test_mx_exatamente_no_ttl_nao_e_aproveitavel() -> None:
    checked = NOW - timedelta(days=90)
    assert is_mx_state_usable(MxStatus.HAS_MX, checked, NOW, TTL) is False


def test_mx_sem_data_de_verificacao_nao_e_aproveitavel() -> None:
    assert is_mx_state_usable(MxStatus.HAS_MX, None, NOW, TTL) is False


def test_mx_not_checked_nao_e_aproveitavel() -> None:
    assert is_mx_state_usable(MxStatus.NOT_CHECKED, NOW, NOW, TTL) is False


def test_mx_temporary_error_nao_e_aproveitavel() -> None:
    assert is_mx_state_usable(MxStatus.TEMPORARY_ERROR, NOW, NOW, TTL) is False


@pytest.mark.parametrize("mx", [MxStatus.NULL_MX, MxStatus.NO_MX])
def test_mx_null_e_no_mx_dentro_do_ttl_sao_aproveitaveis(mx: MxStatus) -> None:
    checked = NOW - timedelta(days=1)
    assert is_mx_state_usable(mx, checked, NOW, TTL) is True


# email_check_expiry (R11)


def test_validade_de_erro_temporario_nasce_agora() -> None:
    assert email_check_expiry(EmailCheckStatus.TEMPORARY_ERROR, NOW, TTL) == NOW


@pytest.mark.parametrize(
    "status",
    [
        EmailCheckStatus.NOT_CHECKED,
        EmailCheckStatus.SYNTAX_INVALID,
        EmailCheckStatus.DOMAIN_INVALID,
        EmailCheckStatus.DELIVERABLE,
        EmailCheckStatus.UNDELIVERABLE,
        EmailCheckStatus.CATCH_ALL,
        EmailCheckStatus.UNKNOWN,
    ],
)
def test_validade_dos_demais_estados_e_agora_mais_ttl(status: EmailCheckStatus) -> None:
    assert email_check_expiry(status, NOW, TTL) == NOW + timedelta(days=TTL)


# contrato do P7-1: metadados `stage` e `lib` são aceitos


def test_contrato_p7_1_aceita_stage_e_reason() -> None:
    validate_metadata({"stage": "free_passed", "reason": "null_mx"})


def test_contrato_p7_1_aceita_stage_e_lib() -> None:
    validate_metadata({"stage": "format", "lib": phonenumbers.__version__})


# decide_free_status (R7 a R9)

PEPPER = b"pepper-de-teste"


def _syntax(valid: bool) -> EmailSyntax:
    return EmailSyntax(valid=valid, ascii_domain="exemplo.example" if valid else None)


def test_sintaxe_invalida_vira_syntax_invalid() -> None:
    decision = decide_free_status(_syntax(False), None)
    assert decision == FreeDecision(EmailCheckStatus.SYNTAX_INVALID, "syntax", None)


def test_sintaxe_invalida_ignora_qualquer_mx() -> None:
    decision = decide_free_status(_syntax(False), MxStatus.HAS_MX)
    assert decision.status is EmailCheckStatus.SYNTAX_INVALID


def test_null_mx_vira_domain_invalid_null_mx() -> None:
    decision = decide_free_status(_syntax(True), MxStatus.NULL_MX)
    assert decision == FreeDecision(EmailCheckStatus.DOMAIN_INVALID, "domain", "null_mx")


def test_no_mx_vira_domain_invalid_no_mx() -> None:
    decision = decide_free_status(_syntax(True), MxStatus.NO_MX)
    assert decision == FreeDecision(EmailCheckStatus.DOMAIN_INVALID, "domain", "no_mx")


def test_has_mx_passa_na_fase_gratuita_sem_caixa_comprovada() -> None:
    decision = decide_free_status(_syntax(True), MxStatus.HAS_MX)
    assert decision == FreeDecision(EmailCheckStatus.NOT_CHECKED, "free_passed", None)


def test_implicit_mx_passa_na_fase_gratuita() -> None:
    decision = decide_free_status(_syntax(True), MxStatus.IMPLICIT_MX)
    assert decision == FreeDecision(EmailCheckStatus.NOT_CHECKED, "free_passed", None)


def test_erro_temporario_de_dns_vira_temporary_error_dns() -> None:
    decision = decide_free_status(_syntax(True), MxStatus.TEMPORARY_ERROR)
    assert decision == FreeDecision(EmailCheckStatus.TEMPORARY_ERROR, "dns", None)


@pytest.mark.parametrize("mx", [None, MxStatus.NOT_CHECKED])
def test_sintaxe_valida_sem_mx_resolvido_levanta_value_error(mx: MxStatus | None) -> None:
    with pytest.raises(ValueError, match="resolvido antes da decisão"):
        decide_free_status(_syntax(True), mx)


# collect_values (R7 e R11; dedupe e ordem da spec §5.3)


def _contact(ctype: ContactType, value: str) -> Any:
    return SimpleNamespace(type=ctype, normalized_value=value)


def test_mesmo_email_duas_vezes_vira_um_valor() -> None:
    contacts = [
        _contact(ContactType.EMAIL, "contato@exemplo.example"),
        _contact(ContactType.EMAIL, "contato@exemplo.example"),
    ]
    assert len(collect_values(contacts, PEPPER)) == 1


def test_ordem_email_antes_de_telefone_e_emails_por_dominio_e_valor() -> None:
    contacts = [
        _contact(ContactType.PHONE, "+5511999990000"),
        _contact(ContactType.EMAIL, "z@b.example"),
        _contact(ContactType.EMAIL, "m@a.example"),
        _contact(ContactType.EMAIL, "a@a.example"),
    ]
    result = collect_values(contacts, PEPPER)
    assert [v.normalized_value for v in result] == [
        "a@a.example",
        "m@a.example",
        "z@b.example",
        "+5511999990000",
    ]


def test_email_invalido_tem_syntax_invalida_e_sem_dominio() -> None:
    (value,) = collect_values([_contact(ContactType.EMAIL, "sem-arroba")], PEPPER)
    assert value.syntax_valid is False
    assert value.ascii_domain is None


def test_telefone_tem_sintaxe_valida_e_sem_dominio() -> None:
    (value,) = collect_values([_contact(ContactType.PHONE, "+5511999990000")], PEPPER)
    assert value.syntax_valid is True
    assert value.ascii_domain is None


def test_value_hash_e_o_hmac_do_valor_normalizado() -> None:
    (value,) = collect_values([_contact(ContactType.EMAIL, "a@exemplo.example")], PEPPER)
    assert value.value_hash == value_hash("a@exemplo.example", PEPPER)


def test_dominio_idn_vira_punycode() -> None:
    (value,) = collect_values([_contact(ContactType.EMAIL, "contato@exãmplo.example")], PEPPER)
    assert value.ascii_domain == "xn--exmplo-4ta.example"
