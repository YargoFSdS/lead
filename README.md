# Lead Intelligence BR

Plataforma de enriquecimento e validação de dados empresariais brasileiros: descoberta de domínios corporativos, extração de contatos institucionais publicados, validação técnica e processamento em lote com custo controlado.

> Nome provisório. Especificação v2 de um projeto a implementar, não um sistema já executável. Este README é o mapa e a fonte das decisões; o detalhe de cada módulo fica em `docs/specs/`.

## O que mudou da v1 para a v2

| Tema | v1 | v2 |
|---|---|---|
| Ordem de gasto | Busca paga logo depois de site e e-mail informados | Funil gratuito primeiro (cadastro da Receita, herança por raiz de CNPJ, candidatos por heurística); busca paga só para o resíduo |
| Cadastro da Receita | Prioridade P2 | Etapa zero do pipeline |
| Orquestração | Prefect + Redis | Worker assíncrono próprio sobre `job_items` no Postgres |
| Renderização de JavaScript | Playwright como fallback | Fora do MVP; domínio marcado `needs_js` e contado |
| IA | 4 módulos | 1 módulo (matcher, só na zona cinzenta) |
| Deduplicação | Por empresa | Crawl por domínio, verificação por valor |
| Telefone | `phonenumbers` + Twilio opcional | Só `phonenumbers` |
| API | 16 endpoints | 7 endpoints |
| Tabelas | 15 | 13 |
| Roadmap | 4 sprints sequenciais | Fase 0 (contratos), 8 trilhas paralelas, Fase 2 (integração e piloto) |

## 1. Objetivo

Transformar uma base existente de empresas em uma base B2B enriquecida, pesquisável e auditável.

A unidade principal é a empresa identificada pelo CNPJ, e não o e-mail do proprietário. O sistema deve:

- Importar empresas e contatos existentes sem duplicação. A entrada principal é a lista exportada pelo RadarLead (ADR-0008).
- Descartar cedo as empresas que não estão ativas no cadastro da Receita.
- Identificar o site e o domínio de e-mail oficiais e confirmar o vínculo por evidências.
- Extrair e classificar e-mails e telefones publicamente divulgados (no site da empresa ou no cadastro da Receita).
- Validar sintaxe, DNS, entregabilidade e numeração telefônica.
- Registrar origem, data, status e confiança de cada resultado.
- Processar grandes volumes com controle de custos, concorrência e retomada.
- Disponibilizar resultados por API e exportação CSV.
- Implementar privacidade, retenção, exclusão e bloqueio de contatos desde o primeiro release.

### Escopo do MVP

**Dentro:** importação CSV (lista exportada pelo RadarLead ou CSV genérico), registro cadastral a partir da lista (situação e sinal de domínio), resolução de domínio (gratuita e paga), coleta de contatos publicados no site e dos contatos cadastrais que vêm na lista, validações, fila de jobs com orçamento, exportação CSV e supressão.

**Fora:** carga dos dados abertos da Receita (o RadarLead já mantém essa base; ADR-0008), leitura do banco ou do JSON do RadarLead, disparo de e-mails, WhatsApp, prospecção automatizada, raspagem de áreas autenticadas, contorno de CAPTCHAs, descoberta de endereços por adivinhação, renderização de JavaScript, painel, multi-tenant, RBAC e consulta paga de telefone.

---

## 2. Princípios de engenharia

1. **Determinístico primeiro:** regras, parsing, DNS e normalização antes de LLMs ou APIs pagas.
2. **Grátis antes do pago:** cadastro público, DNS e a página da própria empresa vêm antes de qualquer chamada cobrada; as etapas pagas recebem só o resíduo.
3. **IA baseada em evidências:** um LLM não cria fatos nem confirma sozinho a existência de uma caixa de e-mail.
4. **Evidência independente da origem:** um candidato gerado a partir do nome da empresa não se confirma por conter esse nome.
5. **CNPJ como chave de negócio:** matriz e filial são registros separados; o domínio pode ser herdado pela raiz do CNPJ.
6. **Processar uma vez:** DNS, MX, crawl e catch-all são feitos uma vez por domínio; a verificação de um contato, uma vez por valor. Jobs são idempotentes.
7. **Custo controlável:** orçamento por execução, limites por provedor e estimativa antes de gastar.
8. **Rastreabilidade:** preservar motivo da decisão, origem e versão da regra.
9. **Origem sempre visível:** todo contato carrega a origem (`IMPORT`, `SITE`, `REGISTRY`), e a supressão vale para qualquer origem. Decisão de uso por origem é do operador (ADR-0005).
10. **Monólito modular:** sem microsserviços e sem agentes autônomos.

## 3. Arquitetura

```mermaid
flowchart TD
    A[Lista exportada pelo RadarLead ou CSV genérico] --> B[Importação e normalização]
    B --> C[Registro cadastral a partir da lista: situação e sinal de domínio]
    C --> D{Empresa ativa?}
    D -->|Não| X[Encerrar sem custo]
    D -->|Sim| E[Domínio gratuito: informado, e-mail, raiz do CNPJ, heurística]
    E --> F{Domínio confirmado?}
    F -->|Sim| H[Crawler por domínio]
    F -->|Não| G[Busca paga + regras + IA na zona cinzenta]
    G --> G2{Evidência suficiente?}
    G2 -->|Sim| H
    G2 -->|Não| R[REVIEW_REQUIRED ou NOT_FOUND]
    H --> I[Extração e classificação por regras]
    I --> J[Validação gratuita: sintaxe, DNS/MX, telefone]
    J --> K[Verificação paga de e-mail, uma vez por valor]
    K --> L[(PostgreSQL)]
    L --> M[API / exportação CSV]
    B -.-> W[Worker assíncrono sobre job_items]
    W -.-> O[Orçamento, limites e métricas]
```

A busca externa roda no máximo `MAX_SEARCHES_PER_COMPANY` vezes por empresa. Sem evidência suficiente, persistir `REVIEW_REQUIRED` ou `NOT_FOUND`; nunca repetir indefinidamente.

### Stack

| Camada | Tecnologia |
|---|---|
| Runtime | Python 3.12+ |
| API | FastAPI + Pydantic v2 |
| Persistência | PostgreSQL 16+ com SQLAlchemy 2 (assíncrono) e Alembic |
| Fila e orquestração | Worker asyncio próprio sobre `job_items` (`FOR UPDATE SKIP LOCKED`) |
| Estado durável e limites | Postgres para estado e cache; semáforos e token bucket em memória |
| HTTP | HTTPX assíncrono |
| HTML | selectolax |
| DNS | dnspython |
| E-mails | email-validator |
| Telefones | phonenumbers |
| Domínio registrável | Public Suffix List embutida (sem consulta à rede) |
| Dados tabulares | Polars (base da Receita, T2); importação de CSV da T1 com `csv` da stdlib em streaming (pedido t1-003) |
| IA | SDK oficial do provedor atrás de `CompanyMatcher`, resposta estruturada |
| Testes | pytest + respx |
| Qualidade | Ruff + mypy |
| Infraestrutura | Docker Compose com `api`, `worker` e `postgres` |
| Observabilidade | Logs estruturados em JSON e consultas SQL em `jobs` e `provider_usage` |

