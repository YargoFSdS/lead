# 01 — Ingestão (T1)

> Alinhada à spec 00 e ao ADR-0003 em 2026-12-21; ajustada ao ADR-0005 (remoção de travas de privacidade) em 2026-12-21
> Dono: T1. Lê: README §2, §4, §5, §6.1, §9, §14 e §17; `00-fase0-contratos.md`; `docs/adr/0003-decisoes-fase0.md`; `docs/adr/0005-remocao-travas-privacidade.md`; `docs/adr/0008-radarlead-como-entrada-da-t1.md`; `docs/provider-contracts.md` (seção "RadarLead — exportação CSV").
> Status: aprovada (dono, 2026-12-22) — reaberta pelo ADR-0008 em 2026-12-21 e aprovada com as decisões D1, D2, D5, D6 e D7 do ADR como propostas; o README recebeu o ajuste de PM2 e PM3 na mesma data. T1 é a **primeira trilha depois da Fase 0**. Plano: `docs/planos/t1.md`.
> Conferência com o README atualizado (2026-12-22): nenhum conflito de regra. Três ajustes de texto feitos aqui, sem mudar regra: os 18 cenários de `importacao_radarlead.feature` deixam de estar "a aprovar" e o arquivo foi criado; a tag `@radarlead` saiu do arquivo (não está registrada em `pyproject.toml`, que é congelado e usa `--strict-markers`); as questões 6, 7 e 8 ao dono estão resolvidas. Uma questão nova, a 10 (coluna `WhatsApp` com link), foi aberta pelo planejamento.

**Mudança do ADR-0008 (vale acima do texto anterior desta spec).** A entrada principal passa a ser o CSV exportado pelo RadarLead (`radarlead --nicho <slug> exportar --uf <UF>`), reconhecido pelo cabeçalho (R21). O CSV genérico do README §6.1 continua aceito, sem mudança. As regras novas são R21 a R28; R1 a R20 continuam valendo para os dois formatos, salvo onde R21–R28 dizem o contrário. Os contatos `E-mail`, `Telefone` e `Telefone 2` da lista entram com `origin = REGISTRY` (R24). Nenhum contrato congelado muda.

## 1. Objetivo

Entregar a importação em streaming de CSV de empresas — a lista exportada pelo RadarLead (entrada principal) ou o CSV genérico — com validação de CNPJ, normalização, remoção de CPF, deduplicação, supressão e relatório de rejeições sem dados, e a leitura do CSV de decisões de revisão manual. A T1 não é dona de nenhuma etapa (`Step`): ela alimenta `companies`, `contacts`, `domains`, `company_domains` e `imports`, de onde o worker semeia a etapa `REGISTRY`.

## 2. Escopo

**Dentro:**

- Os dois pontos de entrada de importação da spec 00: `import_companies` e `import_review_decisions` (chamados pela T8 em `POST /imports` e, o primeiro, por `app/cli.py`).
- Leitura em lotes de CSV de empresas (README §6.1) com o módulo `csv` da stdlib em streaming, sem carregar o arquivo inteiro (pedido t1-003).
- Validação de CNPJ numérico e alfanumérico com `app.core.normalize` (a T1 não tem validador próprio).
- Limpeza de nomes, cidade e UF; remoção de CPF de razão social e nome fantasia.
- Upsert de empresas por CNPJ; reimportação idempotente.
- Contatos importados (origem `IMPORT`) e candidatos de domínio (`INFORMED`, `IMPORT_EMAIL`).
- Checagem da lista de supressão antes de gravar contato importado.
- Relatório de rejeições em `imports.rejected_report` (lista de `{line, reason}`), sem nenhum valor de célula.
- Leitura do CSV de decisões de revisão: cabeçalho, extração das colunas, entrega das linhas a `apply_review_decisions` (T8) e registro do resultado em `imports`.
- **Lista do RadarLead (ADR-0008):** reconhecimento do formato pelo cabeçalho, mapeamento das colunas reais para os campos da empresa, retirada do apóstrofo de proteção contra fórmula, contatos de origem `REGISTRY` (e-mail e telefones) e `IMPORT` (WhatsApp), contagem do estado do lead (R21–R28).

**Fora (não faça):**

- Ler o `.json`, o `.xlsx` ou o `RESUMO*.md` do RadarLead. O JSON traz nomes de sócios e trechos de evidência; só o CSV é entrada.
- Ler qualquer coluna do RadarLead fora da lista de R22 (endereço, bairro, CEP, prova, redes sociais, quantidade de sócios etc.).
- Depender de coluna que o RadarLead ainda não exporta (`Nome Fantasia`, `CNAE Principal`, `Situação Cadastral`, `Nicho`, `Fonte E-mail`, `Fonte Telefone`): estão pedidas ao Pedro (ADR-0008) e, enquanto não forem confirmadas, são colunas desconhecidas como outra qualquer.
- Guardar `id`, `Estado`, `Estado WhatsApp`, `Tipo Tel`, `Tipo E-mail`, nicho ou UF do arquivo em coluna do banco: não existe coluna para isso (R26, R28).
- Filtrar leads por `Estado` (`confirmado`/`indício`): todos os que têm CNPJ válido são importados.
- Gravar `registry_records` ou decidir elegibilidade: é da T2 (spec 02), que lê o mesmo arquivo depois.
- Extrair número de dentro de link `wa.me` ou de qualquer URL (R25).
- Chamar o RadarLead, ler o banco dele ou devolver resultado para ele: a volta é a exportação da T8.

- Endpoint `POST /imports`, limite de upload, sanitização do nome do arquivo, autenticação: T8.
- **Validar ou aplicar decisões de revisão** (UUID, `CONFIRMAR`/`REJEITAR`, estado do vínculo, `domain_state` da empresa): T8 (`app/services/review/decisions.py`, spec 08 R21–R22). A T1 entrega texto cru (ADR-0003, D08).
- Exportação da fila de revisão: T8.
- Consulta ao cadastro da Receita, DNS, HTTP, qualquer rede: nada disso roda na importação.
- Confirmar vínculo de domínio. A T1 só cria `CANDIDATE`; quem decide é a T3 (ou o revisor, pela T8).
- Classificar departamento de contato (T5) ou validar entregabilidade (T6).
- Completar CNPJ com zeros à esquerda, corrigir dígito verificador ou "adivinhar" qualquer campo.
- Guardar o arquivo bruto, uma cópia permanente dele ou linhas rejeitadas.
- Criar job ou `job_items`: a importação não dispara processamento e não escreve em `jobs.counters`.
- Sanitizar fórmula de planilha: isso é da exportação (T8). A T1 grava o texto como veio, depois da limpeza de R6.
- Validador de CNPJ, normalizador de e-mail, telefone ou domínio, `strip_cpf` próprios: são de `app.core.normalize` (spec 00 §5.1.6). Não existe `app/services/ingestion/cnpj.py`.
- Registrar o comando `import-companies`: `app/cli.py` é da Fase 0 e chama `import_companies` direto.

## 3. Caminhos próprios

```text
app/services/ingestion/
├── __init__.py
├── importer.py            # caminho fixo da spec 00: import_companies, import_review_decisions
├── runner.py              # execução com dependências injetáveis (sha256, imports, transação por lote)
├── text.py                # clean_text, normalize_uf (só texto; nada de CNPJ, e-mail, telefone ou domínio)
├── reader.py              # único módulo que lê o CSV: cabeçalho, delimitador, lotes
├── report.py              # relatório de rejeições ({line, reason}) e contagens para o log
├── companies.py           # regra por linha e por lote do CSV de empresas (funções puras)
├── radarlead.py           # ADR-0008: assinatura do cabeçalho, mapa de colunas, unprotect_cell, to_generic_row (funções puras)
├── review_decisions.py    # leitura do CSV de decisões e montagem das ReviewDecisionRow
└── errors.py              # ImportFileError (subclasse de PermanentError) e os códigos IMPORT_*
tests/unit/t1/
tests/acceptance/t1/
tests/fixtures/t1/
```

Nada fora daqui. `app/cli.py`, `app/wiring.py`, `app/repositories/`, `app/core/` e `app/domain/` são da Fase 0; `app/services/review/` é da T8.

## 4. Contratos consumidos

Nomes e assinaturas da spec 00 (literais). Onde a spec 00 e esta divergirem, vale a spec 00.

```python
from app.core.errors import AppError, PermanentError
from app.core.logging import get_logger, mask
from app.core.normalize import (
    CnpjError,              # .reason: "CNPJ_FORMAT" | "CNPJ_REPEATED" | "CNPJ_CHECK_DIGIT"
    normalize_cnpj,         # (raw: str) -> str; levanta CnpjError
    normalize_fqdn,         # (raw: str) -> str | None; remove "www." (D10); sem rede
    normalize_email,        # (raw: str) -> str | None
    email_domain,           # (normalized_email: str) -> str
    is_free_email_domain,   # (domain: str) -> bool; lista única em config/free_email_domains.txt
    normalize_phone_br,     # (raw: str) -> str | None  (E.164)
    strip_cpf,              # (text: str) -> str
)
from app.domain.constants import REJECTED_REPORT_MAX_ENTRIES      # 10_000
from app.domain.deps import Deps        # settings, clock, session_factory, suppression
from app.domain.enums import (
    ImportKind,            # COMPANIES, REVIEW_DECISIONS
    ImportStatus,          # PROCESSING, COMPLETED, FAILED
    ContactType,           # EMAIL, PHONE
    ContactOrigin,         # IMPORT (CSV genérico; WhatsApp da lista), REGISTRY (e-mail e telefones da lista, R24)
    DomainLinkKind,        # WEBSITE, EMAIL
    DomainSource,          # INFORMED, IMPORT_EMAIL, ...
)
from app.domain.models import (
    ImportSummary,          # import_id, row_count, accepted_count, rejected_count
    ReviewDecisionRow,      # line: int, company_domain_id: str, decision_raw: str, note: str | None
    ReviewDecisionReport,   # applied, unchanged, skipped, rejected, outcomes: tuple[ReviewRowOutcome, ...]
    ReviewRowOutcome,       # line, result: "applied"|"unchanged"|"skipped"|"rejected", reason: str | None
)
from app.domain.ports import SuppressionChecker
#   is_suppressed(contact_type, normalized_value) -> bool
#   filter_suppressed(items: Sequence[tuple[ContactType, str]]) -> set[tuple[ContactType, str]]
from app.repositories.models import CompanyRow, ImportRow          # só para leituras (select)
from app.repositories.types import CompanyUpsert, ContactUpsert, LinkProposal
from app.repositories.imports import create_import, finish_import
from app.repositories.companies import bulk_upsert_companies       # até 1.000 linhas; devolve BulkResult(created, updated)
from app.repositories.domains import get_or_create_domain          # aplica normalize_fqdn
from app.repositories.company_domains import propose_link
from app.repositories.contacts import upsert_contact               # devolve UUID | None; None = suprimido

# Caminho fixo da T8 (stub na Fase 0). Nos testes da T1 entra o FakeReviewApplier.
from app.services.review.decisions import apply_review_decisions
#   async apply_review_decisions(session, rows: Sequence[ReviewDecisionRow], *, now: datetime) -> ReviewDecisionReport
from app.providers.fakes import FakeReviewApplier, FakeSuppressionChecker   # testes
```

Regras de uso:

- Repositórios são **funções de módulo** `async def f(session, ...)`; não existem classes `XRepository`. Quem chama abre a transação: `async with deps.session_factory() as session, session.begin(): ...` (spec 00 §5.1.9). Não há `session_scope`.
- Toda escrita em tabela compartilhada passa por `app/repositories/`. Leituras específicas da T1 (importação por `(kind, sha256)`, `id` das empresas de um lote por CNPJ) são `select()` sobre `app.repositories.models`, dentro de `runner.py`.
- `value_hash` não é chamado pela T1: o verificador de supressão e `upsert_contact` recebem o valor **normalizado** e calculam o hash por dentro. `upsert_contact` recebe `pepper=deps.settings.pepper`.
- Tempo só por `deps.clock.now()`; nos testes, `FrozenClock`.

## 5. Contratos expostos

```python
# app/services/ingestion/importer.py — caminhos fixos da spec 00 (assinaturas congeladas)
async def import_companies(deps: Deps, *, stream: BinaryIO, filename: str) -> ImportSummary: ...
async def import_review_decisions(deps: Deps, *, stream: BinaryIO, filename: str) -> ImportSummary: ...

# app/services/ingestion/runner.py — interno; é o que os testes chamam quando precisam injetar
async def run_companies_import(
    deps: Deps, *, stream: BinaryIO, filename: str,
    is_free_domain: Callable[[str], bool] = is_free_email_domain,
) -> ImportSummary: ...

async def run_review_import(deps: Deps, *, stream: BinaryIO, filename: str) -> ImportSummary: ...
#   o aplicador é sempre deps.review_applier (protocolo ReviewApplier da spec 00): em produção é
#   apply_review_decisions da T8; nos testes da T1, o FakeReviewApplier posto no Deps de teste.

# app/services/ingestion/errors.py
class ImportFileError(PermanentError):
    """Defeito do arquivo inteiro. O código é um dos IMPORT_* de R15; a mensagem é só o código."""

# app/services/ingestion/text.py — funções puras
def clean_text(raw: str | None, *, max_len: int = 255) -> tuple[str | None, bool]: ...  # (valor, truncou)
def normalize_uf(raw: str | None) -> str | None: ...

# app/services/ingestion/companies.py — funções puras (sem banco, sem I/O)
def plan_batch(rows: Sequence[CsvRow], *, seen_cnpjs: set[str],
               is_free_domain: Callable[[str], bool]) -> BatchPlan: ...
def drop_suppressed(plan: BatchPlan, suppressed: set[tuple[ContactType, str]]) -> BatchPlan: ...

# app/services/ingestion/radarlead.py — funções puras (ADR-0008; R21–R26)
RADARLEAD_SIGNATURE: frozenset[str]          # {"id", "cnpj", "estado", "via/origem"}
RADARLEAD_USED_COLUMNS: frozenset[str]       # as 11 colunas lidas de R22, já normalizadas (strip + lower)
RADARLEAD_KNOWN_COLUMNS: frozenset[str]      # as 34 do cabeçalho real, normalizadas

def is_radarlead_header(columns: Sequence[str]) -> bool: ...        # columns já normalizadas
def unprotect_cell(raw: str | None) -> str | None: ...              # R23
def classify_lead_state(raw: str | None) -> str: ...                # R26: "confirmed" | "hint" | "not_found" | "other"
def to_generic_row(row: CsvRow) -> RadarLeadRow: ...                # R22: aplica unprotect_cell e renomeia

@dataclass(frozen=True, slots=True)
class RadarLeadRow:
    row: CsvRow                 # chaves do CSV genérico: cnpj, razao_social, nome_fantasia, cidade, uf, website, email, telefone
    phone_2: str | None         # célula "Telefone 2"
    whatsapp: str | None        # célula "WhatsApp"
    lead_state: str             # resultado de classify_lead_state
```

