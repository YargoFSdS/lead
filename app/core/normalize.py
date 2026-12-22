"""Normalizadores puros do projeto (spec 00, §5.1.6): CNPJ, domínio, e-mail e telefone."""

from __future__ import annotations

import functools
import ipaddress
import re
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

import email_validator
import idna
import phonenumbers
import tldextract

CnpjReason = Literal["CNPJ_FORMAT", "CNPJ_REPEATED", "CNPJ_CHECK_DIGIT"]

_CNPJ_RE = re.compile(r"^[0-9A-Z]{12}[0-9]{2}$")
_CNPJ_STRIP = str.maketrans("", "", "./- ")
_WEIGHTS_1 = (5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2)
_WEIGHTS_2 = (6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2)


class CnpjError(ValueError):
    """CNPJ recusado; a mensagem é só o código, nunca o valor."""

    reason: CnpjReason

    def __init__(self, reason: CnpjReason) -> None:
        super().__init__(reason)
        self.reason = reason


def _digit(values: list[int], weights: tuple[int, ...]) -> int:
    remainder = sum(v * w for v, w in zip(values, weights, strict=True)) % 11
    return 0 if remainder < 2 else 11 - remainder


def cnpj_check_digits(base12: str) -> str:
    values = [ord(c) - 48 for c in base12]
    first = _digit(values, _WEIGHTS_1)
    second = _digit([*values, first], _WEIGHTS_2)
    return f"{first}{second}"


def normalize_cnpj(raw: str) -> str:
    value = raw.strip().translate(_CNPJ_STRIP).upper()
    if not _CNPJ_RE.match(value):
        raise CnpjError("CNPJ_FORMAT")
    if len(set(value)) == 1:
        raise CnpjError("CNPJ_REPEATED")
    if cnpj_check_digits(value[:12]) != value[12:]:
        raise CnpjError("CNPJ_CHECK_DIGIT")
    return value


def is_valid_cnpj(raw: str) -> bool:
    try:
        normalize_cnpj(raw)
    except CnpjError:
        return False
    return True


def _require_14(cnpj: str) -> None:
    if len(cnpj) != 14:
        raise ValueError("CNPJ deve ter 14 caracteres")


def cnpj_root(cnpj: str) -> str:
    _require_14(cnpj)
    return cnpj[:8]


def cnpj_is_head(cnpj: str) -> bool:
    _require_14(cnpj)
    return cnpj[8:12] == "0001"


def format_cnpj(cnpj: str) -> str:
    _require_14(cnpj)
    return f"{cnpj[:2]}.{cnpj[2:5]}.{cnpj[5:8]}/{cnpj[8:12]}-{cnpj[12:]}"


# Único extrator do módulo: sem rede e sem disco; "example" não está na PSL (spec §5.1.6).
_EXTRACTOR = tldextract.TLDExtract(
    suffix_list_urls=(),
    cache_dir=None,
    extra_suffixes=("example",),
)
_LABEL_RE = re.compile(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$")
_MAX_FQDN = 253


def _hostname(raw: str) -> str | None:
    value = raw.strip()
    if not value:
        return None
    if "://" in value:
        if value.split("://", 1)[0].lower() not in ("http", "https"):
            return None
    else:
        value = "//" + value
    try:
        return urlsplit(value).hostname or None
    except ValueError:
        return None


def normalize_fqdn(raw: str) -> str | None:
    host = _hostname(raw)
    if host is None:
        return None
    host = host.lower().rstrip(".")
    if not host:
        return None
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        return None
    try:
        host = idna.encode(host, uts46=True).decode("ascii")
    except idna.IDNAError:
        return None
    while host.startswith("www."):
        host = host.removeprefix("www.")
    if not host or len(host) > _MAX_FQDN:
        return None
    if not all(_LABEL_RE.match(label) for label in host.split(".")):
        return None
    if not _EXTRACTOR(host).top_domain_under_public_suffix:
        return None
    return host


def registrable_domain(raw: str) -> str | None:
    fqdn = normalize_fqdn(raw)
    if fqdn is None:
        return None
    return _EXTRACTOR(fqdn).top_domain_under_public_suffix or None


# E-mail (R4), telefone (R5) e provedores gratuitos (spec 00, §5.1.6, §3.6).
_FREE_EMAIL_FILE = Path(__file__).resolve().parents[2] / "config" / "free_email_domains.txt"


def normalize_email(raw: str) -> str | None:
    try:
        result = email_validator.validate_email(raw.strip(), check_deliverability=False)
    except email_validator.EmailNotValidError:
        return None
    return result.local_part.lower() + "@" + result.ascii_domain.lower()


def email_domain(normalized_email: str) -> str:
    return normalized_email.rsplit("@", 1)[1]


@functools.cache
def _free_email_domains() -> frozenset[str]:
    lines = (ln.strip() for ln in _FREE_EMAIL_FILE.read_text(encoding="utf-8").splitlines())
    return frozenset(ln for ln in lines if ln and not ln.startswith("#"))


def is_free_email_domain(domain: str) -> bool:
    domain = domain.lower()
    free = _free_email_domains()
    if domain in free:
        return True
    registrable = registrable_domain(domain)
    return registrable is not None and registrable in free


def normalize_phone_br(raw: str) -> str | None:
    try:
        number = phonenumbers.parse(raw, "BR")
    except phonenumbers.NumberParseException:
        return None
    if not phonenumbers.is_possible_number(number):
        return None
    return phonenumbers.format_number(number, phonenumbers.PhoneNumberFormat.E164)


# CPF em texto (R6, spec 00, §5.1.6). Padrões normativos, aplicados nesta ordem.
_CPF_FORMATTED = re.compile(r"(?<![0-9A-Za-z])\d{3}\.\d{3}\.\d{3}-\d{2}(?![0-9A-Za-z])")
_CPF_MASKED = re.compile(r"\*{3}\.?\d{3}\.?\d{3}-?\*{2}")
# Onze dígitos seguidos: letra colada ao número também conta (conservador, spec 01 R5).
_CPF_ELEVEN = re.compile(r"(?<![0-9])\d{11}(?![0-9])")
# Separadores entre os grupos 3-3-3-2; também usado por `mask_text` (logging).
CPF_SEP = r"[\s./\u2013-]"
CPF_EXTRA = re.compile(
    rf"(?<![0-9A-Za-z./\u2013-])\d{{3}}{CPF_SEP}?\d{{3}}{CPF_SEP}?\d{{3}}{CPF_SEP}?\d{{2}}"
    r"(?![0-9A-Za-z./\u2013-])"
)
_CPF_LABEL = re.compile(r"(?<![0-9A-Za-z])CPF[\s:.\-]*(?=\x00)", re.IGNORECASE)
_CPF_PATTERNS = (_CPF_FORMATTED, _CPF_MASKED, _CPF_ELEVEN, CPF_EXTRA)


def contains_cpf(text: str) -> bool:
    return any(p.search(text) for p in _CPF_PATTERNS)


def strip_cpf(text: str) -> str:
    removed = False
    for pattern in _CPF_PATTERNS:
        text, count = pattern.subn("\x00", text)
        removed = removed or count > 0
    text = _CPF_LABEL.sub(" ", text).replace("\x00", " ")
    text = re.sub(r"\s+", " ", text).strip()
    if removed:
        text = text.strip(" -/,:")
    return text
