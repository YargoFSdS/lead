# 02 — Cadastro da Receita (T2)

> Alinhada à spec 00 e ao ADR-0003 em 2026-12-21; ajustada ao ADR-0005 (remoção de travas de privacidade) em 2026-12-21
> Dono: T2. Lê: README §2, §4, §5, §6.2, §9, §14 e §17; `00-fase0-contratos.md`; `docs/adr/0003-decisoes-fase0.md`; `docs/adr/0005-remocao-travas-privacidade.md`; `docs/adr/0008-radarlead-como-entrada-da-t1.md`; `docs/provider-contracts.md` (seção "RadarLead — exportação CSV").
> Status: aprovada (dono, 2026-12-23) — Parte I (escopo reduzido pelo ADR-0008). D3: implementar; D4: aceito no piloto; D8: aceito, condicionado à confirmação do Pedro (pergunta 3 do ADR-0008) antes do piloto; D9 e D10 como propostos. PM5 autorizado: os `.feature` da Parte II que não valem mais recebem `@suspenso`. Leitura da lista (R18, I.3, I.13): `csv` da biblioteca padrão em streaming, como na T1 (pedido t1-003), e não Polars — decisão do dono em 2026-12-23; onde o texto abaixo diz Polars, vale isto.

# Parte I — Escopo reduzido: registro a partir da lista do RadarLead (vigente)

**Leia isto primeiro.** O ADR-0008 decidiu que este projeto **não** carrega os dados abertos da Receita: o RadarLead já tem essa base e entrega, por arquivo, as empresas ativas de um nicho. O que o agente da T2 implementa é **só esta Parte I**. A Parte II (texto original, modo "dados abertos") está **suspensa**: não implemente nada dela além das regras que a Parte I cita pelo número.

| Regras da Parte II | Situação |
|---|---|
| R10 (snapshot e idempotência), R12 (etapa `REGISTRY`), R13 (sem custo), R14 (comando `registry load`), R16 (logs; os campos do evento `registry.load.completed` são os de I.10) | **Valem como estão escritas** |
| R7 (classificação do domínio) | Vale sem a contagem: ver R20 |
| R15 (erros de carga) | Vale o que não fala de layout: ver R17 e I.10 |
| R1, R2, R3, R4, R5, R6, R8, R9, R11 | **Suspensas.** Substituídas por R17 a R22 |

## I.1 Objetivo

Entregar (a) a carga que lê os CSVs exportados pelo RadarLead de um diretório e grava em `registry_records` o registro das empresas **já importadas** (situação ativa e domínio do e-mail como sinal para a T3), e (b) o `StepHandler` da etapa `REGISTRY`, que decide a elegibilidade sem custo. As assinaturas congeladas não mudam: `load_registry(deps, *, directory, snapshot)` e `build_handler(deps)`.

## I.2 Escopo

**Dentro:**

- Descoberta dos arquivos `.csv` do RadarLead num diretório local (R17).
- Leitura só das colunas `CNPJ` e `E-mail` (R18) e cruzamento com `companies` (R19).
- Gravação de `registry_records` com situação `ACTIVE`, domínio do e-mail e tipo (R20), com a regra de snapshot de R10.
- Handler da etapa `REGISTRY` (R12 e R13 da Parte II, sem mudança).

**Fora (não faça):**

- Ler arquivos da Receita (Estabelecimentos, Empresas, Sócios), `.zip`, ou qualquer coisa da Parte II marcada como suspensa.
- Gravar **contato**: os contatos da lista são gravados pela T1 na importação (spec 01, R24). A T2 não chama `upsert_contact`.
- Criar linha em `domains`, chamar `mark_shared` ou `set_email_domain_stats`: não há contagem de raízes na base inteira (R20).
- Abrir o `.json`, o `.xlsx` ou o `RESUMO*.md` do RadarLead (o JSON traz nomes de sócios).
- Ler qualquer coluna além de `CNPJ` e `E-mail`.
- Inventar situação cadastral, CNAE ou natureza jurídica: a lista de hoje não traz essas colunas; `cnae_main` e `legal_nature_code` ficam nulos.
- Depender de coluna que o RadarLead ainda não exporta (`Situação Cadastral`, `CNAE Principal`, `Base CNPJ`): estão pedidas ao Pedro (ADR-0008).
- Importar módulo de `app/services/ingestion/` (T1): as trilhas são independentes; a pequena repetição de R18 é intencional.
- Conectar no banco do RadarLead (Opção A): fase posterior, com ADR próprio.
- Tudo o que a seção 2 da Parte II já proíbe e continua fazendo sentido: rede, API de CNPJ de terceiros, gravar `companies.is_head`, lista própria de provedores gratuitos, registrar o comando `registry load`.

## I.3 Caminhos próprios

```text
app/services/registry/
├── __init__.py
├── list_files.py      # R17: descoberta dos CSVs do RadarLead no diretório (sem Polars)
├── list_reader.py     # R18: único módulo que importa Polars; projeta CNPJ e E-mail; lotes
├── records.py         # R18–R20: funções puras (clean_list_cell, email_signal, build_record)
├── status.py          # decide_eligibility (R12). map_status_code NÃO é criado nesta fase
├── loader.py          # caminho fixo: load_registry(); run_load() com dependências injetáveis
├── queries.py         # leituras da T2: CNPJs importados em páginas, última carga, domínios já compartilhados,
│                      #   contagem de contatos REGISTRY da empresa (R12)
├── handler.py         # caminho fixo: build_handler()
└── errors.py          # RegistryLoadError (subclasse de PermanentError) e os códigos REGISTRY_*
tests/unit/t2/
tests/acceptance/t2/
tests/fixtures/t2/radarlead/
```

Não são criados nesta fase: `layout.py`, `files.py`, `expressions.py`, `contacts.py` (são da Parte II).

## I.4 Contratos consumidos

Os da seção 4 da Parte II, menos o que deixou de ser usado: **não** importe `normalize_phone_br`, `ContactUpsert`, `upsert_contact`, `set_email_domain_stats`, `get_or_create_domain`, `mark_shared` nem `SharedReason`. Passam a ser usados também `normalize_cnpj`, `CnpjError`, `normalize_email` e `email_domain` de `app.core.normalize`. As regras de uso (repositórios como funções de módulo, transação aberta por quem chama, tempo só por `deps.clock.now()`) são as mesmas.

## I.5 Contratos expostos

```python
# app/services/registry/loader.py — caminho fixo da spec 00 (assinatura congelada)
async def load_registry(deps: Deps, *, directory: Path, snapshot: str) -> RegistryLoadSummary: ...

# interno; os testes chamam para injetar um provedor gratuito fictício
async def run_load(
    deps: Deps, *, directory: Path, snapshot: str,
    is_free_domain: Callable[[str], bool] = is_free_email_domain,
) -> RegistryLoadSummary: ...

# app/services/registry/list_files.py
RADARLEAD_SIGNATURE: frozenset[str]     # {"id", "cnpj", "estado", "via/origem"} (provider-contracts.md)
def find_list_files(directory: Path) -> ListFiles: ...
# ListFiles(accepted: tuple[Path, ...], ignored: int)   — levanta RegistryLoadError (R17)

# app/services/registry/records.py — funções puras
def clean_list_cell(raw: str | None) -> str | None: ...                      # R18
def email_signal(cell: str | None, *, is_free_domain: Callable[[str], bool],
                 shared_domains: frozenset[str]) -> EmailSignal: ...         # R20
# EmailSignal(domain: str | None, kind: EmailDomainKind | None, invalid: bool)
def build_record(*, cnpj: str, email_cell: str | None, snapshot: str,
                 is_free_domain: Callable[[str], bool],
                 shared_domains: frozenset[str]) -> tuple[RegistryRecordUpsert, EmailSignal]: ...

# app/services/registry/status.py — função pura (igual à da Parte II)
def decide_eligibility(status: RegistryStatus | None, *, company_created_at: datetime,
                       last_load_at: datetime | None) -> RegistryDecision: ...

# app/services/registry/handler.py — caminho fixo da spec 00 (assinatura congelada)
def build_handler(deps: Deps) -> StepHandler: ...        # handler.step == Step.REGISTRY
```

`RegistryLoadSummary` (tipo da spec 00): `snapshot` = o recebido; `files_read` = CSVs do RadarLead abertos; `rows_scanned` = linhas de dados lidas nesses arquivos; `rows_matched` = CNPJs distintos que casaram com `companies`. O resto vai no log (I.10).

## I.6 Regras de negócio (novas)

### R17 — Descoberta dos arquivos da lista

- `directory` é a pasta onde o `radarlead exportar` gravou uma UF (por exemplo `<saida>/por-uf/SC/`), ou qualquer pasta onde o operador juntou os CSVs importados. Só arquivos **regulares diretamente** nessa pasta são considerados: não desce em subpasta e não segue link simbólico.
- Candidato: nome terminado em `.csv` (qualquer caixa). Para cada candidato, lê só a primeira linha (até 64 KiB), tira o BOM, detecta o delimitador como na spec 01 R1 (`;` se a linha tem `;` e não tem `,`; senão `,`), aplica `strip()` e `lower()` a cada nome e confere a assinatura: o cabeçalho contém `id`, `cnpj`, `estado` e `via/origem`.
- Com a assinatura: arquivo **aceito**. Sem ela: **ignorado** e contado (`files_ignored`); nada além da primeira linha é lido.
- `.json`, `.xlsx`, `.md`, `.zip` e qualquer outro nome: **nunca abertos**, nem a primeira linha.
- Erros, antes de qualquer escrita, como `RegistryLoadError`: `snapshot` fora do formato de R10 → `REGISTRY_SNAPSHOT_INVALID` (verificado antes de tocar o disco); diretório inexistente → `REGISTRY_DIR_NOT_FOUND`; nenhum arquivo aceito → `REGISTRY_FILES_MISSING`; primeira linha que não é UTF-8 válido → `REGISTRY_READ_ERROR`.

### R18 — Leitura: só `CNPJ` e `E-mail`

- **Atenção (achados da T1, pedido t1-003):** o Polars 2.2.0 descomprime zlib/gzip sozinho, `collect_batches` segura o arquivo inteiro na memória e o erro de aspa aberta carrega o resto do arquivo na exceção. Antes de aprovar esta spec, reavaliar estes riscos para `list_reader.py` (ou ler a lista com o leitor da T1).
- `list_reader.py` lê cada arquivo aceito com Polars (`infer_schema=False`, `encoding="utf8"`, o delimitador de R17) e a **primeira** operação do plano é o `select` das colunas `cnpj` e `e-mail` (nomes normalizados). Nenhuma outra coluna vira objeto Python. Se o arquivo não tem a coluna `e-mail`, todas as linhas ficam sem e-mail. Confirme no Context7 os parâmetros do Polars da versão fixada no `pyproject.toml`.
- Lotes de no máximo 50.000 linhas; a leitura é bloqueante e roda em `asyncio.to_thread`.
- `clean_list_cell(raw)`: `None` → `None`; `strip()`; se começa com `'` e o caractere seguinte é `=`, `+`, `-` ou `@`, retira **um** apóstrofo (é a proteção contra fórmula do RadarLead); vazio → `None`.
- CNPJ: `normalize_cnpj(clean_list_cell(célula))`. Célula vazia ou `CnpjError` → a linha é descartada e conta em `rows_malformed`. O motivo não é guardado e o valor não é logado.
- Erro de leitura no meio de um arquivo (bytes inválidos, arquivo truncado) → `REGISTRY_READ_ERROR`; lotes já gravados permanecem e a carga pode ser repetida (R10). A mensagem do leitor não é logada nem impressa.

### R19 — Cruzamento só com os CNPJs importados

1. `queries.py` lê os CNPJs de `companies` em páginas de 50.000 e monta o conjunto `wanted`.
2. Só linhas cujo CNPJ normalizado está em `wanted` seguem adiante. As demais contam só em `rows_scanned`.
3. CNPJ repetido (no mesmo arquivo ou em dois arquivos da pasta): vale a **primeira** ocorrência, na ordem dos arquivos por nome e das linhas dentro do arquivo.
4. `imported_without_record` (log) = CNPJs de `wanted` que não apareceram em nenhum arquivo aceito. Eles ficam sem registro; R12 decide o que a etapa faz (empresa de CSV genérico encerra como `NOT_IN_REGISTRY`; ver D4).

### R20 — O registro gravado

Para cada CNPJ cruzado, `build_record` monta:

| Campo de `RegistryRecordUpsert` | Valor |
|---|---|
| `cnpj` | o CNPJ normalizado |
| `status` | `RegistryStatus.ACTIVE`, **sempre**: o RadarLead só exporta lead com CNPJ de estabelecimento ativo na base dele (provider-contracts.md; D8) |
| `status_date` | `None` (a lista não traz) |
| `is_head` | `cnpj[8:12] == "0001"` |
| `legal_nature_code`, `cnae_main` | `None` (a lista não traz) |
| `email_domain`, `email_domain_kind` | de `email_signal` (abaixo) |
| `snapshot` | o argumento |

`email_signal(célula de E-mail)`:

| Condição (primeira que casar) | `domain` | `kind` | `invalid` |
|---|---|---|---|
| `clean_list_cell` devolve `None` | `None` | `None` | `False` |
| `normalize_email` devolve `None` | `None` | `None` | `True` |
| `normalize_fqdn(email_domain(valor))` devolve `None` | `None` | `None` | `True` |
| `is_free_domain(domínio)` | o domínio | `FREE_PROVIDER` | `False` |
| o domínio está em `shared_domains` (os `fqdn` de `domains` com `is_shared = true`, lidos uma vez por carga em `queries.py`) | o domínio | `SHARED` | `False` |
| caso contrário | o domínio | `CORPORATE` | `False` |

- O endereço completo **não** é guardado em `registry_records` (só o domínio) e não vira contato aqui.
- `email_domain_root_count` fica **nulo** em todo registro: `set_email_domain_stats` não é chamado. A T2 reduzida nunca marca domínio como compartilhado; só respeita a marca que já existe.
- Gravação: `bulk_upsert_registry_records(session, rows, now=deps.clock.now())` em lotes de até 1.000, uma transação curta por lote. Vale a tabela de R10 (snapshot mais antigo não regride; `skipped_older_snapshot` = enviadas − devolvidas).

### R21 — O que a carga não toca

Depois de qualquer carga, por qualquer caminho, estas tabelas têm exatamente as mesmas linhas de antes: `companies`, `contacts`, `contact_checks`, `domains`, `company_domains`, `evidence`, `company_domain_evidence`, `suppression_list`, `jobs`, `job_items`, `provider_usage`. A carga só escreve em `registry_records`.

### R22 — Ordem de operação

1. `import-companies --file <lista>.csv` (T1) — cria as empresas e os contatos.
2. `registry load --dir <pasta da lista> --snapshot <AAAA-MM>` (esta trilha) — `AAAA-MM` é o mês da base da Receita que o RadarLead usou (aparece no `RESUMO-<UF>.md` como "Base CNPJ"; formato exato a confirmar com o Pedro). Na dúvida, o operador usa o mês em que a lista foi exportada.
3. Criação do job.

Se o passo 2 for esquecido, a etapa `REGISTRY` falha com `REGISTRY_SNAPSHOT_MISSING` ou `REGISTRY_LOAD_STALE` (R12), sem custo: é a guarda que avisa o operador. A T2 não lê `imports` e não confere se o arquivo da pasta é o mesmo que foi importado: o cruzamento é por CNPJ.

## I.7 Cenários de aceite (BDD)

**Continua valendo, sem mudança de texto:** `tests/acceptance/t2/etapa_registry.feature` (Parte II, seção 7). Os steps desse arquivo gravam `registry_records` e contatos direto pelos repositórios; não dependem do formato da carga.

**Suspensos (não ativar os steps; PM5 do ADR-0008):** `carga_receita.feature`, `sinal_dominio.feature` e `contatos_cadastro.feature`.

**Novo, a escrever depois da aprovação:** `tests/acceptance/t2/registro_da_lista.feature`. Todos os cenários abaixo são novos e estão **a aprovar**. Convenções: "uma pasta de lista … com o arquivo …" gera em `tmp_path` um CSV com o cabeçalho real de 34 colunas do RadarLead (BOM, vírgula, CRLF); coluna não citada: `id` recebe o CNPJ sem máscara, `Estado` vale `confirmado`, `Via/Origem` vale `principal (porta1_receita)`, `E-mail` fica vazio, e **todas as outras** recebem o marcador `NAO-LER`; "a carga da lista … é executada" chama `run_load` via `run(...)`; "dado materializado pela carga" é qualquer lote entregue por `list_reader.py`, observado por espião; "arquivos abertos" é observado por espião de abertura de arquivo; os steps de registro, log e comando são os mesmos da Parte II.