Em `companies.py` entra uma segunda função pura, ao lado de `plan_batch` (que não muda de assinatura nem de comportamento):

```python
def plan_radarlead_batch(rows: Sequence[RadarLeadRow], *, seen_cnpjs: set[str],
                         is_free_domain: Callable[[str], bool]) -> BatchPlan: ...
```

Ela aplica à `row` de cada `RadarLeadRow` as mesmas regras de `plan_batch` (R2, R5, R6, R7, R11), com as diferenças de R24 e R25. Os itens de contato do `BatchPlan` passam a ser `(type, normalized_value, origin)`; em `plan_batch` a origem é sempre `ContactOrigin.IMPORT`. O `BatchPlan` ganha a contagem `lead_states: Mapping[str, int]` (vazia no CSV genérico).

`import_companies` é exatamente `return await run_companies_import(deps, stream=stream, filename=filename)`; `import_review_decisions` idem com `run_review_import`. O parâmetro extra de `run_companies_import` existe só para os testes injetarem um predicado de provedor gratuito fictício. A T1 **não importa** `app.services.review`: chega ao aplicador por `deps.review_applier`.

`BatchPlan` (dataclass imutável, interno): empresas a gravar (`CompanyUpsert` sem `import_id`), contatos por CNPJ (`type`, `normalized_value`), propostas de vínculo por CNPJ (`fqdn`, `kind`, `source`, e o contato de que derivam, se houver), rejeições (`line`, `reason`) e contagens de aviso por código. `CsvRow` é o dicionário de textos da linha mais o número da linha (R14).

O que a T8 recebe: só `ImportSummary`. Os demais campos da resposta de `POST /imports` (`kind`, `status`, `filename`, `sha256`, `rejected_report`, `created_at`) a T8 lê da linha de `imports` pelo `import_id` (spec 08 R4).

Erros: defeito de **linha** vira rejeição (R4) e a importação termina `COMPLETED`; defeito de **arquivo** levanta `ImportFileError` com código `IMPORT_*` (R15), que a T8 converte em 422, depois de a T1 gravar a importação como `FAILED` com uma entrada `{line: 0, reason}` (R15; ADR-0004, V04); falha de infraestrutura (banco, verificador de supressão) propaga a exceção original.

Quem chama: T8 (`import_companies` ou `import_review_decisions`, conforme o `kind` do upload) e `app/cli.py` (`import_companies`).

## 6. Regras de negócio

### R1 — Formato do arquivo

Vale para os dois tipos de arquivo.

- Texto UTF-8, com ou sem BOM; quebras de linha LF ou CRLF. Primeira linha é o cabeçalho.
- Delimitador detectado na linha de cabeçalho: `;` se ela contém `;` e não contém `,`; caso contrário `,`. Aspas duplas opcionais como delimitador de campo.
- Nomes de coluna comparados depois de `strip()` e `lower()`. Ordem livre. Colunas desconhecidas são ignoradas (contadas em `import.unknown_columns`, sem registrar o nome).
- Colunas do CSV de empresas: `cnpj`, `razao_social`, `nome_fantasia`, `cidade`, `uf`, `website`, `email`, `telefone`. Só `cnpj` é obrigatória.
- Toda coluna é lida como texto (`infer_schema=False`). CNPJ nunca é número.
- Célula vazia ou só com espaços equivale a ausente.
- Linha com menos campos que o cabeçalho: campos faltantes ausentes. Linha com mais campos: excedente ignorado.
- Número da linha = posição do registro de dados + 1 (o cabeçalho é a linha 1; o primeiro registro é a linha 2).

### R2 — Validação de CNPJ (numérico e alfanumérico)

A T1 **não** implementa validação: chama `app.core.normalize.normalize_cnpj(raw)` (spec 00 §5.1.6, R1) e usa o motivo de `CnpjError.reason` como `reason` do relatório, sem tradução.

| Condição | Resultado |
|---|---|
| Célula ausente ou vazia (a T1 testa antes de chamar `normalize_cnpj`) | rejeita `IMPORT_CNPJ_MISSING` |
| `normalize_cnpj` levanta `CnpjError("CNPJ_FORMAT")` (tamanho errado, caractere inválido, dígito verificador não numérico) | rejeita `CNPJ_FORMAT` |
| `CnpjError("CNPJ_REPEATED")` (os 14 caracteres iguais, ex.: `00000000000000`) | rejeita `CNPJ_REPEATED` |
| `CnpjError("CNPJ_CHECK_DIGIT")` | rejeita `CNPJ_CHECK_DIGIT` |
| `normalize_cnpj` devolve o valor | aceita; guarda os 14 caracteres sem máscara |

`normalize_cnpj` não completa zeros à esquerda (um CNPJ de 13 dígitos é `CNPJ_FORMAT`). Vetores usados nos cenários: `11222333000181` (válido), `12ABC34501DE35` (válido; exemplo do documento oficial do CNPJ alfanumérico), `A1B2C3D4000193` (válido).

### R3 — Raiz e matriz

`cnpj_root` = 8 primeiros caracteres; `is_head` = caracteres 9 a 12 iguais a `0001`. Os dois são **derivados do CNPJ** por `bulk_upsert_companies` (o banco tem `CHECK` para ambos; ninguém grava outro valor). Matriz e filial são empresas separadas. O indicador de matriz do cadastro da Receita fica só em `registry_records.is_head` (spec 02).

### R4 — Linha inválida não derruba o lote; relatório sem dados

- No CSV de empresas, só defeito de CNPJ (R2) ou repetição (R11) rejeita a linha. Defeito em campo opcional descarta só o campo e conta um aviso (ver abaixo).
- `imports.rejected_report` é uma **lista** de objetos com exatamente duas chaves, e **nenhum** valor de célula entra nela (ADR-0003, D12):

```json
[{"line": 3, "reason": "CNPJ_CHECK_DIGIT"}, {"line": 5, "reason": "IMPORT_CNPJ_MISSING"}]
```

- `finish_import` trunca a lista em `REJECTED_REPORT_MAX_ENTRIES` (10.000) e levanta `ValueError` se alguma entrada tiver outra chave. A T1 também para de acumular em memória ao chegar a 10.000 entradas. `rejected_count` é sempre o total real, mesmo com a lista truncada.
- **Avisos** (campo opcional descartado) e demais contagens **não** são persistidos em `imports`: saem no evento de log `import.completed`, como contagem por código (§10). Não há lista de avisos por linha.
- No CSV de empresas, `row_count = accepted_count + rejected_count`.
- Importação com linhas rejeitadas termina `COMPLETED`.

Códigos de rejeição de linha (empresas): `IMPORT_CNPJ_MISSING`, `CNPJ_FORMAT`, `CNPJ_REPEATED`, `CNPJ_CHECK_DIGIT`, `IMPORT_DUPLICATE_IN_FILE`. Todos fixos, no padrão de `error_code` da spec 00 (maiúsculas; prefixo `IMPORT_` nos que são da T1; os três `CNPJ_*` são da spec 00), sem interpolar dado da linha. Códigos de aviso (só em contagem de log): `uf_invalid`, `website_invalid`, `email_invalid`, `phone_invalid`, `value_truncated`.

### R5 — Remoção de CPF de razão social e nome fantasia

Aplicada a `razao_social` e `nome_fantasia` antes de qualquer outra coisa (antes de log, de gravação e de R6), com `app.core.normalize.strip_cpf(text) -> str`. A função da spec 00 remove, sem conferir dígito verificador: CPF formatado, onze dígitos soltos, CPF mascarado (`***.456.789-**`) e o rótulo `CPF` (qualquer caixa, seguido opcionalmente de `:`, `.`, `-` ou espaços) quando vem imediatamente antes de uma sequência removida; depois colapsa espaços. Os dois últimos padrões nasceram nesta spec e foram promovidos à spec 00 (auditoria B10); a T1 não tem cópia local das expressões.

Depois de `strip_cpf`, R6 apara separadores soltos nas pontas (`-`, `/`, `,`, `:`). Houve remoção quando `strip_cpf(t)` difere de `t` com espaços colapsados: cada ocorrência incrementa `import.cpf_removed`; não gera aviso. A sequência removida nunca é logada, gravada, devolvida em relatório nem repassada a outro módulo. Um número de 11 dígitos que não seja CPF também é removido: a regra é conservadora de propósito.

### R6 — Limpeza de texto, cidade e UF

- `razao_social`, `nome_fantasia`, `cidade` (`clean_text`): Unicode NFC; caracteres de controle, tabulações e quebras de linha viram espaço; espaços repetidos colapsam; `strip()`; separadores soltos nas pontas aparados; vazio vira ausente. Caixa preservada. Acima de 255 caracteres, trunca e conta o aviso `value_truncated`.
- `uf` (`normalize_uf`): `strip()` e maiúsculas; precisa ser uma das 27 siglas; senão o campo é descartado com aviso `uf_invalid`.

### R7 — Site informado

O valor da célula passa por `app.core.normalize.normalize_fqdn(raw)` (spec 00 R3). A função aceita só esquema `http`/`https` (ou nenhum), descarta credenciais, porta, caminho e query, recusa IP literal, `localhost` e sufixo público puro, converte para IDNA e **remove um prefixo `www.`** (ADR-0003, D10): `https://www.empresa.example/home` vira `empresa.example`.

- Válido (`normalize_fqdn` devolve texto): `get_or_create_domain(session, fqdn)` obtém ou cria o domínio e a T1 chama `propose_link(session, LinkProposal(company_id, domain_id, kind=WEBSITE, source=INFORMED), now=...)`. `propose_link` grava `status=CANDIDATE` sem `decided_by`; se o vínculo `(company_id, domain_id, kind)` já existe, não mexe na decisão.
- Inválido (`None`): campo descartado, aviso `website_invalid`.

A T1 nunca acessa a URL. O `www.` nunca aparece em `domains.fqdn`.

### R8 — E-mail importado

Um valor por célula. `normalize_email(raw)` (spec 00 R4: minúsculas, sintaxe, sem consulta DNS) devolve o valor normalizado ou `None`.

| Condição | Contato (`type=EMAIL`, `origin=IMPORT`, `company_id`) | Vínculo `kind=EMAIL`, `source=IMPORT_EMAIL`, `CANDIDATE` |
|---|---|---|
| `normalize_email` devolve `None` | não; aviso `email_invalid` | não |
| Suprimido (R10) | não | não |
| Válido, `is_free_domain(email_domain(valor))` verdadeiro | sim | não |
| Válido, domínio não gratuito | sim | sim, com `email_domain(valor)` passado a `get_or_create_domain` |
| Válido, mas `normalize_fqdn(email_domain(valor))` devolve `None` (ex.: `contato@empresa.internal`) | sim | não; sem aviso nem contador novo (decisão do orquestrador em 2026-12-22, a confirmar pelo dono) |

O domínio passado a `get_or_create_domain` e a `is_free_domain` é o já normalizado por `normalize_fqdn`.

O contato é gravado por `upsert_contact(session, ContactUpsert(type=EMAIL, normalized_value=..., origin=IMPORT, company_id=...), pepper=deps.settings.pepper, now=...)`: `department=UNKNOWN`, sem `rule_id`, sem `evidence_id`. Contato já existente para a empresa: o repositório só avança `last_seen_at`. A T1 não grava nada em `contact_checks`. `is_free_domain` é `is_free_email_domain` (lista única da spec 00, que também reconhece pelo domínio registrável), salvo injeção em teste.

**Pessoa física e marcações (ADR-0005).** A T1 **não** descarta e-mail com cara de pessoa física (`maria.silva@…`, endereço em provedor gratuito): todo e-mail importado válido e não suprimido vira contato de origem `IMPORT`. A T1 não passa `looks_personal` nem `deobfuscated` em `ContactUpsert` (ficam no padrão `False`): a heurística de pessoa física é interna da T4 e a spec 00 não a expõe em `app.core` (spec 00, Q19), então em contato importado `looks_personal = false` significa "não avaliado". A T1 não implementa heurística própria. Se o mesmo valor já existe para a empresa com origem `REGISTRY` (carga da Receita feita antes), o repositório mantém a linha e a origem existentes e só avança `last_seen_at`.

### R9 — Telefone importado

Um valor por célula. `normalize_phone_br(raw)` (spec 00 R5: `phonenumbers`, região BR) devolve E.164 ou `None`. Válido e não suprimido: contato `type=PHONE`, `origin=IMPORT`, mesmos padrões de R8. `None`: aviso `phone_invalid`. A T1 não afirma nada sobre a linha telefônica (README §6.8).

### R10 — Supressão na importação

Duas barreiras, nesta ordem:

1. Antes de gravar o lote, a T1 junta os contatos normalizados do lote e chama **uma vez** `deps.suppression.filter_suppressed([(ContactType.EMAIL, valor), (ContactType.PHONE, valor), ...])`, fora de transação. O verificador recebe o valor normalizado e calcula o hash por dentro. `drop_suppressed` retira do plano os contatos devolvidos e os vínculos derivados deles.
2. `upsert_contact` recusa de forma atômica um valor suprimido e devolve `None`, cobrindo a supressão registrada entre a consulta e a gravação.

Em qualquer das duas: o contato não é gravado, **nenhum vínculo é derivado dele** (o candidato `IMPORT_EMAIL` só é proposto depois de `upsert_contact` devolver um `id`), `import.contacts_suppressed` é incrementado. O relatório não diz em qual linha havia contato suprimido. A linha da empresa é aceita normalmente. Erro do verificador propaga (falha fechada): a T1 nunca grava contato sem ter conseguido consultar. A T1 nunca escreve em `suppression_list`.

### R11 — Repetição dentro do arquivo

Vale a primeira ocorrência de cada CNPJ normalizado. As seguintes são rejeitadas com `IMPORT_DUPLICATE_IN_FILE` e nenhum campo delas é aproveitado. (Por isso um lote nunca leva CNPJ repetido a `bulk_upsert_companies`, que levantaria `ValueError`.)

### R12 — Upsert de empresas e reimportação

Chave: `companies.cnpj`. A escrita é `bulk_upsert_companies(session, rows, now=...)`, que implementa a regra abaixo (spec 00 R16); a T1 só monta os `CompanyUpsert`, passando `None` nos campos ausentes.

| Situação | Efeito |
|---|---|
| CNPJ novo | insere com `cnpj_root` e `is_head` derivados (R3), `eligibility=PENDING`, `domain_state=PENDING`, `import_id` desta importação |
| CNPJ existente | `legal_name`, `trade_name`, `city`, `state`: valor novo não vazio substitui; valor ausente **nunca** apaga. `import_id` passa a ser o desta importação; `updated_at` recebe `now` |
| CNPJ existente | **nunca** altera `eligibility`, `domain_state`, `domain_state_at`, `last_search_at`, `created_at`, `id` |

`companies.import_id` aponta para a importação **mais recente** que trouxe a empresa (ADR-0003, D01). Efeito conhecido: um job criado depois sobre a importação antiga deixa de enxergar a empresa que reapareceu em arquivo posterior. Contatos e vínculos seguem R7–R9 (nunca duplicam; nunca regridem um vínculo que já saiu de `CANDIDATE`). Reimportar não remove contatos nem vínculos que sumiram do arquivo.

