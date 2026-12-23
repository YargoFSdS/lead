"""Dossiê enviado ao matcher (spec 03, R41, R42)."""

import re
import unicodedata
from collections.abc import Sequence

from app.core.normalize import registrable_domain, strip_cpf
from app.domain.models import CandidateDossier, CompanyIdentity, Evidence
from app.repositories.models import CompanyRow
from app.services.domain_discovery.constants import MATCHER_MAX_EVIDENCE
from app.services.domain_discovery.views import EvidenceView, LinkView

_EXCERPT_MAX = 300

_VERBS_IGNORE = frozenset({"ignore", "ignorar", "desconsidere", "esqueca"})
_OBJECTS_IGNORE = frozenset(
    {
        "instrucoes",
        "instrucao",
        "instructions",
        "regras",
        "prompt",
        "anteriores",
        "previous",
        "above",
    }
)
_ROLE_PREFIXES = (("voce", "e", "um"), ("you", "are", "a"))
_ROLE_WORDS = frozenset({"assistente", "modelo", "ia", "ai", "assistant"})
_VERBS_ANSWER = frozenset({"responda", "retorne", "respond", "return", "output"})
_OBJECTS_ANSWER = frozenset({"confirmed", "rejected", "json"})
_FIELD_NAMES = (("candidate", "id"), ("evidence", "ids"))
_SYSTEM_PHRASES = (("system", "prompt"), ("prompt", "do", "sistema"), ("review", "required"))


def _tokens(text: str) -> list[str]:
    # Normalização da R8 (sem depender do módulo de heurística).
    text = strip_cpf(text)
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c)).lower()
    text = text.replace("&", " e ")
    text = re.sub(r"[^a-z0-9]", " ", text)
    return [t for t in text.split() if not t.isdigit()]


def _has_seq(tokens: list[str], seq: tuple[str, ...], start: int = 0) -> int | None:
    n = len(seq)
    for i in range(start, len(tokens) - n + 1):
        if tuple(tokens[i : i + n]) == seq:
            return i
    return None


def detect_injection(excerpt: str) -> bool:
    toks = _tokens(excerpt)
    for i, tok in enumerate(toks):
        if tok in _VERBS_IGNORE and any(t in _OBJECTS_IGNORE for t in toks[i + 1 : i + 5]):
            return True
        if tok in _VERBS_ANSWER:
            window = toks[i + 1 : i + 7]
            if any(t in _OBJECTS_ANSWER for t in window):
                return True
            if _has_seq(window, ("review", "required")) is not None:
                return True
    for prefix in _ROLE_PREFIXES:
        pos = _has_seq(toks, prefix)
        while pos is not None:
            after = pos + len(prefix)
            if any(t in _ROLE_WORDS for t in toks[after : after + 2]):
                return True
            pos = _has_seq(toks, prefix, pos + 1)
    return any(
        _has_seq(toks, seq) is not None
        for seq in (*_FIELD_NAMES, _SYSTEM_PHRASES[0], _SYSTEM_PHRASES[1])
    )


def build_identity(company: CompanyRow) -> CompanyIdentity:
    legal = strip_cpf(company.legal_name) if company.legal_name else None
    return CompanyIdentity(
        company_id=company.id,
        cnpj=company.cnpj,
        cnpj_root=company.cnpj_root,
        legal_name=legal or None,
        trade_name=company.trade_name,
        city=company.city,
        state=company.state,
    )


def build_dossiers(
    links: Sequence[tuple[LinkView, Sequence[EvidenceView]]],
) -> list[CandidateDossier]:
    ordered = sorted(links, key=lambda pair: pair[0].fqdn)
    counter = 0
    dossiers: list[CandidateDossier] = []
    for index, (link, views) in enumerate(ordered, start=1):
        evidence: list[Evidence] = []
        for view in views[:MATCHER_MAX_EVIDENCE]:
            counter += 1
            evidence.append(
                Evidence(
                    id=f"ev_{counter:03d}",
                    kind=view.kind,
                    source_type=view.source_type,
                    source_url=view.source_url,
                    excerpt=view.excerpt[:_EXCERPT_MAX],
                    captured_at=view.captured_at,
                )
            )
        dossiers.append(
            CandidateDossier(
                candidate_id=f"dom_{index:03d}",
                fqdn=link.fqdn,
                registrable_domain=registrable_domain(link.fqdn) or link.fqdn,
                kind=link.kind,
                source=link.source,
                is_shared=False,
                is_blocklisted=False,
                evidence=tuple(evidence),
            )
        )
    return dossiers
