# ADR-0001 — Registrar decisões em ADRs

> Status: aceita · Data: 2026-12-21

## Contexto
O README §4 congela as decisões da v2. Novas decisões vão surgir na Fase 0, nas trilhas e no piloto (README §16), e precisam de motivo rastreável.

## Decisão
O README §4 continua sendo a tabela-resumo. Toda decisão nova que mude contrato, dependência, provedor ou limiar ganha um ADR em `docs/adr/` (modelo em `docs/templates/adr.md`) e uma linha no §4.

## Consequências
Decisões do piloto (Playwright, LLM na classificação, provedor de busca, segundo worker) entram como ADRs com os números do relatório.
