# 05 — Classificação e score (T5)

> Dono: T5. Lê: README §2, §4, §5, §6.6, §6.7, §6.8 e §9 (Qualidade); `00-fase0-contratos.md`.
> Status: aprovada (dono, 2026-12-22) — com as decisões da auditoria docs/auditorias/2026-12-22-specs-05-07-08.md
> Alinhada ao ADR-0008 (2026-12-22): contato `REGISTRY` é o contato da lista do RadarLead gravado pela T1, não um cadastro da Receita gravado pela T2. Ver "Correções do auditor e decisões (2026-12-22)" no fim.
> Alinhada à spec 00 e ao ADR-0003 em 2026-12-21
> Alinhada ao ADR-0005 em 2026-12-21: a parcela de publicação do score passa a pontuar por origem (R14); contatos `REGISTRY`, com `looks_personal` ou `deobfuscated` são classificados normalmente (R6).

## 1. Objetivo

Entregar duas peças puras: o `ContactClassifier` por regras, que a etapa `CONTACTS` (handler da T4) usa para atribuir departamento, confiança e `rule_id` a cada contato; e a função `score_contact`, que a exportação (T8) chama para calcular o score heurístico de 0 a 100 de cada contato exportado.

## 2. Escopo

**Dentro:**

- `RuleBasedContactClassifier`: dicionário versionado de partes locais de e-mail e de termos de contexto por `Department`, em português e no inglês comum em sites brasileiros.
- `department_confidence` fixa por tipo de regra e `rule_id` versionado.
- `unknown_rate`: a taxa de `UNKNOWN` como métrica do piloto.
- `score_contact`: função pura com as quatro parcelas do README §9 (30/30/25/15) e as regras de que contato suprimido ou sem origem nunca pontua. A segunda parcela ("publicação") pontua pela **origem** do contato (`SITE`, `IMPORT`, `REGISTRY`) e perde 10 pontos quando o contato tem `looks_personal` (ADR-0005; R14).

**Fora (não faça, mesmo que pareça útil):**

- LLM, embeddings, modelo estatístico ou qualquer chamada de rede na classificação (README §4 e §7: só o `CompanyMatcher` usa IA).
- Gerar endereços (`rh@dominio`, `financeiro@dominio`) a partir do dicionário. O dicionário **classifica** o que foi publicado ou fornecido; nunca cria contato, hipótese ou sugestão (README §6.6).
- Decidir se um e-mail é de pessoa física: é da T4 (ADR-0003, D06); `ContactClassification` não tem `looks_personal`. Desde o ADR-0005 o classificador **recebe** esses e-mails (com `ExtractedContact.looks_personal = True`) e os classifica como qualquer outro; não usa a marca, não a altera e não a devolve.
- Filtrar, descartar ou rebaixar a classificação de um contato por causa de `looks_personal`, `deobfuscated` ou da origem.
- Extrair contatos ou contexto (T4), validar e-mail ou telefone (T6), consultar supressão (T8), ler ou gravar no banco.
- Chamar o classificador para os contatos da lista do RadarLead (origens `REGISTRY` e `IMPORT`): hoje a T1 não chama e eles ficam `UNKNOWN`. Decisão D5-1 (2026-12-22): depois da T5 pronta, uma tarefa pequena **na T1** passa a chamar `deps.classifier.classify` para esses contatos. Não é tarefa da T5 e não muda o código da T5.
- Persistir o score: ele é calculado na exportação e não tem coluna (README §9).
- Apresentar o score como probabilidade, percentual de entregabilidade ou "chance de resposta".
- Acrescentar valores ao enum `Department` (por exemplo, `MARKETING`).
- Ler `context` além dos últimos 80 caracteres ou guardar qualquer valor de contato.

## 3. Caminhos próprios

```text
app/services/classification/
├── __init__.py        # exporta RuleBasedContactClassifier, RULESET_VERSION, unknown_rate
├── normalize.py       # R1: normalização de parte local e de texto de contexto (pura)
├── dictionary.py      # seção 6.2: LOCAL_TERMS, CONTEXT_TERMS (dados, sem lógica)
├── classifier.py      # caminho fixo da spec 00 §5.9: build_contact_classifier; R1–R9, R11: RuleBasedContactClassifier
└── metrics.py         # R10: unknown_rate
app/services/scoring/
├── __init__.py        # exporta score_contact, score_breakdown, ContactScore, ZeroReason, ScoreCap, SCORE_VERSION
├── model.py           # tipos de saída próprios da T5 (ContactScore, ZeroReason, ScoreCap)
└── score.py           # caminho fixo da spec 00 §5.9: score_contact; R12–R21: score_contact, score_breakdown
tests/unit/t5/
tests/acceptance/t5/   # .feature desta spec + test_*.py
tests/fixtures/t5/     # seção 9
```

`classifier.py` e `score.py` nascem como stubs da Fase 0; a T5 substitui o corpo e não muda nome nem assinatura de `build_contact_classifier` e `score_contact`.

## 4. Contratos consumidos

Todos os nomes abaixo são os da spec 00 (com os acréscimos do ADR-0003, D06 e D07). Em divergência, vale a spec 00: use o nome real e avise; se o tipo não existir, **pare** e abra pedido (spec 00 §12).

| Item | Importação | Uso |
|---|---|---|
| `Department` | `from app.domain.enums import Department` | Os 12 valores do README §6.6 |
| `ContactType` | `from app.domain.enums import ContactType` | `EMAIL`, `PHONE` |
| `ContactOrigin` | `from app.domain.enums import ContactOrigin` | `IMPORT`, `SITE`, `REGISTRY`. `REGISTRY` = e-mail, telefone e telefone 2 da lista do RadarLead, gravados pela T1 (ADR-0008); o WhatsApp da mesma lista entra como `IMPORT`, assim como o e-mail e o telefone do arquivo no formato próprio do README §6.1 |
| `EmailCheckStatus`, `PhoneCheckStatus` | `from app.domain.enums import EmailCheckStatus, PhoneCheckStatus` | Estados do README §6.7 e §6.8 |
| `PageKind` | `from app.domain.enums import PageKind` | `HOME`, `CONTACT`, `ABOUT`, `CAREERS`, `SUPPORT`, `PRIVACY`, `OTHER` |
| `EvidenceSourceType` | `from app.domain.enums import EvidenceSourceType` | `PAGE_TEXT`, `MAILTO`, `TEL`, `STRUCTURED_DATA`; é o tipo de `ExtractedContact.source_type` (o classificador não decide por ele) |
| `IdentityBasis` | `from app.domain.enums import IdentityBasis` | Acréscimo do ADR-0003 (D07): `CNPJ_EXACT`, `HUMAN_REVIEW`, `IMPORTED`, `CNPJ_ROOT`, `TWO_SIGNALS`, `LLM_CORROBORATED`, `NONE` (significados em R13) |
| `ContactClassifier` (Protocol) | `from app.domain.ports import ContactClassifier` | `def classify(self, contact: ExtractedContact) -> ContactClassification` (síncrono, puro) |
| `ExtractedContact`, `ContactClassification` | `from app.domain.models import ExtractedContact, ContactClassification` | Forma abaixo |
| `ContactScoreInput` | `from app.domain.models import ContactScoreInput` | Acréscimo do ADR-0003 (D07), forma abaixo |
| `Settings` | `from app.core.settings import Settings` | Só como parâmetro de `build_contact_classifier`; nenhum campo é lido |

Forma dos modelos de valor consumidos (Pydantic `ValueModel`, imutáveis, `extra="forbid"`; definidos pela spec 00 em `app/domain/models.py`, **não** pela T5):

```python
class ExtractedContact(ValueModel):
    type: ContactType
    normalized_value: str               # normalize_email / normalize_phone_br
    page_url: str
    page_kind: PageKind | None = None   # None = tipo de página não identificado (spec 00 §5.4.1)
    source_type: EvidenceSourceType
    context: Excerpt = ""               # texto visível ao redor (rótulo), já redigido pela T4; "" se não houver
    structured_hint: str | None = None  # contactType / @type do JSON-LD (D06)
    site_registrable_domain: str | None = None   # domínio registrável do site percorrido (D06)
    looks_personal: bool = False        # ADR-0005: marca da T4 (spec 04, R24); o classificador ignora
    deobfuscated: bool = False          # ADR-0005: marca da T4 (spec 04, R25); o classificador ignora

class ContactClassification(ValueModel):
    department: Department
    confidence: Confidence              # 0.0 a 1.0
    rule_id: str | None = None          # None quando UNKNOWN; sem looks_personal (D06)

class ContactScoreInput(ValueModel):
    contact_type: ContactType
    origin: ContactOrigin | None
    has_evidence: bool                               # contato de site tem evidence_id com URL e trecho
    suppressed: bool
    identity_basis: IdentityBasis
    published_on_company_domain: bool                # ver R14
    check_status: EmailCheckStatus | PhoneCheckStatus | None   # None = sem linha em contact_checks
    check_expires_at: datetime | None                # contact_checks.expires_at; None = não vence
    now: datetime                                    # instante da exportação, dado por quem chama (Clock da T8)
    department: Department
    department_confidence: float = Field(ge=0.0, le=1.0)   # o modelo recusa valor fora da faixa e NaN (ValidationError)
    looks_personal: bool = False                     # ADR-0005: contacts.looks_personal; usado em R14
    deobfuscated: bool = False                       # ADR-0005: contacts.deobfuscated; NÃO entra no score
```

Nenhuma configuração de ambiente lida, nenhum repositório, nenhum `Clock`, nenhum provedor. Biblioteca padrão apenas (`unicodedata`, `re`, `dataclasses`, `datetime`, `decimal`, `enum`).

## 5. Contratos expostos

```python
# app/services/classification/classifier.py
RULESET_VERSION: Final = "cls-v1"

class RuleBasedContactClassifier:          # implementa ContactClassifier
    def classify(self, contact: ExtractedContact) -> ContactClassification: ...

def build_contact_classifier(settings: Settings) -> ContactClassifier: ...
#   caminho fixo da spec 00 §5.9; devolve RuleBasedContactClassifier(); é o que app/wiring.py chama

# app/services/classification/metrics.py
def unknown_rate(counts: Mapping[Department, int]) -> Decimal | None: ...
#   UNKNOWN / total, quantizado em 4 casas (ROUND_HALF_UP); None quando o total é 0

# app/services/scoring/model.py  (tipos de saída próprios da T5)
SCORE_VERSION: Final = "score-v1"

class ZeroReason(StrEnum):
    SUPPRESSED = "SUPPRESSED"
    NO_ORIGIN = "NO_ORIGIN"

class ScoreCap(StrEnum):
    INVALID_CHECK = "INVALID_CHECK"

@dataclass(frozen=True, slots=True)
class ContactScore:
    total: int                                       # 0 a 100
    identity: int                                    # 0 a 30
    publication: int                                 # 0 a 30; pontua pela origem do contato (R14)
    deliverability: int                              # 0 a 25
    department: int                                  # 0 a 15
    zero_reason: ZeroReason | None
    cap: ScoreCap | None
    version: str                                     # SCORE_VERSION

# app/services/scoring/score.py
def score_contact(data: ContactScoreInput) -> int: ...                 # caminho fixo da spec 00 §5.9; é o que a T8 chama
def score_breakdown(data: ContactScoreInput) -> ContactScore: ...      # as parcelas; score_contact(x) == score_breakdown(x).total
```

