# 07 — Worker e orçamento (T7)

> Dono: T7. Lê: README §2, §4, §5, §6 (tabela de etapas e "Duas passadas"), §9, §10 (criação de job e estimativa), §11, §12, §13, §15; `00-fase0-contratos.md`.
> Status: aprovada (dono, 2026-12-22) — com as decisões da auditoria docs/auditorias/2026-12-22-specs-05-07-08.md
> Alinhada aos ADR-0008/0009 e à decisão D4-1 da auditoria 03-04-06 (2026-12-22). Ver "Correções do auditor e decisões (2026-12-22)" no fim.
> Depende do pedido `docs/pedidos/f0-001-usage-stage-lib.md` (P7-1, aprovado em 2026-12-22, em implementação por outro agente): só a parcela `VALIDATE_PAID` da estimativa (R17) depende dele.
> Alinhada à spec 00, ao ADR-0003 e ao ADR-0004 (ressalvas da verificação: V01, V06, V07, V08, V11, N1, N2, N4) em 2026-12-21

Onde este texto e a spec 00 divergirem, **vale a spec 00**, com duas exceções decididas pelo dono em 2026-12-22, em que valem as features aprovadas e esta spec (o texto da 00 §5.9 foi corrigido): a tentativa devolvida no desligamento (D7-1, R22) e a falha na gravação do desfecho (D7-2, R26). Nomes de função, erro, constante e contador citados aqui são os da 00 (§5.1, §5.3, §5.4, §5.5, §5.7, §5.9, §10).

## 1. Objetivo

Entregar o processo `worker`: um laço asyncio que semeia jobs, reserva `job_items` (pelas funções de fila da Fase 0, com prazo de posse), executa o `StepHandler` de cada etapa (`REGISTRY` a `VALIDATE_PAID`), cria a etapa seguinte que o handler propôs, aplica retry, orçamento (`BudgetGate.charge`), limites de taxa (`RateLimits`), contadores e a máquina de estados do job — além das funções `estimate_job` e `cancel_job` usadas pela T8.

## 2. Escopo

**Dentro:**

- Laço do worker, admissão de jobs (`MAX_CONCURRENT_JOBS`), concorrência de itens (`MAX_COMPANY_CONCURRENCY`).
- Semeadura paginada, na ordem `(cnpj_root, is_head DESC, cnpj)` da 00 §5.6/§5.7 (a matriz vem antes das filiais da mesma raiz), com cursor gravado em `jobs.seed_cursor`.
- Reserva de itens, prazo de posse, devolução por expiração, conclusão protegida pelo token de posse — tudo pelas funções de `app/repositories/job_items.py`.
- Criação sob demanda da etapa seguinte: o handler propõe (`StepResult.next_step`), o worker aplica `resolve_next_step` (00 §5.5). A T7 **não** tem tabela de encadeamento própria.
- Retry exponencial com jitter e `Retry-After`, erro definitivo, `SKIPPED`, tempo máximo de etapa.
- Implementação real de `BudgetGate` (`charge` como `async with`, sobre `reserve_budget`/`settle_budget`/`release_budget`/`record_usage`/`settle_usage` da Fase 0; recuperação de reservas órfãs) e a pausa por orçamento (`WAITING_BUDGET` no item, `PAUSED_BUDGET` no job — D04).
- Implementação real de `RateLimits`: `host`, `provider`, `exclusive` e `defer_provider`.
- Tabela de transições de estado do job e sua aplicação.
- Cancelamento (`cancel_job` e o lado do worker), contadores `worker.*`, desligamento gracioso, retomada após queda.
- `estimate_job` (somente leitura).

**Fora (não faça):**

- Lógica de qualquer etapa: handlers são das trilhas T2–T6 e chegam por injeção. Nos testes, só handlers falsos.
- Endpoints (`POST /jobs`, `/cancel`, `GET /jobs/{id}`): T8. A T7 expõe funções; a T8 chama.
- Criar a linha de `jobs`: T8 (via repositório da Fase 0). O worker só lê e transita.
- SQL de escrita no worker: toda escrita em `jobs`, `job_items` e `provider_usage` passa pelas funções de `app/repositories/` da Fase 0 (D05). `app/worker/` não contém `INSERT`, `UPDATE` nem `DELETE`.
- Decidir a etapa seguinte lendo `companies.eligibility` ou `domain_state`: não existem `plan_next`, `CompanyPipelineState` nem `pipeline_state` (B01).
- Chave de contador fora do catálogo da 00 §10; classificar erro pelo sufixo do código.
- Variável de ambiente nova: os limites do worker são constantes de `app/domain/constants.py`.
- Redis, Prefect, Celery, segundo processo worker, locks distribuídos, `LISTEN/NOTIFY`, tabela nova, coluna nova.
- Preço no código: toda tarifa vem de `config/tariffs.toml`.
- `sleep` real em teste; relógio e aleatoriedade são injetados.
- Retomar job `PAUSED_BUDGET`: o README manda criar outro job sobre o mesmo lote.

## 3. Caminhos próprios

```text
app/worker/__init__.py
app/worker/__main__.py        # python -m app.worker  (serviço `worker` do Compose)            [caminho fixo, 00 §5.9]
app/worker/runner.py          # run_until_idle, run_worker (caminhos fixos) e a classe interna Worker
app/worker/admission.py       # admissão de jobs e finalização (R2, R15, R16)
app/worker/seeding.py         # semeadura paginada (R3)
app/worker/executor.py        # execução de um item: handler, tempo máximo, desfecho (R5, R7, R9–R11)
app/worker/retry.py           # compute_retry_delay (pura) (R9)
app/worker/job_state.py       # can_transition (pura, a escrever) e cancel_job (já implementado na Fase 0; a T7 só testa) (R1, R12)  [caminho fixo]
app/worker/budget.py          # build_budget_gate e PostgresBudgetGate (R13, R14, R18, R23)     [caminho fixo]
app/worker/limits.py          # build_rate_limits e InMemoryRateLimits (R19, R20, R25)          [caminho fixo]
app/worker/estimate.py        # estimate_job (R17)                                              [caminho fixo]
tests/unit/t7/**
tests/acceptance/t7/**        # .feature já escritos; a trilha cria test_*.py e steps
tests/fixtures/t7/**
```

## 4. Contratos consumidos

Tudo abaixo existe na spec 00; as assinaturas completas estão lá (a seção indicada em cada linha). Esta seção só diz **o que a T7 usa**.

```python
from app.domain.enums import (             # 00 §5.2
    Step,               # REGISTRY | DOMAIN_FREE | DOMAIN_PAID | CONTACTS | VALIDATE_FREE | VALIDATE_PAID
    StepOutcome,        # DONE | SKIPPED
    JobStatus,          # QUEUED | RUNNING | PAUSED_BUDGET | COMPLETED | COMPLETED_WITH_ERRORS | FAILED | CANCELLED
    JobItemStatus,      # PENDING | RUNNING | DONE | SKIPPED | FAILED | CANCELLED | WAITING_BUDGET
    Eligibility,        # PENDING | ELIGIBLE | INELIGIBLE | NOT_IN_REGISTRY      (só na estimativa)
    CompanyDomainState, # PENDING | FREE_EXHAUSTED | CONFIRMED | REVIEW_REQUIRED | NOT_FOUND   (só na estimativa)
)
from app.domain.constants import (         # 00 §5.3 — constantes, não variáveis de ambiente
    JOB_ITEM_LEASE_SECONDS,    # 420
    STEP_TIMEOUT_SECONDS,      # 330
    JOB_ITEM_MAX_ATTEMPTS,     # 3
    SEED_PAGE_SIZE,            # 500
    RETRY_BASE_SECONDS,        # 2.0
    RETRY_MAX_SECONDS,         # 300.0
    RETRY_AFTER_MAX_SECONDS,   # 3600.0
    WORKER_IDLE_SLEEP_SECONDS, # 1.0
    SHUTDOWN_GRACE_SECONDS,    # 30.0
    RATE_LIMIT_MAX_HOSTS,      # 10_000
    ProviderLimit,             # NamedTuple(rate_per_second, burst, max_concurrency)
    PROVIDER_LIMITS,           # fake, brave, openai, millionverifier
    DEFAULT_PROVIDER_LIMIT,    # ProviderLimit(1.0, 1, 1)
    STEP_PRIORITY, PAID_STEPS, TERMINAL_ITEM_STATUSES, TERMINAL_JOB_STATUSES,
    OPERATION_SEARCH, OPERATION_MATCH, OPERATION_VERIFY,   # "search" | "match" | "verify"
)
from app.domain.models import (            # 00 §5.4.1
    JobOptions,         # search_enabled, llm_enabled, email_verification_enabled
    StepContext,        # job_id, job_item_id, company_id, step, options, attempt
    StepResult,         # outcome, next_step, counters  (valida os contadores no catálogo ao ser construído)
    JobEstimate,        # companies; by_step: dict[Step, int]; estimated_cost_usd: dict[str, Decimal]
                        # (chaves "search", "llm", "email_verification", "total"); assumptions: tuple[str, ...]
)
from app.repositories.types import (       # 00 §5.7
    ClaimedItem,        # id, job_id, company_id, step, attempt, options, locked_until  (locked_until é o token de posse)
    SeedCompany,        # company_id, cnpj
)
from app.domain.pipeline import resolve_next_step          # 00 §5.5
from app.domain.ports import StepHandler, BudgetGate, RateLimits   # 00 §5.4.2
from app.domain.deps import Deps           # 00 §5.5
from app.core.clock import Clock           # 00 §5.1.2
from app.core.errors import (              # 00 §5.1.3
    AppError,                  # .code, .retryable, .retry_after_seconds
    RetryableError, PermanentError,
    BudgetExceededError,       # code BUDGET_EXCEEDED
    TariffNotFoundError,       # code TARIFF_NOT_FOUND
    ProviderTimeoutError,      # contado em worker.timeouts
    ProviderRateLimitedError,  # contado em worker.rate_limited
    ConfigError,
)
from app.core.settings import Settings     # 00 §5.1.1
from app.core.logging import get_logger    # 00 §5.1.4
from app.core.tariffs import Tariffs       # .unit_cost(provider, operation, on) / .cost(provider, operation, units, on)
from app.core.usage import Charge, current_charge          # 00 §5.1.8
from app.repositories import jobs, job_items, companies, provider_usage   # funções de módulo, 00 §5.7
```

Protocolos que a T7 **implementa** (forma da 00 §5.4; não mude a assinatura):

```python
class BudgetGate(Protocol):
    def charge(self, *, job_id: UUID | None, provider: str, operation: str,
               units: int = 1) -> AbstractAsyncContextManager[Charge]: ...
    async def remaining(self, job_id: UUID) -> Decimal: ...

class RateLimits(Protocol):
    def host(self, host: str) -> AbstractAsyncContextManager[None]: ...
    def provider(self, provider: str) -> AbstractAsyncContextManager[None]: ...
    def exclusive(self, key: str) -> AbstractAsyncContextManager[None]: ...
    def defer_provider(self, provider: str, seconds: float) -> None: ...
```

Protocolos que a T7 **consome**: `StepHandler` (`step`, `async handle(ctx) -> StepResult`) e `Clock` (`now()`, `monotonic()`, `async sleep(seconds)`).

`ClaimedItem` e `SeedCompany` **não** estão em `app.domain.models`, e `Clock` e `Deps` **não** estão em `app.domain.ports`: os módulos são os do bloco acima (V01).

Configurações lidas de `Settings` (README §12; nomes de campo na 00 §5.1.1): `MAX_CONCURRENT_JOBS` (2), `MAX_COMPANY_CONCURRENCY` (10), `MAX_SEARCHES_PER_COMPANY` (1) e os nomes dos provedores ativos de busca, IA e verificação de e-mail (só na estimativa). Os limites do worker **não** são configuração: são as constantes importadas acima. Não existe `MAX_ITEM_ATTEMPTS`; a constante é `JOB_ITEM_MAX_ATTEMPTS`.

Funções de repositório que a T7 chama. O primeiro parâmetro é sempre a `session`; a transação é de quem chama (o worker abre uma transação curta por operação com `deps.session_factory` e confirma). O SQL e o comportamento exato estão na 00 §5.7 — **não reescreva**:

```python
# app/repositories/jobs.py
get_job(session, job_id) -> JobRow | None
list_jobs_by_status(session, statuses) -> list[JobRow]                    # ordenado por (created_at, id)
set_job_status(session, job_id, status, *, now, expected=None) -> bool    # comparar-e-trocar; grava started_at/finished_at
mark_job_finished(session, job_id, *, now) -> bool                        # só finished_at de job PAUSED_BUDGET
increment_counters(session, job_id, counters) -> None                     # valida no catálogo; soma atômica
set_seed_progress(session, job_id, *, cursor, done, now) -> None          # jobs.seed_cursor / jobs.seeded_at
reserve_budget(session, job_id, amount) -> bool                           # um UPDATE; exige job RUNNING. Com amount == 0 devolve True SEM olhar o status (R13)
settle_budget(session, job_id, *, reserved, actual) -> None
release_budget(session, job_id, amount) -> None
settle_orphan_reservations(session, *, now) -> list[tuple[UUID, Decimal]]

# app/repositories/job_items.py
enqueue_items(session, job_id, company_ids, step, *, now) -> int
claim_items(session, *, now, limit, job_id=None, allow_paid=True,
            lease_seconds=JOB_ITEM_LEASE_SECONDS, max_attempts=JOB_ITEM_MAX_ATTEMPTS) -> list[ClaimedItem]
fail_exhausted_leases(session, *, now, max_attempts=JOB_ITEM_MAX_ATTEMPTS,
                      error_code="WORKER_MAX_ATTEMPTS_EXCEEDED") -> list[ClaimedItem]
complete_item(session, item, *, status, now, next_step=None, counters=None) -> bool     # DONE | SKIPPED + próximo item
fail_item(session, item, *, error_code, now, counters=None) -> bool
    # levanta ValueError se error_code não casa job_items.ERROR_CODE_RE
schedule_retry(session, item, *, next_retry_at, error_code, now, refund_attempt=False, counters=None) -> bool
    # lê o job com FOR NO KEY UPDATE: job fora de RUNNING/PAUSED_BUDGET -> item CANCELLED; item pago em job PAUSED_BUDGET -> WAITING_BUDGET
    # NÃO valida error_code: quem valida é o executor, antes de chamar (R10)
mark_waiting_budget(session, item, *, now, counters=None) -> bool
    # job fora de RUNNING/PAUSED_BUDGET: item -> CANCELLED, counters NÃO somados, devolve True (R15)
park_paid_items(session, job_id: UUID | None, *, now) -> int     # itens abertos pagos -> WAITING_BUDGET; None = varredura dos jobs PAUSED_BUDGET
cancel_open_items(session, job_id: UUID | None, *, now) -> int   # itens abertos -> CANCELLED; None = varredura de todo job fora de {RUNNING, PAUSED_BUDGET}
    # "item aberto" (00 §5.7): PENDING, ou RUNNING com locked_until < now
ERROR_CODE_RE                                                    # constante pública: ^[A-Z][A-Z0-9_]{0,63}$
count_items_by_status(session, job_id) -> dict[JobItemStatus, int]
count_pending(session, job_id, step) -> int

# app/repositories/companies.py
list_companies_for_seeding(session, import_id, *, after_cnpj, limit) -> list[SeedCompany]   # ordem (cnpj_root, is_head DESC, cnpj); limit 1..1000
count_companies(session, import_id) -> int

# app/repositories/provider_usage.py
record_usage(session, data: ProviderUsageCreate, *, now) -> UUID
    # linha de uso na entrada da cobrança, custo real nulo; devolve o id da linha. ProviderUsageCreate: app.repositories.types
settle_usage(session, usage_id, *, units, actual_cost_usd, metadata_minimized) -> None
    # preenche unidades e custo reais. metadata_minimized: Mapping[str, str | int | float | bool] na assinatura,
    # mas o corpo chama validate_metadata (app/core/usage.py): só chaves da lista permitida, e bool/float são recusados.
    # Na prática passe só str e int; Decimal vira str antes (R14)
```

`extend_lease` existe na 00 e a T7 **não** o usa no MVP: `STEP_TIMEOUT_SECONDS` (330) é menor que `JOB_ITEM_LEASE_SECONDS` (420), então nenhuma etapa viva perde a posse (seção 14). `has_open_free_items` também existe na 00 e a T7 não precisa dele: a condição de fim do job pausado é a da 00 §5.2, lida com `count_items_by_status` (R15).

Três comportamentos de que esta spec depende estão **dentro** das funções da 00 §5.7 (ADR-0004, V06 e V07) e não são reimplementados no worker: `schedule_retry` aplica a regra de job cancelado ou pausado lendo o job com `FOR NO KEY UPDATE` (`_lock_job_status`) na mesma transação; `park_paid_items` e `cancel_open_items` tratam também o item `RUNNING` com posse vencida e, com `job_id=None`, varrem: `park_paid_items`, todos os jobs `PAUSED_BUDGET`; `cancel_open_items`, **todo job fora de {`RUNNING`, `PAUSED_BUDGET`}** (cancelado, `FAILED`, concluído). O worker só decide **quando** chamar, e a 00 §5.7 já diz quando: as duas varreduras numa transação, uma vez por ciclo, imediatamente antes de `fail_exhausted_leases` (R12, R15, passo 1 do ciclo).

Dublês da Fase 0 usados nos testes (00 §5.8, §9.1): `FrozenClock` (`advance`, `set`, `slept`), `FakeStepHandler(step, result=)` (`calls`, `set_result`, `set_error`), `FakeBudgetGate`, `FakeRateLimits`; fixtures `clock`, `settings`, `tariffs`, `deps`, `handlers`, `db_session`, `session_factory`, `committed_session_factory`, `make_company`, `cnpj_factory`, `log_lines`.

## 5. Contratos expostos

```python
# ---------- Caminhos fixos da 00 §5.9: a Fase 0 entrega stubs; a T7 substitui o corpo, sem mudar a assinatura ----------

# app/worker/runner.py
async def run_until_idle(deps: Deps, handlers: Mapping[Step, StepHandler], *, max_items: int | None = None) -> int: ...
# processa até não haver mais nada a fazer agora (nenhum item reservável, nenhuma tarefa em andamento, nada a semear)
# ou até executar max_items; devolve o número de itens executados nesta chamada. Usado pelos testes e pela T9.
async def run_worker(deps: Deps, handlers: Mapping[Step, StepHandler], *, stop: asyncio.Event | None = None) -> None: ...
# laço do processo: recuperação de partida (R23) + ciclos até `stop` ser acionado; então desligamento gracioso (R22)

# app/worker/budget.py
def build_budget_gate(settings: Settings, *, session_factory, tariffs: Tariffs, clock: Clock) -> BudgetGate: ...

# app/worker/limits.py
def build_rate_limits(settings: Settings, *, clock: Clock) -> RateLimits: ...

# app/worker/estimate.py
async def estimate_job(deps: Deps, *, import_id: UUID, max_companies: int | None, options: JobOptions) -> JobEstimate: ...
# usado pela T8 em POST /jobs com estimate_only; levanta TariffNotFoundError

# app/worker/job_state.py
async def cancel_job(deps: Deps, job_id: UUID) -> bool: ...
# usado pela T8 em POST /jobs/{id}/cancel; True se a transição aconteceu; False se o job já era terminal ou não existe
# JÁ IMPLEMENTADO na Fase 0 (app/worker/job_state.py), com o comportamento de R12: a T7 não reescreve, só testa (seção 8)

# ---------- Internos da trilha (ninguém de fora importa; podem mudar de forma, desde que os testes da seção 8 passem) ----------

# app/worker/job_state.py — puro
ALLOWED_TRANSITIONS: Mapping[JobStatus, frozenset[JobStatus]]
def can_transition(current: JobStatus, to: JobStatus) -> bool: ...
def allowed_sources(to: JobStatus) -> frozenset[JobStatus]: ...

# app/worker/retry.py — puro
def compute_retry_delay(attempt: int, *, base: float, cap: float, retry_after: float | None,
                        retry_after_cap: float, rng: random.Random) -> float: ...

# app/worker/budget.py
class PostgresBudgetGate:           # implementa BudgetGate; é o que build_budget_gate devolve
    def __init__(self, *, session_factory, tariffs: Tariffs, clock: Clock) -> None: ...
    def charge(self, *, job_id: UUID | None, provider: str, operation: str,
               units: int = 1) -> AbstractAsyncContextManager[Charge]: ...
    async def remaining(self, job_id: UUID) -> Decimal: ...       # budget_usd - spent_usd - reserved_usd, nunca negativo

# app/worker/limits.py
class InMemoryRateLimits:           # implementa RateLimits; é o que build_rate_limits devolve
    def __init__(self, *, clock: Clock, provider_limits: Mapping[str, ProviderLimit] = PROVIDER_LIMITS,
                 default_limit: ProviderLimit = DEFAULT_PROVIDER_LIMIT,
                 max_hosts: int = RATE_LIMIT_MAX_HOSTS) -> None: ...
    def host(self, host: str) -> AbstractAsyncContextManager[None]: ...
    def provider(self, provider: str) -> AbstractAsyncContextManager[None]: ...
    def exclusive(self, key: str) -> AbstractAsyncContextManager[None]: ...
    def defer_provider(self, provider: str, seconds: float) -> None: ...

# app/worker/seeding.py
async def seed_next_page(deps: Deps, job: JobRow) -> bool: ...   # semeia uma página, sem olhar o limiar de fila; True se terminou

# app/worker/runner.py
class Worker:
    def __init__(self, deps: Deps, handlers: Mapping[Step, StepHandler], *, rng: random.Random | None = None,
                 step_timeout_seconds: float | None = None,     # None = STEP_TIMEOUT_SECONDS lida na construção
                 shutdown_grace_seconds: float | None = None,   # None = SHUTDOWN_GRACE_SECONDS
                 idle_sleep_seconds: float | None = None) -> None: ...   # None = WORKER_IDLE_SLEEP_SECONDS
    # as três durações são medidas pelo tempo do laço de eventos, não pelo Clock (D7-3; "Tempo do laço e Clock", seção 6)
    async def start(self) -> None: ...            # recuperação de partida (R23)
    async def run_cycle(self) -> int: ...         # um ciclo: admite, semeia, reserva e dispara; devolve nº de itens disparados
    async def drain(self) -> None: ...            # espera as tarefas em andamento
    def request_shutdown(self, *, immediate: bool = False) -> None: ...
    async def shutdown(self) -> None: ...         # desligamento gracioso (R22)
```

