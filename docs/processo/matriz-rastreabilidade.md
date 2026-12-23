# Matriz de rastreabilidade

Liga cada critério de aceitação do README §17 aos cenários que o provam. Atualizada pelo `implementador` ao fim de cada trilha e conferida pelo `auditor-specs`.

## Critérios do README §17

Cada critério tem um cenário de integração em `tests/integration/features/criterios_aceitacao.feature` (tag `@ACnn`) e é provado em unidade pelos cenários das trilhas indicadas.

| # | Critério (README §17) | Integração (F2) | Trilhas que provam | Estado |
|---|---|---|---|---|
| AC01 | Importar e reimportar 1.000 empresas sem duplicação | `@AC01` | T1 `importacao_empresas.feature` ("importar e reimportar 1.000 empresas sem duplicação", "reimportação não apaga campos"); T1 `importacao_radarlead.feature` ("reexportar o mesmo nicho") | provado (T1, 2026-12-22) |
| AC02 | Entradas inválidas sem derrubar o lote | `@AC02` | T1 `importacao_empresas.feature` ("entradas inválidas são relatadas sem derrubar o lote"); T1 `importacao_radarlead.feature` ("lead sem CNPJ é rejeitado sem derrubar o lote") | provado (T1, 2026-12-22) |
| AC03 | Empresas não ativas encerradas sem chamada paga | `@AC03` | T2 `etapa_registry.feature`; T2 `registro_da_lista.feature` (carga que alimenta o registro) | verde (T2, 2026-12-23) — ver `docs/entregas/t2.md` |
| AC04 | Passada gratuita no lote inteiro e estimativa antes da paga | `@AC04` | T7 `estimativa.feature`, T8 `api_jobs.feature` | provado (estimativa T7, API T8, 2026-12-22) |
| AC05 | Progresso e custo por job | `@AC05` | T7 `estados_do_job.feature` (contadores e custo por job), T8 `api_jobs.feature` | provado (contadores e custo T7, API T8, 2026-12-22) |
| AC06 | Recuperar após falha ou reinicialização | `@AC06` | T7 `fila_e_posse.feature`, `retomada_e_desligamento.feature` | provado (T7, 2026-12-22) |
| AC07 | Pausar chamadas pagas ao atingir o orçamento | `@AC07` | T7 `orcamento.feature` | provado (T7, 2026-12-22) |
| AC08 | Confirmar domínio só com evidência; nunca agregador ou compartilhado | `@AC08` | T3 `confirmacao_vinculo.feature`, `ordem_resolucao.feature`; T3 `confirmacao_vinculo_auditoria.feature`, `ordem_resolucao_auditoria.feature` (pendentes de aprovação, Q2) | verde (T3, 2026-12-23; revisão pendente) |
| AC09 | Um crawl por domínio e uma verificação por e-mail na validade | `@AC09`, `@AC09b` | T4 `etapa_contacts.feature` (o crawl por domínio, `@AC09`), T6 `verificacao_email_paga.feature` | provado (crawl por domínio T4, verificação por e-mail T6, 2026-12-22) |
| AC10 | Não exportar hipotéticos nem suprimidos; exportar a origem de cada contato (ADR-0005) | `@AC10` | T8 `exportacao_contatos.feature`, `supressao.feature`; T2 `sinal_dominio.feature` (suspenso, ADR-0008, PM5); T1 (parte de importação) `privacidade_importacao.feature` ("contato suprimido não entra pela importação"), `importacao_radarlead.feature` ("contato suprimido não entra pela lista do RadarLead") | provado (importação T1; exportação e supressão T8, 2026-12-22; R20 corrigida no commit 871f8fe) — ver `docs/entregas/t8.md` |
| AC11 | Exibir origem, departamento, status e data | `@AC11` | T8 `exportacao_contatos.feature`, T5 `classificacao_contatos.feature` | provado (departamento T5, exibição T8, 2026-12-22) |
| AC12 | Validar telefone sem alegar atividade | `@AC12` | T6 `validacao_telefone.feature`, `validacao_telefone_etapa.py` | provado (T6, 2026-12-22) |
| AC13 | Exportar CSV e passar nos testes | `@AC13` | T8 `exportacao_contatos.feature` | verde (T8, 2026-12-22) |
| AC14 | Precisão de domínio ≥ 95% na amostra rotulada | `@AC14` | T3 `avaliacao.feature` | cenários verdes (T3, 2026-12-23); a precisão real depende da amostra rotulada do dono (`tests/golden/`, fora do git), não provada pelos testes |
| AC15 | Custo por contato útil medido antes de escalar | `@AC15`, `@AC15b` | F2 `metricas_piloto.feature` | especificado |