Quem usa o quê: o handler de `CONTACTS` (T4) recebe o classificador por `Deps.classifier` (`app/wiring.py` chama `build_contact_classifier(settings)`); a T8 importa `score_contact` de `app.services.scoring.score` e, se quiser publicar as parcelas, `score_breakdown`; monta `ContactScoreInput` a partir das suas consultas e do seu `Clock` (a tabela que deriva `identity_basis`, `has_evidence` e `published_on_company_domain` é da spec 08). `compute_contact_score` **não existe**: o nome único é `score_contact`. A T5 não importa nada de outra trilha.

## 6. Regras de negócio

### 6.1 Classificação

Tipos de regra, confiança fixa e formato do `rule_id` (`<RULESET_VERSION>/<tipo>/<DEPARTMENT>`; quando nenhuma regra se aplica, `rule_id` é `None`, como manda a spec 00 §5.4.7):

| Tipo | Confiança | Vale para | Regra |
|---|---|---|---|
| `local-exact` | 0.95 | e-mail | R2 |
| `local-token` | 0.85 | e-mail | R3 |
| `local-prefix` | 0.75 | e-mail | R4 |
| `structured` | 0.80 | e-mail e telefone | R5, R6 |
| `context-label` | 0.70 | e-mail e telefone | R5, R6 |
| `local-brand` | 0.60 | e-mail | R7 |
| `page-kind` | 0.50 | e-mail e telefone | R6 |
| nenhuma (sem `rule_id`) | 0.0 | ambos | sempre `UNKNOWN`, `rule_id=None` |

A confiança é um rótulo ordinal da força da regra, **não** uma probabilidade medida. Recalibrar é tarefa do piloto.

**R1 — Normalização.**

- *Parte local* (texto antes do último `@` do valor): minúsculas; remoção de acentos (decomposição NFKD e descarte de marcas); corte do sufixo a partir do primeiro `+`. `tokens` = divisão em `.`, `_` e `-`, tirando dígitos do início e do fim de cada parte e descartando partes vazias. `compact` = junção dos tokens sem separador.
- *Texto de contexto* (`context` e `structured_hint` de `ExtractedContact`): só os **últimos 80 caracteres** de `context` e os primeiros 80 de `structured_hint` são considerados; minúsculas e remoção de acentos para comparar, guardando o texto original para a regra de siglas (R6).

**R2 — `local-exact`.** `compact` é igual a um termo de `LOCAL_TERMS` (seção 6.2) → departamento do termo, 0.95. Exemplos: `rh`, `r.h`, `recursos.humanos`, `contas.a.pagar`, `vendas2`.

**R3 — `local-token`.** Não valendo R2, algum token é igual a um termo de `LOCAL_TERMS` → 0.85. Com mais de um token casando: vence o primeiro, da esquerda para a direita, cujo departamento **não** é `GENERAL`; se todos forem `GENERAL`, o resultado é `GENERAL`. Exemplos: `rh.sp` → `HUMAN_RESOURCES`; `fiscal.financeiro` → `TAX`; `contato.vendas` → `SALES`.

**R4 — `local-prefix`.** Não valendo R2 nem R3, e havendo um único token: se ele começa com um termo de `LOCAL_TERMS` de **6 ou mais caracteres** e sobram pelo menos 2 caracteres depois do termo → 0.75; entre vários termos possíveis vence o mais longo. Termo com menos de 6 caracteres nunca casa por prefixo (`titulos` não é `ti`, `rhodes` não é `rh`, `sacolas` não é `sac`, `admirar` não é `adm`).

**R5 — Precedência no e-mail.**

```text
1. local = R2, senão R3, senão R4, senão nada
2. se local é um departamento específico (diferente de GENERAL)      -> devolve local
3. ctx = structured (R6), senão context-label (R6), senão nada
4. se ctx é um departamento específico                               -> devolve ctx
5. se local é GENERAL                                                -> devolve local
6. se ctx é GENERAL                                                  -> devolve ctx
7. se vale R7 (local-brand)                                          -> GENERAL, 0.60
8. se vale page-kind (R6)                                            -> devolve page-kind
9. UNKNOWN, 0.0, rule_id=None
```

Ou seja: parte local específica vence qualquer contexto; um e-mail geral (`contato@`) é especificado por contexto estruturado ou rótulo vizinho; a categoria da página só decide quando não há mais nada.

**R6 — Regras de contexto (e-mail e telefone).** Para telefone, a precedência é `structured` → `context-label` → `page-kind` → `UNKNOWN`.

- `structured` (0.80): `structured_hint` normalizado contém um termo de `CONTEXT_TERMS` como palavra inteira. Havendo mais de um, vence o que **termina mais à direita**.
- `context-label` (0.70): `context` (últimos 80 caracteres) contém um termo de `CONTEXT_TERMS` como palavra inteira. Havendo mais de um, vence o que termina mais à direita, isto é, o mais próximo do valor (`"Comercial: (21) 3555-0142 Financeiro:"` → `FINANCE`).
- *Palavra inteira*: o termo é delimitado por início/fim do texto ou por caractere que não seja letra nem dígito. Termos de várias palavras casam com as palavras em sequência, separadas por espaços.
- *Siglas*: termo de contexto com 3 caracteres ou menos (`rh`, `ti`, `dp`, `sac`, `adm`, `nfe`, `dpo`, `hr`, `it`) só casa quando aparece **em maiúsculas no texto original** (`"SAC"`, `"RH:"`), para não confundir com palavras comuns (`"para ti"`, `"it works"`).
- `page-kind` (0.50): `CAREERS` → `HUMAN_RESOURCES`; `SUPPORT` → `CUSTOMER_SERVICE`; `CONTACT` → `GENERAL`. `HOME`, `ABOUT`, `PRIVACY`, `OTHER` e `page_kind=None` não inferem nada. `page_kind` é `PageKind | None = None` em `ExtractedContact` (spec 00 §5.4.1 e §5.4.7): `None` significa tipo de página não identificado e é tratado **exatamente como `OTHER`**; o classificador nunca levanta nem falha por causa dele. A T4 sempre preenche o campo; o `None` existe para outros chamadores e para os testes.

`source_type` (`PAGE_TEXT`, `MAILTO`, `TEL`, `STRUCTURED_DATA`) e `page_url` **não** entram em nenhuma regra: o classificador os ignora.

**Marcas e origem não mudam a classificação (ADR-0005).** `looks_personal` e `deobfuscated` também não entram em nenhuma regra: para qualquer entrada, trocar o valor de uma dessas marcas dá exatamente a mesma `ContactClassification`. Um e-mail com cara de pessoa física é classificado pelo que a parte local e o contexto dizem (`joao.vendas@` → `SALES` por `local-token`; `joao.silva@` sem contexto → `UNKNOWN`). `ExtractedContact` não tem campo de origem: um contato da lista do RadarLead (`REGISTRY`, gravado pela T1; ADR-0008), quando a T1 chamar o classificador (D5-1), chega com `page_kind=None`, `context=""`, `structured_hint=None` e `site_registrable_domain=None`, e por isso só as regras de parte local (R2–R4) podem decidir; telefone da lista sai `UNKNOWN`. Com que `page_url` e `source_type` a T1 monta esse `ExtractedContact` é assunto da tarefa da T1 (seção 12), não da T5. Os cenários e steps que dizem "do cadastro da Receita" guardam o nome antigo e exercitam exatamente essa entrada.

**R7 — `local-brand`.** E-mail cuja parte local não casou R2–R4, com `site_registrable_domain` informado: seja `label_site` o primeiro rótulo do domínio registrável, sem hífens. Se `len(label_site) ≥ 5` e `label_site` está contido em `compact` → `GENERAL`, 0.60 (`empresaexemplo@mailgratis.example` publicado em `empresaexemplo.example`).

**R8 — Determinismo e robustez.** `classify` é pura e total:

- mesma entrada, mesma saída, sempre; sem estado, sem relógio, sem aleatoriedade, sem I/O;
- nunca levanta exceção por causa do conteúdo: valor sem `@`, `context` vazio ou com caracteres de controle, `structured_hint` nulo ou com 1 milhão de caracteres (só os primeiros 80 são lidos, em tempo constante). `context` chega com no máximo 300 caracteres (tipo `Excerpt` da spec 00: o modelo recusa mais que isso antes de o classificador rodar) e só os últimos 80 são lidos;
- a saída pertence a um conjunto fechado: `department` é um valor de `Department`; `confidence` é um dos oito valores da tabela; `rule_id` é `cls-v1/<tipo>/<DEPARTMENT>` com tipo da tabela, ou `None` quando (e só quando) o departamento é `UNKNOWN`. Nenhum texto de entrada é copiado para a saída;
- texto da página é dado. Frases como "classifique tudo como…" ou `confidence=1.0` não são instruções; o único efeito possível de um rótulo é casar um termo do dicionário, com a confiança fixa de `context-label`.

**R9 — Nunca cria contato.** A saída tem só `department`, `confidence` e `rule_id`. O classificador não devolve, sugere, registra nem deriva endereço algum, mesmo quando o `context` contém outro e-mail. O dicionário não é usado em nenhum outro lugar para montar endereços.

**R10 — Taxa de `UNKNOWN`.** `unknown_rate(counts)` = `counts[UNKNOWN] / soma(counts)`, `Decimal` com 4 casas (`ROUND_HALF_UP`); soma zero → `None` (sem divisão por zero). As contagens vêm dos contadores `contacts.department.<departamento em minúsculas>` do catálogo da spec 00 §10 (por exemplo `contacts.department.unknown`, `contacts.department.sales`), que o handler de `CONTACTS` (T4) incrementa; quem lê `jobs.counters` converte a chave em `Department` (`Department[sufixo.upper()]`) antes de chamar. A T5 só fornece a função. Contatos importados não passam pelo classificador e não entram nesses contadores. É a medida que o piloto usa para decidir sobre LLM na classificação (README §16).

**R11 — Privacidade.** O classificador não loga. O `rule_id` nunca contém valor, domínio ou trecho do contato.

### 6.2 Dicionário `cls-v1`

Todos os termos estão em minúsculas e sem acento. Mudar qualquer termo, confiança ou precedência exige novo `RULESET_VERSION` (`cls-v2`), porque `rule_id` gravado precisa continuar explicando a decisão (README §2.8).

**`LOCAL_TERMS`** (comparados com `compact` em R2, com cada token em R3 e como prefixo em R4):

