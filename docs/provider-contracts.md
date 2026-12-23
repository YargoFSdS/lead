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

## Ollama (modelo local) — CompanyMatcher
- Decisão do dono, 2026-12-23 (spec 03 R54a): alternativa sem custo e sem cartão à OpenAI.
- Fonte: documentação do Ollama, "OpenAI compatibility" (`docs/api/openai-compatibility.mdx`) e "Structured outputs" (`docs/capabilities/structured-outputs.mdx`), lidas via Context7 em 2026-12-23.
- `POST /v1/chat/completions` aceita `model`, `messages`, `temperature`, `max_completion_tokens` e `response_format` com JSON Schema (saída estruturada por gramática no llama.cpp). `POST /v1/responses` existe desde a 0.13.3, mas **não** lista `text.format`: por isso o cliente usa chat completions.
- Versão em produção: imagem `ollama/ollama@sha256:d77166071334b4e4f1047054cbf9492e444b2d34dcd4b4dea571ef3aeeed896d` (0.40.25).
- Destino: `http://ollama:11434/v1`, só na rede interna `llm` do Compose. Sem chave (o SDK exige um valor; enviamos `"ollama"`, que o servidor ignora).
- Modelo: `qwen2.5:7b` (4,7 GB em disco, ≈ 7 GB de RAM). Medido na VPS (EPYC, 6 CPUs, AVX-512): ≈ 10–11 s por chamada do matcher com o prompt de sistema em cache; primeira carga ≈ 70 s (`OLLAMA_KEEP_ALIVE=-1` mantém carregado).
- Custo: zero por chamada; a tarifa `ollama/match` registra US$ 0,000001 só porque o carregador recusa zero para provedor real.
- O que nunca sai do servidor: tudo; o modelo roda na própria VPS.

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

## FastAPI, Starlette, Pydantic e httpx (T8)
- Versões conferidas (de `uv.lock`, instaladas em `.venv`): FastAPI 0.168.4, Starlette 1.11.2, python-multipart 0.0.37, Pydantic 2.14.4 (pydantic-core 2.50.5), httpx 0.29.0, pytest-bdd 9.0.1.
- Método: **código instalado em `.venv` lido e confirmado por testes de caracterização** (escritos fora do repositório, sem rede e sem banco, executados nesta versão em 2026-12-22). Context7 não estava disponível nesta sessão. Nada aqui vem de memória; item sem prova está marcado `A CONFIRMAR`.
- Importações: `PydanticCustomError` vem de `pydantic_core`, **não** de `pydantic`. `RequestValidationError` vem de `fastapi.exceptions`.

### 1. `APIRouter(route_class=…)` e `APIRoute.get_route_handler`
- `APIRouter(route_class=C)` com `class C(APIRoute)` e `get_route_handler(self)` que chama `super().get_route_handler()` e devolve `async def handler(request: Request) -> Response` funciona. As rotas criadas com `@router.get/post/api_route` usam `C`.
- `include_router(router, prefix="/api/v1")` **preserva** a classe de rota e o `name` (o wrapper viu `self.name == "get_job"`, `"create_import"` etc.). No `FastAPI`, a inclusão aparece em `app.router.routes` como um `_IncludedRouter` (não há `APIRoute` direto ali): para listar rotas, use `router.routes` do `APIRouter` original, não `app.routes`.
- **Exceções que chegam ao wrapper** (dentro de `await orig(request)`):
  - `RequestValidationError` chega para caminho (`int_parsing` com `loc ("path", "job_id")`), JSON malformado (`json_invalid`, `loc ("body", <posição>)`) e corpo inválido (`loc ("body", "a")`). Nenhum `exception_handler` é preciso: o wrapper captura e responde.
  - Exceção do handler da rota (`ValueError`, `RuntimeError`, `ApiError`) chega ao wrapper como foi levantada.
  - `HTTPException` interna do FastAPI também chega (ver item 2).
- Itens de `RequestValidationError.errors()` têm `type`, `loc` (tupla), `msg`, `input` e, em alguns tipos, `ctx`. **`input` traz o valor enviado** (`'input': 'abc'`): a conversão para `Problem` deve copiar só `loc` e um código/mensagem próprios, nunca `input`, `ctx` nem `msg` livre.
- `request.scope["route"]` dentro do wrapper é a rota casada; `route.path_format` é o modelo **sem o prefixo** do `include_router`: `/jobs/{job_id}` para `GET /api/v1/jobs/<uuid>`. Na coringa `/{resto:path}`, `path_format` vale `/{resto}`. `request.scope["path"]` é o caminho recebido, com prefixo.
- Existe em FastAPI 0.168.4 um parâmetro nativo de limite de corpo (`APIRoute(max_body_size=…)`, `starlette.middleware.body_limit`). **Não é usado** pela T8: o plano conta bytes no próprio wrapper (item 2).

