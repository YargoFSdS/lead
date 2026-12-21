# Padrões de código

## Linguagem e ferramentas

- Python 3.12+, `uv` para dependências, `ruff` (lint e formatação), `mypy --strict` em `app/`.
- Código, identificadores e mensagens de exceção em inglês. Documentação, specs, `.feature` e commits em português.
- Linha de 100 colunas. Imports absolutos (`from app.domain.enums import Step`).

## Estrutura de um módulo de trilha

```text
app/services/<modulo>/
├── __init__.py        # exporta só o contrato público da trilha
├── handler.py         # StepHandler: orquestra I/O, chama regras, grava via repositórios
├── rules.py           # funções puras: entrada tipada → decisão tipada
├── queries.py         # leituras específicas da trilha (SQLAlchemy)
└── models.py          # tipos internos (dataclass frozen / Pydantic) quando não são contrato
```

- **Regras puras** (`rules.py`) não importam banco, HTTP nem relógio: recebem tudo por parâmetro. É onde o TDD rende mais.
- **Handlers** recebem dependências por construtor (protocolos da Fase 0), nunca instanciam provedores. A composição fica em `app/wiring.py`.
- Escrita em tabela compartilhada só por `app/repositories/`.

## Tipos

- Sem `Any` em assinatura pública. `TypedDict`/Pydantic para dados estruturados; `enum.StrEnum` para estados.
- Pydantic com `model_config = ConfigDict(frozen=True, extra="forbid")` para valores de domínio e respostas de provedor.
- Dinheiro em `Decimal`, nunca `float`. Datas sempre `datetime` com `tzinfo=UTC`.
- `Protocol` para dependências; fakes implementam o mesmo protocolo e o mypy confere.

## Async e I/O

- Todo I/O é `async` (HTTPX, asyncpg, dnspython async). Nada de chamada bloqueante no loop; CPU pesado (Polars) roda em `asyncio.to_thread`.
- Timeouts explícitos em toda chamada externa.
- Transação curta: ler → fechar → chamar rede → abrir → gravar. Nunca segurar transação durante chamada de rede.

## Erros

- Exceções de domínio herdam de `AppError(error_code: str, retryable: bool)` de `app/core`.
- Nunca `except Exception: pass`. Capturar o específico; converter erro de provedor em `AppError` na borda do adaptador.
- Mensagens de erro e logs nunca carregam o valor do contato; usar `mask()` ou o `value_hash`.

## Logs

- JSON estruturado, um evento por linha: `event`, `job_id`, `company_id`, `step`, `provider`, `duration_ms`, `error_code`.
- Nível `INFO` para transições de etapa, `WARNING` para retentável, `ERROR` para definitivo.
- Proibido logar: e-mail, telefone, CPF, HTML, trecho de evidência, payload de provedor, chave de API.

## Nomes

- Funções dizem a decisão: `decide_link_status`, `is_free_email_provider`, `normalize_cnpj`.
- Testes dizem a regra: `test_<situação>_<resultado_esperado>`.
- Constantes de regra com versão: `RULE_VERSION = "domain-link-v1"` gravado em `company_domains.rule_version`.

## Commits

`<tipo>(<trilha>): <descrição> (R#)` — tipos `feat`, `fix`, `test`, `refactor`, `docs`, `chore`. Exemplo: `feat(t6): trata Null MX como DOMAIN_INVALID (R4)`.