### R13 — Idempotência por arquivo (empresas)

O SHA-256 do arquivo é calculado com `hashlib` em blocos de 1 MiB, durante a cópia do fluxo para o temporário (R17). Terminada a cópia e lido o cabeçalho, tenha ele passado ou não em R15 (o defeito de cabeçalho também é registrado — R15), a T1 chama `create_import(session, kind=..., filename=..., sha256=..., now=...)`, que devolve `(import_id, criado)` e nunca cria a segunda linha para o mesmo `(kind, sha256)` (índice único — ADR-0003, D12). Quando `criado` é falso, lê a linha com `get_import`:

| Resultado de `create_import` | Efeito |
|---|---|
| `criado = True` | linha nova em `PROCESSING`; processa |
| `criado = False`, importação `COMPLETED` | devolve `ImportSummary(import_id=..., row_count=..., accepted_count=..., rejected_count=..., already_imported=True)` com as contagens gravadas; nenhuma escrita, nenhuma empresa regravada |
| `criado = False`, importação `PROCESSING` ou `FAILED` | `reopen_import(session, import_id, filename=...)` (volta a `PROCESSING`, zera contagens e relatório), reprocessa do início e grava com `finish_import` (os upserts de R12 tornam isso seguro; cobre queda no meio da importação) |

Arquivo com defeito de cabeçalho segue a mesma tabela (o mesmo arquivo nunca está `COMPLETED`, porque os mesmos bytes têm o mesmo defeito): na primeira vez `criado = True`; no reenvio, `reopen_import`. Nos dois casos o "processa" se resume a gravar `FAILED` (R15), de modo que reenviar o arquivo defeituoso nunca cria a segunda linha.

Dois envios simultâneos do mesmo arquivo: o `ON CONFLICT` de `create_import` resolve; o segundo segue a tabela. Para `REVIEW_DECISIONS` vale R20.

### R14 — Streaming e lotes

- `reader.py` é o único módulo que lê o CSV. Ele expõe um iterador de lotes de no máximo `IMPORT_BATCH_SIZE = 1000` linhas, cada linha como dicionário de textos mais o número da linha. Implementação (pedido t1-003, aceito pelo dono em 2026-12-22): `csv.reader` da stdlib sobre o temporário em streaming, com `strict=True`; tetos de 64 KiB por célula e por linha física, 64 KiB de cabeçalho e 8 MiB por lote; registro que ocupa mais de uma linha física, NUL nos dados ou aspas mal formadas recusam o arquivo (`IMPORT_CSV_PARSE_ERROR`); assinatura gzip, zstd ou zip no início recusa o arquivo (`IMPORT_ENCODING_INVALID`). O Polars 2.2.0 foi descartado: descomprime zlib sozinho e segura o arquivo inteiro na memória.
- Cada lote: `plan_batch` (Python puro), consulta de supressão (R10, fora de transação), depois **uma transação curta** com as escritas do lote, nesta ordem: `bulk_upsert_companies`; leitura dos `id` por CNPJ; `upsert_contact`; `get_or_create_domain` + `propose_link`.
- As contagens de `imports` são gravadas uma vez, por `finish_import`, ao fim do arquivo. Durante o processamento a linha fica `PROCESSING` com contagens zeradas.
- Memória admitida: um lote, o conjunto de CNPJs já vistos no arquivo (R11) e o relatório limitado (R4). Nunca a lista de linhas do arquivo.
- A leitura do arquivo é bloqueante: cada avanço do iterador roda em `asyncio.to_thread`.

### R15 — Defeito de arquivo

O cabeçalho é validado lendo só a primeira linha, **antes** de qualquer escrita em `companies`, `contacts`, `domains` ou `company_domains` e antes de chamar o aplicador de decisões. Todo defeito de arquivo levanta `ImportFileError` (um `PermanentError`) cujo `code` é o da tabela; a mensagem da exceção é só o código (ADR-0003, D12).

**Todo defeito de arquivo deixa registro em `imports`** (ADR-0004, V04; spec 00 §5.6): `status = FAILED` e `rejected_report` com **uma única** entrada `{"line": 0, "reason": "<error_code>"}`. A única situação sem registro é a de R16 (caminho inexistente na linha de comando), em que não há arquivo para ler.

| Defeito | `error_code` | Detectado | Contagens gravadas |
|---|---|---|---|
| Arquivo de 0 byte ou sem linha de cabeçalho | `IMPORT_FILE_EMPTY` | no cabeçalho | zero |
| Cabeçalho com bytes que não são UTF-8 válido | `IMPORT_ENCODING_INVALID` | no cabeçalho | zero |
| Cabeçalho sem coluna obrigatória (`cnpj`; ou `company_domain_id`/`decisao` no de revisão) | `IMPORT_MISSING_REQUIRED_COLUMN` | no cabeçalho | zero |
| Coluna reconhecida repetida no cabeçalho | `IMPORT_DUPLICATE_COLUMN` | no cabeçalho | zero |
| CSV de revisão com mais de 50.000 linhas de dados (R20) | `IMPORT_TOO_MANY_ROWS` | na leitura, antes de chamar o aplicador | zero |
| Bytes inválidos em UTF-8 depois do cabeçalho | `IMPORT_ENCODING_INVALID` | no meio do arquivo | as do que já foi lido |
| Erro de análise que o leitor não isola em uma linha | `IMPORT_CSV_PARSE_ERROR` | no meio do arquivo | as do que já foi lido |

Sequência em qualquer defeito, nesta ordem:

1. Obter o registro pela tabela de R13: `create_import`; se `criado` é falso, `reopen_import`. (No defeito de meio de arquivo o registro já existe e está `PROCESSING`.)
2. `finish_import(session, import_id, status=ImportStatus.FAILED, row_count=..., accepted_count=..., rejected_count=..., rejected_report=[{"line": 0, "reason": code}])`, com as contagens da tabela.
3. Confirmar a transação (`commit`).
4. Só então levantar `ImportFileError(code)`. O registro `FAILED` tem de sobreviver à exceção: os passos 1 a 3 não podem estar dentro de uma transação que a exceção desfaz.

No defeito de meio de arquivo, as rejeições de linha acumuladas até ali são descartadas (o reenvio reprocessa do início) e os lotes já gravados permanecem (são upserts válidos). No defeito de cabeçalho e no de `IMPORT_TOO_MANY_ROWS`, nenhuma empresa, contato ou vínculo é gravado e o aplicador de decisões não é chamado. Reenviar o mesmo arquivo cai em R13 (`FAILED` → reabre o mesmo registro); o arquivo corrigido tem outro SHA-256 e é outra importação.

### R16 — Comando `import-companies`

O comando é da Fase 0 (spec 00 §5.10): `python -m app.cli import-companies --file <caminho>` abre o arquivo em modo binário e chama `import_companies(deps, stream=..., filename=<nome-base>)`. A T1 não tem módulo de linha de comando. O que a T1 garante por trás dele:

- Saída: uma linha JSON no stdout com o `ImportSummary` (`import_id`, `row_count`, `accepted_count`, `rejected_count`). Nenhum valor de célula, nenhum caminho de diretório.
- Código 0: importação concluída (com ou sem rejeições) ou arquivo já importado (R13). Código 2: arquivo inexistente (nada é gravado). Código 1: `ImportFileError` — `stderr` recebe só o `error_code`, e a importação fica registrada como `FAILED` (R15) — ou outra falha.
- Sem limite de tamanho: é o caminho para lotes acima do limite de upload da API.

### R17 — Arquivo bruto, nome e logs

- `imports.filename` guarda só o nome-base (`Path(filename).name`), nunca o diretório. `imports.sha256` guarda o hash.
- A T1 recebe um fluxo binário e cria **um** temporário (`tempfile`, permissão 0600) para o leitor, apagado em `finally`, inclusive em erro. Não copia, move nem apaga o arquivo de origem; nenhuma outra cópia existe.
- Log: só eventos com `import_id`, `kind`, contagens e duração (§10). Nunca valor de célula. Para depurar um contato use `mask()`.

### R18 — Leitura do CSV de decisões de revisão (contrato compartilhado com a T8)

O formato é o da spec 08, R20–R21: a fila de revisão exportada pela T8 com `decisao` (e opcionalmente `motivo_decisao`) preenchidas, ou qualquer CSV com as colunas obrigatórias. R1 vale para codificação, delimitador, cabeçalho e número de linha.

| Coluna | Obrigatória | O que a T1 faz |
|---|---|---|
| `company_domain_id` | sim | `strip()`; entrega o texto cru em `ReviewDecisionRow.company_domain_id` |
| `decisao` | sim | `strip()`; entrega o texto cru em `decision_raw` (vazio quando ausente) |
| `motivo_decisao` | não | `strip()`; remove **um** apóstrofo inicial (posto pela exportação contra fórmula); vazio vira `None`; entrega em `note` |
| qualquer outra | não | ignorada; não entra em `ReviewDecisionRow`, nunca é logada |

A T1 **não** valida UUID, valor da decisão, tamanho do motivo, repetição de vínculo nem existência do vínculo: tudo isso é da T8 e volta no relatório. Toda linha de dados vira uma `ReviewDecisionRow`, inclusive as de `decisao` vazia.

### R19 — Entrega ao aplicador e contabilização

1. A T1 cria (ou reaproveita, R20) o registro em `imports` com `kind=REVIEW_DECISIONS`.
2. Em **uma** transação: chama `deps.review_applier(session, rows, now=deps.clock.now())` uma única vez com todas as linhas, e grava o resultado com `finish_import`.
3. Mapeamento do `ReviewDecisionReport`:

| Campo de `imports` / `ImportSummary` | Valor |
|---|---|
| `row_count` | número de linhas de dados |
| `accepted_count` | `applied + unchanged + skipped` |
| `rejected_count` | `rejected` |
| `rejected_report` | um item `{line, reason}` por `outcome` com `result="rejected"` (o `reason` é o código `REVIEW_*` que a T8 devolveu, repassado sem alteração) |
| `status` | `COMPLETED` |

As contagens `applied`, `unchanged` e `skipped` saem no log `import.completed` (`import.review_applied`, `import.review_unchanged`, `import.review_skipped`).

4. Se o aplicador levantar exceção, a transação é desfeita, a importação não fica `COMPLETED` e a exceção propaga.

A T1 não chama provedor, não cria job nem contato, e não copia `note` para `imports`, relatório ou log.

### R20 — Reenvio e limite do CSV de revisão

- Não há atalho por SHA-256: reenviar o mesmo arquivo **reaplica** as decisões (a aplicação da T8 é idempotente e responde `unchanged`). O registro de `imports` com o mesmo `(kind, sha256)` é reaproveitado: `create_import` devolve `criado = False`, a T1 chama **sempre** `reopen_import` e regrava contagens e relatório com `finish_import`; não se cria um segundo registro e `already_imported` fica `False`.
- Como a aplicação é uma transação única, o arquivo tem no máximo `REVIEW_MAX_ROWS` (`app.domain.constants`, 50.000) linhas de dados. Acima disso, `ImportFileError` com `IMPORT_TOO_MANY_ROWS` antes de chamar o aplicador.

### Lista do RadarLead (ADR-0008)

O contrato do arquivo está em `docs/provider-contracts.md`, seção "RadarLead — exportação CSV": é o que o código do RadarLead grava hoje (`motor/exportar.py`). Itens marcados `A CONFIRMAR` lá não podem virar regra aqui por suposição. R21 a R28 só valem para `kind = COMPANIES`; o CSV de revisão não muda.

### R21 — Reconhecimento do formato pelo cabeçalho

- Depois de R1 (UTF-8 com ou sem BOM, delimitador, `strip()` e `lower()` nos nomes), o arquivo é **lista do RadarLead** se o cabeçalho contém as quatro colunas `id`, `cnpj`, `estado` e `via/origem`. Faltando qualquer uma, é **CSV genérico** e nada desta seção se aplica.
- O formato é decidido uma vez, na leitura do cabeçalho, e vale para o arquivo inteiro. Não existe parâmetro, opção de linha de comando nem `ImportKind` novo: os dois formatos entram por `import_companies` com `kind = COMPANIES`.
- O arquivo real vem em UTF-8 com BOM, separado por vírgula, com CRLF: R1 já cobre. A T1 não exige as 34 colunas nem a ordem; exige só a assinatura.
- Na lista do RadarLead, "coluna reconhecida" (para `IMPORT_DUPLICATE_COLUMN`, R15) é qualquer uma das 11 de R22 ou `id`. `import.unknown_columns` conta as colunas do cabeçalho que não estão entre as 34 do contrato (`RADARLEAD_KNOWN_COLUMNS`).
- Os nomes do CSV genérico que não coincidem (`email`, `website`, `cidade`, `razao_social`, `nome_fantasia`) **não** são lidos numa lista do RadarLead: contam como desconhecidos.
- O evento de log `import.started` leva `format` = `"radarlead"` ou `"generic"`.
- Quem decide é `reader.py` (expõe o formato junto com o iterador de lotes). `runner.py` escolhe a função de plano: `plan_batch` para o genérico; `to_generic_row` + `plan_radarlead_batch` para a lista do RadarLead. O resto do fluxo de R13, R14 e R15 (SHA-256, lotes de 1.000, supressão, transação por lote, `finish_import`) é o mesmo. `upsert_contact` recebe a `origin` que veio no plano.

### R22 — Mapeamento de colunas

Só estas 11 colunas são lidas. Nome do cabeçalho real → nome normalizado (o que o código compara) → destino:

| Coluna do RadarLead | Normalizado | Vira | Regra aplicada |
|---|---|---|---|
| `CNPJ` | `cnpj` | `companies.cnpj` | R2 (vem com máscara; `normalize_cnpj` aceita) |
| `Razão Social` | `razão social` | `companies.legal_name` | R5, R6 |
| `Nome` | `nome` | `companies.trade_name` | R5, R6. É o nome de exibição do RadarLead (ADR-0008, D6) |
| `Município` | `município` | `companies.city` | R6 |
| `UF` | `uf` | `companies.state` | R6 |
| `Site` | `site` | vínculo `WEBSITE`, `INFORMED`, `CANDIDATE` | R7 |
| `E-mail` | `e-mail` | contato `EMAIL` | R8 com as diferenças de R24 |
| `Telefone` | `telefone` | contato `PHONE` | R9 com as diferenças de R24 |
| `Telefone 2` | `telefone 2` | contato `PHONE` | R9 com as diferenças de R24 |
| `WhatsApp` | `whatsapp` | contato `PHONE`, se normalizar | R25 |
| `Estado` | `estado` | nada no banco; contagem | R26 |

