# 06 — Validação de e-mail e telefone (T6)

> Dono: T6. Lê: README §2, §4, §5, §6.7, §6.8, §8, §9, §11, §14; `00-fase0-contratos.md`.
> Status: aprovada (dono, 2026-12-22) — com as decisões da auditoria docs/auditorias/2026-12-22-specs-03-04-06.md
> Alinhada ao ADR-0008 em 2026-12-22: contatos `REGISTRY` são gravados pela T1
> Alinhada à spec 00 e ao ADR-0003 em 2026-12-21
> Alinhada ao ADR-0005 (remoção de travas de privacidade) em 2026-12-21: contatos de origem `REGISTRY`, com `looks_personal` ou com `deobfuscated` são validados como os demais (R11)

## 1. Objetivo

Entregar o resolvedor DNS (`DnsResolver`), a validação gratuita de e-mail e telefone (etapa `VALIDATE_FREE`) e a verificação paga de entregabilidade de e-mail (etapa `VALIDATE_PAID`), gravando o estado técnico de cada valor uma única vez em `contact_checks`.

## 2. Escopo

**Dentro:**

- `DnspythonResolver`: A/AAAA, MX, fallback implícito para A/AAAA, Null MX (RFC 7505), domínio inexistente, erro temporário, prazos. **Marco 1**, porque a avaliação da T3 depende dele.
- Validação de telefone com `phonenumbers` (função pura): E.164, região BR, estado e tipo de linha.
- Validação gratuita de e-mail: sintaxe, domínio/IDNA, MX por domínio (cache em `domains`).
- Verificação paga: adaptador `MillionVerifierEmailVerifier`, supressão antes da chamada, catch-all por domínio, cobrança por `deps.budget.charge(...)` (spec 00 §5.4.8).
- `StepHandler` de `VALIDATE_FREE` e de `VALIDATE_PAID`, idempotentes, construídos por `build_handler(deps)`.
- Conteúdo de `docs/provider-contracts.md` referente ao MillionVerifier (seção 5.6 desta spec; quem cola no arquivo é o dono).

**Fora (não faça):**

- Enumeração SMTP própria, conexão à porta 25, `VRFY`/`RCPT TO`. Proibido pelo README §6.7.
- Adivinhar endereços, testar aliases (`rh@`, `ti@`), "corrigir" o endereço usando o `didyoumean` do provedor.
- Qualquer consulta de linha ativa, titularidade, operadora, portabilidade ou WhatsApp. Sem Twilio.
- Proteção contra SSRF: é do fetcher da T4. `resolve_host` só informa endereços; quem decide se pode conectar é a T4.
- Implementar `BudgetGate`, `RateLimits`, retry, backoff ou transição de `job_items`: é da T7. A T6 só chama os protocolos e levanta os erros da spec 00 §5.1.3.
- Capturar `BudgetExceededError`, conferir `ALLOW_PAID_PROVIDERS`, ler tarifa ou calcular valor em dólar (spec 00 §5.4.8).
- Travas próprias (`asyncio.Lock` por valor ou por domínio): a exclusão é `deps.rate_limits.exclusive(...)` (spec 00 §5.4.9, A13).
- Escrever SQL de escrita em tabela compartilhada: usa as funções de `app/repositories/` da Fase 0.
- Calcular score (T5) ou decidir exportação (T8).
- API em lote (bulk) do MillionVerifier. Só a verificação unitária.

## 3. Caminhos próprios

```text
app/providers/dns/__init__.py
app/providers/dns/factory.py                 # build_dns_resolver (caminho fixo da 00 §5.9)   (marco 1)
app/providers/dns/dnspython_resolver.py      # DnspythonResolver                              (marco 1)
app/providers/email/__init__.py
app/providers/email/factory.py               # build_email_verifier (caminho fixo)            (marco 4)
app/providers/email/millionverifier.py       # MillionVerifierEmailVerifier                   (marco 4)
app/services/phone_validation/__init__.py
app/services/phone_validation/validator.py   # validate_phone (caminho fixo; pura)            (marco 2)
app/services/email_validation/__init__.py
app/services/email_validation/syntax.py      # check_syntax (pura)                            (marco 3)
app/services/email_validation/free_checks.py # decide_free_status (pura) + MX por domínio     (marco 3)
app/services/email_validation/free_handler.py # build_handler → VALIDATE_FREE (caminho fixo)  (marco 3)
app/services/email_validation/paid.py        # verificação paga de um valor                   (marco 4)
app/services/email_validation/paid_handler.py # build_handler → VALIDATE_PAID (caminho fixo)  (marco 4)
tests/unit/t6/**
tests/acceptance/t6/**                       # .feature já escritos; a trilha cria test_*.py e steps
tests/fixtures/t6/**
```

Os cinco caminhos fixos existem como stub desde a Fase 0 (spec 00 §5.9): a T6 troca o **corpo**, nunca o nome nem a assinatura. Não existe `app/services/email_validation/handlers.py`.

Marcos, nesta ordem, cada um mesclável sozinho: **M1** DNS (R1–R6) → **M2** telefone (R19–R21) → **M3** validação gratuita e handler de `VALIDATE_FREE` (R7–R12, R22, R23) → **M4** adaptador e handler de `VALIDATE_PAID` (R13–R18).

## 4. Contratos consumidos

Tudo abaixo é da spec 00 (`00-fase0-contratos.md`), com os nomes e assinaturas dela. Onde este texto e a spec 00 divergirem, **vale a spec 00**. Não existem `app.domain.protocols`, `app.domain.errors`, `app.core.config`, `app.core.privacy`, classes `XRepository`, `HostStatus`, `Reservation`, `ContactForValidation`, `ContactCheck`, `DomainMailState` nem `FakeClock`.

```python
from app.core.clock import Clock, FrozenClock            # FrozenClock só em teste
from app.core.errors import (
    AppError, RetryableError, PermanentError, BudgetExceededError,
    ProviderTemporaryError,       # 5xx, erro de rede                         (retentável)
    ProviderTimeoutError,         # subclasse de ProviderTemporaryError       (retentável)
    ProviderRateLimitedError,     # 429; retry_after_seconds                  (retentável)
    ProviderPermanentError,       # 4xx que não seja 429, resposta recusada   (definitivo)
    ProviderAuthError,            # 401/403                                   (definitivo)
)
from app.core.hashing import value_hash                  # value_hash(normalized_value, pepper)
from app.core.logging import get_logger, mask
from app.core.settings import Settings                   # email_check_ttl_days, domain_ttl_days, millionverifier_api_key, pepper
from app.core.usage import report_usage
from app.domain.constants import (
    DNS_TIMEOUT_SECONDS, DNS_LIFETIME_SECONDS, MILLIONVERIFIER_TIMEOUT_SECONDS,
    OPERATION_VERIFY, PROVIDER_LOCAL,
)
from app.domain.deps import Deps
from app.domain.enums import (
    Step, StepOutcome,            # StepOutcome: DONE | SKIPPED
    ContactType,                  # EMAIL | PHONE
    EmailCheckStatus,             # NOT_CHECKED | SYNTAX_INVALID | DOMAIN_INVALID | DELIVERABLE |
                                  # UNDELIVERABLE | CATCH_ALL | UNKNOWN | TEMPORARY_ERROR   (README §6.7)
    PhoneCheckStatus,             # INVALID | FORMAT_VALID | UNKNOWN                         (README §6.8)
    PhoneLineType,                # FIXED | MOBILE | TOLL_FREE | UNKNOWN
    DnsStatus,                    # NOT_CHECKED | RESOLVES | NO_ADDRESS | NXDOMAIN | TEMPORARY_ERROR
    MxStatus,                     # NOT_CHECKED | HAS_MX | IMPLICIT_MX | NULL_MX | NO_MX | TEMPORARY_ERROR  (não há NXDOMAIN)
)
from app.domain.models import (
    HostResolution,               # fqdn; status: DnsStatus; addresses: tuple[str, ...]
    MxHost,                       # priority: int; exchange: str  (minúsculas, sem ponto final)
    MxResolution,                 # fqdn; status: MxStatus; hosts: tuple[MxHost, ...]
    EmailVerificationResult,      # email; status; provider; checked_at; metadata_minimized  (sem billable, sem reason)
    PhoneValidationResult,        # e164: str | None; status: PhoneCheckStatus; line_type: PhoneLineType
    StepContext,                  # job_id, job_item_id, company_id, step, options: JobOptions, attempt
    StepResult,                   # outcome: StepOutcome; next_step: Step | None; counters: dict[str, int]
)
from app.domain.ports import DnsResolver, EmailVerifier, StepHandler
from app.repositories.contacts import (
    list_contacts_for_validation,  # (session, company_id) -> list[ContactRow]
    get_contact_checks,            # (session, keys) -> dict[tuple[ContactType, str], ContactCheckRow]
    upsert_contact_check,          # (session, data: ContactCheckUpsert, *, pepper, now) -> bool
)
from app.repositories.domains import (
    get_or_create_domain,          # (session, raw) -> DomainRow
    get_domain_by_fqdn,            # (session, fqdn) -> DomainRow | None
    set_dns_result,                # (session, domain_id, *, dns_status=None, mx_status=None, now)
    set_catch_all,                 # (session, domain_id, catch_all: bool | None)   None = volta a desconhecido
)
from app.repositories.types import ContactCheckUpsert
from app.providers.fakes import (
    FakeDnsResolver, FakeEmailVerifier, FakeBudgetGate, FakeSuppressionChecker, FakeRateLimits,
)
```

Como a T6 usa cada contrato (as assinaturas completas estão na spec 00; não as copie para o código):

| Contrato | Uso na T6 |
|---|---|
| `Deps` | Os handlers guardam `deps` e alcançam tudo por ele: `deps.dns`, `deps.email_verifier`, `deps.suppression`, `deps.budget`, `deps.rate_limits`, `deps.clock`, `deps.settings`, `deps.session_factory`. Nenhum outro parâmetro de construção |
| `deps.suppression.is_suppressed(contact_type, normalized_value)` | Recebe o **valor normalizado**; o hash é calculado lá dentro (B08). A T6 nunca passa `value_hash` ao verificador de supressão |
| `deps.budget.charge(job_id=, provider=, operation=OPERATION_VERIFY, units=1)` | Gerenciador de contexto assíncrono; único caminho para a chamada paga (R15). Não existem `reserve`, `reconcile`, `release` |
| `report_usage(units=…)` | Chamado pelo **adaptador** dentro do bloco `charge` para dizer se o resultado foi cobrado (R18) |
| `deps.rate_limits.provider(name)` / `defer_provider(name, seconds)` | Em volta da chamada ao verificador; adiamento quando o provedor manda `Retry-After` (R17) |
| `deps.rate_limits.exclusive(key)` | `exclusive(f"dns:{domain_id}")` em volta da verificação de MX de um domínio (R10); `exclusive(f"verify:EMAIL:{value_hash}")` em volta de "ler `contact_checks` → verificar → gravar" (R11). Dentro do bloco, **releia** o estado antes de agir. Nunca segure um desses dentro de transação aberta |
| `list_contacts_for_validation` | Contatos da empresa (origens `IMPORT` e `REGISTRY`) mais os dos domínios com vínculo `CONFIRMED` a ela (origem `SITE`), ordenados por `(type, normalized_value)`. Vêm todos, inclusive os marcados `looks_personal` ou `deobfuscated` (ADR-0005). A T6 não lê `origin`, `looks_personal` nem `deobfuscated` para decidir nada |
| `get_contact_checks` / `upsert_contact_check` | Estado por `(type, value_hash)`. `upsert_contact_check` recusa (devolve `False`) rebaixar resultado pago não expirado por validação `local`, e devolve `False`, sem gravar, quando o valor está na lista de supressão (segunda barreira; `app/repositories/contacts.py`). Com `provider` diferente de `"local"` (fase paga), `False` só acontece por supressão (R16) |
| `DomainRow` (`mx_status`, `catch_all`, `checked_at`) | Estado de e-mail do domínio, lido com `get_domain_by_fqdn`; gravado com `set_dns_result(mx_status=…)` e `set_catch_all`. `get_or_create_domain` cria a linha do domínio que só aparece em e-mail |
| `value_hash(normalized_value, deps.settings.pepper)` | Só para montar as chaves de `get_contact_checks` e de `exclusive`; `upsert_contact_check` calcula o hash sozinho |

Transações (spec 00 §5.1.9, H4): cada leitura ou gravação é um bloco curto `async with deps.session_factory() as session, session.begin():`. Nenhuma consulta DNS, chamada HTTP, `charge` ou `exclusive` acontece dentro de transação aberta.

Encadeamento (spec 00 §5.5, B01): o handler de `VALIDATE_FREE` devolve sempre `next_step=Step.VALIDATE_PAID` e o de `VALIDATE_PAID` devolve sempre `next_step=None`, em `DONE` **e** em `SKIPPED`. Nenhum dos dois olha as opções do job para decidir a etapa seguinte (quem filtra é `resolve_next_step`, no worker).

Bibliotecas (já na stack do README; versões conferidas em 2026-12-21, fixadas pela Fase 0 no `pyproject.toml`): `dnspython` 2.8, `phonenumbers` 9.x, `email-validator` 2.x, `httpx`.

## 5. Contratos expostos

### 5.1 DNS — `app/providers/dns/`

```python
# factory.py  (caminho fixo da spec 00 §5.9)
def build_dns_resolver(settings: Settings) -> DnsResolver: ...
# devolve DnspythonResolver(timeout_seconds=DNS_TIMEOUT_SECONDS, lifetime_seconds=DNS_LIFETIME_SECONDS)

# dnspython_resolver.py
class DnspythonResolver:                       # implementa app.domain.ports.DnsResolver
    def __init__(self, *, timeout_seconds: float, lifetime_seconds: float,
                 resolver: dns.asyncresolver.Resolver | None = None) -> None: ...
    async def resolve_host(self, fqdn: str) -> HostResolution: ...
    async def resolve_mx(self, fqdn: str) -> MxResolution: ...
```

- `build_dns_resolver` não lê variável de ambiente de DNS: os prazos são as constantes `DNS_TIMEOUT_SECONDS` e `DNS_LIFETIME_SECONDS` de `app.domain.constants` e os servidores são os do sistema (não existe `DNS_NAMESERVERS`).
- `resolver` existe para os testes injetarem um dublê com `async def resolve(...)`; em produção o construtor cria `dns.asyncresolver.Resolver()` (lê `/etc/resolv.conf`) e aplica `resolver.timeout = timeout_seconds` (prazo por servidor).
- API do dnspython usada (conferida na documentação e na versão 2.8): `await resolver.resolve(qname, rdtype, raise_on_no_answer=False, lifetime=lifetime_seconds, search=False)` devolve `dns.resolver.Answer`; com `raise_on_no_answer=False`, ausência de registros vem como `answer.rrset is None`. Exceções: `dns.resolver.NXDOMAIN`, `dns.resolver.NoAnswer`, `dns.resolver.NoNameservers` (inclui SERVFAIL de todos os servidores), `dns.resolver.LifetimeTimeout` (subclasse de `dns.exception.Timeout`), `dns.resolver.YXDOMAIN`. Em registros MX: `rdata.preference: int` e `rdata.exchange: dns.name.Name` (`rdata.exchange == dns.name.root` é o Null MX).
- Nenhuma das duas funções levanta exceção para falha de DNS: tudo vira `status` (spec 00 §5.4.6). `HostResolution.fqdn` e `MxResolution.fqdn` levam o nome já normalizado por R6 (ou o texto recebido, sem espaços nas pontas, quando o nome é inválido).

### 5.2 Telefone — `app/services/phone_validation/validator.py`

```python
def validate_phone(raw: str) -> PhoneValidationResult: ...   # caminho fixo da spec 00 §5.9; pura, sem I/O, nunca levanta
```

`PhoneValidationResult` é o modelo de `app.domain.models` (`e164`, `status`, `line_type`); a T6 não define dataclass própria. A região é sempre `"BR"` (constante interna do módulo), sem parâmetro.

API do `phonenumbers` usada (conferida na documentação e na versão 9.0): `phonenumbers.parse(number, region)` (levanta `phonenumbers.NumberParseException`), `phonenumbers.is_possible_number(numobj)`, `phonenumbers.is_valid_number_for_region(numobj, "BR")`, `phonenumbers.number_type(numobj)` → `phonenumbers.PhoneNumberType` (`FIXED_LINE=0`, `MOBILE=1`, `FIXED_LINE_OR_MOBILE=2`, `TOLL_FREE=3`, `PREMIUM_RATE=4`, `SHARED_COST=5`, `VOIP=6`, `PERSONAL_NUMBER=7`, `PAGER=8`, `UAN=9`, `VOICEMAIL=10`, `UNKNOWN=99`), `phonenumbers.format_number(numobj, phonenumbers.PhoneNumberFormat.E164)`. A própria documentação afirma que `is_valid_number` "doesn't verify the number is actually in use".

### 5.3 E-mail, funções puras — `app/services/email_validation/`

