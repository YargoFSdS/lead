# Contratos de provedores

Mapeamento entre cada API de terceiro e os protocolos internos. **Só entra aqui o que foi conferido na documentação oficial**, com link e data. Item não confirmado fica marcado `A CONFIRMAR` e o adaptador não vai para produção com ele.

Formato de cada provedor:

```markdown
## <Provedor> — <protocolo interno>
- Documentação: <URL> (consultada em AAAA-MM-DD)
- Plano contratado e termos de armazenamento: <resumo> (dono confirma)
- Endpoint: `MÉTODO https://...`
- Autenticação: <header>
- Parâmetros usados: tabela
- Resposta → tipo interno: tabela campo a campo
- Erros e limites: códigos HTTP, 429/Retry-After, cotas
- Custo por operação: referência a `config/tariffs.toml`
- Fixtures: `tests/fixtures/<tn>/<provedor>/`
- O que nunca é persistido
```

## Brave Search — SearchProvider
A preencher pela T3 a partir da spec `03-dominio.md`.

## OpenAI — CompanyMatcher
A preencher pela T3.

## MillionVerifier — EmailVerifier
A preencher pela T6 a partir da spec `06-validacao.md`.

## Dados abertos do CNPJ — carga do cadastro
A preencher pela T2 (layout dos arquivos, encoding, delimitador).

## Serper, DataForSEO — SearchProvider (Fase 2)
A preencher na comparação do piloto.