`run_until_idle` = `Worker(deps, handlers)`, `start()`, e repetir `run_cycle()` + `drain()` até um ciclo não disparar nada, não semear nada e não haver tarefa em andamento (item com `next_retry_at` no futuro **não** conta como trabalho pendente: quem quer ver o retry avança o `FrozenClock` e chama de novo). `run_worker` = `start()` e ciclos até `stop`; depois `shutdown()`.

`python -m app.worker` (`app/worker/__main__.py`): `deps = build_deps()`, `handlers = build_handlers(deps)`, cria um `asyncio.Event`, registra `SIGTERM` e `SIGINT` (`loop.add_signal_handler`; o primeiro sinal aciona o evento, o segundo pede parada imediata) e chama `run_worker(deps, handlers, stop=evento)`. Código de saída 0 em parada pedida, 1 em erro fatal de inicialização (`ConfigError`).

`build_budget_gate` e `build_rate_limits` são chamados **uma vez por processo** por `build_deps` (00 §5.10) e o resultado é injetado em `deps.budget` e `deps.rate_limits` para T3, T4 e T6.

## 6. Regras de negócio

### Estados do job

**R1 — Máquina de estados.** Só as nove transições abaixo existem. Toda mudança de `jobs.status` passa por `jobs.set_job_status(session, job_id, to, now=…, expected=allowed_sources(to))`, que é comparar-e-trocar: de duas transições concorrentes, uma vence e a outra recebe `False` (e quem recebe `False` não levanta: só não faz mais nada).

| De | Para | Quem | Quando |
|---|---|---|---|
| `QUEUED` | `RUNNING` | worker | admissão (R2); `set_job_status` grava `started_at` |
| `QUEUED` | `CANCELLED` | T8 via `cancel_job` | cancelamento antes de começar |
| `RUNNING` | `PAUSED_BUDGET` | worker | primeira cobrança recusada (R15) |
| `RUNNING` | `COMPLETED` | worker | R16 |
| `RUNNING` | `COMPLETED_WITH_ERRORS` | worker | R16 |
| `RUNNING` | `FAILED` | worker | falha de coordenação (R16) |
| `RUNNING` | `CANCELLED` | T8 via `cancel_job` | R12 |
| `PAUSED_BUDGET` | `CANCELLED` | T8 via `cancel_job` | R12 |
| `PAUSED_BUDGET` | `FAILED` | worker | falha de coordenação (R16) |

Não existe `QUEUED → FAILED`: `jobs.import_id` é chave estrangeira com `RESTRICT` (00 §5.6), então job com lote inexistente não chega a existir. `PAUSED_BUDGET` não volta para `RUNNING` nem vira `COMPLETED` (D04): permanece até ser cancelado, e recebe `finished_at` quando o trabalho gratuito acaba (R15). `PAUSED_BUDGET` **não** está em `TERMINAL_JOB_STATUSES`. Estados terminais não têm saída; `set_job_status` grava `finished_at` em toda entrada em estado terminal.

**R2 — Admissão.** A cada ciclo: *ocupantes* = jobs `RUNNING` + jobs `PAUSED_BUDGET` com `finished_at IS NULL` (`list_jobs_by_status`). Enquanto `len(ocupantes) < MAX_CONCURRENT_JOBS`, o job `QUEUED` mais antigo (`created_at`, `id`) transita para `RUNNING`.

### Semeadura

**R3 — Semeadura paginada e ordenada.** Para cada job `RUNNING` ou `PAUSED_BUDGET` com `seeded_at` nulo, um ciclo semeia **no máximo uma página**, e só quando `count_pending(job, REGISTRY) < SEED_PAGE_SIZE` (limiar aplicado por `run_cycle`, não por `seed_next_page`). Cada página (`seed_next_page`), em **uma** transação:

1. Cursor = `job.seed_cursor` (nulo na primeira página). O cursor vive no banco; o worker não guarda cursor em memória.
2. Já semeadas = `job.counters.get("worker.companies_seeded", 0)`. Restante = `max_companies - já semeadas` (sem limite se `max_companies` é nulo). `limit = min(SEED_PAGE_SIZE, restante)`. `limit == 0` → `set_seed_progress(cursor=<o atual>, done=True)` e fim.
3. `companies.list_companies_for_seeding(import_id, after_cnpj=cursor, limit=limit)` — ordem `(cnpj_root, is_head DESC, cnpj)`, literal da 00 §5.6 e §5.7 (por conjunto de chaves, nunca `OFFSET`): a matriz vem antes das filiais da mesma raiz de forma explícita, não por coincidência da ordem do CNPJ (00 N03). A ordenação é da função; o worker não reordena a página.
4. `job_items.enqueue_items(job_id, [c.company_id …], Step.REGISTRY, now=…)` (idempotente; a prioridade é `STEP_PRIORITY[REGISTRY]`, posta pela função); `increment_counters({"worker.companies_seeded": <linhas criadas>})` quando maior que zero.
5. `set_seed_progress(cursor=<cnpj da última linha lida>, done=<página veio com menos de limit linhas, ou restante chegou a zero>)`. Página vazia → `done=True` mantendo o cursor. Lote vazio termina na primeira página.

Como a página, o contador e o cursor são gravados na mesma transação, uma queda no meio não deixa cursor adiantado nem contador em dobro. `SEED_PAGE_SIZE` é constante (500); nenhuma leitura de semeadura pede mais que isso. A semeadura cria só itens `REGISTRY`. Job na fila, cancelado ou terminado não é semeado. Job `PAUSED_BUDGET` com `seeded_at` nulo **continua** sendo semeado, pela mesma regra (ADR-0004, 07 Q9; 00 §5.2 e §5.4.8): a etapa `REGISTRY` é gratuita, só etapas gratuitas rodam, e sem isso o job pausado nunca receberia `finished_at` (R15).

### Fila e posse

**R4 — Reserva exclusiva.** O worker reserva só por `job_items.claim_items(session, now=…, limit=…, job_id=<job>, allow_paid=True)` e **confirma a transação antes de executar qualquer handler**. A função (00 §5.7) seleciona com `FOR UPDATE SKIP LOCKED` e marca `RUNNING`, `locked_until = now + JOB_ITEM_LEASE_SECONDS`, `attempt_count + 1`. São reserváveis: itens `PENDING` com `next_retry_at` nulo ou vencido; e itens `RUNNING` com posse vencida e `attempt_count < JOB_ITEM_MAX_ATTEMPTS` (R5). Ordem: `priority DESC, seq`. Só jobs `RUNNING` e `PAUSED_BUDGET` entregam itens, e job `PAUSED_BUDGET` nunca entrega item de `PAID_STEPS` — a própria função garante; o worker passa sempre `job_id` (para o rodízio de R8) e não precisa calcular `allow_paid`.

**R5 — Prazo de posse.**

- `ClaimedItem.locked_until` é o token de posse. `complete_item`, `fail_item`, `schedule_retry` e `mark_waiting_budget` só gravam se o item ainda é `RUNNING` com aquele `locked_until`; senão devolvem `False` **sem nenhum efeito**. Ao receber `False`, o worker loga `worker.item.lease_lost`, soma `worker.lease_lost` (1) com `increment_counters` e não faz mais nada com o item: nem etapa seguinte, nem os contadores que a etapa devolveu.
- Item `RUNNING` com posse vencida volta a ser reservável (R4), com nova contagem de tentativa.
- Item `RUNNING` com posse vencida e `attempt_count >= JOB_ITEM_MAX_ATTEMPTS`: `fail_exhausted_leases(session, now=…)` (todo ciclo, antes de reservar) marca `FAILED` com `error_code="WORKER_MAX_ATTEMPTS_EXCEEDED"`; o worker loga um `worker.item.failed` por item devolvido.
- Cada execução de handler roda sob `asyncio.timeout(step_timeout_seconds)` (a duração do construtor do `Worker`; padrão `STEP_TIMEOUT_SECONDS`), medido pelo **tempo do laço de eventos**, não pelo `Clock` (D7-3); o estouro é tratado como erro retentável de código `WORKER_STEP_TIMEOUT` (R9) e soma `worker.timeouts`. `step_timeout_seconds` (330) `<` `JOB_ITEM_LEASE_SECONDS` (420) é conferido na partida (`ConfigError` se alguém mudar as constantes, ou injetar uma duração, que não fecha). Não há renovação de posse.

**Tempo do laço e `Clock` (D7-3).** O `FrozenClock` dos testes avança o relógio dentro de `sleep` e **não cede** o controle ao laço de eventos (`app/core/clock.py`); `asyncio.timeout` mede o tempo real do laço. Por isso há duas famílias de tempo, e elas não se misturam:

| Medido pelo tempo do laço (`asyncio.timeout` / `asyncio.wait(..., timeout=…)`) | Medido pelo `Clock` |
|---|---|
| tempo máximo da etapa (`step_timeout_seconds`, R5) | `now` de toda gravação (`clock.now()`) |
| prazo do desligamento (`shutdown_grace_seconds`, R22) | `next_retry_at` do retry (R9) |
| espera do laço ocioso de `run_worker` (`idle_sleep_seconds`) | balde de tokens e `defer_provider` (`clock.monotonic()`, `clock.sleep`, R20) |

As três durações da coluna da esquerda são parâmetros do construtor do `Worker` (padrão = as constantes da 00 §5.3). `run_until_idle` e `run_worker` (assinaturas fixas) usam sempre o padrão. Os testes constroem o `Worker` direto e injetam durações mínimas (por exemplo `0.01`) junto com um handler preso num `asyncio.Event`; nenhum teste espera os valores de produção. O `Worker` nunca chama `asyncio.sleep` nem `clock.sleep` para essas três esperas.

**R6 — Concorrência.** O worker mantém no máximo `MAX_COMPANY_CONCURRENCY` tarefas de item ao mesmo tempo. Em cada ciclo, `vagas = MAX_COMPANY_CONCURRENCY - tarefas em andamento`; só reserva `vagas` itens (nunca reserva item que não vai executar já). Por construção (R7 e o único `(job_id, company_id, step)`), uma empresa tem no máximo um item não terminal por job.

### Encadeamento e prioridade

**R7 — Etapa seguinte sob demanda (B01).** Quem decide a etapa seguinte é o **handler**: ele devolve `StepResult.next_step` (tabela da 00 §5.5, `app/domain/pipeline.py`). O worker só filtra pelas opções do job e grava:

```python
proxima = resolve_next_step(result.next_step, item.options)
ok = await job_items.complete_item(session, item, status=<DONE|SKIPPED>, now=agora,
                                   next_step=proxima, counters=result.counters)
```

- O worker **não** lê `companies.eligibility` nem `domain_state` e não tem tabela de encadeamento. Não existem `plan_next`, `CompanyPipelineState` nem `pipeline_state`.
- `resolve_next_step` (00 §5.5): `None` → `None`; etapa permitida pelas opções → ela mesma; `DOMAIN_PAID` não permitida → `VALIDATE_FREE`; `VALIDATE_PAID` não permitida → `None`.
- A conclusão do item, a soma dos contadores e a criação do próximo item (`ON CONFLICT DO NOTHING`, prioridade `STEP_PRIORITY[proxima]`) acontecem em **uma** transação, dentro de `complete_item`.
- `complete_item` não cria etapa seguinte quando o job não está `RUNNING` nem `PAUSED_BUDGET` (cancelado, terminado). Em job `PAUSED_BUDGET`, etapa seguinte paga nasce `WAITING_BUDGET` (R15).
- Item `FAILED`, `CANCELLED` ou `WAITING_BUDGET` não gera etapa seguinte.
- Empresa `INELIGIBLE` ou `NOT_IN_REGISTRY` (D01, D03): o handler de `REGISTRY` devolve `next_step=None` e a cadeia da empresa acaba ali.
- Empresa sem domínio confirmado segue para `VALIDATE_FREE` porque pode ter contatos importados (README §9).

Diferença aceita em relação ao que esta spec dizia antes (00 §5.5, B01): com só uma das opções pagas de domínio ligada, uma empresa `FREE_EXHAUSTED` (só IA ligada) ou `REVIEW_REQUIRED` (só busca ligada) ganha um item `DOMAIN_PAID`, que o handler da T3 conclui como `SKIPPED` **sem chamada paga** e manda para `VALIDATE_FREE`. O resultado para a empresa é o mesmo; aparece um item `SKIPPED` a mais no progresso.

**R8 — Prioridade.** `priority = STEP_PRIORITY[step]` é posta por `enqueue_items` e `complete_item`; como a reserva ordena por `priority DESC, seq`, empresas já iniciadas passam à frente de empresas novas, e entre iguais vale a ordem de criação (a da semeadura). Entre jobs ativos, a vez é alternada: o worker percorre os jobs `RUNNING` e `PAUSED_BUDGET` em rodízio (ordem de `list_jobs_by_status`, ponteiro em memória que avança a cada reserva), pedindo `ceil(vagas / jobs ativos)` itens a cada um (`claim_items(job_id=…)`) até preencher as vagas. Job sem item reservável não bloqueia os outros.

### Desfechos de um item

Tabela normativa: 00 §5.4.10. O executor monta `StepContext(job_id, job_item_id=item.id, company_id, step, options=item.options, attempt=item.attempt)`, chama `handlers[item.step].handle(ctx)` e grava **um** dos desfechos abaixo, numa transação nova. `c` = contadores do worker somados na mesma chamada.

| O handler… | Chamada | `c` | Regra |
|---|---|---|---|
| devolve `StepResult(outcome=DONE)` | `complete_item(status=DONE, next_step=…, counters=result.counters)` | — | R7 |
| devolve `StepResult(outcome=SKIPPED)` | `complete_item(status=SKIPPED, next_step=…, counters=result.counters)` | — | R7, R11 |
| levanta `BudgetExceededError` | `mark_waiting_budget(item)` + pausa do job | `worker.budget_denied` | R15 |
| levanta `AppError` com `retryable` e `item.attempt < JOB_ITEM_MAX_ATTEMPTS` | `schedule_retry(next_retry_at=…, error_code=e.code)` | `worker.retries` (+ R21) | R9 |
| levanta `AppError` com `retryable` e `item.attempt >= JOB_ITEM_MAX_ATTEMPTS` | `fail_item(error_code=e.code)` | (R21) | R9 |
| estoura `STEP_TIMEOUT_SECONDS` | como retentável de código `WORKER_STEP_TIMEOUT` | `worker.timeouts` | R5, R9 |
| levanta `AppError` não retentável | `fail_item(error_code=e.code)` | — | R10 |
| levanta outra exceção | `fail_item(error_code="UNEXPECTED")` | — | R10 |
| levanta `asyncio.CancelledError` por conta própria (a tarefa **não** foi cancelada pelo worker: `asyncio.current_task().cancelling() == 0`) | `fail_item(error_code="UNEXPECTED")` | — | R10 (D7-4) |
| não há handler para a etapa | `fail_item(error_code="WORKER_HANDLER_NOT_REGISTERED")` | — | R10 |
| é cancelado pelo desligamento (`cancelling() > 0`) | `schedule_retry(next_retry_at=None, error_code=None, refund_attempt=True)`, em qualquer tentativa, inclusive a última | — | R22 (D7-1) |

Se a **gravação** do desfecho falhar, vale R26.

`BudgetExceededError` é testado **antes** das outras classes de `AppError`. Contadores de `result.counters` só são gravados em `DONE`/`SKIPPED`. Qualquer chamada que devolva `False` cai em R5 (posse perdida). O executor não fecha cobrança de ninguém: a saída do `async with deps.budget.charge(...)` já liquida ou libera (R14).

**R9 — Retry.** Erro retentável = `AppError` com `retryable` verdadeiro (`RetryableError` e subclasses, como `ProviderTemporaryError`, `ProviderTimeoutError`, `ProviderRateLimitedError`) ou o estouro de R5. `compute_retry_delay(attempt, base=RETRY_BASE_SECONDS, cap=RETRY_MAX_SECONDS, retry_after=e.retry_after_seconds, retry_after_cap=RETRY_AFTER_MAX_SECONDS, rng=…)` com `attempt = item.attempt` (1 na primeira falha):

```text
exp   = min(cap, base * 2 ** (attempt - 1))
delay = min(cap, exp + rng.uniform(0, base))
se retry_after não é nulo:  delay = max(delay, min(retry_after, retry_after_cap))
```

Com `base=2`: 1ª falha → [2, 4) s; 2ª → [4, 6) s. `next_retry_at = now + delay`; `schedule_retry(item, next_retry_at=…, error_code=e.code, counters={"worker.retries": 1, …})`. No máximo `JOB_ITEM_MAX_ATTEMPTS = 3` execuções por item; a terceira falha temporária grava `fail_item` com o `error_code` da última falha. `Retry-After` negativo ou não finito é ignorado. A tentativa já foi contada na reserva (R4); `schedule_retry` sem `refund_attempt` não a devolve.

**R10 — Erro definitivo.** `AppError` não retentável (`PermanentError` e subclasses, como `ProviderPermanentError`, `ProviderAuthError`, `TariffNotFoundError`) → `fail_item(error_code=e.code)`, sem nova execução. Exceção que não é `AppError` → `fail_item(error_code="UNEXPECTED")`; o log leva só o nome da classe da exceção e a pilha **sem** mensagem nem variáveis (a mensagem pode conter dado pessoal); o worker continua. Etapa sem handler no mapa → `WORKER_HANDLER_NOT_REGISTERED`. `error_code` gravado segue sempre o padrão da 00 §5.1.3; código fora do padrão vindo de um handler é trocado por `WORKER_INVALID_ERROR_CODE` **antes** de chamar o repositório, mantendo o tratamento da classe da exceção (retentável continua retentável). A validação é do executor, com a constante pública `job_items.ERROR_CODE_RE` (`ERROR_CODE_RE.fullmatch(code)`), nos **dois** caminhos: só `fail_item` levanta `ValueError` para código fora do padrão; `schedule_retry` **não valida** e gravaria o código ruim. `asyncio.CancelledError` levantado pelo próprio handler, sem que o worker tenha cancelado a tarefa (`asyncio.current_task().cancelling() == 0`), é defeito do handler: `fail_item(error_code="UNEXPECTED")` (D7-4).

**Sem releitura do job depois da reserva (D7-4).** O executor **não** confere o status do job entre a reserva e a chamada do handler (a checagem `_return_if_stale` do worker mínimo da Fase 0 não é mantida). Motivo: `charge` já recusa cobrança em job que não está `RUNNING` (R13) e R12b aceita terminar o que começou. Efeito aceito: um item gratuito reservado no instante do cancelamento ainda executa uma vez.

**Falha definitiva corta a cadeia (D7-5).** Item `FAILED` em `DOMAIN_FREE`, `DOMAIN_PAID` ou `CONTACTS` (erro permanente, terceira falha retentável ou `WORKER_STEP_TIMEOUT` na terceira tentativa) não gera etapa seguinte: a empresa fica sem `VALIDATE_FREE` neste job, mesmo tendo contatos da lista (ADR-0008). O worker **não** cria `VALIDATE_FREE` nesse caso (não há tabela de encadeamento no worker). A proteção é dos handlers: pela decisão D4-1 da auditoria 03-04-06 (e D3-5), o handler desiste antes do tempo da etapa na última tentativa e devolve `DONE` com a etapa seguinte. Quantas empresas param assim é medida do piloto (itens `FAILED` por etapa, em `job_items`).