Ficam fora do MVP: Prefect, Redis, Playwright, LiteLLM, LangGraph, Prometheus, Twilio e Hunter. A seção 16 diz quando reavaliar cada um.

---

## 4. Decisões congeladas

Cada alternativa em aberto vira divergência entre subagentes. Estas escolhas valem até o dono mudar aqui.

| Decisão | Escolha | Observação |
|---|---|---|
| Parser de HTML | selectolax | |
| Cliente de IA | SDK oficial atrás de `CompanyMatcher`; adaptador inicial OpenAI | Trocar de provedor é escrever outro adaptador |
| Busca | Adaptador inicial Brave; Serper e DataForSEO comparados na Fase 2 | O payload da busca nunca é persistido |
| Orquestração | Worker próprio sobre `job_items` | Sem Prefect |
| Cache e limites | Postgres e memória | Reavaliar Redis quando houver mais de um processo worker |
| JavaScript | Sem Playwright | `needs_js` contado no piloto |
| Telefone | Só `phonenumbers` | Sem estados de linha ativa ou inativa |
| Entrada principal | Lista exportada pelo RadarLead (CSV), por troca de arquivos | ADR-0008; Opção A depois do piloto |
| Contato do cadastro da Receita | E-mail e telefones 1 e 2 são lidos, validados e exportados com origem `REGISTRY` | ADR-0005. O domínio do e-mail continua sendo sinal para a descoberta de domínio |
| E-mail com cara de pessoa física em site | É persistido e exportado, marcado `looks_personal = true` | ADR-0005 |
| Endereço ofuscado (Cloudflare, "arroba", entidades) | É desofuscado e marcado `deobfuscated = true` | ADR-0005. Imagem com texto continua fora (sem OCR) |
| Herança por raiz | Domínio confirmado por CNPJ vale para estabelecimentos da mesma raiz | Vínculo marcado `inherited` |
| Site informado ou domínio de e-mail conhecido, com nome compatível na página | Confirma sem CNPJ | Dois sinais independentes; candidatos por heurística ou busca exigem CNPJ ou vão para revisão |
| Revisão manual | CSV exportado e reimportado | Sem endpoints de revisão |
| Autenticação | Chave única de API | RBAC antes de expor a terceiros |
| Frontend | Fora deste documento | |

### Pendentes do dono

- **Amostra rotulada:** 100 a 200 empresas da base real com o domínio correto, feita durante a Fase 0 (`tests/golden/`, fora do git).
- **`LLM_MODEL`:** escolher o modelo pequeno vigente antes do piloto. Os testes usam fake.
- **Termos do provedor de busca:** ler as regras de armazenamento e uso comercial do plano contratado.
- **Avaliação jurídica:** base legal e salvaguardas da operação concreta. **Não bloqueia o projeto enquanto ele for de estudo** (decisão do dono, 2026-12-21); passa a bloquear antes de qualquer uso comercial dos dados exportados.

## 5. Estrutura do repositório

```text
lead-intelligence-br/
├── README.md
├── pyproject.toml
├── .env.example
├── .gitignore
├── Dockerfile
├── compose.yaml
├── Makefile
├── alembic.ini
├── config/
│   └── tariffs.toml             # Fase 0
├── migrations/                  # Fase 0 (dono único)
├── app/
│   ├── main.py                  # Fase 0
│   ├── cli.py                   # Fase 0
│   ├── wiring.py                # Fase 0
│   ├── core/                    # Fase 0
│   ├── domain/                  # Fase 0 (contratos congelados)
│   ├── repositories/            # Fase 0 (escritas em tabelas compartilhadas)
│   ├── providers/
│   │   ├── fakes.py             # Fase 0
│   │   ├── search/              # T3
│   │   ├── llm/                 # T3
│   │   ├── http/                # T4
│   │   ├── dns/                 # T6
│   │   └── email/               # T6
│   ├── services/
│   │   ├── ingestion/           # T1
│   │   ├── registry/            # T2
│   │   ├── domain_discovery/    # T3
│   │   ├── company_matching/    # T3
│   │   ├── crawling/            # T4
│   │   ├── contact_extraction/  # T4
│   │   ├── classification/      # T5
│   │   ├── scoring/             # T5
│   │   ├── email_validation/    # T6
│   │   ├── phone_validation/    # T6
│   │   ├── compliance/          # T8
│   │   ├── review/              # T8
│   │   └── export/              # T8
│   ├── worker/                  # T7
│   └── api/                     # T8
├── tests/
│   ├── unit/<trilha>/           # cada trilha na sua pasta
│   ├── integration/             # Fase 2
│   ├── fixtures/                # Fase 0; trilhas só adicionam em subpasta própria
│   └── golden/                  # amostra rotulada, fora do git
└── docs/
    ├── specs/                   # uma spec por trilha
    └── provider-contracts.md    # mapeamentos validados na documentação oficial
```

Regras de posse:

- Cada trilha edita só os seus diretórios.
- Escrita em tabela compartilhada passa pelos repositórios da Fase 0. Leituras específicas ficam no pacote da trilha.
- A Fase 0 cria stubs em todos os caminhos de importação fixos (listados em `docs/specs/00-fase0-contratos.md`). Cada trilha substitui os stubs do seu diretório, e o pipeline roda de ponta a ponta desde o primeiro dia.
- Adaptadores de terceiros não acoplam regra de negócio a uma API comercial.

## 6. Pipeline de enriquecimento

| Etapa (`Step`) | Paga | Trilha | Feita uma vez por | Resultado |
|---|---|---|---|---|
| `REGISTRY` | Não | T2 | empresa | Situação cadastral; empresa não ativa encerra aqui |
| `DOMAIN_FREE` | Não | T3 | empresa, herdando da raiz | Vínculo `CONFIRMED` ou `REVIEW_REQUIRED`, ou empresa `FREE_EXHAUSTED` |
| `DOMAIN_PAID` | Sim | T3 | empresa | Busca, regras e IA; `CONFIRMED`, `REVIEW_REQUIRED` ou `NOT_FOUND` |
| `CONTACTS` | Não | T4 e T5 | domínio | Contatos publicados no site, com evidência e departamento |
| `VALIDATE_FREE` | Não | T6 | valor | Sintaxe, DNS/MX e telefone |
| `VALIDATE_PAID` | Sim | T6 | valor | Entregabilidade do e-mail |