```gherkin
# language: pt
@t2 @radarlead
Funcionalidade: Registro do cadastro a partir da lista do RadarLead
  Para saber sem custo quais empresas seguem no pipeline, sem carregar a base da Receita
  Como operador do lote
  Quero que a lista exportada pelo RadarLead gere o registro das empresas que importei

  Contexto:
    Dado as empresas importadas com CNPJ "11222333000181", "11222333000262" e "A1B2C3D4000193"

  # novo 2026-12-21 ADR-0008
  @R17 @R19 @R20
  Cenário: só os CNPJs importados ganham registro, todos ativos
    Dado uma pasta de lista "SC" com o arquivo "barbearias-SC.csv":
      | CNPJ               | E-mail                         |
      | 11.222.333/0001-81 | contato@empresa.example        |
      | 11.222.333/0002-62 |                                |
      | A1B2C3D4000193     |                                |
      | 33.444.555/0001-81 | contato@nao-importada.example  |
    Quando a carga da lista "SC" com snapshot "2026-12" é executada
    Então existem exatamente 3 registros do cadastro
    E não existe registro do cadastro para o CNPJ "33444555000181"
    E todos os registros do cadastro têm situação ACTIVE e snapshot "2026-12"
    E o resumo da carga informa 4 linhas lidas e 3 cruzadas
    E o log da carga informa 0 importados sem registro

  # novo 2026-12-21 ADR-0008
  @R20
  Cenário: o registro guarda matriz pela ordem do CNPJ e deixa CNAE, natureza e data vazios
    Dado uma pasta de lista "SC" com o arquivo "barbearias-SC.csv":
      | CNPJ               |
      | 11.222.333/0001-81 |
      | 11.222.333/0002-62 |
    Quando a carga da lista "SC" com snapshot "2026-12" é executada
    Então o registro do CNPJ "11222333000181" indica matriz
    E o registro do CNPJ "11222333000262" não indica matriz
    E o registro do CNPJ "11222333000181" não tem CNAE, natureza jurídica nem data de situação

  # novo 2026-12-21 ADR-0008
  @R20
  Esquema do Cenário: o domínio do e-mail da lista vira sinal classificado
    Dado que "webmail-gratis.example" está na lista de provedores gratuitos
    E o domínio "contabilidade.example" está marcado como compartilhado com o motivo REGISTRY_ROOT_COUNT
    E uma pasta de lista "SC" com o arquivo "barbearias-SC.csv":
      | CNPJ               | E-mail  |
      | 11.222.333/0001-81 | <email> |
    Quando a carga da lista "SC" com snapshot "2026-12" é executada
    Então o registro do CNPJ "11222333000181" tem domínio de e-mail "<dominio>" do tipo <tipo>
    E o registro do CNPJ "11222333000181" não tem contagem de raízes

    Exemplos:
      | email                               | dominio                | tipo          |
      | Contato@Empresa.Example             | empresa.example        | CORPORATE     |
      | maria@webmail-gratis.example        | webmail-gratis.example | FREE_PROVIDER |
      | fiscal@contabilidade.example        | contabilidade.example  | SHARED        |

  # novo 2026-12-21 ADR-0008
  @R20
  Esquema do Cenário: e-mail ausente ou inválido deixa o registro sem domínio
    Dado uma pasta de lista "SC" com o arquivo "barbearias-SC.csv":
      | CNPJ               | E-mail  |
      | 11.222.333/0001-81 | <email> |
    Quando a carga da lista "SC" com snapshot "2026-12" é executada
    Então o registro do CNPJ "11222333000181" tem situação ACTIVE
    E o registro do CNPJ "11222333000181" não tem domínio de e-mail nem tipo de domínio
    E o log da carga informa <invalidos> e-mails sem domínio aproveitável

    Exemplos:
      | email              | invalidos |
      |                    | 0         |
      | sem-arroba.example | 1         |
      | contato@semponto   | 1         |

  # novo 2026-12-21 ADR-0008
  @R18 @R21 @privacidade
  Cenário: a carga só lê CNPJ e e-mail e não grava contato, domínio nem vínculo
    Dado uma pasta de lista "SC" com o arquivo "barbearias-SC.csv":
      | CNPJ               | E-mail                         | Telefone        |
      | 11.222.333/0001-81 | Fiscal.Marcador@Empresa.Example | (48) 99999-0001 |
    Quando a carga da lista "SC" com snapshot "2026-12" é executada
    Então nenhum dado materializado pela carga contém o marcador "NAO-LER"
    E nenhum dado materializado pela carga contém "99999-0001" em qualquer caixa
    E nenhuma coluna do registro do CNPJ "11222333000181" contém "fiscal.marcador" em qualquer caixa
    E o log não contém "fiscal.marcador" em qualquer caixa
    E nenhum contato foi criado
    E nenhum vínculo de domínio foi criado
    E o domínio "empresa.example" não foi criado na tabela de domínios

  # novo 2026-12-21 ADR-0008
  @R17 @privacidade
  Cenário: o JSON, a planilha e o resumo do RadarLead nunca são abertos
    Dado uma pasta de lista "SC" com o arquivo "barbearias-SC.csv":
      | CNPJ               |
      | 11.222.333/0001-81 |
    E a pasta "SC" também contém os arquivos "barbearias-SC.json", "barbearias-SC.xlsx" e "RESUMO-SC.md"
    Quando a carga da lista "SC" com snapshot "2026-12" é executada
    Então somente o arquivo "barbearias-SC.csv" foi aberto
    E existem exatamente 1 registros do cadastro

  # novo 2026-12-21 ADR-0008
  @R17
  Cenário: CSV sem o cabeçalho do RadarLead é ignorado e contado
    Dado uma pasta de lista "SC" com o arquivo "barbearias-SC.csv":
      | CNPJ               |
      | 11.222.333/0001-81 |
    E a pasta "SC" também contém um CSV genérico "outra.csv" com o CNPJ "11222333000262"
    Quando a carga da lista "SC" com snapshot "2026-12" é executada
    Então existem exatamente 1 registros do cadastro
    E não existe registro do cadastro para o CNPJ "11222333000262"
    E o log da carga informa 1 arquivos ignorados

  # novo 2026-12-21 ADR-0008
  @R17
  Esquema do Cenário: pasta inutilizável falha antes de gravar
    Dado uma pasta de lista "SC" <defeito>
    Quando a carga da lista "SC" com snapshot "2026-12" é executada
    Então a carga falha com o erro <erro>
    E existem exatamente 0 registros do cadastro

    Exemplos:
      | defeito                                   | erro                   |
      | inexistente                               | REGISTRY_DIR_NOT_FOUND |
      | vazia                                     | REGISTRY_FILES_MISSING |
      | só com um CSV genérico                    | REGISTRY_FILES_MISSING |
      | só com o arquivo "barbearias-SC.json"     | REGISTRY_FILES_MISSING |

  # novo 2026-12-21 ADR-0008
  @R18 @R19
  Cenário: linha sem CNPJ ou com CNPJ inválido é pulada e contada
    Dado uma pasta de lista "SC" com o arquivo "barbearias-SC.csv":
      | id             | CNPJ               |
      |                | 11.222.333/0001-81 |
      | ext:osm:123456 |                    |
      |                | 11.222.333/0001-80 |
    Quando a carga da lista "SC" com snapshot "2026-12" é executada
    Então existem exatamente 1 registros do cadastro
    E o log da carga informa 2 linhas ilegíveis
    E o log da carga informa 2 importados sem registro

  # novo 2026-12-21 ADR-0008
  @R19
  Cenário: CNPJ repetido em dois arquivos da pasta vale a primeira ocorrência
    Dado uma pasta de lista "SC" com o arquivo "a-SC.csv":
      | CNPJ               | E-mail                   |
      | 11.222.333/0001-81 | contato@primeira.example |
    E a pasta "SC" também tem o arquivo do RadarLead "b-SC.csv":
      | CNPJ               | E-mail                  |
      | 11.222.333/0001-81 | contato@segunda.example |
    Quando a carga da lista "SC" com snapshot "2026-12" é executada
    Então existem exatamente 1 registros do cadastro
    E o registro do CNPJ "11222333000181" tem domínio de e-mail "primeira.example" do tipo CORPORATE

  # novo 2026-12-21 ADR-0008
  @R10 @R20
  Cenário: recarregar a mesma lista não duplica e snapshot mais antigo não regride
    Dado uma pasta de lista "SC" com o arquivo "barbearias-SC.csv":
      | CNPJ               | E-mail                  |
      | 11.222.333/0001-81 | contato@empresa.example |
    E a carga da lista "SC" com snapshot "2026-12" foi executada
    Quando a carga da lista "SC" com snapshot "2026-11" é executada
    Então existem exatamente 1 registros do cadastro
    E todos os registros do cadastro têm situação ACTIVE e snapshot "2026-12"
    E o log da carga informa 1 registros ignorados por snapshot mais antigo

  # novo 2026-12-21 ADR-0008
  @R14 @R16 @privacidade
  Cenário: comando registry load lê a pasta da lista e imprime só contagens
    Dado uma pasta de lista "SC" com o arquivo "barbearias-SC.csv":
      | CNPJ               | E-mail                  |
      | 11.222.333/0001-81 | contato@empresa.example |
    Quando o comando "registry load" é executado com a pasta "SC" e "--snapshot 2026-12"
    Então o comando termina com código 0
    E a saída contém 1 linhas lidas e 1 cruzadas
    E a saída não contém CNPJ, domínio, e-mail nem telefone
    E o log não contém "contato@empresa.example"

  # novo 2026-12-21 ADR-0008
  @R22 @R12 @custo
  Cenário: empresa importada da lista e registrada segue para a descoberta gratuita
    Dado uma pasta de lista "SC" com o arquivo "barbearias-SC.csv":
      | CNPJ               |
      | 11.222.333/0001-81 |
    E a carga da lista "SC" com snapshot "2026-12" foi executada
    Quando a etapa REGISTRY roda para a empresa "11222333000181"
    Então o resultado da etapa é DONE
    E a próxima etapa proposta é DOMAIN_FREE
    E a elegibilidade da empresa fica ELIGIBLE
    E nenhuma chamada paga foi registrada

  # novo 2026-12-21 ADR-0008
  @R22 @R12
  Cenário: empresa importada que não está em nenhuma lista da pasta encerra sem custo
    Dado uma pasta de lista "SC" com o arquivo "barbearias-SC.csv":
      | CNPJ               |
      | 11.222.333/0001-81 |
    E a carga da lista "SC" com snapshot "2026-12" foi executada
    Quando a etapa REGISTRY roda para a empresa "11222333000262"
    Então nenhuma próxima etapa é proposta
    E a elegibilidade da empresa fica NOT_IN_REGISTRY
    E nenhuma chamada paga foi registrada
```

Critérios do README §17 cobertos pela T2 reduzida: "Encerrar empresas não ativas sem nenhuma chamada paga" — pela etapa (R12, R13; `etapa_registry.feature`). A garantia de que a lista só traz ativas é do RadarLead (D8). A parte de "nunca confirmar … domínio compartilhado" que vinha da contagem do cadastro (R8, R9) **não é coberta** nesta fase; fica com a T3 (raízes vinculadas) e com o filtro de contador do RadarLead.

## I.8 Testes unitários obrigatórios (TDD)

`tests/unit/t2/test_list_files.py` (R17)

- Aceitos: `barbearias-SC.csv`, `X.CSV`, com e sem BOM, com `,` e com `;`, cabeçalho em outra ordem e em maiúsculas. Ignorados e contados: CSV genérico, CSV sem `id`, sem `Estado`, sem `Via/Origem`. Nunca abertos (espião): `.json`, `.xlsx`, `.md`, `.zip`, subpasta, link simbólico para fora.
- Cada erro de R17 como `RegistryLoadError` com o código; `str(erro)` é só o código.

`tests/unit/t2/test_records.py` (R18, R20)

| `clean_list_cell(entrada)` | Saída |
|---|---|
| `None`, `""`, `"   "` | `None` |
| `" contato@empresa.example "` | `"contato@empresa.example"` |
| `"'-x@empresa.example"`, `"'+x@empresa.example"` | sem o apóstrofo |
| `"'aspas"` | `"'aspas"` |

| `email_signal(célula)` (com `webmail-gratis.example` gratuito e `contabilidade.example` em `shared_domains`) | `(domain, kind, invalid)` |
|---|---|
| `None`, `""` | `(None, None, False)` |
| `"sem-arroba.example"`, `"contato@semponto"`, `"a@b@empresa.example"` | `(None, None, True)` |
| `"Contato@Empresa.Example"` | `("empresa.example", CORPORATE, False)` |
| `"contato@www.empresa.example"` | `("empresa.example", CORPORATE, False)` |
| `"maria@webmail-gratis.example"` | `("webmail-gratis.example", FREE_PROVIDER, False)` |
| `"fiscal@contabilidade.example"` | `("contabilidade.example", SHARED, False)` |

- `build_record(cnpj="11222333000181", email_cell=None, snapshot="2026-12", …)` → `status=ACTIVE`, `status_date=None`, `is_head=True`, `legal_nature_code=None`, `cnae_main=None`, `email_domain=None`, `email_domain_kind=None`, `snapshot="2026-12"`; com `cnpj="11222333000262"` → `is_head=False`.
- O registro montado a partir de `"Fiscal.Marcador@Empresa.Example"` não contém `fiscal.marcador` em nenhum campo.

`tests/unit/t2/test_list_reader.py` (R18)

- O lote entregue tem só as chaves `cnpj` e `e-mail`; nenhuma célula das outras 32 colunas (marcador `NAO-LER`); arquivo sem a coluna `E-mail` entrega `None`; lotes ≤ 50.000; CNPJ com máscara chega como texto.
- Bytes inválidos no meio do arquivo → `REGISTRY_READ_ERROR`, e `str(erro)` não contém conteúdo da linha (marcador).

`tests/unit/t2/test_status.py`: só a parte de `decide_eligibility` da Parte II (seção 8). `map_status_code` não existe nesta fase.

Testes com banco (em `tests/acceptance/t2/`, pytest comum): tabela de R10 com a carga da lista; lotes de gravação ≤ 1.000; os quatro campos de `RegistryLoadSummary`; R21 (contagem de linhas das onze tabelas igual antes e depois); `load_registry` com snapshot `2026`, `dez-2026`, `2026-13` → `REGISTRY_SNAPSHOT_INVALID` sem tocar o disco; todos os testes de handler da Parte II (seção 8).

## I.9 Fixtures

Em `tests/fixtures/t2/radarlead/` (fictícias, domínios `.example`, escritas à mão; **nenhum arquivo real do RadarLead**): `SC/barbearias-SC.csv` (cabeçalho real de 34 colunas, cerca de 10 leads: com e sem e-mail, gratuito e corporativo, um sem CNPJ, um com CNPJ alfanumérico; colunas não lidas com `NAO-LER`), `SC/barbearias-SC.json` e `SC/RESUMO-SC.md` (iscas com `NAO-LER`, para o teste de que não são abertos), `generico/outra.csv` (CSV genérico). O gerador usado pelos steps fica em `tests/fixtures/t2/radarlead/builders.py`.

## I.10 Erros, limites e observabilidade

- Carga (`RegistryLoadError.code`): `REGISTRY_SNAPSHOT_INVALID`, `REGISTRY_DIR_NOT_FOUND`, `REGISTRY_FILES_MISSING`, `REGISTRY_READ_ERROR`. `REGISTRY_FILES_NOT_EXTRACTED` e `REGISTRY_LAYOUT_MISMATCH` não são usados nesta fase.
- Etapa: `REGISTRY_SNAPSHOT_MISSING` e `REGISTRY_LOAD_STALE` (R12).
- Contadores do job: os de R12 (`registry.active`, `registry.inactive`, `registry.not_found`, `registry.contacts_email`, `registry.contacts_phone`). Os dois últimos contam os contatos `REGISTRY` que a **T1** gravou.
- Evento `registry.load.completed`: `snapshot`, `list_files`, `files_ignored`, `rows_malformed`, `imported_without_record`, `upserted`, `skipped_older_snapshot`, `email_domain_invalid`, `domains_corporate`, `domains_free`, `domains_shared`, `duration_seconds`. Os demais eventos são os de R16.
- **Nunca logado:** CNPJ, e-mail, domínio, qualquer célula, linha bruta, caminho de diretório, mensagem de exceção do leitor.
- Limites: lotes de leitura de 50.000; gravação de 1.000; páginas de 50.000 CNPJs importados.

## I.11 Segurança e privacidade

| Risco | Tratamento | Teste |
|---|---|---|
| E-mail da lista em log, saída do comando ou `registry_records` | R20: só o domínio é guardado; I.10: nada de célula no log | cenários `@privacidade` |
| Telefone, endereço, prova e demais colunas lidos "por conveniência" | R18: `select` de `CNPJ` e `E-mail` como primeira operação | cenário "a carga só lê CNPJ e e-mail…"; `test_list_reader.py` |
| Nomes de sócios do JSON do RadarLead entrando no sistema | R17: só `.csv` com a assinatura é aberto | cenário "o JSON, a planilha e o resumo… nunca são abertos" |
| Link simbólico na pasta apontando para fora | R17: só arquivo regular diretamente na pasta | `test_list_files.py` |
| Empresa inativa tratada como ativa porque a lista está velha | R22: `--snapshot` registra o mês da base; D8 e pergunta 3 ao Pedro; a Opção A resolve de vez | revisão; piloto |
| Gasto com empresa sem registro | R12, R13 | `etapa_registry.feature` |

## I.12 Pedidos à Fase 0

