# Pedido t6-002: cenários de stub da Fase 0 com os handlers reais da T6

- **Trilha:** T6
- **Arquivo(s) fora dos caminhos da trilha:** `tests/acceptance/f0/conftest.py` (novo; nenhum `.feature`)
- **Tipo:** outro (testes da Fase 0)
- **Data:** 2026-12-22
- **Estado:** D1 aprovada pelo dono em 2026-12-22, na proposta recomendada do plano; aplicada na T6-23.
- **Bloqueia:** T6-23 (trocar o corpo de `build_handler` de `free_handler.py` e `paid_handler.py`)

## O que falta

Os cenários aprovados da Fase 0 afirmam que `VALIDATE_FREE` e `VALIDATE_PAID` terminam `DONE` para empresa sem contato. Com os handlers reais, empresa sem contato termina `SKIPPED` (spec 06, algoritmo, passo 4). Medido na T6-23, ao trocar só os dois `build_handler`, ficaram vermelhos:

- `pipeline_stubs.feature`: "passada gratuita percorre só as etapas gratuitas", "passada paga percorre as seis etapas com stubs sem gastar", "erro definitivo de uma empresa não derruba o lote";
- `steps_compartilhados.feature`: "a última etapa não propõe etapa seguinte";
- `tests/unit/f0/test_stubs.py`: as duas entradas de `app.services.email_validation` em `PASSAGEM` (edição já prevista em P13).

## Mudança aprovada (diff exato em `tests/acceptance/f0/`)

Arquivo novo `tests/acceptance/f0/conftest.py`, com uma fixture `handlers` que sobrepõe a da raiz:

```python
ETAPAS_COM_HANDLER_REAL: tuple[Step, ...] = (Step.VALIDATE_FREE, Step.VALIDATE_PAID)

@pytest.fixture
def handlers(deps: Deps) -> dict[Step, StepHandler]:
    montados = build_handlers(deps)
    for etapa in ETAPAS_COM_HANDLER_REAL:
        montados[etapa] = PassThroughHandler(etapa)
    return montados
```

Nenhum outro arquivo de `tests/acceptance/f0/` muda; nenhum `.feature` muda. As demais etapas seguem como em `build_handlers`.

## Impacto em outras trilhas

T2, T3 e T4 batem no mesmo ponto: cada uma acrescenta a sua etapa a `ETAPAS_COM_HANDLER_REAL` no mesmo commit em que troca o `build_handler` (sem novo pedido, se o dono aceitar como regra geral).

## Alternativa sem mudar o congelado

Trocar `DONE` por `SKIPPED` nos dois `.feature` da Fase 0: muda contrato aprovado e se repete a cada trilha. Não adotada.
