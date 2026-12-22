# Pedido de mudança em arquivo congelado

> Trilha: T7 · Data: 2026-12-22 · Status: aprovado pelo dono em 2026-12-22

## Arquivo(s)
`tests/conftest.py`

## Mudança pedida
```python
# fixture `settings`: acrescentar
max_company_concurrency=1,
```

## Por quê
As sessões da fixture `deps` dividem **uma** conexão (cada `commit` vira `SAVEPOINT`). O worker real executa até 10 itens ao mesmo tempo; duas sessões intercaladas na mesma conexão quebram os `SAVEPOINT` uma da outra. Além disso, o cenário aprovado da Fase 0 "etapa paga sem saldo estaciona o item e pausa o job" (`pipeline_stubs.feature`) supõe execução um a um: com duas empresas em paralelo, o item pago da filial já está em execução quando o job pausa e termina `DONE`, não `WAITING_BUDGET`. Com concorrência 1 na fixture, todo teste da Fase 0 e das outras trilhas que usa "o worker processa a fila até esvaziar" continua determinístico. A concorrência real é testada na T7, com `SerialSessionFactory` e com `committed_session_factory`.

## Impacto em outras trilhas
Handler que levanta erro retentável deixa de terminar `FAILED` na primeira execução quando a T7 entra na `main`; teste de outra trilha que dependia disso precisa avançar o relógio ou usar erro definitivo.

## Alternativa sem mudar o congelado
A fixture `session_factory` passar a serializar as sessões (maior; não resolve o cenário de `pipeline_stubs`).