Nenhum pedido novo de código. Pedidos de texto e de cenários: PM1 e PM5 do ADR-0008. Continua valendo o pedido 1 da seção 12 da Parte II (step compartilhado para o contador da etapa).

## I.13 Critério de pronto

- `make lint type test` verde, sem rede.
- Todos os cenários de `registro_da_lista.feature` e de `etapa_registry.feature` e todos os casos de I.8 passando; R10, R12, R13, R14, R16 e R17 a R22 citadas em pelo menos um teste.
- Cobertura de linhas ≥ 85% em `app/services/registry/`.
- Polars importado só em `list_reader.py`; nenhuma importação de `httpx`, `dns`, `app/providers/` ou `app/services/ingestion/` no pacote.
- Nenhuma chamada a `upsert_contact`, `get_or_create_domain`, `mark_shared` ou `set_email_domain_stats`; nenhum SQL de escrita fora de `app/repositories/`.
- Os nomes de coluna do RadarLead aparecem só em `list_files.py` (assinatura) e `list_reader.py` (`cnpj`, `e-mail`).
- O stub `PassThroughHandler` deixa de ser importado por `app/services/registry/handler.py`.
- Itens `A CONFIRMAR` de `docs/provider-contracts.md` continuam marcados até a resposta do Pedro.

## I.14 Fora de escopo e decisões adiadas

- **Opção A** (ler `cnpj_atual.vw_cnpj` e `radar_enriquecimento.leads` do PostgreSQL do RadarLead): traria situação real e atual, CNAE, natureza e contagem de empresas por domínio. Exige DSN e papel de banco (arquivos congelados): ADR próprio, depois do piloto.
- Ler `Situação Cadastral`, `CNAE Principal` e `Base CNPJ` da lista, quando o Pedro confirmar que vai exportá-las e com que título.
- Modo dados abertos (Parte II): só volta se o projeto precisar funcionar sem o RadarLead.
- Registro para empresas importadas pelo CSV genérico (D4).

## I.15 Questões ao dono (escopo reduzido)

| # | Pergunta | Proposta |
|---|---|---|
| D3 (ADR-0008) | Implementar esta T2 reduzida, ou manter o stub da Fase 0 (marca tudo `ELIGIBLE`) até a Opção A? | Implementar: são poucas tarefas, tira o stub e guarda o sinal de domínio que a spec 01 R24 deixou de criar |
| D4 (ADR-0008) | Empresa importada só pelo CSV genérico fica sem registro e encerra como `NOT_IN_REGISTRY`. | Aceitar no piloto |
| D8 | A lista não traz situação cadastral; todo lead com CNPJ é gravado `ACTIVE`, com base no que o código do RadarLead faz. | Aceitar, condicionado à resposta do Pedro à pergunta 3 do ADR-0008 **antes do piloto** (não antes de implementar). Se houver exceção, a regra passa a exigir a coluna `Situação Cadastral` |
| D9 | `cnae_main` e `legal_nature_code` ficam nulos. Alguma trilha precisa deles no piloto? | Não (a spec 02 original só guardava) |
| D10 | Sem a contagem de raízes, nenhum domínio vira `SHARED` pelo cadastro. | Aceitar: o RadarLead já esvazia e-mail de contador (mais de 3 empresas) e a T3 tem o próprio critério |

---

# Parte II — Modo dados abertos da Receita (SUSPENSO pelo ADR-0008 — não implementar)

> O texto abaixo é a spec original da T2 (carga dos dados abertos do CNPJ). Fica preservado para o caso de o projeto precisar funcionar sem o RadarLead. **Dele só valem, hoje, as regras que a Parte I cita** (R7 sem contagem, R10, R12, R13, R14, R15 em parte, R16) e o arquivo `etapa_registry.feature`.

**Mudança do ADR-0005 (vale acima do texto anterior desta spec).** O e-mail completo e os telefones 1 e 2 do estabelecimento passam a ser lidos e gravados como contatos da empresa com `origin = REGISTRY` (R11). Continuam valendo: supressão, máscara em log, quadro societário não lido, razão social e nomes não lidos, fax e endereço não lidos, nenhum endereço gerado por adivinhação.

## 1. Objetivo

Entregar a carga em streaming dos dados abertos do CNPJ cruzada com os CNPJs importados (`registry_records` e os contatos cadastrais de origem `REGISTRY`) e o `StepHandler` da etapa `REGISTRY`, que encerra sem custo as empresas não ativas e deixa o domínio do e-mail cadastrado como sinal para a T3.

## 2. Escopo

**Dentro:**

- Descoberta e leitura dos arquivos de Estabelecimentos e de Empresas já extraídos em um diretório local.
- Cruzamento em streaming (Polars lazy) com os CNPJs de `companies`; só os que casam vão para o banco.
- Situação cadastral, data da situação, indicador de matriz, CNAE principal e natureza jurídica.
- Domínio do e-mail cadastrado, classificado como `FREE_PROVIDER`, `CORPORATE` ou `SHARED` (sem domínio = colunas nulas), guardado em `registry_records` como sinal.
- E-mail completo e telefones 1 e 2 (DDD + número) dos estabelecimentos cruzados e ativos, normalizados e gravados como contatos da empresa com `origin = REGISTRY` (ADR-0005; R11).
- Contagem de raízes de CNPJ distintas por domínio, na base inteira, e marcação de domínio compartilhado.
- Controle de snapshot e recarga idempotente.
- Os dois caminhos fixos da spec 00: `load_registry` (chamado por `app/cli.py`) e `build_handler` (etapa `REGISTRY`).

**Fora (não faça):**

- Baixar arquivos da Receita, descompactar `.zip`, acessar qualquer rede. O operador baixa e extrai.
- Ler arquivos de Sócios, Simples ou tabelas de domínio (Países, Municípios, Qualificações, Naturezas, CNAEs).
- Materializar razão social, nome fantasia, endereço, fax ou qualquer coluna fora da lista de R2 — nem "só para completar a empresa".
- Materializar e-mail ou telefone de estabelecimento que **não** casa com um CNPJ importado: na passada 2 (base inteira) só o domínio sai do Polars.
- Criar evidência ou `company_domains`. O sinal fica em `registry_records`; quem cria o candidato `REGISTRY_EMAIL` é a T3. Contato a T2 cria, mas só os de R11 (origem `REGISTRY`), e só pelo repositório.
- Gerar endereço que não está no cadastro (`contato@<domínio>`, `rh@`, variações): só entra o valor lido da célula.
- Avaliar "cara de pessoa física" ou classificar departamento do contato: `looks_personal` fica `False` e `department` fica `UNKNOWN` (spec 00, Q19 e §5.4.7).
- Gravar em `contact_checks`: validar é da T6.
- Carregar a base inteira no banco ou em memória.
- Consultar API de CNPJ de terceiros.
- Desmarcar domínio compartilhado.
- Decidir vínculo de domínio.
- Gravar `companies.is_head`: a coluna é derivada do CNPJ e protegida por `CHECK` (spec 00 §5.6). O indicador do cadastro fica só em `registry_records.is_head`.
- Manter lista própria de provedores gratuitos: a lista é única, em `config/free_email_domains.txt` (spec 00), lida por `is_free_email_domain`.
- Registrar o comando `registry load`: `app/cli.py` é da Fase 0 e chama `load_registry` direto.

## 3. Caminhos próprios

```text
app/services/registry/
├── __init__.py
├── layout.py          # posições das colunas e códigos do layout oficial (constantes)
├── files.py           # descoberta e verificação dos arquivos do diretório
├── expressions.py     # expressões Polars: CNPJ, situação, data, domínio do e-mail
├── status.py          # mapa código → RegistryStatus; decisão de elegibilidade (puro)
├── contacts.py        # R11: células de e-mail e telefone → contatos normalizados (puro; sem banco, sem log)
├── loader.py          # caminho fixo: load_registry(); run_load() com dependências injetáveis
├── queries.py         # leituras específicas da T2 (CNPJs importados com id, última carga, domínios já compartilhados,
│                      #   registros ativos do snapshot, contagem de contatos REGISTRY da empresa)
├── handler.py         # caminho fixo: build_handler(); classe interna do handler
└── errors.py          # RegistryLoadError (subclasse de PermanentError) e os códigos REGISTRY_*
tests/unit/t2/
tests/acceptance/t2/
tests/fixtures/t2/
```

## 4. Contratos consumidos

Nomes e assinaturas da spec 00 (literais). Onde a spec 00 e esta divergirem, vale a spec 00.

```python
from app.core.errors import PermanentError
from app.core.logging import get_logger
from app.core.normalize import normalize_fqdn, is_free_email_domain
from app.core.normalize import normalize_email, normalize_phone_br   # R11; devolvem None para valor inválido
from app.domain.deps import Deps        # settings, clock, session_factory
from app.domain.enums import (
    ContactOrigin,         # REGISTRY é o usado aqui (ADR-0005)
    ContactType,           # EMAIL, PHONE
    Step,                  # REGISTRY, DOMAIN_FREE, ...
    StepOutcome,           # DONE, SKIPPED  (falha é exceção, não desfecho)
    RegistryStatus,        # ACTIVE, SUSPENDED, UNFIT, CLOSED, VOID  (não existe UNKNOWN)
    EmailDomainKind,       # CORPORATE, FREE_PROVIDER, SHARED  (sem domínio = coluna nula; não existe NONE)
    Eligibility,           # PENDING, ELIGIBLE, INELIGIBLE, NOT_IN_REGISTRY
    SharedReason,          # REGISTRY_ROOT_COUNT é o usado aqui
)
from app.domain.models import (
    StepContext,           # job_id, job_item_id, company_id, step, options, attempt
    StepResult,            # outcome, next_step, counters
    RegistryLoadSummary,   # snapshot, files_read, rows_scanned, rows_matched
)
from app.domain.ports import StepHandler
from app.repositories.models import CompanyRow, ContactRow, DomainRow, RegistryRecordRow   # só para leituras (select)
from app.repositories.types import RegistryRecordUpsert, ContactUpsert
from app.repositories.contacts import upsert_contact
#   upsert_contact(session, data: ContactUpsert, *, pepper: bytes, now: datetime) -> UUID | None   (None = suprimido)
from app.repositories.registry import (
    bulk_upsert_registry_records,   # (session, rows, *, now) -> int  (inseridas ou atualizadas; até 1.000 linhas)
    set_email_domain_stats,         # (session, *, email_domain, root_count, kind) -> int
    get_registry_record,            # (session, cnpj) -> RegistryRecordRow | None
)
from app.repositories.companies import get_company, set_eligibility   # set_eligibility(session, company_id, eligibility, *, now)
from app.repositories.domains import get_or_create_domain, mark_shared
#   get_or_create_domain(session, raw) -> DomainRow
#   mark_shared(session, domain_id, reason, *, now) -> list[UUID]
```

Regras de uso:

- Repositórios são **funções de módulo** `async def f(session, ...)`; não existem classes `XRepository`. A T2 abre as próprias transações curtas: `async with deps.session_factory() as session, session.begin(): ...`.
- `StepContext` **não** traz a empresa nem a sessão: o handler lê a empresa com `get_company(session, ctx.company_id)`.
- O handler não devolve falha: levanta `PermanentError("", error_code="REGISTRY_...")` e o worker grava o `error_code` no item (spec 00 §5.4.10). "Encerrar o pipeline da empresa" é devolver `next_step=None`.
- Leituras específicas (`queries.py`): CNPJs de `companies` em páginas, com o `id` de cada uma; `max(loaded_at)` de `registry_records`; quais domínios já estão em `domains` com `is_shared = true`; dentre uma lista de CNPJs, quais têm registro com `snapshot` igual ao da carga e `status = ACTIVE` (R11); quantos contatos de `origin = REGISTRY` a empresa tem, por tipo (R12). São `select()` sobre `app.repositories.models`.
- Contato só é gravado por `upsert_contact`; a T2 não escreve SQL em `contacts`. O pepper é `deps.settings.pepper`.
- Tempo só por `deps.clock.now()`; nos testes, `FrozenClock`.

## 5. Contratos expostos

```python
# app/services/registry/loader.py — caminho fixo da spec 00 (assinatura congelada)
async def load_registry(deps: Deps, *, directory: Path, snapshot: str) -> RegistryLoadSummary: ...

# interno; é o que os testes chamam quando precisam injetar um provedor gratuito fictício
async def run_load(
    deps: Deps, *, directory: Path, snapshot: str,
    is_free_domain: Callable[[str], bool] = is_free_email_domain,
) -> RegistryLoadSummary: ...

# app/services/registry/errors.py
class RegistryLoadError(PermanentError):
    """Erro de carga. O código é um dos REGISTRY_* de §10; a mensagem é só o código."""

# app/services/registry/status.py — funções puras
def map_status_code(code: str | None) -> RegistryStatus | None: ...     # None = código desconhecido
def decide_eligibility(status: RegistryStatus | None, *, company_created_at: datetime,
                       last_load_at: datetime | None) -> RegistryDecision: ...
# RegistryDecision(eligibility: Eligibility | None, next_step: Step | None,
#                  counter: str | None, error_code: str | None)

# app/services/registry/contacts.py — função pura (R11); interna da T2
@dataclass(frozen=True, slots=True)
class RegistryContacts:
    contacts: tuple[tuple[ContactType, str], ...]   # (tipo, valor normalizado), sem repetição, e-mail primeiro
    email_invalid: int                              # 0 ou 1
    phone_invalid: int                              # 0, 1 ou 2

def build_registry_contacts(*, email: str | None, ddd1: str | None, phone1: str | None,
                            ddd2: str | None, phone2: str | None) -> RegistryContacts: ...

# app/services/registry/handler.py — caminho fixo da spec 00 (assinatura congelada)
def build_handler(deps: Deps) -> StepHandler: ...        # handler.step == Step.REGISTRY
```

`load_registry` é exatamente `return await run_load(deps, directory=directory, snapshot=snapshot)`.

`RegistryLoadSummary` (tipo da spec 00) tem quatro campos, preenchidos assim: `snapshot` = o recebido; `files_read` = arquivos de Estabelecimentos + arquivos de Empresas abertos; `rows_scanned` = linhas de Estabelecimentos lidas; `rows_matched` = estabelecimentos que casaram com `companies`. Todo o resto do detalhe da carga (linhas ilegíveis, importados sem registro, registros gravados, ignorados por snapshot mais antigo, situação desconhecida, domínios por tipo, contatos gravados por tipo, contatos suprimidos, e-mails e telefones inválidos, duração) vai no evento de log `registry.load.completed` (R16), não no resumo.

Quem chama: o worker (T7) chama o handler devolvido por `build_handler`, via `build_handlers(deps)` de `app/wiring.py`; `app/cli.py` chama `load_registry`. A T3 lê o sinal de domínio em `registry_records` com `get_registry_record` (spec 00) — a T2 não expõe função de leitura para outras trilhas. Os contatos `REGISTRY` são lidos pelas outras trilhas como qualquer contato da empresa (`list_contacts_for_validation`, spec 00): a T6 os valida e a T8 os exporta, sem chamar nada da T2.

## 6. Regras de negócio

### Layout dos arquivos da Receita

Fonte: "Novo Layout para os DADOS ABERTOS do CNPJ", publicado em `https://www.gov.br/receitafederal/dados/cnpj-metadados.pdf` (documento de 2021, consultado em 21/12/2026). O documento lista os campos na ordem abaixo e fixa o separador; ele **não** numera as colunas nem descreve codificação, cabeçalho, aspas, formato de data ou nomes de arquivo.

**Confirmado no layout oficial**

- Separador de atributos: ponto e vírgula (`;`).
- Estabelecimentos — campos, nesta ordem (posição a partir de 0; 30 campos):

| Pos. | Campo | Uso na T2 |
|---|---|---|
| 0 | CNPJ BÁSICO (8 primeiros caracteres) | **lido** |
| 1 | CNPJ ORDEM (9º ao 12º) | **lido** |
| 2 | CNPJ DV (2 últimos) | **lido** |
| 3 | IDENTIFICADOR MATRIZ/FILIAL (`1` matriz, `2` filial) | **lido** |
| 4 | NOME FANTASIA | nunca |
| 5 | SITUAÇÃO CADASTRAL (`01` nula, `2` ativa, `3` suspensa, `4` inapta, `08` baixada) | **lido** |
| 6 | DATA SITUAÇÃO CADASTRAL | **lido** |
| 7 | MOTIVO SITUAÇÃO CADASTRAL | nunca |
| 8 | NOME DA CIDADE NO EXTERIOR | nunca |
| 9 | PAIS | nunca |
| 10 | DATA DE INÍCIO ATIVIDADE | nunca |
| 11 | CNAE FISCAL PRINCIPAL | **lido** |
| 12 | CNAE FISCAL SECUNDÁRIA | nunca |
| 13–18 | TIPO DE LOGRADOURO, LOGRADOURO, NÚMERO, COMPLEMENTO, BAIRRO, CEP | nunca |
| 19 | UF | nunca |
| 20 | MUNICÍPIO (código) | nunca |
| 21–24 | DDD 1, TELEFONE 1, DDD 2, TELEFONE 2 | **lido** só nas linhas cruzadas (passada 1); vira contato `REGISTRY` (R11; ADR-0005) |
| 25–26 | DDD DO FAX, FAX | nunca |
| 27 | CORREIO ELETRÔNICO | **lido**: o domínio, por expressão Polars, nas duas passadas (R6, sinal); o endereço completo, só nas linhas cruzadas (passada 1), vira contato `REGISTRY` (R11; ADR-0005) |
| 28 | SITUAÇÃO ESPECIAL | nunca |
| 29 | DATA DA SITUAÇÃO ESPECIAL | nunca |