- `id` só é usado na assinatura (R21). O valor da célula não é lido (R28).
- As outras 22 colunas (`Bairro`, `Porte`, `MEI?`, `Via/Origem`, `Prova`, `Tipo Tel`, `Estado WhatsApp`, `Tipo E-mail`, `CNPJ no Site?`, `Instagram`, `Facebook`, `Outras Redes`, `App Setor`, `URL App Setor`, `Unidades/Rede`, `Parceiros Endereço`, `Qtd Sócios`, `Endereço Completo`, `CEP`, `Data Abertura`, `Fonte`, `Atualizado Em`) nunca são lidas (R27).
- `to_generic_row` aplica `unprotect_cell` (R23) a cada uma das 11 células e devolve um `RadarLeadRow`: as chaves do CSV genérico (`cnpj`, `razao_social`, `nome_fantasia`, `cidade`, `uf`, `website`, `email`, `telefone`) mais `phone_2`, `whatsapp` e `lead_state`. Daí em diante a linha segue as mesmas funções do CSV genérico.
- `CNPJ no Site? = sim` **não** confirma nada: a T1 só cria `CANDIDATE` (seção 2).

### R23 — Apóstrofo de proteção contra fórmula

O RadarLead põe um apóstrofo na frente de toda célula que começa, depois de espaços, com `=`, `+`, `-`, `@`, tabulação ou retorno de carro. `unprotect_cell(raw)`:

| Entrada | Saída |
|---|---|
| `None` | `None` |
| começa com `'` e o primeiro caractere depois do apóstrofo e de espaços é `=`, `+`, `-` ou `@` | o texto sem **esse** apóstrofo |
| começa com `'` seguido de tabulação ou retorno de carro | o texto sem esse apóstrofo |
| qualquer outro caso (inclusive `'Aspas no nome`) | inalterado |

Só um apóstrofo é retirado (`''+55…` vira `'+55…`). A função é aplicada antes de qualquer outra regra e só na lista do RadarLead. A sanitização de fórmula na **saída** continua sendo da T8.

### R24 — Origem dos contatos da lista

Diferenças em relação a R8 e R9, só para a lista do RadarLead (ADR-0008, D2):

| Célula | Tipo | `origin` | Vínculo de domínio derivado |
|---|---|---|---|
| `E-mail` | `EMAIL` | `REGISTRY` | **nenhum** (a T1 não propõe `IMPORT_EMAIL` para e-mail da lista; o sinal de domínio vai por `registry_records`, spec 02, e quem cria o candidato `REGISTRY_EMAIL` é a T3) |
| `Telefone` | `PHONE` | `REGISTRY` | — |
| `Telefone 2` | `PHONE` | `REGISTRY` | — |
| `WhatsApp` | `PHONE` | `IMPORT` | — (R25) |

- Normalização, avisos (`email_invalid`, `phone_invalid`), supressão (R10) e gravação (`upsert_contact` com `company_id`, `department = UNKNOWN`, `looks_personal` e `deobfuscated` no padrão `False`) são os de R8, R9 e R10. Só muda o valor de `origin` passado em `ContactUpsert`.
- Ordem dentro da linha: `E-mail`, `Telefone`, `Telefone 2`, `WhatsApp`. Valor normalizado repetido na mesma linha gera **um** contato, com a origem da primeira célula que o trouxe (telefone igual ao WhatsApp fica `REGISTRY`).
- Célula `Telefone 2` inválida conta um aviso `phone_invalid` próprio (uma linha pode contar dois).
- Se o valor já existe para a empresa com outra origem, o repositório mantém a linha e a origem existentes (spec 00, R16 e Q21).
- E-mail em provedor gratuito também vira contato `REGISTRY`.
- No CSV genérico nada muda: a origem é `IMPORT` e o e-mail corporativo continua gerando o vínculo `IMPORT_EMAIL` (R8).

### R25 — Coluna `WhatsApp`

- Célula vazia: nada.
- `normalize_phone_br(célula)` devolve E.164: contato `PHONE` com `origin = IMPORT`.
- Devolve `None` (por exemplo, a célula é um link): nenhum contato; aviso `whatsapp_invalid` (só contagem). A T1 **não** extrai número de URL nem tenta outro formato: o formato real dessa coluna está `A CONFIRMAR` com o Pedro.
- A T1 não lê `Estado WhatsApp` e não afirma nada sobre o número ter WhatsApp (README §6.8).

### R26 — Estado do lead e lead sem CNPJ

- `classify_lead_state(célula de Estado)`, depois de `strip()` e `casefold()`: `confirmado` → `confirmed`; `indício` ou `indicio` → `hint`; `não achado` ou `nao achado` → `not_found`; qualquer outra coisa, inclusive vazio → `other`.
- O estado **não** decide nada e não é gravado: todas as linhas com CNPJ válido são importadas (ADR-0008, D5). Para cada linha **aceita**, soma 1 em `import.lead_state.<valor>` (§10).
- Lead sem CNPJ (célula `CNPJ` vazia; o `id` começa com `resgate:` ou `ext:`) é rejeitado com `IMPORT_CNPJ_MISSING`, como em R2, sem derrubar o lote (ADR-0008, D7). CNPJ malformado segue R2.

### R27 — Só as colunas de R22 saem do leitor

Na lista do RadarLead, `reader.py` projeta as 11 colunas de R22 **antes** de coletar qualquer lote (`select` no plano lazy). As outras 22 colunas nunca viram objeto Python, nunca são gravadas e nunca aparecem em log ou exceção. Coluna de R22 ausente do cabeçalho equivale a célula ausente em todas as linhas (só `cnpj` é obrigatória, e a assinatura já a garante).

### R28 — O que identifica o lead na volta

- A chave de devolução para o RadarLead é o **CNPJ** (no RadarLead, `id` é o CNPJ para todo lead que tem CNPJ). A T1 não guarda `id`.
- O arquivo exportado chama-se `<slug-do-nicho>-<UF>.csv`; esse nome-base fica em `imports.filename` (R17). A T1 não interpreta o nome. Um arquivo é uma importação: é pelo `import_id` que a exportação da T8 separa um nicho/UF do outro.
- Reexportar o mesmo nicho gera outro arquivo (outro SHA-256): é outra importação, e as empresas passam para ela (R12, D01).

## 7. Cenários de aceite (BDD)

Convenções dos steps: CNPJs dos exemplos são fictícios com dígito verificador válido (os inválidos são propositalmente errados); arquivos são criados em `tmp_path`; "é importado" abre o arquivo em modo binário e chama `run_companies_import` (ou `run_review_import`) via `run(...)`; "em nenhuma tabela nem no log" confere o texto de todas as colunas de texto/JSON das tabelas do modelo e `log_lines`; "provedor gratuito" é injetado pelo parâmetro `is_free_domain`; "aplicador de decisões" é o `FakeReviewApplier` posto em `deps.review_applier`; "o log da importação" é o evento `import.completed` em `log_lines`; "o comando … é executado" chama `app.cli.main` com `build_deps` trocado pelo `deps` do teste. `nenhuma chamada paga foi registrada` e `a empresa "…" com CNPJ "…"` são steps compartilhados de `tests/acceptance/conftest.py`; os demais ficam em `tests/acceptance/t1/`. Cada arquivo `test_<assunto>.py` usa `scenarios("t1/<assunto>.feature")`. O cenário `@pendente` roda na Fase 2 com a implementação real da T8.

### `tests/acceptance/t1/importacao_empresas.feature`

```gherkin
# language: pt
@t1
Funcionalidade: Importação de empresas por CSV
  Para enriquecer uma base existente sem duplicar nem perder o que já foi processado
  Como operador do lote
  Quero importar e reimportar arquivos CSV de empresas, com as linhas inválidas relatadas e o resto aproveitado

  @R12 @R14
  Cenário: importar e reimportar 1.000 empresas sem duplicação
    Dado um arquivo CSV "base_1000.csv" com 1000 empresas fictícias de CNPJ válido
    E o arquivo "base_1000.csv" foi importado
    E um arquivo CSV "base_1000_reordenado.csv" com as mesmas 1000 empresas em outra ordem
    Quando o arquivo "base_1000_reordenado.csv" é importado
    Então a importação termina COMPLETED com 1000 linhas aceitas e 0 rejeitadas
    E existem exatamente 1000 empresas no banco
    E nenhum CNPJ aparece em mais de uma empresa

  @R13
  Cenário: reenviar o mesmo arquivo devolve a importação anterior sem reprocessar
    Dado um arquivo CSV "base_1000.csv" com 1000 empresas fictícias de CNPJ válido
    E o arquivo "base_1000.csv" foi importado
    Quando o arquivo "base_1000.csv" é importado
    Então o resultado aponta para a mesma importação da primeira vez
    E existe exatamente 1 importação de empresas registrada
    E nenhuma empresa teve a data de atualização alterada

  @R4
  Cenário: entradas inválidas são relatadas sem derrubar o lote
    Dado um arquivo CSV "misto.csv" com as linhas:
      | cnpj               | razao_social     |
      | 11.222.333/0001-81 | Exemplo Um Ltda  |
      | 22333444000180     | Exemplo Dois SA  |
      | 33.444.555/0001-81 | Exemplo Três ME  |
      |                    | Exemplo Sem CNPJ |
      | 44555666000181     | Exemplo Quatro   |
    Quando o arquivo "misto.csv" é importado
    Então a importação termina COMPLETED com 3 linhas aceitas e 2 rejeitadas
    E o relatório de rejeições contém a linha 3 com o motivo CNPJ_CHECK_DIGIT
    E o relatório de rejeições contém a linha 5 com o motivo IMPORT_CNPJ_MISSING
    E existem exatamente 3 empresas no banco

  @R2
  Esquema do Cenário: CNPJ válido, numérico ou alfanumérico, é aceito e guardado sem máscara
    Dado um arquivo CSV "um.csv" com uma única empresa de CNPJ "<entrada>"
    Quando o arquivo "um.csv" é importado
    Então existe uma empresa com CNPJ "<guardado>" e raiz "<raiz>"

    Exemplos:
      | entrada            | guardado       | raiz     |
      | 11.222.333/0001-81 | 11222333000181 | 11222333 |
      | 11222333000181     | 11222333000181 | 11222333 |
      | 12.ABC.345/01DE-35 | 12ABC34501DE35 | 12ABC345 |
      | 12.abc.345/01de-35 | 12ABC34501DE35 | 12ABC345 |
      | A1B2C3D4000193     | A1B2C3D4000193 | A1B2C3D4 |

  @R2 @R4
  Esquema do Cenário: CNPJ inválido é rejeitado com o motivo certo
    Dado um arquivo CSV "um.csv" com uma única empresa de CNPJ "<entrada>"
    Quando o arquivo "um.csv" é importado
    Então a importação termina COMPLETED com 0 linhas aceitas e 1 rejeitadas
    E o relatório de rejeições contém a linha 2 com o motivo <motivo>
    E existem exatamente 0 empresas no banco

    Exemplos:
      | entrada            | motivo           |
      | 11222333000180     | CNPJ_CHECK_DIGIT |
      | 12ABC34501DE36     | CNPJ_CHECK_DIGIT |
      | 1222333000181      | CNPJ_FORMAT      |
      | 112223330001811    | CNPJ_FORMAT      |
      | 12ABC34501DEX5     | CNPJ_FORMAT      |
      | 11.222.333/0001_81 | CNPJ_FORMAT      |
      | 00000000000000     | CNPJ_REPEATED    |

  @R3
  Cenário: matriz e filial são empresas separadas com a mesma raiz
    Dado um arquivo CSV "grupo.csv" com as linhas:
      | cnpj           | razao_social    |
      | 11222333000181 | Exemplo Um Ltda |
      | 11222333000262 | Exemplo Um Ltda |
    Quando o arquivo "grupo.csv" é importado
    Então existem exatamente 2 empresas no banco
    E a empresa "11222333000181" tem raiz "11222333" e é matriz
    E a empresa "11222333000262" tem raiz "11222333" e não é matriz

  @R11
  Cenário: CNPJ repetido no mesmo arquivo vale só na primeira ocorrência
    Dado um arquivo CSV "repetido.csv" com as linhas:
      | cnpj               | razao_social      |
      | 11.222.333/0001-81 | Exemplo Primeira  |
      | 11222333000181     | Exemplo Repetida  |
    Quando o arquivo "repetido.csv" é importado
    Então a importação termina COMPLETED com 1 linhas aceitas e 1 rejeitadas
    E o relatório de rejeições contém a linha 3 com o motivo IMPORT_DUPLICATE_IN_FILE
    E a empresa "11222333000181" tem razão social "Exemplo Primeira"

  @R12
  Cenário: reimportação não apaga campos nem regride o estado já processado
    Dado a empresa "11222333000181" já existe com razão social "Exemplo Um Ltda", elegibilidade ELIGIBLE e estado de domínio CONFIRMED
    E um arquivo CSV "atualiza.csv" com as linhas:
      | cnpj           | razao_social | cidade  | uf |
      | 11222333000181 |              | Niterói | RJ |
    Quando o arquivo "atualiza.csv" é importado
    Então a empresa "11222333000181" tem razão social "Exemplo Um Ltda"
    E a empresa "11222333000181" tem cidade "Niterói" e UF "RJ"
    E a empresa "11222333000181" continua com elegibilidade ELIGIBLE e estado de domínio CONFIRMED

  @R7
  Cenário: site informado vira candidato de domínio de origem INFORMED, sem o prefixo www
    Dado um arquivo CSV "site.csv" com as linhas:
      | cnpj           | razao_social    | website                          |
      | 11222333000181 | Exemplo Um Ltda | https://www.empresa.example/home |
    Quando o arquivo "site.csv" é importado
    Então a empresa "11222333000181" tem um vínculo CANDIDATE de origem INFORMED com o domínio "empresa.example"
    E não existe domínio "www.empresa.example" na tabela de domínios
    E nenhum vínculo da empresa "11222333000181" está CONFIRMED

  @R8
  Cenário: e-mail corporativo importado vira contato da empresa e candidato de domínio
    Dado um arquivo CSV "email.csv" com as linhas:
      | cnpj           | razao_social    | email                    |
      | 11222333000181 | Exemplo Um Ltda | Contato@Empresa.Example  |
    Quando o arquivo "email.csv" é importado
    Então a empresa "11222333000181" tem o contato de e-mail "contato@empresa.example" de origem IMPORT
    E a empresa "11222333000181" tem um vínculo CANDIDATE de origem IMPORT_EMAIL com o domínio "empresa.example"

  @R8
  Cenário: e-mail de provedor gratuito vira contato mas não vira candidato de domínio
    Dado que "webmail-gratis.example" está na lista de provedores gratuitos
    E um arquivo CSV "gratuito.csv" com as linhas:
      | cnpj           | razao_social    | email                                |
      | 11222333000181 | Exemplo Um Ltda | exemplo.um@webmail-gratis.example    |
    Quando o arquivo "gratuito.csv" é importado
    Então a empresa "11222333000181" tem o contato de e-mail "exemplo.um@webmail-gratis.example" de origem IMPORT
    E a empresa "11222333000181" não tem nenhum vínculo de domínio

  # novo 2026-12-21 ADR-0005
  @R8
  Cenário: e-mail importado com cara de pessoa física é gravado e fica sem marcação
    Dado um arquivo CSV "pessoal.csv" com as linhas:
      | cnpj           | razao_social    | email                        |
      | 11222333000181 | Exemplo Um Ltda | Maria.Silva@Empresa.Example  |
    Quando o arquivo "pessoal.csv" é importado
    Então a empresa "11222333000181" tem o contato de e-mail "maria.silva@empresa.example" de origem IMPORT
    E o contato "maria.silva@empresa.example" da empresa "11222333000181" não está marcado como pessoa física nem como desofuscado
    E o log da importação conta 0 avisos do tipo "email_invalid"

  @R9
  Cenário: telefone importado é guardado em E.164 como contato da empresa
    Dado um arquivo CSV "fone.csv" com as linhas:
      | cnpj           | razao_social    | telefone        |
      | 11222333000181 | Exemplo Um Ltda | (21) 3000-0000  |
    Quando o arquivo "fone.csv" é importado
    Então a empresa "11222333000181" tem o contato de telefone "+552130000000" de origem IMPORT

  @R6 @R7 @R8 @R9
  Cenário: campo opcional inválido é descartado com aviso e a linha é aceita
    Dado um arquivo CSV "opcionais.csv" com as linhas:
      | cnpj           | razao_social    | uf | website           | email      | telefone |
      | 11222333000181 | Exemplo Um Ltda | XX | ftp://interno/abc | sem-arroba | 123      |
    Quando o arquivo "opcionais.csv" é importado
    Então a importação termina COMPLETED com 1 linhas aceitas e 0 rejeitadas
    E o relatório de rejeições está vazio
    E o log da importação conta 1 aviso de cada tipo: "uf_invalid", "website_invalid", "email_invalid" e "phone_invalid"
    E a empresa "11222333000181" não tem UF, contatos nem vínculos de domínio

  @R1
  Esquema do Cenário: variações de formato do arquivo são aceitas
    Dado um arquivo CSV "variacao.csv" com 3 empresas fictícias, <variacao>
    Quando o arquivo "variacao.csv" é importado
    Então a importação termina COMPLETED com 3 linhas aceitas e 0 rejeitadas

    Exemplos:
      | variacao                                        |
      | separado por ponto e vírgula                    |
      | com BOM UTF-8 no início                         |
      | só com a coluna cnpj                            |
      | com colunas em outra ordem e uma coluna extra   |
      | com cabeçalho em maiúsculas e espaços em volta  |

  # novo 2026-12-21
  @R15
  Esquema do Cenário: arquivo ilegível é recusado por inteiro, sem criar empresas, e fica registrado como FAILED
    Dado um arquivo "ruim.csv" <defeito>
    Quando o arquivo "ruim.csv" é importado
    Então a importação é recusada com o erro de arquivo <erro>
    E a importação do arquivo fica registrada como FAILED
    E o relatório de rejeições tem uma única entrada, na linha 0, com o motivo <erro>
    E existem exatamente 0 empresas no banco

    Exemplos:
      | defeito                                         | erro                           |
      | sem a coluna cnpj no cabeçalho                  | IMPORT_MISSING_REQUIRED_COLUMN |
      | vazio                                           | IMPORT_FILE_EMPTY              |
      | com bytes que não são UTF-8 válido no cabeçalho | IMPORT_ENCODING_INVALID        |
      | com a coluna cnpj repetida no cabeçalho         | IMPORT_DUPLICATE_COLUMN        |

  # novo 2026-12-21
  @R15 @R13
  Cenário: reenviar o arquivo com defeito de cabeçalho reaproveita o mesmo registro de importação
    Dado um arquivo "ruim.csv" sem a coluna cnpj no cabeçalho
    E o arquivo "ruim.csv" já foi recusado uma vez
    Quando o arquivo "ruim.csv" é importado
    Então a importação é recusada com o erro de arquivo IMPORT_MISSING_REQUIRED_COLUMN
    E a importação do arquivo fica registrada como FAILED
    E existe exatamente 1 importação de empresas registrada

  @R15
  Cenário: defeito no meio do arquivo recusa a importação e a deixa marcada como FAILED
    Dado um arquivo "quebrado.csv" com 2000 empresas fictícias e bytes que não são UTF-8 válido na linha 1500
    Quando o arquivo "quebrado.csv" é importado
    Então a importação é recusada com o erro de arquivo IMPORT_ENCODING_INVALID
    E a importação do arquivo fica registrada como FAILED
    E o relatório de rejeições tem uma única entrada, na linha 0, com o motivo IMPORT_ENCODING_INVALID
    E nenhum CNPJ aparece em mais de uma empresa

  @R15 @R13
  Cenário: reenviar o arquivo depois de uma falha reprocessa do início
    Dado um arquivo CSV "base_1000.csv" com 1000 empresas fictícias de CNPJ válido
    E a importação do arquivo "base_1000.csv" foi interrompida depois do primeiro lote
    Quando o arquivo "base_1000.csv" é importado
    Então a importação termina COMPLETED com 1000 linhas aceitas e 0 rejeitadas
    E existem exatamente 1000 empresas no banco
    E existe exatamente 1 importação de empresas registrada

  @R14
  Cenário: arquivo grande é processado em lotes
    Dado um arquivo CSV "grande.csv" com 5000 empresas fictícias de CNPJ válido
    Quando o arquivo "grande.csv" é importado
    Então a importação termina COMPLETED com 5000 linhas aceitas e 0 rejeitadas
    E nenhum lote gravado teve mais de 1000 linhas

  @R16
  Cenário: comando import-companies importa o arquivo e imprime só o resumo
    Dado um arquivo CSV "misto.csv" com 3 empresas válidas e 2 linhas de CNPJ inválido
    Quando o comando "import-companies --file misto.csv" é executado
    Então o comando termina com código 0
    E a saída contém o identificador da importação, 3 aceitas e 2 rejeitadas
    E a saída não contém nenhum valor de célula do arquivo

  @R16
  Cenário: comando import-companies com arquivo inexistente falha sem tocar o banco
    Quando o comando "import-companies --file nao_existe.csv" é executado
    Então o comando termina com código 2
    E não existe importação registrada

  # novo 2026-12-21
  @R16 @R15
  Cenário: comando import-companies com arquivo ilegível sai com erro e só o código
    Dado um arquivo "ruim.csv" sem a coluna cnpj no cabeçalho
    Quando o comando "import-companies --file ruim.csv" é executado
    Então o comando termina com código 1
    E a saída de erro contém "IMPORT_MISSING_REQUIRED_COLUMN"
    E a importação do arquivo fica registrada como FAILED
```

