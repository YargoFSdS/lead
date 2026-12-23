# Pedido t3-001 — entradas de N_STUBS da Fase 0

> Trilha: T3 · Data: 2026-12-23 · Status: aprovado pelo dono em 2026-12-23

**Arquivo:** `tests/unit/f0/test_stubs.py` (lista `N_STUBS`).

**Mudança:** remover as entradas de `evaluate_domains`, `build_search_provider` e `build_company_matcher`, que afirmam `NotImplementedError` e deixam de valer quando a T3 entrega o código real. Junto: tirar `DOMAIN_FREE` e `DOMAIN_PAID` de `PASSAGEM` e incluí-las em `ETAPAS_COM_HANDLER_REAL` de `tests/acceptance/f0/conftest.py`.

**Também aprovado:** remover de `tests/acceptance/t3/heuristica.feature` o cenário `@R11` "falha temporária de DNS sem nenhum vínculo decidido pede nova tentativa", que contradiz a decisão D3-2 da auditoria; o substituto está em `heuristica_auditoria.feature`.