**R11 — `SKIPPED` por validade.** Quem decide que o dado está dentro da validade é o handler. Para o worker, `SKIPPED` é conclusão normal: `complete_item(status=SKIPPED, …)`, com etapa seguinte e contadores como em `DONE`. Não há contador do worker para isso: a contagem de `SKIPPED` por etapa sai de `job_items` (`count_items_by_step_status`, 00 §5.7). É o que faz a segunda passada (job pago sobre o mesmo lote) atravessar as etapas gratuitas sem refazê-las.

**R12 — Cancelamento.** `cancel_job(deps, job_id)`, numa transação: `set_job_status(job_id, CANCELLED, now=…, expected={QUEUED, RUNNING, PAUSED_BUDGET})`; se alterou, `cancel_open_items(job_id, now=…)` (00 §5.7: itens `PENDING` e itens `RUNNING` com posse vencida → `CANCELLED`); devolve se alterou (`False` para job inexistente ou já terminal — a T8 distingue os casos com `get_job`: 404 se não existe, 200 se já está `CANCELLED`, 409 nos demais estados terminais; ADR-0004, V05). Itens `WAITING_BUDGET` ficam como estão (já são terminais). O worker:

- (a) não reserva itens de job `CANCELLED` (`claim_items` só entrega de job `RUNNING` ou `PAUSED_BUDGET`);
- (b) deixa terminar as etapas já em execução e grava seu desfecho; `complete_item` não cria etapa seguinte em job cancelado;
- (c) item devolvido à fila em job cancelado (retry de R9 ou desligamento de R22): a regra está **dentro de `schedule_retry`** (00 §5.7; ADR-0004, V07). A função lê o job com `FOR NO KEY UPDATE` na mesma transação da gravação e, se ele não está `RUNNING` nem `PAUSED_BUDGET` (cancelado ou terminado), o item termina `CANCELLED` em vez de `PENDING`. A trava fecha a corrida com `cancel_job`: ou o retry vê o job já cancelado, ou o cancelamento espera o retry confirmar e o `cancel_open_items` dele encontra o item `PENDING`. O executor **não** lê `get_job` nem chama `cancel_open_items` depois do retry; trata o `True` devolvido como em qualquer outro caso;
- (d) cobrança aberta é fechada pela saída do `charge` (R14); a liquidação vale mesmo em job cancelado;
- (e) item `RUNNING` cujo dono morreu, com a posse vencendo **depois** do cancelamento (V06): `claim_items` nunca o devolve (job cancelado não entrega itens), então quem o encerra é a varredura `cancel_open_items(None, now=…)` da 00 §5.7, que o worker chama no passo 1 de cada ciclo, na mesma transação de `park_paid_items(None, now=…)` e **antes** de `fail_exhausted_leases` (assim o item termina `CANCELLED`, não `FAILED`). Com `job_id=None` a varredura cobre **todo job fora de {`RUNNING`, `PAUSED_BUDGET`}**, não só os `CANCELLED`: o item de worker morto em job `FAILED` (falha de coordenação, R16) ou já concluído também termina `CANCELLED`. A varredura é idempotente e não toca item com posse válida. O worker não escreve varredura própria nem lista jobs cancelados.

Job `QUEUED` cancelado nunca é semeado.

### Orçamento

**R13 — Cobrança atômica na entrada (B02).** `PostgresBudgetGate.charge(job_id=…, provider=…, operation=…, units=1)` é um gerenciador de contexto assíncrono que segue os itens da 00 §5.4.8. Na **entrada**:

1. `units < 1` → `ValueError`.
2. `estimated = tariffs.cost(provider, operation, units, clock.now().date())`; sem tarifa vigente → `TariffNotFoundError` (definitivo; falha fechada), antes de tocar no banco e antes de qualquer chamada ao provedor.
3. **Numa única transação**: `jobs.reserve_budget(session, job_id, estimated)` e, se devolveu `True`, `provider_usage.record_usage(…)` com custo real nulo. `reserve_budget` devolveu `False` (sem saldo, **ou job que não está `RUNNING`**) → desfaz a transação e levanta `BudgetExceededError`, **sem linha de uso**. `record_usage(session, ProviderUsageCreate(...), now=…)` devolve o `UUID` da linha, que o gate guarda para a saída (R14).
4. Publica o `Charge` em `current_charge` e o devolve ao bloco `async with`.

A checagem e o incremento são o mesmo `UPDATE` (dentro de `reserve_budget`): nenhuma leitura seguida de escrita. Custo estimado zero nunca é recusado: com valor 0, `reserve_budget` devolve `True` **sem olhar o status do job** (`app/repositories/jobs.py`), então cobrança de custo zero é concedida também em job pausado, cancelado ou terminado. Nenhuma regra desta spec pede recusa no custo zero, e o `PostgresBudgetGate` **não** acrescenta checagem de status própria; se um dia uma regra pedir, a checagem é do gate, não do repositório. Com `job_id=None` (linha de comando, fora de job): não há reserva; só a linha de uso é gravada e liquidada.

**R14 — Liquidação e liberação na saída.** Na **saída** do `async with`, numa transação, protegida por `asyncio.shield` (para valer também quando a tarefa é cancelada):

| Saída | Unidades reais | Custo real | Chamadas |
|---|---|---|---|
| normal, sem `report_usage` | `units` | `estimated` | `settle_budget(reserved=estimated, actual=estimated)` + `settle_usage` |
| normal, com `report_usage(units=n)` | `n` | `tariffs.cost(provider, operation, n, dia)` | idem, com esses valores |
| normal, com `report_usage(actual_cost_usd=x)` | `charge.actual_units` ou `units` | `x` | idem |
| exceção, com `charge.reported` verdadeiro | como na saída normal | como na saída normal | idem (a chamada foi cobrada) |
| exceção (inclusive `CancelledError`), sem `reported` | 0 | 0 | `release_budget(estimated)` + `settle_usage` com 0 e 0 |

`charge.metadata` vai para `metadata_minimized` da linha de uso. Deveres do gate na saída (ADR-0006, D1/P2):

- **antes** de gravar, marca `charge.settled = True`: daí em diante `Charge.report` levanta `RuntimeError` ("report após a liquidação"), e um `report_usage` tardio não muda nada;
- converte todo valor `Decimal` de `charge.metadata` em `str` antes de passar a `settle_usage` (a coluna é JSON); `str` e `int` passam como estão;
- lê `charge.actual_units` e `charge.actual_cost_usd` já **somados**: `Charge.report` acumula entre chamadas (duas chamadas `report_usage(units=1)` no mesmo bloco dão 2 unidades); o gate não soma de novo;
- `settle_usage(session, usage_id, units=…, actual_cost_usd=…, metadata_minimized=…)` recebe o `usage_id` guardado na entrada.

A exceção do bloco é relançada como veio. `current_charge` volta ao valor anterior. Chamada sem resposta fica registrada com 0 unidades e custo 0 (README §13). Não existe `reserve`/`reconcile`/`release` público, nem `Reservation`, nem `release_open_for_current_item`: quem abre a cobrança é o handler, com `async with deps.budget.charge(...)`, e a saída do bloco sempre fecha.

`remaining(job_id)` = `budget_usd - spent_usd - reserved_usd` lido de `get_job` (nunca negativo; job inexistente → `Decimal("0")`). É informativo: ninguém decide gastar com base nele.

**R15 — Pausa por orçamento (D04).** Quando um handler levanta `BudgetExceededError`, o executor faz, **numa transação**:

1. `mark_waiting_budget(item, now=…, counters={"worker.budget_denied": 1})` — o item vai a `WAITING_BUDGET` (terminal para o item), com `error_code="BUDGET_EXCEEDED"`. A tentativa não é devolvida. Caso do job que já saiu de {`RUNNING`, `PAUSED_BUDGET`} (cancelado no meio da etapa): a própria função deixa o item `CANCELLED` (sem `error_code`), **não soma** os contadores e devolve `True`; o executor segue os passos 2 e 3 do mesmo jeito (o passo 2 devolve `False` e o 3 só age em job `PAUSED_BUDGET`) e não trata esse `True` como posse perdida.
2. `set_job_status(job_id, PAUSED_BUDGET, now=…, expected={RUNNING})` — se outra tarefa já pausou, devolve `False` e segue.
3. `park_paid_items(job_id, now=…)` — 00 §5.7: todo item de `PAID_STEPS` do job que esteja `PENDING`, ou `RUNNING` com posse vencida, vai a `WAITING_BUDGET` (sem `error_code`).

Daí em diante: itens de etapas gratuitas continuam sendo reservados e executados; a semeadura continua (R3); `claim_items` não entrega etapa paga de job pausado; etapa paga nova criada por R7 já nasce `WAITING_BUDGET`. Item pago que estava em execução na hora da pausa e é devolvido à fila (retry de R9 ou desligamento de R22) também é estacionado, e a regra está **dentro de `schedule_retry`** (00 §5.7; ADR-0004, V07): a função lê o job com `FOR NO KEY UPDATE` e, se ele está `PAUSED_BUDGET` e o item é de `PAID_STEPS`, o item termina `WAITING_BUDGET` em vez de `PENDING`. O executor não lê `get_job` nem chama `park_paid_items` depois do retry (mesma forma de R12c). Assim um job pausado nunca guarda item pago `PENDING`. Etapa paga já em execução no momento da pausa termina normalmente (a cobrança dela já estava aberta) ou recebe `BudgetExceededError` na próxima cobrança.

A empresa cujo item pago ficou `WAITING_BUDGET` **não ganha etapa seguinte neste job** (ADR-0004, 07 Q8; 00 §5.4.10). Consequência explícita: com `DOMAIN_PAID` em `WAITING_BUDGET` a empresa não chega a `VALIDATE_FREE`, então **os contatos importados dela não são validados neste job**. Retomar é criar outro job sobre o mesmo lote (README §10).

Fim do job pausado, a cada ciclo:

1. No passo 1 do ciclo, a varredura `park_paid_items(None, now=…)` (00 §5.7) estaciona o item pago que ficou `RUNNING` com a posse vencida em qualquer job `PAUSED_BUDGET` (V06): `claim_items` nunca o devolveria, porque job pausado não entrega etapa paga. Idempotente; não toca item com posse válida.
2. No passo 5, para cada job `PAUSED_BUDGET` com `finished_at` nulo, vale a **condição de fim única da 00 §5.2**, citada sem mudança:

   > Um job terminou o trabalho quando `seeded_at` está preenchido e nenhum item dele está `PENDING` nem `RUNNING`; nesse instante o job `RUNNING` vai a `COMPLETED` (ou a `COMPLETED_WITH_ERRORS`, se tem item `FAILED`) e o job `PAUSED_BUDGET` recebe `finished_at` sem mudar de status.

   A contagem é a de `count_items_by_status` (todas as etapas); `has_open_free_items` **não** é a condição. A T7 acrescenta só o que é do processo: nenhuma tarefa do job em andamento. Satisfeita → `mark_job_finished(job_id, now=…)`.

Depois da varredura, o que ainda pode estar aberto é item gratuito (segue na fila) ou item pago `RUNNING` com posse ainda válida (grava o desfecho sozinho, ou é estacionado quando a posse vencer); nos dois casos o job espera. O job pausado nunca recebe `finished_at` com item `PENDING` ou `RUNNING`. O status **continua** `PAUSED_BUDGET`; o job deixa de ocupar vaga (R2). Não há retorno a `RUNNING`, mesmo que uma liquidação devolva saldo, e o job pausado nunca vira `COMPLETED`.

### Fim do job

**R16 — Conclusão.** A cada ciclo, para cada job `RUNNING` com `seeded_at` preenchido e nenhuma tarefa em andamento: `count_items_by_status(job)`; se não há item `PENDING` nem `RUNNING` → `set_job_status(COMPLETED_WITH_ERRORS)` se existe algum `FAILED`, senão `COMPLETED` (lote vazio inclusive), sempre com `expected={RUNNING}`. Item `SKIPPED`, `CANCELLED` ou `WAITING_BUDGET` não conta como erro. Falha de item nunca leva o job a `FAILED`.

Falha de coordenação: exceção não prevista ao coordenar **um** job (semeadura, contagem, finalização) → log `worker.job.error` (só o nome da classe), `increment_counters({"worker.job_errors": 1})`, `set_job_status(FAILED, expected={RUNNING, PAUSED_BUDGET})` e `cancel_open_items(job)`; os outros jobs seguem no mesmo ciclo. Erro de banco que impede até essa gravação cai na regra do ciclo (fim desta seção): log, espera e nova tentativa.

### Estimativa

**R17 — `estimate_job(deps, *, import_id, max_companies, options)` (B15).** Somente leitura: não cria job, item, reserva nem uso. Lê com `deps.session_factory` (consultas `SELECT` próprias em `app/worker/estimate.py`), tarifa de `deps.tariffs`, data de `deps.clock`, provedores e `MAX_SEARCHES_PER_COMPANY` de `deps.settings`. Universo: as primeiras `max_companies` empresas do lote na ordem de semeadura `(cnpj_root, is_head DESC, cnpj)` (00 §5.6; a mesma de R3), todas se nulo. A consulta própria de `estimate.py` usa esse `ORDER BY` literal, para que a estimativa e a semeadura escolham as mesmas empresas.

| Saída | Cálculo |
|---|---|
| `companies` | número de empresas do universo (inclusive `INELIGIBLE` e `NOT_IN_REGISTRY`) |
| `by_step[Step.DOMAIN_PAID]` | `S + L`, onde `S` = empresas `ELIGIBLE` com `FREE_EXHAUSTED` **mais** empresas com `eligibility = PENDING`, ou `ELIGIBLE` com `domain_state = PENDING` (teto: ainda sem passada gratuita), se `search_enabled`, senão 0; `L` = empresas `ELIGIBLE` com `REVIEW_REQUIRED`, se `llm_enabled`, senão 0. Empresas `INELIGIBLE` e `NOT_IN_REGISTRY` nunca entram |
| `by_step[Step.VALIDATE_PAID]` | se `email_verification_enabled`: e-mails **distintos por `value_hash`** dos contatos das empresas `ELIGIBLE` do universo (próprios + de domínios com vínculo `CONFIRMED`), com verificação `NOT_CHECKED` de `stage="free_passed"` dentro da validade ou `TEMPORARY_ERROR` de `stage="provider"`, fora da lista de supressão e fora de domínio com `catch_all = true`; senão 0. O marcador é `contact_checks.metadata_minimized["stage"]`, gravado pela T6; a chave `stage` só é aceita por `validate_metadata` depois do pedido `docs/pedidos/f0-001-usage-stage-lib.md` (P7-1, aprovado em 2026-12-22) |
| `estimated_cost_usd["search"]` | `S × tarifa(<provedor de busca>, "search") × MAX_SEARCHES_PER_COMPANY` |
| `estimated_cost_usd["llm"]` | se `llm_enabled`: `by_step[DOMAIN_PAID] × tarifa(<provedor de IA>, "match")` (teto: toda empresa que chega à etapa paga pode ir ao matcher uma vez; tarifa por chamada, D11); senão 0 |
| `estimated_cost_usd["email_verification"]` | `by_step[VALIDATE_PAID] × tarifa(<provedor de verificação>, "verify")` |
| `estimated_cost_usd["total"]` | soma das três parcelas **já arredondadas** |

`by_step` tem como chaves os membros de `Step` e traz sempre as duas etapas pagas (0 quando a opção está desligada). As operações são as constantes `OPERATION_SEARCH`, `OPERATION_MATCH`, `OPERATION_VERIFY` (B13); não existem `verify_email`, `web_search` nem `matcher`. Cada parcela é `Decimal` arredondada a 2 casas com `ROUND_HALF_UP`. Tarifa só é consultada para opção habilitada. `assumptions` sempre contém `"<MAX_SEARCHES_PER_COMPANY> busca por empresa"` e `"tarifas de config/tariffs.toml"`; contém `"<n> empresas ainda sem passada gratuita contadas como busca (teto)"` quando esse `n > 0`; e `"e-mails de domínios ainda não confirmados não entram na conta"` quando `by_step[DOMAIN_PAID] > 0` e `email_verification_enabled`.

**R18 — Tarifas.** Custo sempre de `deps.tariffs` (`Tariffs`, carregada de `config/tariffs.toml` pela Fase 0), pela vigência na data da operação (`clock.now().date()`). Nenhum literal de preço em `app/worker/`. Tarifa ausente: `charge` e `estimate_job` levantam `TariffNotFoundError`.

### Limites de taxa

`build_rate_limits(settings, *, clock)` devolve `InMemoryRateLimits(clock=clock)` com `PROVIDER_LIMITS`, `DEFAULT_PROVIDER_LIMIT` e `RATE_LIMIT_MAX_HOSTS` da 00 §5.3. Estado só em memória: reinício zera tudo.

**R19 — Um por host.** `host(h)` é um gerenciador de contexto assíncrono que admite uma tarefa por vez por host (`asyncio.Lock`). Chave = `h.strip().lower().rstrip(".")`. A passagem é devolvida em qualquer saída (erro, cancelamento). Não é reentrante. O mapa guarda no máximo `max_hosts` entradas; ao exceder, remove as entradas livres usadas há mais tempo (nunca uma entrada ocupada ou com fila).

**R20 — Por provedor.** `provider(name)` combina um semáforo de `max_concurrency` e um token bucket (`rate_per_second`, `burst`; começa cheio; repõe de forma contínua pelo `clock.monotonic()`; espera com `clock.sleep`, nunca `asyncio.sleep` direto). O token é consumido na entrada; o semáforo é devolvido na saída. `defer_provider(name, seconds)` impede novas entradas até `monotonic() + min(seconds, RETRY_AFTER_MAX_SECONDS)`; vale o maior adiamento pendente (um adiamento menor não encurta um maior); `seconds <= 0` ou não finito é ignorado. Provedor sem entrada em `PROVIDER_LIMITS` usa `DEFAULT_PROVIDER_LIMIT` (1 por segundo, rajada 1, 1 simultânea).

**R25 — Exclusividade por chave (B12).** `exclusive(key)` é um gerenciador de contexto assíncrono que admite uma tarefa por vez por chave (`asyncio.Lock` por chave, comparação exata da string). Serve para as trilhas serializarem trabalho sobre o mesmo recurso dentro do processo — a T4 usa `crawl:<domain_id>`, a T6 usa `dns:<domain_id>` e `verify:EMAIL:<value_hash>`. Chaves diferentes não se bloqueiam. A passagem é devolvida em qualquer saída (erro, cancelamento). Não é reentrante. A entrada da chave é removida do mapa assim que fica livre e sem fila (o mapa de chaves ociosas é sempre vazio). Não consome token de provedor nem ocupa vaga de host. Vale só dentro do processo — suficiente com um único worker (seção 14).

### Contadores, desligamento, retomada, logs

**R21 — Contadores (B14, D13).** `jobs.counters` só recebe chaves do catálogo fechado da 00 §10 (`validate_counters`; chave fora dele faz `increment_counters` levantar `ValueError`). A soma é atômica no banco e acontece na mesma transação da gravação do item, pelo parâmetro `counters` de `complete_item`/`fail_item`/`schedule_retry`/`mark_waiting_budget`. Chaves que a **T7** escreve — todas `worker.*`, nenhuma outra:

| Contador | Quando |
|---|---|
| `worker.companies_seeded` | linhas criadas pela semeadura (R3) |
| `worker.retries` | nova tentativa agendada (R9) |
| `worker.rate_limited` | item falhou (com retry ou em definitivo) com exceção `ProviderRateLimitedError` |
| `worker.timeouts` | item falhou com exceção `ProviderTimeoutError`, ou estourou `STEP_TIMEOUT_SECONDS` |
| `worker.budget_denied` | `BudgetExceededError` recebido (R15) |
| `worker.lease_lost` | gravação recusada por posse perdida (R5) |
| `worker.job_errors` | falha de coordenação do job (R16), somado pelo worker. **Também** somado pelo repositório, sem ação do worker: quando `claim_items` encontra job cuja coluna `options` não valida como `JobOptions`, ele marca todos os itens abertos desse job como `FAILED`/`UNEXPECTED`, soma `worker.job_errors` (+1 por job) e não devolve esses itens (00 §5.7). O worker não repete a soma |

