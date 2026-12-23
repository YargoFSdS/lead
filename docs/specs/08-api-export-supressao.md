# 08 — API, exportação e supressão (T8)

> Alinhada à spec 00, ao ADR-0003 e ao ADR-0004 (ressalvas da verificação: V02, V05, N5) em 2026-12-21
> Alinhada ao ADR-0005 (remoção de travas de privacidade) em 2026-12-21: a exportação inclui contatos de origem `REGISTRY`, com `looks_personal` e com `deobfuscated`; colunas `origin`, `looks_personal`, `deobfuscated`; filtros `origins` e `include_personal` (R13, R14, R16, R17). Onde um texto anterior desta spec disser o contrário, vale o ADR-0005.
> Alinhada ao ADR-0007 (vínculos: concorrência e autoridade; resolução de P1 a P9) em 2026-12-21: `reasons` de `HUMAN` com formato próprio (até 10 itens, 500 caracteres, sem controle); a T8 monta `manual_review` e `manual_note` conforme R22 e sanitiza `motivos` por item (R18, R20). Todo trecho alterado leva a marca `(ADR-0007)`.
> Dono: T8. Lê: README §2, §4, §5, §9 (Qualidade), §10, §11 (estados de job), §14; `00-fase0-contratos.md`; `docs/adr/0003-decisoes-fase0.md`.
> Status: aprovada (dono, 2026-12-22) — com as decisões da auditoria docs/auditorias/2026-12-22-specs-05-07-08.md
> Alinhada aos ADR-0006/0007/0008/0009 (2026-12-22). Onde um texto anterior desta spec disser "gravado pela T2" ou "cadastro da Receita" para contato `REGISTRY`, leia-se "gravado pela T1 na importação da lista do RadarLead" (ADR-0008). Ver "Correções do auditor e decisões (2026-12-22)" no fim.
> Depende do pedido `docs/pedidos/f0-002-api-key-minimo.md` (P8-1, aprovado em 2026-12-22, em implementação por outro agente): tamanho mínimo de `API_KEY` em produção (R10).
>
> Trilha sensível (README §18, item 9): passa pelo `revisor-seguranca`, que não escreveu o código.
> Todo nome de módulo, tipo, função, enum e código de erro compartilhado é o da spec 00 (literal). Onde a spec 00 e esta divergirem, vale a spec 00.

## 1. Objetivo

Entregar a superfície HTTP do produto (7 endpoints sob `/api/v1`), a exportação CSV de contatos e da fila de revisão, a aplicação das decisões de revisão manual e a supressão de contatos (`SuppressionChecker` e `POST /privacy/suppressions`). A trilha não implementa nenhuma etapa (`Step`) do pipeline: ela é a entrada (imports, jobs) e a saída (exports) dele, e fornece o verificador de supressão que T1, T4, T6 e a própria exportação consultam.

## 2. Escopo

**Dentro:**

- Roteador FastAPI com os 7 endpoints do README §10, schemas Pydantic v2 de requisição e resposta.
- Autenticação por `X-API-Key` com comparação em tempo constante.
- Formato único de erro (RFC 9457, `application/problem+json`) e tratadores de exceção.
- `Idempotency-Key` em `POST /jobs`.
- Limite de upload em `POST /imports` e limite de corpo JSON.
- Identificador de requisição e cabeçalhos de proteção (dentro do roteador; ver 5.1).
- Leitura de progresso de job (consulta própria, só leitura).
- Exportação de contatos e da fila de revisão em CSV, em streaming, com sanitização contra formula injection.
- Aplicação das decisões de revisão (`apply_review_decisions`) sobre linhas já interpretadas pela T1.
- Serviço de supressão (normaliza o valor e chama `add_suppression` da Fase 0, que grava o hash e exclui o armazenado) e implementação Postgres de `SuppressionChecker` (`build_suppression_checker`).

**Fora (não faça):**

- Interpretar CSV de empresas ou de decisões: é da T1. A T8 só recebe o upload e repassa o fluxo de bytes.
- Semear ou processar `job_items`, reservar orçamento, calcular estimativa: é da T7. A T8 grava o job em `QUEUED` (spec 07 §2) e chama `estimate_job` e `cancel_job` da T7.
- Calcular o score: é da T5. A T8 chama a função.
- Endpoints além dos 7 (nada de `GET /imports/{id}`, `GET /exports/{id}`, listagem de jobs, endpoints de revisão, remoção de supressão).
- Paginação de API, RBAC, multi-tenant, rate limiting próprio, CORS, painel.
- Exportar para arquivo em disco, S3 ou fila; exportação assíncrona.
- Cache em memória da lista de supressão.
- Desligar a OpenAPI em produção e validar segredos: são da Fase 0 (`create_app` e `Settings`, spec 00 §5.10 e §5.1.1). Não existem `app/api/setup.py`, `install`, `openapi_kwargs` nem `validate_secrets`.
- Middleware registrado na aplicação: a T8 só entrega um `APIRouter`; tudo o que seria middleware vive numa classe de rota do próprio roteador (5.1).
- SQL de exclusão ou redação de contato, verificação e evidência: é de `app.repositories.suppression.add_suppression`.
- Restrição de rede do contêiner (ADR-0003, D14): é do Compose e do host (spec 00 §3.3), não do código da trilha.
- Editar `app/main.py`, `app/wiring.py`, `app/cli.py`, `app/domain/`, `app/core/`, `app/repositories/`, `migrations/`, `config/`.

## 3. Caminhos próprios

```text
app/api/
├── __init__.py
├── router.py           # caminho fixo: build_router(deps) -> APIRouter (sem prefixo; create_app põe /api/v1)
├── services.py         # ApiServices: funções de outras trilhas que os testes trocam (5.1)
├── route_class.py      # ProblemRoute: request id, autenticação, limite de corpo, erros, cabeçalhos, log de acesso
├── auth.py             # check_api_key
├── errors.py           # ApiError (subclasse de PermanentError), Problem, conversão de exceção em Problem
├── schemas.py          # modelos Pydantic de requisição e resposta
├── queries.py          # leitura de progresso do job (somente leitura)
└── routes/
    ├── health.py
    ├── imports.py
    ├── jobs.py
    ├── exports.py
    └── privacy.py
app/services/compliance/
├── __init__.py
├── checker.py          # PostgresSuppressionChecker
└── suppression.py      # caminho fixo: build_suppression_checker(); suppress_contact()
app/services/review/
├── __init__.py
├── columns.py          # REVIEW_QUEUE_COLUMNS
├── queue.py            # iter_review_queue
└── decisions.py        # caminho fixo: apply_review_decisions
app/services/export/
├── __init__.py
├── columns.py          # CONTACT_EXPORT_COLUMNS
├── csv_safety.py       # sanitize_cell
├── csv_stream.py       # encode_csv
└── contacts.py         # iter_contact_rows
tests/unit/t8/
tests/acceptance/t8/
tests/fixtures/t8/
```

Nada fora daqui.

## 4. Contratos consumidos

Nomes e assinaturas da spec 00 (literais).

| Contrato | Importação | Uso |
|---|---|---|
| `Settings` | `from app.core.settings import Settings` (chega por `deps.settings`) | `app_env`, `api_key` (`SecretStr`), `pepper` (bytes; nunca vazio), `job_default_budget_usd` |
| Constantes | `from app.domain.constants import MAX_UPLOAD_BYTES, MAX_JSON_BODY_BYTES, EXPORT_PAGE_SIZE, REJECTED_REPORT_MAX_ENTRIES` | Limites da API. São constantes, não variáveis de ambiente |
| Erros | `from app.core.errors import AppError, PermanentError, NotFoundError, TariffNotFoundError` | Base de `ApiError`; `TariffNotFoundError` vem de `estimate_job` |
| Log | `from app.core.logging import mask, get_logger` | Mascarar qualquer valor de contato antes de logar |
| `Deps` | `from app.domain.deps import Deps` | `settings`, `clock`, `session_factory`, `suppression`; transação curta: `async with deps.session_factory() as session, session.begin(): ...` (não existe `session_scope`) |
| Hash | `from app.core.hashing import value_hash` | `value_hash(normalized_value, pepper) -> str` (HMAC-SHA256, hexadecimal minúsculo, 64 caracteres). O tipo **não** entra no hash; ele é a outra parte da chave nas tabelas |
| Normalizadores | `from app.core.normalize import normalize_email, normalize_phone_br, email_domain, registrable_domain` | Os mesmos de T1, T4 e T6. `normalize_email` e `normalize_phone_br` devolvem `None` quando o valor não é normalizável (não levantam) |
| Enums | `from app.domain.enums import ContactType, ContactOrigin, Department, DomainLinkStatus, DomainLinkKind, DomainSource, DecidedBy, CompanyDomainState, Eligibility, EmailCheckStatus, PhoneCheckStatus, PhoneLineType, EvidenceKind, IdentityBasis, JobStatus, JobItemStatus, Step, ImportKind, ImportStatus, SuppressionReason` | `Eligibility {PENDING, ELIGIBLE, INELIGIBLE, NOT_IN_REGISTRY}`; `PhoneLineType {FIXED, MOBILE, TOLL_FREE, UNKNOWN}`; `SuppressionReason {OPPOSITION, BLOCK}`; `JobItemStatus` inclui `WAITING_BUDGET` |
| `SuppressionChecker` | `from app.domain.ports import SuppressionChecker` | Protocolo implementado aqui (seção 5.4) |
| Tipos | `from app.domain.models import JobOptions, JobEstimate, ImportSummary, ContactScoreInput, ReviewDecisionRow, ReviewRowOutcome, ReviewDecisionReport` | Tipos compartilhados. Não existem `ImportResult`, `RejectedRow`, `CsvFormatError` nem `CreateJob` |
| Importação (T1) | `from app.services.ingestion.importer import import_companies, import_review_decisions` | `(deps, *, stream: BinaryIO, filename: str) -> ImportSummary`. Defeito do arquivo inteiro levanta `AppError` com código `IMPORT_*` |
| Estimativa (T7) | `from app.worker.estimate import estimate_job` | `estimate_job(deps, *, import_id, max_companies, options) -> JobEstimate`. Tarifa ausente levanta `TariffNotFoundError` |
| Cancelamento (T7) | `from app.worker.job_state import cancel_job` | `cancel_job(deps, job_id) -> bool`: `True` se transitou; `False` se o job não existe ou não estava em `QUEUED`/`RUNNING`/`PAUSED_BUDGET` |
| Score (T5) | `from app.services.scoring.score import score_contact` | `score_contact(data: ContactScoreInput) -> int` (0 a 100). Não existe `compute_contact_score` |
| Repositórios | funções de módulo em `app.repositories.{jobs,imports,suppression,company_domains,companies}` e os tipos `JobCreate`, `LinkDecision`, `SuppressionOutcome` de `app.repositories.types` | Toda **escrita** em tabela compartilhada. Não existem classes `XRepository` |
| Modelos de leitura | `from app.repositories.models import CompanyRow, DomainRow, CompanyDomainRow, ContactRow, ContactCheckRow, EvidenceRow, ImportRow, JobRow, JobItemRow, ProviderUsageRow, SuppressionRow` | `select()` das consultas próprias (progresso, exportação, fila). Use os nomes de classe da spec 00 §5.6 se algum diferir desta lista |
| Fakes | `from app.providers.fakes import FakeSuppressionChecker` | Testes. Não existem `FakeCsvImporter` nem `FakeJobEstimator` (negados pela spec 00): os dublês de importação, estimativa, cancelamento e score são funções simples em `tests/acceptance/t8/`, postas em `ApiServices` (5.1) |

Funções de repositório que a trilha chama (assinaturas da spec 00 §5.7; `session` é sempre o primeiro argumento):

```python
# app.repositories.jobs
async def create_job(session, data: JobCreate, *, now: datetime) -> tuple[UUID, bool]: ...   # (id, criado); grava QUEUED
async def get_job(session, job_id: UUID) -> JobRow | None: ...
#   JobCreate(import_id, options: JobOptions, budget_usd: Decimal, max_companies=None, idempotency_key=None)

# app.repositories.imports
async def get_import(session, import_id: UUID) -> ImportRow | None: ...

# app.repositories.suppression
async def add_suppression(session, *, contact_type: ContactType, normalized_value: str,
                          reason: SuppressionReason, pepper: bytes, now: datetime) -> SuppressionOutcome: ...
#   SuppressionOutcome(created, contacts_deleted, checks_deleted, evidence_deleted, evidence_redacted)
async def suppressed_hashes(session, contact_type: ContactType, hashes: Sequence[str]) -> set[str]: ...

# app.repositories.company_domains   (arquivo app/repositories/company_domains.py, 00 §5.7; não é app.repositories.domains)
async def get_link_by_id(session, company_domain_id: UUID, *, for_update: bool = False) -> CompanyDomainRow | None: ...
async def decide_link(session, data: LinkDecision, *, now: datetime) -> bool: ...
#   LinkDecision(company_id, domain_id, kind, source, status, decided_by, inherited=False,
#                rule_version=RULE_VERSION_UNSET, confidence=None, reasons=())
async def recompute_company_domain_state(session, company_id: UUID, *, now: datetime,
                                         force: bool = False) -> CompanyDomainState: ...
```

A T8 não chama `upsert_contact`; ele é citado em R26 porque é a segunda barreira contra reentrada (devolve `None` sem gravar quando o valor está suprimido). A T8 também não escreve em `contacts`, `contact_checks` nem `evidence`: a exclusão por supressão é feita por inteiro dentro de `add_suppression`.

## 5. Contratos expostos

### 5.1 Montagem da API (chamada por `app/main.py`, Fase 0)

```python
# app/api/router.py — caminho fixo da spec 00 (assinatura congelada)
def build_router(deps: Deps) -> APIRouter: ...

# interno; é o que os testes chamam quando precisam trocar uma função de outra trilha
def build_router_with(deps: Deps, services: ApiServices) -> APIRouter: ...

# app/api/services.py
@dataclass(frozen=True)
class ApiServices:
    import_companies: Callable[..., Awaitable[ImportSummary]] = import_companies              # T1
    import_review_decisions: Callable[..., Awaitable[ImportSummary]] = import_review_decisions # T1
    estimate_job: Callable[..., Awaitable[JobEstimate]] = estimate_job                         # T7
    cancel_job: Callable[..., Awaitable[bool]] = cancel_job                                    # T7
    score_contact: Callable[[ContactScoreInput], int] = score_contact                          # T5
```

`build_router(deps)` é exatamente `return build_router_with(deps, ApiServices())`. `create_app` (Fase 0) faz `app.include_router(build_router(deps), prefix="/api/v1")`: o roteador **não** declara prefixo. O verificador de supressão, o relógio, as configurações e a fábrica de sessões saem de `deps`.

Como a T8 só entrega um `APIRouter` (não registra middleware nem tratador de exceção na aplicação), tudo o que é transversal vive em `ProblemRoute`, subclasse de `fastapi.routing.APIRoute` usada como `route_class` do roteador. Para cada requisição, nesta ordem: (1) define o identificador da requisição (R11); (2) autentica, se a rota exige (R1); (3) aplica o limite de corpo (R4, R11) antes de interpretar; (4) chama o handler; (5) converte `RequestValidationError`, `ApiError`, `AppError` e qualquer outra exceção em `Problem` (R2); (6) acrescenta os cabeçalhos de R11; (7) registra `api.request`. Confirme no Context7 a forma de sobrescrever `APIRoute.get_route_handler` na versão fixada do FastAPI.

Rota inexistente e método não permitido **sob `/api/v1`** também precisam sair como `Problem`: o roteador registra por último uma rota coringa (`/{resto:path}`, todos os métodos, `include_in_schema=False`) que responde 405 `API_METHOD_NOT_ALLOWED` quando o caminho casa com uma das 7 rotas em outro método e 404 `API_NOT_FOUND` nos demais casos. Ela não exige chave e não conta entre as 7 rotas. Caminhos fora de `/api/v1` são da aplicação (Fase 0) e ficam com a resposta padrão do framework.

### 5.2 Endpoints e schemas

Base de todos os modelos:

```python
class ApiModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)

Money = Annotated[Decimal, Field(ge=0, le=Decimal("999999.99"), decimal_places=2)]
# Entrada: só texto JSON ("20.00"); número JSON é recusado (validador mode="before" que exige str).
# Teto 999999.99 (D8-3): jobs.budget_usd é Numeric(12,6), só 6 dígitos inteiros; acima do teto => 422, nunca 500.
# Saída: texto com exatamente duas casas ("20.00"), via serializador.
# Usado em: budget_usd (entrada e saída) e nas parcelas da estimativa (a T7 já arredonda a 2 casas).

UsdAmount = Annotated[Decimal, Field(ge=0)]
# Só saída (D8-3): valores lidos de colunas Numeric(12,6) — jobs.reserved_usd, jobs.spent_usd e as somas de provider_usage.
# Serializador: texto, sem notação científica, com NO MÍNIMO 2 e NO MÁXIMO 6 casas: quantiza em 0.000001 e
# remove zeros à direita enquanto sobrarem mais de 2 casas. Nunca arredonda para menos de 6 casas.
#   Decimal("0.500000") -> "0.50"     Decimal("1.25") -> "1.25"       Decimal("0") -> "0.00"
#   Decimal("0.003900") -> "0.0039"   Decimal("0.005") -> "0.005"     Decimal("12.345678") -> "12.345678"
```

Datas em ISO 8601 UTC com sufixo `Z`. UUIDs em minúsculas. Enums pelo valor textual.

| # | Método e rota | Autenticação | Requisição | Sucesso | Erros (código do problema) |
|---|---|---|---|---|---|
| 1 | `GET /api/v1/health` | Não | — | 200 `HealthResponse`; 503 `HealthResponse` | — |
| 2 | `POST /api/v1/imports` | Sim | `multipart/form-data`: `file`, `kind` | 201 `ImportResponse` (também no reenvio de arquivo `COMPANIES` já importado, com `already_imported=true`; `REVIEW_DECISIONS` é sempre reprocessado e devolve `already_imported=false`) | 401, 413 `API_PAYLOAD_TOO_LARGE`, 415 `API_UNSUPPORTED_MEDIA_TYPE`, 422 `API_VALIDATION_ERROR`, 422 com o código `IMPORT_*` da T1 |
| 3 | `POST /api/v1/jobs` | Sim | JSON `JobCreateRequest`; cabeçalho `Idempotency-Key` | 202 `JobAcceptedResponse` (+ `Location`); 200 `JobEstimateResponse` se `estimate_only` | 400 `API_IDEMPOTENCY_KEY_REQUIRED`, 400 `API_IDEMPOTENCY_KEY_INVALID`, 401, 404 `API_IMPORT_NOT_FOUND`, 409 `API_IMPORT_NOT_READY`, 409 `API_IDEMPOTENCY_KEY_CONFLICT`, 413, 422, 503 `API_ESTIMATE_UNAVAILABLE` |
| 4 | `GET /api/v1/jobs/{job_id}` | Sim | — | 200 `JobStatusResponse` | 401, 404 `API_JOB_NOT_FOUND`, 422 |
| 5 | `POST /api/v1/jobs/{job_id}/cancel` | Sim | sem corpo | 200 `JobCancelResponse` | 401, 404 `API_JOB_NOT_FOUND`, 409 `API_JOB_NOT_CANCELLABLE`, 422 |
| 6 | `POST /api/v1/exports` | Sim | JSON `ExportRequest` | 200 `text/csv; charset=utf-8`, em streaming | 401, 404 `API_IMPORT_NOT_FOUND`, 413, 422 |
| 7 | `POST /api/v1/privacy/suppressions` | Sim | JSON `SuppressionRequest` | 201 ou 200 `SuppressionResponse` | 401, 413, 422 |

Em todas: 404 `API_NOT_FOUND` (rota inexistente), 405 `API_METHOD_NOT_ALLOWED`, 500 `API_INTERNAL_ERROR`, 503 `API_SERVICE_UNAVAILABLE` (banco fora).

Os códigos de problema são `error_code` da spec 00 §5.1.3 (maiúsculas, prefixo `API_`; os de arquivo de importação chegam da T1 com `IMPORT_`). Não há vocabulário em minúsculas. A tabela completa está na seção 10.

```python
# ---------- 1. health ----------
class HealthResponse(ApiModel):
    status: Literal["ok", "degraded"]
    database: Literal["ok", "error"]

# ---------- 2. imports ----------
# Form: file: UploadFile (exatamente um); kind: ImportKind  (COMPANIES | REVIEW_DECISIONS)
class RejectedRowOut(ApiModel):
    line: int                      # número da linha no arquivo, cabeçalho = 1; 0 = erro do arquivo inteiro
    reason: str                    # código, ex.: "CNPJ_FORMAT", "IMPORT_CNPJ_MISSING", "REVIEW_INVALID_ID"; nunca dado da linha

class ImportResponse(ApiModel):
    import_id: UUID                # de ImportSummary
    kind: ImportKind               # daqui para baixo, o que não é contagem vem da linha de imports
    status: ImportStatus
    filename: str                  # imports.filename: nome-base mascarado e reduzido (R4 item 3, D8-5)
    sha256: str
    row_count: int                 # de ImportSummary
    accepted_count: int            # de ImportSummary
    rejected_count: int            # de ImportSummary
    already_imported: bool         # de ImportSummary; só pode ser true em kind=COMPANIES
    rejected_report: list[RejectedRowOut]      # no máximo 1000 itens
    rejected_report_truncated: bool
    created_at: datetime

# ---------- 3. jobs: criação e estimativa ----------
class JobOptionsIn(ApiModel):
    search_enabled: StrictBool = False
    llm_enabled: StrictBool = False
    email_verification_enabled: StrictBool = False

class JobCreateRequest(ApiModel):
    import_id: UUID
    max_companies: Annotated[int, Field(strict=True, ge=1, le=10_000_000)] | None = None
    budget_usd: Money | None = None            # None => JOB_DEFAULT_BUDGET_USD
    estimate_only: StrictBool = False
    options: JobOptionsIn = JobOptionsIn()

class JobAcceptedResponse(ApiModel):
    job_id: UUID
    status: JobStatus                           # QUEUED (ou o estado atual, em repetição idempotente)
    import_id: UUID
    max_companies: int | None
    budget_usd: Money
    options: JobOptionsIn
    created_at: datetime

class EstimatedCost(ApiModel):
    search: Money
    llm: Money
    email_verification: Money
    total: Money

class JobEstimateResponse(ApiModel):
    companies: int
    by_step: dict[Step, int]                    # só etapas pagas com contagem > 0 ou as habilitadas
    estimated_cost_usd: EstimatedCost
    assumptions: list[str]

# ---------- 4. jobs: progresso ----------
class ProviderCost(ApiModel):
    provider: str
    operation: str
    units: int
    estimated_cost_usd: UsdAmount               # texto, sem arredondar (2 a 6 casas)
    actual_cost_usd: UsdAmount | None

class JobStatusResponse(ApiModel):
    job_id: UUID
    import_id: UUID
    status: JobStatus
    options: JobOptionsIn
    max_companies: int | None
    budget_usd: Money
    reserved_usd: UsdAmount                          # D8-3: 2 a 6 casas ("0.50", "0.0039"); Money falharia ou arredondaria
    spent_usd: UsdAmount
    progress: dict[Step, dict[JobItemStatus, int]]   # as 6 etapas, todos os status, zeros incluídos
    counters: dict[str, int]                         # jobs.counters, como está
    cost_by_provider: list[ProviderCost]             # provider_usage agrupado; ordenado por provider, operation
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None

# ---------- 5. jobs: cancelamento ----------
class JobCancelResponse(ApiModel):
    job_id: UUID
    status: Literal[JobStatus.CANCELLED]

# ---------- 6. exports ----------
class ExportKind(StrEnum):
    CONTACTS = "CONTACTS"
    REVIEW_QUEUE = "REVIEW_QUEUE"

class ExportRequest(ApiModel):
    kind: ExportKind
    import_id: UUID | None = None                    # None => todas as importações
    # Os filtros abaixo só valem para CONTACTS; em REVIEW_QUEUE, qualquer um diferente do padrão => 422.
    types: list[ContactType] | None = None           # None => EMAIL e PHONE
    departments: list[Department] | None = None      # None => todos
    min_score: Annotated[int, Field(strict=True, ge=0, le=100)] = 0
    include_invalid: StrictBool = False
    origins: list[ContactOrigin] | None = None       # None => todas (IMPORT, SITE, REGISTRY); lista vazia => 422   (ADR-0005)
    include_personal: StrictBool = True              # False => omite contatos com looks_personal = true            (ADR-0005)

# ---------- 7. supressão ----------
class SuppressionRequest(ApiModel):
    type: ContactType                                # EMAIL | PHONE
    value: Annotated[str, Field(min_length=3, max_length=320)]
    reason: SuppressionReason                        # OPPOSITION | BLOCK

class SuppressionResponse(ApiModel):                 # montada do SuppressionOutcome de add_suppression
    type: ContactType
    status: Literal["SUPPRESSED"]
    already_suppressed: bool                         # not outcome.created
    deleted_contacts: int                            # outcome.contacts_deleted
    deleted_checks: int                              # outcome.checks_deleted
    deleted_evidence: int                            # outcome.evidence_deleted
    redacted_evidence: int                           # outcome.evidence_redacted
```

