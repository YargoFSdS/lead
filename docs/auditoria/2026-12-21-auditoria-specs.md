# Auditoria das specs — 2026-12-21

> Escopo: `README.md`, `docs/specs/00..09`, `docs/processo/matriz-rastreabilidade.md`, `tests/**/*.feature`.
> Regra de precedência: README vence todas as specs; spec 00 vence as specs 01–09 em nomes e assinaturas, salvo erro dela.
> Nenhuma spec foi editada.

## 0. Resumo

| Nível | Quantidade |
|---|---|
| BLOQUEIO | 15 |
| AJUSTE | 25 |
| NOTA | 12 |

Questões ao dono: 106 nas dez specs, consolidadas em 62 itens; **14 bloqueiam a Fase 0** (seção 6).

Causa comum de quase todos os bloqueios: as specs 01–09 foram escritas sem ver a 00 e presumiram, de forma coerente entre si, um conjunto de contratos diferente do que a 00 fixou (repositórios como classes, protocolos em `app.domain.protocols`, `BudgetGate.reserve/reconcile/release`, `RetryableStepError`/`PermanentStepError`, encadeamento decidido pelo worker). Em vários pontos a forma presumida por três ou mais specs é mais rica que a da 00 (score, classificador, erros de fetch). A correção não é só renomear: é preciso decidir, contrato a contrato, se a 00 absorve a forma das trilhas ou se as trilhas reescrevem regras e cenários.

Os cinco bloqueios principais:

1. **B01 — Encadeamento do pipeline tem três donos.** Na 00 o handler devolve `StepResult.next_step`; na 07 o worker calcula `plan_next` e `StepResult` não tem `next_step`; a 02 usa `continue_pipeline`.
2. **B02 — `BudgetGate` e item sem saldo.** 00: `charge()` como gerenciador de contexto, `BudgetExceededError`, item `WAITING_BUDGET`. 03/06/07: `reserve/reconcile/release` com `Reservation`, `BudgetExhausted`, item volta a `PENDING`.
3. **B04 — Fila e repositórios.** A 07 pede `claim(job_id, allow_paid, max_attempts)` com token de posse, `complete` que cria a etapa seguinte na mesma transação e `job_items.id` inteiro; a 00 entrega funções de módulo com outras assinaturas e `id` UUID.
4. **B06/B07 — Classificador e score.** `ExtractedContact`/`ContactScoreInput` da 00 não carregam os campos de que as regras da 05 dependem (`structured_hint`, `site_registrable_domain`, `identity_basis`, validade da verificação); a 08 importa `compute_contact_score`, que não existe na 00.
5. **B14 — Contadores do job.** Seis convenções de nome incompatíveis; as consultas de métricas da 09 leriam zero sem erro.

### Limites desta auditoria

- Só leitura: nada foi executado. As contagens de tags vêm de busca textual nos `.feature`.
- Os `.feature` foram conferidos pelas tags (`@ACnn`, `@R#`) e pela reprodução deles dentro das specs, não linha a linha.
- De `docs/processo/` só a matriz de rastreabilidade foi lida. `00-comece-aqui` a `07-git-e-worktrees` não foram auditados.
- Das specs 05–09 foram lidas por inteiro as seções 4, 5, 6 (regras), 12 e "Questões ao dono"; os cenários e a seção 8 delas foram conferidos só por busca.

---

## 1. Achados

Formato: `[NÍVEL] arquivo:seção — problema — correção proposta`.

### 1.1 Bloqueios

**B01** `[BLOQUEIO] 00:§5.5 × 07:§6 R7 × 02:§12.2 × 03:R1 × 06:§6` — Quem decide a etapa seguinte. 00: o handler devolve `StepResult(outcome, next_step, counters)` e o worker aplica `resolve_next_step(proposed, options)`; `SKIPPED` também propõe `next_step` (H2). 07: `StepResult(outcome, counters)` sem `next_step`; o worker lê `CompanyPipelineState` e chama `plan_next(step, state, options)`. 02: `StepResult.continue_pipeline: bool` e `error_code`. 03, 04 e 06 devolvem `StepResult(outcome, counters)` sem `next_step`. — Vence a 00. 07 troca `plan_next`/`pipeline_state` por `result.next_step` + `resolve_next_step`; 02, 03, 04, 06 passam a devolver `next_step` conforme a tabela da 00 §5.5 em `DONE` e em `SKIPPED`. A tabela de R7 da 07 e a da 00 §5.5 precisam ser comparadas linha a linha antes de descartar uma delas (a da 07 trata `REVIEW_REQUIRED` + `llm_enabled`; conferir se a da 00 também).

**B02** `[BLOQUEIO] 00:§5.4 BudgetGate × 03:P4 × 06:§4, R15 × 07:§5, R13–R15` — 00: `charge(*, job_id, provider, operation, units=1) -> AbstractAsyncContextManager[Charge]`, `remaining(job_id)`, custo real por `report_usage`, erro `BudgetExceededError`, item vai a `WAITING_BUDGET` (terminal no job) e `park_paid_items`. 03/06/07: `reserve(...) -> Reservation`, `reconcile(reservation, billed_units, metadata)`, `release(reservation)`, erro `BudgetExhausted` (03: `BudgetExceeded`), item volta a `PENDING` com a tentativa devolvida e não é reservado enquanto o job está `PAUSED_BUDGET`. 03 ainda presume `StepOutcome.WAITING_BUDGET`, que não existe em nenhuma das outras. — Vence a 00: `charge()` e `BudgetExceededError`. 06 R15/R17 e 03 reescrevem "reserva → chamada → reconciliação" como bloco `async with`; a regra "cobrado ou não" (`billable`) da 06 vira `report_usage(units=0)` dentro do bloco. A 07 implementa `charge` sobre `reserve_budget/settle_budget/release_budget` e adota `WAITING_BUDGET`. Ponto a decidir com o dono (seção 6, D04): item sem saldo é `WAITING_BUDGET` (00) ou `PENDING` (07).

**B03** `[BLOQUEIO] 00:§5.1 erros × 04:§4 × 06:§4 × 07:§4` — 04, 06 e 07 importam `RetryableStepError`, `PermanentStepError`, `BudgetExhausted`, `TariffNotFound` de `app.domain.errors`. 00 tem `RetryableError`, `PermanentError`, `BudgetExceededError`, `TariffNotFoundError`, `ProviderTemporaryError`, `ProviderRateLimitedError`, `ProviderPermanentError`, `ProviderAuthError` em `app.core.errors`. 03 usa `RetryableProviderError`/`PermanentProviderError`. A tabela de desfechos da 07 só reconhece as classes presumidas; uma exceção de nome diferente cairia em `UNEXPECTED_ERROR` e viraria `FAILED` sem retry. — Vence a 00. Trocar os nomes em 03, 04, 06, 07; a 07 trata `AppError.retryable` e `retry_after_seconds` em vez de duas classes fixas.

**B04** `[BLOQUEIO] 00:§5.7 repositórios × 07:§4, §12.5` — 07 precisa de: `claim(job_id, *, limit, allow_paid, now, lease_seconds, max_attempts)`; `complete(item, status, error_code, next_step, next_priority, counters, now)` atômico (conclui, cria a etapa seguinte e soma contadores numa transação) com token de posse `locked_until`; `reschedule(refund_attempt=...)`; `fail_exhausted_leases`; `try_reserve` condicionado a `status = 'RUNNING'`; `job_items.id BIGINT IDENTITY` como desempate; `priority`. 00 entrega `claim_items(session, *, now, limit, lease_seconds)`, `complete_item(session, item_id: UUID, *, status, now)`, `fail_item`, `schedule_retry`, `mark_waiting_budget`, `enqueue_items`, `extend_lease`, sem `job_id`/`allow_paid`/token nem conclusão atômica com próximo item. Todas as specs 01–08 também presumem classes `XRepository`; a 00 define funções de módulo `async def f(session, ...)`. — Vence a 00 na forma (funções de módulo). Mas a 00 precisa dizer, para cada necessidade da 07, qual função a atende: rodízio entre jobs (filtro por `job_id`), exclusão de etapas pagas em job pausado, perda de posse, atomicidade conclusão + próximo item. O que faltar entra na 00 antes do congelamento; é a questão D05.

**B05** `[BLOQUEIO] 00:§5.3 FetchedPage × 03:P3, R29 × 04:§5, R18` — 00: `FetchedPage(requested_url, final_url, status: FetchStatus, http_status, content_type, text, fetched_at, retry_after_seconds)`, `FetchStatus` com 9 valores, sem `needs_js`. 03: `status_code`, `needs_js`, `error.retryable`. 04: `FetchError(code, retryable, hop, retry_after_seconds)` com `FetchErrorCode` de 21 valores. README §6.5: "página que depende de JavaScript marca o domínio como `needs_js`". Com a forma da 00, T3 (R29) não tem como saber que a página exige JavaScript, e T3 não tem como distinguir erro retentável de definitivo sem uma tabela. — 00 acrescenta `needs_js: bool` a `FetchedPage` (ou um caminho fixo `detect_needs_js(text) -> bool` da T4, usado por T3) e uma função pura `is_retryable(status: FetchStatus) -> bool`. 04 mapeia seus 21 códigos internos para os 9 `FetchStatus`; 03 troca `status_code`/`error.retryable` pelos campos da 00.

**B06** `[BLOQUEIO] 00:§5.3 ExtractedContact, ContactClassification × 04:§12.3, R24 × 05:§5, §12` — 00: `ContactClassifier.classify(ExtractedContact) -> ContactClassification(department, confidence, rule_id | None, looks_personal)`, com `ExtractedContact(type, normalized_value, page_url, page_kind, source_type, context)`. 04 e 05 (iguais entre si): `ContactCandidate(type, normalized_value, source_kind, page_kind | None, label, structured_hint, site_registrable_domain)` e `ContactClassification(department, confidence, rule_id)`. Consequências: as regras `structured` (05 R5/R6) e `local-brand` (05 R7) não têm de onde ler `structured_hint` e `site_registrable_domain`; `looks_personal` não é produzido por ninguém (05 §2 põe "decidir se é pessoa física" fora da T5, 04 R24 decide na extração, 00 Q7 atribui à T5). — Decisão do dono (D06). Recomendação: 00 acrescenta `structured_hint` e `site_registrable_domain` a `ExtractedContact` e mantém `context` (a 05 passa a chamá-lo assim no lugar de `label`); a decisão "cara de pessoa física" fica na T4 (onde a 04 já tem regra R24, lista de nomes e cobertura de 100% em `personal.py`) e `looks_personal` sai de `ContactClassification`.