```python
# syntax.py
@dataclass(frozen=True, slots=True)
class EmailSyntax:
    valid: bool
    ascii_domain: str | None    # domínio em ASCII/punycode, minúsculo; None quando inválido

def check_syntax(value: str) -> EmailSyntax: ...   # pura; usa email_validator.validate_email(value, check_deliverability=False)

# free_checks.py
@dataclass(frozen=True, slots=True)
class FreeDecision:
    status: EmailCheckStatus    # SYNTAX_INVALID | DOMAIN_INVALID | NOT_CHECKED | TEMPORARY_ERROR
    stage: str                  # "syntax" | "domain" | "free_passed" | "dns"
    reason: str | None          # "null_mx" | "no_mx" | None

def decide_free_status(syntax: EmailSyntax, mx: MxStatus | None) -> FreeDecision: ...   # pura (tabela R7–R9)
def is_fresh(check: ContactCheckRow | None, now: datetime) -> bool: ...                  # pura (R11)
def is_paid_eligible(check: ContactCheckRow | None, now: datetime) -> bool: ...          # pura (R13)
```

`ContactCheckRow` é o modelo ORM de `app.repositories.models`; as duas funções só leem `status`, `expires_at` e `metadata_minimized`.

`email_validator.validate_email(..., check_deliverability=False)` não faz DNS; devolve objeto com `.normalized` e `.ascii_domain` e levanta `EmailNotValidError` (`EmailSyntaxError` para sintaxe). Conferido na versão 2.4.

### 5.4 Handlers — `app/services/email_validation/free_handler.py` e `paid_handler.py`

```python
# free_handler.py  (caminho fixo)
def build_handler(deps: Deps) -> StepHandler: ...     # devolve ValidateFreeHandler(deps)

class ValidateFreeHandler:                     # implementa StepHandler; e-mail E telefone
    step: Step = Step.VALIDATE_FREE
    def __init__(self, deps: Deps) -> None: ...
    async def handle(self, ctx: StepContext) -> StepResult: ...

# paid_handler.py  (caminho fixo)
def build_handler(deps: Deps) -> StepHandler: ...     # devolve ValidatePaidHandler(deps)

class ValidatePaidHandler:                     # implementa StepHandler
    step: Step = Step.VALIDATE_PAID
    def __init__(self, deps: Deps) -> None: ...
    async def handle(self, ctx: StepContext) -> StepResult: ...
```

O nome do provedor é `deps.email_verifier.name` e a operação é `OPERATION_VERIFY`; nenhum dos dois é parâmetro.

Erros que saem dos handlers (só estes; todos `AppError` da spec 00 §5.1.3): `RetryableError` com código `DNS_TEMPORARY_ERROR` ou `EMAIL_VERIFIER_TEMPORARY`; `PermanentError` com código `EMAIL_VERIFIER_BAD_RESULT`; os erros de provedor levantados pelo adaptador, **repassados como vieram** (mesma classe, mesmo código); `BudgetExceededError`, que o handler nunca captura. Qualquer outro é defeito. Não existem `RetryableStepError`, `PermanentStepError` nem `BudgetExhausted`.

### 5.5 Adaptador — `app/providers/email/`

```python
# factory.py  (caminho fixo)
def build_email_verifier(settings: Settings) -> EmailVerifier: ...

# millionverifier.py
class MillionVerifierEmailVerifier:            # implementa EmailVerifier
    name: str = "millionverifier"              # igual ao provider da tarifa
    def __init__(self, *, api_key: str, client: httpx.AsyncClient,
                 timeout_seconds: float = MILLIONVERIFIER_TIMEOUT_SECONDS,
                 base_url: str = "https://api.millionverifier.com") -> None: ...
    async def verify(self, email: str) -> EmailVerificationResult: ...
    # levanta só ProviderTimeoutError | ProviderTemporaryError | ProviderRateLimitedError |
    #            ProviderAuthError | ProviderPermanentError
```

`build_email_verifier(settings)` só é chamada pelo `wiring` quando `settings.email_verifier_provider != "fake"` (spec 00 §5.10); nesse ponto `Settings` já garantiu `ALLOW_PAID_PROVIDERS=true` e chave preenchida (senão a subida falha com `CONFIG_PAID_PROVIDER_NOT_ALLOWED`; não há troca silenciosa por fake, A09). A fábrica cria `httpx.AsyncClient(follow_redirects=False)` e devolve `MillionVerifierEmailVerifier(api_key=settings.millionverifier_api_key.get_secret_value(), client=client)`. Valor de provedor que ela não conhece → `ConfigError`.

**Ciclo de vida do cliente HTTP (decisão D6-3, 2026-12-22).** Um `httpx.AsyncClient` por processo: criado uma vez pela fábrica, usado por todas as chamadas e **nunca fechado pelo código da T6**; vive enquanto o worker vive e é liberado no fim do processo. O adaptador não cria cliente por chamada, não chama `aclose()` e não tem `__aenter__`/`__aexit__`. `Deps` não tem gancho de encerramento, e criar um seria mudança na Fase 0. É limitação aceita do MVP (seção 14). Nos testes, quem cria o cliente (o teste) é quem o fecha.

**Provedor no piloto (decisão D6-4, 2026-12-22).** Até o piloto, `EMAIL_VERIFIER_PROVIDER=fake` em todo ambiente: o adaptador é implementado e testado só contra respostas gravadas (`respx`), e `build_email_verifier` não é chamada em execução real. O adaptador só é ligado depois da fumaça manual da seção 5.6.

### 5.6 Mapeamento MillionVerifier → `EmailVerificationResult` (conteúdo para `docs/provider-contracts.md`)