Formato de erro (todas as respostas 4xx e 5xx, exceto o 503 de `/health`):

```python
class ProblemFieldError(ApiModel):
    loc: list[str | int]           # ex.: ["body", "options", "search_enabled"]
    code: str                      # tipo do erro do Pydantic, ex.: "missing", "extra_forbidden"
    message: str                   # mensagem do Pydantic; nunca o valor recebido

class Problem(ApiModel):
    type: str                      # "urn:leadbr:error:<code>"
    title: str                     # texto fixo por código (tabela da seção 10)
    status: int
    detail: str | None = None      # texto fixo ou código interno; nunca valor de entrada nem texto de exceção
    code: str                      # o error_code (spec 00 §5.1.3); mesmo <code> do type; é o campo que clientes e testes usam
    request_id: str
    errors: list[ProblemFieldError] | None = None    # só em API_VALIDATION_ERROR
```

Exemplo:

```http
HTTP/1.1 409 Conflict
Content-Type: application/problem+json
X-Request-ID: 3f2b8c1e-7a55-4c0e-9a57-0d6c1c2b9e11
Cache-Control: no-store

{"type": "urn:leadbr:error:API_IDEMPOTENCY_KEY_CONFLICT",
 "title": "Chave de idempotência já usada com outro pedido",
 "status": 409, "code": "API_IDEMPOTENCY_KEY_CONFLICT",
 "request_id": "3f2b8c1e-7a55-4c0e-9a57-0d6c1c2b9e11"}
```

### 5.3 Exportação e revisão (chamadas pela API; reutilizáveis pela CLI)

```python
# app/services/export/csv_safety.py
def sanitize_cell(value: str | None, *, e164_phone: bool = False) -> str: ...

# app/services/export/csv_stream.py
async def encode_csv(header: Sequence[str], rows: AsyncIterator[Sequence[str]]) -> AsyncIterator[bytes]: ...

# app/services/export/columns.py
CONTACT_EXPORT_COLUMNS: Final[tuple[str, ...]]

# app/services/export/contacts.py
@dataclass(frozen=True)
class ContactExportFilters:
    import_id: UUID | None = None
    types: frozenset[ContactType] | None = None
    departments: frozenset[Department] | None = None
    min_score: int = 0
    include_invalid: bool = False
    origins: frozenset[ContactOrigin] | None = None   # None => todas as origens
    include_personal: bool = True

@dataclass
class ExportStats:
    rows: int = 0
    excluded: dict[str, int] = field(default_factory=dict)   # motivo -> quantidade

def iter_contact_rows(session_factory: SessionFactory, checker: SuppressionChecker,
                      scorer: Callable[[ContactScoreInput], int], clock: Clock,
                      filters: ContactExportFilters, stats: ExportStats,
                      *, page_size: int) -> AsyncIterator[tuple[str, ...]]: ...

# app/services/review/columns.py
REVIEW_QUEUE_COLUMNS: Final[tuple[str, ...]]
REVIEW_DECISION_REQUIRED_COLUMNS: Final[tuple[str, ...]] = ("company_domain_id", "decisao")
REVIEW_DECISION_OPTIONAL_COLUMNS: Final[tuple[str, ...]] = ("motivo_decisao",)

# app/services/review/queue.py
def iter_review_queue(session_factory: SessionFactory, *, import_id: UUID | None,
                      page_size: int) -> AsyncIterator[tuple[str, ...]]: ...

# app/services/review/decisions.py — caminho fixo da spec 00 (assinatura congelada).
# É o deps.review_applier: a T1 o chama em import_review_decisions (kind=REVIEW_DECISIONS).
async def apply_review_decisions(session: AsyncSession, rows: Sequence[ReviewDecisionRow], *,
                                 now: datetime) -> ReviewDecisionReport: ...
```

`ReviewDecisionRow`, `ReviewRowOutcome` e `ReviewDecisionReport` são tipos da Fase 0 (`app.domain.models`, spec 00 §5.4.1); a T8 não os redefine. Campos reais de `ReviewDecisionRow` (`app/domain/models.py`): `line: int` (`ge=2`; a linha 1 é o cabeçalho), `company_domain_id: str` (texto cru, já aparado), `decision_raw: str` (texto cru da coluna `decisao`, aparado; pode ser vazio) e `note: str | None` (coluna `motivo_decisao` já **sem** o apóstrofo inicial; `None` quando vazia). A T1 corta `note` em 1.000 caracteres ao ler; a T8 recusa acima de 500 (R21). `ReviewDecisionReport` traz as contagens `applied`, `unchanged`, `skipped`, `rejected` e um `ReviewRowOutcome(line, result, reason)` por linha recebida, na mesma ordem; `reason` só existe quando `result = "rejected"` e é um dos códigos `REVIEW_*` de R21. A função **não** abre transação nem confirma: usa a `session` recebida (a transação é de quem chamou, a T1). A T1 só extrai as colunas; a validação de conteúdo é da T8 (R21).

### 5.4 Supressão

```python
# Protocolo da Fase 0 (app.domain.ports; assinatura da spec 00)
class SuppressionChecker(Protocol):
    async def is_suppressed(self, contact_type: ContactType, normalized_value: str) -> bool: ...
    async def filter_suppressed(
        self, items: Sequence[tuple[ContactType, str]]
    ) -> set[tuple[ContactType, str]]: ...     # devolve o subconjunto suprimido, pelos mesmos pares

# app/services/compliance/checker.py
class PostgresSuppressionChecker:            # implementa SuppressionChecker
    def __init__(self, session_factory: async_sessionmaker[AsyncSession], *, pepper: bytes) -> None: ...

# app/services/compliance/suppression.py
# caminho fixo da spec 00 (assinatura congelada)
def build_suppression_checker(settings: Settings, *,
                              session_factory: async_sessionmaker[AsyncSession]) -> SuppressionChecker: ...
    # return PostgresSuppressionChecker(session_factory, pepper=settings.pepper)

class InvalidContactValue(ValueError): ...   # mensagem fixa, sem o valor

async def suppress_contact(deps: Deps, *, contact_type: ContactType, raw_value: str,
                           reason: SuppressionReason) -> SuppressionOutcome: ...
    # SuppressionOutcome é o de app.repositories.types; levanta InvalidContactValue (valor não normalizável)
```

O verificador recebe o **valor normalizado** (pelo normalizador compartilhado do tipo) e calcula o hash por dentro, com `value_hash(valor, pepper)`. Quem chama nunca calcula hash. O valor só existe em memória durante a chamada: o verificador não o grava nem o loga.

Quem usa o `SuppressionChecker`:

| Consumidor | Momento | Efeito quando suprimido |
|---|---|---|
| T1 (importação da lista do RadarLead) | Antes de gravar contato da lista, de origem `REGISTRY` (e-mail, telefone, telefone 2) ou `IMPORT` (WhatsApp) — ADR-0008 | Não grava; conta no log da importação (spec 01) |
| T4 (crawl e extração) | Antes de gravar contato de site | Não grava; soma o contador `contacts.suppressed`; não guarda evidência do contato |
| T6 (validação) | Antes da verificação paga | Não chama o provedor; não grava `contact_checks` |
| T8 (exportação) | Por página, antes de emitir linhas | Linha omitida; conta `excluded["suppressed"]` |

## 6. Regras de negócio

### API

**R1 — Autenticação.** Toda rota exceto `GET /health` exige o cabeçalho `X-API-Key`. A comparação é `hmac.compare_digest(sha256(recebida), sha256(configurada))` sobre bytes UTF-8, para não depender do comprimento. Chave ausente, vazia, errada, com prefixo certo ou com caixa diferente devolvem o **mesmo** 401 (`API_UNAUTHORIZED`), com corpo idêntico exceto `request_id`. A chave configurada é `deps.settings.api_key.get_secret_value()`. Se estiver vazia (só possível fora de produção: em produção `Settings` recusa a subida com `CONFIG_MISSING_SECRET`), toda requisição autenticada é recusada com 401 (falha fechada). A chave nunca é logada, nem mascarada. A autenticação roda antes da validação do corpo e antes de qualquer leitura de upload. Falha gera o evento de log `api.auth_failed` com `request_id`, método e rota.

**R2 — Erro padronizado.** Todo erro é `Problem` com `Content-Type: application/problem+json` (RFC 9457). Inclui os erros do framework (404 de rota, 405, 422 de validação, 413) e exceções não tratadas (500). Nenhum problema contém valor recebido do cliente, texto de exceção, SQL, caminho de arquivo ou nome de host. Erros de validação do Pydantic são convertidos descartando `input`, `ctx` e `url`. O `title` e o `detail` vêm da tabela da seção 10. `ApiError` é subclasse de `PermanentError` e carrega o `error_code` (`API_*`) e o status HTTP. Um `AppError` de outra trilha que chegue à rota sem tratamento específico vira 500 `API_INTERNAL_ERROR` (o `error_code` dele vai só para o log), exceto os casos nomeados em R4 e R7.

**R3 — Health.** `GET /health` não exige chave. Executa `SELECT 1` com timeout de 2 segundos. Sucesso: 200 `{"status":"ok","database":"ok"}`. Falha ou timeout: 503 `{"status":"degraded","database":"error"}` (os mesmos corpos do stub da spec 00 §5.9). Nenhum outro campo (sem versão, sem nome de host, sem mensagem do erro).

**R4 — Upload.** `POST /imports` aceita só `multipart/form-data` (outro tipo: 415) com exatamente um `file` e um `kind`.