**Duas passadas.** Um job com todas as opções pagas desligadas é a passada gratuita e pode rodar no lote inteiro. A passada paga é outro job sobre o mesmo lote: as etapas são idempotentes, então só o resíduo é processado. `POST /jobs` com `estimate_only` devolve a contagem e o custo estimado antes de gastar.

### 6.1 Importação

Há dois formatos de entrada, pelos mesmos pontos de entrada (`POST /imports` e `import-companies --file`). O formato é reconhecido pelo cabeçalho; não há opção para escolher.

**Lista exportada pelo RadarLead (entrada principal, ADR-0008).** É o CSV de `radarlead --nicho <slug> exportar --uf <UF>`, lido como ele é, sem editar o arquivo. Um arquivo é uma importação; o nicho e a UF ficam no nome do arquivo. Dela são lidos o CNPJ, a razão social, o nome de exibição, o município, a UF, o site, o e-mail, os dois telefones e o WhatsApp; as demais colunas nunca são lidas. E-mail e telefones entram como contatos de origem `REGISTRY`; o WhatsApp, como telefone de origem `IMPORT`. Lead sem CNPJ é rejeitado. O JSON, o XLSX e o resumo que o RadarLead grava ao lado do CSV nunca são abertos. O contrato do arquivo está em `docs/provider-contracts.md`.

**CSV genérico:**

```csv
cnpj,razao_social,nome_fantasia,cidade,uf,website,email,telefone
<CNPJ_VALIDO>,Empresa Exemplo Ltda,Empresa Exemplo,Niterói,RJ,https://empresa.example,contato@empresa.example,
```

Exemplo fictício. Só `cnpj` é obrigatório. Os contatos do CSV genérico entram com origem `IMPORT`.

Vale para os dois formatos: CNPJ é texto, nunca inteiro, e a validação cobre o formato alfanumérico. A razão social de empresário individual pode conter CPF: a normalização remove a sequência e ela nunca é logada nem enviada a provedores. Linhas inválidas são relatadas com número de linha e motivo, sem copiar dados da linha. O arquivo bruto não é guardado. Detalhe em `docs/specs/01-ingestao.md`.

### 6.2 Cadastro da Receita

Este projeto não carrega os dados abertos do CNPJ: o RadarLead já mantém essa base e só exporta empresas que estavam ativas nela (ADR-0008). O registro cadastral de cada empresa nasce da mesma lista do RadarLead, lida uma segunda vez por `registry load`, depois da importação:

- **Situação cadastral.** Toda empresa da lista é registrada como ativa (premissa a confirmar com o autor do RadarLead antes do piloto), com a data da base do RadarLead informada pelo operador (`--snapshot`). Empresa importada sem registro (CSV genérico, ou lista ainda não carregada) encerra o pipeline sem custo, assim como empresa suspensa, inapta, baixada ou nula quando a situação vier informada.
- **Contatos cadastrais.** O e-mail e os telefones 1 e 2 da lista viram contatos da empresa com origem `REGISTRY` (ADR-0005), validados como os demais. Quem os grava é a importação (§6.1).
- **Sinal de domínio.** O domínio do e-mail da lista vira candidato quando não é de provedor gratuito.
- **Domínio de terceiro.** A contagem de raízes de CNPJ por domínio na base inteira deixa de existir. O RadarLead já esvazia e-mail de contador, e a descoberta de domínio continua marcando como compartilhado o domínio vinculado a muitas raízes (§6.4).

Natureza jurídica e CNAE ficam vazios enquanto a lista não os trouxer. O quadro societário não é lido. A carga dos dados abertos fica suspensa, com o texto preservado na spec. Detalhe em `docs/specs/02-receita.md`.

### 6.3 Descoberta de domínio

Ordem de resolução, do mais barato ao mais caro:

1. Site informado na importação (`INFORMED`).
2. Domínio de e-mail corporativo importado (`IMPORT_EMAIL`).
3. Domínio do e-mail do cadastro da Receita, quando corporativo (`REGISTRY_EMAIL`).
4. Domínio já confirmado para a mesma raiz de CNPJ (`GROUP`).
5. Candidatos por heurística a partir do nome, testados com DNS e leitura da página (`HEURISTIC`).
6. Busca web, uma consulta por empresa (`SEARCH`). Única fonte paga.

Provedores gratuitos de e-mail (gmail.com, outlook.com, hotmail.com e outros) não identificam domínio corporativo. Eles podem ser canais oficiais quando publicados pela empresa. O domínio do site pode ser diferente do domínio de e-mail; os dois são modelados e uma empresa pode ter vários vínculos.

A heurística gera um domínio candidato e o submete à mesma verificação por evidência; isso não é adivinhar endereço de e-mail, que continua proibido.

### 6.4 Confirmação do vínculo

A evidência é lida na página do próprio candidato (home, contato, sobre, política de privacidade).

| Evidência na página | Origem do candidato | Decisão |
|---|---|---|
| CNPJ exato da empresa | Qualquer | `CONFIRMED` |
| CNPJ de outro estabelecimento da mesma raiz | Qualquer | `CONFIRMED`, herdado |
| Nome compatível, sem CNPJ | `INFORMED`, `IMPORT_EMAIL`, `REGISTRY_EMAIL` | `CONFIRMED` (dois sinais independentes) |
| Nome compatível, sem CNPJ | `HEURISTIC`, `SEARCH` | `REVIEW_REQUIRED`; na passada paga vai ao matcher |
| Só CNPJ de outra raiz | Qualquer | `REJECTED` |
| Nada compatível | Qualquer | `REJECTED` |

- Domínio em blocklist (agregadores de CNPJ, redes sociais, marketplaces, diretórios) ou marcado como compartilhado nunca confirma automaticamente. Agregadores exibem o CNPJ exato de qualquer empresa; sem essa regra, a primeira linha da tabela aprovaria o diretório.
- Domínio que passa a estar vinculado a mais de `SHARED_DOMAIN_ROOT_THRESHOLD` raízes distintas vira compartilhado e seus vínculos vão para revisão.
- MX comprova configuração de recebimento, não a propriedade da marca nem a existência de uma caixa.
- Os limiares são ajustados contra a amostra rotulada.

Estados do vínculo: `CANDIDATE`, `CONFIRMED`, `REJECTED`, `REVIEW_REQUIRED`. Estados da empresa quanto ao domínio: `PENDING`, `FREE_EXHAUSTED`, `CONFIRMED`, `REVIEW_REQUIRED`, `NOT_FOUND`. Detalhe em `docs/specs/03-dominio.md`.