- A classificação de 429 e de tempo esgotado é **pela classe** da exceção (`isinstance`), nunca pelo sufixo do código: `RetryableError("SEARCH_RATE_LIMIT")` não soma `worker.rate_limited`.
- As chaves de `StepResult.counters` (`registry.*`, `domain.*`, `contacts.*`, `email.*`, `phone.*` …) são repassadas como vieram a `complete_item`, só em `DONE`/`SKIPPED`. `StepResult` já as validou ao ser construído; o worker não filtra nem renomeia.
- **Não** são contadores (00 §10): itens por etapa e estado, `SKIPPED` e erros por etapa (saem de `job_items`), custos (saem de `jobs.reserved_usd`/`spent_usd` e `provider_usage`). Não existem `items.<STEP>.<STATUS>`, `companies_seeded`, `retries`, `rate_limited_429`, `job_error.<CODE>`.

**R22 — Desligamento gracioso.** `stop` acionado (`SIGTERM`/`SIGINT`) → `request_shutdown()`: o worker para de admitir, semear e reservar; espera as tarefas em andamento por até `shutdown_grace_seconds` (duração do construtor do `Worker`, padrão `SHUTDOWN_GRACE_SECONDS`; medida pelo **tempo do laço**, com `asyncio.wait(tarefas, timeout=…)`, não pelo `Clock` — D7-3); as que não terminarem são canceladas (`task.cancel()`). Para cada tarefa cancelada: a saída do `charge` libera a cobrança aberta (R14: 0 unidades, custo 0) e o executor — em bloco protegido por `asyncio.shield` — devolve o item com `schedule_retry(item, next_retry_at=None, error_code=None, refund_attempt=True)` (volta a `PENDING`, sem tentativa descontada e sem prazo de posse). **A tentativa é sempre devolvida (D7-1)**, em qualquer tentativa, inclusive a terceira: o item devolvido pelo desligamento nunca termina `FAILED` com `WORKER_MAX_ATTEMPTS_EXCEEDED`, e um deploy não queima tentativas. O `_give_back` do worker mínimo da Fase 0 (sem reembolso, e `FAILED` na última tentativa) **não** é mantido. Item que derruba o processo continua coberto por `fail_exhausted_leases` (R5), porque aí a posse vence sem devolução. Sai com código 0. Estados de job não mudam no desligamento. Segundo sinal → `request_shutdown(immediate=True)`: cancela tudo e sai sem esperar; o que não der tempo de devolver volta pela expiração da posse (R5). O `stop_grace_period` do Compose (45 s, 00 §3.3) cobre os 30 s mais a devolução.

**R23 — Retomada após queda (A14).** Nenhum estado necessário para continuar vive só em memória. Na partida (`start()`), antes do primeiro ciclo:

- (a) `jobs.settle_orphan_reservations(session, now=…)`, numa transação: toda linha de `provider_usage` de job com custo real nulo é liquidada **pelo estimado** (`metadata_minimized["outcome"] = "orphan"`), e o job tem `reserved_usd` reduzido e `spent_usd` aumentado nesse valor. Nenhuma linha de uso nova é criada; não existe provedor `unknown` nem operação `orphan_reservation`. Com um único processo worker, toda cobrança aberta encontrada na partida é órfã; contar como gasto é a escolha conservadora (a chamada pode ter sido cobrada). Um log `budget.orphan_settled` por job devolvido.
- (b) a semeadura retoma de `jobs.seed_cursor` (R3);
- (c) itens `RUNNING` do worker morto voltam pela expiração da posse (R5), sem espera ativa — itens `PENDING` são processados normalmente enquanto isso.

Handlers são idempotentes (README §18.8), então repetir uma etapa cujo resultado não chegou a ser gravado não duplica efeito.

**R24 — Logs.** JSON por linha via `get_logger` (chaves fixas `ts`, `level`, `logger`, `event`, 00 §5.1.4), com, quando houver, `job_id`, `job_item_id`, `company_id`, `step`, `attempt`, `error_code`, `duration_ms`. O worker nunca loga mensagem de exceção de handler, razão social, e-mail, telefone, nem conteúdo de `StepResult` além dos nomes de contador. O worker também não loga CNPJ — não por máscara (CNPJ nunca é mascarado no projeto), mas porque só trabalha com `company_id`.

**R26 — Falha ao gravar o desfecho (D7-2).** A etapa rodou e a transação que grava o desfecho (qualquer linha da tabela "Desfechos de um item") levantou exceção:

1. Erro transitório de banco — SQLSTATE `40P01` (impasse) ou `40001` (serialização), lido de `error.orig.sqlstate` (ou `pgcode`), como em `_is_transient_db_error` do worker mínimo da Fase 0: a transação é desfeita e a **mesma gravação** é repetida, até **3 tentativas** no total, logando `worker.record_retry` (`attempt`) a cada repetição. O handler **não** é chamado de novo.
2. Qualquer outra exceção, ou a terceira falha transitória: a transação é desfeita, o worker loga `worker.record_failed` (só o nome da classe) e **não grava mais nada no item**. O item continua `RUNNING`; quando a posse vence ele é reservado e executado de novo (R5), e `fail_exhausted_leases` o encerra se as tentativas acabarem. O worker **não** chama `fail_item(UNEXPECTED)` aqui (era o comportamento do worker mínimo da Fase 0).

É o que o cenário aprovado `@R7` "concluir a etapa e criar a seguinte é uma única operação" exige (item não fica `DONE` e volta a ser executado depois que a posse expira). Repetir a etapa não duplica gasto porque os handlers pagos são idempotentes por validade e cache (README §18.8; R23). A tarefa do item termina sem levantar; o ciclo segue.

### Ciclo do worker (`run_cycle`), na ordem

1. Numa transação: `park_paid_items(None)` e `cancel_open_items(None)` (varreduras da 00 §5.7; R15, R12e). Depois `fail_exhausted_leases` (R5) — nesta ordem.
2. Admissão (R2).
3. Para cada job `RUNNING` ou `PAUSED_BUDGET` com `seeded_at` nulo: semear no máximo uma página (R3).
4. Reservar até `vagas` itens em rodízio entre jobs ativos (R4, R6, R8) e disparar uma tarefa por item.
5. Finalização, pela condição de fim única da 00 §5.2 (`seeded_at` preenchido, nenhum item `PENDING` nem `RUNNING`), mais "nenhuma tarefa do job em andamento": job `RUNNING` → `COMPLETED` ou `COMPLETED_WITH_ERRORS` (R16); job `PAUSED_BUDGET` com `finished_at` nulo → `mark_job_finished` (R15).

Os passos 3 e 5 rodam por job dentro de um `try` próprio (falha de coordenação, R16).

`run_worker`: repete `run_cycle`; se o ciclo não disparou nada, espera `idle_sleep_seconds` (padrão `WORKER_IDLE_SLEEP_SECONDS`), ou o término de alguma tarefa, ou o `stop`, o que vier primeiro — pelo **tempo do laço** (`asyncio.wait({espera do stop, *tarefas}, timeout=idle_sleep_seconds, return_when=FIRST_COMPLETED)`), não pelo `Clock` (D7-3): com `FrozenClock`, `clock.sleep` voltaria na hora sem ceder ao laço e o laço giraria sem parar. Erro de banco no ciclo: log `worker.cycle.error`, a mesma espera, e tenta de novo (não derruba o processo).

## 7. Cenários de aceite (BDD)

Oito arquivos em `tests/acceptance/t7/`, reproduzidos abaixo, já alinhados à spec 00 e ao ADR-0003 (estados, códigos de erro, contadores e vocabulário de cobrança). Carregue com `scenarios("t7/<assunto>.feature")`. Todos usam handlers falsos (`FakeStepHandler` da Fase 0 e os roteirizados de `tests/fixtures/t7/`), `FrozenClock` e `random.Random(0)`; nenhum usa handler real de outra trilha. Cenários `@lento` precisam de Postgres real com **mais de uma conexão e dados confirmados (commit)**: usam a fixture `committed_session_factory` (00 §9.1), não `db_session`.

Vocabulário dos cenários → contrato:

| No cenário | No código |
|---|---|
| "o worker executa um ciclo" | `Worker.run_cycle()` seguido de `drain()` |
| "o worker processa a fila até esvaziar" (step compartilhado, 00 §9.2) | `run_until_idle(deps, handlers)` |
| "processa o job até o fim" | repetir `run_until_idle`, avançando o `FrozenClock` até o próximo `next_retry_at`, até o job sair de `RUNNING` |
| "processa o job até não haver mais itens executáveis" | repetir `run_until_idle`, avançando o `FrozenClock` até o próximo `next_retry_at`, até uma chamada devolver 0 sem item agendado nem página a semear (serve para job que termina `PAUSED_BUDGET`) |
| "item RUNNING com prazo de posse vencido" em job pausado ou cancelado | estado escrito direto no banco pelo step (`status = RUNNING`, `locked_until` no passado), como nos cenários de `fila_e_posse.feature` |
| "a etapa X demora mais que STEP_TIMEOUT_SECONDS" (D7-3) | `Worker(deps, handlers, step_timeout_seconds=0.01)` construído pelo step, com um `BlockingHandler` preso num `asyncio.Event` que nunca é acionado; o step chama `run_cycle()` + `drain()`. Não usa `FrozenClock.advance` para vencer o tempo da etapa |
| "a etapa não termina dentro do prazo de desligamento" / "o prazo se esgota" (D7-3) | `Worker(deps, handlers, shutdown_grace_seconds=0.01)` com `BlockingHandler`; o step chama `request_shutdown()` e `shutdown()` |
| "o worker semeia o job por completo" | admitir o job e chamar `seed_next_page` até `seeded_at` ficar preenchido, **sem executar itens** (o limiar de fila de R3 é do ciclo) |
| "a semeadura do job fica marcada como terminada" | `jobs.seeded_at` preenchido |
| "a etapa X devolve DONE propondo a etapa Y" | handler falso devolve `StepResult(outcome=DONE, next_step=Y)`; "não propõe etapa seguinte" = `next_step=None` |
| "cobrança" / "uma etapa cobra N unidades" | `async with deps.budget.charge(job_id=…, provider=…, operation=…, units=N)` com o `PostgresBudgetGate` real |
| "informa N unidades" / "informa o custo real" | `report_usage(units=N)` / `report_usage(actual_cost_usd=…)` dentro do bloco |
| "o uso do provedor fica liquidado com N unidades e custo real X" | linha de `provider_usage` com unidades e `actual_cost_usd` preenchidos |
| "valor reservado" / "valor gasto" do job | `jobs.reserved_usd` / `jobs.spent_usd` |
| "a etapa falha com o erro "CODIGO"" (compartilhado) | item `FAILED` com aquele `error_code` |
| "levanta ProviderRateLimitedError" etc. | handler falso levanta uma instância daquela classe de `app.core.errors` |
| "todas as chaves de contador do job pertencem ao catálogo da Fase 0" | `set(job.counters) <= COUNTER_KEYS` (via `validate_counters`) |
| "pede passagem" / "pede exclusividade" | `rate_limits.provider(...)` ou `.host(...)` / `rate_limits.exclusive(...)` do `InMemoryRateLimits` real |

Cenários acrescentados em 2026-12-21 (V08; ADR-0004) levam o comentário `# novo 2026-12-21` na linha acima da tag e **aguardam aprovação do dono**: um em 7.2 (job pausado continua sendo semeado), dois em 7.4 (retry de item pago em job pausado; item pago de worker morto em job pausado) e dois em 7.5 (retry em job cancelado; item de worker morto em job cancelado).

Nos cenários de estimativa, o `Settings` de teste precisa configurar os três provedores reais com dados fictícios, como a 00 §5.1.1 exige: `allow_paid_providers=True`, `search_provider="brave"` com `brave_api_key`, `llm_provider="openai"` com `openai_api_key` e `llm_model`, `email_verifier_provider="millionverifier"` com `millionverifier_api_key` (não existe "lista de provedores pagos permitidos": a permissão é o booleano `allow_paid_providers`). Sem isso `Settings` recusa a configuração antes de a estimativa rodar; a tabela de tarifas vem de `tests/fixtures/t7/tariffs.toml` por `load_tariffs(caminho)`.

### 7.1 `tests/acceptance/t7/fila_e_posse.feature`

```gherkin
# language: pt
@t7
Funcionalidade: Fila de itens e prazo de posse
  Para processar lotes grandes sem repetir nem perder trabalho
  Como operador do lote
  Quero que cada item seja executado por uma única tarefa por vez e volte à fila se o worker morrer

  Contexto:
    Dado um lote importado com 20 empresas ativas
    E um job gratuito RUNNING sobre o lote, já semeado

  @R4 @lento
  Cenário: duas tarefas concorrentes nunca reservam o mesmo item
    Quando 2 tarefas reservam 10 itens cada uma ao mesmo tempo
    Então 20 itens distintos ficam RUNNING
    E nenhum item foi entregue a mais de uma tarefa
    E cada item reservado tem prazo de posse no futuro e 1 tentativa contada

  @R4 @lento
  Cenário: reserva não espera por item travado por outra transação
    Dado que outra transação mantém travados 5 itens PENDING
    Quando uma tarefa reserva 20 itens
    Então a reserva devolve 15 itens sem esperar

  @R5 @lento
  Cenário: item de worker morto volta para a fila quando a posse expira
    Dado um item RUNNING com prazo de posse vencido há 1 segundo e 1 tentativa contada
    Quando uma tarefa reserva itens
    Então esse item é entregue de novo, com 2 tentativas contadas e novo prazo de posse

  @R5 @lento
  Cenário: item com posse ainda válida não é entregue a outra tarefa
    Dado um item RUNNING com prazo de posse daqui a 60 segundos
    E nenhum outro item pendente no job
    Quando uma tarefa reserva itens
    Então a reserva devolve 0 itens

  @R5 @lento
  Cenário: tarefa que perdeu a posse não sobrescreve o resultado de quem assumiu
    Dado um item reservado pela tarefa "A" cuja posse expirou
    E o mesmo item reservado de novo pela tarefa "B"
    Quando a tarefa "A" tenta concluir o item como DONE
    Então a conclusão da tarefa "A" é recusada
    E o item continua RUNNING em posse da tarefa "B"
    E nenhuma etapa seguinte foi criada pela tarefa "A"
    E os contadores devolvidos pela etapa da tarefa "A" não foram somados ao job

  @R5 @R9 @lento
  Cenário: item que esgotou as tentativas por quedas sucessivas não volta à fila
    Dado um item RUNNING com prazo de posse vencido e 3 tentativas contadas
    Quando o worker executa um ciclo
    Então o item fica FAILED com o código "WORKER_MAX_ATTEMPTS_EXCEEDED"
    E o item não é entregue a nenhuma tarefa

  @R5
  Cenário: etapa que excede o tempo máximo é interrompida antes de a posse vencer
    Dado que a etapa REGISTRY demora mais que STEP_TIMEOUT_SECONDS para uma empresa
    Quando o worker processa o item dessa empresa
    Então o item volta a PENDING com o código "WORKER_STEP_TIMEOUT" e nova tentativa agendada
    E o contador "worker.timeouts" do job vale 1

  @R6
  Cenário: o worker respeita MAX_COMPANY_CONCURRENCY
    Dado MAX_COMPANY_CONCURRENCY igual a 3
    E que cada etapa REGISTRY fica em execução até ser liberada
    Quando o worker processa o job
    Então no máximo 3 etapas estiveram em execução ao mesmo tempo
    E o worker nunca manteve mais de 3 itens RUNNING em seu nome

  @R6
  Cenário: uma empresa nunca tem duas etapas em execução no mesmo job
    Quando o worker processa o job até o fim
    Então em nenhum momento houve dois itens RUNNING da mesma empresa
```

### 7.2 `tests/acceptance/t7/semeadura_e_encadeamento.feature`

```gherkin
# language: pt
@t7
Funcionalidade: Semeadura do lote e encadeamento das etapas
  Para gastar primeiro o que é grátis e aproveitar a herança por raiz de CNPJ
  Como operador do lote
  Quero o lote semeado em páginas ordenadas e cada etapa criada só quando a anterior termina

  @R3
  Cenário: lote é semeado em páginas, por raiz, com a matriz primeiro
    Dado SEED_PAGE_SIZE igual a 500
    E um lote importado com 1200 empresas, entre elas a matriz e 2 filiais da raiz "A"
    E um job gratuito QUEUED sobre o lote
    Quando o worker semeia o job por completo
    Então o job tem 1200 itens da etapa REGISTRY e nenhum item de outra etapa
    E nenhuma leitura de empresas trouxe mais de 500 linhas
    E os itens foram criados em ordem de raiz de CNPJ
    E o item da matriz da raiz "A" foi criado antes dos itens das filiais
    E a semeadura do job fica marcada como terminada
    E o contador "worker.companies_seeded" do job vale 1200

  @R3
  Cenário: a semeadura respeita max_companies
    Dado um lote importado com 50 empresas ativas
    E um job gratuito QUEUED sobre o lote com max_companies igual a 10
    Quando o worker semeia o job por completo
    Então o job tem 10 itens da etapa REGISTRY
    E as 10 empresas semeadas são as primeiras na ordem de raiz de CNPJ

  @R3
  Cenário: a semeadura só avança quando a fila de entrada baixa
    Dado SEED_PAGE_SIZE igual a 500
    E um lote importado com 1200 empresas ativas
    E um job gratuito QUEUED sobre o lote
    Quando o worker executa um ciclo sem concluir nenhum item
    Então o job tem 500 itens da etapa REGISTRY

  @R3 @R23 @lento
  Cenário: semeadura interrompida continua de onde parou, sem duplicar
    Dado SEED_PAGE_SIZE igual a 500
    E um lote importado com 1200 empresas ativas
    E um job gratuito RUNNING sobre o lote, interrompido depois de semear 500 empresas, com o cursor de semeadura gravado
    Quando um novo worker semeia o job por completo
    Então o job tem 1200 itens da etapa REGISTRY
    E nenhuma empresa tem dois itens da mesma etapa
    E a primeira leitura de empresas do novo worker começou depois do cursor gravado

  # novo 2026-12-21
  @R3 @R15
  Cenário: job pausado por orçamento com a semeadura incompleta continua semeando e termina
    Dado SEED_PAGE_SIZE igual a 500
    E um lote importado com 1200 empresas ativas
    E um job PAUSED_BUDGET sobre o lote com a primeira página semeada, todos os seus itens concluídos e a semeadura ainda não terminada
    E que a etapa REGISTRY devolve DONE e não propõe etapa seguinte
    Quando o worker processa o job até não haver mais itens executáveis
    Então o job tem 1200 itens da etapa REGISTRY
    E todos os itens da etapa REGISTRY ficam DONE
    E a semeadura do job fica marcada como terminada
    E o job continua PAUSED_BUDGET, com data de término preenchida

  @R7
  Esquema do Cenário: a etapa seguinte nasce quando a anterior termina
    Dado um job RUNNING com as opções <opcoes>
    E uma empresa do lote com o item <etapa> PENDING
    E que a etapa <etapa> devolve <resultado> propondo a etapa <proposta>
    Quando o worker processa o item <etapa> da empresa
    Então a próxima etapa criada para a empresa é <proxima>

    Exemplos:
      | opcoes                     | etapa         | resultado | proposta      | proxima       |
      | nenhuma                    | REGISTRY      | DONE      | nenhuma       | nenhuma       |
      | nenhuma                    | REGISTRY      | DONE      | DOMAIN_FREE   | DOMAIN_FREE   |
      | nenhuma                    | REGISTRY      | SKIPPED   | DOMAIN_FREE   | DOMAIN_FREE   |
      | nenhuma                    | DOMAIN_FREE   | DONE      | CONTACTS      | CONTACTS      |
      | nenhuma                    | DOMAIN_FREE   | SKIPPED   | CONTACTS      | CONTACTS      |
      | nenhuma                    | DOMAIN_FREE   | DONE      | DOMAIN_PAID   | VALIDATE_FREE |
      | email_verification_enabled | DOMAIN_FREE   | DONE      | DOMAIN_PAID   | VALIDATE_FREE |
      | search_enabled             | DOMAIN_FREE   | DONE      | DOMAIN_PAID   | DOMAIN_PAID   |
      | search_enabled             | DOMAIN_FREE   | SKIPPED   | DOMAIN_PAID   | DOMAIN_PAID   |
      | llm_enabled                | DOMAIN_FREE   | DONE      | DOMAIN_PAID   | DOMAIN_PAID   |
      | search_enabled             | DOMAIN_PAID   | DONE      | CONTACTS      | CONTACTS      |
      | search_enabled             | DOMAIN_PAID   | DONE      | VALIDATE_FREE | VALIDATE_FREE |
      | llm_enabled                | DOMAIN_PAID   | SKIPPED   | VALIDATE_FREE | VALIDATE_FREE |
      | nenhuma                    | CONTACTS      | DONE      | VALIDATE_FREE | VALIDATE_FREE |
      | nenhuma                    | CONTACTS      | SKIPPED   | VALIDATE_FREE | VALIDATE_FREE |
      | nenhuma                    | VALIDATE_FREE | DONE      | VALIDATE_PAID | nenhuma       |
      | search_enabled             | VALIDATE_FREE | DONE      | VALIDATE_PAID | nenhuma       |
      | email_verification_enabled | VALIDATE_FREE | DONE      | VALIDATE_PAID | VALIDATE_PAID |
      | email_verification_enabled | VALIDATE_FREE | SKIPPED   | VALIDATE_PAID | VALIDATE_PAID |
      | email_verification_enabled | VALIDATE_PAID | DONE      | nenhuma       | nenhuma       |

  @R7
  Cenário: o worker não consulta o estado da empresa para encadear
    Dado um job RUNNING com as opções search_enabled
    E uma empresa do lote com estado de domínio CONFIRMED e o item DOMAIN_FREE PENDING
    E que a etapa DOMAIN_FREE devolve DONE propondo a etapa DOMAIN_PAID
    Quando o worker processa o item DOMAIN_FREE da empresa
    Então a próxima etapa criada para a empresa é DOMAIN_PAID

  @R7
  Esquema do Cenário: empresa não ativa ou ausente do cadastro encerra sem nenhuma etapa paga
    Dado um job RUNNING com todas as opções pagas habilitadas
    E que a etapa REGISTRY marca a empresa como <elegibilidade> e não propõe etapa seguinte
    Quando o worker processa o job até o fim
    Então a empresa tem apenas o item REGISTRY
    E o job fica COMPLETED
    E nenhuma chamada paga foi registrada
    E nenhuma reserva de orçamento foi feita

    Exemplos:
      | elegibilidade   |
      | INELIGIBLE      |
      | NOT_IN_REGISTRY |

  @R7
  Cenário: etapa que falha de forma definitiva encerra a cadeia da empresa
    Dado um job gratuito RUNNING com uma empresa ativa
    E que a etapa DOMAIN_FREE falha de forma definitiva para a empresa
    Quando o worker processa o job até o fim
    Então nenhuma etapa posterior a DOMAIN_FREE foi criada para a empresa

  @R7 @lento
  Cenário: concluir a etapa e criar a seguinte é uma única operação
    Dado um job gratuito RUNNING com uma empresa ativa
    E que a gravação da etapa seguinte falha ao concluir a etapa REGISTRY
    Quando o worker processa o item REGISTRY da empresa
    Então o item REGISTRY não fica DONE
    E o item volta a ser executado depois que a posse expira

  @R8
  Cenário: empresas já iniciadas têm prioridade sobre empresas novas
    Dado MAX_COMPANY_CONCURRENCY igual a 1
    E um job gratuito RUNNING com as empresas "Alfa", "Beta" e "Gama" semeadas nessa ordem
    Quando o worker processa o job até o fim
    Então todas as etapas de "Alfa" terminam antes da etapa REGISTRY de "Beta"
    E todas as etapas de "Beta" terminam antes da etapa REGISTRY de "Gama"

  @R8
  Cenário: entre jobs ativos, a vez é alternada
    Dado MAX_COMPANY_CONCURRENCY igual a 1
    E dois jobs gratuitos RUNNING, "J1" e "J2", cada um com 3 empresas ativas
    Quando o worker executa 2 reservas seguidas
    Então a primeira reserva entrega um item de "J1" e a segunda um item de "J2"

  @R11
  Cenário: etapa dentro da validade termina como SKIPPED e a cadeia continua
    Dado um job gratuito RUNNING com uma empresa ativa
    E que a etapa REGISTRY devolve SKIPPED para a empresa, com o contador "registry.active" igual a 1
    Quando o worker processa o item REGISTRY da empresa
    Então o item REGISTRY fica SKIPPED
    E o contador "registry.active" do job vale 1
    E a próxima etapa criada para a empresa é DOMAIN_FREE

  @R11
  Cenário: segunda passada sobre o mesmo lote só processa o resíduo
    Dado um lote importado com 5 empresas ativas, já processado por um job gratuito COMPLETED
    E um novo job com verificação de e-mail habilitada sobre o mesmo lote
    E que as etapas gratuitas devolvem SKIPPED para todas as empresas
    Quando o worker processa o novo job até o fim
    Então os itens das etapas gratuitas do novo job ficam SKIPPED
    E apenas os itens VALIDATE_PAID ficam DONE
```