- Empresas — campos, nesta ordem (7 campos):

| Pos. | Campo | Uso na T2 |
|---|---|---|
| 0 | CNPJ BÁSICO | **lido** |
| 1 | RAZÃO SOCIAL / NOME EMPRESARIAL | **nunca** (pode conter CPF de empresário individual) |
| 2 | NATUREZA JURÍDICA (código) | **lido** |
| 3 | QUALIFICAÇÃO DO RESPONSÁVEL | nunca |
| 4 | CAPITAL SOCIAL DA EMPRESA | nunca |
| 5 | PORTE DA EMPRESA | nunca |
| 6 | ENTE FEDERATIVO RESPONSÁVEL | nunca |

- Existem também arquivos de Sócios (nome e CPF/CNPJ descaracterizado de sócios e representantes), Simples e tabelas de domínio. A T2 não os abre.

**A confirmar no layout oficial / nos arquivos reais (não está no documento consultado)**

| Item | O que a spec assume | Como a spec se protege |
|---|---|---|
| Codificação | ISO-8859-1 (afirmado só em fontes secundárias) | Leitura com `encoding="utf8-lossy"` e uso apenas de colunas ASCII; a codificação real não afeta nenhum campo lido. Domínio de e-mail com caractere não ASCII fica sem domínio |
| Linha de cabeçalho | Não há | `has_header=False`; uma linha de cabeçalho, se existir, é contada como linha ilegível |
| Aspas | Campos entre aspas duplas | `quote_char='"'`; funciona com e sem aspas |
| Formato de data | `AAAAMMDD`; `0`/`00000000`/vazio = sem data | R5: o que não for data válida vira vazio |
| Zeros à esquerda nos códigos | O próprio layout mistura `01`, `2`, `08` | R4: comparação numérica do código |
| Nomes dos arquivos extraídos | Contêm `ESTABELE` e `EMPRE` (ex.: `K3241.K03200Y0.D61114.ESTABELE`, `…EMPRECSV`), distribuídos em vários `.zip` | R1: casamento por trecho do nome, sem depender do nome completo |
| CNPJ alfanumérico nos arquivos | BÁSICO e ORDEM passam a trazer letras, mesmas posições | Tudo lido como texto; padrão `[0-9A-Z]` (R3). O layout de 2021 ainda fala em "dígitos" |
| Layout mais novo que 2021 | Mesma ordem e 30/7 campos | R1: a contagem de campos da primeira linha é conferida; divergência aborta a carga |

O agente da T2 **não** resolve esses itens por suposição: a primeira carga real, na Fase 2, confirma cada linha e o resultado é registrado em `docs/provider-contracts.md`.

### R1 — Descoberta dos arquivos

- O diretório contém arquivos **já extraídos**. Arquivo de Estabelecimentos: nome (maiúsculas) contém `ESTABELE`. Arquivo de Empresas: nome contém `EMPRE`. Arquivos `.zip` e todos os demais são ignorados e **nunca abertos**.
- Erros (antes de qualquer escrita), levantados como `RegistryLoadError`: diretório inexistente → `REGISTRY_DIR_NOT_FOUND`; nenhum arquivo de um dos dois tipos → `REGISTRY_FILES_MISSING`; nenhum arquivo extraído mas há `.zip` → `REGISTRY_FILES_NOT_EXTRACTED`; primeira linha de um arquivo de Estabelecimentos com número de campos diferente de 30, ou de Empresas diferente de 7 → `REGISTRY_LAYOUT_MISMATCH`.
- A conferência de campos lê só a primeira linha (até 64 KiB), separa por `;` respeitando aspas e descarta o conteúdo.

### R2 — Leitura e projeção

- `pl.scan_csv(arquivos, separator=";", has_header=False, infer_schema=False, encoding="utf8-lossy", quote_char='"', truncate_ragged_lines=True)`. Confirme os parâmetros no Context7 para a versão fixada no `pyproject.toml`.
- A **primeira** operação do plano lazy é um `select` com as posições lidas. Nenhum `collect`, `head`, `fetch`, `sink` ou log acontece antes desse `select`. As posições, por plano:

| Plano | Posições selecionadas |
|---|---|
| Estabelecimentos, passada 1 (cruzamento com os importados) | 0, 1, 2, 3, 5, 6, 11, 21, 22, 23, 24, 27 (a célula inteira) e a expressão de domínio de R6 sobre 27 |
| Estabelecimentos, passada 2 (contagem na base inteira, R8) | 0 e a expressão de domínio de R6 sobre 27 — **nunca** 21–24 nem a célula 27 inteira |
| Empresas | 0 e 2 |

- As colunas 21–24 e a célula 27 inteira só existem em resultado coletado **depois** do semi-join com os CNPJs importados (passada 1). E-mail e telefone de estabelecimento não importado nunca são materializados em Python.
- As posições 25 e 26 (fax) não entram em nenhum `select`.
- Tudo é texto; nenhum campo é convertido para inteiro antes de R3–R5.

### R3 — Cruzamento só com os CNPJs importados, em streaming

1. `queries.py` lê os CNPJs de `companies` em páginas de 50.000, com o `id` de cada empresa, e monta um `DataFrame` de uma coluna (`wanted`, só o CNPJ) e um dicionário `cnpj → company_id` (usado em R11). Só esses CNPJs importados ficam em memória.
2. CNPJ do estabelecimento = BÁSICO (completado com zeros à esquerda até 8) + ORDEM (até 4) + DV (até 2), em maiúsculas. Linha cujo resultado não casa com `^[0-9A-Z]{12}[0-9]{2}$` é descartada e contada como ilegível (`rows_malformed`, no log).
3. **Passada 1:** plano lazy de Estabelecimentos com semi-join em `wanted`, coletado com o motor de streaming. O resultado tem no máximo uma linha por CNPJ importado (se a base repetir um CNPJ, fica a primeira).
4. **Empresas:** plano lazy com semi-join pelas raízes da passada 1; traz a natureza jurídica.
5. **Passada 2:** R8.
6. Gravação em `registry_records` com `bulk_upsert_registry_records(session, rows, now=deps.clock.now())`, em lotes de 1.000 `RegistryRecordUpsert`, uma transação curta por lote.
6a. Depois de cada lote de registros, gravação dos contatos cadastrais das linhas daquele lote (R11).
7. `imported_without_record` (no log) = CNPJs importados que não apareceram na passada 1. Eles ficam sem registro (R12 decide o que a etapa faz).

A T2 não confere o dígito verificador do cadastro: o cruzamento é por igualdade com CNPJs que a T1 já validou. Nenhum lote materializado em Python passa de 50.000 linhas; nenhuma gravação passa de 1.000.

### R4 — Situação cadastral

`map_status_code`: `strip()`; se for só dígitos, compara o valor inteiro.

| Código (inteiro) | Layout | Resultado |
|---|---|---|
| 1 | NULA | `RegistryStatus.VOID` |
| 2 | ATIVA | `RegistryStatus.ACTIVE` |
| 3 | SUSPENSA | `RegistryStatus.SUSPENDED` |
| 4 | INAPTA | `RegistryStatus.UNFIT` |
| 8 | BAIXADA | `RegistryStatus.CLOSED` |
| outro, vazio ou não numérico | — | `None` |

`RegistryStatus` não tem valor para "desconhecido" e `registry_records.status` não aceita nulo. Por isso o estabelecimento cujo código devolve `None` **não é gravado**: conta em `status_unknown` (log) e nada mais. Se o CNPJ já tinha registro de carga anterior, o registro antigo fica como está. Sem registro, a etapa trata a empresa por R12 (encerra sem custo como `NOT_IN_REGISTRY`, ou pede nova carga).

### R5 — Demais campos guardados

- `status_date`: texto de 8 dígitos interpretado como `AAAAMMDD`; qualquer outra coisa (vazio, `0`, `00000000`, data impossível) → nulo, sem rejeitar o registro.
- `is_head` (de `registry_records`): `true` se o identificador for `1`; `false` se `2`; outro valor → deduzido da ordem (`0001`). É o indicador **do cadastro**; não é copiado para `companies.is_head`.
- `cnae_main`: texto, só dígitos, até 7 caracteres; senão nulo.
- `legal_nature_code`: texto, só dígitos, até 4 caracteres, do arquivo de Empresas pela raiz; ausente → nulo.
- `snapshot` (do argumento) e `loaded_at` (gravado pelo repositório a partir de `now`).

Nada além disso é guardado em `registry_records` (README §14). O e-mail completo e os telefones não são colunas de `registry_records`: vão para `contacts` (R11).

### R6 — Domínio do e-mail cadastrado (sinal)

O sinal de domínio é independente do contato de R11: é ele que a passada 2 conta na base inteira, por isso continua sendo extraído dentro do Polars, sem materializar o endereço. A extração é uma **expressão Polars** em `expressions.py`, aplicada dentro do plano lazy:

1. minúsculas e remoção de espaços nas pontas;
2. a célula inteira precisa casar com `^[^@\s;,]+@([^@\s;,]+)$` (exatamente um `@`, sem espaço, `;` ou `,`); o grupo capturado é o candidato a domínio;
3. o capturado precisa casar com `^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$` e ter até 253 caracteres; senão o resultado é nulo.

Depois de coletadas as linhas cruzadas, a T2 aplica em Python, sobre a coluna da expressão, `normalize_fqdn(dominio)` e guarda o resultado em `registry_records.email_domain`, que a spec 00 define como FQDN canônico (sem `www.`). `normalize_fqdn` devolvendo `None` (por exemplo, sufixo público puro) equivale a "sem domínio".

Consequências: célula vazia, sem `@`, sem ponto no domínio, com dois endereços, com espaço, com rótulo começando em hífen ou com caractere não ASCII → sem domínio (`email_domain_invalid += 1`, no log, quando a célula não era vazia). O domínio guardado em `registry_records.email_domain` vem **sempre** desta expressão, nunca do contato normalizado de R11 (os dois podem divergir: um endereço que `normalize_email` aceita pode ficar sem domínio aqui, e vice-versa; cada um segue a sua regra). Na passada 2 a célula 27 inteira não entra em `DataFrame` coletado; em nenhuma passada o valor bruto da coluna entra em log ou exceção. A contagem de R8 usa o texto literal depois do `@` (sem reduzir a domínio registrável).

### R7 — Classificação do domínio (`email_domain_kind`) e provedores gratuitos

| Condição (primeira que casar) | `email_domain` | `email_domain_kind` | `email_domain_root_count` |
|---|---|---|---|
| Sem domínio (R6) | nulo | nulo | nulo |
| `is_free_domain(dominio)` verdadeiro | o domínio | `FREE_PROVIDER` | nulo (não é contado) |
| Contagem de R8 **maior que** `SHARED_DOMAIN_ROOT_THRESHOLD`, ou o domínio já está em `domains` com `is_shared=true` | o domínio | `SHARED` | contagem |
| Caso contrário | o domínio | `CORPORATE` | contagem |

- "Sem domínio" são as duas colunas **nulas** (o banco tem `CHECK (email_domain IS NULL) = (email_domain_kind IS NULL)`); não existe valor `NONE`.
- `is_free_domain` é `app.core.normalize.is_free_email_domain`, que lê a lista única `config/free_email_domains.txt` (spec 00 §3.6) e reconhece também pelo domínio registrável (`mail.gmail.com` é gratuito). A T2 não reproduz a lista; mudança nela é pedido à Fase 0 (arquivo congelado). A auditoria mandou a spec 00 unir à lista dela os três domínios que só esta spec tinha (`rocketmail.com`, `zoho.com`, `tutanota.com`).
- `RegistryRecordUpsert` não tem campo de contagem: a T2 grava `email_domain` e `email_domain_kind` no upsert e, depois, grava a contagem com `set_email_domain_stats(session, email_domain=..., root_count=..., kind=...)`, uma chamada por domínio não gratuito, em transações curtas de até 1.000 domínios.

### R8 — Contagem de raízes por domínio

- Para os domínios não gratuitos encontrados na passada 1, a **passada 2** percorre **todos** os arquivos de Estabelecimentos (a base inteira, não só os importados), filtra por esses domínios e conta `n_unique(CNPJ BÁSICO)` por domínio.
- Conta raiz, não estabelecimento: 300 filiais da mesma raiz valem 1. Comparação em minúsculas. Estabelecimentos em qualquer situação cadastral contam.
- Compartilhado é contagem **maior que** o limite (com limite 5: 5 raízes é `CORPORATE`, 6 é `SHARED`). O limite é `deps.settings.shared_domain_root_threshold`.

### R9 — Marcação de domínio compartilhado

Para cada domínio classificado `SHARED` pela contagem, numa transação curta: `domain = await get_or_create_domain(session, fqdn)` e, em seguida, `await mark_shared(session, domain.id, SharedReason.REGISTRY_ROOT_COUNT, now=deps.clock.now())`. `mark_shared` não faz nada se o domínio já é compartilhado; quando marca, rebaixa para `REVIEW_REQUIRED` os vínculos `CONFIRMED` não humanos daquele domínio (spec 00 §5.7) — a T2 só chama. A T2 nunca desmarca: se um snapshot posterior trouxer contagem menor, o domínio continua compartilhado e os registros continuam `SHARED` (R7). A T2 não cria linha em `domains` para domínio `CORPORATE` nem `FREE_PROVIDER`.

### R10 — Snapshot e idempotência

- `snapshot` tem o formato `AAAA-MM` (`^\d{4}-(0[1-9]|1[0-2])$`). `app/cli.py` já recusa o formato errado (código 2); `load_registry` chamado direto com formato errado levanta `REGISTRY_SNAPSHOT_INVALID` antes de tocar disco ou banco.
- `registry_records` tem uma linha por CNPJ (chave `cnpj`). O upsert é o de `bulk_upsert_registry_records`:

| Registro existente | Efeito |
|---|---|
| Não existe | insere |
| `snapshot` existente ≤ novo | substitui todos os campos, `loaded_at=now` |
| `snapshot` existente > novo | não altera |

- A função devolve quantas linhas inseriu ou atualizou; `skipped_older_snapshot` (log) = linhas enviadas − esse número.
- Recarregar o mesmo snapshot produz os mesmos valores (só `loaded_at` muda).
- Registros de CNPJs que saíram de `companies` ou da base não são apagados.
- Empresas importadas depois da carga só ganham registro quando `registry load` roda de novo (R12 detecta).

### R11 — Contatos do cadastro (origem `REGISTRY`; ADR-0005)

O e-mail e os telefones 1 e 2 de cada estabelecimento cruzado viram contatos **da empresa** importada com aquele CNPJ. Quem grava é a carga (`loader.py`), nunca o handler.

**1. De célula a contato — `build_registry_contacts` (pura, `contacts.py`).** Recebe as cinco células como vieram do Polars (texto ou nulo) e devolve `RegistryContacts`:

| Entrada | Regra | Resultado |
|---|---|---|
| `email` nulo ou só espaços | — | nenhum contato de e-mail; não conta |
| `email` com texto | `normalize_email(email)` (spec 00 R4) | valor devolvido → contato `(EMAIL, valor)`; `None` → `email_invalid = 1` |
| `phoneN` nulo ou só espaços (com ou sem DDD) | — | nenhum contato de telefone; não conta |
| `phoneN` com texto e `dddN` nulo ou só espaços | a T2 **não** deduz DDD | `phone_invalid += 1` |
| `phoneN` e `dddN` com texto | `normalize_phone_br(dddN.strip() + phoneN.strip())` (spec 00 R5) | valor devolvido → contato `(PHONE, valor)`; `None` → `phone_invalid += 1` |

`N` é 1 e 2, tratados de forma independente. A célula de e-mail é passada **inteira** a `normalize_email`: a T2 não divide célula com dois endereços (ela é inválida), não corrige, não desofusca e não completa nada. Valores repetidos dentro do mesmo estabelecimento (telefone 1 igual ao 2) saem uma vez só. Ordem de `contacts`: o e-mail, depois os telefones na ordem 1, 2. A função não loga e não levanta para valor inválido.

**2. Para quais linhas.** Depois de gravar um lote em `registry_records` (R3, passo 6), a T2 pergunta a `queries.py` quais CNPJs daquele lote têm, no banco, registro com `snapshot` **igual ao da carga** e `status = ACTIVE`. Só para esses grava contatos. Consequências, todas verificáveis:

- estabelecimento não ativo (`SUSPENDED`, `UNFIT`, `CLOSED`, `VOID`) não gera contato (a empresa encerra na etapa `REGISTRY` e nunca é exportada);
- estabelecimento com situação desconhecida (R4, não gravado) não gera contato;
- carga de snapshot mais antigo que o já gravado (R10, registro não alterado) não gera contato;
- CNPJ não importado não gera contato (nem chega a ser materializado, R2).