### 6.5 Crawler e extração

Visitar somente páginas públicas, permitidas e relevantes do domínio confirmado: home e rodapé, contato, sobre, trabalhe conosco, atendimento. Processar `mailto:`, `tel:`, dados estruturados e texto visível. Registrar URL, data e trecho mínimo de evidência; o HTML não é armazenado.

Limites iniciais: 5 páginas por domínio, timeout de 15 segundos, resposta de até 2 MB, 1 requisição simultânea por host. Respeitar robots.txt, termos, limites e bloqueios; nenhum mecanismo de evasão. Página que depende de JavaScript marca o domínio como `needs_js` e segue adiante.

O crawl é feito uma vez por domínio. Os contatos de site pertencem ao domínio e aparecem para toda empresa com vínculo confirmado a ele. Detalhe em `docs/specs/04-crawler-extracao.md`.

### 6.6 Classificação de contatos

| Código | Departamento |
|---|---|
| HUMAN_RESOURCES | Recursos Humanos |
| TECHNOLOGY | Tecnologia / suporte |
| FINANCE | Financeiro |
| TAX | Fiscal / tributário |
| ACCOUNTING | Contabilidade |
| SALES | Comercial |
| PROCUREMENT | Compras |
| LEGAL | Jurídico |
| ADMIN | Administrativo |
| CUSTOMER_SERVICE | Atendimento |
| GENERAL | Geral |
| UNKNOWN | Não identificado |

Classificação por regras: dicionário sobre a parte local do e-mail e contexto da página. Sem LLM no MVP; a taxa de `UNKNOWN` é medida no piloto. Endereços como `rh@dominio` e `ti@dominio` são exemplos de aliases, não fatos: só entram quando há evidência de publicação ou fornecimento autorizado. Hipóteses nunca aparecem como contatos nem alimentam campanhas. Detalhe em `docs/specs/05-classificacao-score.md`.

### 6.7 Validação de e-mail

1. Sintaxe.
2. Domínio e IDNA.
3. MX, com fallback implícito, Null MX e erros temporários.
4. Supressão e duplicação.
5. Serviço comercial de verificação, só para quem passou pelas etapas anteriores, uma vez por valor.

Estados: `NOT_CHECKED`, `SYNTAX_INVALID`, `DOMAIN_INVALID`, `DELIVERABLE`, `UNDELIVERABLE`, `CATCH_ALL`, `UNKNOWN`, `TEMPORARY_ERROR`.

Catch-all e unknown nunca equivalem a `DELIVERABLE`. Domínio já conhecido como catch-all não consome novas verificações. Sem enumeração SMTP própria. Entregabilidade é estimativa técnica com timestamp.

### 6.8 Validação de telefone

Normalizar em E.164 com `phonenumbers` e região BR; verificar possibilidade, comprimento, DDD e plano de numeração; classificar fixo, móvel, gratuito ou desconhecido.

Estados: `INVALID`, `FORMAT_VALID`, `UNKNOWN`. Formato válido não confirma linha ativa, vínculo com a empresa, posse ou existência de WhatsApp. Sem consulta de titularidade nem de presença em aplicativos de mensagem. Detalhe das duas validações em `docs/specs/06-validacao.md`.

---

## 7. IA: um módulo, com contrato

Só o `CompanyMatcher` usa LLM, e apenas quando as regras deixam um candidato em `REVIEW_REQUIRED` e o job tem `llm_enabled`. Ordenação de candidatos, classificação de contatos e checagem de consistência são determinísticas.

Contrato de saída:

```json
{
  "candidate_id": "dom_001",
  "decision": "REVIEW_REQUIRED",
  "confidence": 0.65,
  "evidence_ids": ["ev_001", "ev_002"],
  "reasons": ["Nome compatível", "CNPJ não localizado"],
  "conflicts": []
}
```

Regras:

- Resposta estruturada validada por Pydantic, sem campos extras.
- IDs de evidência precisam existir no conjunto enviado.
- O score do modelo é heurística não calibrada.
- Portão determinístico depois do modelo: `CONFIRMED` vindo do LLM só é aceito com uma corroboração independente encontrada por regra (município e UF, endereço ou DDD). Sem isso, o vínculo permanece `REVIEW_REQUIRED`.
- O modelo recebe só identidade empresarial e trechos mínimos de evidência. Nunca base de proprietários, CPF, credenciais ou telefones pessoais.
- Texto de site é entrada não confiável, jamais instrução.
- O modelo não tem acesso a shell, banco, segredos ou ações externas.
- Registrar provedor, modelo, versão do prompt, tokens e custo, sem reter conteúdo pessoal.
- Modelo configurado por ambiente. Processamento em lote ou camada de preço reduzido do provedor quando disponível para o modelo escolhido.

## 8. Integrações externas

| Integração | Uso | Quando |
|---|---|---|
| RadarLead (exportação CSV, troca de arquivos) | Lista de empresas, contatos cadastrais, situação e sinal de domínio | Fase 1, T1 e T2 |
| Dados abertos do CNPJ (Receita) | Não são carregados aqui; o RadarLead já mantém essa base (ADR-0008) | Suspenso |
| Brave Search API | Busca de domínios | Fase 1, T3 |
| OpenAI | Matcher na zona cinzenta | Fase 1, T3 |
| MillionVerifier | Entregabilidade de e-mail | Fase 1, T6 |
| Serper, DataForSEO | Comparação de custo e precisão da busca | Fase 2 |
| Twilio Lookup, Hunter | Fora do MVP | |

Referências oficiais:

- https://dados.gov.br/dados/conjuntos-dados/cadastro-nacional-da-pessoa-juridica---cnpj
- https://www.gov.br/receitafederal/pt-br/centrais-de-conteudo/publicacoes/perguntas-e-respostas/cnpj/cnpj-alfanumerico.pdf
- https://brave.com/search/api/
- https://developers.openai.com/api/docs/
- https://www.millionverifier.com/
- https://dataforseo.com/apis/serp-api/pricing
- https://serper.dev/

Regras:

- Antes de persistir ou redistribuir resultados comerciais, verificar licença do provedor, plano contratado e condições de armazenamento. No plano padrão da Brave, armazenar resultados exige contrato próprio; por isso o sistema persiste a decisão e a evidência coletada no site da empresa, nunca a resposta da busca.
- Serper e DataForSEO entregam resultados do Google; ler os termos antes de adotar.
- Não usar dados de Whois/RDAP do Registro.br para prospecção comercial; a política oficial restringe a finalidade: https://registro.br/politica-de-privacidade/
- Não inventar endpoints: cada adaptador é escrito contra a documentação oficial e o mapeamento fica em `docs/provider-contracts.md`.