### 2. Trocar o `Request` dentro do wrapper por um que conta bytes
- `Request(request.scope, receive_que_conta)` e `await orig(novo_request)` funciona; o contador soma `len(message.get("body", b""))` de cada mensagem `http.request`. Corpo JSON válido de 7 bytes contou 7; `multipart` de 259 bytes contou 259; GET contou 0.
- `await request.body()`, `await request.json()` e `await request.form()` leem do `receive` do `Request` novo (portanto passam pelo contador). Exatamente no limite (100 de 100) passa; 101 estoura.
- Sem `Content-Length` (cliente `httpx` com `content=<gerador assíncrono>`), o servidor vê `transfer-encoding: chunked`, e a contagem por bytes estoura do mesmo jeito (500 bytes contra limite 100).
- **Efeito crítico para o desenho:** se o `receive` levanta uma exceção própria durante a leitura:
  - em `request.body()` (rota que lê `Request` direto) a exceção chega **como foi levantada**;
  - em corpo declarado como modelo Pydantic (`json()`) **e** em formulário/`UploadFile` (`form()`), o FastAPI **a embrulha** em `HTTPException(400, "There was an error parsing the body")`, com a original em `__cause__` (e `__context__`). Um `except ApiError` no wrapper **não** a pega nesses dois caminhos.
  - Consequência para a T8-29: o contador deve **marcar um estado** (`excedeu = True` por `nonlocal`, ou lista) ao estourar, e o wrapper deve consultar esse estado em qualquer exceção capturada (inclusive `HTTPException` 400 embrulhada) antes de decidir 413. Não dependa do tipo da exceção.
- Corpo com `Content-Length` acima do limite pode ser recusado sem ler (decisão do wrapper, antes de chamar `orig`); a contagem é a segunda barreira.

### 3. `request.form(...)`, `FormData`, `UploadFile` (Starlette 1.11.2, python-multipart 0.0.37)
- Assinatura: `Request.form(*, max_files=1000, max_fields=1000, max_part_size=1048576)`. Todos nomeados. Usado como `await request.form(...)` ou `async with request.form(...) as form`.
- `max_files`: acima do limite levanta `MultiPartException("Too many files. Maximum number of files is N.")`. `max_fields`: `"Too many fields. Maximum number of fields is N."`. Chamado diretamente num `Request` sem `app` no escopo, a exceção sai como `MultiPartException`; com `"app"` no escopo (tráfego real) o Starlette a converte em `HTTPException(400, <mensagem>)`.
- `max_part_size` vale só para **campos de texto** (parte sem `filename`): campo de 50 bytes com limite 10 levanta `MultiPartException("Part exceeded maximum size of 0KB.")`. **Arquivo de 50 bytes com limite 10 passou**: o tamanho de arquivo não é limitado por `max_part_size`; o limite de upload é só o do contador do item 2 e a contagem em blocos da rota.
- Dois campos de mesmo nome (`file` duas vezes): `form.getlist("file")` devolve os dois `UploadFile` na ordem enviada (`['a.csv', 'b.csv']`); `form["file"]` devolve **o último**; `form.keys()` lista `file` uma vez. "Exatamente um `file`" exige `len(form.getlist("file")) == 1`.
- Parte chamada `file` **sem** `filename` vem como `str`, não `UploadFile` (checar `isinstance(x, UploadFile)`). `filename=""` vem como `UploadFile` com `.filename == ""`. O `filename` chega **cru**, sem saneamento (`'../../etc/pa\\ss\x00wd.csv'` voltou igual): `safe_upload_filename` é obrigatório.
- `Content-Type` diferente de `multipart/form-data` e de `application/x-www-form-urlencoded` (por exemplo `application/json`) faz `form()` devolver `FormData` **vazio**, sem erro: o 415 tem de ser decidido antes, pelo cabeçalho.
- `UploadFile.read(size: int = -1) -> bytes`, `await seek(offset)`, `await close()`; `.filename`, `.content_type`, `.size`, `.file` (um `SpooledTemporaryFile`). Leitura em blocos (`read(10)` até `b""`) e `seek(0)` seguido de nova leitura funcionam. Arquivo de 3 MiB passou do limite de memória (`_rolled` verdadeiro, vai para um temporário anônimo em disco) e ainda lê/`seek` normalmente.
- Fechamento: `await form.close()` fecha todos os `UploadFile` (`.file.closed` verdadeiro) e o temporário em disco some (é anônimo, sem caminho para apagar). Em rotas com parâmetros `File`/`Form` o FastAPI registra o `close` sozinho; em rota que chama `request.form()` à mão, **quem chama fecha** (`try/finally: await form.close()`).