**3. Gravação.** Para cada contato de `build_registry_contacts`, com o `company_id` do dicionário de R3:

```python
contact_id = await upsert_contact(
    session,
    ContactUpsert(type=tipo, normalized_value=valor, origin=ContactOrigin.REGISTRY, company_id=company_id),
    pepper=deps.settings.pepper,
    now=deps.clock.now(),
)
```

- Nenhum outro campo de `ContactUpsert` é passado: `department` fica `UNKNOWN`, `rule_id` e `evidence_id` nulos, `looks_personal` e `deobfuscated` ficam `False` (a T2 não avalia pessoa física; spec 00, Q19).
- Transações curtas com até 1.000 chamadas de `upsert_contact` cada.
- **Supressão:** `upsert_contact` devolve `None` para valor que está em `suppression_list` e não grava nada. A T2 soma `contacts_suppressed` e segue; não tenta de novo, não loga o valor. É a barreira da spec 00 (R17), atômica, e vale para a origem `REGISTRY` como para qualquer outra.
- Retorno com `id`: soma `contacts_email` ou `contacts_phone` (conta toda gravação aceita, inclusive a de contato que já existia).
- **Mesmo valor já importado:** se a empresa já tem aquele valor com `origin = IMPORT`, o repositório mantém a linha e a origem (`IMPORT`) e só avança `last_seen_at`; não nasce segunda linha (spec 00, Q21).
- E-mail em provedor gratuito ou em domínio compartilhado **também** vira contato: a classificação de R7 vale só para o sinal de domínio.

**4. O que a T2 continua não fazendo.** Nem a carga nem o handler escrevem em `evidence`, `company_domains`, `company_domain_evidence` ou `contact_checks` (o rebaixamento de vínculos feito por dentro de `mark_shared`, R9, é do repositório e não cria nada). Contato `REGISTRY` não tem evidência (não há página). A T2 nunca apaga contato: valor que sumiu do cadastro num snapshot novo continua em `contacts` até ser suprimido (§14). Matriz e filial são empresas separadas e cada uma recebe só os contatos do próprio estabelecimento.

**5. Idempotência.** Recarregar o mesmo snapshot não cria contato novo: os mesmos valores caem no conflito do índice único e só `last_seen_at` avança.

### R12 — Etapa `REGISTRY`

O handler abre uma transação curta, lê a empresa (`get_company`), o registro do CNPJ (`get_registry_record`) e a data da última carga (`max(loaded_at)` de `registry_records`, em `queries.py`) e aplica `decide_eligibility`:

| Condição (primeira que casar) | `eligibility` | `next_step` | Contador |
|---|---|---|---|
| Registro `ACTIVE` | `ELIGIBLE` | `Step.DOMAIN_FREE` | `registry.active` |
| Registro `SUSPENDED`, `UNFIT`, `CLOSED` ou `VOID` | `INELIGIBLE` | `None` (encerra sem custo) | `registry.inactive` |
| Sem registro e nenhuma carga feita | inalterada | — levanta `PermanentError` com `REGISTRY_SNAPSHOT_MISSING` | — |
| Sem registro e `companies.created_at` > última carga | inalterada | — levanta `PermanentError` com `REGISTRY_LOAD_STALE` | — |
| Sem registro e empresa anterior ou igual à última carga | `NOT_IN_REGISTRY` | `None` (encerra sem custo; ADR-0003, D02) | `registry.not_found` |

- **Desfecho (`StepResult.outcome`).** Se a elegibilidade calculada é diferente da gravada em `companies.eligibility`, o handler grava com `set_eligibility(session, company_id, eligibility, now=...)` e devolve `DONE`. Se é igual (a etapa já rodou para a empresa e o cadastro não mudou), não grava nada e devolve `SKIPPED` (spec 00, H1). Nos dois casos devolve o **mesmo** `next_step` da tabela, calculado do estado gravado (H2), e o contador da linha com valor 1. É assim que a passada paga reaproveita a gratuita: `REGISTRY` dá `SKIPPED` propondo `DOMAIN_FREE`.
- **Contadores de contato (ADR-0005).** Só na linha `ELIGIBLE` (registro `ACTIVE`), o handler lê em `queries.py` quantos contatos com `origin = REGISTRY` a empresa tem em `contacts`, por tipo, e acrescenta a `StepResult.counters` as chaves `registry.contacts_email` e `registry.contacts_phone` com essas quantidades. Chave cuja quantidade é zero **não** entra no mapa. Vale para `DONE` e para `SKIPPED`, como `registry.active`. O handler só lê: não grava contato (quem grava é a carga, R11).
- O handler **não** grava `companies.is_head`. Se `registry_records.is_head` difere do valor derivado do CNPJ, nada acontece em `companies`; a divergência só aparece no log `registry.step.decided` (campo booleano `is_head_mismatch`).
- Idempotente: rodar de novo recalcula a partir do registro atual e chega ao mesmo estado. Uma empresa `INELIGIBLE` cujo registro passou a `ACTIVE` em snapshot novo volta a `ELIGIBLE` (`DONE`).
- As falhas das linhas 3 e 4 são definitivas (`PermanentError`, `retryable=False`): o worker marca o item `FAILED` com o `error_code` e não cria etapa seguinte. Falha de banco propaga a exceção original.

### R13 — Sem custo

O handler não chama `deps.search`, `deps.matcher`, `deps.email_verifier`, `deps.fetcher`, `deps.dns` nem `deps.budget`; não abre conexão de rede; não grava em `provider_usage`. A carga também não.

### R14 — Comando `registry load`

O comando é da Fase 0 (spec 00 §5.10): `python -m app.cli registry load --dir <diretório> --snapshot <AAAA-MM>`, com os dois argumentos **obrigatórios**, chama `load_registry(deps, directory=..., snapshot=...)`. A T2 não tem módulo de linha de comando e não usa `REGISTRY_SNAPSHOT_DIR`. O que a T2 garante por trás dele:

- Saída: uma linha JSON com os quatro campos de `RegistryLoadSummary`. Só contagens e o snapshot: nenhum CNPJ, domínio, e-mail, telefone ou nome de arquivo com diretório.
- Código 0: carga concluída. Código 2: erro de uso — `snapshot` fora do formato (verificado antes de tocar disco ou banco) ou diretório inexistente. Código 1: `RegistryLoadError` (`stderr` recebe só o `error_code`) ou outra falha.

### R15 — Erros de carga

- Erros de R1 e de formato de snapshot abortam antes de qualquer escrita.
- Linha ilegível não aborta: conta em `rows_malformed` (log).
- Erro de leitura no meio (disco, arquivo truncado) → `REGISTRY_READ_ERROR`; lotes já gravados permanecem (upserts válidos) e a carga pode ser repetida (R10).
- A mensagem de exceção do leitor **não** é logada nem impressa (pode conter o conteúdo da linha): só o tipo do erro e o nome-base do arquivo.

### R16 — Logs

Eventos `registry.load.started`, `registry.load.pass_completed`, `registry.load.completed`, `registry.load.failed`, `registry.step.decided`, com snapshot, contagens, duração, `error_code` e, no handler, `company_id` e a decisão. O evento `registry.load.completed` leva o detalhe que não cabe em `RegistryLoadSummary`: `establishment_files`, `company_files`, `rows_malformed`, `imported_without_record`, `upserted`, `skipped_older_snapshot`, `status_unknown`, `email_domain_invalid`, `domains_corporate`, `domains_free`, `domains_shared`, `contacts_email`, `contacts_phone`, `contacts_suppressed`, `email_invalid`, `phone_invalid`, `duration_seconds`. O evento `registry.step.decided` leva também `contacts_email` e `contacts_phone` (as quantidades de R12). Nunca: CNPJ, domínio de e-mail, e-mail, telefone (nem mascarados), qualquer conteúdo de coluna, linha bruta. O filtro de máscara da spec 00 (`RedactingFilter`) continua ativo como segunda barreira; a primeira é não passar o valor ao log.

## 7. Cenários de aceite (BDD)

Convenções dos steps: os arquivos do snapshot são gerados em `tmp_path` a partir das tabelas dos cenários, no layout de 30/7 campos, com `;`, sem cabeçalho e entre aspas; as tabelas de Estabelecimentos aceitam as colunas opcionais `ddd1`, `telefone1`, `ddd2`, `telefone2`, `ddd_fax` e `fax`; coluna **lida** pela T2 e não citada na tabela (situação à parte, que vale `02` quando omitida) fica vazia; toda coluna **nunca lida** não citada na tabela é preenchida com um marcador (`NAO-LER`) para os cenários de privacidade; cenário que não descreve o arquivo de Empresas recebe um gerado pelo step, com as raízes dos estabelecimentos do cenário e natureza `2062`; "tem o contato de e-mail/telefone … de origem …" e "tem exatamente N contatos" leem `contacts` pela empresa do CNPJ (só os de `company_id`); "já tem o contato importado" grava com `upsert_contact` (`origin = IMPORT`); "o log da carga informa N contatos de e-mail e M contatos de telefone", "… N contatos suprimidos" e "… N e-mails inválidos e M telefones inválidos" leem `contacts_email`, `contacts_phone`, `contacts_suppressed`, `email_invalid` e `phone_invalid` do evento `registry.load.completed`; "nenhuma verificação de contato foi criada" confere `contact_checks` vazia; "o valor … está na lista de supressão" é o step compartilhado da spec 00; "a carga … é executada" chama `run_load` via `run(...)`; "o resumo da carga" é o `RegistryLoadSummary` devolvido; "o log da carga" é o evento `registry.load.completed` em `log_lines`; "dado materializado pela carga" é qualquer `DataFrame` coletado, observado por um espião em `loader.py`; "arquivos abertos" é observado por espião de abertura de arquivo; "importada às HH:MM" fixa `companies.created_at`, e "carga executada às HH:MM" fixa `loaded_at` pelo `FrozenClock`; "provedor gratuito" é injetado pelo parâmetro `is_free_domain`; "o comando … é executado" chama `app.cli.main` com `build_deps` trocado pelo `deps` do teste. Em `etapa_registry.feature`, "a etapa REGISTRY roda para a empresa" é step da T2 que faz o mesmo que o step compartilhado da spec 00 (cria o item, chama `handlers[Step.REGISTRY].handle(...)` e guarda `ctx.result` ou `ctx.error`); as verificações `o resultado da etapa é …`, `a próxima etapa proposta é …`, `nenhuma próxima etapa é proposta`, `a etapa falha com o erro "…"` e `nenhuma chamada paga foi registrada` são os steps compartilhados de `tests/acceptance/conftest.py`. Cada arquivo `test_<assunto>.py` usa `scenarios("t2/<assunto>.feature")`. CNPJs e domínios são fictícios.

### `tests/acceptance/t2/carga_receita.feature`

```gherkin
# language: pt
@t2
Funcionalidade: Carga do cadastro da Receita cruzada com as empresas importadas
  Para saber sem custo quais empresas estão ativas
  Como operador do lote
  Quero carregar os dados abertos do CNPJ guardando só os registros das empresas que importei

  Contexto:
    Dado as empresas importadas com CNPJ "11222333000181", "11222333000262", "22333444000181" e "A1B2C3D4000193"
    E um diretório de snapshot "2026-12" com o arquivo de Estabelecimentos:
      | cnpj           | matriz_filial | situacao | data_situacao | cnae    | email                          |
      | 11222333000181 | 1             | 02       | 20200115      | 6201501 | contato@empresa.example        |
      | 11222333000262 | 2             | 08       | 20231130      | 6201501 |                                |
      | 22333444000181 | 1             | 04       | 20220301      | 4711302 | fiscal@exemplo-dois.example    |
      | A1B2C3D4000193 | 1             | 2        | 20260801      | 6202300 |                                |
      | 33444555000181 | 1             | 02       | 20190510      | 4711302 | contato@nao-importada.example  |
    E o arquivo de Empresas do snapshot:
      | cnpj_basico | natureza_juridica |
      | 11222333    | 2062              |
      | 22333444    | 2135              |
      | A1B2C3D4    | 2062              |
      | 33444555    | 2062              |

  @R3 @R10
  Cenário: só os CNPJs importados entram em registry_records
    Quando a carga do snapshot "2026-12" é executada
    Então existem exatamente 4 registros do cadastro
    E não existe registro do cadastro para o CNPJ "33444555000181"
    E todos os registros do cadastro têm snapshot "2026-12"
    E o resumo da carga informa 5 linhas lidas e 4 cruzadas
    E o log da carga informa 0 importados sem registro

  @R4 @R5
  Esquema do Cenário: situação, data, matriz, CNAE e natureza são guardados
    Quando a carga do snapshot "2026-12" é executada
    Então o registro do CNPJ "<cnpj>" tem situação <situacao>, data "<data>", matriz <matriz>, CNAE "<cnae>" e natureza "<natureza>"

    Exemplos:
      | cnpj           | situacao | data       | matriz | cnae    | natureza |
      | 11222333000181 | ACTIVE   | 2020-01-15 | sim    | 6201501 | 2062     |
      | 11222333000262 | CLOSED   | 2023-11-30 | não    | 6201501 | 2062     |
      | 22333444000181 | UNFIT    | 2022-03-01 | sim    | 4711302 | 2135     |
      | A1B2C3D4000193 | ACTIVE   | 2026-08-01 | sim    | 6202300 | 2062     |

  @R4
  Esquema do Cenário: código de situação cadastral é mapeado com ou sem zero à esquerda
    Dado o estabelecimento "11222333000181" do snapshot tem situação "<codigo>"
    Quando a carga do snapshot "2026-12" é executada
    Então o registro do CNPJ "11222333000181" tem situação <situacao>

    Exemplos:
      | codigo | situacao  |
      | 01     | VOID      |
      | 1      | VOID      |
      | 02     | ACTIVE    |
      | 2      | ACTIVE    |
      | 03     | SUSPENDED |
      | 3      | SUSPENDED |
      | 04     | UNFIT     |
      | 4      | UNFIT     |
      | 08     | CLOSED    |
      | 8      | CLOSED    |

  @R4
  Esquema do Cenário: código de situação desconhecido não gera registro
    Dado o estabelecimento "11222333000181" do snapshot tem situação "<codigo>"
    Quando a carga do snapshot "2026-12" é executada
    Então não existe registro do cadastro para o CNPJ "11222333000181"
    E existem exatamente 3 registros do cadastro
    E o log da carga informa 1 estabelecimentos com situação desconhecida

    Exemplos:
      | codigo |
      | 99     |
      |        |
      | A      |

  @R5
  Esquema do Cenário: data de situação ausente ou inválida fica vazia sem rejeitar o registro
    Dado o estabelecimento "11222333000181" do snapshot tem data de situação "<valor>"
    Quando a carga do snapshot "2026-12" é executada
    Então o registro do CNPJ "11222333000181" tem situação ACTIVE e data de situação vazia

    Exemplos:
      | valor    |
      |          |
      | 0        |
      | 00000000 |
      | 20201345 |

  @R10
  Cenário: recarregar o mesmo snapshot não duplica nem altera os registros
    Dado a carga do snapshot "2026-12" foi executada
    Quando a carga do snapshot "2026-12" é executada
    Então existem exatamente 4 registros do cadastro
    E o conteúdo dos registros é igual ao da primeira carga

  @R10
  Cenário: snapshot mais novo substitui e snapshot mais antigo não regride
    Dado a carga do snapshot "2026-12" foi executada
    E um diretório de snapshot "2026-11" em que o estabelecimento "11222333000181" tem situação "08"
    Quando a carga do snapshot "2026-11" é executada
    Então o registro do CNPJ "11222333000181" tem situação ACTIVE
    E todos os registros do cadastro têm snapshot "2026-12"
    E o log da carga informa 4 registros ignorados por snapshot mais antigo

  @R3
  Cenário: CNPJ importado que não está na base fica sem registro e é contado
    Dado a empresa importada com CNPJ "44555666000181"
    Quando a carga do snapshot "2026-12" é executada
    Então não existe registro do cadastro para o CNPJ "44555666000181"
    E o log da carga informa 1 importados sem registro

  @R1 @R2 @privacidade
  Cenário: só os arquivos de Estabelecimentos e Empresas são abertos
    Dado o diretório do snapshot também contém os arquivos "K0000.SOCIOCSV", "K0000.SIMPLES.CSV" e "LEIAME.txt"
    Quando a carga do snapshot "2026-12" é executada
    Então somente os arquivos de Estabelecimentos e de Empresas foram abertos
    E existem exatamente 4 registros do cadastro

  # novo 2026-12-21 ADR-0005 (substitui "telefones, endereço, nomes e razão social nunca são lidos")
  @R2 @R16 @privacidade
  Cenário: fax, endereço, nomes e razão social nunca são lidos
    Dado todas as colunas não usadas dos arquivos do snapshot estão preenchidas com o marcador "NAO-LER"
    Quando a carga do snapshot "2026-12" é executada
    Então nenhum dado materializado pela carga contém o marcador "NAO-LER"
    E nenhuma tabela nem o log contém o marcador "NAO-LER"

  @R1 @R15
  Esquema do Cenário: diretório de snapshot inutilizável falha antes de gravar
    Dado um diretório de snapshot "2026-12" <defeito>
    Quando a carga do snapshot "2026-12" é executada
    Então a carga falha com o erro <erro>
    E existem exatamente 0 registros do cadastro

    Exemplos:
      | defeito                                   | erro                         |
      | inexistente                               | REGISTRY_DIR_NOT_FOUND       |
      | sem arquivo de Estabelecimentos           | REGISTRY_FILES_MISSING       |
      | sem arquivo de Empresas                   | REGISTRY_FILES_MISSING       |
      | só com arquivos .zip                      | REGISTRY_FILES_NOT_EXTRACTED |
      | com Estabelecimentos de 29 colunas        | REGISTRY_LAYOUT_MISMATCH     |

  @R14
  Esquema do Cenário: identificador de snapshot inválido é recusado
    Quando o comando "registry load --dir <dir> --snapshot <snapshot>" é executado
    Então o comando termina com código 2
    E existem exatamente 0 registros do cadastro

    Exemplos:
      | dir            | snapshot |
      | /data/rfb/2026 | 2026     |
      | /data/rfb/x    | dez-2026 |
      | /data/rfb/x    | 2026-13  |

  # novo 2026-12-21 ADR-0005 (alterado: a saída também não contém telefone)
  @R14
  Cenário: comando registry load carrega e imprime só contagens
    Quando o comando "registry load" é executado com o diretório do snapshot e "--snapshot 2026-12"
    Então o comando termina com código 0
    E a saída contém 5 linhas lidas e 4 cruzadas
    E a saída não contém CNPJ, domínio, e-mail nem telefone

  @R14 @R15
  Cenário: comando registry load com diretório sem os arquivos sai com erro e só o código
    Dado um diretório de snapshot "2026-12" sem arquivo de Empresas
    Quando o comando "registry load" é executado com o diretório do snapshot e "--snapshot 2026-12"
    Então o comando termina com código 1
    E a saída de erro contém "REGISTRY_FILES_MISSING"
    E existem exatamente 0 registros do cadastro

  @R3 @lento
  Cenário: a base é lida em streaming sem ir inteira para o banco nem para a memória
    Dado um arquivo de Estabelecimentos gerado com 200000 linhas fictícias das quais 4 são de empresas importadas
    Quando a carga do snapshot "2026-12" é executada
    Então existem exatamente 4 registros do cadastro
    E nenhuma gravação no banco teve mais de 1000 linhas
    E nenhum lote materializado em Python teve mais de 50000 linhas
```

