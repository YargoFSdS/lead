"""Similaridade de nome (spec 03, R16)."""

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Literal

from app.core.normalize import CnpjError, normalize_cnpj
from app.services.domain_discovery.constants import (
    CORE_PHRASE_SCORE,
    MIN_NAME_KEY_CHARS,
)
from app.services.domain_discovery.heuristic import (
    GENERIC_WORDS,
    STOPWORDS,
    normalize_name,
    strip_legal_suffixes,
)
from app.services.domain_discovery.pages import PageText

NAME_EXCERPT_MAX_CHARS = 120
BODY_CONTEXT_CHARS = 50

# Separadores de título (R16, passo 3): `|`, ` - `, ` – `, ` — `, `·` ou `:`.
_TITLE_SEPARATORS = re.compile(r"\||\s-\s|\s–\s|\s—\s|·|:")
_URL = re.compile(r"https?://\S+|www\.\S+", re.IGNORECASE)
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_HOST = re.compile(r"\b[\w-]+(?:\.[\w-]+)+\b")

FieldName = Literal["title", "site_name", "heading", "body"]


@dataclass(frozen=True, slots=True)
class NameKey:
    kind: Literal["FULL", "CORE"]
    tokens: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class NameMatch:
    score: float
    field: Literal["title", "site_name", "heading", "body"]
    excerpt: str  # cru, até 120 caracteres


def _valid_key(tokens: tuple[str, ...]) -> bool:
    if sum(len(token) for token in tokens) < MIN_NAME_KEY_CHARS:
        return False
    return any(token not in GENERIC_WORDS for token in tokens)


def name_keys(trade_name: str | None, legal_name: str) -> list[NameKey]:
    """R16, passo 1: chaves FULL e CORE de fantasia e razão social, só as válidas."""
    names = [legal_name] if trade_name is None else [trade_name, legal_name]
    keys: list[NameKey] = []
    for name in names:
        full = tuple(strip_legal_suffixes(normalize_name(name)))
        core = tuple(token for token in full if token not in GENERIC_WORDS)
        candidates = [NameKey("FULL", full)]
        core_has_size = len(core) >= 2 or (len(core) == 1 and len(core[0]) >= 6)
        if core_has_size and core != full:
            candidates.append(NameKey("CORE", core))
        for key in candidates:
            if _valid_key(key.tokens) and key not in keys:
                keys.append(key)
    return keys


def _clean(raw: str, candidate_fqdn: str) -> str:
    """R16, passo 2: URL, e-mail e nome de host saem antes de normalizar."""
    text = _URL.sub(" ", raw)
    text = _EMAIL.sub(" ", text)
    if candidate_fqdn:
        text = re.sub(re.escape(candidate_fqdn), " ", text, flags=re.IGNORECASE)
    text = _HOST.sub(" ", text)
    return " ".join(text.split())


def _page_tokens(cleaned: str) -> list[str]:
    """R8 com palavras vazias fora; é a sequência usada na busca de frase."""
    return [token for token in normalize_name(cleaned) if token not in STOPWORDS]


def _contains(tokens: list[str], sequence: tuple[str, ...]) -> bool:
    size = len(sequence)
    return any(
        tokens[index : index + size] == list(sequence) for index in range(len(tokens) - size + 1)
    )


def _fold(text: str) -> tuple[str, list[int]]:
    """Minúsculas sem acento, com o índice do caractere original de cada posição."""
    chars: list[str] = []
    origin: list[int] = []
    for index, char in enumerate(text):
        for piece in unicodedata.normalize("NFKD", char.lower()):
            if not unicodedata.combining(piece):
                chars.append(piece)
                origin.append(index)
    return "".join(chars), origin


_LETTER_OR_DIGIT = r"[^\W_]"
# Padrão A (formatado, alfanumérico, sem distinção de caixa) ou B (14 dígitos seguidos);
# letra ou dígito colado antes ou depois invalida o achado.
CNPJ_TOKEN_RE = re.compile(
    rf"(?<!{_LETTER_OR_DIGIT})"
    r"(?:[0-9A-Za-z]{2}\.[0-9A-Za-z]{3}\.[0-9A-Za-z]{3}/[0-9A-Za-z]{4}-[0-9]{2}|[0-9]{14})"
    rf"(?!{_LETTER_OR_DIGIT})"
)
_REDACT_EMAIL_RE = re.compile(r"[\w.%+\-]+@[\w.\-]+\.[^\W\d_]{2,}")
_REDACT_CPF_RE = re.compile(r"(?<!\d)(?:\d{3}\.\d{3}\.\d{3}-\d{2}|\d{11})(?!\d)")
_REDACT_PHONE_RES = (
    re.compile(
        r"(?<![0-9A-Za-z-])(?:\+?55[\s.-]?)?(?:\(\d{2}\)|\d{2})[\s.-]?9?\d{4}[\s.-]?\d{4}"
        r"(?![0-9A-Za-z-])"
    ),
    re.compile(r"(?<![0-9A-Za-z-])0?800[\s.-]?\d{3}[\s.-]?\d{4}(?![0-9A-Za-z-])"),
    re.compile(r"\+\d{10,15}(?![0-9A-Za-z])"),
    re.compile(r"(?<![0-9A-Za-z./\u2013-])9?\d{4}[-\u2013]\d{4}(?![0-9A-Za-z./\u2013-])"),
)
# Rede de segurança: 8+ dígitos separados por espaço, ponto, barra, parênteses ou hífen Unicode.
_DIGIT_RUN_RE = re.compile(r"[+(]?\d(?:[\s.\-/()\u2010-\u2015\u2212]*\d){7,}")
_HOLD_OPEN, _HOLD_CLOSE = "\ue000", "\ue001"


