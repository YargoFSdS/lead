# Pedido f0-001: `validate_metadata` aceita as chaves `stage` e `lib`

> Trilha: T6 e T7 (compartilhado) · Data: 2026-12-22 · Status: aprovado pelo dono (2026-12-22); em implementação por outro agente
> Origem: auditoria `docs/auditorias/2026-12-22-specs-05-07-08.md`, pedido P7-1.

## Arquivo(s)
`app/core/usage.py` (`_ALLOWED_METADATA_KEYS`) e o teste dele em `tests/unit/f0/`.

## Mudança pedida
Acrescentar duas chaves à lista permitida de `validate_metadata`. Nada mais muda: os limites de valor (texto de até 64 caracteres em `[A-Za-z0-9_.:/-]`, sem dado pessoal; inteiro abaixo de 10^9; `bool` recusado) continuam valendo para elas.

```python
_ALLOWED_METADATA_KEYS = frozenset(
    {
        "model",
        "prompt_version",
        "input_tokens",
        "output_tokens",
        "http_status",
        "credits",
        "reason",
        "outcome",
        "stage",  # novo: em que ponto a verificação parou ("free_passed", "provider")
        "lib",    # novo: biblioteca ou versão que produziu o resultado
    }
)
```

Testes a acrescentar (entrada → saída):

| Entrada | Saída |
|---|---|
| `validate_metadata({"stage": "free_passed"})` | não levanta |
| `validate_metadata({"stage": "provider", "lib": "phonenumbers-8.13"})` | não levanta |
| `validate_metadata({"stage": "contato@empresa.example"})` | `ValueError` (valor continua validado) |
| `validate_metadata({"stage": True})` | `ValueError` |
| `validate_metadata({"etapa": "x"})` | `ValueError` (chave fora da lista continua recusada) |

## Por quê
- Spec 06: a T6 grava `contact_checks.metadata_minimized["stage"]` (e `lib`) para marcar "passou na validação gratuita" e "falhou no provedor". `upsert_contact_check` valida o metadado com `validate_metadata` (`app/repositories/contacts.py`), então hoje a gravação levanta `ValueError`.
- Spec 07 R17: a parcela `VALIDATE_PAID` da estimativa conta os e-mails com `stage="free_passed"` dentro da validade ou `TEMPORARY_ERROR` de `stage="provider"`. Sem a chave gravada não há o que contar.

## Impacto em outras trilhas
`validate_metadata` é usada por `Charge.report` (todos os provedores pagos), por `settle_usage` e por `upsert_contact_check`. A mudança só **amplia** a lista: nada que valida hoje deixa de validar. Compatível. Nenhuma migração: `metadata_minimized` é JSON.

## Alternativa sem mudar o congelado
O dono indicar outro marcador para "passou na validação gratuita" que já caiba na lista (por exemplo `outcome` ou `reason`). Teria de mudar a spec 06 e a R17 da spec 07, e sobrecarregaria uma chave que já tem outro uso (`outcome = "orphan"` na liquidação de reserva órfã). Sem pedido e sem alternativa, a T7 entrega tudo menos a parcela `VALIDATE_PAID` da estimativa.
