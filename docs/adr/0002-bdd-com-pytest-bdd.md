# ADR-0002 — Cenários de aceite com pytest-bdd em português

> Status: aceita · Data: 2026-12-21

## Contexto
As trilhas são implementadas por subagentes baratos. Precisamos de critérios de aceite executáveis, legíveis pelo dono e impossíveis de reinterpretar.

## Decisão
Cenários em Gherkin com `# language: pt`, executados por `pytest-bdd>=8` (que suporta localização), em `tests/acceptance/<tn>/`. Dependência apenas de desenvolvimento. Cenários aprovados são contrato: o implementador não os edita.

## Alternativas consideradas
| Alternativa | Por que não |
|---|---|
| behave | Runner separado do pytest; perde fixtures, respx e cobertura únicas |
| Só pytest | Critério de aceite menos legível para o dono e mais fácil de o agente "ajustar" |

## Consequências
Mais um passo por tarefa (steps). Ganha rastreabilidade regra → cenário → código.
