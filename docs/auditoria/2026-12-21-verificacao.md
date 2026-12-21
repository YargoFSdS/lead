# Verificação pós-reconciliação — 2026-12-21

> Escopo: B01–B15 da auditoria `2026-12-21-auditoria-specs.md`, bloqueios novos da reconciliação, as três regras acrescentadas pela 07 e os cenários pendentes de aprovação.
> Método: só leitura. Spec 00: §5 (menos as tabelas de colunas de §5.6), §6, §9.1–9.2 e §10. Specs 01–09: §4, §5, §12 e Questões; 07 também §6. Demais seções e `.feature` conferidos por busca textual. Nenhuma spec foi editada. Relatório do agente `auditor-specs` (fable), gravado pelo orquestrador.

## 0. Resultado

**PRONTO COM RESSALVAS.**

| Nível | Quantidade |
|---|---|
| BLOQUEIO novo | 0 |
| AJUSTE | 13 |
| NOTA | 7 |

B01–B15: 13 resolvidos, 2 parciais (B09, B15), nenhum aberto.

Ressalvas para congelar a spec 00:
1. Dono aprova a 00 e os `.feature` de `f0`.
2. A 00 incorpora as três regras da 07 (seção 3) e fecha V06.
3. A 00 decide V04 (defeito de cabeçalho) e V05 (cancelar job já cancelado).

Ressalvas antes de a trilha correspondente começar: V01 (T7), V02 (T8), V03 (T3), V09 (T4, T5), V10 (Fase 2).

## 1. B01–B15

| # | Estado | Evidência na 00 | Evidência nas trilhas | Resíduo |
|---|---|---|---|---|
| B01 | RESOLVIDO | §5.4.10, §5.5 | 07 R7; 02 §4; 04 R34; 06 §4; 03 §4 | — |
| B02 | RESOLVIDO | §5.4.8, §5.2 | 07 R13–R15; 03 §4; 06 §4 | V06, V07 |
| B03 | RESOLVIDO | §5.1.3 | 07 §4, R9, R10, §10; 04 §4; 06 §5.4; 03 §4 | — |
| B04 | RESOLVIDO | §5.7 `job_items.py`, `jobs.py`; R29 | 07 §4, R4, R5 | V01 |
| B05 | RESOLVIDO | §5.4.1 `needs_js`; §5.4.6 | 03 §4; 04 §4, R10 | — |
| B06 | RESOLVIDO | §5.4.1 `ExtractedContact`; §5.4.7 | 04 §4, R32; 05 §4, §2 | V09 |
| B07 | RESOLVIDO | §5.4.1 `ContactScoreInput`; §5.4.11 | 05 §5; 08 R17 | — |
| B08 | RESOLVIDO | §5.1.5; §5.4.7; §5.7 `add_suppression` | 01 §4; 06 §4; 08 §5.4 | — |
| B09 | PARCIAL | §5.6 `imports`; §5.7; §5.9 | 01 §4, §5, R13, R18–R20; 08 §4 | V04 |
| B10 | RESOLVIDO | §5.1.6; §5.1.3 | 01 §4, R2, R7, §13 | — |
| B11 | RESOLVIDO | §5.2; §5.5 | 02 §4, §12, §13 | — |
| B12 | RESOLVIDO | §5.1.2 `monotonic`; §5.4.9 | 07 R20, R25; 04 R30; 06 §4 | — |
| B13 | RESOLVIDO | §5.3 `OPERATION_*` | 03 §4; 06 §4; 07 R17 | — |
| B14 | RESOLVIDO | §5.3.1; §10 | 02, 03, 04, 06, 07, 09: toda chave está no catálogo | — |
| B15 | PARCIAL | §5.9 `estimate_job`, `cancel_job`, `build_router` | 07 §5, R12, R17; 08 §4, §5.1 | V05 |

## 2. Achados novos

### 2.1 Conferências sem divergência

- Contadores × 00 §10: nenhuma chave fora do catálogo é usada como contador. Pedidos de chave nova: `matcher.gate_downgraded`, `matcher.injection_suspected` (03 P4), `crawl.home_unavailable`, `contacts.truncated` (04 §12.1).
- As 26 funções de repositório citadas pela 07 existem na 00 §5.7 com a mesma assinatura.
- `record_usage`/`settle_usage`, `build_deps`, `build_handlers`, `run_until_idle`, códigos de erro, fakes e fixtures conferem.

### 2.2 Ajustes