### 7.3 `tests/acceptance/t7/retry_e_erros.feature`

```gherkin
# language: pt
@t7
Funcionalidade: Novas tentativas e erros definitivos
  Para atravessar falhas passageiras sem insistir no que não tem conserto
  Como operador do lote
  Quero retry exponencial com jitter, respeito ao Retry-After e no máximo 3 tentativas

  Contexto:
    Dado um job gratuito RUNNING com uma empresa ativa
    E RETRY_BASE_SECONDS igual a 2 e RETRY_MAX_SECONDS igual a 300
    E o relógio e o gerador aleatório controlados pelo teste

  @R9
  Esquema do Cenário: o intervalo cresce de forma exponencial, com jitter limitado
    Dado que a etapa REGISTRY falha de forma temporária na tentativa <tentativa>
    Quando o worker processa o item REGISTRY da empresa
    Então o item volta a PENDING com o código "PROVIDER_TEMPORARY"
    E a nova tentativa fica agendada entre <minimo> e <maximo> segundos à frente
    E o contador "worker.retries" do job aumenta em 1

    Exemplos:
      | tentativa | minimo | maximo |
      | 1         | 2      | 4      |
      | 2         | 4      | 6      |

  @R9
  Cenário: item agendado para o futuro não é reservado antes da hora
    Dado o item REGISTRY PENDING com nova tentativa agendada para daqui a 10 segundos
    Quando uma tarefa reserva itens
    Então a reserva devolve 0 itens

  @R9
  Cenário: item agendado é reservado quando a hora chega
    Dado o item REGISTRY PENDING com nova tentativa agendada para daqui a 10 segundos
    E o relógio avança 11 segundos
    Quando uma tarefa reserva itens
    Então a reserva devolve 1 item

  @R9
  Cenário: Retry-After maior que o intervalo calculado é respeitado
    Dado que a etapa REGISTRY falha de forma temporária pedindo Retry-After de 60 segundos
    Quando o worker processa o item REGISTRY da empresa
    Então a nova tentativa fica agendada para pelo menos 60 segundos à frente

  @R9
  Cenário: Retry-After abusivo é limitado
    Dado que a etapa REGISTRY falha de forma temporária pedindo Retry-After de 86400 segundos
    Quando o worker processa o item REGISTRY da empresa
    Então a nova tentativa fica agendada para no máximo RETRY_AFTER_MAX_SECONDS segundos à frente

  @R9
  Cenário: a terceira falha temporária é a última
    Dado que a etapa REGISTRY sempre falha de forma temporária com o código "PROVIDER_TEMPORARY"
    Quando o worker processa o job até o fim
    Então a etapa REGISTRY foi executada 3 vezes para a empresa
    E o item fica FAILED com o código "PROVIDER_TEMPORARY"
    E o job fica COMPLETED_WITH_ERRORS

  @R9
  Cenário: sucesso na segunda tentativa segue a cadeia normalmente
    Dado que a etapa REGISTRY falha de forma temporária só na primeira tentativa
    Quando o worker processa o job até o fim
    Então o item REGISTRY fica DONE com 2 tentativas contadas
    E a próxima etapa criada para a empresa é DOMAIN_FREE

  @R10
  Cenário: erro definitivo não é repetido
    Dado que a etapa REGISTRY falha de forma definitiva com o código "REGISTRY_RECORD_INVALID"
    Quando o worker processa o job até o fim
    Então a etapa REGISTRY foi executada 1 vez para a empresa
    E o item fica FAILED com o código "REGISTRY_RECORD_INVALID"
    E o job fica COMPLETED_WITH_ERRORS
    E o contador "worker.retries" do job vale 0

  @R10 @privacidade
  Cenário: exceção inesperada vira erro definitivo sem vazar a mensagem
    Dado que a etapa REGISTRY lança uma exceção inesperada cuja mensagem contém "contato@exemplo.example"
    Quando o worker processa o job até o fim
    Então o item fica FAILED com o código "UNEXPECTED"
    E a etapa REGISTRY foi executada 1 vez para a empresa
    E o texto "contato@exemplo.example" não aparece no log
    E o worker continua processando outros itens

  @R10
  Cenário: código de erro fora do padrão é trocado antes de ser gravado
    Dado que a etapa REGISTRY falha de forma definitiva com o código "codigo invalido!"
    Quando o worker processa o job até o fim
    Então o item fica FAILED com o código "WORKER_INVALID_ERROR_CODE"

  @R10
  Cenário: etapa sem handler registrado falha de forma definitiva
    Dado que não há handler registrado para a etapa REGISTRY
    Quando o worker processa o job até o fim
    Então o item fica FAILED com o código "WORKER_HANDLER_NOT_REGISTERED"

  @R21
  Esquema do Cenário: 429 e tempo esgotado são contados pela classe do erro, não pelo código
    Dado que a etapa REGISTRY falha com <classe> e o código "<codigo>"
    Quando o worker processa o item REGISTRY da empresa
    Então o contador "<contador>" do job aumenta em <aumento>

    Exemplos:
      | classe                   | codigo                    | contador            | aumento |
      | ProviderRateLimitedError | EMAIL_VERIFIER_RATE_LIMIT | worker.rate_limited | 1       |
      | ProviderRateLimitedError | PROVIDER_RATE_LIMITED     | worker.rate_limited | 1       |
      | ProviderTimeoutError     | EMAIL_VERIFIER_TIMEOUT    | worker.timeouts     | 1       |
      | ProviderTimeoutError     | PROVIDER_TIMEOUT          | worker.timeouts     | 1       |
      | RetryableError           | SEARCH_RATE_LIMIT         | worker.rate_limited | 0       |
      | RetryableError           | FETCH_TIMEOUT             | worker.timeouts     | 0       |
```

### 7.4 `tests/acceptance/t7/orcamento.feature`

```gherkin
# language: pt
@t7 @custo
Funcionalidade: Orçamento do job
  Para nunca gastar além do combinado
  Como dono do orçamento
  Quero o custo reservado de forma atômica antes de cada chamada paga e liquidado com o custo real

  Contexto:
    Dado a tarifa vigente de "0.0050" dólar por unidade para o provedor "fake-search", operação "search"

  @R13
  Cenário: cobrança dentro do saldo reserva o custo antes da chamada
    Dado um job RUNNING com orçamento de "1.00" dólar
    Quando uma cobrança de 1 unidade de "fake-search"/"search" é aberta para o job
    Então a cobrança é aceita com custo estimado "0.0050"
    E enquanto a cobrança está aberta o valor reservado do job é "0.0050"
    E enquanto a cobrança está aberta existe 1 linha de uso do provedor com custo real nulo
    E o valor gasto do job é "0"

  @R13 @lento
  Cenário: cobranças concorrentes nunca ultrapassam o orçamento
    Dado um job RUNNING com orçamento de "0.0500" dólar
    Quando 50 tarefas abrem ao mesmo tempo uma cobrança de 1 unidade de "fake-search"/"search" e a mantêm aberta
    Então exatamente 10 cobranças são aceitas
    E 40 cobranças são recusadas com o erro "BUDGET_EXCEEDED"
    E o valor reservado do job é "0.0500"
    E existem 10 linhas de uso do provedor

  @R13
  Cenário: o que já foi gasto conta contra o saldo
    Dado um job RUNNING com orçamento de "0.0100" dólar e "0.0080" já gasto
    Quando uma cobrança de 1 unidade de "fake-search"/"search" é aberta para o job
    Então a cobrança é recusada com o erro "BUDGET_EXCEEDED"
    E o valor reservado do job é "0"
    E nenhuma linha de uso do provedor foi gravada

  @R13
  Esquema do Cenário: job que não está em execução não aceita cobrança
    Dado um job <estado> com orçamento de "1.00" dólar
    Quando uma cobrança de 1 unidade de "fake-search"/"search" é aberta para o job
    Então a cobrança é recusada com o erro "BUDGET_EXCEEDED"
    E o valor reservado do job é "0"

    Exemplos:
      | estado        |
      | QUEUED        |
      | PAUSED_BUDGET |
      | CANCELLED     |
      | COMPLETED     |

  @R13
  Cenário: cobrança de custo zero nunca é recusada
    Dado a tarifa vigente de "0" dólar por unidade para o provedor "fake", operação "search"
    E um job RUNNING com orçamento de "0" dólar
    Quando uma cobrança de 1 unidade de "fake"/"search" é aberta para o job
    Então a cobrança é aceita com custo estimado "0"

  @R14
  Cenário: saída normal troca a reserva pelo custo real e registra o uso
    Dado um job RUNNING com orçamento de "1.00" dólar
    E uma cobrança aberta de 1 unidade de "fake-search"/"search"
    Quando o bloco da cobrança termina sem erro
    Então o valor reservado do job é "0"
    E o valor gasto do job é "0.0050"
    E o uso do provedor registra "fake-search", "search", 1 unidade, custo estimado "0.0050" e custo real "0.0050"

  @R14
  Cenário: custo real informado pelo adaptador prevalece sobre a tarifa
    Dado um job RUNNING com orçamento de "1.00" dólar
    E uma cobrança aberta de 1 unidade de "fake-search"/"search"
    Quando o bloco informa o uso de 1 unidade com custo real "0.0031" e termina sem erro
    Então o valor gasto do job é "0.0031"
    E o uso do provedor registra custo estimado "0.0050" e custo real "0.0031"

  @R14
  Cenário: chamada não cobrada devolve o saldo
    Dado um job RUNNING com orçamento de "0.0050" dólar
    E uma cobrança aberta de 1 unidade de "fake-search"/"search"
    Quando o bloco informa o uso de 0 unidades e termina sem erro
    Então o valor gasto do job é "0"
    E o uso do provedor registra 0 unidades e custo real "0"
    E uma nova cobrança de 1 unidade é aceita

  @R14
  Cenário: chamada sem resposta libera a reserva e fica registrada
    Dado um job RUNNING com orçamento de "1.00" dólar
    E uma cobrança aberta de 1 unidade de "fake-search"/"search"
    Quando o bloco da cobrança termina com erro sem informar uso
    Então o erro original é propagado
    E o valor reservado do job é "0"
    E o valor gasto do job é "0"
    E o uso do provedor registra 0 unidades e custo real "0"

  @R14
  Cenário: erro depois de o provedor ter cobrado mantém o gasto
    Dado um job RUNNING com orçamento de "1.00" dólar
    E uma cobrança aberta de 1 unidade de "fake-search"/"search"
    Quando o bloco informa o uso de 1 unidade e termina com erro
    Então o erro original é propagado
    E o valor reservado do job é "0"
    E o valor gasto do job é "0.0050"

  @R14
  Cenário: tarefa cancelada com cobrança aberta não deixa reserva pendurada
    Dado um job RUNNING com orçamento de "1.00" dólar
    E uma cobrança aberta de 1 unidade de "fake-search"/"search"
    Quando a tarefa que abriu a cobrança é cancelada
    Então o valor reservado do job é "0"
    E nenhuma linha de uso do provedor fica com custo real nulo

  @R14
  Cenário: cobrança fora de job só registra o uso
    Quando uma cobrança de 1 unidade de "fake-search"/"search" é aberta sem job e termina sem erro
    Então o uso do provedor registra 1 unidade, custo real "0.0050" e nenhum job

  @R18
  Cenário: operação sem tarifa vigente não pode ser paga
    Dado um job RUNNING com orçamento de "1.00" dólar
    Quando uma cobrança de 1 unidade de "provedor-sem-tarifa"/"search" é aberta para o job
    Então a cobrança falha com o erro "TARIFF_NOT_FOUND"
    E o valor reservado do job é "0"
    E nenhuma linha de uso do provedor foi gravada

  @R18
  Cenário: a tarifa usada é a vigente na data da cobrança
    Dado a tarifa de "0.0030" dólar para "fake-search"/"search" vigente a partir de amanhã
    E um job RUNNING com orçamento de "1.00" dólar
    Quando uma cobrança de 1 unidade de "fake-search"/"search" é aberta para o job
    Então a cobrança é aceita com custo estimado "0.0050"

  @R15
  Cenário: sem saldo o job pausa, o item pago estaciona e as etapas gratuitas continuam
    Dado um job RUNNING com busca habilitada e orçamento de "0.0050" dólar
    E as empresas "Alfa" e "Beta", cuja etapa DOMAIN_FREE propõe a etapa DOMAIN_PAID
    E a empresa "Gama", cuja etapa DOMAIN_FREE propõe a etapa CONTACTS
    E que a etapa DOMAIN_PAID abre uma cobrança de 1 unidade de "fake-search"/"search" antes de cada busca
    Quando o worker processa o job até não haver mais itens executáveis
    Então o job fica PAUSED_BUDGET
    E exatamente 1 busca paga foi feita
    E o item DOMAIN_PAID da empresa que ficou sem saldo está WAITING_BUDGET com o código "BUDGET_EXCEEDED"
    E a empresa que ficou sem saldo não tem item posterior a DOMAIN_PAID
    E os itens CONTACTS e VALIDATE_FREE de "Gama" ficam DONE
    E nenhum item do job está PENDING nem RUNNING
    E o job tem data de término preenchida
    E o contador "worker.budget_denied" do job vale 1
    E o valor gasto do job não ultrapassa "0.0050"

  @R15
  Cenário: ao pausar, os itens pagos que esperavam na fila são estacionados sem executar
    Dado MAX_COMPANY_CONCURRENCY igual a 1
    E um job RUNNING com busca habilitada e orçamento de "0" dólar
    E 3 empresas com o item DOMAIN_PAID PENDING
    E que a etapa DOMAIN_PAID abre uma cobrança de 1 unidade de "fake-search"/"search" antes de cada busca
    Quando o worker processa o job até não haver mais itens executáveis
    Então a etapa DOMAIN_PAID foi executada 1 vez
    E os 3 itens DOMAIN_PAID estão WAITING_BUDGET
    E nenhuma busca paga foi feita

  @R15
  Cenário: job pausado não entrega itens de etapas pagas
    Dado um job PAUSED_BUDGET com 1 item DOMAIN_PAID PENDING e 1 item VALIDATE_FREE PENDING
    Quando uma tarefa reserva itens
    Então a reserva devolve apenas o item VALIDATE_FREE

  @R15
  Cenário: etapa paga criada em job pausado já nasce estacionada
    Dado um job PAUSED_BUDGET com verificação de e-mail habilitada e 1 item VALIDATE_FREE PENDING
    Quando o worker processa o job até não haver mais itens executáveis
    Então o item VALIDATE_FREE da empresa fica DONE
    E o item VALIDATE_PAID da empresa está WAITING_BUDGET
    E a etapa VALIDATE_PAID não foi executada

  @R15
  Cenário: job pausado que esgotou as etapas gratuitas libera a vaga e registra o fim
    Dado MAX_CONCURRENT_JOBS igual a 1
    E um job PAUSED_BUDGET apenas com itens de etapas pagas em WAITING_BUDGET
    E outro job QUEUED
    Quando o worker executa um ciclo
    Então o job pausado continua PAUSED_BUDGET, com data de término preenchida
    E o outro job fica RUNNING

  @R15
  Cenário: pausa por orçamento não volta sozinha para execução
    Dado um job PAUSED_BUDGET com saldo disponível e itens em WAITING_BUDGET
    Quando o worker executa um ciclo
    Então o job continua PAUSED_BUDGET
    E os itens em WAITING_BUDGET não são executados

  # novo 2026-12-21
  @R15 @R9
  Cenário: item pago que entra em nova tentativa em job pausado é estacionado
    Dado MAX_COMPANY_CONCURRENCY igual a 2
    E um job RUNNING com busca habilitada e orçamento de "0" dólar
    E as empresas "Alfa" e "Beta" com o item DOMAIN_PAID PENDING
    E que a etapa DOMAIN_PAID de "Alfa" fica em execução até ser liberada e então falha de forma temporária, sem abrir cobrança
    E que a etapa DOMAIN_PAID de "Beta" abre uma cobrança de 1 unidade de "fake-search"/"search"
    Quando o worker executa os dois itens e a etapa de "Alfa" é liberada depois de o job ficar PAUSED_BUDGET
    Então o job continua PAUSED_BUDGET
    E o item DOMAIN_PAID de "Beta" está WAITING_BUDGET com o código "BUDGET_EXCEEDED"
    E o item DOMAIN_PAID de "Alfa" está WAITING_BUDGET
    E a etapa DOMAIN_PAID foi executada 1 vez para "Alfa"
    E nenhum item do job está PENDING nem RUNNING
    E nenhuma busca paga foi feita

  # novo 2026-12-21
  @R15 @R5
  Cenário: item pago de worker morto em job pausado é estacionado quando a posse expira
    Dado um job PAUSED_BUDGET, totalmente semeado, com 1 item DOMAIN_PAID RUNNING com prazo de posse vencido há 1 segundo e 1 tentativa contada
    E nenhum outro item pendente no job
    Quando o worker executa um ciclo
    Então o item DOMAIN_PAID está WAITING_BUDGET
    E a etapa DOMAIN_PAID não foi executada
    E o job continua PAUSED_BUDGET, com data de término preenchida

  @R23 @lento
  Cenário: reserva órfã de um worker morto é contada como gasto ao reiniciar
    Dado um job RUNNING com "0.0100" reservado, "0.0200" gasto e nenhuma tarefa em execução
    E 2 linhas de uso do provedor desse job com custo estimado "0.0050" e custo real nulo
    Quando um novo worker inicia
    Então o valor reservado do job é "0"
    E o valor gasto do job é "0.0300"
    E as 2 linhas de uso ficam com custo real "0.0050" e o desfecho "orphan"
    E nenhuma linha de uso nova foi criada
```

