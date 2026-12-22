# Pedido de mudança em arquivo congelado

> Trilha: T4 · Data: 2026-12-22 · Status: aplicado (aprovado pelo dono em 2026-12-22, proposta recomendada)

## Arquivo(s)
`tests/acceptance/f0/test_pipeline_stubs.py` (apenas o .py; nenhum .feature muda).

## Mudança pedida
Fixar o handler de passagem de CONTACTS só neste módulo, sobrescrevendo a fixture `handlers`:
```diff
+import pytest
+from app.domain.ports import StepHandler
+from app.services._stub import PassThroughHandler
+from app.wiring import build_handlers
+
+@pytest.fixture
+def handlers(deps: Deps) -> dict[Step, StepHandler]:
+    todos = build_handlers(deps)
+    todos[Step.CONTACTS] = PassThroughHandler(Step.CONTACTS)
+    return todos
```

## Por quê
O cenário "passada paga percorre as seis etapas com stubs sem gastar" espera CONTACTS DONE para a empresa "Exemplo Filial", que não tem domínio confirmado. O handler real devolve SKIPPED (NO_CONFIRMED_DOMAIN), correto pela spec 04, mas o cenário F0 é de stubs.

## Impacto em outras trilhas
Nenhum. `app/wiring.py` e o `conftest.py` não mudam; o comportamento real é coberto em `tests/acceptance/t4`.

## Alternativa sem mudar o congelado
Editar o .feature (proibido) ou deixar o cenário vermelho.
