# Comece aqui

Mapa da documentação e o roteiro para sair do zero até o piloto usando subagentes.

## Mapa

| Documento | Para quê |
|---|---|
| `README.md` | Produto, arquitetura, decisões congeladas. Fonte da verdade. |
| `CLAUDE.md` | Regras que todo agente segue neste repositório |
| `docs/specs/00…09` | Uma spec por fase/trilha, com regras numeradas e cenários BDD |
| `docs/specs/_modelo-spec.md` | Formato obrigatório de spec |
| `docs/processo/01-fluxo-de-desenvolvimento.md` | Planejar → vermelho → verde → revisar → aprimorar, com portões |
| `docs/processo/02-bdd-e-tdd.md` | Como escrever cenários e testes |
| `docs/processo/03-subagentes-e-modelos.md` | Qual modelo faz o quê; briefs prontos |
| `docs/processo/04-revisao-de-codigo.md` | Severidades e checklists (geral, segurança, custo) |
| `docs/processo/05-padroes-de-codigo.md` | Estrutura de módulo, tipos, async, erros, logs, commits |
| `docs/processo/06-definicao-de-pronto.md` | Preparado e pronto, por tarefa, trilha e MVP |
| `docs/processo/07-git-e-worktrees.md` | Ramos, worktrees, merge, pedidos de mudança |
| `docs/processo/matriz-rastreabilidade.md` | Critério do README §17 → cenários → testes |
| `docs/templates/` | Plano de trilha, relatório de entrega, pedido de mudança, ADR |
| `docs/adr/` | Decisões novas com motivo (ADR-0003: decisões D01–D14 da Fase 0) |
| `docs/auditoria/` | Auditoria das specs e verificação pós-reconciliação (ressalvas abertas) |
| `docs/provider-contracts.md` | Mapeamentos de APIs de terceiros conferidos na doc oficial |
| `.claude/agents/` | planejador, implementador, corretor, revisor, revisor-seguranca, auditor-specs |
| `.claude/skills/ciclo-trilha/` | Orquestra o ciclo de uma trilha: `/ciclo-trilha T3` |

## Roteiro

### Dia 0 — documentação (feito por agentes fable)
1. Ler as specs e responder às seções "Questões ao dono" (o relatório da auditoria as reúne).
2. Marcar cada spec como `Status: aprovada`.
3. `git init` e primeiro commit (`docs/processo/07-git-e-worktrees.md`).

### Fase 0 — contratos (1 agente, revisão humana linha a linha)
```text
/ciclo-trilha F0
```
Em paralelo, o dono rotula 100 a 200 empresas em `tests/golden/domains.csv`.

### Fase 1 — trilhas
```text
Primeiro (ADR-0008): /ciclo-trilha T1   → depois /ciclo-trilha T2 (reduzida)
Onda A (em paralelo, um worktree cada): /ciclo-trilha T4 · T6 · T7
Onda B: /ciclo-trilha T3 · T5 · T8
```
A T1 vem antes de tudo porque a entrada principal é a lista exportada pelo RadarLead; a T2 reduzida (registro a partir da lista) vem logo depois. A onda A pode começar junto com a T1 se houver tempo de revisão. T4 e T6 entregam primeiro o marco 1 (fetcher seguro e DNS), que T3 usa.

### Fase 2 — integração e piloto
```text
/ciclo-trilha F2
```
Depois: preencher `.env` com chaves reais, `ALLOW_PAID_PROVIDERS=true`, piloto de 100 e de 1.000 empresas, relatório, ADRs das decisões do README §16.

## Onde o dono entra
Spec aprovada · plano aprovado · merge · questões marcadas "ao dono" · amostra rotulada · chaves e termos dos provedores · avaliação jurídica. Todo o resto roda com agentes.