Estados: especificado → vermelho (steps ativos) → verde (passando) → aceito (piloto).

## Estado da Fase 0 (2026-12-21)

Entrega em `docs/entregas/f0.md`. `make lint type test`: 1074 testes verdes (revisão final; eram 941 na F0-45); cobertura 98,25% (era 97,68%); `make test-unit` (669) verde sem Docker.

| Trilha | Cenários | Estado |
|---|---|---|
| f0 (7 arquivos, 107 cenários) | `tests/acceptance/f0/` | verde |
| t2 a t8, integração | `tests/acceptance/t*/`, `tests/integration/` | especificado (steps das trilhas ainda não ativos; a F0 entrega os steps compartilhados e os stubs). T1: ver "Estado da T1" abaixo |

AC01 e AC02 provados pela T1 (2026-12-22). AC10 com a parte de importação provada. Os demais seguem "especificado" até as trilhas T2 a T8.

## Estado da T3 (2026-12-23)

Entrega em `docs/entregas/t3.md` (verificação final, T3-50). Com a suíte completa (`tests/unit` e `tests/acceptance`), a T3 tem 77 cenários de aceite em 9 arquivos `.feature` (incluindo os 9 da auditoria de 2026-12-22, em três arquivos `*_auditoria.feature`, ainda sem aprovação do dono, Q2), todos verdes. A única falha da suíte é a conhecida da F0 (`test_r5_options_invalidas_com_workers_concorrentes_sem_impasse`), aceita pelo dono. Cobertura T3 por diretório: domain_discovery 97,5%, company_matching 99,2%, providers/search 97,8%, providers/llm 98,6% (linhas).

AC08 e AC14 em "verde": o AC14 (precisão ≥ 95%) não está provado pelos testes; depende da amostra rotulada do dono (`eval-domains`, fora do git).

## Estado da T6 (2026-12-22)

Entrega em `docs/entregas/t6.md`. `uv run pytest tests/unit tests/acceptance`: 2074 passam, 1 pulado (`@pendente`, T8). Cenários de `tests/acceptance/t6/`: 66 de 66 verdes (178 casos coletados). Cobertura dos pacotes da T6: 99%. Decisão pendente do dono: M4 do revisor-seguranca (muda a R15). Pendência de core: regex `_ELEVEN_DIGITS` de `app/core/logging.py` mascara trechos de UUID.

| Arquivo | Cenários | Verdes | Estado |
|---|---|---|---|
| `resolvedor_dns.feature` | 13 | 13 | verde |
| `validacao_telefone.feature` | 9 | 9 | verde |
| `validacao_email_gratuita.feature` | 19 | 19 | verde |
| `verificacao_email_paga.feature` | 25 | 25 | verde |

## Estado da T1 (2026-12-22)

Entrega em `docs/entregas/t1.md` (rascunho). `make lint type test`: 1577 passam, 3 falham (`@R16`, T1-20, bloqueada pelo pedido `t1-001`), 1 pulado (`@pendente`, T8). Cenários de `tests/acceptance/t1/`: 57 de 61 verdes.

| Arquivo | Cenários | Verdes | Estado |
|---|---|---|---|
| `importacao_empresas.feature` | 23 | 21 | 2 vermelhos (`@R16`, T1-20) |
| `importacao_radarlead.feature` | 18 | 17 | 1 vermelho (`@R16`, T1-20) |
| `decisoes_revisao.feature` | 12 | 11 | 1 pendente (`@pendente`, T8) |
| `privacidade_importacao.feature` | 8 | 8 | verde |

## Estado da T5 (2026-12-22)

Entrega em `docs/entregas/t5.md`. `make lint type`: verdes. `tests/unit` + `tests/acceptance` com banco: 4366 passam, 1 pulado. Cobertura da trilha: 100% de linhas em `app/services/classification` e `app/services/scoring`; 100% de ramos em `score.py`.

| Arquivo | Cenários | Verdes | Estado |
|---|---|---|---|
| `classificacao_contatos.feature` | 8 (107 casos) | 8 | verde |
| `score_contato.feature` | 9 (68 casos) | 9 | verde |

Regras R1 a R21: 21 de 21 citadas em testes da trilha. AC11 parcial: departamento provado pela T5; a exibição (origem, departamento, status e data) fica com a T8.

