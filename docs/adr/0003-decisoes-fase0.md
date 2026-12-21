# ADR-0003 — Decisões que destravam a Fase 0 (D01–D14)

> Status: aceita · Data: 2026-12-21 · Origem: `docs/auditoria/2026-12-21-auditoria-specs.md` §6.1

## Contexto
As specs 01–09 foram escritas em paralelo sem a spec 00. A auditoria encontrou 15 bloqueios de contrato e 14 decisões do dono que precisam ser tomadas antes de congelar a Fase 0. Regra geral adotada para os bloqueios: **a spec 00 vence** na forma e nos nomes, e incorpora o que as trilhas precisam e ela ainda não tem.

## Decisão
O dono aceitou todas as recomendações da auditoria:

| # | Tema | Decisão |
|---|---|---|
| D01 | `companies.import_id` na reimportação: mover para a importação mais recente ou tabela de associação | Mover para a mais recente (já adotado por 00 e 01). Sem tabela nova. Registrar o efeito: job sobre lote antigo deixa de ver a empresa |
| D02 | CNPJ importado ausente do cadastro: encerra ou segue o funil gratuito | Encerrar sem custo como `NOT_IN_REGISTRY` (forma da 02), que é a leitura conservadora de AC03; a 00 §5.5 escreve `next_step=None` para esse caso. Manter `REGISTRY_LOAD_STALE` |
| D03 | Valores de `Eligibility` | `PENDING`, `ELIGIBLE`, `INELIGIBLE`, `NOT_IN_REGISTRY` (00) |
| D04 | Item pago sem saldo: `WAITING_BUDGET` terminal ou `PENDING` não reservável; e o job pausado conclui ou só recebe `finished_at` | `WAITING_BUDGET` (00): o resíduo fica visível em `progress` sem a T8 inferir. Job pausado permanece `PAUSED_BUDGET` com `finished_at` quando o gratuito acaba (07) |
| D05 | Quem escreve o SQL da fila e do orçamento, e com que assinaturas | Fase 0 escreve, em `app/repositories/`. Antes de congelar, a 00 incorpora o que a 07 precisa e ela não tem: filtro por job, exclusão de etapas pagas, token de posse, conclusão atômica com próximo item (B04) |
| D06 | "Cara de pessoa física": T4 ou T5; e os campos do contrato do classificador | T4 decide (já tem R24 e testes); remover `looks_personal`; acrescentar `structured_hint` e `site_registrable_domain` a `ExtractedContact` (B06) |
| D07 | Campos de `ContactScoreInput` e nome da função de score | Campos da 05; nome `score_contact -> int` (B07) |
| D08 | Divisão da revisão manual: T1 lê, T8 valida e aplica | Confirmar; a 00 ganha o caminho fixo e os tipos (B09) |
| D09 | Exclusão do crawl: coluna `crawl_lease_until` ou `exclusive` em memória | `exclusive` (README §9 vence: sem coluna nova). `mark_crawled` só depois de terminar; worker que morre no meio não deixa o domínio marcado |
| D10 | `www.` faz parte do FQDN canônico | Remover (00). Corrigir cenário da T1 |
| D11 | Tarifa do matcher: por chamada ou por token | Por chamada para reservar e estimar; custo real por `report_usage`. Operações `search`/`match`/`verify` (B13) |
| D12 | Erro de arquivo inteiro e reimportação concorrente em `imports` | `rejected_report` continua lista `{line, reason}`; erro de arquivo é `AppError IMPORT_*` com `imports.status = FAILED` e uma entrada `{line: 0, reason}`. Índice único `(kind, sha256)`: aceitar (acréscimo pequeno ao README §9) |
| D13 | Catálogo de contadores do job e quem incrementa cada um | Catálogo da 00, completado com as chaves que as métricas do README §15 exigem (B14) |
| D14 | Restrição de saída de rede do worker | Fase 0, no Compose. Se não for viável no MVP, registrar como risco aceito antes do piloto |

## Consequências
- A spec 00 incorpora os tipos, campos e funções listados nos bloqueios B01–B15.
- As specs 01–09 e seus `.feature` são ajustados para os nomes da spec 00.
- README §9 recebe os acréscimos pequenos aceitos (índice único `imports(kind, sha256)` e as colunas de controle que a spec 00 introduziu).
- As 48 questões que "podem esperar" (auditoria §6.2) continuam abertas e são revistas antes da trilha correspondente começar.