### 4. Rota coringa `/{resto:path}`
- `@router.api_route("/{resto:path}", methods=["GET","POST","PUT","PATCH","DELETE","HEAD","OPTIONS"], include_in_schema=False, name="fallback")` registrada **por último** funciona; `path_regex` é `^/(?P<resto>.*)\Z`; o parâmetro `resto` chega ao handler. Com o prefixo `/api/v1`, `GET /api/v1/nada/aqui` dá `resto == "nada/aqui"`; `/api/v1/` dá `""`; `/api/v1//jobs` dá `"/jobs"`.
- **Ordem de casamento:** rotas casadas por completo ganham pela ordem de registro. **Casamento parcial (caminho certo, método errado) NÃO produz o 405 nativo**: a coringa aceita todos os métodos, então ela casa por completo e responde. Medido: `DELETE /api/v1/jobs/{x}` e `DELETE` numa rota só-GET caem na coringa. Portanto o 405 é decisão da coringa (como o plano já diz).
- Como a coringa decide: dentro do handler, percorrer `router.routes` (o `APIRouter` original, sem prefixo), ignorar a que se chama `fallback` e testar `route.path_regex.match("/" + resto)`; os métodos vêm de `route.methods`. Medido: `"jobs"` casa com `/jobs` (POST) e não com `/jobs/{job_id}`; `"jobs/"` (barra final) e `"jobs/a/b"` não casam com nenhuma rota de negócio, logo dão 404.
- `/jobs/xx` com `job_id: UUID` **casa** a rota de negócio (o regex do caminho é `[^/]+`) e dá 422 de validação, não 404.
- `HEAD` numa rota `GET`: FastAPI **não** adiciona `HEAD` às rotas `GET`; o `HEAD` cai na coringa (404 medido; 17 bytes de `Content-Length` do corpo que a resposta teria). Se a spec quiser outro código para `HEAD`, a coringa decide. `OPTIONS` também cai na coringa.
- Fora do prefixo (`GET /nada`): 404 `{"detail":"Not Found"}` do próprio FastAPI, sem passar pela coringa nem pelo `ProblemRoute`. `GET /api/v1` (sem barra final) responde **307** para `/api/v1/`.
- `include_in_schema=False`: o OpenAPI lista só as rotas de negócio (`/api/v1/jobs/{job_id}`, `/api/v1/jobs`, …), sem a coringa; gerar `app.openapi()` não deu erro.

### 5. `StreamingResponse` com iterador assíncrono
- `StreamingResponse(gerador_assincrono(), media_type="text/csv", headers={…})`: a resposta **não tem `Content-Length`**; `Content-Type` sai `text/csv; charset=utf-8`; cabeçalhos próprios (`headers=`) são mantidos. O wrapper pode acrescentar cabeçalhos depois de `orig(...)` (`response.headers[...] = ...`) porque o objeto `Response` existe antes do envio.
- Exceção do iterador **depois do primeiro bloco**: os cabeçalhos (`200`) já foram enviados. Com `httpx.ASGITransport(raise_app_exceptions=True)` (padrão) o cliente de teste vê a exceção levantada no `await client.get(...)`; com `raise_app_exceptions=False` o cliente recebe `200` com os blocos já emitidos (`b'umdois'`) e nada mais. Nenhum handler converte isso em problema: confirma R12 (não convertida). O `except` do wrapper **não** a vê, porque o iterador roda depois que `orig` devolveu.

### 6. `JSONResponse` com `media_type="application/problem+json"`
- `JSONResponse(content, status_code=404, media_type="application/problem+json")` serializa como JSON e devolve `Content-Type: application/problem+json` (sem `charset`). Confirmado.