## Estado da T7 (2026-12-22)

Entrega em `docs/entregas/t7.md`. Os oito `.feature` de `tests/acceptance/t7/` (107 cenários) estão ativos e verdes; `tests/unit/t7` e `tests/acceptance/t7`: 444 passam; cobertura de `app/worker`: 97%. AC06 e AC07 provados; AC04 (estimativa) e AC05 (contadores e custo) provados no worker, com a parte da API pendente na T8. A T7 também cobre R1 a R26 da spec 07 (cada regra citada em ao menos um teste) e, indiretamente, a parte de execução de AC03 e AC09 (ritmo, posse e retry usados pelas etapas das outras trilhas).

## Estado da T2 (2026-12-23)

Entrega em `docs/entregas/t2.md` (versão reduzida pelo ADR-0008; Parte II da spec 02 suspensa). `make lint type` (`ruff check`, `ruff format --check` e `mypy --strict app`) verdes. `tests/unit` + `tests/acceptance` com banco: 8159 passam, 5 pulados e 1 falha conhecida e aceita (`test_r5_options_invalidas_com_workers_concorrentes_sem_impasse`, da F0). Cobertura de `app/services/registry`: 98%. AC03 provado.

| Arquivo | Cenários | Verdes | Estado |
|---|---|---|---|
| `registro_da_lista.feature` | 14 | 14 | verde |
| `etapa_registry.feature` | 13 | 13 | verde |
| `carga_receita.feature` | 15 | — | suspenso (ADR-0008, PM5) |
| `sinal_dominio.feature` | 10 | — | suspenso (ADR-0008, PM5) |
| `contatos_cadastro.feature` | 13 | — | suspenso (ADR-0008, PM5) |

Regras da Parte I cobertas por testes fora dos `.feature` suspensos: R10, R12, R13, R14, R16 e R17 a R22 (exigidas por I.13).

## Inventário de cenários por trilha

Gerado por `grep`; regerar com o comando no fim desta página.

| Trilha | Arquivo | Cenários |
|---|---|---|
| f0 | `tests/acceptance/f0/configuracao.feature` | 16 |
| f0 | `tests/acceptance/f0/migracao.feature` | 8 |
| f0 | `tests/acceptance/f0/normalizadores.feature` | 11 |
| f0 | `tests/acceptance/f0/pipeline_stubs.feature` | 13 |
| f0 | `tests/acceptance/f0/privacidade_logs.feature` | 7 |
| f0 | `tests/acceptance/f0/repositorios.feature` | 47 |
| f0 | `tests/acceptance/f0/steps_compartilhados.feature` | 5 |
| t1 | `tests/acceptance/t1/decisoes_revisao.feature` | 12 |
| t1 | `tests/acceptance/t1/importacao_empresas.feature` | 23 |
| t1 | `tests/acceptance/t1/importacao_radarlead.feature` | 18 |
| t1 | `tests/acceptance/t1/privacidade_importacao.feature` | 8 |
| t2 | `tests/acceptance/t2/carga_receita.feature` | 15 (suspenso, ADR-0008, PM5) |
| t2 | `tests/acceptance/t2/contatos_cadastro.feature` | 13 (suspenso, ADR-0008, PM5) |
| t2 | `tests/acceptance/t2/etapa_registry.feature` | 13 |
| t2 | `tests/acceptance/t2/registro_da_lista.feature` | 14 |
| t2 | `tests/acceptance/t2/sinal_dominio.feature` | 10 (suspenso, ADR-0008, PM5) |
| t3 | `tests/acceptance/t3/avaliacao.feature` | 8 |
| t3 | `tests/acceptance/t3/busca_paga.feature` | 12 |
| t3 | `tests/acceptance/t3/confirmacao_vinculo.feature` | 14 |
| t3 | `tests/acceptance/t3/confirmacao_vinculo_auditoria.feature` | 1 (pendente de aprovação, Q2) |
| t3 | `tests/acceptance/t3/heuristica.feature` | 8 |
| t3 | `tests/acceptance/t3/heuristica_auditoria.feature` | 1 (pendente de aprovação, Q2) |
| t3 | `tests/acceptance/t3/matcher_llm.feature` | 15 |
| t3 | `tests/acceptance/t3/ordem_resolucao.feature` | 11 |
| t3 | `tests/acceptance/t3/ordem_resolucao_auditoria.feature` | 7 (pendente de aprovação, Q2) |
| t4 | `tests/acceptance/t4/etapa_contacts.feature` | 22 |
| t4 | `tests/acceptance/t4/extracao_contatos.feature` | 25 |
| t4 | `tests/acceptance/t4/fetcher_seguro.feature` | 36 |
| t4 | `tests/acceptance/t4/robots_e_crawl.feature` | 23 |
| t5 | `tests/acceptance/t5/classificacao_contatos.feature` | 21 |
| t5 | `tests/acceptance/t5/score_contato.feature` | 18 |
| t6 | `tests/acceptance/t6/resolvedor_dns.feature` | 13 |
| t6 | `tests/acceptance/t6/validacao_email_gratuita.feature` | 19 |
| t6 | `tests/acceptance/t6/validacao_telefone.feature` | 9 |
| t6 | `tests/acceptance/t6/verificacao_email_paga.feature` | 23 |
| t7 | `tests/acceptance/t7/estados_do_job.feature` | 17 |
| t7 | `tests/acceptance/t7/estimativa.feature` | 9 |
| t7 | `tests/acceptance/t7/fila_e_posse.feature` | 9 |
| t7 | `tests/acceptance/t7/limites_de_taxa.feature` | 15 |
| t7 | `tests/acceptance/t7/orcamento.feature` | 23 |
| t7 | `tests/acceptance/t7/retomada_e_desligamento.feature` | 8 |
| t7 | `tests/acceptance/t7/retry_e_erros.feature` | 12 |
| t7 | `tests/acceptance/t7/semeadura_e_encadeamento.feature` | 14 |
| t8 | `tests/acceptance/t8/api_autenticacao_erros.feature` | 14 |
| t8 | `tests/acceptance/t8/api_imports.feature` | 8 |
| t8 | `tests/acceptance/t8/api_jobs.feature` | 16 |
| t8 | `tests/acceptance/t8/exportacao_contatos.feature` | 40 |
| t8 | `tests/acceptance/t8/revisao_manual.feature` | 14 |
| t8 | `tests/acceptance/t8/supressao.feature` | 15 |
| features | `tests/integration/features/criterios_aceitacao.feature` | 17 |
| features | `tests/integration/features/metricas_piloto.feature` | 5 |
| features | `tests/integration/features/provedores_pagos.feature` | 6 |

