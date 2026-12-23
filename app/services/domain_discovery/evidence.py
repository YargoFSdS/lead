"""Extração e gravação de evidências (spec 03, R15, R17, R18)."""

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import urlsplit, urlunsplit
from uuid import UUID

from app.core.normalize import CnpjError, cnpj_root, format_cnpj, normalize_cnpj
from app.domain.enums import EvidenceKind, EvidenceSourceType
from app.repositories.types import EvidenceCreate
from app.services.company_matching.ddd import DDD_BY_UF
from app.services.domain_discovery.constants import (
    EXCERPT_MAX_CHARS,
    NAME_MATCH_THRESHOLD,
)
from app.services.domain_discovery.name_similarity import NameMatch


@dataclass(frozen=True, slots=True)
class CnpjFindings:
    exact: bool
    same_root: bool
    other_root: bool
    distinct_roots: int


@dataclass(frozen=True, slots=True)
class PageFindings:
    url: str
    cnpjs: tuple[str, ...]
    locality: str | None
    ddd: str | None
    name: NameMatch | None


_LETTER_OR_DIGIT = r"[^\W_]"
# Padrão A (formatado, alfanumérico, sem distinção de caixa) ou B (14 dígitos seguidos);
# letra ou dígito colado antes ou depois invalida o achado.
_CNPJ_TOKEN_RE = re.compile(
    rf"(?<!{_LETTER_OR_DIGIT})"
    r"(?:[0-9A-Za-z]{2}\.[0-9A-Za-z]{3}\.[0-9A-Za-z]{3}/[0-9A-Za-z]{4}-[0-9]{2}|[0-9]{14})"
    rf"(?!{_LETTER_OR_DIGIT})"
)


def extract_cnpjs(text: str) -> list[str]:
    valid: list[str] = []
    for match in _CNPJ_TOKEN_RE.finditer(text):
        try:
            valid.append(normalize_cnpj(match.group(0)))
        except CnpjError:
            continue
    return list(dict.fromkeys(valid))


def classify_cnpjs(found: Sequence[str], company_cnpj: str) -> CnpjFindings:
    company_root = cnpj_root(company_cnpj)
    return CnpjFindings(
        exact=company_cnpj in found,
        same_root=any(c != company_cnpj and cnpj_root(c) == company_root for c in found),
        other_root=any(cnpj_root(c) != company_root for c in found),
        distinct_roots=len({cnpj_root(c) for c in found}),
    )


_SOURCE_URL_MAX_CHARS = 2048
_UF_WINDOW = 30
_CONTROL_CHARS = re.compile("[\x00\x1f]")

_STATE_NAMES: dict[str, str] = {
    "AC": "acre",
    "AL": "alagoas",
    "AM": "amazonas",
    "AP": "amapa",
    "BA": "bahia",
    "CE": "ceara",
    "DF": "distrito federal",
    "ES": "espirito santo",
    "GO": "goias",
    "MA": "maranhao",
    "MG": "minas gerais",
    "MS": "mato grosso do sul",
    "MT": "mato grosso",
    "PA": "para",
    "PB": "paraiba",
    "PE": "pernambuco",
    "PI": "piaui",
    "PR": "parana",
    "RJ": "rio de janeiro",
    "RN": "rio grande do norte",
    "RO": "rondonia",
    "RR": "roraima",
    "RS": "rio grande do sul",
    "SC": "santa catarina",
    "SE": "sergipe",
    "SP": "sao paulo",
    "TO": "tocantins",
}


def _fold_char(ch: str) -> str:
    base = "".join(c for c in unicodedata.normalize("NFKD", ch) if not unicodedata.combining(c))
    return base.lower() if len(base) == 1 else ch.lower()


def _fold(text: str) -> str:
    """Minúsculas sem acento, com o mesmo comprimento do texto original."""
    return "".join(_fold_char(ch) for ch in text)


def find_locality(text: str, city: str | None, state: str | None) -> str | None:
    if not city or not state:
        return None
    uf = state.strip().upper()
    tokens = re.findall(r"[0-9a-z]+", _fold(city))
    if len("".join(tokens)) < 4:
        return None
    folded = _fold(text)
    city_re = re.compile(
        r"(?<![0-9a-z])" + r"[^0-9a-z]+".join(map(re.escape, tokens)) + r"(?![0-9a-z])"
    )
    uf_re = re.compile(rf"(?<![A-Za-z]){re.escape(uf)}(?![A-Za-z])")
    state_name = _STATE_NAMES.get(uf)
    name_re = (
        re.compile(rf"(?<![0-9a-z]){re.escape(state_name)}(?![0-9a-z])") if state_name else None
    )
    for match in city_re.finditer(folded):
        end = match.end()
        window = slice(end, end + _UF_WINDOW)
        if uf_re.search(text[window]) or (name_re and name_re.search(folded[window])):
            return f"{city.strip()}/{uf}"
    return None


