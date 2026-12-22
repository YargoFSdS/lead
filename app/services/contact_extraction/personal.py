"""E-mail com cara de pessoa física (spec 04 R24, ADR-0005; plano, desenho interno).

A decisão é da T4 e não descarta nada: a função só marca. As listas de nomes ficam em `data/`.
"""

from __future__ import annotations

import functools
import re
import unicodedata
from pathlib import Path

from app.core.normalize import registrable_domain

_DATA_DIR = Path(__file__).resolve().parent / "data"
_TITLES = frozenset({"dr", "dra", "sr", "sra", "srta", "prof", "profa", "eng", "enga"})
_SEPARATORS = re.compile(r"[._-]")
_LABEL_MIN_LEN = 5


def _load(name: str) -> frozenset[str]:
    lines = (_DATA_DIR / name).read_text(encoding="utf-8").splitlines()
    return frozenset(ln.strip() for ln in lines if ln.strip())


@functools.cache
def _given_names() -> frozenset[str]:
    return _load("given_names_br.txt")


@functools.cache
def _surnames() -> frozenset[str]:
    return _load("surnames_br.txt")


def _strip_accents(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def _site_label(site_fqdn: str) -> str:
    registrable = registrable_domain(site_fqdn)
    if registrable is None:
        return ""
    return registrable.split(".", 1)[0].replace("-", "")


def _glued_name(compact: str) -> bool:
    given, surnames = _given_names(), _surnames()
    if len(compact) >= 2 and compact[0].isalpha() and compact[1:] in surnames:
        return True
    if len(compact) >= 2 and compact[-1].isalpha() and compact[:-1] in given:
        return True
    return any(compact[:i] in given and compact[i:] in surnames for i in range(1, len(compact)))


def looks_personal(local_part: str, *, site_fqdn: str) -> bool:
    local = _strip_accents(local_part.lower()).split("+", 1)[0]
    tokens = [t for part in _SEPARATORS.split(local) if (t := part.strip("0123456789"))]
    compact = "".join(tokens)
    label = _site_label(site_fqdn)
    if len(label) >= _LABEL_MIN_LEN and label in compact:
        return False
    if len(tokens) > 1 and any(t in _TITLES for t in tokens):
        return True
    if any(t in _given_names() for t in tokens):
        return True
    if any(t in _surnames() for t in tokens):
        return True
    return _glued_name(compact)