**Total:** 761 cenários. Antes da T2 e da T3 eram 739 (721 da tabela antes desta atualização + 18 de `importacao_radarlead.feature`, que faltava na tabela; os 721 são 706 anteriores + 5 do ADR-0006 em `configuracao.feature` + 5 de `steps_compartilhados.feature`, que a matriz não listava; a linha `www.www.empresa.example` entra como exemplo de um Esquema e não altera a contagem; + 5 do ADR-0007 em `repositorios.feature`, abaixo). Em 2026-12-23 entram 14 de `registro_da_lista.feature` (T2) e a T3 passa de 69 para 77 (+7 de `ordem_resolucao_auditoria`, +1 de `heuristica_auditoria`, +1 de `confirmacao_vinculo_auditoria`, −1 do `@R11` antigo de `heuristica.feature`, removido por decisão do dono; ver "Estado da T3"). Os 38 cenários dos três `.feature` suspensos da T2 seguem contados e marcados.

### Cenários do ADR-0007 (`repositorios.feature`, novos em 2026-12-21, aguardando aprovação do dono)

| Decisão | Regra | Cenário | Estado |
|---|---|---|---|
| D1 | `@R26` | em domínio compartilhado só a decisão humana confirma o vínculo (Esquema, 3 exemplos) | especificado |
| D2 | `@R26` | IA não decide sobre vínculo rebaixado por domínio compartilhado | especificado |
| D4 | `@R26` | evidência de outro domínio não é aceita no vínculo | especificado |
| D5 | `@R26 @R34` | evidência anexada depois da decisão da IA conta como nova mesmo sem o relógio avançar | especificado |
| D9 | `@R17 @privacidade` | suprimir o segundo valor funde as evidências que ficaram com o mesmo trecho | especificado |

D3, D6, D7, D8, D10 e as corridas de D1 não têm cenário: são cobertos pelos testes `[db]` da spec 00 §8 (`test_repositories_extra.py`). O cenário de D1 reforça, no repositório, o critério AC08 ("nunca confirmar agregador ou domínio compartilhado"), que continua provado pela T3.

```bash
# regerar a contagem
for f in $(find tests -name '*.feature' | sort); do echo "$f $(grep -cE '^\s*(Cenário|Esquema do Cenário):' $f)"; done
```