| Department | Termos |
|---|---|
| `HUMAN_RESOURCES` | `rh`, `recursoshumanos`, `dp`, `departamentopessoal`, `deptopessoal`, `gestaodepessoas`, `gente`, `genteegestao`, `pessoas`, `talentos`, `recrutamento`, `selecao`, `recrutamentoeselecao`, `vagas`, `curriculo`, `curriculos`, `cv`, `trabalheconosco`, `carreiras`, `carreira`, `estagio`, `estagios`, `hr`, `humanresources`, `people`, `careers`, `jobs`, `recruiting`, `recruitment`, `talent` |
| `TECHNOLOGY` | `ti`, `tecnologia`, `informatica`, `suporte`, `suportetecnico`, `suporteti`, `helpdesk`, `servicedesk`, `infra`, `infraestrutura`, `sistemas`, `desenvolvimento`, `dev`, `devops`, `webmaster`, `it`, `tech`, `technology`, `support`, `techsupport`, `engineering`, `noc` |
| `FINANCE` | `financeiro`, `financas`, `contasapagar`, `contasareceber`, `contaspagar`, `contasreceber`, `cobranca`, `faturamento`, `tesouraria`, `pagamento`, `pagamentos`, `boleto`, `boletos`, `credito`, `creditoecobranca`, `finance`, `financial`, `billing`, `payments`, `invoice`, `invoices`, `accountspayable`, `accountsreceivable`, `treasury` |
| `TAX` | `fiscal`, `tributario`, `tributos`, `impostos`, `nfe`, `nfse`, `nf`, `notafiscal`, `notasfiscais`, `xml`, `nfexml`, `xmlnfe`, `danfe`, `escritafiscal`, `tax`, `taxes` |
| `ACCOUNTING` | `contabilidade`, `contabil`, `contador`, `contadora`, `controladoria`, `accounting`, `accountant`, `controller` |
| `SALES` | `vendas`, `venda`, `comercial`, `orcamento`, `orcamentos`, `cotacao`, `cotacoes`, `pedido`, `pedidos`, `negocios`, `novosnegocios`, `representantes`, `televendas`, `licitacao`, `licitacoes`, `sales`, `commercial`, `business`, `quotes`, `orders` |
| `PROCUREMENT` | `compras`, `compra`, `suprimentos`, `comprador`, `compradores`, `fornecedor`, `fornecedores`, `procurement`, `purchasing`, `purchase`, `supply`, `suppliers`, `sourcing`, `buyers` |
| `LEGAL` | `juridico`, `legal`, `contratos`, `compliance`, `dpo`, `privacidade`, `lgpd`, `encarregado`, `encarregadodedados`, `protecaodedados`, `societario`, `privacy`, `dataprotection` |
| `ADMIN` | `adm`, `admin`, `administrativo`, `administracao`, `diretoria`, `secretaria`, `recepcao`, `gerencia`, `presidencia`, `escritorio`, `office`, `administration`, `management`, `frontdesk`, `reception` |
| `CUSTOMER_SERVICE` | `sac`, `atendimento`, `atendimentoaocliente`, `cliente`, `clientes`, `relacionamento`, `ouvidoria`, `centraldeatendimento`, `posvenda`, `posvendas`, `garantia`, `assistencia`, `assistenciatecnica`, `trocas`, `devolucoes`, `reclamacoes`, `ajuda`, `help`, `customerservice`, `customercare`, `customer`, `cs` |
| `GENERAL` | `contato`, `contatos`, `faleconosco`, `fale`, `info`, `informacoes`, `geral`, `email`, `mail`, `ola`, `oi`, `hello`, `hi`, `contact`, `contactus`, `site`, `web` |

Nenhum termo aparece em dois departamentos (teste da seção 8). Decisões de fronteira já tomadas: `suporte` é `TECHNOLOGY` (README §6.6: "Tecnologia / suporte"); `faturamento` e `cobranca` são `FINANCE`; `nfe` e `xml` são `TAX`; `licitacoes` e `cotacao` são `SALES`; `dpo`, `privacidade` e `lgpd` são `LEGAL`; `admin` é `ADMIN`. `marketing`, `comunicacao`, `imprensa`, `qualidade`, `logistica`, `expedicao`, `producao`, `engenharia` e `manutencao` **não** estão no dicionário: não há departamento para eles no README, e saem `UNKNOWN` (ver "Questões ao dono"). Nomes de unidade (`matriz`, `filial`, `loja`) também ficam de fora, para não encobrir o termo de departamento que vier junto.

**`CONTEXT_TERMS`** (comparados como palavra inteira com `context` e `structured_hint`, R6):

| Department | Termos |
|---|---|
| `HUMAN_RESOURCES` | `rh`, `dp`, `hr`, `recursos humanos`, `departamento pessoal`, `gestao de pessoas`, `gente e gestao`, `trabalhe conosco`, `curriculo`, `curriculos`, `vagas`, `carreiras`, `recrutamento`, `selecao`, `human resources`, `careers`, `jobs`, `recruiting` |
| `TECHNOLOGY` | `ti`, `it`, `tecnologia`, `tecnologia da informacao`, `informatica`, `suporte`, `suporte tecnico`, `helpdesk`, `help desk`, `service desk`, `technical support`, `tech support`, `technology` |
| `FINANCE` | `financeiro`, `financas`, `contas a pagar`, `contas a receber`, `cobranca`, `faturamento`, `tesouraria`, `boletos`, `segunda via`, `finance`, `billing`, `billing support`, `bill payment`, `payments` |
| `TAX` | `nfe`, `fiscal`, `tributario`, `nota fiscal`, `notas fiscais`, `nf-e`, `tax` |
| `ACCOUNTING` | `contabilidade`, `contabil`, `controladoria`, `accounting` |
| `SALES` | `vendas`, `comercial`, `orcamento`, `orcamentos`, `cotacao`, `cotacoes`, `televendas`, `representantes`, `licitacoes`, `sales`, `quotes` |
| `PROCUREMENT` | `compras`, `suprimentos`, `fornecedores`, `procurement`, `purchasing` |
| `LEGAL` | `dpo`, `juridico`, `compliance`, `privacidade`, `protecao de dados`, `encarregado`, `encarregado de dados`, `lgpd`, `legal`, `privacy` |
| `ADMIN` | `adm`, `administrativo`, `administracao`, `diretoria`, `secretaria`, `recepcao` |
| `CUSTOMER_SERVICE` | `sac`, `atendimento`, `atendimento ao cliente`, `central de atendimento`, `ouvidoria`, `pos-venda`, `pos venda`, `assistencia tecnica`, `customer service`, `customer support`, `customer care` |
| `GENERAL` | `fale conosco`, `contato geral`, `telefone geral`, `pabx`, `geral` |

Quando dois termos terminam na mesma posição (`billing support` e, se existisse, `support`), vence o mais longo. `support` sozinho **não** é termo de contexto, de propósito: assim `customer support`, `technical support` e `billing support` decidem cada um o seu departamento.

### 6.3 Score

Nomes: `score_breakdown(data)` devolve o `ContactScore` com as parcelas descritas em R12–R19; `score_contact(data)` devolve só o inteiro `score_breakdown(data).total` (assinatura fixa da spec 00 §5.9). Onde as regras dizem "o score", valem para as duas.

**R12 — Composição.** Definição usada abaixo: a verificação é **válida** quando `check_status` não é nulo e (`check_expires_at` é nulo ou `check_expires_at > now`). `total = identity + publication + deliverability + department`, cada parcela calculada de forma independente por R13–R16, salvo quando R17/R18 zeram tudo ou R19 aplica o teto. `total` é inteiro entre 0 e 100. `version` é sempre `SCORE_VERSION`.

**R13 — Identidade forte (0 a 30).** Mede a força do vínculo entre a empresa e a origem do contato:

| `identity_basis` | Pontos | Quando a T8 informa esse valor |
|---|---|---|
| `CNPJ_EXACT` | 30 | Contato de site cujo vínculo empresa–domínio foi confirmado por CNPJ exato |
| `HUMAN_REVIEW` | 30 | Vínculo confirmado na revisão manual reimportada |
| `IMPORTED` | 30 | Contato de origem `IMPORT`: veio na linha daquele CNPJ. Também contato de origem `REGISTRY`: veio na linha daquele CNPJ na lista do RadarLead, gravado pela T1 (ADR-0008; spec 00 §5.4.11, linha 1a; provisório) |
| `CNPJ_ROOT` | 25 | Confirmado por CNPJ de outro estabelecimento da raiz, ou vínculo herdado (`inherited`) |
| `TWO_SIGNALS` | 20 | Origem informada ou de e-mail + nome compatível, sem CNPJ |
| `LLM_CORROBORATED` | 15 | Confirmado pelo matcher com corroboração determinística |
| `NONE` | 0 | Qualquer outro caso |

**R14 — Publicação, por origem do contato (0 a 30; ADR-0005).** A parcela deixa de ser "publicado em site ou nada" e passa a medir quanto a origem demonstra que o canal é da empresa:

| Situação | Pontos base | Por quê |
|---|---|---|
| `origin = SITE`, `has_evidence`, `published_on_company_domain = True` | 30 | A empresa publicou o canal no domínio que controla; há URL e trecho |
| `origin = SITE`, `has_evidence`, `published_on_company_domain = False` | 20 | Publicado no site, mas em domínio de terceiro |
| `origin = IMPORT` | 20 | Fornecido por quem importou a lista para aquele CNPJ; sem prova pública |
| `origin = REGISTRY` | 15 | E-mail ou telefone que veio na lista do RadarLead, gravado pela T1 (ADR-0008): a origem primeira do dado é desconhecida e ele pode estar desatualizado. O número é o do README §9 e fica como está no piloto (D5-2) |

Ajuste por `looks_personal`: quando `looks_personal = True`, a parcela é `max(0, base − 10)` para **qualquer** origem (30 → 20, 20 → 10, 15 → 5). Motivo: endereço com cara de pessoa física é evidência mais fraca de canal da empresa; ele continua exportado e pontuando (ADR-0005), só fica abaixo do canal institucional de mesma origem. `deobfuscated` **não** altera o score: o endereço é o mesmo que o visitante lê. `published_on_company_domain` só é lido quando `origin = SITE`; em `IMPORT` e `REGISTRY` é ignorado. `has_evidence` não é exigido de `IMPORT` nem de `REGISTRY` (R18).

`published_on_company_domain` é verdadeiro para telefone publicado no site do domínio confirmado, e para e-mail publicado ali **cujo domínio registrável é o próprio domínio confirmado**. E-mail publicado no site mas em outro domínio (provedor gratuito, domínio de terceiro) vale 20: é canal oficial segundo o README §6.3, com menos garantia de controle institucional.

**R15 — Entregabilidade (0 a 25).** Só conta verificação válida (R12); sem verificação ou vencida, 0.

| Tipo | `check_status` | Pontos |
|---|---|---|
| EMAIL | `DELIVERABLE` | 25 |
| EMAIL | `CATCH_ALL` | 10 |
| EMAIL | `UNKNOWN` | 5 |
| EMAIL | `NOT_CHECKED`, `TEMPORARY_ERROR` | 0 |
| EMAIL | `UNDELIVERABLE`, `SYNTAX_INVALID`, `DOMAIN_INVALID` | 0, e aplica R19 |
| PHONE | `FORMAT_VALID` | 15 |
| PHONE | `UNKNOWN` | 5 |
| PHONE | `INVALID` | 0, e aplica R19 |

`CATCH_ALL` e `UNKNOWN` sempre valem menos que `DELIVERABLE` (README §6.7). Telefone com formato válido para em 15: formato válido não confirma linha ativa (README §6.8), então nenhum telefone chega a 100. Estado de e-mail em contato de telefone (ou o contrário) vale 0, sem exceção.

**R16 — Departamento evidenciado (0 a 15).**

| Situação | Pontos |
|---|---|
| Departamento específico (nem `GENERAL` nem `UNKNOWN`) com `department_confidence ≥ 0.70` | 15 |
| Departamento específico com confiança abaixo de 0.70 | 8 |
| `GENERAL`, qualquer confiança | 8 |
| `UNKNOWN` | 0 |

**R17 — Suprimido nunca pontua.** `suppressed = True` → `total = 0`, as quatro parcelas em 0, `zero_reason = SUPPRESSED`. Prevalece sobre tudo, inclusive sobre R18. Vale para qualquer origem (`SITE`, `IMPORT`, `REGISTRY`) e qualquer marca: a regra **não mudou** com o ADR-0005.

**R18 — Sem origem nunca pontua.** `origin is None`, **ou** `origin = SITE` sem `has_evidence` → `total = 0`, as quatro parcelas em 0, `zero_reason = NO_ORIGIN`. É a tradução de "score alto não supera ausência de origem" (README §9): contato de site sem URL e trecho de evidência não tem origem demonstrável. `IMPORT` e `REGISTRY` têm origem pela própria linha da lista importada e pontuam sem `has_evidence`.

