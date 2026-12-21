"""Máscara de dados pessoais para log (spec 00, §5.1.4)."""

from __future__ import annotations

import re

_EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
_CPF_FORMATTED = re.compile(r"(?<![0-9A-Za-z])\d{3}\.\d{3}\.\d{3}-\d{2}(?![0-9A-Za-z])")
_ELEVEN_DIGITS = re.compile(r"(?<![0-9A-Za-z])\d{11}(?![0-9A-Za-z])")
_PHONE_PATTERNS = (
    re.compile(
        r"(?<![0-9A-Za-z-])(?:\+?55[\s.-]?)?(?:\(\d{2}\)|\d{2})[\s.-]?9?\d{4}[\s.-]?\d{4}"
        r"(?![0-9A-Za-z-])"
    ),
    re.compile(r"(?<![0-9A-Za-z-])0?800[\s.-]?\d{3}[\s.-]?\d{4}(?![0-9A-Za-z-])"),
    re.compile(r"\+\d{10,15}(?![0-9A-Za-z])"),
)


def _mask_email(value: str) -> str:
    local, _, domain = value.rpartition("@")
    return (local[:1] or "*") + "***@" + domain.lower()


def _mask_digits(value: str) -> str:
    total = sum(ch.isdigit() for ch in value)
    seen = 0
    out: list[str] = []
    for ch in value:
        if ch.isdigit():
            seen += 1
            out.append(ch if seen > total - 2 else "*")
        else:
            out.append(ch)
    return "".join(out)


def mask(value: str) -> str:
    """Mascara um valor que se sabe ser contato (e-mail, telefone ou CPF)."""
    value = value.strip()
    if "@" in value:
        return _mask_email(value)
    if _CPF_FORMATTED.fullmatch(value):
        return "***.***.***-**"
    return _mask_digits(value)


def mask_text(text: str) -> str:
    """Mascara dados pessoais em texto livre; CNPJ, UUID e datas passam intactos."""
    text = _EMAIL.sub(lambda m: _mask_email(m.group(0)), text)
    text = _CPF_FORMATTED.sub("***.***.***-**", text)
    text = _ELEVEN_DIGITS.sub("***********", text)
    for pattern in _PHONE_PATTERNS:
        text = pattern.sub(lambda m: _mask_digits(m.group(0)), text)
    return text