_PHONE_FOR_DDD_RE = re.compile(
    r"(?<![0-9A-Za-z])(?:\+55[\s.-]?)?\(?0?(\d{2})\)?[\s.-]?9?\d{4}[\s.-]?\d{4}(?!\d)"
)


def find_ddd(text: str, state: str | None) -> str | None:
    if not state:
        return None
    allowed = {f"{d:02d}" for d in DDD_BY_UF.get(state.strip().upper(), ())}
    for match in _PHONE_FOR_DDD_RE.finditer(text):
        ddd = match.group(1)
        if ddd in allowed:
            return ddd
    return None


_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
_CPF_RE = re.compile(r"(?<!\d)(?:\d{3}\.\d{3}\.\d{3}-\d{2}|\d{11})(?!\d)")
_PHONE_RES = (
    re.compile(
        r"(?<![0-9A-Za-z-])(?:\+?55[\s.-]?)?(?:\(\d{2}\)|\d{2})[\s.-]?9?\d{4}[\s.-]?\d{4}"
        r"(?![0-9A-Za-z-])"
    ),
    re.compile(r"(?<![0-9A-Za-z-])0?800[\s.-]?\d{3}[\s.-]?\d{4}(?![0-9A-Za-z-])"),
    re.compile(r"\+\d{10,15}(?![0-9A-Za-z])"),
    re.compile(r"(?<![0-9A-Za-z./\u2013-])9?\d{4}[-\u2013]\d{4}(?![0-9A-Za-z./\u2013-])"),
)


def redact(text: str) -> str:
    text = _CONTROL_CHARS.sub("", text)
    text = _EMAIL_RE.sub("[email]", text)
    text = _CPF_RE.sub("[documento]", text)
    for pattern in _PHONE_RES:
        text = pattern.sub("[telefone]", text)
    return text[:EXCERPT_MAX_CHARS]


_KIND_ORDER = {
    EvidenceKind.CNPJ_EXACT: 0,
    EvidenceKind.CNPJ_SAME_ROOT: 1,
    EvidenceKind.CNPJ_OTHER_ROOT: 2,
    EvidenceKind.NAME_MATCH: 3,
    EvidenceKind.CITY_STATE: 4,
    EvidenceKind.AREA_CODE: 5,
}


def _clean_url(url: str) -> str:
    parts = urlsplit(_CONTROL_CHARS.sub("", url))
    return urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))


def _page_items(page: PageFindings, company_cnpj: str) -> list[tuple[EvidenceKind, str]]:
    items: list[tuple[EvidenceKind, str]] = []
    company_root = cnpj_root(company_cnpj)
    for cnpj in page.cnpjs:
        if cnpj == company_cnpj:
            items.append((EvidenceKind.CNPJ_EXACT, f"CNPJ {format_cnpj(cnpj)}"))
        elif cnpj_root(cnpj) == company_root:
            items.append((EvidenceKind.CNPJ_SAME_ROOT, f"CNPJ {format_cnpj(cnpj)}"))
        else:
            items.append((EvidenceKind.CNPJ_OTHER_ROOT, "CNPJ de outra raiz"))
    if page.name is not None and page.name.score >= NAME_MATCH_THRESHOLD:
        items.append((EvidenceKind.NAME_MATCH, redact(page.name.excerpt)))
    if page.locality:
        items.append((EvidenceKind.CITY_STATE, redact(page.locality)))
    if page.ddd:
        items.append((EvidenceKind.AREA_CODE, f"DDD {redact(page.ddd)}"))
    return items


def build_evidence(
    findings: Sequence[PageFindings],
    *,
    company_cnpj: str,
    domain_id: UUID,
    company_id: UUID,
    now: datetime,
) -> list[EvidenceCreate]:
    seen: set[tuple[EvidenceKind, str, str]] = set()
    result: list[EvidenceCreate] = []
    for page in findings:
        url = _clean_url(page.url)
        if len(url) > _SOURCE_URL_MAX_CHARS:
            continue
        for kind, excerpt in _page_items(page, company_cnpj):
            key = (kind, url, excerpt)
            if key in seen:
                continue
            seen.add(key)
            result.append(
                EvidenceCreate(
                    domain_id=domain_id,
                    company_id=company_id,
                    source_type=EvidenceSourceType.PAGE_TEXT,
                    kind=kind,
                    source_url=url,
                    excerpt=excerpt,
                    captured_at=now,
                )
            )
    result.sort(key=lambda e: (_KIND_ORDER[e.kind], e.source_url))
    return result
