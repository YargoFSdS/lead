# ADR-0004 — Ressalvas da verificação pós-reconciliação

> Status: aceita · Data: 2026-12-21 · Origem: `docs/auditoria/2026-12-21-verificacao.md`

## Decisão
O dono aceitou as recomendações:

| # | Tema | Decisão |
|---|---|---|
| V04 | Arquivo com defeito de cabeçalho | Grava `imports.status = FAILED` com `rejected_report = [{line: 0, reason: IMPORT_*}]`, como no ADR-0003 D12. A spec 01 se alinha à 00. |
| V05 | Cancelar job já `CANCELLED` | HTTP 200 (idempotente). 409 só para os demais estados terminais. A 00 adota o texto da 08. |
| 07 Q9 | Job `PAUSED_BUDGET` com semeadura incompleta | Continua sendo semeado (só etapas gratuitas rodam); recebe `finished_at` quando não restar item gratuito aberto e a semeadura terminar. |
| 07 Q8 | `DOMAIN_PAID` em `WAITING_BUDGET` | Não gera etapa posterior naquele job; os contatos importados da empresa não são validados nele. Consequência explícita na 00. |

Também aceitas as correções técnicas V06 (itens `RUNNING` com posse vencida em job pausado/cancelado são estacionados/cancelados), V07 (regra pós-retry dentro de `schedule_retry`, com leitura do job `FOR SHARE`) e V12 (regra não rebaixa vínculo `CONFIRMED` por LLM sem evidência nova).

## Ajustes de fechamento (orquestrador)
- A varredura `cancel_open_items(None)` cobre todo job fora de {`RUNNING`, `PAUSED_BUDGET`}, inclusive `FAILED`/`COMPLETED*` com item órfão (spec 07 Q8).
- Erro de arquivo no meio da leitura grava as contagens do que já foi gravado (spec 01 R15); a spec 00 remete à 01.
- Rebaixamento de confirmação do LLM exige as duas condições: motivo da tabela da spec 03 R55 **e** evidência nova ligada ao vínculo (guarda da spec 00). `decide_link` recalcula a empresa com `force=True` (spec 03 P6/Q17 fechados).
