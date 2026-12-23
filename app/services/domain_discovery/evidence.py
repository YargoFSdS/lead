"""Extração e gravação de evidências (spec 03, R15, R17, R18)."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from app.repositories.types import EvidenceCreate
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


def extract_cnpjs(text: str) -> list[str]:
    raise NotImplementedError("T3: extract_cnpjs")


def classify_cnpjs(found: Sequence[str], company_cnpj: str) -> CnpjFindings:
    raise NotImplementedError("T3: classify_cnpjs")


def find_locality(text: str, city: str | None, state: str | None) -> str | None:
    raise NotImplementedError("T3: find_locality")


def find_ddd(text: str, state: str | None) -> str | None:
    raise NotImplementedError("T3: find_ddd")


def redact(text: str) -> str:
    raise NotImplementedError("T3: redact")


def build_evidence(
    findings: Sequence[PageFindings],
    *,
    company_cnpj: str,
    domain_id: UUID,
    company_id: UUID,
    now: datetime,
) -> list[EvidenceCreate]:
    raise NotImplementedError("T3: build_evidence")