**B07** `[BLOQUEIO] 00:§5.3 ContactScoreInput, §5.9 score_contact × 05:§5, R12–R21 × 08:§4, R17` — 00: `ContactScoreInput(strong_identity, institutional_publication, email_status, phone_status, department_evidenced)` e `score_contact(data) -> int`. 05: `ContactScoreInput` com 11 campos (`identity_basis: IdentityBasis`, `origin`, `has_evidence`, `suppressed`, `published_on_company_domain`, `check_status`, `check_expires_at`, `now`, `department`, `department_confidence`), `score_contact(data) -> ContactScore` e `compute_contact_score(data) -> int`. 08 importa `compute_contact_score` de `app.services.scoring` e `ContactScoreInput` de `app.domain.types`. Com os campos da 00 não se implementam R13 (degraus 30/25/20/15), R17/R18 (zero por supressão ou falta de origem) nem R12 (validade da verificação). — 00 adota os campos da 05 (pedido 05#8) em `app.domain.models`, mais `IdentityBasis`. Nome que vence: `score_contact(data) -> int` (00); a 05 expõe as parcelas por outra função (`score_breakdown`) e a 08 chama `score_contact`. A 08 ainda deve trazer a tabela que deriva `identity_basis` de `company_domains` (pedido 05#6, sem resposta em 00, 03 ou 08).

**B08** `[BLOQUEIO] 00:§5.2 value_hash, §5.4 SuppressionChecker × 01:§4 × 04:§12.6 × 06:§4, R12 × 08:§5.4, R23` — 00: `value_hash(normalized_value, pepper)` (tipo fora do hash); `is_suppressed(contact_type, normalized_value)`; `filter_suppressed(items: Sequence[tuple[ContactType, str]]) -> set[tuple[ContactType, str]]`; `add_suppression(session, *, contact_type, normalized_value, ...)`. 01, 06 e 08: `value_hash(contact_type, normalized_value)`; `is_suppressed(type, value_hash)`; `filter_suppressed(type, hashes) -> set[str]`. 04 usa `normalized_value`, como a 00. A 08 é quem implementa o verificador, e implementa a forma que a 00 não tem. — Vence a 00. 01, 06 e 08 passam o valor normalizado; o hash é calculado dentro do verificador e do repositório. 08 R25 ("o verificador nunca recebe o valor em claro") é reescrita: o valor normalizado trafega em memória e nunca é gravado nem logado.

**B09** `[BLOQUEIO] 00:§5.9 import_companies, §5.6 imports × 01:§5, R13, R18–R20 × 08:§4, R21` — (a) 00 tem só `import_companies(deps, *, stream, filename) -> ImportSummary`; 01 e 08 usam `CsvImporter.import_csv(kind, stream, filename) -> ImportResult` com `CsvFormatError`. (b) README §10 manda o CSV de decisões entrar por `POST /imports`; a 00 tem `ImportKind.REVIEW_DECISIONS` mas nenhum ponto de entrada para ele, nem `ReviewDecisionRow`, nem o caminho fixo `app.services.review.decisions.apply_review_decisions`, nem fake do aplicador. (c) `imports.rejected_report`: 00 = lista de `{line, reason}` e `finish_import` levanta `ValueError` para outras chaves; 01 = objeto `{version, file_error, rejected, warnings, counts, truncated}`; 08 = lista de `{line, reason}`. (d) 01 R13/R20 dependem de índice único `imports(kind, sha256)`; na 00 o índice não é único. — 00 acrescenta: `import_review_decisions(deps, *, stream, filename) -> ImportSummary` (T1); caminho fixo `apply_review_decisions(session, rows, *, now) -> ReviewDecisionReport` (T8) com `ReviewDecisionRow`, `ReviewDecisionReport` e `ReviewRowOutcome` em `app.domain.models`; `FakeReviewApplier`. 01 adota a lista `{line, reason}`; erro do arquivo inteiro vira `AppError` com `IMPORT_*` (questão D12). Índice único: decidir em D12; sem ele, 01 R13 precisa de `exclusive(f"import:{sha256}")`.

**B10** `[BLOQUEIO] 00:§5.2 normalize × 01:§5 cnpj.py, R2–R9 × tests/acceptance/t1/importacao_empresas.feature` — (a) 01 define `app/services/ingestion/cnpj.py` como validador próprio, duplicando `app.core.normalize`, com códigos `cnpj_invalid_format`/`cnpj_invalid_check_digit`/`cnpj_missing` contra `CNPJ_FORMAT`/`CNPJ_REPEATED`/`CNPJ_CHECK_DIGIT` da 00; o `.feature` da T1 já afirma os códigos minúsculos (linhas 38–39). (b) `00000000000000`: `cnpj_invalid_format` na 01, `CNPJ_REPEATED` na 00. (c) 00 Q6 remove `www.` do FQDN; a 01 não remove e um cenário espera `www.empresa.example`; `get_or_create_domain` da 00 gravaria outro valor. (d) `normalize_email`/`normalize_phone_e164` levantam `ValueError` em 01, 04, 08; na 00 são `normalize_email`/`normalize_phone_br` e devolvem `None`. (e) `strip_cpf` devolve `str` na 00 e tupla na 01, que tem padrões a mais (CPF mascarado, rótulo "CPF"). — Vence a 00: um validador só, em `app.core.normalize`. 01 apaga `cnpj.py`; o `reason` do relatório passa a ser o `error_code` da 00 (ou a 01 mantém um mapa explícito código → motivo, escrito na spec). `www.` segue a 00 (D10). Os padrões extras de `strip_cpf` da 01 sobem para a 00, porque T3 e T4 também leem texto de página. O `.feature` da T1 é corrigido pelo dono antes do congelamento.

**B11** `[BLOQUEIO] 00:§5.2 enums, §5.6 companies × 02:§12, R10–R13` — (a) 02 usa `RegistryStatus.UNKNOWN`, `EmailDomainKind.NONE`, `CompanyEligibility.INACTIVE`, `StepOutcome.FAILED_RETRYABLE/FAILED_PERMANENT`; a 00 tem `RegistryStatus` sem `UNKNOWN`, `EmailDomainKind` sem `NONE` (coluna nula, com `CHECK`), `Eligibility.INELIGIBLE`, `StepOutcome {DONE, SKIPPED}`. (b) 02 R12 manda o indicador de matriz do cadastro prevalecer e pede `set_is_head`; a 00 tem `CHECK is_head = (substr(cnpj, 9, 4) = '0001')` em `companies` e nenhum `set_is_head`: gravar valor divergente viola a restrição. (c) `mark_shared(fqdn, reason)` criando o domínio (02) contra `mark_shared(session, domain_id, reason, *, now)` (00). (d) `load_registry_snapshot(directory, snapshot, *, deps)` com resumo de 14 campos contra `load_registry(deps, *, directory, snapshot) -> RegistryLoadSummary` de 4 campos. — Vence a 00 em (a), (c), (d): 02 troca os valores, usa `get_or_create_domain` antes de `mark_shared`, e reduz o resumo (o detalhe vai para log e contadores). Em (b): `companies.is_head` é derivado do CNPJ e a 02 grava o indicador do cadastro só em `registry_records.is_head` (coluna que o README §9 já lista); remover de R12 a frase sobre prevalência.

**B12** `[BLOQUEIO] 00:§5.4 RateLimits, Clock × 04:§12.2 × 06:§4, R17 × 07:§5, R19–R20` — (a) 00: `RateLimits.host/provider/exclusive`; `exclusive("crawl:{domain_id}")`, `exclusive("dns:...")`, `exclusive("verify:...")` são de uso obrigatório (R21). 07 implementa `host/provider/defer_provider` e não implementa `exclusive`. 06 e 07 usam `defer_provider`, que a 00 não tem. (b) 04 pede `claim_crawl/complete_crawl/release_crawl` e a coluna `domains.crawl_lease_until`, fora do README §9; a 00 resolve com `exclusive` + `mark_crawled`. (c) `Clock.monotonic()` é usado por 04 e por 07 R20 (token bucket); o `Clock` da 00 só tem `now` e `sleep`. — 07 implementa `exclusive`. 00 acrescenta `defer_provider(name, seconds)` ao protocolo (três specs dependem dele para respeitar `Retry-After`) e `monotonic()` ao `Clock`, ou a 07 reescreve o balde sobre `now()`. 04 abandona a posse durável e usa `exclusive("crawl:{domain_id}")` com releitura de `crawled_at` (README vence: sem coluna nova); a consequência — worker que morre no meio do crawl — fica na questão D09.

**B13** `[BLOQUEIO] 00:§3.6 tariffs.toml × 03:P5 × 06:R15, §12.8 × 07:R17, §12.6 × 09:§12.7` — `operation`: 00 e 09 usam `search`, `match`, `verify`; 03 usa `web_search` e `matcher`; 06 e 07 usam `verify_email`. Tarifa do matcher: por requisição na 00 e na 07, por token de entrada e de saída na 03. Como tarifa ausente é falha fechada (`TariffNotFoundError`), toda chamada paga de T3 e T6 falharia em tempo de execução, não em teste com fake. — Vence a 00: `search`, `match`, `verify`; constantes `OPERATION_*` em `app.domain.constants` e nenhuma string literal nas trilhas. Custo do matcher: tarifa por chamada para reservar, custo real por `report_usage` (00 Q5); a 03 remove a tarifa por token de P5 (D23).

**B14** `[BLOQUEIO] 00:§5.8 contadores × 02:§12.12 × 03 × 04:R35 × 05:R10 × 06:R23 × 07:R21 × 09:§12.8, Anexo C` — 00: chave `"<prefixo>.<evento>"`, minúsculas, `^[a-z0-9_]+(\.[a-z0-9_]+)+$`, catálogo fechado (`registry.active`, `crawl.*`, `contacts.*`, `email.status.*`, `worker.*`...). 02: `registry_active`. 03: chaves sem ponto (`heuristic_dns_miss`, `needs_js`). 04: `t4.*`, com `t4.contacts_by_department.<DEPARTMENT>` em maiúsculas. 06: `t6.email.<STATUS>` em maiúsculas. 07: `items.<STEP>.<STATUS>`, `companies_seeded`, `retries`, e aceita `[a-zA-Z0-9_.]{1,80}`. 09: as consultas m04, m05, m07, m09 leem `robots_blocked`, `personal_emails_discarded`, `suppressed_skipped`, `http_429`, `timeouts`, `retries`. `coalesce(..., 0)` nas consultas esconde a chave errada: a métrica sai zero, sem erro. — Vence a 00 (regex e catálogo). A 00 publica a tabela única chave → trilha que incrementa → métrica do README §15 que a consome, e um teste de contrato que falha para chave fora do catálogo. Cada spec troca seus nomes; a 09 reescreve o Anexo C contra o catálogo.

**B15** `[BLOQUEIO] 00:§5.9 caminhos fixos T7/T8 × 07:§5 × 08:§4, §5.1` — (a) `estimate_job`: 00 = `(deps, *, import_id, max_companies, options)`; 07 e 08 = `(*, import_id, max_companies, options, reader, tariffs, settings, clock)`. (b) 08 importa `app.worker.job_state.cancel_job(jobs, job_id, clock) -> bool`; não há `cancel_job` entre os caminhos fixos da 00 (só `set_job_status` e `cancel_open_items` nos repositórios). (c) Montagem da API: 00 = `build_router(deps)` em `app/api/router.py`, com segredos validados em `Settings`; 08 = `app/api/setup.py` com `openapi_kwargs`, `install(app, settings)` e `validate_secrets`. (d) 08 usa `create_queued(...)` que levanta `DuplicateIdempotencyKey`; 00 tem `create_job(session, data, *, now) -> tuple[UUID, bool]`. — Vence a 00 em (a), (c), (d). Para (b), a 00 acrescenta o caminho fixo `app/worker/job_state.py::cancel_job(deps, job_id) -> bool` (T7), com stub. A 08 detecta "mesma chave, corpo diferente" (409) comparando o job devolvido por `create_job` quando `criado` é falso.

### 1.2 Ajustes

**A01** `[AJUSTE] 01–08:§4` — Caminhos de importação inexistentes: `app.domain.protocols` (02, 04, 05, 06, 07, 08), `app.domain.providers`/`steps`/`budget`/`limits` (03), `app.domain.contracts`/`types`/`email_providers`/`normalization` (01, 08), `app.domain.errors` (04, 06, 07), `app.core.config` (01, 03, 06, 07, 08), `app.core.cnpj`/`domains`/`privacy`/`psl` (01, 03, 06), `session_scope` (01, 08). — Trocar por `app.domain.ports`, `app.domain.models`, `app.domain.enums`, `app.core.errors`, `app.core.settings`, `app.core.normalize`, `app.core.logging` (onde vive `mask`), `Deps.session_factory`.

**A02** `[AJUSTE] 03, 04, 06` — `HostStatus` (04, 06) e `DnsStatus.RESOLVED` (03, 06) contra `DnsStatus {NOT_CHECKED, RESOLVES, NXDOMAIN, NO_ADDRESS, TEMPORARY_ERROR}` da 00. — Usar `DnsStatus.RESOLVES`; os cenários de `resolvedor_dns.feature` que citam `RESOLVED` são corrigidos.

**A03** `[AJUSTE] 01, 02, 03, 07, 08` — Enums com outro nome: `CompanyEligibility` → `Eligibility`; `DomainLinkSource` → `DomainSource`; `DomainKind` → `DomainLinkKind`; `DomainState` (07) → `CompanyDomainState`; `LineType` (08) → `PhoneLineType`; `Eligibility.ACTIVE` (03) → `ELIGIBLE`; `EvidenceKind.LOCALITY`/`DDD` (03) → `CITY_STATE`/`AREA_CODE`; `EvidenceSourceType.SITE_PAGE` (03, 04) → `PAGE_TEXT`; `EvidenceKind.CONTACT` (04) → `CONTACT_PUBLISHED`; `ContactSourceKind` (04, 05) → `EvidenceSourceType` (`JSON_LD` → `STRUCTURED_DATA`, `TEXT` → `PAGE_TEXT`; `IMPORT` não existe, ver D13).

**A04** `[AJUSTE] 01, 03, 04, 06` — `FakeClock` → `FrozenClock`. Fakes pedidos e ausentes na 00: `FakeReviewApplier`, `FakeCsvImporter`, `FakeJobEstimator`.

**A05** `[AJUSTE] 02, 03, 04, 05, 06, 07` — Handlers e fábricas como classes com argumentos nomeados (`RegistryStepHandler(clock=)`, `ContactsStepHandler(...)`, `ValidateFreeHandler(...)`, `SafeHttpFetcher`, `DnspythonResolver`, `MillionVerifierEmailVerifier`) contra os caminhos fixos da 00: `build_handler(deps)`, `build_page_fetcher(settings, *, dns, rate_limits, clock)`, `build_dns_resolver(settings)` em `app/providers/dns/factory.py`, `build_email_verifier(settings)` em `app/providers/email/factory.py`, `build_contact_classifier(settings)`. Arquivos: 06 usa `email_validation/handlers.py`, 00 fixa `free_handler.py` e `paid_handler.py`; 07 usa `app/worker/rate_limits.py`, 00 fixa `app/worker/limits.py`; 03 põe `build_search_provider(settings, *, http)` em `__init__.py`, 00 fixa `factory.py` com `(settings)`. — As classes podem existir por dentro; o ponto de entrada é o da 00.

**A06** `[AJUSTE] 03:R51–R53 × 00:§5.9, §5.11` — `run_evaluation` com modos e opções `--run/--job/--out/--baseline/--min-precision` e outro `EvalReport`, contra `evaluate_domains(deps, *, golden) -> EvalReport(total, auto_confirmed, auto_confirmed_correct, precision, coverage, review_fraction, cost_usd)` e CLI só com `--golden`. — 03 reduz ao contrato da 00 ou abre pedido para ampliar a CLI. O formato de `tests/golden/domains.csv` (09 §12.9: `cnpj,expected_domain`) não está fixado em 00 nem em 03.

**A07** `[AJUSTE] 03:R18, R27 × 04:§12.12 × 00:§5.7` — `content_hash`: `kind|url|excerpt` (00), `kind|excerpt|url` (03), `url\nexcerpt` (04). `shared_reason`: `ROOT_THRESHOLD` (03) contra `LINK_ROOT_COUNT` (00). Contagem de raízes: por domínio registrável e só `CONFIRMED` (03) contra `count_linked_roots` por `domain_id` e status diferente de `REJECTED` (00). — Vence a 00 nos três.

**A08** `[AJUSTE] 03:§4, P9` — `MatchResult.decision: DomainLinkStatus` contra `MatchDecision`; `DossierEvidence` contra `Evidence`; `MeteredCompanyMatcher`/`ReplayLlmClient` para medir tokens contra `report_usage` da 00. — Vence a 00.

**A09** `[AJUSTE] 06:§12.10 × 03:R54 × 09:R6 × 00:§5.10` — Provedor real sem chave ou sem `ALLOW_PAID_PROVIDERS=true`: 06 manda o wiring usar `FakeEmailVerifier` em silêncio; 03 levanta `ProviderNotAllowedError` na fábrica; 09 e 00 falham na subida pelo validador de `Settings`. — Vence a 00 (erro de configuração na subida). 06 corrige o pedido 10; 03 troca `ProviderNotAllowedError` por `ConfigError` e tira da fábrica o retorno do fake.

**A10** `[AJUSTE] 04:R33, §12.11 × 01:§12.8 × 08:§12.15 × 00:§5.7` — `upsert_site_contact(...)` com `SiteEvidenceDraft` (04) e `upsert(...) -> UpsertOutcome` com `SUPPRESSED` (01, 08) contra `add_evidence` + `upsert_contact -> UUID | None`. Regra de departamento em novo upsert: 04 preserva sempre; 00 troca se era `UNKNOWN` ou se a confiança nova é maior. — Vence a 00; `None` significa suprimido.

**A11** `[AJUSTE] 01, 04, 06, 07, 08` — `error_code` fora do padrão da 00 (maiúsculo, prefixo da trilha): 01 em minúsculas sem `IMPORT_`; 04 `ROBOTS_UNAVAILABLE`, `USER_AGENT_NOT_CONFIGURED` sem `CRAWL_`/`FETCH_`; 07 `STEP_TIMEOUT`, `MAX_ATTEMPTS_EXCEEDED`, `UNEXPECTED_ERROR`, `HANDLER_NOT_REGISTERED`, `INVALID_ERROR_CODE` sem `WORKER_`; 08 códigos de problema HTTP em minúsculas (`payload_too_large`, `job_not_found`) sem `API_`. — Aplicar os prefixos. Para a 08, decidir se o código do corpo de erro HTTP é o `error_code` da 00 ou um vocabulário próprio da API, e escrever isso na 00. Atenção: a 07 conta `rate_limited_429` e `timeouts` pelo sufixo `_RATE_LIMIT`/`_TIMEOUT` do código; a 06 usa `EMAIL_VERIFIER_RATE_LIMIT` (casa), mas a regra por sufixo precisa estar na 00 ou ser trocada por `ProviderRateLimitedError`.

**A12** `[AJUSTE] 06:§4, §12.5 × 00:§5.7` — 06 pede `list_for_validation(company_id)`, `get_many(keys)`, `upsert(check)`, `get_mail_state(fqdn)`, `upsert_mail_state(fqdn, ..., reset_catch_all)`, `mark_catch_all(fqdn)`. 00 tem `upsert_contact_check`, `get_contact_check` (unitário), `set_dns_result`, `set_catch_all(session, domain_id, catch_all)`, por `domain_id`. Faltam na 00: listagem de contatos da empresa para validação (próprios + de domínios `CONFIRMED`), leitura em lote de verificações, leitura do estado de MX. — Acrescentar as três leituras à 00 ou declarar que leituras são da trilha (como a 00 já faz para a 02).

**A13** `[AJUSTE] 06:R11 × 00:§5.4 R21` — 06 evita dupla cobrança com `asyncio.Lock` próprio por `value_hash`; a 00 obriga `exclusive(f"verify:{type}:{value_hash}")`. — Usar `exclusive`.

**A14** `[AJUSTE] 07:R23 × 00:§3.6 × 09:R4` — Reserva órfã vira linha de `provider_usage` com `provider="unknown"`, `operation="orphan_reservation"`; a 00 restringe `operation` a `search`/`match`/`verify`, e a conservação da 09 R4 soma por provedor. — Com `charge()` da 00 a linha de uso nasce na entrada com custo real nulo; a recuperação liquida essas linhas pelo estimado, sem linha nova. Reescrever R23 nesses termos.

**A15** `[AJUSTE] 07:R3 × 00:§5.9 worker mínimo, Q8` — Cursor de semeadura: 07 deriva de `job_items` (`last_seeded_cursor`) e ordena `(cnpj_root, is_head DESC, cnpj)`; 00 guarda `jobs.seed_cursor`/`seeded_at` e ordena por `cnpj`. — Vence a 00 (`set_seed_progress`). Ver N03 sobre a ordem.

**A16** `[AJUSTE] 07:R1, R15 × 00:§5.2` — Fim de job pausado: na 07 `PAUSED_BUDGET` é definitivo e só recebe `finished_at`; na 00 `WAITING_BUDGET` é terminal para o item, o que permite ao job concluir. As duas leituras dão respostas diferentes para `GET /jobs/{id}` (AC05, AC07). — Decidir junto com D04 e escrever o estado final do job na 00.

**A17** `[AJUSTE] 08:§12.10` — O item lista cinco divergências com a spec 01 "versão lida em 21/12" (valores de `decisao`, motivo gravado, `rule_version`, domínio compartilhado, recálculo de `domain_state`). A 01 atual já entrega texto cru e deixa validação e aplicação com a T8. — Remover o parágrafo, para o implementador não procurar um conflito que não existe mais.

**A18** `[AJUSTE] 01:§5, R12 × 00:§5.7` — `ImportResult` com `already_imported`, `counters`, `sha256` contra `ImportSummary(import_id, row_count, accepted_count, rejected_count)`; a 08 expõe `sha256`, `filename`, `rejected_report_truncated` em `ImportResponse` e precisa lê-los de `imports`. `updated_at`: 01 só altera quando algum campo muda; `upsert_company` da 00 sempre atualiza. — 08 lê a linha de `imports`; 01 R12 segue a 00 (o cenário "nenhuma empresa teve a data de atualização alterada" continua válido, porque trata de arquivo já importado, que não reprocessa).

**A19** `[AJUSTE] 00:config/free_email_domains.txt × 02:R7 × 01` — Duas listas de provedores gratuitos com conteúdo diferente (02 tem `rocketmail.com`, `zoho.com`, `tutanota.com`; 00 tem `itelefonica.com.br`, `uai.com.br`). 01 compara por igualdade; a 00 também pelo domínio registrável. — Uma lista só, no arquivo da 00, com a união; a 02 deixa de reproduzi-la.

**A20** `[AJUSTE] 02:§5, §12` — `registry load --dir` opcional (00: obrigatório); `upsert_many` devolvendo `(upserted, skipped_older)` (00: `bulk_upsert_registry_records` devolve `int`); `get_shared_flags` e `last_loaded_at` inexistentes; contadores `registry_active` (ver B14); "a etapa nunca é `SKIPPED`" contra 00 H2 (na passada paga, `REGISTRY` dá `SKIPPED`). — Seguir a 00; leituras ficam em `queries.py` da trilha.

**A21** `[AJUSTE] 09:§4, §12` — `build_providers(settings)` não existe (00: `build_deps(settings)` e `build_handlers(deps)`). `WorkerHarness.crash_after` precisa de um gancho para cancelar tarefas sem liberar posse; a 00 só tem `run_until_idle(deps, handlers, *, max_items)`. `SEARCH_PROVIDER` aceitando `serper`/`dataforseo`, as três variáveis de chave e as tarifas não estão na 00 (o validador de `Settings` recusaria os valores). — 09 usa `build_deps`; o gancho de queda entra na 00 ou a 09 simula a queda escrevendo o estado no banco (exceção já prevista em 09 §4); os provedores de comparação entram por pedido de mudança quando a Fase 2 começar.

**A22** `[AJUSTE] docs/processo/02-bdd-e-tdd.md` — Manda `scenarios("<assunto>.feature")`; com `bdd_features_base_dir` da 00 o caminho é `scenarios("<tn>/<assunto>.feature")` (00 Q4). O mesmo documento diz que `@lento` significa "exige Postgres" e também que todo teste de aceite roda no Postgres do Compose (07 Q9). — Corrigir o documento de processo.

**A23** `[AJUSTE] 00:§3 compose.yaml × README §14 × 04:§12.20` — README §14 exige "restringir a saída de rede"; a 04 declara que não consegue dentro dos seus caminhos e pede à Fase 0; nada foi localizado na 00 sobre isso. — Atribuir à Fase 0 (regra de rede do serviço `worker` no Compose) ou registrar como pendência operacional do dono antes do piloto (D14).

**A24** `[AJUSTE] 05:§5, R6 × 00` — `PageKind.OTHER` existe na 00 e não aparece na regra `page-kind` da 05 (deve cair em "não infere nada": escrever). `rule_id` é `str | None` na 00 e sempre `str` na 05. `unknown_rate` lê `t4.contacts_by_department.<DEPARTMENT>` (ver B14; no catálogo da 00 é `contacts.*`).

**A25** `[AJUSTE] tests/acceptance/t1..t8/*.feature` — Os `.feature` já estão escritos contra os nomes presumidos (códigos de rejeição minúsculos na T1, `RESOLVED` na T6, contadores `t4.*`/`t6.*`, estados do item na T7). Como `.feature` aprovado não pode ser editado pela trilha, cada correção de B01–B15 que toque vocabulário visível em cenário precisa ser aplicada aos `.feature` **antes** de eles serem marcados como aprovados.

### 1.3 Notas

**N01** `[NOTA] cobertura de R#` — Regras sem tag em `.feature`, cobertas por caso de unidade citado na própria spec: 00 R11 (`test_clock.py`); 03 R17 (`test_evidence.py`), R38 (`test_brave_adapter.py`), R43 (`test_prompt.py`), R54 (`test_factories.py`). Specs 01, 02, 04, 05, 06, 07, 08: todas as regras têm ao menos uma tag. Ver seção 5.

**N02** `[NOTA] 09:§6` — R1, R2, R8, R9, R12, R13 da 09 não têm cenário nem tag. São regras de ambiente e de processo do piloto; só R3–R7, R10, R11 são verificáveis por teste. Marcar na spec quais são "regra de processo" para o critério "R1 a R13 citadas" não ficar impossível.

**N03** `[NOTA] 00 worker mínimo × README §11` — README: semear "por raiz de CNPJ com a matriz primeiro". 00 ordena por `cnpj` crescente. Como a ordem `0001` é a menor entre as ordens de estabelecimento, as duas ordenações coincidem na prática; vale uma frase na 00 dizendo isso, e a ordem explícita da 07 `(cnpj_root, is_head DESC, cnpj)` é a mais segura.

**N04** `[NOTA] CNPJs de exemplo` — Dígitos verificadores conferidos à mão: `11222333000181`, `11222333000262`, `22333444000181` e `A1B2C3D4000193` são válidos; `22333444000180` é inválido de propósito (cenário de rejeição da T1).

**N05** `[NOTA] 03:§13` — "67 cenários das seis features" confere com a soma por arquivo (11 + 9 + 13 + 12 + 15 + 7).

**N06** `[NOTA] robots.txt` — 00 §5.4, 03 e 04 concordam: quem consulta e obedece `robots.txt` é o fetcher (T4), inclusive quando chamado pela T3. Consistente.

**N07** `[NOTA] dono de CONTACTS` — README §6 diz "T4 e T5". 00, 04 e 05 concordam: o `StepHandler` é da T4 e a T5 fornece o classificador por injeção. Falta só a confirmação do dono (D15).

**N08** `[NOTA] revisão manual T8 → T1` — 01 R18–R20 e 08 R20–R22 estão alinhadas: colunas `company_domain_id`, `decisao`, `motivo_decisao`; T1 entrega texto cru; T8 valida e aplica; apóstrofo inicial removido só de `motivo_decisao`. O que falta é a 00 registrar o contrato (B09).

**N09** `[NOTA] AC14 e AC15` — Os dois têm teste automatizado em mundo sintético e portão manual no piloto (09 Anexo A). O critério do README só é satisfeito com dados reais; o teste verde não o encerra.

**N10** `[NOTA] 07:§6` — A numeração das regras está fora de ordem no texto (R8 antes de R7; R18 entre R15 e R16). Não é erro, mas atrapalha a busca.

**N11** `[NOTA] 06:§5.6` — O mapeamento do MillionVerifier tem itens "a confirmar" (valores de `resultcode`, cobrança do resultado `error`, limites, `Retry-After`). O código não depende deles; a confirmação é do piloto com chave real.

**N12** `[NOTA] 04:R11 × 00 Q6` — 03 R11 testa `www.` + FQDN no DNS embora o FQDN canônico da 00 não tenha `www.`. Não é conflito (é tentativa de host), mas a spec deve dizer que o `www.` existe só na URL buscada e nunca em `domains.fqdn`.

---

## 2. Tabela de divergências de nomes

"Vence" é o nome a usar. "Ajustar" são as specs que mudam.

| Tema | Spec 00 | Divergente | Vence | Ajustar |
|---|---|---|---|---|
| Módulo dos protocolos | `app.domain.ports` | `app.domain.protocols` (02, 04, 05, 06, 07, 08); `app.domain.providers`, `.steps`, `.budget`, `.limits` (03); `app.domain.contracts` (01) | 00 | 01–08 |
| Módulo dos tipos | `app.domain.models` | `app.domain.types` (01, 08) | 00 | 01, 08 |
| Módulo dos erros | `app.core.errors` | `app.domain.errors` (04, 06, 07) | 00 | 04, 06, 07 |
| Configuração | `app.core.settings` | `app.core.config` (01, 03, 06, 07, 08) | 00 | 01, 03, 06, 07, 08 |
| Normalização | `app.core.normalize` | `app.domain.normalization` (01, 04, 08); `app.core.cnpj`, `app.core.domains`, `app.core.privacy` (03, 06); `app/services/ingestion/cnpj.py` (01) | 00 | 01, 03, 04, 06, 08 |
| Erro retentável | `RetryableError` | `RetryableStepError` (04, 06, 07); `RetryableProviderError` (03) | 00 | 03, 04, 06, 07 |
| Erro definitivo | `PermanentError` | `PermanentStepError` (04, 06, 07); `PermanentProviderError` (03) | 00 | 03, 04, 06, 07 |
| Sem saldo | `BudgetExceededError` | `BudgetExhausted` (06, 07); `BudgetExceeded` (03) | 00 | 03, 06, 07 |
| Tarifa ausente | `TariffNotFoundError` | `TariffNotFound` (07, 08) | 00 | 07, 08 |
| Provedor não autorizado | `ConfigError` no validador de `Settings` | `ProviderNotAllowedError` (03); troca por fake (06) | 00 | 03, 06 |
| BudgetGate | `charge(*, job_id, provider, operation, units)` (contexto) + `remaining` | `reserve`/`reconcile`/`release` + `Reservation` (03, 06, 07) | 00 | 03, 06, 07 |
| Repositório do orçamento | `reserve_budget`, `settle_budget`, `release_budget`, `record_usage`, `settle_usage` | `try_reserve`, `settle`, `settle_orphans` (07) | 00 | 07 |
| RateLimits | `host`, `provider`, `exclusive` | `host`, `provider`, `defer_provider` (06, 07) | 00 + acrescentar `defer_provider` | 00, 07 (implementar `exclusive`) |
| Clock | `now`, `sleep`; fake `FrozenClock` | `monotonic` (04, 07); `FakeClock` (01, 03, 04, 06) | 00 (decidir `monotonic`) | 01, 03, 04, 06, 07 |
| StepResult | `(outcome, next_step, counters)` | `(outcome, counters)` (03, 04, 06, 07); `continue_pipeline`, `error_code` (02) | 00 | 02, 03, 04, 06, 07 |
| StepContext | `(job_id, job_item_id, company_id, step, options, attempt)` | com `company` e `session` (02); sem `job_item_id` (06, 07) | 00 | 02 |
| StepOutcome | `DONE`, `SKIPPED` | `FAILED_RETRYABLE`, `FAILED_PERMANENT` (02); `WAITING_BUDGET` (03) | 00 | 02, 03 |
| JobItemStatus | inclui `WAITING_BUDGET` | sem `WAITING_BUDGET` (07, 08) | 00, pendente de D04 | 07, 08 |
| Elegibilidade | `Eligibility {PENDING, ELIGIBLE, INELIGIBLE, NOT_IN_REGISTRY}` | `CompanyEligibility` (01, 02, 07, 08); `INACTIVE` (02); `ACTIVE` (03); sem `NOT_IN_REGISTRY` (07, 08) | 00 | 01, 02, 03, 07, 08 |
| Estado de domínio da empresa | `CompanyDomainState` | `DomainState` (07) | 00 | 07 |
| Origem do vínculo | `DomainSource` | `DomainLinkSource` (01, 08) | 00 | 01, 08 |
| Tipo do vínculo | `DomainLinkKind` | `DomainKind` (03) | 00 | 03 |
| Situação cadastral | `RegistryStatus` sem `UNKNOWN` | com `UNKNOWN` (02) | 00 | 02 |
| Tipo de domínio de e-mail | `EmailDomainKind` sem `NONE` (nulo) | com `NONE` (02) | 00 | 02 |
| Estado de DNS | `DnsStatus.RESOLVES` | `HostStatus` (04, 06); `RESOLVED` (03, 06) | 00 | 03, 04, 06 |
| Tipo de linha | `PhoneLineType` | `LineType` (08) | 00 | 08 |
| Evidência | `EvidenceKind.CITY_STATE`, `AREA_CODE`, `CONTACT_PUBLISHED`; `EvidenceSourceType.PAGE_TEXT`, `STRUCTURED_DATA` | `LOCALITY`, `DDD`, `SITE_PAGE` (03); `CONTACT`, `SITE_PAGE` (04); `ContactSourceKind` (04, 05) | 00 | 03, 04, 05 |
| Página buscada | `FetchedPage.status: FetchStatus` (9 valores) | `status_code`, `needs_js`, `error.retryable` (03); `FetchError`/`FetchErrorCode` (04) | 00 + acrescentar `needs_js` | 00, 03, 04 |
| Decisão do matcher | `MatchResult.decision: MatchDecision` | `DomainLinkStatus` (03) | 00 | 03 |
| Evidência no dossiê | `Evidence` | `DossierEvidence` (03) | 00 | 03 |
| Contato extraído | `ExtractedContact` | `ContactCandidate` (04, 05) | 00 + campos (B06) | 00, 04, 05 |
| Score | `score_contact(ContactScoreInput) -> int` | `compute_contact_score` (05, 08); `score_contact -> ContactScore` (05) | 00 no nome; 05 nos campos (B07) | 00, 05, 08 |
| Hash de valor | `value_hash(normalized_value, pepper)` | `value_hash(contact_type, normalized_value)` (01, 06, 08) | 00 | 01, 06, 08 |
| Supressão | `is_suppressed(contact_type, normalized_value)`; `filter_suppressed(items) -> set[tuple]` | por `value_hash` (01, 06, 08) | 00 | 01, 06, 08 |
| Telefone | `normalize_phone_br -> str | None` | `normalize_phone_e164` levantando `ValueError` (01, 04, 08) | 00 | 01, 04, 08 |
| Importação | `import_companies(deps, *, stream, filename) -> ImportSummary` | `CsvImporter.import_csv(kind, ...) -> ImportResult` (01, 08) | 00 + entrada de revisão (B09) | 00, 01, 08 |
| Carga da Receita | `load_registry(deps, *, directory, snapshot)` | `load_registry_snapshot(directory, snapshot, *, deps)` (02) | 00 | 02 |
| Avaliação | `evaluate_domains(deps, *, golden)` | `run_evaluation(...)` (03) | 00 | 03 |
| Estimativa | `estimate_job(deps, *, import_id, max_companies, options)` | com `reader, tariffs, settings, clock` (07, 08) | 00 | 07, 08 |
| Operação tarifada | `search`, `match`, `verify` | `web_search`, `matcher` (03); `verify_email` (06, 07) | 00 | 03, 06, 07 |
| Motivo de compartilhado | `SharedReason.LINK_ROOT_COUNT` | `ROOT_THRESHOLD` (03) | 00 | 03 |
| Contadores do job | `prefixo.evento`, minúsculas, catálogo | `registry_active` (02); sem ponto (03); `t4.*` (04, 05); `t6.*` (06); `items.<STEP>.<STATUS>`, `companies_seeded`, `retries` (07); `robots_blocked`, `http_429`... (09) | 00 | 02, 03, 04, 05, 06, 07, 09 |
| Montagem da API | `build_router(deps)` em `app/api/router.py` | `app/api/setup.py::install` (08) | 00 | 08 |
| Montagem das dependências | `build_deps(settings)`, `build_handlers(deps)` | `build_step_handlers()` (07); `build_providers(settings)` (09); `IngestionDeps`, `RegistryLoadDeps` (01, 02) | 00 | 01, 02, 07, 09 |
| Criação de job | `create_job(...) -> (UUID, criado)` | `create_queued(...)` com `DuplicateIdempotencyKey` (08) | 00 | 08 |
| Limites do worker | `JOB_ITEM_MAX_ATTEMPTS` (constante) | `MAX_ITEM_ATTEMPTS` (ambiente, 07) | 00 | 07 |

---

## 3. Pedidos à Fase 0

Estado: **A** atendido; **AN** atendido com outro nome ou assinatura (a spec pedinte ajusta); **N** não atendido; **C** conflitante (decisão necessária); **?** não conferido nesta auditoria.

### Spec 01

| # | Pedido | Estado | Correção |
|---|---|---|---|
| 1 | Contrato do CSV de decisões, `ReviewDecisionRow`, caminho fixo `apply_review_decisions`, `FakeReviewApplier` | N | Acrescentar à 00 (B09) |
| 2 | `CsvImporter.import_csv`, `CsvFormatError`, `ImportResult` | C | 00 mantém `import_companies` e ganha `import_review_decisions` (B09) |
| 3 | Enums de importação, contato e vínculo | AN | `DomainSource`, `Eligibility` (A03) |
| 4 | `normalize_email`, `normalize_phone_e164` únicos | AN | `app.core.normalize`, devolvem `None` (B10) |
| 5 | `value_hash(type, value)`, `SuppressionChecker` | C | Assinaturas da 00 (B08) |
| 6 | `FREE_EMAIL_PROVIDERS`, `is_free_email_provider` | AN | `is_free_email_domain`; lista única (A19) |
| 7 | `registrable_domain` | A | — |
| 8 | Repositórios de importação | AN / N | Existem `create_import`, `finish_import`, `bulk_upsert_companies`, `get_or_create_domain`, `propose_link`, `upsert_contact`. Faltam: busca por `(kind, sha256)`, reprocessar, progresso parcial |
| 9 | Índice único `imports(kind, sha256)` | N | Decidir (D12) |
| 10 | Stub de `ingestion/cnpj.py`; gerador de CNPJ de teste | C / A | Validador fica em `app.core.normalize`; `tests/fixtures/cnpj.py` existe |
| 11 | CLI `import-companies --file`; wiring | AN | Chama `import_companies(deps, ...)` |
| 12 | Steps compartilhados | ? | Conferir `tests/acceptance/conftest.py` na 00 §8 |
| 13 | `Clock`, `get_logger`, `mask`, `Settings`, sessão, `db_session` | AN | `session_factory` em `Deps`; não há `session_scope` |

### Spec 02

| # | Pedido | Estado | Correção |
|---|---|---|---|
| 1 | Enums com `UNKNOWN`, `NONE`, `INACTIVE`, `FAILED_*` | C | Valores da 00 (B11) |
| 2 | `StepResult.continue_pipeline`, `error_code` | C | `next_step=None` encerra; erro por exceção (B01) |
| 3 | Lista de provedores gratuitos | AN | A19 |
| 4 | `RegistryRepository.upsert_many`, `get`, `last_loaded_at` | AN / N | `bulk_upsert_registry_records`, `get_registry_record`; `last_loaded_at` e contagem de `skipped_older` faltam |
| 5 | `set_eligibility`, `set_is_head`, leitura paginada | A / C / N | `set_is_head` contraria o `CHECK` (B11); leitura paginada é da trilha |
| 6 | `mark_shared(fqdn)`, `get_shared_flags` | AN / N | `mark_shared(domain_id)`; leitura na trilha |
| 7 | Colunas de `registry_records` | AN | `email_domain_kind` nulo em vez de `NONE` |
| 8 | `SHARED_DOMAIN_ROOT_THRESHOLD`, `REGISTRY_SNAPSHOT_DIR` | A / ? | O primeiro está no README §12; o segundo não foi localizado na 00 |
| 9 | CLI `registry load`; wiring | AN | `--dir` obrigatório; `build_handler(deps)` |
| 10 | Stub que marca toda empresa `ELIGIBLE` | ? | O stub da 00 é `PassThroughHandler`; conferir se grava elegibilidade (sem isso a exportação de ponta a ponta com stubs sai vazia) |
| 11 | Steps compartilhados | ? | — |
| 12 | Contadores `registry_active`... | AN | `registry.active`, `registry.inactive`, `registry.not_found` |

### Spec 03

| # | Pedido | Estado | Correção |
|---|---|---|---|
| P1 | Enums | AN | A02, A03 |
| P2 | `StepHandler`, `StepContext`, `StepResult`, `StepOutcome.WAITING_BUDGET` | C | B01, B02 |
| P3 | Campos de `SearchResult`, `FetchedPage`, `HostResolution`, `CandidateDossier`, `MatchResult` | C | B05, A08; `CompanyIdentity` não conferido |
| P4 | `BudgetGate.reserve/reconcile` | C | B02 |
| P5 | Tarifas `brave/web_search`, `openai/matcher` por token | C | B13 |
| P6 | `app.core.cnpj`, `app.core.domains`, `app.core.privacy.strip_cpf` | AN | `app.core.normalize` |
| P7 | Repositórios de domínio, vínculo, evidência | AN | `get_or_create_domain`, `mark_shared`, `mark_needs_js`, `propose_link`, `decide_link`, `attach_evidence`, `add_evidence`, `set_domain_state`, `mark_searched`, `recompute_company_domain_state`. Rebaixamento em massa dos vínculos de um domínio (R27): não localizado |
| P8 | Unicidade de `evidence` por `content_hash` | ? | Conferir restrição na 00 §5.6 |
| P9 | Uso de tokens do matcher | AN | `report_usage` |
| P10 | Fakes de fetcher, DNS, busca, relógio | AN / N | `FakePageFetcher` sem `needs_js` (B05); `FrozenClock` |
| P11 | Steps comuns | ? | — |
| P12 | Wiring e CLI `eval-domains` com opções | C | A05, A06; `load_blocklist()` não conferido |
| P13 | Colar 6.9 em `docs/provider-contracts.md` | N | Tarefa do dono |
| P14 | Dependência `openai`; `hypothesis` | A / ? | `openai` incluída (00 Q14) |
| P15 | Chaves `brave` e `openai` em `RateLimits` | A | `provider(name)` aceita qualquer nome; limites por provedor (07 §12.7) não localizados em `Settings` |
| P16 | Como o site e o domínio do e-mail importados chegam à T3 | A | Vínculos `CANDIDATE` de origem `INFORMED` e `IMPORT_EMAIL` criados pela T1 |

### Spec 04

| # | Pedido | Estado | Correção |
|---|---|---|---|
| 1–2 | `FetchedPage` com `error`; `FetchError`, `FetchErrorCode` | C | B05 |
| 3 | `HostResolution(HostStatus)`; `FakeDnsResolver` com respostas em sequência | AN / N | `DnsStatus`; a sequência por nome (cenário de DNS rebinding) falta no fake e é necessária para `fetcher_seguro.feature` |
| 4 | `RateLimits.host`; fake que registra concorrência máxima | A / N | Acrescentar o registro ao `FakeRateLimits` |
| 5 | `Clock.monotonic`; `FakeClock` | C | B12 |
| 6 | `is_suppressed(type, normalized_value)` | A | — |
| 7 | `StepResult`, `StepOutcome`, erros de etapa | AN | B01, B03 |
| 8 | Normalizadores, `registrable_domain`, `mask` funcionais | AN | Nomes da 00 |
| 9 | Arbitrar caminhos e `DnsStatus`/`HostStatus` | A | A 00 arbitrou: `app.domain.ports`, `DnsStatus` |
| 10 | `claim_crawl/complete_crawl/release_crawl`, `crawl_lease_until` | C | B12, D09 |
| 11 | `upsert_site_contact`, `SiteEvidenceDraft` | AN | A10 |
| 12 | `evidence.source_type`/`kind` para contato de site; `content_hash` | AN | `PAGE_TEXT`/`MAILTO`/`TEL`/`STRUCTURED_DATA` e `CONTACT_PUBLISHED`; A07 |
| 12.3 | Contrato do classificador | C | B06 |
| 13–14 | Stubs e instância única do fetcher | AN | `build_page_fetcher`; `build_deps` cria uma instância |
| 15 | Validação de `CRAWLER_USER_AGENT` | ? | — |
| 16 | Chaves `t4.*` | C | B14 |
| 17 | Bloqueio de sockets nos testes | A | `conftest.py` da 00 |
| 18 | `STEP_TIMEOUT_SECONDS` maior que o pior crawl | N | A 07 propõe 240 s com posse de 300 s; o pior caso da 04 é cerca de 3 × 6 × 15 = 270 s. Com `exclusive` no lugar da posse do crawl, basta `STEP_TIMEOUT_SECONDS` > 270 s e < `JOB_ITEM_LEASE_SECONDS`; os dois valores atuais não fecham. Ajustar (por exemplo 330 s e 420 s) |
| 19 | Registro do uso do HTTPX em `docs/provider-contracts.md` | N | Tarefa do dono |
| 20 | Restrição de saída de rede | N | A23 |

### Spec 05

| # | Pedido | Estado | Correção |
|---|---|---|---|
| 1 | Tipos do classificador; `classify` síncrono | C | B06 |
| 2 | `FakeContactClassifier` | A | Conferir padrão `UNKNOWN / 0.0` |
| 3 | `EmailCheckStatus`, `PhoneCheckStatus` | A | — |
| 4 | `contacts.rule_id` ≥ 64 caracteres; `department_confidence` com 2 casas | ? | Conferir tipos na 00 §5.6 |
| 5 | Stubs: `RuleBasedContactClassifier`, `unknown_rate`, `compute_contact_score`, `score_contact`, tipos do score | C | B07; ponto de entrada `build_contact_classifier(settings)` |
| 6 | Mapeamento determinístico de `identity_basis` a partir de `company_domains` | N | Fixar na 00 ou 03 os valores de `reasons`/`decided_by`; tabela na 08 |
| 7 | Chaves `t4.contacts_by_department.<DEPARTMENT>` | C | B14 |
| 8 | `ContactScoreInput` e `IdentityBasis` em `app/domain/` com os campos da 05 | C | B07 |

### Spec 06

| # | Pedido | Estado | Correção |
|---|---|---|---|
| 1 | Enums (`HostStatus`...) | AN | A02; `MxStatus` existe (membros não conferidos contra a 06) |
| 2 | Modelos (`MxHost`, `MxResolution`, `EmailVerificationResult` com `billable`, `ContactForValidation`, `ContactCheck`, `DomainMailState`, `Reservation`) | ? / C | `Reservation` não existe (B02); os demais não foram conferidos campo a campo |
| 3 | Erros em `app/domain/errors.py` | AN | B03 |
| 4 | Protocolos com `reserve/reconcile/release`, `defer_provider`, `is_suppressed(type, value_hash)` | C | B02, B08, B12 |
| 5 | Repositórios de contato, verificação e domínio | AN / N | A12 |
| 6 | `contact_checks.expires_at` e `domains.catch_all` anuláveis | A | `catch_all` nulo confirmado; `expires_at` não conferido |
| 7 | `DNS_TIMEOUT_SECONDS`, `DNS_LIFETIME_SECONDS`, `DNS_NAMESERVERS`, `MILLIONVERIFIER_TIMEOUT_SECONDS` | N | Não localizados na 00 |
| 8 | Tarifa `millionverifier/verify_email` | AN | Operação `verify` (B13) |
| 9 | Fakes | AN | `FakeBudgetGate` com `charge` e `denied`; `FrozenClock` |
| 10 | Stubs e wiring; fake quando não autorizado | C | A05, A09 |
| 11 | Loggers `httpx` e `httpcore` em `WARNING` | ? | Necessário: a chave do MillionVerifier vai na URL. Conferir `configure_logging` |
| 12 | Quem normaliza telefone na entrada | A | `normalize_phone_br` devolve E.164 ou `None` |
| 13 | Steps compartilhados | ? | — |
| 14 | Colar 5.6 em `docs/provider-contracts.md` | N | Tarefa do dono |

### Spec 07

| # | Pedido | Estado | Correção |
|---|---|---|---|
| — | Quem escreve o SQL da fila e do orçamento | A | A 00 escreve nos repositórios; assinaturas diferentes (B04) |
| 1 | Enums de item, elegibilidade, desfecho | AN | `WAITING_BUDGET` e `NOT_IN_REGISTRY` a mais; `Eligibility` |
| 2 | Modelos e erros (`ClaimedItem`, `SeedCursor`, `Reservation`...) | AN / C | `ClaimedItem` existe; `CompanyPipelineState`, `SeedCursor`, `SeedCompany`, `Reservation` não (B01, B02, A15) |
| 3 | Protocolos nas formas da 07 | C | B01, B02, B12 |
| 4 | Esquema de `job_items` e `jobs` | AN / C | `job_items.id` UUID e `created_at` como desempate (00) contra `BIGINT IDENTITY`; `priority` e índice de reserva não conferidos |
| 5 | Repositórios com o SQL de referência | C | B04 |
| 6 | `TariffTable.unit_cost` | AN | `Tariffs.unit_cost`/`cost`; operações da 00 |
| 7 | Limites por provedor em configuração | N | Não localizado; sem isso `provider(name)` usa o padrão de 1 por segundo |
| 8 | Dez configurações novas | AN / N | `JOB_ITEM_LEASE_SECONDS`, `SEED_PAGE_SIZE`, `JOB_ITEM_MAX_ATTEMPTS` são constantes na 00; `STEP_TIMEOUT_SECONDS`, `RETRY_*`, `SHUTDOWN_GRACE_SECONDS`, `RATE_LIMIT_MAX_HOSTS`, `WORKER_IDLE_SLEEP_SECONDS` não localizados |
| 9 | Fixture `db_committed` | ? | A 00 tem `db_engine`, `db_connection`, `session_factory`, `db_session`; conferir se alguma faz commit real |
| 10 | Wiring; `stop_grace_period` no Compose | AN / ? | `build_handlers(deps)`; `stop_grace_period` não localizado |
| 11 | Stubs `estimate_job`, `cancel_job`, `PostgresBudgetGate`, `InMemoryRateLimits`, `Worker` | AN / N | `run_until_idle`, `run_worker`, `build_budget_gate`, `build_rate_limits`, `estimate_job`; `cancel_job` falta (B15) |
| 12 | `companies.import_id` na reimportação | A | A 00 adotou "move para a importação mais recente" (D01) |
| 13 | Steps compartilhados | ? | — |

### Spec 08

| # | Pedido | Estado | Correção |
|---|---|---|---|
| 1 | `MAX_UPLOAD_BYTES`, `MAX_JSON_BODY_BYTES`, `EXPORT_PAGE_SIZE` | N | Não localizados na 00 |
| 2 | Segredos como `SecretStr` | A | — |
| 3 | `create_app` chamando `validate_secrets`, `openapi_kwargs`, `install` | C | B15 |
| 4 | Wiring de `CsvImporter`, `JobEstimator`, `SuppressionChecker`, score, `Clock` | AN | Tudo por `Deps` |
| 5 | `SuppressionChecker` por `value_hash`; `filter_suppressed` | C | B08 (o método existe, com outra assinatura) |
| 6 | `CsvImporter`, `CsvFormatError` | C | B09 |
| 7 | `JobEstimate`, `FakeJobEstimator`, criação de job idempotente | AN / N | `JobEstimate` e `create_job` existem; fake do estimador falta (a 08 pode trocar `Deps` nos testes) |
| 8 | Tipos `ReviewDecisionRow`, `ImportResult`, `RejectedRow`, `CreateJob`, `JobOptions`, `ContactScoreInput` | AN / N / C | `JobCreate`, `JobOptions`, `ImportSummary` existem; revisão falta (B09); score conflita (B07) |
| 9 | Enums; fixar nome do estado de domínio | AN | `CompanyDomainState`; `Eligibility` |
| 10 | Contrato do CSV de decisões e da fila; `apply_review_decisions` | N | B09 |
| 11 | `compute_contact_score` com stub que devolve 0 | AN | `score_contact` (B07) |
| 12 | `value_hash(type, value)`, `PepperNotConfigured`, normalizadores | C / AN | B08, B10; pepper vazio em produção é `ConfigError` na subida (00 Q11), o que torna o 503 `suppression_unavailable` da 08 R23 inalcançável em produção |
| 13 | `mask` e captura de log | A | — |
| 14 | Repositórios: `delete_by_value_hash`, `redact_excerpt`, `set_manual_decision`, `create_queued` | AN / N | `delete_contacts_by_hash`, `decide_link`, `create_job`. Faltam: apagar verificação por hash, contar referências de evidência, apagar evidência, reescrever trecho — toda a R24 (exclusão na supressão) depende deles |
| 15 | `upsert` recusando suprimido de forma atômica | A | `upsert_contact -> UUID | None` |
| 16 | `contacts.evidence_id` com `RESTRICT` | ? | Conferir a FK na 00 §5.6 |
| 17 | `company_domains.reasons` como JSONB | ? | — |
| 18 | Fakes e fixture de cliente ASGI | AN / N | A04 |

### Spec 09

| # | Pedido | Estado | Correção |
|---|---|---|---|
| 1 | `make test-integration`, `make smoke-paid`, marcadores | ? | Conferir o Makefile da 00 |
| 2 | Bloqueio de rede com exceção para o Postgres | ? | — |
| 3 | Montagem única dos provedores, erro na subida | A | Validador de `Settings` + `build_deps` |
| 4 | Worker testável; simular queda sem liberar posse | A / N | `run_until_idle`; o gancho de queda falta (A21) |
| 5 | Fakes com registro de chamadas | A | Conferir mascaramento dos argumentos |
| 6 | `serper`, `dataforseo`, chaves, tarifas | N | A21 |
| 7 | `job_items.created_at`; valores de enum; `operation` em `search`/`match`/`verify` | A | — |
| 8 | Lista única de chaves de `jobs.counters` | C | A 00 tem catálogo, com outros nomes (B14) |
| 9 | Formato de `tests/golden/domains.csv` | N | Fixar na 00 ou na 03 (A06) |
| 10 | `docs/pilot/` | N | D-menor, pode esperar |
| 11 | `tests/fixtures/f2/` | ? | — |

Total de pedidos não atendidos ou conflitantes que exigem mudança **na 00** (e não só na spec pedinte): contrato de revisão manual; entrada de importação de decisões; campos de `ExtractedContact`; campos de `ContactScoreInput` e `IdentityBasis`; `needs_js` em `FetchedPage`; `defer_provider`; `monotonic` (ou negar); `cancel_job`; funções de fila pedidas pela 07; leituras da 06; exclusões e redação de evidência da 08; `FakeDnsResolver` em sequência; `FakeRateLimits` com concorrência observada; configurações de DNS, worker e API; limites por provedor; formato da amostra rotulada; restrição de saída de rede.

---

## 4. Contratos entre trilhas

| Contrato | Lado produtor | Lado consumidor | Situação |
|---|---|---|---|
| **CSV de revisão, T8 → T1** | 08 R20: fila com 19 colunas, UTF-8, vírgula, sanitização contra fórmula; `decisao` e `motivo_decisao` vazias. 08 R21–R22: valida e aplica por `apply_review_decisions(session, rows, clock)` | 01 R18–R20: lê com ou sem BOM, vírgula ou ponto e vírgula; exige `company_domain_id` e `decisao`; entrega `ReviewDecisionRow(line, company_domain_id, decision_raw, note)`; remove um apóstrofo de `motivo_decisao` | Os dois lados concordam. **A 00 não registra o contrato**, nem os tipos, nem o caminho fixo, nem o ponto de entrada (B09). `rejected_report` em formatos diferentes entre 01 e 00/08 |
| **PageFetcher, T4 → T3** | 04: `SafeHttpFetcher.fetch` nunca levanta; devolve `FetchedPage` com `error: FetchError`; SSRF, robots, limites e ritmo por host por dentro | 03: lê `status_code`, `needs_js`, `error.retryable`, `final_url` | **Três formas** (00, 03, 04) para o mesmo tipo (B05). **Robots:** consistente — é do fetcher, nas três specs (N06). `BLOCKED_ROBOTS` existe em `FetchStatus` |
| **DnsResolver, T6 → T3 e T4** | 06: `resolve_host -> HostResolution(status: HostStatus, addresses)`, `resolve_mx -> MxResolution`; nunca levanta; devolve endereços privados (quem bloqueia é o fetcher) | 03: `DnsStatus.RESOLVED`. 04: `HostStatus`, revalida e fixa o IP | Forma igual, **nome do enum e do membro diferente** (`DnsStatus.RESOLVES` na 00) (A02). Marco 1 da T6 antes da avaliação da T3: coerente entre 03 e 06 |
| **Score, T5 → T8** | 05: `compute_contact_score(ContactScoreInput) -> int`, `score_contact -> ContactScore`, entrada com 11 campos | 08 R17: chama `compute_contact_score` uma vez por linha, com vínculo, origem, evidência, status, validade, departamento, confiança e `now` | 05 e 08 concordam no nome; **a 00 tem outra função e outra entrada** (B07). Falta em todas a tabela que deriva `identity_basis`, `has_evidence` e `published_on_company_domain` das colunas de `company_domains`, `contacts` e `evidence` (05 pede à 08; a 08 não traz) |
| **BudgetGate, T7 → T3 e T6** | 07: `PostgresBudgetGate.reserve/reconcile/release`, `Reservation`, `BudgetExhausted`, rede de segurança `release_open_for_current_item` | 03 e 06: mesma forma (03 com `BudgetExceeded`) | 03, 06 e 07 concordam entre si; **a 00 define `charge()`** (B02). Operações e tarifas divergem (B13) |
| **RateLimits, T7 → T3, T4, T6** | 07: `host`, `provider`, `defer_provider` | 04: `host`. 06: `provider`, `defer_provider`. 00 exige `exclusive` de T4 e T6 | `exclusive` sem implementador; `defer_provider` fora do protocolo (B12) |
| **Classificador, T5 → T4** | 05: `classify(ContactCandidate) -> ContactClassification(department, confidence, rule_id)`, síncrono, puro | 04: mesma forma; decide "cara de pessoa física" antes de classificar (R24) | 04 e 05 concordam; **a 00 tem `ExtractedContact` e `looks_personal`** (B06) |
| **Dono de `CONTACTS`** | 04: `StepHandler` da T4 | 05: só fornece o classificador | Consistente em 00, 04, 05 (N07) |
| **Quem classifica contatos importados** | 01: grava `UNKNOWN`, não chama classificador (§14, Q8) | 05: aceita `page_kind=None` e `source_kind=IMPORT`, "a T1 pode usar" (Q9) | **Ninguém classifica.** Com a forma da 00, `ExtractedContact` exige `page_url` e `source_type` sem valor para importação. Efeito: todo contato importado sai `UNKNOWN`, com 0 na parcela de departamento do score e peso na métrica `unknown_rate` que decide sobre LLM. Questão D13 |
| **Estimativa e cancelamento, T7 → T8** | 07: `estimate_job(*, ..., reader, tariffs, settings, clock)`; `cancel_job(jobs, job_id, clock) -> bool` | 08: importa as duas; 409 `job_not_cancellable` quando `False` em job existente | 07 e 08 concordam; **00 tem outra assinatura de `estimate_job` e não tem `cancel_job`** (B15) |
| **Supressão, T8 → T1, T4, T6** | 08: `is_suppressed(type, value_hash)`, `filter_suppressed(type, hashes)` | 01 e 06: por hash. 04: por valor normalizado | Três consumidores, duas formas; a 00 fica com a da 04 (B08) |
| **Candidatos importados, T1 → T3** | 01 R7–R8: vínculos `CANDIDATE` de origem `INFORMED` e `IMPORT_EMAIL` | 03 P16: pergunta como chegam | Atendido pela 01. Divergência só em `www.` (B10) |
| **Vínculo que dispara crawl, T3 → T4** | 03 R2: grava também vínculo `WEBSITE` quando o domínio de e-mail confirma | 04: percorre qualquer vínculo `CONFIRMED` não compartilhado, de qualquer tipo | Compatível; resta a pergunta D-menor sobre domínio de e-mail sem site |
| **Sinal de compartilhado, T2 → T3** | 02 R8–R9: `mark_shared(fqdn, REGISTRY_ROOT_COUNT)` | 03 R27: marca por raízes vinculadas, `ROOT_THRESHOLD` | Motivo e base de contagem divergem da 00 (A07) |
| **Contadores, todas → Fase 2** | Cada trilha com sua convenção | 09 Anexo C lê chaves sem prefixo | Incompatível (B14) |

---

## 5. Critérios do README §17 → cenários, e cobertura de `R#`

### 5.1 Matriz

Conferido: os quinze critérios têm cenário com tag `@ACnn` em `tests/integration/features/criterios_aceitacao.feature` (17 cenários: AC09 e AC15 têm dois). Os arquivos de trilha citados existem e têm tags das regras correspondentes. A coluna "Risco" aponta o bloqueio que pode invalidar o cenário como está escrito.

| # | Critério | Integração | Trilha | Risco |
|---|---|---|---|---|
| AC01 | Importar e reimportar 1.000 empresas sem duplicação | `AC01 importar e reimportar 1.000 empresas sem duplicação` | `t1/importacao_empresas.feature` (R12–R14) | B09 (índice único) |
| AC02 | Entradas inválidas não derrubam o lote | `AC02 entradas inválidas não derrubam o lote` | `t1/importacao_empresas.feature` (R4) | B10 (códigos de motivo) |
| AC03 | Não ativas encerram sem chamada paga | `AC03 empresa não ativa encerra sem nenhuma chamada paga` | `t2/etapa_registry.feature` (R12, R13) | B01, B11 |
| AC04 | Passada gratuita e estimativa antes da paga | `AC04 passada gratuita no lote inteiro e estimativa antes da passada paga` | `t7/estimativa.feature` (R17), `t8/api_jobs.feature` | B13, B15 |
| AC05 | Progresso e custo por job | `AC05 acompanhar progresso e custo por job` | `t7/estados_do_job.feature`, `t8/api_jobs.feature` (R8) | B14, A16 |
| AC06 | Recuperar após falha ou reinício | `AC06 recuperar o processamento após queda do worker` | `t7/fila_e_posse.feature` (R5), `t7/retomada_e_desligamento.feature` (R23) | B04, A21 |
| AC07 | Pausar chamadas pagas no orçamento | `AC07 chamadas pagas param ao atingir o orçamento` | `t7/orcamento.feature` (R13–R15) | B02 |
| AC08 | Confirmar só com evidência; nunca agregador ou compartilhado | `AC08 domínio só é confirmado com evidência válida` | `t3/confirmacao_vinculo.feature` (R19–R30), `t3/ordem_resolucao.feature`, `t2/sinal_dominio.feature` | A07 |
| AC09 | Um crawl por domínio; uma verificação por e-mail na validade | `AC09 um crawl por domínio e uma verificação por e-mail dentro da validade`; `AC09b validade vencida permite uma nova verificação` | `t4/etapa_contacts.feature` (R30–R32), `t6/verificacao_email_paga.feature` (R11, R13) | B12 |
| AC10 | Não exportar hipotéticos, suprimidos nem dados da Receita | `AC10 exportação sem hipotéticos, suprimidos nem dados da Receita` | `t8/exportacao_contatos.feature` (R13–R15), `t8/supressao.feature` (R23–R26), `t2/sinal_dominio.feature` | B08 |
| AC11 | Exibir origem, departamento, status e data | `AC11 exportação exibe origem, departamento, status e data de verificação` | `t8/exportacao_contatos.feature` (R12, R16), `t5/classificacao_contatos.feature` | B06, B07 |
| AC12 | Validar telefones sem alegar atividade | `AC12 telefone validado sem alegar atividade` | `t6/validacao_telefone.feature` (R19–R22) | — |
| AC13 | Exportar CSV e passar nos testes | `AC13 exportar CSV válido e seguro` | `t8/exportacao_contatos.feature` (R16, R18) | — |
| AC14 | Precisão de domínio ≥ 95% na amostra rotulada; cobertura à parte | `AC14 precisão de domínio medida na amostra rotulada` | `t3/avaliacao.feature` (R51–R53) | A06; portão manual P-14 |
| AC15 | Custo por contato útil medido antes de escalar | `AC15 custo por contato útil medido`; `AC15b métrica financeira sem denominador não quebra` | `integration/metricas_piloto.feature` | B14; portão manual P-15; definição de "contato útil" em aberto (D-piloto) |

Nenhum critério está sem cenário. Sete dos quinze dependem de contratos em bloqueio.

### 5.2 Regras `R#` por spec

| Spec | Regras | Sem tag em `.feature` | Coberta por |
|---|---|---|---|
| 00 | R1–R27 | R11 | `test_clock.py` |
| 01 | R1–R20 | nenhuma | — |
| 02 | R1–R16 | nenhuma | — |
| 03 | R1–R54 | R17, R38, R43, R54 | `test_evidence.py`, `test_brave_adapter.py`, `test_prompt.py`, `test_factories.py` |
| 04 | R1–R35 | nenhuma | — |
| 05 | R1–R21 | nenhuma | — |
| 06 | R1–R23 | nenhuma | — |
| 07 | R1–R24 | nenhuma | — |
| 08 | R1–R26 | nenhuma | — |
| 09 | R1–R13 | R1, R2, R8, R9, R12, R13 | Nada; são regras de processo (N02) |

---

## 6. Questões ao dono, consolidadas

106 perguntas nas dez specs, reunidas em 62. Marca: **[BLOQUEIA FASE 0]** quando a resposta muda arquivo congelado (esquema, enum, protocolo, caminho fixo, Compose); **[PODE ESPERAR]** quando a resposta provisória da spec permite começar.

### 6.1 Bloqueiam a Fase 0 (14)

| # | Questão | Origem | Recomendação |
|---|---|---|---|
| D01 | `companies.import_id` na reimportação: mover para a importação mais recente ou tabela de associação | 00 Q1, 01 Q1, 07 §12.12 | Mover para a mais recente (já adotado por 00 e 01). Sem tabela nova. Registrar o efeito: job sobre lote antigo deixa de ver a empresa |
| D02 | CNPJ importado ausente do cadastro: encerra ou segue o funil gratuito | 00 Q2, 02 Q1 | Encerrar sem custo como `NOT_IN_REGISTRY` (forma da 02), que é a leitura conservadora de AC03; a 00 §5.5 escreve `next_step=None` para esse caso. Manter `REGISTRY_LOAD_STALE` |
| D03 | Valores de `Eligibility` | 02 Q4, 07 Q2 | `PENDING`, `ELIGIBLE`, `INELIGIBLE`, `NOT_IN_REGISTRY` (00) |
| D04 | Item pago sem saldo: `WAITING_BUDGET` terminal ou `PENDING` não reservável; e o job pausado conclui ou só recebe `finished_at` | 00 Q9, 07 Q2, 07 Q4 | `WAITING_BUDGET` (00): o resíduo fica visível em `progress` sem a T8 inferir. Job pausado permanece `PAUSED_BUDGET` com `finished_at` quando o gratuito acaba (07) |
| D05 | Quem escreve o SQL da fila e do orçamento, e com que assinaturas | 07 Q1 | Fase 0 escreve, em `app/repositories/`. Antes de congelar, a 00 incorpora o que a 07 precisa e ela não tem: filtro por job, exclusão de etapas pagas, token de posse, conclusão atômica com próximo item (B04) |
| D06 | "Cara de pessoa física": T4 ou T5; e os campos do contrato do classificador | 00 Q7, 04 Q9, 05 §2 | T4 decide (já tem R24 e testes); remover `looks_personal`; acrescentar `structured_hint` e `site_registrable_domain` a `ExtractedContact` (B06) |
| D07 | Campos de `ContactScoreInput` e nome da função de score | 05 §12.8, 08 §12.11 | Campos da 05; nome `score_contact -> int` (B07) |
| D08 | Divisão da revisão manual: T1 lê, T8 valida e aplica | 01 Q5, 08 Q2 | Confirmar; a 00 ganha o caminho fixo e os tipos (B09) |
| D09 | Exclusão do crawl: coluna `crawl_lease_until` ou `exclusive` em memória | 04 Q1, 00 Q10 | `exclusive` (README §9 vence: sem coluna nova). `mark_crawled` só depois de terminar; worker que morre no meio não deixa o domínio marcado |
| D10 | `www.` faz parte do FQDN canônico | 00 Q6 | Remover (00). Corrigir cenário da T1 |
| D11 | Tarifa do matcher: por chamada ou por token | 00 Q5, 03 P5, 07 Q7, 06 Q9 | Por chamada para reservar e estimar; custo real por `report_usage`. Operações `search`/`match`/`verify` (B13) |
| D12 | Erro de arquivo inteiro e reimportação concorrente em `imports` | 01 Q6, 01 §12.9 | `rejected_report` continua lista `{line, reason}`; erro de arquivo é `AppError IMPORT_*` com `imports.status = FAILED` e uma entrada `{line: 0, reason}`. Índice único `(kind, sha256)`: aceitar (acréscimo pequeno ao README §9) |
| D13 | Catálogo de contadores do job e quem incrementa cada um | 09 Q8, 04 §12.16 | Catálogo da 00, completado com as chaves que as métricas do README §15 exigem (B14) |
| D14 | Restrição de saída de rede do worker | 04 Q10 | Fase 0, no Compose. Se não for viável no MVP, registrar como risco aceito antes do piloto |

### 6.2 Podem esperar (48)

**Pipeline e worker**

| # | Questão | Origem | Recomendação |
|---|---|---|---|
| D15 | `CONTACTS` é da T4, com classificador da T5 por injeção | 04 Q6, 05 Q8 | Confirmar (já consistente) |
| D16 | Empresa sem domínio confirmado valida contatos importados | 00 Q3 | Sim (00 e 07 concordam) |
| D17 | Matriz primeiro é ordem, não barreira | 07 Q3 | Aceitar; `DOMAIN_PAID` reconsulta a herança antes de buscar (03 R31 já faz) |
| D18 | Reserva órfã conta como gasto | 07 Q5 | Sim, conservador |
| D19 | `max_companies` conta empresas semeadas, inclusive inativas | 07 Q6 | Sim |
| D20 | Falha definitiva encerra a cadeia da empresa no job | 07 Q8 | Aceitar no MVP; medir no piloto |
| D21 | Mesma empresa em dois jobs ativos | 07 Q10 | Aceitar; idempotência cobre |
| D22 | Colunas extras do worker (`seed_cursor`, `created_at`...) e tempo de fila | 00 Q8, 09 Q9 | Aceitar as da 00; tempo de início do item fica aproximado |
| D23 | Estimativa de IA por teto | 07 Q7 | Aceitar |

**Receita e domínio**

| # | Questão | Origem | Recomendação |
|---|---|---|---|
| D24 | Empresa só com CNPJ fica sem nome (T2 não lê razão social) | 02 Q2 | Decidir antes do piloto: sem nome não há heurística nem busca. Recomendo autorizar a leitura do nome empresarial, com remoção de CPF |
| D25 | Quais linhas gravar em `registry_records`; sem FK | 00 Q17 | Só CNPJs importados; contagem de raízes sobre o snapshot inteiro |
| D26 | Layout oficial incompleto; arquivos extraídos | 02 Q3, 02 Q7 | Confirmar na primeira carga real; exigir extraídos |
| D27 | Dois critérios de "compartilhado" com o mesmo limiar; marcação nunca desfeita | 02 Q5 | Confirmar |
| D28 | Contagem por domínio literal, não registrável | 02 Q6 | Aceitar no MVP |
| D29 | Busca por empresa ou por raiz | 03 Q1 | Por raiz (um estabelecimento), herdando inclusive `NOT_FOUND`: corta custo sem perder precisão |
| D30 | Empresa em revisão recebe busca | 03 Q2 | Não (como na 03) |
| D31 | Corroboração por endereço e DDD por UF | 03 Q3, Q4 | Sem endereço; DDD aceito como sinal fraco, medir na amostra |
| D32 | Herança por raiz vale para qualquer `CONFIRMED` | 03 Q5 | Sim, exceto confirmado só pelo LLM até o piloto medir |
| D33 | Site informado ilegível; site informado em rede social | 03 Q6, Q7 | `CANDIDATE` e segue; rede social `REJECTED` |
| D34 | `REJECTED` do LLM sem portão | 03 Q8 | Aceitar |
| D35 | Salvaguardas fora do README (`MAX_DISTINCT_ROOTS_ON_SITE`, detecção de instrução) | 03 Q10 | Aceitar |
| D36 | Vínculo `WEBSITE` derivado de e-mail; domínio de e-mail sem site | 03 Q11, 04 Q8 | Aceitar as duas |
| D37 | Quem cria os candidatos de site e e-mail importados | 01 Q2 | T1 |
| D38 | `MatchDecision` com três valores | 00 Q16 | Aceitar |

**Importação**

| # | Questão | Origem | Recomendação |
|---|---|---|---|
| D39 | CNPJ sem zeros à esquerda | 00 Q15, 01 Q4 | Rejeitar; contar no piloto |
| D40 | E-mail importado com cara de pessoa física | 01 Q3 | Aplicar o mesmo filtro da T4 na importação; é a leitura mais segura do README §4 |
| D41 | Onde fica o validador de CNPJ | 01 Q7 | `app.core.normalize` (já decidido pela 00) |
| D42 | Contato importado é classificado | 01 Q8, 05 Q9 | No MVP fica `UNKNOWN`; descontar da `unknown_rate` os de origem `IMPORT` |
| D43 | Upload síncrono limitado a 10 MiB | 08 Q12 | Aceitar |

**Crawler e extração**

| # | Questão | Origem | Recomendação |
|---|---|---|---|
| D44 | `CRAWLER_USER_AGENT` real | 04 Q2 | Dono define antes do piloto |
| D45 | Entidades HTML não são ofuscação; rodapé lido com a home; "termos" como responsabilidade operacional | 04 Q3, Q4, Q5 | Aceitar as três |
| D46 | 3 redirecionamentos; só portas 80 e 443 | 04 Q7 | Aceitar |

**Classificação e score**

| # | Questão | Origem | Recomendação |
|---|---|---|---|
| D47 | Degraus internos das parcelas, teto de 25, importado com 0 de publicação, telefone até 90, `GENERAL` vale 8 | 05 Q1–Q5 | Aceitar como `score-v1`; recalibrar no piloto |
| D48 | Departamentos que faltam (`marketing`, `imprensa`...) | 05 Q6 | Manter `UNKNOWN` (README vence); reportar à parte na métrica |
| D49 | `suporte` como `TECHNOLOGY`; `admin` como `ADMIN` | 05 Q7 | Seguir o README |

**Validação**

| # | Questão | Origem | Recomendação |
|---|---|---|---|
| D50 | Null MX e domínio sem MX: `DOMAIN_INVALID` | 06 Q1 | Aceitar |
| D51 | Estado após a fase gratuita: `NOT_CHECKED` com `stage` no metadado | 06 Q2 | Aceitar |
| D52 | Supressão checada antes de qualquer verificação | 06 Q3 | Aceitar |
| D53 | Linha em `domains` para domínio só de e-mail; validade do catch-all | 06 Q4, Q5 | Aceitar; o crawl só olha vínculos `CONFIRMED` |
| D54 | Telefone estrangeiro `UNKNOWN`; sem DDD `INVALID`; `4004`/`0300` válidos | 06 Q6, Q7 | Aceitar |
| D55 | Itens do MillionVerifier a confirmar; cobrança de falha na Brave | 06 Q8, 03 Q9 | Fumaça paga antes do piloto |

**API, exportação, supressão**

| # | Questão | Origem | Recomendação |
|---|---|---|---|
| D56 | `/health` sem chave | 08 Q1 | Aceitar |
| D57 | Domínio compartilhado: confirmação manual também é recusada | 08 Q3 | Liberar confirmação manual (o humano é a saída prevista pelo README); manter fora da exportação só os não confirmados |
| D58 | Exportar só empresas elegíveis; excluir inválidos por padrão | 08 Q4, Q5 | Aceitar as duas |
| D59 | Separador, BOM e apóstrofo no CSV | 08 Q6, Q7 | Vírgula sem BOM no MVP; opção de formato para planilha depois do piloto |
| D60 | Escopo e motivos de supressão; trilha de auditoria da exclusão | 08 Q8, Q9, Q11 | Aceitar o escopo; motivos e auditoria com a avaliação jurídica |
| D61 | Pepper: constante em desenvolvimento, imutável em produção | 00 Q11, 08 Q10 | Aceitar; incluir no backup de segredos |

**Processo, ambiente e piloto**

| # | Questão | Origem | Recomendação |
|---|---|---|---|
| D62 | Pastas fora do README (`tests/acceptance`, `docs/pedidos`, `docs/pilot`); `scenarios()`; Postgres de teste e `make test`; dependências extras; cobertura por trilha; provedor real sem autorização falha na subida; limiares e portões do piloto; "contato útil"; denominador do custo por domínio; intervalo da precisão com amostra pequena; custo e autoria da comparação de busca; rotulagem extra; piloto antes da avaliação jurídica | 00 Q4, Q12, Q13, Q14, Q18; 07 Q9; 09 Q1–Q7, Q10–Q12 | Aceitar as respostas provisórias da 00. As do piloto (09 Q1–Q5, Q7, Q11) precisam de resposta antes da Fase 2, não da Fase 0; a mais sensível é 09 Q11 (rodar o piloto sem a avaliação jurídica) |

---

## 7. Ordem sugerida de correção

1. Dono responde D01–D14.
2. Spec 00 recebe os acréscimos listados ao fim da seção 3 e a tabela única de contadores.
3. Specs 01–09 trocam nomes conforme a seção 2 e reescrevem as regras afetadas por B01, B02, B05–B08.
4. `.feature` corrigidos (A25) e só então aprovados.
5. `docs/processo/02-bdd-e-tdd.md` corrigido (A22).
6. Nova passada desta auditoria só sobre as seções 4, 5 e 12 de cada spec.