### 7.5 `tests/acceptance/t7/estados_do_job.feature`

```gherkin
# language: pt
@t7
Funcionalidade: Estados do job
  Para acompanhar e controlar o processamento
  Como operador do lote
  Quero que o job só mude de estado pelas transições previstas

  @R1
  Esquema do Cenário: transições permitidas e proibidas
    Dado um job no estado <de>
    Quando é pedida a transição para <para>
    Então a transição é <resultado>

    Exemplos:
      | de                    | para                  | resultado |
      | QUEUED                | RUNNING               | aceita    |
      | QUEUED                | CANCELLED             | aceita    |
      | QUEUED                | FAILED                | recusada  |
      | QUEUED                | COMPLETED             | recusada  |
      | QUEUED                | PAUSED_BUDGET         | recusada  |
      | RUNNING               | PAUSED_BUDGET         | aceita    |
      | RUNNING               | COMPLETED             | aceita    |
      | RUNNING               | COMPLETED_WITH_ERRORS | aceita    |
      | RUNNING               | FAILED                | aceita    |
      | RUNNING               | CANCELLED             | aceita    |
      | RUNNING               | QUEUED                | recusada  |
      | PAUSED_BUDGET         | CANCELLED             | aceita    |
      | PAUSED_BUDGET         | FAILED                | aceita    |
      | PAUSED_BUDGET         | RUNNING               | recusada  |
      | PAUSED_BUDGET         | COMPLETED             | recusada  |
      | COMPLETED             | RUNNING               | recusada  |
      | COMPLETED_WITH_ERRORS | RUNNING               | recusada  |
      | FAILED                | RUNNING               | recusada  |
      | CANCELLED             | RUNNING               | recusada  |
      | CANCELLED             | COMPLETED             | recusada  |

  @R1 @lento
  Cenário: duas transições concorrentes a partir do mesmo estado, só uma vence
    Dado um job RUNNING
    Quando são pedidas ao mesmo tempo as transições para COMPLETED e para CANCELLED
    Então exatamente uma transição é aceita
    E o estado final do job é o da transição aceita

  @R2
  Cenário: jobs entram em execução por ordem de criação, até MAX_CONCURRENT_JOBS
    Dado MAX_CONCURRENT_JOBS igual a 2
    E os jobs QUEUED "J1", "J2" e "J3", criados nessa ordem
    Quando o worker executa um ciclo
    Então "J1" e "J2" ficam RUNNING com data de início preenchida
    E "J3" continua QUEUED

  @R2
  Cenário: vaga liberada é ocupada pelo próximo da fila
    Dado MAX_CONCURRENT_JOBS igual a 1
    E o job "J1" RUNNING com todos os itens concluídos
    E o job "J2" QUEUED
    Quando o worker executa um ciclo
    Então "J1" fica COMPLETED
    E "J2" fica RUNNING

  @R16
  Cenário: job com todos os itens concluídos ou pulados fica COMPLETED
    Dado um job gratuito RUNNING, totalmente semeado, com itens apenas DONE e SKIPPED
    Quando o worker executa um ciclo
    Então o job fica COMPLETED com data de término preenchida

  @R16
  Cenário: job com algum item falho fica COMPLETED_WITH_ERRORS
    Dado um job gratuito RUNNING, totalmente semeado, com 9 itens DONE e 1 item FAILED
    Quando o worker executa um ciclo
    Então o job fica COMPLETED_WITH_ERRORS

  @R16
  Cenário: job não termina enquanto a semeadura não acabou
    Dado SEED_PAGE_SIZE igual a 500
    E um lote importado com 1200 empresas ativas
    E um job gratuito RUNNING sobre o lote com a primeira página semeada e todos os seus itens concluídos
    Quando o worker executa um ciclo
    Então o job continua RUNNING
    E o job tem itens REGISTRY da segunda página

  @R16
  Cenário: lote vazio termina sem erro
    Dado um lote importado sem nenhuma empresa aceita
    E um job gratuito QUEUED sobre o lote
    Quando o worker processa o job até o fim
    Então o job fica COMPLETED
    E o job não tem itens

  @R16
  Cenário: falha de coordenação derruba só o job afetado
    Dado os jobs gratuitos RUNNING "J1" e "J2", cada um com 3 empresas ativas ainda não semeadas
    E que a leitura de empresas para semear "J1" falha de forma inesperada
    Quando o worker executa um ciclo
    Então "J1" fica FAILED com data de término preenchida
    E o contador "worker.job_errors" de "J1" vale 1
    E "J1" não tem item PENDING
    E "J2" continua RUNNING

  @R15 @R16
  Cenário: job pausado por orçamento nunca vira COMPLETED
    Dado um job PAUSED_BUDGET, totalmente semeado, com itens apenas DONE e WAITING_BUDGET
    Quando o worker executa um ciclo
    Então o job continua PAUSED_BUDGET, com data de término preenchida

  @R12
  Cenário: cancelamento interrompe novas tarefas e deixa terminar as que estão em andamento
    Dado MAX_COMPANY_CONCURRENCY igual a 2
    E um job gratuito RUNNING com 10 empresas ativas
    E 2 etapas em execução que só terminam quando liberadas
    Quando o job é cancelado e as etapas em execução são liberadas
    Então o job fica CANCELLED com data de término preenchida
    E os 2 itens que estavam em execução ficam DONE
    E nenhuma etapa seguinte foi criada para essas 2 empresas
    E os 8 itens que estavam PENDING ficam CANCELLED
    E nenhuma etapa começou depois do cancelamento

  @R12
  Cenário: job cancelado na fila nunca é semeado
    Dado um job gratuito QUEUED sobre um lote com 10 empresas
    Quando o job é cancelado
    E o worker executa um ciclo
    Então o job fica CANCELLED
    E o job não tem itens

  @R12 @custo
  Cenário: cancelamento não deixa reserva pendurada
    Dado um job RUNNING com busca habilitada e 1 etapa DOMAIN_PAID em execução com cobrança aberta
    Quando o job é cancelado e a etapa em execução é liberada
    Então o valor reservado do job é "0"
    E nenhuma linha de uso do provedor fica com custo real nulo
    E nenhuma etapa seguinte foi criada para a empresa

  # novo 2026-12-21
  @R12 @R9
  Cenário: item que entra em nova tentativa em job cancelado termina cancelado
    Dado um job gratuito RUNNING com uma empresa ativa
    E 1 etapa REGISTRY em execução que só termina quando liberada e então falha de forma temporária
    Quando o job é cancelado e a etapa em execução é liberada
    Então o job fica CANCELLED
    E o item REGISTRY fica CANCELLED
    E a etapa REGISTRY foi executada 1 vez para a empresa
    E nenhum item do job está PENDING nem RUNNING

  # novo 2026-12-21
  @R12 @R5
  Cenário: item de worker morto em job cancelado é cancelado quando a posse expira
    Dado um job gratuito CANCELLED com 1 item REGISTRY RUNNING com prazo de posse vencido há 1 segundo e 1 tentativa contada
    Quando o worker executa um ciclo
    Então o item REGISTRY fica CANCELLED
    E a etapa REGISTRY não foi executada
    E nenhum item do job está PENDING nem RUNNING

  @R21
  Cenário: contadores do job refletem o que aconteceu com cada item
    Dado um job gratuito RUNNING com 3 empresas ativas
    E que a etapa REGISTRY devolve o contador "registry.inactive" igual a 1 para uma das empresas
    Quando o worker processa o job até o fim
    Então o job tem 3 itens REGISTRY em DONE
    E o contador "registry.inactive" do job vale 1
    E o contador "worker.companies_seeded" do job vale 3
    E todas as chaves de contador do job pertencem ao catálogo da Fase 0

  @R21 @lento
  Cenário: incrementos concorrentes de contador não se perdem
    Dado um job gratuito RUNNING
    Quando 20 tarefas incrementam o contador "worker.retries" do job ao mesmo tempo
    Então o contador "worker.retries" do job vale 20
```

### 7.6 `tests/acceptance/t7/estimativa.feature`

```gherkin
# language: pt
@t7 @custo
Funcionalidade: Estimativa antes de gastar
  Para decidir a passada paga com o preço na mão
  Como dono do orçamento
  Quero a contagem por etapa paga e o custo estimado, sem executar nada

  Contexto:
    Dado as tarifas vigentes:
      | provedor        | operação     | custo por unidade |
      | brave           | search       | 0.0050            |
      | openai          | match        | 0.0010            |
      | millionverifier | verify       | 0.0039            |
    E os provedores configurados "brave" para busca, "openai" para IA e "millionverifier" para verificação de e-mail
    E um lote importado com:
      | empresas | elegibilidade | estado de domínio |
      | 4        | ELIGIBLE      | FREE_EXHAUSTED    |
      | 2        | ELIGIBLE      | REVIEW_REQUIRED   |
      | 3        | ELIGIBLE      | CONFIRMED         |
      | 5        | INELIGIBLE    | PENDING           |
      | 1        | NOT_IN_REGISTRY | PENDING         |
    E 10 e-mails distintos aprovados na fase gratuita, pertencentes às empresas elegíveis do lote

  @R17
  Cenário: estimativa com todas as opções pagas
    Quando a estimativa é pedida com busca, IA e verificação de e-mail habilitadas
    Então a estimativa informa 15 empresas
    E a estimativa por etapa é DOMAIN_PAID 6 e VALIDATE_PAID 10
    E o custo estimado de busca é "0.02"
    E o custo estimado de IA é "0.01"
    E o custo estimado de verificação de e-mail é "0.04"
    E o custo estimado total é "0.07"
    E as premissas incluem "1 busca por empresa" e "tarifas de config/tariffs.toml"

  @R17
  Cenário: estimativa não executa nem grava nada
    Quando a estimativa é pedida com busca, IA e verificação de e-mail habilitadas
    Então nenhum job foi criado
    E nenhum item de job foi criado
    E nenhuma chamada paga foi registrada
    E nenhuma reserva de orçamento foi feita

  @R17
  Cenário: opção desligada não entra na conta
    Quando a estimativa é pedida apenas com verificação de e-mail habilitada
    Então a estimativa por etapa é DOMAIN_PAID 0 e VALIDATE_PAID 10
    E o custo estimado de busca é "0.00"
    E o custo estimado de IA é "0.00"
    E o custo estimado total é "0.04"

  @R17
  Cenário: passada gratuita custa zero
    Quando a estimativa é pedida sem nenhuma opção paga
    Então a estimativa por etapa é DOMAIN_PAID 0 e VALIDATE_PAID 0
    E o custo estimado total é "0.00"

  @R17
  Cenário: e-mail já verificado dentro da validade ou em domínio catch-all não é contado
    Dado que 2 dos e-mails já têm verificação DELIVERABLE dentro da validade
    E que 3 dos e-mails são de um domínio marcado como catch-all
    Quando a estimativa é pedida apenas com verificação de e-mail habilitada
    Então a estimativa por etapa é DOMAIN_PAID 0 e VALIDATE_PAID 5

  @R17
  Cenário: o mesmo e-mail em várias empresas é contado uma vez
    Dado que 1 dos e-mails também pertence a outras 3 empresas elegíveis do lote
    Quando a estimativa é pedida apenas com verificação de e-mail habilitada
    Então a estimativa por etapa é DOMAIN_PAID 0 e VALIDATE_PAID 10

  @R17
  Cenário: a estimativa respeita max_companies na ordem da semeadura
    Quando a estimativa é pedida com busca habilitada e max_companies igual a 5
    Então a estimativa informa 5 empresas
    E a contagem de DOMAIN_PAID considera apenas as 5 primeiras empresas na ordem de raiz de CNPJ

  @R17
  Cenário: lote que ainda não passou pela fase gratuita é estimado pelo teto
    Dado um lote importado com 8 empresas de elegibilidade PENDING e estado de domínio PENDING
    Quando a estimativa é pedida com busca habilitada para esse lote
    Então a estimativa por etapa é DOMAIN_PAID 8 e VALIDATE_PAID 0
    E as premissas incluem "8 empresas ainda sem passada gratuita contadas como busca (teto)"

  @R18
  Cenário: sem tarifa vigente não há estimativa
    Dado que não há tarifa vigente para "brave"/"search"
    Quando a estimativa é pedida com busca habilitada
    Então a estimativa falha com o código "TARIFF_NOT_FOUND"
```

### 7.7 `tests/acceptance/t7/limites_de_taxa.feature`

```gherkin
# language: pt
@t7
Funcionalidade: Limites de taxa por host e por provedor
  Para não sobrecarregar sites de empresas nem estourar a cota dos provedores
  Como operador responsável
  Quero uma requisição por host por vez e um ritmo máximo por provedor

  Contexto:
    Dado o relógio controlado pelo teste

  @R19
  Cenário: uma requisição simultânea por host
    Quando 3 tarefas pedem passagem para o host "exemplo.example" ao mesmo tempo
    Então no máximo 1 tarefa esteve dentro do limite do host "exemplo.example" por vez
    E as 3 tarefas passaram, uma depois da outra

  @R19
  Cenário: hosts diferentes não se bloqueiam
    Quando 1 tarefa ocupa o host "exemplo.example"
    E outra tarefa pede passagem para o host "outro.example"
    Então a tarefa de "outro.example" passa sem esperar

  @R19
  Cenário: o host é comparado sem diferença de maiúsculas nem ponto final
    Quando 1 tarefa ocupa o host "Exemplo.Example."
    E outra tarefa pede passagem para o host "exemplo.example"
    Então a segunda tarefa espera a primeira sair

  @R19
  Cenário: a passagem é devolvida mesmo quando a tarefa falha ou é cancelada
    Dado 1 tarefa que ocupa o host "exemplo.example" e termina com erro
    Quando outra tarefa pede passagem para o host "exemplo.example"
    Então a tarefa passa sem esperar

  @R19
  Cenário: hosts ociosos são esquecidos para a memória não crescer sem limite
    Dado um limitador configurado para guardar no máximo 100 hosts
    Quando 1000 hosts distintos são usados e liberados, um depois do outro
    Então o limitador guarda no máximo 100 hosts

  @R20
  Cenário: o provedor respeita o ritmo configurado
    Dado o provedor "fake-search" limitado a 2 requisições por segundo, com rajada de 2 e 10 simultâneas
    Quando 6 tarefas pedem passagem para o provedor "fake-search" no mesmo instante
    Então 2 passam imediatamente
    E as outras 4 passam ao longo dos 2 segundos seguintes do relógio
    E nenhuma espera usou tempo real

  @R20
  Cenário: o provedor respeita o máximo de chamadas simultâneas
    Dado o provedor "fake-verifier" limitado a 100 requisições por segundo, com rajada de 100 e 2 simultâneas
    Quando 5 tarefas pedem passagem para o provedor "fake-verifier" e ficam dentro do limite
    Então no máximo 2 tarefas estiveram dentro do limite ao mesmo tempo

  @R20
  Cenário: depois de um 429 o provedor fica em silêncio pelo tempo pedido
    Dado o provedor "fake-search" limitado a 10 requisições por segundo, com rajada de 10 e 10 simultâneas
    Quando o provedor "fake-search" é adiado por 30 segundos
    E 1 tarefa pede passagem para o provedor "fake-search"
    Então a tarefa só passa depois de 30 segundos do relógio

  @R20
  Cenário: provedor sem limite configurado usa o padrão conservador
    Quando 3 tarefas pedem passagem para o provedor "provedor-desconhecido" no mesmo instante
    Então 1 passa imediatamente
    E as outras 2 passam uma por segundo do relógio

  @R20
  Cenário: adiamento abusivo é limitado
    Dado o provedor "fake-search" limitado a 10 requisições por segundo, com rajada de 10 e 10 simultâneas
    Quando o provedor "fake-search" é adiado por 86400 segundos
    E 1 tarefa pede passagem para o provedor "fake-search"
    Então a tarefa passa depois de no máximo RETRY_AFTER_MAX_SECONDS segundos do relógio

  @R20
  Cenário: adiamento menor não encurta um adiamento maior já pedido
    Dado o provedor "fake-search" limitado a 10 requisições por segundo, com rajada de 10 e 10 simultâneas
    Quando o provedor "fake-search" é adiado por 30 segundos
    E o provedor "fake-search" é adiado por 5 segundos
    E 1 tarefa pede passagem para o provedor "fake-search"
    Então a tarefa só passa depois de 30 segundos do relógio

  @R25
  Cenário: uma tarefa por vez em cada chave exclusiva
    Quando 3 tarefas pedem exclusividade para a chave "crawl:d1" ao mesmo tempo
    Então no máximo 1 tarefa esteve dentro da chave "crawl:d1" por vez
    E as 3 tarefas passaram, uma depois da outra

  @R25
  Cenário: chaves diferentes não se bloqueiam
    Quando 1 tarefa ocupa a chave "verify:EMAIL:aaa"
    E outra tarefa pede exclusividade para a chave "verify:EMAIL:bbb"
    Então a tarefa de "verify:EMAIL:bbb" passa sem esperar

  @R25
  Cenário: a exclusividade é devolvida mesmo quando a tarefa falha ou é cancelada
    Dado 1 tarefa que ocupa a chave "dns:d1" e termina com erro
    Quando outra tarefa pede exclusividade para a chave "dns:d1"
    Então a tarefa passa sem esperar

  @R25
  Cenário: chaves ociosas são esquecidas para a memória não crescer sem limite
    Quando 1000 chaves exclusivas distintas são usadas e liberadas, uma depois da outra
    Então o limitador não guarda nenhuma chave exclusiva
```

### 7.8 `tests/acceptance/t7/retomada_e_desligamento.feature`

```gherkin
# language: pt
@t7
Funcionalidade: Retomada após queda e desligamento gracioso
  Para que reiniciar o worker nunca custe trabalho nem dinheiro em dobro
  Como operador do lote
  Quero que o processamento continue de onde parou

  @R23 @lento
  Cenário: job interrompido por queda termina depois do reinício
    Dado um lote importado com 30 empresas ativas
    E um job gratuito RUNNING sobre o lote
    E um worker que cai de forma abrupta depois de concluir 12 itens, deixando 3 itens RUNNING
    Quando um novo worker inicia depois que a posse dos 3 itens expira
    E o novo worker processa o job até o fim
    Então o job fica COMPLETED
    E cada empresa tem exatamente um item por etapa
    E os 3 itens interrompidos ficam DONE com 2 tentativas contadas
    E nenhum item concluído antes da queda foi executado de novo

  @R23 @lento
  Cenário: queda entre o fim da etapa e a gravação do resultado repete a etapa sem duplicar efeito
    Dado um job gratuito RUNNING com uma empresa ativa
    E um worker que cai depois de a etapa REGISTRY terminar e antes de o item ser gravado como DONE
    Quando um novo worker inicia depois que a posse expira
    E o novo worker processa o job até o fim
    Então a etapa REGISTRY foi executada 2 vezes para a empresa
    E a empresa tem exatamente um item por etapa
    E o job fica COMPLETED

  @R23 @lento
  Cenário: o novo worker não espera a posse de itens que ele mesmo não tem
    Dado um job gratuito RUNNING com 5 itens PENDING e 1 item RUNNING com posse válida de outro worker
    Quando um novo worker inicia e executa um ciclo
    Então os 5 itens PENDING são processados
    E o item em posse do outro worker não é tocado

  @R22
  Cenário: desligamento gracioso espera as tarefas em andamento
    Dado um job gratuito RUNNING com 10 empresas ativas
    E 2 etapas em execução que terminam em 5 segundos
    E SHUTDOWN_GRACE_SECONDS igual a 30
    Quando o worker recebe o sinal de término
    Então o worker não reserva novos itens
    E as 2 etapas em execução terminam e seus itens ficam DONE
    E o worker encerra com código de saída 0
    E o job continua RUNNING

  @R22
  Cenário: tarefa que não termina no prazo é cancelada e devolvida à fila
    Dado um job gratuito RUNNING com uma empresa ativa
    E 1 etapa em execução que não termina
    E SHUTDOWN_GRACE_SECONDS igual a 30
    Quando o worker recebe o sinal de término e o prazo de 30 segundos se esgota
    Então a etapa é cancelada
    E o item volta a PENDING, sem tentativa descontada e sem prazo de posse
    E o worker encerra com código de saída 0

  @R22 @custo
  Cenário: desligamento libera a reserva da chamada paga interrompida
    Dado um job RUNNING com busca habilitada e 1 etapa DOMAIN_PAID em execução com cobrança aberta
    E a etapa não termina dentro do prazo de desligamento
    Quando o worker recebe o sinal de término e o prazo se esgota
    Então o valor reservado do job é "0"
    E o valor gasto do job é "0"
    E o uso do provedor fica liquidado com 0 unidades e custo real "0"
    E o item DOMAIN_PAID volta a PENDING, sem tentativa descontada e sem prazo de posse

  @R22
  Cenário: segundo sinal encerra imediatamente
    Dado um job gratuito RUNNING com 1 etapa em execução que não termina
    Quando o worker recebe o sinal de término duas vezes
    Então o worker encerra sem esperar o prazo
    E o item interrompido volta à fila quando a posse expira

  @R24 @privacidade
  Cenário: logs do worker não carregam dados de contato
    Dado um job gratuito RUNNING com uma empresa cuja razão social contém "contato@exemplo.example"
    Quando o worker processa o job até o fim
    Então cada linha de log é um JSON com "event", "job_id" e, quando houver, "job_item_id", "step" e "error_code"
    E o texto "contato@exemplo.example" não aparece no log
```