def strip_invisible(text: str) -> str:
    """Remove caracteres de controle (Cc) e de formato (Cf); controles de espaço viram espaço."""
    out: list[str] = []
    for ch in text:
        category = unicodedata.category(ch)
        if ch in "\t\n\r\x0b\x0c":
            out.append(" ")
        elif category not in ("Cc", "Cf"):
            out.append(ch)
    return "".join(out)


def _digit_run(match: re.Match[str]) -> str:
    raw = match.group(0)
    digits = sum(ch.isdigit() for ch in raw)
    return "[documento]" if digits == 11 and raw[0] not in "+(" else "[telefone]"


def redact_contacts(text: str) -> str:
    """Troca e-mail, CPF e telefone por marcadores no texto inteiro; CNPJ válido fica (R18).

    Roda antes de recortar a janela do trecho, para que nenhum contato apareça cortado ao meio.
    """
    text = strip_invisible(unicodedata.normalize("NFKC", text))
    text = text.replace(_HOLD_OPEN, "").replace(_HOLD_CLOSE, "")
    held: list[str] = []

    def hold(match: re.Match[str]) -> str:
        try:
            normalize_cnpj(match.group(0))
        except CnpjError:
            return match.group(0)
        held.append(match.group(0))
        return f"{_HOLD_OPEN}{len(held) - 1}{_HOLD_CLOSE}"

    text = CNPJ_TOKEN_RE.sub(hold, text)
    text = _REDACT_EMAIL_RE.sub("[email]", text)
    text = _DIGIT_RUN_RE.sub(_digit_run, text)
    text = _REDACT_CPF_RE.sub("[documento]", text)
    for pattern in _REDACT_PHONE_RES:
        text = pattern.sub("[telefone]", text)
    return re.sub(f"{_HOLD_OPEN}(\\d+){_HOLD_CLOSE}", lambda m: held[int(m.group(1))], text)


def _excerpt(cleaned: str, token: str | None) -> str:
    """Campo curto: o começo; corpo: janela em volta da primeira ocorrência do token."""
    cleaned = redact_contacts(cleaned)
    if token is None:
        return cleaned[:NAME_EXCERPT_MAX_CHARS]
    folded, origin = _fold(cleaned)
    found = re.search(rf"(?<![a-z0-9]){re.escape(token)}(?![a-z0-9])", folded)
    if found is None:
        return cleaned[:NAME_EXCERPT_MAX_CHARS]
    begin = max(0, origin[found.start()] - BODY_CONTEXT_CHARS)
    return cleaned[begin : begin + NAME_EXCERPT_MAX_CHARS]


def _segments(field: FieldName, raw: str) -> list[str]:
    """R16, passo 3: segmentos curtos (título dividido por separadores, demais campos inteiros)."""
    if field == "title":
        return [part for part in _TITLE_SEPARATORS.split(raw) if part.strip()]
    return [raw]


def name_score(keys: Sequence[NameKey], page: PageText, *, candidate_fqdn: str) -> NameMatch | None:
    """R16, passos 2 e 3: melhor pontuação entre os campos da página, ou None.

    Quem compara com `NAME_MATCH_THRESHOLD` é `decide()`.
    """
    if not keys:
        return None
    fields: list[tuple[FieldName, str]] = [
        ("title", page.title),
        ("site_name", page.site_name),
        *[("heading", heading) for heading in page.headings],
        ("body", page.body),
    ]
    best: NameMatch | None = None

    def consider(match: NameMatch) -> None:
        nonlocal best
        # Empate de nota: fica o trecho mais longo, que dá mais contexto e expõe
        # ao detect_injection (R42) o texto visível que acompanha o nome.
        if match.score > 0 and (
            best is None
            or match.score > best.score
            or (match.score == best.score and len(match.excerpt) > len(best.excerpt))
        ):
            best = match

    for field, raw in fields:
        cleaned = _clean(raw, candidate_fqdn)
        tokens = _page_tokens(cleaned)
        for key in keys:
            if _contains(tokens, key.tokens):
                score = 1.0 if key.kind == "FULL" else CORE_PHRASE_SCORE
                token = key.tokens[0] if field == "body" else None
                consider(NameMatch(score, field, _excerpt(cleaned, token)))
        if field == "body":
            continue
        for segment in _segments(field, raw):
            cleaned_segment = _clean(segment, candidate_fqdn)
            segment_joined = "".join(strip_legal_suffixes(normalize_name(cleaned_segment)))
            if not segment_joined:
                continue
            for key in keys:
                if key.kind != "FULL":
                    continue
                ratio = SequenceMatcher(None, "".join(key.tokens), segment_joined).ratio()
                consider(NameMatch(ratio, field, _excerpt(cleaned_segment, None)))
    return best