### `tests/acceptance/t2/sinal_dominio.feature`

```gherkin
# language: pt
@t2
Funcionalidade: Sinal de domínio do e-mail do cadastro da Receita
  Para ganhar um candidato de domínio de graça a partir do cadastro público
  Como operador do lote
  Quero que o domínio do e-mail cadastrado seja guardado e classificado como sinal, separado do contato

  # novo 2026-12-21 ADR-0005 (substitui "só o domínio do e-mail é guardado")
  @R6 @privacidade
  Cenário: o registro do cadastro guarda só o domínio do e-mail e o log não mostra o endereço
    Dado a empresa importada com CNPJ "11222333000181"
    E o estabelecimento "11222333000181" do snapshot "2026-12" tem o e-mail "Fiscal.Marcador@Empresa.Example"
    Quando a carga do snapshot "2026-12" é executada
    Então o registro do CNPJ "11222333000181" tem domínio de e-mail "empresa.example" do tipo CORPORATE
    E nenhuma coluna do registro do CNPJ "11222333000181" contém "fiscal.marcador" em qualquer caixa
    E o log não contém "fiscal.marcador" em qualquer caixa

  # novo 2026-12-21 ADR-0005
  @R2 @R6 @privacidade
  Cenário: e-mail e telefone de estabelecimento não importado nunca são materializados
    Dado a empresa importada com CNPJ "11222333000181"
    E um diretório de snapshot "2026-12" com o arquivo de Estabelecimentos:
      | cnpj           | situacao | email                              | ddd1 | telefone1 |
      | 11222333000181 | 02       | contato@rede.example               | 21   | 30000000  |
      | 22333444000181 | 02       | marcador-nao-importado@rede.example | 31   | 39998888  |
    Quando a carga do snapshot "2026-12" é executada
    Então o registro do CNPJ "11222333000181" tem contagem de raízes 2
    E nenhum dado materializado pela carga contém "marcador-nao-importado" em qualquer caixa
    E nenhum dado materializado pela carga contém "39998888" em qualquer caixa
    E nenhuma tabela nem o log contém "marcador-nao-importado" em qualquer caixa

  @R6
  Esquema do Cenário: e-mail ausente ou malformado não gera domínio
    Dado a empresa importada com CNPJ "11222333000181"
    E o estabelecimento "11222333000181" do snapshot "2026-12" tem o e-mail "<email>"
    Quando a carga do snapshot "2026-12" é executada
    Então o registro do CNPJ "11222333000181" não tem domínio de e-mail nem tipo de domínio

    Exemplos:
      | email                                  |
      |                                        |
      | sem-arroba.example                     |
      | contato@                               |
      | contato@semponto                       |
      | contato@empresa.example;x@outra.example |
      | contato@dominio com espaco.example     |
      | contato@-invalido.example              |
      | contato@emprêsa.example                |

  @R7
  Cenário: domínio de provedor gratuito é marcado FREE_PROVIDER e não vira candidato
    Dado que "webmail-gratis.example" está na lista de provedores gratuitos
    E a empresa importada com CNPJ "11222333000181"
    E o estabelecimento "11222333000181" do snapshot "2026-12" tem o e-mail "exemplo@webmail-gratis.example"
    Quando a carga do snapshot "2026-12" é executada
    Então o registro do CNPJ "11222333000181" tem domínio de e-mail "webmail-gratis.example" do tipo FREE_PROVIDER
    E o registro do CNPJ "11222333000181" não tem contagem de raízes
    E o domínio "webmail-gratis.example" não foi criado na tabela de domínios

  @R7
  Esquema do Cenário: provedores gratuitos conhecidos estão na lista padrão
    Então o domínio "<dominio>" é reconhecido como provedor gratuito

    Exemplos:
      | dominio        |
      | gmail.com      |
      | outlook.com    |
      | hotmail.com    |
      | yahoo.com.br   |
      | uol.com.br     |
      | bol.com.br     |
      | terra.com.br   |
      | icloud.com     |

  @R8 @R9
  Cenário: domínio presente em mais raízes que o limite é marcado como compartilhado
    Dado SHARED_DOMAIN_ROOT_THRESHOLD é 5
    E a empresa importada com CNPJ "10000001000190"
    E o snapshot "2026-12" tem estabelecimentos com e-mail em "contabilidade.example" nos CNPJs:
      | cnpj           |
      | 10000001000190 |
      | 10000002000134 |
      | 10000003000189 |
      | 10000004000123 |
      | 10000005000178 |
      | 10000006000112 |
    Quando a carga do snapshot "2026-12" é executada
    Então o registro do CNPJ "10000001000190" tem domínio de e-mail "contabilidade.example" do tipo SHARED
    E o registro do CNPJ "10000001000190" tem contagem de raízes 6
    E o domínio "contabilidade.example" está marcado como compartilhado com o motivo REGISTRY_ROOT_COUNT

  @R8
  Cenário: domínio exatamente no limite continua corporativo
    Dado SHARED_DOMAIN_ROOT_THRESHOLD é 5
    E a empresa importada com CNPJ "20000001000143"
    E o snapshot "2026-12" tem estabelecimentos com e-mail em "grupo.example" nos CNPJs:
      | cnpj           |
      | 20000001000143 |
      | 20000002000198 |
      | 20000003000132 |
      | 20000004000187 |
      | 20000005000121 |
    Quando a carga do snapshot "2026-12" é executada
    Então o registro do CNPJ "20000001000143" tem domínio de e-mail "grupo.example" do tipo CORPORATE
    E o registro do CNPJ "20000001000143" tem contagem de raízes 5
    E o domínio "grupo.example" não está marcado como compartilhado

  @R8
  Cenário: a contagem é por raiz, considera a base inteira e ignora caixa
    Dado SHARED_DOMAIN_ROOT_THRESHOLD é 5
    E as empresas importadas com CNPJ "11222333000181" e "11222333000262"
    E o snapshot "2026-12" tem estabelecimentos com os e-mails:
      | cnpj           | email                   |
      | 11222333000181 | contato@rede.example    |
      | 11222333000262 | filial@REDE.example     |
      | 22333444000181 | contato@Rede.Example    |
    Quando a carga do snapshot "2026-12" é executada
    Então o registro do CNPJ "11222333000181" tem contagem de raízes 2
    E o registro do CNPJ "11222333000262" tem contagem de raízes 2
    E não existe registro do cadastro para o CNPJ "22333444000181"

  @R9
  Cenário: domínio já marcado como compartilhado não é desmarcado por snapshot posterior
    Dado o domínio "contabilidade.example" está marcado como compartilhado com o motivo REGISTRY_ROOT_COUNT
    E a empresa importada com CNPJ "10000001000190"
    E o snapshot "2027-01" tem estabelecimentos com e-mail em "contabilidade.example" nos CNPJs:
      | cnpj           |
      | 10000001000190 |
      | 10000002000134 |
    Quando a carga do snapshot "2027-01" é executada
    Então o domínio "contabilidade.example" está marcado como compartilhado com o motivo REGISTRY_ROOT_COUNT
    E o registro do CNPJ "10000001000190" tem domínio de e-mail "contabilidade.example" do tipo SHARED

  # novo 2026-12-21 ADR-0005 (substitui "a carga do cadastro nunca cria contato nem vínculo de domínio")
  @R11
  Cenário: a carga do cadastro não cria vínculo de domínio nem evidência
    Dado a empresa importada com CNPJ "11222333000181"
    E o estabelecimento "11222333000181" do snapshot "2026-12" tem o e-mail "contato@empresa.example"
    Quando a carga do snapshot "2026-12" é executada
    Então nenhum vínculo de domínio foi criado
    E nenhuma evidência foi criada
    E nenhuma verificação de contato foi criada
```

### `tests/acceptance/t2/contatos_cadastro.feature`

Arquivo **novo** (ADR-0005). Todos os cenários são novos e estão a aprovar.

```gherkin
# language: pt
@t2
Funcionalidade: Contatos do cadastro da Receita
  Para validar e exportar também os contatos que a empresa declarou no cadastro público
  Como operador do lote
  Quero que o e-mail e os telefones 1 e 2 do estabelecimento virem contatos da empresa com origem REGISTRY

  Contexto:
    Dado a empresa importada com CNPJ "11222333000181"

  # novo 2026-12-21 ADR-0005
  @R11
  Cenário: e-mail e telefones 1 e 2 viram contatos da empresa com origem REGISTRY
    Dado um diretório de snapshot "2026-12" com o arquivo de Estabelecimentos:
      | cnpj           | situacao | email                   | ddd1 | telefone1 | ddd2 | telefone2 |
      | 11222333000181 | 02       | Fiscal@Empresa.Example  | 21   | 30000000  | 11   | 999990000 |
    Quando a carga do snapshot "2026-12" é executada
    Então a empresa "11222333000181" tem exatamente 3 contatos
    E a empresa "11222333000181" tem o contato de e-mail "fiscal@empresa.example" de origem REGISTRY
    E a empresa "11222333000181" tem o contato de telefone "+552130000000" de origem REGISTRY
    E a empresa "11222333000181" tem o contato de telefone "+5511999990000" de origem REGISTRY
    E nenhum contato da empresa "11222333000181" está marcado como pessoa física nem como desofuscado
    E o log da carga informa 1 contatos de e-mail e 2 contatos de telefone
    E o registro do CNPJ "11222333000181" tem domínio de e-mail "empresa.example" do tipo CORPORATE

  # novo 2026-12-21 ADR-0005
  @R11
  Cenário: e-mail em provedor gratuito também vira contato
    Dado que "webmail-gratis.example" está na lista de provedores gratuitos
    E um diretório de snapshot "2026-12" com o arquivo de Estabelecimentos:
      | cnpj           | situacao | email                               |
      | 11222333000181 | 02       | maria.exemplo@webmail-gratis.example |
    Quando a carga do snapshot "2026-12" é executada
    Então a empresa "11222333000181" tem o contato de e-mail "maria.exemplo@webmail-gratis.example" de origem REGISTRY
    E o registro do CNPJ "11222333000181" tem domínio de e-mail "webmail-gratis.example" do tipo FREE_PROVIDER

  # novo 2026-12-21 ADR-0005
  @R11
  Esquema do Cenário: e-mail ou telefone inválido não vira contato e é contado
    Dado um diretório de snapshot "2026-12" com o arquivo de Estabelecimentos:
      | cnpj           | situacao | email   | ddd1   | telefone1   |
      | 11222333000181 | 02       | <email> | <ddd1> | <telefone1> |
    Quando a carga do snapshot "2026-12" é executada
    Então a empresa "11222333000181" tem exatamente <contatos> contatos
    E o log da carga informa <email_inv> e-mails inválidos e <fone_inv> telefones inválidos
    E existem exatamente 1 registros do cadastro

    Exemplos:
      | email                                   | ddd1 | telefone1 | contatos | email_inv | fone_inv |
      | sem-arroba.example                      | 21   | 30000000  | 1        | 1         | 0        |
      | contato@empresa.example;x@outra.example | 21   | 30000000  | 1        | 1         | 0        |
      | contato@empresa.example                 | 21   | 123       | 1        | 0         | 1        |
      | contato@empresa.example                 |      | 30000000  | 1        | 0         | 1        |
      | contato@empresa.example                 | 21   |           | 1        | 0         | 0        |
      |                                         |      |           | 0        | 0         | 0        |

  # novo 2026-12-21 ADR-0005
  @R11
  Cenário: telefone repetido nas duas posições vira um contato só
    Dado um diretório de snapshot "2026-12" com o arquivo de Estabelecimentos:
      | cnpj           | situacao | ddd1 | telefone1 | ddd2 | telefone2 |
      | 11222333000181 | 02       | 21   | 30000000  | 21   | 30000000  |
    Quando a carga do snapshot "2026-12" é executada
    Então a empresa "11222333000181" tem exatamente 1 contatos

  # novo 2026-12-21 ADR-0005
  @R11 @privacidade
  Cenário: contato suprimido não entra pela carga do cadastro
    Dado o valor "fiscal@empresa.example" está na lista de supressão
    E o valor "+552130000000" está na lista de supressão
    E um diretório de snapshot "2026-12" com o arquivo de Estabelecimentos:
      | cnpj           | situacao | email                   | ddd1 | telefone1 | ddd2 | telefone2 |
      | 11222333000181 | 02       | Fiscal@Empresa.Example  | 21   | 30000000  | 11   | 999990000 |
    Quando a carga do snapshot "2026-12" é executada
    Então a empresa "11222333000181" tem exatamente 1 contatos
    E a empresa "11222333000181" tem o contato de telefone "+5511999990000" de origem REGISTRY
    E o log da carga informa 2 contatos suprimidos
    E existem exatamente 1 registros do cadastro

  # novo 2026-12-21 ADR-0005
  @R11
  Esquema do Cenário: estabelecimento não ativo ou de situação desconhecida não gera contato
    Dado um diretório de snapshot "2026-12" com o arquivo de Estabelecimentos:
      | cnpj           | situacao   | email                   | ddd1 | telefone1 |
      | 11222333000181 | <situacao> | fiscal@empresa.example  | 21   | 30000000  |
    Quando a carga do snapshot "2026-12" é executada
    Então a empresa "11222333000181" tem exatamente 0 contatos

    Exemplos:
      | situacao |
      | 01       |
      | 03       |
      | 04       |
      | 08       |
      | 99       |

  # novo 2026-12-21 ADR-0005
  @R10 @R11
  Cenário: recarregar o mesmo snapshot não duplica contatos
    Dado um diretório de snapshot "2026-12" com o arquivo de Estabelecimentos:
      | cnpj           | situacao | email                   | ddd1 | telefone1 |
      | 11222333000181 | 02       | fiscal@empresa.example  | 21   | 30000000  |
    E a carga do snapshot "2026-12" foi executada
    Quando a carga do snapshot "2026-12" é executada
    Então a empresa "11222333000181" tem exatamente 2 contatos

  # novo 2026-12-21 ADR-0005
  @R10 @R11
  Cenário: carga de snapshot mais antigo não acrescenta contatos
    Dado um diretório de snapshot "2026-12" com o arquivo de Estabelecimentos:
      | cnpj           | situacao | email                   |
      | 11222333000181 | 02       | fiscal@empresa.example  |
    E a carga do snapshot "2026-12" foi executada
    E um diretório de snapshot "2026-11" com o arquivo de Estabelecimentos:
      | cnpj           | situacao | email                   |
      | 11222333000181 | 02       | antigo@empresa.example  |
    Quando a carga do snapshot "2026-11" é executada
    Então a empresa "11222333000181" tem exatamente 1 contatos
    E a empresa "11222333000181" tem o contato de e-mail "fiscal@empresa.example" de origem REGISTRY

  # novo 2026-12-21 ADR-0005
  @R11
  Cenário: valor que já veio na importação continua um contato só, com origem IMPORT
    Dado a empresa "11222333000181" já tem o contato importado "fiscal@empresa.example"
    E um diretório de snapshot "2026-12" com o arquivo de Estabelecimentos:
      | cnpj           | situacao | email                   |
      | 11222333000181 | 02       | fiscal@empresa.example  |
    Quando a carga do snapshot "2026-12" é executada
    Então a empresa "11222333000181" tem exatamente 1 contatos
    E a empresa "11222333000181" tem o contato de e-mail "fiscal@empresa.example" de origem IMPORT

  # novo 2026-12-21 ADR-0005
  @R11
  Cenário: matriz e filial recebem cada uma os contatos do próprio estabelecimento
    Dado a empresa importada com CNPJ "11222333000262"
    E um diretório de snapshot "2026-12" com o arquivo de Estabelecimentos:
      | cnpj           | situacao | email                   |
      | 11222333000181 | 02       | matriz@empresa.example  |
      | 11222333000262 | 02       | filial@empresa.example  |
    Quando a carga do snapshot "2026-12" é executada
    Então a empresa "11222333000181" tem exatamente 1 contatos
    E a empresa "11222333000181" tem o contato de e-mail "matriz@empresa.example" de origem REGISTRY
    E a empresa "11222333000262" tem exatamente 1 contatos
    E a empresa "11222333000262" tem o contato de e-mail "filial@empresa.example" de origem REGISTRY

  # novo 2026-12-21 ADR-0005
  @R2 @R11 @privacidade
  Cenário: o fax nunca é lido nem vira contato
    Dado um diretório de snapshot "2026-12" com o arquivo de Estabelecimentos:
      | cnpj           | situacao | ddd1 | telefone1 | ddd_fax | fax      |
      | 11222333000181 | 02       | 21   | 30000000  | 21      | 37776666 |
    Quando a carga do snapshot "2026-12" é executada
    Então a empresa "11222333000181" tem exatamente 1 contatos
    E nenhum dado materializado pela carga contém "37776666" em qualquer caixa
    E nenhuma tabela nem o log contém "37776666" em qualquer caixa

  # novo 2026-12-21 ADR-0005
  @R14 @R16 @privacidade
  Cenário: e-mail e telefone do cadastro não aparecem no log nem na saída do comando
    Dado um diretório de snapshot "2026-12" com o arquivo de Estabelecimentos:
      | cnpj           | situacao | email                   | ddd1 | telefone1 |
      | 11222333000181 | 02       | fiscal@empresa.example  | 21   | 30000000  |
    Quando o comando "registry load" é executado com o diretório do snapshot e "--snapshot 2026-12"
    Então o comando termina com código 0
    E a empresa "11222333000181" tem exatamente 2 contatos
    E o log não contém "fiscal@empresa.example"
    E o log não contém "30000000"
    E a saída não contém CNPJ, domínio, e-mail nem telefone

  # novo 2026-12-21 ADR-0005
  @R11
  Cenário: a carga não inventa endereço para empresa sem e-mail no cadastro
    Dado um diretório de snapshot "2026-12" com o arquivo de Estabelecimentos:
      | cnpj           | situacao | email |
      | 11222333000181 | 02       |       |
    Quando a carga do snapshot "2026-12" é executada
    Então a empresa "11222333000181" tem exatamente 0 contatos
    E o registro do CNPJ "11222333000181" não tem domínio de e-mail nem tipo de domínio
```