1. Se `Content-Length` existe e passa de `MAX_UPLOAD_BYTES` + 4096 (folga do envelope multipart), responder 413 sem ler o corpo.
2. Ler o arquivo em blocos de 64 KiB contando bytes; ao passar de `MAX_UPLOAD_BYTES`, parar e responder 413. O importador não é chamado.
3. O nome do arquivo é tratado nesta ordem, **antes** de ser passado ao importador (D8-5): (a) reduzido ao nome-base (corta tudo até a última `/` ou `\`); (b) **mascarado** com `mask_text` de `app.core.logging` (padrões de e-mail, telefone e CPF; a T8 não escreve regex própria); (c) caracteres fora de `[A-Za-z0-9._-]` trocados por `_` (inclusive os `*` e `@` que a máscara deixa); (d) truncado em 100 caracteres; (e) nome vazio vira `upload.csv`. O resultado é o `filename` passado à T1, gravado em `imports.filename` e devolvido em `ImportResponse`; o nome original **nunca** é gravado nem logado. O nome de campanha do ADR-0009 (`campanha-<slug>-<UF>-<AAAAMMDD>.csv`) tem de passar **intacto** pelos cinco passos (caso de teste obrigatório, seção 8); se `mask_text` alterar esse nome, pare e abra pedido, não contorne. Limitação registrada: o caminho da CLI não passa pela T8 e só recebe o `_safe_filename` da T1 (255 caracteres, espaços aceitos, sem máscara).
4. A T8 não interpreta o conteúdo. Conforme o `kind`, chama `services.import_companies(deps, stream=..., filename=...)` (`COMPANIES`) ou `services.import_review_decisions(deps, stream=..., filename=...)` (`REVIEW_DECISIONS`) e recebe um `ImportSummary` (`import_id`, `row_count`, `accepted_count`, `rejected_count`, `already_imported`). Os demais campos de `ImportResponse` (`kind`, `status`, `filename`, `sha256`, `rejected_report`, `created_at`) são lidos da linha de `imports` com `get_import(session, summary.import_id)`. Resposta 201.
5. Defeito do arquivo inteiro: a T1 levanta `AppError` com código de prefixo `IMPORT_` (por exemplo `IMPORT_ENCODING_INVALID`, `IMPORT_MISSING_REQUIRED_COLUMN`, `IMPORT_TOO_MANY_ROWS`; lista na spec 01 R15). A rota devolve 422 com `code` igual a esse código, `title` "Arquivo CSV ilegível" e sem `detail`. Qualquer outro `AppError` vindo do importador segue R2 (500). Com a **T1 real**, o defeito de arquivo **cria (ou mantém) uma linha em `imports` com `status = FAILED`**, confirmada em transação própria antes de a exceção subir (`app/services/ingestion/runner.py`); a T8 não a apaga nem a devolve. O passo "nenhuma linha foi criada na tabela imports" dos cenários `@R4` vale só porque eles usam o **importador fake** (que levanta sem gravar) ou porque o importador nem é chamado (413/415/422 de formulário); não escreva teste que espere isso com o importador real.
   `already_imported=true` só existe para `kind=COMPANIES` (reenvio do mesmo arquivo, pelo SHA-256). A importação de `REVIEW_DECISIONS` sempre reabre o registro e reaplica as decisões (`reprocess=True` na T1): devolve `already_imported=false`, e a idempotência vem das linhas `unchanged` (R22).
6. `rejected_report` leva só `line` e `reason` (os códigos gravados pela T1; `line = 0` é erro do arquivo inteiro numa importação `FAILED`); a resposta corta em 1000 itens e marca `rejected_report_truncated` (também verdadeiro quando `rejected_count` é maior que o número de itens gravados, pois `imports` guarda no máximo `REJECTED_REPORT_MAX_ENTRIES`).
7. O arquivo bruto não é guardado: o temporário do upload é fechado e apagado ao fim da requisição, inclusive em erro.
8. **Carga do cadastro automática na importação (decisão do dono, 2026-12-23).** Motivo: a lista chegava do RadarLead pela API e o RadarLead já cria o job logo depois do envio, mas a etapa `REGISTRY` falhava com `REGISTRY_SNAPSHOT_MISSING` (100 de 100 na campanha de restaurantes de 2026-12-23) até alguém rodar `registry load` à mão com o mesmo CSV. Agora, quando `kind=COMPANIES` e a importação termina `COMPLETED` (inclusive `already_imported=true`), a rota volta o upload ao início e chama `services.after_companies_import(deps, import_id=..., stream=...)`, **antes** de responder e de fechar o temporário (item 7); assim o job que o cliente cria depois já encontra o cadastro. A implementação real (`app/api/post_import.py`, devolve `PostImportResult(registry_loaded: bool)`): (a) copia o fluxo para um arquivo `lista.csv` num diretório temporário próprio (`tempfile.TemporaryDirectory`, apagado em `finally`); (b) chama `load_registry(deps, directory=<dir>, snapshot=<AAAA-MM do deps.clock.now() em UTC>)` da T2, que só reconhece a lista do RadarLead pelo cabeçalho e ignora qualquer outro CSV; `registry_loaded` é verdadeiro quando a carga leu ao menos um arquivo de lista (`files_read >= 1`). A pós-importação **não cria job**: quem cria é o cliente (o RadarLead já faz isso), e um job automático daria dois jobs por campanha. (c) Qualquer exceção na pós-importação **não** muda o resultado da importação: a rota responde 201 normalmente com `registry_loaded=false` e registra `import.post_import_failed` com `import_id` e a exceção em `exc_info`: o `JsonFormatter` grava `exc_type` e, para `AppError`, `error_code`, nunca a mensagem nem o traceback (que podem trazer dado do arquivo). `ImportResponse` ganha `registry_loaded: bool` (campo novo, compatível com clientes antigos); `REVIEW_DECISIONS`, importação `FAILED` e falha da pós-importação devolvem `false`. Evento de sucesso: `import.post_import` com `import_id` e `registry_loaded`. A CLI (`import-companies`) não muda: lá a carga continua manual (`registry load`).

O processamento do upload é síncrono (o limite de tamanho mantém a requisição curta). Lotes maiores entram pela CLI (README §10).

**R5 — Criação de job.** `POST /jobs` com `estimate_only=false`:

1. Valida o corpo (`JobCreateRequest`, sem campos extras, booleanos estritos, dinheiro como texto com até 2 casas e no máximo `"999999.99"`; `budget_usd` acima do teto → 422 `API_VALIDATION_ERROR` com `loc = ["body","budget_usd"]`, nunca erro 500 do banco — D8-3).
2. `import_id` inexistente: 404 `API_IMPORT_NOT_FOUND`. Importação que não é `kind=COMPANIES` ou não está concluída: 409 `API_IMPORT_NOT_READY`.
3. `budget_usd` ausente vira `JOB_DEFAULT_BUDGET_USD`. `max_companies` ausente significa o lote inteiro.
4. Grava o job em `QUEUED` com `create_job(session, JobCreate(import_id=..., options=JobOptions(...), budget_usd=..., max_companies=..., idempotency_key=...), now=deps.clock.now())`, que devolve `(job_id, criado)` (R6), e responde **202** com `JobAcceptedResponse` e `Location: /api/v1/jobs/{job_id}`.
5. A requisição não semeia itens, não chama provedor e não espera o worker. Orçamento zero com opção paga ligada é aceito (o job pausará em `PAUSED_BUDGET`).
6. A API não aplica `MAX_CONCURRENT_JOBS`: o job fica em `QUEUED` até o worker (T7) pegá-lo.

**R6 — Idempotência.** `Idempotency-Key` é obrigatório quando `estimate_only=false` (ausente: 400 `API_IDEMPOTENCY_KEY_REQUIRED`). Formato: `^[A-Za-z0-9_.:-]{1,128}$` (fora disso: 400 `API_IDEMPOTENCY_KEY_INVALID`). A impressão digital do pedido são os campos `import_id`, `max_companies`, `budget_usd` (já com o padrão aplicado) e `options`, comparados com as colunas do job existente.

| Situação | Resposta |
|---|---|
| Chave nova | 202, job criado |
| Chave existente, mesma impressão digital | 202, mesmo `job_id`, `status` atual, cabeçalho `Idempotent-Replay: true`; nada é gravado |
| Chave existente, impressão digital diferente | 409 `API_IDEMPOTENCY_KEY_CONFLICT`; nada é gravado |
| Corrida (duas requisições simultâneas com chave nova) | `create_job` resolve pelo `UNIQUE` de `jobs(idempotency_key)`: a que perde recebe `criado = False` e segue a linha 2 ou 3 |

A rota **não** consulta a chave antes: chama `create_job` direto. Com `criado = True` é a linha 1. Com `criado = False`, lê o job com `get_job(session, job_id)` e compara a impressão digital para escolher entre as linhas 2 e 3. A chave vale para sempre (não expira). A validação do corpo roda antes de `create_job`.

**R7 — Estimativa.** Com `estimate_only=true`: valida como em R5 (itens 1 a 3), chama `services.estimate_job(deps, import_id=..., max_companies=..., options=JobOptions(...))` da T7 e responde **200** com `JobEstimateResponse`. Não exige nem lê `Idempotency-Key`. Não grava `jobs`, `job_items` nem `provider_usage`, e não chama provedor. Custos saem como texto com duas casas; `total` é a soma das três parcelas. `TariffNotFoundError` (`app.core.errors`) vira 503 `API_ESTIMATE_UNAVAILABLE` (configuração de tarifas incompleta), sem detalhe.

**R8 — Progresso.** `GET /jobs/{id}` devolve `JobStatusResponse`. `progress` tem sempre as 6 etapas (`REGISTRY`, `DOMAIN_FREE`, `DOMAIN_PAID`, `CONTACTS`, `VALIDATE_FREE`, `VALIDATE_PAID`) e, em cada uma, todos os valores de `JobItemStatus` (zero quando não há item), inclusive `WAITING_BUDGET` (item pago sem saldo; ADR-0003, D04), a partir de `job_items.count_items_by_step_status(session, job_id) -> dict[tuple[Step, JobItemStatus], int]` do repositório da Fase 0 (a T8 **não** escreve SQL próprio para essa contagem; só preenche com zero os pares ausentes). `cost_by_provider` vem de `provider_usage` agrupado por `provider, operation`. `reserved_usd`, `spent_usd` e os custos de `cost_by_provider` saem como `UsdAmount` (2 a 6 casas, sem arredondar: `"0.50"`, `"0.0039"`); `budget_usd` sai com 2 casas (D8-3). `counters` é `jobs.counters` sem transformação. Job inexistente: 404 `API_JOB_NOT_FOUND`. São no máximo 3 consultas de leitura, sem bloqueio.

**R9 — Cancelamento.** `POST /jobs/{id}/cancel`:

| Estado atual | Resposta | Efeito |
|---|---|---|
| `QUEUED`, `RUNNING`, `PAUSED_BUDGET` | 200, `CANCELLED` | `cancel_job` da T7 (transição atômica). O worker deixa de reservar itens; itens em execução terminam |
| `CANCELLED` | 200, `CANCELLED` | Nenhum |
| `COMPLETED`, `COMPLETED_WITH_ERRORS`, `FAILED` | 409 `API_JOB_NOT_CANCELLABLE` | Nenhum |
| Inexistente | 404 `API_JOB_NOT_FOUND` | Nenhum |

A rota chama `services.cancel_job(deps, job_id)`; se devolver `False`, lê o job com `get_job` para escolher entre 404 (não existe), 200 (já `CANCELLED`) e 409 (encerrado de outra forma). A T8 não escreve em `jobs.status`. O 200 para job já `CANCELLED` (cancelamento idempotente) é decisão do dono (ADR-0004, V05) e é também o texto da spec 00 §5.9; 409 vale só para os demais estados terminais.

**R10 — OpenAPI e segredos em produção (regra da Fase 0; a T8 só confere).** Quem desliga a documentação é `create_app` (spec 00 §5.10): com `app_env = "production"`, `docs_url` e `openapi_url` são `None`; `redoc_url` é `None` sempre. Quem recusa segredo ausente é o validador de `Settings` (spec 00 §5.1.1): em produção, `api_key`, `suppression_pepper` ou `crawler_user_agent` vazios levantam `ConfigError` com `CONFIG_MISSING_SECRET`, sem conter valor. **Já existe no código congelado** (`app/core/settings.py`; ADR-0006, P6): pepper com menos de 32 bytes (`MIN_PEPPER_BYTES`) ou igual ao de desenvolvimento → `CONFIG_WEAK_SECRET`; `CRAWLER_USER_AGENT` obrigatório em produção. **Falta só** o tamanho mínimo de `API_KEY` em produção: pedido `docs/pedidos/f0-002-api-key-minimo.md` (P8-1, aprovado em 2026-12-22, em implementação por outro agente): `API_KEY` com menos de 32 bytes em produção → `CONFIG_WEAK_SECRET`. A T8 não tem código para nada disso; os dois cenários `@R10` são testes de integração da trilha contra `create_app` e `Settings`. Os passos `@R10` precisam montar uma configuração de produção **válida** no que o cenário não está testando: `API_KEY` e `SUPPRESSION_PEPPER` com 32 bytes ou mais (os valores do cenário, `chave-de-teste-0123456789abcdef0123` e `pepper-de-teste-0123456789abcdef0123`, têm 35 e 36), pepper diferente do de desenvolvimento, e `CRAWLER_USER_AGENT` preenchido (por exemplo `LeadBR-teste/1.0 (+https://empresa.example/bot)`); sem isso a aplicação de produção do cenário de OpenAPI nem sobe.

**R11 — Limites e cabeçalhos.** Corpo JSON acima de `MAX_JSON_BODY_BYTES` (65.536): 413 antes de interpretar. `X-Request-ID` recebido é aceito só se casar com `^[A-Za-z0-9-]{8,64}$`; senão o servidor gera um UUID4. O valor volta no cabeçalho `X-Request-ID` e em `Problem.request_id`. Toda resposta leva `Cache-Control: no-store` e `X-Content-Type-Options: nosniff`.

### Exportação

**R12 — Streaming.** `POST /exports` valida tudo (corpo, existência de `import_id`) antes do primeiro byte; depois disso o status já é 200. A resposta é `StreamingResponse` com `Content-Type: text/csv; charset=utf-8`, `Content-Disposition: attachment; filename="contacts-<AAAAMMDDTHHMMSSZ>.csv"` (ou `review-queue-…`), sem `Content-Length`. A primeira linha é sempre o cabeçalho, mesmo sem dados. As linhas são lidas em páginas de `EXPORT_PAGE_SIZE` empresas (constante da spec 00, 500; o parâmetro `page_size` das funções de 5.3 aceita de 1 a 1000 e existe para os testes) por paginação de chave (`cnpj` maior que o último), cada página em transação curta e só de leitura; nunca se carrega o resultado inteiro em memória. Se ocorrer erro depois do primeiro byte, o gerador registra `export.failed` e relança a exceção para a conexão ser encerrada sem o bloco final; o cliente detecta o arquivo truncado. Nenhuma linha "de erro" é escrita dentro do CSV.

**R13 — Quais contatos saem.** Uma linha por par (empresa, contato). Para cada empresa com `eligibility = ELIGIBLE` (e, se informado, do `import_id`):

- contatos **da empresa** (`contacts.company_id = empresa`), todos gravados pela T1 na importação (`app/services/ingestion/companies.py`): origem `REGISTRY` (e-mail, telefone e telefone 2 da lista do RadarLead; ADR-0008) e origem `IMPORT` (WhatsApp da lista do RadarLead, e o e-mail e o telefone do arquivo no formato próprio do README §6.1). Nenhum é gravado pela T2;
- contatos **dos domínios** com `company_domains.status = CONFIRMED` para a empresa (`contacts.domain_id`, origem `SITE`), desde que `domains.is_shared` seja falso.

As três origens saem por padrão, inclusive os contatos com `looks_personal = true` e com `deobfuscated = true` (ADR-0005). Quem restringe é o operador, com dois filtros opcionais de `ExportRequest`:

| Filtro | Padrão | Efeito |
|---|---|---|
| `origins` | `None` (todas) | Só entram contatos cuja `contacts.origin` está na lista. Lista vazia: 422 |
| `include_personal` | `true` | Com `false`, ficam fora os contatos com `contacts.looks_personal = true`, de qualquer origem |

Os dois filtros são condições da **consulta** (como o `import_id`), aplicadas ao contato armazenado **antes** da deduplicação abaixo, e não somam em `ExportStats.excluded`. Consequência: com `origins = ["REGISTRY"]`, um valor que existe como `REGISTRY` e como `SITE` sai pela linha `REGISTRY`. Não há filtro para `deobfuscated`: a coluna existe para o operador filtrar na planilha.

Regras complementares:

| Caso | Tratamento | Motivo em `ExportStats.excluded` |
|---|---|---|
| Vínculo `CANDIDATE`, `REVIEW_REQUIRED` ou `REJECTED` | Contatos do domínio não saem | (fora da consulta) |
| Empresa `INELIGIBLE` (não ativa), `NOT_IN_REGISTRY` (ausente do cadastro carregado; ADR-0003, D02) ou `PENDING` (ainda não cruzada com a Receita) | Não sai | (fora da consulta) |
| Domínio compartilhado com vínculo `CONFIRMED` (defesa em profundidade) | Não sai | `shared_domain` |
| Mesmo `(tipo, valor)` como contato da empresa (`IMPORT` ou `REGISTRY`) e como `SITE` para a mesma empresa | Uma linha, a de `SITE` (é a que tem evidência de página) | `duplicate` |
| Mesmo `(tipo, valor)` chegando duas vezes para a mesma empresa (por exemplo, o mesmo número como telefone e como WhatsApp na lista) | Não chega duplicado: `contacts` tem uma linha por `(company_id, type, normalized_value)` (índice único da spec 00 §5.6). No conflito, `upsert_contact` **não troca `origin`**: vale a da primeira gravação (`app/repositories/contacts.py`), e é ela que sai na coluna `origin` | — |
| Mesmo `(tipo, valor)` em dois domínios confirmados da mesma empresa | Uma linha, a do domínio de menor `fqdn` | `duplicate` |
| Mesmo contato de domínio para N empresas com vínculo confirmado | N linhas, uma por empresa | — |

**R14 — O que nunca sai (hipóteses).**

- Contato sem registro em `contacts`: a exportação não gera, completa nem deriva endereços (nenhum `rh@`, `ti@`, `contato@` construído; o domínio do e-mail do cadastro, sozinho, não vira endereço).
- Contato de origem `SITE` sem `evidence_id`, ou cuja evidência não tem `source_url`: é hipótese, excluído, motivo `missing_evidence`.
- **Evidência suprimida por causa de outro contato (D8-4).** Depois de uma supressão, a evidência que este contato compartilha com o contato suprimido pode ficar com `source_url = "about:suprimido"` e `excerpt = "[suprimido]"` (constantes `REDACTED_URL` e `REDACTED` de `app.repositories.suppression`; importe-as, não repita os literais). Isso **conta como evidência existente**: o contato **não** é hipótese, **não** é excluído por `missing_evidence`, continua na exportação e `has_evidence` continua verdadeiro (R17). Só o que foi suprimido não é emitido: `url_evidencia` (coluna 14) sai **vazia** quando `source_url == REDACTED_URL`; `evidencia_em` e as demais colunas saem normalmente. A exportação de contatos nunca emite o texto `about:suprimido` nem `[suprimido]`.
- Contatos de origem `IMPORT` e `REGISTRY` não têm evidência de página e **saem sem ela** (colunas 11 a 15 vazias): a origem deles é a lista importada (ADR-0008), e é isso que a coluna `origin` diz.

**Dependência da etapa `REGISTRY` (D8-6).** Só exporta empresa `ELIGIBLE` (R13), e quem marca `ELIGIBLE` é a etapa `REGISTRY` de um job. A T2 reduzida ainda não existe (ADR-0008, D8, aguarda resposta externa); no piloto quem marca é o stub da Fase 0 (`PassThroughHandler` de `REGISTRY`). Consequência aceita pelo dono: **nada é exportado de um lote antes de um job passar pela etapa `REGISTRY`**; a T8 não exporta empresa `PENDING` e não tem código para contornar isso.

Retirado pelo ADR-0005 (não implemente): a lista de permissão de origens `{IMPORT, SITE}`, o motivo de exclusão `origin_not_allowed` e a proibição de exportar dado do cadastro da Receita. Todo valor de `ContactOrigin` (`IMPORT`, `SITE`, `REGISTRY`) é exportável. A exportação continua lendo contatos **só** da tabela `contacts`: quem transforma dado da Receita em contato é a T2, na carga; a T8 não lê `registry_records`.

**R15 — Supressão e validade técnica na exportação.**

- A cada página, os pares `(tipo, valor normalizado)` das linhas candidatas passam por **uma** chamada a `deps.suppression.filter_suppressed(items)`; os pares devolvidos são omitidos (motivo `suppressed`), mesmo que ainda existam em `contacts`. Vale para **qualquer origem** (`IMPORT`, `SITE`, `REGISTRY`) e qualquer marcação (`looks_personal`, `deobfuscated`): a supressão é por valor, não por origem (ADR-0005, "Mantidas").
- Se a consulta de supressão falhar, a exportação é interrompida (R12). Nunca se exporta sem ter consultado.
- Com `include_invalid=false` (padrão) ficam fora: e-mails `SYNTAX_INVALID`, `DOMAIN_INVALID`, `UNDELIVERABLE` e telefones `INVALID` (motivo `invalid`). `CATCH_ALL`, `UNKNOWN`, `TEMPORARY_ERROR`, `NOT_CHECKED`, `DELIVERABLE` e `FORMAT_VALID` saem, com o status na coluna. `include_invalid=true` inclui os inválidos, também com o status.
- Contato sem linha em `contact_checks` sai com `status_validacao = NOT_CHECKED` (e-mail) ou `UNKNOWN` (telefone) e `verificado_em` vazio.

**R16 — Colunas e formato do CSV de contatos.** UTF-8 sem BOM, separador vírgula, todas as células entre aspas duplas (aspas internas dobradas), fim de linha CRLF. Ordem das linhas: `cnpj`, `tipo_contato`, `valor` (ordenação binária), determinística: duas exportações sem mudança no banco são idênticas byte a byte.

| # | Coluna | Fonte | Formato |
|---|---|---|---|
| 1 | `cnpj` | `companies.cnpj` | 14 caracteres, texto |
| 2 | `razao_social` | `companies.legal_name` | texto |
| 3 | `nome_fantasia` | `companies.trade_name` | texto ou vazio |
| 4 | `cidade` | `companies.city` | texto ou vazio |
| 5 | `uf` | `companies.state` | 2 letras ou vazio |
| 6 | `tipo_contato` | `contacts.type` | `EMAIL` ou `PHONE` |
| 7 | `valor` | `contacts.normalized_value` | e-mail normalizado ou E.164 |
| 8 | `departamento` | `contacts.department` | código do README §6.6 |
| 9 | `confianca_departamento` | `contacts.department_confidence` | `0.00` a `1.00`; vazio se nulo |
| 10 | `origin` | `contacts.origin` | `IMPORT`, `SITE` ou `REGISTRY` (nunca vazio) |
| 11 | `dominio` | `domains.fqdn` do contato | vazio para `IMPORT` e `REGISTRY` |
| 12 | `vinculo_origem` | `company_domains.source` | vazio para `IMPORT` e `REGISTRY` |
| 13 | `vinculo_herdado` | `company_domains.inherited` | `true`, `false`; vazio para `IMPORT` e `REGISTRY` |
| 14 | `url_evidencia` | `evidence.source_url` | vazio para `IMPORT` e `REGISTRY`; vazio também quando o valor é `about:suprimido` (D8-4, R14) |
| 15 | `evidencia_em` | `evidence.captured_at` | ISO 8601 UTC; vazio para `IMPORT` e `REGISTRY` |
| 16 | `status_validacao` | `contact_checks.status` | estado do README §6.7 ou §6.8 |
| 17 | `tipo_linha` | `contact_checks.line_type` | só telefone; senão vazio |
| 18 | `verificado_em` | `contact_checks.checked_at` | ISO 8601 UTC ou vazio |
| 19 | `score` | R17 | inteiro 0 a 100 |
| 20 | `primeira_vez_em` | `contacts.first_seen_at` | ISO 8601 UTC |
| 21 | `ultima_vez_em` | `contacts.last_seen_at` | ISO 8601 UTC |
| 22 | `looks_personal` | `contacts.looks_personal` | `true` ou `false` (nunca vazio) |
| 23 | `deobfuscated` | `contacts.deobfuscated` | `true` ou `false` (nunca vazio) |

São 23 colunas. As três do ADR-0005 levam o nome do campo de `contacts`, em inglês: `origin` (coluna 10, que antes se chamava `origem`; não existem as duas), `looks_personal` e `deobfuscated` (acrescentadas ao fim, para não deslocar as demais). `looks_personal = true` diz que o endereço tem cara de pessoa física; `deobfuscated = true` diz que o endereço estava ofuscado na página e foi reconstruído pela extração. As duas são marcações gravadas pela T4 (spec 04); a T8 só copia.

Não existe coluna que afirme linha ativa, titularidade, WhatsApp, consentimento ou probabilidade.

**R17 — Score.** O valor da coluna `score` é o retorno de `services.score_contact(ContactScoreInput)` (T5; `app.services.scoring.score.score_contact`), chamado uma vez por linha emitida. A T8 monta o `ContactScoreInput` (tipo da spec 00) assim:

| Campo | Valor |
|---|---|
| `contact_type` | `contacts.type` |
| `origin` | `contacts.origin` |
| `has_evidence` | `contacts.evidence_id` não nulo (verdadeiro também quando a evidência foi redigida para `about:suprimido`; D8-4) |
| `suppressed` | `False` (linha suprimida já saiu em R15 e não chega ao score) |
| `identity_basis` | tabela abaixo |
| `published_on_company_domain` | origem `SITE` **e** (telefone, **ou** e-mail cujo `registrable_domain(email_domain(valor))` é igual ao `domains.registrable_domain` do domínio dono do contato); `False` para origem `IMPORT` e para origem `REGISTRY` |
| `check_status`, `check_expires_at` | `contact_checks.status` e `expires_at` (nulos se não há linha) |
| `now` | `deps.clock.now()`, o mesmo valor para toda a exportação |
| `department`, `department_confidence` | de `contacts`; confiança nula vira `0.0` |
| `looks_personal`, `deobfuscated` | `contacts.looks_personal` e `contacts.deobfuscated`, sem transformação (os campos **existem** em `ContactScoreInput`, `app/domain/models.py`; a T8 sempre os passa) |

`identity_basis` (enum `IdentityBasis`) segue a tabela da spec 00 §5.4.11, primeira linha que casar. "Vínculo" é o `company_domains` `CONFIRMED` entre a empresa da linha e o domínio dono do contato; "evidências do vínculo" são as ligadas por `company_domain_evidence`. Havendo dois vínculos `CONFIRMED` para o mesmo domínio (tipos `WEBSITE` e `EMAIL`), vale o de base mais forte (ordem dos membros do enum).

| # | Condição | `identity_basis` |
|---|---|---|
| 1 | `contacts.origin = IMPORT` | `IMPORTED` |
| 1b | `contacts.origin = REGISTRY` (contato da empresa, sem vínculo de domínio; ADR-0005) | `IMPORTED` (é a linha 1a da spec 00 §5.4.11; provisório) |
| 2 | vínculo com `decided_by = HUMAN` | `HUMAN_REVIEW` |
| 3 | vínculo com `inherited = true`, ou evidência do vínculo de tipo `CNPJ_SAME_ROOT` e nenhuma `CNPJ_EXACT` | `CNPJ_ROOT` |
| 4 | evidência do vínculo de tipo `CNPJ_EXACT` | `CNPJ_EXACT` |
| 5 | vínculo com `decided_by = LLM` | `LLM_CORROBORATED` |
| 6 | vínculo com `decided_by = RULE` (sem evidência de CNPJ) | `TWO_SIGNALS` |
| 7 | nenhum vínculo `CONFIRMED` (não deveria chegar aqui) | `NONE` |

Quem diferencia `REGISTRY` de `IMPORT` no score é o campo `origin` do `ContactScoreInput` (o score pontua por origem, spec 05; ADR-0005), não o `identity_basis`. `ContactScoreInput` já tem `looks_personal` e `deobfuscated`: a T8 os preenche com os valores de `contacts` (tabela acima).

Os tipos de evidência do vínculo entram na consulta da página (uma agregação por `company_domain_id`), não em consulta por linha. A T8 não reimplementa pesos nem ajusta o resultado. `min_score` filtra depois do cálculo (motivo `below_min_score`). O score não reverte nenhuma exclusão de R13 a R15: a ordem é elegibilidade, supressão, validade, score.

**R18 — Formula injection.** Toda célula de texto dos dois CSVs passa por `sanitize_cell`, nesta ordem:

1. `None` vira texto vazio.
2. Remover caracteres de controle C0 e C1, exceto tabulação, CR e LF.
3. Marcar como perigosa se o primeiro caractere, **ou** o primeiro caractere depois de espaços, tabulações, CR e LF iniciais, estiver em `=`, `+`, `-`, `@`, tabulação, CR, ou nas variantes de largura total `＝`, `＋`, `－`, `＠`.
4. Trocar cada sequência de tabulação, CR e LF (em qualquer posição) por um espaço.
5. Se marcada, prefixar com apóstrofo (`'`).

Exceção única: a coluna `valor` quando `tipo_contato = PHONE` e o texto casa com `^\+[1-9][0-9]{7,14}$` (`e164_phone=True`) não recebe prefixo. Colunas geradas pelo sistema (datas, enums, booleanos, score, UUID) passam pela mesma função; por construção nunca são marcadas. A separação de colunas é garantida pelas aspas (R16), não pela sanitização.

(ADR-0007, P1) **Campo `reasons` na fila de revisão.** `company_domains.reasons` deixou de ser só código curto: o autor `HUMAN` grava texto livre (até 500 caracteres por item, sem controle, spec 00 §5.7), como o `manual_note: <texto>` de R22, e outro chamador futuro poderia gravar um item que começa por `=`, `+`, `-` ou `@`, ou que tem `|`, `;` e aspas. Por isso a coluna `motivos` (R20) é sanitizada **por item** com `sanitize_cell` antes de unir com `; ` e a célula inteira passa de novo pela função; sozinha, a sanitização da célula só protegeria o primeiro item. Teste em seção 8, `test_csv_safety.py`: lista `["name_match", "=cmd|' /C calc'!A0"]` → célula `name_match; '=cmd|' /C calc'!A0`.

**R19 — Logs da exportação.** A exportação registra `export.started` (tipo, filtros, `request_id`) e `export.completed` (`rows`, `excluded` por motivo, duração) ou `export.failed`. Nenhum log contém valor de contato, razão social, URL de evidência ou trecho. Quando for inevitável referenciar um contato (depuração), usar `mask()`.

### Revisão manual

**R20 — Fila de revisão.** `kind=REVIEW_QUEUE` exporta uma linha por `company_domains.status = REVIEW_REQUIRED` (filtrável por `import_id`), mesma codificação de R16, ordenada por `cnpj`, `dominio`, `company_domain_id`. Não inclui contatos. Por página lida, a T8 extrai e-mails e telefones da URL e do trecho de cada evidência (regex local conservadora, URL também decodificada), normaliza com `normalize_email` e `normalize_phone_br` e consulta o verificador de supressão **uma vez** (`filter_suppressed`). URL ou trecho que contenha valor suprimido sai vazio (não mascarado; a URL sai da lista como a redigida e não conta para o limite de três). Falha do verificador derruba a exportação, como na de contatos (R15): nenhuma linha parcial, nenhum valor no log. Antes só a evidência de contato apagado era redigida (R24); o valor que aparecia só na URL ou no trecho saía em claro (alterado com aprovação do dono em 2026-12-22).

| # | Coluna | Fonte |
|---|---|---|
| 1 | `company_domain_id` | `company_domains.id` |
| 2 | `cnpj` | `companies.cnpj` |
| 3 | `razao_social` | `companies.legal_name` |
| 4 | `nome_fantasia` | `companies.trade_name` |
| 5 | `cidade` | `companies.city` |
| 6 | `uf` | `companies.state` |
| 7 | `dominio` | `domains.fqdn` |
| 8 | `tipo_vinculo` | `company_domains.kind` |
| 9 | `vinculo_origem` | `company_domains.source` |
| 10 | `decidido_por` | `company_domains.decided_by` |
| 11 | `confianca` | `company_domains.confidence` (`0.00` a `1.00` ou vazio) |
| 12 | `motivos` | `company_domains.reasons`, unidos por `; ` (ADR-0007: cada item passa por `sanitize_cell` **antes** da junção e a célula inteira passa de novo por ela; o item `manual_note: …` é texto livre de um revisor, tratado como entrada não confiável) |
| 13 | `urls_evidencia` | até 3 `evidence.source_url` do vínculo, mais recentes primeiro, unidas por ` \| `. URL igual a `about:suprimido` (`REDACTED_URL`) **não entra** na lista nem conta para o limite de 3 (D8-4) |
| 14 | `trecho_evidencia` | `excerpt` da evidência mais recente, cortado em 200 caracteres. Trecho igual a `[suprimido]` (`REDACTED`) sai **vazio** (D8-4) |
| 15 | `dominio_compartilhado` | `domains.is_shared` (`true`, `false`) |
| 16 | `versao_regra` | `company_domains.rule_version` |
| 17 | `verificado_em` | `company_domains.checked_at` |
| 18 | `decisao` | sempre vazio na exportação |
| 19 | `motivo_decisao` | sempre vazio na exportação |

**R21 — Contrato do CSV de decisões (compartilhado com a T1).** O arquivo de decisões é a própria fila exportada com as duas últimas colunas preenchidas, ou qualquer CSV com as colunas obrigatórias.

- Codificação: UTF-8, com ou sem BOM; separador vírgula ou ponto e vírgula (detectado pelo cabeçalho); aspas duplas opcionais; CRLF ou LF. Planilhas regravam o arquivo, por isso a leitura é tolerante.
- Colunas obrigatórias: `company_domain_id`, `decisao`. Opcional: `motivo_decisao`. Qualquer outra coluna é ignorada. Cabeçalho sem as obrigatórias: a T1 levanta `AppError` com `IMPORT_MISSING_REQUIRED_COLUMN` (erro do arquivo inteiro; R4 item 5).
- A T1 (`import_review_decisions`) lê o arquivo, cria o registro em `imports` (`kind=REVIEW_DECISIONS`), monta `ReviewDecisionRow` por linha de dados (número da linha, textos crus; no máximo `REVIEW_MAX_ROWS`) e chama `deps.review_applier(session, rows, now=...)` — que é `apply_review_decisions` — numa única transação (ADR-0003, D08). As linhas `rejected` do relatório entram em `rejected_report`; `applied + unchanged + skipped` contam como aceitas.
- Um apóstrofo inicial posto por R18 é removido de `motivo_decisao` pela T1, na leitura; `company_domain_id` e `decisao` nunca o recebem.

Validação de cada linha (T8):

| Condição | Resultado | `reason` |
|---|---|---|
| `decisao` vazia depois de aparar espaços | `skipped` | — |
| `company_domain_id` não é UUID | `rejected` | `REVIEW_INVALID_ID` |
| `decisao` fora de `CONFIRMAR`/`CONFIRMED` e `REJEITAR`/`REJECTED` (sem diferenciar maiúsculas, espaços aparados) | `rejected` | `REVIEW_INVALID_DECISION` |
| `motivo_decisao` (`row.note`) com mais de 500 caracteres. A T1 já entrega `note` cortado em 1.000, então o que a T8 vê tem entre 501 e 1.000 | `rejected` | `REVIEW_NOTE_TOO_LONG` |
| Mesmo `company_domain_id` em duas linhas com decisões diferentes | todas `rejected` | `REVIEW_CONFLICTING_DECISIONS` |
| Mesmo `company_domain_id` em duas linhas com a mesma decisão | primeira segue; demais `unchanged` | — |
| Vínculo inexistente | `rejected` | `REVIEW_LINK_NOT_FOUND` |
| Vínculo já no status pedido com `decided_by = HUMAN` | `unchanged` | — |
| Vínculo `CONFIRMED` ou `REJECTED` com `decided_by = HUMAN` e decisão diferente (o revisor corrige a própria decisão) | `applied` | — |
| Vínculo `CANDIDATE`, ou `CONFIRMED`/`REJECTED` decidido por `RULE` ou `LLM` | `rejected` | `REVIEW_NOT_IN_REVIEW` |
| `CONFIRMAR` em domínio com `is_shared = true` | `rejected` | `REVIEW_SHARED_DOMAIN` |
| Caso contrário | `applied` | — |

O `reason` é sempre um código fixo (`error_code` com prefixo `REVIEW_`); nunca contém dados da linha. A T1 o grava como está em `imports.rejected_report`.

**R22 — Efeito de uma decisão aplicada.** Na `session` recebida (transação de quem chamou). **Ordem de travas (D8-2):** a T8 lê o vínculo **sem trava**, com `get_link_by_id(session, id)` (`for_update=False`, o padrão), valida a linha pela tabela de R21 sobre essa leitura e só então chama `decide_link`, que trava na ordem certa — empresa → domínio → vínculo (ADR-0007, D1). A T8 **nunca** chama `get_link_by_id(..., for_update=True)`: travar o vínculo antes da empresa inverte a ordem e, com a T3 decidindo o mesmo vínculo, o Postgres abortaria por impasse a transação da revisão, que é a importação inteira (até `REVIEW_MAX_ROWS` linhas). Entre a leitura e a escrita o vínculo pode mudar; a autoridade `HUMAN` prevalece dentro de `decide_link` (nenhum outro autor tem autoridade maior), então a decisão humana é gravada mesmo assim.

Ordem de processamento, para duas importações de revisão simultâneas não se travarem em ordem cruzada: (1) todas as linhas são validadas na ordem do arquivo, só com leituras; (2) as decisões que resultaram `applied` são **gravadas em ordem crescente de `(company_id, domain_id, company_domain_id)`** (comparação dos UUID como texto minúsculo), uma por vez, cada uma com seu `decide_link` seguido de `recompute_company_domain_state`; (3) o `ReviewDecisionReport` devolve um `ReviewRowOutcome` por linha recebida, **na ordem do arquivo** (a ordem de gravação não aparece para quem chama). Se `decide_link` devolver `False` para uma decisão `HUMAN` (não deveria acontecer), a linha vira `rejected` com `REVIEW_NOT_IN_REVIEW` e `recompute_company_domain_state` não é chamado para ela.

- A escrita é `decide_link(session, LinkDecision(company_id=..., domain_id=..., kind=..., source=..., inherited=..., confidence=..., status=<novo>, decided_by=DecidedBy.HUMAN, rule_version="manual-v1", reasons=<motivos atuais + novos>), now=now)`, preservando `kind`, `source`, `inherited` e `confidence` do vínculo lido. Motivo acrescentado: `manual_review` (e `manual_note: <texto>` cortado em 200 caracteres, se houver).
- (ADR-0007, P1) **Formato de `reasons` desta escrita.** `decided_by = HUMAN` é o único autor que a spec 00 (§5.7, `decide_link`, passo 1) deixa gravar texto livre: até 10 itens, cada um de 1 a 500 caracteres e sem caractere de controle (categoria `Cc`); fora disso `decide_link` levanta `ValueError` e a decisão inteira falharia. Por isso a T8 monta a lista assim, nesta ordem: (1) parte dos `reasons` atuais do vínculo lido, **sem** os itens `manual_review` e `manual_note: …` de decisões humanas anteriores (a correção da própria decisão humana substitui a nota, não a empilha); (2) acrescenta `manual_review`; (3) se `motivo_decisao` não está vazio, acrescenta `manual_note: <texto>`, onde `<texto>` é o conteúdo da célula depois de remover os caracteres de controle (a quebra de linha e a tabulação viram um espaço), aparado e cortado em 200 caracteres; texto que fica vazio depois disso não acrescenta item; (4) se a lista passou de 10 itens, descarta os **mais antigos** dos `reasons` atuais até sobrar 10 (os dois itens novos nunca saem). `DOMAIN_SHARED` não precisa ser preservado aqui: `decide_link` o reacrescenta sozinho em domínio compartilhado (spec 00 §5.7, passo 7), mas a T8 nem chega a esse caso, porque recusa `REVIEW_SHARED_DOMAIN` (R21).
- (ADR-0007) `manual_review` e `manual_note` em minúsculas existem **só** em decisão `HUMAN`; nenhuma spec os usa como motivo de `RULE` ou `LLM` (o padrão de `RULE` e `LLM` é `^[A-Z][A-Z0-9_]{0,39}(:[A-Za-z0-9_.-]{1,253})?$` e os recusaria). Os motivos em minúsculas das fixtures de R20 (`name_match`, `cnpj_not_found`) são o mesmo caso: a fixture do cenário os grava direto no banco (SQL de teste, não `decide_link`), para exercitar a exportação; não são o formato que a T3 grava. Pergunta registrada no ADR-0007 (P1).
- Depois de cada decisão aplicada: `recompute_company_domain_state(session, company_id, now=now, force=True)`. O estado resultante é o da tabela abaixo (é o que a função da spec 00 calcula; os testes da T8 conferem).
- `CONFIRMAR`: vínculo vira `CONFIRMED`; `companies.domain_state` vira `CONFIRMED`.
- `REJEITAR`: vínculo vira `REJECTED`; `companies.domain_state` é recalculado:

| Outros vínculos da empresa | `last_search_at` | Novo `domain_state` |
|---|---|---|
| Algum `CONFIRMED` | qualquer | `CONFIRMED` |
| Nenhum `CONFIRMED`, algum `REVIEW_REQUIRED` | qualquer | `REVIEW_REQUIRED` |
| Nenhum dos dois | nulo | `FREE_EXHAUSTED` |
| Nenhum dos dois | preenchido | `NOT_FOUND` |

- Nenhum `job_item` é criado e nenhum provedor é chamado. O crawl do domínio recém-confirmado acontece no próximo job sobre o lote (etapas idempotentes, README §6).
- A confirmação manual não é propagada a outros estabelecimentos da raiz; a herança (`GROUP`) é da T3, no próximo job.
- Reaplicar o mesmo arquivo não altera nada (`unchanged`), nem `checked_at`.

### Supressão

**R23 — Registro.** `POST /privacy/suppressions` chama `suppress_contact`, que: (1) normaliza o valor com o normalizador compartilhado do tipo (`normalize_email` para `EMAIL`; `normalize_phone_br` para `PHONE`); `None` → `InvalidContactValue`; (2) numa transação curta, chama `add_suppression(session, contact_type=..., normalized_value=..., reason=..., pepper=deps.settings.pepper, now=deps.clock.now())`. É `add_suppression` (Fase 0) que calcula `value_hash = HMAC-SHA256(pepper, valor normalizado)` e grava `(type, value_hash, reason, created_at)` em `suppression_list`. O valor em claro não é gravado em nenhuma tabela, não é logado (nem mascarado) e não volta na resposta. Valor não normalizável: 422 `API_VALIDATION_ERROR` com `loc = ["body","value"]`, sem eco. `add_suppression` levanta `ValueError` (mensagem fixa, sem o valor) quando o valor recebido não é a forma normalizada ou quando o telefone tem menos de 10 dígitos (`_validate_value`, `app/repositories/suppression.py`). Por isso a T8 **normaliza antes** de chamar e trata os dois casos como valor inválido: `normalize_*` devolveu `None`, ou telefone normalizado com menos de 10 dígitos → `InvalidContactValue` sem chamar o repositório; e, como segunda barreira, um `ValueError` vindo de `add_suppression` também é traduzido para `InvalidContactValue` (422), nunca para 500. O pepper nunca é vazio (`Settings.pepper` devolve `DEV_PEPPER` fora de produção e a subida é recusada em produção sem ele), por isso não existe o caso "supressão indisponível". Não há endpoint para remover ou listar supressões.

**R24 — Exclusão do armazenado.** É feita por inteiro por `add_suppression`, na **mesma transação** do registro (spec 00 §5.7); a T8 não tem SQL de exclusão. O que a função garante e os cenários desta trilha conferem:

1. Apaga todos os `contacts` com `(type, value_hash)`, sejam de empresa ou de domínio.
2. Apaga a linha de `contact_checks` com `(type, value_hash)`.
3. Evidências (D8-1: **vale o código congelado**, `redact_excerpt` e `scrub_evidence` em `app/repositories/suppression.py`; ADR-0007, D9). Para cada `evidence_id` dos contatos apagados: se nenhuma outra linha de `contacts` nem de `company_domain_evidence` a referencia, a evidência é apagada. Senão ela é mantida e **redigida por inteiro**:
   - o `excerpt` **inteiro** vira o texto fixo `[suprimido]` (constante `REDACTED`). Não há troca parcial: nenhum pedaço do trecho original sobra, nem o que não era dado pessoal (`"CNPJ da Alfa. Fale conosco: contato@…"` → `"[suprimido]"`). Para a evidência ligada ao contato apagado a troca acontece mesmo que o valor não seja encontrado no trecho (falha fechada);
   - se o valor aparece na `source_url`, ela vira `about:suprimido` (constante `REDACTED_URL`);
   - a função varre também evidências **não ligadas** ao contato, da mesma empresa ou do mesmo domínio, e redige as que contêm o valor (literal ou disfarçado);
   - o `content_hash` é recalculado; se a evidência redigida ficar igual a outra do mesmo escopo, as duas são **fundidas** (ligações e contatos passam para a existente e a redigida é apagada). A fundida conta em `evidence_deleted`; a só redigida, em `evidence_redacted`.
   Efeito na exportação: R14 e R20 (D8-4).
4. Qualquer falha desfaz tudo, inclusive o registro em `suppression_list` (a transação é a de `suppress_contact`); a resposta é 500.

Vínculos empresa–domínio, domínios e empresas não são alterados.

**R25 — Idempotência.** Suprimir um valor já suprimido (`outcome.created = False`) responde 200 com `already_suppressed=true`; `add_suppression` mantém o `reason` e o `created_at` originais e **repete a exclusão** de R24 (limpa o que tiver reaparecido). Primeira supressão (`created = True`) responde 201. Valor nunca visto é suprimido normalmente (contadores em zero).

**R26 — Bloqueio de reentrada.** `PostgresSuppressionChecker` (construído por `build_suppression_checker`, com `settings.pepper`):

- `is_suppressed(contact_type, normalized_value)` calcula `value_hash(normalized_value, pepper)` e consulta `suppressed_hashes(session, contact_type, [hash])`. Quem chama passa o valor **já normalizado** pelo normalizador compartilhado e nunca calcula hash. O valor não é gravado nem logado pelo verificador. O tipo faz parte da chave.
- `filter_suppressed(items)` agrupa os pares por tipo, calcula os hashes e faz **uma** consulta por tipo presente (`suppressed_hashes`; no máximo duas, `EMAIL` e `PHONE`); devolve os pares `(tipo, valor)` suprimidos. Lista vazia não consulta.
- Sem cache. Erro de banco propaga a exceção: o verificador nunca responde "não suprimido" por omissão (falha fechada). Quem chama trata como erro retentável da etapa.
- `upsert_contact` (Fase 0) recusa gravar valor suprimido de forma atômica e devolve `None`. É a segunda barreira contra a corrida entre a consulta do crawler e uma supressão simultânea; a terceira é R15.

## 7. Cenários de aceite (BDD)

Seis arquivos em `tests/acceptance/t8/`. Os passos usam `httpx.AsyncClient` com `ASGITransport` (sem socket) sobre uma aplicação mínima de teste (`FastAPI()` + `include_router(build_router_with(deps, services), prefix="/api/v1")`), o Postgres de teste e os fakes da Fase 0; os dois cenários `@R10` usam `create_app(deps)` e `Settings` da Fase 0. "Importador fake", "estimador fake" e "função de score fake" são funções simples definidas em `tests/acceptance/t8/` e postas em `ApiServices` (a spec 00 negou `FakeCsvImporter` e `FakeJobEstimator`); o importador fake grava a linha de `imports` com `create_import` e `finish_import` e devolve o `ImportSummary`, ou levanta `PermanentError("", error_code=...)`. "As decisões são aplicadas" abre uma transação e chama `apply_review_decisions(session, rows, now=...)`. "O verificador de supressão" é o `PostgresSuppressionChecker` devolvido por `build_suppression_checker`. Steps de `tests/acceptance/conftest.py` (spec 00 §9.2) são reutilizados quando o texto coincide (por exemplo `a configuração é recusada com o erro "…"`); os demais, inclusive `a empresa "…" ativa no cadastro` (cria a empresa e a marca `ELIGIBLE`), ficam em `tests/acceptance/t8/`. Cada `test_<assunto>.py` usa `scenarios("t8/<assunto>.feature")`. `<ausente>`, `<vazia>`, `<uuid-qualquer>`, `<TAB>`, `<CR>`, `<LF>` e `<129 caracteres>` são marcadores interpretados pelos passos. O cenário `@pendente` de `supressao.feature` é implementado em T1, T2, T4 e T6 e verificado de ponta a ponta na Fase 2.

Steps acrescentados pelo ADR-0005 (ficam em `tests/acceptance/t8/`): `o contato da Receita "{valor}" da empresa "{nome}"` grava com `upsert_contact` um contato da empresa com `origin = ContactOrigin.REGISTRY`, sem evidência (tipo `EMAIL` se o valor tem `@`, senão `PHONE`); os sufixos `com cara de pessoa física`, `desofuscado`, `com cara de pessoa física e desofuscado` e `sem marcação` do step de contato de site gravam, respectivamente, `looks_personal=True`, `deobfuscated=True`, os dois, ou nenhum; `exporta "CONTACTS" com origins <lista JSON>` e `com include_personal <true|false>` põem o campo no corpo (`<ausente>` = campo omitido). Os cenários marcados com `# novo 2026-12-21 ADR-0005` são novos ou alterados e aguardam aprovação do dono.

### 7.1 `tests/acceptance/t8/api_autenticacao_erros.feature`

```gherkin
# language: pt
@t8
Funcionalidade: Autenticação por chave e formato padronizado de erro
  Para que só o operador autorizado acione o sistema e nenhum erro vaze dados
  Como dono da operação
  Quero que toda rota de negócio exija a chave de API e que todo erro siga o mesmo formato

  Contexto:
    Dado a API configurada com a chave "chave-de-teste-0123456789abcdef0123"

  @R1 @seguranca
  Esquema do Cenário: rota protegida recusa requisição sem chave válida
    Quando o cliente chama "<metodo>" em "<rota>" com a chave "<chave>"
    Então a resposta tem status 401
    E o corpo é um problema com código "API_UNAUTHORIZED"
    E o corpo do problema é idêntico ao de qualquer outra recusa de autenticação
    E nenhuma linha foi criada ou alterada no banco

    Exemplos:
      | metodo | rota                                | chave                                 |
      | POST   | /api/v1/imports                     | <ausente>                             |
      | POST   | /api/v1/jobs                        | <ausente>                             |
      | GET    | /api/v1/jobs/<uuid-qualquer>        | chave-errada                          |
      | POST   | /api/v1/jobs/<uuid-qualquer>/cancel | <vazia>                               |
      | POST   | /api/v1/exports                     | chave-de-teste-0123456789abcdef012    |
      | POST   | /api/v1/privacy/suppressions        | chave-de-teste-0123456789abcdef0123x  |
      | POST   | /api/v1/privacy/suppressions        | CHAVE-DE-TESTE-0123456789ABCDEF0123   |

  @R1 @seguranca
  Cenário: chave de API não configurada recusa tudo
    Dado a API configurada com a chave ""
    Quando o cliente chama "POST" em "/api/v1/jobs" com a chave ""
    Então a resposta tem status 401
    E o corpo é um problema com código "API_UNAUTHORIZED"

  @R1 @seguranca
  Cenário: a chave recebida nunca aparece no log
    Quando o cliente chama "POST" em "/api/v1/jobs" com a chave "chave-errada-que-nao-pode-vazar"
    Então a resposta tem status 401
    E o texto "chave-errada-que-nao-pode-vazar" não aparece no log
    E o log registra o evento "api.auth_failed" com o identificador da requisição

  @R2
  Cenário: todo erro segue o formato de problema
    Quando o cliente autenticado chama "GET" em "/api/v1/jobs/nao-e-um-uuid"
    Então a resposta tem status 422
    E o cabeçalho "Content-Type" é "application/problem+json"
    E o corpo tem os campos "type", "title", "status", "code" e "request_id"
    E o campo "type" é "urn:leadbr:error:API_VALIDATION_ERROR"
    E o cabeçalho "X-Request-ID" é igual ao campo "request_id"

  @R2 @privacidade
  Cenário: erro de validação não devolve o valor enviado
    Quando o cliente autenticado envia a "/api/v1/privacy/suppressions" o corpo
      """
      {"type": "EMAIL", "value": "contato@empresa-alfa.example", "reason": "MOTIVO_INEXISTENTE"}
      """
    Então a resposta tem status 422
    E o corpo é um problema com código "API_VALIDATION_ERROR"
    E a lista "errors" aponta o campo "reason"
    E o texto "contato@empresa-alfa.example" não aparece no corpo da resposta
    E o texto "contato@empresa-alfa.example" não aparece no log

  @R2
  Esquema do Cenário: erros de protocolo também são problemas
    Quando o cliente autenticado chama "<metodo>" em "<rota>"
    Então a resposta tem status <status>
    E o corpo é um problema com código "<codigo>"

    Exemplos:
      | metodo | rota                      | status | codigo             |
      | GET    | /api/v1/rota-inexistente  | 404    | API_NOT_FOUND          |
      | DELETE | /api/v1/jobs              | 405    | API_METHOD_NOT_ALLOWED |

  @R2 @seguranca
  Cenário: erro interno não expõe detalhe da exceção
    Dado o repositório de jobs falha com a exceção "senha=segredo-interno host=10.0.0.5"
    Quando o cliente autenticado chama "GET" em "/api/v1/jobs/<uuid-qualquer>"
    Então a resposta tem status 500
    E o corpo é um problema com código "API_INTERNAL_ERROR"
    E o texto "segredo-interno" não aparece no corpo da resposta
    E o texto "10.0.0.5" não aparece no corpo da resposta

  @R3
  Cenário: health responde sem chave quando o banco está acessível
    Quando o cliente chama "GET" em "/api/v1/health" com a chave "<ausente>"
    Então a resposta tem status 200
    E o corpo JSON é exatamente
      """
      {"status": "ok", "database": "ok"}
      """

  @R3
  Cenário: health indica banco indisponível sem detalhar o erro
    Dado o banco de dados está inacessível
    Quando o cliente chama "GET" em "/api/v1/health" com a chave "<ausente>"
    Então a resposta tem status 503
    E o corpo JSON é exatamente
      """
      {"status": "degraded", "database": "error"}
      """

  @R10 @seguranca
  Esquema do Cenário: documentação OpenAPI só existe fora de produção
    Dado a aplicação criada com APP_ENV "<ambiente>"
    Quando o cliente chama "GET" em "<rota>" com a chave "<ausente>"
    Então a resposta tem status <status>

    Exemplos:
      | ambiente    | rota          | status |
      | development | /docs         | 200    |
      | development | /openapi.json | 200    |
      | production  | /docs         | 404    |
      | production  | /redoc        | 404    |
      | production  | /openapi.json | 404    |

  @R10 @seguranca
  Esquema do Cenário: produção não sobe com segredo ausente
    Dado APP_ENV "production", API_KEY "<api_key>" e SUPPRESSION_PEPPER "<pepper>"
    Quando a configuração é carregada
    Então a configuração é recusada com o erro "CONFIG_MISSING_SECRET"
    E o valor do segredo não aparece na mensagem de erro

    Exemplos:
      | api_key                              | pepper                               |
      |                                      | pepper-de-teste-0123456789abcdef0123 |
      | chave-de-teste-0123456789abcdef0123  |                                      |

  @R11 @seguranca
  Cenário: corpo JSON acima do limite é recusado antes de ser interpretado
    Quando o cliente autenticado envia a "/api/v1/jobs" um corpo JSON de 70000 bytes
    Então a resposta tem status 413
    E o corpo é um problema com código "API_PAYLOAD_TOO_LARGE"

  @R11
  Esquema do Cenário: identificador de requisição é aceito ou substituído
    Quando o cliente autenticado chama "GET" em "/api/v1/health" com X-Request-ID "<enviado>"
    Então o cabeçalho "X-Request-ID" da resposta <resultado>

    Exemplos:
      | enviado                              | resultado                                          |
      | 3f2b8c1e-7a55-4c0e-9a57-0d6c1c2b9e11 | é "3f2b8c1e-7a55-4c0e-9a57-0d6c1c2b9e11"           |
      | =cmd\|' /C calc'!A0                  | é um UUID gerado pelo servidor                     |
      | <ausente>                            | é um UUID gerado pelo servidor                     |

  @R11 @seguranca
  Cenário: toda resposta leva cabeçalhos de proteção
    Quando o cliente autenticado chama "GET" em "/api/v1/health"
    Então o cabeçalho "Cache-Control" é "no-store"
    E o cabeçalho "X-Content-Type-Options" é "nosniff"
```

### 7.2 `tests/acceptance/t8/api_imports.feature`

```gherkin
# language: pt
@t8
Funcionalidade: Upload de CSV pela API
  Para carregar empresas e decisões de revisão sem acesso ao servidor
  Como operador do lote
  Quero enviar um CSV limitado em tamanho e receber o relatório da importação

  Contexto:
    Dado a API configurada com a chave "chave-de-teste-0123456789abcdef0123"
    E o limite de upload configurado em 1024 bytes

  @R4
  Cenário: upload de empresas devolve o relatório da importação
    Dado o importador fake aceita 3 linhas e rejeita a linha 4 com motivo "CNPJ_FORMAT"
    Quando o cliente autenticado envia o arquivo "empresas_pequeno.csv" com kind "COMPANIES"
    Então a resposta tem status 201
    E o corpo tem "kind" igual a "COMPANIES"
    E o corpo tem "row_count" 4, "accepted_count" 3 e "rejected_count" 1
    E o relatório de rejeição tem exatamente os campos "line" e "reason" em cada item
    E o importador fake foi chamado 1 vez com kind "COMPANIES"

  @R4
  Cenário: upload de decisões de revisão segue para o importador de decisões
    Dado o importador fake aceita 2 linhas
    Quando o cliente autenticado envia o arquivo "decisoes_validas.csv" com kind "REVIEW_DECISIONS"
    Então a resposta tem status 201
    E o importador fake foi chamado 1 vez com kind "REVIEW_DECISIONS"

  @R4 @privacidade
  Cenário: relatório de rejeição nunca copia dados da linha
    Dado o importador fake rejeita a linha 2 com motivo "CNPJ_FORMAT"
    Quando o cliente autenticado envia o arquivo "empresas_com_linha_invalida.csv" com kind "COMPANIES"
    Então a resposta tem status 201
    E o texto "contato@empresa-beta.example" não aparece no corpo da resposta
    E o texto "contato@empresa-beta.example" não aparece no log

  @R4 @seguranca
  Cenário: arquivo acima do limite declarado é recusado sem ser lido
    Quando o cliente autenticado envia um arquivo de 2048 bytes com kind "COMPANIES"
    Então a resposta tem status 413
    E o corpo é um problema com código "API_PAYLOAD_TOO_LARGE"
    E o importador fake não foi chamado
    E nenhuma linha foi criada na tabela "imports"

  @R4 @seguranca
  Cenário: arquivo acima do limite sem Content-Length é interrompido durante a leitura
    Quando o cliente autenticado envia em blocos, sem Content-Length, um arquivo de 2048 bytes com kind "COMPANIES"
    Então a resposta tem status 413
    E o corpo é um problema com código "API_PAYLOAD_TOO_LARGE"
    E o importador fake não foi chamado

  @R4
  Esquema do Cenário: requisição de upload malformada
    Quando o cliente autenticado envia um upload <defeito>
    Então a resposta tem status <status>
    E o corpo é um problema com código "<codigo>"
    E o importador fake não foi chamado

    Exemplos:
      | defeito                              | status | codigo                 |
      | sem o campo "file"                   | 422    | API_VALIDATION_ERROR       |
      | sem o campo "kind"                   | 422    | API_VALIDATION_ERROR       |
      | com kind "CONTACTS"                  | 422    | API_VALIDATION_ERROR       |
      | com Content-Type "application/json"  | 415    | API_UNSUPPORTED_MEDIA_TYPE |
      | com dois campos "file"               | 422    | API_VALIDATION_ERROR       |

  @R4
  Cenário: erro de formato do arquivo vira problema sem derrubar a API
    Dado o importador fake falha com o erro de arquivo "IMPORT_MISSING_REQUIRED_COLUMN"
    Quando o cliente autenticado envia o arquivo "sem_coluna_cnpj.csv" com kind "COMPANIES"
    Então a resposta tem status 422
    E o corpo é um problema com código "IMPORT_MISSING_REQUIRED_COLUMN"
    E nenhuma linha foi criada na tabela "imports"

  @R4 @privacidade
  Cenário: nome do arquivo é reduzido ao nome-base antes de ser guardado
    Dado o importador fake aceita 1 linha
    Quando o cliente autenticado envia um arquivo com nome "../../etc/base de clientes.csv" e kind "COMPANIES"
    Então a resposta tem status 201
    E o importador fake recebeu o nome de arquivo "base_de_clientes.csv"
```

### 7.3 `tests/acceptance/t8/api_jobs.feature`

```gherkin
# language: pt
@t8
Funcionalidade: Criação, estimativa, acompanhamento e cancelamento de jobs
  Para processar lotes com custo previsível
  Como operador do lote
  Quero criar jobs de forma idempotente, estimar antes de gastar, acompanhar e cancelar

  Contexto:
    Dado a API configurada com a chave "chave-de-teste-0123456789abcdef0123"
    E uma importação de empresas concluída "lote-A" com 5 empresas

  @R5
  Cenário: criar job devolve 202 sem esperar o lote
    Quando o cliente autenticado cria um job para "lote-A" com a chave de idempotência "pedido-001" e o corpo
      """
      {"max_companies": 5, "budget_usd": "20.00",
       "options": {"search_enabled": false, "llm_enabled": false, "email_verification_enabled": false}}
      """
    Então a resposta tem status 202
    E o corpo tem "status" igual a "QUEUED"
    E o cabeçalho "Location" aponta para "/api/v1/jobs/<job_id>"
    E existe 1 job no banco com status "QUEUED" e orçamento "20.00"
    E nenhum item de job foi processado durante a requisição
    E nenhum provedor foi chamado

  @R5
  Cenário: valores padrão do job
    Dado JOB_DEFAULT_BUDGET_USD configurado em "10.00"
    Quando o cliente autenticado cria um job para "lote-A" com a chave de idempotência "pedido-002" e o corpo
      """
      {}
      """
    Então a resposta tem status 202
    E o job criado tem orçamento "10.00"
    E o job criado tem as três opções pagas desligadas
    E o job criado não tem limite de empresas

  @R5
  Esquema do Cenário: corpo inválido não cria job
    Quando o cliente autenticado cria um job para "lote-A" com a chave de idempotência "pedido-003" e o campo <campo> igual a <valor>
    Então a resposta tem status 422
    E o corpo é um problema com código "API_VALIDATION_ERROR"
    E não existe job no banco

    Exemplos:
      | campo                    | valor     |
      | budget_usd               | "-1.00"   |
      | budget_usd               | "10.001"  |
      | budget_usd               | 10.5      |
      | budget_usd               | "abc"     |
      | max_companies            | 0         |
      | max_companies            | -5        |
      | estimate_only            | "talvez"  |
      | options.search_enabled   | "sim"     |
      | options.opcao_inventada  | true      |
      | campo_inventado          | 1         |

  @R5
  Cenário: importação inexistente
    Quando o cliente autenticado cria um job para a importação "00000000-0000-4000-8000-000000000000" com a chave de idempotência "pedido-004"
    Então a resposta tem status 404
    E o corpo é um problema com código "API_IMPORT_NOT_FOUND"
    E não existe job no banco

  @R5
  Cenário: importação que não é de empresas não aceita job
    Dado uma importação de decisões de revisão concluída "decisoes-A"
    Quando o cliente autenticado cria um job para "decisoes-A" com a chave de idempotência "pedido-005"
    Então a resposta tem status 409
    E o corpo é um problema com código "API_IMPORT_NOT_READY"

  @R6
  Cenário: repetir a mesma chave com o mesmo corpo devolve o mesmo job
    Dado o cliente autenticado criou um job para "lote-A" com a chave de idempotência "pedido-006"
    Quando o cliente autenticado repete a mesma requisição com a chave de idempotência "pedido-006"
    Então a resposta tem status 202
    E o "job_id" é o mesmo da primeira resposta
    E o cabeçalho "Idempotent-Replay" é "true"
    E existe 1 job no banco

  @R6
  Cenário: mesma chave com corpo diferente é conflito
    Dado o cliente autenticado criou um job para "lote-A" com a chave de idempotência "pedido-007" e orçamento "5.00"
    Quando o cliente autenticado cria um job para "lote-A" com a chave de idempotência "pedido-007" e orçamento "50.00"
    Então a resposta tem status 409
    E o corpo é um problema com código "API_IDEMPOTENCY_KEY_CONFLICT"
    E existe 1 job no banco com orçamento "5.00"

  @R6
  Esquema do Cenário: chave de idempotência ausente ou malformada
    Quando o cliente autenticado cria um job para "lote-A" com a chave de idempotência "<chave>"
    Então a resposta tem status 400
    E o corpo é um problema com código "<codigo>"
    E não existe job no banco

    Exemplos:
      | chave                     | codigo                    |
      | <ausente>                 | API_IDEMPOTENCY_KEY_REQUIRED  |
      | <vazia>                   | API_IDEMPOTENCY_KEY_INVALID   |
      | chave com espaço          | API_IDEMPOTENCY_KEY_INVALID   |
      | <129 caracteres>          | API_IDEMPOTENCY_KEY_INVALID   |
      | contato@empresa.example   | API_IDEMPOTENCY_KEY_INVALID   |

  @R6 @lento
  Cenário: requisições simultâneas com a mesma chave criam um único job
    Quando 10 requisições simultâneas criam um job para "lote-A" com a chave de idempotência "pedido-008"
    Então todas as respostas têm status 202
    E todas as respostas têm o mesmo "job_id"
    E existe 1 job no banco

  @R7 @custo
  Cenário: estimativa não executa nem persiste nada
    Dado o estimador fake devolve 5 empresas, 2 em "DOMAIN_PAID" e 9 em "VALIDATE_PAID", com total "0.05"
    Quando o cliente autenticado pede estimativa para "lote-A" sem chave de idempotência com as três opções pagas ligadas
    Então a resposta tem status 200
    E o corpo tem "companies" 5
    E o corpo tem "by_step" com "DOMAIN_PAID" 2 e "VALIDATE_PAID" 9
    E o corpo tem "estimated_cost_usd" com as chaves "search", "llm", "email_verification" e "total"
    E todos os valores de custo são textos com duas casas decimais
    E não existe job no banco
    E não existe item de job no banco
    E nenhum provedor foi chamado
    E nenhum uso de provedor foi registrado

  # Teste de leitura: os itens são gravados direto no banco pelo step. A combinação PENDING e WAITING_BUDGET
  # na mesma etapa paga não é estado que o worker produz (job pausado não guarda item pago PENDING, spec 07 R15);
  # aqui só se confere que a rota conta e devolve o que está gravado.
  # novo 2026-12-21
  @R8
  Cenário: progresso por etapa, custo e contadores
    Dado um job "job-1" em "RUNNING" para "lote-A" com orçamento "20.00", reservado "0.50" e gasto "1.25"
    E o job "job-1" tem os itens
      | step          | status  | quantidade |
      | REGISTRY      | DONE    | 5          |
      | DOMAIN_FREE   | DONE    | 3          |
      | DOMAIN_FREE   | RUNNING | 1          |
      | DOMAIN_PAID   | PENDING | 1          |
      | DOMAIN_PAID   | WAITING_BUDGET | 2   |
      | CONTACTS      | SKIPPED | 2          |
      | CONTACTS      | FAILED  | 1          |
    E o job "job-1" tem uso do provedor "brave" na operação "search" com 3 unidades, estimado "0.015" e real "0.015"
    Quando o cliente autenticado consulta o job "job-1"
    Então a resposta tem status 200
    E o corpo tem "status" igual a "RUNNING"
    E o corpo tem "budget_usd" "20.00", "reserved_usd" "0.50" e "spent_usd" "1.25"
    E o progresso de "DOMAIN_FREE" tem "DONE" 3 e "RUNNING" 1
    E o progresso de "DOMAIN_PAID" tem "PENDING" 1 e "WAITING_BUDGET" 2
    E o progresso de "VALIDATE_PAID" tem todos os status em 0
    E o progresso lista as seis etapas do pipeline
    E o custo por provedor tem "brave" / "search" com 3 unidades
    E o corpo tem o objeto "counters" do job

  @R8
  Cenário: job inexistente
    Quando o cliente autenticado consulta o job "00000000-0000-4000-8000-000000000000"
    Então a resposta tem status 404
    E o corpo é um problema com código "API_JOB_NOT_FOUND"

  @R9
  Esquema do Cenário: cancelar job ativo interrompe novas tarefas
    Dado um job "job-2" em "<estado>" para "lote-A"
    Quando o cliente autenticado cancela o job "job-2"
    Então a resposta tem status 200
    E o corpo tem "status" igual a "CANCELLED"
    E o job "job-2" está "CANCELLED" no banco

    Exemplos:
      | estado        |
      | QUEUED        |
      | RUNNING       |
      | PAUSED_BUDGET |

  @R9
  Cenário: cancelar duas vezes é idempotente
    Dado um job "job-3" em "CANCELLED" para "lote-A"
    Quando o cliente autenticado cancela o job "job-3"
    Então a resposta tem status 200
    E o corpo tem "status" igual a "CANCELLED"

  @R9
  Esquema do Cenário: job encerrado não pode ser cancelado
    Dado um job "job-4" em "<estado>" para "lote-A"
    Quando o cliente autenticado cancela o job "job-4"
    Então a resposta tem status 409
    E o corpo é um problema com código "API_JOB_NOT_CANCELLABLE"
    E o job "job-4" está "<estado>" no banco

    Exemplos:
      | estado                |
      | COMPLETED             |
      | COMPLETED_WITH_ERRORS |
      | FAILED                |

  @R9
  Cenário: cancelar job inexistente
    Quando o cliente autenticado cancela o job "00000000-0000-4000-8000-000000000000"
    Então a resposta tem status 404
    E o corpo é um problema com código "API_JOB_NOT_FOUND"
```

### 7.4 `tests/acceptance/t8/exportacao_contatos.feature`

```gherkin
# language: pt
# novo 2026-12-21 ADR-0005 (descrição da funcionalidade alterada)
@t8
Funcionalidade: Exportação de contatos em CSV
  Para entregar todo contato validado e não suprimido, com a origem de cada um
  Como dono da operação
  Quero um CSV em streaming que nunca contenha hipóteses, suprimidos nem fórmulas, e que mostre origin, looks_personal e deobfuscated

  Contexto:
    Dado a API configurada com a chave "chave-de-teste-0123456789abcdef0123"
    E a empresa "Alfa" ativa no cadastro
    E o domínio "empresa-alfa.example" com vínculo CONFIRMED de origem INFORMED para a empresa "Alfa"

  @R12
  Cenário: exportação responde em streaming com os cabeçalhos corretos
    Dado o contato de site "contato@empresa-alfa.example" no domínio "empresa-alfa.example"
    Quando o cliente autenticado exporta "CONTACTS"
    Então a resposta tem status 200
    E o cabeçalho "Content-Type" é "text/csv; charset=utf-8"
    E o cabeçalho "Content-Disposition" começa com "attachment; filename=\"contacts-"
    E o cabeçalho "Cache-Control" é "no-store"
    E a resposta não tem o cabeçalho "Content-Length"
    E a primeira linha do CSV é o cabeçalho de contatos da spec
    E o CSV tem 1 linha de dados

  @R12
  Cenário: exportação sem contatos devolve só o cabeçalho
    Quando o cliente autenticado exporta "CONTACTS"
    Então a resposta tem status 200
    E o CSV tem 0 linhas de dados
    E a primeira linha do CSV é o cabeçalho de contatos da spec

  # novo 2026-12-21 ADR-0005 (exemplos de origins e include_personal acrescentados)
  @R12
  Esquema do Cenário: pedido de exportação inválido falha antes do primeiro byte
    Quando o cliente autenticado envia a "/api/v1/exports" o corpo
      """
      <corpo>
      """
    Então a resposta tem status <status>
    E o corpo é um problema com código "<codigo>"

    Exemplos:
      | corpo                                                               | status | codigo           |
      | {}                                                                  | 422    | API_VALIDATION_ERROR |
      | {"kind": "EVERYTHING"}                                              | 422    | API_VALIDATION_ERROR |
      | {"kind": "CONTACTS", "min_score": 101}                              | 422    | API_VALIDATION_ERROR |
      | {"kind": "CONTACTS", "departments": ["MARKETING"]}                  | 422    | API_VALIDATION_ERROR |
      | {"kind": "REVIEW_QUEUE", "min_score": 50}                           | 422    | API_VALIDATION_ERROR |
      | {"kind": "CONTACTS", "origins": ["RECEITA"]}                        | 422    | API_VALIDATION_ERROR |
      | {"kind": "CONTACTS", "origins": []}                                 | 422    | API_VALIDATION_ERROR |
      | {"kind": "CONTACTS", "include_personal": "nao"}                     | 422    | API_VALIDATION_ERROR |
      | {"kind": "REVIEW_QUEUE", "origins": ["SITE"]}                       | 422    | API_VALIDATION_ERROR |
      | {"kind": "REVIEW_QUEUE", "include_personal": false}                 | 422    | API_VALIDATION_ERROR |
      | {"kind": "CONTACTS", "import_id": "00000000-0000-4000-8000-000000000000"} | 404 | API_IMPORT_NOT_FOUND |

  @R12 @lento
  Cenário: exportação grande é lida em páginas
    Dado 2500 empresas ativas, cada uma com 1 contato importado
    Quando o cliente autenticado exporta "CONTACTS"
    Então o CSV tem 2500 linhas de dados
    E o leitor de exportação buscou as linhas em pelo menos 3 páginas
    E nenhuma página teve mais de 1000 empresas

  @R13
  Cenário: contatos da empresa e dos domínios confirmados
    Dado o contato importado "financeiro@empresa-alfa.example" da empresa "Alfa"
    E o contato de site "rh@empresa-alfa.example" no domínio "empresa-alfa.example"
    E o domínio "alfa-loja.example" com vínculo CONFIRMED de origem SEARCH para a empresa "Alfa"
    E o contato de site "+552133334444" no domínio "alfa-loja.example"
    Quando o cliente autenticado exporta "CONTACTS"
    Então o CSV tem 3 linhas de dados
    E o CSV tem a linha da empresa "Alfa" com valor "financeiro@empresa-alfa.example" e origem "IMPORT"
    E o CSV tem a linha da empresa "Alfa" com valor "rh@empresa-alfa.example" e origem "SITE"
    E o CSV tem a linha da empresa "Alfa" com valor "+552133334444" e domínio "alfa-loja.example"

  # novo 2026-12-21 ADR-0005
  @R13 @R16
  Cenário: contatos do cadastro da Receita são exportados com origem REGISTRY
    Dado o contato da Receita "cadastro@empresa-alfa.example" da empresa "Alfa"
    E o contato da Receita "+552133335555" da empresa "Alfa"
    Quando o cliente autenticado exporta "CONTACTS"
    Então o CSV tem 2 linhas de dados
    E a linha de "cadastro@empresa-alfa.example" tem as colunas
      | coluna         | valor    |
      | tipo_contato   | EMAIL    |
      | origin         | REGISTRY |
      | dominio        |          |
      | vinculo_origem |          |
      | url_evidencia  |          |
      | evidencia_em   |          |
      | looks_personal | false    |
      | deobfuscated   | false    |
    E a linha de "+552133335555" tem "origin" igual a "REGISTRY"

  # novo 2026-12-21 ADR-0005
  @R13
  Cenário: contato da Receita de empresa não ativa não é exportado
    Dado a empresa "Beta" com elegibilidade "INELIGIBLE"
    E o contato da Receita "cadastro@empresa-beta.example" da empresa "Beta"
    Quando o cliente autenticado exporta "CONTACTS"
    Então o valor "cadastro@empresa-beta.example" não aparece no CSV

  # novo 2026-12-21 ADR-0005
  @R13
  Esquema do Cenário: filtro de origens restringe a exportação
    Dado o contato importado "financeiro@empresa-alfa.example" da empresa "Alfa"
    E o contato de site "rh@empresa-alfa.example" no domínio "empresa-alfa.example"
    E o contato da Receita "cadastro@empresa-alfa.example" da empresa "Alfa"
    Quando o cliente autenticado exporta "CONTACTS" com origins <origins>
    Então o CSV tem <linhas> linhas de dados
    E os valores distintos da coluna "origin" são <origens_no_csv>

    Exemplos:
      | origins            | linhas | origens_no_csv          |
      | <ausente>          | 3      | IMPORT, REGISTRY e SITE |
      | ["SITE"]           | 1      | SITE                    |
      | ["REGISTRY"]       | 1      | REGISTRY                |
      | ["IMPORT", "SITE"] | 2      | IMPORT e SITE           |

  # novo 2026-12-21 ADR-0005
  @R13
  Cenário: filtro de origens é aplicado antes da deduplicação
    Dado o contato da Receita "contato@empresa-alfa.example" da empresa "Alfa"
    E o contato de site "contato@empresa-alfa.example" no domínio "empresa-alfa.example"
    Quando o cliente autenticado exporta "CONTACTS" com origins ["REGISTRY"]
    Então o CSV tem 1 linha de dados com valor "contato@empresa-alfa.example"
    E essa linha tem "origin" igual a "REGISTRY"

  # novo 2026-12-21 ADR-0005
  @R13 @R16
  Esquema do Cenário: contato com cara de pessoa física ou desofuscado sai marcado
    Dado o contato de site "<valor>" no domínio "empresa-alfa.example" <marcacao>
    Quando o cliente autenticado exporta "CONTACTS"
    Então a linha de "<valor>" tem "looks_personal" igual a "<looks_personal>"
    E a linha de "<valor>" tem "deobfuscated" igual a "<deobfuscated>"
    E a linha de "<valor>" tem "origin" igual a "SITE"

    Exemplos:
      | valor                            | marcacao                                | looks_personal | deobfuscated |
      | joao.silva@empresa-alfa.example  | com cara de pessoa física               | true           | false        |
      | vendas@empresa-alfa.example      | desofuscado                             | false          | true         |
      | maria.souza@empresa-alfa.example | com cara de pessoa física e desofuscado | true           | true         |
      | contato@empresa-alfa.example     | sem marcação                            | false          | false        |

  # novo 2026-12-21 ADR-0005
  @R13
  Esquema do Cenário: filtro include_personal omite contatos com cara de pessoa física
    Dado o contato de site "joao.silva@empresa-alfa.example" no domínio "empresa-alfa.example" com cara de pessoa física
    E o contato de site "contato@empresa-alfa.example" no domínio "empresa-alfa.example"
    Quando o cliente autenticado exporta "CONTACTS" com include_personal <include_personal>
    Então o CSV tem <linhas> linhas de dados
    E o valor "joao.silva@empresa-alfa.example" <resultado> no CSV

    Exemplos:
      | include_personal | linhas | resultado   |
      | <ausente>        | 2      | aparece     |
      | true             | 2      | aparece     |
      | false            | 1      | não aparece |

  @R13
  Esquema do Cenário: contato de domínio sem vínculo confirmado não sai
    Dado o domínio "outro.example" com vínculo <status> de origem HEURISTIC para a empresa "Alfa"
    E o contato de site "contato@outro.example" no domínio "outro.example"
    Quando o cliente autenticado exporta "CONTACTS"
    Então o valor "contato@outro.example" não aparece no CSV

    Exemplos:
      | status          |
      | CANDIDATE       |
      | REVIEW_REQUIRED |
      | REJECTED        |

  @R13
  Cenário: contato de domínio aparece para cada empresa com vínculo confirmado
    Dado a empresa "Alfa Filial" ativa no cadastro, da mesma raiz de "Alfa"
    E o domínio "empresa-alfa.example" com vínculo CONFIRMED herdado para a empresa "Alfa Filial"
    E o contato de site "contato@empresa-alfa.example" no domínio "empresa-alfa.example"
    Quando o cliente autenticado exporta "CONTACTS"
    Então o CSV tem 2 linhas de dados com valor "contato@empresa-alfa.example"
    E a linha da empresa "Alfa Filial" tem "vinculo_herdado" igual a "true"
    E a linha da empresa "Alfa" tem "vinculo_herdado" igual a "false"

  # novo 2026-12-21 ADR-0005 (coluna "origem" passou a "origin")
  @R13
  Cenário: mesmo valor importado e publicado sai uma vez, pela origem de site
    Dado o contato importado "contato@empresa-alfa.example" da empresa "Alfa"
    E o contato de site "contato@empresa-alfa.example" no domínio "empresa-alfa.example"
    Quando o cliente autenticado exporta "CONTACTS"
    Então o CSV tem 1 linha de dados com valor "contato@empresa-alfa.example"
    E essa linha tem "origin" igual a "SITE"

  # novo 2026-12-21 ADR-0005
  @R13
  Cenário: mesmo valor do cadastro da Receita e publicado sai uma vez, pela origem de site
    Dado o contato da Receita "contato@empresa-alfa.example" da empresa "Alfa"
    E o contato de site "contato@empresa-alfa.example" no domínio "empresa-alfa.example"
    Quando o cliente autenticado exporta "CONTACTS"
    Então o CSV tem 1 linha de dados com valor "contato@empresa-alfa.example"
    E essa linha tem "origin" igual a "SITE"
    E o log da exportação conta 1 linha excluída por "duplicate"

  @R13
  Esquema do Cenário: empresa que não está ativa não é exportada
    Dado a empresa "Beta" com elegibilidade "<elegibilidade>"
    E o contato importado "contato@empresa-beta.example" da empresa "Beta"
    Quando o cliente autenticado exporta "CONTACTS"
    Então o valor "contato@empresa-beta.example" não aparece no CSV

    Exemplos:
      | elegibilidade   |
      | INELIGIBLE      |
      | NOT_IN_REGISTRY |
      | PENDING         |

  @R13 @seguranca
  Cenário: domínio compartilhado não exporta contatos mesmo com vínculo confirmado
    Dado o domínio "contabilidade.example" marcado como compartilhado
    E o domínio "contabilidade.example" com vínculo CONFIRMED de origem REGISTRY_EMAIL para a empresa "Alfa"
    E o contato de site "atendimento@contabilidade.example" no domínio "contabilidade.example"
    Quando o cliente autenticado exporta "CONTACTS"
    Então o valor "atendimento@contabilidade.example" não aparece no CSV
    E o log da exportação conta 1 linha excluída por "shared_domain"

  @R13
  Cenário: filtro por importação restringe às empresas do lote
    Dado a empresa "Gama" ativa no cadastro, de outra importação
    E o contato importado "contato@empresa-gama.example" da empresa "Gama"
    E o contato importado "financeiro@empresa-alfa.example" da empresa "Alfa"
    Quando o cliente autenticado exporta "CONTACTS" filtrando pela importação da empresa "Alfa"
    Então o CSV tem 1 linha de dados
    E o valor "contato@empresa-gama.example" não aparece no CSV

  # novo 2026-12-21 ADR-0005 (substitui "domínio do e-mail do cadastro da Receita nunca vira contato exportado")
  @R14 @privacidade
  Cenário: domínio do e-mail do cadastro da Receita, sozinho, não gera endereço
    Dado o registro da Receita da empresa "Alfa" com domínio de e-mail "empresa-alfa.example"
    E nenhum contato armazenado para a empresa "Alfa" nem para os seus domínios
    Quando o cliente autenticado exporta "CONTACTS"
    Então o CSV tem 0 linhas de dados

  @R14 @privacidade
  Cenário: endereço hipotético sem contato armazenado nunca é exportado
    Dado o contato de site "contato@empresa-alfa.example" no domínio "empresa-alfa.example"
    Quando o cliente autenticado exporta "CONTACTS"
    Então o CSV tem 1 linha de dados
    E os valores "rh@empresa-alfa.example", "ti@empresa-alfa.example" e "financeiro@empresa-alfa.example" não aparecem no CSV

  @R14 @privacidade
  Cenário: contato de site sem evidência é tratado como hipótese
    Dado um contato de site "vendas@empresa-alfa.example" no domínio "empresa-alfa.example" sem evidência associada
    Quando o cliente autenticado exporta "CONTACTS"
    Então o valor "vendas@empresa-alfa.example" não aparece no CSV
    E o log da exportação conta 1 linha excluída por "missing_evidence"

  # novo 2026-12-21 ADR-0005 (substitui "origem fora da lista permitida nunca é exportada", removido)
  @R14
  Cenário: contato importado e contato da Receita saem sem evidência de página
    Dado o contato importado "financeiro@empresa-alfa.example" da empresa "Alfa"
    E o contato da Receita "cadastro@empresa-alfa.example" da empresa "Alfa"
    Quando o cliente autenticado exporta "CONTACTS"
    Então o CSV tem 2 linhas de dados
    E o log da exportação conta 0 linhas excluídas por "missing_evidence"

  @R15 @privacidade
  Cenário: contato suprimido que ainda existe no banco não é exportado
    Dado o contato de site "contato@empresa-alfa.example" no domínio "empresa-alfa.example"
    E o contato de site "rh@empresa-alfa.example" no domínio "empresa-alfa.example"
    E o hash de "contato@empresa-alfa.example" inserido diretamente na lista de supressão
    Quando o cliente autenticado exporta "CONTACTS"
    Então o CSV tem 1 linha de dados
    E o valor "contato@empresa-alfa.example" não aparece no CSV
    E o log da exportação conta 1 linha excluída por "suppressed"

  # novo 2026-12-21 ADR-0005
  @R15 @privacidade
  Esquema do Cenário: supressão vale para qualquer origem e marcação
    Dado <contato>
    E o contato de site "rh@empresa-alfa.example" no domínio "empresa-alfa.example"
    E o hash de "bloqueado@empresa-alfa.example" inserido diretamente na lista de supressão
    Quando o cliente autenticado exporta "CONTACTS"
    Então o CSV tem 1 linha de dados
    E o valor "bloqueado@empresa-alfa.example" não aparece no CSV
    E o log da exportação conta 1 linha excluída por "suppressed"

    Exemplos:
      | contato                                                                                                        |
      | o contato da Receita "bloqueado@empresa-alfa.example" da empresa "Alfa"                                        |
      | o contato importado "bloqueado@empresa-alfa.example" da empresa "Alfa"                                         |
      | o contato de site "bloqueado@empresa-alfa.example" no domínio "empresa-alfa.example" com cara de pessoa física |
      | o contato de site "bloqueado@empresa-alfa.example" no domínio "empresa-alfa.example" desofuscado               |

  @R15 @privacidade
  Cenário: falha ao consultar a supressão interrompe a exportação
    Dado o contato de site "contato@empresa-alfa.example" no domínio "empresa-alfa.example"
    E o verificador de supressão falha com erro de banco
    Quando o cliente autenticado exporta "CONTACTS"
    Então nenhuma linha de dados é entregue
    E o log registra o evento "export.failed"

  @R15
  Esquema do Cenário: resultado tecnicamente inválido fica fora por padrão
    Dado o contato de site "<valor>" no domínio "empresa-alfa.example" com verificação "<status>"
    Quando o cliente autenticado exporta "CONTACTS" com include_invalid <include_invalid>
    Então o valor "<valor>" <resultado> no CSV

    Exemplos:
      | valor                          | status         | include_invalid | resultado    |
      | contato@empresa-alfa.example   | UNDELIVERABLE  | false           | não aparece  |
      | contato@empresa-alfa.example   | DOMAIN_INVALID | false           | não aparece  |
      | contato@empresa-alfa.example   | SYNTAX_INVALID | false           | não aparece  |
      | +5521000                       | INVALID        | false           | não aparece  |
      | contato@empresa-alfa.example   | UNDELIVERABLE  | true            | aparece      |
      | contato@empresa-alfa.example   | CATCH_ALL      | false           | aparece      |
      | contato@empresa-alfa.example   | UNKNOWN        | false           | aparece      |
      | contato@empresa-alfa.example   | NOT_CHECKED    | false           | aparece      |
      | contato@empresa-alfa.example   | DELIVERABLE    | false           | aparece      |

  # novo 2026-12-21 ADR-0005 (coluna "origem" passou a "origin"; looks_personal e deobfuscated acrescentadas)
  @R16
  Cenário: linha exportada mostra origem, departamento, status e data de verificação
    Dado o contato de site "rh@empresa-alfa.example" no domínio "empresa-alfa.example" com departamento "HUMAN_RESOURCES" e confiança 0.9
    E a evidência do contato em "https://empresa-alfa.example/contato" capturada em "2026-12-01T10:00:00Z"
    E a verificação do contato com status "DELIVERABLE" em "2026-12-10T08:30:00Z"
    Quando o cliente autenticado exporta "CONTACTS"
    Então a linha de "rh@empresa-alfa.example" tem as colunas
      | coluna                 | valor                                |
      | tipo_contato           | EMAIL                                |
      | departamento           | HUMAN_RESOURCES                      |
      | confianca_departamento | 0.90                                 |
      | origin                 | SITE                                 |
      | dominio                | empresa-alfa.example                 |
      | vinculo_origem         | INFORMED                             |
      | url_evidencia          | https://empresa-alfa.example/contato |
      | evidencia_em           | 2026-12-01T10:00:00Z                 |
      | status_validacao       | DELIVERABLE                          |
      | verificado_em          | 2026-12-10T08:30:00Z                 |
      | looks_personal         | false                                |
      | deobfuscated           | false                                |

  # novo 2026-12-21 ADR-0005
  @R16
  Cenário: cabeçalho tem as três colunas de origem e marcação e não tem a coluna antiga
    Dado o contato importado "contato@empresa-alfa.example" da empresa "Alfa"
    Quando o cliente autenticado exporta "CONTACTS"
    Então o cabeçalho do CSV tem 23 colunas
    E a coluna 10 do cabeçalho é "origin"
    E as duas últimas colunas do cabeçalho são "looks_personal" e "deobfuscated"
    E o cabeçalho do CSV não tem a coluna "origem"

  @R16
  Cenário: telefone exportado não alega linha ativa
    Dado o contato de site "+552133334444" no domínio "empresa-alfa.example" com verificação "FORMAT_VALID" e tipo de linha "FIXED"
    Quando o cliente autenticado exporta "CONTACTS"
    Então a linha de "+552133334444" tem "status_validacao" igual a "FORMAT_VALID"
    E a linha de "+552133334444" tem "tipo_linha" igual a "FIXED"
    E o cabeçalho do CSV não tem coluna com "ativo", "whatsapp" ou "titular" no nome

  @R16
  Cenário: formato do arquivo
    Dado o contato importado "contato@empresa-alfa.example" da empresa "Alfa"
    Quando o cliente autenticado exporta "CONTACTS"
    Então o CSV está em UTF-8 sem BOM
    E o separador é vírgula e todas as células estão entre aspas duplas
    E as linhas terminam com CRLF
    E o CNPJ da empresa "Alfa" sai com 14 caracteres, como texto

  @R16
  Cenário: ordem das linhas é determinística
    Dado 30 empresas ativas, cada uma com 2 contatos importados
    Quando o cliente autenticado exporta "CONTACTS" duas vezes
    Então os dois arquivos são idênticos byte a byte
    E as linhas estão ordenadas por "cnpj", depois "tipo_contato", depois "valor"

  @R17
  Cenário: score vem da função da trilha de score
    Dado o contato de site "rh@empresa-alfa.example" no domínio "empresa-alfa.example"
    E a função de score fake devolve 73 para qualquer contato
    Quando o cliente autenticado exporta "CONTACTS"
    Então a linha de "rh@empresa-alfa.example" tem "score" igual a "73"
    E a função de score fake foi chamada 1 vez

  @R17
  Cenário: filtro de score mínimo
    Dado o contato de site "rh@empresa-alfa.example" no domínio "empresa-alfa.example"
    E o contato de site "geral@empresa-alfa.example" no domínio "empresa-alfa.example"
    E a função de score fake devolve 80 para "rh@empresa-alfa.example" e 40 para "geral@empresa-alfa.example"
    Quando o cliente autenticado exporta "CONTACTS" com min_score 50
    Então o CSV tem 1 linha de dados
    E o valor "geral@empresa-alfa.example" não aparece no CSV

  @R17 @privacidade
  Cenário: score alto não supera supressão
    Dado o contato de site "rh@empresa-alfa.example" no domínio "empresa-alfa.example"
    E a função de score fake devolve 100 para qualquer contato
    E o hash de "rh@empresa-alfa.example" inserido diretamente na lista de supressão
    Quando o cliente autenticado exporta "CONTACTS"
    Então o CSV tem 0 linhas de dados

  @R18 @seguranca
  Esquema do Cenário: célula que começa com caractere de fórmula é neutralizada
    Dado a empresa "Alfa" tem a razão social <razao_social>
    E o contato importado "contato@empresa-alfa.example" da empresa "Alfa"
    Quando o cliente autenticado exporta "CONTACTS"
    Então a célula "razao_social" da empresa "Alfa" é <celula>

    Exemplos:
      | razao_social                        | celula                               |
      | "=HYPERLINK(\"http://x.example\")"  | "'=HYPERLINK(\"http://x.example\")"  |
      | "+SOMA(A1:A9)"                      | "'+SOMA(A1:A9)"                      |
      | "-2+3"                              | "'-2+3"                              |
      | "@SUM(1)"                           | "'@SUM(1)"                           |
      | "<TAB>=1+1"                         | "' =1+1"                             |
      | "<CR>=1+1"                          | "' =1+1"                             |
      | "   =1+1"                           | "'   =1+1"                           |
      | "＝1+1"                             | "'＝1+1"                             |
      | "Alfa = Beta Ltda"                  | "Alfa = Beta Ltda"                   |
      | "Alfa-Beta Ltda"                    | "Alfa-Beta Ltda"                     |

  @R18 @seguranca
  Cenário: URL de evidência e valor de contato também são neutralizados
    Dado o contato importado "+promo@empresa-alfa.example" da empresa "Alfa"
    Quando o cliente autenticado exporta "CONTACTS"
    Então a célula "valor" dessa linha é "'+promo@empresa-alfa.example"

  # novo 2026-12-21 ADR-0005
  @R18 @seguranca
  Cenário: valor de contato da Receita também é neutralizado
    Dado o contato da Receita "+cadastro@empresa-alfa.example" da empresa "Alfa"
    Quando o cliente autenticado exporta "CONTACTS"
    Então a célula "valor" dessa linha é "'+cadastro@empresa-alfa.example"
    E a célula "origin" dessa linha é "REGISTRY"

  @R18
  Cenário: telefone em E.164 estrito mantém o sinal de mais
    Dado o contato de site "+552133334444" no domínio "empresa-alfa.example"
    Quando o cliente autenticado exporta "CONTACTS"
    Então a célula "valor" dessa linha é "+552133334444"

  @R18 @seguranca
  Cenário: quebra de linha e aspas dentro da célula não criam linhas nem colunas
    Dado a empresa "Alfa" tem a razão social "Alfa \"Matriz\"<LF>=cmd,Ltda"
    E o contato importado "contato@empresa-alfa.example" da empresa "Alfa"
    Quando o cliente autenticado exporta "CONTACTS"
    Então o CSV tem 1 linha de dados
    E a linha tem exatamente o número de colunas do cabeçalho
    E a célula "razao_social" da empresa "Alfa" é "Alfa \"Matriz\" =cmd,Ltda"

  @R19 @privacidade
  Cenário: exportação não escreve contatos no log
    Dado o contato de site "rh@empresa-alfa.example" no domínio "empresa-alfa.example"
    E o contato de site "+552133334444" no domínio "empresa-alfa.example"
    Quando o cliente autenticado exporta "CONTACTS"
    Então o log registra o evento "export.completed" com "rows" 2
    E o texto "rh@empresa-alfa.example" não aparece no log
    E o texto "552133334444" não aparece no log
```

### 7.5 `tests/acceptance/t8/revisao_manual.feature`

```gherkin
# language: pt
@t8
Funcionalidade: Revisão manual por CSV exportado e reimportado
  Para decidir os vínculos que as regras não conseguiram confirmar
  Como revisor
  Quero baixar a fila de revisão, preencher a decisão e reimportar o mesmo arquivo

  Contexto:
    Dado a API configurada com a chave "chave-de-teste-0123456789abcdef0123"
    E a empresa "Alfa" ativa no cadastro
    E o domínio "alfa.example" com vínculo REVIEW_REQUIRED de origem HEURISTIC para a empresa "Alfa"

  @R20
  Cenário: fila de revisão exporta só vínculos em revisão
    Dado a empresa "Beta" ativa no cadastro
    E o domínio "beta.example" com vínculo CONFIRMED de origem INFORMED para a empresa "Beta"
    E o domínio "beta-loja.example" com vínculo REJECTED de origem SEARCH para a empresa "Beta"
    Quando o cliente autenticado exporta "REVIEW_QUEUE"
    Então a resposta tem status 200
    E a primeira linha do CSV é o cabeçalho da fila de revisão da spec
    E o CSV tem 1 linha de dados
    E a linha tem "dominio" igual a "alfa.example" e "vinculo_origem" igual a "HEURISTIC"
    E as células "decisao" e "motivo_decisao" estão vazias

  @R20
  Cenário: linha da fila traz o necessário para decidir
    Dado o vínculo em revisão tem os motivos "name_match" e "cnpj_not_found"
    E o vínculo em revisão tem a evidência "https://alfa.example/sobre" com trecho "Alfa Comércio de Peças"
    Quando o cliente autenticado exporta "REVIEW_QUEUE"
    Então a linha tem "company_domain_id" igual ao id do vínculo
    E a linha tem "motivos" igual a "name_match; cnpj_not_found"
    E a linha tem "urls_evidencia" igual a "https://alfa.example/sobre"
    E a linha tem "trecho_evidencia" igual a "Alfa Comércio de Peças"
    E a linha tem "dominio_compartilhado" igual a "false"

  @R20 @seguranca
  Cenário: trecho de evidência malicioso é neutralizado na fila
    Dado o vínculo em revisão tem a evidência "https://alfa.example/" com trecho "=cmd|' /C calc'!A0"
    Quando o cliente autenticado exporta "REVIEW_QUEUE"
    Então a linha tem "trecho_evidencia" igual a "'=cmd|' /C calc'!A0"

  @R20
  Cenário: fila de revisão não traz contatos
    Dado o contato de site "contato@alfa.example" no domínio "alfa.example"
    Quando o cliente autenticado exporta "REVIEW_QUEUE"
    Então o valor "contato@alfa.example" não aparece no CSV

  @R21
  Esquema do Cenário: valores aceitos na coluna de decisão
    Dado uma linha de decisão para o vínculo em revisão com decisao "<texto>"
    Quando as decisões são aplicadas
    Então o resultado da linha é "<resultado>"

    Exemplos:
      | texto      | resultado |
      | CONFIRMAR  | applied   |
      | confirmar  | applied   |
      | CONFIRMED  | applied   |
      | rejected   | applied   |
      |  Rejeitar  | applied   |
      | REJEITAR   | applied   |
      |            | skipped   |

  @R21
  Esquema do Cenário: linha de decisão inválida é rejeitada sem afetar as demais
    Dado uma linha de decisão <defeito>
    E uma segunda linha de decisão válida para o vínculo em revisão com decisao "REJEITAR"
    Quando as decisões são aplicadas
    Então a primeira linha é rejeitada com motivo "<motivo>"
    E a segunda linha é aplicada
    E o motivo de rejeição não contém dados da linha

    Exemplos:
      | defeito                                              | motivo                  |
      | com company_domain_id "nao-e-uuid"                   | REVIEW_INVALID_ID              |
      | com company_domain_id inexistente                    | REVIEW_LINK_NOT_FOUND          |
      | com decisao "TALVEZ"                                 | REVIEW_INVALID_DECISION        |
      | com motivo_decisao de 501 caracteres                 | REVIEW_NOTE_TOO_LONG           |
      | para um vínculo com status CONFIRMED por regra       | REVIEW_NOT_IN_REVIEW           |
      | para um vínculo com status REJECTED por regra        | REVIEW_NOT_IN_REVIEW           |

  @R21
  Cenário: o arquivo exportado, preenchido, é aceito como arquivo de decisões
    Dado o cliente autenticado exportou "REVIEW_QUEUE"
    E o revisor preencheu "decisao" com "CONFIRMAR" na linha do domínio "alfa.example"
    Quando o arquivo preenchido é convertido em linhas de decisão e aplicado
    Então o vínculo de "Alfa" com "alfa.example" fica CONFIRMED

  @R21
  Cenário: decisões conflitantes para o mesmo vínculo são todas rejeitadas
    Dado uma linha de decisão para o vínculo em revisão com decisao "CONFIRMAR"
    E uma segunda linha de decisão para o mesmo vínculo com decisao "REJEITAR"
    Quando as decisões são aplicadas
    Então as duas linhas são rejeitadas com motivo "REVIEW_CONFLICTING_DECISIONS"
    E o vínculo de "Alfa" com "alfa.example" continua REVIEW_REQUIRED

  @R22
  Cenário: confirmar manualmente
    Dado uma linha de decisão para o vínculo em revisão com decisao "CONFIRMAR" e motivo_decisao "site confere com o cartão CNPJ"
    Quando as decisões são aplicadas
    Então o vínculo de "Alfa" com "alfa.example" fica CONFIRMED
    E o vínculo tem "decided_by" igual a "HUMAN" e "rule_version" igual a "manual-v1"
    E os motivos do vínculo incluem "manual_review"
    E a empresa "Alfa" fica com estado de domínio CONFIRMED
    E nenhum item de job foi criado
    E nenhum provedor foi chamado

  @R22
  Esquema do Cenário: rejeitar manualmente recalcula o estado da empresa
    Dado <situacao>
    E uma linha de decisão para o vínculo em revisão com decisao "REJEITAR"
    Quando as decisões são aplicadas
    Então o vínculo de "Alfa" com "alfa.example" fica REJECTED
    E a empresa "Alfa" fica com estado de domínio <estado>

    Exemplos:
      | situacao                                                              | estado          |
      | a empresa "Alfa" nunca passou pela busca paga                         | FREE_EXHAUSTED  |
      | a empresa "Alfa" já passou pela busca paga                            | NOT_FOUND       |
      | a empresa "Alfa" tem outro vínculo CONFIRMED com "alfa-oficial.example" | CONFIRMED     |
      | a empresa "Alfa" tem outro vínculo REVIEW_REQUIRED com "alfa2.example"  | REVIEW_REQUIRED |

  @R22
  Cenário: reimportar o mesmo arquivo não muda nada
    Dado uma linha de decisão para o vínculo em revisão com decisao "CONFIRMAR"
    E as decisões já foram aplicadas uma vez
    Quando as decisões são aplicadas
    Então o resultado da linha é "unchanged"
    E a data de decisão do vínculo não mudou

  @R22
  Cenário: o revisor corrige a própria decisão
    Dado uma linha de decisão para o vínculo em revisão com decisao "CONFIRMAR"
    E as decisões já foram aplicadas uma vez
    E uma nova linha de decisão para o mesmo vínculo com decisao "REJEITAR"
    Quando as decisões são aplicadas
    Então o resultado da linha é "applied"
    E o vínculo de "Alfa" com "alfa.example" fica REJECTED
    E a empresa "Alfa" fica com estado de domínio FREE_EXHAUSTED

  @R22 @seguranca
  Cenário: domínio compartilhado não é confirmado por revisão
    Dado o domínio "alfa.example" marcado como compartilhado
    E uma linha de decisão para o vínculo em revisão com decisao "CONFIRMAR"
    Quando as decisões são aplicadas
    Então a linha é rejeitada com motivo "REVIEW_SHARED_DOMAIN"
    E o vínculo de "Alfa" com "alfa.example" continua REVIEW_REQUIRED

  @R22
  Cenário: confirmação manual libera os contatos do domínio na exportação
    Dado o contato de site "contato@alfa.example" no domínio "alfa.example"
    E uma linha de decisão para o vínculo em revisão com decisao "CONFIRMAR"
    E as decisões já foram aplicadas uma vez
    Quando o cliente autenticado exporta "CONTACTS"
    Então o CSV tem a linha da empresa "Alfa" com valor "contato@alfa.example" e origem "SITE"
```

### 7.6 `tests/acceptance/t8/supressao.feature`

```gherkin
# language: pt
@t8
Funcionalidade: Supressão de contatos
  Para atender oposição e bloqueio de forma definitiva
  Como responsável pela privacidade
  Quero registrar a supressão, excluir o contato armazenado e impedir que ele volte

  Contexto:
    Dado a API configurada com a chave "chave-de-teste-0123456789abcdef0123"
    E SUPPRESSION_PEPPER configurado como "pepper-de-teste-0123456789abcdef0123"
    E a empresa "Alfa" ativa no cadastro
    E o domínio "empresa-alfa.example" com vínculo CONFIRMED de origem INFORMED para a empresa "Alfa"

  @R23 @privacidade
  Cenário: supressão grava só o hash
    Quando o cliente autenticado suprime o "EMAIL" "contato@empresa-alfa.example" com motivo "OPPOSITION"
    Então a resposta tem status 201
    E a lista de supressão tem 1 registro de tipo "EMAIL" e motivo "OPPOSITION"
    E o hash gravado é o HMAC-SHA256 de "contato@empresa-alfa.example" com o pepper configurado
    E o texto "contato@empresa-alfa.example" não aparece em nenhuma coluna da lista de supressão
    E o texto "contato@empresa-alfa.example" não aparece no corpo da resposta
    E o texto "contato@empresa-alfa.example" não aparece no log

  @R23 @privacidade
  Esquema do Cenário: variações do mesmo valor geram o mesmo hash
    Dado o cliente autenticado suprimiu o "<tipo>" "<canonico>" com motivo "BLOCK"
    Quando o cliente autenticado suprime o "<tipo>" "<variacao>" com motivo "BLOCK"
    Então a resposta tem status 200
    E o corpo tem "already_suppressed" igual a true
    E a lista de supressão tem 1 registro

    Exemplos:
      | tipo  | canonico                       | variacao                          |
      | EMAIL | contato@empresa-alfa.example   | Contato@Empresa-Alfa.Example      |
      | EMAIL | contato@empresa-alfa.example   |   contato@empresa-alfa.example    |
      | PHONE | +552133334444                  | (21) 3333-4444                    |
      | PHONE | +552133334444                  | 021 3333 4444                     |
      | PHONE | +5521988887777                 | 21 98888-7777                     |

  @R23
  Esquema do Cenário: valor que não pode ser normalizado é recusado sem eco
    Quando o cliente autenticado suprime o "<tipo>" "<valor>" com motivo "OPPOSITION"
    Então a resposta tem status 422
    E o corpo é um problema com código "API_VALIDATION_ERROR"
    E o texto "<valor>" não aparece no corpo da resposta
    E a lista de supressão tem 0 registros

    Exemplos:
      | tipo  | valor                 |
      | EMAIL | sem-arroba.example    |
      | EMAIL | a@b                   |
      | PHONE | 12345                 |
      | PHONE | telefone              |

  @R24 @privacidade
  Cenário: suprimir exclui o contato de domínio, o contato importado e a verificação
    Dado a empresa "Beta" ativa no cadastro
    E o contato de site "contato@empresa-alfa.example" no domínio "empresa-alfa.example"
    E o contato importado "contato@empresa-alfa.example" da empresa "Beta"
    E a verificação do contato com status "DELIVERABLE" em "2026-12-10T08:30:00Z"
    E o contato de site "rh@empresa-alfa.example" no domínio "empresa-alfa.example"
    Quando o cliente autenticado suprime o "EMAIL" "contato@empresa-alfa.example" com motivo "OPPOSITION"
    Então a resposta tem status 201
    E o corpo tem "deleted_contacts" 2 e "deleted_checks" 1
    E não existe contato com o hash de "contato@empresa-alfa.example"
    E não existe verificação com o hash de "contato@empresa-alfa.example"
    E o contato "rh@empresa-alfa.example" continua armazenado

  @R24 @privacidade
  Cenário: evidência exclusiva do contato é apagada
    Dado o contato de site "contato@empresa-alfa.example" no domínio "empresa-alfa.example"
    E a evidência do contato tem o trecho "Fale conosco: contato@empresa-alfa.example"
    Quando o cliente autenticado suprime o "EMAIL" "contato@empresa-alfa.example" com motivo "OPPOSITION"
    Então a evidência do contato não existe mais

  @R24 @privacidade
  Cenário: evidência compartilhada é mantida com o valor removido do trecho
    Dado o contato de site "contato@empresa-alfa.example" no domínio "empresa-alfa.example"
    E a evidência do contato tem o trecho "CNPJ da Alfa. Fale conosco: contato@empresa-alfa.example"
    E a mesma evidência sustenta o vínculo da empresa "Alfa" com o domínio "empresa-alfa.example"
    Quando o cliente autenticado suprime o "EMAIL" "contato@empresa-alfa.example" com motivo "OPPOSITION"
    Então a evidência continua existindo e ligada ao vínculo
    E o trecho da evidência é "[suprimido]"
    E o vínculo da empresa "Alfa" com o domínio "empresa-alfa.example" continua CONFIRMED

  @R24
  Cenário: falha no meio da supressão não deixa estado parcial
    Dado o contato de site "contato@empresa-alfa.example" no domínio "empresa-alfa.example"
    E a gravação da supressão falha com erro de banco depois de apagar o contato
    Quando o cliente autenticado suprime o "EMAIL" "contato@empresa-alfa.example" com motivo "OPPOSITION"
    Então a resposta tem status 500
    E a lista de supressão tem 0 registros
    E o contato "contato@empresa-alfa.example" continua armazenado

  @R25
  Cenário: repetir a supressão é idempotente e limpa o que tiver reaparecido
    Dado o cliente autenticado suprimiu o "EMAIL" "contato@empresa-alfa.example" com motivo "OPPOSITION"
    E um contato de site "contato@empresa-alfa.example" foi inserido diretamente no banco depois da supressão
    Quando o cliente autenticado suprime o "EMAIL" "contato@empresa-alfa.example" com motivo "BLOCK"
    Então a resposta tem status 200
    E o corpo tem "already_suppressed" igual a true
    E o corpo tem "deleted_contacts" 1
    E a lista de supressão tem 1 registro de tipo "EMAIL" e motivo "OPPOSITION"

  @R25
  Cenário: suprimir valor nunca visto também funciona
    Quando o cliente autenticado suprime o "PHONE" "+5521988887777" com motivo "BLOCK"
    Então a resposta tem status 201
    E o corpo tem "deleted_contacts" 0 e "deleted_checks" 0
    E a lista de supressão tem 1 registro de tipo "PHONE" e motivo "BLOCK"

  @R26 @privacidade
  Esquema do Cenário: verificador de supressão responde pelo valor normalizado
    Dado o cliente autenticado suprimiu o "<tipo>" "<suprimido>" com motivo "OPPOSITION"
    Quando o verificador de supressão é consultado com o "<tipo>" "<consultado>"
    Então o verificador responde <resposta>

    Exemplos:
      | tipo  | suprimido                     | consultado                    | resposta |
      | EMAIL | contato@empresa-alfa.example  | contato@empresa-alfa.example  | sim      |
      | EMAIL | contato@empresa-alfa.example  | rh@empresa-alfa.example       | não      |
      | PHONE | +552133334444                 | +552133334444                 | sim      |
      | PHONE | +552133334444                 | +552133335555                 | não      |

  @R26 @privacidade
  Cenário: tipo faz parte da chave de supressão
    Dado o hash de "+552133334444" inserido diretamente na lista de supressão com tipo "EMAIL"
    Quando o verificador de supressão é consultado com o "PHONE" "+552133334444"
    Então o verificador responde não

  @R26
  Cenário: consulta em lote devolve só os valores suprimidos
    Dado o cliente autenticado suprimiu o "EMAIL" "contato@empresa-alfa.example" com motivo "OPPOSITION"
    Quando o verificador de supressão filtra os e-mails "contato@empresa-alfa.example", "rh@empresa-alfa.example" e "ti@empresa-alfa.example"
    Então o verificador devolve exatamente o e-mail "contato@empresa-alfa.example"
    E o verificador fez 1 consulta ao banco

  @R26 @seguranca
  Cenário: verificador de supressão falha fechado
    Dado o banco de dados está inacessível
    Quando o verificador de supressão é consultado com o "EMAIL" "contato@empresa-alfa.example"
    Então o verificador levanta erro
    E o verificador não responde "não suprimido"

  @R26 @privacidade
  Cenário: contato suprimido não volta a ser gravado pelo repositório
    Dado o cliente autenticado suprimiu o "EMAIL" "contato@empresa-alfa.example" com motivo "OPPOSITION"
    Quando o repositório de contatos recebe o contato de site "contato@empresa-alfa.example" para o domínio "empresa-alfa.example"
    Então nenhum contato é gravado
    E o repositório não devolve identificador de contato

  # novo 2026-12-21 ADR-0005 (exemplo da T2 acrescentado)
  @R26 @privacidade @pendente
  Esquema do Cenário: etapas do pipeline consultam a supressão antes de agir
    Dado o cliente autenticado suprimiu o "EMAIL" "contato@empresa-alfa.example" com motivo "OPPOSITION"
    Quando <etapa> encontra "contato@empresa-alfa.example"
    Então <efeito>

    Exemplos:
      | etapa                                   | efeito                                                |
      | a importação de empresas (T1)           | o contato não é gravado e o log da importação conta 1 contato suprimido |
      | a gravação dos contatos do cadastro da Receita (T2) | o contato não é gravado                   |
      | o crawl do domínio (T4)                 | o contato não é gravado e o contador "contacts.suppressed" do job sobe  |
      | a verificação paga de e-mail (T6)       | o verificador de e-mail não é chamado                 |
```

## 8. Testes unitários obrigatórios (TDD)

Sem banco e sem rede. Arquivos em `tests/unit/t8/`.

### `test_csv_safety.py` — `sanitize_cell` (R18)

| Entrada | Saída |
|---|---|
| `None` | `""` |
| `""` | `""` |
| `"Alfa Ltda"` | `"Alfa Ltda"` |
| `"=1+1"`, `"+1"`, `"-1"`, `"@x"` | prefixadas com `'` |
| `"\t=1"`, `"\r=1"`, `"\n=1"` | `"' =1"` |
| `"  -1"` | `"'  -1"` |
| `"＝1"`, `"＋1"`, `"－1"`, `"＠x"` | prefixadas com `'` |
| `"a=b"`, `"a-b"`, `"a@b.example"` | inalteradas |
| `"a\r\nb\tc"` | `"a b c"` |
| `"a\x00b\x1bc"` | `"abc"` |
| `"'=1"` | `"'=1"` (começa com apóstrofo: não é marcada, não duplica) |
| `"+552133334444"` com `e164_phone=True` | inalterada |
| `"+552133334444"` com `e164_phone=False` | `"'+552133334444"` |
| `"+55 21 3333-4444"` com `e164_phone=True` | `"'+55 21 3333-4444"` (não casa com E.164 estrito) |
| `"+1+1"` com `e164_phone=True` | `"'+1+1"` |

Propriedade (hypothesis): para todo texto, a saída não contém CR, LF nem tabulação; e o primeiro caractere depois de espaços nunca está no conjunto perigoso, salvo no caso E.164. Idempotência: `sanitize_cell(sanitize_cell(x)) == sanitize_cell(x)`.

(ADR-0007, P1) Coluna `motivos` da fila de revisão (junção por item): `["name_match", "=cmd|' /C calc'!A0"]` → `"name_match; '=cmd|' /C calc'!A0"`; `["=1", "manual_review"]` → `"'=1; manual_review"`; `["manual_note: a\nb"]` → `"manual_note: a b"`; lista vazia → `""`.

### `test_csv_stream.py` — `encode_csv` (R12, R16)

- Cabeçalho mais zero linhas: uma linha, terminada em CRLF.
- Célula com `"`, vírgula e ponto e vírgula: aspas dobradas, uma célula ao reler com `csv.reader`.
- Todas as células entre aspas; saída UTF-8 sem BOM; acentos preservados.
- Linha com número de células diferente do cabeçalho: `ValueError` (erro de programação, não é silenciado).
- O gerador produz bytes de forma incremental (consumir a primeira parte não consome o iterador de linhas inteiro).

### `test_auth.py` — `check_api_key` (R1)

- Chave certa passa; ausente, vazia, errada, prefixo, sufixo a mais e caixa diferente levantam o mesmo `ApiError(API_UNAUTHORIZED)`.
- `API_KEY` vazia na configuração recusa inclusive cabeçalho vazio.
- Chave com caracteres não ASCII não quebra (comparação sobre o resumo SHA-256).
- A função de comparação usada é `hmac.compare_digest` (teste com `monkeypatch` conta as chamadas: exatamente uma por requisição, com argumentos de mesmo comprimento).

### `test_errors.py` — problemas (R2)

- Cada `ApiError` da tabela da seção 10 gera `Problem` com `type`, `title`, `status` e `code` corretos.
- `RequestValidationError` com `input` contendo e-mail: o problema não contém o e-mail; `errors[].loc` e `code` preservados.
- Exceção genérica com segredo na mensagem: 500 `API_INTERNAL_ERROR`, sem a mensagem.
- `Problem` rejeita campo extra.

### `test_schemas.py` (R5, R7, R12, R23)

- `JobCreateRequest`: padrões; `budget_usd` aceita `"0"`, `"0.5"`, `"20.00"`; recusa número JSON, negativo, 3 casas, `"NaN"`, `"1e3"`; `max_companies` recusa 0, negativo, booleano e texto; campo extra recusado; booleano como texto recusado.
- Serialização de dinheiro (`Money`): `Decimal("9.2")` sai `"9.20"`.
- Teto de entrada (D8-3): `budget_usd` `"999999.99"` aceito; `"1000000.00"`, `"1000000"` e `"9999999999.99"` recusados (erro de validação em `budget_usd`, sem eco do valor).
- Serialização de `UsdAmount` (D8-3), uma linha por caso: `Decimal("0.500000")` → `"0.50"`; `Decimal("1.25")` → `"1.25"`; `Decimal("0")` e `Decimal("0E-6")` → `"0.00"`; `Decimal("0.003900")` → `"0.0039"`; `Decimal("0.005")` → `"0.005"`; `Decimal("12.345678")` → `"12.345678"`; `Decimal("0.0000001")` → `"0.00"` (quantiza em 6 casas); nenhuma saída em notação científica. `JobStatusResponse` com `reserved_usd=Decimal("0.003900")` e `spent_usd=Decimal("0.011700")` valida e serializa `"0.0039"` e `"0.0117"`.
- `ExportRequest`: `REVIEW_QUEUE` com `types`, `departments`, `min_score` diferente de 0 ou `include_invalid=true` é recusado; lista vazia em `types` é recusada.
- `ExportRequest` (ADR-0005): padrões `origins is None` e `include_personal is True`; `origins=["SITE","REGISTRY"]` aceito; `origins=[]` recusado; `origins=["RECEITA"]` recusado; `include_personal="nao"` e `include_personal=0` recusados (booleano estrito); `REVIEW_QUEUE` com `origins` preenchido ou com `include_personal=false` é recusado.
- `SuppressionRequest`: `value` com 2 e com 321 caracteres recusado; `reason` fora do enum recusado.

### `test_idempotency.py` (R6)

- Validação do formato da chave (tabela de casos do cenário, mais limite exato de 128).
- Impressão digital: igual quando `budget_usd` é `"20"` e `"20.00"`; diferente quando muda qualquer opção, `max_companies` ou `import_id`; `budget_usd` ausente equivale ao padrão configurado.
- Função pura de decisão `(criado, impressão do pedido, impressão do job existente)`: `criado=True` → criado; `criado=False` e impressões iguais → repetição; `criado=False` e impressões diferentes → conflito.

### `test_upload_limits.py` (R4)

- `Content-Length` acima do limite mais folga: 413 sem consumir o fluxo.
- Fluxo sem `Content-Length`: lê blocos e para no primeiro que ultrapassa; nunca acumula mais que limite mais um bloco.
- Exatamente no limite: aceito.
- Sanitização do nome: `"../../etc/base de clientes.csv"` vira `"base_de_clientes.csv"`; `"C:\\tmp\\a.csv"` vira `"a.csv"`; vazio vira `"upload.csv"`; nome de 300 caracteres é cortado em 100.
- Máscara do nome (D8-5), função pura `safe_upload_filename(raw: str) -> str`: `"campanha-restaurantes-RJ-20261222.csv"` → **igual** (nome de campanha do ADR-0009 preservado); `"lista joao.silva@empresa.example.csv"` → o resultado não contém `joao.silva` nem `@`; `"clientes 21 98888-7777.csv"` → o resultado não contém `98888` nem `7777`; `"cpf 123.456.789-01.csv"` → o resultado não contém `123`, `456` nem `789`; em todos os casos o resultado casa `^[A-Za-z0-9._-]{1,100}$`. O nome original não aparece em `log_lines`.

### `test_contact_row.py` — montagem da linha (R13 a R17)

- Linha `SITE` completa: 23 células na ordem de `CONTACT_EXPORT_COLUMNS`; `CONTACT_EXPORT_COLUMNS[9] == "origin"`, `CONTACT_EXPORT_COLUMNS[-2:] == ("looks_personal", "deobfuscated")` e `"origem"` não está na tupla.
- Linha `IMPORT`: colunas 11 a 15 vazias. Linha `REGISTRY`: `origin == "REGISTRY"`, colunas 11 a 15 vazias, sem evidência e **não** excluída por `missing_evidence`.
- `looks_personal` e `deobfuscated`: `True` → `"true"`, `False` → `"false"`, nas quatro combinações; nunca célula vazia.
- Sem `contact_checks`: `NOT_CHECKED` para e-mail, `UNKNOWN` para telefone, `verificado_em` vazio.
- Deduplicação `IMPORT` e `SITE`: fica `SITE`; `REGISTRY` e `SITE`: fica `SITE` (motivo `duplicate`); dois domínios: fica o de menor `fqdn`.
- Motivos de exclusão: `missing_evidence`, `shared_domain`, `duplicate`, `suppressed`, `invalid`, `below_min_score`, contados em `ExportStats`. O motivo `origin_not_allowed` não existe (ADR-0005): nenhum valor de `ContactOrigin` é excluído pela origem.
- Filtros (função pura que monta as condições da consulta a partir de `ContactExportFilters`): `origins=None` → sem condição de origem; `origins={REGISTRY}` → só `REGISTRY`; `include_personal=True` → sem condição; `include_personal=False` → condição `looks_personal IS FALSE`. Contato fora do filtro não soma em `ExportStats.excluded`.
- `identity_basis` para `origin = REGISTRY` → `IMPORTED` (linha 1b de R17); `published_on_company_domain` falso para `REGISTRY`.
- Evidência redigida por supressão de outro contato (D8-4): contato `SITE` cuja evidência tem `source_url == REDACTED_URL` (`"about:suprimido"`) e `excerpt == REDACTED` (`"[suprimido]"`) → a linha **sai**, não soma `missing_evidence`, `url_evidencia` é `""`, `evidencia_em` preenchida, e o `ContactScoreInput` vai com `has_evidence=True`; nenhuma célula da linha contém `about:suprimido` nem `[suprimido]`. Fila de revisão: vínculo com URLs `["about:suprimido", "https://alfa.example/sobre"]` → `urls_evidencia == "https://alfa.example/sobre"`; evidência mais recente com trecho `"[suprimido]"` → `trecho_evidencia == ""`.
- `ContactScoreInput` recebe `looks_personal` e `deobfuscated` iguais aos de `contacts` (as quatro combinações).
- Ordem das exclusões: contato suprimido com score 100 é excluído como `suppressed` e o scorer não é chamado para ele.
- `confianca_departamento` formatada com 2 casas; datas com sufixo `Z`.
- `identity_basis` (função pura sobre origem, `decided_by`, `inherited` e conjunto de tipos de evidência do vínculo): as 7 linhas da tabela de R17, uma por caso, mais: `inherited=true` com evidência `CNPJ_EXACT` → `CNPJ_ROOT` (linha 3 vem antes da 4); `RULE` com `CNPJ_SAME_ROOT` e `CNPJ_EXACT` juntas → `CNPJ_EXACT`; dois vínculos (um `LLM`, um `RULE` com `CNPJ_EXACT`) → `CNPJ_EXACT`.
- Demais campos de `ContactScoreInput`: `published_on_company_domain` verdadeiro para telefone de site e para e-mail no domínio registrável do site, falso para e-mail de outro domínio e para origem `IMPORT`; `suppressed=False`; confiança nula → `0.0`; `now` igual em todas as linhas.

### `test_review_decisions.py` (R21, R22)

- Validação pura de linha (sem banco): UUID, vocabulário de `decisao` (os dois), tamanho do motivo, conflito e repetição dentro do arquivo → resultado e código `REVIEW_*`.
- Tabela de validação de R21 inteira, uma linha por caso (parametrizado), com as funções de repositório trocadas por dublês em memória (`monkeypatch` de `get_link_by_id`, `decide_link`, `recompute_company_domain_state`); correção da própria decisão humana nos dois sentidos.
- `decide_link` recebe `decided_by=HUMAN`, `rule_version="manual-v1"` e preserva `kind`, `source`, `inherited` e `confidence`; `recompute_company_domain_state` é chamado com `force=True` uma vez por decisão aplicada e nenhuma vez para `unchanged`, `skipped` e `rejected`.
- A função não chama `commit`, `rollback` nem `begin` na sessão recebida.
- Ordem de travas (D8-2): `get_link_by_id` é sempre chamado **sem** `for_update=True` (o dublê falha o teste se receber `for_update=True`); com três linhas `applied` cujos vínculos têm `company_id` em ordem decrescente no arquivo, `decide_link` é chamado em ordem **crescente** de `(company_id, domain_id, company_domain_id)` e `report.outcomes` continua na ordem do arquivo (linhas 2, 3, 4).
- `decide_link` devolvendo `False` (dublê) → a linha sai `rejected` com `REVIEW_NOT_IN_REVIEW` e `recompute_company_domain_state` não é chamado para ela.
- Entrada montada com os campos reais de `ReviewDecisionRow`: `ReviewDecisionRow(line=2, company_domain_id="…", decision_raw="CONFIRMAR", note=None)`; `note` de 501 caracteres → `REVIEW_NOTE_TOO_LONG`; de 500 → segue.
- Reaplicação: `unchanged` e nenhuma escrita.
- `manual_note` cortado em 200 caracteres; nota vazia não acrescenta motivo.
- (ADR-0007, P1) Montagem de `reasons` (R22): nota com `\n`, `\t` ou `\x00` entra com espaço no lugar (ou sem o caractere) e `decide_link` nunca recebe caractere de controle; motivos atuais com `manual_review` e `manual_note: antiga` saem e entram os novos (sem empilhar); vínculo com 10 motivos atuais mais os dois novos fica com 10, perdendo os mais antigos; nota composta só de controles não acrescenta item. Com `decide_link` real (banco), a escrita com a lista montada **não** levanta `ValueError`.
- A tabela de recálculo de `domain_state` de R22 é conferida com banco, nos cenários (a função é da Fase 0).

### `test_suppression_service.py` (R23 a R25)

Com `add_suppression` trocado por dublê que registra os argumentos:

- `suppress_contact` chama `add_suppression` uma vez com o valor **normalizado**, o tipo, o motivo, `pepper=deps.settings.pepper` e `now=deps.clock.now()`.
- Variações de caixa, espaços e formato de telefone chegam ao repositório com o mesmo valor normalizado.
- Valor inválido (`normalize_*` devolve `None`): `InvalidContactValue`; `add_suppression` não é chamado; a mensagem da exceção não contém o valor.
- `SuppressionOutcome(created=False, ...)` → resposta com `already_suppressed=True` e status 200; `created=True` → 201; os quatro contadores são copiados.
- Exceção no repositório propaga e a transação não é confirmada.
- `add_suppression` (dublê) levantando `ValueError("valor de supressão inválido")` → `InvalidContactValue` (a rota responde 422, não 500); a transação não é confirmada.
- Telefone que normaliza para menos de 10 dígitos → `InvalidContactValue` sem chamar `add_suppression`.

(Hash, exclusão de contato e verificação, e redação de evidência — o trecho inteiro vira `[suprimido]`, D8-1 — são testados pela Fase 0 em `add_suppression`; os cenários R23 a R25 conferem o resultado de ponta a ponta.)

### `test_suppression_checker.py` (R26)

Com `suppressed_hashes` trocado por dublê:

- `is_suppressed` calcula `value_hash(valor, pepper)` e consulta com o tipo; mesmo valor com outro tipo não casa.
- `filter_suppressed` com lista vazia não consulta; com 3 e-mails faz uma consulta; com e-mails e telefones faz duas; devolve pares `(tipo, valor)`, nunca hashes.
- Erro do repositório propaga; nunca vira `False` nem conjunto vazio.
- `build_suppression_checker(settings, session_factory=...)` devolve um objeto que satisfaz o protocolo `SuppressionChecker`.

### `test_logging_privacy.py` (R1, R19, R23)

- Percorre os eventos de log emitidos em um fluxo completo (upload, job, exportação, supressão) com fakes e afirma que nenhum registro contém `@`, sequência de 8 ou mais dígitos, a chave de API ou o pepper.

## 9. Fixtures

Em `tests/fixtures/t8/`, todas fictícias (domínios `.example`, CNPJs gerados por `tests/fixtures/cnpj.py`):

| Arquivo | Conteúdo |
|---|---|
| `uploads/empresas_pequeno.csv` | 4 linhas no formato do README §6.1 |
| `uploads/empresas_com_linha_invalida.csv` | 2 linhas; a segunda com CNPJ inválido e o e-mail `contato@empresa-beta.example` |
| `uploads/sem_coluna_cnpj.csv` | cabeçalho sem `cnpj` |
| `uploads/decisoes_validas.csv` | cabeçalho mínimo (`company_domain_id,decisao,motivo_decisao`) e 2 linhas com UUIDs de marcador |
| `review/fila_preenchida_excel.csv` | fila exportada regravada por planilha: BOM, ponto e vírgula, sem aspas, coluna extra |
| `review/decisoes_conflitantes.csv` | mesmo id com `CONFIRMAR` e `REJEITAR` |
| `export/celulas_maliciosas.json` | lista de pares entrada e saída esperada de `sanitize_cell` (usada pelo teste parametrizado) |
| `export/contatos_esperado.csv` | arquivo de referência byte a byte para o cenário de formato |

Construtores de dados (`tests/acceptance/t8/factories.py`): empresa, domínio, vínculo, contato de site com evidência (com os parâmetros `looks_personal` e `deobfuscated`, padrão `False`), contato importado, contato da Receita (`origin = REGISTRY`, da empresa, sem evidência; ADR-0005), verificação, job com itens. Usam os repositórios da Fase 0. O arquivo de referência `export/contatos_esperado.csv` tem as 23 colunas de R16.

## 10. Erros, limites e observabilidade

### Códigos de problema

| `code` | HTTP | `title` | Retentável pelo cliente |
|---|---|---|---|
| `API_UNAUTHORIZED` | 401 | Chave de API ausente ou inválida | Não |
| `API_MALFORMED_REQUEST` | 400 | Requisição malformada (JSON inválido) | Não |
| `API_IDEMPOTENCY_KEY_REQUIRED` | 400 | Cabeçalho Idempotency-Key obrigatório | Não |
| `API_IDEMPOTENCY_KEY_INVALID` | 400 | Cabeçalho Idempotency-Key inválido | Não |
| `API_NOT_FOUND` | 404 | Recurso não encontrado | Não |
| `API_IMPORT_NOT_FOUND` | 404 | Importação não encontrada | Não |
| `API_JOB_NOT_FOUND` | 404 | Job não encontrado | Não |
| `API_METHOD_NOT_ALLOWED` | 405 | Método não permitido | Não |
| `API_IDEMPOTENCY_KEY_CONFLICT` | 409 | Chave de idempotência já usada com outro pedido | Não |
| `API_IMPORT_NOT_READY` | 409 | Importação não aceita job | Não |
| `API_JOB_NOT_CANCELLABLE` | 409 | Job já encerrado | Não |
| `API_PAYLOAD_TOO_LARGE` | 413 | Corpo acima do limite | Não |
| `API_UNSUPPORTED_MEDIA_TYPE` | 415 | Tipo de conteúdo não aceito | Não |
| `API_VALIDATION_ERROR` | 422 | Dados inválidos | Não |
| `IMPORT_*` (código de arquivo vindo da T1; spec 01 R15) | 422 | Arquivo CSV ilegível | Não |
| `API_INTERNAL_ERROR` | 500 | Erro interno | Sim |
| `API_SERVICE_UNAVAILABLE` | 503 | Serviço indisponível | Sim |
| `API_ESTIMATE_UNAVAILABLE` | 503 | Estimativa indisponível | Não, até corrigir a configuração |

Todos são `error_code` no formato da spec 00 §5.1.3 (maiúsculas, prefixo `API_`; os `IMPORT_*` são da T1 e passam como chegam). Os códigos `REVIEW_*` de R21 não são códigos de problema HTTP: aparecem só como `reason` em `rejected_report`. A T8 não define código com prefixo `EXPORT_` nem `SUPPRESSION_` (erro de exportação depois do primeiro byte não tem corpo; valor de supressão inválido é `API_VALIDATION_ERROR`).

### Limites

| Limite | Valor | Onde |
|---|---|---|
| Tamanho do upload | 10.485.760 bytes (10 MiB) | `MAX_UPLOAD_BYTES` (`app.domain.constants`; não é variável de ambiente) |
| Corpo JSON | 65.536 bytes | `MAX_JSON_BODY_BYTES` (`app.domain.constants`) |
| Itens em `rejected_report` na resposta | 1000 | constante da trilha |
| Itens em `rejected_report` gravados | 10.000 | `REJECTED_REPORT_MAX_ENTRIES` (Fase 0) |
| Empresas por página de exportação | 500 | `EXPORT_PAGE_SIZE` (`app.domain.constants`) |
| `Idempotency-Key` | 128 caracteres | constante |
| `budget_usd` de entrada | 2 casas, máximo `999999.99` | `Money` (D8-3) |
| Valores de reservado, gasto e custo por provedor na saída | 2 a 6 casas | `UsdAmount` (D8-3) |
| Nome de arquivo do upload | 100 caracteres, `[A-Za-z0-9._-]`, mascarado | R4 item 3 (D8-5) |
| `motivo_decisao` | 500 caracteres (200 gravados) | constante |
| Timeout do `SELECT 1` de `/health` | 2 s | constante |

### Logs (JSON estruturado)

| Evento | Campos |
|---|---|
| `api.request` | `request_id`, método, rota (modelo, não o caminho bruto), status, duração, bytes |
| `api.auth_failed` | `request_id`, método, rota |
| `import.uploaded` | `import_id`, `kind`, bytes, `row_count`, `accepted_count`, `rejected_count` |
| `job.created`, `job.replayed`, `job.estimated`, `job.cancelled` | `job_id` (quando há), `import_id`, opções, `budget_usd` |
| `export.started`, `export.completed`, `export.failed` | tipo, filtros, `rows`, `excluded`, duração |
| `review.decisions_applied` | `applied`, `unchanged`, `skipped`, `rejected` |
| `suppression.applied` | tipo, `reason`, `already_suppressed`, contagens de exclusão |

**Nunca é logado:** chave de API, pepper, corpo de requisição, valor de contato (nem em `suppression.applied`), `value_hash` completo, razão social, nome de arquivo original, trecho ou URL de evidência, `motivo_decisao`, mensagem de exceção de banco com parâmetros.

### Contadores

A T8 não roda dentro de um job, não devolve `StepResult` e não escreve em `jobs.counters`; não usa nenhuma chave do catálogo da spec 00 §10. Os números de supressão e revisão saem de `suppression_list`, de `company_domains`, do `SuppressionOutcome` devolvido pela API e dos logs acima. Dentro de job, quem conta contato barrado por supressão é a T4, com `contacts.suppressed`.

## 11. Segurança e privacidade

| Risco | Controle | Coberto por |
|---|---|---|
| Descoberta da chave por tempo de resposta | Comparação em tempo constante sobre resumos de mesmo comprimento (R1) | `test_auth.py`; cenário R1 |
| Enumeração por diferença de mensagem | 401 idêntico para todas as falhas (R1) | cenário R1 |
| Vazamento de dado em erro | Problemas sem eco de entrada nem texto de exceção (R2) | cenários R2; `test_errors.py` |
| Exaustão de memória ou disco por upload | Limite por `Content-Length` e por contagem (R4); corpo JSON limitado (R11) | cenários R4, R11 |
| Travessia de caminho pelo nome do arquivo | Nome reduzido e nunca usado como caminho (R4) | cenário R4; `test_upload_limits.py` |
| Gasto duplicado por repetição de requisição | Idempotência com `UNIQUE` (R6) | cenários R6 |
| Superfície exposta em produção | OpenAPI desligada e segredo ausente impede a subida, ambos na Fase 0 (R10) | cenários R10 |
| Formula injection em planilha | `sanitize_cell` em toda célula (R18) | cenários R18, R20; `test_csv_safety.py` |
| Injeção de linhas ou colunas no CSV | Aspas em todas as células, quebras trocadas por espaço (R16, R18) | cenário R18 |
| Exportar hipótese (endereço que nenhuma fonte forneceu) | Só sai o que está em `contacts`; contato de site exige evidência com URL (R14) | cenários R14 |
| Contato de origem `REGISTRY` ou com cara de pessoa física usado sem critério | Não é bloqueado (ADR-0005): sai com `origin`, `looks_personal` e `deobfuscated` visíveis em toda linha, e o operador filtra com `origins` e `include_personal` (R13, R16). A base legal do uso é dos sócios (ADR-0005, "Consequências"; README §4) | cenários R13, R16 |
| Exportar contato suprimido, de qualquer origem | Consulta por página, falha fechada (R15) | cenários R15, R17 |
| Exportar contato de terceiro (domínio compartilhado) | Exclusão mesmo com vínculo confirmado (R13); revisão não confirma (R22) | cenários R13, R22 |
| Valor suprimido guardado em claro | Só o hash; redação de trechos; sem eco (R23, R24) | cenários R23, R24 |
| Reentrada de contato suprimido | Três barreiras: verificador, repositório atômico, exportação (R26, R15) | cenários R25, R26 |
| Supressão sem segredo configurado | Não acontece: `Settings.pepper` nunca é vazio e produção não sobe sem `SUPPRESSION_PEPPER` (R10, R23) | cenário R10 |
| Dados pessoais em log | Lista do que nunca é logado (seção 10) | `test_logging_privacy.py`; cenários R1, R19, R23 |
| Injeção de SQL | Só consultas parametrizadas do SQLAlchemy; nenhum SQL montado com texto do cliente | revisão de segurança |
| Injeção de cabeçalho ou log por `X-Request-ID` | Expressão regular estrita, senão UUID do servidor (R11) | cenário R11 |

Itens que o `revisor-seguranca` confere além dos testes: nenhuma rota fora das 7; nenhuma dependência nova; `Content-Disposition` com nome gerado pelo servidor; ausência de `print` e de `repr` de modelos com `value`; HTTPS e restrição de rede ficam na infraestrutura (README §14; regra de rede do Compose e filtro de destino no host, ADR-0003 D14 e spec 00 §3.3), fora do código da trilha.

## 12. Pedidos à Fase 0

Os 18 pedidos originais foram atendidos pela spec 00 com os nomes dela (adotados acima) ou negados com alternativa: constantes `MAX_UPLOAD_BYTES`, `MAX_JSON_BODY_BYTES`, `EXPORT_PAGE_SIZE`; segredos em `SecretStr` e validados em `Settings`; `build_router(deps)` no lugar de `setup.py`; `SuppressionChecker` por valor normalizado, com `filter_suppressed`; `import_companies`/`import_review_decisions` → `ImportSummary` no lugar de `CsvImporter`; `estimate_job(deps, ...)`, `cancel_job(deps, job_id)`, `create_job -> (id, criado)`; tipos de revisão e caminho fixo `apply_review_decisions` (`deps.review_applier`); `score_contact` e a tabela de `identity_basis`; `add_suppression` fazendo a exclusão completa (contato, verificação, evidência ou redação); `upsert_contact` atômico; `get_link_by_id(for_update=True)`, `decide_link`, `recompute_company_domain_state(force=True)`; enums únicos; `FakeCsvImporter` e `FakeJobEstimator` negados (dublês locais em `ApiServices`). Continua pendente:

1. **Cancelar job já `CANCELLED`. — Atendido (ADR-0004, V05; 2026-12-21).** O dono decidiu: HTTP **200** quando o job já está `CANCELLED` (idempotente) e 409 só para `COMPLETED`, `COMPLETED_WITH_ERRORS` e `FAILED`. A spec 00 §5.9 adota o texto de R9. Nada pendente; o número do item fica para não renumerar os seguintes.
2. **Tamanho mínimo dos segredos. — Atendido em parte pelo código; o resto aprovado (2026-12-22).** O pepper fraco (menos de 32 bytes ou igual ao de desenvolvimento → `CONFIG_WEAK_SECRET`) e o `CRAWLER_USER_AGENT` obrigatório em produção **já existem** em `app/core/settings.py` (ADR-0006, P6). Sobra só o tamanho mínimo de `API_KEY` em produção: pedido `docs/pedidos/f0-002-api-key-minimo.md` (P8-1), **aprovado pelo dono em 2026-12-22 e em implementação por outro agente**. A T8 não edita `app/core/settings.py`.
3. **Conferência da tabela de `identity_basis`.** A spec 00 §5.4.11 pede conferência das specs 05 e 08: pela 08 está conferida e reproduzida em R17 sem mudança. Depende de a T3 ligar ao vínculo, com `attach_evidence`, as evidências `CNPJ_EXACT` e `CNPJ_SAME_ROOT` (sem isso, todo vínculo por regra vira `TWO_SIGNALS`).
4. **Nomes de campo de `ReviewDecisionRow` e classes de `app.repositories.models`.** Os campos reais de `ReviewDecisionRow` estão agora em 5.3 (`line`, `company_domain_id`, `decision_raw`, `note`). Nenhuma ação pedida.
5. **Steps compartilhados.** `a empresa "…" ativa no cadastro` (um passo só, cria e marca) é da T8; a spec 00 §9.2 tem a forma em dois passos (`a empresa "{nome}" com um CNPJ válido` + `a empresa "{nome}" está ativa no cadastro`). Nenhum step novo é pedido.
6. **Contratos do ADR-0005 (em edição na spec 00, 2026-12-21).** Esta spec usa, com estes nomes: `ContactOrigin.REGISTRY`; as colunas `contacts.looks_personal` e `contacts.deobfuscated` (booleanas, não nulas, padrão falso) e os campos de mesmo nome na entrada de `upsert_contact`; a restrição `origin_owner` de `contacts` aceitando `REGISTRY` com `company_id` preenchido. **Respondido (2026-12-22, M8-3); nada pendente:** (a) a spec 00 §5.4.11, linha 1a, fixa `IMPORTED` para contato `REGISTRY` (provisório) — é a linha 1b de R17; (b) `ContactScoreInput` **já tem** `looks_personal` e `deobfuscated` (`app/domain/models.py`) e R17 os passa; (c) a unicidade é `(company_id, type, normalized_value)` e `upsert_contact` **não troca `origin`** no conflito: vale a primeira gravação (`app/repositories/contacts.py`; R13).

Pedidos condicionais que **não** foram abertos, porque o dono ficou com a proposta recomendada: P8-2 (auxiliar em `app/repositories/company_domains.py` que travasse a empresa primeiro — desnecessário com D8-2) e a troca parcial do trecho em `app/repositories/suppression.py` (desnecessária com D8-1).

Terceiros a validar antes de codar (auditoria, seção "Terceiros"): a forma de sobrescrever `APIRoute.get_route_handler`, o limite de tamanho do corpo e o upload multipart em fluxo, na versão fixada de FastAPI/Starlette, ainda **não** foram conferidos na documentação oficial. A primeira tarefa da T8 confere no Context7 e registra em `docs/provider-contracts.md` (seção FastAPI/Starlette, que ainda não existe).

## 13. Critério de pronto

- `make lint type test` verde, sem rede.
- Todos os cenários da seção 7 passando (o `@pendente` fica marcado como esperado até a Fase 2) e todos os casos da seção 8.
- Cobertura de linhas de 85% ou mais nos caminhos da trilha; R1 a R26 citadas em pelo menos um teste cada.
- Exatamente 7 rotas de negócio no roteador de `build_router(deps)` (teste que lista as rotas), mais a rota coringa de 404/405 fora do esquema.
- Nenhum arquivo fora da seção 3 alterado; nenhuma dependência nova.
- Nenhum SQL de escrita fora de `app/repositories/`; nenhuma função de normalização ou de hash definida na trilha; nenhum código de problema em minúsculas; nenhuma chamada a `add_middleware` ou `add_exception_handler`.
- Revisão do `revisor-seguranca` aprovada, com os itens da seção 11 conferidos.
- Entrega com resumo, decisões, limitações e pendências (README §18, item 10).

## 14. Fora de escopo e decisões adiadas

- RBAC, múltiplas chaves, rotação de chave sem reinício: antes de expor a terceiros (README §4).
- Rate limiting e bloqueio por tentativas de autenticação: proxy reverso, fora do MVP.
- Exportação assíncrona com arquivo guardado: reavaliar se o piloto mostrar exportações que não cabem numa requisição.
- Separador e BOM pensados para planilha em pt-BR: ver Questões ao dono.
- Supressão por domínio inteiro, remoção de supressão e rotação do pepper: ver Questões ao dono.
- Calibração do score e do filtro `min_score`: depende dos dados rotulados do piloto (T5).

## 15. Questões ao dono

Resolvidas pelo ADR-0003 e retiradas daqui: quem aplica a decisão de revisão (D08: a T1 lê o arquivo, a T8 valida e aplica); elegibilidade de empresa ausente do cadastro (D02, D03: `NOT_IN_REGISTRY`, que não é exportada); item pago sem saldo aparece como `WAITING_BUDGET` no progresso (D04); formato de `rejected_report` (D12); restrição de rede fora do código (D14). As demais continuam abertas (auditoria §6.2), com a resposta provisória desta spec:

1. **`/health` sem chave.** O README diz que a autenticação é por `X-API-Key` e não abre exceção. A spec deixa `/health` aberto para o healthcheck do Compose, devolvendo só dois campos fixos. Confirmar, ou exigir chave também nele.
2. **Tamanho mínimo dos segredos em produção. — Decidida (2026-12-22).** O pepper já tem mínimo de 32 bytes no código; para `API_KEY` o dono aprovou o pedido `docs/pedidos/f0-002-api-key-minimo.md` (P8-1): mínimo de 32 bytes em produção (R10).
3. **Domínio compartilhado na revisão.** O README diz que domínio compartilhado "nunca confirma automaticamente". A spec também impede a confirmação **manual** (`REVIEW_SHARED_DOMAIN`) e não exporta seus contatos, para não entregar o contato de uma contabilidade como se fosse da empresa. Um grupo legítimo com mais de `SHARED_DOMAIN_ROOT_THRESHOLD` raízes fica sem saída. Liberar confirmação manual nesses casos?
4. **Empresa ainda não cruzada com a Receita.** A spec só exporta empresas `ELIGIBLE`. Empresas importadas cujo job ainda não rodou a etapa `REGISTRY` (`PENDING`) ficam fora, mesmo com contato importado. **Decidida (2026-12-22, D8-6): mantida.** Enquanto a T2 reduzida não existe, o stub da `REGISTRY` marca `ELIGIBLE` no piloto; nada exporta sem job (R14, "Dependência da etapa `REGISTRY`").
5. **Contatos tecnicamente inválidos.** O README não diz se `UNDELIVERABLE`, `DOMAIN_INVALID`, `SYNTAX_INVALID` e telefone `INVALID` são exportados. A spec os exclui por padrão e oferece `include_invalid`. Confirmar.
6. **Formato para planilha.** A spec usa vírgula e UTF-8 sem BOM (RFC 4180). O Excel em português espera ponto e vírgula e costuma precisar de BOM para acentos. A leitura das decisões já tolera os dois; a exportação deve mudar?
7. **Apóstrofo nas células.** A sanitização altera o dado (`'=…`). Quem consome o CSV em outro sistema precisa saber. Telefone em E.164 estrito fica sem apóstrofo por decisão da spec; o Excel o mostrará como número. Aceitável?
8. **Escopo da supressão.** A lista do README só tem `type` e `value_hash`. A spec aceita `EMAIL` e `PHONE`. Não há supressão de um domínio inteiro (por exemplo, a empresa pede a retirada de todos os seus contatos), nem remoção de supressão, nem listagem. Algum deles é necessário no MVP?
9. **Motivos de supressão.** O README fala em "oposição ou bloqueio". A spec 00 define só `OPPOSITION` e `BLOCK` (adotado aqui; o `ERASURE` que esta spec tinha foi retirado). Pedido de exclusão entra como `OPPOSITION`. Se a avaliação jurídica pedir um motivo próprio para exclusão, é valor novo no enum da Fase 0.
10. **Rotação do `SUPPRESSION_PEPPER`.** Trocar o pepper invalida todos os hashes (`contacts.value_hash`, `contact_checks`, `suppression_list`) e, como a lista de supressão não guarda o valor, ela não pode ser recalculada. A spec trata o pepper como imutável. Registrar isso como regra operacional e incluir o pepper no backup de segredos.
11. **Registro da exclusão.** O README pede "registrar … exclusão, oposição". A tabela `suppression_list` guarda motivo e data, mas não quantos contatos foram excluídos; isso fica só na resposta da API e no log `suppression.applied`. É suficiente como trilha de auditoria?
12. **Upload síncrono.** O README diz que "a API nunca bloqueia esperando o lote" (jobs). O upload é processado dentro da requisição, limitado a 10 MiB. Confirmar o limite e o comportamento.
13. **Nome da coluna de origem (nova, ADR-0005).** O ADR-0005 nomeia as colunas `origin`, `looks_personal` e `deobfuscated`; o CSV tinha `origem`. Resposta adotada: a coluna 10 passa a se chamar `origin` (não existem as duas) e as outras duas entram no fim, como colunas 22 e 23. Quem já consome o CSV pelo nome `origem` precisa ajustar. Alternativa: manter `origem`, `cara_pessoa_fisica` e `desofuscado`, em português como o resto do cabeçalho.
14. **Precedência entre origens na deduplicação (nova, ADR-0005).** O mesmo valor como contato da Receita e como contato de site da mesma empresa sai uma vez, pela linha `SITE` (tem URL de evidência). Confirmar, ou preferir uma linha por origem.
15. **Filtros da exportação (nova, ADR-0005).** Padrão = tudo sai. Filtros oferecidos: `origins` e `include_personal`. Não há `include_deobfuscated` (a coluna basta para filtrar na planilha). Os filtros valem antes da deduplicação. Confirmar.
16. **`identity_basis` do contato `REGISTRY` (nova, ADR-0005). — Respondida (M8-3):** `IMPORTED`, pela spec 00 §5.4.11 linha 1a (provisório); a diferença de pontuação vem do campo `origin` (spec 05).

As questões 1, 3, 5 a 15 continuam com o dono, com a resposta provisória acima, que a spec já segue; nenhuma impede o planejamento.

## Correções do auditor e decisões (2026-12-22)

Fonte: `docs/auditorias/2026-12-22-specs-05-07-08.md`. O dono adotou a proposta recomendada em todas as decisões. Cada correção mecânica foi conferida no código congelado citado antes de entrar aqui.

| Id | O que mudou nesta spec | Onde |
|---|---|---|
| M8-1 | Pepper fraco e `CRAWLER_USER_AGENT` obrigatório já existem no código; resta só o mínimo de `API_KEY` (P8-1). Os passos `@R10` montam configuração de produção válida | R10, §12 item 2, questão 2 |
| M8-2 | Contato `REGISTRY` é gravado pela T1 na importação da lista do RadarLead (ADR-0008), não pela T2 | Cabeçalho, §5.4 (consumidores), R13, R14 |
| M8-3 | Pedido 6 (a)(b)(c) respondido: `IMPORTED`; `ContactScoreInput` tem `looks_personal`/`deobfuscated` e R17 os passa; o upsert não troca `origin` | R13, R17, §8, §12 item 6, questão 16 |
| M8-4 | Com a T1 real, defeito de arquivo deixa linha `FAILED` em `imports`; `already_imported` só em `COMPANIES` | §5.2 (tabela e `ImportResponse`), R4 item 5 |
| M8-5 | Campos reais de `ReviewDecisionRow`: `line (ge=2)`, `company_domain_id`, `decision_raw`, `note`; a T1 corta a nota em 1.000, a T8 recusa acima de 500 | §5.3, R21, §8, §12 item 4 |
| M8-6 | Contagem por etapa via `count_items_by_step_status` do repositório, sem SQL próprio | R8 |
| M8-7 | `add_suppression` levanta `ValueError` para valor não normalizado ou telefone com menos de 10 dígitos; a T8 normaliza antes e traduz para 422 | R23, §8 |
| M8-8 / D8-1 | **Vale o código:** a supressão troca o trecho **inteiro** por `[suprimido]`; `source_url` pode virar `about:suprimido`; evidências não ligadas também são varridas; evidências podem ser fundidas. R24 item 3 reescrito. O cenário aprovado "evidência compartilhada é mantida com o valor removido do trecho" teve **só o valor esperado** mudado para `"[suprimido]"` (em `tests/acceptance/t8/supressao.feature` e na cópia da seção 7.6); o título do cenário ficou como estava | R24, §7.6, §8 |
| M8-9 | Cabeçalho cita ADR-0006/0007/0008/0009 | Cabeçalho |
| D8-2 | Revisão lê o vínculo **sem trava** e deixa `decide_link` travar na ordem certa; decisões gravadas em ordem crescente de `(company_id, domain_id, company_domain_id)`; relatório na ordem do arquivo. P8-2 não foi aberto | R22, §8 |
| D8-3 | Saída de reservado, gasto e custo por provedor com 2 a 6 casas (`UsdAmount`); `budget_usd` de entrada com 2 casas e teto `999999.99` | §5.2, R5, R8, §8, §10 |
| D8-4 | Evidência redigida (`about:suprimido`) conta como evidência existente: o contato continua exportado, com `url_evidencia` vazia; na fila de revisão a URL suprimida não entra e o trecho `[suprimido]` sai vazio | R14, R16, R17, R20, §8 |
| D8-5 | Nome do arquivo do upload: nome-base, mascarado com `mask_text`, reduzido a `[A-Za-z0-9._-]`, 100 caracteres; nunca em log; o nome de campanha do ADR-0009 passa intacto | §5.2, R4 item 3, §8, §10 |
| D8-6 | Mantido "só exporta `ELIGIBLE`"; dependência do stub da `REGISTRY` registrada | R14, questão 4 |
| P8-1 | Dependência registrada: `docs/pedidos/f0-002-api-key-minimo.md` (aprovado; em implementação) | Cabeçalho, R10, §12, questão 2 |

Esclarecimento de D8-3 feito na aplicação: "até 6 casas" foi escrito como **no mínimo 2 e no máximo 6**, sem zeros à direita além da segunda casa, porque o cenário aprovado `@R8` "progresso por etapa, custo e contadores" espera `"reserved_usd" "0.50"` e `"spent_usd" "1.25"`. Assim nenhum cenário de `api_jobs.feature` muda.

Notas do auditor mantidas como registro: `decide_link` permite que `HUMAN` confirme domínio compartilhado e R21 recusa com `REVIEW_SHARED_DOMAIN` — é política da T8 (questão 3), não divergência de contrato. `companies.import_id` aponta para a importação mais recente: exportar ou estimar por um `import_id` antigo perde as empresas reimportadas (afeta o relatório por campanha do ADR-0009). Avisos do ADR-0006 para o relatório de entrega da T8: e-mail começando por `-` e telefone E.164 em relação à neutralização de fórmula (R18 isenta o E.164 estrito, questão 7); `+tag` e caracteres de largura total escapam do hash de supressão.

Não aplicado, por estar fora do que foi autorizado mexer em feature aprovada: o exemplo "a gravação dos contatos do cadastro da Receita (T2)" do esquema `@pendente` de `supressao.feature` (M8-2 o citava) continua com o texto antigo, no arquivo e na cópia da seção 7.6. Pelo ADR-0008 quem grava é a T1; a troca do texto desse exemplo fica para aprovação do dono.

Sem cenário BDD próprio (só teste unitário da seção 8), a aprovar se o dono quiser cenário: D8-3 (teto e casas), D8-4 (exportação com evidência suprimida), D8-5 (máscara do nome do arquivo) e a ordem de gravação de D8-2.