Interfaces próprias (assinaturas completas em `docs/specs/00-fase0-contratos.md`):

```python
class SearchProvider(Protocol):
    async def search(self, query: str, *, limit: int = 10) -> list[SearchResult]: ...

class CompanyMatcher(Protocol):
    async def match(self, company: CompanyIdentity,
                    candidates: list[CandidateDossier]) -> list[MatchResult]: ...

class EmailVerifier(Protocol):
    async def verify(self, email: str) -> EmailVerificationResult: ...

class PageFetcher(Protocol):
    async def fetch(self, url: str) -> FetchedPage: ...

class DnsResolver(Protocol):
    async def resolve_host(self, fqdn: str) -> HostResolution: ...
    async def resolve_mx(self, fqdn: str) -> MxResolution: ...
```

Também são contratos da Fase 0: `ContactClassifier`, `SuppressionChecker`, `BudgetGate`, `RateLimits` e `StepHandler`. Todos têm fake; os testes nunca fazem chamadas pagas.

---

## 9. Modelo de dados

| Tabela | Campos principais |
|---|---|
| companies | id, cnpj, cnpj_root, is_head, legal_name, trade_name, city, state, eligibility, domain_state, domain_state_at, last_search_at, import_id, created_at, updated_at |
| registry_records | cnpj, status, status_date, is_head, legal_nature_code, cnae_main, email_domain, email_domain_kind, email_domain_root_count, snapshot, loaded_at |
| domains | id, fqdn, registrable_domain, dns_status, mx_status, catch_all, needs_js, is_shared, shared_reason, checked_at, crawled_at |
| company_domains | id, company_id, domain_id, kind, status, source, decided_by, inherited, rule_version, confidence, reasons, checked_at, evidence_seq_at_decision (ADR-0007), created_at, updated_at |
| evidence | id, domain_id, company_id, source_type, kind, source_url, captured_at, excerpt, content_hash |
| company_domain_evidence | company_domain_id, evidence_id, seq (ADR-0007) |
| contacts | id, company_id, domain_id, type, normalized_value, value_hash, department, department_confidence, rule_id, origin, looks_personal, deobfuscated, evidence_id, first_seen_at, last_seen_at |
| contact_checks | type, value_hash, status, line_type, provider, checked_at, expires_at, metadata_minimized |
| imports | id, kind, filename, sha256, status, row_count, accepted_count, rejected_count, rejected_report, created_at |
| jobs | id, import_id, status, options, max_companies, budget_usd, reserved_usd, spent_usd, counters, idempotency_key, seed_cursor, seeded_at, created_at, started_at, finished_at |
| job_items | id, seq, job_id, company_id, step, status, priority, attempt_count, next_retry_at, locked_until, error_code, created_at, updated_at |
| provider_usage | id, job_id, provider, operation, units, estimated_cost_usd, actual_cost_usd, metadata_minimized, created_at |
| suppression_list | type, value_hash, reason, created_at |

Como ler o modelo:

- Um contato pertence a uma empresa (origem `IMPORT`) ou a um domínio (origem `SITE`), nunca aos dois. Os contatos de uma empresa são os dela mais os dos domínios com vínculo `CONFIRMED`.
- O estado técnico de um e-mail ou telefone vive só em `contact_checks`, chaveado pelo hash do valor. O mesmo `contato@` em 300 filiais é verificado uma vez.
- `domains` guarda o que é do domínio: DNS, MX, catch-all, `needs_js`, data do crawl.
- Fila de revisão é `company_domains.status = REVIEW_REQUIRED`. Não há tabela de tarefas.
- `value_hash` é HMAC-SHA256 do valor normalizado com `SUPPRESSION_PEPPER`. A lista de supressão guarda só o hash.
- `companies.eligibility`: `PENDING`, `ELIGIBLE`, `INELIGIBLE`, `NOT_IN_REGISTRY`. CNPJ ausente do snapshot da Receita encerra sem custo.
- Reimportar uma empresa a move para a importação mais recente (`import_id` é um só).
- O FQDN canônico em `domains` não tem `www.`; só o host é guardado.
- Status de `job_items`: `PENDING`, `RUNNING`, `DONE`, `SKIPPED`, `FAILED`, `WAITING_BUDGET`, `CANCELLED`. Item pago sem saldo fica `WAITING_BUDGET`, terminal naquele job.
- Job em `PAUSED_BUDGET` recebe `finished_at` quando a parte gratuita termina e não volta a rodar; retomar é criar outro job sobre a mesma importação.
- As chaves de `jobs.counters` são as do catálogo fechado da spec 00 §10.
- Decisões que mudaram este modelo: `docs/adr/0003-decisoes-fase0.md`.

### Índices e restrições

- `companies(cnpj)`: unique. Índice em `cnpj_root` e em `(domain_state, eligibility)`.
- `domains(fqdn)`: unique. Índice em `registrable_domain`.
- `company_domains(company_id, domain_id, kind)`: unique.
- `contacts`: CHECK de que exatamente um entre `company_id` e `domain_id` está preenchido; unique parcial em `(company_id, type, normalized_value)` e em `(domain_id, type, normalized_value)`.
- `contact_checks(type, value_hash)`: chave primária.
- `job_items(job_id, company_id, step)`: unique. Índice em `(status, next_retry_at)` e índice de captura `(job_id, status, priority DESC, seq)`.
- `imports(kind, sha256)`: unique (reenvio do mesmo arquivo devolve a importação existente).
- `evidence`: únicos parciais por `(domain_id, content_hash)` e `(domain_id, company_id, content_hash)`.
- Índices auxiliares (lista exata na spec 00 §5.6): `companies(import_id, cnpj)`, `registry_records(email_domain)`, `company_domains(domain_id)` e parcial de revisão, `company_domain_evidence(evidence_id)`, `contacts(type, value_hash)`, `jobs(status)`, `jobs(import_id)`, `provider_usage(job_id, provider, operation)` e `(created_at)`.
- `jobs(idempotency_key)`: unique.
- `suppression_list(type, value_hash)`: chave primária.
- Foreign keys explícitas, timestamps em UTC e migrações versionadas.

### Qualidade

Três dimensões separadas:

1. Confiança do vínculo entre empresa e domínio.
2. Confiança de que o contato pertence ao departamento indicado.
3. Resultado de validação técnica.

Score heurístico de contato (0 a 100), calculado na exportação: identidade forte 30 pontos, publicação por origem até 30 (site no domínio da empresa 30, outro site ou importação 20, cadastro da Receita 15; −10 se `looks_personal`), entregabilidade 25, departamento evidenciado 15 (tabela em `docs/specs/05-classificacao-score.md`). Score alto não supera ausência de origem nem bloqueio de contato. Recalibrar com dados rotulados; não apresentar como probabilidade.