### `tests/acceptance/t2/etapa_registry.feature`

```gherkin
# language: pt
@t2
Funcionalidade: Etapa REGISTRY do pipeline
  Para não gastar com empresa que não está ativa
  Como operador do lote
  Quero que a etapa REGISTRY decida a elegibilidade só com o cadastro já carregado, sem nenhuma chamada externa

  Contexto:
    Dado a carga do snapshot "2026-12" foi executada às 10:00

  @R12 @R13 @custo
  Cenário: empresa ativa segue para a descoberta gratuita de domínio
    Dado a empresa "11222333000181" importada às 09:00 com registro do cadastro em situação ACTIVE
    Quando a etapa REGISTRY roda para a empresa
    Então o resultado da etapa é DONE
    E a próxima etapa proposta é DOMAIN_FREE
    E a elegibilidade da empresa fica ELIGIBLE
    E a etapa devolve o contador "registry.active" igual a 1
    E nenhuma chamada paga foi registrada

  @R12 @R13 @custo
  Esquema do Cenário: empresa não ativa encerra o pipeline sem nenhuma chamada paga
    Dado a empresa "11222333000181" importada às 09:00 com registro do cadastro em situação <situacao>
    Quando a etapa REGISTRY roda para a empresa
    Então o resultado da etapa é DONE
    E nenhuma próxima etapa é proposta
    E a elegibilidade da empresa fica INELIGIBLE
    E a etapa devolve o contador "registry.inactive" igual a 1
    E nenhuma chamada paga foi registrada
    E nenhum provedor fake recebeu chamada
    E nenhuma conexão de rede foi tentada

    Exemplos:
      | situacao  |
      | SUSPENDED |
      | UNFIT     |
      | CLOSED    |
      | VOID      |

  @R12 @custo
  Cenário: empresa que não está na base carregada encerra sem custo
    Dado a empresa "44555666000181" importada às 09:00 sem registro do cadastro
    Quando a etapa REGISTRY roda para a empresa
    Então o resultado da etapa é DONE
    E nenhuma próxima etapa é proposta
    E a elegibilidade da empresa fica NOT_IN_REGISTRY
    E a etapa devolve o contador "registry.not_found" igual a 1
    E nenhuma chamada paga foi registrada

  @R12
  Cenário: empresa importada depois da última carga pede nova carga em vez de ser descartada
    Dado a empresa "44555666000181" importada às 11:00 sem registro do cadastro
    Quando a etapa REGISTRY roda para a empresa
    Então a etapa falha com o erro "REGISTRY_LOAD_STALE"
    E o erro da etapa é definitivo
    E a elegibilidade da empresa continua PENDING
    E nenhuma chamada paga foi registrada

  @R12
  Cenário: sem nenhuma carga do cadastro a etapa falha de forma definitiva
    Dado nenhum registro do cadastro existe
    E a empresa "11222333000181" importada às 09:00 sem registro do cadastro
    Quando a etapa REGISTRY roda para a empresa
    Então a etapa falha com o erro "REGISTRY_SNAPSHOT_MISSING"
    E o erro da etapa é definitivo
    E a elegibilidade da empresa continua PENDING

  @R5 @R12
  Cenário: o indicador de matriz do cadastro fica só no registro e não altera a empresa
    Dado a empresa "11222333000262" importada às 09:00 e marcada como não matriz
    E o registro do cadastro da empresa está em situação ACTIVE e indica matriz
    Quando a etapa REGISTRY roda para a empresa
    Então a empresa "11222333000262" continua marcada como não matriz
    E o registro do cadastro da empresa continua indicando matriz
    E a elegibilidade da empresa fica ELIGIBLE

  @R12
  Cenário: rodar a etapa de novo sem mudança no cadastro não regrava e propõe a mesma etapa
    Dado a empresa "11222333000181" importada às 09:00 com registro do cadastro em situação ACTIVE
    E a etapa REGISTRY já rodou para a empresa
    Quando a etapa REGISTRY roda para a empresa
    Então o resultado da etapa é SKIPPED
    E a próxima etapa proposta é DOMAIN_FREE
    E a elegibilidade da empresa fica ELIGIBLE
    E a etapa devolve o contador "registry.active" igual a 1

  @R12
  Cenário: rodar a etapa duas vezes para empresa não ativa mantém o pipeline encerrado
    Dado a empresa "11222333000181" importada às 09:00 com registro do cadastro em situação CLOSED
    E a etapa REGISTRY já rodou para a empresa
    Quando a etapa REGISTRY roda para a empresa
    Então o resultado da etapa é SKIPPED
    E nenhuma próxima etapa é proposta
    E a elegibilidade da empresa fica INELIGIBLE

  @R12
  Cenário: empresa reativada em snapshot novo volta a ser elegível
    Dado a empresa "11222333000181" importada às 09:00 com elegibilidade INELIGIBLE
    E o registro do cadastro da empresa está em situação ACTIVE
    Quando a etapa REGISTRY roda para a empresa
    Então a elegibilidade da empresa fica ELIGIBLE
    E o resultado da etapa é DONE
    E a próxima etapa proposta é DOMAIN_FREE

  # novo 2026-12-21 ADR-0005 (alterado: só o título e as tags; quem cria contato é a carga, não a etapa)
  @R11 @R13
  Cenário: a etapa não cria contato, vínculo nem evidência; contato do cadastro nasce só na carga
    Dado a empresa "11222333000181" importada às 09:00 com registro do cadastro em situação ACTIVE e domínio de e-mail "empresa.example" do tipo CORPORATE
    Quando a etapa REGISTRY roda para a empresa
    Então nenhum contato foi criado
    E nenhum vínculo de domínio foi criado
    E nenhuma evidência foi criada

  # novo 2026-12-21 ADR-0005
  @R12
  Cenário: empresa ativa com contatos do cadastro devolve as contagens por tipo
    Dado a empresa "11222333000181" importada às 09:00 com registro do cadastro em situação ACTIVE
    E a empresa "11222333000181" tem os contatos do cadastro "fiscal@empresa.example", "+552130000000" e "+5511999990000"
    E a empresa "11222333000181" já tem o contato importado "compras@empresa.example"
    Quando a etapa REGISTRY roda para a empresa
    Então o resultado da etapa é DONE
    E a etapa devolve o contador "registry.active" igual a 1
    E a etapa devolve o contador "registry.contacts_email" igual a 1
    E a etapa devolve o contador "registry.contacts_phone" igual a 2
    E a empresa "11222333000181" tem exatamente 4 contatos

  # novo 2026-12-21 ADR-0005
  @R12
  Cenário: empresa ativa sem contato do cadastro não devolve contadores de contato
    Dado a empresa "11222333000181" importada às 09:00 com registro do cadastro em situação ACTIVE
    E a empresa "11222333000181" já tem o contato importado "compras@empresa.example"
    Quando a etapa REGISTRY roda para a empresa
    Então a etapa devolve o contador "registry.active" igual a 1
    E a etapa não devolve o contador "registry.contacts_email"
    E a etapa não devolve o contador "registry.contacts_phone"

  # novo 2026-12-21 ADR-0005
  @R12
  Cenário: empresa não ativa não devolve contadores de contato
    Dado a empresa "11222333000181" importada às 09:00 com registro do cadastro em situação CLOSED
    E a empresa "11222333000181" tem os contatos do cadastro "fiscal@empresa.example", "+552130000000" e "+5511999990000"
    Quando a etapa REGISTRY roda para a empresa
    Então a etapa devolve o contador "registry.inactive" igual a 1
    E a etapa não devolve o contador "registry.contacts_email"
    E a etapa não devolve o contador "registry.contacts_phone"
```

Critérios do README §17 cobertos: "Encerrar empresas não ativas sem nenhuma chamada paga" (R12, R13); a parte da T2 de "nunca confirmar … domínio compartilhado" (R8, R9: a marcação; a recusa de confirmar é da T3); a parte da T2 de "contatos cadastrais com origem `REGISTRY`" (README §6.2 e §14, ADR-0005; R11: e-mail e telefones 1 e 2 viram contatos da empresa, com supressão checada). O critério antigo "Não exportar contatos … vindos do cadastro da Receita" foi retirado pelo ADR-0005. README §15: "Domínio gratuito não usado como vínculo" (R7, lado do sinal).

Cenários **novos, a aprovar** (acrescentados no alinhamento): "código de situação desconhecido não gera registro" (R4, consequência de `RegistryStatus` sem `UNKNOWN`); "comando registry load com diretório sem os arquivos sai com erro e só o código" (R14, códigos de saída da spec 00); "rodar a etapa de novo sem mudança no cadastro não regrava e propõe a mesma etapa" (R12, `SKIPPED` com `next_step`). Cenário **substituído**: "o indicador de matriz do cadastro prevalece…" deu lugar a "…fica só no registro e não altera a empresa" (auditoria B11). Os demais só trocaram vocabulário (`INELIGIBLE`, contadores `registry.*`, desfecho por `StepResult`, detalhe da carga no log).

Rodada ADR-0005 (2026-12-21), todos marcados com `# novo 2026-12-21 ADR-0005` e **a aprovar**:

- **Removidos** (garantiam travas que o dono retirou): "só o domínio do e-mail é guardado" (parte local nunca lida) e "a carga do cadastro nunca cria contato nem vínculo de domínio", de `sinal_dominio.feature`; "telefones, endereço, nomes e razão social nunca são lidos", de `carga_receita.feature`.
- **Substitutos:** "o registro do cadastro guarda só o domínio do e-mail e o log não mostra o endereço"; "a carga do cadastro não cria vínculo de domínio nem evidência"; "fax, endereço, nomes e razão social nunca são lidos".
- **Alterados:** "comando registry load carrega e imprime só contagens" (a saída também não contém telefone); "a etapa não cria contato, vínculo nem evidência; contato do cadastro nasce só na carga" (título e tags).
- **Novos:** "e-mail e telefone de estabelecimento não importado nunca são materializados" (`sinal_dominio.feature`); os 13 cenários de `contatos_cadastro.feature` (arquivo novo); três cenários de contadores em `etapa_registry.feature`.
- **Steps novos da T2:** os listados nas convenções acima, mais `a empresa "…" tem os contatos do cadastro "…", "…" e "…"` (grava com `upsert_contact`, `origin = REGISTRY`), `a etapa não devolve o contador "…"` (a chave não está em `ctx.result.counters`), `nenhum contato da empresa "…" está marcado como pessoa física nem como desofuscado`, `nenhuma coluna do registro do CNPJ "…" contém "…" em qualquer caixa` e `o log não contém "…" em qualquer caixa`. O step `test_contatos_cadastro.py` usa `scenarios("t2/contatos_cadastro.feature")`.

## 8. Testes unitários obrigatórios (TDD)

Sem banco; Polars sobre `DataFrame`/arquivos pequenos em `tmp_path`. O que grava (`loader.py`, `handler.py`) é coberto pelos cenários da seção 7 e pelos testes com banco listados ao fim.

`tests/unit/t2/test_status.py`

- `map_status_code`: cada linha dos exemplos do cenário R4 → o `RegistryStatus` da tabela; `" 02 "`, `"002"` → `ACTIVE`; `"99"`, `""`, `"2.0"`, `"A"`, `None` → `None`.
- `decide_eligibility`: as cinco linhas da tabela de R12 (as duas de erro devolvem `error_code` e `eligibility=None`), mais a fronteira `created_at == last_load_at` (→ `NOT_IN_REGISTRY`); `next_step` é `Step.DOMAIN_FREE` só para `ACTIVE`; `counter` é `registry.active`, `registry.inactive`, `registry.not_found` ou `None`.

`tests/unit/t2/test_expressions.py`

- CNPJ: partes com e sem zeros à esquerda (`"1"`,`"1"`,`"7"` → completa); minúsculas viram maiúsculas; parte com caractere inválido ou longa demais → linha descartada.
- Data: `"20200115"` → `2020-01-15`; `""`, `"0"`, `"00000000"`, `"20201345"`, `"2020-01-15"`, `"202001"` → nulo.
- Matriz: `"1"` → `true`; `"2"` → `false`; `""` com ordem `0001` → `true`; `""` com ordem `0002` → `false`.
- Domínio do e-mail: `"Contato@Empresa.Example"` → `"empresa.example"`; `" contato@empresa.example "` → `"empresa.example"`; `"a@b@empresa.example"` → nulo; `"contato@mail.empresa.example"` → `"mail.empresa.example"`; cada linha dos exemplos do cenário "e-mail ausente ou malformado" → nulo; domínio de 254 caracteres → nulo.
- A coluna produzida pela expressão de domínio não contém a parte local (teste com marcador na parte local: o marcador não aparece nessa coluna).
- Plano da passada 2: o `DataFrame` coletado tem só a raiz e o domínio; não tem coluna com a célula 27 inteira nem com as posições 21–24 (teste com marcadores nessas células).

`tests/unit/t2/test_contacts.py` (R11; `build_registry_contacts`, argumentos na ordem `email, ddd1, phone1, ddd2, phone2`)

| Entrada | `contacts` | `email_invalid` | `phone_invalid` |
|---|---|---|---|
| `"Fiscal@Empresa.Example"`, `"21"`, `"30000000"`, `"11"`, `"999990000"` | `(EMAIL, "fiscal@empresa.example")`, `(PHONE, "+552130000000")`, `(PHONE, "+5511999990000")` | 0 | 0 |
| `None`, `None`, `None`, `None`, `None` | vazio | 0 | 0 |
| `""`, `""`, `""`, `""`, `""` e `"  "` em todas | vazio | 0 | 0 |
| `" fiscal@empresa.example "`, resto `None` | `(EMAIL, "fiscal@empresa.example")` | 0 | 0 |
| `"sem-arroba.example"`, resto `None` | vazio | 1 | 0 |
| `"a@empresa.example;b@outra.example"`, resto `None` | vazio | 1 | 0 |
| `None`, `"21"`, `"123"`, `None`, `None` | vazio | 0 | 1 |
| `None`, `""`, `"30000000"`, `None`, `None` (número sem DDD) | vazio | 0 | 1 |
| `None`, `"21"`, `""`, `None`, `None` (DDD sem número) | vazio | 0 | 0 |
| `None`, `"21"`, `"30000000"`, `"21"`, `"30000000"` (repetido) | `(PHONE, "+552130000000")` uma vez | 0 | 0 |
| `None`, `"21"`, `"123"`, `""`, `"456"` | vazio | 0 | 2 |
| `None`, `" 21 "`, `" 30000000 "`, `None`, `None` | `(PHONE, "+552130000000")` | 0 | 0 |

