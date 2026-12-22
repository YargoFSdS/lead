# Pedido t1-002: `strip_cpf` não remove CPF com separadores comuns

> Trilha: T1 · Data: 2026-12-22 · Status: aprovado pelo dono (2026-12-22); aplicado. Caso colado em letra: removido (banco) e mascarado (log)

## Arquivo(s)
`app/core/normalize.py` (`_CPF_FORMATTED`, `_CPF_ELEVEN`, `_CPF_LABEL`, `strip_cpf`) e o teste dele em `tests/unit/f0/`.

## Mudança pedida
`strip_cpf` passa a reconhecer as mesmas variações de separador que `mask_text` já cobre no log (`_CPF_EXTRA` em `app/core/logging.py`: espaço, NBSP, ponto, hífen, barra, travessão entre os grupos `3-3-3-2`) e o rótulo `CPF` colado no número. Entradas que hoje passam intactas, com `cpf_removed = 0` (prova da revisão de segurança da T1, M3):

| Entrada | Hoje |
|---|---|
| `JOAO DA SILVA CPF12345678901` | intacta |
| `JOAO 123 456 789 01` (espaço ou NBSP) | intacta |
| `JOAO 123456789-01` | intacta |
| `JOAO 123.456.789/01` | intacta |
| `JOAO 123.456.789.01` | intacta |
| `JOAO 123.456.789–01` (travessão) | intacta |
| `JOAO SILVA12345678901`, `JOAO 12345678901ME` (colado em letra) | intacta |

Proposta: reutilizar o padrão de `_CPF_EXTRA` (mover para `normalize.py` e importar em `logging.py`), mais `CPF\s*[:.\-]?\s*` antes do número. Para o caso colado em letra, decidir: remover (conservador, pode cortar código de produto) ou manter.

## Por quê
Spec 01 R5: a T1 remove CPF de razão social e nome fantasia **antes de gravar** e não pode ter regex própria. Hoje o dado nessas formas vai para `companies.legal_name`/`trade_name` e, depois, para a exportação. O log já está protegido; o banco não.

## Impacto em outras trilhas
`strip_cpf` e `contains_cpf` são usados pela T1 (nomes) e serão usados pela T4 (trechos de página). Fica mais conservador: pode remover sequências de 11 dígitos com separadores que não são CPF (aceito pela spec 01 R5, "a regra é conservadora de propósito").

## Alternativa sem mudar o congelado
Nenhuma dentro das regras: a T1 não pode ter regex local de CPF (R5). Sem o pedido, a limitação fica registrada em `docs/entregas/t1.md`.
