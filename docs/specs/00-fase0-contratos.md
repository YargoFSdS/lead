# 00 — Fase 0: contratos e esqueleto (F0)

> Dono: Fase 0 (um agente, revisão humana linha a linha). Lê: README inteiro, `CLAUDE.md`, `docs/processo/02-bdd-e-tdd.md`.
> Status: **aprovada** pelo dono em 2026-12-21 (reconciliada com a auditoria e os ADRs 0003, 0004 e 0005). Vira congelada quando a Fase 0 for para a `main`.

Esta spec é lida por dois públicos:

- **O agente da Fase 0**, que implementa tudo o que está aqui.
- **Os agentes das trilhas T1..T8**, que implementam *contra* o que está aqui e não podem editar nada do que a Fase 0 cria (§12). Para eles, as seções 5, 9 e 12 são as que importam.

Convenções deste documento: "DEVE" é obrigação verificada em revisão; todo nome de módulo, símbolo, coluna, tipo e código de erro é **literal** (copie, não traduza, não renomeie). Onde havia escolha, a spec escolheu; as escolhas que o README não cobria estão em §15 (Questões ao dono) e valem até o dono mudar.

## Registro de mudanças 2026-12-21

Origem: `docs/auditoria/2026-12-21-auditoria-specs.md` (bloqueios `B`, ajustes `A`, notas `N`) e `docs/adr/0003-decisoes-fase0.md` (decisões `D01`–`D14`, todas aceitas). Regra aplicada: esta spec vence na forma e nos nomes e incorpora o que as trilhas precisam. Onde a coluna "Resolução" diz "sem mudança", o texto desta spec já era o vencedor e a spec da trilha é que se ajusta.

| Item | Resolução nesta spec | Onde |
|---|---|---|
| B01 | Encadeamento continua sendo do handler (`StepResult.next_step`) + `resolve_next_step`. Tabela da 07 (R7) comparada linha a linha; diferença residual documentada. Job cancelado não gera etapa seguinte | §5.4.10, §5.5 |
| B02, D04, A16 | `charge()` e `BudgetExceededError` mantidos. Item sem saldo = `WAITING_BUDGET` (terminal). Job pausado fica `PAUSED_BUDGET` e recebe `finished_at` quando o trabalho gratuito acaba (`mark_job_finished`). Reserva só em job `RUNNING`. Etapa paga criada em job pausado já nasce `WAITING_BUDGET`. Corrigido o cálculo do custo real com `report_usage(units=0)` | §5.2, §5.4.8, §5.4.10, §5.7 (`jobs.py`, `job_items.py`) |
| B03, A11 | Nomes de erro mantidos. Acrescentados `ProviderTimeoutError`, os códigos `WORKER_*` e a regra de contagem de 429 e timeouts por classe (não por sufixo). O código do corpo de erro HTTP é o `error_code` desta spec | §5.1.3 |
| B04, D05 | Repositórios continuam funções de módulo. Fila reescrita: `claim_items` com `job_id`, `allow_paid` e `max_attempts`; token de posse (`ClaimedItem.locked_until`); `complete_item` atômico (conclui, soma contadores, cria a etapa seguinte); `schedule_retry(refund_attempt=...)`; `fail_exhausted_leases`; `job_items.seq` como desempate; leituras de fila e semeadura | §5.6 (`job_items`), §5.7 |
| B05 | `FetchedPage.needs_js`; função pura `is_retryable(status, http_status)` | §5.4.1, §5.4.6 |
| B06, D06 | `ExtractedContact` ganha `structured_hint` e `site_registrable_domain`; `page_kind` aceita nulo; `looks_personal` removido. "Cara de pessoa física" é decidida pela T4 antes de classificar | §5.4.1, §5.4.7, §5.8 |
| B07, D07 | `ContactScoreInput` com os campos da spec 05; enum `IdentityBasis`; `score_contact(data) -> int`; tabela que deriva `identity_basis` | §5.2, §5.4.1, §5.4.11, §5.9 |
| B08 | Sem mudança de assinatura (`value_hash(normalized_value, pepper)`; supressão por valor normalizado). `add_suppression` passa a fazer a exclusão completa (contato, verificação, evidência ou redação do trecho) | §5.1.5, §5.4.7, §5.7 (`suppression.py`) |
| B09, D08, D12 | `import_review_decisions` (T1); caminho fixo `apply_review_decisions` (T8); `ReviewDecisionRow`, `ReviewRowOutcome`, `ReviewDecisionReport`; protocolo `ReviewApplier` e `FakeReviewApplier`; `rejected_report` continua lista `{line, reason}`, com `line = 0` para erro do arquivo inteiro; índice único `imports(kind, sha256)`; `create_import` idempotente, `reopen_import` | §5.4.1, §5.4.2, §5.6 (`imports`), §5.7 (`imports.py`), §5.8, §5.9 |
| B10, D10 | Um validador de CNPJ só (`app.core.normalize`). `strip_cpf` ganha os padrões da spec 01 (CPF mascarado, rótulo `CPF`) e `contains_cpf`. `www.` fora do FQDN canônico (já era) | §5.1.6, §7.3 |
| B11, D02, D03 | Enums sem `UNKNOWN`/`NONE`/`INACTIVE`. `companies.is_head` é sempre derivado do CNPJ; o indicador do cadastro fica só em `registry_records.is_head`. `NOT_IN_REGISTRY` encerra sem custo (`next_step=None`) | §5.2, §5.5, §5.6 (`companies`) |
| B12, D09 | `RateLimits.defer_provider`; `Clock.monotonic`; exclusão do crawl por `exclusive("crawl:{domain_id}")`, sem coluna nova | §5.1.2, §5.4.2, §5.4.9, §5.8 |
| B13, D11 | Sem mudança: operações `search`, `match`, `verify`; tarifa do matcher por chamada, custo real por `report_usage` | §3.6, §5.3 |
| B14, D13 | Catálogo **fechado** de contadores, com quem incrementa e a métrica do README §15 que consome; `app/domain/counters.py` valida; chave fora do catálogo é erro | §5.3.1, §10 |
| B15 | `estimate_job(deps, ...)` mantido; caminho fixo novo `app/worker/job_state.py::cancel_job(deps, job_id) -> bool` | §5.9 |
| D01 | Reimportação move `companies.import_id` para a importação mais recente; efeito registrado | §5.6 (`companies`), §5.7 |
| D14, A23 | Regra de rede do serviço `worker` no Compose (rede interna para o banco, rede de saída própria, sem portas publicadas) e filtro de destino no host; resíduo registrado como risco a aceitar antes do piloto | §3.3, §11 |
| A01–A05, A08 | Sem mudança (nomes desta spec vencem). Negados `FakeCsvImporter` e `FakeJobEstimator`, com alternativa | §5.8 |
| A06 | Formato de `tests/golden/domains.csv` fixado | §5.10 |
| A07, A10 | Sem mudança (`content_hash`, `LINK_ROOT_COUNT`, `count_linked_roots`, `upsert_contact`) | §5.6, §5.7 |
| A09 | Sem mudança (provedor real sem chave ou sem permissão falha na subida) | §5.1.1, §5.10 |
| A12 | Leituras acrescentadas: `list_contacts_for_validation`, `get_contact_checks`; estado de MX lido de `DomainRow` | §5.7 |
| A13 | Sem mudança (`exclusive("verify:...")` obrigatório) | §5.4.9 |
| A14 | Reserva órfã: `settle_orphan_reservations` liquida pelo estimado as linhas de `provider_usage` sem custo real; nenhuma linha nova | §5.7 (`jobs.py`) |
| A15, N03 | Cursor em `jobs.seed_cursor`; ordem de semeadura explícita `(cnpj_root, is_head DESC, cnpj)` | §5.7 (`companies.py`), §5.9 |
| A18 | `ImportSummary.already_imported`; `sha256` e `filename` lidos de `imports` | §5.4.1 |
| A19 | Lista única de provedores gratuitos, com a união das duas | §3.6 |
| A20 | Sem mudança (`--dir` obrigatório; `bulk_upsert_registry_records -> int`; leituras na trilha) | §5.7, §5.10 |
| A21 | `build_deps` mantido; queda de worker simulada pela spec 09 escrevendo o estado no banco; provedores de comparação entram por pedido na Fase 2 | §14 |
| A24 | `rule_id: str | None` mantido; `PageKind.OTHER` não infere nada (texto na spec 05) | §5.4.7 |
| Pedidos (auditoria §3) | Limites de worker, DNS e API como constantes; limites por provedor; `STEP_TIMEOUT_SECONDS = 330` e posse de 420 s; `FakeDnsResolver` em sequência; `FakeRateLimits` com concorrência observada; `httpx`/`httpcore` em `WARNING`; stub de `REGISTRY` marca `ELIGIBLE`; `stop_grace_period` | §3.3, §5.1.4, §5.3, §5.8, §5.9 |
| N12 | `www.` existe só na URL buscada, nunca em `domains.fqdn` | §5.1.6 |

Fora do alcance deste arquivo (ficam com o orquestrador): A22 (`docs/processo/02-bdd-e-tdd.md`), A17 e A25 (specs e `.feature` das trilhas), N02, N10, N11. Os acréscimos ao README §9 estão no fim desta spec.

- **2026-12-21 (pós-reconciliação):** `decide_link` (R26) ganhou a exceção da zona cinzenta — LLM pode decidir sobre vínculo `REVIEW_REQUIRED` decidido por `RULE`. Sem isso o matcher da T3 não grava nada (spec 03 P1/Q12). Os dois cenários correspondentes **já estão** em `repositorios.feature` @R26 ("IA decide sobre vínculo em revisão decidido por regra" e "IA não sobrescreve vínculo confirmado ou rejeitado por regra") e o enunciado de R26 (§6) cita a exceção (N3).

### Rodada "verificação" (2026-12-21)

Origem: `docs/auditoria/2026-12-21-verificacao.md` (ajustes `V`, notas `N`, as três regras da spec 07) e `docs/adr/0004-ressalvas-verificacao.md` (V04, V05, 07 Q8 e 07 Q9, todas aceitas). Todo cenário novo desta rodada leva o comentário `# novo 2026-12-21` na linha acima da tag.

| Item | Resolução nesta spec | Onde |
|---|---|---|
| Regra da 07: job `PAUSED_BUDGET` com `seeded_at` nulo (07 Q9) | Continua sendo semeado; só etapas gratuitas rodam; recebe `finished_at` pela condição de fim única (abaixo). O worker mínimo passa a semear job `RUNNING` ou `PAUSED_BUDGET` com `seeded_at` nulo. Regra nova R32; cenário novo | §5.2, §5.4.8, §5.9, §6, §7.1 |
| Regra da 07: depois de `schedule_retry` | Vai para **dentro** de `schedule_retry` (V07): item de job que não está `RUNNING` nem `PAUSED_BUDGET` termina `CANCELLED`; item pago de job `PAUSED_BUDGET` termina `WAITING_BUDGET`. O executor não faz mais nada depois da chamada. Regra nova R33; um esquema de cenário novo, com cinco exemplos | §5.4.8, §5.4.10, §5.7 (`job_items.py`), §7.5 |
| Regra da 07: `DOMAIN_PAID` em `WAITING_BUDGET` (07 Q8) | Não gera etapa posterior naquele job. Consequência explícita: os contatos importados da empresa **não** são validados nele (nem `VALIDATE_FREE`); ficam para o job seguinte | §5.2, §5.4.8, §5.4.10, §15 (Q3) |
| V06 | `park_paid_items` e `cancel_open_items` tratam também item `RUNNING` com `locked_until < now`; aceitam `job_id=None` (varredura de todos os jobs `PAUSED_BUDGET` / `CANCELLED`), chamada pelo worker a cada ciclo. **Condição de fim do job única**, escrita como frase citável em §5.2 e repetida em §5.9 e R32. `has_open_free_items` deixa de ser a condição de fim. Seis cenários novos (dois em `pipeline_stubs.feature`, quatro em `repositorios.feature`) | §5.2, §5.7 (`job_items.py`), §5.9, §7.1, §7.5 |
| V07 | Regra pós-retry dentro de `schedule_retry`; `schedule_retry` e `complete_item` leem o job com `SELECT … FOR SHARE` antes de gravar o item, o que serializa com `set_job_status` (cancelamento e pausa). A corrida em si é coberta por teste `[db]` em §8, não por cenário | §5.7 (`job_items.py`), §8 |
| V04 | Sem mudança de regra: defeito de cabeçalho grava `imports.status = FAILED` com `rejected_report = [{"line": 0, "reason": "IMPORT_…"}]` (ADR-0003 D12, confirmado pelo ADR-0004). A spec 01 se alinha a esta | §5.6 (`imports`) |
| V05 | Cancelar job já `CANCELLED` → HTTP 200 (idempotente); 409 só para `COMPLETED`, `COMPLETED_WITH_ERRORS` e `FAILED`. `cancel_job` continua devolvendo `False` nesses casos; quem escolhe o código é a T8, lendo o job | §5.9 |
| V12 | `decide_link`: decisão por `RULE` não tira de `CONFIRMED` um vínculo confirmado por `LLM` sem **evidência nova** (definição verificável em §5.7). Invariante novo R34: empresa `CONFIRMED` sempre tem vínculo `CONFIRMED`; `decide_link` recalcula o estado da empresa com `force=True` quando tira um vínculo de `CONFIRMED`; `recompute_company_domain_state(force=True)` ganhou a linha "nenhum vínculo confirmado nem em revisão" (a tabela da spec 08 R21). Cinco cenários novos | §5.7 (`company_domains.py`, `companies.py`), §6, §7.5 |
| N3 | Enunciado de R26 cita a exceção da zona cinzenta e a guarda de V12; a nota da pós-reconciliação acima foi corrigida (os cenários já existiam) | §6 |
| N7 (parte de `f0`) | Cenários novos desta rodada marcados com `# novo 2026-12-21`. Três steps passam a ser compartilhados (§9.2): `o item {step} da empresa "{nome}" foi reservado com posse de {n:d} segundos`, `o job tem data de término`, `o job não tem data de término` | §7, §9.2 |

Fora do alcance deste arquivo (ficam com o orquestrador): V01–V03, V08–V11, V13, N1, N2, N4–N6 (specs 03, 04, 05, 07, 08 e 09 e os `.feature` das trilhas). A spec 07 R15/R16 cita a frase da condição de fim de §5.2 literalmente e passa a chamar as duas varreduras a cada ciclo.

### Rodada "ADR-0005" (2026-12-21)

Origem: `docs/adr/0005-remocao-travas-privacidade.md` (decisão do dono; vale acima das rodadas anteriores onde houver conflito, em especial sobre a linha "B06, D06" acima). Todo cenário novo ou alterado desta rodada leva o comentário `# novo 2026-12-21 ADR-0005` na linha acima da tag.

| Item | Resolução nesta spec | Onde |
|---|---|---|
| Trava 1 (contato do cadastro) | `ContactOrigin` ganha `REGISTRY`: contato da empresa vindo do cadastro da Receita (`company_id` preenchido, sem evidência). `upsert_contact` aceita a origem; `CHECK origin_owner` passa a `(origin IN ('IMPORT','REGISTRY')) = (company_id IS NOT NULL)`. `registry_records` deixa de ser o único lugar do e-mail cadastrado: continua guardando só o domínio (sinal para a T3) e a carga da T2 grava o e-mail e os telefones 1 e 2 em `contacts`, pelo repositório. Nenhuma coluna nova em `registry_records` | §5.2, §5.6 (`registry_records`, `contacts`), §5.7 (`types.py`, `contacts.py`, `registry.py`) |
| Travas 2 e 3 (pessoa física, ofuscação) | Colunas `contacts.looks_personal` e `contacts.deobfuscated` (`BOOLEAN NOT NULL DEFAULT false`) na migração `0001`, no modelo ORM, em `ExtractedContact` e em `ContactUpsert`; regra de conflito no upsert. E-mail com cara de pessoa física **é** classificado e gravado, marcado. A heurística continua na T4 (spec 04, R24): **não** foi promovida a `app.core`; T1 e T2 gravam `looks_personal = false` (não avaliado) — ver Q19 | §5.4.1, §5.4.7, §5.6 (`contacts`), §5.7 |
| Trava 4 (exportação) | Nada muda nos contratos da Fase 0 além da origem e das duas marcações (as colunas da exportação são da spec 08). `identity_basis` ganha a linha da origem `REGISTRY` (= `IMPORTED`, provisório, alinhado à spec 08). `ContactScoreInput` ganha `looks_personal` e `deobfuscated`, opcionais com padrão `False`, para a spec 05 poder pontuar por eles. Mesmo valor como `REGISTRY` (empresa) e `SITE` (domínio) são duas linhas em `contacts`; a spec 08 exporta uma vez, pela linha `SITE` | §5.4.11 |
| Contadores | Saem `contacts.personal_discarded` e `contacts.obfuscated_skipped`. Entram `contacts.personal`, `contacts.deobfuscated`, `registry.contacts_email` e `registry.contacts_phone` | §10 |
| Mantido | Supressão para **qualquer** origem (`upsert_contact` recusa valor suprimido; `add_suppression` apaga contato de qualquer origem); máscara de e-mail, telefone e CPF em log; `strip_cpf`; quadro societário não lido; nenhum endereço gerado por adivinhação | §5.1.4, §5.1.6, §5.7, §11 |
| Cenários | Novos em `repositorios.feature` (quatro, `@R16`/`@R17`) e um exemplo novo em `migracao.feature` (`@R15`). `privacidade_logs.feature` sem mudança (a máscara continua). Step compartilhado novo: `o contato "{valor}" do cadastro para a empresa "{nome}"`. Testes unitários ajustados (`test_models.py`, `test_counters.py`, `test_repositories_extra.py`) | §7.4, §7.5, §8, §9.2 |
| README §9 | Colunas e frases novas listadas em "Acréscimos propostos ao README §9" | fim desta spec |

Fora do alcance deste arquivo (ficam com o orquestrador): specs 04, 05, 06, 08 e 09 e seus `.feature` (desofuscação e marcação na T4; score por origem na T5; colunas `origin`, `looks_personal` e `deobfuscated` na exportação da T8).

- **2026-12-21 (rodada "ADR-0006", ajustes encontrados na execução da Fase 0):** origem `docs/adr/0006-ajustes-da-fase0-na-execucao.md` (decisão do dono). Errata E1–E4: sem `filterwarnings` do pytest-socket, `extend-exclude` com `*.md`, `.python-version`, guarda de rede complementar em `tests/conftest.py` (§3, §3.1, §4, §9.1, §11). D1–D2: `Charge.report` soma entre chamadas, recusa depois da liquidação e valida `metadata` (§5.1.8, §5.4.8, §8). D3–D4: regras de saída atômicas com `INPUT` e IPv6, redes `db_api` e `db_worker`; os segredos por serviço foram desfeitos por P1 = B (`api` e `worker` com `env_file: .env`) (§3.3, §11). D5: `CONFIG_WEAK_SECRET` (§5.1.1, §6, §8, §10, §15). D6: `normalize_fqdn` remove todos os `www.` do início (§5.1.6, §8). D7: `Dockerfile` e `.dockerignore` (§3.4). Todo trecho alterado leva a marca `(ADR-0006)`. Nenhum `.feature` foi alterado nesta rodada; os cenários sugeridos estão no ADR.
- **2026-12-21 (ADR-0006, alinhamento à revisão do núcleo):** spec alinhada ao código corrigido (fonte da verdade: o código commitado). §11: `api` e `worker` com o `.env` inteiro, isolamento só de rede (P1 = B). §5.1.1 e §10: `CONFIG_INVALID_VALUE`, `hide_input_in_errors`, `get_settings` relança só códigos, pepper igual a `DEV_PEPPER`, `.strip()`, `allow_inf_nan=False`. §5.1.2: `FrozenClock` normaliza para UTC, `sleep` negativo levanta antes de registrar. §5.1.4: padrões extras de log, máscara na linha final, fallback `"redacted": true`, erro de formatação não sobe, nomes de campo em minúsculas. §5.1.7: tarifa zero só para `fake`, `on` datetime dá `TypeError`. §5.1.8: nomes das constantes e `MetadataValue`. §8: casos novos. Pendente: §9.1 (guarda de banco e de rede da conftest e teste de paridade de esquema), à espera do commit da guarda. Nenhum `.feature` foi alterado.
- **2026-12-21 (rodada "ADR-0007", vínculos: concorrência e autoridade):** origem `docs/adr/0007-vinculos-concorrencia-e-autoridade.md` (decisão do dono, a partir da revisão adversarial dos repositórios). D1–D3: ordem de travas em `decide_link`, `recompute_company_domain_state` e `mark_shared`; em domínio compartilhado só `HUMAN` confirma; o LLM não cria vínculo e só decide na zona cinzenta sem `DOMAIN_SHARED` ou sobre decisão própria (§5.7). D4: `attach_evidence` confere domínio e empresa (§5.7). D5: evidência nova por sequência — colunas `company_domain_evidence.seq` e `company_domains.evidence_seq_at_decision`, `add_evidence(..., now=)` recusa `captured_at` futuro; **substitui a definição por `captured_at > checked_at` da rodada "verificação" (V12)** (§5.6, §5.7). D6: `hide_parameters=True` e recusa de `\x00` (§5.7, §10; vale sobre o texto de §5.1.9). D7: formato fechado de `reasons` (§5.6, §5.7, §10). D8: separador `\x1f` no `content_hash` (§5.6). D9: fusão de evidência na redação por supressão (§5.7). D10: `finished_at` guarda a primeira data (§5.6, §5.7). Testes `[db]` novos em §8. Cinco cenários novos em `repositorios.feature`, com o comentário `# novo 2026-12-21 ADR-0007`, aguardando aprovação. Todo trecho alterado leva a marca `(ADR-0007)`. (Os itens que esta linha deixava não alinhados, P9, foram resolvidos na rodada seguinte, abaixo.)
- **2026-12-21 (rodada "ADR-0007", resolução de P1 a P9):** (ADR-0007) D7 reescrito por autor: `RULE` e `LLM` com `^[A-Z][A-Z0-9_]{0,39}(:[A-Za-z0-9_.-]{1,253})?$`, `HUMAN` com texto livre de até 500 caracteres sem caractere de controle, no máximo 10 itens em todos (§5.6, §5.7 passo 1, §10, §8). P6: o LLM pode rejeitar, não confirmar, vínculo seu rebaixado por `mark_shared` (§5.7 passo 4). P7: `add_evidence` recusa também `\x1f` (§5.7, §8). P8: a fusão da supressão herda o `seq` da ligação apagada com `OVERRIDING SYSTEM VALUE` (§5.6, §5.7, §8). P5: o step "foi {status} por {decided_by}" monta o estado por `propose_link` → `RULE` `REVIEW_REQUIRED` → `LLM` (§9.2). P9: §5.1.9 (`hide_parameters=True`), enunciado de R26 (§6), cópia de `repositorios.feature` com os cinco cenários novos (§7.5), notas dos sete steps locais (§7.5, §9.2), §11 e acréscimos ao README §9 (duas colunas novas) alinhados.

- **2026-12-21 (rodada "revisão final 4", lote E):** `upsert_contact` com valor suprimido não escreve evidência (desfaz o "scrub" do lote C; contrato da T4: consultar a supressão antes de `add_evidence`); detecção larga de e-mail (substring, tags HTML, espaços colapsados, `=40`) e telefone mais estrito (2 separadores; sem DDD só em evidência ligada); `add_evidence` recusa `source_url` > 2048; regex sem `\s+`; cancelamento do worker no meio do handler não reembolsa a tentativa (e esgota em `FAILED`); `claim_items` falha de uma vez os itens abertos de job com `options` inválidas (+ `worker.job_errors`); `validate_metadata` com teto `10**9` para `int`. **Não aplicado:** manter o `content_hash` original e remover a fusão da redação (ADR-0007 D9) contradiz o cenário aprovado "suprimir o segundo valor funde as evidências que ficaram com o mesmo trecho"; a fusão fica e a decisão é do dono.
- **2026-12-21 (rodada "revisão final 5", lote F):** separador de telefone aceita `" - "` e demais pontuações espaçadas (até 3 caracteres; `" -- "` continua fora); `_fail_invalid_options` reserva os itens com `FOR UPDATE SKIP LOCKED` (sem impasse entre workers); `Decimal` em `metadata` também tem o teto `abs(v) < 10**9`.
- **2026-12-21 (rodada "revisão final da Fase 0", três rodadas do `revisor-seguranca` e uma do `revisor`; commits `f345db3`, `e786be8`, `821d416`, `75f24c1`):** a spec foi alinhada ao código corrigido (fonte da verdade: o código commitado). Nenhum `.feature` foi alterado. §5.7 `suppression.py` e `contacts.py`: trava por valor `lock_value(session, type, value_hash, *, shared=False)` (exclusiva na supressão, compartilhada nos escritores), validação de `normalized_value` em `add_suppression`, e a regra de R17 reescrita (todo trecho ou URL de evidência do escopo que contém o valor vira `[suprimido]` / `about:suprimido`, com fusão por colisão); `upsert_contact` limpa a evidência na hora e `upsert_contact_check` devolve `False` para valor suprimido. §5.1.8: `validate_metadata` pública, `str` de metadata restrita a `[A-Za-z0-9_.:/-]` e recusada se `mask_text(v) != v`, `float` recusado; `ERROR_CODE_RE` pública em `job_items`. §5.3.1 e §5.7 `jobs.py`: teto `2**31-1` por valor de contador e soma em `BigInteger`. §5.7 `job_items.py`: `_lock_job_status` com `FOR NO KEY UPDATE`, `mark_waiting_budget` lê o job (job fora de `RUNNING`/`PAUSED_BUDGET` grava `CANCELLED` sem somar contador), `claim_items` com `options` inválidas marca o item `FAILED`/`UNEXPECTED`. §5.9: worker mínimo resiliente (releitura do job após o claim, retry do desfecho, `UNEXPECTED` se não grava, `WORKER_INVALID_ERROR_CODE`, `fail_exhausted_leases` no passo 4, `CancelledError`, `run_worker` com `try/except` por ciclo) e uma exceção explícita à regra "o executor não corrige estado depois de gravar" (§5.4.10). §5.10: CLI e worker sem traceback, `LOG_LEVEL` das settings, `/health` com timeout de 2 s, Dockerfile multi-estágio. §3.4, §9.1 e §8: guarda de `TEST_DATABASE_URL`, guarda de rede ampliada, recusa de reabrir a rede, `_alembic` ancorado, `test_schema_parity` (pendência antiga da rodada ADR-0006, agora fechada). §12: **pedido de mudança aberto, ainda não decidido** (liquidação duplicada de reservas órfãs).

## 1. Objetivo

Entregar o esqueleto executável do repositório, os contratos congelados (tipos, protocolos, esquema do banco, repositórios de escrita, fakes, stubs e infraestrutura de teste) para que as oito trilhas trabalhem em paralelo sem conversar, e um pipeline que percorre as seis etapas (`Step`) de ponta a ponta com stubs desde o primeiro dia, sem rede e sem custo.

## 2. Escopo

**Dentro:**

- Arquivos de projeto: `pyproject.toml`, `uv.lock`, `Makefile`, `Dockerfile`, `compose.yaml`, `.env.example`, `.gitignore`, `.dockerignore`, `.python-version` (ADR-0006), `alembic.ini`, `config/tariffs.toml`.
- `app/core/`, `app/domain/`, `app/repositories/`, `migrations/`, `app/providers/fakes.py`, `app/wiring.py`, `app/cli.py`, `app/main.py`.
- Stubs em todos os caminhos fixos das trilhas (§5.9), incluindo um worker mínimo sequencial.
- Infraestrutura de teste: `tests/conftest.py`, `tests/acceptance/conftest.py`, `tests/fixtures/`, cenários e testes da própria Fase 0.

**Fora (não faça):**

- Lógica de qualquer trilha: parsing de CSV, leitura da base da Receita, heurística ou confirmação de domínio, crawler, classificação, validação, retry/backoff/concorrência do worker, endpoints além de `/health`, exportação.
- Adaptadores de provedores reais (Brave, OpenAI, MillionVerifier, DNS real, HTTP real).
- Qualquer dependência, tabela, coluna, variável de ambiente ou serviço que não esteja nesta spec.
- `docs/provider-contracts.md` (as trilhas preenchem), `tests/integration/` (Fase 2), `tests/golden/` (dono).

## 3. Caminhos próprios

A Fase 0 cria a árvore abaixo. `[F0]` = arquivo final, congelado. `[stub→Tn]` = stub criado pela Fase 0 e substituído pela trilha `Tn` (lista completa com assinaturas em §5.9). Todo diretório Python tem `__init__.py` vazio, salvo indicação.

```text
.
├── pyproject.toml                    [F0]
├── uv.lock                           [F0] (gerado por `uv lock`, versionado)
├── Makefile                          [F0]
├── Dockerfile                        [F0]
├── compose.yaml                      [F0]
├── .env.example                      [F0]
├── .gitignore                        [F0]
├── .dockerignore                     [F0] (§3.4)
├── .python-version                   [F0] (uma linha: `3.12`; sem ele o uv escolhe outra versão) (ADR-0006)
├── alembic.ini                       [F0]
├── docker/
│   ├── postgres-test-init.sql        [F0]
│   └── egress-rules.sh               [F0] (regras de saída do worker; recebe `<ponte> <resolvedor>`; o dono aplica no host)
├── config/
│   ├── tariffs.toml                  [F0]
│   └── free_email_domains.txt        [F0]
├── migrations/
│   ├── env.py                        [F0]
│   ├── script.py.mako                [F0] (modelo padrão do Alembic)
│   └── versions/0001_initial.py      [F0]
├── app/
│   ├── main.py                       [F0]
│   ├── cli.py                        [F0]
│   ├── wiring.py                     [F0]
│   ├── core/
│   │   ├── settings.py  clock.py  errors.py  logging.py  hashing.py
│   │   ├── normalize.py  tariffs.py  usage.py  db.py       [F0]
│   ├── domain/
│   │   ├── enums.py  constants.py  counters.py  models.py  ports.py
│   │   ├── fetching.py  pipeline.py  deps.py                [F0]
│   ├── repositories/
│   │   ├── models.py  types.py
│   │   ├── imports.py  companies.py  registry.py  domains.py  company_domains.py
│   │   ├── evidence.py  contacts.py  suppression.py  jobs.py  job_items.py
│   │   └── provider_usage.py                                [F0]
│   ├── providers/
│   │   ├── fakes.py                  [F0]
│   │   ├── search/factory.py         [stub→T3]
│   │   ├── llm/factory.py            [stub→T3]
│   │   ├── http/factory.py           [stub→T4]
│   │   ├── dns/factory.py            [stub→T6]
│   │   └── email/factory.py          [stub→T6]
│   ├── services/
│   │   ├── _stub.py                  [F0] (handler stub genérico; removido na Fase 2)
│   │   ├── ingestion/importer.py                 [stub→T1]
│   │   ├── registry/loader.py  handler.py        [stub→T2]
│   │   ├── domain_discovery/free_handler.py  paid_handler.py  evaluation.py   [stub→T3]
│   │   ├── company_matching/         (só `__init__.py`; T3 preenche)
│   │   ├── crawling/handler.py                   [stub→T4]
│   │   ├── contact_extraction/       (só `__init__.py`; T4 preenche)
│   │   ├── classification/classifier.py          [stub→T5]
│   │   ├── scoring/score.py                      [stub→T5]
│   │   ├── email_validation/free_handler.py  paid_handler.py   [stub→T6]
│   │   ├── phone_validation/validator.py         [stub→T6]
│   │   ├── compliance/suppression.py             [stub→T8]
│   │   ├── review/decisions.py                   [stub→T8]
│   │   └── export/                   (só `__init__.py`; T8 preenche)
│   ├── worker/
│   │   ├── __main__.py  runner.py  budget.py  limits.py  estimate.py  job_state.py   [stub→T7]
│   └── api/
│       └── router.py                 [stub→T8]
├── tests/
│   ├── conftest.py                   [F0]
│   ├── fixtures/
│   │   ├── __init__.py  cnpj.py      [F0]
│   │   └── f0/tariffs_teste.toml     [F0]
│   ├── unit/
│   │   ├── f0/                       [F0]
│   │   └── t1/ … t8/                 (só `__init__.py`; cada trilha preenche a sua)
│   └── acceptance/
│       ├── conftest.py               [F0] (steps compartilhados)
│       ├── f0/                       [F0] (`*.feature` desta spec + `test_*.py`)
│       └── t1/ … t8/                 (cada trilha preenche a sua)
└── docs/                             (já existe; a Fase 0 não edita)
```

### 3.1 `pyproject.toml`

Projeto não empacotado (aplicação), gerenciado por **uv**. Conteúdo exigido (as faixas são normativas; `uv.lock` fixa a versão exata e é versionado):

```toml
[project]
name = "lead-intelligence-br"
version = "0.1.0"
description = "Enriquecimento e validação de dados empresariais brasileiros"
requires-python = ">=3.12"
dependencies = [
    "fastapi>=0.115,<1",
    "uvicorn[standard]>=0.30,<1",
    "python-multipart>=0.0.20,<0.1",
    "pydantic>=2.9,<3",
    "pydantic-settings>=2.6,<3",
    "sqlalchemy[asyncio]>=2.0.36,<3",
    "asyncpg>=0.30,<1",
    "alembic>=1.14,<2",
    "httpx>=0.27,<1",
    "selectolax>=0.3.27,<2",
    "dnspython>=2.7,<3",
    "email-validator>=2.2,<3",
    "phonenumbers>=8.13,<10",
    "polars>=1.20,<3",
    "tldextract>=5.3,<6",
    "idna>=3.7,<4",
    "openai>=3,<4",
]

[dependency-groups]
dev = [
    "pytest>=8.3,<10",
    "pytest-asyncio>=1.0,<2",
    "pytest-bdd>=8.1,<10",
    "respx>=0.22,<1",
    "pytest-socket>=0.8,<1",
    "pytest-cov>=6,<8",
    "hypothesis>=6.120,<7",
    "ruff>=0.9,<1",
    "mypy>=1.14,<3",
]

[tool.uv]
package = false

[tool.ruff]
line-length = 100
target-version = "py312"
extend-exclude = ["migrations/versions", "*.md"]  # (ADR-0006) o Ruff formata blocos Python dentro de Markdown

[tool.ruff.lint]
select = ["E", "F", "W", "I", "UP", "B", "SIM", "C4", "ASYNC", "S", "PT", "DTZ", "T20", "RUF"]
ignore = ["RUF001", "RUF002", "RUF003"]  # textos em português usam caracteres que o Ruff considera ambíguos

[tool.ruff.lint.per-file-ignores]
"tests/**" = ["S101", "S105", "S106", "S311"]
"app/cli.py" = ["T20"]
"app/providers/fakes.py" = ["S311"]

[tool.ruff.format]
quote-style = "double"

[tool.mypy]
python_version = "3.12"
strict = true
files = ["app"]
plugins = ["pydantic.mypy"]
warn_unreachable = true

[tool.pytest.ini_options]
testpaths = ["tests"]
pythonpath = ["."]
addopts = "--strict-markers --strict-config --disable-socket --allow-unix-socket"
asyncio_mode = "auto"
asyncio_default_fixture_loop_scope = "function"
asyncio_default_test_loop_scope = "function"
bdd_features_base_dir = "tests/acceptance"
# (ADR-0006) sem `filterwarnings`: `pytest_socket.SocketBlockedWarning` não existe no pytest-socket 0.8.1
markers = [
    "f0: Fase 0",
    "t1: trilha 1 (ingestão)",
    "t2: trilha 2 (Receita)",
    "t3: trilha 3 (domínio)",
    "t4: trilha 4 (crawler e extração)",
    "t5: trilha 5 (classificação e score)",
    "t6: trilha 6 (validação)",
    "t7: trilha 7 (worker e orçamento)",
    "t8: trilha 8 (API, exportação e supressão)",
    "seguranca: cenário de segurança",
    "privacidade: cenário de privacidade",
    "custo: cenário de controle de custo",
    "lento: exige Postgres",
    "pendente: cenário escrito cuja implementação está em outra trilha",
    "db: usa o Postgres de teste (aplicado automaticamente)",
]

[tool.coverage.run]
source = ["app"]
branch = true

[tool.coverage.report]
exclude_also = ["raise NotImplementedError", "if TYPE_CHECKING:", "\\.\\.\\."]
```

Regras e justificativas:

- **PSL embutida: `tldextract`** (≥ 5.3). Motivos: traz um snapshot da Public Suffix List dentro do pacote; `TLDExtract(suffix_list_urls=(), cache_dir=None)` nunca abre conexão nem escreve em disco; expõe `extra_suffixes`, necessário porque os testes usam domínios `.example`, que **não** estão na PSL (verificado: sem `extra_suffixes=("example",)`, `empresa.example` devolve domínio registrável vazio); tem `py.typed`. A propriedade usada é `top_domain_under_public_suffix` (a antiga `registered_domain` está obsoleta desde a 5.3).
- `openai`: SDK oficial exigido pelo README §4 para o adaptador da T3. Está aqui porque trilha não adiciona dependência. A Fase 0 não importa esse pacote.
- `uvicorn` e `python-multipart` não aparecem na tabela de stack do README; são exigências do FastAPI para servir a API e receber upload (`POST /imports`).
- As marcas `R1`…`R99` (regras das specs) são registradas em `tests/conftest.py` (§9.1), não aqui.
- `--disable-socket --allow-unix-socket` (pytest-socket ≥ 0.8) bloqueia TCP/UDP **e** resolução de nomes em todo teste **sem** a marca `allow_hosts`. `--allow-unix-socket` é necessário para o laço de eventos do asyncio. A única exceção é o host do Postgres de teste, liberada por `tests/conftest.py` (§9.1). Nenhum teste usa `@pytest.mark.enable_socket` nem `--force-enable-socket`. **(ADR-0006)** No teste marcado com `allow_hosts`, o pytest-socket 0.8.1 guarda só `connect`; resolução de nomes, `connect_ex`, `sendto` e `sendmsg` são fechados pela fixture autouse `_guard_name_resolution_and_datagrams` de `tests/conftest.py` (§9.1), que deixa passar só loopback e os hosts da marca.
- **(ADR-0006)** Não há `filterwarnings` para o pytest-socket: a classe `pytest_socket.SocketBlockedWarning` não existe na versão 0.8.1 e a linha fazia o pytest falhar ao iniciar. `extend-exclude` inclui `*.md` porque o Ruff atual formata blocos Python dentro de Markdown e reprovaria o README e as specs. A versão do Python do ambiente virtual é fixada pelo arquivo `.python-version` (`3.12`, §3).
- `asyncio_mode = "auto"`: testes unitários `async def` rodam sem decorador. **pytest-bdd não executa steps `async def`** (chama a função do step de forma síncrona; um step `async def` devolveria uma corrotina nunca aguardada). Por isso steps e testes que usam banco são funções síncronas que usam a fixture `run` (§9.1).
- `bdd_features_base_dir = "tests/acceptance"`: o caminho passado a `scenarios()` é relativo a essa pasta. Convenção única: `scenarios("<tn>/<assunto>.feature")` (ex.: `scenarios("f0/normalizadores.feature")`).
- mypy: se uma biblioteca não tiver tipos, a Fase 0 adiciona `[[tool.mypy.overrides]]` com `module = "<pacote>.*"` e `ignore_missing_imports = true`, uma entrada por pacote, com comentário. Nunca `ignore_errors`.

### 3.2 `Makefile`

Alvos obrigatórios, com exatamente estes comandos (receitas com TAB):

```makefile
.PHONY: install lint type test test-unit test-bdd cov eval db-test-up up migrate

install:
	uv sync

lint:
	uv run ruff check .
	uv run ruff format --check .

type:
	uv run mypy

db-test-up:
	docker compose --profile test up -d --wait postgres_test

test: db-test-up
	uv run pytest tests/unit tests/acceptance

test-unit:
	uv run pytest tests/unit

test-bdd: db-test-up
	uv run pytest tests/acceptance

cov: db-test-up
	uv run pytest tests/unit tests/acceptance --cov --cov-report=term-missing --cov-fail-under=85

eval:
	uv run python -m app.cli eval-domains --golden tests/golden/domains.csv

up:
	docker compose up -d --build

migrate:
	docker compose exec api alembic upgrade head
```

`make test-unit` DEVE passar sem Docker (testes de unidade não tocam banco). `make test` e `make test-bdd` sobem o `postgres_test` antes.

### 3.3 `compose.yaml`

```yaml
name: lead-intelligence-br

services:
  postgres:
    image: postgres:16-alpine
    environment:
      POSTGRES_USER: app
      POSTGRES_PASSWORD: localdev
      POSTGRES_DB: leads
    ports:
      - "127.0.0.1:54320:5432"
    volumes:
      - pgdata:/var/lib/postgresql/data
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U app -d leads"]
      interval: 2s
      timeout: 3s
      retries: 30
    networks: [db_api, db_worker, frontend]   # (ADR-0006)

  postgres_test:
    image: postgres:16-alpine
    profiles: ["test"]
    environment:
      POSTGRES_USER: app
      POSTGRES_PASSWORD: localdev
      POSTGRES_DB: leads_test
    ports:
      - "127.0.0.1:54321:5432"
    tmpfs:
      - /var/lib/postgresql/data
    volumes:
      - ./docker/postgres-test-init.sql:/docker-entrypoint-initdb.d/10-init.sql:ro
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U app -d leads_test"]
      interval: 2s
      timeout: 3s
      retries: 30
    networks: [db_api, frontend]              # (ADR-0006)

  api:
    build:
      context: .
      args:
        INSTALL_DEV: "true"
    env_file: .env
    environment:
      TEST_DATABASE_URL: postgresql+asyncpg://app:localdev@postgres_test:5432/leads_test
    command: ["uvicorn", "app.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
    ports:
      - "127.0.0.1:8000:8000"
    volumes:
      - ./data:/data
    networks: [db_api, frontend]      # (ADR-0006)
    depends_on:
      postgres:
        condition: service_healthy

  worker:
    build:
      context: .
      args:
        INSTALL_DEV: "true"
    env_file: .env
    command: ["python", "-m", "app.worker"]
    volumes:
      - ./data:/data
    networks: [db_worker, egress]     # (ADR-0006)
    cap_drop: ["ALL"]
    security_opt: ["no-new-privileges:true"]
    stop_grace_period: 45s
    depends_on:
      postgres:
        condition: service_healthy

networks:
  db_api:                             # (ADR-0006) api + postgres
    internal: true
  db_worker:                          # (ADR-0006) worker + postgres; a api não está aqui
    internal: true
  frontend: {}
  egress:
    driver: bridge
    driver_opts:
      com.docker.network.bridge.name: br-leads-egress

volumes:
  pgdata:
```

**(ADR-0006, P1 = B)** A antiga rede `backend` foi dividida em `db_api` (api + postgres) e `db_worker` (worker + postgres), ambas internas; `api` e `worker` não compartilham rede, e por isso o `worker` não alcança a API. O `postgres_test` fica em `[db_api, frontend]` porque `docker compose exec api pytest` o alcança por nome; `frontend` existe só para a porta publicada em `127.0.0.1`.

**Segredos (ADR-0006, P1 = B).** `api` e `worker` recebem o `.env` inteiro (`env_file: .env`); o validador de `Settings` e `build_deps` não mudam.

`docker/postgres-test-init.sql` (uma linha): `CREATE DATABASE leads_test_migrations OWNER app;`

- `postgres_test` fica num perfil para não subir em produção. Rodar testes dentro do contêiner exige `docker compose --profile test up -d` antes de `docker compose exec api pytest`.
- Portas do host fora do padrão (54320 e 54321) para não colidir com outro Postgres da máquina.
- Dois bancos de teste: `leads_test` (testes com transação desfeita) e `leads_test_migrations` (cenários que sobem e descem a migração de verdade).
- `stop_grace_period: 45s` no `worker` = `SHUTDOWN_GRACE_SECONDS` (30) + 15 s de folga para devolver itens e reservas.

**Regra de rede do `worker` (D14, README §14 "restringir a saída de rede").** O `worker` é o único serviço que abre conexão para destinos escolhidos por dados (sites de empresas). A regra tem duas camadas:

1. **No Compose (obrigatória, entregue pela Fase 0):** o `worker` não publica porta; fala com o banco só pela rede `db_worker` (`internal: true`, sem rota para fora), onde estão só ele e o `postgres` (ADR-0006); sai para a internet só pela rede `egress`, onde não há outro contêiner; roda sem capacidades (`cap_drop: ALL`) e sem ganho de privilégio. O serviço `api` **não** está na rede `egress` nem na `db_worker` (fala com o banco pela `db_api`): o `worker` não alcança a API por nenhuma rede (ADR-0006).
2. **No host (obrigatória antes do piloto, aplicada pelo dono):** o Compose não filtra destino. O bloqueio de redes privadas a partir da ponte `br-leads-egress` é feito na cadeia `DOCKER-USER` do host, com uma regra `DROP` por destino: `10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`, `169.254.0.0/16` (inclui o endereço de metadados de nuvem), `100.64.0.0/10` e `127.0.0.0/8`, mais (ADR-0006) `0.0.0.0/8`, `192.0.0.0/24`, `198.18.0.0/15`, `224.0.0.0/4`, `240.0.0.0/4` e `168.63.129.16/32`; e liberação só de TCP 80 e 443 e de DNS (53) para o resolvedor configurado. A Fase 0 entrega `docker/egress-rules.sh` com essas regras e não o executa. **Forma do script (ADR-0006):**
   - Uso: `docker/egress-rules.sh <ponte> <resolvedor>` (os dois obrigatórios; falta de um → mensagem de uso e saída `2`). Antes de tocar em qualquer regra, valida: `<ponte>` casa com `^[A-Za-z0-9_.-]{1,15}$` e existe (`ip link show`); `<resolvedor>` é um IPv4 com quatro octetos de 0 a 255. Falha de validação → saída `2`, nenhuma regra alterada.
   - Todo comando usa `iptables -w 5` (e `ip6tables -w 5`): espera a trava do xtables em vez de falhar.
   - **Montagem atômica e idempotente.** Cada cadeia própria é montada inteira com o nome `<cadeia>-NEW`; só então o salto para ela é inserido no topo da cadeia-pai (`-I <pai> 1 -i <ponte> -j <cadeia>-NEW`), os saltos antigos são removidos, a cadeia antiga é apagada e a nova é renomeada (`-E`). Se um passo falha, o salto antigo continua apontando para a cadeia antiga, completa. Rodar duas vezes deixa o mesmo estado.
   - **`LEADS-EGRESS`, chamada de `DOCKER-USER`** (tráfego do worker para fora), nesta ordem: `RETURN` para UDP e TCP 53 com destino no resolvedor (antes dos `DROP`: o resolvedor pode ser privado); `DROP` para cada uma das doze redes acima; `RETURN` para TCP 80 e TCP 443; `DROP` para todo o resto.
   - **`LEADS-EGRESS-IN`, chamada de `INPUT`** (tráfego do worker para o próprio host: gateway da ponte e IPs do host), filtrando `-i <ponte>`, nesta ordem: `ACCEPT` para `ESTABLISHED,RELATED` (`-m conntrack --ctstate`); `ACCEPT` para UDP e TCP 53 com destino no resolvedor **só se** o resolvedor for um IPv4 do próprio host; `DROP` para o resto.
   - **IPv6:** tudo o que entra pela ponte é derrubado, com uma regra `-i <ponte> -j DROP` no topo de `DOCKER-USER` e outra no topo de `INPUT` do `ip6tables` (inserida só se ainda não existir). Sem `ip6tables`, ou sem a cadeia, o script avisa em `stderr` e segue.

Enquanto a camada 2 não estiver aplicada, a única barreira contra destino interno é o fetcher da T4 (validação do IP resolvido e fixação do IP). Isso é **risco a aceitar pelo dono antes do piloto** (§11). A sintaxe de `networks`, `driver_opts` e `DOCKER-USER` desta seção **não foi conferida em sonda**: o agente da Fase 0 a confere na documentação oficial do Docker antes de escrever e reporta divergência.

### 3.4 `Dockerfile`

Requisitos (o agente escreve o arquivo; não há outro comportamento permitido):

1. Base `python:3.12-slim`. Usuário não-root `app` (UID 1000). `WORKDIR /app`.
2. Instala `uv` (cópia do binário da imagem oficial, com a versão fixada: `COPY --from=ghcr.io/astral-sh/uv:0.11.7`, nunca `latest`) (ADR-0006), copia `pyproject.toml` e `uv.lock`, roda `uv sync --frozen --no-dev` (ou `uv sync --frozen` quando `ARG INSTALL_DEV=true`; padrão `false`).
3. Copia `app/`, `migrations/`, `alembic.ini`, `config/`. `tests/` entra **só** com `INSTALL_DEV=true`, e não por `COPY`: por `RUN --mount=type=bind,source=tests,target=/mnt/tests` seguido de cópia condicional (`if [ "$INSTALL_DEV" = "true" ]; then cp -r /mnt/tests ./tests; fi`), para a imagem de produção não ganhar camada com os testes. Por isso a primeira linha do arquivo é `# syntax=docker/dockerfile:1` (BuildKit) (ADR-0006).
4. `ENV PATH="/app/.venv/bin:$PATH"`, `PYTHONUNBUFFERED=1`, `PYTHONDONTWRITEBYTECODE=1`.
5. `EXPOSE 8000`. `CMD` igual ao `command` do serviço `api`.
6. **(revisão final)** Multi-estágio: o estágio `base` faz tudo acima; o estágio final é escolhido por `INSTALL_DEV` (`FROM final-${INSTALL_DEV}`, com `ARG INSTALL_DEV` declarado antes do primeiro `FROM`). `final-false` (produção, padrão) acrescenta `ENV APP_ENV=production`, para a imagem sem ferramentas de desenvolvimento não herdar o `APP_ENV` aberto do `Settings` (docs e OpenAPI desligados); `final-true` não muda nada.
7. Nenhum segredo na imagem; `.env` nunca é copiado (`.dockerignore` com `.env`, `.git`, `tests/golden`, `data` e os padrões recursivos `**/.env`, `**/.env.*`, `!.env.example`, `**/__pycache__`, `**/*.pyc`, que valem em qualquer profundidade) (ADR-0006).

### 3.5 `.env.example`

Exatamente as variáveis do README §12, na mesma ordem e com os mesmos valores, mais `TEST_DATABASE_URL`:

```dotenv
APP_ENV=development
APP_NAME=lead-intelligence-br
DATABASE_URL=postgresql+asyncpg://app:localdev@postgres:5432/leads
TEST_DATABASE_URL=postgresql+asyncpg://app:localdev@localhost:54321/leads_test
API_KEY=
SUPPRESSION_PEPPER=

SEARCH_PROVIDER=fake
BRAVE_API_KEY=
LLM_PROVIDER=fake
LLM_MODEL=
OPENAI_API_KEY=
EMAIL_VERIFIER_PROVIDER=fake
MILLIONVERIFIER_API_KEY=

ALLOW_PAID_PROVIDERS=false
JOB_DEFAULT_BUDGET_USD=10.00
MAX_CONCURRENT_JOBS=2
MAX_COMPANY_CONCURRENCY=10
MAX_SEARCHES_PER_COMPANY=1
MAX_HEURISTIC_CANDIDATES=6
MAX_PAGES_PER_DOMAIN=5
CRAWL_TIMEOUT_SECONDS=15
CRAWL_MAX_RESPONSE_BYTES=2097152
CRAWLER_USER_AGENT=
SHARED_DOMAIN_ROOT_THRESHOLD=5
DOMAIN_TTL_DAYS=90
EMAIL_CHECK_TTL_DAYS=90
SEARCH_RETRY_DAYS=180
REGISTRY_SNAPSHOT_DIR=/data/rfb
LOG_LEVEL=INFO
```

`.gitignore` DEVE conter: `.env`, `.venv/`, `__pycache__/`, `.pytest_cache/`, `.mypy_cache/`, `.ruff_cache/`, `.coverage`, `htmlcov/`, `data/`, `tests/golden/`.

### 3.6 `config/tariffs.toml` e `config/free_email_domains.txt`

Formato de `config/tariffs.toml` (único lugar com preço; nenhum preço no código):

```toml
version = 1

[[tariff]]
provider = "fake"
operation = "search"
unit = "request"
usd_per_unit = "0"
valid_from = "2000-01-01"

[[tariff]]
provider = "fake"
operation = "match"
unit = "request"
usd_per_unit = "0"
valid_from = "2000-01-01"

[[tariff]]
provider = "fake"
operation = "verify"
unit = "email"
usd_per_unit = "0"
valid_from = "2000-01-01"

[[tariff]]
provider = "brave"
operation = "search"
unit = "request"
usd_per_unit = "0.005"        # US$ 5 por 1.000 buscas (README §13, consultado em 2026-12-21)
valid_from = "2026-12-21"

[[tariff]]
provider = "millionverifier"
operation = "verify"
unit = "email"
usd_per_unit = "0.0039"       # pacote de 10 mil por US$ 39 (README §13)
valid_from = "2026-12-21"

[[tariff]]
provider = "openai"
operation = "match"
unit = "request"
usd_per_unit = "0.001"        # ESTIMATIVA provisória por chamada; o dono ajusta ao escolher LLM_MODEL (ADR-0003, D11)
valid_from = "2026-12-21"
```

Regras do formato:

| Campo | Tipo | Regra |
|---|---|---|
| `version` | inteiro | Sempre `1`. Outro valor: `ConfigError("CONFIG_TARIFFS_INVALID")`. |
| `provider` | string | Minúsculas. Igual ao atributo `name` do provedor (§5.4). |
| `operation` | string | Um de `search`, `match`, `verify`. |
| `unit` | string | Informativo (`request`, `email`). |
| `usd_per_unit` | **string** decimal | Lido com `Decimal(str)`. Nunca `float`. `>= 0`. |
| `valid_from` | string `YYYY-MM-DD` | Obrigatório. Inclusivo. |
| `valid_to` | string `YYYY-MM-DD` | Opcional. Inclusivo. Ausente = vigência aberta. |

Duas entradas do mesmo `(provider, operation)` com vigências sobrepostas: `ConfigError("CONFIG_TARIFFS_INVALID")` na carga. `operation` é o nome usado em `BudgetGate.charge` e em `provider_usage.operation`.

**Operações tarifadas (B13, D11).** Existem só três: `search` (uma requisição de busca), `match` (uma chamada ao matcher) e `verify` (um e-mail verificado). As trilhas usam as constantes `OPERATION_SEARCH`, `OPERATION_MATCH`, `OPERATION_VERIFY` (§5.3), nunca a string literal; `web_search`, `matcher` e `verify_email` não existem. A tarifa do matcher é **por chamada**: serve para reservar e para estimar. O custo real por tokens é informado pelo adaptador com `report_usage(actual_cost_usd=...)` (§5.1.8); não há tarifa por token neste arquivo.

`tests/fixtures/f0/tariffs_teste.toml` (usado pelos cenários; independe do arquivo real):

```toml
version = 1

[[tariff]]
provider = "brave"
operation = "search"
unit = "request"
usd_per_unit = "0.003"
valid_from = "2026-01-01"
valid_to = "2026-06-30"

[[tariff]]
provider = "brave"
operation = "search"
unit = "request"
usd_per_unit = "0.005"
valid_from = "2026-07-01"
```

`config/free_email_domains.txt`: um domínio por linha, minúsculas, linhas vazias e iniciadas por `#` ignoradas. É a **única** lista de provedores gratuitos do projeto (A19): nenhuma spec de trilha reproduz ou mantém outra; quem precisa dela chama `is_free_email_domain`. Conteúdo inicial obrigatório (união das listas das specs 00 e 02):

```text
gmail.com
googlemail.com
outlook.com
outlook.com.br
hotmail.com
hotmail.com.br
live.com
live.com.br
msn.com
yahoo.com
yahoo.com.br
ymail.com
rocketmail.com
icloud.com
me.com
mac.com
uol.com.br
bol.com.br
terra.com.br
ig.com.br
globo.com
globomail.com
r7.com
zipmail.com.br
oi.com.br
pop.com.br
superig.com.br
ibest.com.br
itelefonica.com.br
veloxmail.com.br
brturbo.com.br
uai.com.br
protonmail.com
proton.me
tutanota.com
aol.com
gmx.com
mail.com
zoho.com
yandex.com
```

## 4. Contratos consumidos

A Fase 0 não consome contrato de trilha. Consome estas APIs de biblioteca, **conferidas na documentação oficial (Context7) e, onde indicado, executadas numa sonda local** em 2026-12-21. Use exatamente estas chamadas; não invente variantes.

| Biblioteca | API fixada | Conferência |
|---|---|---|
| pytest-bdd ≥ 8 | `# language: pt` na primeira linha do `.feature`; palavras-chave `Funcionalidade`, `Contexto`, `Cenário`, `Esquema do Cenário`, `Exemplos`, `Dado`, `Quando`, `Então`, `E`, `Mas`; `scenarios(*feature_paths, encoding="utf-8", features_base_dir=None)`; `parsers.parse`, `parsers.re`; argumentos reservados `datatable` (lista de listas, cabeçalho incluído) e `docstring`; `target_fixture`; tags viram marcas do pytest (com `--strict-markers` precisam estar registradas); várias tabelas `Exemplos` por esquema; **steps não podem ser `async def`** | Docs + sonda (os seis `.feature` desta spec foram lidos pelo parser do pytest-bdd 9.0.1) |
| pytest-asyncio ≥ 1.0 | `asyncio_mode = "auto"`, `asyncio_default_fixture_loop_scope`, `asyncio_default_test_loop_scope` em `[tool.pytest.ini_options]` | Docs + sonda |
| pytest-socket ≥ 0.8 | `--disable-socket`, `--allow-unix-socket`, marca `allow_hosts([...])` (aceita nome de host, IP ou CIDR), exceções `SocketBlockedError` e `SocketConnectBlockedError` (ambas em `pytest_socket`); **não** existe `SocketBlockedWarning` na 0.8.1 (ADR-0006); a marca `allow_hosts` prevalece sobre o `--disable-socket` global; resolução de nomes é bloqueada pelo `--disable-socket`, mas com `allow_hosts` a biblioteca guarda **só** `connect` — `getaddrinfo`, `gethostbyname`, `connect_ex`, `sendto` e `sendmsg` são guardados pela fixture de §9.1 (ADR-0006) | Docs + sonda + execução da Fase 0 |
| SQLAlchemy 2 | `create_async_engine`, `async_sessionmaker(..., expire_on_commit=False)`, `AsyncSession`; sessão presa a uma conexão já em transação com `join_transaction_mode="create_savepoint"` (receita oficial "Joining a Session into an External Transaction"); `select(...).with_for_update(skip_locked=True)`; `sqlalchemy.dialects.postgresql.insert(...).on_conflict_do_update(index_elements=..., set_=...)` e `.on_conflict_do_nothing(...)`; `Index(..., postgresql_where=...)` | Docs + sonda (fixture transacional da §9.1) |
| Alembic | `env.py` assíncrono do cookbook oficial (`async_engine_from_config`, `connection.run_sync(do_run_migrations)`), com compartilhamento de conexão por `config.attributes["connection"]`; `command.upgrade(cfg, "head")`, `command.downgrade(cfg, "base")`; `alembic.autogenerate.compare_metadata(MigrationContext.configure(conn), metadata)` | Docs |
| pydantic-settings | `BaseSettings`, `SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore", case_sensitive=False)`, `SecretStr`, argumento `_env_file=None` no construtor para ignorar o `.env` nos testes | Docs |
| tldextract ≥ 5.3 | `TLDExtract(suffix_list_urls=(), cache_dir=None, extra_suffixes=(...))`, `ExtractResult.top_domain_under_public_suffix`, `.suffix`, `.domain` | Docs + sonda |
| email-validator 2 | `validate_email(valor, check_deliverability=False)` → objeto com `.local_part`, `.ascii_domain`; exceção `EmailNotValidError`; aceita domínios `.example` e recusa `.test`, `.invalid`, `.localhost` | Sonda |
| phonenumbers | `phonenumbers.parse(valor, "BR")`, `is_possible_number`, `format_number(n, PhoneNumberFormat.E164)`, exceção `NumberParseException` | Sonda |

## 5. Contratos expostos

Regras gerais para todo o código desta seção:

- Python 3.12, `from __future__ import annotations` em todo módulo, tipado para `mypy --strict`.
- Datas e horas são sempre `datetime` **com fuso UTC** (`tzinfo=UTC`). Nunca `datetime.now()` nem `datetime.utcnow()`: o tempo vem de `Clock`.
- Dinheiro é sempre `decimal.Decimal`, nunca `float`. No banco, `NUMERIC(12, 6)`.
- IDs são `uuid.UUID` (versão 4, gerados no Python com `uuid.uuid4()`).
- Todo enum é `enum.StrEnum` com **nome do membro igual ao valor** (`ACTIVE = "ACTIVE"`).
- Modelos de valor são Pydantic v2 com `model_config = ConfigDict(frozen=True, extra="forbid")`. A base comum é `app.domain.models.ValueModel`.
- Direção das dependências: `core` ← `domain` ← `repositories` ← `providers` / `services` / `worker` / `api` ← `wiring`. Nenhum módulo de `app/core/` importa `app/domain/`; nenhum módulo de `app/domain/` importa `app/repositories/`.

### 5.1 `app/core/`

#### 5.1.1 `app/core/settings.py`

```python
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEV_PEPPER = "dev-only-pepper-not-for-production"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore", case_sensitive=False,
        hide_input_in_errors=True,                   # (ADR-0006)
    )

    app_env: Literal["development", "test", "production"] = "development"
    app_name: str = "lead-intelligence-br"
    database_url: str = "postgresql+asyncpg://app:localdev@postgres:5432/leads"
    test_database_url: str = "postgresql+asyncpg://app:localdev@localhost:54321/leads_test"
    api_key: SecretStr = SecretStr("")
    suppression_pepper: SecretStr = SecretStr("")

    search_provider: Literal["fake", "brave"] = "fake"
    brave_api_key: SecretStr = SecretStr("")
    llm_provider: Literal["fake", "openai", "ollama"] = "fake"  # ollama: modelo local, spec 03 R54a (2026-12-23)
    llm_model: str = ""
    openai_api_key: SecretStr = SecretStr("")
    email_verifier_provider: Literal["fake", "millionverifier"] = "fake"
    millionverifier_api_key: SecretStr = SecretStr("")

    allow_paid_providers: bool = False
    job_default_budget_usd: Decimal = Decimal("10.00")
    max_concurrent_jobs: int = 2
    max_company_concurrency: int = 10
    max_searches_per_company: int = 1
    max_heuristic_candidates: int = 6
    max_pages_per_domain: int = 5
    crawl_timeout_seconds: float = 15.0
    crawl_max_response_bytes: int = 2_097_152
    crawler_user_agent: str = ""
    shared_domain_root_threshold: int = 5
    domain_ttl_days: int = 90
    email_check_ttl_days: int = 90
    search_retry_days: int = 180
    registry_snapshot_dir: Path = Path("/data/rfb")
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    @model_validator(mode="after")
    def _validate(self) -> "Settings": ...

    @property
    def pepper(self) -> bytes: ...


@lru_cache(maxsize=1)
def get_settings() -> Settings: ...
```

Regras (R9):

1. Nome do campo = nome da variável de ambiente em minúsculas. Nenhuma outra variável é lida. Inteiros DEVEM ser `> 0` (use `pydantic.PositiveInt`/`Field(gt=0)`); `job_default_budget_usd >= 0`.
2. Validador, nesta ordem; a primeira violação levanta `ValueError` cuja mensagem **começa** com o código indicado (o pydantic o embrulha em `ValidationError`; `str(erro)` contém o código):
   - Para cada par (`search_provider`,`brave_api_key`), (`llm_provider`,`openai_api_key`), (`email_verifier_provider`,`millionverifier_api_key`): se o provedor ≠ `"fake"` e (`allow_paid_providers` é falso **ou** a chave é vazia) → `CONFIG_PAID_PROVIDER_NOT_ALLOWED`. `llm_provider == "ollama"` não entra nessa regra: é local e gratuito, não tem chave (spec 03 R54a, 2026-12-23).
   - Se `llm_provider` é `"openai"` ou `"ollama"` e `llm_model == ""` → `CONFIG_LLM_MODEL_REQUIRED`.
   - Se `app_env == "production"` e (`api_key` vazio **ou** `suppression_pepper` vazio **ou** `crawler_user_agent` vazio) → `CONFIG_MISSING_SECRET`.
   - **(ADR-0006)** Se `app_env == "production"` e `suppression_pepper`, codificado em UTF-8, tem menos de 32 bytes → `CONFIG_WEAK_SECRET`. Vem **depois** da regra anterior: pepper vazio continua sendo `CONFIG_MISSING_SECRET`. A mensagem não contém o valor do pepper. Fora de produção não há tamanho mínimo.
   - **(ADR-0006)** Em produção, `suppression_pepper` igual a `DEV_PEPPER` → `CONFIG_WEAK_SECRET` (mesma regra e mesma mensagem do pepper curto).
   - **(ADR-0006)** As checagens de segredo em produção (`api_key`, `suppression_pepper`, `crawler_user_agent` vazios) e a de tamanho do pepper usam o valor com `.strip()`: valor só de espaços conta como vazio, e os espaços das pontas não contam para os 32 bytes.
   - **(ADR-0006)** `crawler_user_agent` com caractere de controle (`\x00`–`\x1f` ou `\x7f`) → `CONFIG_INVALID_VALUE`, em qualquer ambiente (validador de campo, que roda antes do validador do modelo).
   - **(ADR-0006)** `job_default_budget_usd` e `crawl_timeout_seconds` recusam `NaN` e infinito (`allow_inf_nan=False`).
   - **(ADR-0006)** `hide_input_in_errors=True`: o `ValidationError` não carrega o valor recebido, para não vazar segredo na mensagem.
3. `pepper`: `suppression_pepper` em UTF-8; se vazio (só possível fora de produção), `DEV_PEPPER` em UTF-8.
4. Segredos são `SecretStr`: `repr(settings)` e `str(settings)` nunca mostram o valor. Para usar: `settings.api_key.get_secret_value()`.
5. `get_settings()` constrói `Settings()` (lê ambiente e `.env`). Testes nunca chamam `get_settings()`; constroem `Settings(_env_file=None, ...)` (fixture `settings`, §9.1). **(ADR-0006)** Em `ValidationError`, `get_settings()` relança `ConfigError` cuja mensagem tem **só os códigos** (`CONFIG_*`, sem repetição, separados por vírgula) e cujo `error_code` é o primeiro; erro sem código `CONFIG_*` na mensagem (por exemplo valor fora do tipo) conta como `CONFIG_INVALID_VALUE`. A exceção original não é encadeada (`from None`).
6. **(ADR-0006)** Código novo `CONFIG_INVALID_VALUE`: caractere de controle em `crawler_user_agent` e erro de validação sem código próprio em `get_settings`.

#### 5.1.2 `app/core/clock.py`

```python
from datetime import datetime, timedelta
from typing import Protocol


class Clock(Protocol):
    def now(self) -> datetime: ...                    # sempre com tzinfo=UTC
    def monotonic(self) -> float: ...                 # segundos; só para medir intervalos (nunca vira data)
    async def sleep(self, seconds: float) -> None: ...


class SystemClock:
    def now(self) -> datetime: ...                    # datetime.now(UTC)
    def monotonic(self) -> float: ...                 # time.monotonic()
    async def sleep(self, seconds: float) -> None: ...  # asyncio.sleep


class FrozenClock:
    """Relógio de teste. Não avança sozinho."""

    def __init__(self, start: datetime) -> None: ...  # ValueError se start não tiver tzinfo
    slept: list[float]                                # cada chamada de sleep, na ordem
    def now(self) -> datetime: ...
    def monotonic(self) -> float: ...                 # 0.0 na criação; soma tudo o que advance e sleep avançaram
    def advance(self, delta: timedelta | float) -> None: ...  # float = segundos; ValueError se negativo
    def set(self, moment: datetime) -> None: ...      # muda now(); NÃO altera monotonic()
    async def sleep(self, seconds: float) -> None: ...  # registra em slept, avança o relógio, não espera
```

R11: todo código de produção que precisa de data, prazo, validade (TTL), intervalo ou espera recebe um `Clock` (via `Deps.clock`). `time.sleep`, `asyncio.sleep`, `datetime.now`, `time.time` e `time.monotonic` são proibidos fora de `SystemClock`. `monotonic()` (B12) existe para o balde de fichas do `RateLimits` (T7) e para os prazos do fetcher (T4); `FrozenClock.monotonic()` avança junto com `advance` e `sleep`, o que torna esses dois testáveis sem espera real. O nome do relógio de teste é `FrozenClock` (não existe `FakeClock`). **(ADR-0006)** `FrozenClock(start)` e `set(moment)` normalizam o instante para UTC (`astimezone(UTC)`), então `now()` sempre tem `tzinfo=UTC`, qualquer que seja o fuso recebido. `sleep(seconds)` com `seconds < 0` levanta `ValueError` **antes** de registrar em `slept` e de avançar o relógio.

#### 5.1.3 `app/core/errors.py`

```python
from typing import ClassVar


class AppError(Exception):
    error_code: ClassVar[str] = "APP_ERROR"
    retryable: ClassVar[bool] = False

    def __init__(
        self,
        message: str = "",
        *,
        error_code: str | None = None,          # sobrepõe o código da classe nesta instância
        retry_after_seconds: float | None = None,
    ) -> None: ...

    code: str                                   # error_code efetivo da instância
    retry_after_seconds: float | None


class RetryableError(AppError):
    error_code = "RETRYABLE"
    retryable = True


class PermanentError(AppError):
    error_code = "PERMANENT"


class ConfigError(PermanentError):
    error_code = "CONFIG_ERROR"


class TariffNotFoundError(PermanentError):
    error_code = "TARIFF_NOT_FOUND"


class BudgetExceededError(AppError):
    """Sem saldo no orçamento do job. Não é retentável nem definitivo: o worker estaciona o item."""
    error_code = "BUDGET_EXCEEDED"


class ProviderTemporaryError(RetryableError):   # 5xx, timeout, erro de rede do provedor
    error_code = "PROVIDER_TEMPORARY"


class ProviderTimeoutError(ProviderTemporaryError):  # a chamada ao provedor estourou o tempo
    error_code = "PROVIDER_TIMEOUT"


class ProviderRateLimitedError(RetryableError):  # 429; preencha retry_after_seconds com o Retry-After
    error_code = "PROVIDER_RATE_LIMITED"


class ProviderPermanentError(PermanentError):   # 4xx que não seja 429, resposta fora do contrato
    error_code = "PROVIDER_PERMANENT"


class ProviderAuthError(PermanentError):        # 401/403
    error_code = "PROVIDER_AUTH"


class NotFoundError(PermanentError):
    error_code = "NOT_FOUND"


class ConflictError(PermanentError):
    error_code = "CONFLICT"


class SuppressedError(PermanentError):
    error_code = "SUPPRESSED"
```

Regras (R12):

1. `error_code` é `MAIUSCULAS_COM_SUBLINHADO`, ASCII, até 64 caracteres. Uma trilha cria códigos novos **sem pedir**, de duas formas: subclasse no próprio pacote, ou `PermanentError("…", error_code="DOMAIN_NO_CANDIDATES")`. Prefixo obrigatório por trilha: `IMPORT_` (T1), `REGISTRY_` (T2), `DOMAIN_`/`SEARCH_`/`MATCHER_` (T3), `CRAWL_`/`FETCH_`/`EXTRACT_` (T4), `CLASSIFY_`/`SCORE_` (T5), `EMAIL_`/`PHONE_`/`DNS_` (T6), `WORKER_`/`BUDGET_` (T7), `API_`/`EXPORT_`/`SUPPRESSION_`/`REVIEW_` (T8). Sem prefixo: só os desta seção e `UNEXPECTED` (atribuído pelo worker a exceção que não é `AppError`).
2. A mensagem (`str(erro)`) **nunca** contém e-mail, telefone, CPF, razão social, trecho de página nem resposta de provedor. Pode conter CNPJ, IDs, nome de host, código HTTP.
3. O worker decide o **desfecho** do item só por `isinstance(e, BudgetExceededError)`, depois por `e.retryable` (e usa `e.retry_after_seconds` no atraso). Nenhum outro atributo. Não existem `RetryableStepError`, `PermanentStepError`, `RetryableProviderError`, `PermanentProviderError`, `BudgetExhausted`, `BudgetExceeded`, `TariffNotFound` nem `ProviderNotAllowedError` (B03): uma exceção com outro nome não é `AppError` e viraria `UNEXPECTED`, sem retry.
4. **Contagem de 429 e de timeout (A11).** O worker soma `worker.rate_limited` quando a exceção é `ProviderRateLimitedError` (ou subclasse) e `worker.timeouts` quando é `ProviderTimeoutError` (ou subclasse) ou quando a etapa estoura `STEP_TIMEOUT_SECONDS`. A contagem é por classe, nunca por sufixo do código: um código próprio da trilha (por exemplo `EMAIL_VERIFIER_RATE_LIMIT`) só é contado se a exceção herdar da classe certa.
5. **Códigos do worker (T7), todos com prefixo:** `WORKER_STEP_TIMEOUT` (retentável), `WORKER_MAX_ATTEMPTS_EXCEEDED`, `WORKER_HANDLER_NOT_REGISTERED`, `WORKER_INVALID_ERROR_CODE` (o handler levantou `AppError` com código fora do padrão do item 1). Exceção que não é `AppError` continua `UNEXPECTED`.
6. **Erro HTTP da API (T8).** O campo de código do corpo de erro é o próprio `error_code` desta spec: maiúsculas, prefixo `API_`, `EXPORT_`, `SUPPRESSION_`, `REVIEW_` ou `IMPORT_` (por exemplo `API_PAYLOAD_TOO_LARGE`, `API_JOB_NOT_FOUND`). Não há um segundo vocabulário em minúsculas.
7. **Motivo de rejeição de linha de importação (T1)** segue a mesma forma: os três motivos de CNPJ desta spec (`CNPJ_FORMAT`, `CNPJ_REPEATED`, `CNPJ_CHECK_DIGIT`) aparecem como estão; os demais levam `IMPORT_` (por exemplo `IMPORT_CNPJ_MISSING`, `IMPORT_DUPLICATE_IN_FILE`).

#### 5.1.4 `app/core/logging.py`

```python
import logging
from typing import Any

def configure_logging(level: str = "INFO") -> None: ...
def get_logger(name: str) -> logging.Logger: ...
def mask(value: str) -> str: ...
def mask_text(text: str) -> str: ...

class RedactingFilter(logging.Filter): ...
class JsonFormatter(logging.Formatter): ...
```

Comportamento (R8):

- `configure_logging` remove os handlers do logger raiz e instala **um** `StreamHandler(sys.stdout)` com `RedactingFilter` e `JsonFormatter`; ajusta o nível. É idempotente. Também fixa os loggers `httpx` e `httpcore` em `WARNING`, qualquer que seja `level`: em `INFO` eles registram a URL completa de cada requisição, e há provedor cuja chave vai na URL.
- `JsonFormatter.format` devolve **uma linha** JSON (`json.dumps(..., ensure_ascii=False, default=str)`, sem quebra de linha) com as chaves fixas `ts` (ISO 8601 UTC do registro), `level`, `logger`, `event` (a mensagem já formatada), mais cada campo passado em `extra=`. Com exceção, acrescenta `exc_type` (nome da classe) e `error_code` (se for `AppError`); **não** inclui traceback nem `str(exceção)` de exceção que não seja `AppError`.
- `RedactingFilter.filter` aplica `mask_text` à mensagem formatada (`record.getMessage()`; depois zera `record.args`) e a todo campo extra do tipo `str` (em `dict`/`list`/`tuple`, recursivamente). Campos extras cujo **nome** é um de `email`, `e_mail`, `telefone`, `phone`, `cpf`, `value`, `normalized_value`, `contact` passam por `mask` inteiro, não por `mask_text`.
- `mask(value)` mascara **um valor que se sabe ser contato**:
  1. tira espaços das pontas;
  2. se contém `@`: primeiro caractere da parte local + `***@` + domínio em minúsculas (parte local vazia vira `*`);
  3. senão, se casa por inteiro com o padrão de CPF formatado: `***.***.***-**`;
  4. senão: troca todo dígito por `*`, exceto os **2 últimos dígitos**; os demais caracteres ficam.
- `mask_text(text)` mascara **texto livre**, aplicando nesta ordem as substituições abaixo (expressões normativas, módulo `re`, sem flags; uma por linha):

  1. **E-mail** → regra 2 de `mask`:

     ```text
     [A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}
     ```

  2. **CPF formatado** → `***.***.***-**`:

     ```text
     (?<![0-9A-Za-z])\d{3}\.\d{3}\.\d{3}-\d{2}(?![0-9A-Za-z])
     ```

  3. **Onze dígitos soltos** → `***********`:

     ```text
     (?<![0-9A-Za-z])\d{11}(?![0-9A-Za-z])
     ```

  4. **Telefone** (três padrões, nesta ordem) → regra 4 de `mask` aplicada ao trecho casado:

     ```text
     (?<![0-9A-Za-z-])(?:\+?55[\s.-]?)?(?:\(\d{2}\)|\d{2})[\s.-]?9?\d{4}[\s.-]?\d{4}(?![0-9A-Za-z-])
     (?<![0-9A-Za-z-])0?800[\s.-]?\d{3}[\s.-]?\d{4}(?![0-9A-Za-z-])
     \+\d{10,15}(?![0-9A-Za-z])
     ```

- **(ADR-0006) Padrões extras, só para log.** Depois dos quatro grupos normativos acima, `mask_text` aplica, nesta ordem, mais quatro substituições (módulo `re`; `_SEP` = `[\s./\u2013-]`). Existem para pegar o que o log real traz e o normativo deixa passar; não valem como contrato de `normalize_*` nem de `strip_cpf`:

  1. **E-mail com `@` codificado** (`%40`, sem diferenciar maiúsculas) → regra 2 de `mask`, depois de trocar `%40` por `@`:

     ```text
     [A-Za-z0-9._%+\-]+%40[A-Za-z0-9.\-]+\.[A-Za-z]{2,}
     ```

  2. **CPF com separadores variados** (ponto, barra, travessão `–`, hífen ou espaço opcionais entre os blocos) → `***.***.***-**`:

     ```text
     (?<![0-9A-Za-z./\u2013-])\d{3}_SEP?\d{3}_SEP?\d{3}_SEP?\d{2}(?![0-9A-Za-z./\u2013-])
     ```

  3. **Telefone sem DDD, com hífen** (`98765-4321`, `3456-7890`) → regra 4 de `mask`:

     ```text
     (?<![0-9A-Za-z./\u2013-])9?\d{4}[-\u2013]\d{4}(?![0-9A-Za-z./\u2013-])
     ```

  4. **Telefone com variações** (`55` opcional, `0` ou `0xx` antes do DDD, o `9` separado, até dois separadores `_SEP` entre os grupos) → regra 4 de `mask`; a expressão está em `app/core/logging.py` (`_PHONE_EXTRA`) e os casos em `test_logging.py`.

  `_SEP` entra nas expressões por substituição de texto (`_SEP` vale `[\s./\u2013-]`); o código é a fonte da forma exata. CNPJ, UUID, data ISO e decimal continuam intactos (§8).
- **(ADR-0006) `JsonFormatter` mascara a linha final.** Depois de montar o JSON, `format` aplica `mask_text` à **linha inteira**, não só aos campos de texto (pega valor que entrou por `default=str` ou por tipo não textual). Se a máscara quebrar o JSON (por exemplo, atingir um número solto), `format` valida com `json.loads` e, falhando, devolve um JSON só com os campos fixos presentes (`ts`, `level`, `logger`, `event`, `exc_type`, `error_code`) e `"redacted": true`, também mascarado. A saída é sempre JSON válido de uma linha.
- **(ADR-0006) Erro de formatação não sobe a quem loga.** `record.getMessage()` com formato inválido (`logger.info("%d", "x")`, argumentos a mais ou a menos) não levanta no `RedactingFilter` nem no `JsonFormatter`: usa-se `str(record.msg)` sem aplicar os argumentos, mascarado por `mask_text`.
- **(ADR-0006) Nome de campo em minúsculas.** A comparação do nome do campo extra com a lista de campos de contato (`email`, `e_mail`, `telefone`, `phone`, `cpf`, `value`, `normalized_value`, `contact`) é feita com `key.lower()`: `Email`, `CPF` e `Phone` também passam por `mask`. Só `str` e `int` seguem por `mask`; outros tipos passam por `mask_text` recursivo.
- **CNPJ nunca é mascarado** (14 caracteres; é chave de negócio e precisa aparecer no log). UUID, data ISO e valores decimais também não devem ser alterados pelos padrões acima. Mascarar de mais é aceitável; mascarar de menos é defeito.
- Proibido em qualquer trilha: `print` fora de `app/cli.py`, `logging.basicConfig`, logar HTML, corpo de resposta de provedor, linha de CSV ou objeto de modelo inteiro. Logue IDs e contadores.

#### 5.1.5 `app/core/hashing.py`

```python
def value_hash(normalized_value: str, pepper: bytes) -> str: ...
def sha256_hex(data: bytes | str) -> str: ...
```

R7: `value_hash` = `hmac.new(pepper, normalized_value.encode("utf-8"), hashlib.sha256).hexdigest()` (64 hexadecimais minúsculos). A entrada DEVE ser o valor **já normalizado** por `normalize_email` ou `normalize_phone_br`; o tipo do contato não entra no hash (é coluna separada). A assinatura `value_hash(contact_type, normalized_value)` não existe (B08). Nenhuma trilha calcula o hash para **consultar** supressão: passa o valor normalizado ao `SuppressionChecker` (§5.4.7) ou ao repositório, que calculam por dentro. O valor normalizado trafega em memória e nunca é gravado fora de `contacts.normalized_value` nem logado. `pepper` vazio → `ValueError`. `sha256_hex` aceita `str` (codificada em UTF-8) ou `bytes`. Trocar o pepper invalida todos os hashes guardados: é operação de dono, nunca de agente.

#### 5.1.6 `app/core/normalize.py`

Funções puras, sem I/O além da leitura única de `config/free_email_domains.txt` (em cache).

```python
from typing import Literal

class CnpjError(ValueError):
    reason: Literal["CNPJ_FORMAT", "CNPJ_REPEATED", "CNPJ_CHECK_DIGIT"]
    def __init__(self, reason: Literal["CNPJ_FORMAT", "CNPJ_REPEATED", "CNPJ_CHECK_DIGIT"]) -> None: ...

def cnpj_check_digits(base12: str) -> str: ...
def normalize_cnpj(raw: str) -> str: ...
def is_valid_cnpj(raw: str) -> bool: ...
def cnpj_root(cnpj: str) -> str: ...
def cnpj_is_head(cnpj: str) -> bool: ...
def format_cnpj(cnpj: str) -> str: ...

def normalize_fqdn(raw: str) -> str | None: ...
def registrable_domain(raw: str) -> str | None: ...

def normalize_email(raw: str) -> str | None: ...
def email_domain(normalized_email: str) -> str: ...
def is_free_email_domain(domain: str) -> bool: ...

def normalize_phone_br(raw: str) -> str | None: ...

def strip_cpf(text: str) -> str: ...
def contains_cpf(text: str) -> bool: ...
```

Este é o **único** validador e normalizador do projeto (B10). Nenhuma trilha tem cópia (não existe `app/services/ingestion/cnpj.py`, `app.core.cnpj`, `app.core.domains`, `app.core.privacy` nem `app.domain.normalization`). `normalize_email` e `normalize_phone_br` devolvem `None` para entrada inválida, nunca levantam; não existe `normalize_phone_e164`.

**CNPJ (R1, R2).** O CNPJ tem 14 posições: 12 de base (`[0-9A-Z]`) e 2 dígitos verificadores (`[0-9]`). O formato numérico é caso particular do alfanumérico; o algoritmo é um só.

- `normalize_cnpj(raw)`: (1) remove espaços em branco das pontas e todos os caracteres `.`, `/`, `-` e espaço; (2) converte para maiúsculas; (3) se não casar com `^[0-9A-Z]{12}[0-9]{2}$` (classes ASCII explícitas; **não** use `\d` nem `str.isalnum`) → `CnpjError("CNPJ_FORMAT")`; (4) se os 14 caracteres forem iguais → `CnpjError("CNPJ_REPEATED")`; (5) se `cnpj_check_digits(valor[:12]) != valor[12:]` → `CnpjError("CNPJ_CHECK_DIGIT")`; (6) devolve os 14 caracteres. **Não completa zeros à esquerda** (um CNPJ com 13 dígitos é `CNPJ_FORMAT`). A mensagem da exceção é só o código; nunca inclui o valor.
- `cnpj_check_digits(base12)`: valor de cada caractere = `ord(c) - 48` (`'0'`→0 … `'9'`→9, `'A'`→17 … `'Z'`→42). Primeiro dígito: pesos `5,4,3,2,9,8,7,6,5,4,3,2` sobre as 12 posições; `resto = soma % 11`; dígito = `0` se `resto < 2`, senão `11 - resto`. Segundo dígito: pesos `6,5,4,3,2,9,8,7,6,5,4,3,2` sobre as 12 posições mais o primeiro dígito; mesma regra. Devolve os dois dígitos como texto. Vetores de conferência: `112223330001`→`81`; `112223330002`→`62`; `12ABC34501DE`→`35` (exemplo oficial da Receita); `AB12CD340001`→`84`; `ZZ99XX880001`→`10`.
- `is_valid_cnpj(raw)`: `True` se `normalize_cnpj` não levanta.
- `cnpj_root(cnpj)`: 8 primeiros caracteres de um CNPJ **já normalizado**. `cnpj_is_head(cnpj)`: `cnpj[8:12] == "0001"`. `format_cnpj`: `XX.XXX.XXX/XXXX-XX`. As três levantam `ValueError` se a entrada não tiver 14 caracteres.

**Domínio (R3).** Um único extrator em nível de módulo: `tldextract.TLDExtract(suffix_list_urls=(), cache_dir=None, extra_suffixes=("example",))`. Nunca chame `tldextract.extract` (a função global pode buscar a lista na rede).

- `normalize_fqdn(raw)` devolve o **FQDN canônico** ou `None`. Passos: (1) tira espaços das pontas; vazio → `None`; (2) se contém `://`, o esquema (antes de `://`, sem diferenciar maiúsculas) DEVE ser `http` ou `https`, senão `None`; se não contém, prefixe `//`; (3) `urllib.parse.urlsplit(...).hostname` (descarta credenciais, porta, caminho); `ValueError` ou vazio → `None`; (4) minúsculas e sem ponto final; (5) se `ipaddress.ip_address(host)` aceitar → `None`; (6) `idna.encode(host, uts46=True).decode("ascii")`; `idna.IDNAError` → `None`; (7) remove **todos** os prefixos `www.` repetidos do início, até não sobrar nenhum (`www.www.empresa.example` → `empresa.example`) (ADR-0006); (8) cada rótulo DEVE casar com `[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?` e o total ter até 253 caracteres, senão `None`; (9) se o domínio registrável (abaixo) for vazio → `None` (cobre `localhost`, `empresa`, `com.br`).
- **(ADR-0006)** `normalize_fqdn` é **idempotente**: se `normalize_fqdn(x)` devolve `y` não nulo, então `normalize_fqdn(y) == y`. É o passo (7) que garante isso: removendo um prefixo só, `www.www.empresa.example` viraria `www.empresa.example` e uma segunda passada mudaria o resultado.
- `registrable_domain(raw)`: `normalize_fqdn(raw)`; se `None` → `None`; senão `extrator(fqdn).top_domain_under_public_suffix`.
- Consequências que as trilhas DEVEM conhecer: `www.empresa.example` e `empresa.example` são o **mesmo** domínio (`fqdn = "empresa.example"`); `loja.empresa.example` é outro `fqdn` com o mesmo `registrable_domain`; sufixos privados da PSL não contam (`a.blogspot.com` → registrável `blogspot.com`); quem busca a página (T4) tenta `https://<fqdn>/` e trata o `www.` por redirecionamento ou segunda tentativa, conforme a spec 04. O prefixo `www.` existe **só** na URL buscada ou no nome consultado no DNS (a spec 03 testa `www.<fqdn>` como tentativa de host); nunca em `domains.fqdn`, em `registry_records.email_domain` nem em `CandidateDossier.fqdn` (D10, N12).
- O pacote `idna` é dependência direta declarada no `pyproject.toml` (§3.1); não use o codec `"idna"` da biblioteca padrão (é IDNA 2003).

**E-mail (R4).**

- `normalize_email(raw)`: tira espaços das pontas; `email_validator.validate_email(valor, check_deliverability=False)`; em `EmailNotValidError` → `None`; senão devolve `resultado.local_part.lower() + "@" + resultado.ascii_domain.lower()`. Não remove pontos nem sufixo `+tag`. Não desofusca (`contato [arroba] empresa` → `None`): desfazer ofuscação é da T4 (spec 04, ADR-0005), que chama `normalize_email` sobre o resultado e marca o contato com `deobfuscated = true`.
- `email_domain(normalized_email)`: o que vem depois do último `@`.
- `is_free_email_domain(domain)`: `True` se `domain` (minúsculas) **ou** o seu `registrable_domain` está em `config/free_email_domains.txt`.

**Telefone (R5).** `normalize_phone_br(raw)`: `phonenumbers.parse(raw, "BR")`; em `NumberParseException` → `None`; se `not phonenumbers.is_possible_number(n)` → `None`; senão `format_number(n, PhoneNumberFormat.E164)`. Só normaliza; validade, DDD, plano de numeração e tipo de linha são da T6 (`validate_phone`).

**CPF em texto (R6).** Usado pela T1 em razão social e nome fantasia e por T3 e T4 em trecho de página antes de gravar evidência. `strip_cpf(text)` aplica, nesta ordem (módulo `re`; os padrões 1 a 3 sem flags, o 4 com `re.IGNORECASE`):

1. **CPF formatado** (padrão 2 de `mask_text`, §5.1.4):

   ```text
   (?<![0-9A-Za-z])\d{3}\.\d{3}\.\d{3}-\d{2}(?![0-9A-Za-z])
   ```

2. **CPF mascarado** (como a Receita publica o de empresário individual):

   ```text
   \*{3}\.?\d{3}\.?\d{3}-?\*{2}
   ```

3. **Onze dígitos soltos** (padrão 3 de `mask_text`):

   ```text
   (?<![0-9A-Za-z])\d{11}(?![0-9A-Za-z])
   ```

4. **Rótulo `CPF`** imediatamente antes de uma sequência removida pelos padrões 1 a 3. Na implementação, cada sequência removida é trocada pela marca `\x00` e depois se aplica:

   ```text
   (?<![0-9A-Za-z])CPF[\s:.\-]*(?=\x00)
   ```

Cada ocorrência (e cada marca) vira um espaço. Depois: colapsa espaços em branco consecutivos em um e tira os das pontas; **se houve alguma remoção**, apara também os separadores soltos `-`, `/`, `,`, `:` das pontas (e os espaços que sobrarem). Texto sem CPF sai só com os espaços colapsados. Não valida dígito verificador (remove por formato; onze dígitos que não sejam CPF também saem, de propósito). CNPJ de 14 dígitos não é removido. Devolve `str` (não tupla): quem precisa saber se houve remoção chama `contains_cpf(text)`, que é `True` quando algum dos padrões 1 a 3 casa. A sequência removida nunca é logada, devolvida nem repassada.

#### 5.1.7 `app/core/tariffs.py`

```python
from datetime import date
from decimal import Decimal
from pathlib import Path

DEFAULT_TARIFFS_PATH = Path("config/tariffs.toml")

class Tariffs:
    def unit_cost(self, provider: str, operation: str, on: date) -> Decimal: ...
    def cost(self, provider: str, operation: str, units: int, on: date) -> Decimal: ...

def load_tariffs(path: Path = DEFAULT_TARIFFS_PATH) -> Tariffs: ...
```

R10: `load_tariffs` lê com `tomllib`, valida o formato da §3.6 e levanta `ConfigError("…", error_code="CONFIG_TARIFFS_INVALID")` em qualquer violação. `unit_cost` devolve o `usd_per_unit` da entrada de `(provider, operation)` cuja vigência contém `on`; sem entrada → `TariffNotFoundError`. `cost` = `unit_cost * units`, arredondado para 6 casas com `ROUND_HALF_UP` (`Decimal.quantize(Decimal("0.000001"))`); `units < 0` → `ValueError`. **(ADR-0006)** Entrada de `provider` diferente de `"fake"` com `usd_per_unit` igual a zero → `CONFIG_TARIFFS_INVALID` (tarifa zero só vale para `fake`; evita provedor pago que nunca consome orçamento). `unit_cost` e `cost` com `on` do tipo `datetime` (que é subclasse de `date`) → `TypeError`: a vigência é por dia, e comparar `datetime` com `date` daria resultado enganoso. Zero negativo (`-0`) é normalizado para `Decimal(0)`.

#### 5.1.8 `app/core/usage.py`

Canal para o adaptador de um provedor pago informar o consumo real (tokens, créditos) sem mudar a assinatura dos protocolos do README §8.

```python
from contextvars import ContextVar
from dataclasses import dataclass, field
from decimal import Decimal

type MetadataValue = str | int | Decimal


@dataclass
class Charge:
    provider: str
    operation: str
    units: int                                   # unidades reservadas
    estimated_cost_usd: Decimal
    actual_units: int | None = None              # soma das unidades informadas por report (ADR-0006)
    actual_cost_usd: Decimal | None = None       # soma dos custos informados por report (ADR-0006)
    metadata: dict[str, MetadataValue] = field(default_factory=dict)   # (ADR-0006) MetadataValue = str | int | Decimal
    reported: bool = False
    settled: bool = False                        # (ADR-0006) o BudgetGate marca True ao liquidar ou liberar o bloco

    def report(
        self,
        *,
        units: int | None = None,
        actual_cost_usd: Decimal | None = None,
        metadata: dict[str, MetadataValue] | None = None,
    ) -> None: ...                               # valida, SOMA, mescla e marca reported=True (ADR-0006)


current_charge: ContextVar[Charge | None]        # default None


def report_usage(
    *,
    units: int | None = None,
    actual_cost_usd: Decimal | None = None,
    metadata: dict[str, MetadataValue] | None = None,
) -> None: ...                                   # chama current_charge.get().report(...); sem cobrança ativa, não faz nada
```

**Contrato de `Charge.report` (ADR-0006).** O adaptador chama `report_usage` **uma vez por requisição HTTP efetivamente enviada** dentro do mesmo bloco de cobrança (§5.4.3); um bloco pode, portanto, receber várias chamadas. Nesta ordem:

1. Se `settled` é verdadeiro (o bloco já foi liquidado ou liberado) → `RuntimeError`. A mensagem é fixa: não contém unidades, custo, chave nem valor de `metadata`.
2. Validação, antes de alterar qualquer campo (chamada recusada não deixa efeito parcial): `units < 0` → `ValueError`; `actual_cost_usd` negativo ou não finito (`NaN`, `Infinity`; `Decimal.is_finite()` falso) → `ValueError`; `metadata` fora da regra abaixo → `ValueError`.
3. **Soma.** `units` informado: `actual_units = (actual_units or 0) + units`. `actual_cost_usd` informado: `self.actual_cost_usd = (self.actual_cost_usd or Decimal(0)) + actual_cost_usd`. Argumento `None` não altera o campo (se nenhuma chamada informar unidades, `actual_units` continua `None` e vale o reservado, §5.4.8 item 2).
4. **Mescla.** `metadata` informado é mesclado ao que já existe (`dict.update`: a chave repetida fica com o valor mais recente).
5. Marca `reported = True`.

Exemplo: duas requisições no mesmo bloco, `report(units=0, metadata={"http_status": 503})` e depois `report(units=1, metadata={"http_status": 200})` → `actual_units == 1`, `metadata == {"http_status": 200}`.

`metadata` é **minimizado** e **fechado (ADR-0006)**: só as chaves técnicas `model`, `prompt_version`, `input_tokens`, `output_tokens`, `http_status`, `credits`, `reason` e `outcome`. Cada valor é `str` de até 64 caracteres, `int` ou `Decimal` finito. Chave fora da lista ou valor fora disso (outro tipo, `str` com mais de 64 caracteres, `Decimal` não finito) → `ValueError`, cuja mensagem pode citar o nome da chave e **nunca** o valor. Nunca consulta de busca, e-mail, texto de página nem resposta do modelo. O uso completo está em `BudgetGate` (§5.4.8). **(ADR-0006)** No código, a lista de chaves é a constante `_ALLOWED_METADATA_KEYS`, o limite é `_MAX_METADATA_STR = 64` e o tipo de valor é o alias `MetadataValue = str | int | Decimal` (`type MetadataValue`), usado em `Charge.metadata`, `report` e `report_usage`. `bool` é recusado como valor (`ValueError`, ADR-0006 P3), embora seja subclasse de `int`; `float` também é recusado (revisão final). Chave fora da lista: a mensagem é fixa e não cita a chave. `Charge.settled` é do `BudgetGate`; o adaptador nunca o altera.

**(revisão final) `validate_metadata` e valores `str`.** A regra de `metadata` é a função pública `validate_metadata(metadata: dict[str, MetadataValue]) -> None` (antes só `_validate_metadata`, privada; o nome privado continua existindo), usada por `Charge.report`, por `provider_usage.settle_usage` e por `contacts.upsert_contact_check`, para que nenhum caminho grave `metadata` sem a mesma regra. Além dos limites acima, todo valor `str` deve casar `[A-Za-z0-9_.:/-]*` (sem espaço, `@`, `%`, `+` nem acento) **e** `mask_text(valor) == valor` (a redação de log não pode alterá-lo: nada que pareça telefone, CPF ou e-mail). Violação → `ValueError("valor de metadata inválido: <chave>")`, sem o valor. O tipo real de valor é `MetadataValue = str | int | Decimal`; `bool` e `float` são recusados. Onde a spec escrevia `str | int | float | bool` para `metadata_minimized` (`ContactCheckUpsert`, `settle_usage`), vale `MetadataValue`; o tipo `MetaValue` de `app/domain/models.py` (modelos de valor) não muda. **Divergência de anotação:** em `app/repositories/types.py` e na assinatura de `settle_usage` o código mantém a anotação larga `str | int | float | bool` e chama `validate_metadata` em tempo de execução (com `cast` / `type: ignore`); o comportamento é o descrito aqui, a anotação larga é uma pendência registrada (sem efeito de comportamento). (Revisão final 4, N9) `int` com `abs(v) < 10**9` (um telefone ou CPF cabe num `int`; `{"credits": 5511987654321}` → `ValueError`).

#### 5.1.9 `app/core/db.py`

```python
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

def create_engine(database_url: str) -> AsyncEngine: ...
def create_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]: ...
```

`create_engine` = `create_async_engine(database_url, pool_pre_ping=True, hide_parameters=True)`. (ADR-0007, D6) `hide_parameters=True` tira os parâmetros do comando da mensagem das exceções do SQLAlchemy e do log dele: o trecho de página, a URL e o valor normalizado não vazam por esse caminho. Não cobre o texto que o próprio banco devolve; por isso as validações de `add_evidence` e `decide_link` acontecem antes de qualquer SQL (§5.7). `create_session_factory` = `async_sessionmaker(engine, expire_on_commit=False)`. Padrão único de transação em todo o projeto (transações curtas, README §11):

```python
async with deps.session_factory() as session, session.begin():
    ...  # só leituras e escritas no banco; NUNCA rede, NUNCA espera aqui dentro
```

### 5.2 `app/domain/enums.py`

Todos `enum.StrEnum`, nome = valor, nesta ordem de membros. A coluna "Tipo no Postgres" é o nome do tipo `ENUM` nativo criado pela migração (§5.6); "—" significa que o enum não vira tipo no banco.

| Enum Python | Membros (nesta ordem) | Tipo no Postgres |
|---|---|---|
| `Step` | `REGISTRY`, `DOMAIN_FREE`, `DOMAIN_PAID`, `CONTACTS`, `VALIDATE_FREE`, `VALIDATE_PAID` | `step` |
| `JobStatus` | `QUEUED`, `RUNNING`, `PAUSED_BUDGET`, `COMPLETED`, `COMPLETED_WITH_ERRORS`, `FAILED`, `CANCELLED` | `job_status` |
| `JobItemStatus` | `PENDING`, `RUNNING`, `DONE`, `SKIPPED`, `FAILED`, `WAITING_BUDGET`, `CANCELLED` | `job_item_status` |
| `StepOutcome` | `DONE`, `SKIPPED` | — |
| `ImportKind` | `COMPANIES`, `REVIEW_DECISIONS` | `import_kind` |
| `ImportStatus` | `PROCESSING`, `COMPLETED`, `FAILED` | `import_status` |
| `Eligibility` | `PENDING`, `ELIGIBLE`, `INELIGIBLE`, `NOT_IN_REGISTRY` | `eligibility` |
| `RegistryStatus` | `ACTIVE`, `SUSPENDED`, `UNFIT`, `CLOSED`, `VOID` | `registry_status` |
| `EmailDomainKind` | `CORPORATE`, `FREE_PROVIDER`, `SHARED` | `email_domain_kind` |
| `CompanyDomainState` | `PENDING`, `FREE_EXHAUSTED`, `CONFIRMED`, `REVIEW_REQUIRED`, `NOT_FOUND` | `company_domain_state` |
| `DomainLinkStatus` | `CANDIDATE`, `CONFIRMED`, `REJECTED`, `REVIEW_REQUIRED` | `domain_link_status` |
| `DomainLinkKind` | `WEBSITE`, `EMAIL` | `domain_link_kind` |
| `DomainSource` | `INFORMED`, `IMPORT_EMAIL`, `REGISTRY_EMAIL`, `GROUP`, `HEURISTIC`, `SEARCH` | `domain_source` |
| `DecidedBy` | `LLM`, `RULE`, `HUMAN` | `decided_by` |
| `DnsStatus` | `NOT_CHECKED`, `RESOLVES`, `NXDOMAIN`, `NO_ADDRESS`, `TEMPORARY_ERROR` | `dns_status` |
| `MxStatus` | `NOT_CHECKED`, `HAS_MX`, `IMPLICIT_MX`, `NULL_MX`, `NO_MX`, `TEMPORARY_ERROR` | `mx_status` |
| `SharedReason` | `REGISTRY_ROOT_COUNT`, `LINK_ROOT_COUNT`, `MANUAL` | `shared_reason` |
| `EvidenceSourceType` | `PAGE_TEXT`, `MAILTO`, `TEL`, `STRUCTURED_DATA` | `evidence_source_type` |
| `EvidenceKind` | `CNPJ_EXACT`, `CNPJ_SAME_ROOT`, `CNPJ_OTHER_ROOT`, `NAME_MATCH`, `CITY_STATE`, `ADDRESS`, `AREA_CODE`, `CONTACT_PUBLISHED` | `evidence_kind` |
| `ContactType` | `EMAIL`, `PHONE` | `contact_type` |
| `ContactOrigin` | `IMPORT`, `SITE`, `REGISTRY` | `contact_origin` |
| `Department` | `HUMAN_RESOURCES`, `TECHNOLOGY`, `FINANCE`, `TAX`, `ACCOUNTING`, `SALES`, `PROCUREMENT`, `LEGAL`, `ADMIN`, `CUSTOMER_SERVICE`, `GENERAL`, `UNKNOWN` | `department` |
| `EmailCheckStatus` | `NOT_CHECKED`, `SYNTAX_INVALID`, `DOMAIN_INVALID`, `DELIVERABLE`, `UNDELIVERABLE`, `CATCH_ALL`, `UNKNOWN`, `TEMPORARY_ERROR` | — (coluna `VARCHAR` com `CHECK`) |
| `PhoneCheckStatus` | `INVALID`, `FORMAT_VALID`, `UNKNOWN` | — (coluna `VARCHAR` com `CHECK`) |
| `PhoneLineType` | `FIXED`, `MOBILE`, `TOLL_FREE`, `UNKNOWN` | `phone_line_type` |
| `SuppressionReason` | `OPPOSITION`, `BLOCK` | `suppression_reason` |
| `MatchDecision` | `CONFIRMED`, `REVIEW_REQUIRED`, `REJECTED` | — |
| `FetchStatus` | `OK`, `HTTP_ERROR`, `BLOCKED_ROBOTS`, `BLOCKED_SSRF`, `TOO_LARGE`, `UNSUPPORTED_MIME`, `TOO_MANY_REDIRECTS`, `TIMEOUT`, `NETWORK_ERROR` | — |
| `PageKind` | `HOME`, `CONTACT`, `ABOUT`, `CAREERS`, `SUPPORT`, `PRIVACY`, `OTHER` | — |
| `IdentityBasis` | `CNPJ_EXACT`, `HUMAN_REVIEW`, `IMPORTED`, `CNPJ_ROOT`, `TWO_SIGNALS`, `LLM_CORROBORATED`, `NONE` | — |

Valores e nomes que **não existem** (B11, A02, A03; as specs das trilhas usam os desta tabela): `RegistryStatus.UNKNOWN` (situação que a spec 02 não reconhece é erro de carga, não valor de enum); `EmailDomainKind.NONE` (sem domínio, as colunas `email_domain` e `email_domain_kind` ficam nulas, e o `CHECK email_kind` exige as duas juntas); `Eligibility.INACTIVE` e `Eligibility.ACTIVE` (são `INELIGIBLE` e `ELIGIBLE`); `StepOutcome.FAILED_RETRYABLE`, `FAILED_PERMANENT` e `WAITING_BUDGET` (falha e falta de saldo são exceções, §5.4.10); `DnsStatus.RESOLVED` e `HostStatus` (é `DnsStatus.RESOLVES`); `CompanyEligibility`, `DomainLinkSource`, `DomainKind`, `DomainState`, `LineType`, `ContactSourceKind` (são `Eligibility`, `DomainSource`, `DomainLinkKind`, `CompanyDomainState`, `PhoneLineType`, `EvidenceSourceType`); `EvidenceKind.LOCALITY`, `DDD`, `CONTACT` (são `CITY_STATE`, `AREA_CODE`, `CONTACT_PUBLISHED`); `EvidenceSourceType.SITE_PAGE`, `JSON_LD`, `TEXT`, `IMPORT` (são `PAGE_TEXT`, `STRUCTURED_DATA`, `PAGE_TEXT`; contato importado não tem evidência); `SharedReason.ROOT_THRESHOLD` (é `LINK_ROOT_COUNT`).

Significados que não são óbvios:

- `Eligibility` (D03): `PENDING` = ainda não cruzada com o cadastro; `ELIGIBLE` = situação `ACTIVE`; `INELIGIBLE` = `SUSPENDED`, `UNFIT`, `CLOSED` ou `VOID`; `NOT_IN_REGISTRY` = CNPJ ausente do snapshot carregado. **`NOT_IN_REGISTRY` encerra o pipeline sem custo, como `INELIGIBLE`** (D02; leitura conservadora de "encerrar empresas não ativas sem chamada paga"): o handler de `REGISTRY` devolve `next_step=None` (§5.5). O erro `REGISTRY_LOAD_STALE` da spec 02 (snapshot defasado) é mantido e é dela.
- `ContactOrigin` (ADR-0005): `IMPORT` = veio no CSV do operador (contato da empresa); `SITE` = publicado em página de um domínio (contato do domínio, com evidência); `REGISTRY` = e-mail ou telefone 1 ou 2 do estabelecimento no cadastro da Receita (contato da empresa, sem evidência; gravado pela carga da T2). Não confundir com `Step.REGISTRY` (etapa) nem com `DomainSource.REGISTRY_EMAIL` (origem de candidato de domínio).
- `RegistryStatus`: `ACTIVE` ativa, `SUSPENDED` suspensa, `UNFIT` inapta, `CLOSED` baixada, `VOID` nula. O mapeamento dos códigos do arquivo da Receita é da spec 02.
- `JobItemStatus` (D04): `PENDING` cobre "nunca rodou" e "aguardando nova tentativa" (`next_retry_at` no futuro). `WAITING_BUDGET` = etapa paga estacionada por falta de saldo; não volta a rodar neste job (README §10: retomar é criar outro job). É o resíduo que `GET /jobs/{id}` mostra em `progress`, sem a T8 inferir nada. `DONE`, `SKIPPED`, `FAILED`, `WAITING_BUDGET` e `CANCELLED` são **terminais** para o job.
- `JobStatus.PAUSED_BUDGET` (D04, A16): o job entra nele na primeira cobrança recusada e **não sai** (não volta a `RUNNING`, não vira `COMPLETED`); só pode ir a `CANCELLED` ou `FAILED`. As etapas gratuitas continuam, **inclusive a semeadura**: job `PAUSED_BUDGET` com `seeded_at` nulo continua sendo semeado (ADR-0004, 07 Q9; a etapa `REGISTRY` é gratuita, e sem isso o job pausado nunca terminaria). Quando a condição de fim abaixo é satisfeita, o worker grava `finished_at` (`mark_job_finished`) e o job, ainda `PAUSED_BUDGET`, deixa de ocupar vaga de `MAX_CONCURRENT_JOBS`. Para `GET /jobs/{id}`: `status = PAUSED_BUDGET` com `finished_at` preenchido significa "terminou o que era gratuito; o resíduo pago está em `WAITING_BUDGET`". `PAUSED_BUDGET` **não** está em `TERMINAL_JOB_STATUSES`.
- **Condição de fim do job (V06; única, R32).** A frase abaixo é a definição; §5.9, R32 e a spec 07 (R15, R16) a citam literalmente e não a reescrevem:

  > Um job terminou o trabalho quando `seeded_at` está preenchido e nenhum item dele está `PENDING` nem `RUNNING`; nesse instante o job `RUNNING` vai a `COMPLETED` (ou a `COMPLETED_WITH_ERRORS`, se tem item `FAILED`) e o job `PAUSED_BUDGET` recebe `finished_at` sem mudar de status.

  A contagem é a de `count_items_by_status` (todas as etapas, pagas e gratuitas); `has_open_free_items` **não** é a condição de fim. A frase vale para job pausado porque nele nenhum item pago fica `PENDING` nem preso em `RUNNING` (R33): o que estava pendente é estacionado na pausa, o que nasce depois já nasce `WAITING_BUDGET`, o que volta de uma tentativa é estacionado por `schedule_retry`, e o que ficou `RUNNING` com a posse vencida (worker morto) é estacionado pela varredura `park_paid_items` antes de a condição ser avaliada (§5.7). Item pago ainda em execução dentro do prazo de posse segura o fim do job até gravar o desfecho ou a posse vencer.
- **Etapa paga estacionada encerra a cadeia da empresa naquele job (ADR-0004, 07 Q8).** Item `DOMAIN_PAID` (ou `VALIDATE_PAID`) em `WAITING_BUDGET` não gera etapa posterior. Consequência: a empresa cujo `DOMAIN_PAID` ficou `WAITING_BUDGET` não recebe `CONTACTS` nem `VALIDATE_FREE` naquele job, então **os contatos importados dela não são validados nele**; ficam para o job seguinte sobre a mesma importação. É a exceção à regra de Q3 (§15).
- `IdentityBasis` (B07): base da confiança de identidade de um contato, entrada do score. A ordem dos membros é a ordem decrescente de força. Derivação em §5.4.11.
- `DecidedBy`: a ordem dos membros é a ordem crescente de autoridade (`LLM` < `RULE` < `HUMAN`), usada em R26.
- `DomainSource`: a ordem dos membros é a ordem decrescente de força (`INFORMED` é a mais forte, `SEARCH` a mais fraca), usada em R16.
- `MxStatus`: `IMPLICIT_MX` = sem registro MX mas com A/AAAA (fallback implícito); `NULL_MX` = registro `MX 0 .` (o domínio declara que não recebe e-mail); `NO_MX` = domínio existe, sem MX e sem endereço.
- `EmailCheckStatus.NOT_CHECKED` = passou pelas validações gratuitas e a entregabilidade ainda não foi verificada.

### 5.3 `app/domain/constants.py`

```python
from typing import NamedTuple

from app.domain.enums import DecidedBy, DomainSource, JobItemStatus, JobStatus, Step

RULE_VERSION_UNSET = "unset"
EVIDENCE_EXCERPT_MAX_CHARS = 300
REJECTED_REPORT_MAX_ENTRIES = 10_000
REVIEW_MAX_ROWS = 50_000              # linhas de dados do CSV de decisões (uma transação)

# worker (T7). São constantes, não variáveis de ambiente: nenhuma entra no .env.example.
JOB_ITEM_LEASE_SECONDS = 420          # prazo de posse de um item reservado
STEP_TIMEOUT_SECONDS = 330            # teto de uma execução de handler; DEVE ser < JOB_ITEM_LEASE_SECONDS
JOB_ITEM_MAX_ATTEMPTS = 3             # README §11
SEED_PAGE_SIZE = 500                  # README §11 (500 a 1.000)
RETRY_BASE_SECONDS = 2.0
RETRY_MAX_SECONDS = 300.0
RETRY_AFTER_MAX_SECONDS = 3600.0      # teto para Retry-After informado por terceiros
WORKER_IDLE_SLEEP_SECONDS = 1.0
SHUTDOWN_GRACE_SECONDS = 30.0
RATE_LIMIT_MAX_HOSTS = 10_000

# DNS e verificador (T6)
DNS_TIMEOUT_SECONDS = 3.0             # por consulta
DNS_LIFETIME_SECONDS = 6.0            # total, com as tentativas
MILLIONVERIFIER_TIMEOUT_SECONDS = 20.0

# API (T8)
MAX_UPLOAD_BYTES = 10_485_760         # 10 MiB
MAX_JSON_BODY_BYTES = 65_536
EXPORT_PAGE_SIZE = 500


class ProviderLimit(NamedTuple):
    rate_per_second: float
    burst: int
    max_concurrency: int


DEFAULT_PROVIDER_LIMIT = ProviderLimit(1.0, 1, 1)
PROVIDER_LIMITS: dict[str, ProviderLimit] = {      # chave = atributo name do provedor
    "fake": ProviderLimit(1000.0, 1000, 100),
    "brave": ProviderLimit(1.0, 1, 1),
    "openai": ProviderLimit(2.0, 2, 2),
    "millionverifier": ProviderLimit(5.0, 5, 5),
}

STEP_ORDER: tuple[Step, ...] = (
    Step.REGISTRY, Step.DOMAIN_FREE, Step.DOMAIN_PAID,
    Step.CONTACTS, Step.VALIDATE_FREE, Step.VALIDATE_PAID,
)
STEP_PRIORITY: dict[Step, int] = {s: i for i, s in enumerate(STEP_ORDER)}   # 0..5; maior roda antes
PAID_STEPS: frozenset[Step] = frozenset({Step.DOMAIN_PAID, Step.VALIDATE_PAID})

TERMINAL_ITEM_STATUSES: frozenset[JobItemStatus] = frozenset({
    JobItemStatus.DONE, JobItemStatus.SKIPPED, JobItemStatus.FAILED,
    JobItemStatus.WAITING_BUDGET, JobItemStatus.CANCELLED,
})
TERMINAL_JOB_STATUSES: frozenset[JobStatus] = frozenset({
    JobStatus.COMPLETED, JobStatus.COMPLETED_WITH_ERRORS, JobStatus.FAILED, JobStatus.CANCELLED,
})

DECIDED_BY_AUTHORITY: dict[DecidedBy | None, int] = {
    None: 0, DecidedBy.LLM: 1, DecidedBy.RULE: 2, DecidedBy.HUMAN: 3,
}
DOMAIN_SOURCE_STRENGTH: dict[DomainSource, int] = {
    DomainSource.INFORMED: 6, DomainSource.IMPORT_EMAIL: 5, DomainSource.REGISTRY_EMAIL: 4,
    DomainSource.GROUP: 3, DomainSource.HEURISTIC: 2, DomainSource.SEARCH: 1,
}

OPERATION_SEARCH = "search"
OPERATION_MATCH = "match"
OPERATION_VERIFY = "verify"
OPERATIONS: frozenset[str] = frozenset({OPERATION_SEARCH, OPERATION_MATCH, OPERATION_VERIFY})
PROVIDER_LOCAL = "local"              # contact_checks.provider das validações gratuitas
```

Notas sobre as constantes acrescentadas em 2026-12-21:

- `STEP_TIMEOUT_SECONDS = 330` e `JOB_ITEM_LEASE_SECONDS = 420`: o pior crawl da spec 04 é cerca de 3 redirecionamentos × 6 requisições × 15 s = 270 s; a etapa precisa de mais que isso e de menos que a posse. Os valores 240 e 300 presumidos pela spec 07 não fechavam.
- `PROVIDER_LIMITS` são valores iniciais conservadores, **não conferidos** na documentação dos provedores: T3 e T6 conferem o limite real do plano contratado, registram em `docs/provider-contracts.md` e pedem o ajuste (§12). Provedor ausente do mapa usa `DEFAULT_PROVIDER_LIMIT`.
- Não há variável de servidores DNS: o resolvedor real usa os do sistema. `DNS_NAMESERVERS`, `MAX_ITEM_ATTEMPTS` e as demais variáveis presumidas pelas specs 06, 07 e 08 **não** existem em `Settings`; valem as constantes acima (`JOB_ITEM_MAX_ATTEMPTS` é o nome).
- `import` de `NamedTuple` vem de `typing`.

#### 5.3.1 `app/domain/counters.py` (catálogo fechado de contadores)

```python
from collections.abc import Mapping

COUNTER_MAX_VALUE = 2**31 - 1         # (revisão final) teto de cada valor
COUNTER_KEY_PATTERN = r"^[a-z0-9_]+(\.[a-z0-9_]+)+$"
COUNTER_KEYS: frozenset[str]          # todas as chaves da tabela de §10, já expandidas pelos enums

def is_counter_key(key: str) -> bool: ...                       # key in COUNTER_KEYS
def validate_counters(counters: Mapping[str, int]) -> None: ... # ValueError na primeira violação
```

`COUNTER_KEYS` é montado no próprio módulo a partir da tabela de §10: as chaves literais mais as famílias expandidas (`domain.confirmed.<DomainSource em minúsculas>`, `contacts.department.<Department em minúsculas>`, `email.status.<EmailCheckStatus em minúsculas>`, `phone.status.<PhoneCheckStatus em minúsculas>`). `validate_counters` levanta `ValueError("unknown counter key: <chave>")` para chave fora do catálogo e `ValueError("invalid counter value: <chave>")` para valor que não seja `int` (o tipo exato; `bool` é recusado), seja negativo ou passe de `COUNTER_MAX_VALUE = 2**31 - 1` (revisão final: o teto vale por valor somado, para caber no parâmetro inteiro do banco). Quem valida: `StepResult` (na construção, §5.4.1) e `repositories.jobs.increment_counters` (§5.7). Assim uma chave errada falha no teste de unidade da própria trilha, em vez de virar uma métrica que lê zero em silêncio (B14, R28). Chave nova é pedido à Fase 0 (§12).

### 5.4 `app/domain/models.py` e `app/domain/ports.py`

#### 5.4.1 Modelos de valor (`app/domain/models.py`)

Todos herdam de `ValueModel` (`frozen=True`, `extra="forbid"`). Coleções são `tuple[...]`, nunca `list`. Campos sem valor padrão são obrigatórios.

```python
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.domain.enums import (
    ContactOrigin, ContactType, Department, DnsStatus, DomainLinkKind, DomainSource,
    EmailCheckStatus, EvidenceKind, EvidenceSourceType, FetchStatus, IdentityBasis,
    MatchDecision, MxStatus, PageKind, PhoneCheckStatus, PhoneLineType, Step, StepOutcome,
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
    cnpj: str                       # 14 caracteres, normalizado
    cnpj_root: str                  # 8 caracteres
    legal_name: str | None = None   # já sem CPF (strip_cpf)
    trade_name: str | None = None
    city: str | None = None
    state: str | None = None        # UF, 2 letras maiúsculas


class Evidence(ValueModel):
    id: str                         # único dentro do dossiê; "ev_001", "ev_002"… ou o UUID já gravado
    kind: EvidenceKind
    source_type: EvidenceSourceType
    source_url: str
    excerpt: Excerpt                # trecho mínimo; nunca a página inteira
    captured_at: datetime


class CandidateDossier(ValueModel):
    candidate_id: str               # único dentro da chamada; "dom_001"…
    fqdn: str                       # FQDN canônico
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
    final_url: str                  # depois dos redirecionamentos; igual a requested_url se não houve
    status: FetchStatus
    http_status: int | None = None
    content_type: str | None = None
    text: str | None = None         # corpo decodificado; só quando status == OK
    fetched_at: datetime
    retry_after_seconds: float | None = None
    needs_js: bool = False          # True só com status == OK: a página depende de JavaScript (regra da spec 04)


class HostResolution(ValueModel):
    fqdn: str
    status: DnsStatus               # nunca NOT_CHECKED
    addresses: tuple[str, ...] = () # IPv4/IPv6 em texto; vazio se status != RESOLVES


class MxHost(ValueModel):
    priority: int
    exchange: str                   # minúsculas, sem ponto final


class MxResolution(ValueModel):
    fqdn: str
    status: MxStatus                # nunca NOT_CHECKED
    hosts: tuple[MxHost, ...] = ()  # ordenado por priority; vazio se status não for HAS_MX


class EmailVerificationResult(ValueModel):
    email: str                      # normalizado
    status: EmailCheckStatus        # só DELIVERABLE, UNDELIVERABLE, CATCH_ALL, UNKNOWN ou TEMPORARY_ERROR
    provider: str                   # igual ao atributo name do verificador
    checked_at: datetime
    metadata_minimized: dict[str, MetaValue] = Field(default_factory=dict)


class PhoneValidationResult(ValueModel):
    e164: str | None                # None quando status == INVALID
    status: PhoneCheckStatus
    line_type: PhoneLineType = PhoneLineType.UNKNOWN


# ---------- contatos ----------

class ExtractedContact(ValueModel):
    """Contato encontrado numa página, antes de ser gravado. Entrada do ContactClassifier.

    É o tipo que as specs 04 e 05 chamavam de ContactCandidate (nome que não existe).
    """
    type: ContactType
    normalized_value: str           # normalize_email / normalize_phone_br
    page_url: str
    page_kind: PageKind | None = None   # None = tipo de página não identificado
    source_type: EvidenceSourceType
    context: Excerpt = ""           # texto visível ao redor (rótulo, título da seção); sem dado pessoal.
                                    # É o campo que as specs 04 e 05 chamavam de label
    structured_hint: str | None = None          # contactType / @type do dado estruturado, quando houver
    site_registrable_domain: str | None = None  # domínio registrável do site onde o contato foi publicado
    looks_personal: bool = False    # e-mail com cara de pessoa física (decisão da T4, spec 04 R24); ADR-0005
    deobfuscated: bool = False      # o valor foi obtido desfazendo ofuscação (T4); ADR-0005


class ContactClassification(ValueModel):
    department: Department
    confidence: Confidence
    rule_id: str | None = None      # identificador da regra que decidiu; None quando UNKNOWN


class ContactScoreInput(ValueModel):
    """Entrada de score_contact (T5), montada pela T8 na exportação. Campos da spec 05."""
    contact_type: ContactType
    origin: ContactOrigin | None    # None = sem origem demonstrável (score 0)
    has_evidence: bool              # contato de site tem evidence_id com URL e trecho
    suppressed: bool
    identity_basis: IdentityBasis   # derivação em §5.4.11
    published_on_company_domain: bool
    check_status: EmailCheckStatus | PhoneCheckStatus | None   # None = sem linha em contact_checks
    check_expires_at: datetime | None                          # contact_checks.expires_at; None = não vence
    now: datetime                   # instante da exportação (deps.clock.now())
    department: Department
    department_confidence: float = Field(ge=0.0, le=1.0)
    looks_personal: bool = False    # contacts.looks_personal (ADR-0005); opcional, o uso é da spec 05
    deobfuscated: bool = False      # contacts.deobfuscated (ADR-0005); opcional, o uso é da spec 05


# ---------- revisão manual (T1 lê, T8 valida e aplica) ----------

class ReviewDecisionRow(ValueModel):
    """Uma linha de dados do CSV de decisões, com os textos crus. Montada pela T1; nada é validado aqui."""
    line: int = Field(ge=2)         # número da linha no arquivo (1 é o cabeçalho)
    company_domain_id: str          # texto cru da coluna company_domain_id (strip)
    decision_raw: str               # texto cru da coluna decisao (strip); pode ser vazio
    note: str | None = None         # coluna motivo_decisao, sem o apóstrofo inicial; None se vazia


class ReviewRowOutcome(ValueModel):
    line: int
    result: Literal["applied", "unchanged", "skipped", "rejected"]
    reason: str | None = None       # error_code REVIEW_*; só quando result == "rejected"


class ReviewDecisionReport(ValueModel):
    applied: int
    unchanged: int
    skipped: int
    rejected: int
    outcomes: tuple[ReviewRowOutcome, ...]   # um por linha recebida, na ordem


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
    attempt: int = Field(ge=1)      # 1 na primeira execução


class StepResult(ValueModel):
    outcome: StepOutcome
    next_step: Step | None = None
    counters: dict[str, int] = Field(default_factory=dict)   # validado por validate_counters (§5.3.1)


# ---------- resumos devolvidos por serviços ----------

class ImportSummary(ValueModel):
    import_id: UUID
    row_count: int
    accepted_count: int
    rejected_count: int
    already_imported: bool = False  # True = arquivo já importado e COMPLETED; nada foi regravado


class RegistryLoadSummary(ValueModel):
    snapshot: str                   # "YYYY-MM"
    files_read: int
    rows_scanned: int
    rows_matched: int


class JobEstimate(ValueModel):
    """Corpo da resposta de POST /jobs com estimate_only (README §10)."""
    companies: int
    by_step: dict[Step, int]
    estimated_cost_usd: dict[str, Decimal]   # chaves: "search", "llm", "email_verification", "total"
    assumptions: tuple[str, ...]


class EvalReport(ValueModel):
    total: int
    auto_confirmed: int
    auto_confirmed_correct: int
    precision: float | None         # None quando auto_confirmed == 0 (sem divisão por zero)
    coverage: float
    review_fraction: float
    cost_usd: Decimal
```

Notas (2026-12-21):

- `StepResult` não tem `continue_pipeline` nem `error_code`: encerrar a cadeia é `next_step=None`; erro é exceção (§5.4.10). `StepContext` não carrega `company` nem `session`: o handler lê a empresa com `get_company` e abre as próprias sessões.
- `StepResult` tem um validador (`model_validator(mode="after")`) que chama `validate_counters(self.counters)`; o `ValueError` vira `ValidationError` do pydantic.
- `ImportSummary` não leva `sha256`, `filename` nem contadores de aviso: a T8 lê `sha256`, `filename` e o relatório da linha de `imports` (`get_import`); o detalhe da importação vai para log.
- `RegistryLoadSummary` tem só os quatro campos; o detalhe da carga (linhas antigas ignoradas, domínios inválidos etc.) vai para log.
- `EmailVerificationResult` não tem `billable` nem `reason`: "cobrado ou não" é informado pelo adaptador com `report_usage(units=0)` ou `report_usage(units=1)` dentro do bloco `charge` (§5.4.8); o motivo técnico vai em `metadata_minimized["reason"]`.

#### 5.4.2 Protocolos (`app/domain/ports.py`)

Todos os protocolos são `typing.Protocol` sem `@runtime_checkable` (a conformidade é verificada pelo mypy; ninguém usa `isinstance` com protocolo).

```python
from collections.abc import Sequence
from contextlib import AbstractAsyncContextManager
from decimal import Decimal
from typing import Protocol
from uuid import UUID

from app.core.usage import Charge
from app.domain.enums import ContactType, Step
from app.domain.models import (
    CandidateDossier, CompanyIdentity, ContactClassification, EmailVerificationResult,
    ExtractedContact, FetchedPage, HostResolution, MatchResult, MxResolution, SearchResult,
    StepContext, StepResult,
)


class SearchProvider(Protocol):
    name: str
    async def search(self, query: str, *, limit: int = 10) -> list[SearchResult]: ...


class CompanyMatcher(Protocol):
    name: str
    async def match(
        self, company: CompanyIdentity, candidates: list[CandidateDossier]
    ) -> list[MatchResult]: ...


class EmailVerifier(Protocol):
    name: str
    async def verify(self, email: str) -> EmailVerificationResult: ...


class PageFetcher(Protocol):
    async def fetch(self, url: str) -> FetchedPage: ...


class DnsResolver(Protocol):
    async def resolve_host(self, fqdn: str) -> HostResolution: ...
    async def resolve_mx(self, fqdn: str) -> MxResolution: ...


class ContactClassifier(Protocol):
    def classify(self, contact: ExtractedContact) -> ContactClassification: ...


class SuppressionChecker(Protocol):
    async def is_suppressed(self, contact_type: ContactType, normalized_value: str) -> bool: ...
    async def filter_suppressed(
        self, items: Sequence[tuple[ContactType, str]]
    ) -> set[tuple[ContactType, str]]: ...


class BudgetGate(Protocol):
    def charge(
        self, *, job_id: UUID | None, provider: str, operation: str, units: int = 1
    ) -> AbstractAsyncContextManager[Charge]: ...
    async def remaining(self, job_id: UUID) -> Decimal: ...


class RateLimits(Protocol):
    def host(self, host: str) -> AbstractAsyncContextManager[None]: ...
    def provider(self, provider: str) -> AbstractAsyncContextManager[None]: ...
    def exclusive(self, key: str) -> AbstractAsyncContextManager[None]: ...
    def defer_provider(self, provider: str, seconds: float) -> None: ...


class ReviewApplier(Protocol):
    async def __call__(
        self, session: AsyncSession, rows: Sequence[ReviewDecisionRow], *, now: datetime
    ) -> ReviewDecisionReport: ...


class StepHandler(Protocol):
    step: Step
    async def handle(self, ctx: StepContext) -> StepResult: ...
```

`ports.py` importa também `datetime`, `AsyncSession` (`sqlalchemy.ext.asyncio`), `ReviewDecisionRow` e `ReviewDecisionReport`. Não existem `BudgetGate.reserve`, `reconcile`, `release` nem o tipo `Reservation` (B02): o único método de cobrança é `charge`.

Semântica obrigatória de cada protocolo (vale para a implementação real **e** para o fake):

#### 5.4.3 `SearchProvider` (real: T3)

- `name`: minúsculas, igual ao `provider` das tarifas (`"brave"`, `"fake"`).
- Devolve no máximo `limit` resultados, com `position` crescente a partir de 1. Lista vazia é resposta válida.
- Erros: só `ProviderTemporaryError`, `ProviderRateLimitedError`, `ProviderPermanentError`, `ProviderAuthError`.
- Não grava nada no banco, não loga a consulta nem os resultados, não faz retry (retry é do worker).
- Chama `report_usage(...)` uma vez por requisição HTTP efetivamente enviada.

#### 5.4.4 `CompanyMatcher` (real: T3)

- Devolve **exatamente um** `MatchResult` por candidato recebido, na mesma ordem, com o mesmo `candidate_id`. `candidates` vazio → `[]` sem chamar o provedor.
- Todo `evidence_ids` DEVE existir em `candidate.evidence` do candidato correspondente. O adaptador real valida a resposta do modelo com `MatchResult` (sem campos extras); resposta inválida, ID de candidato ou de evidência inexistente → o adaptador devolve, para aquele candidato, `MatchResult(decision=REVIEW_REQUIRED, confidence=0.0, reasons=("MATCHER_INVALID_RESPONSE",))`. Nunca levanta por resposta malformada do modelo; levanta só os quatro erros de provedor.
- `CONFIRMED` devolvido pelo matcher **não** é decisão final: o portão determinístico do README §7 fica no serviço da T3, depois da chamada.
- Recebe só `CompanyIdentity` e `CandidateDossier`. Texto de página é dado não confiável, nunca instrução.
- Chama `report_usage(units=…, actual_cost_usd=…, metadata={"model": …, "prompt_version": …, "input_tokens": …, "output_tokens": …})`.

#### 5.4.5 `EmailVerifier` (real: T6)

- `email` chega normalizado. `status` do resultado ∈ {`DELIVERABLE`, `UNDELIVERABLE`, `CATCH_ALL`, `UNKNOWN`, `TEMPORARY_ERROR`}. Catch-all e unknown nunca viram `DELIVERABLE`.
- Resposta temporária **do serviço sobre aquele endereço** vira `status=TEMPORARY_ERROR` (resultado, não exceção). Falha **da chamada** (rede, 5xx, 429, 401) vira o erro de provedor correspondente.
- Não consulta supressão nem validade: isso é do handler, antes de chamar.

#### 5.4.6 `PageFetcher` (real: T4) e `DnsResolver` (real: T6)

- `PageFetcher.fetch` **nunca levanta** por causa do destino: toda falha esperada é um `FetchStatus` (`HTTP_ERROR` com `http_status`, `BLOCKED_ROBOTS`, `BLOCKED_SSRF`, `TOO_LARGE`, `UNSUPPORTED_MIME`, `TOO_MANY_REDIRECTS`, `TIMEOUT`, `NETWORK_ERROR`). `text` só vem preenchido com `status == OK`. Em 429/503 com `Retry-After`, preenche `retry_after_seconds`. Quem decide se a falha é retentável é o handler que chamou, **sempre** por `app.domain.fetching.is_retryable` (abaixo), nunca por tabela própria.
- `FetchedPage` é a única forma do resultado (B05): não há `status_code`, `error`, `FetchError` nem `FetchErrorCode` no contrato. A T4 pode ter códigos internos mais finos (os 21 da spec 04), desde que cada um seja mapeado para um dos 9 `FetchStatus` antes de sair de `fetch`; o código fino vai só para log e para `crawl.fetch_errors`.
- `needs_js`: preenchido pelo fetcher real (a regra de detecção é da spec 04, aplicada ao corpo já baixado). Só pode ser `True` com `status == OK`. Quem recebe `needs_js=True` (T3 ao ler a página de um candidato, T4 no crawl) chama `repositories.domains.mark_needs_js`, soma `crawl.needs_js` e segue adiante sem tratar a página como evidência ausente definitiva (README §6.5).

```python
# app/domain/fetching.py
from app.domain.enums import FetchStatus

RETRYABLE_HTTP_STATUSES: frozenset[int] = frozenset({408, 425, 429, 500, 502, 503, 504})

def is_retryable(status: FetchStatus, http_status: int | None = None) -> bool: ...
```

`is_retryable`: `TIMEOUT` e `NETWORK_ERROR` → `True`; `HTTP_ERROR` → `http_status in RETRYABLE_HTTP_STATUSES`; todos os demais (`OK`, `BLOCKED_ROBOTS`, `BLOCKED_SSRF`, `TOO_LARGE`, `UNSUPPORTED_MIME`, `TOO_MANY_REDIRECTS`) → `False`. O handler que decide repetir levanta `RetryableError` com código próprio e repassa `retry_after_seconds`.
- A implementação real aplica todas as defesas de SSRF do README §14, os limites de tamanho, tempo, redirecionamento e MIME, o robots.txt e `RateLimits.host`. Quem chama `fetch` não reimplementa nada disso.
- `DnsResolver` **nunca levanta**: falha temporária é `status=TEMPORARY_ERROR`. `fqdn` chega canônico. `resolve_mx` aplica: MX presente → `HAS_MX`; `MX 0 .` → `NULL_MX`; sem MX e com A/AAAA → `IMPLICIT_MX`; sem MX e sem endereço → `NO_MX`; domínio inexistente → `NO_MX` (e `resolve_host` devolve `NXDOMAIN`).

#### 5.4.7 `ContactClassifier` (real: T5) e `SuppressionChecker` (real: T8)

- `ContactClassifier.classify` é **síncrona e pura** (regras; sem I/O, sem LLM). Sempre devolve um resultado; sem regra aplicável → `department=UNKNOWN`, `confidence=0.0`, `rule_id=None` (nos demais casos `rule_id` é sempre preenchido). `PageKind.OTHER` e `page_kind=None` não inferem departamento.
- **"Cara de pessoa física" é decisão da T4, não do classificador (D06), e desde o ADR-0005 é marcação, não filtro.** A extração (spec 04, regra R24, módulo `personal.py`) decide **antes** de chamar `classify` e preenche `ExtractedContact.looks_personal`. O contato marcado **é** classificado e **é** gravado (`ContactUpsert.looks_personal = True`), e soma `contacts.personal`. `ContactClassification` não tem `looks_personal`: o classificador não decide isso, só pode ler o campo de `ExtractedContact`. O mesmo vale para `deobfuscated` (a T4 desfaz a ofuscação, marca, grava e soma `contacts.deobfuscated`). A heurística de pessoa física **não** está em `app.core`: T1 (origem `IMPORT`) e T2 (origem `REGISTRY`) não a aplicam e gravam `looks_personal = False`, que nesses contatos significa "não avaliado" (Q19).
- Campos de `ExtractedContact` que as regras da T5 leem: `structured_hint` (regra `structured`), `site_registrable_domain` (regra `local-brand`), `context` (regras de rótulo) e `page_kind` (regra `page-kind`). A T4 preenche todos os que tiver.
- Contato importado (origem `IMPORT`) e contato do cadastro (origem `REGISTRY`) **não** passam pelo classificador no MVP: T1 e T2 gravam `department=UNKNOWN` (auditoria D42, ainda em aberto).
- `SuppressionChecker` recebe valores **normalizados**, calcula `value_hash` com `Settings.pepper` e consulta `suppression_list`. A forma por hash (`is_suppressed(type, value_hash)`, `filter_suppressed(type, hashes)`) não existe (B08): T1, T4, T6 e T8 passam o valor normalizado. `filter_suppressed` devolve o subconjunto suprimido. Abre a própria transação curta. Os pontos de verificação do README §14 (importação, crawl, antes da verificação paga, exportação) chamam este protocolo; além disso, `repositories.contacts.upsert_contact` recusa valor suprimido (R17), como segunda barreira. Na carga da Receita (ADR-0005) a barreira é a do `upsert_contact`, que vale para a origem `REGISTRY` como para qualquer outra.

#### 5.4.8 `BudgetGate` (real: T7)

Único caminho para uma chamada paga. Uso obrigatório, idêntico em toda trilha:

```python
async with deps.budget.charge(
    job_id=ctx.job_id, provider=deps.search.name, operation=OPERATION_SEARCH, units=1
):
    async with deps.rate_limits.provider(deps.search.name):
        results = await deps.search.search(query, limit=10)
```

Contrato de `charge`:

1. **Na entrada:** calcula `estimated = tariffs.cost(provider, operation, units, hoje)` e, **numa única transação**, reserva de forma atômica (`repositories.jobs.reserve_budget`) e grava a linha de `provider_usage` com custo real nulo (`record_usage`). Reserva recusada (sem saldo, **ou job que não está `RUNNING`**) → `BudgetExceededError` **antes** de qualquer chamada ao provedor, sem linha de uso. Reserva aceita: publica o `Charge` em `current_charge` e o devolve. `units < 1` → `ValueError`.
2. **Na saída sem exceção:** liquida, numa única transação (`settle_budget` + `settle_usage`). Unidades reais = `charge.actual_units` se não for `None` (inclusive `0`), senão `units`. Custo real = `charge.actual_cost_usd` se informado; senão `tariffs.cost(provider, operation, <unidades reais>, hoje)`. Move de `reserved_usd` para `spent_usd` e completa a linha de `provider_usage`.
3. **Na saída com exceção:** se `charge.reported` é verdadeiro (o provedor foi chamado e cobrou), liquida como no item 2; senão libera a reserva e grava unidades `0` e custo real `0` (a chamada sem resposta fica registrada, README §13). A exceção original é propagada. O mesmo vale para cancelamento da tarefa (`asyncio.CancelledError`): a liquidação roda protegida por `asyncio.shield`.
4. `job_id=None` (linha de comando, avaliação): não há orçamento a reservar; só registra `provider_usage` com `job_id` nulo.
5. Custo estimado zero (provedor `fake`) segue o mesmo fluxo e nunca levanta `BudgetExceededError`.
6. `remaining(job_id)` = `budget_usd - spent_usd - reserved_usd`.
7. Tarifa inexistente → `TariffNotFoundError` (antes de chamar o provedor).
8. **"Cobrado ou não" (regra `billable` da spec 06).** Quando o provedor respondeu mas não cobra aquele resultado, o adaptador chama `report_usage(units=0)` dentro do bloco: a reserva é liquidada com custo real `0`. Quando cobra, `report_usage(units=1)` (ou nada: o padrão é o reservado).
9. **Reserva órfã (A14).** Se o processo morre entre a entrada e a saída, fica uma linha de `provider_usage` com `actual_cost_usd` nulo e o valor preso em `reserved_usd`. Na partida do worker (processo único), `repositories.jobs.settle_orphan_reservations` liquida cada uma **pelo estimado** (a chamada pode ter sido cobrada; contar como gasto é a escolha conservadora) e marca `metadata_minimized["outcome"] = "orphan"`. Nenhuma linha nova é criada e `operation` continua sendo uma das três de §3.6.
10. **Várias chamadas de `report` e bloco encerrado (ADR-0006).** `report_usage` pode ser chamado mais de uma vez no mesmo bloco (uma por requisição HTTP enviada): as unidades e o custo real **somam** e `metadata` é mesclada (§5.1.8); os itens 2 e 3 liquidam pelo total. Na saída do bloco, por qualquer caminho (itens 2 e 3, inclusive cancelamento), o `BudgetGate` marca `charge.settled = True` **antes** de calcular a liquidação; `report` chamado depois disso levanta `RuntimeError` (§5.1.8) e não altera o que foi liquidado. Vale para o `BudgetGate` real (T7) e para o `FakeBudgetGate` (§5.8).

Como as specs 03 e 06 escrevem "reserva → chamada → reconciliação": é exatamente um bloco `async with deps.budget.charge(...)`; a reserva é a entrada, a reconciliação é a saída, a liberação é a saída com exceção sem `report`. Não há objeto de reserva para guardar nem rede de segurança para chamar.

Quem chama **nunca** captura `BudgetExceededError`, nunca chama um provedor pago fora de `charge` e nunca confere `ALLOW_PAID_PROVIDERS` (isso já foi garantido em `Settings` e em `wiring`).

**O que acontece sem saldo (D04).** O handler deixa `BudgetExceededError` subir. O worker marca o item `WAITING_BUDGET` (`mark_waiting_budget`), leva o job a `PAUSED_BUDGET` (`set_job_status(..., expected={RUNNING})`) e estaciona os demais itens pagos pendentes (`park_paid_items`). Daí em diante: `reserve_budget` recusa tudo naquele job (ele não está mais `RUNNING`); `claim_items` não entrega etapa paga dele; etapa paga criada por encadeamento já nasce `WAITING_BUDGET` (§5.7); as etapas gratuitas seguem. Trabalho parcial já gravado pelo handler fica (H3) e não é refeito pelo job seguinte.

Regras do job pausado (rodada "verificação"; ADR-0004):

1. **Semeadura continua (07 Q9).** Job `PAUSED_BUDGET` com `seeded_at` nulo continua sendo semeado, pela mesma regra do job `RUNNING`. A semeadura cria só itens `REGISTRY`, que é gratuita.
2. **Nenhum item pago fica `PENDING` nem preso em `RUNNING` (R33).** Item pago que estava em execução na hora da pausa e é devolvido à fila termina `WAITING_BUDGET`: é o próprio `schedule_retry` que decide isso, lendo o job (§5.7; o executor não chama mais nada depois). Item pago que ficou `RUNNING` com `locked_until < now` (o worker morreu com ele) é estacionado por `park_paid_items`, que o worker chama como varredura a cada ciclo (§5.9).
3. **Item pago estacionado não gera etapa posterior (07 Q8).** `mark_waiting_budget`, `park_paid_items` e o desvio de `schedule_retry` nunca criam item. A empresa fica sem `CONTACTS` e sem `VALIDATE_FREE` naquele job; os contatos importados dela não são validados nele (§5.2).
4. **Fim.** O job pausado recebe `finished_at` pela condição de fim única de §5.2.
5. Etapa paga já em execução no momento da pausa termina normalmente (a cobrança dela já estava aberta) ou recebe `BudgetExceededError` na cobrança seguinte.

#### 5.4.9 `RateLimits` (real: T7)

- `host(host)`: no máximo 1 requisição simultânea por host (README §11). Usado pelo `PageFetcher` real.
- `provider(provider)`: limite próprio do provedor (concorrência e cadência), lido de `PROVIDER_LIMITS` (§5.3).
- `defer_provider(provider, seconds)` (B12): síncrono; impede novas entradas em `provider(provider)` até `clock.monotonic() + seconds`. Vale o maior adiamento pendente; `seconds <= 0` é ignorado; limitado a `RETRY_AFTER_MAX_SECONDS`. Quem chama: o adaptador ou o handler que recebeu 429 com `Retry-After` (T3, T6), antes de levantar `ProviderRateLimitedError`.
- **A implementação real (T7) entrega os quatro métodos**, inclusive `exclusive` (a spec 07 não o previa).
- `exclusive(key)`: exclusão mútua **dentro do processo** por chave. Usos obrigatórios (R21, "processar uma vez"): `exclusive(f"crawl:{domain_id}")` em volta de "ler `crawled_at` → rastrear → `mark_crawled`"; `exclusive(f"dns:{domain_id}")` em volta da verificação de DNS/MX do domínio; `exclusive(f"verify:{type}:{value_hash}")` em volta de "ler `contact_checks` → verificar → gravar". Dentro do bloco, **releia** o estado antes de agir.
- `host`, `provider` e `exclusive` são gerenciadores de contexto assíncronos, não reentrantes. Nunca segure um deles dentro de uma transação aberta.
- **Exclusão do crawl (D09).** Não existe posse durável de domínio: nada de `claim_crawl`, `complete_crawl`, `release_crawl` nem da coluna `domains.crawl_lease_until` (o README §9 vence: sem coluna nova). O handler de `CONTACTS` faz, dentro de `exclusive(f"crawl:{domain_id}")`: relê `domains.crawled_at`; se está dentro de `DOMAIN_TTL_DAYS`, não rastreia; senão rastreia e **só depois de terminar** chama `mark_crawled`. Worker que morre no meio do crawl não deixa o domínio marcado: a próxima execução rastreia de novo (os upserts de contato são idempotentes). A exclusão de DNS e de verificação segue o mesmo desenho. Não use `asyncio.Lock` próprio por domínio ou por `value_hash` (A13).

#### 5.4.10 `StepHandler` (reais: T2, T3, T4, T6) — contrato com o worker

Um handler por `Step`. É construído por `build_handler(deps: Deps) -> StepHandler` (caminhos em §5.9) e guarda `deps`. O worker chama `handle(ctx)` e interpreta o resultado **exatamente** assim:

| O handler… | Significa | O worker (T7) faz |
|---|---|---|
| devolve `StepResult(outcome=DONE, next_step=X)` | A etapa fez o trabalho e gravou o resultado | Item → `DONE`; soma `counters`; cria o item de `resolve_next_step(X, options)`, se houver |
| devolve `StepResult(outcome=SKIPPED, next_step=X)` | Nada a fazer: o resultado já existe e está dentro da validade (ou a etapa não se aplica) | Item → `SKIPPED`; soma `counters`; cria o item seguinte **do mesmo jeito** |
| levanta `BudgetExceededError` | Faltou saldo para uma chamada paga (ou o job não está mais `RUNNING`) | Item → `WAITING_BUDGET` (terminal); job `RUNNING` → `PAUSED_BUDGET`; `park_paid_items`; soma `worker.budget_denied`; não cria etapa seguinte (§5.4.8) |
| levanta `AppError` com `retryable=True` | Falha temporária | Se `ctx.attempt < JOB_ITEM_MAX_ATTEMPTS`: `schedule_retry` com `next_retry_at` (backoff com jitter; respeita `retry_after_seconds` até `RETRY_AFTER_MAX_SECONDS`); soma `worker.retries`. O item volta a `PENDING`, **salvo** os dois desvios que `schedule_retry` aplica sozinho (§5.7): job que não está `RUNNING` nem `PAUSED_BUDGET` → `CANCELLED`; etapa paga em job `PAUSED_BUDGET` → `WAITING_BUDGET`. Senão: `FAILED` com `error_code` |
| levanta `AppError` com `retryable=False` | Falha definitiva | Item → `FAILED` com `error_code = e.code`; não repete; não cria etapa seguinte |
| levanta qualquer outra exceção | Defeito | Item → `FAILED` com `error_code = "UNEXPECTED"`; loga `exc_type` |
| não termina em `STEP_TIMEOUT_SECONDS` | Etapa presa | Tratado como falha temporária com `error_code = "WORKER_STEP_TIMEOUT"`; soma `worker.timeouts` |

Regras do worker que valem para todas as linhas (T7 implementa; os repositórios de §5.7 já as garantem):

- **Quem decide a etapa seguinte (B01).** O handler propõe (`StepResult.next_step`, tabela de §5.5); o worker só aplica `resolve_next_step(result.next_step, options)`. O worker **não** lê `companies.eligibility` nem `domain_state` para decidir, e não existem `plan_next`, `CompanyPipelineState` nem `pipeline_state`.
- **Conclusão atômica.** Marcar o item, somar `counters` e criar o item seguinte acontecem numa transação, em `complete_item` (§5.7). `counters` só é somado em `DONE` e `SKIPPED`.
- **Posse.** Toda gravação de desfecho leva o `ClaimedItem` reservado; se a posse foi perdida (o item foi reservado de novo por expiração), a função devolve `False`, o worker soma `worker.lease_lost` e descarta o resultado, sem etapa seguinte nem contadores.
- **Job cancelado.** A etapa em execução termina e grava o desfecho, mas `complete_item` não cria etapa seguinte quando o job não está `RUNNING` nem `PAUSED_BUDGET`, e `schedule_retry` grava `CANCELLED` em vez de `PENDING` (V07). Item que ficou `RUNNING` com a posse vencida é cancelado pela varredura `cancel_open_items` (V06, §5.7).
- **Job pausado.** Etapa seguinte paga nasce `WAITING_BUDGET`; etapa seguinte gratuita nasce `PENDING`. Item pago devolvido por `schedule_retry` termina `WAITING_BUDGET`. Item em `WAITING_BUDGET` **não gera etapa posterior**: a empresa cujo `DOMAIN_PAID` foi estacionado não recebe `CONTACTS` nem `VALIDATE_FREE` naquele job, e os contatos importados dela não são validados nele (ADR-0004, 07 Q8; §5.2).
- **O executor não corrige estado depois de gravar.** Depois de `complete_item`, `schedule_retry`, `fail_item` ou `mark_waiting_budget`, o worker não lê o job para "consertar" o item: os desvios acima são dos repositórios, que leem o job com trava (§5.7). **Exceção explícita (revisão final), uma só:** no desfecho `BudgetExceededError`, depois de `mark_waiting_budget` e de `set_job_status(PAUSED_BUDGET, expected={RUNNING})`, o worker lê o job (`get_job`) **só para decidir o estacionamento**: chama `park_paid_items(job)` apenas se o job ficou `PAUSED_BUDGET` (um job cancelado entre a negação e a gravação não estaciona nada). Isso não conserta o item, que já está gravado; é a mesma decisão que `set_job_status` já tomou, lida de volta. Nenhuma outra leitura do job depois de gravar é permitida.
- **Etapa sem handler registrado** → `FAILED` com `WORKER_HANDLER_NOT_REGISTERED`.

Obrigações do handler (R21):

- **H1. Idempotência.** Rodar duas vezes com o mesmo `company_id` deixa o banco no mesmo estado e não repete chamada paga. Antes de trabalhar, o handler lê o estado gravado e as validades (`DOMAIN_TTL_DAYS`, `EMAIL_CHECK_TTL_DAYS`, `SEARCH_RETRY_DAYS`, comparadas com `deps.clock.now()`); se o resultado existe e está válido, devolve `SKIPPED`.
- **H2. `SKIPPED` também propõe `next_step`,** calculado a partir do estado **gravado** (é assim que a passada paga reaproveita a passada gratuita: `REGISTRY` e `DOMAIN_FREE` dão `SKIPPED` e o item de `DOMAIN_PAID` nasce).
- **H3. Trabalho parcial é gravado.** Cada unidade (um domínio, um valor) é gravada na própria transação curta. Se a etapa levantar no meio, o que já foi gravado fica e a próxima execução pula.
- **H4. Transações curtas.** O handler abre as próprias transações com `deps.session_factory` (§5.1.9). Nenhuma chamada de rede, espera ou `charge` dentro de transação aberta.
- **H5. O handler não é o worker.** Não cria `job_items`, não muda `jobs.status`, não faz retry nem `sleep`, não captura `BudgetExceededError`, não incrementa `jobs.counters` direto (devolve em `StepResult.counters`).
- **H6. Chamada paga só com opção ligada e dentro de `charge`.** `DOMAIN_PAID`: busca só com `ctx.options.search_enabled`; matcher só com `ctx.options.llm_enabled`. `VALIDATE_PAID`: verificador só com `ctx.options.email_verification_enabled`.
- **H7. `next_step` segue a tabela de `app/domain/pipeline.py` (§5.5).** O handler propõe a etapa lógica seguinte **sem olhar** se as opções do job a permitem; quem filtra é `resolve_next_step`.
- **H8. Escrita em tabela compartilhada só por `app/repositories/`.** Leituras próprias ficam no pacote da trilha, usando os modelos de `app.repositories.models`.
- **H9. `counters`** usa só chaves do catálogo fechado de §10 (`"<prefixo>.<evento>"`, minúsculas); chave fora dele faz `StepResult(...)` levantar (§5.3.1).

#### 5.4.11 Score: quem calcula e como se deriva `identity_basis`

- `score_contact(data: ContactScoreInput) -> int` (0 a 100) é o **único** ponto de entrada do score (caminho fixo da T5, §5.9). Não existe `compute_contact_score`. A T8 chama `score_contact` uma vez por linha exportada. A T5 pode expor as parcelas por outra função do próprio pacote (por exemplo `score_breakdown(data) -> ContactScore`), que não é caminho fixo; `score_contact` devolve o total dela.
- Quem monta `ContactScoreInput` é a T8, na exportação. `identity_basis` é derivado só de colunas desta spec, pela tabela abaixo (primeira linha que casar). "Vínculo" é o `company_domains` `CONFIRMED` entre a empresa exportada e o domínio dono do contato; "evidências do vínculo" são as ligadas por `company_domain_evidence`. Havendo mais de um vínculo `CONFIRMED` para o mesmo domínio (tipos `WEBSITE` e `EMAIL`), vale o de base mais forte.

| # | Condição | `identity_basis` |
|---|---|---|
| 1 | `contacts.origin = IMPORT` | `IMPORTED` |
| 1a | `contacts.origin = REGISTRY` (ADR-0005; provisório, Q20) | `IMPORTED` (mesma base do contato importado: é da empresa e não depende de vínculo de domínio; decisão provisória alinhada à spec 08) |
| 2 | vínculo com `decided_by = HUMAN` | `HUMAN_REVIEW` |
| 3 | vínculo com `inherited = true`, ou evidência do vínculo de tipo `CNPJ_SAME_ROOT` e nenhuma `CNPJ_EXACT` | `CNPJ_ROOT` |
| 4 | evidência do vínculo de tipo `CNPJ_EXACT` | `CNPJ_EXACT` |
| 5 | vínculo com `decided_by = LLM` | `LLM_CORROBORATED` |
| 6 | vínculo com `decided_by = RULE` (sem evidência de CNPJ) | `TWO_SIGNALS` |
| 7 | nenhum vínculo `CONFIRMED` (não deveria ser exportado) | `NONE` |

- As linhas 2 a 7 valem só para contato de origem `SITE` (dono = domínio). Contato `IMPORT` ou `REGISTRY` é da empresa e não tem "domínio dono": `has_evidence = False` e `published_on_company_domain = False`. Como o score distingue `REGISTRY` de `SITE` e de `IMPORT` é da spec 05, que lê `ContactScoreInput.origin` (ADR-0005: pontuação por origem, não mais "publicação institucional" como critério binário).
- `looks_personal` e `deobfuscated` de `ContactScoreInput` são cópia das colunas de `contacts`.
- Demais campos: `has_evidence` = `contacts.evidence_id` não nulo; `suppressed` = resposta do `SuppressionChecker`; `published_on_company_domain` = contato de origem `SITE` que é telefone, ou e-mail cujo `registrable_domain(email_domain(valor))` é igual ao `domains.registrable_domain` do domínio dono; `check_status` e `check_expires_at` vêm de `contact_checks` (nulos sem linha); `now` = `deps.clock.now()`; `department` e `department_confidence` vêm de `contacts` (confiança nula conta como `0.0`).
- Para que a tabela funcione, a T3 liga ao vínculo, com `attach_evidence`, toda evidência que sustentou a decisão (em especial `CNPJ_EXACT` e `CNPJ_SAME_ROOT`). Esta tabela responde ao pedido 6 da spec 05 e foi escrita aqui porque cruza T3, T5 e T8; **precisa da conferência das specs 05 e 08** (listada no registro de mudanças como proposta).

### 5.5 `app/domain/pipeline.py` e `app/domain/deps.py`

```python
# app/domain/pipeline.py
from app.domain.enums import Step
from app.domain.models import JobOptions

FIRST_STEP: Step = Step.REGISTRY

DEFAULT_NEXT: dict[Step, Step | None] = {
    Step.REGISTRY: Step.DOMAIN_FREE,
    Step.DOMAIN_FREE: Step.DOMAIN_PAID,
    Step.DOMAIN_PAID: Step.CONTACTS,
    Step.CONTACTS: Step.VALIDATE_FREE,
    Step.VALIDATE_FREE: Step.VALIDATE_PAID,
    Step.VALIDATE_PAID: None,
}


def step_allowed(step: Step, options: JobOptions) -> bool: ...
def resolve_next_step(proposed: Step | None, options: JobOptions) -> Step | None: ...
```

R22, tabela normativa:

- `step_allowed`: `DOMAIN_PAID` → `options.search_enabled or options.llm_enabled`; `VALIDATE_PAID` → `options.email_verification_enabled`; demais → `True`.
- `resolve_next_step(proposed, options)`: `None` → `None`; etapa permitida → ela mesma; `DOMAIN_PAID` não permitida → `Step.VALIDATE_FREE`; `VALIDATE_PAID` não permitida → `None`.

Próxima etapa que cada handler real DEVE propor (o que ele grava é da spec da trilha; aqui só o encadeamento):

| Etapa | Estado gravado ao terminar | `next_step` |
|---|---|---|
| `REGISTRY` | `companies.eligibility = ELIGIBLE` | `DOMAIN_FREE` |
| `REGISTRY` | `INELIGIBLE` | `None` (encerra sem custo) |
| `REGISTRY` | `NOT_IN_REGISTRY` | `None` (encerra sem custo; D02) |
| `DOMAIN_FREE` | `companies.domain_state = CONFIRMED` | `CONTACTS` |
| `DOMAIN_FREE` | `FREE_EXHAUSTED` ou `REVIEW_REQUIRED` | `DOMAIN_PAID` |
| `DOMAIN_PAID` | `CONFIRMED` | `CONTACTS` |
| `DOMAIN_PAID` | qualquer outro (`REVIEW_REQUIRED`, `NOT_FOUND`, `FREE_EXHAUSTED`) | `VALIDATE_FREE` (valida os contatos importados; §15, Q3) |
| `CONTACTS` | qualquer | `VALIDATE_FREE` |
| `VALIDATE_FREE` | qualquer | `VALIDATE_PAID` |
| `VALIDATE_PAID` | qualquer | `None` |

A tabela vale para `DONE` **e** para `SKIPPED` (H2): na passada paga, `REGISTRY` de empresa já cruzada devolve `SKIPPED` com o `next_step` da linha correspondente ao estado gravado. A afirmação "a etapa `REGISTRY` nunca é `SKIPPED`" da spec 02 não vale.

**Comparação com a tabela R7 da spec 07 (B01), linha a linha.** As duas dão a mesma cadeia em todos os casos, menos dois, em que esta spec cria um item `DOMAIN_PAID` que a 07 não criaria:

| Etapa concluída e estado | Opções | Spec 07 (R7) | Esta spec (`next_step` + `resolve_next_step`) | Igual? |
|---|---|---|---|---|
| `REGISTRY`, não `ELIGIBLE` | quaisquer | fim | `None` → fim | sim |
| `REGISTRY`, `ELIGIBLE` | quaisquer | `DOMAIN_FREE` | `DOMAIN_FREE` | sim |
| `DOMAIN_FREE`, `CONFIRMED` | quaisquer | `CONTACTS` | `CONTACTS` | sim |
| `DOMAIN_FREE`, `FREE_EXHAUSTED` | `search_enabled` | `DOMAIN_PAID` | `DOMAIN_PAID` | sim |
| `DOMAIN_FREE`, `REVIEW_REQUIRED` | `llm_enabled` | `DOMAIN_PAID` | `DOMAIN_PAID` | sim |
| `DOMAIN_FREE`, `FREE_EXHAUSTED` | só `llm_enabled` | `VALIDATE_FREE` | `DOMAIN_PAID` → handler devolve `SKIPPED` → `VALIDATE_FREE` | **um item a mais** |
| `DOMAIN_FREE`, `REVIEW_REQUIRED` | só `search_enabled` | `VALIDATE_FREE` | `DOMAIN_PAID` → handler devolve `SKIPPED` → `VALIDATE_FREE` | **um item a mais** |
| `DOMAIN_FREE`, não confirmado | busca e IA desligadas | `VALIDATE_FREE` | `DOMAIN_PAID` proposta → `resolve_next_step` → `VALIDATE_FREE` | sim |
| `DOMAIN_PAID`, `CONFIRMED` | quaisquer | `CONTACTS` | `CONTACTS` | sim |
| `DOMAIN_PAID`, outro | quaisquer | `VALIDATE_FREE` | `VALIDATE_FREE` | sim |
| `CONTACTS` | quaisquer | `VALIDATE_FREE` | `VALIDATE_FREE` | sim |
| `VALIDATE_FREE` | `email_verification_enabled` | `VALIDATE_PAID` | `VALIDATE_PAID` | sim |
| `VALIDATE_FREE` | verificação desligada | fim | `VALIDATE_PAID` proposta → `None` → fim | sim |
| `VALIDATE_PAID` | quaisquer | fim | fim | sim |

Nos dois casos diferentes o item `DOMAIN_PAID` termina `SKIPPED` **sem chamada paga** (H6: busca só com `search_enabled`, matcher só com `llm_enabled`; empresa em revisão não recebe busca, spec 03) e a cadeia segue igual. O custo é um item a mais por empresa nesses casos; a estimativa (`estimate_job`) não é afetada, porque conta por estado e opção, não por item. Fica a forma desta spec: o handler não olha opções (H7) e o worker não olha estado.

```python
# app/domain/deps.py
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.clock import Clock
from app.core.settings import Settings
from app.core.tariffs import Tariffs
from app.domain.ports import (
    BudgetGate, CompanyMatcher, ContactClassifier, DnsResolver, EmailVerifier,
    PageFetcher, RateLimits, ReviewApplier, SearchProvider, SuppressionChecker,
)


@dataclass(frozen=True, slots=True)
class Deps:
    settings: Settings
    clock: Clock
    session_factory: async_sessionmaker[AsyncSession]
    tariffs: Tariffs
    search: SearchProvider
    matcher: CompanyMatcher
    email_verifier: EmailVerifier
    fetcher: PageFetcher
    dns: DnsResolver
    classifier: ContactClassifier
    suppression: SuppressionChecker
    budget: BudgetGate
    rate_limits: RateLimits
    review_applier: ReviewApplier
```

`review_applier` é a função `apply_review_decisions` da T8 (caminho fixo, §5.9); a T1 a chama por `deps.review_applier(session, rows, now=...)` em `import_review_decisions` e a troca por `FakeReviewApplier` nos próprios testes. Não existem `IngestionDeps`, `RegistryLoadDeps` nem `session_scope`: há um `Deps` só.

`Deps` é o **único** meio de um serviço alcançar configuração, relógio, banco e provedores. Nenhum módulo de trilha importa `app.wiring`, chama `get_settings()`, cria engine ou instancia provedor. Para trocar uma dependência num teste: `dataclasses.replace(deps, search=outro)`.

### 5.6 Banco: `app/repositories/models.py` e `migrations/versions/0001_initial.py`

Regras gerais:

- ORM declarativo do SQLAlchemy 2 (`DeclarativeBase`, `Mapped`, `mapped_column`). Classe base `Base` em `app/repositories/models.py`, com `MetaData(naming_convention=NAMING)`:

```python
NAMING = {
    "pk": "pk_%(table_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
}
```

- Classes ORM têm sufixo `Row` para não colidir com os modelos de valor: `ImportRow`, `CompanyRow`, `RegistryRecordRow`, `DomainRow`, `CompanyDomainRow`, `EvidenceRow`, `CompanyDomainEvidenceRow`, `ContactRow`, `ContactCheckRow`, `JobRow`, `JobItemRow`, `ProviderUsageRow`, `SuppressionRow`. Atributo Python = nome da coluna. Sem `relationship()` (as trilhas fazem `join` explícito).
- Tipos: `UUID` = `sqlalchemy.Uuid` (nativo); `TIMESTAMPTZ` = `DateTime(timezone=True)`; `JSONB` = `sqlalchemy.dialects.postgresql.JSONB`; dinheiro = `Numeric(12, 6)`; confiança = `Numeric(4, 3)`; enums = `sqlalchemy.Enum(<StrEnum>, name="<tipo>", native_enum=True)` com o nome de tipo da tabela da §5.2.
- **Sem `server_default` de data/hora:** todo timestamp é passado pelo repositório a partir de `Clock`. Os demais padrões da coluna "Padrão" são `server_default`.
- Chaves estrangeiras sempre explícitas, com o `ON DELETE` indicado.
- A migração `0001_initial.py` (revisão `"0001"`, `down_revision = None`) é escrita **à mão** (não autogerada), cria os tipos enum, as 13 tabelas, índices e restrições; o `downgrade` remove **tudo**, incluindo os tipos enum (`DROP TYPE`). R14: depois de `upgrade head`, `compare_metadata` contra `Base.metadata` devolve lista vazia; depois de `downgrade base`, o esquema `public` só contém `alembic_version`.
- `migrations/env.py`: modelo assíncrono oficial do Alembic com compartilhamento de conexão. Ordem para obter a conexão/URL: (1) `config.attributes["connection"]`, se presente (usado pelos testes); (2) `config.get_main_option("sqlalchemy.url")`, se não vazio; (3) `get_settings().database_url`. `target_metadata = Base.metadata`; `compare_type=True`. `alembic.ini` tem `script_location = migrations` e `sqlalchemy.url` vazio.

Legenda das tabelas: **N** = aceita nulo (`sim`/`não`).

#### `imports`

| Coluna | Tipo | N | Padrão | Observação |
|---|---|---|---|---|
| `id` | `UUID` | não | | PK |
| `kind` | `import_kind` | não | | |
| `filename` | `TEXT` | não | | só o nome base, sem diretório |
| `sha256` | `CHAR(64)` | não | | hash do arquivo; o arquivo não é guardado |
| `status` | `import_status` | não | | |
| `row_count` | `INTEGER` | não | `0` | |
| `accepted_count` | `INTEGER` | não | `0` | |
| `rejected_count` | `INTEGER` | não | `0` | |
| `rejected_report` | `JSONB` | não | `'[]'` | lista de `{"line": int, "reason": str}`; no máximo `REJECTED_REPORT_MAX_ENTRIES`; **nunca** dados da linha |
| `created_at` | `TIMESTAMPTZ` | não | | |

Restrições: `CHECK counts` (`row_count >= 0 AND accepted_count >= 0 AND rejected_count >= 0`); `CHECK sha256` (`sha256 ~ '^[0-9a-f]{64}$'`); **`UNIQUE (kind, sha256)`** (`uq_imports_kind_sha256`; D12, acréscimo ao README §9). Não há outro índice em `sha256`.

Forma única do relatório (B09, D12), para os dois tipos de importação:

- Cada entrada é `{"line": <int>, "reason": "<código>"}` e nada mais. `line` é o número da linha no arquivo (cabeçalho = 1). `reason` é um `error_code` (§5.1.3, itens 6 e 7). Não há objeto com `version`, `file_error`, `warnings`, `counts` ou `truncated`: avisos de linha aceita vão para log; "truncado" é `rejected_count > len(rejected_report)`.
- **Erro do arquivo inteiro** (cabeçalho inválido, codificação, linhas demais; V04, confirmado pelo ADR-0004: defeito de cabeçalho **cria** o registro de importação, e a spec 01 se alinha a este texto): a T1 grava `status = FAILED`, contagens em zero (ou, quando o defeito aparece no meio do arquivo, as contagens do que já foi gravado — tabela da spec 01 R15) e **uma** entrada `{"line": 0, "reason": "IMPORT_…"}`, confirma a transação e levanta `AppError` (definitivo) com o mesmo código. Não existe `CsvFormatError`.
- O mesmo arquivo do mesmo tipo tem **uma** linha em `imports`, sempre: a segunda tentativa de criar devolve a existente (`create_import`, §5.7). Duas importações concorrentes do mesmo arquivo disputam o índice único; a que perde lê a linha da outra.

#### `companies`

| Coluna | Tipo | N | Padrão | Observação |
|---|---|---|---|---|
| `id` | `UUID` | não | | PK |
| `cnpj` | `VARCHAR(14)` | não | | normalizado; **único** |
| `cnpj_root` | `VARCHAR(8)` | não | | |
| `is_head` | `BOOLEAN` | não | | |
| `legal_name` | `TEXT` | sim | | já sem CPF |
| `trade_name` | `TEXT` | sim | | |
| `city` | `TEXT` | sim | | |
| `state` | `CHAR(2)` | sim | | UF |
| `eligibility` | `eligibility` | não | `'PENDING'` | |
| `domain_state` | `company_domain_state` | não | `'PENDING'` | |
| `domain_state_at` | `TIMESTAMPTZ` | sim | | última mudança de `domain_state` |
| `last_search_at` | `TIMESTAMPTZ` | sim | | última busca paga (para `SEARCH_RETRY_DAYS`) |
| `import_id` | `UUID` | não | | FK `imports.id` `ON DELETE RESTRICT`; **última** importação que trouxe a empresa (D01) |
| `created_at` | `TIMESTAMPTZ` | não | | |
| `updated_at` | `TIMESTAMPTZ` | não | | |

Restrições: `UNIQUE (cnpj)`; `CHECK cnpj_format` (`cnpj ~ '^[0-9A-Z]{12}[0-9]{2}$'`); `CHECK cnpj_root` (`cnpj_root = left(cnpj, 8)`); `CHECK is_head` (`is_head = (substr(cnpj, 9, 4) = '0001')`); `CHECK state` (`state IS NULL OR state ~ '^[A-Z]{2}$'`). Índices: `(cnpj_root)`; `(domain_state, eligibility)`; `(import_id, cnpj)`.

**`import_id` na reimportação (D01).** Reimportar uma empresa move `companies.import_id` para a importação mais recente; não há tabela de associação. Efeito a conhecer: um job criado sobre a importação **antiga** deixa de enxergar a empresa na semeadura (a seleção é `companies.import_id = jobs.import_id`); itens já criados para ela continuam e terminam normalmente. Para processar de novo, cria-se o job sobre a importação nova.

**`is_head` (B11).** `companies.is_head` é sempre derivado do CNPJ (`CHECK is_head`): não existe `set_is_head`. O indicador de matriz que vem do arquivo da Receita é gravado só em `registry_records.is_head`; se divergir da ordem do CNPJ, a spec 02 registra em log e não altera `companies`.

O site, o e-mail e o telefone informados no CSV **não** são colunas de `companies`: viram `domains` + `company_domains` (`source = INFORMED` / `IMPORT_EMAIL`, `status = CANDIDATE`) e `contacts` (`origin = IMPORT`). O e-mail e os telefones 1 e 2 do cadastro da Receita também não são colunas de `companies` nem de `registry_records`: viram `contacts` (`origin = REGISTRY`), gravados pela carga da T2 (ADR-0005).

#### `registry_records`

| Coluna | Tipo | N | Padrão | Observação |
|---|---|---|---|---|
| `cnpj` | `VARCHAR(14)` | não | | PK; sem FK para `companies` (a carga independe da ordem) |
| `status` | `registry_status` | não | | |
| `status_date` | `DATE` | sim | | |
| `is_head` | `BOOLEAN` | não | | |
| `legal_nature_code` | `VARCHAR(4)` | sim | | |
| `cnae_main` | `VARCHAR(7)` | sim | | |
| `email_domain` | `TEXT` | sim | | só o domínio (FQDN canônico) do e-mail cadastrado, como sinal para a T3. O endereço completo e os telefones 1 e 2 não ficam nesta tabela: são gravados em `contacts` com `origin = REGISTRY` (ADR-0005) |
| `email_domain_kind` | `email_domain_kind` | sim | | |
| `email_domain_root_count` | `INTEGER` | sim | | em quantas raízes distintas o domínio aparece no snapshot |
| `snapshot` | `VARCHAR(7)` | não | | `YYYY-MM` |
| `loaded_at` | `TIMESTAMPTZ` | não | | |

Restrições: `CHECK cnpj_format` (igual a `companies`); `CHECK snapshot` (`snapshot ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'`); `CHECK email_domain` (`email_domain IS NULL OR email_domain = lower(email_domain)`); `CHECK email_kind` (`(email_domain IS NULL) = (email_domain_kind IS NULL)`); `CHECK root_count` (`email_domain_root_count IS NULL OR email_domain_root_count >= 0`). Índice: `(email_domain)`.

#### `domains`

| Coluna | Tipo | N | Padrão | Observação |
|---|---|---|---|---|
| `id` | `UUID` | não | | PK |
| `fqdn` | `TEXT` | não | | FQDN canônico (`normalize_fqdn`); **único** |
| `registrable_domain` | `TEXT` | não | | |
| `dns_status` | `dns_status` | não | `'NOT_CHECKED'` | |
| `mx_status` | `mx_status` | não | `'NOT_CHECKED'` | |
| `catch_all` | `BOOLEAN` | sim | | nulo = desconhecido |
| `needs_js` | `BOOLEAN` | não | `false` | |
| `is_shared` | `BOOLEAN` | não | `false` | |
| `shared_reason` | `shared_reason` | sim | | |
| `checked_at` | `TIMESTAMPTZ` | sim | | última verificação de DNS/MX |
| `crawled_at` | `TIMESTAMPTZ` | sim | | último crawl concluído |

Restrições: `UNIQUE (fqdn)`; `CHECK fqdn_lower` (`fqdn = lower(fqdn)`); `CHECK registrable_lower` (`registrable_domain = lower(registrable_domain)`); `CHECK shared` (`is_shared = (shared_reason IS NOT NULL)`). Índice: `(registrable_domain)`.

#### `company_domains`

| Coluna | Tipo | N | Padrão | Observação |
|---|---|---|---|---|
| `id` | `UUID` | não | | PK |
| `company_id` | `UUID` | não | | FK `companies.id` `ON DELETE CASCADE` |
| `domain_id` | `UUID` | não | | FK `domains.id` `ON DELETE CASCADE` |
| `kind` | `domain_link_kind` | não | | |
| `status` | `domain_link_status` | não | `'CANDIDATE'` | |
| `source` | `domain_source` | não | | |
| `decided_by` | `decided_by` | sim | | nulo enquanto `CANDIDATE` |
| `inherited` | `BOOLEAN` | não | `false` | herança por raiz de CNPJ |
| `rule_version` | `TEXT` | sim | | versão da regra ou do prompt que decidiu |
| `confidence` | `NUMERIC(4,3)` | sim | | |
| `reasons` | `JSONB` | não | `'[]'` | lista de códigos curtos; sem dado pessoal. (ADR-0007) Máximo de 10 itens por decisão. Autor `RULE` ou `LLM`: cada item casa com `^[A-Z][A-Z0-9_]{0,39}(:[A-Za-z0-9_.-]{1,253})?$`. Autor `HUMAN`: cada item de 1 a 500 caracteres, sem caractere de controle (nota da revisão manual, spec 08). Validação em `decide_link` (§5.7); texto livre só vem de `HUMAN` |
| `checked_at` | `TIMESTAMPTZ` | sim | | data da última decisão |
| `evidence_seq_at_decision` | `BIGINT` | sim | | (ADR-0007) maior `company_domain_evidence.seq` ligado ao vínculo no momento da última decisão; `0` se não havia nenhum; nulo enquanto `CANDIDATE`. Gravado só por `decide_link` |
| `created_at` | `TIMESTAMPTZ` | não | | |
| `updated_at` | `TIMESTAMPTZ` | não | | |

Restrições: `UNIQUE (company_id, domain_id, kind)`; `CHECK confidence` (`confidence IS NULL OR (confidence >= 0 AND confidence <= 1)`); `CHECK decided` (`(status = 'CANDIDATE') = (decided_by IS NULL)`). Índices: `(domain_id)`; parcial `ix_company_domains_review (company_id) WHERE status = 'REVIEW_REQUIRED'` (fila de revisão).

#### `evidence`

| Coluna | Tipo | N | Padrão | Observação |
|---|---|---|---|---|
| `id` | `UUID` | não | | PK |
| `domain_id` | `UUID` | não | | FK `domains.id` `ON DELETE CASCADE` |
| `company_id` | `UUID` | sim | | FK `companies.id` `ON DELETE CASCADE`; preenchido em evidência de vínculo, nulo em evidência de contato |
| `source_type` | `evidence_source_type` | não | | |
| `kind` | `evidence_kind` | não | | |
| `source_url` | `TEXT` | não | | |
| `captured_at` | `TIMESTAMPTZ` | não | | |
| `excerpt` | `TEXT` | não | | trecho mínimo; o HTML nunca é guardado |
| `content_hash` | `CHAR(64)` | não | | SHA-256 do conteúdo (fórmula abaixo) |

(ADR-0007) `content_hash = sha256_hex(f"{kind}\x1f{source_url}\x1f{excerpt}")`: o valor do enum, a URL e o trecho, separados pelo caractere de controle `\x1f` (separador de unidade, U+001F). O separador anterior, `|`, pode aparecer na URL e no trecho e deixava dois conteúdos diferentes com o mesmo hash. A mesma fórmula vale no recálculo feito pela supressão (§5.7).

Restrições: `CHECK excerpt_len` (`char_length(excerpt) <= 300`); `CHECK content_hash` (`content_hash ~ '^[0-9a-f]{64}$'`). Índices: `(domain_id)`; `(company_id)`; únicos parciais `uq_evidence_domain_hash (domain_id, content_hash) WHERE company_id IS NULL` e `uq_evidence_company_hash (domain_id, company_id, content_hash) WHERE company_id IS NOT NULL`.

#### `company_domain_evidence`

| Coluna | Tipo | N | Observação |
|---|---|---|---|
| `company_domain_id` | `UUID` | não | FK `company_domains.id` `ON DELETE CASCADE` |
| `evidence_id` | `UUID` | não | FK `evidence.id` `ON DELETE CASCADE` |
| `seq` | `BIGINT` | não | (ADR-0007) `GENERATED ALWAYS AS IDENTITY`; ordem em que a ligação foi criada. O banco gera; só a fusão de evidências da supressão o informa (`OVERRIDING SYSTEM VALUE`, §5.7 `suppression.py`, P8) |

PK composta `(company_domain_id, evidence_id)`. Índice: `(evidence_id)`.

(ADR-0007) `seq` é o que define "evidência nova" em `decide_link` (§5.7): uma ligação é nova para um vínculo quando `seq > company_domains.evidence_seq_at_decision`. Não depende de relógio. Religar a mesma evidência ao mesmo vínculo não cria linha (`ON CONFLICT DO NOTHING`) e, portanto, não gera `seq` novo. No ORM a coluna é declarada com `sqlalchemy.Identity(always=True)`. As duas colunas desta rodada (`seq` e `company_domains.evidence_seq_at_decision`) entram na migração `0001_initial.py`, como as do ADR-0005: não há migração `0002`.

#### `contacts`

| Coluna | Tipo | N | Padrão | Observação |
|---|---|---|---|---|
| `id` | `UUID` | não | | PK |
| `company_id` | `UUID` | sim | | FK `companies.id` `ON DELETE CASCADE` |
| `domain_id` | `UUID` | sim | | FK `domains.id` `ON DELETE CASCADE` |
| `type` | `contact_type` | não | | |
| `normalized_value` | `TEXT` | não | | e-mail normalizado ou E.164 |
| `value_hash` | `CHAR(64)` | não | | `value_hash(normalized_value, pepper)` |
| `department` | `department` | não | `'UNKNOWN'` | |
| `department_confidence` | `NUMERIC(4,3)` | sim | | |
| `rule_id` | `TEXT` | sim | | |
| `origin` | `contact_origin` | não | | `IMPORT`, `SITE` ou `REGISTRY` |
| `looks_personal` | `BOOLEAN` | não | `false` | e-mail com cara de pessoa física (marcado pela T4; em `IMPORT` e `REGISTRY` fica `false` = não avaliado). ADR-0005 |
| `deobfuscated` | `BOOLEAN` | não | `false` | valor obtido desfazendo ofuscação na página (só a T4 grava `true`). ADR-0005 |
| `evidence_id` | `UUID` | sim | | FK `evidence.id` `ON DELETE SET NULL` |
| `first_seen_at` | `TIMESTAMPTZ` | não | | |
| `last_seen_at` | `TIMESTAMPTZ` | não | | |

Restrições: `CHECK one_owner` (`num_nonnulls(company_id, domain_id) = 1`); `CHECK origin_owner` (`(origin IN ('IMPORT', 'REGISTRY')) = (company_id IS NOT NULL)`: contato importado ou do cadastro é da empresa; contato de site é do domínio); `CHECK value_hash` (`value_hash ~ '^[0-9a-f]{64}$'`); `CHECK dept_confidence` (`department_confidence IS NULL OR (department_confidence >= 0 AND department_confidence <= 1)`). Índices: únicos parciais `uq_contacts_company_value (company_id, type, normalized_value) WHERE company_id IS NOT NULL` e `uq_contacts_domain_value (domain_id, type, normalized_value) WHERE domain_id IS NOT NULL`; `(type, value_hash)`.

#### `contact_checks`

| Coluna | Tipo | N | Padrão | Observação |
|---|---|---|---|---|
| `type` | `contact_type` | não | | PK (1/2) |
| `value_hash` | `CHAR(64)` | não | | PK (2/2) |
| `status` | `VARCHAR(20)` | não | | valor de `EmailCheckStatus` ou de `PhoneCheckStatus`, conforme `type` |
| `line_type` | `phone_line_type` | sim | | só telefone |
| `provider` | `TEXT` | não | | `"local"` nas validações gratuitas; `name` do verificador nas pagas |
| `checked_at` | `TIMESTAMPTZ` | não | | |
| `expires_at` | `TIMESTAMPTZ` | sim | | nulo = não expira |
| `metadata_minimized` | `JSONB` | não | `'{}'` | sem dado pessoal |

Restrições: `CHECK status_by_type` (`(type = 'EMAIL' AND status IN ('NOT_CHECKED','SYNTAX_INVALID','DOMAIN_INVALID','DELIVERABLE','UNDELIVERABLE','CATCH_ALL','UNKNOWN','TEMPORARY_ERROR')) OR (type = 'PHONE' AND status IN ('INVALID','FORMAT_VALID','UNKNOWN'))`); `CHECK line_type` (`type = 'PHONE' OR line_type IS NULL`); `CHECK value_hash` (formato, como em `contacts`).

#### `jobs`

| Coluna | Tipo | N | Padrão | Observação |
|---|---|---|---|---|
| `id` | `UUID` | não | | PK |
| `import_id` | `UUID` | não | | FK `imports.id` `ON DELETE RESTRICT` |
| `status` | `job_status` | não | `'QUEUED'` | |
| `options` | `JSONB` | não | | `JobOptions.model_dump()` |
| `max_companies` | `INTEGER` | sim | | nulo = todas |
| `budget_usd` | `NUMERIC(12,6)` | não | | |
| `reserved_usd` | `NUMERIC(12,6)` | não | `0` | |
| `spent_usd` | `NUMERIC(12,6)` | não | `0` | |
| `counters` | `JSONB` | não | `'{}'` | `{"<prefixo>.<evento>": inteiro}` |
| `idempotency_key` | `TEXT` | sim | | **único** quando preenchido |
| `seed_cursor` | `VARCHAR(14)` | sim | | CNPJ da última empresa semeada (acréscimo ao README §9) |
| `seeded_at` | `TIMESTAMPTZ` | sim | | preenchido quando a semeadura terminou (idem) |
| `created_at` | `TIMESTAMPTZ` | não | | |
| `started_at` | `TIMESTAMPTZ` | sim | | |
| `finished_at` | `TIMESTAMPTZ` | sim | | preenchido ao entrar em estado terminal **ou**, em job `PAUSED_BUDGET`, quando o trabalho gratuito acabou (§5.2). (ADR-0007) Uma vez preenchido não muda: vale a primeira data de término |

Restrições: `UNIQUE (idempotency_key)`; `CHECK money` (`budget_usd >= 0 AND reserved_usd >= 0 AND spent_usd >= 0`); `CHECK max_companies` (`max_companies IS NULL OR max_companies > 0`). Índices: `(status)`; `(import_id)`.

Ordem de semeadura (README §11, A15, N03): `(cnpj_root ASC, is_head DESC, cnpj ASC)`, a matriz antes das filiais da mesma raiz, de forma explícita. O cursor guardado é só o CNPJ: a raiz e o indicador de matriz saem dele (`list_companies_for_seeding`, §5.7). O cursor **não** é derivado de `job_items`.

#### `job_items`

| Coluna | Tipo | N | Padrão | Observação |
|---|---|---|---|---|
| `id` | `UUID` | não | | PK |
| `job_id` | `UUID` | não | | FK `jobs.id` `ON DELETE CASCADE` |
| `company_id` | `UUID` | não | | FK `companies.id` `ON DELETE CASCADE` |
| `step` | `step` | não | | |
| `status` | `job_item_status` | não | `'PENDING'` | |
| `priority` | `SMALLINT` | não | | `STEP_PRIORITY[step]`; maior primeiro (empresa já iniciada antes de empresa nova) |
| `seq` | `BIGINT` | não | `GENERATED ALWAYS AS IDENTITY` | ordem de criação; desempate da fila (acréscimo ao README §9) |
| `attempt_count` | `INTEGER` | não | `0` | incrementado a cada reserva |
| `next_retry_at` | `TIMESTAMPTZ` | sim | | |
| `locked_until` | `TIMESTAMPTZ` | sim | | prazo de posse **e token de posse**: nulo fora de `RUNNING` |
| `error_code` | `TEXT` | sim | | |
| `created_at` | `TIMESTAMPTZ` | não | | acréscimo ao README §9 (tempo de fila) |
| `updated_at` | `TIMESTAMPTZ` | não | | |

Restrições: `UNIQUE (job_id, company_id, step)`; `CHECK attempt` (`attempt_count >= 0`); `CHECK priority` (`priority BETWEEN 0 AND 5`). Índices: `(status, next_retry_at)`; `ix_job_items_claim (job_id, status, priority DESC, seq)` (índice de reserva).

`id` continua `UUID` (regra geral de §5); a spec 07 pedia `BIGINT IDENTITY` só para ter ordem de criação, e é isso que `seq` dá sem mudar o tipo da chave. No ORM: `mapped_column(BigInteger, Identity(always=True), nullable=False)`; nenhuma função de repositório recebe `seq`.

#### `provider_usage`

| Coluna | Tipo | N | Padrão | Observação |
|---|---|---|---|---|
| `id` | `UUID` | não | | PK |
| `job_id` | `UUID` | sim | | FK `jobs.id` `ON DELETE SET NULL`; nulo em uso fora de job (linha de comando) |
| `provider` | `TEXT` | não | | |
| `operation` | `TEXT` | não | | `search`, `match` ou `verify` |
| `units` | `INTEGER` | não | | |
| `estimated_cost_usd` | `NUMERIC(12,6)` | não | | |
| `actual_cost_usd` | `NUMERIC(12,6)` | sim | | nulo enquanto a chamada está em curso |
| `metadata_minimized` | `JSONB` | não | `'{}'` | |
| `created_at` | `TIMESTAMPTZ` | não | | |

Restrições: `CHECK units` (`units >= 0`); `CHECK costs` (`estimated_cost_usd >= 0 AND (actual_cost_usd IS NULL OR actual_cost_usd >= 0)`). Índices: `(job_id, provider, operation)`; `(created_at)`.

#### `suppression_list`

| Coluna | Tipo | N | Observação |
|---|---|---|---|
| `type` | `contact_type` | não | PK (1/2) |
| `value_hash` | `CHAR(64)` | não | PK (2/2); **só o hash**, nunca o valor |
| `reason` | `suppression_reason` | não | |
| `created_at` | `TIMESTAMPTZ` | não | |

Restrição: `CHECK value_hash` (formato).

### 5.7 `app/repositories/`

Regras comuns (valem para todas as funções abaixo):

- Um módulo por tabela ou agregado; funções `async` em nível de módulo; o **primeiro parâmetro é sempre `session: AsyncSession`**. A função **não** abre transação, não faz `commit` nem `rollback`: quem chama controla (§5.1.9). Pode fazer `flush`.
- Toda função que grava data recebe `now: datetime` (de `deps.clock.now()`).
- Toda escrita em tabela compartilhada passa por aqui. Se a trilha precisa de uma escrita que não existe, pede (§12); não escreve SQL de `INSERT`/`UPDATE`/`DELETE` no próprio pacote.
- Leituras: as poucas listadas aqui são as usadas por mais de uma trilha. Leituras específicas ficam no pacote da trilha, com `select()` sobre `app.repositories.models`.
- Entradas compostas são `@dataclass(frozen=True, slots=True, kw_only=True)` em `app/repositories/types.py`.
- (ADR-0007) **Erro sem dado.** Os `ValueError` criados ou alterados pelo ADR-0007 (`decide_link`, `attach_evidence`, `add_evidence`) têm mensagem fixa, em inglês, sem o valor recusado (nem trecho, URL, e-mail, telefone, `id` ou item de lista). Essas validações de entrada rodam **antes** de qualquer comando SQL, para que valor inválido não chegue ao banco e volte na mensagem de erro dele. Como segunda barreira, o engine é criado com `hide_parameters=True`: `create_async_engine(database_url, pool_pre_ping=True, hide_parameters=True)`. Isto vale sobre o texto de §5.1.9, que ainda mostra a chamada sem o argumento. Com ele, o SQLAlchemy não escreve os parâmetros do comando no log nem na mensagem das exceções que levanta.
- (ADR-0007) **Ordem de travas nos vínculos.** Quem trava mais de uma destas linhas na mesma transação trava nesta ordem: `companies`, depois `domains`, depois `company_domains`. Os detalhes estão em `decide_link`, `recompute_company_domain_state` e `mark_shared`.

```python
# app/repositories/types.py  (todas: @dataclass(frozen=True, slots=True, kw_only=True))

class CompanyUpsert:
    cnpj: str                                # normalizado
    import_id: UUID
    legal_name: str | None = None
    trade_name: str | None = None
    city: str | None = None
    state: str | None = None

class BulkResult:
    created: int
    updated: int

class RegistryRecordUpsert:
    cnpj: str
    status: RegistryStatus
    status_date: date | None
    is_head: bool
    legal_nature_code: str | None
    cnae_main: str | None
    email_domain: str | None                 # FQDN canônico ou None
    email_domain_kind: EmailDomainKind | None
    snapshot: str                            # "YYYY-MM"

class LinkProposal:
    company_id: UUID
    domain_id: UUID
    kind: DomainLinkKind
    source: DomainSource

class LinkDecision:
    company_id: UUID
    domain_id: UUID
    kind: DomainLinkKind
    source: DomainSource
    status: DomainLinkStatus                 # CONFIRMED, REJECTED ou REVIEW_REQUIRED (nunca CANDIDATE)
    decided_by: DecidedBy
    inherited: bool = False
    rule_version: str = RULE_VERSION_UNSET
    confidence: float | None = None
    reasons: tuple[str, ...] = ()

class EvidenceCreate:
    domain_id: UUID
    company_id: UUID | None
    source_type: EvidenceSourceType
    kind: EvidenceKind
    source_url: str
    excerpt: str
    captured_at: datetime

class ContactUpsert:
    type: ContactType
    normalized_value: str
    origin: ContactOrigin
    company_id: UUID | None = None           # obrigatório se origin == IMPORT ou REGISTRY
    domain_id: UUID | None = None            # obrigatório se origin == SITE
    department: Department = Department.UNKNOWN
    department_confidence: float | None = None
    rule_id: str | None = None
    evidence_id: UUID | None = None
    looks_personal: bool = False             # ADR-0005; só a T4 passa True
    deobfuscated: bool = False               # ADR-0005; só a T4 passa True

class ContactCheckUpsert:
    type: ContactType
    normalized_value: str
    status: EmailCheckStatus | PhoneCheckStatus
    provider: str
    line_type: PhoneLineType | None = None
    expires_at: datetime | None = None
    metadata_minimized: dict[str, MetadataValue] = field(default_factory=dict)   # (revisão final) §5.1.8; a anotação do código ainda é a larga

class SuppressionOutcome:
    created: bool                            # False se o hash já estava na lista
    contacts_deleted: int
    checks_deleted: int                      # 0 ou 1
    evidence_deleted: int
    evidence_redacted: int                   # evidências mantidas com o valor trocado por "[suprimido]"

class JobCreate:
    import_id: UUID
    options: JobOptions
    budget_usd: Decimal
    max_companies: int | None = None
    idempotency_key: str | None = None

class ClaimedItem:
    id: UUID
    job_id: UUID
    company_id: UUID
    step: Step
    attempt: int                             # attempt_count depois da reserva (1 na primeira)
    options: JobOptions
    locked_until: datetime                   # token de posse: o valor gravado nesta reserva

class SeedCompany:
    company_id: UUID
    cnpj: str                                # vira o próximo cursor

class ProviderUsageCreate:
    job_id: UUID | None
    provider: str
    operation: str
    units: int
    estimated_cost_usd: Decimal
```

#### `app/repositories/imports.py`

```python
async def create_import(session, *, kind: ImportKind, filename: str, sha256: str,
                        now: datetime) -> tuple[UUID, bool]: ...
async def reopen_import(session, import_id: UUID, *, filename: str) -> None: ...
async def finish_import(session, import_id: UUID, *, status: ImportStatus, row_count: int,
                        accepted_count: int, rejected_count: int,
                        rejected_report: Sequence[Mapping[str, int | str]]) -> None: ...
async def get_import(session, import_id: UUID) -> ImportRow | None: ...
async def get_import_by_sha256(session, *, kind: ImportKind, sha256: str) -> ImportRow | None: ...
```

- `create_import` (R31): `INSERT … ON CONFLICT (kind, sha256) DO NOTHING RETURNING id`, com `status = PROCESSING`; se nada voltou, `SELECT` da linha existente. Devolve `(id, criado)`. Nunca cria a segunda linha para o mesmo `(kind, sha256)`.
- `reopen_import`: volta a linha a `PROCESSING`, zera as três contagens e o relatório, atualiza `filename`; `created_at` não muda. É o "reaproveitar o registro" das regras R13 e R20 da spec 01.
- O que fazer quando `criado` é falso é regra da T1 (spec 01): empresas com importação anterior `COMPLETED` → devolve `ImportSummary(already_imported=True)` com as contagens gravadas, sem reprocessar; anterior `PROCESSING` ou `FAILED` → `reopen_import` e processa do início; decisões de revisão → sempre `reopen_import` e reaplica.
- `finish_import` trunca `rejected_report` em `REJECTED_REPORT_MAX_ENTRIES` e levanta `ValueError` se alguma entrada tiver chave diferente de `line` e `reason`, `line` negativo ou não inteiro, ou `reason` fora do padrão de `error_code`. `line = 0` é aceito (erro do arquivo inteiro, §5.6).

#### `app/repositories/companies.py`

```python
async def upsert_company(session, data: CompanyUpsert, *, now: datetime) -> tuple[UUID, bool]: ...
async def bulk_upsert_companies(session, rows: Sequence[CompanyUpsert], *, now: datetime) -> BulkResult: ...
async def get_company(session, company_id: UUID) -> CompanyRow | None: ...
async def get_company_by_cnpj(session, cnpj: str) -> CompanyRow | None: ...
async def set_eligibility(session, company_id: UUID, eligibility: Eligibility, *, now: datetime) -> None: ...
async def set_domain_state(session, company_id: UUID, state: CompanyDomainState, *, now: datetime,
                           force: bool = False) -> bool: ...
async def mark_searched(session, company_id: UUID, *, now: datetime) -> None: ...
async def list_companies_for_seeding(session, import_id: UUID, *, after_cnpj: str | None,
                                     limit: int) -> list[SeedCompany]: ...
async def count_companies(session, import_id: UUID) -> int: ...
```

- `list_companies_for_seeding` (A15): empresas com `import_id` dado, na ordem `(cnpj_root, is_head DESC, cnpj)`, por conjunto de chaves (nunca `OFFSET`): com `after_cnpj`, só as que vêm depois de `(cnpj_root(after_cnpj), cnpj_is_head(after_cnpj), after_cnpj)` nessa ordem. `limit` entre 1 e 1.000, senão `ValueError`. O worker guarda o `cnpj` da última linha com `set_seed_progress`.
- `upsert_company` (R16): `INSERT … ON CONFLICT (cnpj) DO UPDATE`. Na inserção calcula `cnpj_root` e `is_head` com `app.core.normalize`. No conflito: `legal_name`, `trade_name`, `city`, `state` recebem o valor novo **só se ele não for nulo nem vazio** (senão o antigo fica); `import_id` e `updated_at` recebem os novos (sempre, mesmo que nenhum campo mude: D01, A18); `eligibility`, `domain_state`, `domain_state_at`, `last_search_at`, `created_at` e `id` **nunca** mudam. Devolve `(id, criado)`.
- `bulk_upsert_companies`: mesma regra, em um único comando para até 1.000 linhas; `ValueError` acima disso ou com CNPJ repetido na mesma chamada.
- `set_domain_state` (R16): aplica e devolve `True`, exceto quando o estado atual é `CONFIRMED` e o novo é diferente e `force` é falso: não altera e devolve `False`. Grava `domain_state_at = now` só quando o estado muda. `force=True` é reservado a `recompute_company_domain_state(force=True)`, chamado pela revisão humana (T8), por `mark_shared` e por `decide_link` quando um vínculo sai de `CONFIRMED` (R34). Em código de produção, o estado `CONFIRMED` só é gravado por `recompute_company_domain_state`; ninguém chama `set_domain_state(CONFIRMED)` direto (o step de preparação de §7.5 é a única exceção, e é de teste).

#### `app/repositories/registry.py`

```python
async def bulk_upsert_registry_records(session, rows: Sequence[RegistryRecordUpsert], *, now: datetime) -> int: ...
async def set_email_domain_stats(session, *, email_domain: str, root_count: int,
                                 kind: EmailDomainKind) -> int: ...
async def get_registry_record(session, cnpj: str) -> RegistryRecordRow | None: ...
```

`bulk_upsert_registry_records`: `ON CONFLICT (cnpj) DO UPDATE` de todas as colunas **só se** `excluded.snapshot >= registry_records.snapshot` (snapshot mais antigo não sobrescreve o mais novo); até 1.000 linhas; devolve quantas foram inseridas ou atualizadas (as ignoradas por snapshot antigo são `len(rows)` menos o retorno; não há tupla). `email_domain` nulo exige `email_domain_kind` nulo (não há `NONE`). Leituras da T2 (`last_loaded_at`, sinais de compartilhado, leitura paginada de empresas) ficam em `app/services/registry/`, com `select()`. `set_email_domain_stats` atualiza `email_domain_root_count` e `email_domain_kind` de todas as linhas com aquele `email_domain`; devolve a contagem.

**Contatos do cadastro (ADR-0005).** Este módulo não grava contato e `RegistryRecordUpsert` não ganhou campo: o e-mail completo e os telefones 1 e 2 lidos pela carga são gravados pela T2 com `contacts.upsert_contact` (`origin = REGISTRY`, `company_id` da empresa importada com aquele CNPJ), um contato por valor. `registry_records` continua guardando só o domínio do e-mail (sinal).

#### `app/repositories/domains.py`

```python
async def get_or_create_domain(session, raw: str) -> DomainRow: ...
async def get_domain_by_fqdn(session, fqdn: str) -> DomainRow | None: ...
async def set_dns_result(session, domain_id: UUID, *, dns_status: DnsStatus | None = None,
                         mx_status: MxStatus | None = None, now: datetime) -> None: ...
async def set_catch_all(session, domain_id: UUID, catch_all: bool | None) -> None: ...   # None = volta a desconhecido
async def mark_needs_js(session, domain_id: UUID) -> None: ...
async def mark_crawled(session, domain_id: UUID, *, now: datetime) -> None: ...
async def mark_shared(session, domain_id: UUID, reason: SharedReason, *, now: datetime) -> list[UUID]: ...
async def count_linked_roots(session, domain_id: UUID) -> int: ...
```

- `get_or_create_domain`: aplica `normalize_fqdn`; `None` → `ValueError("invalid fqdn")`; `INSERT … ON CONFLICT (fqdn) DO NOTHING` e devolve a linha (nova ou existente). É também como nasce a linha de um domínio que só aparece em e-mail (T6) e como a T2 obtém o `domain_id` antes de `mark_shared`: todas as funções deste módulo recebem `domain_id`, nunca `fqdn`.
- `set_dns_result`: grava só os argumentos não nulos e `checked_at = now`.
- Estado de e-mail do domínio (A12): não há tipo `DomainMailState`. A T6 lê `mx_status`, `catch_all` e `checked_at` da `DomainRow` (`get_domain_by_fqdn`) e grava com `set_dns_result` e `set_catch_all`.
- `mark_shared` é também o "rebaixamento em massa dos vínculos de um domínio" que a spec 03 procura (R27 dela).
- `mark_shared`: se já é compartilhado, não faz nada e devolve `[]`. Senão: `is_shared = true`, `shared_reason = reason`; todo vínculo `CONFIRMED` desse domínio com `decided_by` diferente de `HUMAN` vira `REVIEW_REQUIRED`; para cada empresa afetada chama `recompute_company_domain_state(..., force=True)`; devolve os `company_id` afetados. Nunca desfaz o compartilhamento.
- `mark_shared`, motivo (ADR-0007): `"DOMAIN_SHARED"` é **acrescentado** ao fim das `reasons` que o vínculo já tinha (não as substitui; se já está na lista, não repete). `decided_by`, `checked_at`, `confidence`, `rule_version` e `evidence_seq_at_decision` do vínculo não mudam; `updated_at = now`. É esse motivo que tira o vínculo da zona cinzenta do LLM (`decide_link`, passo 4) e que `decide_link` não apaga (passo 7).
- `mark_shared`, travas (ADR-0007), nesta ordem, para respeitar a ordem de `decide_link` (empresa antes do domínio):
  1. lê, sem trava, os `company_id` com vínculo a esse domínio (qualquer status) e trava essas empresas em ordem crescente de `id`: `SELECT id FROM companies WHERE id = ANY(:ids) ORDER BY id FOR UPDATE`;
  2. grava `is_shared` e `shared_reason` (`UPDATE domains … WHERE id = :domain_id AND is_shared = false`). Esse comando espera toda `decide_link` em andamento sobre o domínio (que o tem em `FOR SHARE`). Se nenhuma linha foi alterada (outra transação marcou antes), devolve `[]`;
  3. **relê** os vínculos `CONFIRMED` não humanos do domínio com `FOR UPDATE`, em ordem de `(company_id, id)`: a releitura enxerga o que as decisões esperadas no passo 2 confirmaram;
  4. empresa que aparece no passo 3 e não foi travada no passo 1 é travada agora, em ordem de `id`. É o único ponto fora da ordem empresa → domínio; se coincidir com uma `decide_link` dessa empresa, o Postgres detecta o deadlock e aborta uma das duas transações, sem gravar estado inconsistente;
  5. rebaixa os vínculos do passo 3 e recalcula cada empresa afetada, em ordem de `id`, com `recompute_company_domain_state(..., force=True)`.
- `count_linked_roots`: número de `cnpj_root` distintos entre as empresas com vínculo (qualquer status diferente de `REJECTED`) ao domínio. Usado para `SHARED_DOMAIN_ROOT_THRESHOLD`.

#### `app/repositories/company_domains.py`

```python
async def propose_link(session, data: LinkProposal, *, now: datetime) -> UUID: ...
async def decide_link(session, data: LinkDecision, *, now: datetime) -> bool: ...
async def attach_evidence(session, company_domain_id: UUID, evidence_ids: Sequence[UUID]) -> None: ...
async def get_link(session, company_id: UUID, domain_id: UUID, kind: DomainLinkKind) -> CompanyDomainRow | None: ...
async def get_link_by_id(session, company_domain_id: UUID, *, for_update: bool = False) -> CompanyDomainRow | None: ...
async def recompute_company_domain_state(session, company_id: UUID, *, now: datetime,
                                         force: bool = False) -> CompanyDomainState: ...
```

- `propose_link` (R16): insere com `status = CANDIDATE`, `decided_by = NULL`. Se o vínculo `(company_id, domain_id, kind)` já existe: **não** muda `status`, `decided_by` nem nada da decisão; troca `source` só se a nova for mais forte (`DOMAIN_SOURCE_STRENGTH`). Devolve o `id`.
- `decide_link` (R26; passos reescritos pelo ADR-0007): devolve `True` se gravou a decisão e `False` se não alterou nada. `data.status == CANDIDATE` → `ValueError`. Quem decide chama `recompute_company_domain_state` na mesma transação; `decide_link` só o chama sozinho no passo 8. Os passos rodam nesta ordem, e o primeiro que devolve encerra a função:

  1. **Validação das `reasons` (ADR-0007), antes de qualquer SQL.** O formato depende do autor, porque `HUMAN` grava, pela revisão manual da spec 08, uma nota livre que o código curto não comporta. Qualquer violação → `ValueError("invalid reasons")`, mensagem fixa: não contém o item recusado, o tamanho nem a posição. Lista vazia é aceita. Em todos os autores, no máximo 10 itens e todos `str`.
     - `data.decided_by` em `RULE` ou `LLM`: cada item casa **por inteiro** (`re.fullmatch`) com `^[A-Z][A-Z0-9_]{0,39}(:[A-Za-z0-9_.-]{1,253})?$` (código em maiúsculas, com sufixo opcional em minúsculas depois de `:`, como `BLOCKLISTED:news`). Isto exclui texto livre, espaço, e-mail e `manual_review` em minúsculas.
     - `data.decided_by == HUMAN`: cada item tem de 1 a 500 caracteres e nenhum caractere de controle (categoria Unicode `Cc`: `\x00`–`\x1f` e `\x7f`–`\x9f`, inclusive quebra de linha e tabulação). É o único lugar em que texto livre entra em `reasons`; por isso a exportação da revisão (spec 08) trata o campo como entrada não confiável (fórmula de planilha, §5.7 da spec 08).
  2. **Travas (ADR-0007), sempre nesta ordem, exista ou não o vínculo:**
     1. a empresa: `SELECT id FROM companies WHERE id = :company_id FOR UPDATE`;
     2. o domínio, lendo `is_shared`: `SELECT is_shared FROM domains WHERE id = :domain_id FOR SHARE`;
     3. o vínculo: `SELECT … FROM company_domains WHERE company_id = … AND domain_id = … AND kind = … FOR UPDATE`. A linha lida é `atual` (pode não existir).

     A trava da empresa serializa todas as decisões e recálculos da mesma empresa (é o que sustenta R34 sob concorrência). A trava do domínio impede que `mark_shared` grave `is_shared` no meio de uma decisão: `mark_shared` espera a decisão terminar e a enxerga ao reler. Nenhuma função deste pacote trava nessas tabelas em outra ordem (`mark_shared`: ver `domains.py`). Empresa ou domínio inexistente: nada muda em relação a antes (a inserção falha pela FK). As travas pressupõem o isolamento padrão do Postgres (`READ COMMITTED`).
  3. **Guarda do domínio compartilhado (ADR-0007).** `is_shared` verdadeiro, `data.status == CONFIRMED` e `data.decided_by != HUMAN` → `False`. Em domínio compartilhado só `HUMAN` grava `CONFIRMED`; `RULE` e `LLM` continuam podendo gravar `REVIEW_REQUIRED` e `REJECTED`, sujeitos aos passos seguintes.
  4. **Restrição do LLM (ADR-0007).** Vale quando `data.decided_by == LLM` e substitui, para esse autor, a regra de autoridade do passo 6. O LLM **nunca cria vínculo**: `atual` inexistente → `False`. Com `atual` existente, segue para a gravação (passo 7) só se uma destas condições vale; senão → `False`:
     - (a) **zona cinzenta de verdade:** `atual.status == REVIEW_REQUIRED`, `atual.decided_by == RULE` e `"DOMAIN_SHARED"` não está em `atual.reasons` (o matcher só atua aí, README §7; o portão determinístico da T3 já rodou antes da gravação);
     - (b) `atual.decided_by == LLM` (o LLM regrava decisão própria, com qualquer status).

     (ADR-0007, P6) A condição (b) vale **mesmo** que as `reasons` tenham `DOMAIN_SHARED`: o vínculo confirmado por `LLM` e rebaixado por `mark_shared` (`REVIEW_REQUIRED`, `decided_by = LLM`, com `DOMAIN_SHARED`) aceita nova decisão do `LLM`, mas nunca `CONFIRMED` (passo 3). Resta ao LLM `REJECTED` ou `REVIEW_REQUIRED`, o lado seguro; aceito pelo dono.

     Portanto o LLM recebe `False` sobre vínculo `CANDIDATE` (nenhuma regra avaliou), sobre vínculo decidido por `HUMAN`, sobre vínculo `CONFIRMED` ou `REJECTED` por `RULE` e sobre vínculo em revisão por domínio compartilhado.
  5. **Guarda do confirmado por IA (V12; definição de evidência nova trocada pelo ADR-0007).** `atual.status == CONFIRMED`, `atual.decided_by == LLM`, `data.decided_by == RULE` e `data.status != CONFIRMED`: grava **só se existe evidência nova**; sem ela → `False`. `RULE` confirmando (`data.status == CONFIRMED`) não cai neste passo e segue para o passo 6.
  6. **Autoridade** (`data.decided_by` igual a `RULE` ou `HUMAN`): grava se `atual` não existe (cria o vínculo), se `atual.decided_by` é nulo (`CANDIDATE`) ou se `DECIDED_BY_AUTHORITY[data.decided_by] >= DECIDED_BY_AUTHORITY[atual.decided_by]`; senão → `False`.
  7. **Gravação.** `status`, `decided_by`, `inherited`, `rule_version`, `confidence`, `reasons`, `checked_at = now`, `updated_at = now`; `source` segue a regra de `propose_link`. (ADR-0007) Mais duas regras:
     - `evidence_seq_at_decision = (SELECT COALESCE(MAX(seq), 0) FROM company_domain_evidence WHERE company_domain_id = :atual_id)`, em **toda** decisão gravada, de qualquer autor; `0` quando o vínculo é criado agora ou não tem evidência ligada.
     - **`DOMAIN_SHARED` não é apagado:** se `is_shared` é verdadeiro, `"DOMAIN_SHARED"` está em `atual.reasons` e não está em `data.reasons`, as `reasons` gravadas são `data.reasons` seguidas de `"DOMAIN_SHARED"`. Vale para qualquer autor, inclusive `HUMAN`. O limite de 10 itens do passo 1 é da entrada; este acréscimo não é recusado.
  8. **Invariante R34 (V12): empresa com `domain_state = CONFIRMED` tem pelo menos um vínculo `CONFIRMED`.** Quando a decisão gravada tira o vínculo de `CONFIRMED` (`atual.status == CONFIRMED` e `data.status != CONFIRMED`), `decide_link` chama, na mesma transação, `recompute_company_domain_state(session, data.company_id, now=now, force=True)`. Só `decide_link` e `mark_shared` tiram vínculo de `CONFIRMED`, e os dois recalculam com `force=True` com a empresa travada; por isso o invariante vale ao fim de toda transação, também quando duas rodam ao mesmo tempo (ADR-0007). Quem chama pode chamar `recompute_company_domain_state` de novo (T8 chama): é idempotente.

  **Evidência nova (ADR-0007; substitui a definição por `captured_at > atual.checked_at` do ADR-0004, V12).** Existe ligação deste vínculo criada depois da última decisão, medida pela sequência e não pelo relógio:

  ```sql
  SELECT EXISTS (
    SELECT 1 FROM company_domain_evidence cde
    WHERE cde.company_domain_id = :atual_id
      AND cde.seq > COALESCE(:atual_evidence_seq_at_decision, 0)
  )
  ```

  Ou seja: quem reavalia por regra grava a evidência com `add_evidence`, liga ao vínculo com `attach_evidence` e **só então** chama `decide_link`, tudo na mesma transação. `captured_at` e `checked_at` não entram na conta. Não conta: evidência não ligada a **este** vínculo; ligação que já existia quando a decisão atual foi gravada; evidência repetida (`add_evidence` devolve o `id` existente e `attach_evidence` não cria ligação nova, logo não há `seq` novo). `decide_link` não olha o `kind` da evidência: avaliar se ela justifica o rebaixamento é de quem decide (T3). `mark_shared` não passa por `decide_link` e continua rebaixando vínculo `CONFIRMED` não humano (o compartilhamento é o fato novo).

  **Limitação aceita (ADR-0007).** A evidência ligada ao vínculo **antes** de uma decisão lenta do LLM não conta como nova, mesmo que o modelo não a tenha visto: o `seq` dela é menor ou igual ao `evidence_seq_at_decision` gravado quando o LLM decide. A regra não rebaixa esse vínculo; ele fica para a revisão humana (`HUMAN` não passa pela guarda).
- `attach_evidence` (ADR-0007): antes de inserir, lê o vínculo e todas as evidências pedidas e confere **cada uma**: `evidence.domain_id == vínculo.domain_id`, e `evidence.company_id` nulo **ou** igual a `vínculo.company_id`. Qualquer diferença, vínculo inexistente ou evidência inexistente → `ValueError("evidence does not belong to link")`, mensagem fixa, sem `id`, URL nem trecho; nesse caso nenhuma ligação é inserida (valida tudo antes de gravar). Depois: `INSERT … ON CONFLICT DO NOTHING` em `company_domain_evidence`, na ordem de `evidence_ids`; o banco gera `seq`. Lista vazia não toca no banco.
- `get_link_by_id`: usado pela T8 ao aplicar decisões de revisão (o CSV traz `company_domain_id`); `for_update=True` trava a linha. A decisão humana é gravada com `decide_link(decided_by=HUMAN)` seguido de `recompute_company_domain_state(force=True)`; não existe `set_manual_decision`.
- `recompute_company_domain_state`: (ADR-0007) primeiro trava a empresa (`SELECT id FROM companies WHERE id = :company_id FOR UPDATE`; se quem chamou já a travou na mesma transação, como `decide_link` e `mark_shared`, a trava é a mesma e não há espera), e só depois lê os vínculos: assim duas transações que mexem em vínculos diferentes da mesma empresa não calculam o estado uma sem ver a outra. Em seguida olha os vínculos da empresa (qualquer `kind`): algum `CONFIRMED` → `CONFIRMED`; senão algum `REVIEW_REQUIRED` → `REVIEW_REQUIRED`; senão, **sem** `force`, mantém o estado atual, e **com** `force=True` grava `FREE_EXHAUSTED` se `companies.last_search_at` é nulo, senão `NOT_FOUND` (é a tabela da spec 08 R21; sem essa linha uma empresa `CONFIRMED` que perde o único vínculo confirmado ficaria `CONFIRMED`, contra R34). Grava com `set_domain_state(..., force=force)` e devolve o estado resultante. Sem `force`, a empresa `CONFIRMED` não sai de `CONFIRMED` por esta função (guarda de `set_domain_state`); isso não fere R34 porque toda escrita que tira vínculo de `CONFIRMED` recalcula com `force=True`. Os estados `FREE_EXHAUSTED` e `NOT_FOUND` são gravados pela T3 com `set_domain_state`.

#### `app/repositories/evidence.py`

```python
async def add_evidence(session, data: EvidenceCreate, *, now: datetime) -> UUID: ...   # (ADR-0007) ganhou `now`
```

Calcula `content_hash` (fórmula de §5.6, separador `\x1f`); `len(excerpt) > EVIDENCE_EXCERPT_MAX_CHARS` → `ValueError`; (revisão final 4, N4) `len(source_url) > 2048` → `ValueError("source_url acima de 2048 caracteres")` (limita o custo da busca do valor na URL; nenhum `.feature` nem spec de trilha usa URL maior); se já existe evidência com o mesmo `(domain_id, company_id, content_hash)`, devolve o `id` existente sem inserir (e sem mudar `captured_at`).

(ADR-0007) Recusas novas, todas **antes de qualquer SQL** e com `ValueError` de mensagem fixa, que não contém o trecho, a URL nem a data:

| Condição | Mensagem |
|---|---|
| `"\x00"` ou `"\x1f"` em `data.excerpt` ou em `data.source_url` (ADR-0007, P7: `\x1f` é o separador de `content_hash`, §5.6; sem a recusa, dois conteúdos diferentes poderiam ter o mesmo hash) | `"invalid evidence text"` |
| `data.captured_at > now` (data de captura no futuro) | `"captured_at in the future"` |

`now` é o relógio de quem chama (`deps.clock.now()`), como nas demais funções deste pacote; `captured_at == now` é aceito. `captured_at` continua sendo só registro (exportação, auditoria): não decide mais o que é evidência nova (`decide_link`). A mudança de assinatura alcança quem chama `add_evidence`: specs 03 e 04 (ADR-0007, P3).

#### `app/repositories/contacts.py`

```python
async def upsert_contact(session, data: ContactUpsert, *, pepper: bytes, now: datetime) -> UUID | None: ...
async def upsert_contact_check(session, data: ContactCheckUpsert, *, pepper: bytes, now: datetime) -> bool: ...
async def get_contact_check(session, contact_type: ContactType, value_hash: str) -> ContactCheckRow | None: ...
async def get_contact_checks(session, keys: Sequence[tuple[ContactType, str]]
                             ) -> dict[tuple[ContactType, str], ContactCheckRow]: ...
async def list_contacts_for_validation(session, company_id: UUID) -> list[ContactRow]: ...
```

- `upsert_contact` é a única escrita de contato: não existem `upsert_site_contact`, `SiteEvidenceDraft` nem `UpsertOutcome` (A10). Contato de site: primeiro `add_evidence`, depois `upsert_contact(evidence_id=...)`. Contato do cadastro da Receita (ADR-0005): `upsert_contact` com `origin=REGISTRY` e `company_id`, sem `evidence_id` (não há página). Retorno `None` significa **suprimido** (nada foi gravado no contato), para qualquer origem; `upsert_contact` de valor suprimido **não escreve nada**, nem na evidência (revisão final 4; abaixo).
- `get_contact_checks`: leitura em lote por `(type, value_hash)`; chave sem linha fica fora do dicionário.
- `list_contacts_for_validation` (A12): os contatos da empresa (`company_id`) mais os de todo domínio com vínculo `CONFIRMED` a ela, sem repetição de linha, ordenados por `(type, normalized_value)`. É a definição de "contatos de uma empresa" do README §9.

- `upsert_contact` (R16, R17): valida dono × origem (`IMPORT` e `REGISTRY` exigem `company_id` e `domain_id` nulo; `SITE` exige `domain_id` e `company_id` nulo; `ValueError` se inconsistente); calcula `value_hash`; **se o par `(type, value_hash)` está em `suppression_list`, não grava e devolve `None`** (qualquer origem, inclusive `REGISTRY`). Senão insere, ou, no conflito do índice único parcial do dono: `last_seen_at = now`; `department`, `department_confidence` e `rule_id` são trocados só se o atual é `UNKNOWN` ou se a confiança nova é maior que a atual; `evidence_id` é trocado só se o atual é nulo; `looks_personal = atual OR novo` (uma vez marcado, fica); `deobfuscated = atual AND novo` (se o mesmo valor foi visto alguma vez em claro, deixa de contar como desofuscado); `origin`, `first_seen_at` e `id` nunca mudam. Devolve o `id`.
- Consequência para `IMPORT` × `REGISTRY` (os dois têm a empresa como dono e disputam o mesmo índice `uq_contacts_company_value`): o mesmo valor para a mesma empresa é **uma** linha, e a origem é a de quem gravou primeiro (na ordem normal de operação, `IMPORT`, porque a carga da Receita roda depois da importação). O mesmo valor publicado no site é outra linha (dono = domínio, origem `SITE`); na exportação a spec 08 emite esse valor uma vez só, pela linha `SITE`.
- A exclusão por supressão não é função deste módulo: é feita por inteiro em `suppression.add_suppression` (abaixo).
- `upsert_contact_check` (R16): chave `(type, value_hash)`. Grava e devolve `True`, exceto quando existe linha **não expirada** (`expires_at` nulo ou `> now`) com `provider != "local"` e o novo `provider == "local"`: resultado pago não é rebaixado por validação local; devolve `False`. `status` incompatível com `type`, ou `line_type` em e-mail → `ValueError`. `checked_at = now`.
- **(revisão final) Valor suprimido e trava por valor.** `upsert_contact` e `upsert_contact_check` tomam, antes de ler `suppression_list`, a trava **compartilhada** `lock_value(session, type, value_hash, shared=True)` (`pg_advisory_xact_lock_shared(hashtextextended('<type>:<hash>', 0))`); `add_suppression` toma a **exclusiva** da mesma chave. Assim as gravações não se bloqueiam entre si (nenhum impasse por ordem de valores) e a supressão espera todas elas, sem janela entre "li que não estava suprimido" e "gravei". `upsert_contact` com valor suprimido devolve `None` e **não grava nada**, nem toca a evidência (revisão final 4: o "scrub" que a revisão final 1 pôs aqui foi desfeito; ele causava FK quebrada para o contato seguinte da mesma página, impasse com a supressão de outro valor e redação de evidência de outro domínio). **Contrato da T4 (aviso):** a reentrada de valor suprimido em evidência é barrada **antes**, pela T4: consulta a supressão (`SuppressionChecker`) sobre cada valor encontrado e **não** chama `add_evidence` com trecho nem URL que contenham valor suprimido. A rede de segurança é a próxima `add_suppression` do mesmo valor, que redige a evidência do escopo. `upsert_contact_check` com valor suprimido não grava e devolve `False` (o mesmo `False` de "não rebaixa resultado pago"). `upsert_contact_check` valida `metadata_minimized` com `validate_metadata` (§5.1.8) antes de gravar e converte `Decimal` em `str` no JSONB.

#### `app/repositories/suppression.py`

```python
async def add_suppression(session, *, contact_type: ContactType, normalized_value: str,
                          reason: SuppressionReason, pepper: bytes, now: datetime) -> SuppressionOutcome: ...
async def suppressed_hashes(session, contact_type: ContactType, hashes: Sequence[str]) -> set[str]: ...
```

`add_suppression` (R17) recebe o valor **normalizado**, calcula o hash e faz tudo na transação de quem chamou. (Revisão final) **Passo 0:** `_validate_value` recusa com `ValueError("valor de supressão inválido")` (mensagem fixa, sem o valor) o que não é a forma normalizada: e-mail com `normalize_email(v) != v`; telefone com `normalize_phone_br(v) != v` ou com menos de 10 dígitos. A mesma validação vale para `value_patterns` e `redact_excerpt`. **Passo 0b:** toma a trava exclusiva `lock_value(session, type, value_hash)` (§5.7 `contacts.py`).

1. Insere `(type, value_hash, reason, created_at)` com `ON CONFLICT DO NOTHING` (`created` diz se inseriu; `reason` e `created_at` originais são mantidos).
2. Apaga todo contato com aquele `(type, value_hash)`, de empresa ou de domínio, guardando os `evidence_id`.
3. Apaga a linha de `contact_checks` com aquele `(type, value_hash)`.
4. Para cada evidência guardada: se nenhuma linha de `contacts` nem de `company_domain_evidence` ainda a referencia, apaga a evidência; senão, **substitui o trecho inteiro** por `[suprimido]` (revisão final: não mais só a ocorrência do valor) e recalcula `content_hash`. Ver "Escopo da redação" abaixo.
5. (ADR-0007) **Colisão na redação** (mantida: o `.feature` aprovado "suprimir o segundo valor funde as evidências que ficaram com o mesmo trecho" a exige; o pedido de mantê-la só com o `content_hash` original contradiz esse cenário e ficou pendente de decisão do dono). Antes de gravar o trecho redigido do passo 4, procura outra evidência com o mesmo `domain_id`, o mesmo `company_id` (nulo dos dois lados conta como igual) e o `content_hash` recalculado. Se existe (dois trechos que só diferiam pelo valor suprimido), a redigida **não** é regravada, porque violaria o índice único; em vez disso:
   1. as ligações dela em `company_domain_evidence` passam para a evidência existente, **herdando o `seq` da ligação apagada** (ADR-0007, P8): `INSERT INTO company_domain_evidence (company_domain_id, evidence_id, seq) OVERRIDING SYSTEM VALUE SELECT company_domain_id, :existente, seq FROM company_domain_evidence WHERE evidence_id = :redigida ON CONFLICT DO NOTHING`. A fusão não conta como evidência nova para a guarda de `decide_link` (o `seq` herdado é o mesmo de antes); `OVERRIDING SYSTEM VALUE` é necessário porque a coluna é `GENERATED ALWAYS`, e esta é a única escrita do projeto que informa `seq` (exceção a §5.6). Se o vínculo já tinha ligação com a evidência existente, `ON CONFLICT DO NOTHING` mantém a dela;
   2. os contatos que apontavam para ela passam a apontar para a existente (`UPDATE contacts SET evidence_id = :existente WHERE evidence_id = :redigida`);
   3. a redigida é apagada (o `ON DELETE CASCADE` remove as ligações antigas).

   Essa evidência conta em `SuppressionOutcome.evidence_deleted`, não em `evidence_redacted`. Sem colisão, o passo 4 vale como está.

Os passos 2 a 5 rodam **sempre**, mesmo quando o hash já estava na lista (limpa o que tiver reaparecido).

**Escopo da redação (revisão final, R17; ADR-0007 D9).** Além das evidências ligadas aos contatos apagados, o passo 4 examina **toda evidência no escopo**: as ligadas aos contatos apagados, as da mesma empresa (`company_id` dos contatos apagados) e as do mesmo domínio (`domain_id` dos contatos apagados, ou o domínio das evidências ligadas). As candidatas são lidas com `SELECT … ORDER BY id FOR NO KEY UPDATE` (a ordem por `id` evita perda de atualização e impasse entre supressões concorrentes; `NO KEY UPDATE` não conflita com o `KEY SHARE` que a FK de um contato novo toma). Para cada candidata:

1. `_hit(padrões, texto)` diz se o valor aparece em `excerpt` ou em `source_url` (revisão final 4, **detecção larga**: o trecho inteiro é trocado, então errar para mais é aceitável). Busca nos padrões do valor sobre quatro formas do texto: o literal, o literal sem tags HTML (`<[^>]{0,200}>`) e com todo espaço colapsado em um, o **dobrado** por `_fold` e o dobrado sem tags. `_fold`: até 16 rodadas de NFKC, `html.unescape`, `%xx`, remoção de caracteres `Cf`, de controle (`Cc` não espaço), seletores de variação e preenchimentos invisíveis (U+3164, U+2800 etc.), dígitos de qualquer escrita em ASCII, `。` em `.`, colapso de espaços, `at`/`arroba` e `dot`/`ponto` por extenso (`\s{1,3}`, nunca `\s+`). **E-mail:** o valor como **substring**, sem fronteira de palavra (sem lookbehind nem lookahead), com `\s?` ao redor de `@` e de cada `.`, e `=40` como `@`; por isso `ana@x.com` também casa em `mariana@x.com` e em `ana@x.com.br`, e o trecho com esses outros endereços é trocado (decisão: errar para mais; o teste B2 documenta). **Telefone:** dígitos com no máximo **2** separadores de `[\s().\-/_‐-―−]` entre dois dígitos, com borda de dígito e prefixos opcionais `+55`/`0`/operadora; o padrão **sem DDD** (só o número local) vale **apenas** para evidência ligada ao contato apagado (`force`, já falha fechada) e não varre evidência não ligada (datas, preços, ISBN e pedidos ficam intactos). **Falha fechada:** se o fold não estabiliza nas 16 rodadas, conta como achado.
2. Se o valor aparece no trecho ou na URL, ou a evidência está ligada a um contato apagado (`force`, falha fechada: o trecho muda mesmo sem achar o valor): `excerpt = '[suprimido]'` (o trecho **inteiro**, nunca parcial nem decodificado) e, se a **URL** contém o valor, `source_url = 'about:suprimido'`; `content_hash` recalculado; se colide com outra evidência do mesmo `domain_id` e `company_id` (passo 5), funde nela e conta em `evidence_deleted`. (Revisão final 4: o recálculo e a fusão **ficam**, pelo cenário aprovado acima; a regra mais simples pedida, hash original sem fusão, aguarda decisão do dono.) Evidência já redigida e sem mudança de URL → nada (idempotente).
3. Evidência ligada ao contato apagado e sem nenhuma referência restante: apagada (passo 4).

**Limites declarados.** Evidência de **outro domínio** sem contato nem ligação no escopo não é varrida (a supressão não percorre a tabela inteira). Formas exóticas do valor (texto invertido, `\u0040` literal escrito como texto) só são cobertas pela falha fechada da evidência **ligada**: numa evidência apenas do mesmo domínio ou empresa não são detectadas. Vínculos, domínios e empresas não são alterados. O valor em claro não é gravado nem logado. Com isto a T8 não precisa de `delete_by_value_hash`, `reference_count`, `redact_excerpt` nem de apagar verificação: chama `add_suppression` e devolve o `SuppressionOutcome`. `suppressed_hashes` é a leitura usada pelo `SuppressionChecker` real.

#### `app/repositories/jobs.py`

```python
async def create_job(session, data: JobCreate, *, now: datetime) -> tuple[UUID, bool]: ...
async def get_job(session, job_id: UUID) -> JobRow | None: ...
async def list_jobs_by_status(session, statuses: Collection[JobStatus]) -> list[JobRow]: ...
async def set_job_status(session, job_id: UUID, status: JobStatus, *, now: datetime,
                         expected: Collection[JobStatus] | None = None) -> bool: ...
async def mark_job_finished(session, job_id: UUID, *, now: datetime) -> bool: ...
async def increment_counters(session, job_id: UUID, counters: Mapping[str, int]) -> None: ...
async def set_seed_progress(session, job_id: UUID, *, cursor: str | None, done: bool, now: datetime) -> None: ...
async def reserve_budget(session, job_id: UUID, amount: Decimal) -> bool: ...
async def settle_budget(session, job_id: UUID, *, reserved: Decimal, actual: Decimal) -> None: ...
async def release_budget(session, job_id: UUID, amount: Decimal) -> None: ...
async def settle_orphan_reservations(session, *, now: datetime) -> list[tuple[UUID, Decimal]]: ...
```

- `create_job` (R20): com `idempotency_key` já existente, **não** cria e devolve `(id_existente, False)`; senão insere `QUEUED` e devolve `(id, True)`. Implementação: `INSERT … ON CONFLICT (idempotency_key) DO NOTHING RETURNING id` seguido de `SELECT` se nada voltou. Não existe `create_queued` nem `DuplicateIdempotencyKey`: a T8 detecta "mesma chave, corpo diferente" (HTTP 409) lendo o job devolvido (`get_job`) quando `criado` é falso e comparando `import_id`, `options`, `budget_usd` e `max_companies` com o pedido.
- `list_jobs_by_status`: ordenado por `(created_at, id)`. É a leitura da admissão e do rodízio entre jobs (T7).
- `set_job_status`: comparar-e-trocar (`UPDATE … WHERE status = ANY(:expected)`). Com `expected`, só altera se o status atual está em `expected`; devolve se alterou; de duas transições concorrentes, uma vence. Preenche `started_at` na primeira ida a `RUNNING` e `finished_at` ao entrar em status de `TERMINAL_JOB_STATUSES`. (ADR-0007) A gravação é `finished_at = COALESCE(finished_at, :now)`: se o job já tinha data de término (job `PAUSED_BUDGET` que recebeu `finished_at` por `mark_job_finished` e depois foi cancelado), **vale a primeira** e a transição não a altera. Não existe `transition`: é esta função.
- `mark_job_finished` (D04): `UPDATE jobs SET finished_at = :now WHERE id = :id AND status = 'PAUSED_BUDGET' AND finished_at IS NULL`; devolve se alterou. O status **não** muda.
- `increment_counters`: valida com `validate_counters` (§5.3.1; `ValueError` para chave fora do catálogo, valor negativo ou acima de `COUNTER_MAX_VALUE = 2**31 - 1`) e faz soma atômica por chave no JSONB (uma única instrução `UPDATE`; nunca ler-modificar-gravar no Python). (Revisão final) A soma é feita com `cast` para `BigInteger`: o valor guardado pode passar de `2**31 - 1` ao longo do job sem estourar o inteiro de 32 bits. Mapa vazio não toca no banco.
- `reserve_budget` (R18): **uma única instrução** `UPDATE jobs SET reserved_usd = reserved_usd + :amount WHERE id = :id AND status = 'RUNNING' AND spent_usd + reserved_usd + :amount <= budget_usd RETURNING id`. Devolve `True` se uma linha voltou. A condição `status = 'RUNNING'` recusa reserva em job na fila, pausado, cancelado ou terminado. `amount < 0` → `ValueError`. `amount == 0` devolve `True` sem tocar no banco (custo zero nunca é recusado, §5.4.8 item 5). Não existe `try_reserve`.
- `settle_budget`: `reserved_usd = GREATEST(reserved_usd - :reserved, 0)`, `spent_usd = spent_usd + :actual`, numa instrução, sem condição de status (a liquidação vale mesmo em job cancelado). `release_budget` = `settle_budget(reserved=amount, actual=0)`.
- `settle_orphan_reservations` (A14; só na partida do worker, processo único): para cada linha de `provider_usage` com `job_id` não nulo e `actual_cost_usd` nulo: `actual_cost_usd = estimated_cost_usd`, `metadata_minimized` ganha `"outcome": "orphan"`, e o job tem `reserved_usd` reduzido e `spent_usd` aumentado nesse valor. Devolve `(job_id, total liquidado)` por job afetado. Linhas com `job_id` nulo (linha de comando) não são tocadas. Não cria linha de uso.
  **Pedido de mudança aberto, não decidido (ver "Pedidos abertos", §12).** A liquidação de órfãs pode contar a mesma reserva duas vezes: `settle_usage` não confere `actual_cost_usd IS NULL`, de modo que uma chamada que termina depois de a órfã já ter sido liquidada soma `spent_usd` de novo, e `settle_orphan_reservations` não tem prazo mínimo de idade para considerar uma linha órfã.

#### `app/repositories/job_items.py`

```python
async def enqueue_items(session, job_id: UUID, company_ids: Sequence[UUID], step: Step, *, now: datetime) -> int: ...
async def claim_items(session, *, now: datetime, limit: int, job_id: UUID | None = None,
                      allow_paid: bool = True, lease_seconds: int = JOB_ITEM_LEASE_SECONDS,
                      max_attempts: int = JOB_ITEM_MAX_ATTEMPTS) -> list[ClaimedItem]: ...
async def fail_exhausted_leases(session, *, now: datetime, max_attempts: int = JOB_ITEM_MAX_ATTEMPTS,
                                error_code: str = "WORKER_MAX_ATTEMPTS_EXCEEDED") -> list[ClaimedItem]: ...
async def extend_lease(session, item: ClaimedItem, *, now: datetime,
                       lease_seconds: int = JOB_ITEM_LEASE_SECONDS) -> ClaimedItem | None: ...
async def complete_item(session, item: ClaimedItem, *, status: JobItemStatus, now: datetime,
                        next_step: Step | None = None,
                        counters: Mapping[str, int] | None = None) -> bool: ...
async def fail_item(session, item: ClaimedItem, *, error_code: str, now: datetime,
                    counters: Mapping[str, int] | None = None) -> bool: ...
async def schedule_retry(session, item: ClaimedItem, *, next_retry_at: datetime | None,
                         error_code: str | None, now: datetime, refund_attempt: bool = False,
                         counters: Mapping[str, int] | None = None) -> bool: ...
async def mark_waiting_budget(session, item: ClaimedItem, *, now: datetime,
                              counters: Mapping[str, int] | None = None) -> bool: ...
async def park_paid_items(session, job_id: UUID | None, *, now: datetime) -> int: ...
async def cancel_open_items(session, job_id: UUID | None, *, now: datetime) -> int: ...
async def count_items_by_status(session, job_id: UUID) -> dict[JobItemStatus, int]: ...
async def count_items_by_step_status(session, job_id: UUID) -> dict[tuple[Step, JobItemStatus], int]: ...
async def count_pending(session, job_id: UUID, step: Step) -> int: ...
async def has_open_free_items(session, job_id: UUID) -> bool: ...
```

O SQL da fila mora aqui (D05); a T7 não escreve `INSERT`/`UPDATE` em `job_items` nem em `jobs`. Correspondência com o que a spec 07 presumia: `claim` → `claim_items`; `complete` → `complete_item`, `fail_item`; `reschedule` → `schedule_retry`, `mark_waiting_budget`; `seed` → `enqueue_items`; `cancel_pending` → `cancel_open_items`; `summarize` → `count_items_by_status`; `has_claimable_free` → `has_open_free_items`; `last_seeded_cursor` e `count_seeded` → `jobs.seed_cursor` e o contador `worker.companies_seeded`.

- `enqueue_items`: um `INSERT … ON CONFLICT (job_id, company_id, step) DO NOTHING` com as linhas **na ordem recebida** (é ela que define `seq`), `status = PENDING`, `priority = STEP_PRIORITY[step]`. Devolve quantos foram inseridos. Idempotente.
- `claim_items` (R19): seleciona, com `FOR UPDATE OF job_items SKIP LOCKED`, até `limit` itens que estejam (a) `PENDING` com `next_retry_at` nulo ou `<= now`, ou (b) `RUNNING` com `locked_until < now` **e** `attempt_count < max_attempts` (posse vencida: worker morto); ordem `priority DESC, seq`. Filtros de job:
  - `job_id` informado: só itens daquele job (é o que permite o rodízio entre jobs da T7); `job_id=None`: itens de qualquer job. Nos dois casos o job precisa estar `RUNNING` ou `PAUSED_BUDGET`.
  - Itens de etapas em `PAID_STEPS` só são entregues se `allow_paid` é verdadeiro **e** o job está `RUNNING`. Job `PAUSED_BUDGET` nunca entrega etapa paga, qualquer que seja `allow_paid`.

  (Revisão final) Item de job cuja coluna `options` não valida como `JobOptions` é marcado `FAILED` com `error_code = "UNEXPECTED"` (a spec não define outro código), `locked_until = NULL`, e **não** é devolvido; o job é logado (`job_items.options_invalid`, só o `job_id`). (Revisão final 4, N8) Ao achar um job assim, `claim_items` falha **de uma vez todos os itens abertos dele** (`PENDING`, `RUNNING` com posse vencida e os que acabou de reservar; uma instrução `UPDATE` por job) e soma `worker.job_errors` (+1 por job); 1.500 itens ruins à frente não custam 1.500 voltas. Se a página inteira era assim, `claim_items` lê a seguinte, para a fila não parecer vazia; um job com `options` ruins não trava os outros. `fail_exhausted_leases` omite do retorno os itens desse tipo.
  Atualiza os selecionados: `status = RUNNING`, `locked_until = now + lease_seconds`, `attempt_count = attempt_count + 1`, `updated_at = now`. Devolve `ClaimedItem` com as `options` do job e o `locked_until` gravado. **Quem chama confirma a transação imediatamente** depois do `claim_items`, antes de executar qualquer handler.
- **Token de posse (R29).** `extend_lease`, `complete_item`, `fail_item`, `schedule_retry` e `mark_waiting_budget` recebem o `ClaimedItem` e gravam com `WHERE id = :id AND status = 'RUNNING' AND locked_until = :item.locked_until`. Zero linhas = posse perdida: devolvem `False` (ou `None`) **sem nenhum outro efeito** (nem contador, nem etapa seguinte). `extend_lease` devolve um `ClaimedItem` novo, com o `locked_until` renovado, que passa a ser o token.
- **Leitura do job com trava (V07; revisão final).** `complete_item`, `schedule_retry` e `mark_waiting_budget` decidem pelo status do job. Antes de gravar o item, os três leem o job com `SELECT status FROM jobs WHERE id = :job_id FOR NO KEY UPDATE` (`_lock_job_status`), na transação de quem chamou. A trava fica até o fim da transação e conflita com o `UPDATE` de `set_job_status`: um cancelamento ou uma pausa concorrente espera a função terminar, ou a função espera e já lê o status novo. Não existe a janela "li `RUNNING`, o job foi cancelado, gravei `PENDING`". Ordem fixa das travas nestas funções: **primeiro o job, depois o item**. **Não pode ser `FOR SHARE`** (era, até a revisão final): com a trava compartilhada, duas transações do mesmo job que depois somam contadores (`UPDATE jobs`) entravam em impasse (cada uma esperava a outra soltar a compartilhada). `FOR NO KEY UPDATE` serializa as gravações de desfecho do mesmo job (curtas) e não conflita com o `KEY SHARE` das FKs de `job_items`.
- `complete_item` (R29; `status` ∈ {`DONE`, `SKIPPED`}, outro → `ValueError`) faz, **na transação de quem chamou e só se o item foi atualizado**: (0) lê o job com `FOR NO KEY UPDATE` (`_lock_job_status`, acima); (1) item → `status`, `locked_until = NULL`, `error_code = NULL`; (2) `increment_counters(job_id, counters)`, se houver; (3) se `next_step` não é nulo e o job está `RUNNING` ou `PAUSED_BUDGET`: insere o item `(job_id, company_id, next_step)` com `ON CONFLICT DO NOTHING`, `priority = STEP_PRIORITY[next_step]` e `status = WAITING_BUDGET` quando `next_step` está em `PAID_STEPS` e o job está `PAUSED_BUDGET`, senão `PENDING`. `next_step` chega **já resolvido** por `resolve_next_step`. Job em outro status (cancelado, terminado): nenhuma etapa seguinte.
- `fail_item`: item → `FAILED` com `error_code`; soma `counters`. `error_code` fora do padrão de §5.1.3 → `ValueError`. (Revisão final) O padrão é a constante pública `job_items.ERROR_CODE_RE = ^[A-Z][A-Z0-9_]{0,63}$` (era `_ERROR_CODE_RE`), que o worker usa para decidir `WORKER_INVALID_ERROR_CODE` (§5.9).
- `schedule_retry` (R33, V07): lê o job com `FOR NO KEY UPDATE` (`_lock_job_status`, acima) e grava o item, com o token de posse, no status da **primeira** linha que casa:

  | Status do job lido | Etapa do item | Item vai a | `next_retry_at` |
  |---|---|---|---|
  | fora de {`RUNNING`, `PAUSED_BUDGET`} (cancelado ou terminado) | qualquer | `CANCELLED` | `NULL` |
  | `PAUSED_BUDGET` | em `PAID_STEPS` | `WAITING_BUDGET` | `NULL` |
  | `RUNNING`, ou `PAUSED_BUDGET` com etapa gratuita | — | `PENDING` | o recebido |

  Nas três linhas: `error_code` = o recebido, `locked_until = NULL`; com `refund_attempt=True`, `attempt_count = attempt_count - 1` (devolução da tentativa quando o item é solto pelo desligamento do worker, não por falha); soma `counters`; devolve `True`. Posse perdida → `False`, sem efeito, como nas demais. Nenhuma linha cria etapa seguinte. Esta é a "regra pós-retry" que a spec 07 fazia no executor (R12c, R15): ela mora **aqui**, e o executor não chama `get_job`, `park_paid_items` nem `cancel_open_items` depois de `schedule_retry`.
- `mark_waiting_budget`: lê o job com `_lock_job_status` (primeiro o job, depois o item). Job em {`RUNNING`, `PAUSED_BUDGET`}: item → `WAITING_BUDGET`, `locked_until = NULL`, `error_code = "BUDGET_EXCEEDED"`; soma `counters`. A tentativa não é devolvida (o item é terminal). **(revisão final)** Job em qualquer outro status (cancelado no meio da etapa): item → `CANCELLED` (`error_code` e `locked_until` nulos) e `counters` **não** é somado: a negação não aconteceu num job vivo, e o worker não soma `worker.budget_denied` (§5.9).
- `fail_exhausted_leases`: itens `RUNNING` com `locked_until < now` e `attempt_count >= max_attempts`, de qualquer job → `FAILED` com `error_code`, `locked_until = NULL`. Devolve os itens afetados (com `locked_until` anterior), para o worker logar. Evita que um item que derruba o worker fique em laço.
- **Item aberto** (V06), para as duas funções abaixo: item `PENDING` (com qualquer `next_retry_at`), **ou** item `RUNNING` com `locked_until < now` (posse vencida: o worker que o reservou morreu). Item `RUNNING` com `locked_until >= now` **não** é aberto: o dono ainda tem o token e grava o desfecho sozinho (`complete_item`, `fail_item`, ou `schedule_retry`, que já desvia para `CANCELLED`/`WAITING_BUDGET`).
- `park_paid_items` (R33): itens abertos de etapas em `PAID_STEPS` → `WAITING_BUDGET`, `locked_until = NULL`, `next_retry_at = NULL`, `updated_at = now`; `error_code` e `attempt_count` não mudam. Não soma contador nem cria etapa. Com `job_id` informado: os itens daquele job, sem conferir o status dele (quem chama é a pausa, na mesma transação do `set_job_status`). Com `job_id=None` (**varredura**): os itens de todo job `PAUSED_BUDGET`, numa instrução `UPDATE … FROM jobs`. Devolve quantos itens mudou. Idempotente.
- `cancel_open_items` (R30, R33): itens abertos, de qualquer etapa → `CANCELLED`, `locked_until = NULL`, `next_retry_at = NULL`, `updated_at = now`; o resto não muda. Com `job_id` informado: os itens daquele job, sem conferir o status (quem chama é `cancel_job`, na mesma transação). Com `job_id=None` (**varredura**): os itens de todo job fora de {`RUNNING`, `PAUSED_BUDGET`} — `CANCELLED`, e também `FAILED` ou `COMPLETED*` que tenham ficado com item órfão de worker morto (mesmo critério de `schedule_retry`). Devolve quantos itens mudou. Idempotente.
- **Quem chama as varreduras.** O worker, uma vez por ciclo e antes de avaliar a condição de fim (§5.2): `park_paid_items(None)` e `cancel_open_items(None)`, numa transação (§5.9, passo 4 do worker mínimo; na T7, imediatamente **antes** de `fail_exhausted_leases`, para que o item de job pausado ou cancelado termine `WAITING_BUDGET`/`CANCELLED` e não `FAILED`). É o que resolve o item cuja posse vence **depois** da pausa ou do cancelamento: `claim_items` nunca o entrega de novo (etapa paga de job pausado; qualquer etapa de job cancelado) e, sem a varredura, ele ficaria `RUNNING` para sempre e o job pausado nunca receberia `finished_at`. Item gratuito de job pausado com posse vencida não é assunto da varredura: `claim_items` o reserva de novo, ou `fail_exhausted_leases` o encerra.
- `count_items_by_step_status`: é a fonte do "progresso por etapa" de `GET /jobs/{id}` (T8) e das métricas por etapa; por isso não há contador `items.<STEP>.<STATUS>`. `count_pending`: itens `PENDING` do job naquela etapa (limiar de semeadura da T7). `has_open_free_items`: existe item `PENDING` ou `RUNNING` do job em etapa fora de `PAID_STEPS`; é leitura auxiliar e **não** é a condição de fim do job, que é a frase de §5.2 sobre `count_items_by_status`.

#### `app/repositories/provider_usage.py`

```python
async def record_usage(session, data: ProviderUsageCreate, *, now: datetime) -> UUID: ...
async def settle_usage(session, usage_id: UUID, *, units: int, actual_cost_usd: Decimal,
                       metadata_minimized: Mapping[str, MetadataValue]) -> None: ...   # MetadataValue: §5.1.8
```

`record_usage` grava a linha com `actual_cost_usd` nulo e levanta `ValueError` se `data.operation` não está em `OPERATIONS` (§5.3). `settle_usage` completa `units`, `actual_cost_usd` e `metadata_minimized` da linha; (revisão final) valida `metadata_minimized` com `validate_metadata` (§5.1.8, `ValueError`): `float` e `bool` são recusados, e `str` só com os caracteres e a redação de log aceitos. Uma linha com custo real nulo é uma chamada em curso ou uma reserva órfã (§5.4.8, item 9).

### 5.8 `app/providers/fakes.py`

Um fake por protocolo. Todos: (a) registram cada chamada em listas públicas, na ordem; (b) são configuráveis por cenário com os métodos abaixo; (c) sem configuração, **não fabricam fatos** (R24): busca vazia, matcher em revisão, verificador `UNKNOWN`, página 404, DNS inexistente, classificador `UNKNOWN`, nada suprimido; (d) não tocam rede nem banco; (e) têm `reset()` que apaga chamadas e configuração. Fakes são código de produção tipado (o `wiring` os usa quando o provedor é `fake`), não ficam em `tests/`.

```python
class FakeSearchProvider:                      # SearchProvider
    name: str = "fake"
    calls: list[tuple[str, int]]               # (query, limit)
    def add_results(self, query_contains: str, results: Sequence[SearchResult]) -> None: ...
    def set_default(self, results: Sequence[SearchResult]) -> None: ...
    def fail_next(self, error: Exception) -> None: ...
    def reset(self) -> None: ...
    async def search(self, query: str, *, limit: int = 10) -> list[SearchResult]: ...


class FakeCompanyMatcher:                      # CompanyMatcher
    name: str = "fake"
    calls: list[tuple[CompanyIdentity, tuple[CandidateDossier, ...]]]
    def set_decision(self, fqdn: str, decision: MatchDecision, *, confidence: float = 0.9,
                     evidence_ids: Sequence[str] = (), reasons: Sequence[str] = (),
                     conflicts: Sequence[str] = ()) -> None: ...
    def fail_next(self, error: Exception) -> None: ...
    def reset(self) -> None: ...
    async def match(self, company: CompanyIdentity,
                    candidates: list[CandidateDossier]) -> list[MatchResult]: ...


class FakeEmailVerifier:                       # EmailVerifier
    name: str = "fake"
    calls: list[str]                           # e-mails recebidos
    def set_status(self, email: str, status: EmailCheckStatus) -> None: ...
    def fail_next(self, error: Exception) -> None: ...
    def reset(self) -> None: ...
    async def verify(self, email: str) -> EmailVerificationResult: ...


class FakePageFetcher:                         # PageFetcher
    calls: list[str]                           # URLs pedidas
    def add_html(self, url: str, html: str, *, final_url: str | None = None,
                 content_type: str = "text/html; charset=utf-8", needs_js: bool = False) -> None: ...
    def add_status(self, url: str, status: FetchStatus, *, http_status: int | None = None,
                   retry_after_seconds: float | None = None) -> None: ...
    def reset(self) -> None: ...
    async def fetch(self, url: str) -> FetchedPage: ...


class FakeDnsResolver:                         # DnsResolver
    host_calls: list[str]
    mx_calls: list[str]
    def add_host(self, fqdn: str, addresses: Sequence[str] = ("203.0.113.10",)) -> None: ...
    def add_host_sequence(self, fqdn: str, answers: Sequence[Sequence[str] | DnsStatus]) -> None: ...
    def set_host_status(self, fqdn: str, status: DnsStatus) -> None: ...
    def add_mx(self, fqdn: str, hosts: Sequence[tuple[int, str]] | None = None) -> None: ...
    def set_mx_status(self, fqdn: str, status: MxStatus) -> None: ...
    def reset(self) -> None: ...
    async def resolve_host(self, fqdn: str) -> HostResolution: ...
    async def resolve_mx(self, fqdn: str) -> MxResolution: ...


class FakeContactClassifier:                   # ContactClassifier
    calls: list[ExtractedContact]
    def set_classification(self, normalized_value: str, classification: ContactClassification) -> None: ...
    def reset(self) -> None: ...
    def classify(self, contact: ExtractedContact) -> ContactClassification: ...


class FakeSuppressionChecker:                  # SuppressionChecker
    calls: list[tuple[ContactType, str]]
    def suppress(self, contact_type: ContactType, normalized_value: str) -> None: ...
    def reset(self) -> None: ...
    async def is_suppressed(self, contact_type: ContactType, normalized_value: str) -> bool: ...
    async def filter_suppressed(self, items: Sequence[tuple[ContactType, str]]) -> set[tuple[ContactType, str]]: ...


class FakeBudgetGate:                          # BudgetGate (em memória; não grava provider_usage)
    def __init__(self, tariffs: Tariffs, clock: Clock, *, limit_usd: Decimal | None = None) -> None: ...
    charges: list[Charge]                      # toda cobrança aceita, na ordem (liquidada ou liberada)
    denied: list[tuple[str, str, int]]         # (provider, operation, units) recusadas por saldo
    spent_usd: Decimal
    def set_limit(self, limit_usd: Decimal | None) -> None: ...   # None = sem limite
    def reset(self) -> None: ...
    def charge(self, *, job_id: UUID | None, provider: str, operation: str,
               units: int = 1) -> AbstractAsyncContextManager[Charge]: ...
    async def remaining(self, job_id: UUID) -> Decimal: ...       # Decimal("Infinity") sem limite


class FakeRateLimits:                          # RateLimits (não limita; só registra)
    events: list[tuple[str, str]]              # ("host"|"provider"|"exclusive", chave), na entrada do bloco
    max_concurrent: dict[tuple[str, str], int] # maior número de blocos abertos ao mesmo tempo, por (tipo, chave)
    deferred: list[tuple[str, float]]          # chamadas de defer_provider, na ordem
    def reset(self) -> None: ...
    def host(self, host: str) -> AbstractAsyncContextManager[None]: ...
    def provider(self, provider: str) -> AbstractAsyncContextManager[None]: ...
    def exclusive(self, key: str) -> AbstractAsyncContextManager[None]: ...
    def defer_provider(self, provider: str, seconds: float) -> None: ...


class FakeReviewApplier:                       # ReviewApplier
    calls: list[tuple[ReviewDecisionRow, ...]] # linhas recebidas em cada chamada
    def set_outcome(self, line: int, result: Literal["applied", "unchanged", "skipped", "rejected"],
                    *, reason: str | None = None) -> None: ...
    def fail_next(self, error: Exception) -> None: ...
    def reset(self) -> None: ...
    async def __call__(self, session: AsyncSession, rows: Sequence[ReviewDecisionRow], *,
                       now: datetime) -> ReviewDecisionReport: ...


class FakeStepHandler:                         # StepHandler
    def __init__(self, step: Step, *, result: StepResult | None = None) -> None: ...
    step: Step
    calls: list[StepContext]
    def set_result(self, result: StepResult, *, company_id: UUID | None = None) -> None: ...
    def set_error(self, error: Exception, *, company_id: UUID | None = None) -> None: ...
    async def handle(self, ctx: StepContext) -> StepResult: ...
```

Comportamento exato:

| Fake | Sem configuração | Com configuração |
|---|---|---|
| `FakeSearchProvider` | `[]` | Primeiro `add_results` cujo `query_contains` (comparação sem diferenciar maiúsculas) está contido na consulta; senão o `set_default`. Corta em `limit`. `fail_next` enfileira uma exceção para a próxima chamada (a chamada é registrada e a exceção é levantada). |
| `FakeCompanyMatcher` | Um `MatchResult` por candidato: `REVIEW_REQUIRED`, `confidence=0.5`, `reasons=("fake",)` | `set_decision` é por `fqdn` do candidato. Os `evidence_ids` configurados são devolvidos **como estão** (permite simular ID inexistente). |
| `FakeEmailVerifier` | `status=UNKNOWN`, `provider="fake"`, `checked_at` = `2000-01-01T00:00:00Z` | Status por e-mail normalizado. |
| `FakePageFetcher` | `FetchedPage(status=HTTP_ERROR, http_status=404, final_url=url)` | Busca por URL exata; `https://a.example` e `https://a.example/` são a mesma chave (a barra final do caminho vazio é ignorada). `add_html` → `status=OK`, `http_status=200`, `text=html`, `needs_js` como informado. `fetched_at` = `2000-01-01T00:00:00Z`. |
| `FakeDnsResolver` | `resolve_host` → `NXDOMAIN`; `resolve_mx` → `NO_MX` | `add_host` → `RESOLVES`; `add_mx` → `HAS_MX` (padrão `((10, "mx.<fqdn>"),)`); `set_*_status` força qualquer status. `add_host_sequence`: cada chamada de `resolve_host` para aquele nome consome a próxima resposta (lista de endereços → `RESOLVES`; um `DnsStatus` → esse status, sem endereços); esgotada a lista, repete a última. Serve ao cenário de DNS rebinding da T4 (primeira resposta pública, segunda privada). |
| `FakeContactClassifier` | `UNKNOWN`, `confidence=0.0`, `rule_id=None` | Por `normalized_value`. |
| `FakeSuppressionChecker` | `False` / conjunto vazio | Valores marcados com `suppress`. |
| `FakeBudgetGate` | Sem limite: toda cobrança é aceita | Segue os itens 1 a 8 de §5.4.8 em memória (não conhece status de job) (inclui `current_charge`, liquidação e liberação); com `limit_usd`, levanta `BudgetExceededError` quando `spent_usd + estimado > limit_usd`. Cobrança de custo zero nunca é recusada. |
| `FakeRateLimits` | Não bloqueia | Não há configuração. `max_concurrent` permite ao teste afirmar "nunca mais de 1 requisição simultânea por host" sobre o código que usa o fake; `defer_provider` só registra em `deferred`. |
| `FakeReviewApplier` | Toda linha recebida sai como `skipped` (nada é aplicado); os totais do relatório batem com as linhas | `set_outcome` por número de linha; `reason` obrigatório quando `rejected` (`ValueError` sem ele). Não toca no banco. |
| `FakeStepHandler` | `StepResult(outcome=DONE, next_step=DEFAULT_NEXT[step])` | `set_result`/`set_error` com `company_id` valem só para aquela empresa; sem `company_id`, para todas. `set_error` faz `handle` levantar a exceção em toda chamada. |

Os fakes que recebem relógio no construtor usam `clock.now()` no lugar da data fixa. Nenhum fake dorme nem usa aleatoriedade.

Fakes que **não** existem (A04): `FakeClock` (é `FrozenClock`, §5.1.2); `FakeCsvImporter` e `FakeJobEstimator`. A importação e a estimativa são funções de caminho fixo, não protocolos de `Deps`; os testes da T8 que precisam isolá-las trocam o símbolo importado pelo módulo da API com `monkeypatch.setattr` (permitido em **teste**; a proibição de §12 é para código de produção) ou usam a função real com o banco de teste.

### 5.9 Stubs dos caminhos fixos

A Fase 0 cria **todos** os módulos abaixo. Os caminhos, nomes e assinaturas são congelados: `app/wiring.py`, `app/cli.py`, `app/main.py` e outras trilhas importam exatamente estes símbolos. A trilha dona substitui o **corpo** (e cria os módulos internos que quiser no próprio diretório); nunca muda nome nem assinatura.

Dois tipos de stub:

- **Passagem** (`P`): funciona, sem efeito de negócio, para o pipeline rodar no dia 1.
- **Não implementado** (`N`): levanta `NotImplementedError("<Tn>: <símbolo>")`.

| Dono | Módulo | Símbolo e assinatura | Stub |
|---|---|---|---|
| T1 | `app/services/ingestion/importer.py` | `async def import_companies(deps: Deps, *, stream: BinaryIO, filename: str) -> ImportSummary` | N |
| T1 | `app/services/ingestion/importer.py` | `async def import_review_decisions(deps: Deps, *, stream: BinaryIO, filename: str) -> ImportSummary` | N |
| T2 | `app/services/registry/loader.py` | `async def load_registry(deps: Deps, *, directory: Path, snapshot: str) -> RegistryLoadSummary` | N |
| T2 | `app/services/registry/handler.py` | `def build_handler(deps: Deps) -> StepHandler` (etapa `REGISTRY`) | P: marca a empresa `ELIGIBLE` (abaixo) |
| T3 | `app/services/domain_discovery/free_handler.py` | `def build_handler(deps: Deps) -> StepHandler` (etapa `DOMAIN_FREE`) | P |
| T3 | `app/services/domain_discovery/paid_handler.py` | `def build_handler(deps: Deps) -> StepHandler` (etapa `DOMAIN_PAID`) | P |
| T3 | `app/services/domain_discovery/evaluation.py` | `async def evaluate_domains(deps: Deps, *, golden: Path) -> EvalReport` | N |
| T3 | `app/providers/search/factory.py` | `def build_search_provider(settings: Settings) -> SearchProvider` | N |
| T3 | `app/providers/llm/factory.py` | `def build_company_matcher(settings: Settings) -> CompanyMatcher` | N |
| T4 | `app/providers/http/factory.py` | `def build_page_fetcher(settings: Settings, *, dns: DnsResolver, rate_limits: RateLimits, clock: Clock) -> PageFetcher` | P: devolve `FakePageFetcher()` |
| T4 | `app/services/crawling/handler.py` | `def build_handler(deps: Deps) -> StepHandler` (etapa `CONTACTS`) | P |
| T5 | `app/services/classification/classifier.py` | `def build_contact_classifier(settings: Settings) -> ContactClassifier` | P: devolve `FakeContactClassifier()` |
| T5 | `app/services/scoring/score.py` | `def score_contact(data: ContactScoreInput) -> int` (0 a 100) | N |
| T6 | `app/providers/dns/factory.py` | `def build_dns_resolver(settings: Settings) -> DnsResolver` | P: devolve `FakeDnsResolver()` |
| T6 | `app/providers/email/factory.py` | `def build_email_verifier(settings: Settings) -> EmailVerifier` | N |
| T6 | `app/services/email_validation/free_handler.py` | `def build_handler(deps: Deps) -> StepHandler` (etapa `VALIDATE_FREE`; e-mail **e** telefone) | P |
| T6 | `app/services/email_validation/paid_handler.py` | `def build_handler(deps: Deps) -> StepHandler` (etapa `VALIDATE_PAID`) | P |
| T6 | `app/services/phone_validation/validator.py` | `def validate_phone(raw: str) -> PhoneValidationResult` | N |
| T7 | `app/worker/runner.py` | `async def run_until_idle(deps: Deps, handlers: Mapping[Step, StepHandler], *, max_items: int \| None = None) -> int` | P: worker mínimo (abaixo) |
| T7 | `app/worker/runner.py` | `async def run_worker(deps: Deps, handlers: Mapping[Step, StepHandler], *, stop: asyncio.Event \| None = None) -> None` | P: laço `run_until_idle` + `deps.clock.sleep(1.0)` até `stop` |
| T7 | `app/worker/__main__.py` | `python -m app.worker`: `configure_logging(<LOG_LEVEL das settings, INFO se inválido>)`, `build_deps()`, `build_handlers(deps)`, `asyncio.run(run_worker(...))`; encerra em `SIGTERM`/`SIGINT`. (Revisão final) `main() -> int`: `0` na parada normal; `AppError` → só o `code` em `stderr` e `1`; outra exceção → `worker.crashed` (só o tipo), `UNEXPECTED` em `stderr` e `1`; `if __name__ == "__main__": raise SystemExit(main())` | P |
| T7 | `app/worker/budget.py` | `def build_budget_gate(settings: Settings, *, session_factory: async_sessionmaker[AsyncSession], tariffs: Tariffs, clock: Clock) -> BudgetGate` | P: devolve `FakeBudgetGate(tariffs, clock, limit_usd=Decimal("0"))` (recusa toda cobrança com custo) |
| T7 | `app/worker/limits.py` | `def build_rate_limits(settings: Settings, *, clock: Clock) -> RateLimits` | P: devolve `FakeRateLimits()` |
| T7 | `app/worker/estimate.py` | `async def estimate_job(deps: Deps, *, import_id: UUID, max_companies: int \| None, options: JobOptions) -> JobEstimate` | N |
| T7 | `app/worker/job_state.py` | `async def cancel_job(deps: Deps, job_id: UUID) -> bool` | P (abaixo) |
| T8 | `app/api/router.py` | `def build_router(deps: Deps) -> APIRouter` | P: só `GET /health` (abaixo) |
| T8 | `app/services/compliance/suppression.py` | `def build_suppression_checker(settings: Settings, *, session_factory: async_sessionmaker[AsyncSession]) -> SuppressionChecker` | P: devolve `FakeSuppressionChecker()` |
| T8 | `app/services/review/decisions.py` | `async def apply_review_decisions(session: AsyncSession, rows: Sequence[ReviewDecisionRow], *, now: datetime) -> ReviewDecisionReport` | N |

(Na tabela, `\|` é o `|` de união de tipos.) Módulos internos de trilha que só ela usa (exportação, fila de revisão, extração, heurística, etc.) **não** são caminhos fixos: a spec da trilha os define.

Pontos de entrada que as specs das trilhas presumiam e que **não** existem (B09, B15, A05, A06; a classe pode existir por dentro do pacote da trilha, mas quem importa de fora usa a tabela acima):

| Presumido | Use |
|---|---|
| `CsvImporter.import_csv(kind, ...)`, `ImportResult`, `CsvFormatError` | `import_companies` / `import_review_decisions` → `ImportSummary`; erro de arquivo é `AppError` `IMPORT_*` (§5.6) |
| `load_registry_snapshot(directory, snapshot, *, deps)` | `load_registry(deps, *, directory, snapshot)` |
| `run_evaluation(...)` com modos e opções | `evaluate_domains(deps, *, golden)` → `EvalReport` |
| `RegistryStepHandler(...)`, `ContactsStepHandler(...)`, `ValidateFreeHandler(...)`; `email_validation/handlers.py` | `build_handler(deps)` no módulo da tabela (`free_handler.py`, `paid_handler.py`) |
| `SafeHttpFetcher(...)`, `DnspythonResolver(...)`, `MillionVerifierEmailVerifier(...)` | `build_page_fetcher`, `build_dns_resolver`, `build_email_verifier` |
| `build_search_provider(settings, *, http)` em `__init__.py` | `build_search_provider(settings)` em `factory.py` |
| `app/worker/rate_limits.py`, `InMemoryRateLimits(...)`, `PostgresBudgetGate(...)` | `app/worker/limits.py::build_rate_limits`, `app/worker/budget.py::build_budget_gate` |
| `estimate_job(*, ..., reader, tariffs, settings, clock)` | `estimate_job(deps, *, import_id, max_companies, options)`; `tariffs`, `settings` e `clock` saem de `deps` |
| `cancel_job(jobs, job_id, clock)` | `cancel_job(deps, job_id)` |
| `compute_contact_score(data)` | `score_contact(data)` |
| `app/api/setup.py` (`install`, `openapi_kwargs`, `validate_secrets`) | `build_router(deps)`; segredos já validados em `Settings`; `docs_url` decidido em `create_app` (§5.10) |
| `build_step_handlers()`, `build_providers(settings)` | `build_handlers(deps)`, `build_deps(settings)` |

**Contrato do CSV de decisões de revisão (D08, B09).** A T8 exporta a fila de revisão (`POST /exports`) com as colunas que a spec 08 define, entre elas `company_domain_id`, `decisao` e `motivo_decisao` (as duas últimas vazias). O dono preenche e reenvia por `POST /imports`. `import_review_decisions` (T1): lê o arquivo (com ou sem BOM; vírgula ou ponto e vírgula); exige as colunas `company_domain_id` e `decisao`; ignora as demais, menos `motivo_decisao`; monta uma `ReviewDecisionRow` por linha de dados, com os textos crus (inclusive as de `decisao` vazia), tirando um apóstrofo inicial de `motivo_decisao`; recusa o arquivo com mais de `REVIEW_MAX_ROWS` linhas; chama `deps.review_applier(session, rows, now=deps.clock.now())` **numa única transação**; grava em `imports` (`kind = REVIEW_DECISIONS`): `row_count = len(rows)`, `rejected_count = report.rejected`, `accepted_count = applied + unchanged + skipped`, e uma entrada `{line, reason}` por linha `rejected`. A T1 **não** valida UUID, valor da decisão, tamanho do motivo nem existência do vínculo. `apply_review_decisions` (T8) valida e aplica cada linha com `get_link_by_id`, `decide_link(decided_by=HUMAN)` e `recompute_company_domain_state(force=True)`; não abre transação nem confirma; devolve um `ReviewRowOutcome` por linha, na ordem. Os valores aceitos em `decisao` e os códigos `REVIEW_*` são da spec 08.

**Stub de `REGISTRY`.** `app/services/registry/handler.py` devolve um `PassThroughHandler(Step.REGISTRY)` cuja `handle`, antes de responder, grava `set_eligibility(ELIGIBLE)` se a empresa está `PENDING`. Sem isso a exportação de ponta a ponta com stubs sairia vazia (a T8 só exporta empresa `ELIGIBLE`). Na Fase 0, `PassThroughHandler` aceita `deps: Deps | None = None` para esse fim; os outros cinco stubs não gravam nada.

**`cancel_job` stub** (T7 substitui o corpo): numa transação, `set_job_status(job_id, CANCELLED, expected={QUEUED, RUNNING, PAUSED_BUDGET})`; se alterou, `cancel_open_items(job_id)` (itens `PENDING` e itens `RUNNING` com a posse vencida, V06); devolve se alterou (`False` para job inexistente ou já terminal, inclusive já `CANCELLED`). Item `RUNNING` dentro do prazo de posse termina sozinho; se o worker dele morrer, a varredura `cancel_open_items(None)` do ciclo o cancela (§5.7).

Resposta da T8 a `POST /jobs/{id}/cancel` (V05, ADR-0004; é o texto da spec 08 R9): `cancel_job` devolveu `True` → 200. Devolveu `False` → a rota lê o job com `get_job`: não existe → 404; existe e está `CANCELLED` → **200** (cancelamento idempotente, mesmo corpo); existe e está `COMPLETED`, `COMPLETED_WITH_ERRORS` ou `FAILED` → 409. O contrato de `cancel_job` não muda: a escolha do código HTTP é da rota.

**Handler de passagem** (`app/services/_stub.py`, usado pelos seis `build_handler` stub):

```python
class PassThroughHandler:
    def __init__(self, step: Step, deps: Deps | None = None) -> None: ...
    step: Step
    async def handle(self, ctx: StepContext) -> StepResult:
        return StepResult(outcome=StepOutcome.DONE, next_step=DEFAULT_NEXT[self.step])
```

Cada stub é literalmente `def build_handler(deps: Deps) -> StepHandler: return PassThroughHandler(Step.<ETAPA>)` (o de `REGISTRY` passa também `deps`, para o efeito descrito acima; o retorno de `handle` é o mesmo). A trilha, ao substituir, deixa de importar `app.services._stub`.

**Worker mínimo** (`run_until_idle` stub; T7 substitui por inteiro, mantendo a assinatura e o significado do retorno = número de itens executados nesta chamada). Algoritmo, sequencial, um item por vez:

1. Para cada job `QUEUED` (`list_jobs_by_status`): `set_job_status(RUNNING, expected={QUEUED})`. Depois, para cada job `RUNNING` **ou `PAUSED_BUDGET`** com `seeded_at` nulo (R32; inclui os recém-admitidos): lê as empresas com `list_companies_for_seeding(job.import_id, after_cnpj=<cursor>, limit=SEED_PAGE_SIZE)`, limitadas a `max_companies`; `enqueue_items(..., FIRST_STEP)` e `set_seed_progress(cursor=<último cnpj>, done=False)` a cada página; `set_seed_progress(done=True)` no fim. Uma transação por página.
2. Laço: numa transação, `claim_items(limit=1)` (sem `job_id`); confirma. Sem item → vai ao passo 4.
3. Chama `handlers[item.step].handle(StepContext(...))` e, numa transação nova:
   - (revisão final) **Antes de chamar o handler**, o worker relê o job (`get_job`, transação própria) depois do commit do claim: job fora de {`RUNNING`, `PAUSED_BUDGET`}, ou item de etapa paga com o job `PAUSED_BUDGET`, é **devolvido sem chamar o handler** por `schedule_retry(next_retry_at=None, error_code=None, refund_attempt=True)` (cai nas três saídas de §5.7: `CANCELLED`, `WAITING_BUDGET` ou `PENDING`) e não conta em `max_items` nem no retorno; segue ao próximo item.
   - retorno normal → `complete_item(item, status=DONE|SKIPPED, next_step=resolve_next_step(result.next_step, item.options), counters=result.counters)`;
   - `BudgetExceededError` → `mark_waiting_budget(item, counters={"worker.budget_denied": 1})` (job cancelado: item `CANCELLED` e nenhum contador, §5.7), `set_job_status(PAUSED_BUDGET, expected={RUNNING})` e, **só se o job ficou `PAUSED_BUDGET`** (exceção explícita de §5.4.10), `park_paid_items(job)`;
   - outro `AppError` (inclusive retentável) → `fail_item(item, error_code=e.code)`; se `e.code` não casa `ERROR_CODE_RE` (`^[A-Z][A-Z0-9_]{0,63}$`), grava `WORKER_INVALID_ERROR_CODE` (§5.1.3, item 5);
   - outra exceção → `fail_item(item, error_code="UNEXPECTED")`;
   - `asyncio.CancelledError` levantado **pelo handler** (e não pelo cancelamento do worker): tratado como defeito do handler, `UNEXPECTED`. Cancelamento **do próprio worker** (`task.cancelling() > 0`): o `CancelledError` é re-levantado depois de devolver o item **com a tentativa devolvida**, por `schedule_retry(refund_attempt=True, next_retry_at=None, error_code=None)`, em qualquer tentativa, inclusive a última: o item devolvido pelo desligamento não termina `FAILED` com `WORKER_MAX_ATTEMPTS_EXCEEDED`. **(Corrigido em 2026-12-22, decisão D7-1 do dono, auditoria `docs/auditorias/2026-12-22-specs-05-07-08.md`: valem a spec 07 R22, §5.7 `schedule_retry` e os cenários aprovados de `tests/acceptance/t7/retomada_e_desligamento.feature`, "sem tentativa descontada". O texto anterior — revisão final 4, N7: sem reembolso e `FAILED` na última tentativa — fica revogado. O `_give_back` do worker mínimo ainda tem o comportamento antigo; ele é substituído por inteiro pela T7 e não é contrato.)** O item que derruba o processo continua coberto por `fail_exhausted_leases` (passo 4);
   - **gravação do desfecho (revisão final):** a transação de desfecho (`_write_outcome`) é repetida **até 3 vezes** quando falha com SQLSTATE `40P01` (impasse) ou `40001` (serialização), logando `worker.record_retry`; qualquer outra falha, ou a terceira, desfaz a transação, loga `worker.record_failed` e **não grava mais nada no item**: ele continua `RUNNING`, a posse vence e o item é reservado e executado de novo (ou encerrado por `fail_exhausted_leases`, se as tentativas acabaram). **(Corrigido em 2026-12-22, decisão D7-2 do dono, mesma auditoria: vale o cenário aprovado `@R7` "concluir a etapa e criar a seguinte é uma única operação" de `tests/acceptance/t7/semeadura_e_encadeamento.feature` e a spec 07 R26. O texto anterior — gravar `fail_item(item, error_code="UNEXPECTED")` numa transação nova para o item não ser executado de novo — fica revogado; a repetição não duplica gasto porque os handlers pagos são idempotentes por validade e cache. O `_record_outcome` do worker mínimo ainda tem o comportamento antigo; ele é substituído por inteiro pela T7 e não é contrato.)**
   Volta ao passo 2 (respeitando `max_items`).
4. Numa transação: `park_paid_items(None)`, `cancel_open_items(None)` (varreduras de V06, §5.7) e, **nesta ordem, depois delas**, `fail_exhausted_leases(now)` (revisão final; item `RUNNING` com posse vencida e tentativas esgotadas → `FAILED` `WORKER_MAX_ATTEMPTS_EXCEEDED`, para um item que derruba o worker não ficar em laço). Depois aplica a condição de fim única (§5.2, citada aqui sem mudança):

   > Um job terminou o trabalho quando `seeded_at` está preenchido e nenhum item dele está `PENDING` nem `RUNNING`; nesse instante o job `RUNNING` vai a `COMPLETED` (ou a `COMPLETED_WITH_ERRORS`, se tem item `FAILED`) e o job `PAUSED_BUDGET` recebe `finished_at` sem mudar de status.

   Em funções: para cada job `RUNNING` ou `PAUSED_BUDGET` com `seeded_at` preenchido, `count_items_by_status(job)`; sem `PENDING` nem `RUNNING` → job `RUNNING`: `set_job_status(COMPLETED_WITH_ERRORS se há FAILED, senão COMPLETED, expected={RUNNING})`; job `PAUSED_BUDGET` com `finished_at` nulo: `mark_job_finished`. Item `PENDING` com `next_retry_at` no futuro ou item `RUNNING` dentro do prazo de posse (de outro worker) segura o fim: `run_until_idle` devolve e o job fica como está.

**Resiliência do laço (revisão final).** `_seed_job` lê o job com `FOR UPDATE` (duas semeaduras do mesmo job se serializam e a segunda relê o cursor) e soma `worker.companies_seeded` pelo número de itens **realmente criados** por `enqueue_items`, não pelo tamanho da página. `run_worker` envolve cada ciclo de `run_until_idle` em `try/except Exception`: o erro é logado (`worker.cycle_error`, só o tipo) e o laço dorme e tenta de novo; `CancelledError` não é capturado.

O worker mínimo **não** faz retry, concorrência, rodízio entre jobs, limite de `MAX_CONCURRENT_JOBS`, tempo máximo de etapa, recuperação de reserva órfã, desligamento gracioso nem renovação de posse: tudo isso é T7.

**`GET /api/v1/health` stub:** sem autenticação; executa `SELECT 1` com **timeout de 2 s** (`HEALTH_TIMEOUT_SECONDS = 2.0`, `asyncio.wait_for`; revisão final); `200 {"status": "ok", "database": "ok"}` ou `503 {"status": "degraded", "database": "error"}` em qualquer exceção, inclusive o timeout. A falha é logada como `health.db_error` (`WARNING`, só o tipo da exceção).

### 5.10 `app/wiring.py`, `app/main.py` e `app/cli.py`

#### `app/wiring.py`

```python
def build_deps(settings: Settings | None = None) -> Deps: ...
def build_handlers(deps: Deps) -> dict[Step, StepHandler]: ...
```

`build_deps` (R27), nesta ordem, sem nenhuma outra lógica:

1. `settings = settings or get_settings()`; `clock = SystemClock()`; `engine = create_engine(settings.database_url)`; `session_factory = create_session_factory(engine)`; `tariffs = load_tariffs()`. (Criar o engine não abre conexão.)
2. `rate_limits = build_rate_limits(settings, clock=clock)`; `budget = build_budget_gate(settings, session_factory=session_factory, tariffs=tariffs, clock=clock)`.
3. `dns = build_dns_resolver(settings)`; `fetcher = build_page_fetcher(settings, dns=dns, rate_limits=rate_limits, clock=clock)`.
4. `search = FakeSearchProvider() if settings.search_provider == "fake" else build_search_provider(settings)`.
5. `matcher = FakeCompanyMatcher() if settings.llm_provider == "fake" else build_company_matcher(settings)`.
6. `email_verifier = FakeEmailVerifier() if settings.email_verifier_provider == "fake" else build_email_verifier(settings)`.
7. `classifier = build_contact_classifier(settings)`; `suppression = build_suppression_checker(settings, session_factory=session_factory)`.
8. `review_applier = apply_review_decisions` (a função do caminho fixo da T8, sem chamar).
9. Devolve `Deps(...)`.

`build_deps` cria **uma** instância de cada dependência por processo (um `RateLimits`, um `BudgetGate`, um `PageFetcher`), compartilhada por todos os handlers. Provedor real configurado sem chave ou sem `ALLOW_PAID_PROVIDERS=true` **não** vira fake em silêncio nem levanta na fábrica: a configuração é recusada na subida, pelo validador de `Settings` (A09).

A garantia "provedor real só com chave **e** `ALLOW_PAID_PROVIDERS=true`" está no validador de `Settings` (§5.1.1): `build_deps` nunca recebe uma configuração que a viole. As fábricas de provedor real das trilhas (`build_search_provider` etc.) só são chamadas com provedor diferente de `fake`.

`build_handlers` devolve exatamente:

```python
{
    Step.REGISTRY: registry_handler.build_handler(deps),
    Step.DOMAIN_FREE: domain_free_handler.build_handler(deps),
    Step.DOMAIN_PAID: domain_paid_handler.build_handler(deps),
    Step.CONTACTS: crawling_handler.build_handler(deps),
    Step.VALIDATE_FREE: validate_free_handler.build_handler(deps),
    Step.VALIDATE_PAID: validate_paid_handler.build_handler(deps),
}
```

e confere que `handler.step` de cada valor é igual à chave (`ConfigError("…", error_code="CONFIG_HANDLER_MISMATCH")` se não for).

#### `app/main.py`

```python
def create_app(deps: Deps | None = None) -> FastAPI: ...
```

`deps = deps or build_deps()`; `configure_logging(deps.settings.log_level)`; `FastAPI(title=deps.settings.app_name, docs_url=..., redoc_url=None, openapi_url=...)` com `docs_url="/docs"` e `openapi_url="/openapi.json"` **só** quando `app_env != "production"` (senão `None`); `app.include_router(build_router(deps), prefix="/api/v1")`; guarda `app.state.deps = deps`. Não há objeto `app` em nível de módulo: o servidor usa `uvicorn app.main:create_app --factory`. Autenticação, erros padronizados e limites de upload são da T8, dentro de `build_router`.

#### `app/cli.py`

`argparse` da biblioteca padrão (nenhuma dependência nova). `python -m app.cli <comando>`:

| Comando | Argumentos | Faz |
|---|---|---|
| `import-companies` | `--file CAMINHO` (obrigatório) | Abre o arquivo em modo binário e chama `import_companies(deps, stream=..., filename=<nome base>)`; imprime o `ImportSummary` em JSON |
| `registry load` | `--dir DIRETÓRIO` (obrigatório), `--snapshot AAAA-MM` (obrigatório; mês de 01 a 12, mesmo formato do `CHECK snapshot` de `registry_records`) | Chama `load_registry(deps, directory=..., snapshot=...)`; imprime o resumo em JSON |
| `eval-domains` | `--golden CAMINHO` (obrigatório) | Chama `evaluate_domains(deps, golden=...)`; imprime o `EvalReport` em JSON |

Não há outros comandos nem outras opções (A06, A20): `registry load` exige `--dir`; `eval-domains` não tem `--run`, `--job`, `--out`, `--baseline` nem `--min-precision` (ampliar a CLI é pedido à Fase 0, §12). O CSV de decisões de revisão entra só pela API (`POST /imports`), não pela CLI.

**Formato de `tests/golden/domains.csv` (A06; fixado aqui porque a CLI, a spec 03 e a spec 09 o leem).** UTF-8 (com ou sem BOM), separador vírgula, cabeçalho obrigatório `cnpj,expected_domain`, uma empresa por linha. `cnpj`: aceito por `normalize_cnpj`. `expected_domain`: aceito por `normalize_fqdn`, ou **vazio** quando a empresa sabidamente não tem domínio próprio. A comparação com o domínio confirmado é por `registrable_domain`. Colunas a mais são ignoradas. Linha inválida faz `evaluate_domains` levantar `PermanentError` com `DOMAIN_GOLDEN_INVALID` (a mensagem traz só o número da linha). O arquivo é do dono e fica fora do git.

```python
def main(argv: Sequence[str] | None = None) -> int: ...
```

Códigos de saída: `0` sucesso; `2` erro de uso (padrão do `argparse`) ou arquivo/diretório inexistente; `1` `AppError` (imprime em `stderr` só `error_code`), `NotImplementedError` (imprime `not implemented: <mensagem>`) ou **qualquer outra exceção** (revisão final: imprime só `UNEXPECTED` em `stderr`, sem traceback, e loga `cli.unexpected_error` só com o tipo, porque o traceback poderia carregar dado pessoal). O nível de log vem de `get_settings().log_level` (`LOG_LEVEL`); se a configuração é inválida, usa `INFO` e o erro de configuração aparece depois, com o código certo. `main` chama `configure_logging`, `build_deps()` e `asyncio.run(...)`; `if __name__ == "__main__": raise SystemExit(main())`. A saída em `stdout` é uma linha de JSON (`model_dump_json()`); nunca dados de empresa ou contato.

## 6. Regras de negócio

Cada regra é verificável e citada por cenário (§7) ou teste unitário (§8). A coluna "Onde" aponta a definição completa.

| Regra | Enunciado | Onde |
|---|---|---|
| R1 | CNPJ numérico e alfanumérico são normalizados para 14 caracteres maiúsculos e validados por formato, repetição e dígito verificador; o motivo da recusa é um de `CNPJ_FORMAT`, `CNPJ_REPEATED`, `CNPJ_CHECK_DIGIT` | §5.1.6 |
| R2 | Raiz = 8 primeiros caracteres; matriz = ordem `0001` | §5.1.6 |
| R3 | FQDN canônico e domínio registrável saem da PSL embutida, sem rede; IP, `localhost`, sufixo público puro e esquema diferente de HTTP(S) não são domínio | §5.1.6 |
| R4 | E-mail normalizado = parte local minúscula + `@` + domínio ASCII minúsculo; provedor gratuito é identificado pela lista de `config/free_email_domains.txt` | §5.1.6 |
| R5 | Telefone é normalizado em E.164 com região BR; o que não é número possível vira `None` | §5.1.6 |
| R6 | CPF (formatado, mascarado ou 11 dígitos soltos), com o rótulo `CPF` que o precede, é removido de texto | §5.1.6 |
| R7 | `value_hash` = HMAC-SHA256 do valor normalizado com o pepper; determinístico; depende do pepper | §5.1.5 |
| R8 | Nenhum e-mail, telefone ou CPF aparece em log: o filtro mascara mensagem e campos extras; CNPJ não é mascarado; saída é JSON de uma linha | §5.1.4 |
| R9 | Configuração: provedor real exige chave e `ALLOW_PAID_PROVIDERS=true`; produção exige `API_KEY`, `SUPPRESSION_PEPPER` (com 32 bytes ou mais, ADR-0006) e `CRAWLER_USER_AGENT`; segredos não aparecem em `repr` | §5.1.1 |
| R10 | Custo vem só de `config/tariffs.toml`, pela vigência; sem tarifa não há cobrança (`TARIFF_NOT_FOUND`) | §3.6, §5.1.7 |
| R11 | Tempo e espera só por `Clock`; `FrozenClock.sleep` não espera | §5.1.2 |
| R12 | Erros têm `error_code` e `retryable`; mensagens sem dado pessoal; o worker decide só por `BudgetExceededError` e `retryable` | §5.1.3 |
| R13 | Enums: nome = valor; os tipos enum do banco têm exatamente os valores do enum Python | §5.2, §5.6 |
| R14 | A migração sobe do zero, desce sem resíduo, sobe de novo, e não diverge dos modelos ORM | §5.6 |
| R15 | O banco recusa dado fora do contrato (`UNIQUE`, `CHECK`, FK) | §5.6 |
| R16 | Upserts preservam origem e qualidade: empresa não perde campos nem estado; vínculo mantém a origem mais forte e a decisão; contato mantém origem (`IMPORT`, `SITE` ou `REGISTRY`) e melhor classificação, e combina as marcações (`looks_personal` por OU, `deobfuscated` por E); resultado pago não é rebaixado por local | §5.7 |
| R17 | Valor suprimido não é gravado em `contacts`, seja qual for a origem; suprimir apaga o contato, a verificação e a evidência de publicação (ou redige o trecho, se a evidência ainda é usada), e guarda só o hash | §5.7 |
| R18 | Reserva de orçamento é atômica: sob concorrência, `spent + reserved` nunca passa de `budget`; só job `RUNNING` reserva | §5.7 |
| R19 | `claim_items` nunca entrega o mesmo item a dois workers; item com posse vencida volta à fila; dentro do prazo, não; etapa paga de job pausado não é entregue | §5.7 |
| R20 | A mesma `idempotency_key` devolve o mesmo job | §5.7 |
| R21 | Contrato do `StepHandler` (tabela de retorno e H1 a H9) | §5.4.10 |
| R22 | `resolve_next_step` filtra etapas pagas pelas opções do job | §5.5 |
| R23 | Com os stubs da Fase 0, o pipeline roda de ponta a ponta: passada gratuita com 3 etapas por empresa, passada paga com 6, sem chamada paga | §5.9 |
| R24 | Fakes registram chamadas e, sem configuração, não fabricam fatos | §5.8 |
| R25 | Nenhum teste alcança a rede nem resolve nomes; a única exceção é o host do Postgres de teste | §3.1, §9.1 |
| R26 | Decisão de vínculo só é sobrescrita por autoridade igual ou maior (`LLM` < `RULE` < `HUMAN`), com três ressalvas: (a) **exceção da zona cinzenta**: `LLM` pode decidir sobre vínculo `REVIEW_REQUIRED` decidido por `RULE` sem `DOMAIN_SHARED` (ADR-0007), ou sobre decisão própria; (b) **guarda do confirmado por IA**: `RULE` só tira de `CONFIRMED` um vínculo confirmado por `LLM` se há evidência nova ligada ao vínculo (ADR-0007: ligação com `seq` maior que `company_domains.evidence_seq_at_decision`, medida pela sequência e não pelo relógio); (c) (ADR-0007) em domínio compartilhado só `HUMAN` confirma, e o LLM nunca cria vínculo | §5.7 |
| R27 | `build_deps` compõe por `Settings`: sem chaves, tudo fake; `build_handlers` mapeia cada `Step` ao handler do caminho fixo | §5.10 |
| R28 | Contadores do job formam um catálogo fechado: chave fora dele é recusada em `StepResult` e em `increment_counters` | §5.3.1, §10 |
| R29 | O desfecho de um item só é gravado por quem ainda tem a posse (token); concluir, somar contadores e criar a etapa seguinte é uma transação; em job pausado a etapa paga seguinte nasce `WAITING_BUDGET`; em job cancelado não nasce | §5.7 |
| R30 | `cancel_job` cancela job `QUEUED`, `RUNNING` ou `PAUSED_BUDGET` e seus itens abertos (`PENDING`, ou `RUNNING` com a posse vencida); job terminal não muda | §5.7, §5.9 |
| R31 | O mesmo arquivo do mesmo tipo tem uma única linha em `imports` | §5.6, §5.7 |
| R32 | Condição de fim do job, única: "Um job terminou o trabalho quando `seeded_at` está preenchido e nenhum item dele está `PENDING` nem `RUNNING`; nesse instante o job `RUNNING` vai a `COMPLETED` (ou a `COMPLETED_WITH_ERRORS`, se tem item `FAILED`) e o job `PAUSED_BUDGET` recebe `finished_at` sem mudar de status." Job `PAUSED_BUDGET` com `seeded_at` nulo continua sendo semeado | §5.2, §5.9 |
| R33 | Em job `PAUSED_BUDGET`, item pago que sai de execução ou perde a posse termina `WAITING_BUDGET` e não gera etapa posterior; em job cancelado ou terminado, item que sai de execução ou perde a posse termina `CANCELLED`. Quem garante: `schedule_retry` (lendo o job com trava) e as varreduras `park_paid_items` / `cancel_open_items` | §5.4.8, §5.7 |
| R34 | Empresa com `domain_state = CONFIRMED` tem pelo menos um vínculo `CONFIRMED`: toda escrita que tira um vínculo de `CONFIRMED` recalcula o estado da empresa na mesma transação | §5.7 |

## 7. Cenários de aceite (BDD)

Arquivos em `tests/acceptance/f0/`, reproduzidos abaixo por inteiro (os arquivos no repositório são a fonte; em divergência, vale o arquivo). Cada `.feature` tem um `tests/acceptance/f0/test_<assunto>.py` com `scenarios("f0/<assunto>.feature")` e os steps que não estão em `tests/acceptance/conftest.py` (§9.2). Nota de implementação: steps cujo argumento entre aspas pode ser **vazio** (`o CNPJ "" é normalizado`, `a variável "X" igual a ""`) usam `parsers.re(r'… "(?P<valor>[^"]*)"')`, porque `parsers.parse` não casa texto vazio.

Os CNPJs literais destes arquivos são fictícios e válidos pelo algoritmo (`11222333000181`, `11222333000262`, `12ABC34501DE35`, `AB12CD34000184`, `ZZ99XX88000110`).

Os cenários acrescentados em 2026-12-21 (tags `@R28` a `@R31`, os novos de `@R17`, `@R18`, `@R19` e `@R21 @custo`, e as linhas novas das tabelas de `@R6` e `@R15`) foram escritos na mesma sintaxe dos anteriores, mas **não** passaram de novo pelo parser do pytest-bdd (a conferência de §4 vale para a versão anterior dos arquivos). O agente da Fase 0 roda `pytest --collect-only tests/acceptance/f0` antes de implementar os steps e reporta qualquer erro de leitura. Todos aguardam aprovação do dono junto com o restante desta spec.

Os cenários da rodada "verificação" (tags `@R32`, `@R33`, `@R34` e os novos de `@R26` e `@R30`) levam o comentário `# novo 2026-12-21` na linha acima da tag, nos arquivos e aqui. São 13: três em `pipeline_stubs.feature` e dez em `repositorios.feature` (três deles são `Esquema do Cenário`). Também não passaram pelo parser e também aguardam aprovação.

### 7.1 `tests/acceptance/f0/pipeline_stubs.feature`

```gherkin
# language: pt
@f0
Funcionalidade: Pipeline de ponta a ponta com stubs
  Para que as oito trilhas comecem em paralelo no primeiro dia
  Como dono do projeto
  Quero que o esqueleto da Fase 0 percorra todas as etapas com stubs, sem rede e sem custo

  Contexto:
    Dado a empresa "Exemplo Ltda" com um CNPJ válido
    E a filial "Exemplo Filial" da mesma raiz de "Exemplo Ltda"

  @R23 @R22 @custo
  Cenário: passada gratuita percorre só as etapas gratuitas
    Dado um job com as opções pagas desligadas
    Quando o worker processa a fila até esvaziar
    Então o job fica COMPLETED
    E o item REGISTRY da empresa "Exemplo Ltda" fica DONE
    E o item DOMAIN_FREE da empresa "Exemplo Ltda" fica DONE
    E o item VALIDATE_FREE da empresa "Exemplo Ltda" fica DONE
    E a empresa "Exemplo Ltda" não tem item DOMAIN_PAID
    E a empresa "Exemplo Ltda" não tem item CONTACTS
    E a empresa "Exemplo Ltda" não tem item VALIDATE_PAID
    E o job tem 6 itens no total
    E nenhuma chamada paga foi registrada

  @R23 @R22 @custo
  Cenário: passada paga percorre as seis etapas com stubs sem gastar
    Dado um job com busca, IA e verificação de e-mail ligadas
    Quando o worker processa a fila até esvaziar
    Então o job fica COMPLETED
    E o item REGISTRY da empresa "Exemplo Filial" fica DONE
    E o item DOMAIN_FREE da empresa "Exemplo Filial" fica DONE
    E o item DOMAIN_PAID da empresa "Exemplo Filial" fica DONE
    E o item CONTACTS da empresa "Exemplo Filial" fica DONE
    E o item VALIDATE_FREE da empresa "Exemplo Filial" fica DONE
    E o item VALIDATE_PAID da empresa "Exemplo Filial" fica DONE
    E o job tem 12 itens no total
    E nenhuma chamada paga foi registrada

  @R23 @R21
  Cenário: rodar o worker de novo não reprocessa nada
    Dado um job com as opções pagas desligadas
    E o worker já processou a fila até esvaziar
    Quando o worker processa a fila até esvaziar
    Então o worker processou 0 itens nesta rodada
    E o job tem 6 itens no total
    E o job fica COMPLETED

  @R21 @R12
  Cenário: erro definitivo de uma empresa não derruba o lote
    Dado um job com as opções pagas desligadas
    E a etapa DOMAIN_FREE falha com o erro definitivo "DOMAIN_TEST_ERROR" para a empresa "Exemplo Filial"
    Quando o worker processa a fila até esvaziar
    Então o item DOMAIN_FREE da empresa "Exemplo Filial" fica FAILED
    E o item DOMAIN_FREE da empresa "Exemplo Filial" tem o erro "DOMAIN_TEST_ERROR"
    E a empresa "Exemplo Filial" não tem item VALIDATE_FREE
    E o item VALIDATE_FREE da empresa "Exemplo Ltda" fica DONE
    E o job fica COMPLETED_WITH_ERRORS

  @R21
  Cenário: etapa SKIPPED ainda propõe a etapa seguinte
    Dado um job com as opções pagas desligadas
    E a etapa REGISTRY devolve SKIPPED propondo DOMAIN_FREE para a empresa "Exemplo Ltda"
    Quando o worker processa a fila até esvaziar
    Então o item REGISTRY da empresa "Exemplo Ltda" fica SKIPPED
    E o item DOMAIN_FREE da empresa "Exemplo Ltda" fica DONE
    E o job fica COMPLETED

  @R21 @custo
  Cenário: etapa paga sem saldo estaciona o item e pausa o job
    Dado um job com busca, IA e verificação de e-mail ligadas
    E a etapa DOMAIN_PAID fica sem saldo para a empresa "Exemplo Ltda"
    Quando o worker processa a fila até esvaziar
    Então o item DOMAIN_PAID da empresa "Exemplo Ltda" fica WAITING_BUDGET
    E a empresa "Exemplo Ltda" não tem item CONTACTS
    E o item DOMAIN_FREE da empresa "Exemplo Filial" fica DONE
    E o item DOMAIN_PAID da empresa "Exemplo Filial" fica WAITING_BUDGET
    E o job fica PAUSED_BUDGET
    E o job tem data de término
    E nenhuma chamada paga foi registrada

  @R28
  Cenário: contador do catálogo é somado ao job
    Dado um job com as opções pagas desligadas
    E a etapa REGISTRY devolve DONE somando 1 em "registry.active" para a empresa "Exemplo Ltda"
    Quando o worker processa a fila até esvaziar
    Então o contador "registry.active" do job vale 1

  @R28
  Esquema do Cenário: contador fora do catálogo é recusado
    Quando um resultado de etapa é criado somando 1 em "<chave>"
    Então a criação do resultado é recusada

    Exemplos:
      | chave                           |
      | registry_active                 |
      | t4.contacts_by_department.SALES |
      | items.REGISTRY.DONE             |
      | retries                         |

  @R30
  Cenário: cancelar um job na fila impede o processamento
    Dado um job com as opções pagas desligadas
    Quando o job é cancelado
    E o worker processa a fila até esvaziar
    Então o cancelamento é aceito
    E o job fica CANCELLED
    E o worker processou 0 itens nesta rodada

  @R30
  Cenário: job já concluído não é cancelado
    Dado um job com as opções pagas desligadas
    E o worker já processou a fila até esvaziar
    Quando o job é cancelado
    Então o cancelamento é recusado
    E o job fica COMPLETED

  # novo 2026-12-21
  @R32 @custo
  Cenário: job pausado com semeadura incompleta continua sendo semeado e termina o trabalho gratuito
    Dado um job com busca, IA e verificação de e-mail ligadas
    E o job está PAUSED_BUDGET
    Quando o worker processa a fila até esvaziar
    Então o item REGISTRY da empresa "Exemplo Ltda" fica DONE
    E o item DOMAIN_FREE da empresa "Exemplo Ltda" fica DONE
    E o item DOMAIN_PAID da empresa "Exemplo Ltda" fica WAITING_BUDGET
    E a empresa "Exemplo Ltda" não tem item CONTACTS
    E a empresa "Exemplo Ltda" não tem item VALIDATE_FREE
    E o job tem 6 itens no total
    E o job fica PAUSED_BUDGET
    E o job tem data de término
    E nenhuma chamada paga foi registrada

  # novo 2026-12-21
  @R32 @R33 @custo
  Cenário: job pausado não termina enquanto um item pago está em execução dentro do prazo de posse
    Dado um job com busca, IA e verificação de e-mail ligadas
    E o job está RUNNING
    E o item DOMAIN_PAID da empresa "Exemplo Ltda" foi reservado com posse de 300 segundos
    E o job está PAUSED_BUDGET
    Quando o worker processa a fila até esvaziar
    Então o item DOMAIN_PAID da empresa "Exemplo Ltda" fica RUNNING
    E o job fica PAUSED_BUDGET
    E o job não tem data de término

  # novo 2026-12-21
  @R32 @R33 @custo
  Cenário: job pausado termina quando a posse do item pago preso vence
    Dado um job com busca, IA e verificação de e-mail ligadas
    E o job está RUNNING
    E o item DOMAIN_PAID da empresa "Exemplo Ltda" foi reservado com posse de 300 segundos
    E o job está PAUSED_BUDGET
    E passam 301 segundos
    Quando o worker processa a fila até esvaziar
    Então o item DOMAIN_PAID da empresa "Exemplo Ltda" fica WAITING_BUDGET
    E a empresa "Exemplo Ltda" não tem item CONTACTS
    E o job fica PAUSED_BUDGET
    E o job tem data de término
```

No cenário "etapa paga sem saldo", a etapa é trocada por um `FakeStepHandler` que levanta `BudgetExceededError`; a filial chega a `DOMAIN_FREE` depois da pausa e a etapa paga dela já nasce `WAITING_BUDGET` (§5.7, `complete_item`). Consequência a conhecer (ADR-0004, 07 Q8): a cadeia de uma empresa para na etapa paga estacionada, então os contatos importados dela não são validados neste job; ficam para o job seguinte.

Notas dos três cenários novos (`# novo 2026-12-21`): "o job está PAUSED_BUDGET" logo depois de criar o job deixa `seeded_at` nulo, e é o passo 1 do worker mínimo que semeia (R32). Nos dois últimos, o item `DOMAIN_PAID` é reservado à mão com o job `RUNNING` (preparação: simula o worker que morreu com o item) e o job é pausado em seguida; o worker semeia `REGISTRY`, percorre as etapas gratuitas (o `complete_item` de `DOMAIN_FREE` da "Exemplo Ltda" não cria outro `DOMAIN_PAID`: `ON CONFLICT DO NOTHING`) e, no passo 4, a varredura só estaciona o item preso depois que a posse vence.

### 7.2 `tests/acceptance/f0/normalizadores.feature`

```gherkin
# language: pt
@f0
Funcionalidade: Normalizadores compartilhados
  Para que todas as trilhas tratem CNPJ, domínio, e-mail e telefone do mesmo jeito
  Como agente de uma trilha
  Quero funções puras em app.core.normalize, sem rede

  @R1 @R2
  Esquema do Cenário: CNPJ válido é normalizado
    Quando o CNPJ "<entrada>" é normalizado
    Então o CNPJ normalizado é "<normalizado>"
    E a raiz do CNPJ é "<raiz>"
    E o CNPJ é de matriz: <matriz>

    Exemplos: numéricos
      | entrada            | normalizado    | raiz     | matriz |
      | 11.222.333/0001-81 | 11222333000181 | 11222333 | sim    |
      | 11222333000181     | 11222333000181 | 11222333 | sim    |
      | 11.222.333/0002-62 | 11222333000262 | 11222333 | não    |

    Exemplos: alfanuméricos
      | entrada            | normalizado    | raiz     | matriz |
      | 12.ABC.345/01DE-35 | 12ABC34501DE35 | 12ABC345 | não    |
      | 12.abc.345/01de-35 | 12ABC34501DE35 | 12ABC345 | não    |
      | AB.12C.D34/0001-84 | AB12CD34000184 | AB12CD34 | sim    |
      | ZZ99XX88000110     | ZZ99XX88000110 | ZZ99XX88 | sim    |

  @R1
  Esquema do Cenário: CNPJ inválido é recusado
    Quando o CNPJ "<entrada>" é normalizado
    Então o CNPJ é recusado com o motivo "<motivo>"

    Exemplos:
      | entrada            | motivo           |
      | 11.222.333/0001-80 | CNPJ_CHECK_DIGIT |
      | 12.ABC.345/01DE-36 | CNPJ_CHECK_DIGIT |
      | 12ABC34501DE3A     | CNPJ_FORMAT      |
      | 1122233300018      | CNPJ_FORMAT      |
      | 112223330001811    | CNPJ_FORMAT      |
      | 12ÁBC34501DE35     | CNPJ_FORMAT      |
      | 00000000000000     | CNPJ_REPEATED    |

  @R1
  Cenário: CNPJ vazio é recusado
    Quando o CNPJ "" é normalizado
    Então o CNPJ é recusado com o motivo "CNPJ_FORMAT"

  @R3
  Esquema do Cenário: domínio é normalizado sem consultar a rede
    Quando o endereço "<entrada>" é normalizado como domínio
    Então o FQDN canônico é "<fqdn>"
    E o domínio registrável é "<registravel>"

    Exemplos:
      | entrada                                 | fqdn                  | registravel           |
      | https://www.Empresa.com.br/contato      | empresa.com.br        | empresa.com.br        |
      | loja.empresa.com.br                     | loja.empresa.com.br   | empresa.com.br        |
      | WWW.EMPRESA.EXAMPLE.                    | empresa.example       | empresa.example       |
      | http://user:senha@empresa.example:8080/ | empresa.example       | empresa.example       |
      | açúcar.com.br                           | xn--acar-0oa8i.com.br | xn--acar-0oa8i.com.br |

  @R3 @seguranca
  Esquema do Cenário: endereço que não é domínio público é recusado
    Quando o endereço "<entrada>" é normalizado como domínio
    Então o endereço não é aceito como domínio

    Exemplos:
      | entrada             |
      | localhost           |
      | 192.168.0.1         |
      | http://[::1]/       |
      | com.br              |
      | empresa             |
      | ftp://empresa.example/arquivo |

  @R3
  Cenário: endereço vazio não é domínio
    Quando o endereço "" é normalizado como domínio
    Então o endereço não é aceito como domínio

  @R4
  Esquema do Cenário: e-mail é normalizado
    Quando o e-mail "<entrada>" é normalizado
    Então o e-mail normalizado é "<normalizado>"
    E o domínio do e-mail é "<dominio>"

    Exemplos:
      | entrada                 | normalizado                   | dominio               |
      | Contato@Empresa.Example | contato@empresa.example       | empresa.example       |
      | rh@empresa.com.br       | rh@empresa.com.br             | empresa.com.br        |
      | vendas@açúcar.com.br    | vendas@xn--acar-0oa8i.com.br  | xn--acar-0oa8i.com.br |

  @R4
  Esquema do Cenário: e-mail inválido não é normalizado
    Quando o e-mail "<entrada>" é normalizado
    Então o e-mail não é aceito

    Exemplos:
      | entrada           |
      | contato@@empresa  |
      | contato           |
      | contato@localhost |

  @R4
  Esquema do Cenário: provedor gratuito de e-mail não identifica domínio corporativo
    Quando o domínio "<dominio>" é consultado na lista de provedores gratuitos
    Então o domínio é de provedor gratuito: <gratuito>

    Exemplos:
      | dominio         | gratuito |
      | gmail.com       | sim      |
      | hotmail.com     | sim      |
      | uol.com.br      | sim      |
      | empresa.example | não      |

  @R5
  Esquema do Cenário: telefone brasileiro é normalizado em E.164
    Quando o telefone "<entrada>" é normalizado
    Então o telefone normalizado é "<e164>"

    Exemplos:
      | entrada          | e164           |
      | (21) 2222-3333   | +552122223333  |
      | 21 99999-8888    | +5521999998888 |
      | +55 11 3333-4444 | +551133334444  |
      | 0800 123 4567    | +558001234567  |

  @R5
  Esquema do Cenário: texto que não é telefone possível não é normalizado
    Quando o telefone "<entrada>" é normalizado
    Então o telefone não é aceito

    Exemplos:
      | entrada |
      | 123     |
      | abc     |
```

### 7.3 `tests/acceptance/f0/privacidade_logs.feature`

```gherkin
# language: pt
@f0 @privacidade
Funcionalidade: Privacidade em logs e hashes
  Para que nenhum dado pessoal vaze em log nem na lista de supressão
  Como responsável pela operação
  Quero máscara obrigatória nos logs e hash com segredo para valores de contato

  @R8
  Esquema do Cenário: mask esconde e-mail, telefone e CPF
    Quando o valor "<valor>" é mascarado
    Então o valor mascarado é "<mascarado>"

    Exemplos:
      | valor                   | mascarado            |
      | contato@empresa.example | c***@empresa.example |
      | +5521999998888          | +***********88       |
      | (21) 99999-8888         | (**) *****-**88      |
      | 123.456.789-09          | ***.***.***-**       |

  @R8
  Cenário: log estruturado mascara a mensagem e os campos extras
    Quando o sistema loga a mensagem "falha ao verificar contato@empresa.example" com o campo "telefone" igual a "(21) 99999-8888"
    Então o log é uma única linha de JSON válido
    E o log contém "c***@empresa.example"
    E o log não contém "contato@empresa.example"
    E o log não contém "99999-8888"

  @R8
  Cenário: CPF em texto livre nunca chega ao log
    Quando o sistema loga a mensagem "linha recusada: FULANO DE TAL 123.456.789-09 e 12345678909"
    Então o log não contém "123.456.789-09"
    E o log não contém "12345678909"

  @R8
  Cenário: CNPJ é chave de negócio e não é mascarado
    Quando o sistema loga a mensagem "empresa 11222333000181 e 12ABC34501DE35 processadas"
    Então o log contém "11222333000181"
    E o log contém "12ABC34501DE35"

  @R6
  Esquema do Cenário: CPF embutido em razão social é removido
    Quando a razão social "<entrada>" tem o CPF removido
    Então a razão social resultante é "<saida>"

    Exemplos:
      | entrada                      | saida           |
      | FULANO DE TAL 123.456.789-09 | FULANO DE TAL   |
      | FULANO DE TAL 12345678909    | FULANO DE TAL   |
      | 12345678909 FULANO DE TAL    | FULANO DE TAL   |
      | EXEMPLO COMERCIO LTDA        | EXEMPLO COMERCIO LTDA |
      | FULANO DE TAL CPF 123.456.789-09    | FULANO DE TAL |
      | FULANO DE TAL - CPF: ***.456.789-** | FULANO DE TAL |
      | FULANO DE TAL ***456789**           | FULANO DE TAL |
      | EXEMPLO S/A 11222333000181          | EXEMPLO S/A 11222333000181 |

  @R7
  Cenário: value_hash é determinístico e depende do pepper
    Dado o pepper "pepper-a"
    Quando o hash do valor "contato@empresa.example" é calculado duas vezes
    Então os dois hashes são iguais
    E o hash tem 64 caracteres hexadecimais minúsculos
    E o hash não contém "contato"

  @R7
  Cenário: pepper diferente gera hash diferente
    Dado o pepper "pepper-a"
    Quando o hash do valor "contato@empresa.example" é calculado com o pepper "pepper-b"
    Então o hash é diferente do calculado com o pepper original
```

### 7.4 `tests/acceptance/f0/migracao.feature`

Os cenários de migração (`@R14`, `@R13`) rodam no banco `leads_test_migrations`, com `COMMIT` de verdade; os de restrição (`@R15`) rodam em `leads_test`, dentro da transação desfeita. "Tipos enum do projeto" são os da coluna "Tipo no Postgres" da §5.2.

```gherkin
# language: pt
@f0 @lento
Funcionalidade: Migração inicial e restrições do banco
  Para que as oito trilhas escrevam no mesmo esquema sem divergência
  Como dono do projeto
  Quero uma migração que sobe e desce por inteiro e um banco que recusa dados inconsistentes

  @R14
  Cenário: a migração sobe num banco vazio
    Dado um banco de migração vazio
    Quando a migração sobe até "head"
    Então existem exatamente as tabelas do modelo de dados:
      | tabela                  |
      | companies               |
      | registry_records        |
      | domains                 |
      | company_domains         |
      | evidence                |
      | company_domain_evidence |
      | contacts                |
      | contact_checks          |
      | imports                 |
      | jobs                    |
      | job_items               |
      | provider_usage          |
      | suppression_list        |

  @R14
  Cenário: a migração desce sem deixar resíduo
    Dado um banco de migração na revisão "head"
    Quando a migração desce até "base"
    Então não resta nenhuma tabela do projeto
    E não resta nenhum tipo enum do projeto

  @R14
  Cenário: a migração sobe de novo depois de descer
    Dado um banco de migração que já subiu e desceu
    Quando a migração sobe até "head"
    Então existem 13 tabelas do projeto

  @R14
  Cenário: modelos ORM e migração não divergem
    Dado um banco de migração na revisão "head"
    Quando os modelos ORM são comparados com o banco
    Então nenhuma diferença é encontrada

  @R13
  Cenário: enums do banco têm os mesmos valores dos enums do código
    Dado um banco de migração na revisão "head"
    Quando os tipos enum do banco são listados
    Então cada tipo enum do banco tem exatamente os valores do enum Python correspondente

  @R15
  Cenário: CNPJ duplicado é recusado pelo banco
    Dado a empresa "Exemplo Ltda" com CNPJ "11.222.333/0001-81"
    Quando outra linha de empresa com CNPJ "11222333000181" é inserida direto no banco
    Então o banco recusa a operação por violação de restrição

  @R15
  Esquema do Cenário: contato precisa de exatamente um dono
    Dado a empresa "Exemplo Ltda" com um CNPJ válido
    E o domínio "empresa.example" cadastrado
    Quando um contato é inserido direto no banco com dono "<dono>"
    Então o banco recusa a operação por violação de restrição

    Exemplos:
      | dono              |
      | empresa e domínio |
      | nenhum            |

  # novo 2026-12-21 ADR-0005 (exemplo "contato de origem REGISTRY com dono domínio")
  @R15
  Esquema do Cenário: o banco recusa valores fora do contrato
    Dado a empresa "Exemplo Ltda" com um CNPJ válido
    Quando a operação inválida "<operacao>" é tentada direto no banco
    Então o banco recusa a operação por violação de restrição

    Exemplos:
      | operacao                                         |
      | empresa com CNPJ em minúsculas                   |
      | empresa com raiz diferente do CNPJ               |
      | domínio com FQDN em maiúsculas                   |
      | verificação de telefone com status DELIVERABLE   |
      | verificação de e-mail com tipo de linha MOBILE   |
      | job com orçamento negativo                       |
      | item de job repetido para a mesma empresa e etapa |
      | vínculo repetido de empresa, domínio e tipo      |
      | importação repetida do mesmo arquivo e tipo      |
      | registro da Receita com tipo de domínio e sem domínio |
      | contato de origem REGISTRY com dono domínio       |
```

### 7.5 `tests/acceptance/f0/repositorios.feature`

Os cenários com "confirmado no banco" e "ao mesmo tempo" usam `committed_session_factory` (§9.1): conexões reais e independentes, com limpeza por `TRUNCATE` no fim. Esses steps criam a própria importação e as próprias empresas com `cnpj_factory` e **não** reutilizam a empresa do `Contexto` (que vive na transação desfeita).

```gherkin
# language: pt
@f0 @lento
Funcionalidade: Escritas compartilhadas dos repositórios
  Para que nenhuma trilha destrua o dado de outra
  Como agente de uma trilha
  Quero repositórios cujas escritas preservam origem e qualidade e são seguras sob concorrência

  Contexto:
    Dado a empresa "Exemplo Ltda" com CNPJ "11.222.333/0001-81"

  @R16
  Cenário: gravar a mesma empresa de novo não duplica nem apaga campos
    Dado a empresa "Exemplo Ltda" tem a cidade "Niterói" e o estado de domínio CONFIRMED
    Quando a empresa de CNPJ "11222333000181" é gravada de novo sem cidade e com o nome fantasia "Exemplo"
    Então existe 1 empresa com o CNPJ "11222333000181"
    E a cidade da empresa "Exemplo Ltda" é "Niterói"
    E o nome fantasia da empresa "Exemplo Ltda" é "Exemplo"
    E o estado de domínio da empresa "Exemplo Ltda" é CONFIRMED

  @R16
  Cenário: a origem mais forte do vínculo é preservada
    Dado o candidato "empresa.example" de origem INFORMED para a empresa "Exemplo Ltda"
    Quando o candidato "empresa.example" é proposto de novo com origem SEARCH para a empresa "Exemplo Ltda"
    Então a empresa "Exemplo Ltda" tem 1 vínculo com "empresa.example"
    E a origem do vínculo da empresa "Exemplo Ltda" com "empresa.example" é INFORMED

  @R16
  Cenário: propor um candidato de novo não desfaz a decisão já tomada
    Dado o domínio "empresa.example" confirmado para a empresa "Exemplo Ltda"
    Quando o candidato "empresa.example" é proposto de novo com origem HEURISTIC para a empresa "Exemplo Ltda"
    Então o vínculo da empresa "Exemplo Ltda" com "empresa.example" fica CONFIRMED

  @R26
  Cenário: decisão humana não é sobrescrita por regra nem por IA
    Dado o vínculo da empresa "Exemplo Ltda" com "empresa.example" foi REJECTED por HUMAN
    Quando uma decisão CONFIRMED por RULE é gravada para o vínculo da empresa "Exemplo Ltda" com "empresa.example"
    Então a decisão não é aplicada
    E o vínculo da empresa "Exemplo Ltda" com "empresa.example" fica REJECTED

  @R26
  Cenário: decisão de regra substitui decisão de IA
    Dado o vínculo da empresa "Exemplo Ltda" com "empresa.example" foi REVIEW_REQUIRED por LLM
    Quando uma decisão CONFIRMED por RULE é gravada para o vínculo da empresa "Exemplo Ltda" com "empresa.example"
    Então a decisão é aplicada
    E o vínculo da empresa "Exemplo Ltda" com "empresa.example" fica CONFIRMED

  @R26
  Cenário: IA decide sobre vínculo em revisão decidido por regra
    Dado o vínculo da empresa "Exemplo Ltda" com "empresa.example" foi REVIEW_REQUIRED por RULE
    Quando uma decisão CONFIRMED por LLM é gravada para o vínculo da empresa "Exemplo Ltda" com "empresa.example"
    Então a decisão é aplicada
    E o vínculo da empresa "Exemplo Ltda" com "empresa.example" fica CONFIRMED

  @R26
  Cenário: IA não sobrescreve vínculo confirmado ou rejeitado por regra
    Dado o vínculo da empresa "Exemplo Ltda" com "empresa.example" foi REJECTED por RULE
    Quando uma decisão CONFIRMED por LLM é gravada para o vínculo da empresa "Exemplo Ltda" com "empresa.example"
    Então a decisão não é aplicada
    E o vínculo da empresa "Exemplo Ltda" com "empresa.example" fica REJECTED

  # novo 2026-12-21
  @R26
  Cenário: regra não rebaixa vínculo confirmado por IA sem evidência nova
    Dado o vínculo da empresa "Exemplo Ltda" com "empresa.example" foi CONFIRMED por LLM
    E passam 60 segundos
    Quando uma decisão REVIEW_REQUIRED por RULE é gravada para o vínculo da empresa "Exemplo Ltda" com "empresa.example"
    Então a decisão não é aplicada
    E o vínculo da empresa "Exemplo Ltda" com "empresa.example" fica CONFIRMED
    E o estado de domínio da empresa "Exemplo Ltda" é CONFIRMED

  # novo 2026-12-21
  @R26
  Cenário: evidência anterior à decisão da IA não conta como evidência nova
    Dado o candidato "empresa.example" de origem HEURISTIC para a empresa "Exemplo Ltda"
    E a evidência NAME_MATCH foi anexada ao vínculo da empresa "Exemplo Ltda" com "empresa.example"
    E o vínculo da empresa "Exemplo Ltda" com "empresa.example" foi CONFIRMED por LLM
    E passam 60 segundos
    Quando uma decisão REJECTED por RULE é gravada para o vínculo da empresa "Exemplo Ltda" com "empresa.example"
    Então a decisão não é aplicada
    E o vínculo da empresa "Exemplo Ltda" com "empresa.example" fica CONFIRMED

  # novo 2026-12-21
  @R26
  Cenário: regra confirma vínculo confirmado por IA mesmo sem evidência nova
    Dado o vínculo da empresa "Exemplo Ltda" com "empresa.example" foi CONFIRMED por LLM
    E passam 60 segundos
    Quando uma decisão CONFIRMED por RULE é gravada para o vínculo da empresa "Exemplo Ltda" com "empresa.example"
    Então a decisão é aplicada
    E o vínculo da empresa "Exemplo Ltda" com "empresa.example" fica CONFIRMED

  # novo 2026-12-21
  @R26 @R34
  Cenário: regra com evidência nova rebaixa vínculo confirmado por IA e a empresa deixa de estar confirmada
    Dado o vínculo da empresa "Exemplo Ltda" com "empresa.example" foi CONFIRMED por LLM
    E passam 60 segundos
    E a evidência CNPJ_OTHER_ROOT foi anexada ao vínculo da empresa "Exemplo Ltda" com "empresa.example"
    Quando uma decisão REVIEW_REQUIRED por RULE é gravada para o vínculo da empresa "Exemplo Ltda" com "empresa.example"
    Então a decisão é aplicada
    E o vínculo da empresa "Exemplo Ltda" com "empresa.example" fica REVIEW_REQUIRED
    E o estado de domínio da empresa "Exemplo Ltda" é REVIEW_REQUIRED

  # novo 2026-12-21
  @R34
  Cenário: empresa que perde o único vínculo confirmado deixa de estar confirmada
    Dado o vínculo da empresa "Exemplo Ltda" com "empresa.example" foi CONFIRMED por LLM
    E passam 60 segundos
    E a evidência CNPJ_OTHER_ROOT foi anexada ao vínculo da empresa "Exemplo Ltda" com "empresa.example"
    Quando uma decisão REJECTED por RULE é gravada para o vínculo da empresa "Exemplo Ltda" com "empresa.example"
    Então a decisão é aplicada
    E o vínculo da empresa "Exemplo Ltda" com "empresa.example" fica REJECTED
    E o estado de domínio da empresa "Exemplo Ltda" é FREE_EXHAUSTED

  # novo 2026-12-21 ADR-0007
  @R26
  Esquema do Cenário: em domínio compartilhado só a decisão humana confirma o vínculo
    Dado o vínculo da empresa "Exemplo Ltda" com "empresa.example" foi REVIEW_REQUIRED por RULE
    E o domínio "empresa.example" é compartilhado
    Quando uma decisão CONFIRMED por <autor> é gravada para o vínculo da empresa "Exemplo Ltda" com "empresa.example"
    Então a decisão <resultado>
    E o vínculo da empresa "Exemplo Ltda" com "empresa.example" fica <status>

    Exemplos:
      | autor | resultado      | status          |
      | RULE  | não é aplicada | REVIEW_REQUIRED |
      | LLM   | não é aplicada | REVIEW_REQUIRED |
      | HUMAN | é aplicada     | CONFIRMED       |

  # novo 2026-12-21 ADR-0007
  @R26
  Cenário: IA não decide sobre vínculo rebaixado por domínio compartilhado
    Dado o domínio "empresa.example" confirmado para a empresa "Exemplo Ltda"
    E o domínio "empresa.example" é compartilhado
    Quando uma decisão REJECTED por LLM é gravada para o vínculo da empresa "Exemplo Ltda" com "empresa.example"
    Então a decisão não é aplicada
    E o vínculo da empresa "Exemplo Ltda" com "empresa.example" fica REVIEW_REQUIRED
    E os motivos do vínculo da empresa "Exemplo Ltda" com "empresa.example" incluem "DOMAIN_SHARED"

  # novo 2026-12-21 ADR-0007
  @R26
  Cenário: evidência de outro domínio não é aceita no vínculo
    Dado o candidato "empresa.example" de origem SEARCH para a empresa "Exemplo Ltda"
    E o domínio "alheio.example" cadastrado
    Quando uma evidência do domínio "alheio.example" é anexada ao vínculo da empresa "Exemplo Ltda" com "empresa.example"
    Então a anexação é recusada
    E o número de evidências ligadas ao vínculo da empresa "Exemplo Ltda" com "empresa.example" é 0

  # novo 2026-12-21 ADR-0007
  @R26 @R34
  Cenário: evidência anexada depois da decisão da IA conta como nova mesmo sem o relógio avançar
    Dado o vínculo da empresa "Exemplo Ltda" com "empresa.example" foi CONFIRMED por LLM
    E a evidência CNPJ_OTHER_ROOT foi anexada ao vínculo da empresa "Exemplo Ltda" com "empresa.example"
    Quando uma decisão REVIEW_REQUIRED por RULE é gravada para o vínculo da empresa "Exemplo Ltda" com "empresa.example"
    Então a decisão é aplicada
    E o vínculo da empresa "Exemplo Ltda" com "empresa.example" fica REVIEW_REQUIRED
    E o estado de domínio da empresa "Exemplo Ltda" é REVIEW_REQUIRED

  @R16
  Cenário: resultado pago de verificação não é rebaixado por resultado local dentro da validade
    Dado a verificação DELIVERABLE do provedor "fake" para o e-mail "contato@empresa.example" válida por 90 dias
    Quando a verificação NOT_CHECKED do provedor "local" é gravada para o e-mail "contato@empresa.example"
    Então a verificação do e-mail "contato@empresa.example" continua DELIVERABLE

  @R17 @privacidade
  Cenário: contato suprimido não entra na base
    Dado o valor "contato@empresa.example" está na lista de supressão
    Quando o contato "contato@empresa.example" é gravado como importado para a empresa "Exemplo Ltda"
    Então a gravação do contato é recusada por supressão
    E a empresa "Exemplo Ltda" tem 0 contatos

  @R17 @privacidade
  Cenário: suprimir apaga o contato armazenado e guarda só o hash
    Dado o contato "contato@empresa.example" importado para a empresa "Exemplo Ltda"
    Quando o valor "contato@empresa.example" é suprimido por OPPOSITION
    Então a empresa "Exemplo Ltda" tem 0 contatos
    E a lista de supressão tem 1 registro
    E nenhuma coluna da lista de supressão contém "contato@empresa.example"

  # novo 2026-12-21 ADR-0007
  @R17 @privacidade
  Cenário: suprimir o segundo valor funde as evidências que ficaram com o mesmo trecho
    Dado o domínio "empresa.example" confirmado para a empresa "Exemplo Ltda"
    E a evidência de trecho "Fale com vendas@empresa.example" do contato "vendas@empresa.example" está ligada ao vínculo da empresa "Exemplo Ltda" com "empresa.example"
    E a evidência de trecho "Fale com compras@empresa.example" do contato "compras@empresa.example" está ligada ao vínculo da empresa "Exemplo Ltda" com "empresa.example"
    Quando o valor "vendas@empresa.example" é suprimido por OPPOSITION
    E o valor "compras@empresa.example" é suprimido por OPPOSITION
    Então o número de evidências do domínio "empresa.example" é 1
    E o número de evidências ligadas ao vínculo da empresa "Exemplo Ltda" com "empresa.example" é 1
    E nenhuma evidência do domínio "empresa.example" contém "compras@empresa.example"

  # novo 2026-12-21 ADR-0005
  @R16
  Cenário: contato do cadastro da Receita é gravado como contato da empresa com origem REGISTRY
    Quando o contato "fiscal@empresa.example" é gravado como do cadastro para a empresa "Exemplo Ltda"
    E o contato "+552130000000" é gravado como do cadastro para a empresa "Exemplo Ltda"
    Então a empresa "Exemplo Ltda" tem 2 contatos
    E a origem do contato "fiscal@empresa.example" da empresa "Exemplo Ltda" é REGISTRY
    E a origem do contato "+552130000000" da empresa "Exemplo Ltda" é REGISTRY

  # novo 2026-12-21 ADR-0005
  @R16
  Cenário: o mesmo valor importado e vindo do cadastro é um contato só e mantém a primeira origem
    Dado o contato "contato@empresa.example" importado para a empresa "Exemplo Ltda"
    Quando o contato "contato@empresa.example" é gravado como do cadastro para a empresa "Exemplo Ltda"
    Então a empresa "Exemplo Ltda" tem 1 contatos
    E a origem do contato "contato@empresa.example" da empresa "Exemplo Ltda" é IMPORT

  # novo 2026-12-21 ADR-0005
  @R17 @privacidade
  Cenário: a supressão vale também para contato do cadastro da Receita
    Dado o valor "fiscal@empresa.example" está na lista de supressão
    Quando o contato "fiscal@empresa.example" é gravado como do cadastro para a empresa "Exemplo Ltda"
    Então a gravação do contato é recusada por supressão
    E a empresa "Exemplo Ltda" tem 0 contatos

  # novo 2026-12-21 ADR-0005
  @R16
  Esquema do Cenário: marcações de pessoa física e de desofuscação são gravadas e combinadas na regravação
    Dado o domínio "empresa.example" cadastrado
    E o contato "maria.silva@empresa.example" publicado no domínio "empresa.example" com pessoa física <pf1> e desofuscado <des1>
    Quando o contato "maria.silva@empresa.example" é publicado de novo no domínio "empresa.example" com pessoa física <pf2> e desofuscado <des2>
    Então o domínio "empresa.example" tem 1 contatos
    E o contato "maria.silva@empresa.example" do domínio "empresa.example" está com pessoa física <pf> e desofuscado <des>

    Exemplos:
      | pf1 | des1 | pf2 | des2 | pf  | des |
      | sim | sim  | sim | sim  | sim | sim |
      | sim | sim  | não | não  | sim | não |
      | não | não  | sim | sim  | sim | não |
      | não | não  | não | não  | não | não |

  @R18 @custo
  Cenário: reserva de orçamento é atômica sob concorrência
    Dado um job em execução confirmado no banco com orçamento de "0.010000" dólares
    Quando 5 reservas de "0.005000" dólares são tentadas ao mesmo tempo
    Então exatamente 2 reservas são aceitas
    E o valor reservado do job é "0.010000"

  @R18 @custo
  Cenário: liquidar a reserva move o valor de reservado para gasto
    Dado um job com orçamento de "1.000000" dólares
    E o job está RUNNING
    E uma reserva aceita de "0.005000" dólares
    Quando a reserva é liquidada com custo real de "0.004000" dólares
    Então o valor reservado do job é "0.000000"
    E o valor gasto do job é "0.004000"

  @R18 @custo
  Esquema do Cenário: job que não está em execução não reserva orçamento
    Dado um job com orçamento de "1.000000" dólares
    E o job está <status>
    Quando uma reserva de "0.005000" dólares é tentada
    Então a reserva é recusada
    E o valor reservado do job é "0.000000"

    Exemplos:
      | status        |
      | QUEUED        |
      | PAUSED_BUDGET |
      | CANCELLED     |

  @R18 @custo
  Cenário: reserva órfã é liquidada pelo estimado na partida do worker
    Dado um job com orçamento de "1.000000" dólares
    E o job está RUNNING
    E uma cobrança de "0.005000" dólares que ficou sem liquidar
    Quando as reservas órfãs são liquidadas
    Então o valor reservado do job é "0.000000"
    E o valor gasto do job é "0.005000"
    E o registro de uso da cobrança tem custo real de "0.005000" dólares
    E existe 1 registro de uso para o job

  @R19
  Cenário: dois workers não reservam o mesmo item
    Dado um job em execução confirmado no banco com 10 itens REGISTRY pendentes
    Quando dois workers reservam até 10 itens cada ao mesmo tempo
    Então os dois workers juntos reservaram 10 itens distintos
    E nenhum item foi reservado pelos dois

  @R19
  Cenário: item de worker morto volta para a fila quando a posse vence
    Dado um job com as opções pagas desligadas
    E o job está RUNNING
    E o item REGISTRY da empresa "Exemplo Ltda" foi reservado com posse de 300 segundos
    E passam 301 segundos
    Quando um worker reserva até 10 itens
    Então o item REGISTRY da empresa "Exemplo Ltda" foi reservado de novo
    E o item REGISTRY da empresa "Exemplo Ltda" tem 2 tentativas

  @R19
  Cenário: item dentro do prazo de posse não é reservado por outro worker
    Dado um job com as opções pagas desligadas
    E o job está RUNNING
    E o item REGISTRY da empresa "Exemplo Ltda" foi reservado com posse de 300 segundos
    E passam 299 segundos
    Quando um worker reserva até 10 itens
    Então nenhum item foi reservado

  @R19
  Cenário: item com tentativas esgotadas e posse vencida não volta para a fila
    Dado um job com as opções pagas desligadas
    E o job está RUNNING
    E o item REGISTRY da empresa "Exemplo Ltda" já foi reservado 3 vezes e a posse venceu
    Quando um worker reserva até 10 itens
    Então nenhum item foi reservado

  @R19
  Cenário: item com tentativas esgotadas e posse vencida é encerrado como falha
    Dado um job com as opções pagas desligadas
    E o job está RUNNING
    E o item REGISTRY da empresa "Exemplo Ltda" já foi reservado 3 vezes e a posse venceu
    Quando as posses esgotadas são encerradas
    Então o item REGISTRY da empresa "Exemplo Ltda" fica FAILED
    E o item REGISTRY da empresa "Exemplo Ltda" tem o erro "WORKER_MAX_ATTEMPTS_EXCEEDED"

  @R19 @custo
  Cenário: etapa paga de job pausado não é reservada
    Dado um job com busca, IA e verificação de e-mail ligadas
    E o job está PAUSED_BUDGET
    E o item DOMAIN_PAID da empresa "Exemplo Ltda" está pendente
    E o item VALIDATE_FREE da empresa "Exemplo Ltda" está pendente
    Quando um worker reserva até 10 itens
    Então o worker reservou 1 item
    E o item VALIDATE_FREE da empresa "Exemplo Ltda" fica RUNNING
    E o item DOMAIN_PAID da empresa "Exemplo Ltda" fica PENDING

  @R29
  Cenário: concluir um item cria a etapa seguinte e soma os contadores de uma vez
    Dado um job com as opções pagas desligadas
    E o job está RUNNING
    E o item REGISTRY da empresa "Exemplo Ltda" foi reservado com posse de 300 segundos
    Quando o item reservado é concluído como DONE propondo DOMAIN_FREE e somando 1 em "registry.active"
    Então a conclusão é aceita
    E o item REGISTRY da empresa "Exemplo Ltda" fica DONE
    E o item DOMAIN_FREE da empresa "Exemplo Ltda" fica PENDING
    E o contador "registry.active" do job vale 1

  @R29
  Cenário: quem perdeu a posse não grava o desfecho
    Dado um job com as opções pagas desligadas
    E o job está RUNNING
    E o item REGISTRY da empresa "Exemplo Ltda" foi reservado com posse de 300 segundos
    E passam 301 segundos
    E outro worker reservou o item de novo
    Quando o primeiro worker conclui o item como DONE propondo DOMAIN_FREE e somando 1 em "registry.active"
    Então a conclusão é recusada
    E o item REGISTRY da empresa "Exemplo Ltda" fica RUNNING
    E a empresa "Exemplo Ltda" não tem item DOMAIN_FREE
    E o contador "registry.active" do job vale 0

  @R29 @custo
  Cenário: em job pausado a etapa paga seguinte nasce estacionada
    Dado um job com busca, IA e verificação de e-mail ligadas
    E o job está PAUSED_BUDGET
    E o item DOMAIN_FREE da empresa "Exemplo Ltda" foi reservado com posse de 300 segundos
    Quando o item reservado é concluído como DONE propondo DOMAIN_PAID e somando 1 em "domain.free_exhausted"
    Então a conclusão é aceita
    E o item DOMAIN_PAID da empresa "Exemplo Ltda" fica WAITING_BUDGET

  @R29
  Cenário: em job cancelado a etapa seguinte não nasce
    Dado um job com as opções pagas desligadas
    E o job está RUNNING
    E o item REGISTRY da empresa "Exemplo Ltda" foi reservado com posse de 300 segundos
    E o job está CANCELLED
    Quando o item reservado é concluído como DONE propondo DOMAIN_FREE e somando 1 em "registry.active"
    Então a conclusão é aceita
    E o item REGISTRY da empresa "Exemplo Ltda" fica DONE
    E a empresa "Exemplo Ltda" não tem item DOMAIN_FREE

  # novo 2026-12-21
  @R33 @custo
  Esquema do Cenário: item devolvido à fila segue o estado do job
    Dado um job com busca, IA e verificação de e-mail ligadas
    E o job está RUNNING
    E o item <etapa> da empresa "Exemplo Ltda" foi reservado com posse de 300 segundos
    E o job está <job>
    Quando o item reservado é devolvido à fila com o erro "PROVIDER_TEMPORARY"
    Então a devolução é aceita
    E o item <etapa> da empresa "Exemplo Ltda" fica <item>
    E a empresa "Exemplo Ltda" não tem item CONTACTS

    Exemplos:
      | etapa         | job           | item           |
      | DOMAIN_PAID   | RUNNING       | PENDING        |
      | DOMAIN_PAID   | PAUSED_BUDGET | WAITING_BUDGET |
      | VALIDATE_FREE | PAUSED_BUDGET | PENDING        |
      | DOMAIN_PAID   | CANCELLED     | CANCELLED      |
      | VALIDATE_FREE | CANCELLED     | CANCELLED      |

  # novo 2026-12-21
  @R33 @custo
  Esquema do Cenário: estacionar os itens pagos alcança o item em execução só depois que a posse vence
    Dado um job com busca, IA e verificação de e-mail ligadas
    E o job está RUNNING
    E o item DOMAIN_PAID da empresa "Exemplo Ltda" foi reservado com posse de 300 segundos
    E o job está PAUSED_BUDGET
    E passam <segundos> segundos
    Quando os itens pagos do job são estacionados
    Então o item DOMAIN_PAID da empresa "Exemplo Ltda" fica <item>

    Exemplos:
      | segundos | item           |
      | 299      | RUNNING        |
      | 301      | WAITING_BUDGET |

  # novo 2026-12-21
  @R30 @R33
  Esquema do Cenário: cancelar os itens abertos alcança o item em execução só depois que a posse vence
    Dado um job com as opções pagas desligadas
    E o job está RUNNING
    E o item REGISTRY da empresa "Exemplo Ltda" foi reservado com posse de 300 segundos
    E o job está CANCELLED
    E passam <segundos> segundos
    Quando os itens abertos do job são cancelados
    Então o item REGISTRY da empresa "Exemplo Ltda" fica <item>

    Exemplos:
      | segundos | item      |
      | 299      | RUNNING   |
      | 301      | CANCELLED |

  # novo 2026-12-21
  @R33
  Cenário: a varredura não toca em item com a posse vencida de job em execução
    Dado um job com as opções pagas desligadas
    E o job está RUNNING
    E o item REGISTRY da empresa "Exemplo Ltda" foi reservado com posse de 300 segundos
    E passam 301 segundos
    Quando a varredura de itens presos roda
    Então o item REGISTRY da empresa "Exemplo Ltda" fica RUNNING

  # novo 2026-12-21
  @R33
  Cenário: a varredura cancela o item preso de job cancelado
    Dado um job com as opções pagas desligadas
    E o job está RUNNING
    E o item REGISTRY da empresa "Exemplo Ltda" foi reservado com posse de 300 segundos
    E o job está CANCELLED
    E passam 301 segundos
    Quando a varredura de itens presos roda
    Então o item REGISTRY da empresa "Exemplo Ltda" fica CANCELLED

  @R20
  Cenário: a mesma chave de idempotência devolve o mesmo job
    Dado um job criado com a chave de idempotência "chave-1"
    Quando outro job é criado com a chave de idempotência "chave-1"
    Então existe 1 job no banco
    E a criação devolve o job original

  @R31
  Cenário: o mesmo arquivo do mesmo tipo tem uma única importação
    Dado uma importação COMPANIES criada para um arquivo
    Quando outra importação COMPANIES é criada para o mesmo arquivo
    Então existe 1 importação para esse arquivo
    E a criação devolve a importação original

  @R31
  Cenário: o mesmo arquivo com outro tipo é outra importação
    Dado uma importação COMPANIES criada para um arquivo
    Quando outra importação REVIEW_DECISIONS é criada para o mesmo arquivo
    Então existem 2 importações para esse arquivo

  @R17 @privacidade
  Cenário: suprimir de novo limpa o que reapareceu sem duplicar o registro
    Dado o valor "contato@empresa.example" está na lista de supressão
    Quando o valor "contato@empresa.example" é suprimido por BLOCK
    Então a lista de supressão tem 1 registro
    E o motivo registrado para o valor suprimido é OPPOSITION
```

Notas dos cenários acrescentados em 2026-12-21: "o job está {status}" grava o status direto com `set_job_status` sem `expected` (é preparação de cenário, não transição do worker). "já foi reservado 3 vezes e a posse venceu" repete reserva e avanço do relógio até `attempt_count = 3` (`JOB_ITEM_MAX_ATTEMPTS`). "uma cobrança … que ficou sem liquidar" faz `reserve_budget` + `record_usage` e não liquida. "o primeiro worker" é o `ClaimedItem` da primeira reserva (token antigo). Os dois steps de conclusão ("o item reservado é concluído como …" e "o primeiro worker conclui o item como …") são definidos com `parsers.re`, para os nomes de enum não engolirem o resto da frase.

Notas dos cenários da rodada "verificação" (`# novo 2026-12-21`). Steps novos, todos em `tests/acceptance/f0/test_repositorios.py`:

| Texto do step | Efeito |
|---|---|
| Dado `a evidência {kind} foi anexada ao vínculo da empresa "{nome}" com "{fqdn}"` | `add_evidence(EvidenceCreate(domain_id=…, company_id=…, source_type=PAGE_TEXT, kind=EvidenceKind[kind], source_url=f"https://{fqdn}/", excerpt="trecho de teste", captured_at=clock.now()), now=clock.now())` (ADR-0007: `now` obrigatório) + `attach_evidence(<id do vínculo WEBSITE>, [id])` |
| Quando `o item reservado é devolvido à fila com o erro "{codigo}"` | `schedule_retry(<ClaimedItem guardado>, next_retry_at=clock.now() + 60 s, error_code=codigo, now=clock.now())`; guarda o retorno |
| Então `a devolução é aceita` | o retorno foi `True` |
| Quando `os itens pagos do job são estacionados` | `park_paid_items(session, ctx.job_id, now=clock.now())` |
| Quando `os itens abertos do job são cancelados` | `cancel_open_items(session, ctx.job_id, now=clock.now())` |
| Quando `a varredura de itens presos roda` | `park_paid_items(session, None, now=clock.now())` e `cancel_open_items(session, None, now=clock.now())` |

- V12 (ADR-0007: a guarda é por `seq`, não por relógio): "foi CONFIRMED por LLM" grava `checked_at = clock.now()` e `evidence_seq_at_decision` = maior `seq` ligado até então; por isso o cenário "evidência anterior" anexa a evidência **antes** da decisão (a ligação tem `seq` menor ou igual e não conta), e nos cenários de evidência nova a ligação é criada **depois** da decisão (`seq` maior). O avanço do relógio (`passam 60 segundos`) deixou de ser requisito, e o último cenário de ADR-0007 o omite de propósito. O step "uma decisão … é gravada" chama só `decide_link`; o estado da empresa conferido em seguida é o que o próprio `decide_link` recalculou (R34). `FREE_EXHAUSTED` no último cenário vem de `last_search_at` nulo.
- (ADR-0007) Sete steps novos dos cinco cenários marcados `# novo 2026-12-21 ADR-0007`, todos locais em `tests/acceptance/f0/test_repositorios.py` (não entram em §9.2: só `f0` os usa):

| Texto do step | Efeito |
|---|---|
| Então `os motivos do vínculo da empresa "{nome}" com "{fqdn}" incluem "{motivo}"` | `motivo in get_link(...).reasons` |
| Quando `uma evidência do domínio "{outro}" é anexada ao vínculo da empresa "{nome}" com "{fqdn}"` | `add_evidence` no domínio `outro` (`company_id` nulo, `now=clock.now()`) + `attach_evidence(<vínculo WEBSITE>, [id])`; guarda em `ctx.extra["attach_refused"]` se houve `ValueError` |
| Então `a anexação é recusada` | `ctx.extra["attach_refused"] is True` |
| Então `o número de evidências ligadas ao vínculo da empresa "{nome}" com "{fqdn}" é {n:d}` | `COUNT(*)` em `company_domain_evidence` do vínculo |
| Dado `a evidência de trecho "{trecho}" do contato "{valor}" está ligada ao vínculo da empresa "{nome}" com "{fqdn}"` | `add_evidence` com `company_id` nulo, `source_url = https://{fqdn}/contato`, `excerpt = trecho`, mesmo `kind` nas duas chamadas, `now=clock.now()`; `upsert_contact` de origem `SITE` com essa evidência; `attach_evidence` ao vínculo |
| Então `o número de evidências do domínio "{fqdn}" é {n:d}` | `COUNT(*)` em `evidence` do domínio |
| Então `nenhuma evidência do domínio "{fqdn}" contém "{valor}"` | nenhum `excerpt` do domínio contém o valor |

- (ADR-0007, P5) O step compartilhado `o vínculo da empresa … foi {status} por {decided_by}` (§9.2) monta o estado pelo caminho que `decide_link` permite, sem mudar nenhum `.feature`; ver §9.2.
- V07: o esquema "item devolvido à fila segue o estado do job" cobre a decisão de `schedule_retry` com o job já no estado final. A corrida com o cancelamento concorrente (a trava `FOR NO KEY UPDATE` de `_lock_job_status`, §5.7) não cabe em cenário; é o teste `[db]` de §8.
- V06: os esquemas de 299/301 segundos fixam o limite `locked_until < now`. O step compartilhado "foi reservado com posse de {n:d} segundos" está em §9.2.

### 7.6 `tests/acceptance/f0/configuracao.feature`

```gherkin
# language: pt
@f0
Funcionalidade: Configuração, tarifas e isolamento de rede
  Para que nenhum ambiente gaste dinheiro ou acesse a rede por engano
  Como dono do projeto
  Quero provedores pagos desligados por padrão, tarifas fora do código e testes sem rede

  @R9 @R27 @custo
  Cenário: sem chaves o ambiente sobe com fakes
    Dado a configuração padrão do arquivo .env.example
    Quando as dependências são compostas
    Então o provedor de busca é o fake
    E o matcher é o fake
    E o verificador de e-mail é o fake

  @R9 @custo
  Esquema do Cenário: provedor real exige chave e ALLOW_PAID_PROVIDERS
    Dado a variável "<variavel>" igual a "<provedor>"
    E a variável "<chave>" igual a "<valor_da_chave>"
    E a variável "ALLOW_PAID_PROVIDERS" igual a "<permitido>"
    Quando a configuração é carregada
    Então a configuração é recusada com o erro "CONFIG_PAID_PROVIDER_NOT_ALLOWED"

    Exemplos:
      | variavel                | provedor        | chave                   | valor_da_chave | permitido |
      | SEARCH_PROVIDER         | brave           | BRAVE_API_KEY           | chave-de-teste | false     |
      | SEARCH_PROVIDER         | brave           | BRAVE_API_KEY           |                | true      |
      | LLM_PROVIDER            | openai          | OPENAI_API_KEY          | chave-de-teste | false     |
      | LLM_PROVIDER            | openai          | OPENAI_API_KEY          |                | true      |
      | EMAIL_VERIFIER_PROVIDER | millionverifier | MILLIONVERIFIER_API_KEY | chave-de-teste | false     |
      | EMAIL_VERIFIER_PROVIDER | millionverifier | MILLIONVERIFIER_API_KEY |                | true      |

  @R9
  Cenário: provedor real com chave e permissão é aceito na configuração
    Dado a variável "SEARCH_PROVIDER" igual a "brave"
    E a variável "BRAVE_API_KEY" igual a "chave-de-teste"
    E a variável "ALLOW_PAID_PROVIDERS" igual a "true"
    Quando a configuração é carregada
    Então a configuração é aceita

  @R9 @seguranca
  Esquema do Cenário: produção exige segredos preenchidos
    Dado a variável "APP_ENV" igual a "production"
    E a variável "API_KEY" igual a "<api_key>"
    E a variável "SUPPRESSION_PEPPER" igual a "<pepper>"
    E a variável "CRAWLER_USER_AGENT" igual a "LeadIntelligenceBR/0.1 (+https://empresa.example/bot)"
    Quando a configuração é carregada
    Então a configuração é recusada com o erro "CONFIG_MISSING_SECRET"

    Exemplos:
      | api_key      | pepper       |
      |              | pepper-forte |
      | chave-da-api |              |

  @R9 @seguranca
  Cenário: segredos não aparecem na representação da configuração
    Dado a variável "API_KEY" igual a "segredo-da-api"
    Quando a configuração é carregada
    Então a representação textual da configuração não contém "segredo-da-api"

  @R10 @custo
  Cenário: custo vem da tarifa vigente na data
    Dado o arquivo de tarifas "f0/tariffs_teste.toml"
    Quando o custo de 1000 unidades de "search" do provedor "brave" é calculado em "2026-12-21"
    Então o custo calculado é "5.000000"

  @R10 @custo
  Cenário: tarifa antiga vale para data antiga
    Dado o arquivo de tarifas "f0/tariffs_teste.toml"
    Quando o custo de 1000 unidades de "search" do provedor "brave" é calculado em "2026-06-30"
    Então o custo calculado é "3.000000"

  @R10 @custo
  Cenário: operação sem tarifa não pode ser cobrada
    Dado o arquivo de tarifas "f0/tariffs_teste.toml"
    Quando o custo de 1 unidades de "search" do provedor "desconhecido" é calculado em "2026-12-21"
    Então o cálculo falha com o erro "TARIFF_NOT_FOUND"

  @R25 @seguranca
  Cenário: teste não alcança a rede
    Quando um teste tenta abrir uma conexão TCP com "203.0.113.10" na porta 80
    Então a conexão é bloqueada pelo ambiente de teste

  @R25 @seguranca
  Cenário: teste não resolve nomes na rede
    Quando um teste tenta resolver o nome "empresa.example" pelo DNS do sistema
    Então a resolução é bloqueada pelo ambiente de teste

  @R24 @custo
  Cenário: fakes de provedores pagos não fabricam fatos por padrão
    Quando os fakes são consultados sem nenhuma configuração de cenário
    Então a busca fake devolve 0 resultados
    E o matcher fake devolve REVIEW_REQUIRED para todo candidato
    E o verificador fake devolve UNKNOWN
    E cada fake registrou exatamente 1 chamada
```

## 8. Testes unitários obrigatórios (TDD)

Arquivos em `tests/unit/f0/`: não tocam banco e passam sem Docker. Os dois arquivos marcados `[db]` são testes pytest comuns (sem `.feature`) que ficam em `tests/acceptance/f0/`, porque usam `db_session`. Formato: entrada → saída esperada.

**`test_normalize_cnpj.py`** (R1, R2)
- `cnpj_check_digits`: os cinco vetores de §5.1.6.
- `normalize_cnpj`: aceita com e sem máscara, com espaços nas pontas, minúsculas → maiúsculas.
- Recusas parametrizadas: 13 e 15 caracteres, letra no dígito verificador, caractere não ASCII (`Á`, dígito árabe-índico `١`), dígito verificador errado, 14 caracteres iguais (`00000000000000`, `AAAAAAAAAAAAAA` → `CNPJ_FORMAT`, pois os dois últimos não são dígitos), vazio.
- `str(CnpjError)` não contém o valor de entrada.
- `cnpj_root`, `cnpj_is_head`, `format_cnpj`: valores dos exemplos; `ValueError` com 13 caracteres.
- Propriedade (hypothesis): para qualquer base de 12 caracteres em `[0-9A-Z]` não toda igual, `normalize_cnpj(base + cnpj_check_digits(base))` devolve a própria cadeia; trocar um dígito verificador por outro sempre levanta `CNPJ_CHECK_DIGIT`.
- O gerador `tests/fixtures/cnpj.py` e `app.core.normalize` concordam em 200 CNPJs gerados (100 numéricos, 100 alfanuméricos).

**`test_normalize_domain.py`** (R3)
- Tabela dos cenários mais: `EMPRESA.COM.BR` → `empresa.com.br`; `empresa.com.br/contato` (sem esquema) → `empresa.com.br`; `a_b.example` → `None`; rótulo com 64 caracteres → `None`; `www.com.br` → `None`; `a.blogspot.com` → registrável `blogspot.com`; `HTTPS://Empresa.Example` → `empresa.example`.
- O extrator do módulo foi criado com `suffix_list_urls=()` e `cache_dir=None` (o teste roda com socket bloqueado; qualquer tentativa de rede falharia).
- (ADR-0006) `www.www.empresa.example` → `empresa.example`; `WWW.www.www.Empresa.Example` → `empresa.example`; `www.www.com.br` → `None`.
- Propriedade (ADR-0006): `normalize_fqdn` é idempotente — para toda entrada `x` cuja saída `y = normalize_fqdn(x)` não é nula, `normalize_fqdn(y) == y`. O gerador DEVE incluir entradas com zero, um e vários prefixos `www.` no início.

**`test_normalize_contact.py`** (R4, R5, R6)
- `normalize_email`: tabela dos cenários; `" Contato@Empresa.Example "` (espaços) → normalizado; `a+tag@empresa.example` mantém `+tag`; `contato [arroba] empresa.example` → `None`.
- `is_free_email_domain`: todo domínio de `config/free_email_domains.txt` → `True`; `mail.gmail.com` → `True` (pelo registrável); `empresa.example` → `False`.
- `normalize_phone_br`: tabela dos cenários; `""` → `None`.
- `strip_cpf`: tabela do cenário; texto sem CPF fica igual; CNPJ de 14 dígitos **não** é removido; dois CPFs no mesmo texto; 10 e 12 dígitos seguidos **não** são removidos; `"CPF: 123.456.789-09"` sozinho → `""`; `"EXEMPLO S/A -"` (sem CPF) fica `"EXEMPLO S/A -"` (separador só é aparado quando houve remoção); a palavra `CPF` longe de um número não é removida (`"CPF CONSULTORIA LTDA"` fica igual).
- `contains_cpf`: `True` para cada linha com CPF da tabela do cenário; `False` para texto sem CPF e para CNPJ.

**`test_hashing.py`** (R7): vetor fixo (`value_hash("contato@empresa.example", b"pepper-a")` comparado com `hmac`/`hashlib` calculado no teste); pepper vazio → `ValueError`; `sha256_hex("abc")` = `ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad`.

**`test_logging.py`** (R8)
- `mask`: tabela do cenário; `"@empresa.example"` → `"****@empresa.example"`; valor sem dígitos e sem `@` fica igual.
- `mask_text` não altera: CNPJ numérico e alfanumérico (com e sem máscara), UUID (`3f2b8c1e-5521-4999-9888-551199998888`), data ISO `2026-12-21T12:00:00+00:00`, decimal `0.005000`, porta `54321`.
- `mask_text` mascara: `21 2222-3333`, `+55 (21) 2222-3333`, `0800 123 4567`, `+5521999998888`, e-mail no meio de frase.
- `JsonFormatter`: saída é JSON de uma linha com `ts`, `level`, `logger`, `event`; campo extra aparece; com `exc_info` de `ValueError("contato@empresa.example")` a saída tem `exc_type="ValueError"` e **não** contém o e-mail; com `AppError` tem `error_code`.
- `RedactingFilter`: campo extra `email="contato@empresa.example"` sai mascarado por `mask`; dicionário aninhado é mascarado; `logger.info("x %s", "contato@empresa.example")` (argumento posicional) sai mascarado.
- `configure_logging` chamado duas vezes deixa um único handler.
- (ADR-0006) `mask_text` mascara os padrões extras: e-mail com `%40`, CPF `123 456 789 09` e `123.456.789/09`, telefone `98765-4321`, `(21) 9 8765 4321` e `021 21 2222 3333`; não altera CNPJ, UUID, data ISO nem decimal. A linha final do `JsonFormatter` não contém e-mail nem telefone mesmo vindos de um objeto formatado por `default=str`; quando a máscara quebraria o JSON, a saída é JSON válido com `"redacted": true` e só os campos fixos. `logger.info("%d", "x")` e `logger.info("a %s", 1, 2)` não levantam em `RedactingFilter` nem em `JsonFormatter`. Campo extra `Email="contato@empresa.example"` e `CPF="12345678909"` (nomes com maiúsculas) saem mascarados por `mask`.

**`test_settings.py`** (R9): valores padrão iguais aos do `.env.example`; cada violação do validador com o código certo; `llm_provider="openai"` sem `llm_model` → `CONFIG_LLM_MODEL_REQUIRED`; `pepper` devolve `DEV_PEPPER` fora de produção com pepper vazio; (ADR-0006) em `production`, com `api_key` e `crawler_user_agent` preenchidos: pepper de 31 bytes → `CONFIG_WEAK_SECRET`, de 32 bytes → aceito, de 16 caracteres `"ç"` (32 bytes em UTF-8) → aceito, vazio → `CONFIG_MISSING_SECRET` (não `CONFIG_WEAK_SECRET`), e o valor do pepper não aparece em `str(erro)`; em `development`, pepper de 5 bytes → aceito; (ADR-0006) em `production`, pepper igual a `DEV_PEPPER` → `CONFIG_WEAK_SECRET`; `api_key`/pepper só de espaços → `CONFIG_MISSING_SECRET`; `crawler_user_agent` com `\n` ou `\x00` → `CONFIG_INVALID_VALUE`; `job_default_budget_usd="NaN"` e `crawl_timeout_seconds=inf` → erro de validação; `str` do `ValidationError` não contém o valor recebido (`hide_input_in_errors`); `get_settings()` com ambiente inválido levanta `ConfigError` cuja mensagem tem só códigos `CONFIG_*` (sem o valor do segredo), e erro sem código vira `CONFIG_INVALID_VALUE`; `repr` não mostra segredo; `max_company_concurrency=0` → erro de validação; o teste lê `.env.example` e confere que **toda** variável do arquivo é um campo de `Settings` e vice-versa.

**`test_tariffs.py`** (R10): vigência inclusiva nas duas pontas; antes da primeira vigência → `TariffNotFoundError`; `cost` arredonda em 6 casas; `units` negativo → `ValueError`; `usd_per_unit` numérico (não string), `version = 2`, vigências sobrepostas, `valid_to < valid_from`, `operation` desconhecida → `CONFIG_TARIFFS_INVALID`; (ADR-0006) provedor diferente de `fake` com `usd_per_unit = "0"` → `CONFIG_TARIFFS_INVALID`, e `fake` com zero é aceito; `unit_cost`/`cost` com `on=datetime(...)` → `TypeError`; `config/tariffs.toml` do repositório carrega e tem tarifa para `fake` nas três operações.

**`test_clock.py`** (R11): `SystemClock.now()` tem `tzinfo=UTC`; `FrozenClock` sem fuso → `ValueError`; `advance(60)` e `advance(timedelta(minutes=1))` equivalem; `advance` negativo → `ValueError`; `await sleep(5)` avança 5 s, registra em `slept` e volta imediatamente; `FrozenClock.monotonic()` começa em `0.0`, soma `advance` e `sleep`, e **não** muda com `set`; `SystemClock.monotonic()` não decresce entre duas chamadas; (ADR-0006) `FrozenClock` com início em fuso `-03:00` devolve `now()` com `tzinfo=UTC` no mesmo instante, e `set` também normaliza; `await sleep(-1)` → `ValueError` e `slept` continua vazio.

**`test_counters.py`** (R28): toda chave de `COUNTER_KEYS` casa com `COUNTER_KEY_PATTERN`; as famílias estão expandidas (`domain.confirmed.search`, `contacts.department.unknown`, `email.status.catch_all`, `phone.status.format_valid` existem); `validate_counters` aceita mapa vazio e chaves do catálogo; recusa chave fora do catálogo (`registry_active`, `t6.email.DELIVERABLE`, `items.REGISTRY.DONE`, e as duas retiradas pelo ADR-0005: `contacts.personal_discarded`, `contacts.obfuscated_skipped`); aceita `contacts.personal`, `contacts.deobfuscated`, `registry.contacts_email` e `registry.contacts_phone`; recusa valor negativo e valor `True`; `StepResult(counters={"x.y": 1})` levanta `ValidationError`.

**`test_fetching.py`** (R21): tabela completa de `is_retryable` (os 9 `FetchStatus`; `HTTP_ERROR` com 404, 429, 500, 503 e sem `http_status`).

**`test_errors.py`** (R12): `retryable` e `error_code` de cada classe; `PermanentError("x", error_code="DOMAIN_X").code == "DOMAIN_X"` sem mudar a classe; `retry_after_seconds` guardado; `BudgetExceededError` não é `RetryableError` nem `PermanentError`; `ProviderTimeoutError` é `ProviderTemporaryError` e retentável.

**`test_enums.py`** (R13): para todo `StrEnum` de `app.domain.enums`, `membro.name == membro.value`; `Step` tem os seis membros na ordem de `STEP_ORDER`; `Department` tem os 12 códigos do README §6.6; `JobStatus` os 7 do README §11; `EmailCheckStatus` os 8 e `PhoneCheckStatus` os 3 do README §6.7 e §6.8.

**`test_models.py`** (R21): `MatchResult` recusa campo extra e `confidence` fora de 0..1; o JSON de exemplo do README §7 valida como `MatchResult`; `Evidence` recusa `excerpt` com 301 caracteres; modelos são imutáveis; `StepContext.attempt=0` é recusado; `JobOptions()` tem as três opções em `False`; `ContactClassification` recusa o campo `looks_personal` (campo extra); `ExtractedContact` aceita `page_kind=None` e os campos `structured_hint` e `site_registrable_domain`, e tem `looks_personal` e `deobfuscated` com padrão `False` (ADR-0005); `ContactScoreInput` exige os 11 campos obrigatórios, aceita `origin=ContactOrigin.REGISTRY`, tem `looks_personal` e `deobfuscated` com padrão `False` (ADR-0005) e recusa `department_confidence=1.5`; `FetchedPage().needs_js` é `False` por padrão; `ReviewRowOutcome` recusa `result="outro"`.

**`test_pipeline.py`** (R22): tabela completa `resolve_next_step` (7 valores de `proposed` × 8 combinações de opções) e `step_allowed`; `DEFAULT_NEXT` cobre todos os `Step`.

**`test_usage.py`**: `report_usage` sem cobrança ativa não levanta; com `current_charge` definido, preenche e marca `reported`; duas tarefas asyncio concorrentes não enxergam a cobrança uma da outra. **(ADR-0006)** `report(units=0)` e depois `report(units=1)` → `actual_units == 1`; `report(units=2)` duas vezes → `4`; `report(actual_cost_usd=Decimal("0.001"))` duas vezes → `Decimal("0.002")`; `report(metadata={"http_status": 503})` e depois `report(metadata={"http_status": 200, "model": "m"})` → `{"http_status": 200, "model": "m"}`; `report()` sem argumentos só marca `reported` (`actual_units` continua `None`); `units=-1`, `actual_cost_usd` igual a `Decimal("-0.01")`, `Decimal("NaN")` e `Decimal("Infinity")` → `ValueError`, e o `Charge` fica como estava; `metadata={"query": "x"}` (chave desconhecida), `{"reason": "a" * 65}`, `{"credits": 1.5}` (float), `{"credits": Decimal("NaN")}` → `ValueError`, e `"a" * 65` não aparece em `str(erro)`; `{"reason": "a" * 64}` e `{"credits": Decimal("1.5")}` são aceitos; com `settled = True`, `report(units=1)` → `RuntimeError`, `actual_units` não muda e `str(erro)` não contém dígito.

**`test_fakes.py`** (R24): para cada fake, o comportamento sem configuração e com configuração da tabela de §5.8; registro de chamadas em ordem; `fail_next` levanta uma vez só; `reset` limpa. `FakeBudgetGate`: saída normal liquida; exceção sem `report` libera; exceção com `report` liquida; `limit_usd` recusa com `BudgetExceededError` **antes** de o corpo rodar; custo zero nunca é recusado; `report_usage` dentro do bloco chega ao `Charge`; `report_usage(units=0)` liquida com custo real `0` (não com o estimado). `FakeDnsResolver.add_host_sequence`: respostas na ordem e repetição da última. `FakeRateLimits`: `max_concurrent` registra 2 quando dois blocos da mesma chave ficam abertos juntos; `defer_provider` aparece em `deferred`. `FakeReviewApplier`: padrão `skipped`; `set_outcome("rejected")` sem `reason` → `ValueError`; totais do relatório batem. `FakePageFetcher.add_html(needs_js=True)` devolve `needs_js=True`. Conformidade de tipo: ao fim de `app/providers/fakes.py`, um bloco `if TYPE_CHECKING:` atribui uma instância de cada fake a uma variável anotada com o protocolo (`_search: SearchProvider = FakeSearchProvider()` etc.), para o `mypy` acusar qualquer divergência de assinatura.

**`test_wiring.py`** (R27): `build_deps(Settings(_env_file=None))` devolve fakes nos três provedores pagos e não abre conexão; `build_handlers` tem as seis chaves e `handler.step == chave`; com um handler de `step` trocado → `CONFIG_HANDLER_MISMATCH`.

**`test_stubs.py`** (R23): cada stub `N` levanta `NotImplementedError` com o prefixo da trilha; cada `build_handler` stub devolve `DONE` com `DEFAULT_NEXT`; todo caminho fixo de §5.9 é importável e o símbolo tem a assinatura da tabela (`inspect.signature`).

**`test_cli.py`**: sem argumentos → código 2; `import-companies --file inexistente` → 2; com stub → código 1 e `not implemented` em `stderr`; `registry load --snapshot 2026-13` → 2.

**`tests/acceptance/f0/test_repositories_extra.py`** `[db]` (R16 a R20, R26; complementa os cenários): `bulk_upsert_companies` com 1.001 linhas → `ValueError`; `set_domain_state` não sai de `CONFIRMED` sem `force`; `mark_shared` rebaixa vínculo `CONFIRMED` por `RULE`, preserva o de `HUMAN` e devolve as empresas; `add_evidence` deduplica; `upsert_contact` com dono inconsistente → `ValueError`; classificação melhor substitui `UNKNOWN`, pior não substitui; `upsert_contact_check` expirado é sobrescrito por `local`; `increment_counters` soma em chave nova e existente; `set_job_status` com `expected` errado devolve `False`; `complete_item` em item não `RUNNING` devolve `False`; `claim_items` ordena por prioridade (item `VALIDATE_FREE` antes de `REGISTRY`) e ignora job `QUEUED`/`CANCELLED`; `park_paid_items` só toca etapas pagas; `registry` com snapshot mais antigo não sobrescreve. Acrescentados em 2026-12-21 (R17, R18, R19, R29, R31): `claim_items(job_id=…)` só entrega itens daquele job; `claim_items(allow_paid=False)` não entrega etapa paga de job `RUNNING`; itens de mesma prioridade saem na ordem de `enqueue_items` (`seq`); `schedule_retry(refund_attempt=True)` devolve a tentativa; `extend_lease` devolve token novo e o antigo deixa de valer; `mark_waiting_budget` grava `BUDGET_EXCEEDED`; `mark_job_finished` só age em `PAUSED_BUDGET` e uma vez; `list_companies_for_seeding` devolve a matriz antes das filiais e continua do cursor sem repetir nem pular; `increment_counters` com chave fora do catálogo → `ValueError`; `record_usage` com `operation="verify_email"` → `ValueError`; `reopen_import` zera contagens e relatório; `finish_import` aceita `line = 0` e recusa chave extra; `add_suppression` apaga a evidência que só aquele contato usava e **redige** (`[suprimido]`) a que ainda é usada por outro contato ou por um vínculo, para e-mail e para telefone escrito com máscara; `list_contacts_for_validation` traz os da empresa e os de domínio `CONFIRMED`, e não os de domínio `CANDIDATE`; `cancel_job` em job `RUNNING` cancela os itens `PENDING` e devolve `True`. Acrescentados na rodada "verificação" (R26, R30, R32, R33, R34): `cancel_job` em job já `CANCELLED` devolve `False` e não muda nada; `park_paid_items(job_id)` não toca etapa gratuita `RUNNING` com posse vencida nem item `DONE`/`FAILED`, zera `next_retry_at` e preserva `error_code` e `attempt_count`; `park_paid_items(None)` não toca itens de job `RUNNING` nem `CANCELLED`; `cancel_open_items(None)` não toca itens de job `RUNNING` nem `PAUSED_BUDGET`; as duas são idempotentes (segunda chamada devolve 0); `schedule_retry(refund_attempt=True)` devolve a tentativa também quando o item termina `CANCELLED` ou `WAITING_BUDGET`, e soma `counters` nas três saídas; `schedule_retry` com posse perdida devolve `False` em job cancelado; **corrida de V07** (com `committed_session_factory`): a transação A faz `set_job_status(CANCELLED)` e não confirma; a transação B chama `schedule_retry` e fica bloqueada (`asyncio.wait_for(..., 0.5)` estoura); A confirma; B termina com `True` e o item fica `CANCELLED` (nunca `PENDING`); o mesmo com `complete_item` propondo etapa seguinte: nenhum item novo nasce; `decide_link` com evidência anexada a **outro** vínculo da mesma empresa não conta como nova; `decide_link` por `HUMAN` rebaixa vínculo `CONFIRMED` por `LLM` sem evidência (a guarda é só para `RULE`) e a empresa sai de `CONFIRMED`; empresa com dois vínculos `CONFIRMED` que perde um continua `CONFIRMED`; `recompute_company_domain_state(force=True)` sem vínculo confirmado nem em revisão grava `FREE_EXHAUSTED` com `last_search_at` nulo e `NOT_FOUND` com ele preenchido, e sem `force` mantém o estado; `run_until_idle` com job `RUNNING` cujo único item aberto é `PENDING` com `next_retry_at` no futuro não conclui o job. Acrescentados na rodada "ADR-0005" (R16, R17): `upsert_contact` com `origin=REGISTRY` e `domain_id` (sem `company_id`) → `ValueError`; com `origin=REGISTRY` e `company_id` grava `looks_personal = false`, `deobfuscated = false`, `department = UNKNOWN` e `evidence_id` nulo; `add_suppression` apaga contato de origem `REGISTRY` como os demais; `list_contacts_for_validation` traz o contato `REGISTRY` da empresa; contato `SITE` gravado com `looks_personal=True` mantém a marcação depois de regravado com `False`.

**(ADR-0007) Acrescentados ao mesmo arquivo, `test_repositories_extra.py` `[db]`** (R17, R26, R34). São as sondas da revisão adversarial com a asserção invertida; os de corrida usam `committed_session_factory`, como a corrida de V07. Ajuste nos casos anteriores: toda chamada a `add_evidence` passa `now=`, e todo caso que precisava de vínculo decidido por `LLM` o monta pelo caminho permitido (`propose_link`, `decide_link` `REVIEW_REQUIRED` por `RULE`, depois `decide_link` por `LLM`).

- **D1, domínio compartilhado.** Vínculo `REVIEW_REQUIRED` por `RULE` em domínio marcado com `mark_shared`: `decide_link(CONFIRMED)` por `RULE` → `False`; por `LLM` → `False`; por `HUMAN` → `True` e o vínculo fica `CONFIRMED`. No mesmo domínio, `decide_link(REJECTED)` por `RULE` → `True`.
- **D1 e D3, corridas.** (a) Empresa com dois vínculos `CONFIRMED`; a transação A rejeita um por `RULE` e não confirma; B, ao rejeitar o outro, fica bloqueada (`asyncio.wait_for(..., 0.5)` estoura); A confirma; B termina com `True`; resultado: os dois `REJECTED` e a empresa **fora** de `CONFIRMED` (`FREE_EXHAUSTED`). (b) Empresa com um vínculo `CONFIRMED`; B confirma um segundo vínculo e recalcula, sem confirmar a transação; A, ao rejeitar o primeiro, fica bloqueada; B confirma; A termina; resultado: um `CONFIRMED`, um `REJECTED` e a empresa `CONFIRMED`. (c) A faz `decide_link(CONFIRMED)` por `RULE` e não confirma; B chama `mark_shared` e fica bloqueada; A confirma; B termina devolvendo a empresa de A; resultado: vínculo `REVIEW_REQUIRED` com `DOMAIN_SHARED`, `is_shared` verdadeiro, empresa fora de `CONFIRMED`.
- **D2, o LLM não cria nem sai da zona cinzenta.** `decide_link` por `LLM` em vínculo inexistente → `False` e `get_link` continua devolvendo `None` (com `source=INFORMED` também); em vínculo `CANDIDATE` → `False` e o vínculo continua `CANDIDATE` com `decided_by` nulo; em vínculo `CONFIRMED` por `RULE` e em `REJECTED` por `RULE` → `False`; em `REVIEW_REQUIRED` por `RULE` sem `DOMAIN_SHARED` → `True`; depois disso, nova decisão por `LLM` (condição b) → `True`. Vínculo `CONFIRMED` por `RULE`, depois `mark_shared`: `decide_link(REJECTED)` por `LLM` → `False`, e `decide_link(CONFIRMED)` por `LLM` → `False`.
- **D2, motivos.** `mark_shared` em vínculo com `reasons == ["R1"]` → `["R1", "DOMAIN_SHARED"]`, e `decided_by` e `checked_at` não mudam. Depois, `decide_link(REJECTED)` por `RULE` com `reasons=("R2",)` → `reasons == ["R2", "DOMAIN_SHARED"]`; com `reasons=("DOMAIN_SHARED", "R2")` → gravadas como vieram, sem repetir. Em domínio não compartilhado, `decide_link` substitui as `reasons` por inteiro.
- **D4.** `attach_evidence` com evidência de outro domínio → `ValueError`; com evidência do mesmo domínio e `company_id` de outra empresa → `ValueError`; com `company_id` nulo e mesmo domínio → aceita; lista com uma evidência válida e uma inválida → `ValueError` e **nenhuma** ligação criada; `id` de vínculo inexistente → `ValueError`; em todos, `str(erro)` não contém nenhum dos `id` nem o trecho.
- **D5.** `evidence_seq_at_decision` é nulo no vínculo `CANDIDATE`, `0` depois de decisão sem evidência ligada e igual ao maior `seq` depois de decisão com evidência ligada. Vínculo `CONFIRMED` por `LLM`: evidência ligada **antes** da decisão do LLM, com `captured_at` posterior ao `now` passado a `decide_link` → rebaixamento por `RULE` devolve `False` (a data não conta); evidência ligada **depois**, com `captured_at` anterior ao `checked_at` → devolve `True` (a ordem conta). Religar a mesma evidência não abre a guarda. Depois de `RULE` rebaixar e o `LLM` reconfirmar, a mesma evidência não conta mais (`False`). `add_evidence` com `captured_at = now + 1 s` → `ValueError`; com `captured_at == now` → aceita.
- **D6.** `add_evidence` com `"\x00"` no trecho → `ValueError`, e o mesmo com `"\x00"` na URL; (P7) o mesmo com `"\x1f"` no trecho e na URL; `str(erro)` não contém o trecho nem a URL. `add_evidence` com `domain_id` inexistente levanta o erro de integridade do banco e `str(erro)` **não** contém o trecho (efeito de `hide_parameters=True`).
- **D7 (formato por autor, ADR-0007 P1).** Por `RULE` e por `LLM`: `reasons` de 11 itens → `ValueError`; com 10 → aceito; item `"a"`, `"manual_review"`, `"A B"`, `"A:B"` (sufixo em maiúscula), `"1A"`, `"_A"`, `""`, `"A" * 41`, `"A:"` e um texto com e-mail → `ValueError`, sem o item em `str(erro)` e sem gravar nada; `"A" * 40`, `"R1"`, `"BLOCKLISTED:news"` e `"A:" + "b" * 40` → aceitos. Por `HUMAN`: 11 itens → `ValueError`; item de 500 caracteres → aceito; de 501, vazio ou com `\n`, `\t`, `\x00` ou `\x1f` → `ValueError`; `"manual_review"` e `"manual_note: texto livre com espaço"` → aceitos; a mensagem do erro nunca traz o item.
- **D8.** Duas evidências do mesmo domínio e da mesma empresa, com (`source_url="https://a.example/x|y"`, `excerpt="z"`) e (`source_url="https://a.example/x"`, `excerpt="y|z"`) → dois `id` diferentes (com o separador `|` eram a mesma). O `content_hash` gravado é igual a `sha256_hex("\x1f".join([kind, source_url, excerpt]))` calculado no teste.
- **D9.** Duas evidências do mesmo domínio, mesma URL e mesmo `kind`, com trechos que só diferem pelo e-mail, cada uma usada por um contato `SITE` e ligada ao mesmo vínculo; suprimir o primeiro e-mail e depois o segundo: resta uma evidência, com `[suprimido]`; o vínculo tem uma ligação; nenhuma exceção de índice único; o segundo `SuppressionOutcome` tem `evidence_deleted == 1` e `evidence_redacted == 0`. Variante: um terceiro contato que usava a evidência fundida passa a apontar para a que ficou (`evidence_id` não nulo). (P8) A ligação que passou para a evidência existente tem o `seq` da ligação apagada: com vínculo `CONFIRMED` por `LLM` decidido depois das duas ligações, a fusão por supressão não abre a guarda (`decide_link` `REVIEW_REQUIRED` por `RULE` → `False`).
- **D10.** Job `PAUSED_BUDGET` com `finished_at` gravado por `mark_job_finished` em `T`; `set_job_status(CANCELLED, now=T + 60 s)` → `True`, status `CANCELLED` e `finished_at == T`. Job `RUNNING` sem `finished_at` → `set_job_status(COMPLETED, now=T)` grava `finished_at == T`.

**`tests/acceptance/f0/test_health.py`** `[db]`: `create_app(deps)` com `httpx.ASGITransport`: `GET /api/v1/health` → 200; `/docs` existe em `development` e devolve 404 em `production`. (Revisão final) Com `SELECT 1` que não termina, a resposta é 503 em cerca de 2 s e o log traz `health.db_error`.

**(Revisão final) Acrescentados.** `tests/unit/f0/test_redact.py` (padrões e `_fold` da supressão: formas disfarçadas, fold instável falha fechada, valor degenerado recusado, `redact_excerpt` devolve o trecho inteiro substituído); `tests/unit/f0/test_usage.py` (`validate_metadata`: caracteres e `mask_text`); `tests/unit/f0/test_cli.py` (exceção inesperada → `UNEXPECTED`, código 1, sem traceback; `LOG_LEVEL`); `tests/unit/f0/test_stubs.py`; `tests/unit/f0/test_network_isolation.py` (acima); `tests/acceptance/f0/test_repositories_extra.py` `[db]` com as sondas das três rodadas da revisão de segurança, entre elas: supressão concorrente com escritores (sem impasse, sem contato nem evidência com o valor), `upsert_contact` e `upsert_contact_check` com valor suprimido, evidência do mesmo domínio e da mesma empresa redigida, URL com o valor trocada por `about:suprimido`, fusão por colisão herdando `seq`, `add_suppression` com valor não normalizado → `ValueError`, contador acima de `2**31 - 1`, `mark_waiting_budget` em job cancelado, `claim_items` com `options` inválidas, duas transações do mesmo job sem impasse, worker que devolve item de job cancelado ou pausado, retry do desfecho em 40P01/40001, `UNEXPECTED` quando o desfecho não grava, `WORKER_INVALID_ERROR_CODE`, `CancelledError` do handler e do worker, `run_worker` que sobrevive a um ciclo com erro.

## 9. Fixtures e infraestrutura de teste

### 9.1 `tests/conftest.py`

Padrão **verificado numa sonda local** (pytest 9, pytest-asyncio 1.5, pytest-bdd 9, pytest-socket 0.8, SQLAlchemy 2.1, asyncpg, Postgres 16). Implemente exatamente assim; os nomes das fixtures são contrato para as oito trilhas.

```python
from __future__ import annotations

import asyncio
import ipaddress                                 # (ADR-0006)
import os
import socket                                    # (ADR-0006)
from collections.abc import Awaitable, Callable, Iterator
from datetime import UTC, datetime
from typing import Any, TypeVar

import pytest
from alembic import command
from alembic.config import Config
from pytest_socket import SocketBlockedError     # (ADR-0006)
from sqlalchemy import Connection, text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import (
    AsyncConnection, AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine,
)
from sqlalchemy.pool import NullPool

from app.core.clock import FrozenClock
from app.core.settings import Settings

T = TypeVar("T")
TEST_NOW = datetime(2026, 12, 21, 12, 0, 0, tzinfo=UTC)
TEST_DATABASE_URL = os.environ.get(           # o .env NÃO é lido nos testes
    "TEST_DATABASE_URL", "postgresql+asyncpg://app:localdev@localhost:54321/leads_test"
)
DB_DIRS = {"acceptance", "integration"}


def pytest_configure(config: pytest.Config) -> None:
    for i in range(1, 100):
        config.addinivalue_line("markers", f"R{i}: regra R{i} da spec")


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    host = make_url(TEST_DATABASE_URL).host or "localhost"
    for item in items:
        uses_db = "db_engine" in getattr(item, "fixturenames", ())
        # (ADR-0006) caminho relativo à raiz: o absoluto casaria com um diretório-pai chamado "acceptance"
        if uses_db or DB_DIRS.intersection(item.path.relative_to(config.rootpath).parts):
            item.add_marker(pytest.mark.db)
            item.add_marker(pytest.mark.allow_hosts([host]))


@pytest.fixture(scope="session")
def _runner() -> Iterator[asyncio.Runner]:
    with asyncio.Runner() as runner:
        yield runner


@pytest.fixture(scope="session")
def run(_runner: asyncio.Runner) -> Callable[[Awaitable[T]], T]:
    """Executa um aguardável no laço de eventos único dos testes síncronos (steps BDD e testes [db])."""
    async def _await(aw: Awaitable[T]) -> T:
        return await aw

    def _run(aw: Awaitable[T]) -> T:
        return _runner.run(_await(aw))

    return _run


def _alembic(connection: Connection, action: str, revision: str) -> None:
    cfg = Config("alembic.ini")
    cfg.attributes["connection"] = connection
    getattr(command, action)(cfg, revision)


@pytest.fixture(scope="session")
def db_engine(run: Callable[..., Any]) -> Iterator[AsyncEngine]:
    engine = create_async_engine(TEST_DATABASE_URL, poolclass=NullPool)

    async def _reset_schema() -> None:
        async with engine.begin() as conn:
            await conn.execute(text("DROP SCHEMA public CASCADE"))
            await conn.execute(text("CREATE SCHEMA public"))
            await conn.run_sync(_alembic, "upgrade", "head")

    run(_reset_schema())
    yield engine
    run(engine.dispose())


@pytest.fixture
def db_connection(db_engine: AsyncEngine, run: Callable[..., Any]) -> Iterator[AsyncConnection]:
    conn = run(db_engine.connect())
    trans = run(conn.begin())
    yield conn
    run(trans.rollback())
    run(conn.close())


@pytest.fixture
def session_factory(db_connection: AsyncConnection) -> async_sessionmaker[AsyncSession]:
    """Fábrica cujas sessões vivem dentro da transação do teste: commit vira SAVEPOINT."""
    return async_sessionmaker(
        bind=db_connection, join_transaction_mode="create_savepoint", expire_on_commit=False
    )


@pytest.fixture
def db_session(
    session_factory: async_sessionmaker[AsyncSession], run: Callable[..., Any]
) -> Iterator[AsyncSession]:
    session = session_factory()
    yield session
    run(session.close())


@pytest.fixture
def clock() -> FrozenClock:
    return FrozenClock(TEST_NOW)


@pytest.fixture
def settings() -> Settings:
    return Settings(
        _env_file=None, app_env="test", database_url=TEST_DATABASE_URL,
        api_key="test-api-key", suppression_pepper="test-pepper",
        crawler_user_agent="LeadIntelligenceBR-Test/0.1",
    )


# ---------- guarda de rede complementar (ADR-0006) ----------
def _host_allowed(host: object, allowed: set[str]) -> bool:
    """Aceita loopback, caminhos de AF_UNIX e os hosts liberados pela marca."""
    if host is None or host == "" or isinstance(host, int):
        return True
    text = host.decode() if isinstance(host, bytes) else str(host)
    if text in allowed or text == "localhost":
        return True
    try:
        return ipaddress.ip_address(text.split("%")[0]).is_loopback
    except ValueError:
        return False


def _address_host(address: object) -> object:
    """Host de um endereço de socket; endereços AF_UNIX (str/bytes) não são de rede."""
    if isinstance(address, tuple) and address:
        return address[0]
    return None


@pytest.fixture(autouse=True)
def _guard_name_resolution_and_datagrams(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> None:
    """pytest-socket 0.8.1 com `allow_hosts` só protege `connect`: fecha o resto (R25)."""
    marker = request.node.get_closest_marker("allow_hosts")
    if marker is None:
        return  # `--disable-socket` já cobre tudo
    arg = marker.args[0] if marker.args else marker.kwargs.get("allowed_hosts", [])
    allowed = {arg} if isinstance(arg, str) else set(arg)

    def check(host: object, what: str) -> None:
        if not _host_allowed(host, allowed):
            raise SocketBlockedError(f"A test tried to use {what} with a host not allowed.")

    real_getaddrinfo, real_gethostbyname = socket.getaddrinfo, socket.gethostbyname
    real_connect_ex, real_sendto, real_sendmsg = (
        socket.socket.connect_ex, socket.socket.sendto, socket.socket.sendmsg,
    )

    def getaddrinfo(host: Any, *args: Any, **kwargs: Any) -> Any:
        check(host, "socket.getaddrinfo")
        return real_getaddrinfo(host, *args, **kwargs)

    def gethostbyname(host: Any) -> Any:
        check(host, "socket.gethostbyname")
        return real_gethostbyname(host)

    def connect_ex(self: socket.socket, address: Any) -> Any:
        check(_address_host(address), "socket.connect_ex")
        return real_connect_ex(self, address)

    def sendto(self: socket.socket, data: Any, *args: Any) -> Any:
        check(_address_host(args[-1]) if args else None, "socket.sendto")
        return real_sendto(self, data, *args)

    def sendmsg(self: socket.socket, buffers: Any, *args: Any) -> Any:
        address = args[2] if len(args) > 2 else None
        check(_address_host(address), "socket.sendmsg")
        return real_sendmsg(self, buffers, *args)

    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
    monkeypatch.setattr(socket, "gethostbyname", gethostbyname)
    monkeypatch.setattr(socket.socket, "connect_ex", connect_ex)
    monkeypatch.setattr(socket.socket, "sendto", sendto)
    monkeypatch.setattr(socket.socket, "sendmsg", sendmsg)
```

**Guarda de rede complementar (ADR-0006).** No teste marcado com `allow_hosts` (todo teste de banco, pelo gancho acima), o pytest-socket 0.8.1 guarda só `socket.connect`. A fixture autouse `_guard_name_resolution_and_datagrams` fecha o resto **só nesses testes** (sem a marca ela não faz nada: o `--disable-socket` já impede a criação do socket): troca, por `monkeypatch`, `socket.getaddrinfo`, `socket.gethostbyname`, `socket.socket.connect_ex`, `socket.socket.sendto` e `socket.socket.sendmsg` por versões que conferem o host antes de chamar a original. Passa: host ausente, vazio ou inteiro; endereço que não é tupla (AF_UNIX); `localhost`; IP de loopback (IPv4 ou IPv6, com ou sem `%zona`); e os hosts da marca, comparados como **texto exato** (a fixture não interpreta CIDR). Qualquer outro host → `SocketBlockedError`, antes de qualquer pacote. O nome da fixture e os dois auxiliares são internos (prefixo `_`): nenhuma trilha os usa nem os sobrescreve.

**Estado final de `tests/conftest.py` (revisão final; fecha a pendência da rodada ADR-0006).** O código commitado difere do bloco acima nos pontos abaixo; **vale o código**, e o bloco fica como o padrão de partida.

1. **Guarda de `TEST_DATABASE_URL`.** `validate_test_database_url(url)` roda em `pytest_configure` e aborta a coleta com `pytest.UsageError` (a mensagem **nunca** cita a senha nem a URL inteira; uma URL que o SQLAlchemy não aceita vira "não é uma URL de banco válida") quando: o host não está em `ALLOWED_DB_HOSTS = {"localhost", "127.0.0.1", "::1", "postgres_test"}`; o nome do banco não termina em `_test`; ou a query tem `host=` ou `hostaddr=` (que trocariam o host por fora da checagem). Impede que um `.env` ou a variável de ambiente aponte os testes (que fazem `DROP SCHEMA public CASCADE`) para o banco de desenvolvimento ou um banco remoto.
2. **Rede.** O gancho `pytest_collection_modifyitems` **recusa** (`pytest.UsageError`, com o `nodeid`) qualquer teste que use `@pytest.mark.enable_socket`, a fixture `socket_enabled` ou `@pytest.mark.allow_hosts` escrito à mão: só o `conftest` libera o host do Postgres de teste, e só nos testes de banco (marcados por caminho `tests/acceptance`/`tests/integration` ou por uso de `db_engine`). O caminho do teste só vira marca se estiver dentro da raiz do repositório (`item.path.is_relative_to(config.rootpath)`).
3. **Guarda de rede complementar** = o gerenciador de contexto `allowed_network_hosts(hosts)`, aplicado pela fixture autouse `_guard_name_resolution_and_datagrams` (sem `monkeypatch`: atribuição direta, restaurada ao sair, para um `monkeypatch.undo()` de teste não a desfazer). Funções de módulo trocadas: `socket.getaddrinfo`, `socket.gethostbyname`, `socket.gethostbyname_ex`, `socket.gethostbyaddr`, `socket.getnameinfo`; métodos de `socket.socket`: `connect_ex`, `sendto`, `sendmsg`. Passa o mesmo conjunto de §"Guarda de rede complementar" (host ausente, vazio, inteiro, AF_UNIX, `localhost`, loopback, hosts da marca em texto exato); o resto levanta `SocketBlockedError`. Cobertura: `tests/unit/f0/test_network_isolation.py` (DNS e conexão bloqueados em teste unitário; cada função acima bloqueada com `allow_hosts`; host liberado passa; a guarda sobrevive a `monkeypatch.undo()`; coleta falha se o teste reabre a rede; URL de banco ruim aborta a coleta sem vazar a senha).
4. **`_alembic` ancorado.** `ALEMBIC_INI = Path(__file__).parent.parent / "alembic.ini"`: o caminho não depende do diretório de trabalho do pytest (o bloco acima usava `Config("alembic.ini")` relativo).
5. **`db_connection`** não faz `rollback` se a transação já foi desfeita (`conn.in_transaction()`), porque `committed_session_factory` depende de `db_connection` para desfazer a transação do teste **antes** do `TRUNCATE` (senão o `TRUNCATE` esperaria a trava dela para sempre); o `TRUNCATE` roda com `SET LOCAL lock_timeout = '10s'` para falhar em vez de travar. `migrations_engine` falha com mensagem explícita se o banco `<teste>_migrations` não existe (`CREATE DATABASE "<nome>_migrations"`).
6. **`test_schema_parity`** (`tests/acceptance/f0/test_schema_parity.py`, `[db]`): aplica `alembic upgrade head` num schema (`parity_mig`) e `Base.metadata.create_all` noutro (`parity_orm`) do banco `_migrations` e compara, sem o prefixo do schema, restrições (`c`, `u`, `p`, `f` com `pg_get_constraintdef`), índices (`pg_indexes`), colunas (tipo, tamanho, precisão, nulidade, default, identidade) e enums (rótulos na ordem); a `alembic_version` só existe do lado da migração e é ignorada. Garante que o ORM (usado pelos repositórios) e a migração `0001` descrevem o mesmo banco. Um segundo teste confere que `downgrade base` deixa só `alembic_version` em `public`.

Fixtures adicionais obrigatórias no mesmo arquivo (assinatura e comportamento):

| Fixture | Escopo | Devolve | Comportamento |
|---|---|---|---|
| `fakes` | função | `Fakes` (dataclass com `search`, `matcher`, `email_verifier`, `fetcher`, `dns`, `classifier`, `suppression`, `budget`, `rate_limits`, `review_applier`) | Um fake novo de cada tipo; `budget = FakeBudgetGate(tariffs, clock)` sem limite |
| `tariffs` | sessão | `Tariffs` | `load_tariffs()` do `config/tariffs.toml` real |
| `deps` | função | `Deps` | `settings`, `clock`, `session_factory` (transacional), `tariffs` e os fakes de `fakes` |
| `handlers` | função | `dict[Step, StepHandler]` | `build_handlers(deps)`; o teste pode trocar uma entrada por `FakeStepHandler` |
| `committed_session_factory` | função | `async_sessionmaker[AsyncSession]` | Ligada direto a `db_engine` (cada sessão é uma conexão real, `commit` de verdade). No fim: `TRUNCATE` de todas as tabelas de `Base.metadata` com `RESTART IDENTITY CASCADE`. Só para testes de concorrência |
| `migrations_engine` | função | `AsyncEngine` | Engine `NullPool` no banco `<nome do banco de teste>_migrations` (mesmo host e credenciais). Antes e depois do teste: `DROP SCHEMA public CASCADE; CREATE SCHEMA public` |
| `cnpj_factory` | função | `CnpjFactory` (§9.3) | Semente fixa `20261221` |
| `log_lines` | função | `list[str]` | Instala no logger raiz um handler com `RedactingFilter` e `JsonFormatter` que acrescenta cada linha formatada à lista; nível `DEBUG`; remove no fim |
| `make_company` | função | `Callable[..., CompanyRow]` | `make_company(name="Exemplo Ltda", cnpj=None, **campos)`: cria (uma vez por teste) uma importação `COMPANIES` e grava a empresa com `upsert_company`; sem `cnpj`, usa `cnpj_factory` |

Regras de uso (R25):

- Teste **unitário**: `async def` ou síncrono, sem fixture de banco, só fakes e funções puras. Roda sem Docker.
- Teste que usa banco (tudo em `tests/acceptance/` e `tests/integration/`): **função síncrona**; toda operação assíncrona passa por `run(...)`. Nunca misture `async def` com `db_session` (são laços de eventos diferentes).
- Dentro de `run(...)` vale tudo o que é assíncrono, inclusive `asyncio.gather` (concorrência real, usada com `committed_session_factory`).
- O código sob teste que faz `async with deps.session_factory() as s, s.begin():` funciona sem mudança: o `commit` vira `SAVEPOINT` e tudo é desfeito no fim do teste. Como todas as sessões do teste compartilham **uma** conexão, não execute duas operações de banco concorrentes com a `session_factory` transacional; para isso existe `committed_session_factory`.
- A liberação de socket para o Postgres é automática: por caminho (`tests/acceptance/`, `tests/integration/`) ou por uso de fixture de banco. Qualquer outra conexão falha com `SocketBlockedError` ou `SocketConnectBlockedError`. Nos testes com essa liberação, resolver nome ou enviar datagrama para host que não seja loopback nem o do Postgres também falha com `SocketBlockedError` (guarda complementar acima, ADR-0006).
- HTTP de adaptadores é simulado com `respx`; DNS com `FakeDnsResolver`. Nenhum teste usa chave, base real nem `sleep` real.

### 9.2 `tests/acceptance/conftest.py`: steps compartilhados

Steps em português, síncronos, reutilizáveis por todas as trilhas. As trilhas **não** redefinem estes textos; steps novos ficam em `tests/acceptance/<tn>/`. Estado do cenário: fixture `ctx` (`ScenarioState`, dataclass mutável) com `companies: dict[str, UUID]` (nome → id), `cnpjs: dict[str, str]`, `import_id: UUID | None`, `job_id: UUID | None`, `result: StepResult | None`, `error: AppError | None`, `processed: int | None`, `extra: dict[str, Any]`.

Argumentos em `MAIÚSCULAS` sem aspas são nomes de membros de enum (`{step}`, `{status}`…), lidos com `parsers.parse` e convertidos com `Enum[nome]`. `{nome}`, `{fqdn}`, `{valor}` vêm entre aspas no texto.

**Dado**

| Texto do step | Efeito |
|---|---|
| `a empresa "{nome}" com CNPJ "{cnpj}"` | `make_company(name=nome, cnpj=normalize_cnpj(cnpj))`, `legal_name=nome`; registra em `ctx` |
| `a empresa "{nome}" com um CNPJ válido` | Idem, CNPJ numérico de matriz gerado |
| `a empresa "{nome}" com um CNPJ alfanumérico válido` | Idem, CNPJ alfanumérico de matriz gerado |
| `a filial "{nome}" da mesma raiz de "{matriz}"` | Empresa com a raiz de `matriz` e ordem `0002` (ou a próxima livre) |
| `a empresa "{nome}" está ativa no cadastro` | `registry_records` com `ACTIVE` (snapshot `2026-11`) e `eligibility = ELIGIBLE` |
| `a empresa "{nome}" está com situação {status} no cadastro` | `registry_records` com o `RegistryStatus`; `eligibility = ELIGIBLE` se `ACTIVE`, senão `INELIGIBLE` |
| `o cadastro informa o domínio de e-mail "{fqdn}" para a empresa "{nome}"` | Atualiza `registry_records.email_domain`; `email_domain_kind = FREE_PROVIDER` se `is_free_email_domain`, senão `CORPORATE` |
| `o domínio "{fqdn}" cadastrado` | `get_or_create_domain` |
| `o candidato "{fqdn}" de origem {source} para a empresa "{nome}"` | `get_or_create_domain` + `propose_link` (`kind = WEBSITE`) |
| `o domínio "{fqdn}" confirmado para a empresa "{nome}"` | `propose_link` (`INFORMED`, `WEBSITE`) + `decide_link` (`CONFIRMED`, `RULE`) + `recompute_company_domain_state` |
| `o vínculo da empresa "{nome}" com "{fqdn}" foi {status} por {decided_by}` | (ADR-0007, P5) Monta o estado pelo caminho que `decide_link` permite, com `source = HEURISTIC`, `kind = WEBSITE`, `reasons = ()` e `now = clock.now()`: `get_or_create_domain` + `propose_link` (idempotente se o vínculo já existe); se `decided_by` é `RULE` ou `HUMAN`, `decide_link(status, decided_by)`; se é `LLM` (o LLM não cria vínculo nem decide sobre `CANDIDATE`), primeiro `decide_link(REVIEW_REQUIRED, RULE)` e depois `decide_link(status, LLM)`. Termina com `recompute_company_domain_state`. Se qualquer `decide_link` devolve `False`, o step falha (preparação inválida). Nenhum `.feature` muda. Antes de ADR-0007 chamava `decide_link` direto, sem `propose_link` |
| `o domínio "{fqdn}" é compartilhado` | `mark_shared(..., MANUAL)` |
| `o contato "{valor}" importado para a empresa "{nome}"` | `upsert_contact` (`origin = IMPORT`); tipo `EMAIL` se o valor tem `@`, senão `PHONE`; valor normalizado antes |
| `o contato "{valor}" do cadastro para a empresa "{nome}"` | `upsert_contact` (`origin = REGISTRY`, `company_id`); tipo `EMAIL` se o valor tem `@`, senão `PHONE`; valor normalizado antes. Novo na rodada "ADR-0005" |
| `o contato "{valor}" publicado no domínio "{fqdn}"` | `add_evidence(..., now=clock.now())` (`CONTACT_PUBLISHED`, `PAGE_TEXT`, URL `https://<fqdn>/contato`; ADR-0007: `now` obrigatório) + `upsert_contact` (`origin = SITE`) |
| `o valor "{valor}" está na lista de supressão` | `add_suppression` (`OPPOSITION`) **e** `fakes.suppression.suppress(...)` |
| `um job com as opções pagas desligadas` | `create_job` sobre `ctx.import_id`, `JobOptions()`, orçamento `10.000000`; guarda `ctx.job_id` |
| `um job com busca, IA e verificação de e-mail ligadas` | Idem, com as três opções em `True` |
| `um job com orçamento de "{valor}" dólares` | Idem, opções desligadas, orçamento informado |
| `o job está {status}` | `set_job_status(ctx.job_id, JobStatus[status], now=…)` sem `expected` (preparação de cenário; `create_job` sempre cria `QUEUED`) |
| `o item {step} da empresa "{nome}" está pendente` | `enqueue_items(ctx.job_id, [empresa], Step[step])` |
| `o item {step} da empresa "{nome}" foi reservado com posse de {n:d} segundos` | `enqueue_items(ctx.job_id, [empresa], Step[step])` (se o item ainda não existe) + `claim_items(now=clock.now(), limit=1, job_id=ctx.job_id, lease_seconds=n)`, confirmando que o item devolvido é aquele; guarda o `ClaimedItem` em `ctx.extra["claimed"]`. O job precisa estar `RUNNING` (ou `PAUSED_BUDGET`, se a etapa é gratuita). Compartilhado desde a rodada "verificação" (antes era só de `f0/test_repositorios.py`) |
| `o orçamento disponível é de "{valor}" dólares` | `fakes.budget.set_limit(Decimal(valor))` |
| `o relógio marca "{iso}"` | `clock.set(datetime.fromisoformat(iso))` |
| `passam {n:d} dias` / `passam {n:d} segundos` | `clock.advance(...)` |
| `a página "{url}" responde com o arquivo "{caminho}"` | `fakes.fetcher.add_html(url, <conteúdo de tests/fixtures/<caminho>>)` |
| `a página "{url}" responde com o HTML:` (docstring) | `fakes.fetcher.add_html(url, docstring)` |
| `a página "{url}" responde com o status {fetch_status}` | `fakes.fetcher.add_status(url, FetchStatus[...])` |
| `o DNS resolve "{fqdn}"` | `fakes.dns.add_host(fqdn)` |
| `o domínio "{fqdn}" tem MX` | `fakes.dns.add_mx(fqdn)` |
| `a busca por "{trecho}" devolve os resultados:` (tabela `url`, `title`, `snippet`) | `fakes.search.add_results(trecho, [...])`, `position` pela ordem das linhas |
| `o matcher decide {decision} para "{fqdn}"` | `fakes.matcher.set_decision(fqdn, MatchDecision[...])` |
| `o verificador responde {status} para "{email}"` | `fakes.email_verifier.set_status(normalize_email(email), EmailCheckStatus[...])` |
| `a etapa {step} falha com o erro definitivo "{codigo}" para a empresa "{nome}"` | Troca `handlers[step]` por `FakeStepHandler` (padrão `DONE` + `DEFAULT_NEXT`) com `set_error(PermanentError("", error_code=codigo), company_id=...)` |
| `a etapa {step} devolve SKIPPED propondo {proximo} para a empresa "{nome}"` | Idem, com `set_result(StepResult(outcome=SKIPPED, next_step=Step[proximo]), company_id=...)` |
| `o worker já processou a fila até esvaziar` | `run(run_until_idle(deps, handlers))` (resultado descartado) |

**Quando**

| Texto do step | Efeito |
|---|---|
| `a etapa {step} roda para a empresa "{nome}"` | Garante `ctx.job_id` (cria job com opções desligadas se não houver), cria o item com `enqueue_items`, reserva-o e chama `handlers[Step[step]].handle(StepContext(..., attempt=1))` via `run`. Guarda `ctx.result`. `AppError` fica em `ctx.error`; outra exceção propaga e reprova o teste |
| `o worker processa a fila até esvaziar` | `ctx.processed = run(run_until_idle(deps, handlers))` |

**Então**

| Texto do step | Verificação |
|---|---|
| `nenhuma chamada paga foi registrada` | `fakes.search.calls`, `fakes.matcher.calls`, `fakes.email_verifier.calls` e `fakes.budget.charges` vazios **e** `provider_usage` sem linhas |
| `foram registradas {n:d} chamadas de "{operacao}" ao provedor "{provedor}"` | Conta em `fakes.budget.charges` |
| `o resultado da etapa é {outcome}` | `ctx.result.outcome` |
| `a próxima etapa proposta é {step}` / `nenhuma próxima etapa é proposta` | `ctx.result.next_step` |
| `a etapa falha com o erro "{codigo}"` | `ctx.error.code` |
| `a etapa não falha` | `ctx.error is None` |
| `o estado de domínio da empresa "{nome}" é {estado}` | `companies.domain_state` |
| `a elegibilidade da empresa "{nome}" é {elegibilidade}` | `companies.eligibility` |
| `o vínculo da empresa "{nome}" com "{fqdn}" fica {status}` / `… não fica {status}` | `company_domains.status` (qualquer `kind`); "não fica" também passa se o vínculo não existe |
| `a empresa "{nome}" tem {n:d} vínculo com "{fqdn}"` | Contagem em `company_domains` |
| `a origem do vínculo da empresa "{nome}" com "{fqdn}" é {source}` | `company_domains.source` |
| `a empresa "{nome}" tem {n:d} contatos` | Contatos próprios (`company_id`) mais os dos domínios com vínculo `CONFIRMED` |
| `o domínio "{fqdn}" tem {n:d} contatos` | Contatos com aquele `domain_id` |
| `o job fica {status}` | `jobs.status` |
| `o job tem data de término` / `o job não tem data de término` | `jobs.finished_at` preenchido / nulo (compartilhados desde a rodada "verificação") |
| `o job tem {n:d} itens no total` | Contagem em `job_items` |
| `o contador "{chave}" do job vale {n:d}` | `jobs.counters[chave]` (ausente = 0) |
| `o item {step} da empresa "{nome}" fica {status}` | `job_items.status` |
| `o item {step} da empresa "{nome}" tem o erro "{codigo}"` | `job_items.error_code` |
| `a empresa "{nome}" não tem item {step}` | Não existe linha |
| `o worker processou {n:d} itens nesta rodada` | `ctx.processed` |
| `o log contém "{texto}"` / `o log não contém "{texto}"` | Em alguma / em nenhuma linha de `log_lines` |
| `a página "{url}" foi buscada {n:d} vezes` | `fakes.fetcher.calls` |

Os demais steps dos `.feature` da Fase 0 (normalizadores, máscara, migração, repositórios, configuração) ficam em `tests/acceptance/f0/test_<assunto>.py`. (ADR-0007) Os sete steps novos dos cenários de vínculo e supressão ficam em `f0/test_repositorios.py`, não nesta tabela, porque só a Fase 0 os usa; a tabela está em §7.5. Se outra trilha precisar de um deles, ele sobe para esta tabela (como aconteceu com "foi reservado com posse de {n:d} segundos").

### 9.3 `tests/fixtures/cnpj.py`

Gerador **independente** de `app.core.normalize` (implementa o próprio cálculo de dígito, para um teste não validar o código com o próprio código).

```python
VALID_NUMERIC_HEAD = "11222333000181"
VALID_NUMERIC_BRANCH = "11222333000262"
VALID_ALNUM = "12ABC34501DE35"
VALID_ALNUM_HEAD = "AB12CD34000184"
RESERVED_ROOTS = frozenset({"11222333", "12ABC345", "AB12CD34", "ZZ99XX88"})

def check_digits(base12: str) -> str: ...
def format_cnpj(cnpj: str) -> str: ...                 # XX.XXX.XXX/XXXX-XX

class CnpjFactory:
    def __init__(self, seed: int = 20261221) -> None: ...
    def numeric(self, *, root: str | None = None, order: str = "0001") -> str: ...
    def alphanumeric(self, *, root: str | None = None, order: str = "0001") -> str: ...
    def branch_of(self, cnpj: str, order: str = "0002") -> str: ...
    def invalid_check_digit(self) -> str: ...          # formato certo, dígito verificador errado
```

Garantias: 14 caracteres sem máscara; determinístico pela semente; nunca repete raiz na mesma instância; nunca gera raiz de `RESERVED_ROOTS` (os literais dos `.feature`) nem cadeia de caracteres iguais; `alphanumeric` sempre contém ao menos uma letra na raiz. As trilhas usam a fixture `cnpj_factory`; arquivos próprios de fixture ficam em `tests/fixtures/<tn>/`.

Dados de teste são sempre fictícios: domínios `.example` (endereços IP de documentação `203.0.113.0/24` quando preciso), nomes genéricos ("Exemplo Ltda"), CNPJs gerados.

## 10. Erros, limites e observabilidade

- **Códigos de erro da Fase 0:** os de §5.1.3 (inclusive `PROVIDER_TIMEOUT` e os `WORKER_*` reservados à T7) mais `DOMAIN_GOLDEN_INVALID` (reservado à T3, §5.10), `CONFIG_PAID_PROVIDER_NOT_ALLOWED`, `CONFIG_LLM_MODEL_REQUIRED`, `CONFIG_MISSING_SECRET`, `CONFIG_WEAK_SECRET` (ADR-0006), `CONFIG_INVALID_VALUE` (ADR-0006), `CONFIG_TARIFFS_INVALID`, `CONFIG_HANDLER_MISMATCH`, `CNPJ_FORMAT`, `CNPJ_REPEATED`, `CNPJ_CHECK_DIGIT`, `UNEXPECTED`.
- **Retentável:** só subclasses de `RetryableError`. A Fase 0 não levanta nenhuma por conta própria.
- **Limites fixados aqui:** os de §5.3 (`JOB_ITEM_LEASE_SECONDS = 420`, `STEP_TIMEOUT_SECONDS = 330`, `JOB_ITEM_MAX_ATTEMPTS = 3`, `SEED_PAGE_SIZE = 500`, limites de retry, DNS, API e por provedor), 1.000 linhas por upsert em lote, trecho de evidência de 300 caracteres, 10.000 entradas em `rejected_report`, 50.000 linhas no CSV de decisões.
- **Limites e recusas do ADR-0007 (vínculos e evidências):** `reasons` de uma decisão: no máximo 10 itens; por `RULE` ou `LLM`, cada um `^[A-Z][A-Z0-9_]{0,39}(:[A-Za-z0-9_.-]{1,253})?$`; por `HUMAN`, de 1 a 500 caracteres sem caractere de controle; trecho e URL de evidência sem `\x00` nem `\x1f`; `captured_at` nunca depois de `now`; evidência só é ligada a vínculo do mesmo domínio (e da mesma empresa, quando a evidência tem empresa). Todas levantam `ValueError` (erro de programação de quem chama, não `AppError`: **nenhum código de erro novo**), com mensagem fixa e sem o valor recusado. Não são retentáveis.
- **Recusa que não é erro (ADR-0007):** `decide_link` devolve `False`, sem levantar, quando a decisão não cabe ao autor: autoridade menor, `CONFIRMED` não humano em domínio compartilhado, LLM fora da zona cinzenta ou sobre vínculo inexistente, regra sem evidência nova. Quem chama registra o fato em log (evento da própria trilha) e segue; não há contador novo no catálogo abaixo.
- **Exceções do banco (ADR-0007):** o engine usa `hide_parameters=True`; a mensagem de erro de integridade e a linha de log do SQLAlchemy não trazem os parâmetros do comando (trecho de página, URL, valor normalizado).
- **Contadores do job** (`jobs.counters`, via `StepResult.counters` ou `increment_counters`). Chave: `^[a-z0-9_]+(\.[a-z0-9_]+)+$`, **sempre em minúsculas**, inclusive o trecho que vem de enum. O catálogo abaixo é **fechado** (B14, D13, R28): é a única lista de chaves do projeto, `app/domain/counters.py` a reproduz, e chave fora dela é recusada. Chave nova é pedido à Fase 0 (§12). As consultas de métricas da Fase 2 (spec 09, Anexo C) leem **estas** chaves.

| Chave | Quem incrementa (trilha, momento) | Métrica do README §15 que consome |
|---|---|---|
| `worker.companies_seeded` | T7, por empresa semeada | Empresas processadas |
| `worker.retries` | T7, a cada nova tentativa agendada | Retries |
| `worker.rate_limited` | T7, falha com `ProviderRateLimitedError` (§5.1.3, item 4) | 429 |
| `worker.timeouts` | T7, `ProviderTimeoutError` ou `WORKER_STEP_TIMEOUT` | Timeouts |
| `worker.budget_denied` | T7, `BudgetExceededError` recebido | Custo (pausas por orçamento) |
| `worker.lease_lost` | T7, desfecho recusado por posse perdida | Erros |
| `worker.job_errors` | T7, falha de coordenação do job (o código vai para log) | Erros |
| `registry.active` | T2, empresa marcada `ELIGIBLE` | Empresas processadas |
| `registry.inactive` | T2, empresa marcada `INELIGIBLE` | Inativas descartadas |
| `registry.not_found` | T2, empresa marcada `NOT_IN_REGISTRY` | Inativas descartadas (à parte) |
| `registry.contacts_email` | T2, etapa `REGISTRY` de empresa `ELIGIBLE`: quantidade de contatos de e-mail com `origin = REGISTRY` da empresa (ADR-0005; só entra no resultado quando maior que zero) | Contatos por origem |
| `registry.contacts_phone` | T2, idem para contatos de telefone com `origin = REGISTRY` | Contatos por origem |
| `domain.confirmed.<origem>` | T3, vínculo `CONFIRMED`; `<origem>` = `DomainSource` em minúsculas (`informed`, `import_email`, `registry_email`, `group`, `heuristic`, `search`) | Domínios confirmados por origem |
| `domain.review_required` | T3, empresa fica `REVIEW_REQUIRED` | Domínios em revisão |
| `domain.not_found` | T3, empresa fica `NOT_FOUND` | Domínios não encontrados |
| `domain.free_exhausted` | T3, empresa fica `FREE_EXHAUSTED` | Fração que chega à busca paga |
| `domain.shared` | T3, domínio marcado compartilhado por `LINK_ROOT_COUNT` | Domínios compartilhados |
| `domain.blocklisted` | T3, candidato descartado pela blocklist | Domínios confirmados (diagnóstico) |
| `domain.heuristic_dns_miss` | T3, candidato por heurística que não resolve | Diagnóstico da heurística |
| `search.requests` | T3, requisição de busca enviada | Fração que chega à busca paga |
| `matcher.requests` | T3, chamada ao matcher | Custo por provedor |
| `matcher.invalid_responses` | T3, resposta do modelo fora do contrato | Erros |
| `crawl.domains` | T4, domínio rastreado nesta execução | Contatos (base) |
| `crawl.pages` | T4, página buscada com `status == OK` | Contatos (base) |
| `crawl.needs_js` | T3 ou T4, ao chamar `mark_needs_js` | Domínios `needs_js` |
| `crawl.robots_blocked` | T4, página com `BLOCKED_ROBOTS` | Bloqueados por robots.txt |
| `crawl.fetch_errors` | T4, página com outro `FetchStatus` de falha | Erros |
| `contacts.found` | T4, contato gravado (`upsert_contact` devolveu id) | Contatos por departamento (total) |
| `contacts.department.<departamento>` | T4, por contato gravado, com o departamento devolvido pela T5; `<departamento>` = `Department` em minúsculas (12 chaves) | Contatos por departamento; taxa de `UNKNOWN` |
| `contacts.personal` | T4, contato gravado com `looks_personal = true` (ADR-0005; substitui `contacts.personal_discarded`) | E-mails com cara de pessoa física |
| `contacts.deobfuscated` | T4, contato gravado com `deobfuscated = true` (ADR-0005; substitui `contacts.obfuscated_skipped`) | E-mails desofuscados |
| `contacts.suppressed` | T4, contato não gravado por supressão (`upsert_contact` devolveu `None` ou o verificador recusou) | Excluídos por supressão (crawl) |
| `email.status.<status>` | T6, por verificação gravada; `<status>` = `EmailCheckStatus` em minúsculas (8 chaves) | E-mails por status de entregabilidade |
| `email.suppressed_skipped` | T6, e-mail não verificado por supressão | Excluídos por supressão (verificação) |
| `email.catch_all_cached` | T6, `CATCH_ALL` gravado pelo cache do domínio, sem chamada | Custo evitado |
| `phone.status.<status>` | T6, por validação gravada; `<status>` = `PhoneCheckStatus` em minúsculas (3 chaves) | Telefones validados |

O que **não** é contador do job, e de onde a métrica sai:

| Métrica do README §15 | Fonte |
|---|---|
| Empresas importadas, linhas rejeitadas | `imports.accepted_count`, `imports.rejected_count` (a importação não pertence a job; não há prefixo `import.`) |
| Progresso e etapas `SKIPPED` por validade, itens com erro, por etapa | `job_items` (`count_items_by_step_status`); não há `items.<STEP>.<STATUS>` nem `worker.skipped_by_ttl` |
| Custo estimado e real por lote e por provedor | `jobs.reserved_usd`, `jobs.spent_usd`, `provider_usage` |
| Itens em revisão | `company_domains.status = 'REVIEW_REQUIRED'` |
| Excluídos por supressão (pedido do titular) | linhas de `suppression_list` e o `SuppressionOutcome` devolvido pela API (a supressão não pertence a job; não há prefixo `suppression.`) |
| Domínios `needs_js` e compartilhados (estado atual) | `domains.needs_js`, `domains.is_shared` |
| Contatos por origem, com cara de pessoa física e desofuscados (estado atual) | `contacts.origin`, `contacts.looks_personal`, `contacts.deobfuscated` |
| Contatos do cadastro gravados, suprimidos e inválidos **na carga** | Evento de log `registry.load.completed` da spec 02 (a carga não pertence a job) |

Nomes antigos que as specs das trilhas usavam e a chave que vale: `registry_active` → `registry.active`; `needs_js` → `crawl.needs_js`; `heuristic_dns_miss` → `domain.heuristic_dns_miss`; `t4.contacts_by_department.<DEPARTMENT>` → `contacts.department.<departamento>`; `t6.email.<STATUS>` → `email.status.<status>`; `companies_seeded` → `worker.companies_seeded`; `retries` → `worker.retries`; `rate_limited_429` e `http_429` → `worker.rate_limited`; `timeouts` → `worker.timeouts`; `budget_denied` → `worker.budget_denied`; `lease_lost` → `worker.lease_lost`; `job_error.<CODE>` → `worker.job_errors`; `robots_blocked` → `crawl.robots_blocked`; `personal_emails_discarded` e `contacts.personal_discarded` → `contacts.personal` (ADR-0005: o contato agora é gravado e contado, não descartado); `suppressed_skipped` → `contacts.suppressed` + `email.suppressed_skipped`; `obfuscated_skipped` e `contacts.obfuscated_skipped` → `contacts.deobfuscated` (ADR-0005: o endereço agora é desofuscado e gravado); `skipped_fresh` → `job_items` com `status = 'SKIPPED'`.

- **Log:** JSON por linha (§5.1.4). Campos recomendados em `extra`: `job_id`, `job_item_id`, `company_id`, `step`, `domain_id`, `provider`, `error_code`, `attempt`, `duration_ms`. **Nunca:** e-mail, telefone, CPF, razão social de empresário individual, HTML, consulta de busca, resposta de provedor, linha de CSV, segredo.

## 11. Segurança e privacidade

| Risco | Defesa na Fase 0 | Coberto por |
|---|---|---|
| Gasto por engano | Provedores `fake` por padrão; validador de `Settings`; `BudgetGate` como único caminho; stub de orçamento com limite zero | `configuracao.feature`, `pipeline_stubs.feature`, `test_fakes.py` |
| Teste acessando rede ou serviço pago | `--disable-socket` global; liberação só do host do Postgres de teste; nos testes com essa liberação, guarda própria de resolução de nomes, `connect_ex`, `sendto` e `sendmsg` (§9.1, ADR-0006) | `configuracao.feature` (`@R25`) |
| Dado pessoal em log | `RedactingFilter` obrigatório; `mask`; exceções sem mensagem; proibição de `print` (regra `T20` do Ruff) | `privacidade_logs.feature`, `test_logging.py` |
| CPF em razão social | `strip_cpf`; `CompanyIdentity.legal_name` já sem CPF | `privacidade_logs.feature` (`@R6`) |
| Valor suprimido reentrar | `upsert_contact` consulta `suppression_list` na mesma transação, para qualquer origem (`IMPORT`, `SITE`, `REGISTRY`); lista guarda só hash com pepper | `repositorios.feature` (`@R17`) |
| Contato do cadastro ou com cara de pessoa física usado sem critério (ADR-0005) | A origem e as marcações `looks_personal` e `deobfuscated` ficam gravadas em toda linha de `contacts` e saem na exportação; a supressão continua valendo; a base legal do uso é avaliação dos sócios (README §4, pendente) | `repositorios.feature` (`@R16`, `@R17`) |
| Segredo vazando | `SecretStr`; `.env` fora do git e da imagem; produção exige segredos e pepper de 32 bytes ou mais; `api` e `worker` recebem o `.env` inteiro (`env_file`); o isolamento é de rede: `db_api` e `db_worker`, o worker não alcança a API (§3.3, ADR-0006, P1 = B) (ADR-0006) | `configuracao.feature` (`@R9`); revisão do `compose.yaml` |
| SSRF por domínio malformado | `normalize_fqdn` recusa IP, `localhost`, credenciais na URL (descartadas), esquema diferente de HTTP(S). **Isto não substitui** as defesas do fetcher (T4), que valida o destino depois da resolução | `normalizadores.feature` (`@R3`) |
| Worker alcançando rede interna (SSRF que passe pelo fetcher) | Camada 1: rede `egress` própria, banco em rede interna só do worker (`db_worker`; a API fica em `db_api`, ADR-0006), sem portas, sem capacidades (§3.3). Camada 2: filtro de destino no host (`docker/egress-rules.sh`: `DOCKER-USER`, `INPUT` e IPv6, ADR-0006), **aplicado pelo dono antes do piloto**. Sem a camada 2 o risco residual é: destino privado alcançável se o fetcher falhar. **Risco a aceitar pelo dono, por escrito, se o piloto rodar sem ela** | revisão do `compose.yaml`; lista de verificação do piloto (spec 09) |
| Métrica lendo zero por nome de contador errado | Catálogo fechado e validação em `StepResult` e `increment_counters` | `pipeline_stubs.feature` (`@R28`), `test_counters.py` |
| Resultado gravado por worker que perdeu a posse; etapa paga rodando em job pausado | Token de posse; `claim_items` e `reserve_budget` condicionados ao status do job | `repositorios.feature` (`@R18`, `@R19`, `@R29`) |
| Injeção de SQL | Só SQLAlchemy com parâmetros; nenhum SQL montado por concatenação | revisão |
| Texto do site injetando instruções no matcher e decidindo vínculo (ADR-0007) | O LLM nunca cria vínculo, só decide na zona cinzenta sem `DOMAIN_SHARED` ou sobre decisão própria; domínio compartilhado só confirma por `HUMAN`; evidência só liga a vínculo do mesmo domínio e da mesma empresa; "evidência nova" por `seq`, sem relógio | `repositorios.feature` (`@R26`, `@R34`), `test_repositories_extra.py` |
| Escrita concorrente quebrando R34 ou confirmando em domínio compartilhado (ADR-0007) | Ordem fixa de travas `companies` → `domains` → `company_domains` em `decide_link`, `recompute_company_domain_state` e `mark_shared`; `READ COMMITTED` | `test_repositories_extra.py` (corridas `[db]`) |
| Dado pessoal ou fórmula de planilha em `reasons`, e trecho de página em exceção do banco (ADR-0007) | `reasons` de formato fechado para `RULE` e `LLM`; texto livre só de `HUMAN`, limitado e sem caractere de controle, tratado como entrada não confiável na exportação (spec 08); `hide_parameters=True`; `add_evidence` recusa `\x00` e `\x1f`; validações antes de qualquer SQL | `test_repositories_extra.py` (D6, D7) |
| Dado inconsistente entre trilhas | `CHECK`, `UNIQUE`, FK e enums nativos; migração única; comparação ORM × banco | `migracao.feature` |
| Resposta do LLM fora do contrato | `MatchResult` com `extra="forbid"` | `test_models.py` (o restante é T3) |

## 12. Pedidos à Fase 0: como uma trilha pede mudança em arquivo congelado

Congelados depois da aprovação desta spec: `app/domain/`, `app/core/`, `app/repositories/`, `migrations/`, `app/wiring.py`, `app/cli.py`, `app/main.py`, `app/providers/fakes.py`, `config/`, `pyproject.toml`, `uv.lock`, `Makefile`, `compose.yaml`, `Dockerfile`, `.env.example`, `tests/conftest.py`, `tests/acceptance/conftest.py`, `tests/fixtures/cnpj.py`, `tests/acceptance/f0/`, os **nomes e assinaturas** dos caminhos fixos de §5.9 e esta spec.

**Não precisa de pedido** (faça no seu diretório): códigos de erro com o prefixo da trilha; leituras (`select`) sobre os modelos ORM; módulos internos; fixtures em `tests/fixtures/<tn>/`; steps em `tests/acceptance/<tn>/`.

**Precisa de pedido:** coluna, tabela, índice ou valor de enum novo; função de escrita nova ou alterada em repositório; campo novo em modelo de valor; método ou parâmetro em protocolo; variável de ambiente; constante de §5.3 (inclusive limite por provedor); **chave de contador nova** (o catálogo de §10 é fechado); dependência; tarifa; step compartilhado novo; opção nova na CLI; mudança de assinatura de caminho fixo.

Procedimento do agente da trilha:

1. **Pare** a tarefa que depende da mudança. Não edite o arquivo congelado, não crie cópia local do contrato, não contorne com `# type: ignore`, `setattr`, SQL direto nem `monkeypatch` em código de produção.
2. Continue o que **não** depende da mudança (outros cenários, outros módulos).
3. Escreva o pedido em `docs/pedidos/<tn>-<NNN>-<assunto-curto>.md` (o único arquivo fora dos caminhos próprios que uma trilha pode criar), no formato abaixo, e cite-o no resumo de entrega.
4. O dono (ou o agente da Fase 0, a mando dele) aplica a mudança na branch principal, atualiza esta spec, roda `make lint type test` e avisa as trilhas afetadas. A trilha então atualiza o worktree (`git rebase` ou `git merge` da principal) e retoma.

Formato do pedido (`docs/templates/pedido-mudanca-congelado.md` DEVE ter o mesmo conteúdo):

```markdown
# Pedido <tn>-<NNN>: <título>

- **Trilha:** T<n>
- **Arquivo(s) congelado(s):** `app/…`
- **Tipo:** coluna | enum | repositório | modelo | protocolo | configuração | dependência | tarifa | step | outro
- **Bloqueia:** <cenário(s) ou regra(s) da spec da trilha, ex.: `@R7` de `03-dominio.md`>

## O que falta
<uma frase: o que a spec 00 não cobre>

## Mudança proposta
<assinatura, coluna ou valor exato, em bloco de código>

## Por que não dá para resolver dentro da trilha
<uma ou duas frases>

## Impacto em outras trilhas
<quem usa o contrato hoje e o que muda para cada uma; "nenhum" se a mudança é só acréscimo>

## Migração
<"nenhuma" ou a alteração de esquema necessária>
```

Regras do dono ao aplicar: mudança **só de acréscimo** sempre que possível (campo novo com valor padrão, função nova, valor de enum novo no fim); mudança de esquema depois da aprovação é uma migração nova (`0002_…`), nunca edição da `0001`; todo pedido aplicado vira uma linha no histórico ao fim desta spec.

## 13. Critério de pronto

- `make lint type test` verde, sem rede; `make test-unit` verde **sem Docker**.
- Todos os cenários de §7 e casos de §8 passando; cobertura de linhas ≥ 85% em `app/core`, `app/domain`, `app/repositories`, `app/providers/fakes.py`, `app/wiring.py`.
- `docker compose up -d --build`, `docker compose exec api alembic upgrade head` e `GET http://localhost:8000/api/v1/health` → 200.
- `docker compose --profile test up -d` seguido de `docker compose exec api pytest` verde.
- `python -m app.cli import-companies --file x.csv` termina com código 1 e `not implemented` (stub da T1), sem traceback.
- Todo caminho fixo de §5.9 existe, é importável e tem a assinatura da tabela.
- Nenhuma lógica de trilha implementada; nenhum adaptador real; nenhuma dependência fora de §3.1.
- `uv.lock` versionado; `.env` não versionado.
- Entrega do agente: lista de comandos para executar o projeto e os testes realizados (README §18), mais toda divergência encontrada entre esta spec e o que foi possível implementar (em vez de resolver em silêncio).

## 14. Fora de escopo e decisões adiadas

- Retry, backoff, concorrência, rodízio entre jobs, tempo máximo de etapa, desligamento gracioso, recuperação na partida, estimativa: T7 (sobre os repositórios de §5.7).
- `BudgetGate` e `RateLimits` reais; `SuppressionChecker` real: T7 e T8.
- Mapeamento dos códigos da Receita e o que conta como snapshot defasado (`REGISTRY_LOAD_STALE`): spec 02. O destino de `NOT_IN_REGISTRY` já está decidido aqui (encerra sem custo, D02).
- Gancho para simular queda do worker sem liberar posse (A21): não existe; a spec 09 simula escrevendo o estado no banco (item `RUNNING` com `locked_until` no passado).
- Provedores de busca de comparação (`serper`, `dataforseo`), suas chaves e tarifas (A21): entram por pedido de mudança quando a Fase 2 começar; hoje `SEARCH_PROVIDER` só aceita `fake` e `brave`.
- Classificação de contato importado e desconto dele na taxa de `UNKNOWN` (auditoria D42): em aberto; no MVP fica `UNKNOWN`.
- Blocklist de agregadores, heurística, limiares, prompt e portão do matcher: spec 03.
- Defesas de SSRF, robots.txt, detecção de `needs_js`: spec 04.
- Segundo processo worker (exige trocar `RateLimits.exclusive` por trava no banco ou Redis): piloto (README §16).
- Tarifa real do LLM e escolha de `LLM_MODEL`: dono, antes do piloto.
- Particionamento, arquivamento e índices adicionais para milhões de linhas: depois do piloto.

## 15. Questões ao dono

Lacunas e contradições encontradas no README e nos documentos de processo. Para cada uma a spec adotou uma resposta provisória (em **negrito**), que vale até o dono decidir.

Saíram desta lista, por estarem decididas no ADR-0003 (`docs/adr/0003-decisoes-fase0.md`) ou nas suas consequências: Q1, Q2, Q5, Q6, Q7, Q8, Q9 e Q10. A numeração das que ficaram não mudou, para não quebrar referências. As colunas de Q8 estão na seção "Acréscimos propostos ao README §9", no fim.

Também não são questões abertas, por estarem decididas no ADR-0004 (`docs/adr/0004-ressalvas-verificacao.md`) e já incorporadas ao texto: defeito de cabeçalho grava `imports` `FAILED` (V04, §5.6); cancelar job já `CANCELLED` responde 200 (V05, §5.9); job `PAUSED_BUDGET` com semeadura incompleta continua sendo semeado (07 Q9, §5.2); `DOMAIN_PAID` em `WAITING_BUDGET` não gera etapa posterior e os contatos importados da empresa não são validados naquele job (07 Q8, §5.2). Nenhuma delas tinha número nesta lista; Q3, abaixo, ganhou a ressalva de 07 Q8.

Abertas por esta revisão:

| # | Questão | Adotado nesta spec |
|---|---|---|
| Q19 | A regra de rede do worker (§3.3) tem duas camadas; a segunda (`docker/egress-rules.sh`, filtro de destino no host) depende de o dono aplicá-la na máquina do piloto. A sintaxe do Compose e das regras não foi conferida na documentação do Docker. | **Camada 1 obrigatória no `compose.yaml`; camada 2 aplicada antes do piloto, ou risco aceito por escrito (§11).** |
| Q20 | A tabela de derivação de `identity_basis` (§5.4.11) foi escrita aqui a partir das specs 05 e 08, que divergiam. | **Vale a tabela de §5.4.11 até as trilhas T5 e T8 confirmarem.** |
| Q21 | Os valores de `PROVIDER_LIMITS` (§5.3) são estimativas, não limites contratados dos provedores. | **Valem como padrão conservador; T3 e T6 ajustam por pedido de mudança com o plano contratado em mãos.** |
| Q22 | V12 pede "evidência nova" sem defini-la. `decide_link` não recebe ids de evidência. | **Evidência nova = ligação do vínculo (`company_domain_evidence`) com `seq` maior que `company_domains.evidence_seq_at_decision` (§5.7; ADR-0007 substituiu a definição por `captured_at` posterior ao `checked_at`).** Não muda a assinatura de `decide_link` nem `LinkDecision`; a spec 03 confirma que a reavaliação por regra grava e liga a evidência antes de decidir. |
| Q23 | Para a empresa `CONFIRMED` nunca ficar sem vínculo `CONFIRMED` (R34), o recálculo precisa de um estado de destino quando não sobra vínculo confirmado nem em revisão; a spec 00 dizia "mantém", a spec 08 R21 já presumia outra coisa. | **`recompute_company_domain_state(force=True)` grava `FREE_EXHAUSTED` (`last_search_at` nulo) ou `NOT_FOUND`, como a tabela da spec 08; sem `force` continua mantendo (é o que a spec 03 R7 usa).** |
| Q24 | V06 exige alguém que estacione ou cancele o item cuja posse vence **depois** da pausa ou do cancelamento. | **`park_paid_items` e `cancel_open_items` aceitam `job_id=None` (varredura de todos os jobs `PAUSED_BUDGET` / `CANCELLED`) e o worker as chama uma vez por ciclo.** Mudança compatível: quem passa `job_id` não muda. A spec 07 acrescenta as duas chamadas ao ciclo. |

Vindas da primeira versão:

| # | Questão | Adotado nesta spec |
|---|---|---|
| Q3 | Empresa sem domínio confirmado pode ter e-mail e telefone importados. O README não diz se eles são validados. | **Sim: `DOMAIN_PAID` sem confirmação (ou não permitida pelas opções) encadeia `VALIDATE_FREE`, pulando `CONTACTS`.** Ressalva decidida (ADR-0004, 07 Q8): se o item `DOMAIN_PAID` da empresa ficou `WAITING_BUDGET`, não há etapa posterior naquele job e esses contatos só são validados no job seguinte. |
| Q4 | `docs/processo/02-bdd-e-tdd.md` manda `scenarios("<assunto>.feature")`, mas com `bdd_features_base_dir` (pedido para esta spec) o caminho é relativo a `tests/acceptance`. | **`scenarios("<tn>/<assunto>.feature")`.** O documento de processo precisa ser ajustado. |
| Q11 | `.env.example` traz `SUPPRESSION_PEPPER` vazio e o README diz que o desenvolvimento funciona sem chaves. | **Fora de produção, pepper vazio usa uma constante de desenvolvimento; em produção, vazio é erro, e com menos de 32 bytes também (`CONFIG_WEAK_SECRET`, ADR-0006).** Hashes gerados em desenvolvimento não valem em produção. |
| Q12 | A árvore do README §5 não tem `tests/acceptance/`, `docs/processo/` nem `docs/pedidos/`; `CLAUDE.md` e o processo os usam. `docs/templates/pedido-mudanca-congelado.md` é citado e ainda não existe. | **Criados/assumidos conforme `CLAUDE.md`.** O README precisa ganhar essas pastas; o modelo de pedido está em §12. |
| Q13 | `docker compose exec api pytest` (README §12) exige um Postgres de teste, que o README não lista entre os serviços. | **Serviço `postgres_test` no perfil `test`; portas de host 54320/54321.** O comando do README passa a exigir `docker compose --profile test up -d`. |
| Q14 | Dependências fora da tabela de stack do README: `uvicorn`, `python-multipart`, `idna`, `tldextract`, `openai` (versão maior 3, não conferida pela Fase 0). | **Incluídas.** A T3 confere a API do SDK `openai` na documentação oficial antes de usar. |
| Q15 | CNPJ numérico que perdeu zeros à esquerda (planilha) tem 13 dígitos ou menos. | **Recusado (`CNPJ_FORMAT`); `normalize_cnpj` não completa zeros.** Se o dono quiser completar, é regra da spec 01 com pedido à Fase 0. |
| Q16 | O contrato do matcher (README §7) mostra só `REVIEW_REQUIRED` como exemplo de `decision`. | **`MatchDecision` = `CONFIRMED`, `REVIEW_REQUIRED`, `REJECTED`.** |
| Q17 | `registry_records` não tem FK para `companies` e guarda só CNPJs importados? O README diz "cruzada com os CNPJs importados, em streaming". | **Sem FK; a spec 02 decide quais linhas gravar.** A contagem de raízes por domínio de e-mail (`email_domain_root_count`) precisa do snapshot inteiro, não só dos importados. |
| Q18 | A cobertura mínima é 85% "por trilha" (processo) e o `Makefile` do `CLAUDE.md` diz "cobertura por trilha". | **`make cov` mede o total com mínimo de 85%.** Medição por trilha: `uv run pytest tests/unit/<tn> tests/acceptance/<tn> --cov=app/services/<pacote>`. |
| Q19 | (ADR-0005) Contatos de origem `IMPORT` e `REGISTRY` devem receber a marcação `looks_personal`? A heurística (listas de nomes, spec 04 R24) é interna da T4 e não está em `app.core`. | **No MVP, não: T1 e T2 gravam `false` (não avaliado); só contato de site é marcado.** Quem filtra por `looks_personal` na exportação deve saber que em `IMPORT` e `REGISTRY` o `false` não afirma nada. Se o dono quiser a marcação nas três origens, a regra de R24 vira função de `app.core` (pedido à Fase 0) e T1 e T2 passam a chamá-la. |
| Q20 | (ADR-0005) Qual `identity_basis` vale para contato de origem `REGISTRY`? Ele não depende de vínculo de domínio. | **`IMPORTED`** (§5.4.11, linha 1a; provisório, alinhado à spec 08): como o contato importado, ele é da empresa e não passa por vínculo de domínio. Não foi criado membro novo em `IdentityBasis`. A diferença de pontuação entre `REGISTRY`, `SITE` e `IMPORT` fica com a spec 05, por `ContactScoreInput.origin`. Alternativa, se o dono preferir premiar o cadastro: `CNPJ_EXACT`. |
| Q21 | (ADR-0005) O mesmo valor importado e presente no cadastro da Receita fica com qual origem? | **A de quem gravou primeiro** (regra já existente do upsert: `origin` nunca muda). É uma linha só por empresa e valor. |

## Pedidos abertos

Pedidos de mudança em arquivo congelado que a revisão final levantou e que ainda **não estão aplicados** nem na spec nem no código. A coluna "Estado" diz se o dono já decidiu.

| Pedido | Alvo | Estado |
|---|---|---|
| **Liquidação de reservas órfãs pode contar duas vezes.** Hoje `settle_orphan_reservations` (§5.7 `jobs.py`, A14) liquida pelo estimado toda linha de `provider_usage` com `actual_cost_usd` nulo, e `settle_usage` (§5.7 `provider_usage.py`) grava sem conferir que a linha ainda está em aberto. Se uma chamada demora e termina **depois** de a partida do worker já ter liquidado a linha, `settle_usage` regrava a linha e a liquidação do orçamento (`settle_budget`) move o custo de novo (`spent_usd` soma duas vezes; `reserved_usd` não fica negativo só por causa do `GREATEST`). **Proposta:** `settle_usage(...) -> bool` com `WHERE id = :id AND actual_cost_usd IS NULL` (devolve `False` se a linha já foi liquidada, e o `BudgetGate` então **não** chama `settle_budget`); e um **prazo mínimo de idade** para uma linha ser considerada órfã em `settle_orphan_reservations` (por exemplo `created_at < now - STEP_TIMEOUT_SECONDS - folga`, para não liquidar chamada ainda em curso). Muda a assinatura de `settle_usage` (arquivo congelado `app/repositories/`) e o contrato do `BudgetGate` (§5.4.8, itens 2 e 9). | T7 (que implementa o `BudgetGate` real e a recuperação na partida) | **Aceito pelo dono em 2026-12-22 como pedido de mudança da T7.** A T7 abre o pedido em `docs/pedidos/` no formato de §12 quando começar, e o dono aplica na principal antes de a T7 implementar o `BudgetGate` real. Ainda **não aplicado**: até lá vale o texto atual desta spec e do código; a F0 não corrige. |

## Histórico de pedidos aplicados

| Pedido | Data | Mudança |
|---|---|---|
| — | — | — |

## Acréscimos propostos ao README §9

Texto para o orquestrador aplicar no README §9 ("Modelo de dados"). Esta spec **não** editou o README. Nenhuma tabela nova: continuam 13. Tudo abaixo já está em §5.6 e na migração `0001`.

### Colunas novas (em relação à lista de "campos principais" do README)

| Tabela | Coluna | Tipo | Para quê |
|---|---|---|---|
| `jobs` | `seed_cursor` | `UUID NULL` | Último `company_id` semeado; a semeadura continua daqui depois de uma queda |
| `jobs` | `seeded_at` | `TIMESTAMPTZ NULL` | Marca o fim da semeadura; sem isso o job não pode ser concluído |
| `job_items` | `seq` | `BIGINT GENERATED ALWAYS AS IDENTITY` | Desempate estável da fila (ordem de criação); o `id` continua UUID |
| `job_items` | `created_at` | `TIMESTAMPTZ NOT NULL` | Auditoria e ordenação de relatórios |
| `company_domains` | `created_at` | `TIMESTAMPTZ NOT NULL` | Ordem da fila de revisão |
| `company_domains` | `updated_at` | `TIMESTAMPTZ NOT NULL` | Data da decisão de revisão |
| `company_domains` | `evidence_seq_at_decision` | `BIGINT NULL` | (ADR-0007) Maior `company_domain_evidence.seq` ligado ao vínculo quando a última decisão foi gravada (`0` se nenhum; nulo em `CANDIDATE`); define "evidência nova" sem depender de relógio |
| `company_domain_evidence` | `seq` | `BIGINT GENERATED ALWAYS AS IDENTITY` | (ADR-0007) Ordem de criação da ligação; só a fusão de evidências da supressão a informa (`OVERRIDING SYSTEM VALUE`) |
| `contacts` | `looks_personal` | `BOOLEAN NOT NULL DEFAULT false` | ADR-0005: e-mail com cara de pessoa física é gravado e marcado (marcação feita pela T4; `false` em `IMPORT` e `REGISTRY` = não avaliado) |
| `contacts` | `deobfuscated` | `BOOLEAN NOT NULL DEFAULT false` | ADR-0005: o valor foi obtido desfazendo ofuscação na página |

Valor novo de enum (ADR-0005): `contact_origin` ganha `REGISTRY` (contato da empresa vindo do cadastro da Receita). `registry_records` **não** ganhou coluna: o e-mail completo e os telefones 1 e 2 vão para `contacts`.

Colunas que **não** foram criadas, por decisão (ADR-0003): nenhuma coluna de "última vez rastreado" em `domains` (D09; o TTL de contatos usa `job_items`), nenhuma coluna de token de posse em `job_items` (o token é o próprio `locked_until`).

### Restrições e índices além dos que o README cita

| Tabela | Restrição ou índice | Para quê |
|---|---|---|
| `imports` | `UNIQUE (kind, sha256)` | Reenvio do mesmo arquivo devolve a importação existente em vez de duplicar |
| `companies` | índice `(import_id, cnpj)` | Semeadura paginada do job |
| `registry_records` | índice `(email_domain)` | Contagem de raízes por domínio de e-mail |
| `company_domains` | índice `(domain_id)` | Contagem de raízes por domínio; exclusão de evidência |
| `company_domains` | índice parcial `(company_id) WHERE status = 'REVIEW_REQUIRED'` | Fila de revisão |
| `evidence` | índices `(domain_id)` e `(company_id)` | Leitura de evidências por domínio e por empresa |
| `evidence` | únicos parciais `uq_evidence_domain_hash (domain_id, content_hash) WHERE company_id IS NULL` e `uq_evidence_company_hash (domain_id, company_id, content_hash) WHERE company_id IS NOT NULL` | Não gravar a mesma evidência duas vezes |
| `company_domain_evidence` | índice `(evidence_id)` | Junção pelo lado da evidência |
| `contacts` | índice `(type, value_hash)` | Supressão por hash |
| `contacts` | `CHECK origin_owner`: `(origin IN ('IMPORT', 'REGISTRY')) = (company_id IS NOT NULL)` | ADR-0005: contato importado ou do cadastro é da empresa; contato de site é do domínio |
| `jobs` | índices `(status)` e `(import_id)` | Rodízio do worker; consulta por importação |
| `job_items` | índice `ix_job_items_claim (job_id, status, priority DESC, seq)` | Captura de itens; substitui o `(job_id, status)` simples |
| `provider_usage` | índices `(job_id, provider, operation)` e `(created_at)` | Custo por lote e por provedor; relatórios por período |

A definição exata de cada um (nome, colunas, predicado) é a de §5.6; se este resumo divergir dela, vale §5.6.

### Frases a acrescentar ou corrigir no texto do README §9 e vizinhos

- Em `jobs`: "Job pausado por orçamento (`PAUSED_BUDGET`) recebe `finished_at` e não volta a rodar; retomar é criar outro job sobre a mesma importação."
- Em `job_items`: "Status do item: `PENDING`, `RUNNING`, `DONE`, `SKIPPED`, `FAILED`, `WAITING_BUDGET`, `CANCELLED`. Item pago sem saldo fica `WAITING_BUDGET` e é terminal naquele job."
- Em `companies`: "`eligibility` aceita também `NOT_IN_REGISTRY` (CNPJ ausente do snapshot da Receita): a empresa encerra sem custo."
- Em `companies`: "Reimportar uma empresa a move para a importação mais recente (`import_id` é um só)."
- Em `domains`: "O FQDN canônico não tem `www.`; só o host é guardado."
- Em `jobs.counters`: "As chaves são as do catálogo fechado da spec 00 §10."
- Em `contacts` (ADR-0005): "`origin` é `IMPORT`, `SITE` ou `REGISTRY`. Contato `IMPORT` ou `REGISTRY` pertence à empresa; contato `SITE` pertence ao domínio. `looks_personal` e `deobfuscated` são marcações, não filtros: o contato marcado é validado e exportado; a supressão vale para qualquer origem."
- Em `company_domains` (ADR-0007): "`reasons` guarda códigos curtos (até 10) quando decide `RULE` ou `LLM`; só `HUMAN` grava texto livre (até 500 caracteres por item). Em domínio compartilhado só `HUMAN` confirma o vínculo; o LLM nunca cria vínculo."
- Em `registry_records` (ADR-0005): "Guarda só o domínio do e-mail cadastrado (sinal de domínio). O e-mail completo e os telefones 1 e 2 são gravados em `contacts` com `origin = REGISTRY`."