---

## 10. API REST

Prefixo `/api/v1`. Autenticação por chave no cabeçalho `X-API-Key`.

| Método | Endpoint | Operação |
|---|---|---|
| GET | /health | Liveness e conexão com o banco |
| POST | /imports | Upload de CSV de empresas ou de decisões de revisão |
| POST | /jobs | Criar processamento ou pedir estimativa |
| GET | /jobs/{id} | Progresso por etapa, custo e contadores |
| POST | /jobs/{id}/cancel | Interromper novas tarefas |
| POST | /exports | CSV de contatos ou da fila de revisão, em streaming |
| POST | /privacy/suppressions | Registrar oposição ou bloqueio e excluir o contato |

Criação de job:

```json
{
  "import_id": "e64bdafe-3f3b-443c-bb71-68f7c562903a",
  "max_companies": 1000,
  "budget_usd": "20.00",
  "estimate_only": false,
  "options": {
    "search_enabled": false,
    "llm_enabled": false,
    "email_verification_enabled": false
  }
}
```

Retorna HTTP 202 com `job_id`. Com as três opções em `false`, é a passada gratuita. Com `estimate_only: true`, nada é executado e a resposta é HTTP 200:

```json
{
  "companies": 1000,
  "by_step": {"DOMAIN_PAID": 412, "VALIDATE_PAID": 1730},
  "estimated_cost_usd": {"search": "2.06", "llm": "0.40", "email_verification": "6.75", "total": "9.21"},
  "assumptions": ["1 busca por empresa", "tarifas de config/tariffs.toml"]
}
```

Regras: `Idempotency-Key` na criação de job; erros padronizados; limites de tamanho de upload; a API nunca bloqueia esperando o lote. Retomar um job pausado por orçamento é criar outro job sobre o mesmo lote. Lotes acima do limite de upload entram pela linha de comando. Detalhe em `docs/specs/08-api-export-supressao.md`.

## 11. Processamento em lote

Estados de job: `QUEUED`, `RUNNING`, `PAUSED_BUDGET`, `COMPLETED`, `COMPLETED_WITH_ERRORS`, `FAILED`, `CANCELLED`.

- Um processo worker com `MAX_COMPANY_CONCURRENCY` tarefas assíncronas. Itens são reservados com `FOR UPDATE SKIP LOCKED` e um prazo de posse; item de worker morto volta para a fila quando o prazo expira.
- Itens criados sob demanda: a etapa seguinte de uma empresa nasce quando a anterior termina. Empresas já iniciadas têm prioridade sobre empresas novas.
- Lote semeado em páginas de 500 a 1.000 empresas, ordenadas por raiz de CNPJ com a matriz primeiro. Nunca carregar milhões de linhas em memória.
- Limite de 1 requisição simultânea por host e limites próprios por provedor.
- Retry exponencial com jitter, respeitando `Retry-After`, no máximo 3 tentativas. Erro definitivo não é repetido.
- Antes de cada chamada paga, reservar o custo estimado de forma atômica; depois da resposta, reconciliar com o custo real. Sem saldo, o job vai para `PAUSED_BUDGET`: as etapas gratuitas continuam e as pagas esperam.
- Tarifas em `config/tariffs.toml`, por provedor, operação e vigência. Nenhum preço no código.
- Validade por tipo de resultado (`DOMAIN_TTL_DAYS`, `EMAIL_CHECK_TTL_DAYS`, `SEARCH_RETRY_DAYS`). Dado dentro da validade faz a etapa terminar como `SKIPPED`.
- Transações curtas; upserts preservam qualidade e origem.

Começar com 10 tarefas e medir gargalos reais. Detalhe em `docs/specs/07-worker-orcamento.md`.

## 12. Configuração

`.env.example`, sem credenciais reais:

```dotenv
APP_ENV=development
APP_NAME=lead-intelligence-br
DATABASE_URL=postgresql+asyncpg://app:localdev@postgres:5432/leads
API_KEY=
SUPPRESSION_PEPPER=

SEARCH_PROVIDER=fake
BRAVE_API_KEY=
LLM_PROVIDER=fake
LLM_MODEL=
OPENAI_API_KEY=
EMAIL_VERIFIER_PROVIDER=fake
MILLIONVERIFIER_API_KEY=

ALLOW_PAID_PROVIDERS=false
JOB_DEFAULT_BUDGET_USD=10.00
MAX_CONCURRENT_JOBS=2
MAX_COMPANY_CONCURRENCY=10
MAX_SEARCHES_PER_COMPANY=1
MAX_HEURISTIC_CANDIDATES=6
MAX_PAGES_PER_DOMAIN=5
CRAWL_TIMEOUT_SECONDS=15
CRAWL_MAX_RESPONSE_BYTES=2097152
CRAWLER_USER_AGENT=
SHARED_DOMAIN_ROOT_THRESHOLD=5
DOMAIN_TTL_DAYS=90
EMAIL_CHECK_TTL_DAYS=90
SEARCH_RETRY_DAYS=180
REGISTRY_SNAPSHOT_DIR=/data/rfb
LOG_LEVEL=INFO
```

O ambiente de desenvolvimento funciona sem chaves externas, com fakes e fixtures. Um provedor real só é usado com a chave preenchida e `ALLOW_PAID_PROVIDERS=true`.

### Docker Compose

Serviços: `api`, `worker`, `postgres`.

```bash
cp .env.example .env
docker compose up -d --build
docker compose exec api alembic upgrade head
docker compose exec api pytest
docker compose logs -f worker
```

Linha de comando:

```bash
docker compose exec api python -m app.cli import-companies --file /data/radarlead/barbearias-SC.csv
docker compose exec api python -m app.cli registry load --dir /data/radarlead --snapshot 2026-12
docker compose exec api python -m app.cli eval-domains --golden tests/golden/domains.csv
```

Os dois primeiros comandos leem a mesma lista do RadarLead, nessa ordem: primeiro a importação, depois o registro. `--snapshot` é o mês da base da Receita que o RadarLead usou.

A documentação OpenAPI fica em http://localhost:8000/docs em desenvolvimento e é desabilitada em produção.

---

## 13. Controle de custos

Referências comerciais consultadas em 21 de dezembro de 2026. Preços, câmbio e condições podem mudar.

| Operação | Referência |
|---|---|
| Brave Search | US$ 5 por 1.000 buscas; US$ 5 de crédito por mês |
| DataForSEO, fila padrão | US$ 0,60 por 1.000 páginas de resultado; depósito mínimo de US$ 50 |
| Serper | US$ 50 por 50 mil consultas; US$ 375 por 500 mil (fontes secundárias; confirmar no cadastro) |
| MillionVerifier | US$ 39 por 10 mil; US$ 89 por 50 mil; US$ 149 por 100 mil; US$ 449 por 1 milhão; créditos sem validade |
| IA em lote (OpenAI, Anthropic) | Metade do preço normal |
| Telefone | Sem custo, validação local |

