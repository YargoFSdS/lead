# Pedido f0-002: tamanho mínimo de `API_KEY` em produção

> Trilha: T8 · Data: 2026-12-22 · Status: aprovado pelo dono (2026-12-22); em implementação por outro agente
> Origem: auditoria `docs/auditorias/2026-12-22-specs-05-07-08.md`, pedido P8-1 (o que sobrou do pedido 2 da spec 08 depois da correção M8-1).

## Arquivo(s)
`app/core/settings.py` (validador `_validate`, bloco `app_env == "production"`) e o teste dele em `tests/unit/f0/`. Se a spec 00 §5.1.1 listar as regras de segredo, acrescentar a linha correspondente.

## Mudança pedida
Em produção, recusar `API_KEY` curta, do mesmo jeito que o pepper curto já é recusado. Número proposto pela spec 08: **32 bytes** (UTF-8, depois de aparar espaços), igual ao `MIN_PEPPER_BYTES` que já existe.

```python
MIN_API_KEY_BYTES = 32

# dentro de _validate, no bloco de produção, depois do CONFIG_MISSING_SECRET:
api_key = self.api_key.get_secret_value().strip()
if len(api_key.encode("utf-8")) < MIN_API_KEY_BYTES:
    raise ValueError(
        f"CONFIG_WEAK_SECRET: API_KEY precisa ter ao menos {MIN_API_KEY_BYTES} bytes"
    )
```

A mensagem nunca contém o valor da chave. Fora de produção nada muda (chave vazia ou curta continua aceita; a API recusa toda requisição autenticada quando a chave está vazia, spec 08 R1).

Testes a acrescentar (entrada → saída), todos com `APP_ENV=production`, pepper válido e `CRAWLER_USER_AGENT` preenchido:

| `API_KEY` | Saída |
|---|---|
| 31 caracteres ASCII | `ConfigError` com `CONFIG_WEAK_SECRET`; a mensagem não contém a chave |
| 32 caracteres ASCII | aceita |
| `chave-de-teste-0123456789abcdef0123` (35, a dos cenários da T8) | aceita |
| vazia | `CONFIG_MISSING_SECRET` (como hoje; a ordem das checagens não muda) |
| 31 caracteres, com `APP_ENV=development` | aceita |

## Por quê
Spec 08 R10 e seção 11 ("Descoberta da chave"): a API tem uma única chave e nenhuma limitação de tentativas no MVP. Hoje `Settings` só recusa `API_KEY` vazia em produção; uma chave de 5 caracteres sobe. O pepper já tem mínimo (`CONFIG_WEAK_SECRET`, ADR-0006 P6); a chave ficou de fora.

## Impacto em outras trilhas
Só a subida em produção com chave curta, que passa a falhar com `CONFIG_WEAK_SECRET` (código que já existe). Quem opera precisa gerar chave com 32 bytes ou mais (`.env.example` e o guia de operação devem dizer isso). Testes e cenários existentes usam `APP_ENV` de desenvolvimento ou chaves de 35 caracteres: não quebram. Nenhuma trilha lê `MIN_API_KEY_BYTES`.

## Alternativa sem mudar o congelado
A T8 checar o tamanho da chave ao montar o roteador (`build_router`) e recusar a subida. Rejeitada na spec: segredo é validado num lugar só (`Settings`), e `build_router` não deve levantar erro de configuração. Sem o pedido, a limitação fica registrada na entrega da T8 e a orientação de tamanho fica só na documentação de operação.
