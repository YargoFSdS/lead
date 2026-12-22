"""E-mail: candidatos, normalização e lixo (spec 04 R21, R22; plano, desenho interno)."""

from __future__ import annotations

import re
from enum import StrEnum

# R22: candidato em texto, aplicado ao texto sem remover caracteres invisíveis (R25).
EMAIL_RE = re.compile(
    r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+(?![A-Za-z0-9-])"
)


class EmailVerdict(StrEnum):
    OK = "OK"
    JUNK = "JUNK"  # conta em junk_skipped
    TECHNICAL = "TECHNICAL"  # conta em technical_emails_skipped


def clean_email(candidate: str) -> tuple[str | None, EmailVerdict]:
    raise NotImplementedError("T4: clean_email")


def find_emails(text: str) -> list[tuple[str, int, int]]:
    raise NotImplementedError("T4: find_emails")


def parse_mailto(href: str) -> list[str]:
    raise NotImplementedError("T4: parse_mailto")
