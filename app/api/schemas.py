"""Modelos Pydantic da API (spec 08, §5.2).

Nesta etapa: a base dos modelos, dinheiro (`Money`, `UsdAmount`), os blocos de jobs
(3 criação e estimativa, 4 progresso, 5 cancelamento) e, em T8-17, saúde (1), importação (2),
exportação (6) e supressão (7).
"""

from __future__ import annotations

import re
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    PlainSerializer,
    StrictBool,
    model_validator,
)
from pydantic_core import PydanticCustomError

from app.domain.enums import (
    ContactOrigin,
    ContactType,
    Department,
    ImportKind,
    ImportStatus,
    JobItemStatus,
    JobStatus,
    Step,
    SuppressionReason,
)

_MONEY_TEXT = re.compile(r"[0-9]{1,7}(\.[0-9]{1,2})?")
_CENT = Decimal("0.01")
_USD_QUANTUM = Decimal("0.000001")


class ApiModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)


def _money_input(valor: object) -> object:
    # Entrada JSON de dinheiro é texto. Decimal chega só de código Python (respostas).
    # Número JSON (int, float), bool e qualquer outro tipo são recusados.
    if isinstance(valor, Decimal):
        return valor
    if isinstance(valor, str) and _MONEY_TEXT.fullmatch(valor):
        return valor
    raise PydanticCustomError("money_invalid", "Valor monetário inválido")


def _money_output(valor: Decimal) -> str:
    return format(valor.quantize(_CENT), "f")


def _usd_output(valor: Decimal) -> str:
    # Quantiza em 0.000001 e remove zeros à direita enquanto sobrarem mais de 2 casas.
    texto = format(valor.quantize(_USD_QUANTUM), "f")
    inteiro, _, fracao = texto.partition(".")
    return f"{inteiro}.{fracao.rstrip('0').ljust(2, '0')}"


# Entrada e saída: texto com exatamente duas casas (D8-3).
Money = Annotated[
    Decimal,
    BeforeValidator(_money_input),
    Field(ge=0, le=Decimal("999999.99"), decimal_places=2),
    PlainSerializer(_money_output, return_type=str),
]

# Só saída: estimativa de custo, 2 casas, sem teto (max_companies chega a 10 milhões).
CostAmount = Annotated[
    Decimal,
    Field(ge=0),
    PlainSerializer(_money_output, return_type=str),
]

# Só saída (D8-3): 2 a 6 casas, sem notação científica.
UsdAmount = Annotated[
    Decimal,
    Field(ge=0),
    PlainSerializer(_usd_output, return_type=str),
]


# ---------- 3. jobs: criação e estimativa ----------
class JobOptionsIn(ApiModel):
    search_enabled: StrictBool = False
    llm_enabled: StrictBool = False
    email_verification_enabled: StrictBool = False


class JobCreateRequest(ApiModel):
    import_id: UUID
    max_companies: Annotated[int, Field(strict=True, ge=1, le=10_000_000)] | None = None
    budget_usd: Money | None = None
    estimate_only: StrictBool = False
    options: JobOptionsIn = JobOptionsIn()


class JobAcceptedResponse(ApiModel):
    job_id: UUID
    status: JobStatus
    import_id: UUID
    max_companies: int | None
    budget_usd: Money
    options: JobOptionsIn
    created_at: datetime


class EstimatedCost(ApiModel):
    search: CostAmount
    llm: CostAmount
    email_verification: CostAmount
    total: CostAmount


class JobEstimateResponse(ApiModel):
    companies: int
    by_step: dict[Step, int]
    estimated_cost_usd: EstimatedCost
    assumptions: list[str]


# ---------- 4. jobs: progresso ----------
class ProviderCost(ApiModel):
    provider: str
    operation: str
    units: int
    estimated_cost_usd: UsdAmount
    actual_cost_usd: UsdAmount | None


class JobStatusResponse(ApiModel):
    job_id: UUID
    import_id: UUID
    status: JobStatus
    options: JobOptionsIn
    max_companies: int | None
    budget_usd: Money
    reserved_usd: UsdAmount
    spent_usd: UsdAmount
    progress: dict[Step, dict[JobItemStatus, int]]
    counters: dict[str, int]
    cost_by_provider: list[ProviderCost]
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


# ---------- 5. jobs: cancelamento ----------
class JobCancelResponse(ApiModel):
    job_id: UUID
    status: Literal[JobStatus.CANCELLED]


# ---------- 1. health ----------
class HealthResponse(ApiModel):
    status: Literal["ok", "degraded"]
    database: Literal["ok", "error"]


# ---------- 2. imports ----------
class RejectedRowOut(ApiModel):
    line: int  # 0 = erro do arquivo inteiro
    reason: str  # código fixo da T1; nunca dado da linha


class ImportResponse(ApiModel):
    import_id: UUID
    kind: ImportKind
    status: ImportStatus
    filename: str
    sha256: str
    row_count: int
    accepted_count: int
    rejected_count: int
    already_imported: bool
    rejected_report: list[RejectedRowOut] = Field(max_length=1000)
    rejected_report_truncated: bool
    registry_loaded: (
        bool  # R4 item 8: a carga do cadastro reconheceu a lista (false fora de COMPANIES)
    )
    created_at: datetime


# ---------- 6. exports ----------
class ExportKind(StrEnum):
    CONTACTS = "CONTACTS"
    REVIEW_QUEUE = "REVIEW_QUEUE"


class ExportRequest(ApiModel):
    kind: ExportKind
    import_id: UUID | None = None
    types: Annotated[list[ContactType], Field(min_length=1)] | None = None
    departments: Annotated[list[Department], Field(min_length=1)] | None = None
    min_score: Annotated[int, Field(strict=True, ge=0, le=100)] = 0
    include_invalid: StrictBool = False
    origins: Annotated[list[ContactOrigin], Field(min_length=1)] | None = None
    include_personal: StrictBool = True

    @model_validator(mode="after")
    def _filtros_so_valem_para_contatos(self) -> ExportRequest:
        if self.kind is not ExportKind.REVIEW_QUEUE:
            return self
        filtros_usados = (
            self.types is not None
            or self.departments is not None
            or self.min_score != 0
            or self.include_invalid
            or self.origins is not None
            or self.include_personal is not True
        )
        if filtros_usados:
            raise ValueError("filtros só valem para CONTACTS")
        return self


# ---------- 7. supressão ----------
class SuppressionRequest(ApiModel):
    type: ContactType
    value: Annotated[str, Field(min_length=3, max_length=320)]
    reason: SuppressionReason


class SuppressionResponse(ApiModel):
    type: ContactType
    status: Literal["SUPPRESSED"]
    already_suppressed: bool
    deleted_contacts: int
    deleted_checks: int
    deleted_evidence: int
    redacted_evidence: int