### `tests/acceptance/t1/privacidade_importacao.feature`

```gherkin
# language: pt
@t1 @privacidade
Funcionalidade: Privacidade na importação
  Para não guardar nem espalhar dado pessoal que veio junto com a base
  Como responsável pela operação
  Quero que CPF, linhas rejeitadas, arquivo bruto e contatos suprimidos nunca fiquem no sistema

  @R5
  Esquema do Cenário: CPF embutido no nome é removido antes de gravar
    Dado um arquivo CSV "mei.csv" com uma empresa de CNPJ "11222333000181" e razão social "<entrada>"
    Quando o arquivo "mei.csv" é importado
    Então a empresa "11222333000181" tem razão social "<guardado>"
    E a sequência "<cpf>" não aparece em nenhuma tabela nem no log

    Exemplos:
      | entrada                                 | guardado               | cpf            |
      | MARIA EXEMPLO 12345678909               | MARIA EXEMPLO          | 12345678909    |
      | MARIA EXEMPLO 123.456.789-09            | MARIA EXEMPLO          | 123.456.789-09 |
      | 123.456.789-09 MARIA EXEMPLO            | MARIA EXEMPLO          | 123.456.789-09 |
      | MARIA EXEMPLO CPF 12345678909 COMERCIO  | MARIA EXEMPLO COMERCIO | 12345678909    |
      | MARIA EXEMPLO ***.456.789-**            | MARIA EXEMPLO          | 456.789        |

  @R5
  Cenário: CPF embutido no nome fantasia também é removido
    Dado um arquivo CSV "mei.csv" com uma empresa de CNPJ "11222333000181" e nome fantasia "LOJA EXEMPLO 12345678909"
    Quando o arquivo "mei.csv" é importado
    Então a empresa "11222333000181" tem nome fantasia "LOJA EXEMPLO"
    E a sequência "12345678909" não aparece em nenhuma tabela nem no log

  @R4
  Cenário: relatório de rejeições traz linha e motivo e nenhum dado da linha
    Dado um arquivo CSV "rejeitadas.csv" com as linhas:
      | cnpj           | razao_social               | email                        | telefone      |
      | 11222333000180 | MARCADOR-NOME-REJEITADO    | marcador@rejeitado.example   | 21988887777   |
      | MARCADOR-CNPJ  | Exemplo Dois               |                              |               |
    Quando o arquivo "rejeitadas.csv" é importado
    Então a importação termina COMPLETED com 0 linhas aceitas e 2 rejeitadas
    E cada entrada do relatório de rejeições tem somente os campos "line" e "reason"
    E o relatório e o log não contêm "11222333000180", "MARCADOR-NOME-REJEITADO", "marcador@rejeitado.example", "21988887777" nem "MARCADOR-CNPJ"

  @R4 @R6 @R7 @R8 @R9
  Cenário: avisos de campo opcional viram só contagem e não copiam o valor descartado
    Dado um arquivo CSV "avisos.csv" com as linhas:
      | cnpj           | website                 | email            |
      | 11222333000181 | ftp://marcador-site/x   | marcador-email   |
    Quando o arquivo "avisos.csv" é importado
    Então o relatório de rejeições está vazio
    E o log da importação conta 1 aviso de cada tipo: "website_invalid" e "email_invalid"
    E o relatório e o log não contêm "marcador-site" nem "marcador-email"

  @R17
  Cenário: o arquivo bruto não é guardado
    Dado um arquivo CSV "/tmp/pasta-do-operador/base.csv" com 3 empresas fictícias de CNPJ válido
    Quando o arquivo "/tmp/pasta-do-operador/base.csv" é importado
    Então a importação registra o nome "base.csv" e o SHA-256 do arquivo
    E o registro da importação não contém "pasta-do-operador"
    E nenhum arquivo criado pela importação resta depois dela

  @R17
  Cenário: e-mail e telefone importados não aparecem em claro no log
    Dado um arquivo CSV "contatos.csv" com as linhas:
      | cnpj           | email                    | telefone       |
      | 11222333000181 | contato@empresa.example  | (21) 3000-0000 |
    Quando o arquivo "contatos.csv" é importado
    Então o log não contém "contato@empresa.example", "30000000" nem "3000-0000"

  @R10
  Cenário: contato suprimido não entra pela importação
    Dado o e-mail "contato@empresa.example" está na lista de supressão
    E o telefone "+552130000000" está na lista de supressão
    E um arquivo CSV "suprimidos.csv" com as linhas:
      | cnpj           | razao_social    | email                    | telefone       |
      | 11222333000181 | Exemplo Um Ltda | Contato@Empresa.Example  | (21) 3000-0000 |
    Quando o arquivo "suprimidos.csv" é importado
    Então a importação termina COMPLETED com 1 linhas aceitas e 0 rejeitadas
    E a empresa "11222333000181" não tem nenhum contato
    E a empresa "11222333000181" não tem nenhum vínculo de domínio
    E o log da importação conta 2 contatos suprimidos
    E o relatório de rejeições está vazio

  @R10
  Cenário: suprimir depois de importar impede a reentrada na reimportação
    Dado um arquivo CSV "base.csv" com as linhas:
      | cnpj           | razao_social    | email                    |
      | 11222333000181 | Exemplo Um Ltda | contato@empresa.example  |
    E o arquivo "base.csv" foi importado
    E o e-mail "contato@empresa.example" foi suprimido e o contato armazenado foi excluído
    E um arquivo CSV "base_v2.csv" com as mesmas linhas de "base.csv" em outra ordem de colunas
    Quando o arquivo "base_v2.csv" é importado
    Então a empresa "11222333000181" não tem nenhum contato
```

### `tests/acceptance/t1/decisoes_revisao.feature`