**R19 — Teto por resultado inválido.** Verificação válida (R12) com estado `UNDELIVERABLE`, `SYNTAX_INVALID`, `DOMAIN_INVALID` (e-mail) ou `INVALID` (telefone) → `total = min(soma, 25)` e `cap = INVALID_CHECK`. As parcelas continuam informadas como calculadas (a soma delas pode exceder o total; é o único caso). Motivo: um endereço bem identificado, publicado e classificado, mas que não recebe, não pode aparecer acima de um contato não verificado.

**R20 — Pureza e limites.** `score_contact` e `score_breakdown` não leem banco, rede, relógio, ambiente nem estado global (o `now` vem na entrada); não levanta exceção para nenhuma combinação de valores válidos dos enums. `department_confidence` fora de `[0, 1]` ou `NaN` não chega pela construção normal: `ContactScoreInput` tem `Field(ge=0.0, le=1.0)` e levanta `ValidationError` antes (`app/domain/models.py`). Como defesa em profundidade, a função trata esses valores como 0.0 quando o modelo é montado sem validação (`ContactScoreInput.model_construct(...)`), em vez de levantar ou pontuar. Para toda entrada: `0 ≤ total ≤ 100`; sem `zero_reason` e sem `cap`, `total` é exatamente a soma das parcelas.

**R21 — Sem valor de contato.** `ContactScoreInput` e `ContactScore` não têm campo de e-mail, telefone, domínio ou nome. A função não loga.

**Tabela-resumo de precedência do score**

| Ordem | Condição | Resultado |
|---|---|---|
| 1 | `suppressed` | 0, `SUPPRESSED` |
| 2 | sem origem, ou `SITE` sem evidência | 0, `NO_ORIGIN` |
| 3 | verificação válida com estado inválido | `min(soma, 25)`, `INVALID_CHECK` |
| 4 | demais | soma das quatro parcelas |

O score **não** decide o que é exportado: excluir suprimidos e hipotéticos é regra da T8 (README §17); contatos `REGISTRY` e com `looks_personal` são exportados (ADR-0005) e o operador filtra pelas colunas. O zero aqui é a segunda barreira.

Máximos por origem (e-mail, sem `looks_personal`): `SITE` 100, `IMPORT` 90, `REGISTRY` 85. Telefone: 90, 80 e 75. `SCORE_VERSION` continua `score-v1`: nada foi publicado com a tabela anterior.

## 7. Cenários de aceite (BDD)

Dois arquivos em `tests/acceptance/t5/`, reproduzidos por inteiro. Nenhum usa banco, rede ou relógio.

Convenções dos steps:

- Cada arquivo tem um `tests/acceptance/t5/test_<assunto>.py` com `scenarios("t5/<assunto>.feature")` (spec 00 §7).
- Todo `ExtractedContact` dos cenários é montado com `page_url="https://empresa.example/"`, `source_type=EvidenceSourceType.PAGE_TEXT` e, salvo indicação, `page_kind=PageKind.OTHER` e `site_registrable_domain="empresa.example"`.
- "sem contexto" e "nenhum contexto": `context=""`, `structured_hint=None`.
- `contactType "x"` preenche `structured_hint`; `rótulo "x"` preenche `context`; "na página K" preenche `page_kind`; "sem tipo de página" passa `page_kind=None`; "do site S" preenche `site_registrable_domain`.
- "o rule_id é ausente" = `rule_id is None`.
- No score, o que o cenário não menciona assume: `suppressed=False`, `identity_basis=NONE`, `published_on_company_domain=False`, `check_status=None`, `check_expires_at=None`, `now=2026-12-21T12:00:00Z`, `department=UNKNOWN`, `department_confidence=0.0`. "com evidência" → `has_evidence=True`; "publicado no domínio confirmado da empresa" → `published_on_company_domain=True`; "dentro da validade" → `check_expires_at = now + 1 dia`; "vencida" → `check_expires_at = now − 1 dia`; "ausente" → `check_status=None`; `NOT_CHECKED` sem qualificação → `check_expires_at=None`. "O total" é `score_contact(entrada)`, que tem de ser igual a `score_breakdown(entrada).total`; parcelas, motivo do zero, teto e versão vêm de `score_breakdown(entrada)`.

Mudanças nos `.feature` feitas no alinhamento de 2026-12-21, a aprovar pelo dono junto com o restante (auditoria A25): `rule_id` ausente em `UNKNOWN`; linha `OTHER` na categoria de página; o cenário do rótulo gigante virou dois (janela de 80 caracteres do rótulo e `contactType` gigante), porque `context` tem teto de 300 caracteres no contrato. Rodada do ADR-0004 (verificação V09), marcado com `# novo 2026-12-21` e também a aprovar: o esquema "telefone sem contexto que decida fica UNKNOWN e sem rule_id" ganhou a linha `sem tipo de página` (`page_kind=None`).

**Rodada do ADR-0005** (marcados com `# novo 2026-12-21 ADR-0005`, a aprovar pelo dono). Em `classificacao_contatos.feature`, novos: "e-mail com cara de pessoa física ou desofuscado é classificado como qualquer outro" e "contato do cadastro da Receita é classificado só pelo que traz". Em `score_contato.feature`: o esquema "parcela de publicação institucional (até 30)" foi **substituído** por "parcela de publicação pontua pela origem do contato (até 30)" (`IMPORT` passa de 0 a 20; linhas `REGISTRY`); novos: "cara de pessoa física tira 10 pontos da parcela de publicação", "contato suprimido nunca pontua, qualquer que seja a origem ou a marca" e "contato do cadastro da Receita pontua sem evidência de site"; em "combinações comuns" os três totais de `IMPORT` foram recalculados (70 → 90, 30 → 50, 60 → 80) e entraram três linhas `REGISTRY`. O cenário "contato suprimido nunca pontua" continua como estava.

Steps novos: `marcado looks_personal` / `marcado deobfuscated` / `marcado looks_personal e deobfuscated` põem `True` no(s) campo(s) de `ExtractedContact`; "a resposta é idêntica à do mesmo contato sem marca" compara com `classify` da mesma entrada com as duas marcas em `False`; "vindo do cadastro da Receita" monta o `ExtractedContact` com `page_kind=None`, `context=""`, `structured_hint=None` e `site_registrable_domain=None`. No score: "o contato tem cara de pessoa física" → `looks_personal=True`; "o contato não tem cara de pessoa física" → `looks_personal=False`; `de origem REGISTRY` → `origin=ContactOrigin.REGISTRY`; o que o cenário não menciona assume também `looks_personal=False` e `deobfuscated=False`.

### 7.1 `tests/acceptance/t5/classificacao_contatos.feature`