Ordem de grandeza com as premissas da v1 (metade das empresas precisa de busca, 3 e-mails por empresa):

| Item | 1.000 empresas | 1 milhão de empresas |
|---|---|---|
| Busca na Brave | Dentro do crédito mensal | US$ 2.500 |
| Busca no DataForSEO | | US$ 300 |
| Verificação de e-mail | US$ 39 (pacote mínimo) | Cerca de US$ 1.350 |
| IA | Centavos | Centenas de dólares com modelo pequeno (estimativa) |

A busca domina a conta em escala, e o funil gratuito existe para derrubar a premissa de que metade das empresas precisa dela. A fração real é medida no piloto. O orçamento de R$ 300 a 500 da v1 continua suficiente para a prova de conceito: o gasto esperado de API é de US$ 40 a 45, sem custo de desenvolvimento nem de infraestrutura.

Como os créditos de verificação não vencem, medir o volume no piloto e comprar a faixa maior: o custo por mil cai de US$ 3,90 no pacote de 10 mil para US$ 0,45 no de 1 milhão.

Métricas financeiras:

```text
custo_por_empresa_processada = custo_total_do_lote / empresas_processadas
custo_por_dominio_confirmado = custo_total_do_lote / dominios_confirmados
custo_por_contato_util = custo_total_do_lote / contatos_confirmados_e_validos
```

Evitar divisão por zero; contabilizar taxas, tentativas, resultados sem resposta e créditos mínimos. Comparar provedores na mesma amostra.

## 14. Segurança e governança

- Autenticação por chave de API; RBAC antes de qualquer exposição a terceiros.
- HTTPS em produção e segredos fora do código.
- SSRF: bloquear loopback, redes privadas, link-local, endereços reservados, URLs com credenciais e esquemas que não sejam HTTP(S); revalidar o destino após a resolução e a cada redirecionamento; fixar o IP validado na conexão para impedir DNS rebinding; restringir a saída de rede.
- Limitar tamanho de respostas, redirecionamentos, timeouts e tipos MIME.
- Sanitizar exportações CSV contra formula injection.
- Não executar código retornado por um site ou pelo LLM, nem confiar em instruções embutidas nas páginas.
- Minimizar dados pessoais e mascarar contatos nos logs. CPF embutido em razão social é removido na importação.
- Do cadastro da Receita, guardar situação, natureza, CNAE, domínio do e-mail e os contatos cadastrais (e-mail, telefones 1 e 2) com origem `REGISTRY`. Quadro societário não é lido.
- Da lista do RadarLead, ler só as colunas usadas (spec 01); endereço, redes sociais, quantidade de sócios e as demais colunas nunca saem do arquivo. O JSON da exportação (nomes de sócios e trechos de evidência) nunca é aberto, e nenhum arquivo real exportado entra no repositório (ADR-0008).
- E-mail com cara de pessoa física e endereço desofuscado são guardados com marcação própria (`looks_personal`, `deobfuscated`) e saem na exportação; filtrar por eles é escolha do operador (ADR-0005).
- Avaliar base legal, necessidade, expectativa do titular e salvaguardas antes de importar ou compartilhar contatos.
- Registrar fonte, finalidade, retenção, exclusão, oposição e atualização.
- Verificar a lista de supressão na importação, no crawl, antes da verificação paga e na exportação. Suprimir exclui o contato armazenado e impede a reentrada.
- Formalizar contratos com provedores de dados e IA quando aplicável.
- Endereço entregável não é consentimento para marketing.

Referência ANPD: https://www.gov.br/anpd/pt-br/assuntos/noticias/anpd-lanca-guia-orientativo-sobre-legitimo-interesse

Esta seção descreve requisitos de produto e não substitui a avaliação jurídica da operação concreta.

## 15. Observabilidade e testes

Métricas, tiradas de `jobs`, `job_items`, `provider_usage` e dos contadores do job:

- Empresas importadas, inativas descartadas e processadas.
- Domínios confirmados por origem, em revisão e não encontrados.
- Fração de empresas que chega à busca paga.
- Domínios `needs_js`, compartilhados e bloqueados por robots.txt.
- Contatos por departamento e por origem; e-mails com cara de pessoa física e desofuscados.
- E-mails por status de entregabilidade.
- Erros, 429, timeouts, retries e etapas `SKIPPED` por validade.
- Custo estimado e real por lote e por provedor.
- Itens em revisão e excluídos por supressão.

Testes mínimos:

- CNPJ numérico e alfanumérico, válido e inválido; normalização de nomes e domínios.
- Empresas homônimas e matriz/filial; herança por raiz.
- Domínio gratuito não usado como vínculo; agregador e domínio compartilhado nunca confirmados.
- Candidato por heurística com nome compatível e sem CNPJ vai para revisão.
- MX válido não comprova caixa; Null MX, catch-all e unknown.
- Parsing de contatos publicados e classificação.
- Telefone válido em formato nunca declarado ativo.
- Fetcher impedindo endereços privados, rebinding e redirecionamentos inseguros.
- Respostas maliciosas de sites e do LLM.
- Supressão impedindo reimportação, crawl e exportação.
- Jobs idempotentes, retomada após queda, orçamento sob concorrência e cancelamento.
- Adaptadores de provedores testados com fixtures, nunca com base real nem custo real no CI.

Testes de carga ficam para depois do piloto.

## 16. Plano de execução

```mermaid
flowchart LR
    F0[Fase 0: contratos e esqueleto] --> T1[T1 Ingestão]
    F0 --> T2[T2 Receita]
    F0 --> T3[T3 Domínio]
    F0 --> T4[T4 Crawler e extração]
    F0 --> T5[T5 Classificação e score]
    F0 --> T6[T6 Validação]
    F0 --> T7[T7 Worker e orçamento]
    F0 --> T8[T8 API, exportação e supressão]
    T4 -.->|fetcher seguro| T3
    T6 -.->|resolvedor DNS| T3
    T1 --> F2[Fase 2: integração e piloto]
    T2 --> F2
    T3 --> F2
    T4 --> F2
    T5 --> F2
    T6 --> F2
    T7 --> F2
    T8 --> F2
```

