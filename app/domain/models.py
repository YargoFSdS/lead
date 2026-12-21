"""Modelos de valor do domínio (spec 00, §5.4.1)."""

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.domain.counters import validate_counters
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
    Step,
    StepOutcome,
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


# ---------- revisão manual (T1 lê, T8 valida e aplica) ----------


class ReviewDecisionRow(ValueModel):
    """Uma linha de dados do CSV de decisões, com os textos crus. Montada pela T1."""

    line: int = Field(ge=2)  # número da linha no arquivo (1 é o cabeçalho)
    company_domain_id: str  # texto cru da coluna company_domain_id (strip)
    decision_raw: str  # texto cru da coluna decisao (strip); pode ser vazio
    note: str | None = None  # coluna motivo_decisao, sem o apóstrofo inicial; None se vazia


class ReviewRowOutcome(ValueModel):
    line: int
    result: Literal["applied", "unchanged", "skipped", "rejected"]
    reason: str | None = None  # error_code REVIEW_*; só quando result == "rejected"


class ReviewDecisionReport(ValueModel):
    applied: int
    unchanged: int
    skipped: int
    rejected: int
    outcomes: tuple[ReviewRowOutcome, ...]  # um por linha recebida, na ordem


# ---------- pipeline ----------


class JobOptions(ValueModel):
    search_enabled: bool = False
    llm_enabled: bool = False
    email_verification_enabled: bool = False


class StepContext(ValueModel):
    job_id: UUID
    job_item_id: UUID
    company_id: UUID
    step: Step
    options: JobOptions
    attempt: int = Field(ge=1)  # 1 na primeira execução


class StepResult(ValueModel):
    outcome: StepOutcome
    next_step: Step | None = None
    counters: dict[str, int] = Field(default_factory=dict)  # validado por validate_counters

    @model_validator(mode="after")
    def _check_counters(self) -> Self:
        validate_counters(self.counters)
        return self


# ---------- resumos devolvidos por serviços ----------


class ImportSummary(ValueModel):
    import_id: UUID
    row_count: int
    accepted_count: int
    rejected_count: int
    already_imported: bool = False  # True = arquivo já importado e COMPLETED; nada foi regravado


class RegistryLoadSummary(ValueModel):
    snapshot: str  # "YYYY-MM"
    files_read: int
    rows_scanned: int
    rows_matched: int


class JobEstimate(ValueModel):
    """Corpo da resposta de POST /jobs com estimate_only (README §10)."""

    companies: int
    by_step: dict[Step, int]
    estimated_cost_usd: dict[str, Decimal]  # chaves: "search", "llm", "email_verification", "total"
    assumptions: tuple[str, ...]


class EvalReport(ValueModel):
    total: int
    auto_confirmed: int
    auto_confirmed_correct: int
    precision: float | None  # None quando auto_confirmed == 0 (sem divisão por zero)
    coverage: float
    review_fraction: float
    cost_usd: Decimal