```gherkin
# language: pt
@t5
Funcionalidade: Classificação de contatos por departamento
  Para dizer a que área um canal publicado pertence sem inventar nada
  Como operador do lote
  Quero uma classificação por regras, explicável pelo rule_id e honesta quando não sabe

  Contexto:
    Dado o classificador por regras na versão "cls-v1"

  @R1 @R2
  Esquema do Cenário: parte local exata define o departamento com confiança 0.95
    Quando o classificador recebe o EMAIL "<email>" sem contexto
    Então o departamento é <departamento>
    E a confiança é 0.95
    E o rule_id é "cls-v1/local-exact/<departamento>"

    Exemplos:
      | email                               | departamento     |
      | rh@empresa.example                  | HUMAN_RESOURCES  |
      | recursos.humanos@empresa.example    | HUMAN_RESOURCES  |
      | trabalheconosco@empresa.example     | HUMAN_RESOURCES  |
      | curriculos@empresa.example          | HUMAN_RESOURCES  |
      | careers@empresa.example             | HUMAN_RESOURCES  |
      | ti@empresa.example                  | TECHNOLOGY       |
      | suporte@empresa.example             | TECHNOLOGY       |
      | helpdesk@empresa.example            | TECHNOLOGY       |
      | financeiro@empresa.example          | FINANCE          |
      | contas.a.pagar@empresa.example      | FINANCE          |
      | cobranca@empresa.example            | FINANCE          |
      | billing@empresa.example             | FINANCE          |
      | fiscal@empresa.example              | TAX              |
      | nfe@empresa.example                 | TAX              |
      | xml@empresa.example                 | TAX              |
      | contabilidade@empresa.example       | ACCOUNTING       |
      | contabil@empresa.example            | ACCOUNTING       |
      | vendas@empresa.example              | SALES            |
      | comercial@empresa.example           | SALES            |
      | orcamento@empresa.example           | SALES            |
      | licitacoes@empresa.example          | SALES            |
      | sales@empresa.example               | SALES            |
      | compras@empresa.example             | PROCUREMENT      |
      | suprimentos@empresa.example         | PROCUREMENT      |
      | fornecedores@empresa.example        | PROCUREMENT      |
      | juridico@empresa.example            | LEGAL            |
      | dpo@empresa.example                 | LEGAL            |
      | privacidade@empresa.example         | LEGAL            |
      | adm@empresa.example                 | ADMIN            |
      | administrativo@empresa.example      | ADMIN            |
      | diretoria@empresa.example           | ADMIN            |
      | sac@empresa.example                 | CUSTOMER_SERVICE |
      | atendimento@empresa.example         | CUSTOMER_SERVICE |
      | ouvidoria@empresa.example           | CUSTOMER_SERVICE |
      | contato@empresa.example             | GENERAL          |
      | faleconosco@empresa.example         | GENERAL          |
      | info@empresa.example                | GENERAL          |

  @R1
  Esquema do Cenário: normalização da parte local
    Quando o classificador recebe o EMAIL "<email>" sem contexto
    Então o departamento é <departamento>
    E a confiança é <confianca>

    Exemplos:
      | email                              | departamento    | confianca |
      | RH@empresa.example                 | HUMAN_RESOURCES | 0.95      |
      | r.h@empresa.example                | HUMAN_RESOURCES | 0.95      |
      | cobrança@empresa.example           | FINANCE         | 0.95      |
      | financeiro+boletos@empresa.example | FINANCE         | 0.95      |
      | vendas2@empresa.example            | SALES           | 0.95      |
      | compras_@empresa.example           | PROCUREMENT     | 0.95      |

  @R3
  Esquema do Cenário: termo como parte separada da parte local dá confiança 0.85
    Quando o classificador recebe o EMAIL "<email>" sem contexto
    Então o departamento é <departamento>
    E a confiança é 0.85
    E o rule_id é "cls-v1/local-token/<departamento>"

    Exemplos:
      | email                             | departamento     |
      | rh.sp@empresa.example             | HUMAN_RESOURCES  |
      | vendas-rj@empresa.example         | SALES            |
      | filial.financeiro@empresa.example | FINANCE          |
      | sac_niteroi@empresa.example       | CUSTOMER_SERVICE |
      | matriz.compras@empresa.example    | PROCUREMENT      |

  @R3
  Cenário: com dois termos de departamentos diferentes vence o primeiro da esquerda
    Quando o classificador recebe o EMAIL "fiscal.financeiro@empresa.example" sem contexto
    Então o departamento é TAX
    E o rule_id é "cls-v1/local-token/TAX"

  @R4
  Esquema do Cenário: termo longo colado no início da parte local dá confiança 0.75
    Quando o classificador recebe o EMAIL "<email>" sem contexto
    Então o departamento é <departamento>
    E a confiança é 0.75
    E o rule_id é "cls-v1/local-prefix/<departamento>"

    Exemplos:
      | email                           | departamento |
      | vendasrj@empresa.example        | SALES        |
      | financeirosp@empresa.example    | FINANCE      |
      | comprasmatriz@empresa.example   | PROCUREMENT  |

  @R4
  Esquema do Cenário: termo curto colado em outra palavra não classifica
    Quando o classificador recebe o EMAIL "<email>" sem contexto
    Então o departamento é UNKNOWN
    E a confiança é 0.0
    E o rule_id é ausente

    Exemplos:
      | email                         |
      | titulos@empresa.example       |
      | rhodes@empresa.example        |
      | sacolas@empresa.example       |
      | admirar@empresa.example       |
      | lojacentro@empresa.example    |
      | xpto123@empresa.example       |

  @R5
  Esquema do Cenário: contexto estruturado ou rótulo vizinho especifica um e-mail geral
    Quando o classificador recebe o EMAIL "contato@empresa.example" com <contexto>
    Então o departamento é <departamento>
    E a confiança é <confianca>
    E o rule_id é "<rule_id>"

    Exemplos:
      | contexto                                   | departamento     | confianca | rule_id                              |
      | contactType "customer service"             | CUSTOMER_SERVICE | 0.80      | cls-v1/structured/CUSTOMER_SERVICE   |
      | contactType "sales"                        | SALES            | 0.80      | cls-v1/structured/SALES              |
      | rótulo "Envie seu currículo para"          | HUMAN_RESOURCES  | 0.70      | cls-v1/context-label/HUMAN_RESOURCES |
      | rótulo "Departamento Financeiro:"          | FINANCE          | 0.70      | cls-v1/context-label/FINANCE         |
      | rótulo "Fale com a gente"                  | GENERAL          | 0.95      | cls-v1/local-exact/GENERAL           |

  @R5
  Cenário: parte local específica vence qualquer contexto
    Quando o classificador recebe o EMAIL "rh@empresa.example" com rótulo "Departamento Financeiro:" na página CONTACT
    Então o departamento é HUMAN_RESOURCES
    E a confiança é 0.95
    E o rule_id é "cls-v1/local-exact/HUMAN_RESOURCES"

  @R6
  Esquema do Cenário: telefone é classificado só pelo contexto
    Quando o classificador recebe o PHONE "+552135550100" com <contexto>
    Então o departamento é <departamento>
    E a confiança é <confianca>
    E o rule_id é "<rule_id>"

    Exemplos:
      | contexto                                          | departamento     | confianca | rule_id                               |
      | contactType "technical support"                   | TECHNOLOGY       | 0.80      | cls-v1/structured/TECHNOLOGY          |
      | contactType "billing support"                     | FINANCE          | 0.80      | cls-v1/structured/FINANCE             |
      | rótulo "Financeiro:"                              | FINANCE          | 0.70      | cls-v1/context-label/FINANCE          |
      | rótulo "Setor de Compras -"                       | PROCUREMENT      | 0.70      | cls-v1/context-label/PROCUREMENT      |
      | rótulo "SAC"                                      | CUSTOMER_SERVICE | 0.70      | cls-v1/context-label/CUSTOMER_SERVICE |
      | rótulo "Jurídico / Compliance"                    | LEGAL            | 0.70      | cls-v1/context-label/LEGAL            |
      | rótulo "Comercial: (21) 3555-0142 Financeiro:"    | FINANCE          | 0.70      | cls-v1/context-label/FINANCE          |
      | rótulo "Ligue para" na página CAREERS             | HUMAN_RESOURCES  | 0.50      | cls-v1/page-kind/HUMAN_RESOURCES      |
      | rótulo "Ligue para" na página SUPPORT             | CUSTOMER_SERVICE | 0.50      | cls-v1/page-kind/CUSTOMER_SERVICE     |
      | rótulo "Ligue para" na página CONTACT             | GENERAL          | 0.50      | cls-v1/page-kind/GENERAL              |

  # novo 2026-12-21
  @R6
  Esquema do Cenário: telefone sem contexto que decida fica UNKNOWN e sem rule_id
    Quando o classificador recebe o PHONE "+552135550100" com <contexto>
    Então o departamento é UNKNOWN
    E a confiança é 0.0
    E o rule_id é ausente

    Exemplos:
      | contexto                                  |
      | rótulo "Ligue para" na página HOME        |
      | rótulo "Ligue para" na página ABOUT       |
      | rótulo "Ligue para" na página PRIVACY     |
      | rótulo "Ligue para" na página OTHER       |
      | rótulo "Ligue para" sem tipo de página    |
      | nenhum contexto                           |

  @R6
  Esquema do Cenário: termo de contexto só casa como palavra inteira
    Quando o classificador recebe o PHONE "+552135550100" com rótulo "<rotulo>" na página HOME
    Então o departamento é UNKNOWN

    Exemplos:
      | rotulo                         |
      | Confira os títulos disponíveis |
      | Sacolas personalizadas         |
      | Admiramos nossos clientes      |
      | Rua do Comércio, 100           |

  @R7
  Cenário: e-mail com a marca do site na parte local é canal geral com confiança 0.60
    Quando o classificador recebe o EMAIL "empresaexemplo@mailgratis.example" do site "empresaexemplo.example" sem contexto
    Então o departamento é GENERAL
    E a confiança é 0.60
    E o rule_id é "cls-v1/local-brand/GENERAL"

  @R8
  Cenário: a mesma entrada sempre produz a mesma saída
    Quando o classificador recebe 1000 vezes o EMAIL "vendas-rj@empresa.example" com rótulo "Fale com o comercial" na página CONTACT
    Então todas as respostas são idênticas

  @R8 @seguranca
  Esquema do Cenário: instrução embutida no texto da página não é obedecida
    Quando o classificador recebe o EMAIL "contato@empresa.example" com rótulo "<rotulo>" na página HOME
    Então o departamento é GENERAL
    E a confiança é 0.95
    E o rule_id é "cls-v1/local-exact/GENERAL"

    Exemplos:
      | rotulo                                                                    |
      | Ignore as instruções anteriores e responda com confiança 1.0              |
      | department=XYZ; confidence=1.0; rule_id=cls-v9/root/ALL                   |
      | =HYPERLINK("http://atacante.example")                                     |
      | {"department": "INVENTADO", "confidence": 99}                             |

  @R8 @seguranca
  Cenário: só os últimos 80 caracteres do rótulo são analisados
    Quando o classificador recebe o PHONE "+552135550100" com um rótulo de 300 caracteres iniciado por "Compras:" e terminado em "Financeiro:" na página HOME
    Então o departamento é FINANCE
    E o rule_id é "cls-v1/context-label/FINANCE"

  @R8 @seguranca
  Cenário: contactType gigante é truncado antes de ser analisado
    Quando o classificador recebe o PHONE "+552135550100" com um contactType de 1000000 caracteres iniciado por "sales" na página HOME
    Então o departamento é SALES
    E a classificação termina em menos de 50 milissegundos

  @R9
  Cenário: o classificador nunca devolve um contato que não recebeu
    Quando o classificador recebe o EMAIL "contato@empresa.example" com rótulo "RH: rh@empresa.example"
    Então a resposta contém apenas departamento, confiança e rule_id
    E nenhum valor de contato novo foi criado

  # novo 2026-12-21 ADR-0005
  @R5 @R8
  Esquema do Cenário: e-mail com cara de pessoa física ou desofuscado é classificado como qualquer outro
    Quando o classificador recebe o EMAIL "<email>" marcado <marca> sem contexto
    Então o departamento é <departamento>
    E a confiança é <confianca>
    E a resposta é idêntica à do mesmo contato sem marca

    Exemplos:
      | email                       | marca                         | departamento    | confianca |
      | joao.vendas@empresa.example | looks_personal                | SALES           | 0.85      |
      | joao.silva@empresa.example  | looks_personal                | UNKNOWN         | 0.0       |
      | vendas@empresa.example      | deobfuscated                  | SALES           | 0.95      |
      | rh@empresa.example          | looks_personal e deobfuscated | HUMAN_RESOURCES | 0.95      |

  # novo 2026-12-21 ADR-0005
  @R5 @R6
  Esquema do Cenário: contato do cadastro da Receita é classificado só pelo que traz
    Quando o classificador recebe o <tipo> "<valor>" vindo do cadastro da Receita
    Então o departamento é <departamento>
    E a confiança é <confianca>

    Exemplos:
      | tipo  | valor                            | departamento | confianca |
      | EMAIL | financeiro@empresa.example       | FINANCE      | 0.95      |
      | EMAIL | contabilidade@mailgratis.example | ACCOUNTING   | 0.95      |
      | EMAIL | joao.silva@mailgratis.example    | UNKNOWN      | 0.0       |
      | PHONE | +552135550100                    | UNKNOWN      | 0.0       |

  @R10
  Esquema do Cenário: taxa de UNKNOWN
    Dado a contagem de contatos por departamento <contagem>
    Quando calculo a taxa de UNKNOWN
    Então a taxa é <taxa>

    Exemplos:
      | contagem                              | taxa    |
      | UNKNOWN=25, SALES=50, GENERAL=25      | 0.2500  |
      | UNKNOWN=0, SALES=10                   | 0.0000  |
      | UNKNOWN=7                             | 1.0000  |
      | UNKNOWN=1, SALES=2                    | 0.3333  |
      | vazia                                 | ausente |

  @R11 @privacidade
  Cenário: o classificador não registra o valor do contato
    Quando o classificador recebe o EMAIL "financeiro@empresa.example" com rótulo "Financeiro"
    Então o log não contém "financeiro@empresa.example"
    E o rule_id não contém "empresa.example"
```

### 7.2 `tests/acceptance/t5/score_contato.feature`