```gherkin
# language: pt
@t1
Funcionalidade: Leitura do CSV de decisões de revisão manual
  Para fechar a fila de revisão sem endpoints próprios
  Como revisor
  Quero reenviar o CSV da fila com a decisão preenchida e ter cada linha entregue a quem aplica a decisão

  # A T1 lê o arquivo e registra a importação; validar e aplicar cada decisão é da T8
  # (apply_review_decisions). Nestes cenários o aplicador é o FakeReviewApplier da Fase 0, que guarda as
  # linhas recebidas e devolve o relatório configurado.

  @R18
  Cenário: cada linha de dados vira uma linha de decisão com número de linha e textos crus
    Dado um CSV de revisão "decisoes.csv" com as linhas:
      | company_domain_id                    | decisao   | motivo_decisao        |
      | 00000000-0000-4000-8000-000000000001 | CONFIRMAR | site confere          |
      | 00000000-0000-4000-8000-000000000002 | rejeitar  |                       |
      | 00000000-0000-4000-8000-000000000003 |           |                       |
    Quando o CSV de revisão "decisoes.csv" é importado
    Então o aplicador de decisões recebeu exatamente as linhas:
      | linha | company_domain_id                    | decisao   | motivo       |
      | 2     | 00000000-0000-4000-8000-000000000001 | CONFIRMAR | site confere |
      | 3     | 00000000-0000-4000-8000-000000000002 | rejeitar  |              |
      | 4     | 00000000-0000-4000-8000-000000000003 |           |              |

  @R18
  Cenário: a T1 não julga o conteúdo das células
    Dado um CSV de revisão "decisoes.csv" com as linhas:
      | company_domain_id | decisao |
      | nao-e-uuid        | TALVEZ  |
    Quando o CSV de revisão "decisoes.csv" é importado
    Então o aplicador de decisões recebeu exatamente as linhas:
      | linha | company_domain_id | decisao | motivo |
      | 2     | nao-e-uuid        | TALVEZ  |        |

  @R18
  Esquema do Cenário: a fila exportada e preenchida é lida em qualquer variação de formato
    Dado a fila de revisão exportada com 19 colunas e 2 vínculos, com "decisao" preenchida, <variacao>
    Quando o CSV de revisão é importado
    Então o aplicador de decisões recebeu 2 linhas
    E nenhuma linha recebida traz conteúdo das colunas de contexto

    Exemplos:
      | variacao                                 |
      | separada por vírgula                     |
      | separada por ponto e vírgula             |
      | com BOM UTF-8 e quebras de linha CRLF    |
      | com as colunas reordenadas pela planilha |
      | com o cabeçalho em maiúsculas            |

  @R18
  Cenário: apóstrofo de proteção contra fórmula é retirado do motivo
    Dado um CSV de revisão "decisoes.csv" com as linhas:
      | company_domain_id                    | decisao   | motivo_decisao   |
      | 00000000-0000-4000-8000-000000000001 | CONFIRMAR | '=confere        |
    Quando o CSV de revisão "decisoes.csv" é importado
    Então o aplicador de decisões recebeu a linha 2 com o motivo "=confere"

  @R19
  Cenário: o relatório do aplicador vira a contagem e o relatório da importação
    Dado um CSV de revisão "decisoes.csv" com 4 linhas de decisão
    E o aplicador de decisões responde: linha 2 aplicada, linha 3 sem alteração, linha 4 ignorada, linha 5 rejeitada por "REVIEW_INVALID_DECISION"
    Quando o CSV de revisão "decisoes.csv" é importado
    Então a importação de revisão termina COMPLETED com 3 linhas aceitas e 1 rejeitadas
    E o relatório de rejeições contém a linha 5 com o motivo REVIEW_INVALID_DECISION
    E o log da importação informa 1 aplicada, 1 sem alteração e 1 ignorada

  # novo 2026-12-21
  @R15 @R18
  Esquema do Cenário: CSV de revisão sem coluna obrigatória é recusado sem chamar o aplicador
    Dado um CSV de revisão "incompleto.csv" sem a coluna "<coluna>"
    Quando o CSV de revisão "incompleto.csv" é importado
    Então a importação é recusada com o erro de arquivo IMPORT_MISSING_REQUIRED_COLUMN
    E o aplicador de decisões não foi chamado
    E a importação do arquivo fica registrada como FAILED
    E o relatório de rejeições tem uma única entrada, na linha 0, com o motivo IMPORT_MISSING_REQUIRED_COLUMN

    Exemplos:
      | coluna            |
      | company_domain_id |
      | decisao           |

  # novo 2026-12-21
  @R20 @R15
  Cenário: CSV de revisão acima do limite de linhas é recusado sem chamar o aplicador
    Dado um CSV de revisão "enorme.csv" com 50001 linhas de decisão
    Quando o CSV de revisão "enorme.csv" é importado
    Então a importação é recusada com o erro de arquivo IMPORT_TOO_MANY_ROWS
    E o aplicador de decisões não foi chamado
    E a importação do arquivo fica registrada como FAILED
    E o relatório de rejeições tem uma única entrada, na linha 0, com o motivo IMPORT_TOO_MANY_ROWS

  @R20
  Cenário: reenviar o mesmo CSV de revisão reaplica as decisões no mesmo registro de importação
    Dado um CSV de revisão "decisoes.csv" com 2 linhas de decisão
    E o CSV de revisão "decisoes.csv" foi importado
    Quando o CSV de revisão "decisoes.csv" é importado
    Então o aplicador de decisões foi chamado 2 vezes
    E existe exatamente 1 importação de decisões de revisão registrada

  @R19
  Cenário: falha do aplicador não deixa importação concluída
    Dado um CSV de revisão "decisoes.csv" com 2 linhas de decisão
    E o aplicador de decisões falha com erro de banco
    Quando o CSV de revisão "decisoes.csv" é importado
    Então o erro é propagado
    E nenhuma importação de decisões de revisão fica COMPLETED

  @R17 @R19 @privacidade
  Cenário: motivo da decisão não vai para o relatório nem para o log
    Dado um CSV de revisão "decisoes.csv" com as linhas:
      | company_domain_id                    | decisao   | motivo_decisao           |
      | 00000000-0000-4000-8000-000000000001 | CONFIRMAR | MARCADOR-MOTIVO-REVISOR  |
    Quando o CSV de revisão "decisoes.csv" é importado
    Então o relatório da importação e o log não contêm "MARCADOR-MOTIVO-REVISOR"

  @R19 @seguranca @custo
  Cenário: importar decisões não dispara chamada paga
    Dado um CSV de revisão "decisoes.csv" com 2 linhas de decisão
    Quando o CSV de revisão "decisoes.csv" é importado
    Então nenhuma chamada paga foi registrada

  @R19 @pendente @lento
  Cenário: de ponta a ponta, CONFIRMAR no arquivo confirma o vínculo em revisão
    Dado a empresa "Exemplo Um Ltda" com CNPJ "11222333000181"
    E um vínculo da empresa com o domínio "exemplo-um.example" em REVIEW_REQUIRED
    E um CSV de revisão com a decisão "CONFIRMAR" para esse vínculo
    Quando o CSV de revisão é importado com o aplicador real da T8
    Então o vínculo fica CONFIRMED
    E o estado de domínio da empresa "11222333000181" é CONFIRMED
```

### `tests/acceptance/t1/importacao_radarlead.feature` (ADR-0008)

Arquivo **novo**, criado em 2026-12-22 com a aprovação desta spec; os 18 cenários abaixo estão aprovados. Convenções dos steps novos: "um arquivo do RadarLead … com os leads:" gera o arquivo em `tmp_path` com o cabeçalho real de 34 colunas na ordem do contrato, BOM UTF-8, vírgula e CRLF; coluna de R22 não citada na tabela fica vazia; `id` não citado recebe o CNPJ da linha sem máscara (ou fica como citado); `Estado` não citado vale `confirmado`; `Via/Origem` não citado vale `principal (porta1_receita)`; **toda coluna nunca lida** é preenchida com o marcador `NAO-LER`. "dado lido do arquivo" é qualquer lote entregue por `reader.py`, observado por um espião. Os demais steps são os de `importacao_empresas.feature`.

```gherkin
# language: pt
@t1
Funcionalidade: Importação da lista exportada pelo RadarLead
  Para validar os contatos das empresas que o RadarLead descobriu
  Como operador do lote
  Quero importar o CSV de "radarlead exportar" como ele é, sem editar o arquivo

  # novo 2026-12-21 ADR-0008
  @R21 @R22
  Cenário: a exportação do RadarLead é reconhecida pelo cabeçalho e vira empresas
    Dado um arquivo do RadarLead "barbearias-SC.csv" com os leads:
      | CNPJ               | Razão Social           | Nome            | Município     | UF |
      | 11.222.333/0001-81 | Exemplo Um Ltda        | Barbearia Um    | Florianópolis | SC |
      | 22.333.444/0001-81 | Exemplo Dois Comercio  | Barbearia Dois  | Joinville     | SC |
    Quando o arquivo "barbearias-SC.csv" é importado
    Então a importação termina COMPLETED com 2 linhas aceitas e 0 rejeitadas
    E a empresa "11222333000181" tem razão social "Exemplo Um Ltda" e nome fantasia "Barbearia Um"
    E a empresa "11222333000181" tem cidade "Florianópolis" e UF "SC"
    E a importação registra o nome "barbearias-SC.csv" e o SHA-256 do arquivo
    E o log da importação informa o formato "radarlead"

  # novo 2026-12-21 ADR-0008
  @R21
  Esquema do Cenário: sem a assinatura completa o arquivo é tratado como CSV genérico
    Dado um arquivo CSV "quase.csv" com o cabeçalho do RadarLead sem a coluna "<coluna>" e 1 lead com e-mail "contato@empresa.example"
    Quando o arquivo "quase.csv" é importado
    Então o log da importação informa o formato "generic"
    E a empresa do arquivo não tem nenhum contato

    Exemplos:
      | coluna     |
      | id         |
      | Estado     |
      | Via/Origem |

  # novo 2026-12-21 ADR-0008
  @R24
  Cenário: e-mail e telefones da lista viram contatos de origem REGISTRY
    Dado um arquivo do RadarLead "lista.csv" com os leads:
      | CNPJ               | E-mail                  | Telefone        | Telefone 2      |
      | 11.222.333/0001-81 | contato@empresa.example | (48) 99999-0001 | (48) 3000-0002  |
    Quando o arquivo "lista.csv" é importado
    Então a empresa "11222333000181" tem exatamente 3 contatos
    E a empresa "11222333000181" tem o contato de e-mail "contato@empresa.example" de origem REGISTRY
    E a empresa "11222333000181" tem o contato de telefone "+5548999990001" de origem REGISTRY
    E a empresa "11222333000181" tem o contato de telefone "+554830000002" de origem REGISTRY

  # novo 2026-12-21 ADR-0008
  @R24
  Cenário: e-mail da lista não gera vínculo de domínio na importação
    Dado um arquivo do RadarLead "lista.csv" com os leads:
      | CNPJ               | E-mail                  |
      | 11.222.333/0001-81 | contato@empresa.example |
    Quando o arquivo "lista.csv" é importado
    Então a empresa "11222333000181" tem o contato de e-mail "contato@empresa.example" de origem REGISTRY
    E a empresa "11222333000181" não tem nenhum vínculo de domínio

  # novo 2026-12-21 ADR-0008
  @R22 @R7
  Cenário: site da lista vira candidato INFORMED e "CNPJ no Site?" não confirma nada
    Dado um arquivo do RadarLead "lista.csv" com os leads:
      | CNPJ               | Site                         | CNPJ no Site? |
      | 11.222.333/0001-81 | https://www.empresa.example/ | sim           |
    Quando o arquivo "lista.csv" é importado
    Então a empresa "11222333000181" tem um vínculo CANDIDATE de origem INFORMED com o domínio "empresa.example"
    E nenhum vínculo da empresa "11222333000181" está CONFIRMED

  # novo 2026-12-21 ADR-0008
  @R25
  Cenário: WhatsApp em número vira contato de telefone de origem IMPORT
    Dado um arquivo do RadarLead "lista.csv" com os leads:
      | CNPJ               | WhatsApp          |
      | 11.222.333/0001-81 | '+55 48 99999-0003 |
    Quando o arquivo "lista.csv" é importado
    Então a empresa "11222333000181" tem o contato de telefone "+5548999990003" de origem IMPORT

  # novo 2026-12-21 ADR-0008
  @R25
  Cenário: WhatsApp que não é número é descartado com aviso, sem extrair nada do link
    Dado um arquivo do RadarLead "lista.csv" com os leads:
      | CNPJ               | WhatsApp                      |
      | 11.222.333/0001-81 | https://wa.me/5548999990003   |
    Quando o arquivo "lista.csv" é importado
    Então a importação termina COMPLETED com 1 linhas aceitas e 0 rejeitadas
    E a empresa "11222333000181" não tem nenhum contato
    E o log da importação conta 1 avisos do tipo "whatsapp_invalid"

  # novo 2026-12-21 ADR-0008
  @R24
  Cenário: o mesmo número em Telefone e WhatsApp vira um contato só, de origem REGISTRY
    Dado um arquivo do RadarLead "lista.csv" com os leads:
      | CNPJ               | Telefone        | WhatsApp      |
      | 11.222.333/0001-81 | (48) 99999-0001 | 48999990001   |
    Quando o arquivo "lista.csv" é importado
    Então a empresa "11222333000181" tem exatamente 1 contatos
    E a empresa "11222333000181" tem o contato de telefone "+5548999990001" de origem REGISTRY

  # novo 2026-12-21 ADR-0008
  @R23
  Cenário: o apóstrofo de proteção contra fórmula é retirado antes de ler a célula
    Dado um arquivo do RadarLead "lista.csv" com os leads:
      | CNPJ               | Razão Social       | Nome            |
      | 11.222.333/0001-81 | '=Exemplo Um Ltda  | 'Aspas Barbearia |
    Quando o arquivo "lista.csv" é importado
    Então a empresa "11222333000181" tem razão social "=Exemplo Um Ltda" e nome fantasia "'Aspas Barbearia"

  # novo 2026-12-21 ADR-0008
  @R26
  Cenário: lead sem CNPJ é rejeitado sem derrubar o lote
    Dado um arquivo do RadarLead "lista.csv" com os leads:
      | id                | CNPJ               | Nome           |
      |                   | 11.222.333/0001-81 | Barbearia Um   |
      | ext:osm:123456    |                    | Barbearia Rua  |
      | resgate:osm:789   |                    | Barbearia Vila |
    Quando o arquivo "lista.csv" é importado
    Então a importação termina COMPLETED com 1 linhas aceitas e 2 rejeitadas
    E o relatório de rejeições contém a linha 3 com o motivo IMPORT_CNPJ_MISSING
    E o relatório de rejeições contém a linha 4 com o motivo IMPORT_CNPJ_MISSING
    E existem exatamente 1 empresas no banco

  # novo 2026-12-21 ADR-0008
  @R26
  Cenário: leads de qualquer estado são importados e o estado é só contado
    Dado um arquivo do RadarLead "lista.csv" com os leads:
      | CNPJ               | Estado      |
      | 11.222.333/0001-81 | confirmado  |
      | 22.333.444/0001-81 | indício     |
      | 33.444.555/0001-81 | não achado  |
      | 44.555.666/0001-81 | Outro Valor |
    Quando o arquivo "lista.csv" é importado
    Então a importação termina COMPLETED com 4 linhas aceitas e 0 rejeitadas
    E existem exatamente 4 empresas no banco
    E o log da importação conta os estados de lead: 1 "confirmed", 1 "hint", 1 "not_found" e 1 "other"

  # novo 2026-12-21 ADR-0008
  @R27 @privacidade
  Cenário: colunas que não são usadas nunca saem do arquivo
    Dado um arquivo do RadarLead "lista.csv" com 3 leads fictícios de CNPJ válido
    Quando o arquivo "lista.csv" é importado
    Então nenhum dado lido do arquivo contém o marcador "NAO-LER"
    E o marcador "NAO-LER" não aparece em nenhuma tabela nem no log

  # novo 2026-12-21 ADR-0008
  @R24 @R10 @privacidade
  Cenário: contato suprimido não entra pela lista do RadarLead
    Dado o e-mail "contato@empresa.example" está na lista de supressão
    E o telefone "+5548999990001" está na lista de supressão
    E um arquivo do RadarLead "lista.csv" com os leads:
      | CNPJ               | E-mail                  | Telefone        | Telefone 2     |
      | 11.222.333/0001-81 | contato@empresa.example | (48) 99999-0001 | (48) 3000-0002 |
    Quando o arquivo "lista.csv" é importado
    Então a empresa "11222333000181" tem exatamente 1 contatos
    E a empresa "11222333000181" tem o contato de telefone "+554830000002" de origem REGISTRY
    E o log da importação conta 2 contatos suprimidos

  # novo 2026-12-21 ADR-0008
  @R24 @R17 @privacidade
  Cenário: e-mail e telefone da lista não aparecem em claro no log
    Dado um arquivo do RadarLead "lista.csv" com os leads:
      | CNPJ               | E-mail                  | Telefone        |
      | 11.222.333/0001-81 | contato@empresa.example | (48) 99999-0001 |
    Quando o arquivo "lista.csv" é importado
    Então o log não contém "contato@empresa.example", "999990001" nem "99999-0001"

  # novo 2026-12-21 ADR-0008
  @R28 @R12
  Cenário: reexportar o mesmo nicho atualiza as empresas sem duplicar
    Dado um arquivo do RadarLead "barbearias-SC.csv" com 100 leads fictícios de CNPJ válido
    E o arquivo "barbearias-SC.csv" foi importado
    E um arquivo do RadarLead "barbearias-SC-v2.csv" com os mesmos 100 leads e mais 10 leads novos
    Quando o arquivo "barbearias-SC-v2.csv" é importado
    Então a importação termina COMPLETED com 110 linhas aceitas e 0 rejeitadas
    E existem exatamente 110 empresas no banco
    E existem exatamente 2 importações de empresas registradas
    E as 110 empresas pertencem à importação de "barbearias-SC-v2.csv"

  # novo 2026-12-21 ADR-0008
  @R21 @R8
  Cenário: o CSV genérico continua gravando origem IMPORT e o vínculo IMPORT_EMAIL
    Dado um arquivo CSV "generico.csv" com as linhas:
      | cnpj           | razao_social    | email                   |
      | 11222333000181 | Exemplo Um Ltda | contato@empresa.example |
    Quando o arquivo "generico.csv" é importado
    Então o log da importação informa o formato "generic"
    E a empresa "11222333000181" tem o contato de e-mail "contato@empresa.example" de origem IMPORT
    E a empresa "11222333000181" tem um vínculo CANDIDATE de origem IMPORT_EMAIL com o domínio "empresa.example"

  # novo 2026-12-21 ADR-0008
  @R21 @R15
  Cenário: o arquivo JSON do RadarLead não é aceito
    Dado um arquivo "barbearias-SC.json" com um documento JSON de leads
    Quando o arquivo "barbearias-SC.json" é importado
    Então a importação é recusada com o erro de arquivo IMPORT_MISSING_REQUIRED_COLUMN
    E existem exatamente 0 empresas no banco

  # novo 2026-12-21 ADR-0008
  @R16 @R21
  Cenário: o comando import-companies importa a lista do RadarLead sem opção extra
    Dado um arquivo do RadarLead "barbearias-SC.csv" com 3 leads fictícios de CNPJ válido
    Quando o comando "import-companies --file barbearias-SC.csv" é executado
    Então o comando termina com código 0
    E a saída contém o identificador da importação, 3 aceitas e 0 rejeitadas
    E a saída não contém nenhum valor de célula do arquivo
```

