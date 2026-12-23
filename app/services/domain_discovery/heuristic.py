"""Heurística de nomes de domínio (spec 03, R8–R10)."""

import re
import unicodedata

from app.core.normalize import strip_cpf
from app.services.domain_discovery.constants import MIN_LABEL_CHARS

# Listas públicas: entram na impressão digital das regras (T3-48, R53).
GENERIC_WORDS: tuple[str, ...] = (
    "comercio",
    "comercial",
    "industria",
    "industrial",
    "servicos",
    "servico",
    "solucoes",
    "empresa",
    "grupo",
    "brasil",
    "nacional",
    "distribuidora",
    "representacoes",
    "participacoes",
    "empreendimentos",
    "consultoria",
    "assessoria",
    "transportes",
    "construtora",
    "alimentos",
    "materiais",
    "produtos",
    "padaria",
    "restaurante",
    "mercado",
    "supermercado",
    "farmacia",
    "loja",
    "oficina",
    "clinica",
    "escritorio",
)

# Sufixos societários (R9). Sufixos de mais de um token são separados por espaço.
LEGAL_SUFFIXES: tuple[str, ...] = (
    "ltda",
    "limitada",
    "me",
    "mei",
    "epp",
    "eireli",
    "sa",
    "s a",
    "ss",
    "cia",
    "slu",
    "sociedade anonima",
    "em recuperacao judicial",
    "em liquidacao",
)

STOPWORDS: tuple[str, ...] = ("de", "da", "do", "das", "dos", "e", "em", "para", "com")

_ELEVEN_DIGITS = re.compile(r"[0-9]{11}")
_MARKER = re.compile(r"\[(?:email|telefone|documento)\]")
_PHONE_DIGITS = 8  # chunk com tantos dígitos (mesmo colados a letras) é descartado inteiro
_NON_ALNUM = re.compile(r"[^a-z0-9]+")
_VALID_LABEL = re.compile(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?$")
# Sufixos mais longos primeiro, para que "s a" seja testado antes de "a".
_SUFFIXES_BY_LENGTH: tuple[tuple[str, ...], ...] = tuple(
    sorted((tuple(s.split()) for s in LEGAL_SUFFIXES), key=len, reverse=True)
)


def sanitize_name(raw: str) -> str:
    """R8/R33: tira CPF, e-mail e telefone do nome (removidos, não mascarados).

    Chunks (separados por espaço) com 8+ dígitos somados são descartados inteiros, para que
    nenhum pedaço de telefone sobreviva, mesmo colado a letras ("Fone2132221234", "1234zap").
    """
    # Import tardio: name_similarity importa este módulo.
    from app.services.domain_discovery.name_similarity import redact_contacts

    kept: list[str] = []
    for chunk in redact_contacts(raw).split():
        if _MARKER.search(chunk):
            continue  # contato, sozinho ou colado a letras ("1234zap"): descarta o chunk inteiro
        if sum(ch.isdigit() for ch in chunk) < _PHONE_DIGITS:
            kept.append(chunk)
    return strip_cpf(" ".join(kept))


def normalize_name(raw: str) -> list[str]:
    """R8: CPF e sequências de 11 dígitos saem; devolve os tokens em minúsculas."""
    text = unicodedata.normalize("NFKD", strip_cpf(raw))
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.lower().replace("&", " e ")
    text = _ELEVEN_DIGITS.sub(" ", text)
    text = _NON_ALNUM.sub(" ", text)
    return [token for token in text.split() if not token.isdigit()]


def strip_legal_suffixes(tokens: list[str]) -> list[str]:
    """R9: tira sufixos societários do fim e depois as palavras vazias em qualquer posição."""
    result = list(tokens)
    removed = True
    while removed:
        removed = False
        for parts in _SUFFIXES_BY_LENGTH:
            if result[-len(parts) :] == list(parts):
                del result[-len(parts) :]
                removed = True
                break
    return [token for token in result if token not in STOPWORDS]


def _labels_for_name(raw: str) -> list[str]:
    full = strip_legal_suffixes(normalize_name(sanitize_name(raw)))
    core = [token for token in full if token not in GENERIC_WORDS]
    labels: list[str] = []
    if full:
        labels.append("".join(full))
    if core:
        labels.append("".join(core))
    if len(full) >= 2:
        labels.append("-".join(full))
    return labels


def _is_valid_label(label: str) -> bool:
    return MIN_LABEL_CHARS <= len(label) <= 63 and _VALID_LABEL.match(label) is not None


def generate_labels(trade_name: str | None, legal_name: str) -> list[str]:
    """R10: rótulos de fantasia e depois de razão social, sem repetição e válidos."""
    raw: list[str] = []
    if trade_name is not None:
        raw.extend(_labels_for_name(trade_name))
    raw.extend(_labels_for_name(legal_name))
    return list(dict.fromkeys(label for label in raw if _is_valid_label(label)))


def generate_candidates(
    trade_name: str | None, legal_name: str, *, tlds: tuple[str, ...], limit: int
) -> list[str]:
    """R10: `rótulo + tld`, rótulo primeiro; corta no limite. Não filtra blocklist (T3-40)."""
    if limit <= 0:
        return []
    candidates = [label + tld for label in generate_labels(trade_name, legal_name) for tld in tlds]
    return candidates[:limit]
