"""Similaridade de nome (spec 03, R16)."""

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Literal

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


def _excerpt(cleaned: str, token: str | None) -> str:
    """Campo curto: o começo; corpo: janela em volta da primeira ocorrência do token."""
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
        if match.score > 0 and (best is None or match.score > best.score):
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