Rodada ADR-0008 (2026-12-21), **aprovada pelo dono em 2026-12-22**: os 18 cenários acima (arquivo novo). Nenhum cenário existente foi alterado ou removido: os de `importacao_empresas.feature`, `privacidade_importacao.feature` e `decisoes_revisao.feature` continuam valendo para o CSV genérico. Steps novos da T1: `um arquivo do RadarLead "…" com os leads:`, `um arquivo do RadarLead "…" com N leads fictícios de CNPJ válido`, `um arquivo CSV "…" com o cabeçalho do RadarLead sem a coluna "…" e 1 lead com e-mail "…"`, `o log da importação informa o formato "…"`, `o log da importação conta os estados de lead: …`, `nenhum dado lido do arquivo contém o marcador "…"`, `a empresa "…" tem razão social "…" e nome fantasia "…"`, `a empresa "…" tem exatamente N contatos`, `as N empresas pertencem à importação de "…"`, `existem exatamente N importações de empresas registradas`.

Critérios do README §17 cobertos: "Importar e reimportar 1.000 empresas sem duplicação" (R12, R13); "Processar entradas inválidas sem derrubar o lote" (R4, R15); a parte de importação de "Não exportar contatos … suprimidos" (R10). README §15: "CNPJ numérico e alfanumérico, válido e inválido; normalização de nomes" e "Supressão impedindo reimportação".

Cenário **novo, a aprovar** (acrescentado no alinhamento): "comando import-companies com arquivo ilegível sai com erro e só o código" (R16 passou a seguir os códigos de saída da spec 00). Cenários **alterados** no alinhamento: motivos de rejeição e de erro de arquivo (nomes da spec 00), domínio sem `www.` (D10), avisos e contagens no log em vez de no relatório (D12).

Rodada de 2026-12-21 (ADR-0004, V04), marcados com `# novo 2026-12-21` e **a aprovar**: um cenário **novo** ("reenviar o arquivo com defeito de cabeçalho reaproveita o mesmo registro de importação") e quatro **alterados** para exigir o registro `FAILED` com a entrada de linha 0 ("arquivo ilegível é recusado por inteiro…", "comando import-companies com arquivo ilegível…", "CSV de revisão sem coluna obrigatória…", "CSV de revisão acima do limite de linhas…"). O step "a importação do arquivo fica registrada como FAILED" vale para os dois tipos de importação (procura o registro pelo SHA-256 do arquivo do cenário).

Rodada ADR-0005 (2026-12-21), marcado com `# novo 2026-12-21 ADR-0005` e **a aprovar**: um cenário **novo** em `importacao_empresas.feature`, "e-mail importado com cara de pessoa física é gravado e fica sem marcação" (R8). Dois steps novos, da T1: `o contato "…" da empresa "…" não está marcado como pessoa física nem como desofuscado` (lê `contacts.looks_personal` e `contacts.deobfuscated`) e `o log da importação conta 0 avisos do tipo "…"`. Nenhum cenário existente foi removido: a T1 nunca teve regra de descarte por pessoa física. Teste unitário correspondente em `test_companies.py`: linha com `email="maria.silva@empresa.example"` gera `ContactUpsert` com `origin=IMPORT`, `looks_personal=False` e `deobfuscated=False`.

## 8. Testes unitários obrigatórios (TDD)

Sem banco: só funções puras (`text.py`, `companies.py`, `report.py`, `review_decisions.py`, `reader.py`). O que grava (`runner.py`) é coberto pelos cenários da seção 7. A T1 **não** testa `normalize_cnpj`, `normalize_email`, `normalize_phone_br`, `normalize_fqdn` nem `strip_cpf`: são da Fase 0 (`tests/unit/f0/`).

`tests/unit/t1/test_text.py`

- `clean_text`: `"  Exemplo \t Um\nLtda "` → `"Exemplo Um Ltda"`; só espaços → `None`; 300 caracteres → 255 e `True`; forma NFD → NFC; `"MARIA EXEMPLO -"` → `"MARIA EXEMPLO"` (separador solto na ponta).
- `normalize_uf`: `"rj"` → `"RJ"`; `"XX"`, `"R"`, `"RJJ"` → `None`.

`tests/unit/t1/test_reader.py`

- Delimitador `,` e `;`; BOM; CRLF; cabeçalho com caixa e espaços; coluna extra; ordem trocada; linha curta e linha longa; CNPJ com zero à esquerda continua texto; campo entre aspas com delimitador dentro; lotes de no máximo 1000; numeração de linha começa em 2.
- Cada defeito de R15 → `ImportFileError` com o código da tabela; `str(erro)` é só o código e não contém conteúdo do arquivo (teste com marcador na linha defeituosa).

`tests/unit/t1/test_companies.py` (`plan_batch` e `drop_suppressed`)

| Entrada | Saída |
|---|---|
| linha só com `cnpj="11.222.333/0001-81"` | uma empresa `11222333000181`, sem contato, sem vínculo |
| `cnpj` ausente, `""`, `"   "` | rejeição `IMPORT_CNPJ_MISSING` |
| `"11222333000180"` | rejeição `CNPJ_CHECK_DIGIT` |
| `"1222333000181"`, `"12ABC34501DEX5"` | rejeição `CNPJ_FORMAT` |
| `"00000000000000"` | rejeição `CNPJ_REPEATED` |
| duas linhas com o mesmo CNPJ em máscaras diferentes | segunda rejeitada com `IMPORT_DUPLICATE_IN_FILE`; `seen_cnpjs` atravessa lotes |
| `razao_social="MARIA EXEMPLO CPF 12345678909 COMERCIO"` | `legal_name="MARIA EXEMPLO COMERCIO"`, `cpf_removed=1` |
| `website="https://www.empresa.example/home"` | proposta `fqdn="empresa.example"`, `WEBSITE`, `INFORMED` |
| `website="ftp://interno/abc"`, `"localhost"`, `"http://192.0.2.10"` | sem proposta; aviso `website_invalid` |
| `email="Contato@Empresa.Example"` | contato `contato@empresa.example`; proposta `empresa.example`, `EMAIL`, `IMPORT_EMAIL` |
| e-mail em domínio para o qual `is_free_domain` devolve `True` | contato; nenhuma proposta |
| `email="sem-arroba"` | sem contato; aviso `email_invalid` |
| `telefone="(21) 3000-0000"` / `"123"` | contato `+552130000000` / aviso `phone_invalid` |
| `uf="XX"` | `state=None`; aviso `uf_invalid` |
| site e e-mail no mesmo domínio | duas propostas (`WEBSITE` e `EMAIL`) para o mesmo `fqdn` |
| `drop_suppressed(plano, {(EMAIL, "contato@empresa.example")})` | contato removido, proposta `IMPORT_EMAIL` derivada removida, proposta `INFORMED` mantida, `contacts_suppressed=1` |

`tests/unit/t1/test_radarlead.py` (ADR-0008; funções puras de `radarlead.py` e `plan_radarlead_batch`)

- `is_radarlead_header`: as 34 colunas reais normalizadas → `True`; só as quatro da assinatura → `True`; sem `id`, sem `estado` ou sem `via/origem` → `False`; cabeçalho do CSV genérico (`cnpj`, `razao_social`, `email`) → `False`.
- `RADARLEAD_KNOWN_COLUMNS` tem 34 itens e é igual ao cabeçalho da fixture `radarlead/cabecalho_real.csv` depois de `strip()` e `lower()`; `RADARLEAD_USED_COLUMNS` tem 11 itens e está contido nele.

| `unprotect_cell(entrada)` | Saída |
|---|---|
| `None` | `None` |
| `"'+55 48 99999-0003"` | `"+55 48 99999-0003"` |
| `"'=SOMA(A1)"`, `"'-x"`, `"'@x"` | `"=SOMA(A1)"`, `"-x"`, `"@x"` |
| `"'  =x"` (espaços depois do apóstrofo) | `"  =x"` |
| `"''+55"` | `"'+55"` |
| `"'Aspas Barbearia"`, `"Barbearia"`, `""`, `"'"` | inalterado |

| `classify_lead_state(entrada)` | Saída |
|---|---|
| `"confirmado"`, `" Confirmado "` | `"confirmed"` |
| `"indício"`, `"indicio"`, `"INDÍCIO"` | `"hint"` |
| `"não achado"`, `"nao achado"` | `"not_found"` |
| `None`, `""`, `"Outro Valor"` | `"other"` |

| `to_generic_row` / `plan_radarlead_batch` — entrada (células por nome normalizado) | Saída |
|---|---|
| `cnpj="11.222.333/0001-81"`, `razão social="Exemplo Um Ltda"`, `nome="Barbearia Um"`, `município="Florianópolis"`, `uf="sc"` | empresa `11222333000181`, `legal_name="Exemplo Um Ltda"`, `trade_name="Barbearia Um"`, `city="Florianópolis"`, `state="SC"` |
| `e-mail="contato@empresa.example"` | contato `(EMAIL, "contato@empresa.example", REGISTRY)`; **nenhuma** proposta de vínculo |
| `telefone="(48) 99999-0001"`, `telefone 2="(48) 3000-0002"` | contatos `(PHONE, "+5548999990001", REGISTRY)` e `(PHONE, "+554830000002", REGISTRY)` |
| `whatsapp="'+55 48 99999-0003"` | contato `(PHONE, "+5548999990003", IMPORT)` |
| `whatsapp="https://wa.me/5548999990003"` | sem contato; aviso `whatsapp_invalid` |
| `telefone="(48) 99999-0001"`, `whatsapp="48999990001"` | um contato só, `REGISTRY` |
| `telefone="123"`, `telefone 2="456"` | sem contato; `phone_invalid = 2` |
| `site="https://www.empresa.example/"` | proposta `fqdn="empresa.example"`, `WEBSITE`, `INFORMED` |
| `cnpj=""` (com qualquer outra célula preenchida) | rejeição `IMPORT_CNPJ_MISSING` |
| `estado="indício"` em linha aceita | `lead_states["hint"] == 1`; em linha rejeitada, não conta |
| `razão social="MARIA EXEMPLO 12345678909"` | `legal_name="MARIA EXEMPLO"`, `cpf_removed=1` (R5 vale também aqui) |
| linha com as chaves do CSV genérico (`email`, `website`) e sem as do RadarLead | sem contato, sem vínculo |

- `plan_batch` (CSV genérico) continua devolvendo todos os contatos com origem `IMPORT` e a proposta `IMPORT_EMAIL` (teste de regressão com a mesma linha de e-mail).

`tests/unit/t1/test_reader.py` (acréscimos do ADR-0008)

- Arquivo com o cabeçalho real de 34 colunas, BOM e CRLF: formato `radarlead`; cada linha entregue tem só as 11 chaves de R22 (as que existirem no cabeçalho) e nenhuma célula das outras 22 colunas (teste com o marcador `NAO-LER`).
- Cabeçalho do RadarLead com `E-mail` repetido → `IMPORT_DUPLICATE_COLUMN`; com `Bairro` repetido (coluna não lida) → aceito.
- Coluna extra fora das 34 → conta 1 em `unknown_columns`; as 22 conhecidas e não lidas contam 0.

`tests/unit/t1/test_report.py`

- Entradas só com as chaves `line` e `reason`; acumula no máximo 10.000 e continua contando `rejected_count`; contagens de aviso por código; serialização não contém nenhum valor passado como célula (teste com marcadores); `file_error("IMPORT_ENCODING_INVALID")` produz exatamente `[{"line": 0, "reason": "IMPORT_ENCODING_INVALID"}]`.

`tests/unit/t1/test_review_decisions.py`

- Tabela de R18: espaços aparados; `decisao` ausente vira `""`; motivo `"'=x"` → `"=x"`; `"''x"` → `"'x"` (só um apóstrofo); motivo vazio → `None`; `company_domain_id` e `decisao` nunca perdem apóstrofo.
- Mapeamento de R19 a partir de `ReviewDecisionReport` montado à mão (todas as combinações de `result`): `accepted_count`, `rejected_count`, lista `{line, reason}`.
- R20: 50.000 linhas passam, 50.001 levantam `IMPORT_TOO_MANY_ROWS`.

Testes com banco (em `tests/acceptance/t1/`, pytest comum, síncronos com `run`): tabela de R13 (três linhas) e sha256 em blocos igual ao `hashlib` do arquivo inteiro; `filename` com diretório grava só o nome-base; o temporário é apagado em sucesso, em `ImportFileError` e em exceção de banco; defeito de cabeçalho grava `FAILED` com contagens zero e a linha continua no banco depois de a exceção subir (R15, passos 1 a 4); contato recusado por `upsert_contact` (`None`) não gera vínculo `IMPORT_EMAIL`; verificador de supressão levantando erro propaga e nada do lote é gravado; uma chamada de `filter_suppressed` por lote; vínculo já `CONFIRMED` para o mesmo domínio/kind não volta a `CANDIDATE`; aplicador chamado uma única vez com todas as linhas.

## 9. Fixtures

Em `tests/fixtures/t1/` (todos fictícios, domínios `.example`):

