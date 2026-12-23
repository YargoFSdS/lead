# Pedido t2-001: testes de stub da Fase 0 com o handler real da etapa REGISTRY

> Trilha: T2 · Data: 2026-12-23 · Status: aprovado pelo dono em 2026-12-23

## Arquivo(s)
Testes da Fase 0, fora dos caminhos da T2 (nenhum `.feature` muda, nenhum código de `app/` congelado muda):

- `tests/unit/f0/test_stubs.py`
- `tests/acceptance/f0/conftest.py`

## Mudança pedida

1. `tests/unit/f0/test_stubs.py`, lista `N_STUBS`: remover a entrada de `load_registry` (a função deixa de levantar `NotImplementedError`).

```diff
 N_STUBS: list[tuple[str, str, str, Callable[[Callable[..., Any], Deps], Any]]] = [
-    (
-        "app.services.registry.loader",
-        "load_registry",
-        "T2",
-        lambda f, d: f(d, directory=Path("."), snapshot="2026-12"),
-    ),
     (
         "app.services.domain_discovery.evaluation",
```

As linhas de `ASSINATURAS` para `load_registry` e `registry.handler.build_handler` ficam; `test_handler_registry_tem_etapa_registry` e `test_passagem_sem_deps_nao_toca_banco` ficam como estão (continuam verdes).

2. `tests/acceptance/f0/conftest.py`: incluir `Step.REGISTRY` em `ETAPAS_COM_HANDLER_REAL` e, **só para ela**, montar o stub **com** `deps`:

```diff
-ETAPAS_COM_HANDLER_REAL: tuple[Step, ...] = (Step.CONTACTS, Step.VALIDATE_FREE, Step.VALIDATE_PAID)
+ETAPAS_COM_HANDLER_REAL: tuple[Step, ...] = (
+    Step.REGISTRY,
+    Step.CONTACTS,
+    Step.VALIDATE_FREE,
+    Step.VALIDATE_PAID,
+)
 ...
     for etapa in ETAPAS_COM_HANDLER_REAL:
-        montados[etapa] = PassThroughHandler(etapa)
+        # O stub de REGISTRY marca a empresa ELIGIBLE (spec 00 §5.9); para isso precisa de `deps`.
+        montados[etapa] = PassThroughHandler(etapa, deps if etapa is Step.REGISTRY else None)
     return montados
```

## Por quê
Com a T2-13, `build_handler` de `app/services/registry/handler.py` devolve o handler real (spec 02 R12). Ele falha com `REGISTRY_SNAPSHOT_MISSING` para empresa sem carga do cadastro, que é o caso dos cenários "com stubs" da Fase 0 (`pipeline_stubs.feature`, `steps_compartilhados.feature`). É a regra geral do pedido t6-002 ("cada trilha acrescenta a sua etapa a `ETAPAS_COM_HANDLER_REAL`"), com uma diferença que precisa de autorização: `PassThroughHandler(Step.REGISTRY)` **sem** `deps` não marca a empresa `ELIGIBLE`, e o cenário aprovado "uma etapa roda sozinha para uma empresa e propõe a etapa seguinte" (`steps_compartilhados.feature`) exige `ELIGIBLE`.

## Impacto em outras trilhas
Nenhum. `app/services/_stub.py` **não** é removido: a T3 ainda o usa (`domain_discovery/free_handler.py` e `paid_handler.py`), assim como `tests/acceptance/f0/conftest.py`, `tests/unit/f0/test_stubs.py` e `tests/unit/f0/test_wiring.py`. `tests/unit/f0/test_cli.py::test_registry_stub_nao_implementado` continua verde sem edição (pasta vazia → `REGISTRY_FILES_MISSING` → código 1); só o nome fica desatualizado.

## Alternativa sem mudar o congelado
Manter o stub em `build_handler` (a T2 entrega a classe `RegistryStepHandler`, mas o pipeline segue marcando tudo `ELIGIBLE`). Contraria a decisão D3 do dono.