## 8. Testes unitários obrigatórios (TDD)

Em `tests/unit/t7/`. Sem rede, sem `sleep` real (`FrozenClock`). Exceção única (D7-3): tempo da etapa, prazo de desligamento e espera ociosa são do laço de eventos; os testes deles injetam durações de no máximo `0.05` s no construtor do `Worker` e prendem o handler num `asyncio.Event`. Funções puras (`job_state`, `retry`, `limits`) são testadas sem banco. O que grava (`executor`, `budget`, `seeding`, `admission`, `estimate`, `runner`) é testado contra o Postgres de teste com a fixture `db_session`/`session_factory` da Fase 0 (transação desfeita ao final) e as funções reais de `app/repositories/` — **não** escreva repositório falso em memória: a regra está no SQL da Fase 0, e um falso só testaria o falso. Para verificar "qual função foi chamada", observe o estado no banco.

**`test_job_state.py`**

- `can_transition` para **todos** os 49 pares de estados: verdadeiro exatamente nos 9 pares da tabela de R1 (`QUEUED → FAILED` é falso).
- `allowed_sources(CANCELLED) == {QUEUED, RUNNING, PAUSED_BUDGET}`; `allowed_sources(FAILED) == {RUNNING, PAUSED_BUDGET}`; `allowed_sources(QUEUED) == ∅`.
- Todo estado de `TERMINAL_JOB_STATUSES` tem conjunto de saída vazio; `PAUSED_BUDGET` não está em `TERMINAL_JOB_STATUSES`.
- `cancel_job` (já implementado na Fase 0; estes testes só conferem o comportamento, nenhum código de produção novo): job `RUNNING` com 2 itens `PENDING` e 1 `WAITING_BUDGET` → `True`, `finished_at` preenchido, os 2 `PENDING` viram `CANCELLED`, o `WAITING_BUDGET` não muda; job `COMPLETED` → `False`; job inexistente → `False`; segunda chamada → `False`.

Não há `test_pipeline.py` na T7: `resolve_next_step` e `STEP_PRIORITY` são da Fase 0 e testados lá (00 §8).

**`test_retry.py`**

- `base=2, cap=300`, `rng` falso devolvendo 0 → 2, 4, 8 para tentativas 1, 2, 3; devolvendo quase 1 → < 4, < 6, < 10.
- Tentativa 20 → 300 (teto, sem overflow).
- `retry_after=60` na tentativa 1 → ≥ 60; `retry_after=1` → mantém o exponencial; `retry_after=86400`, `retry_after_cap=3600` → 3600.
- `retry_after` negativo, `nan`, `inf` → ignorado.
- Propriedade (hypothesis, recomendado): `0 < delay <= max(cap, retry_after_cap)`.

**`test_executor.py`** (um teste por linha da tabela "Desfechos de um item")

- `StepResult(DONE, next_step=DOMAIN_FREE)` em item `REGISTRY` → item `DONE`; existe item `DOMAIN_FREE` `PENDING` da empresa; contadores do handler (`{"registry.active": 1}`) somados ao job.
- `StepResult(SKIPPED, next_step=DOMAIN_FREE)` → item `SKIPPED`, etapa seguinte criada do mesmo jeito.
- `StepResult(DONE, next_step=DOMAIN_PAID)` com busca e IA desligadas → próximo item é `VALIDATE_FREE` (`resolve_next_step`); com busca ligada → `DOMAIN_PAID`.
- `StepResult(DONE, next_step=VALIDATE_PAID)` com verificação desligada → nenhum item novo.
- `StepResult(DONE, next_step=None)` → nenhum item novo.
- `ProviderTemporaryError` na tentativa 1 e 2 → item `PENDING` com `next_retry_at` no intervalo de R9, `error_code` gravado, `worker.retries` +1 a cada vez; na tentativa 3 → `FAILED` com o código da falha, sem `worker.retries`.
- `ProviderRateLimitedError(retry_after_seconds=60)` → `next_retry_at >= now + 60 s`; `worker.rate_limited` +1 e `worker.retries` +1.
- `ProviderTimeoutError` → `worker.timeouts` +1. `RetryableError("X", error_code="FETCH_TIMEOUT")` → `worker.timeouts` não muda.
- `PermanentError` → `FAILED`, uma execução, `worker.retries` 0.
- `RuntimeError("contato@exemplo.example")` → `FAILED`/`UNEXPECTED`; `log_lines` sem o texto.
- `BudgetExceededError` → item `WAITING_BUDGET` com `error_code="BUDGET_EXCEEDED"`, `attempt_count` não devolvido, job `PAUSED_BUDGET`, outros itens pagos `PENDING` do job viram `WAITING_BUDGET`, `worker.budget_denied` +1; segunda ocorrência com o job já pausado não levanta e soma +1.
- Handler mais lento que o tempo da etapa: `step_timeout_seconds=0.01` injetado e handler preso num `asyncio.Event` (não é o relógio falso que vence o tempo; D7-3) → retry com `error_code="WORKER_STEP_TIMEOUT"`, `worker.timeouts` +1; na tentativa 3 → `FAILED` com `WORKER_STEP_TIMEOUT` e nenhuma etapa seguinte (D7-5).
- Handler levanta `asyncio.CancelledError` por conta própria (sem `task.cancel()` do worker) → item `FAILED` com `UNEXPECTED`; a tarefa do item não propaga o cancelamento (D7-4).
- `BudgetExceededError` com o job já `CANCELLED` → item `CANCELLED`, `worker.budget_denied` não muda, job continua `CANCELLED`, nenhuma exceção (R15 passo 1).
- R26, erro transitório: a gravação do desfecho levanta erro com SQLSTATE `40P01` nas 2 primeiras vezes e passa na terceira (o teste embrulha `session_factory` ou a função de gravação) → item `DONE`, o handler foi chamado **uma** vez, 2 eventos `worker.record_retry`.
- R26, erro persistente: a gravação levanta `40001` três vezes, ou levanta `RuntimeError` uma vez → item continua `RUNNING` com o mesmo `locked_until`, `error_code` nulo, **não** `FAILED`; evento `worker.record_failed`; depois de avançar o `FrozenClock` além da posse, o ciclo seguinte reserva e executa o item de novo.
- Código fora do padrão em erro **retentável** (`RetryableError` com `error_code="codigo invalido!"`) → o item reagendado tem `error_code="WORKER_INVALID_ERROR_CODE"` no banco (o executor validou com `ERROR_CODE_RE` antes de `schedule_retry`, que não valida).
- Etapa sem handler → `FAILED` com `WORKER_HANDLER_NOT_REGISTERED`.
- Posse perdida (o teste muda `locked_until` do item no banco antes de o handler devolver) → item intacto, nenhuma etapa seguinte, contadores do handler não somados, `worker.lease_lost` +1, evento `worker.item.lease_lost` logado.
- Job `CANCELLED` no momento da conclusão → item `DONE`, nenhuma etapa seguinte.
- Job `CANCELLED` e handler levanta erro retentável → o item termina `CANCELLED` (R12c), não `PENDING`. O teste confere o estado no banco; o executor só chamou `schedule_retry` (nenhuma chamada a `get_job`, `cancel_open_items` ou `park_paid_items` no caminho do retry — verificado por `grep` em `executor.py`).
- Desligamento (R22) com o job já `CANCELLED` → o item devolvido termina `CANCELLED`; com o job `PAUSED_BUDGET` e item pago → termina `WAITING_BUDGET`.
- Job `PAUSED_BUDGET` e `next_step=VALIDATE_PAID` com verificação ligada → item novo nasce `WAITING_BUDGET`.
- Job `PAUSED_BUDGET` e handler de etapa paga (que já estava em execução) levanta erro retentável → o item termina `WAITING_BUDGET`, não `PENDING`.
- `AppError` com `error_code="codigo invalido!"` vindo do handler → gravado `WORKER_INVALID_ERROR_CODE`; se a classe era retentável, o item é reagendado.
- `StepContext` entregue ao handler: `job_item_id == item.id`, `attempt == item.attempt`, `options` do job.

**`test_budget.py`** (`PostgresBudgetGate` real sobre `session_factory`; tarifas de `tests/fixtures/t7/tariffs.toml`)

- Cobrança dentro do saldo: dentro do bloco, `reserved_usd == unit × units` e existe uma linha de uso com custo real nulo; `current_charge.get()` é o `Charge` devolvido; `units=3` multiplica.
- Saída normal sem `report_usage` → `reserved_usd` 0, `spent_usd == estimado`, linha de uso com `units` e custo estimado.
- `report_usage(units=0)` → `spent_usd` 0, linha de uso com 0 unidades e custo 0. `report_usage(units=2)` com `units=3` reservadas → custo de 2 unidades.
- `report_usage(actual_cost_usd=Decimal("0.0007"))` → `spent_usd == 0.0007`.
- Exceção no bloco sem `report_usage` → `reserved_usd` 0, `spent_usd` 0, linha de uso com 0 unidades e custo 0; a exceção sai como entrou.
- Exceção no bloco **depois** de `report_usage(units=1)` → liquida 1 unidade.
- `asyncio.CancelledError` no bloco → reserva liberada (a saída é protegida por `shield`) e `CancelledError` relançado.
- Saldo insuficiente → `BudgetExceededError`, `reserved_usd` não muda, **nenhuma** linha de uso; saldo exatamente igual → concede.
- Job `QUEUED`, `PAUSED_BUDGET`, `CANCELLED`, `COMPLETED` → `BudgetExceededError`.
- Sem tarifa → `TariffNotFoundError`; `reserved_usd` não muda; nenhuma linha de uso.
- Custo estimado zero (provedor `fake`) em job sem saldo → concede; custo zero em job `PAUSED_BUDGET` ou `CANCELLED` → também concede (`reserve_budget` não olha o status com valor 0; R13).
- Deveres da saída (ADR-0006): depois do bloco, `charge.settled is True` e `charge.report(units=1)` levanta `RuntimeError`; `report_usage(metadata={"credits": Decimal("1.5")})` → `metadata_minimized["credits"] == "1.5"` (texto); duas chamadas `report_usage(units=1)` no mesmo bloco → linha de uso com 2 unidades.
- `job_id=None` → nenhuma mudança em `jobs`; uma linha de uso com `job_id` nulo, liquidada na saída.
- `units=0` → `ValueError`.
- Depois do bloco, `current_charge.get()` volta a `None`; duas cobranças em tarefas asyncio distintas não enxergam uma à outra.
- `remaining`: `budget 1.00`, gasto `0.30`, reservado `0.20` → `0.50`; job inexistente → `0`.
- Recuperação de órfã (`Worker.start`): job com uma linha de uso de custo real nulo e `reserved_usd = 0.005` → `reserved_usd` 0, `spent_usd` +0.005, a mesma linha com custo real 0.005 e `metadata_minimized["outcome"] == "orphan"`, nenhuma linha nova.
- Aritmética só com `Decimal`; `Decimal("0.0039") × 3 == Decimal("0.0117")` exato.

**`test_limits.py`** (`FrozenClock` da Fase 0, sem subclasse: `FrozenClock.sleep` **já** avança o relógio. O que ele não faz é ceder ao laço de eventos; quando o teste precisa que outra tarefa rode enquanto uma espera, o próprio teste cede com `await asyncio.sleep(0)`)

- Os cenários da seção 7.7, mais: reentrada no mesmo host ou na mesma chave exclusiva pela mesma tarefa **bloqueia** (não é reentrante — documentado); `defer_provider` com `seconds <= 0`, `nan` ou `inf` é ignorado; balde não acumula além de `burst` depois de ocioso; cancelar uma tarefa que espera token não consome token nem prende o semáforo; cancelar uma tarefa que espera uma chave exclusiva não prende a chave; a limpeza de hosts nunca remove host ocupado; `exclusive("a")` não ocupa `host("a")` nem `provider("a")`.
- `build_rate_limits(settings, clock=clock)` devolve objeto com os quatro métodos; `provider("brave")` usa `PROVIDER_LIMITS["brave"]`; `provider("provedor-desconhecido")` usa `DEFAULT_PROVIDER_LIMIT`.

**`test_seeding.py`**

- 1.200 empresas → três páginas; depois de cada uma, `jobs.seed_cursor` é o CNPJ da última empresa semeada na ordem `(cnpj_root, is_head DESC, cnpj)`; `seeded_at` só fica preenchido na terceira; `worker.companies_seeded` 500, 1.000, 1.200.
- `max_companies=10` → uma página de 10, terminada.
- `max_companies=600` → páginas de 500 e 100; `worker.companies_seeded` 600.
- `run_cycle` não semeia quando `count_pending(REGISTRY) >= SEED_PAGE_SIZE`.
- Retomada: job com `seed_cursor` no 500º CNPJ e contador 500 → a página seguinte começa no 501º; nenhum item duplicado; contador termina em 1.200.
- Itens `REGISTRY` são criados (`seq` crescente) na ordem `(cnpj_root, is_head DESC, cnpj)`: raízes em ordem crescente e, dentro da raiz, a matriz antes das filiais. Entrada do teste: raiz "A" com a matriz e 2 filiais, raiz "B" só com 2 filiais, gravadas fora de ordem → saída: matriz de A, filiais de A por `cnpj`, filiais de B por `cnpj`.
- Lote vazio → `seeded_at` preenchido na primeira chamada, contador ausente ou 0.
- Job `PAUSED_BUDGET` com `seeded_at` nulo continua sendo semeado, página a página, até `seeded_at` ficar preenchido; job `CANCELLED` não.

**`test_admission.py`**

- R2: limite, ordem, `PAUSED_BUDGET` sem `finished_at` ocupa vaga, com `finished_at` não ocupa.
- R16: `COMPLETED` (só `DONE`/`SKIPPED`), `COMPLETED_WITH_ERRORS` (algum `FAILED`), nada (ainda há `PENDING`/`RUNNING`), nada (`seeded_at` nulo), nada (tarefa em andamento).
- R15: job `PAUSED_BUDGET`, semeado, só com itens `DONE` e `WAITING_BUDGET` → `finished_at` preenchido uma única vez e status continua `PAUSED_BUDGET`; com um item gratuito `PENDING` → `finished_at` continua nulo; com `seeded_at` nulo e nenhum item aberto → `finished_at` continua nulo.
- R15 (V06): job `PAUSED_BUDGET`, semeado, com um item pago `RUNNING` de posse vencida → no mesmo ciclo o item vira `WAITING_BUDGET` e o job recebe `finished_at`; com um item pago `RUNNING` de posse ainda válida → o item não muda e `finished_at` continua nulo.
- R12e (V06): job `CANCELLED` com um item `RUNNING` de posse vencida → o ciclo deixa o item `CANCELLED`; o mesmo item com posse válida não muda.
- Ordem do passo 1: item pago `RUNNING` de posse vencida **com 3 tentativas contadas** em job `PAUSED_BUDGET` → termina `WAITING_BUDGET`, não `FAILED` (a varredura roda antes de `fail_exhausted_leases`); o análogo em job `CANCELLED` → `CANCELLED`.
- Perder a corrida para o cancelamento (`set_job_status` devolve `False`) não levanta.
- Falha de coordenação (o teste faz `seed_next_page` levantar para um job) → aquele job `FAILED`, `worker.job_errors` 1, itens `PENDING` dele `CANCELLED`; o outro job do mesmo ciclo segue.
- Varredura ampla (M7-2): job `FAILED` com um item `RUNNING` de posse vencida → o ciclo deixa o item `CANCELLED`.
- Job com `options` inválido gravado direto no banco (por exemplo `{"search_enabled": "talvez"}`), `RUNNING`, com 2 itens `PENDING` → depois de um ciclo os 2 itens estão `FAILED` com `UNEXPECTED`, `worker.job_errors` do job vale 1 (somado por `claim_items`, não pelo worker) e o outro job do ciclo segue.

**`test_estimate.py`** (dados criados com `make_company` no `db_session`)

- Os cenários da seção 7.6 como tabela parametrizada, mais: arredondamento `Decimal("0.005") → "0.01"`, `Decimal("0.0049") → "0.00"`; total = soma das parcelas arredondadas; opção desligada não consulta tarifa (tarifa ausente para opção desligada não falha); `MAX_SEARCHES_PER_COMPANY=2` dobra o custo de busca e muda a premissa; lote vazio → tudo zero; empresa `NOT_IN_REGISTRY` conta em `companies` e não conta em `by_step`; as chaves de `by_step` são `Step.DOMAIN_PAID` e `Step.VALIDATE_PAID`; a estimativa não cria linha em `jobs`, `job_items` nem `provider_usage`.

**`test_runner.py`**

- Nunca mais de `MAX_COMPANY_CONCURRENCY` tarefas; a reserva pede exatamente `vagas`.
- Rodízio entre dois e três jobs; job sem itens reserváveis não bloqueia os outros.
- `run_until_idle` devolve o número de itens executados; com `max_items=3` executa 3 e para; com fila vazia devolve 0; item com `next_retry_at` no futuro não prende a chamada.
- `request_shutdown()` → nenhuma reserva depois; tarefas terminam; `shutdown()` retorna.
- Prazo esgotado (`shutdown_grace_seconds=0.01` injetado, handler preso num `asyncio.Event`) → tarefas canceladas, itens de volta a `PENDING` com `attempt_count` devolvido e `locked_until` nulo.
- D7-1: o mesmo com o item na **terceira** tentativa (`attempt_count = 3` antes do desligamento) → volta a `PENDING` com `attempt_count = 2`; não fica `FAILED` nem recebe `WORKER_MAX_ATTEMPTS_EXCEEDED`.
- Laço ocioso: `run_worker` com fila vazia, `idle_sleep_seconds` não injetável por ali (usa o padrão), e `stop` acionado pelo teste logo depois → retorna em seguida (a espera acorda com o `stop`); com `FrozenClock`, `clock.slept` continua vazio (a espera ociosa não usa o `Clock`).
- `run_worker` com `stop` já acionado → faz a recuperação de partida e sai sem reservar.
- Erro de banco em `run_cycle` dentro de `run_worker` → logado (`worker.cycle.error`), laço continua.
- Constantes incoerentes (`STEP_TIMEOUT_SECONDS >= JOB_ITEM_LEASE_SECONDS`, via `monkeypatch`) → `ConfigError` na partida.
- Todas as chaves que a T7 escreve estão em `COUNTER_KEYS` (teste que percorre as constantes de nome de contador do pacote `app.worker`).

## 9. Fixtures

Em `tests/fixtures/t7/`. Tudo fictício.

```text
tests/fixtures/t7/handlers.py      # ScriptedHandler: devolve/levanta conforme roteiro por (empresa, tentativa); registra execuções,
                                   # instantes e simultaneidade; BlockingHandler: segura até um asyncio.Event;
                                   # ChargingHandler: abre deps.budget.charge(...) e, conforme o roteiro, chama report_usage ou levanta
tests/fixtures/t7/tariffs.toml     # formato da 00 §3.6. Tarifas fictícias: fake-search/search 0.0050; brave/search 0.0050;
                                   # openai/match 0.0010; millionverifier/verify 0.0039; fake-verifier/verify 0.0039;
                                   # uma vigência futura de 0.0030 para fake-search/search
tests/fixtures/t7/lotes.py         # geradores de lote: N empresas com raízes distintas, matriz + filiais
                                   # (usa as fixtures cnpj_factory e make_company da Fase 0)
```

Use o que a Fase 0 já entrega antes de criar dublê próprio: `FakeStepHandler` cobre "devolve um resultado fixo" e "levanta um erro"; `ScriptedHandler` existe só para roteiro por tentativa e medição de simultaneidade. Não há repositório em memória (seção 8).