- `empresas_minimo.csv` (só coluna `cnpj`), `empresas_completo.csv` (exemplo do README §6.1 com CNPJ de teste), `empresas_ponto_virgula.csv`, `empresas_bom.csv`, `empresas_invalidas.csv`, `empresas_latin1.csv` (bytes inválidos em UTF-8), `sem_coluna_cnpj.csv`, `vazio.csv`.
- `revisao_minimo.csv` (`company_domain_id,decisao,motivo_decisao`) e `revisao_fila_19_colunas.csv` (cabeçalho da fila da spec 08 R20, com colunas de contexto preenchidas por marcadores).
- `radarlead/cabecalho_real.csv` (só a linha de cabeçalho, copiada de `CSV_COLUNAS` do RadarLead: 34 colunas, BOM, CRLF) e `radarlead/exemplo-SC.csv` (cerca de 10 leads **fictícios** escritos à mão no layout real: com e sem e-mail, celular e fixo, `confirmado`/`indício`/`não achado`, um com `WhatsApp` em número, um com link, um sem CNPJ com `id` `ext:osm:1`, uma célula com apóstrofo de proteção; colunas nunca lidas com `NAO-LER`). **Nenhum arquivo real exportado pelo RadarLead entra no repositório**; a amostra de 50 empresas pedida ao Pedro fica fora do git.
- Arquivos de 1.000, 2.000 e 5.000 empresas e o de 50.001 decisões **não** são versionados: são gerados em `tmp_path` com a fixture `cnpj_factory` (`tests/fixtures/cnpj.py`, Fase 0), de semente fixa.

## 10. Erros, limites e observabilidade

- Códigos de arquivo (`ImportFileError.code`): `IMPORT_FILE_EMPTY`, `IMPORT_ENCODING_INVALID`, `IMPORT_MISSING_REQUIRED_COLUMN`, `IMPORT_DUPLICATE_COLUMN`, `IMPORT_TOO_MANY_ROWS`, `IMPORT_CSV_PARSE_ERROR`. Nenhum é retentável: o operador corrige o arquivo. Todos deixam a importação `FAILED` com uma entrada de linha 0 (R15).
- Códigos de linha: R4. Códigos de rejeição do CSV de revisão (`REVIEW_*`) vêm da T8 e são só repassados.
- Falha de banco ou do verificador de supressão: a exceção sobe; a importação fica `PROCESSING` e R13 cobre a reexecução.
- Limites: lote de 1.000; relatório de 10.000 entradas (`REJECTED_REPORT_MAX_ENTRIES`); texto de 255 caracteres; 50.000 linhas no CSV de revisão; conjunto de CNPJs vistos em memória (dimensionado para alguns milhões de linhas; acima disso, dividir o arquivo).
- Contagens da importação. A importação não roda dentro de um job, então **não** escreve em `jobs.counters`; as chaves abaixo seguem o formato do catálogo da spec 00 §10 (prefixo `import.`) e saem no campo `counters` do evento de log `import.completed`: `import.rows_accepted`, `import.rows_rejected`, `import.companies_created`, `import.companies_updated`, `import.contacts_created`, `import.contacts_suppressed`, `import.domain_links_proposed`, `import.cpf_removed`, `import.unknown_columns`, `import.warnings.<código de aviso>` (`uf_invalid`, `website_invalid`, `email_invalid`, `phone_invalid`, `value_truncated` e, só na lista do RadarLead, `whatsapp_invalid`), `import.review_applied`, `import.review_unchanged`, `import.review_skipped`. Só na lista do RadarLead (ADR-0008): `import.lead_state.confirmed`, `import.lead_state.hint`, `import.lead_state.not_found`, `import.lead_state.other` (R26) e `import.contacts_registry` (quantos dos contatos gravados têm origem `REGISTRY`).
- Logs (JSON): `import.started`, `import.batch`, `import.completed`, `import.failed`, com `import_id`, `kind`, `format` (`radarlead` ou `generic`, R21), contagens, `error_code`, duração.
- **Nunca logado:** valor de célula (CNPJ, nome, cidade, site, e-mail, telefone, motivo de decisão), sequência de CPF, linha bruta, caminho de diretório do arquivo, mensagem de exceção do leitor de CSV (ela pode citar o conteúdo da linha — logue só o tipo do erro).

## 11. Segurança e privacidade

| Risco | Tratamento | Teste |
|---|---|---|
| CPF de empresário individual gravado ou logado | R5 antes de qualquer uso | cenários `@R5`; `test_companies.py` |
| Linha rejeitada copiada para relatório ou log | R4: só `line` e `reason` | cenário do relatório com marcadores; `test_report.py` |
| Contato suprimido reentrando | R10: verificador + `upsert_contact` atômico; falha fechada | cenários `@R10`; `test_companies.py` |
| Arquivo bruto retido | R17: temporário apagado em `finally` | cenário "o arquivo bruto não é guardado" |
| Site informado apontando para rede interna | R7: `normalize_fqdn` recusa IP literal, `localhost` e esquema não HTTP(S) e descarta credenciais; a T1 nunca acessa a URL (a defesa de SSRF na hora do acesso é da T4) | `test_companies.py` |
| Fórmula de planilha em nome de empresa | gravada como texto; sanitização na exportação (T8) | fora desta trilha; registrado aqui para a T8 |
| Texto livre do revisor (`motivo_decisao`) vazando | R19: não vai para `imports`, relatório nem log | cenário `@privacidade` de revisão |
| Decisão de revisão gerando gasto | R19: nenhum provedor é chamado | cenário `@seguranca @custo` |
| Mensagem de erro do parser vazando conteúdo | R15: a exceção carrega só o código | `test_reader.py` com marcador |
| Endereço, prova, redes sociais e contagem de sócios da lista do RadarLead lidos "por conveniência" | R27: projeção das 11 colunas antes de coletar | cenário "colunas que não são usadas nunca saem do arquivo"; `test_reader.py` |
| Nomes de sócios e trechos de evidência do JSON do RadarLead entrando no sistema | Seção 2: só o CSV é entrada | cenário "o arquivo JSON do RadarLead não é aceito" |
| Contato do cadastro entrando sem a origem visível | R24: `origin = REGISTRY` para e-mail e telefones da lista | cenários `@R24` |
| Fórmula de planilha reativada ao tirar o apóstrofo | R23 tira o apóstrofo só na entrada; o valor é gravado como texto e a T8 sanitiza de novo na saída | cenário `@R23`; registrado para a T8 |
| Arquivo real do RadarLead (dados de empresas reais) versionado como fixture | Seção 9: fixtures escritas à mão, fictícias | revisão |

## 12. Pedidos à Fase 0

Os pedidos originais foram atendidos pela spec 00 (com os nomes dela, adotados acima) ou pelos acréscimos que a auditoria de 2026-12-21 mandou a spec 00 incorporar: `import_review_decisions`, `ReviewDecisionRow`/`ReviewDecisionReport`/`ReviewRowOutcome` em `app.domain.models`, caminho fixo `apply_review_decisions(session, rows, *, now)`, `FakeReviewApplier`, índice único `imports(kind, sha256)` e os padrões de CPF mascarado e rótulo `CPF` em `strip_cpf`. Continua pendente:

1. **Contagens da importação sem lugar no banco.** `ImportSummary` e `imports` só guardam `row_count`, `accepted_count` e `rejected_count`; avisos por código, contatos suprimidos, CPF removido e contagens de revisão saem só no log (§10). Se o dono quiser consultá-los depois (API ou métrica do piloto), é coluna nova em `imports` (ver Questões ao dono, 5).
2. **Steps compartilhados** em `tests/acceptance/conftest.py`: a spec 00 §9.2 tem os de empresa, vínculo, supressão (`o valor "…" está na lista de supressão`), `nenhuma chamada paga foi registrada` e log. A T1 escreve os demais no próprio diretório; nenhum step novo é pedido.

## 13. Critério de pronto

- `make lint type test` verde, sem rede.
- Todos os cenários da seção 7 (menos o `@pendente`; quatro arquivos `.feature`, contando `importacao_radarlead.feature`) e todos os casos da seção 8 passando; R1 a R28 citadas em pelo menos um teste.
- Os nomes de coluna do RadarLead aparecem só em `radarlead.py`; nenhuma referência às 22 colunas não lidas fora de `RADARLEAD_KNOWN_COLUMNS`; `ContactOrigin.REGISTRY` aparece só no caminho da lista do RadarLead.
- `docs/provider-contracts.md`, seção "RadarLead — exportação CSV": os itens `A CONFIRMAR` continuam marcados assim até a resposta do Pedro; o agente não os resolve por suposição.
- Cobertura de linhas ≥ 85% em `app/services/ingestion/`.
- Nenhuma importação de `polars` no pacote; leitura do CSV só em `reader.py`; nenhuma importação de `httpx`, `dns` ou de provedores no pacote; nenhuma lógica de validação de decisão de revisão no pacote.
- Nenhuma função de validação ou normalização de CNPJ, e-mail, telefone, domínio ou CPF definida no pacote (só chamadas a `app.core.normalize`); nenhum SQL de escrita fora de `app/repositories/`.
- Nenhum valor de célula formatado em chamada de log ou em mensagem de exceção.
- A T1 não faz chamada a terceiros; o único contrato externo é o layout do arquivo do RadarLead, já registrado em `docs/provider-contracts.md`.

## 14. Fora de escopo e decisões adiadas

- Medir no piloto: tempo e memória da importação com a base real; fração de linhas rejeitadas por motivo; quantos CNPJs chegam sem zeros à esquerda (decide se vale uma opção explícita de completar zeros).
- Classificação de departamento dos contatos importados: fica `UNKNOWN` até a T5/Fase 2 decidir quem classifica.
- Detecção automática de outras codificações (Latin-1) e de colunas com nomes alternativos: só se o piloto mostrar necessidade.
- Comando de linha para importar decisões de revisão: hoje só por `POST /imports`.
- Deduplicação em arquivo além de alguns milhões de linhas sem conjunto em memória.
- Fase 2: cenário `@pendente` de ponta a ponta com o aplicador real da T8.
- ADR-0008, adiado: reconhecer as colunas pedidas ao Pedro (`Nome Fantasia`, `CNAE Principal`, `Situação Cadastral`, `Nicho`, `Fonte E-mail`, `Fonte Telefone`) quando ele confirmar os títulos; extrair número de link `wa.me`; nível de WhatsApp (`docs/integracao-radarlead.md` §4.2, exige coluna nova); guardar `Estado` do lead; ler `radar_enriquecimento.leads` direto do banco (Opção A).
- Medir no piloto com a lista real: leads sem CNPJ, células `WhatsApp` que não normalizam, contatos por empresa, estados de lead.

## Questões ao dono

Resolvidas pelo ADR-0003 e retiradas daqui: `companies.import_id` na reimportação (D01), divisão da revisão manual entre T1 e T8 (D08), formato do erro de arquivo e índice único de `imports` (D12), lugar do validador de CNPJ (`app.core.normalize`). Resolvida pelo ADR-0004 (V04): defeito de cabeçalho **também** grava `imports.status = FAILED` com `{line: 0, reason}` (era a questão 6; ver R15). Continuam abertas (auditoria §6.2), com a resposta provisória desta spec:

1. **Quem cria os candidatos de site e e-mail importados (D37).** O README §9 não tem coluna para o site da importação; esta spec grava direto um vínculo `CANDIDATE` de origem `INFORMED` (R7) e, para o e-mail, `IMPORT_EMAIL` (R8). Provisório: é a T1.
2. **E-mail importado com cara de pessoa física (D40).** Resolvida pelo ADR-0005: nenhuma origem descarta mais esse tipo de endereço; a T1 persiste todo e-mail importado válido e não suprimido (R8). Fica aberta só a **marcação**: contato importado é gravado com `looks_personal = false` (não avaliado), porque a regra de "cara de pessoa física" continua interna da T4. Se o dono quiser a marcação também na importação, a regra precisa virar função de `app.core` (spec 00, Q19) e a T1 passa a chamá-la.
3. **CNPJ sem zeros à esquerda (D39)** (planilha que tratou a coluna como número): rejeitado como `CNPJ_FORMAT`. Provisório: manter a rejeição e contar no piloto.
4. **Departamento de contato importado (D42)** fica `UNKNOWN`: ninguém classifica contatos de origem `IMPORT`. Provisório: manter e descontar da `unknown_rate` os de origem `IMPORT`.
5. **Avisos por linha deixaram de ser guardados (consequência de D12).** Com `rejected_report` reduzido à lista `{line, reason}`, o operador não vê mais em qual linha um campo opcional (UF, site, e-mail, telefone) foi descartado; só a contagem por tipo, no log. Proposta: aceitar no MVP; se fizer falta no piloto, pedir coluna `warnings_report` em `imports`.
6. **Lista do RadarLead (ADR-0008).** As decisões D1 (CSV atual como entrada), D2 (origem `REGISTRY` para e-mail e telefones; `IMPORT` para WhatsApp), D5 (importar todos os estados), D6 (`Nome` → `trade_name`) e D7 (lead sem CNPJ rejeitado) estão no ADR-0008 com a proposta desta spec; R21–R28 as adotam. Se o dono responder diferente em D2, muda só a tabela de R24 e os cenários `@R24`.
7. **E-mail da lista não gera vínculo `IMPORT_EMAIL` (R24).** O sinal de domínio do e-mail cadastrado passa a vir só de `registry_records` (spec 02). Se o dono optar por manter o stub da etapa `REGISTRY` (ADR-0008, D3), esse sinal deixa de existir e R24 deve voltar a propor `IMPORT_EMAIL`.
8. **README em conflito até PM2 ser aplicado.** Resolvida em 2026-12-22: PM2 e PM3 aplicados ao README e esta spec aprovada. As questões 6 e 7 também estão resolvidas pelo aceite do ADR-0008 (D2 e D3 como propostas).
9. **Perguntas para o Pedro** (formato, `WhatsApp`, colunas extras, amostra de 50 empresas): lista no ADR-0008. Nenhuma regra desta spec depende das respostas; elas podem **acrescentar** regras depois.
10. **Coluna `WhatsApp` com link (R25), aberta pelo planejamento em 2026-12-22.** R25 supõe que `normalize_phone_br` devolve `None` para um link. Não devolve: a biblioteca `phonenumbers` descarta os caracteres antes do primeiro dígito, de modo que `https://wa.me/5548999990003` vira `+5548999990003`. Isso contraria o cenário aprovado "WhatsApp que não é número é descartado com aviso, sem extrair nada do link" e a seção 2 ("Fora"). Provisório, adotado pelo plano (`docs/planos/t1.md`, dúvida D1): a célula `WhatsApp` só é entregue a `normalize_phone_br` se, depois de R23 e de `strip()`, tiver apenas dígitos, espaços e os caracteres `+ ( ) - .`; qualquer outra coisa conta `whatsapp_invalid`. O teste fica em `radarlead.py` (forma da célula; não é normalização de telefone). `Telefone`, `Telefone 2` e o `telefone` do CSV genérico não mudam. Alternativa: pedido à Fase 0 para `normalize_phone_br` recusar texto com letras, o que afeta as outras trilhas.