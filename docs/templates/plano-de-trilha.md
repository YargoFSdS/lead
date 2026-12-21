# Plano — <Tn> <nome da trilha>

> Spec: `docs/specs/NN-*.md` · Planejador: fable · Data: AAAA-MM-DD · Status: rascunho | aprovado

## Resumo
Duas ou três frases: o que a trilha entrega e em que ordem.

## Dependências
- Da Fase 0: …
- De outras trilhas (via fake até a entrega): …

## Tarefas

### <Tn>-01 — Ativar cenários BDD (vermelhos)
- **Regras:** todas
- **Cenários:** `tests/acceptance/<tn>/*.feature`
- **Arquivos:** `tests/acceptance/<tn>/test_*.py`
- **Modelo:** haiku
- **Pronto quando:** todos os cenários coletados e falhando por `NotImplementedError` do stub.
- [ ] feita

### <Tn>-02 — <regra ou função>
- **Regras:** R1, R2
- **Cenários:** `<arquivo>.feature`: "<nome do cenário>"
- **Testes unitários:**
  - `<entrada>` → `<saída>`
  - `<caso de borda>` → `<saída>`
- **Arquivos:** `app/services/<modulo>/rules.py`, `tests/unit/<tn>/test_rules.py`
- **Modelo:** haiku
- **Paralela com:** <Tn>-03
- **Pronto quando:** testes verdes + `make lint type test`.
- [ ] feita

## Dúvidas para o dono
| # | Dúvida | Proposta do planejador |
|---|---|---|

## Riscos
| Risco | Mitigação |
|---|---|
