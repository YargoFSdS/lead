"""Sintaxe de e-mail, função pura (spec 06 §5.3, R7 e R8)."""

from __future__ import annotations

from dataclasses import dataclass

from email_validator import EmailNotValidError, validate_email


@dataclass(frozen=True, slots=True)
class EmailSyntax:
    valid: bool
    ascii_domain: str | None  # domínio em ASCII/punycode, minúsculo; None quando inválido


def check_syntax(value: str) -> EmailSyntax:
    # strict=True: sem ele o email-validator não checa o limite de 64 caracteres da parte local
    # (RFC 5321), e a spec exige que parte local de 65 caracteres seja inválida.
    try:
        parsed = validate_email(value, check_deliverability=False, strict=True)
    except EmailNotValidError:
        return EmailSyntax(valid=False, ascii_domain=None)
    return EmailSyntax(valid=True, ascii_domain=parsed.ascii_domain.lower())