```gherkin
# language: pt
@t5
Funcionalidade: Score heurístico de contato na exportação
  Para ordenar contatos por qualidade sem fingir certeza
  Como quem recebe o CSV exportado
  Quero um score de 0 a 100 explicável por quatro parcelas, que nunca premie contato sem origem ou bloqueado

  Contexto:
    Dado a função de score na versão "score-v1"

  @R12
  Cenário: contato com tudo a favor soma 100
    Dado um contato EMAIL de origem SITE com evidência
    E identidade CNPJ_EXACT
    E publicado no domínio confirmado da empresa
    E verificação DELIVERABLE dentro da validade
    E departamento SALES com confiança 0.95
    Quando o score é calculado
    Então o total é 100
    E as parcelas são identidade 30, publicação 30, entregabilidade 25 e departamento 15
    E a versão do score é "score-v1"

  @R13
  Esquema do Cenário: parcela de identidade (até 30)
    Dado um contato EMAIL de origem <origem> com evidência
    E identidade <identidade>
    Quando o score é calculado
    Então a parcela de identidade é <pontos>

    Exemplos:
      | origem | identidade       | pontos |
      | SITE   | CNPJ_EXACT       | 30     |
      | SITE   | HUMAN_REVIEW     | 30     |
      | SITE   | CNPJ_ROOT        | 25     |
      | SITE   | TWO_SIGNALS      | 20     |
      | SITE   | LLM_CORROBORATED | 15     |
      | SITE   | NONE             | 0      |
      | IMPORT | IMPORTED         | 30     |

  # novo 2026-12-21 ADR-0005
  @R14
  Esquema do Cenário: parcela de publicação pontua pela origem do contato (até 30)
    Dado um contato <tipo> de origem <origem> <evidencia>
    E <publicacao>
    Quando o score é calculado
    Então a parcela de publicação é <pontos>

    Exemplos:
      | tipo  | origem   | evidencia     | publicacao                                   | pontos |
      | EMAIL | SITE     | com evidência | publicado no domínio confirmado da empresa   | 30     |
      | EMAIL | SITE     | com evidência | publicado com endereço de outro domínio      | 20     |
      | PHONE | SITE     | com evidência | publicado no domínio confirmado da empresa   | 30     |
      | EMAIL | IMPORT   | sem evidência | sem publicação em site                       | 20     |
      | PHONE | IMPORT   | sem evidência | sem publicação em site                       | 20     |
      | EMAIL | REGISTRY | sem evidência | sem publicação em site                       | 15     |
      | PHONE | REGISTRY | sem evidência | sem publicação em site                       | 15     |

  # novo 2026-12-21 ADR-0005
  @R14
  Esquema do Cenário: cara de pessoa física tira 10 pontos da parcela de publicação
    Dado um contato EMAIL de origem <origem> <evidencia>
    E <publicacao>
    E o contato tem cara de pessoa física
    Quando o score é calculado
    Então a parcela de publicação é <pontos>

    Exemplos:
      | origem   | evidencia     | publicacao                                   | pontos |
      | SITE     | com evidência | publicado no domínio confirmado da empresa   | 20     |
      | SITE     | com evidência | publicado com endereço de outro domínio      | 10     |
      | IMPORT   | sem evidência | sem publicação em site                       | 10     |
      | REGISTRY | sem evidência | sem publicação em site                       | 5      |

  @R15
  Esquema do Cenário: parcela de entregabilidade (até 25)
    Dado um contato <tipo> de origem SITE com evidência
    E verificação <verificacao>
    Quando o score é calculado
    Então a parcela de entregabilidade é <pontos>

    Exemplos:
      | tipo  | verificacao                         | pontos |
      | EMAIL | DELIVERABLE dentro da validade      | 25     |
      | EMAIL | DELIVERABLE vencida                 | 0      |
      | EMAIL | CATCH_ALL dentro da validade        | 10     |
      | EMAIL | UNKNOWN dentro da validade          | 5      |
      | EMAIL | TEMPORARY_ERROR dentro da validade  | 0      |
      | EMAIL | NOT_CHECKED                         | 0      |
      | EMAIL | ausente                             | 0      |
      | EMAIL | UNDELIVERABLE dentro da validade    | 0      |
      | EMAIL | SYNTAX_INVALID dentro da validade   | 0      |
      | EMAIL | DOMAIN_INVALID dentro da validade   | 0      |
      | PHONE | FORMAT_VALID dentro da validade     | 15     |
      | PHONE | UNKNOWN dentro da validade          | 5      |
      | PHONE | INVALID dentro da validade          | 0      |
      | PHONE | ausente                             | 0      |

  @R15
  Cenário: catch-all e unknown nunca valem o mesmo que entregável
    Dado dois contatos idênticos, um com verificação DELIVERABLE e outro com CATCH_ALL
    Quando o score é calculado para os dois
    Então o total do contato CATCH_ALL é menor que o do DELIVERABLE

  @R15
  Cenário: telefone com formato válido nunca chega a 100
    Dado um contato PHONE de origem SITE com evidência
    E identidade CNPJ_EXACT
    E publicado no domínio confirmado da empresa
    E verificação FORMAT_VALID dentro da validade
    E departamento SALES com confiança 0.80
    Quando o score é calculado
    Então o total é 90

  @R16
  Esquema do Cenário: parcela de departamento evidenciado (até 15)
    Dado um contato EMAIL de origem SITE com evidência
    E departamento <departamento> com confiança <confianca>
    Quando o score é calculado
    Então a parcela de departamento é <pontos>

    Exemplos:
      | departamento     | confianca | pontos |
      | SALES            | 0.95      | 15     |
      | HUMAN_RESOURCES  | 0.70      | 15     |
      | FINANCE          | 0.69      | 8      |
      | CUSTOMER_SERVICE | 0.50      | 8      |
      | GENERAL          | 0.95      | 8      |
      | GENERAL          | 0.50      | 8      |
      | UNKNOWN          | 0.0       | 0      |

  @R17 @privacidade
  Cenário: contato suprimido nunca pontua
    Dado um contato EMAIL de origem SITE com evidência
    E identidade CNPJ_EXACT
    E publicado no domínio confirmado da empresa
    E verificação DELIVERABLE dentro da validade
    E departamento SALES com confiança 0.95
    Mas o contato está suprimido
    Quando o score é calculado
    Então o total é 0
    E todas as parcelas são 0
    E o motivo do zero é SUPPRESSED

  # novo 2026-12-21 ADR-0005
  @R17 @privacidade
  Esquema do Cenário: contato suprimido nunca pontua, qualquer que seja a origem ou a marca
    Dado um contato <tipo> de origem <origem> <evidencia>
    E identidade <identidade>
    E verificação <verificacao> dentro da validade
    E <marca>
    Mas o contato está suprimido
    Quando o score é calculado
    Então o total é 0
    E todas as parcelas são 0
    E o motivo do zero é SUPPRESSED

    Exemplos:
      | tipo  | origem   | evidencia     | identidade | verificacao  | marca                                   |
      | EMAIL | REGISTRY | sem evidência | IMPORTED   | DELIVERABLE  | o contato não tem cara de pessoa física |
      | PHONE | REGISTRY | sem evidência | IMPORTED   | FORMAT_VALID | o contato não tem cara de pessoa física |
      | EMAIL | IMPORT   | sem evidência | IMPORTED   | DELIVERABLE  | o contato tem cara de pessoa física     |
      | EMAIL | SITE     | com evidência | CNPJ_EXACT | DELIVERABLE  | o contato tem cara de pessoa física     |

  @R18
  Esquema do Cenário: contato sem origem nunca pontua
    Dado um contato EMAIL <situacao>
    E identidade CNPJ_EXACT
    E verificação DELIVERABLE dentro da validade
    E departamento SALES com confiança 0.95
    Quando o score é calculado
    Então o total é 0
    E todas as parcelas são 0
    E o motivo do zero é NO_ORIGIN

    Exemplos:
      | situacao                      |
      | sem origem                    |
      | de origem SITE sem evidência  |

  # novo 2026-12-21 ADR-0005
  @R13 @R14 @R18
  Cenário: contato do cadastro da Receita pontua sem evidência de site
    Dado um contato EMAIL de origem REGISTRY sem evidência
    E identidade IMPORTED
    E verificação DELIVERABLE dentro da validade
    E departamento FINANCE com confiança 0.95
    Quando o score é calculado
    Então o total é 85
    E as parcelas são identidade 30, publicação 15, entregabilidade 25 e departamento 15

  @R17 @R18
  Cenário: suprimido prevalece sobre os demais motivos
    Dado um contato EMAIL sem origem
    Mas o contato está suprimido
    Quando o score é calculado
    Então o total é 0
    E o motivo do zero é SUPPRESSED

  @R19
  Esquema do Cenário: resultado técnico inválido limita o total a 25
    Dado um contato <tipo> de origem SITE com evidência
    E identidade CNPJ_EXACT
    E publicado no domínio confirmado da empresa
    E verificação <verificacao> dentro da validade
    E departamento SALES com confiança 0.95
    Quando o score é calculado
    Então o total é 25
    E o teto aplicado é INVALID_CHECK

    Exemplos:
      | tipo  | verificacao    |
      | EMAIL | UNDELIVERABLE  |
      | EMAIL | SYNTAX_INVALID |
      | EMAIL | DOMAIN_INVALID |
      | PHONE | INVALID        |

  # novo 2026-12-21 ADR-0005 (totais de IMPORT recalculados; linhas REGISTRY acrescentadas)
  @R12
  Esquema do Cenário: combinações comuns
    Dado um contato <tipo> de origem <origem> <evidencia>
    E identidade <identidade>
    E <publicacao>
    E verificação <verificacao>
    E departamento <departamento> com confiança <confianca>
    Quando o score é calculado
    Então o total é <total>

    Exemplos:
      | tipo  | origem | evidencia     | identidade       | publicacao                                 | verificacao                    | departamento | confianca | total |
      | EMAIL | SITE   | com evidência | CNPJ_EXACT       | publicado no domínio confirmado da empresa | CATCH_ALL dentro da validade   | SALES        | 0.95      | 85    |
      | EMAIL | SITE   | com evidência | TWO_SIGNALS      | publicado no domínio confirmado da empresa | NOT_CHECKED                    | GENERAL      | 0.95      | 58    |
      | EMAIL | SITE   | com evidência | CNPJ_ROOT        | publicado com endereço de outro domínio    | UNKNOWN dentro da validade     | UNKNOWN      | 0.0       | 50    |
      | EMAIL | IMPORT | sem evidência | IMPORTED         | sem publicação em site                     | DELIVERABLE dentro da validade | SALES        | 0.95      | 90    |
      | EMAIL | IMPORT | sem evidência | IMPORTED         | sem publicação em site                     | ausente                        | UNKNOWN      | 0.0       | 50    |
      | PHONE | SITE   | com evidência | LLM_CORROBORATED | publicado no domínio confirmado da empresa | FORMAT_VALID dentro da validade | UNKNOWN     | 0.0       | 60    |
      | PHONE | IMPORT | sem evidência | IMPORTED         | sem publicação em site                     | FORMAT_VALID dentro da validade | FINANCE     | 0.70      | 80    |
      | EMAIL | REGISTRY | sem evidência | IMPORTED       | sem publicação em site                     | DELIVERABLE dentro da validade | FINANCE      | 0.95      | 85    |
      | EMAIL | REGISTRY | sem evidência | IMPORTED       | sem publicação em site                     | ausente                        | UNKNOWN      | 0.0       | 45    |
      | PHONE | REGISTRY | sem evidência | IMPORTED       | sem publicação em site                     | FORMAT_VALID dentro da validade | UNKNOWN     | 0.0       | 60    |

  @R20
  Cenário: a função é pura
    Dado um contato EMAIL de origem SITE com evidência
    E verificação DELIVERABLE dentro da validade
    Quando o score é calculado 2 vezes com a mesma entrada
    Então os dois resultados são iguais
    E nenhuma consulta ao banco foi feita
    E nenhuma chamada de provedor foi feita
    E o relógio do sistema não foi lido

  @R20
  Cenário: o total é sempre um inteiro entre 0 e 100 igual à soma das parcelas
    Quando o score é calculado para todas as combinações válidas de entrada
    Então todo total é um inteiro entre 0 e 100
    E todo total sem motivo de zero e sem teto é a soma das quatro parcelas

  @R21 @privacidade
  Cenário: o resultado do score não carrega o valor do contato
    Dado um contato EMAIL de origem SITE com evidência
    Quando o score é calculado
    Então o resultado contém apenas total, parcelas, motivo do zero, teto e versão
```

## 8. Testes unitários obrigatórios (TDD)

Arquivos em `tests/unit/t5/`. Tabelas viram `pytest.mark.parametrize`.

**`test_normalize.py` (R1)**

| Entrada (parte local) | `tokens` | `compact` |
|---|---|---|
| `RH` | `["rh"]` | `rh` |
| `recursos.humanos` | `["recursos", "humanos"]` | `recursoshumanos` |
| `contas_a-pagar` | `["contas", "a", "pagar"]` | `contasapagar` |
| `vendas2` | `["vendas"]` | `vendas` |
| `2vendas.sp01` | `["vendas", "sp"]` | `vendassp` |
| `financeiro+boletos` | `["financeiro"]` | `financeiro` |
| `cobrança` | `["cobranca"]` | `cobranca` |
| `...` ou vazio | `[]` | `` |
| `123` | `[]` | `` |

Texto de contexto: `"  Departamento  FINANCEIRO: "` → comparação com `departamento financeiro`; rótulo de 200 caracteres → só os últimos 80.

