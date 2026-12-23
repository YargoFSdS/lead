"""Heurística de nomes de domínio (spec 03, R8–R10)."""

import re
import unicodedata

from app.core.normalize import is_free_email_domain, strip_cpf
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
_NON_ALNUM = re.compile(r"[^a-z0-9]+")
_VALID_LABEL = re.compile(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?$")
# Sufixos mais longos primeiro, para que "s a" seja testado antes de "a".
_SUFFIXES_BY_LENGTH: tuple[tuple[str, ...], ...] = tuple(
    sorted((tuple(s.split()) for s in LEGAL_SUFFIXES), key=len, reverse=True)
)


_AT_ENCODED = re.compile(r"%40|&#0*64;|&#x0*40;", re.IGNORECASE)
_AT_WORDS = frozenset({"arroba", "at"})
_AT_BRACKETED = re.compile(r"\[at\]|\(at\)", re.IGNORECASE)
_DOT_LIKE = str.maketrans({",": ".", ";": ".", "。": ".", "｡": ".", "．": "."})
_MAX_CHUNK_DIGITS = 3  # pedaço com 4+ dígitos nunca é nome
_NAME_PHONE_DIGITS = 8  # nome com tantos dígitos somados perde todo pedaço com dígito


def _is_free_domain_chunk(chunk: str) -> bool:
    """O pedaço é, ou termina em, domínio de e-mail gratuito ("gmail.com", "silva2gmail.com")."""
    text = chunk.lower().translate(_DOT_LIKE).strip(".()[]<>\"'")
    if "." not in text:
        return False
    return any(is_free_email_domain(text[k:]) for k in range(len(text)))


def _drop_email_like(chunks: list[str]) -> list[str]:
    """Descarta pedaços de e-mail fora do padrão (sem TLD, com espaço, ofuscado) e vizinhos."""
    drop: set[int] = set()
    for i, chunk in enumerate(chunks):
        low = chunk.lower()
        if "@" in chunk or _AT_BRACKETED.search(chunk):
            drop.add(i)
            if chunk.startswith("@") or low.startswith(("[at]", "(at)")) or chunk == "@":
                drop.add(i - 1)
            if chunk.endswith("@") or low.endswith(("[at]", "(at)")) or chunk == "@":
                drop.add(i + 1)
        elif low.strip(".,;:") in _AT_WORDS:
            drop.update((i - 1, i, i + 1))
        elif _is_free_domain_chunk(chunk):
            drop.update((i - 1, i))
    return [c for i, c in enumerate(chunks) if i not in drop]


def sanitize_name(raw: str) -> str:
    """R8/R33: tira CPF, e-mail e telefone do nome (removidos, não mascarados).

    Depois do NFKC, todo pedaço (separado por espaço) com "@" sai, junto com os vizinhos quando o
    "@" está solto ou na borda; "X arroba|at|[at]|(at) Y" e domínio de e-mail gratuito (com o
    pedaço anterior) também. Pedaço com 4+ dígitos sai sempre; com 8+ dígitos somados no nome,
    sai todo pedaço com dígito (telefone partido, mesmo colado a letras). Números curtos
    ("Padaria 2 Irmãos", "Auto Center 24h") ficam.
    """
    # Import tardio: name_similarity importa este módulo.
    from app.services.domain_discovery.name_similarity import redact_contacts

    text = unicodedata.normalize("NFKC", raw)
    text = _AT_ENCODED.sub("@", text)
    text = " ".join(_drop_email_like(text.split()))
    chunks = [c for c in redact_contacts(text).split() if not _MARKER.search(c)]
    total = sum(ch.isdigit() for c in chunks for ch in c)
    kept: list[str] = []
    for chunk in chunks:
        digits = sum(ch.isdigit() for ch in chunk)
        if digits > _MAX_CHUNK_DIGITS or (digits and total >= _NAME_PHONE_DIGITS):
            continue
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