Empresas: nomes genéricos ("Alfa", "Beta", "Gama"), CNPJs de `cnpj_factory`, domínios `.example`. Provedores de teste: `fake-search`, `fake-verifier`, `provedor-sem-tarifa`, `provedor-desconhecido`.

## 10. Erros, limites e observabilidade

Códigos que a T7 grava em `job_items.error_code` ou levanta (prefixos `WORKER_` e `BUDGET_` reservados à trilha, 00 §5.1.3):

| `error_code` | Origem | Retentável |
|---|---|---|
| `WORKER_STEP_TIMEOUT` | executor: etapa passou de `STEP_TIMEOUT_SECONDS` | sim |
| `WORKER_MAX_ATTEMPTS_EXCEEDED` | posse vencida com tentativas esgotadas (`fail_exhausted_leases`) | não |
| `WORKER_HANDLER_NOT_REGISTERED` | etapa sem handler | não |
| `WORKER_INVALID_ERROR_CODE` | handler devolveu código fora do padrão | conforme a classe da exceção |
| `UNEXPECTED` | exceção que não é `AppError` | não |
| `BUDGET_EXCEEDED` | `BudgetExceededError` levantado por `charge`; gravado no item `WAITING_BUDGET` | não (o item é terminal) |
| `TARIFF_NOT_FOUND` | `TariffNotFoundError` de `charge` e `estimate_job` | não |
| códigos das trilhas | handlers | conforme a classe da exceção |

Limites (constantes da 00 §5.3): `JOB_ITEM_MAX_ATTEMPTS = 3`; posse 420 s; etapa 330 s; página de semeadura 500; `Retry-After` e `defer_provider` aceitos até 3.600 s; mapa de hosts até 10.000 entradas; contadores só do catálogo.

Eventos de log: `worker.start`, `worker.stop`, `worker.cycle.error`, `worker.job.admitted`, `worker.job.seeded` (`created`, `done`), `worker.job.finished` (`status`), `worker.job.paused_budget`, `worker.job.error`, `worker.item.done|skipped|retry|failed|waiting_budget` (`step`, `attempt`, `error_code`, `duration_ms`), `worker.item.lease_lost`, `worker.item.released_on_shutdown`, `worker.record_retry` (`attempt`) e `worker.record_failed` (R26; nomes da 00 §5.9), `budget.charged|settled|released|denied` (`provider`, `operation`, valores em dólar), `budget.orphan_settled`, `ratelimit.deferred` (`provider`, `seconds`).

**Nunca logado:** mensagem de exceção de handler, razão social, e-mail, telefone, URL de provedor, chave de `exclusive` (pode conter hash de contato), conteúdo de `options` além dos três booleanos.

Consultas de acompanhamento (README §15) saem de `jobs.counters` (catálogo da 00 §10), `job_items` (`status`, `step`, `error_code`) e `provider_usage`; a T7 não cria visão nem endpoint.

## 11. Segurança e privacidade

| Risco | Tratamento | Teste |
|---|---|---|
| Gasto acima do orçamento sob concorrência | R13: checagem e incremento no mesmo `UPDATE` (`reserve_budget`) | `@R13 @lento` (50 tarefas); `test_budget.py` |
| Cobrança nunca fechada (handler com defeito, cancelamento, queda) | R14 (a saída do `async with` sempre fecha, com `shield`), R22, R23 | cenários de erro, cancelamento, desligamento e órfã |
| Chamada paga sem tarifa conhecida | R18: falha fechada | `TARIFF_NOT_FOUND` |
| Chamada paga em job pausado/cancelado | R13 (`reserve_budget` exige `RUNNING`), R4 (`claim_items` não entrega paga de job pausado), R15 (`park_paid_items`) | `@R15`; `test_budget.py` |
| Item executado por dois donos gravando resultado duplo | R5: gravação condicionada ao token de posse | `@R5 @lento` |
| Item venenoso derrubando o worker em laço | tentativa contada na reserva; `WORKER_MAX_ATTEMPTS_EXCEEDED` | `@R5 @R9 @lento` |
| Dado pessoal em log via mensagem de exceção | R10, R24 | `@R10 @privacidade`, `@R24 @privacidade` |
| `Retry-After` hostil prendendo a fila por dias | teto `RETRY_AFTER_MAX_SECONDS` em R9 e em `defer_provider` | `@R9` "abusivo"; `@R20` "adiamento abusivo" |
| Contador com nome arbitrário inflando `jobs.counters` | R21: catálogo fechado da Fase 0 | `@R21` "catálogo"; `test_runner.py` |
| Sobrecarga de site de terceiros | R19: um por host | `limites_de_taxa.feature` |
| Dois trabalhos simultâneos sobre o mesmo domínio ou contato | R25: `exclusive` | `@R25` |
| Crescimento sem limite de memória (hosts, chaves) | R19: teto e limpeza; R25: chave livre é removida | `@R19` "hosts ociosos"; `@R25` "chaves ociosas" |

A T7 não toca dado de contato: só IDs, etapas, estados e valores em dólar.

## 12. Pedidos à Fase 0

**Um pedido, aprovado e em implementação (2026-12-22):** `docs/pedidos/f0-001-usage-stage-lib.md` (P7-1, compartilhado com a T6) acrescenta `stage` e `lib` às chaves aceitas por `validate_metadata` (`app/core/usage.py`). Sem ele a T6 levanta `ValueError` ao gravar o marcador e a parcela `VALIDATE_PAID` da estimativa (R17) não tem o que contar. O resto da T7 não depende do pedido: o planejador pode quebrar a trilha já e deixar a tarefa dessa parcela por último. A T7 não edita `app/core/usage.py`.

Texto da spec 00 corrigido em 2026-12-22 (sem pedido, por decisão do dono): §5.9, desligamento com tentativa devolvida (D7-1) e falha na gravação do desfecho (D7-2); §5.7, `FOR SHARE` → `FOR NO KEY UPDATE` nas linhas de `complete_item` e `schedule_retry` (M7-1).

Fora isso, a spec 00 (versão alinhada à auditoria de 2026-12-21) atendeu todos os pedidos que esta spec fazia. O SQL de referência que ficava aqui foi removido: o SQL da fila e do orçamento é da Fase 0 (D05) e está descrito na 00 §5.7. A tabela abaixo é só o mapa "o que eu pedia → onde está", para quem conhecia a versão anterior.

| Pedido antigo | Como a 00 atendeu |
|---|---|
| Quem escreve o SQL da fila e do orçamento | D05: Fase 0, em `app/repositories/` (funções de módulo). T7 implementa `PostgresBudgetGate` e `InMemoryRateLimits` atrás de `build_budget_gate` e `build_rate_limits` |
| Enums (`JobItemStatus`, elegibilidade, `StepOutcome`) | 00 §5.2: `JobItemStatus` inclui `WAITING_BUDGET` (D04); `Eligibility` inclui `NOT_IN_REGISTRY` (D03) |
| Modelos e erros | `ClaimedItem`, `SeedCompany`, `JobEstimate`, `Charge`; `RetryableError`, `PermanentError`, `BudgetExceededError`, `TariffNotFoundError`. Não existem `CompanyPipelineState`, `SeedCursor` nem `Reservation`. `ProviderUsageRow` **existe** (classe ORM, 00 §5.6); a T7 não a importa, porque grava uso só por `record_usage`/`settle_usage` |
| Protocolos | 00 §5.4: `BudgetGate.charge` (B02), `RateLimits` com `exclusive` e `defer_provider` (B12), `Clock.monotonic` |
| Esquema (`job_items` ordenável, valores monetários, contadores) | 00 §5.6: `job_items.seq` desempata a fila; `jobs.seed_cursor`, `jobs.seeded_at` |
| Repositórios com filtro por job, exclusão de pagas, token de posse, conclusão atômica | 00 §5.7 (B04): `claim_items`, `complete_item`, `fail_item`, `schedule_retry`, `mark_waiting_budget`, `park_paid_items`, `set_job_status`, `reserve_budget`, `settle_orphan_reservations` … |
| Três regras que esta spec tinha acrescentado (job pausado continua semeado; regra pós-retry; item pago sem saldo não gera etapa posterior) | ADR-0004: incorporadas à 00 (§5.2, §5.4.8, §5.4.10, §5.7). A regra pós-retry mora em `schedule_retry` (V07); `park_paid_items` e `cancel_open_items` tratam `RUNNING` com posse vencida (V06) |
| Tabela de tarifas | `Tariffs` em `app/core/tariffs.py`; operações `search`, `match`, `verify` (B13, D11) |
| Limites por provedor | constantes `PROVIDER_LIMITS` e `DEFAULT_PROVIDER_LIMIT` (00 §5.3) |
| Configurações novas | constantes em `app/domain/constants.py`, não variáveis de ambiente; posse 420 s e etapa 330 s |
| Fixture de banco com commit real | `committed_session_factory` (00 §9.1) |
| Wiring e Compose | `build_deps`, `build_handlers` (00 §5.10); `stop_grace_period: 45s` (00 §3.3) |
| Stubs nos caminhos fixos | 00 §5.9: `run_until_idle`, `run_worker`, `build_budget_gate`, `build_rate_limits`, `estimate_job`. `cancel_job` **não é stub**: já está implementado na Fase 0 (`app/worker/job_state.py`) e a T7 só o testa |
| `companies.import_id` na reimportação | D01: a empresa passa a apontar para a importação mais recente |
| Steps BDD compartilhados | 00 §9.2 |

Se, durante a implementação, faltar algo em caminho congelado, abra `docs/pedidos/t7-NNN-<assunto>.md`; não crie o que falta fora dos caminhos próprios.

## 13. Critério de pronto

- `make lint type test` verde, sem rede; todos os cenários da seção 7 (inclusive `@lento`, contra o Postgres do Compose) e todos os casos da seção 8 passando.
- Cobertura ≥ 85% de linhas em `app/worker/`; R1 a R26 citadas em ao menos um teste (R26 não tem tag própria nos `.feature`: é coberta pelo cenário aprovado `@R7` "concluir a etapa e criar a seguinte é uma única operação" e pelos casos de `test_executor.py`).
- Nenhum `asyncio.sleep`, `time.sleep`, `time.time`, `time.monotonic`, `datetime.now` ou `random.` global em `app/worker/` (verificado por `grep` no CI da trilha): data, hora, agendamento e balde de tokens só pelo `Clock`, aleatoriedade só pelo `rng` injetado. Permitidos, e só para as três durações de D7-3 (tempo da etapa, prazo de desligamento, espera ociosa): `asyncio.timeout(...)` e `asyncio.wait(..., timeout=...)` em `executor.py` e `runner.py`.
- Nenhum literal de preço em `app/worker/`; nenhuma instrução `INSERT`, `UPDATE` ou `DELETE` em `app/worker/` (só os `SELECT` de `estimate.py`).
- Nenhuma chave de contador em `app/worker/` fora de `worker.*` do catálogo; nenhuma ocorrência de `plan_next`, `reserve(`, `reconcile(`, `Reservation`, `BudgetExhausted`, `RetryableStepError`, `PermanentStepError`, `MAX_ITEM_ATTEMPTS`, `verify_email` no código da trilha.
- As assinaturas dos caminhos fixos (seção 5) continuam idênticas às da 00 §5.9.
- Teste de queda e retomada (`retomada_e_desligamento.feature`) e de orçamento sob concorrência (`orcamento.feature`, 50 tarefas) executados 20 vezes seguidas sem falha intermitente.
- `python -m app.worker` sobe com os stubs da Fase 0, processa um job gratuito de ponta a ponta com handlers stub e encerra com `SIGTERM` em menos de `SHUTDOWN_GRACE_SECONDS`.
- T8 avisada de que `estimate_job` deixou de ser stub (`cancel_job` já era real desde a Fase 0).

## 14. Fora de escopo e decisões adiadas

- Mais de um processo worker e Redis para limites (README §16): hoje `InMemoryRateLimits` (inclusive `exclusive`), o rodízio e a regra de reservas órfãs presumem processo único.
- Retorno automático de `PAUSED_BUDGET` a `RUNNING`, reativação de itens `WAITING_BUDGET` e aumento de orçamento em job existente (D04: retomar é criar outro job).
- Renovação de posse (`extend_lease`) para etapas longas; hoje vale `STEP_TIMEOUT_SECONDS < JOB_ITEM_LEASE_SECONDS`.
- Barreira rígida "filial só depois da matriz": hoje a ordem é garantida na semeadura e na fila, não por bloqueio (ver questão 1).
- Continuar a cadeia depois de falha definitiva de uma etapa (ex.: validar contatos importados quando `CONTACTS` falha), ou depois de um item `WAITING_BUDGET`.
- Disjuntor por provedor (pausar etapas pagas após N falhas definitivas seguidas).
- Prioridade entre jobs além do rodízio; limite de taxa por job.
- Calibrar `MAX_COMPANY_CONCURRENCY`, posse, tempo máximo e limites por provedor com as medidas do piloto; testes de carga.
- Estimativa de e-mails de domínios ainda não descobertos (hoje fora da conta, declarado nas premissas) e custo de IA por tokens medidos.

## Questões ao dono

Resolvidas pelo ADR-0003 e pela spec 00 e por isso retiradas daqui: quem escreve o SQL da fila (D05), estados do item e da elegibilidade (D03, D04), o job pausado ser definitivo (D04), a tarifa do matcher por chamada (D11).

Fechadas pelo ADR-0004 (2026-12-21), com a resposta que a spec já seguia:

- **Q8 — Item pago sem saldo encerra a cadeia da empresa no job.** Aceito. `DOMAIN_PAID` em `WAITING_BUDGET` não gera etapa posterior naquele job; os contatos importados da empresa não são validados nele (R15). O job seguinte sobre o mesmo lote resolve.
- **Q9 — Job pausado continua sendo semeado.** Aceito. Só etapas gratuitas rodam; o job recebe `finished_at` quando a semeadura terminou e não resta item `PENDING` nem `RUNNING` (R3, R15).

Continuam abertas (a auditoria as lista como D17 a D23, com recomendação, mas elas **não** estão no ADR-0003); a spec já segue a resposta proposta em cada uma:

1. **Matriz primeiro é ordem, não barreira** (D17). Com 10 tarefas em paralelo, uma filial pode rodar `DOMAIN_FREE` antes de a matriz confirmar o domínio, ficar `FREE_EXHAUSTED` e ir à busca paga na segunda passada. Proposta: aceitar; a T3 reconsulta a herança por raiz antes de buscar. Barreira no worker seria regra nova.
2. **Reserva órfã conta como gasto** (D18). Após queda, a cobrança aberta é liquidada pelo estimado (conservador; no máximo `MAX_COMPANY_CONCURRENCY` chamadas). A alternativa é devolver ao saldo, com risco de subcontar. Proposta: manter como gasto.
3. **`max_companies` conta empresas semeadas** (D19), inclusive as que a etapa `REGISTRY` vai descartar como inativas ou ausentes da Receita, e a estimativa informa `companies` no mesmo critério. Proposta: sim.
4. **Estimativa de IA por teto** (D23). Uma chamada ao matcher por empresa que chega a `DOMAIN_PAID`, à tarifa por chamada de `config/tariffs.toml`. Proposta: aceitar.
5. **Falha definitiva encerra a cadeia da empresa no job** (D20). **Decidida em 2026-12-22 (D7-5): mantido o corte.** Se `DOMAIN_*` ou `CONTACTS` falha em definitivo, os contatos da lista da empresa não são validados neste job; a proteção é dos handlers (D3-5/D4-1) e o piloto mede quantas empresas param assim.
6. **Mesma empresa em dois jobs ativos** (D21). Nada impede dois jobs de processarem a mesma empresa ao mesmo tempo; a segurança vem da idempotência dos handlers e de `exclusive`. Proposta: aceitar no MVP.
7. **`make test` "sem rede" × Postgres** (auditoria A22). `docs/processo/02-bdd-e-tdd.md` diz que os testes de aceite rodam no Postgres do Compose e também que `@lento` significa "exige Postgres". Esta spec marca `@lento` só onde são necessárias várias conexões com commit real; os demais usam `db_session`. Proposta: corrigir o documento de processo nesse sentido.

Resolvida em 2026-12-22 (M7-3) e retirada das abertas:

- **8. Item de worker morto em job `FAILED`.** Não é mais lacuna: a varredura `cancel_open_items(None)` do código congelado já cobre **todo job fora de {`RUNNING`, `PAUSED_BUDGET`}** (`app/repositories/job_items.py`), inclusive `FAILED`. O item termina `CANCELLED` no ciclo seguinte à posse vencer (R12e; caso em `test_admission.py`).

## Correções do auditor e decisões (2026-12-22)

Fonte: `docs/auditorias/2026-12-22-specs-05-07-08.md`. O dono adotou a proposta recomendada em todas as decisões. Cada correção mecânica foi conferida no código congelado citado antes de entrar aqui.

| Id | O que mudou nesta spec | Onde |
|---|---|---|
| M7-1 | A leitura do job com trava é `FOR NO KEY UPDATE` (`_lock_job_status`), não `FOR SHARE` | §4, R12c, R15 |
| M7-2 | `cancel_open_items(None)` varre todo job fora de {`RUNNING`, `PAUSED_BUDGET`}, não só `CANCELLED` | §4, R12e, §8 |
| M7-3 | Questão 8 resolvida por M7-2 | Questões ao dono |
| M7-4 | `mark_waiting_budget` em job fora de {`RUNNING`, `PAUSED_BUDGET`}: item `CANCELLED`, sem contadores, devolve `True` | §4, R15 passo 1, §8 |
| M7-5 | `worker.job_errors` também é somado por `claim_items` quando o job tem `options` inválido (itens abertos → `FAILED`/`UNEXPECTED`) | R21, §8 |
| M7-6 | `cancel_job` já está implementado na Fase 0; a T7 só testa | §3, §5, §8, §12, §13 |
| M7-7 | `reserve_budget` com valor 0 devolve `True` sem olhar o status; o gate não acrescenta checagem | §4, R13, §8 |
| M7-8 | Só `fail_item` valida `error_code`; `schedule_retry` não. O executor valida antes, com `ERROR_CODE_RE`, nos dois caminhos | §4, R10, §8 |
| M7-9 | Assinaturas reais de `record_usage` e `settle_usage` | §4, R13, R14 |
| M7-10 | Deveres do gate na saída: `charge.settled = True`, `Decimal` → `str` no metadado, `Charge.report` acumula | R14, §8 |
| M7-11 | `FrozenClock.sleep` já avança o relógio; o que falta é ceder ao laço. Sem subclasse local | §8 (`test_limits.py`) |
| M7-12 | Cabeçalho cita ADR-0008/0009 e D4-1 | Cabeçalho |
| D7-1 | Desligamento **sempre** devolve a tentativa (`refund_attempt=True`), inclusive na última; valem as features. Texto da 00 §5.9 corrigido | R22, tabela de desfechos, §8 |
| D7-2 | Falha ao gravar o desfecho: 3 tentativas em `40P01`/`40001`; persistindo (ou outro erro), a posse vence e o item é reexecutado. Sem `fail_item(UNEXPECTED)`. Texto da 00 §5.9 corrigido | R26 (nova), §8, §10 |
| D7-3 | Tempo da etapa, prazo de desligamento e espera ociosa pelo tempo do laço, com durações injetáveis no construtor do `Worker`; `Clock` fica para `now`, retry, balde de tokens e `defer` | §5, R5 ("Tempo do laço e `Clock`"), R22, ciclo, §7 (vocabulário), §8, §13 |
| D7-4 | O executor não relê o job depois da reserva; `CancelledError` vindo do handler vira `UNEXPECTED` | R10, tabela de desfechos, §8 |
| D7-5 | Falha definitiva em `DOMAIN_*`/`CONTACTS` continua cortando a cadeia; o worker não cria `VALIDATE_FREE`; medir no piloto | R10, questão 5 |
| P7-1 | Dependência registrada: `docs/pedidos/f0-001-usage-stage-lib.md` (aprovado; em implementação) | Cabeçalho, R17, §12 |

Notas do auditor mantidas como registro: a tarefa que vigia a pasta de campanhas (ADR-0009) não é da T7, não é um `Step` e nunca cria job pago; o que muda para a T7 é o volume (centenas de milhares de empresas por lote), então as consultas da estimativa e da semeadura continuam por conjunto, nunca empresa a empresa.

Não alterado de propósito: os oito `.feature` da T7 e as cópias deles na seção 7 (são contrato; D7-1 e D7-2 foram decididas a favor deles). R26 é regra nova sem tag própria nos `.feature`: o caso persistente é o cenário aprovado `@R7`; o caso transitório (3 tentativas) só tem teste unitário. Se o dono quiser cenário BDD para ele, é cenário novo a aprovar.