### 7. Pydantic 2.14.4
- `ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)`: campo desconhecido dá `{'type': 'extra_forbidden', 'loc': ('zzz',)}`; `str` perde espaços nas pontas (`'  x  '` vira `'x'`); atribuição a instância congelada levanta `ValidationError` (não `AttributeError`).
- `StrictBool`: recusa `"true"` e `1` (`bool_type`); aceita `True`.
- `Annotated[int, Field(strict=True, ge=1, le=100000)]`: recusa `True` (`int_type`), `"5"` e `5.0` (`int_type`), `0` (`greater_than_equal`), `100001` (`less_than_equal`); aceita `5`.
- `Annotated[Decimal, Field(ge=…, le=…, decimal_places=2)]` (modo livre): `"1.234"` → `decimal_max_places`; `"-1"` → `greater_than_equal`; `"1001"` → `less_than_equal`; `"NaN"` → `finite_number`; `True` → `decimal_type`; `"abc"` → `decimal_parsing`. **Aceita** `"5"`, `"1e2"`, o `float` `1.5` e o `int` `5`: para recusar número JSON (exigir texto), é preciso o validador `mode="before"` do tipo abaixo.
- Validador `@field_validator("campo", mode="before")` que exige `str` e levanta `PydanticCustomError("codigo", "Mensagem fixa.")` funciona; o item de erro vem `{'type': 'codigo', 'loc': ('campo',), 'msg': 'Mensagem fixa.'}`. Vale também para `None` enviado explicitamente (o validador `before` roda).
- `@field_serializer("campo")` devolvendo `str` (`f"{v:.2f}"`) faz `model_dump(mode="json")` e `model_dump_json()` emitirem `"20.00"`.
- `datetime` com fuso UTC sai com `Z`: `"2026-12-01T10:00:00Z"` (`model_dump_json` e `TypeAdapter(datetime).dump_json`). **Outro fuso não vira UTC**: `-03:00` sai `…10:00:00.123456-03:00` e `datetime` ingênuo sai sem sufixo. Para "UTC com precisão de segundo", `iso_z` precisa converter (`astimezone(UTC)`, `replace(microsecond=0)`) em vez de confiar no serializador.
- `ValidationError.errors(include_input=False, include_url=False, include_context=False)` devolve só `type`, `loc`, `msg`. Sem esses argumentos há `input`, `url` e, em limites, `ctx` (`{'le': Decimal('1000')}`). `str(ValidationError)` **contém** o valor enviado (`input_value=…`): nunca logar nem devolver `str(exc)`.
- Corpo JSON que não é objeto (`[1]`) dá `model_type` com `loc ()`; JSON malformado em `model_validate_json` dá `json_invalid` com `loc ()` e texto em inglês no `msg`. Chave duplicada em JSON vale a última.
- `RequestValidationError.errors()` (FastAPI) tem o mesmo formato, com `loc` iniciando em `"path"`, `"query"` ou `"body"`, e `input` presente (ver item 1).

### 8. httpx 0.29.0
- `ASGITransport.__init__(self, app, raise_app_exceptions: bool = True, root_path: str = "", client: tuple[str, int] = ("127.0.0.1", 123))`: o parâmetro `raise_app_exceptions` existe.
- `AsyncClient(transport=ASGITransport(app=app), base_url="http://t")` roda a aplicação em processo, sem rede.
- `content=<gerador assíncrono>` envia sem `Content-Length`: a aplicação vê `transfer-encoding: chunked`. `content=b"…"` envia `content-length`.
- `files=[("file", ("a.csv", b"abc", "text/csv")), ("file", ("b.csv", b"def", "text/csv"))]` (lista de tuplas) envia dois campos de mesmo nome; `data={"kind": "COMPANIES"}` junto vira campo de texto do mesmo multipart.
- Resposta em streaming: `await client.get(...)` devolve a resposta **já lida inteira** (`r.content` com todos os blocos, `is_stream_consumed` verdadeiro, sem `Content-Length`). Para ver bloco a bloco: `async with client.stream("GET", url) as r: [b async for b in r.aiter_bytes()]` (com `ASGITransport` o corpo saiu em um bloco só; não conte com a fronteira dos blocos).
- Exceção da aplicação (inclusive a de iterador de streaming) é relevantada no `await` do cliente quando `raise_app_exceptions=True`.

### 9. pytest-bdd 9.0.1 (`# language: pt`)
- **`<coluna>` dentro de docstring** em `Esquema do Cenário` é substituída (`{"v": "<valor>"}` virou `{"v": "a|b"}`). O argumento `docstring` (str, já sem a indentação) é injetado no step; `datatable` (lista de listas de str, cabeçalho incluído) idem.
- `\|` em célula de `Exemplos` vira `|`. Célula vazia vira `""` (e o id do teste fica `[A-]` ou `[-vazio]`).
- Step de módulo (`@then("…")` no `test_*.py`) **sobrepõe** o mesmo texto do `conftest.py`. Confirmado (rodou o do módulo).
- **`@scenario` com `pytest.mark.skip` num esquema:** `@pytest.mark.skip(...)` **acima** de `@scenario(...)` pula **todos** os exemplos do esquema (`test_pend[e1]`, `[e2]` `SKIPPED`), e a chamada posterior `scenarios("x.feature")` **não duplica** o cenário já declarado no módulo (6 testes no total, nenhum repetido).
- **ATENÇÃO, diverge do arquivo atual:** com o `skip` **abaixo** de `@scenario` (a ordem usada hoje em `tests/acceptance/t8/test_supressao.py`: `@scenario(...)` primeiro, `@pytest.mark.skip` por baixo), o skip **não é aplicado**: os 6 testes rodaram e passaram, inclusive os do esquema "pendente". Em `tests/acceptance/t1/test_decisoes_revisao.py` a ordem é a certa (`skip` por cima).
- Os arquivos `.feature` ficam em `tests/acceptance/` (`bdd_features_base_dir`), então o caminho no `@scenario`/`scenarios` é `t8/<arquivo>.feature`.