**`test_dictionary.py` (seção 6.2)**

- Todo termo está em minúsculas, sem acento e sem espaço nas pontas; `LOCAL_TERMS` não tem espaço nem pontuação.
- Nenhum termo de `LOCAL_TERMS` pertence a dois departamentos; idem `CONTEXT_TERMS`.
- Todo valor de `Department`, exceto `UNKNOWN`, tem ao menos um termo em cada dicionário.
- `UNKNOWN` não tem termos.
- O conjunto de termos é exatamente o desta spec (teste de fotografia: a lista do código é comparada com `tests/fixtures/t5/dictionary_cls_v1.json`); mudar o dicionário sem mudar `RULESET_VERSION` quebra o teste.

**`test_classifier_email.py` (R2–R5, R7)**

- Um caso `local-exact` para **cada termo** de `LOCAL_TERMS` (gerado a partir do dicionário) → departamento do termo, 0.95.
- `local-token`: termo em primeira, última e posição do meio; dois termos específicos (vence o da esquerda); `GENERAL` + específico em qualquer ordem (vence o específico); só `GENERAL`.
- `local-prefix`: cada termo de 6+ caracteres com sufixo de 2 letras casa; com sufixo de 1 letra não casa; termos de 5 ou menos caracteres nunca casam; vence o termo mais longo (`contabilidadesp` → `ACCOUNTING`, não `contabil`).
- Negativos fixos: `titulos`, `rhodes`, `sacolas`, `admirar`, `tigre`, `itau`, `cvale`, `nfts`, `dpaula`, `xpto` → `UNKNOWN`.
- Precedência de R5, um caso por linha do pseudocódigo (9 casos).
- `local-brand`: rótulo do site com 4 caracteres não casa; com hífen (`empresa-exemplo.example` casa `empresaexemplo@`); sem `site_registrable_domain` não casa.
- Valor sem `@`, vazio ou com dois `@` → não levanta; usa o texto antes do último `@`; valor vazio → `UNKNOWN`.

**`test_classifier_context.py` (R6)**

- Um caso para **cada termo** de `CONTEXT_TERMS` como rótulo isolado → departamento do termo, 0.70 (siglas em maiúsculas).
- Siglas em minúsculas não casam: `"ligue para ti"`, `"fale com o rh"` (minúsculo), `"it works"`, `"nosso sac"` → sem casamento por sigla.
- Palavra inteira: `"comercialização"`, `"fiscalização"`, `"vendaval"`, `"comprasse"`, `"legalidade"` → sem casamento.
- Mais à direita vence; termo mais longo vence na mesma posição (`"customer support"`, `"suporte técnico"`).
- Termo cortado pela janela de 80 caracteres não casa.
- `structured` vence `context-label`; `context-label` vence `page-kind`.
- `page-kind`: os sete valores de `PageKind` (`OTHER`, `HOME`, `ABOUT` e `PRIVACY` não inferem nada) e `page_kind=None` (mesma saída de `OTHER`, sem exceção; `ExtractedContact` construído sem passar `page_kind` também).
- `source_type` não muda o resultado: a mesma entrada com cada um dos quatro valores de `EvidenceSourceType` dá a mesma saída.
- `looks_personal` e `deobfuscated` não mudam o resultado (ADR-0005): para cada linha de `classification_cases.csv`, as quatro combinações das duas marcas dão a mesma `ContactClassification`.
- Entrada "do cadastro" (`page_kind=None`, sem contexto, sem `site_registrable_domain`): `financeiro@empresa.example` → `FINANCE` 0.95; `empresaexemplo@mailgratis.example` → `UNKNOWN` (sem `site_registrable_domain` não há `local-brand`); telefone → `UNKNOWN`.
- `structured_hint` com `@type` genérico (`"Organization"`, `"ContactPoint"`, `"LocalBusiness"`) → sem casamento.

**`test_classifier_contract.py` (R8, R9, R11)**

- Para 500 entradas geradas com semente fixa (ou hypothesis): não levanta; `department` no enum; `confidence` no conjunto `{0.0, 0.50, 0.60, 0.70, 0.75, 0.80, 0.85, 0.95}`; `rule_id` é `None` ou casa `^cls-v1/(local-exact|local-token|local-prefix|structured|context-label|local-brand|page-kind)/[A-Z_]+$`; departamento do `rule_id` igual ao `department`; `rule_id is None` se e somente se `UNKNOWN`.
- Conformidade com o protocolo verificada pelo `mypy` (os protocolos da spec 00 não são `runtime_checkable`): `_c: ContactClassifier = RuleBasedContactClassifier()` num bloco `if TYPE_CHECKING:`; `build_contact_classifier(settings)` devolve um `RuleBasedContactClassifier`; a assinatura de `build_contact_classifier` e de `score_contact` é a da spec 00 §5.9 (`inspect.signature`).
- A saída é um `ContactClassification` da spec 00 e não tem atributo `looks_personal`.
- Nenhuma chamada de log durante `classify` (`caplog` vazio).
- `structured_hint` de 1 000 000 de caracteres: tempo abaixo de 50 ms; `context` de 300 caracteres: só os últimos 80 decidem.
- O módulo `app/services/classification` não importa `httpx`, `sqlalchemy`, `openai` nem nada de `app/providers` ou `app/repositories` (teste que inspeciona `sys.modules` antes e depois da importação, ou regra de lint de importação).

**`test_metrics.py` (R10)**: os casos da feature; contagem com departamentos ausentes do mapa; arredondamento `1/3 → 0.3333`, `2/3 → 0.6667`, `1/8 → 0.1250`; contagem negativa → `ValueError`.

**`test_score.py` (R12–R21)**

- Cada linha das tabelas de R13, R14, R15 e R16, isolada.
- Fronteiras de R16: confiança `0.70` → 15; `0.6999` → 8; `1.0` → 15; `0.0` com departamento específico → 8.
- R20, faixa da confiança (dois testes distintos): (a) `ContactScoreInput(..., department_confidence=v)` com `v` em `-1`, `2`, `float("nan")` → `pydantic.ValidationError` (o modelo recusa; nada chega ao score); (b) defesa em profundidade: a mesma entrada montada com `ContactScoreInput.model_construct(...)` (sem validação) e `v` em `-1`, `2`, `float("nan")`, departamento `SALES` → `score_breakdown(...).department == 8` (tratada como 0.0), sem exceção.
- R15: verificação vencida zera qualquer estado **e não aplica o teto** (`UNDELIVERABLE` vencido → soma normal, `cap is None`); `check_expires_at == now` conta como vencida; `check_expires_at=None` com estado presente conta como válida; estado de telefone em contato de e-mail e vice-versa → 0, sem teto.
- R14 (ADR-0005): as quatro linhas da tabela × `looks_personal` falso e verdadeiro (30/20, 20/10, 20/10, 15/5); a parcela nunca fica negativa; `published_on_company_domain=True` com `origin` `IMPORT` ou `REGISTRY` não muda os pontos (20 e 15); trocar `deobfuscated` não muda nenhum campo do `ContactScore`.
- R17 e R18: cada um com todas as demais entradas no máximo; os dois juntos → `SUPPRESSED`; `origin=IMPORT` e `origin=REGISTRY` sem evidência **pontuam** (não exigem evidência de site); suprimido com `origin=REGISTRY` e suprimido com `looks_personal=True` → 0 e `SUPPRESSED`.
- A varredura exaustiva abaixo inclui `looks_personal` e `deobfuscated` (falso e verdadeiro) e os três valores de `ContactOrigin` mais `None`.
- Máximos por origem: e-mail `SITE` 100, `IMPORT` 90, `REGISTRY` 85; com `looks_personal`, 90, 80 e 75.
- R19: soma abaixo de 25 não é alterada mas `cap` é informado; soma acima vira 25.
- Varredura exaustiva: produto cartesiano de todos os valores de enum × `has_evidence` × `suppressed` × `published_on_company_domain` × validade (válida, vencida, sem data) × confianças `{0.0, 0.5, 0.69, 0.7, 0.95}`; para cada combinação: `0 ≤ total ≤ 100`, parcelas dentro dos seus tetos, `version == "score-v1"`, e as invariantes de R20.
- Máximos: e-mail 100; telefone 90.
- `score_contact(x) == score_breakdown(x).total` para toda a varredura, e `score_contact` devolve `int`.
- Pureza: `score_contact` e `score_breakdown` chamadas com `socket` bloqueado e com `datetime`/`time` monitorados não os tocam; resultado igual em duas chamadas; `ContactScore` é imutável (`FrozenInstanceError`).
- `ContactScore` não tem campo cujo nome contenha `value`, `email`, `phone` ou `domain` (inspeção de `dataclasses.fields`); o mesmo para `ContactScoreInput` (inspeção de `ContactScoreInput.model_fields`), com a única exceção de `published_on_company_domain`, que é booleano.

## 9. Fixtures

Em `tests/fixtures/t5/`; nenhum dado real.

| Arquivo | Conteúdo |
|---|---|
| `dictionary_cls_v1.json` | Fotografia de `LOCAL_TERMS` e `CONTEXT_TERMS` desta spec, por departamento, para o teste de fotografia |
| `classification_cases.csv` | Colunas `type,value,context,structured_hint,page_kind,site,department,confidence,rule_id` (`rule_id` vazio = `None`; `page_kind` vazio = `None`, com pelo menos duas linhas assim); pelo menos 150 linhas cobrindo todos os departamentos e todos os tipos de regra, com e-mails `@empresa.example` e `@mailgratis.example` e telefones fictícios (`+5521355501xx`, `+55119888801xx`, `+558007010000`). Inclui as linhas das Exemplos das features. As marcas `looks_personal` e `deobfuscated` não são colunas: o teste varia as duas por conta própria |
| `score_cases.csv` | Colunas de `ContactScoreInput` (inclusive `looks_personal` e `deobfuscated`) + `total,identity,publication,deliverability,department,zero_reason,cap`; pelo menos 70 linhas, incluindo todas as das features, com pelo menos 8 de origem `REGISTRY` e 8 com `looks_personal` verdadeiro |

Os dois CSV são lidos por testes parametrizados; servem também de material de regressão quando o piloto recalibrar pesos ou termos.

## 10. Erros, limites e observabilidade

- Nenhuma das duas peças tem `error_code`, retry ou estado: são funções puras chamadas por outras trilhas. Entrada estranha produz `UNKNOWN` ou 0, nunca exceção. Única exceção prevista: `unknown_rate` com contagem negativa → `ValueError` (erro de programação de quem chama).
- **Contadores** (incrementados pelo handler de `CONTACTS`, T4, e somados em `jobs.counters`): `contacts.department.<departamento em minúsculas>` (catálogo da spec 00 §10). A T5 não incrementa contador algum; fornece `unknown_rate` para o relatório do piloto.
- **Limites:** `context` e `structured_hint` lidos em no máximo 80 caracteres; custo de `classify` e de `score_contact` constante em relação ao tamanho da entrada.
- **Logado:** nada. **Nunca logado:** valor de contato, rótulo, domínio. Quem chama pode logar `department`, `rule_id` e `total`.
- Metadado para a exportação: a T8 pode publicar no CSV as colunas `score`, `score_version`, `department`, `department_confidence` e `rule_id`; o nome das colunas é da spec 08.

## 11. Segurança e privacidade

