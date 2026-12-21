"""Modelos de valor do domínio (spec 00, §5.4.1)."""

from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.domain.enums import (
    ContactOrigin,
    ContactType,
    Department,
    DnsStatus,
    DomainLinkKind,
    DomainSource,
    EmailCheckStatus,
    EvidenceKind,
    EvidenceSourceType,
    FetchStatus,
    IdentityBasis,
    MatchDecision,
    MxStatus,
    PageKind,
    PhoneCheckStatus,
    PhoneLineType,
)

Confidence = Annotated[float, Field(ge=0.0, le=1.0)]
Excerpt = Annotated[str, StringConstraints(max_length=300)]
MetaValue = str | int | float | bool


class ValueModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


# ---------- identidade e evidência ----------


class CompanyIdentity(ValueModel):
    """Tudo o que pode sair do sistema sobre uma empresa (busca, LLM). Nunca CPF nem contato."""

    company_id: UUID
    cnpj: str  # 14 caracteres, normalizado
    cnpj_root: str  # 8 caracteres
    legal_name: str | None = None  # já sem CPF (strip_cpf)
    trade_name: str | None = None
    city: str | None = None
    state: str | None = None  # UF, 2 letras maiúsculas


class Evidence(ValueModel):
    id: str  # único dentro do dossiê; "ev_001", "ev_002"… ou o UUID já gravado
    kind: EvidenceKind
    source_type: EvidenceSourceType
    source_url: str
    excerpt: Excerpt  # trecho mínimo; nunca a página inteira
    captured_at: datetime


class CandidateDossier(ValueModel):
    candidate_id: str  # único dentro da chamada; "dom_001"…
    fqdn: str  # FQDN canônico
    registrable_domain: str
    kind: DomainLinkKind
    source: DomainSource
    is_shared: bool = False
    is_blocklisted: bool = False
    evidence: tuple[Evidence, ...] = ()


class MatchResult(ValueModel):
    """Contrato de saída do README §7. Sem campos extras."""

    candidate_id: str
    decision: MatchDecision
    confidence: Confidence
    evidence_ids: tuple[str, ...] = ()
    reasons: tuple[str, ...] = ()
    conflicts: tuple[str, ...] = ()


# ---------- provedores ----------


class SearchResult(ValueModel):
    """Nunca é persistido (README §8)."""

    position: int = Field(ge=1)
    url: str
    title: str = ""
    snippet: str = ""


class FetchedPage(ValueModel):
    requested_url: str
    final_url: str  # depois dos redirecionamentos; igual a requested_url se não houve
    status: FetchStatus
    http_status: int | None = None
    content_type: str | None = None
    text: str | None = None  # corpo decodificado; só quando status == OK
    fetched_at: datetime
    retry_after_seconds: float | None = None
    needs_js: bool = (
        False  # True só com status == OK: a página depende de JavaScript (regra da spec 04)
    )


class HostResolution(ValueModel):
    fqdn: str
    status: DnsStatus  # nunca NOT_CHECKED
    addresses: tuple[str, ...] = ()  # IPv4/IPv6 em texto; vazio se status != RESOLVES


class MxHost(ValueModel):
    priority: int
    exchange: str  # minúsculas, sem ponto final


class MxResolution(ValueModel):
    fqdn: str
    status: MxStatus  # nunca NOT_CHECKED
    hosts: tuple[MxHost, ...] = ()  # ordenado por priority; vazio se status não for HAS_MX


class EmailVerificationResult(ValueModel):
    email: str  # normalizado
    status: EmailCheckStatus  # só DELIVERABLE, UNDELIVERABLE, CATCH_ALL, UNKNOWN ou TEMPORARY_ERROR
    provider: str  # igual ao atributo name do verificador
    checked_at: datetime
    metadata_minimized: dict[str, MetaValue] = Field(default_factory=dict)


class PhoneValidationResult(ValueModel):
    e164: str | None  # None quando status == INVALID
    status: PhoneCheckStatus
    line_type: PhoneLineType = PhoneLineType.UNKNOWN


# ---------- contatos ----------


class ExtractedContact(ValueModel):
    """Contato encontrado numa página, antes de ser gravado. Entrada do ContactClassifier.

    É o tipo que as specs 04 e 05 chamavam de ContactCandidate (nome que não existe).
    """

    type: ContactType
    normalized_value: str  # normalize_email / normalize_phone_br
    page_url: str
    page_kind: PageKind | None = None  # None = tipo de página não identificado
    source_type: EvidenceSourceType
    context: Excerpt = ""  # texto visível ao redor (rótulo, título da seção); sem dado pessoal.
    # É o campo que as specs 04 e 05 chamavam de label
    structured_hint: str | None = None  # contactType / @type do dado estruturado, quando houver
    site_registrable_domain: str | None = (
        None  # domínio registrável do site onde o contato foi publicado
    )
    looks_personal: bool = (
        False  # e-mail com cara de pessoa física (decisão da T4, spec 04 R24); ADR-0005
    )
    deobfuscated: bool = False  # o valor foi obtido desfazendo ofuscação (T4); ADR-0005


class ContactClassification(ValueModel):
    department: Department
    confidence: Confidence
    rule_id: str | None = None  # identificador da regra que decidiu; None quando UNKNOWN


class ContactScoreInput(ValueModel):
    """Entrada de score_contact (T5), montada pela T8 na exportação. Campos da spec 05."""

    contact_type: ContactType
    origin: ContactOrigin | None  # None = sem origem demonstrável (score 0)
    has_evidence: bool  # contato de site tem evidence_id com URL e trecho
    suppressed: bool
    identity_basis: IdentityBasis  # derivação em §5.4.11
    published_on_company_domain: bool
    check_status: EmailCheckStatus | PhoneCheckStatus | None  # None = sem linha em contact_checks
    check_expires_at: datetime | None  # contact_checks.expires_at; None = não vence
    now: datetime  # instante da exportação (deps.clock.now())
    department: Department
    department_confidence: float = Field(ge=0.0, le=1.0)
    looks_personal: bool = False  # contacts.looks_personal (ADR-0005); opcional, o uso é da spec 05
    deobfuscated: bool = False  # contacts.deobfuscated (ADR-0005); opcional, o uso é da spec 05