- A função não chama log (teste com `log_lines` vazio) e não levanta para nenhuma linha da tabela.

`tests/unit/t2/test_files.py`

- Nomes aceitos: `K0000.K00000Y0.D00000.ESTABELE`, `Estabelecimentos0.csv`, `estabelecimentos1`, `K0000.EMPRECSV`, `Empresas3.csv`. Ignorados: `*.zip`, `K0000.SOCIOCSV`, `K0000.SIMPLES.CSV`, `Municipios.csv`, `LEIAME.txt`, subdiretórios.
- Cada erro de R1 (como `RegistryLoadError` com o código); arquivo de Estabelecimentos com 29 e com 31 campos; Empresas com 6.

`tests/unit/t2/test_classify.py` (função pura de R7, em `loader.py` ou módulo próprio)

- Tabela de R7 linha a linha, incluindo domínio já compartilhado com contagem baixa; sem domínio → `(None, None, None)`.
- R8: fronteira do limite (5 e 6 com limite 5; 0 e 1 com limite 0).

Testes com banco (em `tests/acceptance/t2/`, pytest comum, síncronos com `run`):

- Carga: só CNPJs de `wanted` são gravados; CNPJ repetido na base fica com a primeira linha; natureza ausente → nulo; filiais da mesma raiz contam 1; domínio gratuito não entra na passada 2; a contagem inclui raízes não importadas; `mark_shared` chamado só para `SHARED` (sempre depois de `get_or_create_domain`) e nunca para desmarcar; tabela de R10 (três linhas) e comparação `2026-12` < `2027-01`; vários arquivos de Estabelecimentos no diretório são somados; lotes de gravação ≤ 1.000; os quatro campos de `RegistryLoadSummary`; arquivo com bytes Latin-1 em colunas não lidas não quebra a leitura; linha de cabeçalho inesperada é contada em `rows_malformed` e não vira registro; `load_registry` com snapshot `2026`, `dez-2026`, `2026-13`, `2026-00` → `REGISTRY_SNAPSHOT_INVALID` sem tocar disco.
- Contatos (R11): contato gravado com `origin = REGISTRY`, `company_id` da empresa, `department = UNKNOWN`, `evidence_id` nulo, `looks_personal` e `deobfuscated` falsos; nenhuma transação de contatos com mais de 1.000 chamadas de `upsert_contact`; `upsert_contact` devolvendo `None` soma `contacts_suppressed` e não interrompe a carga; nenhuma linha em `contact_checks`, `evidence` nem `company_domains` depois da carga; linha com situação não ativa, desconhecida ou de snapshot mais antigo não chama `upsert_contact`.
- Handler: `registry.contacts_email` e `registry.contacts_phone` presentes só para empresa `ELIGIBLE` e só quando maiores que zero, em `DONE` e em `SKIPPED`; contato de origem `IMPORT` ou `SITE` não entra na contagem.
- Handler: cada linha de R12; `DONE` na primeira execução e `SKIPPED` na segunda; depois de rodar, todos os fakes de `fakes` têm a lista de chamadas vazia e `fakes.budget.charges` está vazio; `build_handler(deps).step == Step.REGISTRY`.

`tests/unit/t2/test_free_providers.py`

- `is_free_email_domain` reconhece cada domínio do esquema "provedores gratuitos conhecidos"; `empresa.example` não é. (O teste completo da lista é da Fase 0.)

## 9. Fixtures

Em `tests/fixtures/t2/` (fictícios; domínios `.example`; CNPJs de teste):

- `rfb/2026-12/K0000.K00000Y0.D00000.ESTABELE` e `rfb/2026-12/K0000.K00000Y0.D00000.EMPRECSV`: cerca de 20 linhas no layout de R2, cobrindo as cinco situações, matriz e filial, CNPJ alfanumérico, e-mail ausente, gratuito, corporativo e compartilhado, telefone 1 e 2 presentes, ausentes e inválidos. Colunas nunca lidas (inclusive DDD do fax e fax) preenchidas com `NAO-LER`. E-mails e telefones fictícios: domínios `.example`; telefones `(21) 3000-00NN` e `(11) 99999-00NN`.
- `rfb/2026-12/K0000.K00000Y0.D00000.SOCIOCSV`: arquivo-isca com `NAO-LER`, para o teste de que não é aberto.
- `rfb/layout-errado/…ESTABELE` com 29 campos; `rfb/so-zip/Estabelecimentos0.zip` (arquivo de 0 byte).
- `builders.py`: gerador de linhas de Estabelecimentos/Empresas a partir de dicionário, usado pelos steps e pelo cenário `@lento` de 200.000 linhas (gerado em `tmp_path`, não versionado).

Exemplo de linha de Estabelecimentos da fixture:

```text
"11222333";"0001";"81";"1";"NAO-LER";"02";"20200115";"NAO-LER";"NAO-LER";"NAO-LER";"NAO-LER";"6201501";"NAO-LER";"NAO-LER";"NAO-LER";"NAO-LER";"NAO-LER";"NAO-LER";"NAO-LER";"NAO-LER";"NAO-LER";"21";"30000001";"11";"999990001";"NAO-LER";"NAO-LER";"fiscal@empresa.example";"NAO-LER";"NAO-LER"
```

## 10. Erros, limites e observabilidade

- Carga (`RegistryLoadError.code`): `REGISTRY_SNAPSHOT_INVALID`, `REGISTRY_DIR_NOT_FOUND`, `REGISTRY_FILES_MISSING`, `REGISTRY_FILES_NOT_EXTRACTED`, `REGISTRY_LAYOUT_MISMATCH`, `REGISTRY_READ_ERROR`. Nenhum é repetido automaticamente; o operador corrige e roda de novo.
- Etapa (`job_items.error_code`): `REGISTRY_SNAPSHOT_MISSING` e `REGISTRY_LOAD_STALE`, ambos `PermanentError` (não retentáveis): a correção é rodar `registry load` e criar outro job. Falha de banco propaga a exceção original e o worker decide.
- Contadores do job (catálogo da spec 00 §10, prefixo `registry.`), devolvidos em `StepResult.counters`: `registry.active`, `registry.inactive`, `registry.not_found` e, desde o ADR-0005, `registry.contacts_email` e `registry.contacts_phone` (R12). A carga não pertence a job: as contagens dela (`contacts_email`, `contacts_phone`, `contacts_suppressed`, `email_invalid`, `phone_invalid`) saem só no log `registry.load.completed`.
- Limites: gravação em lotes de 1.000 (registros) e de até 1.000 contatos por transação; páginas de 50.000 CNPJs importados; nenhum lote Python acima de 50.000 linhas; duas passadas completas sobre Estabelecimentos (mais a de contagem de linhas, se não for combinada) e uma sobre Empresas.
- Logs: R16. **Nunca logado:** conteúdo de coluna da Receita (inclusive CNPJ, domínio, e-mail e telefone, nem mascarados), linha bruta, mensagem de exceção do leitor.

## 11. Segurança e privacidade

| Risco | Tratamento | Teste |
|---|---|---|
| E-mail ou telefone cadastrado aparecendo em log, saída do comando ou mensagem de erro | R14, R15, R16: só contagens; o valor nunca é passado ao log; `RedactingFilter` da spec 00 como segunda barreira | cenários "o registro do cadastro guarda só o domínio…" e "e-mail e telefone do cadastro não aparecem no log nem na saída do comando" |
| E-mail e telefone de empresa que o operador não importou sendo materializados | R2: colunas 21–24 e célula 27 só depois do semi-join; passada 2 só com o domínio | cenário "e-mail e telefone de estabelecimento não importado nunca são materializados"; `test_expressions.py` |
| Contato suprimido reentrando pelo cadastro | R11: `upsert_contact` recusa valor suprimido de forma atômica | cenário "contato suprimido não entra pela carga do cadastro" |
| Endereço inventado (adivinhação) | R11: só o valor lido da célula; nada é gerado a partir do domínio | cenário "a carga não inventa endereço…" |
| Fax, endereço, nomes ou razão social (com CPF de MEI) lidos "por conveniência" | R2: `select` das posições permitidas como primeira operação | cenários com marcador `NAO-LER` e "o fax nunca é lido nem vira contato" |
| Quadro societário lido | R1: arquivo de Sócios nunca é aberto | cenário "só os arquivos de Estabelecimentos e Empresas são abertos" |
| Contato do cadastro usado sem que se saiba de onde veio | R11: `origin = REGISTRY` em toda linha; a T8 exporta a coluna de origem (spec 08) | cenários `@R11` |
| Domínio de contabilidade confirmando vínculo de cliente | R8, R9: marcação `SHARED`/`is_shared`; R7 mantém `SHARED` | cenários `@R8 @R9` |
| Gasto com empresa não ativa | R12, R13 | esquema "empresa não ativa encerra…" |
| Mensagem de erro do parser expondo linha | R15 | teste de carga com marcador em linha truncada |
| Caminho de arquivo malicioso no diretório (link simbólico para fora) | `files.py` só aceita arquivos regulares diretamente no diretório informado; não segue link simbólico nem desce em subdiretório | `test_files.py` |

ADR-0005: os contatos cadastrais passam a ser guardados, validados e exportados com a origem visível. Constar no cadastro público não autoriza qualquer uso: a base legal do uso concreto é avaliação dos sócios (README §4, pendente) e não é decidida por esta trilha. O que a trilha garante é a supressão, a origem em toda linha e a ausência do valor em log.

## 12. Pedidos à Fase 0

Os pedidos originais foram atendidos pela spec 00 com os nomes dela (adotados acima) ou deixaram de existir: enums (`Eligibility`, `RegistryStatus` sem `UNKNOWN`, `EmailDomainKind` sem `NONE`), contrato de etapa (`StepResult.next_step`), lista única de provedores gratuitos, `bulk_upsert_registry_records`/`get_registry_record`/`set_email_domain_stats`, `set_eligibility`, `get_or_create_domain` + `mark_shared`, colunas de `registry_records`, `SHARED_DOMAIN_ROOT_THRESHOLD`, comando `registry load`, `build_handler(deps)`, catálogo `registry.*`, stub de `REGISTRY` que marca a empresa `ELIGIBLE` (para a exportação de ponta a ponta com stubs). `set_is_head`, `get_shared_flags`, `last_loaded_at` e a leitura paginada de CNPJs não são mais pedidos (o primeiro contraria o `CHECK`; os outros são leituras da trilha). Continua pendente:

1. **Step compartilhado para o contador devolvido pela etapa.** A spec 00 §9.2 tem `o contador "{chave}" do job vale {n:d}` (lê `jobs.counters`, que só o worker soma). Para testar o handler isolado a T2 usa step próprio (`a etapa devolve o contador "…" igual a N`, lendo `ctx.result.counters`); se outras trilhas precisarem do mesmo, vale promovê-lo a compartilhado.

## 13. Critério de pronto

- `make lint type test` verde, sem rede.
- Todos os cenários da seção 7 (o `@lento` incluído; quatro arquivos `.feature`) e todos os casos da seção 8 passando; R1 a R16 citadas em pelo menos um teste.
- Cobertura de linhas ≥ 85% em `app/services/registry/`.
- Nenhuma importação de `httpx`, `dns` ou de `app/providers/` no pacote.
- Nenhuma posição de coluna fora de `layout.py`; nenhuma referência às posições 4, 7–10, 12–20, 25, 26, 28, 29 de Estabelecimentos nem 1, 3–6 de Empresas em código de produção; as posições 21–24 e a célula 27 inteira aparecem só no plano da passada 1.
- Contato gravado só por `upsert_contact` com `origin=ContactOrigin.REGISTRY`; nenhum e-mail ou telefone formatado em chamada de log ou em mensagem de exceção; nenhuma heurística de pessoa física e nenhuma geração de endereço no pacote.
- Nenhum SQL de escrita fora de `app/repositories/`; nenhuma escrita em `companies.is_head`; nenhuma lista de provedores gratuitos no pacote.
- Itens "a confirmar" da seção 6 continuam marcados assim até a primeira carga real; o agente não os altera por suposição.

## 14. Fora de escopo e decisões adiadas

- **Fase 2, primeira carga real:** confirmar codificação, cabeçalho, aspas, formato de data, nomes de arquivo e presença de CNPJ alfanumérico; registrar em `docs/provider-contracts.md`; medir tempo e memória das passadas; contar quantos estabelecimentos caem em `status_unknown`.
- Ajustar `SHARED_DOMAIN_ROOT_THRESHOLD` e a lista de provedores gratuitos (pedido à Fase 0) com a distribuição real (domínios mais frequentes da base) e com a amostra rotulada.
- Contar raízes por domínio registrável (PSL) em vez do domínio literal, se o piloto mostrar subdomínios fragmentando a contagem.
- Leitura direta de `.zip` e download automático dos arquivos.
- Histórico de snapshots por CNPJ (hoje fica só o mais recente).
- Remover contato `REGISTRY` que sumiu do cadastro num snapshot novo, ou de empresa que deixou de ser ativa: hoje ele fica até ser suprimido (`last_seen_at` mostra a última carga que o viu).
- Marcar `looks_personal` em contato `REGISTRY`: depende de a heurística virar função de `app.core` (spec 00, Q19).
- Fax: continua fora.
- Uso de CNAE e natureza jurídica para priorização ou heurística: a T2 só guarda.

## Questões ao dono

Resolvidas pelo ADR-0003 e retiradas daqui: CNPJ importado ausente do cadastro encerra sem custo como `NOT_IN_REGISTRY`, mantendo `REGISTRY_LOAD_STALE` (D02); valores de `Eligibility` (D03). Continuam abertas (auditoria §6.2), com a resposta provisória desta spec:

1. **Empresa importada só com CNPJ fica sem nome (D24).** O README §14 limita o que se guarda do cadastro a situação, natureza, CNAE, domínio do e-mail e contatos cadastrais; logo a T2 não lê razão social nem nome fantasia (o ADR-0005 não mudou isso). Sem nome, a T3 não gera candidato por heurística nem consulta de busca para essas empresas. Decidir antes do piloto: manter, ou autorizar a leitura do nome empresarial com remoção de CPF (`strip_cpf`).
2. **Layout oficial incompleto e arquivos extraídos (D26).** O documento publicado (2021) confirma campos, ordem e separador, mas não codificação, cabeçalho, aspas, formato de data, nomes de arquivo nem o CNPJ alfanumérico. A spec não depende desses itens e os lista como "a confirmar" na seção 6; exige arquivos já extraídos. Confirmar na primeira carga real.
3. **Dois critérios de "compartilhado" (D27).** O §6.2 fala de raízes na base da Receita (esta spec, R8) e o §6.4 de raízes vinculadas em `company_domains` (T3), com o mesmo `SHARED_DOMAIN_ROOT_THRESHOLD`. Provisório: o mesmo limite vale para os dois e a marcação vinda do cadastro nunca é desfeita automaticamente (R9).
4. **Domínio literal x registrável (D28).** A contagem usa o texto depois do `@` (`mail.contabilidade.example` e `contabilidade.example` contam separados), para manter a extração dentro do Polars. Provisório: aceitar no MVP.
5. **Código de situação desconhecido (consequência de a spec 00 vencer em `RegistryStatus`).** Antes, o estabelecimento com código fora da tabela era gravado como `UNKNOWN` e a empresa ficava inativa. Agora ele não é gravado (R4) e a empresa cai em `NOT_IN_REGISTRY` — também encerra sem custo, mas o contador muda de `registry.inactive` para `registry.not_found`. Proposta: aceitar; a quantidade real aparece em `status_unknown` na primeira carga.
6. **Contatos só de estabelecimento ativo (ADR-0005; decisão desta spec).** O ADR manda ler e gravar e-mail e telefones do cadastro, sem dizer de quais empresas. Provisório: só dos estabelecimentos `ACTIVE` do snapshot carregado (R11), porque os demais encerram na etapa `REGISTRY` e nunca são exportados. Se o dono quiser os contatos de empresas não ativas guardados mesmo assim, é tirar a condição de situação de R11.
7. **Contato `REGISTRY` sem marcação de pessoa física (ADR-0005).** Fica `looks_personal = false` (não avaliado), embora boa parte dos e-mails do cadastro esteja em provedor gratuito. Ver spec 00, Q19.
8. **Número sem DDD e DDD de formato inesperado.** A T2 não deduz DDD (conta como `phone_invalid`). Medir `phone_invalid` e `email_invalid` na primeira carga real antes de afrouxar.