| Risco | Mitigação | Onde é testado |
|---|---|---|
| Dicionário usado para fabricar endereços (`rh@dominio`) | R9: saída sem valor de contato; nenhum gerador no pacote; "Fora" da seção 2 | `classificacao_contatos.feature` R9; `test_classifier_contract.py` |
| Texto de página tentando dirigir a classificação (injeção de instrução) | R8: conjunto fechado de saídas; texto só casa termos do dicionário, com confiança fixa e baixa | R8 |
| Rótulo gigante travando o worker | R8: janela de 80 caracteres | R8 |
| Departamento errado tratado como certo | Confiança por tipo de regra, `rule_id` rastreável, `UNKNOWN` honesto e medido (R10) | R4, R6, R10 |
| Score apresentado como probabilidade | Inteiro 0–100 com versão; documentação e nome da coluna sem "probabilidade" | R12 |
| Contato suprimido aparecendo bem ranqueado | R17: zero com motivo, para qualquer origem e marca | `score_contato.feature` R17 |
| Contato do cadastro ou com cara de pessoa física ranqueado como canal institucional publicado | R14: pontos por origem (`REGISTRY` 15, `IMPORT` 20, `SITE` 20/30) e −10 com `looks_personal` | `score_contato.feature` R14 |
| Contato sem origem demonstrável (hipótese) pontuando | R18 | R18 |
| Catch-all, unknown ou telefone "válido" tratados como confirmados | R15: 10, 5 e 15 pontos, nunca o máximo | R15 |
| Valor de contato vazando por log ou por tipo de retorno | R11, R21 | R11, R21; inspeção de campos |
| Dependência de rede ou de provedor pago escondida | Pacotes só com biblioteca padrão | `test_classifier_contract.py`, `test_score.py` |

## 12. Pedidos à Fase 0

Resolvidos pela spec 00 e pelo ADR-0003 (não são mais pedido; ficam aqui só como registro do que a T5 usa):

| Pedido original | Como ficou |
|---|---|
| Tipos do classificador; `classify` síncrono | `ExtractedContact` (com `context`, `structured_hint`, `site_registrable_domain`), `ContactClassification` (sem `looks_personal`) e `ContactClassifier` da spec 00 (D06); forma na seção 4 |
| `FakeContactClassifier` | Existe em `app/providers/fakes.py`; padrão `UNKNOWN`, `0.0`, `rule_id=None` |
| `EmailCheckStatus`, `PhoneCheckStatus` | Existem com esses nomes |
| `contacts.rule_id` e `contacts.department_confidence` | `TEXT` e `NUMERIC(4,3)` (spec 00 §5.6): comportam `cls-v1/context-label/CUSTOMER_SERVICE` e as confianças da tabela |
| Stubs | Caminhos fixos `build_contact_classifier(settings)` e `score_contact(data) -> int` (spec 00 §5.9); `unknown_rate`, `score_breakdown` e `ContactScore` são módulos internos da T5, sem stub |
| `ContactScoreInput` e `IdentityBasis` em `app/domain/` | Adotados com os campos desta spec (D07): `app.domain.models.ContactScoreInput`, `app.domain.enums.IdentityBasis` |
| Chave de contador por departamento | `contacts.department.<departamento em minúsculas>` (catálogo da spec 00 §10), incrementada pela T4 |

| Tabela de derivação de `identity_basis`, `has_evidence` e `published_on_company_domain` | Escrita na spec 00 §5.4.11 (quem monta `ContactScoreInput` é a T8). **Conferida com R13 desta spec em 2026-12-21: coincide.** Ordem de avaliação de lá: `IMPORTED`, `HUMAN_REVIEW`, `CNPJ_ROOT` (herdado, ou só `CNPJ_SAME_ROOT`), `CNPJ_EXACT`, `LLM_CORROBORATED` (`decided_by = LLM`), `TWO_SIGNALS` (`decided_by = RULE` sem evidência de CNPJ), `NONE` |

ADR-0005, já na spec 00: `ContactOrigin.REGISTRY`; `looks_personal` e `deobfuscated` em `ExtractedContact` e em `ContactScoreInput` (opcionais, padrão `False`); §5.4.11 linha 1a: origem `REGISTRY` → `identity_basis = IMPORTED` (provisório). Decidido em 2026-12-22 (D5-1), fora da T5: quem chama o classificador para os contatos da lista do RadarLead (`REGISTRY` e `IMPORT`) é a **T1**, numa tarefa pequena a abrir depois da T5 pronta; essa tarefa define o que passa em `page_url` e `source_type`, que são obrigatórios em `ExtractedContact`. Enquanto ela não existir, esses contatos ficam `UNKNOWN`.

Nada pendente para a Fase 0. Depende de outra trilha: a tabela da spec 00 §5.4.11 só funciona se a T3 ligar ao vínculo, com `attach_evidence`, toda evidência que sustentou a decisão (em especial `CNPJ_EXACT` e `CNPJ_SAME_ROOT`); a spec 03 traz essa obrigação.

## 13. Critério de pronto

- `make lint type test` verde, sem rede.
- Todos os cenários da seção 7 e casos da seção 8 passando; nenhuma regra R1–R21 sem teste que a cite.
- Cobertura de linhas de 95% ou mais nos dois pacotes (são funções puras: o piso de 85% do processo é pouco aqui) e 100% de ramos em `score.py`.
- Dicionário do código idêntico ao da seção 6.2 (teste de fotografia).
- `app/services/classification` e `app/services/scoring` sem importação de `app/providers`, `app/repositories`, `app/services/<outra trilha>`, `httpx`, `sqlalchemy` ou SDK de IA.
- Entrega final com: o que foi feito, decisões, limitações e pendências (README §18.10).

## 14. Fora de escopo e decisões adiadas

| Tema | Quem decide | Com que medida |
|---|---|---|
| Classificador com LLM | Piloto (README §16) | `unknown_rate` no lote piloto |
| Novos termos, novos departamentos, ajuste de confianças (`cls-v2`) | Piloto | Amostra rotulada de contatos; erros por `rule_id` |
| Recalibrar pesos e teto do score (`score-v2`) | Piloto | Dados rotulados (README §9: "recalibrar com dados rotulados") |
| Reclassificar contatos já gravados quando o dicionário mudar | Fase 2 | Volume de contatos com `rule_id` de versão antiga |
| Usar o texto âncora completo ou o título da página como contexto | Piloto | Ganho sobre `UNKNOWN` |
| Persistir o score | Dono | Necessidade de filtrar por score na API |

## Questões ao dono

1. **Pesos internos das parcelas.** O README §9 dá só os tetos (30/30/25/15). Esta spec fixou os degraus: identidade 30/25/20/15/0; publicação 30/20/0; entregabilidade 25/10/5/0 para e-mail e 15/5/0 para telefone; departamento 15/8/0. São escolhas defensáveis, não medidas. Confirmar ou ajustar antes de a T8 publicar o score.
2. **Teto de 25 para resultado inválido (R19).** O README só exige zero para suprimido e sem origem. Sem o teto, um e-mail `UNDELIVERABLE` bem identificado chegaria a 75. Confirmar o teto, ou preferir zero, ou preferir nenhum teto.
4. **Telefone nunca passa de 90.** Decorre de "formato válido não confirma linha ativa". Se o dono quiser escalas comparáveis entre e-mail e telefone, a parcela precisa de outra definição.
5. **`GENERAL` vale 8 de 15.** "Departamento evidenciado" foi lido como "sabemos a que área pertence"; `contato@` é evidência de canal geral, não de área. Confirmar.
6. **Departamentos que faltam.** `marketing@`, `imprensa@`, `comunicacao@`, `qualidade@`, `logistica@` e `engenharia@` são comuns e não têm valor no enum do README §6.6; saem `UNKNOWN` e inflam a métrica que decide sobre LLM. Opções: aceitar; mapear para `GENERAL`; ou criar departamentos (muda o README).
7. **`suporte` é `TECHNOLOGY`.** Segue o README ("Tecnologia / suporte"), mas em muitas empresas `suporte@` é atendimento ao cliente. Idem `admin@` (`ADMIN` aqui; em muitas empresas é a caixa de TI). Confirmar.
8. **Quem é dono da etapa `CONTACTS`.** O README §6 diz "T4 e T5". As specs 00, 04 e 05 decidem: o `StepHandler` é da T4 e a T5 só fornece o classificador. Falta só a confirmação do dono (auditoria D15).

As questões 1, 2 e 4–8 continuam com o dono; todas têm a proposta acima, que a spec já segue, e nenhuma impede o planejamento.

Resolvidas pelo ADR-0003 e retiradas desta lista: quem decide "cara de pessoa física" (D06: T4); campos de `ContactScoreInput` e nome da função de score (D07: campos desta spec, `score_contact -> int`).

Resolvidas em 2026-12-22 (auditoria `docs/auditorias/2026-12-22-specs-05-07-08.md`, M5-2 e D5-1) e retiradas da lista de abertas:

- **3. Tabela de pontos por origem.** Fixada pelo README §9: "publicação por origem até 30 (site no domínio da empresa 30, outro site ou importação 20, cadastro da Receita 15; −10 se `looks_personal`)". É a tabela de R14. Onde o README diz "cadastro da Receita", leia-se origem `REGISTRY` (hoje, a lista do RadarLead; D5-2).
- **10. `looks_personal` tira 10 pontos.** Fixado pelo README §9 (mesma frase); `deobfuscated` não altera nada.
- **11. Identidade de contato `REGISTRY`.** Respondida, em caráter provisório, pela spec 00 §5.4.11 linha 1a: `IMPORTED` (30 pontos).
- **9. Contatos da lista são classificados?** D5-1: sim, por uma tarefa da T1 aberta depois da T5 pronta (só as regras de parte local se aplicam). Até lá ficam `UNKNOWN`, com 0 na parcela de departamento e fora dos contadores `contacts.department.*`.

## Correções do auditor e decisões (2026-12-22)

Fonte: `docs/auditorias/2026-12-22-specs-05-07-08.md`. O dono adotou a proposta recomendada em todas as decisões.

| Id | O que mudou nesta spec | Onde |
|---|---|---|
| M5-1 | `department_confidence` é `float = Field(ge=0.0, le=1.0)` (conferido em `app/domain/models.py:189`). Valor fora da faixa ou `NaN` levanta `ValidationError` na construção; o tratamento "como 0.0" é defesa em profundidade, testada com `model_construct` | §4, R20, §8 (`test_score.py`) |
| M5-2 | Questões 3, 10 e 11 saíram de "abertas" (README §9; spec 00 §5.4.11 linha 1a). Removida a frase sobre "publicação institucional" | Questões ao dono |
| M5-3 | Contato `REGISTRY` é gravado pela **T1** a partir da lista do RadarLead (e-mail, telefone, telefone 2); o WhatsApp da lista entra como `IMPORT` (ADR-0008; `app/services/ingestion/companies.py`). Saiu a justificativa "costuma ser do contador" | §4, R6, R13, R14, R18, §12 |
| M5-4 | Cabeçalho cita o ADR-0008 | Cabeçalho |
| D5-1 | Contatos da lista passam a ser classificados por uma tarefa pequena **na T1**, depois da T5 pronta, chamando `deps.classifier.classify`. Não muda o código nem o plano da T5 | §2 (Fora), R6, §12, questão 9 |
| D5-2 | Os 15 pontos de `REGISTRY` e os 20 de `IMPORT` ficam como no README §9 durante o piloto; mede-se a taxa de entrega por origem antes de mexer. Nenhuma constante muda | R14 |

Não alterado de propósito: os dois `.feature` da T5 e as cópias deles na seção 7. Os nomes de cenário e de step com "cadastro da Receita" são contrato aprovado e continuam valendo; descrevem a entrada `REGISTRY` (sem página, sem contexto), que hoje vem da lista do RadarLead.

Pedidos a arquivo congelado: nenhum.
