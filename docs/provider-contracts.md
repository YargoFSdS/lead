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
Suspenso pelo ADR-0008 (a T2 não lê mais os dados abertos). O layout conferido continua na spec `02-receita.md`, Parte II.

## RadarLead — exportação CSV (entrada da T1 e da T2 reduzida)
- Fonte: código do RadarLead, `motor/exportar.py` (`CSV_COLUNAS`, `_exportar_uf_csv_json`, `_linha_csv`), commit `10021ab`, lido em 2026-12-21. Não há documentação publicada; o que não foi confirmado com o autor está marcado `A CONFIRMAR` (perguntas no ADR-0008).
- Comando que gera: `radarlead --nicho <slug> exportar --uf <UF>` → `<saida>/por-uf/<UF>/<slug>-<UF>.csv`.
- Arquivo: UTF-8 com BOM; separador vírgula; aspas duplas quando necessário; CRLF; primeira linha é o cabeçalho.
- Cabeçalho (34 colunas, nesta ordem): `id`, `UF`, `Município`, `Bairro`, `Nome`, `Porte`, `MEI?`, `Estado`, `Via/Origem`, `Prova`, `Telefone`, `Tipo Tel`, `Telefone 2`, `WhatsApp`, `Estado WhatsApp`, `E-mail`, `Tipo E-mail`, `Site`, `CNPJ no Site?`, `Instagram`, `Facebook`, `Outras Redes`, `App Setor`, `URL App Setor`, `Unidades/Rede`, `Parceiros Endereço`, `Qtd Sócios`, `Endereço Completo`, `CEP`, `CNPJ`, `Razão Social`, `Data Abertura`, `Fonte`, `Atualizado Em`.
- Assinatura usada para reconhecer o formato: o cabeçalho contém `id`, `CNPJ`, `Estado` e `Via/Origem` (comparação depois de `strip()` e `lower()`).

| Coluna | Conteúdo conferido no código | Usada por | Campo interno |
|---|---|---|---|
| `CNPJ` | Com máscara `NN.NNN.NNN/NNNN-NN` se tem 14 dígitos; senão texto cru; vazio em lead sem CNPJ | T1, T2 | `companies.cnpj`; chave de `registry_records` |
| `id` | CNPJ sem máscara, ou `resgate:<fonte>:<id>` / `ext:<fonte>:<id>` | T1 (só assinatura) | não gravado |
| `Razão Social` | Já sem CPF | T1 | `companies.legal_name` |
| `Nome` | Nome de exibição (fantasia, ou derivado da razão social) | T1 | `companies.trade_name` |
| `Município`, `UF` | Texto; sigla | T1 | `companies.city`, `companies.state` |
| `E-mail` | Minúsculas, ASCII; vazio quando inválido ou de contador | T1, T2 | contato `EMAIL`; `registry_records.email_domain` |
| `Telefone`, `Telefone 2` | `(DD) NNNNN-NNNN` ou `(DD) NNNN-NNNN` | T1 | contatos `PHONE` |
| `WhatsApp` | Só preenchido por fonte externa. Formato do valor: `A CONFIRMAR` | T1 | contato `PHONE` quando normaliza |
| `Site` | URL | T1 | candidato `INFORMED` |
| `Estado` | `confirmado`, `indício`, `não achado`. Outros valores: `A CONFIRMAR` | T1 (contagem) | não gravado |
| demais 22 colunas | — | ninguém | nunca lidas (projeção) |

- Proteção de fórmula: célula que começa (depois de espaços) com `=`, `+`, `-`, `@`, tab ou CR recebe um apóstrofo na frente. A T1 retira esse apóstrofo (spec 01 R23).
- Situação cadastral: não há coluna. Todo lead com CNPJ foi selecionado com `situacao_cadastral = '02'` (`motor/cruzamento.py`). `A CONFIRMAR` com o autor.
- Colunas pedidas e ainda inexistentes (`A CONFIRMAR`; nenhum código depende delas): `Nome Fantasia`, `CNAE Principal`, `Situação Cadastral`, `Nicho`, `Base CNPJ`, `Fonte E-mail`, `Fonte Telefone`.
- Arquivos do mesmo diretório que **nunca** são abertos: `<slug>-<UF>.json` (traz nomes de sócios e trechos de evidência), `.xlsx`, `RESUMO*.md`.
- Custo: nenhum. Fixtures: `tests/fixtures/t1/radarlead/` e `tests/fixtures/t2/radarlead/` (fictícias, escritas à mão com o cabeçalho real).
- O que nunca é persistido: o arquivo; as 22 colunas não usadas; `id`; `Estado` (só contagem).

## Serper, DataForSEO — SearchProvider (Fase 2)
A preencher na comparação do piloto.
