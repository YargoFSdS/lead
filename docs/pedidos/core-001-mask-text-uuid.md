# Pedido de mudança em arquivo congelado

> Trilha: Core · Data: 2026-12-22 · Status: aprovado pelo dono em 2026-12-22 (registro: `docs/decisoes/2026-12-22-fase1.md`, seção "Core"); aplicado

## Arquivo(s)
`app/core/logging.py` (função `mask_text` e padrão novo `_UUID_SPAN`) e os testes em `tests/unit/f0/test_logging.py`.

## Mudança pedida
Antes de aplicar os padrões de dígitos, `mask_text` separa o texto em spans de UUID canônico (8-4-4-4-12 hex, case-insensitive) e aplica a máscara só nos trechos fora desses spans. UUID fica intacto; o resto segue igual.

```python
_UUID_SPAN = re.compile(
    r"(?<![0-9A-Za-z@%+_])"
    r"([0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12})"
    r"(?!\.?[0-9A-Za-z@%+_])"
)

def mask_text(text: str) -> str:
    pieces = _UUID_SPAN.split(text)
    return "".join(
        piece if index % 2 else _mask_contacts(piece) for index, piece in enumerate(pieces)
    )
```

`_mask_contacts` é o corpo anterior de `mask_text`, sem mudança nos padrões.

## Por quê
Com UUID terminando em letra + 11 dígitos (ex.: `7f96314e-8e9b-4c0f-b0ca-c12345678901`), `_ELEVEN_DIGITS` mascarava parte do UUID. A docstring de `mask_text` diz que UUID passa intacto, e `company_id`, `job_id` e `request_id` são UUID.

## Impacto em outras trilhas
Nenhuma assinatura muda. `mask_text` continua recebendo `str` e devolvendo `str`. A única diferença de saída é em texto que contém UUID canônico: o UUID passa intacto. Contatos colados ao UUID por espaço, hífen, `;` ou `@` continuam mascarados. Um UUID seguido de `.` e caractere alfanumérico (ex.: `UUID.x@...`) não é tratado como UUID, então é mascarado pelo caminho antigo; é o lado conservador.

## Alternativa sem mudar o congelado
Não havia alternativa dentro dos caminhos da trilha: o padrão de 11 dígitos está em `app/core/logging.py`.