Fontes consultadas em 2026-12-21: referência da API (https://developer.millionverifier.com/, "MillionVerifier API 3.1.0") e central de ajuda (https://help.millionverifier.com/email-verification/email-verification-results).

**Requisição (confirmado na referência):**

| Item | Valor |
|---|---|
| Método e URL | `GET https://api.millionverifier.com/api/v3` |
| `api` (obrigatório) | Chave de API, **na query string** |
| `email` (obrigatório) | Endereço a verificar; caracteres especiais codificados (usar `params=` do httpx) |
| `timeout` (opcional) | Segundos para desistir do servidor do destinatário; 2 a 60; padrão 20 |

**Resposta HTTP 200 (campos confirmados no exemplo da referência):** `email`, `quality`, `result`, `resultcode`, `subresult`, `free`, `role`, `didyoumean`, `credits`, `executiontime`, `error`, `livemode`.

**Mapeamento (decidido pelo campo `result`, texto, comparado em minúsculas):**

`EmailVerificationResult` não tem `billable` nem `reason` (spec 00 §5.4.1). "Cobrado ou não" é informado pelo adaptador com `report_usage(units=1)` ou `report_usage(units=0)` dentro do bloco `charge` aberto pelo handler (spec 00 §5.4.8, item 8); o motivo técnico vai em `metadata_minimized["reason"]` do resultado (chave ausente quando não há motivo).

| `result` | `resultcode` | `status` | `report_usage(units=…)` | `metadata_minimized["reason"]` | Fonte |
|---|---|---|---|---|---|
| `ok` | 1 (`A CONFIRMAR`) | `DELIVERABLE` | `1` | — | Ajuda: "Ok means the email address exists"; cobrado |
| `catch_all` | 2 (`A CONFIRMAR`) | `CATCH_ALL` | `0` | — | Ajuda: servidor aceita tudo; "Risky", não cobrado |
| `unknown` | 3 (`A CONFIRMAR`) | `UNKNOWN` | `0` | — | Ajuda: não foi possível determinar; "Risky", não cobrado |
| `error` | 4 (`A CONFIRMAR`) | `TEMPORARY_ERROR` | `0` (`A CONFIRMAR`) | `"provider_error"` | Valor visto só em fontes secundárias; a ajuda cobra apenas Ok, Invalid e Disposable |
| `disposable` | 5 (`A CONFIRMAR`) | `UNDELIVERABLE` | `1` | `"disposable"` | Ajuda: provedor de endereço temporário; "Bad", cobrado |
| `invalid` | 6 (confirmado no exemplo) | `UNDELIVERABLE` | `1` | — | Ajuda: "the email address does not exist"; cobrado |
| qualquer outro | — | `UNKNOWN` | `1` (conservador) | `"unmapped_result"` | Decisão desta spec; gera log `WARNING` com o valor de `result` |

**Itens `A CONFIRMAR` (decisão D6-4, 2026-12-22; não inventar; o código não depende destes itens).** `docs/provider-contracts.md` diz que item não confirmado fica marcado `A CONFIRMAR` e que o adaptador não vai para produção com ele. Por isso: (1) quando o dono colar esta seção no arquivo de contratos, cada item abaixo e cada célula "(`A CONFIRMAR`)" da tabela acima entram com a marca `A CONFIRMAR`; (2) **antes do piloto**, o dono roda uma fumaça manual com a chave real, **fora do CI** e fora da suíte (nenhum teste automatizado usa chave ou rede), confere os itens e troca a marca pelo valor observado, com a data; (3) até isso acontecer, `EMAIL_VERIFIER_PROVIDER` fica `fake`. A fumaça não é tarefa do implementador. Itens:

- Valores de `resultcode` 1 a 5 e a lista completa de `result` (a referência não enumera; os códigos acima vêm de integrações de terceiros). Por isso o mapeamento usa `result`, nunca `resultcode`.
- Valores possíveis de `subresult` e `quality`. Não são lidos.
- Significado exato de `credits` (presumido: saldo de créditos restante). Não é lido para custo.
- Textos exatos do campo `error` e códigos HTTP para chave inválida, e-mail ausente, créditos insuficientes e IP bloqueado (a referência só documenta HTTP 200 e nomeia os exemplos). Por isso qualquer `error` não vazio é tratado como recusa definitiva, sem interpretar o texto.
- Limite de requisições por segundo, uso do status 429 e existência de `Retry-After`.
- Existência do valor `result = "error"` e se ele é cobrado (a tabela supõe que não).
- A chave de teste `API_KEY_FOR_TEST` ("will return random results") existe na referência; **não** é usada em teste automatizado.

**Regras do adaptador:** ver R18.

## 6. Regras de negócio

### DNS

Os estados são os da spec 00 §5.2: `DnsStatus` para `resolve_host` (`RESOLVES`, `NO_ADDRESS`, `NXDOMAIN`, `TEMPORARY_ERROR`) e `MxStatus` para `resolve_mx` (`HAS_MX`, `IMPLICIT_MX`, `NULL_MX`, `NO_MX`, `TEMPORARY_ERROR`). **`MxStatus` não tem `NXDOMAIN`**: domínio inexistente, na consulta de MX, é `NO_MX`; só `resolve_host` devolve `NXDOMAIN` (spec 00 §5.4.6). Nenhuma das duas funções devolve `NOT_CHECKED`.

**R1 — Endereços do host.** `resolve_host` consulta `A` e `AAAA` do nome (duas consultas, cada uma com `raise_on_no_answer=False`). Resultado: ao menos um endereço → `RESOLVES`, com `addresses` na ordem IPv4 depois IPv6, sem duplicatas; nenhum endereço e nenhuma falha → `NO_ADDRESS`; domínio inexistente → `NXDOMAIN`; falha temporária em qualquer das duas consultas **sem** endereço obtido na outra → `TEMPORARY_ERROR`. Se uma consulta falhou de forma temporária e a outra trouxe endereço, vale `RESOLVES` com o que veio.

**R2 — MX.** `resolve_mx` consulta `MX`. Havendo registros que não sejam Null MX → `HAS_MX`, `hosts` ordenados por `(priority, exchange)`, `exchange` em minúsculas e sem ponto final. `MxHost.priority` recebe o `rdata.preference` do dnspython.

**R3 — Fallback implícito (RFC 5321 §5.1).** Resposta sem registros MX (nome existe): aplicar R1 ao mesmo nome. `RESOLVES` → `IMPLICIT_MX` com um único `MxHost(priority=0, exchange=<o próprio nome>)`; `NO_ADDRESS` → `NO_MX`; `NXDOMAIN` → `NO_MX`; `TEMPORARY_ERROR` → `TEMPORARY_ERROR`.

**R4 — Null MX (RFC 7505).** Conjunto MX formado só por registro(s) com `exchange` igual à raiz (`.`) → `NULL_MX`, `hosts=()`, **sem** consultar A/AAAA. Se houver registro `.` misturado com outros (configuração inválida pela RFC), os registros `.` são ignorados e vale R2.

**R5 — Definitivo × temporário.**

| Ocorrência no dnspython | `resolve_host` | `resolve_mx` |
|---|---|---|
| `NXDOMAIN` | `NXDOMAIN` (definitivo) | `NO_MX` (definitivo) |
| `YXDOMAIN` | `NXDOMAIN` (definitivo) | `NO_MX` (definitivo) |
| `NoNameservers` (SERVFAIL, REFUSED, todos os servidores falharam) | `TEMPORARY_ERROR` | `TEMPORARY_ERROR` |
| `LifetimeTimeout` / `dns.exception.Timeout` | `TEMPORARY_ERROR` | `TEMPORARY_ERROR` |
| `NoAnswer` (se ocorrer apesar de `raise_on_no_answer=False`) | tratado como "sem registros" | tratado como "sem registros" |
| qualquer outra `dns.exception.DNSException` ou `OSError` | `TEMPORARY_ERROR` | `TEMPORARY_ERROR` |

Erro temporário nunca é convertido em `NXDOMAIN`, `NO_MX` ou `NO_ADDRESS`.

**R6 — Prazos e higiene do nome.** (a) Antes de consultar, o nome é normalizado: `strip`, minúsculas, um ponto final removido. É **inválido** se: vazio; mais de 253 caracteres; menos de dois rótulos; algum rótulo vazio, com mais de 63 caracteres, começando ou terminando em `-`, ou com caractere fora de `[a-z0-9-]`; último rótulo só com dígitos (literal IP). Nome inválido não gera **nenhuma** consulta: `resolve_host` devolve `NXDOMAIN` e `resolve_mx` devolve `NO_MX`, ambos com `addresses`/`hosts` vazios. Nomes Unicode devem chegar já em punycode (quem converte é quem chama). (b) A consulta usa o nome absoluto (`nome + "."`), `search=False` e `lifetime=lifetime_seconds` (prazo total por consulta); `resolver.timeout = timeout_seconds`. Em produção valem as constantes `DNS_TIMEOUT_SECONDS = 3.0` e `DNS_LIFETIME_SECONDS = 6.0` de `app.domain.constants` (não são variáveis de ambiente). (c) Sem cache próprio no adaptador e sem retry próprio: quem repete é o worker.

### E-mail — fase gratuita (`VALIDATE_FREE`)

Algoritmo do `ValidateFreeHandler.handle(ctx)`:

1. `list_contacts_for_validation(session, ctx.company_id)`; calcular `value_hash(normalized_value, deps.settings.pepper)` de cada um; deduplicar por `(type, value_hash)`; ordenar por `(type, domínio ASCII ou "", normalized_value)`.
2. `get_contact_checks(session, chaves)` para todos; descartar os valores com verificação **fresca** (R11).
3. Para cada valor restante: se suprimido (R12), contar e pular. Telefone → R22. E-mail → R7–R10 e gravar a verificação com `upsert_contact_check`.
4. Se nenhum valor foi gravado e nenhum erro temporário ocorreu → `StepResult(outcome=SKIPPED, next_step=Step.VALIDATE_PAID, counters=…)`. Senão, se houve algum erro temporário de DNS → levantar `RetryableError("dns temporary error", error_code="DNS_TEMPORARY_ERROR")` **depois** de gravar todos os demais. Senão → `StepResult(outcome=DONE, next_step=Step.VALIDATE_PAID, counters=…)`.

O `next_step` é sempre `VALIDATE_PAID`, em `DONE` e em `SKIPPED` (spec 00 §5.5, H2 e H7): o handler não olha `ctx.options`. Gravação de e-mail na fase gratuita: `ContactCheckUpsert(type=EMAIL, normalized_value=…, status=…, provider=PROVIDER_LOCAL, expires_at=<R11>, metadata_minimized={"stage": …, "reason": …})`, com `pepper=deps.settings.pepper` e `now=deps.clock.now()`. Se `upsert_contact_check` devolver `False` (existe resultado pago não expirado, gravado por outra execução entre a leitura e a gravação; **ou** o valor entrou na lista de supressão entre a consulta de R12 e a gravação, a segunda barreira do repositório), o valor conta como não gravado: não soma `email.status.*` nem `phone.status.*`. Na fase gratuita os dois casos têm o mesmo tratamento e o handler não precisa distingui-los.

**R7 — Sintaxe.** `check_syntax` inválido → `SYNTAX_INVALID`, `stage="syntax"`, sem DNS. Vale para qualquer `EmailNotValidError` do `email-validator` com `check_deliverability=False` (inclui domínio sem ponto e falha de IDNA).

**R8 — Domínio.** Com sintaxe válida, o domínio consultado é `ascii_domain` (punycode). Estado de MX `NULL_MX` ou `NO_MX` → `DOMAIN_INVALID`, `stage="domain"`, `reason` respectivamente `"null_mx"` e `"no_mx"`. Domínio inexistente chega como `NO_MX` (R3, R5) e recebe `reason="no_mx"`; não há motivo `"nxdomain"`.

**R9 — MX válido não comprova caixa.** `HAS_MX` ou `IMPLICIT_MX` → `NOT_CHECKED`, `stage="free_passed"`. Nunca `DELIVERABLE` na fase gratuita. `TEMPORARY_ERROR` de DNS → `TEMPORARY_ERROR`, `stage="dns"`; o valor não é condenado e a etapa pede nova tentativa (passo 4).

Tabela de `decide_free_status`:

| Sintaxe | MX do domínio | `status` | `stage` | `reason` |
|---|---|---|---|---|
| inválida | (não consultado) | `SYNTAX_INVALID` | `syntax` | — |
| válida | `NULL_MX` | `DOMAIN_INVALID` | `domain` | `null_mx` |
| válida | `NO_MX` | `DOMAIN_INVALID` | `domain` | `no_mx` |
| válida | `HAS_MX` | `NOT_CHECKED` | `free_passed` | — |
| válida | `IMPLICIT_MX` | `NOT_CHECKED` | `free_passed` | — |
| válida | `TEMPORARY_ERROR` | `TEMPORARY_ERROR` | `dns` | — |

`decide_free_status` com `mx=None` ou `mx=MxStatus.NOT_CHECKED` e sintaxe válida levanta `ValueError` (defeito de quem chamou: o MX tem de ter sido resolvido antes).

**R10 — MX uma vez por domínio.** Um estado de MX é **aproveitável** quando `DomainRow.mx_status` não é `NOT_CHECKED` nem `TEMPORARY_ERROR`, `checked_at` não é nulo e `checked_at + DOMAIN_TTL_DAYS > now`. Para cada domínio (`ascii_domain`):

1. Memo em memória durante a execução do handler: se o domínio já foi decidido nesta execução, usar.
2. Numa transação curta, `get_or_create_domain(session, ascii_domain)` (cria a linha do domínio que só aparece em e-mail). Se o estado é aproveitável, usar sem consultar.
3. Senão, **fora de transação**, `async with deps.rate_limits.exclusive(f"dns:{domain.id}"):` e, dentro do bloco: reler a linha (`get_domain_by_fqdn`); se outra execução já deixou o estado aproveitável, usar; senão `await deps.dns.resolve_mx(ascii_domain)` e, se o resultado não for `TEMPORARY_ERROR`, numa transação curta: `set_dns_result(session, domain.id, mx_status=<resultado>, now=now)` e `set_catch_all(session, domain.id, None)`.

`set_catch_all(..., None)` volta a marca de catch-all a "desconhecido": ela vale enquanto vale a verificação do domínio. `TEMPORARY_ERROR` não é persistido em `domains` nem entra no memo de outra execução. `get_or_create_domain` levanta `ValueError` para nome que `normalize_fqdn` recusa (por exemplo um provedor em `localhost`): o handler trata esse e-mail como `DOMAIN_INVALID`, `stage="domain"`, `reason="no_mx"`, sem consulta DNS.

**R11 — Uma vez por valor.** O estado vive só em `contact_checks`, chave `(type, value_hash)`. Uma verificação é **fresca** quando `expires_at IS NULL` ou `expires_at > now`. Valor com verificação fresca não é reprocessado por `VALIDATE_FREE`, qualquer que seja o estado (um `DELIVERABLE` válido nunca é rebaixado para `NOT_CHECKED`). Validade gravada:

| Estado gravado | `expires_at` |
|---|---|
| E-mail: `SYNTAX_INVALID`, `DOMAIN_INVALID`, `NOT_CHECKED`, `DELIVERABLE`, `UNDELIVERABLE`, `CATCH_ALL`, `UNKNOWN` | `checked_at + EMAIL_CHECK_TTL_DAYS` |
| E-mail: `TEMPORARY_ERROR` | `checked_at` (nasce expirada) |
| Telefone: qualquer | `NULL` (resultado local e determinístico) |

**Origem não muda a validação (ADR-0005).** A chave é o valor, não a origem: contato de origem `REGISTRY` (e-mail e telefones 1 e 2 do cadastro da Receita, gravados pela T1 na importação da lista do RadarLead (ADR-0008); a carga da T2 só gravaria no modo dados abertos, suspenso), contato de site marcado `looks_personal = true` e contato marcado `deobfuscated = true` passam pelas mesmas regras R7 a R22, na fase gratuita e na paga, sem ramo próprio, sem estado próprio e sem contador próprio. O mesmo valor que aparece como `REGISTRY` numa empresa e como `SITE` ou `IMPORT` noutra (ou na mesma) é verificado **uma vez** e, na fase paga, cobrado **uma vez**. A T6 não grava origem em `contact_checks` nem em `metadata_minimized`; a contagem por origem é feita por consulta sobre `contacts` (spec 09, m13), não por chave de `StepResult.counters`.

A regra de não rebaixamento também é garantida pelo repositório: `upsert_contact_check` devolve `False`, sem gravar, quando existe linha não expirada com `provider != "local"` e a nova é `local` (spec 00 §5.7). Verificação **expirada** (inclusive a paga) é refeita pela fase gratuita e volta a `NOT_CHECKED`.

Na etapa paga, para impedir dupla cobrança do mesmo valor por duas empresas processadas ao mesmo tempo, `ValidatePaidHandler` envolve "ler `contact_checks` → verificar → gravar" de cada valor em `async with deps.rate_limits.exclusive(f"verify:EMAIL:{value_hash}"):` e **relê** a verificação depois de entrar no bloco; se ela deixou de ser elegível (R13), não chama o provedor. É o uso obrigatório da spec 00 §5.4.9; a T6 **não** mantém `asyncio.Lock` nem dicionário de travas próprio (A13). Vale para o worker de processo único (README §4).

**R12 — Supressão.** Antes de qualquer verificação (gratuita ou paga) de um valor: `await deps.suppression.is_suppressed(contact_type, normalized_value)` (valor normalizado; o hash é calculado pelo verificador de supressão). Suprimido → nenhuma linha gravada em `contact_checks`, nenhuma consulta DNS feita por causa dele, nenhuma cobrança aberta, nenhuma chamada; para e-mail, contador `email.suppressed_skipped` somado em 1 (telefone suprimido não tem contador no catálogo da spec 00). A T6 não apaga nada: a exclusão é feita por `add_suppression` (T8).

### E-mail — fase paga (`VALIDATE_PAID`)

Algoritmo do `ValidatePaidHandler.handle(ctx)`:

1. Se `ctx.options.email_verification_enabled` é falso → `StepResult(outcome=SKIPPED, next_step=None)` (H6: chamada paga só com a opção ligada; o worker normalmente nem cria este item, por `resolve_next_step`).
2. Listar e-mails como no passo 1 da fase gratuita (telefones são ignorados), `get_contact_checks`, manter só os **elegíveis** (R13). Nenhum elegível → `StepResult(outcome=SKIPPED, next_step=None)`.
3. Para cada elegível, na ordem `(domínio ASCII, normalized_value)`, dentro de `exclusive(f"verify:EMAIL:{value_hash}")` (R11) e depois de reler a verificação: supressão (R12) → catch-all do domínio (R14) → bloco `charge` com limitador, reconferência de supressão (R15, M4) e a chamada (R15, R17) → gravação (R16).
4. `StepResult(outcome=DONE, next_step=None, counters=…)`.

O `next_step` de `VALIDATE_PAID` é sempre `None` (spec 00 §5.5).

**R13 — Elegibilidade.** `is_paid_eligible(check, now)` é verdadeiro somente quando: (a) `status = NOT_CHECKED`, `metadata_minimized.stage = "free_passed"` e a verificação é fresca; ou (b) `status = TEMPORARY_ERROR` e `metadata_minimized.stage = "provider"` (retomada de falha do provedor, independentemente de validade). Sem verificação registrada, `SYNTAX_INVALID`, `DOMAIN_INVALID`, `TEMPORARY_ERROR` de DNS, `NOT_CHECKED` expirado e qualquer resultado pago fresco (`DELIVERABLE`, `UNDELIVERABLE`, `CATCH_ALL`, `UNKNOWN`) **não** são elegíveis.

**R14 — Catch-all por domínio.** O atalho só vale com a marca **dentro da validade** (decisão D6-2, 2026-12-22). A marca é usável quando (a) o provedor devolveu `CATCH_ALL` para esse domínio **nesta mesma execução** do handler (conjunto em memória de `ascii_domain`, criado no início de `handle` e descartado no fim), ou (b) a `DomainRow` tem `catch_all` verdadeiro **e** o estado de MX do domínio é aproveitável pela mesma regra de R10 (`mx_status` diferente de `NOT_CHECKED` e de `TEMPORARY_ERROR`, `checked_at` não nulo e `checked_at + DOMAIN_TTL_DAYS > now`). Use a mesma função pura de R10 para o teste (b); não escreva outra. Com `catch_all` verdadeiro e estado **não** aproveitável (verificação do domínio vencida, que a fase gratuita não refez porque os e-mails estavam frescos, R11), o atalho **não** é usado: o valor segue para o provedor como qualquer outro (R15). A fase paga não zera nem corrige a marca vencida; só a fase gratuita zera (R10) e só um `CATCH_ALL` do provedor a põe em verdadeiro.

Se a marca é usável (`get_domain_by_fqdn(session, ascii_domain)` para o caso (b)) → gravar `CATCH_ALL` com `provider=deps.email_verifier.name` e `metadata_minimized={"stage": "domain_cache"}`, sem cobrança e sem chamada. (O provedor gravado é o do verificador, não `"local"`, porque foi ele quem estabeleceu o catch-all e porque só assim `upsert_contact_check` aceita a troca de um resultado local por este.) Quando o provedor devolve `CATCH_ALL` → `set_catch_all(session, domain_id, True)` (com `get_or_create_domain` para obter o `domain_id`) antes de seguir para o próximo valor, e o domínio entra no conjunto em memória do caso (a): a ordenação por domínio garante que os demais endereços do mesmo domínio caiam no atalho, mesmo que a linha de `domains` não tenha estado de MX aproveitável. `set_catch_all(True)` é chamado mesmo quando a gravação da verificação daquele valor é recusada (R16): a marca é fato do domínio, não do endereço.

**R15 — Cobrança.** Toda chamada ao verificador é feita assim, e só assim (spec 00 §5.4.8):

```python
name = deps.email_verifier.name
async with deps.budget.charge(job_id=ctx.job_id, provider=name, operation=OPERATION_VERIFY, units=1):
    async with deps.rate_limits.provider(name):
        if await deps.suppression.is_suppressed(ContactType.EMAIL, email):   # reconferência (M4)
            raise _SuppressedBeforeCall                                       # libera a reserva, sem custo
        result = await deps.email_verifier.verify(email)
    if result.status not in ESTADOS_DE_PROVEDOR:          # R16
        raise PermanentError("bad verifier result", error_code="EMAIL_VERIFIER_BAD_RESULT")
```

- **Reconferência de supressão (alterado com aprovação do dono em 2026-12-22, M4).** Além da checagem de R12, a supressão é consultada de novo dentro do limitador de taxa, depois de obtida a vaga e imediatamente antes de `verify`. Se o valor estiver suprimido nesse momento, o provedor não é chamado, a saída do bloco por exceção interna libera a reserva sem custo e o contato é tratado como em R12 (`email.suppressed_skipped`, sem log do valor). Falha do verificador de supressão na reconferência propaga (falha fechada): o provedor não é chamado.
- A entrada do bloco é a reserva; a saída sem exceção é a liquidação; a saída com exceção libera a reserva (ou liquida, se o adaptador já tinha informado uso). Não há objeto de reserva para guardar, nem `finally` próprio para devolver saldo: isso é do `BudgetGate`, inclusive em `asyncio.CancelledError`.
- "Cobrado ou não" é do adaptador (R18): `report_usage(units=1)` ou `report_usage(units=0)` dentro do bloco. Com `units=0` a reserva é liquidada com custo real `0`.
- `BudgetExceededError` (levantado na entrada do bloco, antes de qualquer chamada) **não é capturado**: propaga. O que já foi gravado permanece; os demais valores continuam elegíveis; nenhuma linha de erro é gravada por falta de saldo.
- A gravação da verificação (R16) acontece **depois** de sair do bloco `charge`, em transação curta própria.
- A T6 não lê tarifa, não calcula valor em dólar e não confere `ALLOW_PAID_PROVIDERS`.

**R16 — Resultado → estado.** `ESTADOS_DE_PROVEDOR` = {`DELIVERABLE`, `UNDELIVERABLE`, `CATCH_ALL`, `UNKNOWN`, `TEMPORARY_ERROR`}. Grava-se `ContactCheckUpsert(type=EMAIL, normalized_value=…, status=result.status, provider=result.provider, expires_at=<R11>, metadata_minimized={"stage": "provider", "reason": result.metadata_minimized["reason"]})` (a chave `reason` só entra se existir no resultado; nenhuma outra chave do resultado é copiada). `CATCH_ALL` e `UNKNOWN` nunca são gravados nem tratados como `DELIVERABLE`. `result.status` fora de `ESTADOS_DE_PROVEDOR` é defeito do adaptador → `PermanentError(error_code="EMAIL_VERIFIER_BAD_RESULT")`, levantado **dentro** do bloco `charge` (a reserva é liquidada conforme o que o adaptador informou) e nada é gravado.

**Gravação recusada depois da chamada (decisão D6-1, 2026-12-22).** `upsert_contact_check` pode devolver `False` depois de uma verificação já feita (e talvez já cobrada): com `provider` diferente de `"local"`, isso só acontece quando o valor entrou na lista de supressão entre a consulta de R12 e a gravação. Não é defeito e não levanta. O handler, nesta ordem: (1) **não** soma `email.status.*` (nem `email.catch_all_cached`, se a gravação recusada era a do atalho de R14); (2) reconsulta `await deps.suppression.is_suppressed(ContactType.EMAIL, normalized_value)` e, se verdadeiro, soma 1 em `email.suppressed_skipped`; (3) loga `event="t6.paid.write_skipped"`, nível `WARNING`, com `job_id`, `company_id` e os 8 primeiros caracteres do `value_hash`, **sem** o valor, nem mascarado; (4) segue para o próximo valor. A cobrança já liquidada pelo `charge` fica como está (o provedor foi consultado de fato; não há estorno). Vale igual para a linha `TEMPORARY_ERROR` de R17: se a gravação dela for recusada, os passos (1) a (3) acontecem e o erro é repropagado como R17 manda.

**R17 — Falhas do provedor.** O adaptador levanta os erros de provedor da spec 00 §5.1.3 e o handler os **repassa sem trocar de classe nem de código** (é pela classe que o worker conta `worker.rate_limited` e `worker.timeouts`).

| Ocorrência | Verificação gravada | Orçamento (feito pelo `charge`) | Efeito na etapa |
|---|---|---|---|
| `ProviderTemporaryError`, `ProviderTimeoutError` ou `ProviderRateLimitedError` (retentáveis) | `TEMPORARY_ERROR`, `provider=deps.email_verifier.name`, `stage="provider"`, `reason=<código do erro>`, nasce expirada | reserva liberada (custo real `0`) | se `e.retry_after_seconds` não é nulo, `deps.rate_limits.defer_provider(name, e.retry_after_seconds)`; interrompe os demais valores e repropaga o mesmo erro (`raise`) |
| resultado com `status=TEMPORARY_ERROR` | idem, `reason` do resultado | liquidada com as unidades informadas pelo adaptador | interrompe e levanta `RetryableError(error_code="EMAIL_VERIFIER_TEMPORARY")` |
| `ProviderPermanentError` ou `ProviderAuthError` (definitivos) | nenhuma (valor continua `NOT_CHECKED`) | reserva liberada | repropaga o mesmo erro |

A linha `TEMPORARY_ERROR` é gravada pelo handler num `except AppError` em volta do bloco `charge`, **depois** de o bloco ter saído (a reserva já foi liberada), e só quando `e.retryable` é verdadeiro e `e` **não** é `BudgetExceededError`.

**R18 — Adaptador MillionVerifier.**

- Requisição: `GET {base_url}/api/v3` com `params={"api": api_key, "email": email, "timeout": int(timeout_seconds)}`; `timeout_seconds` entre 2 e 60 (fora disso, `ValueError` no construtor; o padrão é a constante `MILLIONVERIFIER_TIMEOUT_SECONDS = 20.0`); prazo do cliente HTTP = `timeout_seconds + 5`. Sem retry interno, sem seguir redirecionamento.
- Tradução:

| Resposta | Resultado |
|---|---|
| 200, JSON objeto, `error` vazio ou ausente, `result` texto | tabela da seção 5.6: devolve o resultado **e** chama `report_usage(units=<0 ou 1>, metadata={"http_status": 200})` |
| 200 com `error` não vazio | `ProviderPermanentError(error_code="EMAIL_VERIFIER_REJECTED")` |
| 200 com corpo não JSON, não objeto, ou sem `result` texto | `ProviderTemporaryError(error_code="EMAIL_VERIFIER_BAD_RESPONSE")` |
| 429 | `ProviderRateLimitedError(error_code="EMAIL_VERIFIER_RATE_LIMIT", retry_after_seconds=…)`; valor = cabeçalho `Retry-After` em segundos inteiros, senão `None` |
| 5xx | `ProviderTemporaryError(error_code="EMAIL_VERIFIER_UNAVAILABLE")` |
| 401, 403 | `ProviderAuthError(error_code="EMAIL_VERIFIER_AUTH")` |
| demais 4xx | `ProviderPermanentError(error_code="EMAIL_VERIFIER_REJECTED")` |
| `httpx.TimeoutException` | `ProviderTimeoutError(error_code="EMAIL_VERIFIER_TIMEOUT")` |
| outro `httpx.TransportError` | `ProviderTemporaryError(error_code="EMAIL_VERIFIER_UNAVAILABLE")` |

- As classes são as de `app.core.errors`; o código próprio vai no argumento `error_code=` (prefixo `EMAIL_`, spec 00 §5.1.3). A classe importa: o worker conta 429 por `ProviderRateLimitedError` e timeout por `ProviderTimeoutError`, nunca pelo sufixo do código. A mensagem da exceção é um texto fixo curto, sem URL, sem e-mail e sem resposta do provedor.
- `report_usage` só é chamado quando o provedor **respondeu com um resultado** (primeira linha da tabela). Em toda falha de chamada o adaptador não informa uso e a reserva é liberada pelo `charge`. Fora de um bloco `charge`, `report_usage` não faz nada (spec 00 §5.1.8). O adaptador não chama `defer_provider`: quem adia é o handler (R17).
- `EmailVerificationResult`: `email` = o endereço recebido; `provider = "millionverifier"`; `metadata_minimized` leva só `reason`, quando houver. `checked_at`: o adaptador não recebe `Clock` (`build_email_verifier(settings)` não tem esse parâmetro) e `datetime.now` é proibido fora de `SystemClock` (spec 00, R11); por isso `checked_at` = cabeçalho `Date` da resposta HTTP convertido para UTC e, se ausente ou ilegível, `datetime(2000, 1, 1, tzinfo=UTC)` (o mesmo valor fixo do `FakeEmailVerifier`). O handler **não** usa esse campo: a data gravada em `contact_checks` é o `now=deps.clock.now()` passado a `upsert_contact_check` (questão 9).
- Só `result` e `error` são lidos do corpo; `didyoumean`, `free`, `role`, `quality`, `subresult` e `credits` são descartados e não persistidos.
- **A chave vai na URL.** O adaptador nunca loga URL, parâmetros, corpo de resposta nem o texto de `error`; mensagens de exceção não incluem a URL (nunca usar `str(exc)` de exceção do httpx em log ou em `error_code`). `configure_logging` da Fase 0 já fixa os loggers `httpx` e `httpcore` em `WARNING` (spec 00 §5.1.4), pois em `INFO` eles escrevem a URL completa.

### Telefone

**R19 — Normalização.** `phonenumbers.parse(raw, "BR")`; a saída é `format_number(..., E164)`. Ramal analisado pela biblioteca é descartado (E.164 não tem ramal). `validate_phone` não tenta limpar texto: entrada com palavras junto do número é problema de quem extrai (T1/T4) e aqui resulta no que a biblioteca disser (em geral `INVALID`).

**R20 — Estado.** Tabela de decisão, avaliada de cima para baixo:

| Condição | `status` | `e164` | `line_type` |
|---|---|---|---|
| `parse` levanta `NumberParseException` (inclui vazio) | `INVALID` | `None` | `UNKNOWN` |
| `not is_possible_number(n)` | `INVALID` | `None` | `UNKNOWN` |
| `n.country_code != 55` | `UNKNOWN` | E.164 | `UNKNOWN` |
| `not is_valid_number_for_region(n, "BR")` (DDD inexistente, prefixo fora do plano, sem DDD) | `INVALID` | `None` | `UNKNOWN` |
| caso contrário | `FORMAT_VALID` | E.164 | R21 |

**R21 — Tipo de linha.** `FIXED_LINE` → `FIXED`; `MOBILE` → `MOBILE`; `TOLL_FREE` → `TOLL_FREE`; todos os demais (`FIXED_LINE_OR_MOBILE`, `SHARED_COST`, `PREMIUM_RATE`, `UAN`, `VOIP`, `PERSONAL_NUMBER`, `PAGER`, `VOICEMAIL`, `UNKNOWN`) → `UNKNOWN`.

**R22 — Nunca declarar linha ativa; uma vez por valor.** No `ValidateFreeHandler`, telefone sem verificação fresca: `validate_phone(normalized_value)` e gravação com `ContactCheckUpsert(type=PHONE, normalized_value=…, status=…, line_type=…, provider=PROVIDER_LOCAL, expires_at=None, metadata_minimized={"stage": "format", "lib": phonenumbers.__version__})`. O provedor é `"local"` (constante `PROVIDER_LOCAL`), como em toda validação gratuita; o nome da biblioteca fica só no metadado. Não existe estado, campo ou metadado que afirme linha ativa, titularidade, operadora, vínculo com a empresa ou presença em aplicativo de mensagem. Nenhuma chamada de rede, nenhuma reserva, nenhum custo. Telefone nunca entra em `VALIDATE_PAID`.

### Transversal

**R23 — Privacidade nos logs.** Nenhum log, mensagem de exceção, `error_code`, `reason` ou `metadata_minimized` contém e-mail, parte local, telefone (inteiro ou parcial) ou resposta bruta do provedor. Logs identificam o valor por `mask(valor)` ou pelos 8 primeiros caracteres do `value_hash`. Domínio (FQDN) pode ser logado.

`metadata_minimized` gravado pela T6 tem **somente** as chaves: `stage` (sempre), `reason` (opcional), `lib` (telefone).

Contadores devolvidos em `StepResult.counters` (inteiros, só os diferentes de zero). As chaves são do **catálogo fechado** da spec 00 (§5.3.1 e §10): chave fora dele faz `StepResult` falhar na construção.

| Chave | Quando soma 1 |
|---|---|
| `email.status.<status em minúsculas>` (ex.: `email.status.not_checked`, `email.status.deliverable`) | a cada verificação de e-mail gravada, pelo estado gravado (fase gratuita e paga, inclusive o atalho de catch-all) |
| `phone.status.<status em minúsculas>` (ex.: `phone.status.format_valid`) | a cada verificação de telefone gravada |
| `email.suppressed_skipped` | a cada **e-mail** pulado por supressão (R12), na fase gratuita ou na paga; e, na fase paga, a cada e-mail cuja gravação foi recusada e que a reconsulta mostrou suprimido (R16, D6-1) |
| `email.catch_all_cached` | a cada `CATCH_ALL` gravado pelo atalho do domínio, sem chamada (R14); soma junto com `email.status.catch_all` |

Não existem chaves `t6.*`. Telefone pulado por supressão não tem chave no catálogo: não é contado (vai só para o log `t6.free.done`, campo `phones_suppressed`); `contacts.suppressed` é da T4 e a T6 não a usa. Consultas de MX e chamadas pagas não são contadores do job: vão para o log (`t6.mx.lookup`, `t6.paid.done`) e as chamadas pagas já estão em `provider_usage`.

## 7. Cenários de aceite (BDD)

Quatro arquivos em `tests/acceptance/t6/`, reproduzidos abaixo. Dublês: `resolvedor_dns.feature` e os cenários `@R18` exercitam o adaptador real contra um dublê do `dns.asyncresolver.Resolver` e contra `respx`, sem banco; os demais usam as fixtures `deps`, `fakes`, `clock` (`FrozenClock`) e `handlers` da spec 00 §9.1 e o Postgres de teste.

Como os steps da T6 (em `tests/acceptance/t6/`) realizam o vocabulário dos cenários sobre os contratos da spec 00:

| Texto no cenário | Realização |
|---|---|
| "um job com verificação de e-mail habilitada e orçamento de "X" dólar" | `create_job` com `JobOptions(email_verification_enabled=True)` e `budget_usd=X`; `fakes.budget.set_limit(Decimal(X))` |
| "a tarifa de verificação de e-mail de "0.0039" dólar por unidade" | `deps` montado com `tests/fixtures/t6/tariffs_t6.toml` (seção 9), em que `fake`/`verify` custa `0.0039`; o `FakeBudgetGate` é criado com essas tarifas |
| "o verificador responde S cobrável / não cobrável para E" | `tests/fixtures/t6/verifier.py::ScriptedEmailVerifier` (seção 9) no lugar de `deps.email_verifier`: devolve o estado e chama `report_usage(units=1)` ou `report_usage(units=0)` |
| "o verificador falha com …" | `ScriptedEmailVerifier` levanta `ProviderTimeoutError`, `ProviderRateLimitedError` ou `ProviderTemporaryError` com o código da tabela de R18; "recusa a chamada de forma definitiva" = `ProviderPermanentError(error_code="EMAIL_VERIFIER_REJECTED")` |
| "nenhuma reserva de orçamento foi feita" | `fakes.budget.charges == []` e `fakes.budget.denied == []` |
| "o custo de "X" foi reservado antes da chamada e liquidado depois dela" | o dublê do verificador registra, no instante da chamada, que `current_charge.get()` existe com `estimated_cost_usd == X`; ao fim, `fakes.budget.spent_usd == X` |
| "o uso do provedor registra N unidade(s) … com custo real "X"" | último `Charge` de `fakes.budget.charges`: unidades reais `N` e custo real `X` |
| "nenhuma reserva fica aberta" / "o valor gasto no orçamento é "X"" | todo `Charge` de `fakes.budget.charges` foi liquidado ou liberado; `fakes.budget.spent_usd == X` |
| "a etapa falha com o erro "C"" | step compartilhado da spec 00 §9.2 (`ctx.error.code`) |
| "a etapa pede nova tentativa com o código "C"" | `ctx.error.retryable` verdadeiro e `ctx.error.code == C` |
| "as chamadas ao provedor do verificador ficam adiadas por 30 segundos" | `fakes.rate_limits.deferred == [("fake", 30.0)]` |
| "roda ao mesmo tempo para as duas empresas" | `asyncio.gather` dentro de `run(...)`, com `committed_session_factory` e com `tests/fixtures/t6/limits.py::LockingRateLimits` (exclusão real por chave; o `FakeRateLimits` não bloqueia) |
| "o contador "K" do resultado vale N" | `ctx.result.counters[K]` |
| "o contato de e-mail/telefone "V" da empresa vindo do cadastro da Receita" | `upsert_contact` com `origin=ContactOrigin.REGISTRY` e `company_id` da empresa, sem evidência (ADR-0005) |
| "o e-mail "V" da empresa, vindo do cadastro da Receita, aprovado na fase gratuita" | o mesmo contato `REGISTRY` da linha acima mais `upsert_contact_check` com `NOT_CHECKED`, `provider="local"`, `stage="free_passed"`, fresco |
| "o contato de e-mail "V" publicado no domínio "D" com cara de pessoa física" / "… desofuscado" | `add_evidence` + `upsert_contact` com `origin=ContactOrigin.SITE` e, respectivamente, `looks_personal=True` ou `deobfuscated=True` |
| "o domínio "D" marcado como catch-all" (D6-2) | `get_or_create_domain` + `set_dns_result(mx_status=MxStatus.HAS_MX, now=clock.now())` + `set_catch_all(True)`: a marca nasce com estado de MX aproveitável, como a fase gratuita deixaria. Sem o `set_dns_result`, o atalho de R14 não vale |
| "o domínio "D" marcado como catch-all há N dias" (D6-2) | o mesmo, com `now = clock.now() - N dias` no `set_dns_result` |
| "o e-mail "V" entra na lista de supressão durante a chamada ao verificador" (D6-1) | o `ScriptedEmailVerifier` recebe um gancho `on_verify` que, na chamada desse endereço, grava a supressão com `add_suppression` numa transação própria já confirmada e faz `fakes.suppression` passar a responder verdadeiro para o valor; a consulta de R12, feita antes, respondeu falso |

**Rodada da auditoria de 2026-12-22.** Dois cenários **novos** em `verificacao_email_paga.feature`, marcados com `# novo 2026-12-22 (auditoria, D6-x)`: "marca de catch-all com verificação de domínio vencida não é usada como atalho" (R14; D6-2) e "valor suprimido entre a chamada paga e a gravação não é gravado nem contado como verificado" (R16; D6-1). Nenhum cenário existente muda de texto; muda a **realização** do step "o domínio "D" marcado como catch-all" (tabela acima), para os cenários `@R14` existentes continuarem verdes com D6-2. **Atenção:** os `.feature` da T6 já existem em `tests/acceptance/t6/` e são contrato; os dois cenários novos estão só nesta spec. Quem os inclui nos arquivos é o dono (ou o planejador com aprovação dele); o implementador **não** edita `.feature` e, enquanto isso, cobre D6-1 e D6-2 pelos testes de `test_handlers_extra.py` (seção 8).

### 7.1 `tests/acceptance/t6/resolvedor_dns.feature`

```gherkin
# language: pt
@t6
Funcionalidade: Resolvedor DNS
  Para testar domínios e validar e-mails sem gastar
  Como etapa gratuita do pipeline (e como dependência da trilha T3)
  Quero respostas de DNS classificadas em estados definitivos ou temporários

  @R1
  Cenário: host com endereços IPv4 e IPv6
    Dado que o DNS de "exemplo.example" responde A "192.0.2.10" e AAAA "2001:db8::10"
    Quando o host "exemplo.example" é resolvido
    Então a resolução do host fica RESOLVES
    E os endereços são "192.0.2.10" e "2001:db8::10"

  @R1
  Cenário: host que existe mas não tem endereço
    Dado que o DNS de "semip.example" responde sem registros A e sem registros AAAA
    Quando o host "semip.example" é resolvido
    Então a resolução do host fica NO_ADDRESS
    E nenhum endereço é devolvido

  @R2
  Cenário: registros MX são devolvidos em ordem de preferência
    Dado que o DNS de "exemplo.example" responde MX "20 mx2.exemplo.example" e MX "10 mx1.exemplo.example"
    Quando o MX de "exemplo.example" é resolvido
    Então a resolução de MX fica HAS_MX
    E os servidores de e-mail são "mx1.exemplo.example" e "mx2.exemplo.example", nesta ordem

  @R3
  Cenário: sem MX, o endereço do próprio domínio vale como MX implícito
    Dado que o DNS de "implicito.example" responde sem registros MX
    E que o DNS de "implicito.example" responde A "192.0.2.20"
    Quando o MX de "implicito.example" é resolvido
    Então a resolução de MX fica IMPLICIT_MX
    E os servidores de e-mail são "implicito.example"

  @R3
  Cenário: sem MX e sem endereço não há para onde entregar
    Dado que o DNS de "vazio.example" responde sem registros MX
    E que o DNS de "vazio.example" responde sem registros A e sem registros AAAA
    Quando o MX de "vazio.example" é resolvido
    Então a resolução de MX fica NO_MX

  @R4
  Cenário: Null MX declara que o domínio não recebe e-mail
    Dado que o DNS de "nullmx.example" responde MX "0 ."
    E que o DNS de "nullmx.example" responde A "192.0.2.30"
    Quando o MX de "nullmx.example" é resolvido
    Então a resolução de MX fica NULL_MX
    E nenhum servidor de e-mail é devolvido
    E nenhuma consulta A ou AAAA foi feita para "nullmx.example"

  @R5
  Cenário: domínio inexistente é resposta definitiva na consulta de MX
    Dado que o DNS de "naoexiste.example" responde NXDOMAIN
    Quando o MX de "naoexiste.example" é resolvido
    Então a resolução de MX fica NO_MX
    E nenhum servidor de e-mail é devolvido

  @R5
  Cenário: domínio inexistente é resposta definitiva na consulta de endereço
    Dado que o DNS de "naoexiste.example" responde NXDOMAIN
    Quando o host "naoexiste.example" é resolvido
    Então a resolução do host fica NXDOMAIN
    E nenhum endereço é devolvido

  @R5
  Esquema do Cenário: falha do servidor ou demora é erro temporário, nunca domínio inexistente
    Dado que o DNS de "instavel.example" falha com <falha>
    Quando o MX de "instavel.example" é resolvido
    Então a resolução de MX fica TEMPORARY_ERROR

    Exemplos:
      | falha                      |
      | SERVFAIL                   |
      | tempo esgotado             |
      | nenhum servidor disponível |

  @R5
  Cenário: erro temporário na consulta de endereço não vira "sem MX"
    Dado que o DNS de "meio.example" responde sem registros MX
    E que o DNS de "meio.example" falha com tempo esgotado nas consultas A e AAAA
    Quando o MX de "meio.example" é resolvido
    Então a resolução de MX fica TEMPORARY_ERROR

  @R6 @seguranca
  Esquema do Cenário: nome inválido não gera consulta
    Quando o MX de "<nome>" é resolvido
    Então a resolução de MX fica NO_MX
    E nenhuma consulta DNS foi feita

    Exemplos:
      | nome                 |
      |                      |
      | localhost            |
      | 192.0.2.1            |
      | exemplo..example     |
      | -exemplo.example     |
      | exemplo.example/rota |

  @R6 @seguranca
  Cenário: nome inválido na consulta de endereço também não gera consulta
    Quando o host "localhost" é resolvido
    Então a resolução do host fica NXDOMAIN
    E nenhuma consulta DNS foi feita

  @R6
  Cenário: consultas usam nome absoluto, sem lista de busca e com prazo total
    Dado que o DNS de "exemplo.example" responde MX "10 mx1.exemplo.example"
    Quando o MX de "exemplo.example" é resolvido
    Então a consulta foi feita para o nome absoluto "exemplo.example."
    E a consulta não usou lista de busca
    E a consulta levou o prazo total configurado em DNS_LIFETIME_SECONDS
```

### 7.2 `tests/acceptance/t6/validacao_email_gratuita.feature`

```gherkin
# language: pt
@t6
Funcionalidade: Validação gratuita de e-mail
  Para não pagar verificação de endereços que nunca poderiam receber
  Como operador do lote
  Quero sintaxe, domínio e MX verificados sem custo, uma vez por valor e uma vez por domínio

  Contexto:
    Dado a empresa "Exemplo Ltda" ativa no cadastro
    E um job gratuito em execução para a empresa

  @R7
  Esquema do Cenário: sintaxe inválida encerra a validação do valor
    Dado o contato de e-mail "<valor>" da empresa
    Quando a etapa VALIDATE_FREE roda para a empresa
    Então a verificação do e-mail "<valor>" fica SYNTAX_INVALID
    E nenhuma consulta DNS foi feita
    E nenhuma chamada paga foi registrada

    Exemplos:
      | valor                    |
      | sem-arroba               |
      | contato@exemplo          |
      | contato@exemplo..example |
      | a b@exemplo.example      |

  @R8
  Esquema do Cenário: domínio que não pode receber e-mail fica DOMAIN_INVALID
    Dado o contato de e-mail "contato@<dominio>" da empresa
    E que o MX de "<dominio>" resolve como <mx>
    Quando a etapa VALIDATE_FREE roda para a empresa
    Então a verificação do e-mail "contato@<dominio>" fica DOMAIN_INVALID
    E o motivo registrado é "<motivo>"
    E nenhuma chamada paga foi registrada

    Exemplos:
      | dominio           | mx      | motivo  |
      | nullmx.example    | NULL_MX | null_mx |
      | vazio.example     | NO_MX   | no_mx   |
      | naoexiste.example | NO_MX   | no_mx   |

  @R8
  Cenário: domínio internacionalizado é consultado na forma ASCII
    Dado o contato de e-mail "contato@exãmplo.example" da empresa
    E que o MX de "xn--exmplo-4ta.example" resolve como HAS_MX
    Quando a etapa VALIDATE_FREE roda para a empresa
    Então a verificação do e-mail "contato@exãmplo.example" fica NOT_CHECKED
    E o MX foi consultado para "xn--exmplo-4ta.example"

  @R9
  Esquema do Cenário: MX válido não comprova a caixa
    Dado o contato de e-mail "contato@exemplo.example" da empresa
    E que o MX de "exemplo.example" resolve como <mx>
    Quando a etapa VALIDATE_FREE roda para a empresa
    Então a verificação do e-mail "contato@exemplo.example" fica NOT_CHECKED
    E a verificação registra que a fase gratuita foi aprovada
    E a verificação não fica DELIVERABLE
    E a verificação expira em EMAIL_CHECK_TTL_DAYS dias

    Exemplos:
      | mx          |
      | HAS_MX      |
      | IMPLICIT_MX |

  @R9
  Cenário: erro temporário de DNS não condena o endereço e pede nova tentativa
    Dado o contato de e-mail "contato@instavel.example" da empresa
    E que o MX de "instavel.example" resolve como TEMPORARY_ERROR
    Quando a etapa VALIDATE_FREE roda para a empresa
    Então a verificação do e-mail "contato@instavel.example" fica TEMPORARY_ERROR
    E a verificação já nasce expirada
    E a etapa pede nova tentativa com o código "DNS_TEMPORARY_ERROR"

  @R9
  Cenário: erro temporário em um domínio não impede a validação dos demais valores
    Dado o contato de e-mail "contato@instavel.example" da empresa
    E o contato de e-mail "vendas@exemplo.example" da empresa
    E que o MX de "instavel.example" resolve como TEMPORARY_ERROR
    E que o MX de "exemplo.example" resolve como HAS_MX
    Quando a etapa VALIDATE_FREE roda para a empresa
    Então a verificação do e-mail "vendas@exemplo.example" fica NOT_CHECKED
    E a etapa pede nova tentativa com o código "DNS_TEMPORARY_ERROR"

  @R10
  Cenário: o MX é consultado uma vez por domínio
    Dado os contatos de e-mail "contato@exemplo.example", "vendas@exemplo.example" e "rh@exemplo.example" da empresa
    E que o MX de "exemplo.example" resolve como HAS_MX
    Quando a etapa VALIDATE_FREE roda para a empresa
    Então o MX de "exemplo.example" foi consultado 1 vez
    E o domínio "exemplo.example" fica com estado de MX HAS_MX e data de verificação

  @R10
  Cenário: domínio verificado dentro da validade não é consultado de novo
    Dado o domínio "exemplo.example" com estado de MX HAS_MX verificado há 10 dias
    E o contato de e-mail "novo@exemplo.example" da empresa
    Quando a etapa VALIDATE_FREE roda para a empresa
    Então nenhuma consulta DNS foi feita
    E a verificação do e-mail "novo@exemplo.example" fica NOT_CHECKED

  @R10
  Cenário: domínio com verificação vencida é consultado de novo e esquece o catch-all
    Dado o domínio "exemplo.example" marcado como catch-all, com estado de MX HAS_MX verificado há 91 dias
    E o contato de e-mail "novo@exemplo.example" da empresa
    E que o MX de "exemplo.example" resolve como HAS_MX
    Quando a etapa VALIDATE_FREE roda para a empresa
    Então o MX de "exemplo.example" foi consultado 1 vez
    E o domínio "exemplo.example" deixa de estar marcado como catch-all

  @R11
  Cenário: o mesmo valor em várias empresas é verificado uma vez
    Dado a empresa "Filial Dois Ltda" ativa no cadastro, com o contato de e-mail "contato@exemplo.example"
    E o contato de e-mail "contato@exemplo.example" da empresa
    E que o MX de "exemplo.example" resolve como HAS_MX
    E a etapa VALIDATE_FREE já rodou para a empresa "Filial Dois Ltda"
    Quando a etapa VALIDATE_FREE roda para a empresa
    Então existe uma única verificação para o e-mail "contato@exemplo.example"
    E a etapa termina como SKIPPED

  @R11
  Cenário: resultado pago dentro da validade não é rebaixado pela fase gratuita
    Dado o contato de e-mail "contato@exemplo.example" da empresa
    E a verificação DELIVERABLE do e-mail "contato@exemplo.example" feita há 30 dias
    Quando a etapa VALIDATE_FREE roda para a empresa
    Então a verificação do e-mail "contato@exemplo.example" continua DELIVERABLE
    E a etapa termina como SKIPPED

  @R11
  Cenário: verificação vencida é refeita
    Dado o contato de e-mail "contato@exemplo.example" da empresa
    E a verificação DELIVERABLE do e-mail "contato@exemplo.example" feita há 91 dias
    E que o MX de "exemplo.example" resolve como HAS_MX
    Quando a etapa VALIDATE_FREE roda para a empresa
    Então a verificação do e-mail "contato@exemplo.example" fica NOT_CHECKED
    E a etapa termina como DONE

  @R11
  Cenário: contato herdado de domínio confirmado também é validado
    Dado o domínio "exemplo.example" com vínculo CONFIRMED à empresa
    E o contato de e-mail "sac@exemplo.example" publicado no domínio "exemplo.example"
    E que o MX de "exemplo.example" resolve como HAS_MX
    Quando a etapa VALIDATE_FREE roda para a empresa
    Então a verificação do e-mail "sac@exemplo.example" fica NOT_CHECKED

  # novo 2026-12-21 ADR-0005
  @R11
  Cenário: contato do cadastro da Receita é validado como os demais
    Dado o contato de e-mail "cadastro@exemplo.example" da empresa vindo do cadastro da Receita
    E que o MX de "exemplo.example" resolve como HAS_MX
    Quando a etapa VALIDATE_FREE roda para a empresa
    Então a verificação do e-mail "cadastro@exemplo.example" fica NOT_CHECKED
    E a verificação registra que a fase gratuita foi aprovada
    E a etapa termina como DONE

  # novo 2026-12-21 ADR-0005
  @R11
  Cenário: o mesmo valor vindo da Receita e do site é verificado uma vez
    Dado o domínio "exemplo.example" com vínculo CONFIRMED à empresa
    E o contato de e-mail "contato@exemplo.example" da empresa vindo do cadastro da Receita
    E o contato de e-mail "contato@exemplo.example" publicado no domínio "exemplo.example"
    E que o MX de "exemplo.example" resolve como HAS_MX
    Quando a etapa VALIDATE_FREE roda para a empresa
    Então existe uma única verificação para o e-mail "contato@exemplo.example"
    E o MX de "exemplo.example" foi consultado 1 vez

  # novo 2026-12-21 ADR-0005
  @R11
  Esquema do Cenário: marcação do contato de site não muda a validação
    Dado o domínio "exemplo.example" com vínculo CONFIRMED à empresa
    E o contato de e-mail "joao.silva@exemplo.example" publicado no domínio "exemplo.example" <marcacao>
    E que o MX de "exemplo.example" resolve como HAS_MX
    Quando a etapa VALIDATE_FREE roda para a empresa
    Então a verificação do e-mail "joao.silva@exemplo.example" fica NOT_CHECKED
    E a verificação registra que a fase gratuita foi aprovada

    Exemplos:
      | marcacao                   |
      | com cara de pessoa física  |
      | desofuscado                |

  @R12 @privacidade
  Cenário: valor suprimido não é verificado
    Dado o contato de e-mail "bloqueado@exemplo.example" da empresa
    E o e-mail "bloqueado@exemplo.example" na lista de supressão
    Quando a etapa VALIDATE_FREE roda para a empresa
    Então não existe verificação para o e-mail "bloqueado@exemplo.example"
    E nenhuma consulta DNS foi feita
    E o contador "email.suppressed_skipped" do resultado vale 1

  # novo 2026-12-21 ADR-0005
  @R12 @privacidade
  Cenário: valor suprimido do cadastro da Receita não é verificado
    Dado o contato de e-mail "bloqueado@exemplo.example" da empresa vindo do cadastro da Receita
    E o e-mail "bloqueado@exemplo.example" na lista de supressão
    Quando a etapa VALIDATE_FREE roda para a empresa
    Então não existe verificação para o e-mail "bloqueado@exemplo.example"
    E nenhuma consulta DNS foi feita
    E o contador "email.suppressed_skipped" do resultado vale 1

  @R23 @privacidade
  Cenário: o endereço não aparece nos logs
    Dado o contato de e-mail "contato@exemplo.example" da empresa
    E que o MX de "exemplo.example" resolve como HAS_MX
    Quando a etapa VALIDATE_FREE roda para a empresa
    Então o texto "contato@exemplo.example" não aparece no log
```

### 7.3 `tests/acceptance/t6/verificacao_email_paga.feature`

```gherkin
# language: pt
@t6
Funcionalidade: Verificação paga de e-mail
  Para pagar por entregabilidade só quando vale a pena
  Como operador do lote
  Quero uma única verificação por valor, com custo reservado antes e liquidado depois

  Contexto:
    Dado a empresa "Exemplo Ltda" ativa no cadastro
    E um job com verificação de e-mail habilitada e orçamento de "1.00" dólar
    E a tarifa de verificação de e-mail de "0.0039" dólar por unidade

  @R13 @R15 @R16 @custo
  Cenário: e-mail aprovado na fase gratuita é verificado uma vez
    Dado o e-mail "contato@exemplo.example" da empresa aprovado na fase gratuita
    E o verificador responde DELIVERABLE cobrável para "contato@exemplo.example"
    Quando a etapa VALIDATE_PAID roda para a empresa
    Então a verificação do e-mail "contato@exemplo.example" fica DELIVERABLE
    E a verificação registra o provedor e a data, e expira em EMAIL_CHECK_TTL_DAYS dias
    E o verificador foi chamado 1 vez
    E o custo de "0.0039" foi reservado antes da chamada e liquidado depois dela
    E o uso do provedor registra 1 unidade com custo real "0.0039"

  @R13 @custo
  Esquema do Cenário: quem não passou pela fase gratuita não é enviado ao provedor
    Dado o contato de e-mail "contato@exemplo.example" da empresa com verificação <estado>
    Quando a etapa VALIDATE_PAID roda para a empresa
    Então o verificador não foi chamado
    E nenhuma reserva de orçamento foi feita
    E a verificação do e-mail "contato@exemplo.example" continua <estado>

    Exemplos:
      | estado         |
      | SYNTAX_INVALID |
      | DOMAIN_INVALID |

  @R13 @custo
  Cenário: contato sem verificação gratuita registrada não é enviado ao provedor
    Dado o contato de e-mail "contato@exemplo.example" da empresa
    Quando a etapa VALIDATE_PAID roda para a empresa
    Então o verificador não foi chamado
    E não existe verificação para o e-mail "contato@exemplo.example"

  @R13 @custo
  Cenário: job sem verificação de e-mail habilitada não gasta
    Dado um job gratuito em execução para a empresa
    E o e-mail "contato@exemplo.example" da empresa aprovado na fase gratuita
    Quando a etapa VALIDATE_PAID roda para a empresa nesse job
    Então a etapa termina como SKIPPED
    E o verificador não foi chamado

  @R11 @custo
  Esquema do Cenário: resultado dentro da validade não é pago de novo
    Dado o contato de e-mail "contato@exemplo.example" da empresa
    E a verificação <estado> do e-mail "contato@exemplo.example" feita há 30 dias
    Quando a etapa VALIDATE_PAID roda para a empresa
    Então a etapa termina como SKIPPED
    E o verificador não foi chamado
    E nenhuma reserva de orçamento foi feita

    Exemplos:
      | estado        |
      | DELIVERABLE   |
      | UNDELIVERABLE |
      | CATCH_ALL     |
      | UNKNOWN       |

  @R11 @custo
  Cenário: o mesmo valor em duas empresas processadas ao mesmo tempo é pago uma vez
    Dado a empresa "Filial Dois Ltda" ativa no cadastro, com o contato de e-mail "contato@exemplo.example"
    E o e-mail "contato@exemplo.example" da empresa aprovado na fase gratuita
    E o verificador responde DELIVERABLE cobrável para "contato@exemplo.example"
    Quando a etapa VALIDATE_PAID roda ao mesmo tempo para as duas empresas
    Então o verificador foi chamado 1 vez
    E existe uma única verificação para o e-mail "contato@exemplo.example"

  # novo 2026-12-21 ADR-0005
  @R11 @R13 @custo
  Cenário: e-mail do cadastro da Receita aprovado na fase gratuita é verificado e pago uma vez
    Dado o e-mail "cadastro@exemplo.example" da empresa, vindo do cadastro da Receita, aprovado na fase gratuita
    E o verificador responde DELIVERABLE cobrável para "cadastro@exemplo.example"
    Quando a etapa VALIDATE_PAID roda para a empresa
    Então a verificação do e-mail "cadastro@exemplo.example" fica DELIVERABLE
    E o verificador foi chamado 1 vez
    E o uso do provedor registra 1 unidade com custo real "0.0039"

  # novo 2026-12-21 ADR-0005
  @R11 @custo
  Cenário: valor vindo da Receita que outra empresa já verificou não é pago de novo
    Dado a empresa "Filial Dois Ltda" ativa no cadastro, com o contato de e-mail "contato@exemplo.example"
    E o contato de e-mail "contato@exemplo.example" da empresa vindo do cadastro da Receita
    E a verificação DELIVERABLE do e-mail "contato@exemplo.example" feita há 30 dias
    Quando a etapa VALIDATE_PAID roda para a empresa
    Então a etapa termina como SKIPPED
    E o verificador não foi chamado
    E nenhuma reserva de orçamento foi feita

  @R12 @privacidade @custo
  Cenário: valor suprimido depois da fase gratuita não é enviado ao provedor
    Dado o e-mail "bloqueado@exemplo.example" da empresa aprovado na fase gratuita
    E o e-mail "bloqueado@exemplo.example" na lista de supressão
    Quando a etapa VALIDATE_PAID roda para a empresa
    Então o verificador não foi chamado
    E nenhuma reserva de orçamento foi feita
    E o contador "email.suppressed_skipped" do resultado vale 1

  @R14 @R16 @custo
  Cenário: catch-all marca o domínio e nunca vira entregável
    Dado o e-mail "contato@pegatudo.example" da empresa aprovado na fase gratuita
    E o verificador responde CATCH_ALL não cobrável para "contato@pegatudo.example"
    Quando a etapa VALIDATE_PAID roda para a empresa
    Então a verificação do e-mail "contato@pegatudo.example" fica CATCH_ALL
    E a verificação não fica DELIVERABLE
    E o domínio "pegatudo.example" fica marcado como catch-all
    E o uso do provedor registra 0 unidades cobradas com custo real "0"

  @R14 @custo
  Cenário: domínio já conhecido como catch-all não consome novas verificações
    Dado o domínio "pegatudo.example" marcado como catch-all
    E os e-mails "vendas@pegatudo.example" e "rh@pegatudo.example" da empresa aprovados na fase gratuita
    Quando a etapa VALIDATE_PAID roda para a empresa
    Então as verificações dos e-mails "vendas@pegatudo.example" e "rh@pegatudo.example" ficam CATCH_ALL
    E o verificador não foi chamado
    E nenhuma reserva de orçamento foi feita

  @R14 @custo
  Cenário: no mesmo lote, o primeiro catch-all poupa os demais endereços do domínio
    Dado os e-mails "a@pegatudo.example", "b@pegatudo.example" e "c@pegatudo.example" da empresa aprovados na fase gratuita
    E o verificador responde CATCH_ALL não cobrável para qualquer endereço de "pegatudo.example"
    Quando a etapa VALIDATE_PAID roda para a empresa
    Então o verificador foi chamado 1 vez
    E as verificações dos e-mails "a@pegatudo.example", "b@pegatudo.example" e "c@pegatudo.example" ficam CATCH_ALL

  # novo 2026-12-22 (auditoria, D6-2): ainda não está no .feature; aguardando inclusão pelo dono
  @R14 @R10 @custo
  Cenário: marca de catch-all com verificação de domínio vencida não é usada como atalho
    Dado o domínio "pegatudo.example" marcado como catch-all há 91 dias
    E DOMAIN_TTL_DAYS é 90
    E o e-mail "vendas@pegatudo.example" da empresa aprovado na fase gratuita
    E o verificador responde DELIVERABLE cobrável para "vendas@pegatudo.example"
    Quando a etapa VALIDATE_PAID roda para a empresa
    Então o verificador foi chamado 1 vez
    E a verificação do e-mail "vendas@pegatudo.example" fica DELIVERABLE
    E o contador "email.catch_all_cached" do resultado vale 0

  # novo 2026-12-22 (auditoria, D6-1): ainda não está no .feature; aguardando inclusão pelo dono
  @R16 @R12 @privacidade @custo
  Cenário: valor suprimido entre a chamada paga e a gravação não é gravado nem contado como verificado
    Dado o e-mail "contato@exemplo.example" da empresa aprovado na fase gratuita
    E o verificador responde DELIVERABLE cobrável para "contato@exemplo.example"
    E o e-mail "contato@exemplo.example" entra na lista de supressão durante a chamada ao verificador
    Quando a etapa VALIDATE_PAID roda para a empresa
    Então a etapa termina como DONE
    E a verificação do e-mail "contato@exemplo.example" continua NOT_CHECKED
    E o contador "email.status.deliverable" do resultado vale 0
    E o contador "email.suppressed_skipped" do resultado vale 1
    E o texto "contato@exemplo.example" não aparece no log
    E nenhuma reserva fica aberta

  @R16
  Esquema do Cenário: resultado do provedor vira estado do contato
    Dado o e-mail "contato@exemplo.example" da empresa aprovado na fase gratuita
    E o verificador responde <resultado> para "contato@exemplo.example"
    Quando a etapa VALIDATE_PAID roda para a empresa
    Então a verificação do e-mail "contato@exemplo.example" fica <estado>

    Exemplos:
      | resultado     | estado        |
      | DELIVERABLE   | DELIVERABLE   |
      | UNDELIVERABLE | UNDELIVERABLE |
      | CATCH_ALL     | CATCH_ALL     |
      | UNKNOWN       | UNKNOWN       |

  @R15 @custo
  Cenário: sem saldo, nenhuma chamada paga acontece e o que já foi feito fica salvo
    Dado um job com verificação de e-mail habilitada e orçamento de "0.0039" dólar
    E os e-mails "a@exemplo.example" e "b@outro.example" da empresa aprovados na fase gratuita
    E o verificador responde DELIVERABLE cobrável para qualquer endereço
    Quando a etapa VALIDATE_PAID roda para a empresa nesse job
    Então o verificador foi chamado 1 vez
    E a verificação do e-mail "a@exemplo.example" fica DELIVERABLE
    E a verificação do e-mail "b@outro.example" continua NOT_CHECKED
    E a etapa falha com o erro "BUDGET_EXCEEDED"

  @R15 @custo
  Cenário: resultado não cobrado devolve a reserva
    Dado o e-mail "contato@exemplo.example" da empresa aprovado na fase gratuita
    E o verificador responde UNKNOWN não cobrável para "contato@exemplo.example"
    Quando a etapa VALIDATE_PAID roda para a empresa
    Então a verificação do e-mail "contato@exemplo.example" fica UNKNOWN
    E nenhuma reserva fica aberta
    E o valor gasto no orçamento é "0"

  @R17
  Esquema do Cenário: falha temporária do provedor libera a reserva e pede nova tentativa
    Dado o e-mail "contato@exemplo.example" da empresa aprovado na fase gratuita
    E o verificador falha com <falha> para "contato@exemplo.example"
    Quando a etapa VALIDATE_PAID roda para a empresa
    Então a verificação do e-mail "contato@exemplo.example" fica TEMPORARY_ERROR
    E a verificação já nasce expirada
    E nenhuma reserva fica aberta
    E o valor gasto no orçamento é "0"
    E a etapa pede nova tentativa com o código "<codigo>"

    Exemplos:
      | falha                          | codigo                     |
      | tempo esgotado                 | EMAIL_VERIFIER_TIMEOUT     |
      | limite de requisições (429)    | EMAIL_VERIFIER_RATE_LIMIT  |
      | erro do servidor (503)         | EMAIL_VERIFIER_UNAVAILABLE |

  @R17
  Cenário: limite de requisições repassa o Retry-After
    Dado o e-mail "contato@exemplo.example" da empresa aprovado na fase gratuita
    E o verificador falha com limite de requisições e Retry-After de 30 segundos
    Quando a etapa VALIDATE_PAID roda para a empresa
    Então a etapa pede nova tentativa em pelo menos 30 segundos
    E as chamadas ao provedor do verificador ficam adiadas por 30 segundos

  @R17
  Cenário: nova tentativa retoma o valor que ficou em erro temporário
    Dado o contato de e-mail "contato@exemplo.example" da empresa
    E a verificação TEMPORARY_ERROR do provedor para o e-mail "contato@exemplo.example"
    E o verificador responde DELIVERABLE cobrável para "contato@exemplo.example"
    Quando a etapa VALIDATE_PAID roda para a empresa
    Então a verificação do e-mail "contato@exemplo.example" fica DELIVERABLE

  @R17
  Cenário: recusa definitiva do provedor não é repetida
    Dado o e-mail "contato@exemplo.example" da empresa aprovado na fase gratuita
    E o verificador recusa a chamada de forma definitiva
    Quando a etapa VALIDATE_PAID roda para a empresa
    Então a etapa falha com o erro "EMAIL_VERIFIER_REJECTED"
    E nenhuma reserva fica aberta
    E a verificação do e-mail "contato@exemplo.example" continua NOT_CHECKED

  @R18 @seguranca
  Esquema do Cenário: adaptador MillionVerifier traduz a resposta documentada
    Dado a resposta gravada "<fixture>" do MillionVerifier para "contato@exemplo.example"
    Quando o adaptador MillionVerifier verifica "contato@exemplo.example"
    Então o resultado tem estado <estado>
    E o adaptador informa <unidades> unidade cobrada

    Exemplos:
      | fixture             | estado          | unidades |
      | ok.json             | DELIVERABLE     | 1        |
      | catch_all.json      | CATCH_ALL       | 0        |
      | unknown.json        | UNKNOWN         | 0        |
      | disposable.json     | UNDELIVERABLE   | 1        |
      | invalid.json        | UNDELIVERABLE   | 1        |
      | error_result.json   | TEMPORARY_ERROR | 0        |
      | resultado_novo.json | UNKNOWN         | 1        |

  @R18 @seguranca
  Cenário: a chave do provedor e o endereço nunca vão para o log
    Dado a resposta gravada "ok.json" do MillionVerifier para "contato@exemplo.example"
    Quando o adaptador MillionVerifier verifica "contato@exemplo.example"
    Então a requisição foi um GET para "https://api.millionverifier.com/api/v3" com os parâmetros "api", "email" e "timeout"
    E a chave de API não aparece no log
    E o texto "contato@exemplo.example" não aparece no log

  @R18 @seguranca
  Cenário: resposta malformada do provedor não vira estado inventado
    Dado a resposta gravada "malformada.json" do MillionVerifier para "contato@exemplo.example"
    Quando o adaptador MillionVerifier verifica "contato@exemplo.example"
    Então o adaptador falha de forma temporária com o código "EMAIL_VERIFIER_BAD_RESPONSE"

  @R18 @seguranca
  Esquema do Cenário: falha da chamada vira o erro de provedor da classe certa
    Dado que o MillionVerifier responde com <resposta>
    Quando o adaptador MillionVerifier verifica "contato@exemplo.example"
    Então o adaptador levanta <classe> com o código "<codigo>"

    Exemplos:
      | resposta         | classe                   | codigo                     |
      | tempo esgotado   | ProviderTimeoutError     | EMAIL_VERIFIER_TIMEOUT     |
      | HTTP 429         | ProviderRateLimitedError | EMAIL_VERIFIER_RATE_LIMIT  |
      | HTTP 503         | ProviderTemporaryError   | EMAIL_VERIFIER_UNAVAILABLE |
      | HTTP 401         | ProviderAuthError        | EMAIL_VERIFIER_AUTH        |
      | HTTP 400         | ProviderPermanentError   | EMAIL_VERIFIER_REJECTED    |
```

### 7.4 `tests/acceptance/t6/validacao_telefone.feature`

```gherkin
# language: pt
@t6
Funcionalidade: Validação de telefone
  Para entregar telefones em formato confiável sem prometer o que não foi verificado
  Como operador do lote
  Quero números normalizados em E.164, classificados por tipo e nunca declarados ativos

  Contexto:
    Dado a empresa "Exemplo Ltda" ativa no cadastro
    E um job gratuito em execução para a empresa

  @R19 @R20 @R21
  Esquema do Cenário: número brasileiro válido é normalizado e classificado
    Quando o telefone "<entrada>" é validado
    Então o estado do telefone é FORMAT_VALID
    E o número em E.164 é "<e164>"
    E o tipo de linha é <tipo>

    Exemplos:
      | entrada          | e164           | tipo      |
      | (11) 3333-4444   | +551133334444  | FIXED     |
      | 021 3333 4444    | +552133334444  | FIXED     |
      | +55 21 2555-0100 | +552125550100  | FIXED     |
      | 11 99999-8888    | +5511999998888 | MOBILE    |
      | (21) 99999-0000  | +5521999990000 | MOBILE    |
      | 0800 123 4567    | +558001234567  | TOLL_FREE |
      | 4004-1234        | +5540041234    | UNKNOWN   |
      | 0300 123 4567    | +553001234567  | UNKNOWN   |

  @R20
  Esquema do Cenário: número impossível ou fora do plano de numeração é inválido
    Quando o telefone "<entrada>" é validado
    Então o estado do telefone é INVALID
    E nenhum número em E.164 é devolvido
    E o tipo de linha é UNKNOWN

    Exemplos:
      | entrada                 | observação                  |
      | abc                     | não é número                |
      |                         | vazio                       |
      | 11 9999                 | curto demais                |
      | 3333-4444               | sem DDD                     |
      | (00) 3333-4444          | DDD inexistente             |
      | +55 11 1234-5678        | prefixo fora do plano       |
      | 11 89999-8888           | celular fora do plano       |
      | (11) 3333-4444 ramal 12 | texto junto do número       |

  @R20
  Cenário: número de outro país não é validado contra o plano brasileiro
    Quando o telefone "+1 202 555 0100" é validado
    Então o estado do telefone é UNKNOWN
    E o número em E.164 é "+12025550100"
    E o tipo de linha é UNKNOWN

  @R22
  Cenário: telefone válido em formato nunca é declarado ativo
    Dado o contato de telefone "+5511999998888" da empresa
    Quando a etapa VALIDATE_FREE roda para a empresa
    Então a verificação do telefone "+5511999998888" fica FORMAT_VALID com tipo MOBILE
    E a verificação não contém indicação de linha ativa, titularidade ou aplicativo de mensagem
    E nenhuma chamada de rede foi feita para validar o telefone
    E nenhuma chamada paga foi registrada

  @R22
  Cenário: o mesmo telefone em várias empresas é validado uma vez
    Dado a empresa "Filial Dois Ltda" ativa no cadastro, com o contato de telefone "+551133334444"
    E o contato de telefone "+551133334444" da empresa
    E a etapa VALIDATE_FREE já rodou para a empresa "Filial Dois Ltda"
    Quando a etapa VALIDATE_FREE roda para a empresa
    Então existe uma única verificação para o telefone "+551133334444"
    E a etapa termina como SKIPPED

  # novo 2026-12-21 ADR-0005
  @R22
  Cenário: telefone do cadastro da Receita é validado como os demais
    Dado o contato de telefone "+551133334444" da empresa vindo do cadastro da Receita
    Quando a etapa VALIDATE_FREE roda para a empresa
    Então a verificação do telefone "+551133334444" fica FORMAT_VALID com tipo FIXED
    E a verificação não contém indicação de linha ativa, titularidade ou aplicativo de mensagem
    E nenhuma chamada paga foi registrada

  @R22
  Cenário: telefone não participa da etapa paga
    Dado um job com verificação de e-mail habilitada e orçamento de "1.00" dólar
    E o contato de telefone "+5511999998888" da empresa com verificação FORMAT_VALID
    Quando a etapa VALIDATE_PAID roda para a empresa nesse job
    Então a etapa termina como SKIPPED
    E nenhuma reserva de orçamento foi feita

  @R12 @privacidade
  Cenário: telefone suprimido não é verificado
    Dado o contato de telefone "+5511999998888" da empresa
    E o telefone "+5511999998888" na lista de supressão
    Quando a etapa VALIDATE_FREE roda para a empresa
    Então não existe verificação para o telefone "+5511999998888"

  @R23 @privacidade
  Cenário: o número não aparece nos logs
    Dado o contato de telefone "+5511999998888" da empresa
    Quando a etapa VALIDATE_FREE roda para a empresa
    Então o texto "5511999998888" não aparece no log
    E o texto "99999-8888" não aparece no log
```

## 8. Testes unitários obrigatórios (TDD)

Em `tests/unit/t6/`. Sem banco, sem rede. Entrada → saída.

**`test_dnspython_resolver.py`** (dublê de resolver que devolve `dns.rrset.from_text(...)` embrulhado num objeto com `.rrset`, ou levanta a exceção do dnspython)

- A `192.0.2.10` + AAAA `2001:db8::10` → `RESOLVES`, `("192.0.2.10", "2001:db8::10")`.
- Só AAAA → `RESOLVES` com um endereço; A e AAAA vazios → `NO_ADDRESS`.
- A levanta `LifetimeTimeout`, AAAA responde → `RESOLVES`; A responde vazio, AAAA `LifetimeTimeout` → `TEMPORARY_ERROR`.
- MX `20 mx2`, `10 mx1` → `HAS_MX`, ordem `mx1`, `mx2`, `priority` 10 e 20; `exchange` `MX1.Exemplo.Example.` → `mx1.exemplo.example`.
- MX vazio + A presente → `IMPLICIT_MX`, um host igual ao nome, `priority == 0`; MX vazio + sem A/AAAA → `NO_MX`.
- MX `0 .` → `NULL_MX`, `hosts == ()`, zero consultas A/AAAA; MX `0 .` + `10 mx1` → `HAS_MX` só com `mx1`.
- `resolve_host`: `NXDOMAIN` → `NXDOMAIN`; `YXDOMAIN` → `NXDOMAIN`. `resolve_mx`: `NXDOMAIN` → `NO_MX`; `YXDOMAIN` → `NO_MX`; MX vazio + `NXDOMAIN` nas consultas de endereço → `NO_MX`. Nas duas: `NoNameservers` → `TEMPORARY_ERROR`; `LifetimeTimeout` → `TEMPORARY_ERROR`; `OSError` → `TEMPORARY_ERROR`; `NoAnswer` em MX → segue o fallback.
- Parametrizado (nome inválido → `resolve_mx` dá `NO_MX` e `resolve_host` dá `NXDOMAIN`, zero consultas): `""`, `" "`, `"localhost"`, `"192.0.2.1"`, `"a..example"`, `"-a.example"`, `"a-.example"`, `"a_b.example"`, `"a.example/x"`, `"exãmplo.example"`, rótulo de 64 caracteres, nome de 254 caracteres.
- Nenhum resultado tem `status == NOT_CHECKED`; `MxStatus` não tem membro `NXDOMAIN` (asserção sobre o enum, para o teste quebrar se alguém o acrescentar sem rever R3/R5).
- `"Exemplo.Example."` é consultado como `"exemplo.example."`; toda chamada leva `search=False`, `raise_on_no_answer=False`, `lifetime=<lifetime_seconds>`.
- Construtor aplica `timeout` ao resolver. `build_dns_resolver(settings)` devolve `DnspythonResolver` com `DNS_TIMEOUT_SECONDS` e `DNS_LIFETIME_SECONDS`.

**`test_phone_validator.py`**

- Parametrizado com todas as linhas dos exemplos de `validacao_telefone.feature` (válidos, inválidos, estrangeiro).
- `number_type` simulado (monkeypatch) para cada valor de `PhoneNumberType` → `PhoneLineType` conforme R21.
- `validate_phone` nunca levanta: `""`, `"   "`, `"+"`, texto de 500 caracteres, `"\x00"`.
- Idempotência: `validate_phone(validate_phone(x).e164)` devolve o mesmo `e164`, `status` e `line_type` para todo exemplo válido. (Propriedade com hypothesis, recomendado: para DDD em lista fixa e 8/9 dígitos gerados, a saída nunca levanta e `e164` é `None` ou começa com `+`.)
- O retorno é `PhoneValidationResult` de `app.domain.models`, e esse modelo não tem campo cujo nome contenha `active`, `carrier`, `owner` ou `whatsapp`.
- `inspect.signature(validate_phone)` tem um único parâmetro, `raw` (assinatura do caminho fixo).

**`test_email_syntax.py`**

- `"Contato@Exemplo.Example"` → válido, `ascii_domain == "exemplo.example"`.
- `"contato@exãmplo.example"` → válido, `ascii_domain == "xn--exmplo-4ta.example"`.
- Inválidos: `"sem-arroba"`, `"contato@exemplo"`, `"contato@exemplo..example"`, `"a b@exemplo.example"`, `""`, `"@exemplo.example"`, `"contato@"`, parte local com 65 caracteres.
- `check_syntax` não faz DNS (socket bloqueado) e nunca levanta.

**`test_free_checks.py`**

- `decide_free_status`: uma linha de teste por linha da tabela de R9 (6 casos); sintaxe válida com `mx=None` ou `MxStatus.NOT_CHECKED` → `ValueError`.
- `is_fresh`: `None` → falso; `expires_at=None` → verdadeiro; `expires_at == now` → falso; `expires_at = now + 1s` → verdadeiro.
- `is_paid_eligible`: `None` → falso; `NOT_CHECKED`/`free_passed` fresco → verdadeiro; o mesmo expirado → falso; `NOT_CHECKED` sem `stage` → falso; `TEMPORARY_ERROR`/`provider` (expirado) → verdadeiro; `TEMPORARY_ERROR`/`dns` → falso; `SYNTAX_INVALID`, `DOMAIN_INVALID`, `DELIVERABLE`, `UNDELIVERABLE`, `CATCH_ALL`, `UNKNOWN` frescos → falso.
- "Estado de MX aproveitável" (função pura de R10, sobre `mx_status`, `checked_at`, `now`, TTL): dentro do TTL → verdadeiro; exatamente `DOMAIN_TTL_DAYS` → falso; `checked_at=None` → falso; `NOT_CHECKED` → falso; `TEMPORARY_ERROR` → falso. É a mesma função que R14 usa para decidir o atalho de catch-all (D6-2).

**Handlers.** Os handlers leem e gravam pelas funções de `app/repositories/` (não há repositório falso para injetar): os testes deles usam o Postgres de teste e ficam em `tests/acceptance/t6/test_handlers_extra.py` (funções síncronas com `run(...)`, fixtures `deps`, `fakes`, `clock`, `make_company`; spec 00 §9.1). Em `tests/unit/t6/` ficam só as funções puras e o adaptador.

**`tests/acceptance/t6/test_handlers_extra.py` — `VALIDATE_FREE`**

- Sem contatos → `SKIPPED`. Todos frescos → `SKIPPED`, zero DNS. Em todos os casos `result.next_step == Step.VALIDATE_PAID`.
- Três e-mails do mesmo domínio → uma consulta MX (`fakes.dns.mx_calls`), três linhas `NOT_CHECKED` com `provider == "local"`, `counters == {"email.status.not_checked": 3}`.
- Dois contatos com o mesmo valor (um da empresa, um de domínio confirmado) → uma linha.
- Origem e marcações (ADR-0005): um e-mail `REGISTRY`, um `IMPORT`, um `SITE` com `looks_personal=True` e um `SITE` com `deobfuscated=True`, todos no mesmo domínio → quatro linhas `NOT_CHECKED` iguais em `provider`, `expires_at` e chaves de `metadata_minimized` (nenhuma traz origem nem marcação), uma consulta MX, `counters == {"email.status.not_checked": 4}`. O mesmo valor como `REGISTRY` da empresa e como `SITE` de domínio confirmado → uma linha.
- E-mail suprimido → nenhuma linha, `counters["email.suppressed_skipped"] == 1`; `fakes.suppression.calls` recebeu o valor normalizado, não o hash. Telefone suprimido → nenhuma linha e nenhuma chave de contador.
- DNS temporário num domínio → os outros valores são gravados e só então `RetryableError` com `code == "DNS_TEMPORARY_ERROR"`.
- `expires_at` de cada estado conforme a tabela de R11, com `FrozenClock`.
- Segunda execução logo após a primeira → `SKIPPED` e nenhuma escrita (idempotência).
- MX: `fakes.rate_limits.events` contém `("exclusive", f"dns:{domain_id}")` antes da consulta; domínio com estado aproveitável → nenhum evento `exclusive` e zero consultas; depois de consultar, `domains.catch_all` volta a nulo.
- Resultado pago não expirado (`provider="fake"`, `DELIVERABLE`) → continua como está.
- Telefone: linha com `provider == "local"`, `expires_at is None`, chaves de `metadata_minimized` ⊆ {`stage`, `lib`}; `counters["phone.status.format_valid"] == 1`.
- `log_lines`: nenhuma linha contém o e-mail, a parte local nem os dígitos do telefone.
- Todo `StepResult` devolvido passa por `validate_counters` (já garantido pelo modelo; o teste confere que nenhuma chave começa com `t6.`).

**`tests/acceptance/t6/test_handlers_extra.py` — `VALIDATE_PAID`** (verificador = `ScriptedEmailVerifier`, seção 9)

- `email_verification_enabled=False` → `SKIPPED`, `next_step is None`, zero chamadas, `fakes.budget.charges == []`.
- Ordem das operações (lista de eventos montada pelos dublês): `exclusive("verify:EMAIL:<hash>")` → `is_suppressed` → entrada do `charge` → `provider("fake")` → `verify` → saída do `charge` → `upsert_contact_check`.
- Verificador informa `units=1` → `Charge` com unidades reais 1 e `fakes.budget.spent_usd == Decimal("0.0039")`; informa `units=0` → unidades reais 0 e `spent_usd == 0`.
- `fakes.budget.set_limit(Decimal("0.0039"))` com dois valores → primeiro gravado, segundo intacto, `BudgetExceededError` propagado (não capturado), zero chamadas depois, `fakes.budget.denied` com 1 entrada, nenhuma linha `TEMPORARY_ERROR` gravada.
- `CATCH_ALL` do provedor → `domains.catch_all` verdadeiro; demais endereços do domínio gravados `CATCH_ALL` com `metadata_minimized["stage"] == "domain_cache"` e `provider == "fake"`, sem nova cobrança; `counters["email.catch_all_cached"]` igual ao número de atalhos.
- `ProviderRateLimitedError(error_code="EMAIL_VERIFIER_RATE_LIMIT", retry_after_seconds=30)` → reserva liberada, linha `TEMPORARY_ERROR`/`provider` com `reason == "EMAIL_VERIFIER_RATE_LIMIT"`, `defer_provider("fake", 30)` chamado, o **mesmo** objeto de erro repropagado (`isinstance(e, ProviderRateLimitedError)` e `retry_after_seconds == 30`), valores seguintes não chamados.
- `ProviderTimeoutError` → repropagado como `ProviderTimeoutError` (a classe não é trocada).
- `ProviderPermanentError` e `ProviderAuthError` → reserva liberada, nenhuma linha nova, mesmo erro repropagado.
- Resultado com `status=TEMPORARY_ERROR` → linha `TEMPORARY_ERROR`/`provider`, `RetryableError` com `code == "EMAIL_VERIFIER_TEMPORARY"`.
- `asyncio.CancelledError` durante `verify` → `CancelledError` repropagado e nenhum `Charge` fica sem liquidar nem liberar.
- Duas execuções concorrentes (`asyncio.gather`, `committed_session_factory`, `LockingRateLimits`) para duas empresas com o mesmo valor → uma chamada a `verify`.
- Resultado com `status=NOT_CHECKED` vindo do verificador → `PermanentError` com `code == "EMAIL_VERIFIER_BAD_RESULT"`, nada gravado.
- Telefones na lista de contatos são ignorados; só telefones → `SKIPPED`.
- E-mail de origem `REGISTRY` elegível (R13) → uma chamada a `verify`, um `Charge` liquidado, linha gravada como a de qualquer outra origem (ADR-0005).
- Atalho de catch-all e validade (R14, D6-2): `catch_all=True` com `mx_status=HAS_MX` e `checked_at` há 89 dias → atalho, zero chamadas; há 91 dias → **uma chamada** a `verify`, sem `email.catch_all_cached`; `catch_all=True` com `checked_at=None` → chamada; `catch_all=True` com `mx_status=TEMPORARY_ERROR` → chamada; domínio sem estado aproveitável, três endereços e provedor devolvendo `CATCH_ALL` no primeiro → uma chamada e dois atalhos (conjunto em memória da execução); a marca vencida não é alterada pela fase paga quando o provedor devolve `DELIVERABLE`.
- Gravação recusada depois da chamada (R16, D6-1): supressão gravada durante `verify` (gancho do `ScriptedEmailVerifier`) → `upsert_contact_check` devolve `False`; nenhuma linha nova em `contact_checks`; `counters` sem `email.status.deliverable` e com `email.suppressed_skipped == 1`; uma linha de log `t6.paid.write_skipped` sem o valor; o `Charge` fica liquidado com as unidades informadas; o valor seguinte da lista é processado normalmente; a etapa termina `DONE`. O mesmo com o provedor devolvendo `CATCH_ALL` → `domains.catch_all` fica verdadeiro mesmo sem a linha do endereço.
- Asserção genérica ao fim de todo teste: nenhuma reserva aberta no `FakeBudgetGate`.

**`test_millionverifier_adapter.py`** (`respx`; cada chamada roda dentro de `FakeBudgetGate(...).charge(job_id=None, provider="millionverifier", operation="verify")`, com as tarifas reais, para observar o `Charge`)

- Uma linha por fixture da seção 9 → `status`, unidades informadas (`charge.actual_units`) e `metadata_minimized.get("reason")` da tabela 5.6; `charge.reported` verdadeiro.
- O resultado não tem atributos `billable` nem `reason`; `result.provider == "millionverifier"`; `adapter.name == "millionverifier"`.
- Chamado fora de um bloco `charge`, o adaptador devolve o mesmo resultado sem erro.
- `result` em maiúsculas (`"OK"`) → `DELIVERABLE`.
- Requisição: método GET, caminho `/api/v3`, parâmetros exatamente `api`, `email`, `timeout`; e-mail com `+` chega codificado e é decodificado para o valor original.
- 200 com `error` não vazio → `ProviderPermanentError` com `code == "EMAIL_VERIFIER_REJECTED"`; 400 → idem; 401 e 403 → `ProviderAuthError` com `code == "EMAIL_VERIFIER_AUTH"`.
- 429 com `Retry-After: 30` → `ProviderRateLimitedError` com `code == "EMAIL_VERIFIER_RATE_LIMIT"` e `retry_after_seconds == 30`; `Retry-After` ausente ou não numérico → `None`.
- 500, 502, 503 → `ProviderTemporaryError` com `EMAIL_VERIFIER_UNAVAILABLE`; `httpx.ReadTimeout` → `ProviderTimeoutError` com `EMAIL_VERIFIER_TIMEOUT`; `httpx.ConnectError` → `ProviderTemporaryError` com `EMAIL_VERIFIER_UNAVAILABLE`.
- Corpo `"<html>"`, `[]`, `{}`, `{"result": 6}` → `ProviderTemporaryError` com `EMAIL_VERIFIER_BAD_RESPONSE`.
- Em toda falha acima `charge.reported` é falso (a reserva seria liberada) e `e.retryable` bate com a coluna "Retentável" da seção 10.
- `timeout_seconds` 1 e 61 → `ValueError`.
- `build_email_verifier(settings)` com `email_verifier_provider="millionverifier"`, `allow_paid_providers=True` e chave fictícia → `MillionVerifierEmailVerifier`, sem abrir conexão.
- `caplog` em nível `DEBUG`, em todos os casos acima: a chave de API de teste, o e-mail e o texto de `error` não aparecem; `str()` e `repr()` das exceções levantadas não contêm a chave nem o e-mail.
- `didyoumean` preenchido na resposta não altera o resultado nem aparece em lugar algum.

## 9. Fixtures

Em `tests/fixtures/t6/`. Tudo fictício.

```text
tests/fixtures/t6/millionverifier/ok.json
tests/fixtures/t6/millionverifier/catch_all.json
tests/fixtures/t6/millionverifier/unknown.json
tests/fixtures/t6/millionverifier/disposable.json
tests/fixtures/t6/millionverifier/invalid.json
tests/fixtures/t6/millionverifier/error_result.json      # "result": "error"
tests/fixtures/t6/millionverifier/resultado_novo.json    # "result": "valor_nao_documentado"
tests/fixtures/t6/millionverifier/erro_campo_error.json  # 200 com "error" não vazio
tests/fixtures/t6/millionverifier/malformada.json        # {"email": "contato@exemplo.example"} (sem "result")
tests/fixtures/t6/phones.py                              # tabelas dos exemplos de telefone, reutilizadas por unit e BDD
tests/fixtures/t6/tariffs_t6.toml                        # tarifa de teste: fake/verify a 0.0039
tests/fixtures/t6/verifier.py                            # ScriptedEmailVerifier (dublê de teste)
tests/fixtures/t6/limits.py                              # LockingRateLimits (dublê de teste)
```

Dublês de teste da trilha (ficam em `tests/`, não são código de produção e não substituem os fakes da Fase 0):

- `tariffs_t6.toml`: formato da spec 00 §3.6, com uma entrada `provider = "fake"`, `operation = "verify"`, `unit = "email"`, `usd_per_unit = "0.0039"`, `valid_from = "2000-01-01"`. Os cenários de custo montam `Tariffs` com `load_tariffs(Path("tests/fixtures/t6/tariffs_t6.toml"))` e criam `FakeBudgetGate(tariffs, clock)` com ele (via `dataclasses.replace(deps, tariffs=…, budget=…)`). No `config/tariffs.toml` real, `fake`/`verify` custa zero e nunca seria recusado.
- `ScriptedEmailVerifier` (`name = "fake"`): implementa `EmailVerifier`; por endereço ou por domínio, devolve um `EmailVerificationResult` com o estado pedido e chama `report_usage(units=1)` ("cobrável") ou `report_usage(units=0)` ("não cobrável"), ou levanta o erro de provedor configurado; registra as chamadas e, a cada chamada, o `current_charge.get()` visto. Existe porque o `FakeEmailVerifier` da Fase 0 só configura o estado por endereço (`set_status`) e não informa uso.
- `LockingRateLimits`: implementa `RateLimits` com exclusão real por chave em `exclusive` (um `asyncio.Lock` por chave, só neste dublê de teste), `host`/`provider` sem bloqueio, e registra `defer_provider`. Existe porque o `FakeRateLimits` não bloqueia e o cenário "ao mesmo tempo" precisa da exclusão que a implementação real da T7 dará.

Forma das fixtures do MillionVerifier — os campos do exemplo da referência oficial, com valores fictícios; só `result` e `error` mudam entre arquivos:

```json
{
  "email": "contato@exemplo.example",
  "quality": "",
  "result": "ok",
  "resultcode": 1,
  "subresult": "",
  "free": false,
  "role": true,
  "didyoumean": "",
  "credits": 1000,
  "executiontime": 1,
  "error": "",
  "livemode": true
}
```

`quality`, `subresult` e `resultcode` ficam com valores neutros porque seus domínios não foram confirmados (seção 5.6); o texto de `error` em `erro_campo_error.json` é `"erro ficticio de teste"`, não uma mensagem real do provedor. Chave de API nos testes: `"chave-de-teste-nao-real"`.

Domínios: só `.example`. IPs: só `192.0.2.0/24` e `2001:db8::/32` (faixas de documentação). Telefones: padrões genéricos (`3333-4444`, `99999-8888`, `0800 123 4567`); não usar número de empresa real.

## 10. Erros, limites e observabilidade

| `error_code` | Classe (`app.core.errors`) | Origem | Retentável |
|---|---|---|---|
| `DNS_TEMPORARY_ERROR` | `RetryableError` | `ValidateFreeHandler` | sim |
| `EMAIL_VERIFIER_TIMEOUT` | `ProviderTimeoutError` | adaptador | sim (conta em `worker.timeouts`) |
| `EMAIL_VERIFIER_RATE_LIMIT` | `ProviderRateLimitedError` | adaptador (429) | sim, com `retry_after_seconds` (conta em `worker.rate_limited`) |
| `EMAIL_VERIFIER_UNAVAILABLE` | `ProviderTemporaryError` | adaptador (5xx, transporte) | sim |
| `EMAIL_VERIFIER_BAD_RESPONSE` | `ProviderTemporaryError` | adaptador | sim |
| `EMAIL_VERIFIER_TEMPORARY` | `RetryableError` | handler (resultado `TEMPORARY_ERROR`) | sim |
| `EMAIL_VERIFIER_AUTH` | `ProviderAuthError` | adaptador (401, 403) | não |
| `EMAIL_VERIFIER_REJECTED` | `ProviderPermanentError` | adaptador (demais 4xx, `error` não vazio) | não |
| `EMAIL_VERIFIER_BAD_RESULT` | `PermanentError` | handler (estado impossível) | não |

Todos têm o prefixo da trilha (`EMAIL_`, `DNS_`; spec 00 §5.1.3, item 1). `BudgetExceededError` (`BUDGET_EXCEEDED`) não é erro da etapa: é sinal para o worker, que marca o item `WAITING_BUDGET` e leva o job a `PAUSED_BUDGET` (spec 00 §5.4.8; ADR-0003, D04). O que a etapa já gravou antes de faltar saldo fica (H3) e não é refeito pelo job seguinte.

Limites: DNS 3 s por servidor e 6 s por consulta (`DNS_TIMEOUT_SECONDS`, `DNS_LIFETIME_SECONDS`); no máximo 3 consultas por domínio (MX, A, AAAA); verificação paga com `timeout` 20 s no provedor (`MILLIONVERIFIER_TIMEOUT_SECONDS`) e 25 s no cliente; valores de uma empresa processados em série. A cadência e a concorrência do provedor vêm de `PROVIDER_LIMITS["millionverifier"]` (spec 00 §5.3), aplicadas por `deps.rate_limits.provider`. Uma execução de handler tem o teto `STEP_TIMEOUT_SECONDS = 330` do worker: com 25 s por chamada, cerca de 13 verificações pagas em série no pior caso; o que não couber fica gravado parcialmente (H3) e é retomado na nova tentativa.

Logs (JSON, via `get_logger`): `t6.free.done` e `t6.paid.done` (`job_id`, `company_id`, contadores), `t6.mx.lookup` (`domain`, `mx_status`), `t6.verifier.unmapped_result` (`WARNING`, valor de `result` truncado em 40 caracteres), `t6.verifier.failure` (`error_code`, `http_status`).

**Nunca logado:** e-mail, parte local, telefone, `value_hash` completo, URL ou parâmetros da chamada ao provedor, chave de API, corpo da resposta, texto de `error` do provedor, `didyoumean`.

## 11. Segurança e privacidade

| Risco | Tratamento | Teste |
|---|---|---|
| Chave do MillionVerifier na query string vaza por log do httpx ou mensagem de exceção | R18: nada de URL em log/exceção; `configure_logging` fixa `httpx`/`httpcore` em `WARNING` (spec 00 §5.1.4) | `test_millionverifier_adapter.py` (caplog em `DEBUG`, `str(exc)`); cenário `@R18 @seguranca` |
| E-mail ou telefone em log | R23 | cenários `@R23`; `log_lines` nos testes de handler |
| Envio a terceiro de valor suprimido | R12, checado de novo dentro de `exclusive("verify:…")` antes da chamada paga | cenário `@R12 @custo`; teste de ordem das operações |
| Gasto sem controle | R13, R14, R15; chamada paga só dentro de `charge` | cenários `@custo`; asserção "nenhuma reserva aberta" |
| Dupla cobrança do mesmo valor | R11 (`exclusive` por valor + releitura) | cenário "ao mesmo tempo"; teste com `gather` |
| Nome malicioso passado ao resolvedor (lista de busca, nome interno, literal IP) | R6: validação e `search=False` | cenário `@R6 @seguranca`; parametrizado de nomes inválidos |
| Resposta do provedor com estado inesperado promovendo contato | Tabela 5.6: desconhecido → `UNKNOWN`, nunca `DELIVERABLE`; `didyoumean` descartado | `resultado_novo.json`; teste do `didyoumean` |
| Declarar telefone como ativo | R22: não há estado nem campo para isso | cenário `@R22`; teste dos campos da dataclass |
| Enumeração SMTP | Fora do escopo; nenhum código abre socket na porta 25 | revisão de segurança (trilha sensível, README §18.9) |

`resolve_host` devolve endereços que podem ser privados; isso é esperado. Quem usa o resultado para conectar (T3 via fetcher da T4) revalida e fixa o IP conforme README §14.

O envio de um e-mail ao MillionVerifier é tratamento por terceiro, qualquer que seja a origem do contato. Com o ADR-0005 passam a ser enviados também e-mails de origem `REGISTRY` e e-mails de site com `looks_personal = true`; a base legal desse envio entra na avaliação jurídica pendente do dono (README §4; ADR-0005, "Consequências"). A única barreira que a T6 aplica por valor é a supressão (R12), que vale para qualquer origem.

## 12. Pedidos à Fase 0

A spec 00 (revisão de 2026-12-21) e o ADR-0003 atenderam ou responderam todos os pedidos anteriores desta spec. Para registro, o que foi atendido e com que nome:

| Pedido antigo | Como ficou na spec 00 |
|---|---|
| Enums e modelos de DNS, e-mail e telefone | `DnsStatus` (`RESOLVES`), `MxStatus` (sem `NXDOMAIN`), `MxHost.priority`, `EmailVerificationResult` sem `billable`/`reason`, `PhoneValidationResult` (§5.2, §5.4.1) |
| Erros de etapa e de provedor | `app.core.errors`: `RetryableError`, `PermanentError`, `BudgetExceededError`, `ProviderTemporaryError`, `ProviderTimeoutError`, `ProviderRateLimitedError`, `ProviderPermanentError`, `ProviderAuthError` (§5.1.3) |
| Reserva, reconciliação e liberação | `BudgetGate.charge` + `report_usage` (§5.4.8) |
| `defer_provider` e exclusão por valor | `RateLimits.defer_provider` e `RateLimits.exclusive` (§5.4.9) |
| Leituras de contatos e de verificações | `list_contacts_for_validation`, `get_contact_checks` (§5.7) |
| Estado de e-mail do domínio | `DomainRow` + `get_or_create_domain`, `set_dns_result`, `set_catch_all(…, None)` (§5.7) |
| Prazos de DNS e do verificador | constantes `DNS_TIMEOUT_SECONDS`, `DNS_LIFETIME_SECONDS`, `MILLIONVERIFIER_TIMEOUT_SECONDS`; sem `DNS_NAMESERVERS` (§5.3) |
| Tarifa | `millionverifier` / `verify` a `0.0039` (§3.6; operação `verify`, não `verify_email`) |
| Caminhos fixos e montagem | `build_dns_resolver`, `build_email_verifier`, `free_handler.build_handler`, `paid_handler.build_handler`, `validate_phone` (§5.9); provedor real sem chave ou sem permissão falha na subida (§5.1.1) |
| Loggers `httpx`/`httpcore` em `WARNING` | `configure_logging` (§5.1.4) |
| Telefone normalizado na entrada | `normalize_phone_br` devolve E.164 ou `None`; `contacts.normalized_value` de telefone é sempre E.164 (§5.1.6) |
| Steps compartilhados | §9.2 |

**Continua pendente:**

1. **`docs/provider-contracts.md`**: o dono cola a seção 5.6 desta spec, com os itens não confirmados marcados `A CONFIRMAR` (D6-4), e os atualiza depois da fumaça manual feita antes do piloto.
2. **Limite real do MillionVerifier**: `PROVIDER_LIMITS["millionverifier"] = ProviderLimit(5.0, 5, 5)` é um valor inicial não conferido (spec 00 §5.3). A T6 confere o limite do plano contratado no piloto, registra em `docs/provider-contracts.md` e abre o pedido de ajuste (`docs/pedidos/t6-001-limite-millionverifier.md`) se for diferente.
3. **Relógio no adaptador** (questão 9): `build_email_verifier(settings)` não recebe `Clock`. Enquanto o dono não decidir, vale a regra de R18 para `checked_at`; nenhuma tarefa da trilha depende da resposta.

## 13. Critério de pronto

- `make lint type test` verde, sem rede (socket bloqueado), sem chave.
- Todos os cenários da seção 7 e todos os casos da seção 8 passando; cobertura ≥ 85% de linhas nos caminhos da seção 3; R1 a R23 citadas em ao menos um teste.
- Marco 1 (`DnspythonResolver` e `build_dns_resolver`) mesclado antes dos demais e anunciado à T3.
- Nenhuma dependência nova no `pyproject.toml`; nenhum arquivo congelado da Fase 0 alterado; os cinco caminhos fixos mantêm nome e assinatura (`tests/unit/f0/test_stubs.py` continua verde para as assinaturas).
- `grep` nos caminhos da trilha não encontra `smtplib`, `aiosmtplib`, porta `25`, `twilio`, leitura de `didyoumean`, `asyncio.Lock`, `BudgetExhausted`, `RetryableStepError`, `PermanentStepError`, `verify_email`, `.reserve(`, `.reconcile(` nem chave de contador `t6.`.
- Revisão do `revisor-seguranca` aprovada para `app/providers/email/` e `ValidatePaidHandler`.
- Seção 5.6 entregue ao dono para `docs/provider-contracts.md`.

## 14. Fora de escopo e decisões adiadas

- Confirmar **antes do piloto** (D6-4, 2026-12-22), em fumaça manual com a chave real e fora do CI, os itens `A CONFIRMAR` da seção 5.6 e atualizar `docs/provider-contracts.md`. Até lá `EMAIL_VERIFIER_PROVIDER=fake`. É tarefa do dono, não da trilha.
- Fechamento do `httpx.AsyncClient` do verificador (D6-3): não há. Um cliente por processo, que vive enquanto o worker vive. Reabrir se `Deps` ganhar gancho de encerramento.
- Disjuntor para recusa definitiva repetida (créditos esgotados no provedor fariam cada item restante falhar com uma chamada cada). No MVP cada item falha de forma definitiva; avaliar no piloto.
- API em lote do MillionVerifier para a passada paga em escala.
- Validade própria para telefone e para `UNKNOWN` (hoje `UNKNOWN` vale `EMAIL_CHECK_TTL_DAYS`, como os demais).
- Uso de `role` e `free` do provedor como sinal para score (T5).
- DNS sobre TCP, DNSSEC, cache de DNS entre execuções além de `domains`.
- Dupla verificação residual do mesmo valor ou do mesmo domínio catch-all quando houver mais de um processo worker (`RateLimits.exclusive` é exclusão dentro do processo; spec 00 §14).
- Retomada, no mesmo job, de verificação paga que ficou sem saldo: não existe. O item fica `WAITING_BUDGET` (terminal) e os e-mails seguem `NOT_CHECKED`; retomar é criar outro job (ADR-0003, D04; README §10).

## Questões ao dono

Resolvida pelo ADR-0003 e retirada desta lista: preço unitário na tarifa (D11: tarifa por unidade em `config/tariffs.toml`, operação `verify`; custo real pelas unidades informadas com `report_usage`). As demais seguem abertas; a resposta provisória de cada uma é a que o texto da spec já adota.

1. **Null MX: `DOMAIN_INVALID` ou `UNDELIVERABLE`?** O README §6.7 lista os dois estados sem dizer onde cai o Null MX. Esta spec usa `DOMAIN_INVALID` com `reason="null_mx"` (decidido na fase gratuita, pelo domínio). O mesmo vale para domínio sem MX e sem A/AAAA e para domínio inexistente (`NO_MX`).
2. **Estado depois da fase gratuita.** O README não nomeia o estado de um e-mail com sintaxe e MX válidos ainda não verificado pelo provedor. Esta spec grava `NOT_CHECKED` com `stage="free_passed"` em `metadata_minimized`. Se a T5/T8 precisarem distinguir "nunca olhado" de "passou na fase gratuita" na exportação, a distinção está só nesse metadado.
3. **Etapa 4 do README §6.7 ("supressão e duplicação").** A spec checa supressão antes de qualquer verificação (gratuita e paga), não só entre a etapa 3 e a 5. É mais restritivo que o README; confirmar.
4. **Linha de `domains` para domínio só de e-mail.** Para guardar MX e catch-all "uma vez por domínio", a T6 cria linha em `domains` para domínios que só aparecem em e-mails (inclusive provedores gratuitos). Confirmar que isso não interfere em T3/T4 (ex.: fila de crawl por `crawled_at IS NULL`). **Auditoria de 2026-12-22: sem interferência** (T3 e T4 só alcançam domínio por vínculo em `company_domains`); pode ser fechada.
5. **Validade do catch-all.** Não há coluna de data para `domains.catch_all`; a spec amarra a validade à do MX (`checked_at` + `DOMAIN_TTL_DAYS`) e zera a marca na reverificação. **Decidido em 2026-12-22 (D6-2):** o atalho de R14 também confere essa validade; marca vencida não é usada.
6. **Telefone estrangeiro.** README §6.8 fala em região BR. Número com código de país diferente de 55 fica `UNKNOWN` (não `INVALID`), com E.164 preservado. Confirmar.
7. **Números sem DDD e especiais.** `3333-4444` (sem DDD) fica `INVALID`; `4004-xxxx` e `0300` ficam `FORMAT_VALID` com tipo `UNKNOWN` (a biblioteca os classifica como custo compartilhado). Confirmar.
8. **Cobrança do resultado `error` do MillionVerifier** e demais itens `A CONFIRMAR` da seção 5.6: só a conta real responde. **Decidido em 2026-12-22 (D6-4):** fumaça manual com chave real, fora do CI, antes do piloto; até lá o verificador é só o fake.
9. **Data do resultado no adaptador.** `build_email_verifier(settings)` não recebe `Clock`, e `datetime.now` é proibido fora de `SystemClock`. Proposta adotada: `EmailVerificationResult.checked_at` vem do cabeçalho `Date` da resposta (ou do valor fixo `2000-01-01T00:00:00Z`) e o handler grava a data com o próprio relógio. Alternativa: acrescentar `clock` à assinatura do caminho fixo (mudança na spec 00).
10. **Empresa com muitos e-mails elegíveis.** Com 25 s por chamada no pior caso e `STEP_TIMEOUT_SECONDS = 330`, uma execução de `VALIDATE_PAID` verifica cerca de 13 endereços lentos; o resto é retomado na nova tentativa, e o item falha depois de `JOB_ITEM_MAX_ATTEMPTS = 3`. Proposta: aceitar no MVP (o caso típico responde em poucos segundos e os resultados parciais ficam gravados) e medir no piloto antes de criar um teto de endereços por execução.

## Correções do auditor e decisões (2026-12-22)

Fonte: `docs/auditorias/2026-12-22-specs-03-04-06.md`. Cada item diz onde o texto mudou.

**Correções mecânicas (conferidas no código congelado antes de aplicar):**

| # | Onde | O que mudou | Conferido em |
|---|---|---|---|
| M6-1 | §6, R11, "Origem não muda a validação" | Contatos `REGISTRY` são gravados pela T1 na importação da lista do RadarLead (ADR-0008); a carga da T2 só gravaria no modo dados abertos, suspenso | `app/services/ingestion/companies.py:239,250` |
| M6-2 | §4, linha `get_contact_checks`/`upsert_contact_check`; parágrafo depois do passo 4 da fase gratuita | `upsert_contact_check` também devolve `False`, sem gravar, quando o valor está suprimido | `app/repositories/contacts.py:149-150` |
| M6-3 | cabeçalho | Linha de alinhamento ao ADR-0008 | ADR-0008 |

**Decisões do dono:**

| # | Decisão | Onde entrou |
|---|---|---|
| D6-1 (proposta do auditor) | `upsert_contact_check` devolve `False` depois de uma chamada paga: não soma `email.status.*`; reconsulta a supressão e, se suprimido, soma `email.suppressed_skipped`; loga `t6.paid.write_skipped` sem o valor; segue para o próximo | R16 (parágrafo "Gravação recusada depois da chamada"), tabela de contadores, seção 8, um cenário novo em 7.3 |
| D6-2 (proposta do auditor) | O atalho de catch-all só vale com o estado do domínio aproveitável (regra de R10); senão chama o provedor | R14, tabela de realização dos steps (seção 7), seção 8, um cenário novo em 7.3, Questão 5 |
| D6-3 (proposta do auditor) | Um `httpx.AsyncClient` por processo, que vive enquanto o worker vive; limitação registrada | §5.5, seção 14 |
| D6-4 (texto do dono) | Verificador pago só como fake (`EMAIL_VERIFIER_PROVIDER=fake`) até o piloto; antes do piloto, fumaça manual com chave real fora do CI; itens não confirmados do MillionVerifier marcados `A CONFIRMAR` | §5.5, §5.6 (tabela e lista), §12 item 1, seção 14, Questão 8 |

**Acréscimo feito ao aplicar D6-2, para o dono conferir:** o conjunto em memória de domínios que o provedor declarou catch-all **nesta execução** (R14, caso (a)). Sem ele, o cenário já aprovado "no mesmo lote, o primeiro catch-all poupa os demais endereços do domínio" deixaria de passar quando a linha de `domains` não tem estado de MX aproveitável.

**Cenários:** dois novos em 7.3, nenhum alterado no texto; a realização do step "o domínio "D" marcado como catch-all" mudou (tabela da seção 7). Os `.feature` de `tests/acceptance/t6/` **já existem** e não foram editados; os cenários novos estão só nesta spec, aguardando inclusão pelo dono.

**Achados da auditoria sem mudança de regra:** o marco 1 (DNS) e o contrato com a T4 batem e podem ser planejados já; a Questão 4 pode ser fechada (sem interferência com T3/T4); a Questão 9 (relógio no adaptador) continua aberta com a solução provisória de R18.