# Pedido de mudança em arquivo congelado

> Trilha: T4 · Data: 2026-12-22 · Status: aplicado (aprovado pelo dono em 2026-12-22, proposta recomendada, partes A e B)

## Arquivo(s)
- Parte A (já aplicada no commit 3146847): fábrica do fetcher, `app/providers/http/factory.py`, e o teste de F0 que a cobria.
- Parte B: `tests/unit/f0/test_stubs.py` (teste de F0 fora dos caminhos da T4).

## Mudança pedida
Parte B, em `PASSAGEM` de `tests/unit/f0/test_stubs.py`, remover a linha:
```diff
-    ("app.services.crawling.handler", Step.CONTACTS),
```
A assinatura `build_handler(deps)` de `app.services.crawling.handler` continua conferida na tabela `ASSINATURAS`.

## Por quê
Com T4-42, `build_handler` devolve `ContactsStepHandler`, que lê o banco e o fetcher. O teste afirma que o handler de CONTACTS é de passagem (DONE direto), o que deixa de ser verdade por desenho (spec 04).

## Impacto em outras trilhas
Nenhum. Os outros quatro handlers de passagem seguem cobertos. A cobertura do handler real fica em `tests/unit/t4` e `tests/acceptance/t4`.

## Alternativa sem mudar o congelado
Manter o stub de CONTACTS, o que impede a entrega da T4.