- **V01** `07:§4` — importa `ClaimedItem`/`SeedCompany` de `app.domain.models` e `Clock`/`Deps` de `app.domain.ports`; na 00 são `app.repositories.types`, `app.core.clock`, `app.domain.deps`.
- **V02** `08:§4` — `get_link_by_id`, `decide_link`, `recompute_company_domain_state` estão em `app/repositories/company_domains.py`, não `domains`.
- **V03** `03:§4, §12 P1, §13, Q12` — a 00 já tem a exceção da zona cinzenta em `decide_link`; a 03 ainda a trata como pendente e autoriza 8 cenários vermelhos.
- **V04** `01:R15, Q6 × 00:§5.6 × D12` — defeito de cabeçalho: a 00/D12 grava `imports` `FAILED`; a 01 não cria registro. Dono decide.
- **V05** `08:R9 × 00:§5.9` — cancelar job já `CANCELLED`: 200 (08) ou 409 (00). Recomendação: 200, como a 08.
- **V06** `00:§5.7` — item pago `RUNNING` com posse vencida em job `PAUSED_BUDGET` ou `CANCELLED` nunca sai de `RUNNING`. `park_paid_items`/`cancel_open_items` devem tratar também `RUNNING` vencido; alinhar condição de fim entre 00 §5.2/§5.9 e 07 R15.
- **V07** `07:R12c, R15 × 00:§5.7` — corrida entre `schedule_retry`/`complete_item` e `cancel_job`/pausa. Mover a regra para dentro de `schedule_retry` com leitura do job `FOR SHARE`.
- **V08** `t7/*.feature` — faltam cenários para "job pausado com semeadura incompleta continua semeando" e para a regra pós-`schedule_retry`.
- **V09** `04:§4, 05:§4` — `page_kind` é `PageKind | None = None` na 00.
- **V10** `09:§5 it_deps` — `budget` e `rate_limits` construídos com `SystemClock`; fixtures `async def` contra 00 §9.1.
- **V11** `07:R3, R17` — citar a ordem de semeadura literal da 00: `(cnpj_root, is_head DESC, cnpj)`.
- **V12** `00:§5.7 decide_link × 03` — reavaliação por regra pode rebaixar vínculo `CONFIRMED` por LLM e deixar a empresa `CONFIRMED` sem vínculo confirmado. Declarar que a regra não rebaixa `CONFIRMED` por LLM sem evidência nova; acrescentar cenário.
- **V13** `04:R34` — 3 domínios × 270 s > `STEP_TIMEOUT_SECONDS = 330`. Registrar como limitação aceita ou limitar tempo por execução.

### 2.3 Notas

- **N1** `07:§12` — `ProviderUsageRow` existe (00 §5.6).
- **N2** referências de seção trocadas em 07, 09, 04, 03 (Settings §5.1.1, logging §5.1.4; D04/D10 na 03).
- **N3** `00:§6 R26` — enunciado não menciona a exceção; registro de mudanças diz "cenário a acrescentar", mas já existe.
- **N4** `07:§7, §4` — "lista de provedores pagos permitidos" não existe; `JobEstimate.assumptions` é `tuple`.
- **N5** `t8/api_jobs.feature` — progresso com `PENDING` e `WAITING_BUDGET` simultâneos em `DOMAIN_PAID`; vale como teste de leitura.
- **N6** `09:§5` — fixture `fakes` com mesmo nome e outro tipo da 00 §9.1.
- **N7** `t6, t7, t8, f0` — mudanças sem marca de novo/reescrito.

## 3. As três regras acrescentadas pela 07

| Regra | Compatível com a 00? | Recomendação |
|---|---|---|
| Job `PAUSED_BUDGET` com `seeded_at` nulo continua sendo semeado | Sim; sem ela o job pausado nunca termina | Incorporar em 00 §5.4.8 e §5.2; cenário (V08) |
| Após `schedule_retry`: job `CANCELLED` → `cancel_open_items`; item pago em job pausado → `park_paid_items` | Sim; cobre lacuna real | Incorporar dentro de `schedule_retry`, com trava (V07) e V06 |
| `DOMAIN_PAID` em `WAITING_BUDGET` não gera etapa posterior | Sim; 00 §5.4.10 já diz | Explicitar a consequência: contatos importados dessa empresa não são validados neste job (07 Q8) |

## 4. Cenários que aguardam aprovação do dono

| Arquivo | Cenários |
|---|---|
| `f0/repositorios.feature` | Dois @R26 da zona cinzenta; quatro @R29; dois @R31 |
| `f0/pipeline_stubs.feature` | Dois @R28; dois @R30 |
| `t1/importacao_empresas.feature` | Novo: CLI com arquivo ilegível. Alterados: motivos de rejeição, domínio sem `www.`, avisos no log |
| `t2/carga_receita.feature` | Novos: código de situação desconhecido; CLI com diretório sem arquivos |
| `t2/etapa_registry.feature` | Novo: segunda execução sem mudança. Substituído: indicador de matriz |
| `t3/avaliacao.feature` | Arquivo inteiro reescrito (8 cenários) |
| `t4/fetcher_seguro.feature` | Novo: falha como `FetchStatus`. Alterados: user agent vazio; robots indisponível |
| `t4/etapa_contacts.feature` | Novo: crawl interrompido não marca o domínio |
| `t4/robots_e_crawl.feature`, `extracao_contatos.feature` | Alterados: Crawl-delay; fontes `PAGE_TEXT`/`STRUCTURED_DATA` |
| `t5/classificacao_contatos.feature` | Alterados: `rule_id` em `UNKNOWN`; linha `OTHER`; rótulo gigante virou dois |
| `t6/*`, `t7/*`, `t8/*` | Realinhados sem marca: tratar os 12 arquivos como pendentes |

## 5. Ordem sugerida

1. Dono decide V04, V05 e 07 Q8/Q9.
2. A 00 recebe: as três regras (seção 3), V06, V07, V05, V04 e N3.
3. Specs 03, 04, 05, 07, 08 e 09 recebem V01–V03, V09–V11, V13 e as notas.
4. Cenários de V08 e V12 acrescentados; dono aprova a 00 e `f0`, depois os `.feature` das trilhas.