| Etapa | Spec | Caminhos próprios | Depende de |
|---|---|---|---|
| Fase 0: contratos e esqueleto | `00-fase0-contratos.md` | Tudo o que é compartilhado | |
| T1 Ingestão | `01-ingestao.md` | `app/services/ingestion/` | Fase 0 |
| T2 Receita | `02-receita.md` | `app/services/registry/` | Fase 0 |
| T3 Domínio | `03-dominio.md` | `app/services/domain_discovery/`, `app/services/company_matching/`, `app/providers/search/`, `app/providers/llm/` | Fase 0; a avaliação na amostra usa o fetcher da T4 e o DNS da T6 |
| T4 Crawler e extração | `04-crawler-extracao.md` | `app/services/crawling/`, `app/services/contact_extraction/`, `app/providers/http/` | Fase 0 |
| T5 Classificação e score | `05-classificacao-score.md` | `app/services/classification/`, `app/services/scoring/` | Fase 0 |
| T6 Validação | `06-validacao.md` | `app/services/email_validation/`, `app/services/phone_validation/`, `app/providers/dns/`, `app/providers/email/` | Fase 0 |
| T7 Worker e orçamento | `07-worker-orcamento.md` | `app/worker/` | Fase 0 |
| T8 API, exportação e supressão | `08-api-export-supressao.md` | `app/api/`, `app/services/compliance/`, `app/services/review/`, `app/services/export/` | Fase 0 |
| Fase 2: integração e piloto | `09-fase2-integracao-piloto.md` | `tests/integration/` e correções pontuais | T1 a T8 |

**Fase 0** é sequencial, com um agente e revisão humana linha a linha: é o único ponto em que um erro se multiplica por oito. Em paralelo, o dono rotula a amostra.

**Fase 1** roda as oito trilhas ao mesmo tempo, cada uma em seu worktree. T4 e T6 entregam primeiro o fetcher seguro e o resolvedor DNS, porque a avaliação da T3 depende deles.

**Ordem de início (ADR-0008, 2026-12-21).** A **T1 é a primeira trilha depois da Fase 0**: a entrada principal passa a ser a lista exportada pelo RadarLead (CSV, troca de arquivos), e é ela que alimenta todas as outras. Em seguida vem a **T2 reduzida** (registro a partir da lista, sem carregar os dados abertos da Receita). As demais trilhas seguem como descrito acima. O ADR-0008 foi aceito pelo dono em 2026-12-22 e as seções 1, 3, 4, 6.1, 6.2, 8, 12 e 14 já descrevem esse desenho. Fica pendente só a confirmação, com o autor do RadarLead, de que todo CNPJ exportado está ativo; ela afeta a T2, não a T1.

**Fase 2** liga provedores reais, roda 100 empresas, depois 1.000, e fecha com as decisões abaixo.

Decisões que o piloto destrava:

| Pergunta | Medida | Se passar do limite |
|---|---|---|
| Vale renderizar JavaScript? | Fração de domínios `needs_js` | Avaliar Playwright |
| Vale LLM na classificação? | Fração de contatos `UNKNOWN` | Avaliar classificador com LLM |
| Trocar o provedor de busca? | Precisão e custo por domínio confirmado, na mesma amostra | Adotar o mais barato que mantenha a precisão |
| Precisa de mais de um worker? | Vazão e tempo de fila | Segundo processo e Redis para limites |
| Pode escalar? | Precisão de 95% ou mais e custo por contato útil aceito | Lotes de 10 mil, 100 mil e 1 milhão |

Esforço do dono, em ordem de grandeza e sem promessa: 20 a 30 horas de revisão, rotulagem e piloto. O piloto com dados reais é a parte que subagente não comprime.

## 17. Critérios de aceitação do MVP

- Importar e reimportar 1.000 empresas sem duplicação.
- Processar entradas inválidas sem derrubar o lote.
- Encerrar empresas não ativas sem nenhuma chamada paga.
- Rodar a passada gratuita no lote inteiro e estimar a passada paga antes de executá-la.
- Acompanhar progresso e custo por job.
- Recuperar o processamento após falha ou reinicialização.
- Pausar chamadas pagas ao atingir o orçamento.
- Confirmar domínios somente com evidências válidas; nunca confirmar agregador ou domínio compartilhado.
- Fazer um único crawl por domínio e uma única verificação por e-mail dentro da validade.
- Não exportar contatos hipotéticos nem suprimidos; exportar a origem de cada contato.
- Exibir origem, departamento, status e data de verificação.
- Validar telefones sem alegar atividade.
- Exportar CSV e passar nos testes automatizados.
- Precisão de domínio de 95% ou mais entre os vínculos confirmados automaticamente, medida na amostra rotulada; cobertura reportada à parte.
- Custo por contato útil medido antes de escalar.

## 18. Orientações para subagentes

1. Este README e a spec da trilha são a especificação. Em conflito, vale o README; avise o dono.
2. Uma trilha por agente, um worktree por trilha. Trabalhe só nos caminhos próprios da spec.
3. Não edite `app/domain/`, `app/core/`, `app/repositories/`, `migrations/`, `app/wiring.py`, `app/cli.py` nem `config/`. Se precisar de mudança neles, pare e descreva o pedido; o dono aplica e avisa as outras trilhas.
4. Escreva os testes de aceite da spec antes da implementação.
5. Nenhum teste usa rede, chave ou dado real. Chamadas pagas ficam desligadas por padrão.
6. Não introduza serviço externo, dependência ou tabela fora da spec.
7. Não invente endpoints nem modelos de terceiros: valide na documentação oficial e registre em `docs/provider-contracts.md`.
8. Código tipado, modular e testável. Handlers de etapa são idempotentes.
9. Trilhas sensíveis (T4, T6 no que toca a provedores, T8 e o matcher da T3) passam por um agente revisor que não escreveu o código.
10. Ao terminar, entregue: o que foi feito, decisões tomadas, limitações e o que ficou de fora.

**Pronto** significa `make lint type test` verde, sem rede, com os testes de aceite da spec cobertos.

**Primeira tarefa, Fase 0:**

> Leia `README.md` e `docs/specs/00-fase0-contratos.md`. Antes de alterar arquivos, apresente um plano curto. Entregue o esqueleto do repositório, contratos, modelos, migração inicial, repositórios, fakes, stubs dos caminhos fixos e fixtures, com `make lint type test` verde e sem rede. Não implemente lógica de nenhuma trilha. Ao final, liste os comandos para executar o projeto e os testes realizados.

**Modelo de tarefa para uma trilha:**

> Você é o agente da trilha {T}. Leia `README.md` (seções 2, 4 e 5), `docs/specs/00-fase0-contratos.md` e `docs/specs/{arquivo da trilha}`. Trabalhe só nos caminhos próprios da spec e substitua os stubs do seu diretório. Se precisar mudar um arquivo congelado, pare e descreva o pedido. Escreva primeiro os testes de aceite. Termine com `make lint type test` verde e entregue resumo, decisões, limitações e pendências.