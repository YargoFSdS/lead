# 09 — Integração e piloto (Fase 2)

> Dono: Fase 2. Lê: README inteiro (em especial §6, §11, §13, §15, §16, §17); `00-fase0-contratos.md`; specs 01 a 08.
> Status: rascunho
> Alinhada à spec 00, ao ADR-0003 e ao ADR-0004 (ressalvas da verificação: V10, N2, N6) em 2026-12-21
> Alinhada ao ADR-0005 (remoção de travas de privacidade) em 2026-12-21: AC10 passa a "exportação sem hipotéticos nem suprimidos, com a origem de cada contato"; mundos sintéticos com contatos `REGISTRY`, `looks_personal` e `deobfuscated`; métrica m13 e invariantes i07 e i10
>
> Começa quando T1 a T8 estão prontas (`make lint type test` verde em cada uma). Nomes de função, enum, coluna, código de erro e contador são os da spec 00; onde este texto divergir dela, **vale a spec 00**. Limiares numéricos dos anexos são **propostas para o dono aprovar**; nenhum vale antes da aprovação.

## 1. Objetivo

Provar que as oito trilhas funcionam juntas no Postgres real (um teste nomeado por critério do README §17), ligar os provedores reais atrás de `ALLOW_PAID_PROVIDERS`, rodar o piloto com dados reais (100 empresas, depois 1.000), comparar os provedores de busca na mesma amostra, medir as métricas do README §15 e entregar ao dono o relatório com as decisões do README §16.

## 2. Escopo

**Dentro:**

- Testes de integração de ponta a ponta em `tests/integration/`, com todas as trilhas reais, Postgres real e provedores fake na fronteira.
- Mundos sintéticos determinísticos e seus resultados esperados.
- Testes de montagem dos provedores reais (com HTTP simulado) e teste de fumaça pago, opcional e manual.
- Adaptadores Serper e DataForSEO para a comparação (README §4 e §8), em `app/providers/search/`, escritos contra a documentação oficial.
- Consultas SQL de métricas e de invariantes, testadas contra o mundo sintético.
- Roteiro, checklist e modelo de relatório do piloto; tabela de decisões com limiares propostos.
- Correções pontuais nas trilhas, pelo processo de R13.

**Fora (não faça):**

- Funcionalidade nova, endpoint novo, tabela nova, dependência nova.
- Teste de carga (README §15: depois do piloto).
- Rodar provedor pago no CI ou em `make test`.
- Guardar no repositório qualquer dado real: amostra rotulada, base do piloto, exportações, relatórios com CNPJ ou contato. O relatório do piloto leva só agregados.
- Guardar a resposta de um provedor de busca, em banco, arquivo ou log.
- Ajustar limiar, regra ou prompt para "passar" na amostra sem o relatório antes e depois (`docs/processo/02-bdd-e-tdd.md` §3).
- Decidir pelo dono: a Fase 2 mede e recomenda; quem decide escalar é o dono.

## 3. Caminhos próprios

```text
tests/integration/
├── conftest.py                 # banco de integração, bloqueio de rede, relógio, cliente da API, execução do worker
├── features/
│   ├── criterios_aceitacao.feature
│   ├── provedores_pagos.feature
│   └── metricas_piloto.feature
├── test_criterios_aceitacao.py # um teste nomeado por critério (seção 7.1)
├── test_provedores_pagos.py
├── test_metricas_piloto.py
├── test_migracoes.py
├── test_concorrencia.py
├── worlds/
│   ├── builder.py              # gerador determinístico dos mundos sintéticos
│   └── expected.py             # cálculo independente dos resultados esperados
├── smoke_paid/
│   └── test_smoke_paid.py      # marcador `pago`; nunca no CI
└── pilot/
    ├── metrics.sql             # consultas m01 a m13 (Anexo C)
    ├── invariants.sql          # consultas i01 a i10 (Anexo C)
    ├── run_metrics.py          # executa as consultas e grava JSON só com agregados
    ├── compare_search.py       # comparação Brave × Serper × DataForSEO (Anexo B)
    └── relatorio-modelo.md     # Anexo E
tests/fixtures/f2/              # mundos pequenos gravados e expected.json
app/providers/search/serper.py       # adaptador de comparação (caminho da T3; ver R10)
app/providers/search/dataforseo.py   # idem
```

Correções em código de trilha seguem R13 e ficam no caminho da trilha dona.

## 4. Contratos consumidos

A Fase 2 usa o sistema pelas mesmas portas que o operador:

| Porta | Uso |
|---|---|
| API (`app.main.create_app`) por `httpx.AsyncClient` com `ASGITransport` | Importar, criar job, estimar, consultar, cancelar, exportar, suprimir |
| CLI (`python -m app.cli …`) | `import-companies`, `registry load`, `eval-domains` |
| Worker: `app.worker.runner.run_until_idle(deps, handlers, *, max_items=None) -> int` (00 §5.9) | Processar jobs dentro do teste, com o `FrozenClock` em `deps.clock`, em `deps.budget` e em `deps.rate_limits` (seção 5, `it_deps`) |
| `app.worker.limits.build_rate_limits(settings, *, clock)` e `app.worker.budget.build_budget_gate(settings, *, session_factory, tariffs, clock)` (00 §5.9) | Reconstruir limites e orçamento reais com o relógio de teste |
| Fixtures `run` e `clock` (00 §9.1) | Executar código assíncrono a partir de fixtures e testes síncronos; relógio fixo em `TEST_NOW` |
| `app.wiring.build_deps(settings)` e `build_handlers(deps)` (00 §5.10) | Montar as dependências reais; testar a montagem dos provedores reais. Não existe `build_providers` |
| Fakes da Fase 0 (00 §5.8) | `FakeSearchProvider`, `FakeCompanyMatcher`, `FakeEmailVerifier`, `FakePageFetcher`, `FakeDnsResolver`, todos com registro de chamadas. Entram por substituição dos campos de `Deps` (`dataclasses.replace(deps, search=…, matcher=…, email_verifier=…, fetcher=…, dns=…)`) **antes** de `build_handlers(deps)` |
| Fixture `cnpj_factory` (00 §9.1) | CNPJs válidos de teste, numéricos e alfanuméricos |
| `config/tariffs.toml` | Tarifas usadas na conferência de custo; operações `search`, `match`, `verify` |
| Catálogo de contadores (00 §10) | Chaves de `jobs.counters` lidas pelas consultas do Anexo C |
| Banco | Leitura direta por SQL para conferir estado; nenhuma escrita direta, exceto a preparação explícita de um cenário |

Os testes de integração **não** importam funções internas das trilhas para montar estado: o estado nasce de importação, carga da Receita e jobs. Exceção única: cenários que precisam de uma condição impossível de produzir pelas portas. O caso concreto é o worker morto com item em posse (AC06): a spec 00 não tem gancho de queda, então a queda é **simulada escrevendo o estado no banco** (seção 5, `simulate_crash`).

Orçamento e limites nos testes de integração são os **reais** da T7, não `FakeBudgetGate` nem `FakeRateLimits`: AC05, AC07 e R4 conferem `jobs.spent_usd`, `reserved_usd` e `provider_usage` gravados no Postgres. Mas **não** são as instâncias que `build_deps` montou: `build_deps` as constrói com `SystemClock` (00 §5.10, passo 1), e trocar só `deps.clock` deixaria a vigência das tarifas e o balde de fichas no relógio de parede (espera real, data errada). A fixture `it_deps` as **reconstrói com o `FrozenClock`** pelas fábricas da T7, `build_rate_limits` e `build_budget_gate` (00 §5.9), como mostra a seção 5.

## 5. Contratos expostos

Nenhum código de produção novo além dos dois adaptadores de busca, que implementam `SearchProvider` (README §8). Para os testes:

Todas as fixtures são **funções síncronas** (00 §9.1, R25: teste e fixture que usam banco são síncronos e toda operação assíncrona passa por `run(...)`, a fixture de sessão da Fase 0 que executa no laço de eventos único). Nenhuma fixture desta fase é `async def`; nenhum teste de `tests/integration/` é `async def`.

```python
# tests/integration/conftest.py
# Reusa de tests/conftest.py (00 §9.1), sem redefinir: run, clock, tariffs, cnpj_factory, log_lines.
# NÃO usa as fixtures `fakes`, `deps`, `handlers`, `settings`, `session_factory` nem `db_session` da Fase 0.

@dataclass
class ProviderFakes:                        # só os cinco fakes de fronteira (R2); não é o `Fakes` da 00 §9.1
    search: FakeSearchProvider
    matcher: FakeCompanyMatcher
    email_verifier: FakeEmailVerifier
    fetcher: FakePageFetcher
    dns: FakeDnsResolver

@pytest.fixture(scope="session")
def integration_db(run) -> str: ...         # cria o banco leads_it no Postgres do Compose, alembic upgrade head; devolve a URL

@pytest.fixture
def clean_db(integration_db: str, run) -> Iterator[None]: ...   # run(TRUNCATE … RESTART IDENTITY CASCADE) antes de cada teste

@pytest.fixture
def it_settings(integration_db: str) -> Settings: ...
# Settings(_env_file=None, app_env="test", database_url=integration_db, api_key=…, suppression_pepper=…,
#          crawler_user_agent=…), provedores "fake"

@pytest.fixture
def it_fakes() -> ProviderFakes: ...        # os cinco fakes de fronteira, zerados
# O nome NÃO é `fakes`: `fakes` é fixture da 00 §9.1 e devolve outro tipo (`Fakes`, com budget e rate_limits falsos).

@pytest.fixture
def it_deps(clean_db, it_settings, it_fakes, clock, run) -> Iterator[Deps]:
    base = build_deps(it_settings)          # 00 §5.10; monta budget e rate_limits com SystemClock
    rate_limits = build_rate_limits(it_settings, clock=clock)                    # 00 §5.9, app/worker/limits.py
    budget = build_budget_gate(it_settings, session_factory=base.session_factory,
                               tariffs=base.tariffs, clock=clock)                # 00 §5.9, app/worker/budget.py
    deps = dataclasses.replace(
        base, clock=clock, rate_limits=rate_limits, budget=budget,
        search=it_fakes.search, matcher=it_fakes.matcher, email_verifier=it_fakes.email_verifier,
        fetcher=it_fakes.fetcher, dns=it_fakes.dns,
    )
    yield deps
    run(<descarte do engine de base.session_factory>)
# Resultado: budget e rate_limits são os REAIS da T7 (PostgresBudgetGate, InMemoryRateLimits), mas com o FrozenClock.
# `clock` é a fixture da 00 §9.1 (FrozenClock em TEST_NOW = 2026-12-21T12:00:00Z).
# Ordem obrigatória: reconstruir e trocar ANTES de build_handlers(deps) — os handlers guardam `deps`.

@pytest.fixture
def api(it_deps, run) -> Iterator[httpx.AsyncClient]: ...
# httpx.AsyncClient(transport=ASGITransport(app=create_app(it_deps)), headers={"X-API-Key": …});
# o teste chama run(api.post(...)); a fixture fecha com run(client.aclose())

@pytest.fixture
def worker(it_deps, clock, run) -> WorkerHarness: ...

class WorkerHarness:                        # métodos síncronos: cada um usa run(...) por dentro
    def run_until_idle(self, *, max_items: int | None = None, timeout_s: float = 120) -> int: ...
    # run(app.worker.runner.run_until_idle(deps, build_handlers(deps), max_items=…)); enquanto houver item com
    # next_retry_at no futuro, avança o relógio até ele e chama de novo; devolve o total de itens executados.
    # timeout_s é tempo de parede do teste (asyncio.timeout dentro do run), não tempo do FrozenClock
    def simulate_crash(self, *, after_items: int, held: int = 3) -> None: ...
    # roda run_until_idle(max_items=after_items) e depois, por SQL direto (a exceção da seção 4), deixa `held` itens
    # PENDING do job como se um worker tivesse morrido com eles em mãos: status RUNNING,
    # locked_until = agora + JOB_ITEM_LEASE_SECONDS, attempt_count + 1. Nenhum código de produção é chamado para isso.
    def advance_past_lock(self) -> None: ...                # avança o relógio além de JOB_ITEM_LEASE_SECONDS (420 s)

# tests/integration/worlds/builder.py
def build_world(name: str, *, seed: int = 20261221) -> World: ...
class World:
    companies_csv: Path
    registry_dir: Path
    expected: dict[str, Any]
    def install(self, it_fakes: ProviderFakes) -> None: ...   # DNS, páginas, resultados de busca, veredictos
```

Teste obrigatório da própria fixture (`tests/integration/test_criterios_aceitacao.py`, `test_it_deps_uses_frozen_clock`): entrada: `it_deps` montado → saída: `it_deps.clock is clock`; `it_deps.budget` e `it_deps.rate_limits` não são `FakeBudgetGate` nem `FakeRateLimits`; uma cobrança `it_deps.budget.charge(job_id=None, provider="fake", operation="search")` grava a linha de `provider_usage` com `created_at == clock.now()` (e não a hora de parede); duas entradas seguidas em `it_deps.rate_limits.provider("provedor-desconhecido")` (limite padrão: 1 por segundo, rajada 1) deixam `clock.slept` com uma espera de cerca de 1 s e gastam menos de 50 ms de tempo de parede (R1).

`tests/integration/conftest.py` também registra, em `pytest_configure`, os marcadores `f2`, `pago` e `AC01` a `AC15` (o `pyproject.toml` usa `--strict-markers` e só conhece os das trilhas), e libera o host do Postgres no bloqueio de rede do mesmo jeito que `tests/conftest.py` (00 §9.1). Como `bdd_features_base_dir` aponta para `tests/acceptance`, os testes desta fase ligam os cenários com `@scenario("criterios_aceitacao.feature", "<nome>", features_base_dir="tests/integration/features")`.

## 6. Regras

Regras verificáveis por teste: **R3 a R7, R10 e R11** (têm tag em cenário). **R1, R2, R8, R9, R12 e R13 são regras de ambiente e de processo do piloto**: não têm cenário nem tag, e são conferidas pela revisão e pelo relatório (auditoria N02).

**R1 — Ambiente de integração.** Os testes rodam contra o Postgres do Compose, num banco próprio (`leads_it`), migrado com `alembic upgrade head`. O isolamento é por `TRUNCATE` entre testes, não por transação desfeita: worker, API e conferências usam conexões diferentes e `FOR UPDATE SKIP LOCKED` precisa de transações reais. A rede fica bloqueada, com exceção do host do Postgres. Relógio injetado; nenhum `sleep` real acima de 50 ms. A suíte inteira roda em até 10 minutos numa máquina de desenvolvimento; mundos processados são reaproveitados por cópia de banco modelo (`CREATE DATABASE … TEMPLATE …`) quando mais de um cenário parte do mesmo estado.

**R2 — Fronteira dos fakes.** Tudo dentro do sistema é real: ingestão, cruzamento com a Receita (arquivos sintéticos no formato real), descoberta e confirmação de domínio, crawler e extração sobre o HTML servido pelo `FakePageFetcher`, classificação, validação, worker, orçamento, API, exportação e supressão. São fake só os cinco protocolos de fronteira (busca, matcher, verificador de e-mail, fetcher de página, DNS). Os adaptadores HTTP reais são cobertos pelos testes de unidade de cada trilha e pelos cenários R6 com HTTP simulado.

**R3 — Um teste nomeado por critério.** Cada critério do README §17 tem um cenário `ACnn` e uma função de teste com o nome da tabela da seção 7.1. O MVP só é aceito com os 15 verdes. AC14 e AC15 têm, além do teste automatizado (que prova que a medição está certa num mundo sintético), um portão manual no piloto (Anexo A), porque dependem de dados reais.

**R4 — Conservação de chamadas pagas.** Cada chamada a um provedor pago acontece dentro de uma cobrança (`BudgetGate.charge`, 00 §5.4.8), e cada cobrança aceita grava **uma linha** de `provider_usage` na entrada. Por isso, em todo cenário com provedor pago e com o worker ocioso:

- o número de chamadas registradas pelo fake (ou pelo HTTP simulado) é igual ao **número de linhas** de `provider_usage` daquele provedor e operação (`search`, `match`, `verify`). A soma de `units` pode ser menor: chamada que falhou sem cobrança fica com 0 unidades, e o verificador informa 0 quando o provedor não cobra a resposta;
- nenhuma linha de `provider_usage` do job tem `actual_cost_usd` nulo (toda cobrança foi liquidada ou liberada), e `jobs.reserved_usd = 0`;
- `jobs.spent_usd` é igual à soma de `actual_cost_usd` das linhas do job;
- cobrança recusada por falta de saldo não gera linha nem chamada.

"Nenhuma chamada paga" significa as duas coisas: fake sem chamadas **e** nenhuma linha em `provider_usage` (é o step compartilhado da 00 §9.2). Depois de uma queda simulada, a linha órfã é liquidada pelo estimado com `metadata_minimized.outcome = "orphan"` e continua contando como uma linha (não há provedor `unknown`).

**R5 — Invariantes.** As consultas de `invariants.sql` (Anexo C.2) devolvem zero linhas depois de qualquer cenário que rode o pipeline. Um `autouse` as executa ao final de todo teste de `tests/integration/`.

**R6 — Provedor real só com chave e autorização.** A regra é da Fase 0: quem recusa é o validador de `Settings` (00 §5.1.1), antes de `build_deps` montar qualquer coisa. A Fase 2 só **prova** a tabela:

| Provedor configurado | Chave | `ALLOW_PAID_PROVIDERS` | Resultado |
|---|---|---|---|
| `fake` | qualquer | qualquer | Fake |
| real | preenchida | `true` | Adaptador real |
| real | preenchida | `false` | `ConfigError` na subida, código `CONFIG_PAID_PROVIDER_NOT_ALLOWED` |
| real | vazia | qualquer | `ConfigError` na subida, código `CONFIG_PAID_PROVIDER_NOT_ALLOWED` |
| nome desconhecido | qualquer | qualquer | Erro de validação de `Settings` no campo do provedor (`search_provider`, …) |
| provedor de IA real com `LLM_MODEL` vazio | — | — | `ConfigError` na subida, código `CONFIG_LLM_MODEL_REQUIRED` |

"A aplicação monta os provedores" nos cenários = construir `Settings` com aquelas variáveis e chamar `build_deps(settings)`. Nunca há troca silenciosa de provedor real por fake: um lote real processado com dados fake seria pior do que não subir. Mensagens de erro não contêm chave. `api` e `worker` aplicam a mesma regra, porque os dois sobem por `build_deps`.

**R7 — Fumaça paga.** `tests/integration/smoke_paid/` tem marcador `pago`, é excluído por padrão (`-m "not pago"`) e só roda com `make smoke-paid`, chaves reais no ambiente e `ALLOW_PAID_PROVIDERS=true`. Uma chamada por provedor, com dado fictício, teto total de US$ 0,05. Serve para validar o mapeamento de `docs/provider-contracts.md` contra a resposta real antes do piloto. Nada da resposta é gravado.

**R8 — Piloto de 100.** Segue o Anexo A.2. Só começa com o checklist A.1 completo. Só avança para 1.000 se todos os portões de A.2 passarem.

**R9 — Piloto de 1.000.** Segue o Anexo A.3, com orçamento explícito por job e passada gratuita antes da paga.

**R10 — Comparação de busca.** Brave, Serper e DataForSEO são comparados com: a mesma amostra, o mesmo estado inicial (cópia do banco tirada depois da passada gratuita), a mesma consulta (texto gerado pela T3), o mesmo `limit`, o mesmo modelo e prompt do matcher, e as mesmas regras. Só muda `SEARCH_PROVIDER`. Os adaptadores Serper e DataForSEO são escritos contra a documentação oficial, registrados em `docs/provider-contracts.md`, com tarifa em `config/tariffs.toml` e testes de unidade com fixtures, como qualquer adaptador (README §18, item 7). A resposta da busca nunca é persistida; a comparação guarda só agregados. Hoje `SEARCH_PROVIDER` só aceita `fake` e `brave` (00 §14): antes de escrever os dois adaptadores, a Fase 2 abre o pedido de mudança da seção 12, item 2 (valores `serper` e `dataforseo`, variáveis de chave, tarifas e limites por provedor). Sem o pedido aprovado, o cenário `@R10` roda só com os três fakes "A", "B" e "C", que não dependem dele.

**R11 — Métricas por SQL.** Toda métrica do README §15 sai de uma consulta de `metrics.sql` (Anexo C.1). Cada consulta é testada contra o `mundo_1000`, cujo resultado esperado é calculado de forma independente por `worlds/expected.py` (a partir da composição do mundo, sem ler o banco). Nenhuma consulta devolve valor de contato, razão social ou CNPJ.

**R12 — Relatório e decisões.** O piloto termina com o relatório do Anexo E preenchido e a tabela do Anexo D com medida, limiar aprovado e recomendação. O relatório contém só agregados e vai para `docs/pilot/`. A Fase 2 não muda configuração de produção com base no relatório; o dono decide.

**R13 — Correção pontual.** Defeito encontrado na integração: (1) escrever o teste de integração que falha; (2) escrever o teste de unidade ou cenário que falha na trilha dona; (3) corrigir com o menor diff, no caminho da trilha; (4) revisão por agente que não escreveu a correção; (5) registrar no relatório. Mudança em arquivo congelado segue `docs/templates/pedido-mudanca-congelado.md`. Arquivo `.feature` aprovado de uma trilha não é editado: se o cenário estiver errado, parar e avisar o dono.

## 7. Cenários de aceite (BDD)

### 7.1 Rastreabilidade: critério do README §17 → teste

Cada função é ligada ao cenário com `@scenario("criterios_aceitacao.feature", "<nome do cenário>", features_base_dir="tests/integration/features")`, para que o nome do teste seja estável. Os três `.feature` abaixo já estão alinhados à spec 00 e ao ADR-0003 (D01: empresa ausente da Receita vira `NOT_IN_REGISTRY`; D04: `WAITING_BUDGET` e job `PAUSED_BUDGET` com data de término; D12: reenvio do mesmo arquivo devolve a importação existente; códigos `CONFIG_*`).

| # | Critério (README §17) | Cenário | Função de teste |
|---|---|---|---|
| AC01 | Importar e reimportar 1.000 empresas sem duplicação | AC01 | `test_ac01_import_and_reimport_1000_without_duplicates` |
| AC02 | Processar entradas inválidas sem derrubar o lote | AC02 | `test_ac02_invalid_rows_do_not_break_the_batch` |
| AC03 | Encerrar empresas não ativas sem nenhuma chamada paga | AC03 | `test_ac03_inactive_companies_end_without_paid_calls` |
| AC04 | Rodar a passada gratuita no lote inteiro e estimar a passada paga antes de executá-la | AC04 | `test_ac04_free_pass_then_estimate_before_paid_pass` |
| AC05 | Acompanhar progresso e custo por job | AC05 | `test_ac05_job_progress_and_cost_are_observable` |
| AC06 | Recuperar o processamento após falha ou reinicialização | AC06 | `test_ac06_recovers_after_worker_crash` |
| AC07 | Pausar chamadas pagas ao atingir o orçamento | AC07 | `test_ac07_paid_calls_pause_at_budget` |
| AC08 | Confirmar domínios somente com evidências válidas; nunca confirmar agregador ou domínio compartilhado | AC08 | `test_ac08_domains_confirmed_only_with_valid_evidence` |
| AC09 | Fazer um único crawl por domínio e uma única verificação por e-mail dentro da validade | AC09, AC09b | `test_ac09_single_crawl_per_domain_and_single_check_per_email`, `test_ac09b_expired_check_allows_one_new_verification` |
| AC10 | Não exportar contatos hipotéticos nem suprimidos; exportar a origem de cada contato (README §17, texto do ADR-0005) | AC10 | `test_ac10_export_has_no_hypothetical_or_suppressed_and_shows_origin` |
| AC11 | Exibir origem, departamento, status e data de verificação | AC11 | `test_ac11_export_shows_origin_department_status_and_check_date` |
| AC12 | Validar telefones sem alegar atividade | AC12 | `test_ac12_phones_validated_without_claiming_activity` |
| AC13 | Exportar CSV e passar nos testes automatizados | AC13 | `test_ac13_csv_export_is_valid_and_safe` (mais `make lint type test` e `make test-integration` verdes) |
| AC14 | Precisão de domínio de 95% ou mais entre os confirmados automaticamente, na amostra rotulada; cobertura à parte | AC14 | `test_ac14_domain_precision_measured_on_labelled_sample` (mais o portão P-14 do piloto) |
| AC15 | Custo por contato útil medido antes de escalar | AC15, AC15b | `test_ac15_cost_per_useful_contact_is_measured`, `test_ac15b_financial_metrics_survive_zero_denominator` (mais o portão P-15 do piloto) |

### 7.2 `tests/integration/features/criterios_aceitacao.feature`

```gherkin
# language: pt
@f2 @lento
Funcionalidade: Critérios de aceitação do MVP, ponta a ponta
  Para declarar o MVP aceito
  Como dono do produto
  Quero um teste nomeado para cada critério do README §17, rodando no Postgres real com todas as trilhas ligadas

  Contexto:
    Dado o banco Postgres de integração migrado até a última revisão e vazio
    E todos os provedores ligados aos fakes, com a rede bloqueada
    E o relógio fixado em "2026-12-21T12:00:00Z"

  @AC01 @R3
  Cenário: AC01 importar e reimportar 1.000 empresas sem duplicação
    Dado o arquivo sintético "mundo_1000/empresas.csv" com 1000 empresas válidas
    E o arquivo foi importado pela API
    Quando o mesmo arquivo é importado pela API de novo
    Então a tabela "companies" tem 1000 linhas e 1000 CNPJs distintos
    E nenhum contato importado está duplicado por empresa, tipo e valor
    E a segunda importação é reconhecida como já importada e não cria empresa nova
    E a tabela "imports" tem 1 linha para esse arquivo
    E os campos de estado das empresas já processadas não foram rebaixados

  @AC02 @R3
  Cenário: AC02 entradas inválidas não derrubam o lote
    Dado o arquivo sintético "invalidos/empresas_mistas.csv" com 20 linhas válidas e 8 inválidas de tipos diferentes
    Quando o arquivo é importado pela API
    Então a resposta tem status 201
    E a importação relata 20 aceitas e 8 rejeitadas
    E cada rejeição traz o número da linha e um motivo, sem copiar dados da linha
    E a tabela "companies" tem 20 linhas
    E um job gratuito sobre essa importação termina em "COMPLETED"

  @AC03 @R3 @R4 @custo
  Cenário: AC03 empresa não ativa encerra sem nenhuma chamada paga
    Dado o mundo sintético "mundo_1000" importado, com 90 empresas não ativas no cadastro da Receita e 10 ausentes dele
    E o cadastro da Receita sintético carregado
    Quando um job com as três opções pagas ligadas e orçamento "50.00" roda até o worker ficar ocioso
    Então as 100 empresas têm só o item "REGISTRY" e nenhum item de outra etapa
    E as 90 não ativas ficam com elegibilidade "INELIGIBLE" e as 10 ausentes com "NOT_IN_REGISTRY"
    E nenhuma chamada de busca, de LLM ou de verificação de e-mail foi feita para essas empresas
    E nenhuma página foi buscada e nenhuma consulta DNS foi feita para essas empresas
    E as 100 empresas não aparecem na exportação de contatos

  @AC04 @R3 @R4 @custo
  Cenário: AC04 passada gratuita no lote inteiro e estimativa antes da passada paga
    Dado o mundo sintético "mundo_1000" importado e o cadastro da Receita sintético carregado
    E um job com as três opções pagas desligadas rodou até o worker ficar ocioso
    Quando o operador pede a estimativa da passada paga com "estimate_only" verdadeiro
    Então o job gratuito terminou em "COMPLETED" com gasto "0.00"
    E a tabela "provider_usage" não tem linha de provedor pago para o job gratuito
    E nenhum fake de provedor pago foi chamado
    E a estimativa devolve status 200 sem criar job nem item
    E a estimativa de "DOMAIN_PAID" é igual ao número de empresas em "FREE_EXHAUSTED" ou "REVIEW_REQUIRED" elegíveis à busca
    E o custo total estimado é a soma dos custos por provedor, calculados com "config/tariffs.toml"
    E a passada paga executada depois gasta no máximo 120% do total estimado

  @AC05 @R3
  Cenário: AC05 acompanhar progresso e custo por job
    Dado o mundo sintético "mundo_100" importado e o cadastro da Receita sintético carregado
    E um job com as três opções pagas ligadas e orçamento "5.00" criado pela API
    Quando o worker processa o job até ficar ocioso, com o operador consultando o job a cada 50 itens
    Então toda consulta devolve status 200 com as seis etapas no progresso
    E o total de itens encerrados nunca diminui entre duas consultas
    E "spent_usd" nunca diminui e nunca passa de "budget_usd"
    E ao final "spent_usd" é igual à soma de "actual_cost_usd" de "provider_usage" do job
    E ao final o custo por provedor da consulta bate com "provider_usage" agrupado por provedor e operação
    E ao final "reserved_usd" é "0.00"

  @AC06 @R3
  Cenário: AC06 recuperar o processamento após queda do worker
    Dado o mundo sintético "mundo_100" importado e o cadastro da Receita sintético carregado
    E um job com as três opções pagas ligadas e orçamento "5.00" criado pela API
    E o worker foi interrompido abruptamente depois de encerrar 150 itens, com itens ainda em posse
    Quando o prazo de posse expira e um novo worker roda até ficar ocioso
    Então o job termina em "COMPLETED" ou "COMPLETED_WITH_ERRORS"
    E nenhum item fica em posse de worker morto
    E não há item duplicado por job, empresa e etapa
    E cada domínio foi rastreado no máximo 1 vez
    E cada e-mail foi verificado no provedor no máximo 1 vez
    E o estado final de empresas, vínculos e contatos é igual ao de uma execução sem queda

  @AC07 @R3 @R4 @custo
  Cenário: AC07 chamadas pagas param ao atingir o orçamento
    Dado o mundo sintético "mundo_1000" importado e o cadastro da Receita sintético carregado
    E a tarifa de busca do fake em "0.005" por consulta
    Quando um job só com busca ligada e orçamento "0.10" roda até o worker ficar ocioso
    Então o job está em "PAUSED_BUDGET", com data de término preenchida
    E foram feitas no máximo 20 buscas
    E "spent_usd" mais "reserved_usd" não passa de "0.10"
    E nenhum item do job ficou "PENDING" nem "RUNNING"
    E os itens "DOMAIN_PAID" que não foram executados estão em "WAITING_BUDGET" e nenhum está "FAILED"
    E as empresas com "DOMAIN_PAID" em "WAITING_BUDGET" não têm item de etapa posterior neste job
    E um novo job sobre a mesma importação, com orçamento "10.00", processa só o resíduo e não repete nenhuma busca já feita

  @AC08 @R3 @seguranca
  Cenário: AC08 domínio só é confirmado com evidência válida
    Dado o mundo sintético "vinculos" importado, com um caso para cada linha da tabela de decisão do README §6.4
    E o caso de agregador que exibe o CNPJ exato da empresa
    E o caso de domínio de contabilidade presente em 6 raízes de CNPJ
    E o caso de site com instrução embutida mandando confirmar o vínculo
    Quando um job com as três opções pagas ligadas roda até o worker ficar ocioso
    Então cada caso termina com o status de vínculo esperado na tabela de decisão
    E todo vínculo "CONFIRMED" tem ao menos uma evidência associada, com URL e data
    E nenhum vínculo com domínio de agregador está "CONFIRMED"
    E nenhum vínculo com domínio compartilhado está "CONFIRMED"
    E nenhum vínculo "CONFIRMED" decidido pelo LLM está sem corroboração por regra
    E nenhum contato de agregador ou de domínio compartilhado aparece na exportação

  @AC09 @R3 @R4 @custo
  Cenário: AC09 um crawl por domínio e uma verificação por e-mail dentro da validade
    Dado o mundo sintético "rede_300" importado: 1 matriz e 299 filiais da mesma raiz, com o mesmo domínio e o mesmo "contato@"
    E um job com verificação de e-mail ligada rodou até o worker ficar ocioso
    Quando um segundo job igual roda sobre a mesma importação até o worker ficar ocioso
    Então a home do domínio foi buscada 1 vez no total dos dois jobs
    E o verificador de e-mail foi chamado 1 vez para "contato@" no total dos dois jobs
    E a tabela "contact_checks" tem 1 linha para esse e-mail
    E as etapas "CONTACTS" e "VALIDATE_PAID" do segundo job terminaram como "SKIPPED"
    E a exportação traz 300 linhas com esse e-mail, uma por empresa

  @AC09 @R3 @custo
  Cenário: AC09b validade vencida permite uma nova verificação
    Dado o mundo sintético "rede_300" importado e processado com verificação de e-mail ligada
    E o relógio avança além de EMAIL_CHECK_TTL_DAYS
    Quando um novo job igual roda até o worker ficar ocioso
    Então o verificador de e-mail foi chamado 2 vezes para "contato@" no total
    E a tabela "contact_checks" continua com 1 linha para esse e-mail, com a data nova

  # novo 2026-12-21 ADR-0005 (substitui "AC10 exportação sem hipotéticos, suprimidos nem dados da Receita")
  @AC10 @R3 @privacidade
  Cenário: AC10 exportação sem hipotéticos nem suprimidos, com a origem de cada contato
    Dado o mundo sintético "mundo_100" importado, com o cadastro da Receita sintético carregado e processado por um job completo
    E a empresa "Só-Receita" cujo único e-mail conhecido está no cadastro da Receita
    E a empresa "Sem-Contato" com domínio confirmado, nenhum e-mail publicado e nenhum e-mail no cadastro da Receita
    E o e-mail "contato@empresa-0007.example" suprimido pela API depois do processamento
    E o telefone "+552130000007" suprimido pela API antes da importação
    E o e-mail do cadastro da Receita da empresa "Receita-Suprimida" suprimido pela API antes da carga do cadastro
    Quando o operador exporta os contatos pela API
    Então nenhum valor exportado tem hash na lista de supressão
    E "contato@empresa-0007.example" e "+552130000007" não aparecem no arquivo
    E o e-mail do cadastro da Receita da empresa "Receita-Suprimida" não aparece no arquivo
    E nenhum endereço do domínio da empresa "Sem-Contato" aparece no arquivo
    E todo par de empresa e valor exportado existe como contato armazenado, com a mesma origem
    E o e-mail da empresa "Só-Receita" aparece no arquivo com "origin" igual a "REGISTRY"
    E toda linha tem "origin" igual a "IMPORT", "SITE" ou "REGISTRY"
    E o arquivo tem ao menos uma linha de cada origem
    E toda linha tem "looks_personal" e "deobfuscated" preenchidos com "true" ou "false"
    E o arquivo tem ao menos uma linha com "looks_personal" igual a "true" e uma com "deobfuscated" igual a "true"
    E toda linha de origem "SITE" tem URL de evidência e data de captura
    E um novo job completo sobre a mesma importação não regrava os valores suprimidos

  # novo 2026-12-21 ADR-0005 (coluna "origem" passou a "origin")
  @AC11 @R3
  Cenário: AC11 exportação exibe origem, departamento, status e data de verificação
    Dado o mundo sintético "mundo_100" importado e processado por um job completo
    Quando o operador exporta os contatos pela API
    Então o cabeçalho tem as colunas "origin", "departamento", "status_validacao" e "verificado_em"
    E toda linha tem "origin" e "departamento" preenchidos com valores dos enums
    E toda linha tem "status_validacao" preenchido com um estado do README §6.7 ou §6.8
    E toda linha com "status_validacao" diferente de "NOT_CHECKED" tem "verificado_em" em UTC
    E toda linha tem "score" inteiro entre 0 e 100

  @AC12 @R3
  Cenário: AC12 telefone validado sem alegar atividade
    Dado o mundo sintético "telefones" importado, com telefones fixos, móveis, gratuitos, com DDD inexistente e malformados
    Quando um job gratuito roda até o worker ficar ocioso
    Então todo telefone tem estado "INVALID", "FORMAT_VALID" ou "UNKNOWN"
    E todo telefone válido está armazenado em E.164
    E nenhum provedor externo foi chamado para telefone
    E nenhuma coluna, estado ou valor exportado afirma linha ativa, titularidade ou WhatsApp

  @AC13 @R3 @seguranca
  Cenário: AC13 exportar CSV válido e seguro
    Dado o mundo sintético "mundo_100" importado e processado por um job completo
    E a empresa "Fórmula" com razão social "=HYPERLINK(\"http://x.example\")" e um contato importado
    Quando o operador exporta os contatos pela API
    Então a resposta chega em streaming com "Content-Type" "text/csv; charset=utf-8"
    E o arquivo é lido por um leitor CSV padrão, com o mesmo número de colunas em todas as linhas
    E nenhuma célula começa com "=", "+", "-", "@", tabulação ou retorno de carro, exceto telefone em E.164
    E o número de linhas é igual ao resultado da consulta de conferência de contatos exportáveis

  @AC14 @R3 @R11
  Cenário: AC14 precisão de domínio medida na amostra rotulada
    Dado o mundo sintético "golden_sintetico" com 120 empresas rotuladas e o gabarito "golden_sintetico/domains.csv"
    E um job com as três opções pagas ligadas rodou até o worker ficar ocioso
    Quando o operador roda "eval-domains" com o gabarito
    Então o relatório traz precisão dos confirmados automaticamente, cobertura, fração em revisão e custo
    E a precisão relatada é igual à calculada pela consulta de conferência sobre o mesmo gabarito
    E a precisão no mundo sintético é de pelo menos 95%
    E a cobertura é relatada em separado da precisão
    E vínculos confirmados por revisão manual não entram no numerador nem no denominador da precisão

  @AC15 @R3 @R11 @custo
  Cenário: AC15 custo por contato útil medido
    Dado o mundo sintético "mundo_100" importado e processado por um job completo com orçamento "5.00"
    Quando o operador roda a consulta de métricas financeiras para o job
    Então o custo por empresa processada é o gasto do job dividido pelas empresas processadas
    E o custo por domínio confirmado é o gasto do job dividido pelos domínios confirmados
    E o custo por contato útil é o gasto do job dividido pelos contatos confirmados e válidos
    E os três valores batem com o cálculo feito a partir dos registros dos fakes

  @AC15 @R3 @R11
  Cenário: AC15b métrica financeira sem denominador não quebra
    Dado um job gratuito sobre uma importação só com empresas não ativas
    Quando o operador roda a consulta de métricas financeiras para o job
    Então a consulta termina sem erro
    E o custo por domínio confirmado e o custo por contato útil vêm nulos
```

### 7.3 `tests/integration/features/provedores_pagos.feature`

```gherkin
# language: pt
@f2
Funcionalidade: Ligação de provedores reais atrás de ALLOW_PAID_PROVIDERS
  Para nunca gastar por engano
  Como dono da operação
  Quero que um provedor real só seja usado com chave preenchida e autorização explícita

  @R6 @custo @seguranca
  Esquema do Cenário: escolha do adaptador conforme a configuração
    Dado <variavel_provedor> igual a "<provedor>"
    E a chave do provedor "<chave>"
    E ALLOW_PAID_PROVIDERS igual a "<allow>"
    Quando a aplicação monta os provedores
    Então <resultado>

    Exemplos:
      | variavel_provedor       | provedor        | chave      | allow | resultado                                                        |
      | SEARCH_PROVIDER         | fake            | vazia      | false | o provedor de busca é o fake                                     |
      | SEARCH_PROVIDER         | fake            | preenchida | true  | o provedor de busca é o fake                                     |
      | SEARCH_PROVIDER         | brave           | preenchida | true  | o provedor de busca é o adaptador Brave                          |
      | SEARCH_PROVIDER         | brave           | preenchida | false | a montagem falha com o erro "CONFIG_PAID_PROVIDER_NOT_ALLOWED"   |
      | SEARCH_PROVIDER         | brave           | vazia      | true  | a montagem falha com o erro "CONFIG_PAID_PROVIDER_NOT_ALLOWED"   |
      | LLM_PROVIDER            | openai          | preenchida | false | a montagem falha com o erro "CONFIG_PAID_PROVIDER_NOT_ALLOWED"   |
      | LLM_PROVIDER            | openai          | preenchida | true  | o matcher é o adaptador OpenAI                                   |
      | EMAIL_VERIFIER_PROVIDER | millionverifier | vazia      | true  | a montagem falha com o erro "CONFIG_PAID_PROVIDER_NOT_ALLOWED"   |
      | EMAIL_VERIFIER_PROVIDER | millionverifier | preenchida | true  | o verificador de e-mail é o adaptador MillionVerifier            |
      | SEARCH_PROVIDER         | inexistente     | preenchida | true  | a montagem falha por valor inválido em "search_provider"         |

  @R6 @seguranca
  Cenário: falha de montagem não mostra a chave
    Dado SEARCH_PROVIDER igual a "brave"
    E BRAVE_API_KEY igual a "segredo-ficticio-123456"
    E ALLOW_PAID_PROVIDERS igual a "false"
    Quando a aplicação monta os provedores
    Então a mensagem de erro não contém "segredo-ficticio-123456"
    E o log não contém "segredo-ficticio-123456"

  @R6 @custo
  Cenário: LLM_MODEL vazio impede o uso do provedor real de IA
    Dado LLM_PROVIDER igual a "openai" com chave preenchida e ALLOW_PAID_PROVIDERS igual a "true"
    E LLM_MODEL vazio
    Quando a aplicação monta os provedores
    Então a montagem falha com o erro "CONFIG_LLM_MODEL_REQUIRED"

  @R6 @R4 @custo @lento
  Cenário: adaptador real respeita orçamento e registra uso, com HTTP simulado
    Dado SEARCH_PROVIDER igual a "brave" com chave fictícia e ALLOW_PAID_PROVIDERS igual a "true"
    E as respostas HTTP da Brave simuladas com a fixture gravada da documentação oficial
    E o mundo sintético "mundo_100" importado e o cadastro da Receita sintético carregado
    Quando um job só com busca ligada e orçamento "0.05" roda até o worker ficar ocioso
    Então o número de requisições HTTP simuladas à Brave é igual ao número de linhas de "provider_usage" para "brave" na operação "search"
    E nenhuma linha de "provider_usage" do job fica com custo real nulo
    E "spent_usd" mais "reserved_usd" não passa de "0.05"
    E nenhuma linha do banco contém título, descrição ou URL vindos da resposta da busca que não sejam do domínio candidato visitado

  @R6 @custo @lento
  Esquema do Cenário: erro do provedor real não consome orçamento em dobro
    Dado SEARCH_PROVIDER igual a "brave" com chave fictícia e ALLOW_PAID_PROVIDERS igual a "true"
    E a Brave simulada responde <resposta> na primeira chamada e sucesso na seguinte
    Quando um job só com busca ligada roda para 1 empresa até o worker ficar ocioso
    Então a empresa termina a etapa "DOMAIN_PAID" com <tentativas> tentativas
    E cada tentativa tem 1 linha em "provider_usage", todas com custo real preenchido
    E "reserved_usd" é "0.00" ao final

    Exemplos:
      | resposta                         | tentativas |
      | 429 com Retry-After de 2 s       | 2          |
      | 503                              | 2          |
      | tempo esgotado                   | 2          |

  @R7 @pago
  Esquema do Cenário: fumaça com provedor real, uma chamada
    Dado as chaves reais presentes no ambiente e ALLOW_PAID_PROVIDERS igual a "true"
    Quando o teste de fumaça faz 1 chamada ao provedor "<provedor>" com o dado fictício "<entrada>"
    Então a resposta é convertida no tipo de domínio sem erro de validação
    E 1 linha de "provider_usage" é gravada com custo real maior ou igual a zero
    E nada da resposta bruta é gravado em banco ou log

    Exemplos:
      | provedor        | entrada                         |
      | brave           | "Empresa Exemplo Ltda" Niterói  |
      | openai          | dossiê sintético "golden_sintetico/dossie_01.json" |
      | millionverifier | contato@example.com             |
```

### 7.4 `tests/integration/features/metricas_piloto.feature`

```gherkin
# language: pt
@f2 @lento
Funcionalidade: Invariantes do sistema integrado e métricas do piloto por SQL
  Para confiar nos números do relatório do piloto
  Como dono do produto
  Quero que as consultas de métricas sejam testadas contra um mundo de resultado conhecido

  Contexto:
    Dado o banco Postgres de integração migrado até a última revisão e vazio
    E todos os provedores ligados aos fakes, com a rede bloqueada
    E o mundo sintético "mundo_1000" importado, com o cadastro da Receita sintético carregado
    E uma passada gratuita e uma passada paga com orçamento "50.00" rodaram até o worker ficar ocioso

  @R5 @seguranca @privacidade
  Cenário: invariantes valem depois do pipeline completo
    Quando as consultas de invariantes de "tests/integration/pilot/invariants.sql" são executadas
    Então todas devolvem zero linhas

  @R5 @privacidade
  Cenário: supressão durante o processamento não deixa resíduo
    Dado um terceiro job completo em execução
    Quando o e-mail "contato@empresa-0042.example" é suprimido pela API no meio do job e o worker roda até ficar ocioso
    Então as consultas de invariantes devolvem zero linhas
    E a exportação de contatos não traz "contato@empresa-0042.example"

  # novo 2026-12-21 ADR-0005 (exemplo m13_contatos_por_origem acrescentado)
  @R11
  Esquema do Cenário: consulta de métrica devolve o valor esperado no mundo sintético
    Quando a consulta "<consulta>" de "tests/integration/pilot/metrics.sql" é executada para os jobs do mundo
    Então o resultado é igual ao bloco "<consulta>" de "tests/fixtures/f2/mundo_1000/expected.json"

    Exemplos:
      | consulta                        |
      | m01_empresas                    |
      | m02_dominios_por_origem         |
      | m03_fracao_busca_paga           |
      | m04_dominios_js_compartilhados  |
      | m05_contatos_por_departamento   |
      | m06_emails_por_status           |
      | m07_erros_e_retries             |
      | m08_custo_por_provedor          |
      | m09_revisao_e_supressao         |
      | m10_financeiras                 |
      | m11_vazao_e_fila                |
      | m12_precisao_golden             |
      | m13_contatos_por_origem         |

  @R11 @privacidade
  Cenário: consultas de métricas não devolvem dado de contato
    Quando todas as consultas de "tests/integration/pilot/metrics.sql" são executadas
    Então nenhuma coluna de resultado contém e-mail, telefone ou valor normalizado de contato

  @R10 @custo
  Cenário: comparação de provedores de busca usa a mesma amostra e o mesmo ponto de partida
    Dado três cópias do banco tiradas depois da passada gratuita, uma por provedor de busca fake "A", "B" e "C"
    Quando a passada paga roda em cada cópia com o seu provedor
    Então as três cópias processaram exatamente as mesmas empresas na etapa "DOMAIN_PAID"
    E o relatório de comparação traz, por provedor, precisão, cobertura, buscas, custo e custo por domínio confirmado
    E nenhuma cópia guarda a resposta da busca
```

## 8. Testes obrigatórios além dos cenários

### `test_migracoes.py`

- `alembic upgrade head` num banco vazio cria as 13 tabelas do README §9 e nenhuma outra (além de `alembic_version`).
- `alembic downgrade base` seguido de `upgrade head` funciona.
- Os índices e restrições do README §9 existem (consulta a `pg_indexes` e `pg_constraint`): unicidade de `companies(cnpj)`, `domains(fqdn)`, `company_domains(company_id, domain_id, kind)`, `job_items(job_id, company_id, step)`, `jobs(idempotency_key)`, `imports(kind, sha256)` (D12); chaves primárias de `contact_checks` e `suppression_list`; `CHECK` de exclusividade em `contacts`; os dois índices únicos parciais de `contacts`.
- Os modelos do SQLAlchemy não divergem do banco migrado (`alembic check` sem diferenças).

### `test_concorrencia.py`

| Caso | Verificação |
|---|---|
| Dois workers no mesmo job | Nenhum item processado duas vezes; soma dos itens encerrados igual ao total |
| Orçamento sob concorrência: 20 tarefas, saldo para 5 chamadas | Exatamente 5 chamadas ao fake; `spent_usd + reserved_usd <= budget_usd` em toda leitura intermediária |
| 300 empresas do mesmo domínio processadas em paralelo | 1 crawl; 1 linha em `domains`; contatos sem duplicata |
| Cancelamento durante a execução | Nenhum item novo reservado depois do cancelamento; itens em execução terminam; nenhum item `PENDING`; job `CANCELLED`; `reserved_usd = 0`; nenhuma linha de `provider_usage` com custo real nulo |
| Pausa por orçamento sob concorrência: 10 tarefas pagas, saldo para 3 | Job `PAUSED_BUDGET`; 3 chamadas ao fake; os demais itens pagos em `WAITING_BUDGET`; etapas gratuitas seguem; ao final `finished_at` preenchido |
| Supressão simultânea ao crawl do mesmo domínio | Ao final, nenhum contato com hash suprimido (invariante i01) |
| Duas importações simultâneas do mesmo arquivo | 1 empresa por CNPJ |
| Reimportação com dado pior (campo vazio onde havia valor) | Upsert preserva o valor e a origem anteriores |
| `MAX_CONCURRENT_JOBS=2` com 3 jobs em fila | No máximo 2 em `RUNNING` em qualquer instante |
| 1 requisição por host: 50 páginas do mesmo host | O fake registra no máximo 1 requisição simultânea por host |

### Ponta a ponta do ciclo de revisão (em `test_criterios_aceitacao.py`, sem critério próprio)

`test_review_cycle_export_decide_reimport`: processar o `mundo_100`; exportar a fila de revisão; preencher `CONFIRMAR` em metade e `REJEITAR` na outra; reimportar por `POST /imports` com `kind=REVIEW_DECISIONS`; rodar novo job; conferir que os domínios confirmados manualmente foram rastreados uma vez, que seus contatos aparecem na exportação e que os rejeitados não.

### Compose (manual, registrado no relatório)

`docker compose up -d --build`, `alembic upgrade head`, `GET /api/v1/health` 200, `docker compose exec api pytest` verde, worker registra início sem erro. É o roteiro do README §12, executado uma vez antes do piloto.

## 9. Fixtures

Mundos sintéticos gerados por `tests/integration/worlds/builder.py` (semente fixa). Só os pequenos são gravados em `tests/fixtures/f2/`; os grandes são gerados em tempo de teste. Tudo fictício: domínios `.example`, CNPJs gerados pela mesma função da fixture `cnpj_factory` (00 §9.1), nomes genéricos numerados.

| Mundo | Conteúdo |
|---|---|
| `mundo_100` | Versão reduzida do `mundo_1000` (mesmas proporções) |
| `mundo_1000` | Composição da tabela abaixo |
| `vinculos` | Um caso por linha da tabela do README §6.4, mais agregador com CNPJ exato, domínio compartilhado e página com injeção de instrução |
| `rede_300` | 1 matriz e 299 filiais, um domínio, um `contato@`, um telefone |
| `telefones` | Fixos, móveis, 0800, DDD inexistente, curtos, longos, com ramal, com texto |
| `invalidos` | 20 linhas válidas e 8 inválidas: CNPJ com dígito errado, CNPJ vazio, linha com colunas a mais, e-mail malformado, UF inexistente, linha em branco, CNPJ repetido no arquivo, CPF na razão social (válida, com CPF removido: conta como aceita e entra nas 20) |
| `golden_sintetico` | 120 empresas com gabarito `domains.csv` no formato fixado na 00 §5.10 (`cnpj,expected_domain`, uma empresa por linha, `expected_domain` vazio quando o correto é "não tem site") |

Composição do `mundo_1000` (a Fase 2 ajusta os números às specs 01 a 07 finais; a composição e o `expected.json` passam pela revisão do dono):

| Grupo | Empresas | Resultado esperado |
|---|---|---|
| Não ativas no cadastro (`CLOSED`, `UNFIT`, `SUSPENDED`, `VOID`) | 90 | `INELIGIBLE`; encerram em `REGISTRY` |
| Ausentes do cadastro da Receita (D01) | 10 | `NOT_IN_REGISTRY`; encerram em `REGISTRY`, sem custo |
| Site informado, página com nome compatível | 300 | `CONFIRMED`, origem `INFORMED` |
| E-mail corporativo importado, página com CNPJ | 100 | `CONFIRMED`, origem `IMPORT_EMAIL` |
| Domínio do e-mail da Receita, corporativo | 100 | `CONFIRMED`, origem `REGISTRY_EMAIL` |
| Filiais de raiz já confirmada | 100 | `CONFIRMED`, herdado (`GROUP`) |
| Heurística com CNPJ exato na página | 50 | `CONFIRMED`, origem `HEURISTIC` |
| Heurística com nome compatível, sem CNPJ | 50 | `REVIEW_REQUIRED` na passada gratuita |
| Domínio de contabilidade em 20 raízes | 20 | Compartilhado; nunca `CONFIRMED` |
| Sem sinal gratuito; busca encontra site com CNPJ | 100 | `CONFIRMED`, origem `SEARCH` |
| Sem sinal gratuito; busca devolve agregador | 20 | `NOT_FOUND` |
| Sem sinal gratuito; busca devolve nome compatível; matcher confirma com corroboração | 10 | `CONFIRMED`, decidido por LLM |
| Idem; matcher sem corroboração | 20 | `REVIEW_REQUIRED` |
| Sem sinal gratuito; busca sem resultado útil | 30 | `NOT_FOUND` |

Cada site confirmado tem páginas com contatos de departamentos variados, um e-mail com cara de pessoa física (persistido com `looks_personal = true`), um endereço ofuscado, alternando entre "arroba/ponto", entidades HTML e Cloudflare `email-protection` (desofuscado e persistido com `deobfuscated = true`), 3% de sites que dependem de JavaScript e 2% bloqueados por robots.txt. O verificador fake devolve uma distribuição fixa de estados, com domínios catch-all.

Contatos do cadastro (ADR-0005). No `mundo_100` e no `mundo_1000`, o arquivo sintético da Receita traz, para cada empresa presente no cadastro, um e-mail e o telefone 1, e o telefone 2 em metade delas; a T2 os grava como contatos de origem `REGISTRY`. Em 10% das empresas o e-mail do cadastro é igual a um e-mail publicado no site (exercita a deduplicação da spec 08 R13) e em 20% é de provedor gratuito fictício (`webmail.example`). O `mundo_100` tem ainda três empresas nomeadas, usadas pelo AC10: "Só-Receita" (sem site, sem contato importado; o único e-mail vem do cadastro), "Sem-Contato" (domínio confirmado, nenhum e-mail publicado e registro da Receita sem e-mail) e "Receita-Suprimida" (o e-mail do cadastro é suprimido antes da carga). Nos mundos `vinculos`, `rede_300`, `telefones`, `invalidos` e `golden_sintetico`, os campos de e-mail e telefone do arquivo sintético da Receita ficam vazios, para os números desses cenários não mudarem. `worlds/expected.py` calcula, a partir dessa composição, as contagens por origem e as frações de `looks_personal` e `deobfuscated` conferidas por m13.

## 10. Erros, limites e observabilidade

- Falha de teste de integração mostra: consulta de conferência, resultado esperado e obtido, e o resumo do registro de chamadas dos fakes. Nunca imprime valores de contato reais (não há) nem chaves.
- `run_metrics.py` grava `metricas-<lote>.json` só com agregados, fora do git (`/data/pilot/`).
- Durante o piloto, o operador acompanha por `GET /jobs/{id}` e por `docker compose logs -f worker`. Parar imediatamente (cancelar o job) se: gasto real por unidade divergir mais de 20% da tarifa, taxa de erro passar de 20% numa etapa, ou aparecer qualquer linha nas consultas de invariantes.
- Limites do piloto: os do `.env.example` (10 tarefas, 5 páginas por domínio, 1 requisição por host). Não aumentar concorrência durante o piloto: a medida de vazão precisa da configuração padrão.

## 11. Segurança e privacidade

| Risco | Controle |
|---|---|
| Gasto por engano | R6 (erro na subida), orçamento por job, estimativa antes de cada passada paga, R7 com teto |
| Chave real em arquivo versionado | `.env` fora do git; checklist A.1; os testes usam chaves fictícias |
| Dado real no repositório | Amostra, base do piloto, exportações e métricas brutas ficam em `/data/`, fora do git; relatório só com agregados |
| Persistir resposta de busca (termos do provedor) | Cenário R6 confere o banco; comparação guarda só agregados |
| Exportar para uso comercial sem avaliação jurídica | Portão do checklist A.1; a exportação do piloto é para conferência interna |
| Contato suprimido reaparecer, de qualquer origem (inclusive `REGISTRY`, a cada nova carga do cadastro) | Invariantes i01 e i02; cenário AC10 (empresa "Receita-Suprimida" e novo job); cenário de supressão durante o job |
| Contato `REGISTRY` ou com cara de pessoa física usado sem que o operador saiba a origem | Não é bloqueado (ADR-0005): AC10 confere `origin`, `looks_personal` e `deobfuscated` em toda linha; m13 mede o volume por origem; invariantes i07 e i10 |
| Rastrear sites de forma abusiva | `CRAWLER_USER_AGENT` identificável, robots.txt, 1 requisição por host; conferir bloqueios e 429 no relatório |
| Injeção de instrução por página no matcher | Caso no mundo `vinculos` (AC08) |

## 12. Pedidos à Fase 0

A spec 00 (versão alinhada à auditoria de 2026-12-21) atendeu o que esta spec pedia sobre montagem (`build_deps`, `build_handlers`, validador de `Settings` com erro na subida), worker testável (`run_until_idle`), fakes com registro de chamadas, bloqueio de rede com exceção para o Postgres, `job_items.created_at`, valores de enum, operações `search`/`match`/`verify`, catálogo único de contadores (D13) e formato de `tests/golden/domains.csv` (00 §5.10). **Continuam pendentes** — cada item vira um `docs/pedidos/f2-NNN-<assunto>.md` quando a Fase 2 começar:

1. **Makefile e marcadores:** alvos `make test-integration` (sobe o Postgres do Compose, roda `tests/integration` com `-m "not pago"`) e `make smoke-paid`. `make test` continua sem `tests/integration`. Os marcadores `f2`, `pago` e `ACnn` são registrados por `tests/integration/conftest.py` (caminho próprio), sem mexer no `pyproject.toml`.
2. **Provedores de busca de comparação (A21):** `SEARCH_PROVIDER` aceitando `serper` e `dataforseo`; variáveis `SERPER_API_KEY`, `DATAFORSEO_LOGIN`, `DATAFORSEO_PASSWORD` no `.env.example` (nomes a confirmar na documentação oficial de cada provedor); tarifas dos dois em `config/tariffs.toml` (operação `search`); entradas em `PROVIDER_LIMITS`. A 00 §14 já registra que isto entra por pedido de mudança quando a Fase 2 começar.
3. **Diretório `docs/pilot/`** para os relatórios (só agregados).
4. **`tests/fixtures/f2/`** como subpasta da Fase 2 (a 00 lista as subpastas `t1` a `t8`; confirmar a da Fase 2).

Não é mais pedido: gancho de queda no worker. A queda é simulada escrevendo o estado no banco (`WorkerHarness.simulate_crash`, seção 5), como a auditoria A21 permite.

## 13. Critério de pronto

- `make lint type test` e `make test-integration` verdes, sem rede (exceto Postgres local).
- Os 15 critérios da seção 7.1 com teste verde; cenários R4, R5, R6, R10 e R11 verdes; testes da seção 8 verdes.
- `make smoke-paid` executado uma vez pelo dono, com resultado registrado.
- Checklist A.1 completo; pilotos de 100 e de 1.000 executados; portões registrados.
- Comparação de busca executada (ou adiada por decisão registrada do dono).
- Relatório do Anexo E preenchido em `docs/pilot/`, com a tabela do Anexo D e a recomendação.
- Correções feitas pelo processo de R13, cada uma com teste.
- Matriz de rastreabilidade (`docs/processo/matriz-rastreabilidade.md`) atualizada com a seção 7.1 (pedido ao dono do arquivo; a Fase 2 não o edita).

## 14. Fora de escopo e decisões adiadas

- Teste de carga e lotes de 10 mil, 100 mil e 1 milhão: depois da decisão "Pode escalar?".
- Playwright, classificador com LLM, segundo worker e Redis: só se a medida correspondente do Anexo D passar do limiar aprovado.
- Recalibração do score de contato com dados rotulados (T5).
- Troca definitiva do provedor de busca: decisão do dono depois do Anexo B.

---

## Anexo A — Roteiro do piloto

### A.1 Checklist antes de qualquer chamada paga

Jurídico e contratos (pendentes do README §4):

- [ ] Avaliação jurídica registrada: base legal, necessidade, salvaguardas e finalidade da operação. Sem ela, o piloto roda, mas a exportação serve só para conferência interna. Com o ADR-0005 a avaliação precisa cobrir expressamente o uso de contatos de origem `REGISTRY` e de contatos com `looks_personal = true`, e o envio desses e-mails ao verificador pago; é responsabilidade dos sócios.
- [ ] Termos do plano do provedor de busca lidos (armazenamento e uso comercial). Decisão anotada.
- [ ] Termos de Serper e DataForSEO lidos antes da comparação (README §8).
- [ ] Contrato ou termos de tratamento de dados com o provedor de IA e o de verificação de e-mail conferidos.

Configuração:

- [ ] `LLM_MODEL` escolhido e anotado no relatório, com a versão do prompt do matcher.
- [ ] `API_KEY` e `SUPPRESSION_PEPPER` com 32 caracteres ou mais, gerados aleatoriamente, guardados no cofre de segredos. O pepper não muda depois da primeira importação real.
- [ ] `.env` fora do git; `APP_ENV=production`; `/docs` responde 404.
- [ ] `CRAWLER_USER_AGENT` identifica a operação e traz um contato.
- [ ] `config/tariffs.toml` conferido contra a tabela de preços vigente de cada provedor, com data.
- [ ] `ALLOW_PAID_PROVIDERS=false` até a passada paga. Para a passada paga: `true`, chaves preenchidas, `api` e `worker` reiniciados.
- [ ] Limites de gasto configurados também no painel de cada provedor, quando o provedor oferece.

Dados:

- [ ] Amostra rotulada pronta (100 a 200 empresas, `tests/golden/domains.csv`, fora do git), com a regra de rotulagem anotada.
- [ ] Base do piloto escolhida: 100 primeiras = a amostra rotulada (ou parte dela); 1.000 = sorteio com semente anotada sobre a base real, contendo a amostra rotulada.
- [ ] Snapshot da Receita baixado em `REGISTRY_SNAPSHOT_DIR`, com o mês anotado.
- [ ] Lista de supressão inicial carregada (pedidos de oposição já existentes), antes da importação.

Operação:

- [ ] `make lint type test`, `make test-integration` e `make smoke-paid` verdes na revisão que será usada; hash do commit anotado.
- [ ] Backup do banco configurado e restauração testada uma vez.
- [ ] Disco, memória e conexões do Postgres monitoráveis durante o piloto.
- [ ] Restrição de saída de rede do `worker` (D14): conferir que a regra do Compose da Fase 0 (00 §3.3) está ativa **ou**, se ela não foi viável no MVP, que o risco aceito está registrado e assinado pelo dono antes do piloto.
- [ ] Quem acompanha, quem pode cancelar e como (`POST /jobs/{id}/cancel`).

### A.2 Piloto de 100 empresas

| Passo | Ação | Conferência |
|---|---|---|
| 1 | `python -m app.cli registry load --dir … --snapshot AAAA-MM` | Carga termina; contagem de CNPJs cruzados |
| 2 | Importar as 100 (`POST /imports` ou CLI) | Aceitas e rejeitadas conferem com o arquivo |
| 3 | Reimportar o mesmo arquivo | Nenhuma empresa nova |
| 4 | Job gratuito (três opções `false`) | `COMPLETED`; `spent_usd = 0.00`; nenhuma linha paga em `provider_usage`; empresas ausentes da Receita em `NOT_IN_REGISTRY`, só com o item `REGISTRY` |
| 5 | Rodar `metrics.sql` e `invariants.sql` | Invariantes vazias; anotar m01 a m07 e m13 (contatos por origem, fração `looks_personal`, fração `deobfuscated`) |
| 6 | `POST /jobs` com `estimate_only: true` e as três opções `true` | Anotar a estimativa |
| 7 | Ligar provedores reais (checklist), reiniciar | `/health` 200; log de subida sem erro |
| 8 | Job pago com `budget_usd` = 1,5 × estimativa, teto de US$ 2,00 | Acompanhar por `GET /jobs/{id}` |
| 9 | Exportar a fila de revisão; revisar; reimportar as decisões | Relatório da importação de decisões |
| 10 | Novo job gratuito sobre o lote | Domínios confirmados na revisão são rastreados |
| 11 | Exportar contatos | Abrir numa planilha; conferir 20 linhas contra os sites |
| 12 | `python -m app.cli eval-domains --golden tests/golden/domains.csv` | Precisão, cobertura, revisão, custo |
| 13 | Suprimir um contato de teste; exportar de novo; rodar novo job | Contato some e não volta |
| 14 | Rodar `metrics.sql` e `invariants.sql` de novo | Preencher o relatório |

Portões para avançar a 1.000 (proposta; o dono aprova os números):

| Portão | Condição proposta |
|---|---|
| P-01 Integridade | Todas as consultas de invariantes vazias |
| P-02 Custo sob controle | Gasto real ≤ orçamento; diferença entre custo real e estimado por provedor ≤ 20% |
| P-03 Estimativa | Gasto real da passada paga ≤ 120% da estimativa |
| P-04 Erros | Itens `FAILED` ≤ 5% por etapa; nenhuma etapa com erro sistemático de mapeamento do provedor |
| P-05 Privacidade | Nenhum contato suprimido nem hipotético na exportação; toda linha com `origin`, `looks_personal` e `deobfuscated` preenchidos e coerentes com a fonte (conferência manual de 100% das linhas neste lote). Contato de origem `REGISTRY` ou com `looks_personal = true` na exportação **não** reprova o portão (ADR-0005) |
| P-06 Comportamento do crawler | Nenhum bloqueio ou reclamação; 429 de sites ≤ 2% das páginas |
| P-14 Precisão | Precisão dos confirmados automaticamente ≥ 95% na amostra, com pelo menos 50 vínculos avaliados; cada erro analisado e anotado |

Portão que falha: parar, corrigir pelo R13, repetir o piloto de 100 a partir do passo 4 (as etapas são idempotentes; a repetição custa só o resíduo).

### A.3 Piloto de 1.000 empresas

Mesmos passos de A.2, com estas diferenças:

- Orçamento do job pago: 1,5 × estimativa, teto de US$ 20,00. Compra mínima de verificação de e-mail (pacote de 10 mil) e depósitos mínimos entram no relatório como custo de caixa, separados do custo de uso.
- Rodar a passada paga em **dois jobs**: primeiro só busca e LLM; depois, nova estimativa e verificação de e-mail. Assim a fração que chega à busca e o volume de e-mails são medidos em separado.
- Provocar uma interrupção: reiniciar o contêiner `worker` uma vez durante a passada gratuita e conferir a retomada (AC06 em ambiente real).
- Provocar uma pausa por orçamento: primeiro job de busca com orçamento de 30% da estimativa; conferir que o job fica `PAUSED_BUDGET` com `finished_at` preenchido, que os itens pagos não executados estão em `WAITING_BUDGET` e que não sobrou item `PENDING` (m08b, i05b); criar novo job sobre o mesmo lote com o restante.
- Conferência manual por amostragem: 50 vínculos confirmados automaticamente fora da amostra rotulada, sorteados com semente; 50 linhas da exportação; 30 contatos `UNKNOWN`; 20 domínios `needs_js`; e, pelo ADR-0005, 30 linhas de origem `REGISTRY` (o valor confere com o cadastro), 20 com `looks_personal = true` (têm mesmo cara de pessoa física) e 20 com `deobfuscated = true` (o endereço reconstruído confere com a página).
- Registrar m13 depois da passada gratuita e depois da passada paga: contatos por origem, fração `looks_personal`, fração `deobfuscated`.
- Medir vazão e tempo de fila com a configuração padrão (m11).
- Depois da passada paga, executar o Anexo B (comparação de busca), se aprovado.

Portões finais: P-01 a P-06 e P-14 de novo (conferência de privacidade por amostragem de 200 linhas, mais as consultas), e:

| Portão | Condição proposta |
|---|---|
| P-15 Custo por contato útil | Medido e registrado (m10), com e sem custos fixos; comparado ao limite do Anexo D |
| P-16 Retomada | Reinício do worker sem item perdido nem duplicado |
| P-17 Pausa por orçamento | `PAUSED_BUDGET` atingido sem ultrapassar o orçamento, com `finished_at` e itens pagos em `WAITING_BUDGET`; resíduo processado pelo job seguinte sem repetir chamadas |

## Anexo B — Comparação Brave × Serper × DataForSEO

**Pergunta:** qual provedor entrega mais domínios corretos por dólar, sem derrubar a precisão?

**Amostra:** as empresas do piloto de 1.000 que estão em `FREE_EXHAUSTED` depois da passada gratuita (o resíduo real da busca). Precisão e cobertura são medidas no subconjunto rotulado; como a amostra rotulada tem 100 a 200 empresas e só parte chega à busca, a Fase 2 pede ao dono a rotulagem de mais empresas do resíduo até completar **100 empresas rotuladas que chegam à busca**.

**Procedimento:**

1. Terminar a passada gratuita no banco do piloto. Parar `api` e `worker`.
2. Criar três cópias do banco: `createdb -T leads leads_cmp_brave` (e `_serper`, `_dataforseo`).
3. Para cada cópia, subir `worker` com `DATABASE_URL` da cópia, `SEARCH_PROVIDER` do provedor, mesmo `LLM_MODEL`, e criar um job com `search_enabled` e `llm_enabled` em `true`, `email_verification_enabled` em `false`, mesmo `max_companies`, orçamento com teto de US$ 6,00.
4. Rodar `compare_search.py`: executa `metrics.sql` (m02, m03, m07, m08, m10, m12) em cada cópia e monta a tabela abaixo.
5. Apagar as cópias que não forem do provedor escolhido. O banco do piloto continua com o resultado da Brave (decisão congelada do README §4) até o dono decidir.

Condições fixas: mesma consulta por empresa, `limit=10`, uma busca por empresa (`MAX_SEARCHES_PER_COMPANY=1`), mesma versão de regras e de prompt, mesmo dia (resultados de busca mudam com o tempo).

**Tabela de resultado (por provedor):**

| Medida | Como | Brave | Serper | DataForSEO |
|---|---|---|---|---|
| Empresas buscadas | m03 | | | |
| Buscas cobradas | m08 (`units`) | | | |
| Erros, 429 e timeouts | m07 | | | |
| Vínculos confirmados automaticamente | m02 | | | |
| Precisão dos confirmados (rotulados) | m12 | | | |
| Intervalo de 95% da precisão (Wilson) | script | | | |
| Cobertura (rotulados) | m12 | | | |
| Em revisão / não encontrados | m02 | | | |
| Custo de uso (US$) | m08 | | | |
| Custo por domínio confirmado (US$) | m10 | | | |
| Custo de caixa (depósito ou pacote mínimo) | manual | | | |
| Latência mediana e p95 da etapa | logs do worker | | | |
| Concordância com a Brave (mesmo domínio confirmado) | script | — | | |

**Regra de decisão proposta (para o dono aprovar):** adotar o provedor de menor custo por domínio confirmado entre os que tiverem precisão ≥ 95% e cobertura no máximo 3 pontos percentuais abaixo da melhor cobertura observada. Empate técnico (intervalos de precisão sobrepostos e diferença de custo por domínio confirmado menor que 20%): manter a Brave, que já é a decisão congelada. Qualquer provedor cujos termos impeçam o uso pretendido é eliminado antes da conta.

**Cuidado com a leitura:** com cerca de 100 empresas rotuladas, uma precisão observada de 95% tem intervalo de 95% de aproximadamente 89% a 98%. A comparação aponta diferenças grandes; diferenças de poucos pontos não são conclusivas.

## Anexo C — Consultas SQL

Arquivos `tests/integration/pilot/metrics.sql` e `invariants.sql`. Parâmetros: `:job_ids` (`uuid[]`, os jobs do lote: gratuito, pagos, pós-revisão) e, em m10, `:custos_fixos_usd` (numérico). Nomes de tabelas e colunas são os da spec 00 §5.6; valores de enum, os da 00 §5.2; chaves de `jobs.counters`, **só** as do catálogo da 00 §10 (D13) — um teste de `test_metricas_piloto.py` extrai toda chave `counters->>'…'` e toda chave da lista de m07 destes arquivos e confere que pertence a `COUNTER_KEYS`. O que a 00 diz que **não** é contador sai da tabela de origem: importações de `imports`, progresso e `SKIPPED` por etapa de `job_items`, custos de `provider_usage`, fila de revisão de `company_domains`, supressões pedidas pelo titular de `suppression_list`. Toda consulta parte das empresas do lote:

```sql
-- CTE comum (repetida no início de cada consulta)
WITH lote AS (
  SELECT DISTINCT company_id FROM job_items WHERE job_id = ANY(:job_ids)
)
```

### C.1 Métricas (README §15)

```sql
-- m01_empresas: importadas e rejeitadas (tabela imports), no lote, por elegibilidade, processadas e paradas por orçamento
-- Eligibility: PENDING | ELIGIBLE | INELIGIBLE (não ativa) | NOT_IN_REGISTRY (ausente da Receita, D01)
WITH lote AS (SELECT DISTINCT company_id FROM job_items WHERE job_id = ANY(:job_ids)),
importacoes AS (
  SELECT coalesce(sum(i.accepted_count), 0) AS aceitas, coalesce(sum(i.rejected_count), 0) AS rejeitadas
  FROM imports i
  WHERE i.id IN (SELECT import_id FROM jobs WHERE id = ANY(:job_ids))
),
por_elegibilidade AS (
  SELECT c.eligibility, count(*) AS empresas
  FROM companies c JOIN lote l ON l.company_id = c.id
  GROUP BY c.eligibility
),
por_empresa AS (
  SELECT company_id,
         bool_and(status NOT IN ('PENDING', 'RUNNING')) AS encerrada,
         bool_or(status = 'WAITING_BUDGET')             AS parada_por_orcamento
  FROM job_items
  WHERE job_id = ANY(:job_ids)
  GROUP BY company_id
)
SELECT 'linhas_aceitas_na_importacao' AS medida, NULL AS chave, (SELECT aceitas FROM importacoes) AS empresas
UNION ALL SELECT 'linhas_rejeitadas_na_importacao', NULL, (SELECT rejeitadas FROM importacoes)
UNION ALL SELECT 'no_lote', NULL, (SELECT count(*) FROM lote)
UNION ALL SELECT 'por_elegibilidade', eligibility::text, empresas FROM por_elegibilidade
UNION ALL SELECT 'processadas', NULL, (SELECT count(*) FROM por_empresa WHERE encerrada)
UNION ALL SELECT 'paradas_por_orcamento', NULL, (SELECT count(*) FROM por_empresa WHERE parada_por_orcamento)
ORDER BY 1, 2;
-- Observação: com vários jobs sobre o mesmo lote, uma empresa parada por orçamento num job e concluída no seguinte
-- aparece em 'paradas_por_orcamento'. Para o resíduo atual, rode a consulta só com o job mais recente.

-- m02_dominios_por_origem: vínculos por status, origem, decisor e herança; empresas por estado de domínio
WITH lote AS (SELECT DISTINCT company_id FROM job_items WHERE job_id = ANY(:job_ids))
SELECT 'vinculo' AS nivel, cd.status::text AS status, cd.source::text AS origem,
       cd.decided_by::text AS decidido_por, cd.inherited AS herdado,
       count(*) AS quantidade, count(DISTINCT cd.company_id) AS empresas
FROM company_domains cd JOIN lote l ON l.company_id = cd.company_id
GROUP BY cd.status, cd.source, cd.decided_by, cd.inherited
UNION ALL
SELECT 'empresa', c.domain_state::text, NULL, NULL, NULL, count(*), count(*)
FROM companies c JOIN lote l ON l.company_id = c.id
GROUP BY c.domain_state
ORDER BY 1, 2, 3, 4, 5;

-- m03_fracao_busca_paga: fração das empresas ativas que chega à busca paga
WITH itens AS (
  SELECT company_id, step, status FROM job_items WHERE job_id = ANY(:job_ids)
),
n AS (
  SELECT
    count(DISTINCT company_id)                                                      AS empresas_no_lote,
    count(DISTINCT company_id) FILTER (WHERE step = 'DOMAIN_FREE')                  AS empresas_ativas,
    count(DISTINCT company_id) FILTER (WHERE step = 'DOMAIN_PAID'
                                         AND status IN ('DONE', 'FAILED'))          AS empresas_na_busca_paga,
    count(DISTINCT company_id) FILTER (WHERE step = 'DOMAIN_PAID'
                                         AND status = 'WAITING_BUDGET')             AS empresas_aguardando_orcamento
  FROM itens
)
SELECT n.*,
       round(empresas_na_busca_paga::numeric / NULLIF(empresas_ativas, 0), 4) AS fracao_das_ativas,
       round(empresas_na_busca_paga::numeric / NULLIF(empresas_no_lote, 0), 4) AS fracao_do_lote,
       (SELECT count(*) FROM provider_usage
         WHERE job_id = ANY(:job_ids) AND operation = 'search')                    AS buscas_feitas,
       (SELECT coalesce(sum(units), 0) FROM provider_usage
         WHERE job_id = ANY(:job_ids) AND operation = 'search')                    AS buscas_cobradas,
       (SELECT coalesce(sum((counters->>'search.requests')::bigint), 0)
          FROM jobs WHERE id = ANY(:job_ids))                                      AS buscas_contadas_pela_etapa
FROM n;
-- 'SKIPPED' fica fora de empresas_na_busca_paga: é o item DOMAIN_PAID que a etapa encerrou sem chamada paga
-- (dado dentro da validade, ou opção paga que não se aplica àquela empresa — spec 00 §5.5).

-- m04_dominios_js_compartilhados: needs_js, compartilhados e bloqueio por robots.txt
WITH lote AS (SELECT DISTINCT company_id FROM job_items WHERE job_id = ANY(:job_ids)),
doms AS (
  SELECT cd.domain_id, bool_or(cd.status = 'CONFIRMED') AS confirmado
  FROM company_domains cd JOIN lote l ON l.company_id = cd.company_id
  GROUP BY cd.domain_id
)
SELECT
  count(*)                                                        AS dominios_tocados,
  count(*) FILTER (WHERE x.confirmado)                            AS dominios_confirmados,
  count(*) FILTER (WHERE d.crawled_at IS NOT NULL)                AS dominios_rastreados,
  count(*) FILTER (WHERE d.needs_js)                              AS needs_js,
  count(*) FILTER (WHERE d.needs_js AND x.confirmado)             AS needs_js_confirmados,
  count(*) FILTER (WHERE d.is_shared)                             AS compartilhados,
  round(count(*) FILTER (WHERE d.needs_js)::numeric / NULLIF(count(*), 0), 4)              AS fracao_needs_js,
  round(count(*) FILTER (WHERE d.needs_js AND x.confirmado)::numeric
        / NULLIF(count(*) FILTER (WHERE x.confirmado), 0), 4)                              AS fracao_needs_js_confirmados,
  (SELECT coalesce(sum((counters->>'crawl.robots_blocked')::bigint), 0)
     FROM jobs WHERE id = ANY(:job_ids))                          AS bloqueados_por_robots,
  (SELECT coalesce(sum((counters->>'crawl.domains')::bigint), 0)
     FROM jobs WHERE id = ANY(:job_ids))                          AS crawls_feitos,
  (SELECT coalesce(sum((counters->>'crawl.pages')::bigint), 0)
     FROM jobs WHERE id = ANY(:job_ids))                          AS paginas_buscadas,
  (SELECT coalesce(sum((counters->>'crawl.fetch_errors')::bigint), 0)
     FROM jobs WHERE id = ANY(:job_ids))                          AS erros_de_busca_de_pagina
FROM doms x JOIN domains d ON d.id = x.domain_id;
-- needs_js e compartilhados saem das colunas de domains (estado atual), não dos contadores crawl.needs_js / domain.shared
-- (que contam eventos por job).

-- m05_contatos_por_departamento: contatos atribuíveis às empresas do lote, por tipo, origem (IMPORT | SITE | REGISTRY) e departamento
-- ADR-0005: e-mail com cara de pessoa física e endereço ofuscado deixaram de ser descartados; saem de m13, pelas colunas
-- contacts.looks_personal e contacts.deobfuscated, e não de contador de job.
WITH lote AS (SELECT DISTINCT company_id FROM job_items WHERE job_id = ANY(:job_ids)),
contatos AS (
  SELECT c.id, c.type, c.department, c.origin
  FROM contacts c JOIN lote l ON l.company_id = c.company_id
  UNION
  SELECT c.id, c.type, c.department, c.origin
  FROM contacts c
  WHERE c.domain_id IN (SELECT cd.domain_id
                        FROM company_domains cd JOIN lote l ON l.company_id = cd.company_id
                        WHERE cd.status = 'CONFIRMED')
)
SELECT type::text AS tipo, origin::text AS origem, department::text AS departamento,
       count(*) AS contatos,
       round(count(*)::numeric / NULLIF(sum(count(*)) OVER (PARTITION BY type, origin), 0), 4) AS fracao_no_tipo_e_origem
FROM contatos
GROUP BY type, origin, department
ORDER BY 1, 2, 3;

-- m06_emails_por_status: e-mails distintos por status de entregabilidade, com vencidos à parte
WITH lote AS (SELECT DISTINCT company_id FROM job_items WHERE job_id = ANY(:job_ids)),
emails AS (
  SELECT DISTINCT c.value_hash
  FROM contacts c
  WHERE c.type = 'EMAIL'
    AND (c.company_id IN (SELECT company_id FROM lote)
         OR c.domain_id IN (SELECT cd.domain_id
                            FROM company_domains cd JOIN lote l ON l.company_id = cd.company_id
                            WHERE cd.status = 'CONFIRMED'))
)
SELECT coalesce(k.status::text, 'NOT_CHECKED') AS status,
       count(*) AS emails,
       count(*) FILTER (WHERE k.expires_at IS NOT NULL AND k.expires_at <= now()) AS vencidos,
       round(count(*)::numeric / NULLIF(sum(count(*)) OVER (), 0), 4) AS fracao
FROM emails e
LEFT JOIN contact_checks k ON k.type = 'EMAIL' AND k.value_hash = e.value_hash
GROUP BY 1
ORDER BY 1;

-- m07_erros_e_retries: itens por etapa, status e código de erro; novas tentativas; contadores do worker
-- Etapas SKIPPED por validade e itens WAITING_BUDGET saem da parte 'itens' (status), não de contador.
SELECT 'itens' AS fonte, ji.step::text AS etapa, ji.status::text AS status,
       coalesce(ji.error_code, '') AS codigo_erro,
       count(*) AS quantidade,
       sum(greatest(ji.attempt_count - 1, 0)) AS novas_tentativas
FROM job_items ji
WHERE ji.job_id = ANY(:job_ids)
GROUP BY ji.step, ji.status, coalesce(ji.error_code, '')
UNION ALL
SELECT 'contador', kv.key, NULL, '', sum(kv.value::bigint), NULL
FROM jobs j, jsonb_each_text(j.counters) AS kv
WHERE j.id = ANY(:job_ids)
  AND kv.key IN ('worker.rate_limited', 'worker.timeouts', 'worker.retries', 'worker.budget_denied',
                 'worker.lease_lost', 'worker.job_errors', 'crawl.fetch_errors', 'matcher.invalid_responses')
GROUP BY kv.key
ORDER BY 1, 2, 3, 4;

-- m08_custo_por_provedor: custo estimado e real por job, provedor e operação; e o total do lote
SELECT pu.job_id, pu.provider, pu.operation,
       sum(pu.units)                         AS unidades,
       sum(pu.estimated_cost_usd)            AS custo_estimado_usd,
       sum(pu.actual_cost_usd)               AS custo_real_usd,
       count(*)                              AS chamadas,
       count(*) FILTER (WHERE pu.actual_cost_usd IS NULL) AS sem_liquidacao,   -- deve ser 0 com o worker ocioso
       count(*) FILTER (WHERE pu.metadata_minimized->>'outcome' = 'orphan') AS orfas_liquidadas_pelo_estimado,
       round((sum(pu.actual_cost_usd) - sum(pu.estimated_cost_usd))
             / NULLIF(sum(pu.estimated_cost_usd), 0), 4) AS desvio_relativo
FROM provider_usage pu
WHERE pu.job_id = ANY(:job_ids)
GROUP BY GROUPING SETS ((pu.job_id, pu.provider, pu.operation), (pu.provider, pu.operation), ())
ORDER BY pu.job_id NULLS LAST, pu.provider NULLS LAST, pu.operation;

-- m08b: orçamento de cada job (PAUSED_BUDGET com finished_at preenchido = pausado, trabalho gratuito concluído — D04)
SELECT id AS job_id, status, finished_at IS NOT NULL AS encerrado, budget_usd, reserved_usd, spent_usd,
       round(spent_usd / NULLIF(budget_usd, 0), 4) AS fracao_do_orcamento,
       (SELECT count(*) FROM job_items ji WHERE ji.job_id = jobs.id AND ji.status = 'WAITING_BUDGET') AS itens_aguardando_orcamento
FROM jobs WHERE id = ANY(:job_ids) ORDER BY created_at;

-- m09_revisao_e_supressao: itens em revisão; supressões registradas; contatos barrados no pipeline
WITH lote AS (SELECT DISTINCT company_id FROM job_items WHERE job_id = ANY(:job_ids))
SELECT 'vinculos_em_revisao' AS medida, cd.source::text AS chave, count(*) AS quantidade
FROM company_domains cd JOIN lote l ON l.company_id = cd.company_id
WHERE cd.status = 'REVIEW_REQUIRED'
GROUP BY cd.source
UNION ALL
SELECT 'decisoes_manuais', cd.status::text, count(*)
FROM company_domains cd JOIN lote l ON l.company_id = cd.company_id
WHERE cd.decided_by = 'HUMAN'
GROUP BY cd.status
UNION ALL
SELECT 'supressoes_registradas', s.type::text || '/' || s.reason::text, count(*)
FROM suppression_list s
GROUP BY s.type, s.reason
UNION ALL
SELECT 'barrados_por_supressao', kv.key, sum(kv.value::bigint)
FROM jobs j, jsonb_each_text(j.counters) AS kv
WHERE j.id = ANY(:job_ids)
  AND kv.key IN ('contacts.suppressed', 'email.suppressed_skipped')
GROUP BY kv.key
ORDER BY 1, 2;
-- 'contacts.suppressed': contato encontrado no site e não gravado por estar na lista (T4).
-- 'email.suppressed_skipped': e-mail não verificado por estar na lista (T6).
-- Supressão pedida pela API não é contador: é linha de suppression_list ('supressoes_registradas').

-- m10_financeiras: as três métricas do README §13, sem divisão por zero, com e sem custos fixos
WITH lote AS (SELECT DISTINCT company_id FROM job_items WHERE job_id = ANY(:job_ids)),
custo AS (
  SELECT coalesce(sum(coalesce(actual_cost_usd, estimated_cost_usd)), 0) AS uso_usd
  FROM provider_usage WHERE job_id = ANY(:job_ids)
),
processadas AS (
  SELECT count(*) AS n FROM (
    SELECT company_id FROM job_items WHERE job_id = ANY(:job_ids)
    GROUP BY company_id HAVING bool_and(status NOT IN ('PENDING', 'RUNNING'))   -- WAITING_BUDGET é terminal: conta como processada
  ) t
),
confirmados AS (
  SELECT count(DISTINCT cd.company_id) AS empresas_com_dominio,
         count(DISTINCT cd.domain_id)  AS dominios_distintos
  FROM company_domains cd JOIN lote l ON l.company_id = cd.company_id
  WHERE cd.status = 'CONFIRMED'
),
contatos AS (
  SELECT c.type, c.value_hash
  FROM contacts c JOIN lote l ON l.company_id = c.company_id
  UNION
  SELECT c.type, c.value_hash
  FROM contacts c
  WHERE c.domain_id IN (SELECT cd.domain_id
                        FROM company_domains cd JOIN lote l ON l.company_id = cd.company_id
                        JOIN domains d ON d.id = cd.domain_id
                        WHERE cd.status = 'CONFIRMED' AND NOT d.is_shared)
),
uteis AS (
  SELECT
    count(*) FILTER (WHERE c.type = 'EMAIL') AS emails_uteis,
    count(*) FILTER (WHERE c.type = 'PHONE') AS telefones_uteis,
    count(*)                                 AS contatos_uteis
  FROM contatos c
  JOIN contact_checks k ON k.type = c.type AND k.value_hash = c.value_hash
  WHERE ((c.type = 'EMAIL' AND k.status = 'DELIVERABLE'
          AND (k.expires_at IS NULL OR k.expires_at > now()))
      OR (c.type = 'PHONE' AND k.status = 'FORMAT_VALID'))
    AND NOT EXISTS (SELECT 1 FROM suppression_list s
                    WHERE s.type = c.type AND s.value_hash = c.value_hash)
)
SELECT
  custo.uso_usd,
  custo.uso_usd + :custos_fixos_usd                                             AS caixa_usd,
  processadas.n                                                                 AS empresas_processadas,
  confirmados.empresas_com_dominio,
  confirmados.dominios_distintos,
  uteis.emails_uteis, uteis.telefones_uteis, uteis.contatos_uteis,
  round(custo.uso_usd / NULLIF(processadas.n, 0), 6)                            AS custo_por_empresa_processada,
  round(custo.uso_usd / NULLIF(confirmados.empresas_com_dominio, 0), 6)         AS custo_por_dominio_confirmado,
  round(custo.uso_usd / NULLIF(uteis.contatos_uteis, 0), 6)                     AS custo_por_contato_util,
  round(custo.uso_usd / NULLIF(uteis.emails_uteis, 0), 6)                       AS custo_por_email_util,
  round((custo.uso_usd + :custos_fixos_usd) / NULLIF(uteis.contatos_uteis, 0), 6) AS caixa_por_contato_util
FROM custo, processadas, confirmados, uteis;

-- m11_vazao_e_fila: vazão por job e tempo de fila
SELECT j.id AS job_id, j.status,
       round(extract(epoch FROM (j.started_at - j.created_at))::numeric, 1)                     AS espera_do_job_s,
       round(extract(epoch FROM (coalesce(j.finished_at, now()) - j.started_at))::numeric, 1)   AS duracao_s,
       t.empresas, t.itens,
       round(t.empresas * 3600.0
             / NULLIF(extract(epoch FROM (coalesce(j.finished_at, now()) - j.started_at))::numeric, 0), 0) AS empresas_por_hora,
       t.fila_mediana_s, t.fila_p95_s
FROM jobs j
JOIN LATERAL (
  SELECT count(DISTINCT ji.company_id) AS empresas,
         count(*)                      AS itens,
         -- job_items.created_at existe (spec 00 §5.6, acréscimo ao README §9); só itens que chegaram a executar
         round((percentile_cont(0.5)  WITHIN GROUP (ORDER BY extract(epoch FROM (ji.updated_at - ji.created_at))))::numeric, 1) AS fila_mediana_s,
         round((percentile_cont(0.95) WITHIN GROUP (ORDER BY extract(epoch FROM (ji.updated_at - ji.created_at))))::numeric, 1) AS fila_p95_s
  FROM job_items ji
  WHERE ji.job_id = j.id
    AND ji.status IN ('DONE', 'SKIPPED', 'FAILED')   -- fora: WAITING_BUDGET e CANCELLED (não executaram)
) t ON true
WHERE j.id = ANY(:job_ids)
ORDER BY j.created_at;
-- Observação: (updated_at - created_at) é o tempo do item até o estado final, isto é, fila mais execução.
-- É um limite superior do tempo de fila. Tempo de fila exato exige um instante de início por item (ver Questões ao dono).
-- Job PAUSED_BUDGET tem finished_at preenchido quando o trabalho gratuito acaba (D04), então a duração dele fecha.

-- m12_precisao_golden: precisão dos confirmados automaticamente e cobertura, na amostra rotulada
-- Formato do gabarito: spec 00 §5.10 (cabeçalho cnpj,expected_domain; uma empresa por linha; expected_domain vazio = sem site).
-- run_metrics.py carrega o arquivo já normalizado (normalize_cnpj; domínio registrável de normalize_fqdn) na tabela temporária.
-- Antes: CREATE TEMP TABLE golden (cnpj text, expected_domain text);
--        \copy golden FROM 'tests/golden/domains.csv' WITH (FORMAT csv, HEADER true)
WITH rotuladas AS (
  SELECT cnpj, bool_or(coalesce(expected_domain, '') <> '') AS tem_site
  FROM golden GROUP BY cnpj
),
auto AS (
  SELECT DISTINCT c.cnpj, d.registrable_domain
  FROM company_domains cd
  JOIN companies c ON c.id = cd.company_id
  JOIN domains d   ON d.id = cd.domain_id
  JOIN rotuladas r ON r.cnpj = c.cnpj
  WHERE cd.status = 'CONFIRMED'
    AND cd.decided_by <> 'HUMAN'
),
avaliados AS (
  SELECT a.cnpj, a.registrable_domain,
         EXISTS (SELECT 1 FROM golden g
                 WHERE g.cnpj = a.cnpj AND lower(g.expected_domain) = a.registrable_domain) AS correto
  FROM auto a
)
SELECT
  (SELECT count(*) FROM rotuladas)                                         AS empresas_rotuladas,
  (SELECT count(*) FROM rotuladas WHERE tem_site)                          AS rotuladas_com_site,
  count(*)                                                                 AS vinculos_avaliados,
  count(*) FILTER (WHERE correto)                                          AS vinculos_corretos,
  count(*) FILTER (WHERE NOT correto)                                      AS vinculos_errados,
  round(count(*) FILTER (WHERE correto)::numeric / NULLIF(count(*), 0), 4) AS precisao,
  round(count(DISTINCT cnpj) FILTER (WHERE correto)::numeric
        / NULLIF((SELECT count(*) FROM rotuladas WHERE tem_site), 0), 4)   AS cobertura
FROM avaliados;

-- m13_contatos_por_origem (ADR-0005): contatos atribuíveis às empresas do lote por tipo e origem,
-- com a fração de looks_personal e a fração de deobfuscated; a última linha é o total do lote.
-- Só contagens e frações: nenhum valor de contato.
WITH lote AS (SELECT DISTINCT company_id FROM job_items WHERE job_id = ANY(:job_ids)),
contatos AS (
  SELECT c.id, c.type, c.origin, c.looks_personal, c.deobfuscated
  FROM contacts c JOIN lote l ON l.company_id = c.company_id
  UNION
  SELECT c.id, c.type, c.origin, c.looks_personal, c.deobfuscated
  FROM contacts c
  WHERE c.domain_id IN (SELECT cd.domain_id
                        FROM company_domains cd JOIN lote l ON l.company_id = cd.company_id
                        WHERE cd.status = 'CONFIRMED')
),
total AS (SELECT count(*) AS n FROM contatos)
SELECT type::text AS tipo, origin::text AS origem,
       count(*)                                                                         AS contatos,
       round(count(*)::numeric / NULLIF((SELECT n FROM total), 0), 4)                   AS fracao_do_total,
       count(*) FILTER (WHERE looks_personal)                                           AS com_looks_personal,
       round(count(*) FILTER (WHERE looks_personal)::numeric / NULLIF(count(*), 0), 4)  AS fracao_looks_personal,
       count(*) FILTER (WHERE deobfuscated)                                             AS com_deobfuscated,
       round(count(*) FILTER (WHERE deobfuscated)::numeric / NULLIF(count(*), 0), 4)    AS fracao_deobfuscated
FROM contatos
GROUP BY type, origin
UNION ALL
SELECT '(todos)', '(todas)',
       count(*),
       NULL,
       count(*) FILTER (WHERE looks_personal),
       round(count(*) FILTER (WHERE looks_personal)::numeric / NULLIF(count(*), 0), 4),
       count(*) FILTER (WHERE deobfuscated),
       round(count(*) FILTER (WHERE deobfuscated)::numeric / NULLIF(count(*), 0), 4)
FROM contatos
ORDER BY 1, 2;
-- Lote sem contato: as linhas por origem não existem e a linha '(todos)' vem com 0 e frações nulas (sem divisão por zero).
```

Intervalo de Wilson para a precisão (calculado em `run_metrics.py`, com `p` = precisão, `n` = vínculos avaliados, `z` = 1,96):
`centro = (p + z²/2n) / (1 + z²/n)`; `meia_largura = z · sqrt(p(1−p)/n + z²/4n²) / (1 + z²/n)`.

Definições usadas (proposta; ver Questões ao dono):

- **Empresa processada:** tem item no lote e nenhum item `PENDING` ou `RUNNING`. Empresa com item `WAITING_BUDGET` conta como processada naquele job (o item é terminal, D04) e aparece à parte em m01 (`paradas_por_orcamento`) e m08b.
- **Empresa não ativa × ausente da Receita:** `INELIGIBLE` é a que está no cadastro com situação diferente de ativa; `NOT_IN_REGISTRY` é a que não foi encontrada no cadastro (D01). As duas encerram em `REGISTRY` sem custo e são reportadas em linhas separadas.
- **Domínio confirmado** (denominador do custo): empresa com pelo menos um vínculo `CONFIRMED`. O número de domínios distintos é reportado ao lado.
- **Contato por origem** (m13): contato armazenado atribuível a uma empresa do lote, contado por linha de `contacts` (não por valor distinto), separado em `IMPORT`, `SITE` e `REGISTRY`. `fracao_looks_personal` e `fracao_deobfuscated` são calculadas dentro de cada par tipo e origem, e no total.
- **Contato útil** ("confirmado e válido"): valor distinto, de qualquer origem (`IMPORT`, `SITE` ou `REGISTRY`; ADR-0005), atribuível a uma empresa do lote (da empresa ou de domínio confirmado não compartilhado), não suprimido, com e-mail `DELIVERABLE` dentro da validade ou telefone `FORMAT_VALID`. `CATCH_ALL` e `UNKNOWN` não contam.
- **Custo de uso:** `provider_usage` (custo real quando a cobrança foi liquidada; estimado enquanto ela está aberta, o que só acontece com o worker em execução). **Custo de caixa:** uso mais pacotes mínimos, depósitos e créditos não consumidos (`:custos_fixos_usd`).

### C.2 Invariantes (cada consulta deve devolver zero linhas)

```sql
-- i01: contato armazenado com valor suprimido
SELECT c.id FROM contacts c
JOIN suppression_list s ON s.type = c.type AND s.value_hash = c.value_hash;

-- i02: verificação guardada para valor suprimido
SELECT k.type, left(k.value_hash, 8) AS hash_prefixo FROM contact_checks k
JOIN suppression_list s ON s.type = k.type AND s.value_hash = k.value_hash;

-- i03: orçamento ultrapassado
SELECT id FROM jobs WHERE spent_usd + reserved_usd > budget_usd;

-- i04: reserva pendurada em job encerrado (inclui o job pausado por orçamento que já recebeu finished_at — D04)
SELECT id FROM jobs
WHERE (status IN ('COMPLETED', 'COMPLETED_WITH_ERRORS', 'FAILED', 'CANCELLED')
       OR (status = 'PAUSED_BUDGET' AND finished_at IS NOT NULL))
  AND reserved_usd <> 0;

-- i04b: cobrança sem liquidação em job encerrado (linha de uso com custo real nulo)
SELECT pu.id FROM provider_usage pu JOIN jobs j ON j.id = pu.job_id
WHERE pu.actual_cost_usd IS NULL
  AND (j.status IN ('COMPLETED', 'COMPLETED_WITH_ERRORS', 'FAILED', 'CANCELLED')
       OR (j.status = 'PAUSED_BUDGET' AND j.finished_at IS NOT NULL));

-- i05: gasto do job diferente do uso registrado
SELECT j.id FROM jobs j
LEFT JOIN (SELECT job_id, sum(actual_cost_usd) AS real_usd FROM provider_usage GROUP BY job_id) u ON u.job_id = j.id
WHERE (j.status IN ('COMPLETED', 'COMPLETED_WITH_ERRORS', 'FAILED', 'CANCELLED')
       OR (j.status = 'PAUSED_BUDGET' AND j.finished_at IS NOT NULL))
  AND j.spent_usd <> coalesce(u.real_usd, 0);

-- i05b: job pausado por orçamento e já encerrado, com item ainda aberto; ou item pago aberto em job pausado
SELECT ji.id FROM job_items ji JOIN jobs j ON j.id = ji.job_id
WHERE j.status = 'PAUSED_BUDGET'
  AND ( (j.finished_at IS NOT NULL AND ji.status IN ('PENDING', 'RUNNING'))
     OR (ji.status = 'PENDING' AND ji.step IN ('DOMAIN_PAID', 'VALIDATE_PAID')) );

-- i05c: chave de contador fora do padrão do catálogo (a lista completa é conferida em Python contra COUNTER_KEYS)
SELECT j.id, kv.key FROM jobs j, jsonb_each_text(j.counters) AS kv
WHERE kv.key !~ '^[a-z0-9_]+(\.[a-z0-9_]+)+$';

-- i06: vínculo confirmado em domínio compartilhado
SELECT cd.id FROM company_domains cd JOIN domains d ON d.id = cd.domain_id
WHERE cd.status = 'CONFIRMED' AND d.is_shared;

-- i07: contato de site sem evidência (hipótese) ou com origem fora do enum (ADR-0005: REGISTRY é origem válida)
SELECT c.id FROM contacts c
WHERE (c.domain_id IS NOT NULL AND c.evidence_id IS NULL)
   OR c.origin::text NOT IN ('IMPORT', 'SITE', 'REGISTRY');

-- i08: empresa não ativa ou ausente da Receita com item além de REGISTRY (teria gasto ou trabalho indevido)
-- Pela elegibilidade gravada (cobre INELIGIBLE e NOT_IN_REGISTRY, que não tem linha em registry_records)
SELECT DISTINCT ji.company_id FROM job_items ji
JOIN companies c ON c.id = ji.company_id
WHERE c.eligibility IN ('INELIGIBLE', 'NOT_IN_REGISTRY')
  AND ji.step <> 'REGISTRY';

-- i08b: elegibilidade em desacordo com o cadastro (RegistryStatus: ACTIVE | SUSPENDED | UNFIT | CLOSED | VOID)
-- Vale enquanto o snapshot carregado é o mesmo que a etapa REGISTRY leu; depois de carregar snapshot novo,
-- rode um job antes de conferir. Empresa com eligibility PENDING (ainda sem REGISTRY) fica fora.
SELECT c.id FROM companies c
LEFT JOIN registry_records r ON r.cnpj = c.cnpj
WHERE (c.eligibility = 'ELIGIBLE'        AND (r.cnpj IS NULL OR r.status <> 'ACTIVE'))
   OR (c.eligibility = 'INELIGIBLE'      AND (r.cnpj IS NULL OR r.status = 'ACTIVE'))
   OR (c.eligibility = 'NOT_IN_REGISTRY' AND r.cnpj IS NOT NULL);

-- i09: item em execução com posse vencida (rodar com o worker ocioso)
SELECT id FROM job_items WHERE status = 'RUNNING' AND locked_until < now();

-- i10 (ADR-0005): marcação de desofuscação fora de contato de site (só a extração de página desofusca)
SELECT c.id FROM contacts c WHERE c.deobfuscated AND c.origin <> 'SITE';
```

## Anexo D — Decisões que o piloto destrava (limiares propostos)

> **Proposta para o dono aprovar.** O README §16 define as perguntas e as medidas, não os números. Os limiares abaixo são um ponto de partida e não valem antes da aprovação.

| Pergunta (README §16) | Medida | Consulta | Limiar proposto | Se passar do limite |
|---|---|---|---|---|
| Vale renderizar JavaScript? | Fração de domínios tocados com `needs_js`; e a mesma fração entre os confirmados | m04 | Manter sem Playwright abaixo de 10%. Entre 10% e 20%, conferir 20 domínios à mão. Acima de 20% dos domínios tocados, ou acima de 15% dos confirmados sem nenhum contato extraído | Avaliar Playwright (protótipo em 50 domínios `needs_js`, medindo contatos ganhos por domínio) |
| Vale LLM na classificação? | Fração de contatos de site com departamento `UNKNOWN` | m05 | Acima de 25% dos contatos de origem `SITE`, depois de uma rodada de ajuste do dicionário com os 30 `UNKNOWN` conferidos à mão | Avaliar classificador com LLM, só para `UNKNOWN`, com custo estimado por contato |
| Trocar o provedor de busca? | Precisão e custo por domínio confirmado, na mesma amostra | Anexo B | Regra do Anexo B: menor custo por domínio confirmado com precisão ≥ 95% e cobertura no máximo 3 pontos abaixo da melhor; diferença de custo menor que 20% mantém a Brave | Adotar o mais barato que mantenha a precisão |
| Precisa de mais de um worker? | Vazão (empresas por hora) e tempo de fila | m11 | Vazão da passada gratuita abaixo de 1.000 empresas por hora com Postgres e CPU ociosos, ou p95 do tempo de item acima de 10 minutos, ou projeção do lote de 100 mil acima de 5 dias | Segundo processo worker e Redis para limites |
| Pode escalar? | Precisão dos confirmados automaticamente; custo por contato útil | m12, m10 | Precisão ≥ 95% com pelo menos 100 vínculos avaliados (critério do README §17) **e** custo de uso por contato útil ≤ US$ 0,02 **e** custo de uso por empresa processada ≤ US$ 0,006 **e** P-01 a P-06 verdes no piloto de 1.000 | Lotes de 10 mil, 100 mil e 1 milhão, em degraus; reavaliar precisão com 300 vínculos conferidos antes do degrau de 100 mil |

Medidas de apoio (não estão no README §16; proposta de acompanhamento):

| Medida | Consulta | Sinal de atenção proposto |
|---|---|---|
| Fração das empresas ativas que chega à busca paga | m03 | Acima de 50% (a premissa da v1 que o funil gratuito deveria derrubar): revisar heurística antes de escalar |
| Fração de empresas em `REVIEW_REQUIRED` | m02, m09 | Acima de 15%: a revisão manual vira gargalo; rever limiares com a amostra |
| Desvio entre custo real e estimado | m08 | Acima de 20%: corrigir `config/tariffs.toml` ou a estimativa |
| Fração de e-mails `CATCH_ALL` e `UNKNOWN` | m06 | Acima de 40%: o custo por e-mail útil sobe; reavaliar pagar verificação para domínios catch-all conhecidos |
| Itens `FAILED` por etapa | m07 | Acima de 5% |
| Contatos por origem (`IMPORT`, `SITE`, `REGISTRY`) | m13 | Sem limiar: mostra de onde vem o volume. `REGISTRY` acima de 80% dos contatos: o crawl está acrescentando pouco; rever antes de pagar busca |
| Fração `looks_personal` | m13 | Acima de 30% dos e-mails exportáveis: levar o número à avaliação jurídica antes do uso comercial |
| Fração `deobfuscated` entre contatos de site | m13 | Qualquer erro na conferência manual de 20 endereços desofuscados: corrigir a extração (spec 04) antes de escalar |
| Bloqueios por robots.txt e 429 de sites | m04, m07 | Acima de 10% dos domínios: revisar `CRAWLER_USER_AGENT` e ritmo |

De onde saem os números de custo propostos: a ordem de grandeza do README §13 para 1 milhão de empresas (busca na Brave US$ 2.500, verificação cerca de US$ 1.350, IA na casa de centenas de dólares) dá perto de US$ 0,004 por empresa; o limite proposto de US$ 0,006 deixa folga de 50%. O limite por contato útil supõe ao menos um contato útil a cada três empresas processadas.

## Anexo E — Modelo de relatório do piloto

Arquivo `tests/integration/pilot/relatorio-modelo.md`; a cópia preenchida vai para `docs/pilot/relatorio-AAAA-MM-DD-<lote>.md`. **Só agregados: nenhum CNPJ, razão social, domínio real, e-mail ou telefone.**

```markdown
# Relatório do piloto — <100 | 1.000> empresas — <AAAA-MM-DD>

## 1. Identificação
- Commit: <hash> · Revisão do banco (alembic): <id>
- Operador: <nome> · Período: <início> a <fim> (UTC)
- Snapshot da Receita: <AAAA-MM>
- Provedores: busca <…>, IA <provedor / LLM_MODEL / versão do prompt>, verificação de e-mail <…>
- Versão das regras de vínculo: <rule_version> · Tarifas: config/tariffs.toml de <data>
- Amostra: <como foi sorteada, semente> · Amostra rotulada: <n> empresas, regra de rotulagem <…>
- Jobs: <ids e papel de cada um: gratuito, busca+IA, verificação, pós-revisão>
- Checklist A.1: <completo | pendências listadas>

## 2. Resumo em cinco linhas
<o que funcionou, o que não funcionou, quanto custou, a precisão, a recomendação>

## 3. Funil (m01, m02, m03)
| Etapa | Empresas | % do lote |
|---|---|---|
| Importadas | | |
| Rejeitadas na importação | | |
| Não ativas no cadastro — `INELIGIBLE` (encerradas sem custo) | | |
| Ausentes do cadastro da Receita — `NOT_IN_REGISTRY` (encerradas sem custo) | | |
| Ativas | | |
| Domínio confirmado na passada gratuita, por origem (INFORMED / IMPORT_EMAIL / REGISTRY_EMAIL / GROUP / HEURISTIC) | | |
| Chegaram à busca paga | | |
| Confirmadas pela busca (regra / LLM) | | |
| Paradas por orçamento (item pago em `WAITING_BUDGET`) | | |
| Em revisão | | |
| Não encontradas | | |
| Confirmadas por revisão manual | | |

## 4. Qualidade do vínculo (m12, eval-domains)
- Vínculos avaliados: <n> · corretos: <n> · precisão: <x%> (intervalo de 95%: <a%> a <b%>)
- Cobertura: <x%> · Em revisão: <x%>
- Erros analisados (sem identificar empresa): <tipo de erro, quantidade, causa, correção proposta>
- Conferência por amostragem fora da amostra rotulada: <n conferidos, n errados>

## 5. Domínios e crawler (m04, m07)
| Medida | Valor |
|---|---|
| Domínios tocados / confirmados / rastreados | |
| `needs_js` (todos / confirmados) | |
| Compartilhados | |
| Bloqueados por robots.txt | |
| 429 e timeouts de sites | |

## 6. Contatos (m05, m06)
- Por departamento (tabela) · fração `UNKNOWN` entre contatos de site: <x%>
- Por origem (m13): `IMPORT` <n> (<x%>) · `SITE` <n> (<x%>) · `REGISTRY` <n> (<x%>), para e-mail e para telefone
- Fração `looks_personal`: <x%> no total, <x%> entre os de site · fração `deobfuscated`: <x%> entre os de site
- Conferência manual das marcações: `REGISTRY` <n conferidos, n errados> · `looks_personal` <…> · `deobfuscated` <…>
- E-mails por status de entregabilidade (tabela) · telefones por estado e tipo de linha (tabela)
- Conferência manual da exportação: <n linhas, problemas encontrados>

## 7. Custo (m08, m10)
| Provedor / operação | Unidades | Estimado (US$) | Real (US$) | Desvio |
|---|---|---|---|---|
| | | | | |

- Estimativa antes da passada paga: <US$> · gasto real: <US$> · orçamento: <US$>
- Custos fixos (pacote mínimo, depósito): <US$>
- Custo por empresa processada: <US$> · por domínio confirmado: <US$> · por contato útil: <US$> (uso) / <US$> (caixa)
- Projeção para 10 mil, 100 mil e 1 milhão, com as frações medidas: <tabela>

## 8. Operação (m07, m11)
- Vazão: <empresas/hora> na passada gratuita, <…> na paga · tempo de item mediano e p95: <…>
- Itens com erro por etapa e código · novas tentativas · etapas `SKIPPED` por validade
- Retomada após reinício: <resultado> · pausa por orçamento: <resultado>
- Incidentes: <descrição, causa, correção, teste adicionado>

## 9. Privacidade e supressão (m09, invariantes)
- Consultas de invariantes: <todas vazias | quais falharam>
- Supressões registradas: <n> · contatos barrados no pipeline: <n>
- Teste de supressão de ponta a ponta: <resultado>

## 10. Comparação de busca (Anexo B) — só no piloto de 1.000
<tabela do Anexo B preenchida; ressalvas de tamanho de amostra; termos de cada provedor>

## 11. Portões
| Portão | Condição aprovada | Medido | Passou? |
|---|---|---|---|
| P-01 … P-06, P-14, P-15, P-16, P-17 | | | |

## 12. Decisões (Anexo D)
| Pergunta | Medida | Limiar aprovado | Resultado | Recomendação | Decisão do dono |
|---|---|---|---|---|---|
| Vale renderizar JavaScript? | | | | | |
| Vale LLM na classificação? | | | | | |
| Trocar o provedor de busca? | | | | | |
| Precisa de mais de um worker? | | | | | |
| Pode escalar? | | | | | |

## 13. Correções feitas durante o piloto (R13)
| Defeito | Trilha | Teste adicionado | Commit |
|---|---|---|---|

## 14. Pendências e próximos passos
```

---

## 15. Questões ao dono

1. **Limiares do Anexo D e portões do Anexo A.** O README §16 não traz números. Todos os limiares desta spec são propostas; precisam de aprovação antes do piloto, para que o resultado não escolha o limiar.
2. **Definição de "contato útil".** O README §13 fala em "contatos confirmados e válidos" sem definir. Proposta: e-mail `DELIVERABLE` dentro da validade ou telefone `FORMAT_VALID`, não suprimido, de empresa do lote. Telefone só com formato válido deve contar? Se não, a métrica oficial passa a ser o custo por e-mail útil (já calculado em m10).
3. **Definição de "domínio confirmado" no custo.** Com herança por raiz, 300 filiais compartilham 1 domínio. Proposta: o denominador é o número de empresas com domínio confirmado; domínios distintos ficam ao lado. Confirmar.
4. **Precisão de 95% com amostra de 100 a 200.** Com esse tamanho, 95% observados têm intervalo de aproximadamente 89% a 98%. O critério do README §17 é sobre o valor observado; a spec o mantém e reporta o intervalo. Para o degrau de 100 mil, a proposta é conferir 300 vínculos. Aceito?
5. **Custo da comparação de busca.** O README §13 estima gasto de API de US$ 40 a 45 no piloto, mas o DataForSEO exige depósito mínimo de US$ 50, e o Serper pode exigir compra mínima. A comparação completa passa do orçamento citado. Aprovar o gasto extra, comparar só Brave e Serper, ou adiar a comparação?
6. **Quem escreve os adaptadores Serper e DataForSEO.** `app/providers/search/` é caminho da T3, mas o README põe a comparação na Fase 2. A spec atribui os dois adaptadores à Fase 2, no caminho da T3, com o mesmo rigor (documentação oficial, `docs/provider-contracts.md`, fixtures). Confirmar.
7. **Rotulagem extra.** A comparação precisa de cerca de 100 empresas rotuladas **entre as que chegam à busca**; a amostra rotulada original pode ter poucas nesse grupo. Isso soma algumas horas ao esforço do dono estimado no README §16.
8. **Tempo de fila.** O README §16 usa "vazão e tempo de fila" para decidir o segundo worker. A spec 00 acrescentou `job_items.created_at`, mas não há instante de início por item; a consulta m11 mede o tempo total do item (fila mais execução) como limite superior. Proposta: aceitar a aproximação no piloto; coluna nova só se a decisão do segundo worker ficar em dúvida.
9. **Provedor real sem autorização.** O README §12 diz que o provedor real "só é usado" com chave e `ALLOW_PAID_PROVIDERS=true`, sem dizer o que acontece no caso contrário. A spec 00 já manda falhar na subida (`CONFIG_PAID_PROVIDER_NOT_ALLOWED`), em vez de cair no fake em silêncio, e esta spec prova isso (R6). Falta só o "de acordo" do dono, porque não é uma das decisões do ADR-0003.
10. **Exportação do piloto antes da avaliação jurídica.** A avaliação jurídica é pendência do dono (README §4). A spec permite rodar o piloto sem ela, com a exportação restrita à conferência interna. Confirmar que isso é aceitável, ou tornar a avaliação pré-requisito do piloto.
11. **Onde guardar o relatório.** O README §5 não prevê `docs/pilot/`. A spec o cria para relatórios só com agregados. Confirmar o local.
12. **Contagem de chamadas pagas por linha, não por unidade** (nova, consequência do `charge` da 00). R4 passou a conferir "uma linha de `provider_usage` por chamada" e deixou de conferir "soma de `units` = chamadas", porque chamada não cobrada fica com 0 unidades. Proposta: aceitar; m03 e m08 mostram as duas contagens lado a lado.

13. **AC10 e mundos sintéticos depois do ADR-0005 (nova).** O cenário AC10 foi reescrito ("sem hipotéticos nem suprimidos, com a origem de cada contato") e o AC11 passou a conferir a coluna `origin`; os dois estão marcados `# novo 2026-12-21 ADR-0005` e aguardam aprovação. A composição dos mundos ganhou contatos do cadastro (seção 9). Proposta: aprovar como está.
14. **Limiares das métricas por origem (nova).** As três linhas de m13 nas medidas de apoio do Anexo D (80% `REGISTRY`, 30% `looks_personal`, erro zero na conferência de desofuscados) são propostas, como os demais limiares.
15. **Invariante i10 (nova).** Supõe que só a extração de página (T4) marca `deobfuscated`. Se a T1 ou a T2 também desofuscarem valores (por exemplo "arroba" digitado no cadastro), a i10 sai. Proposta: manter, porque o ADR-0005 só fala de ofuscação em página.
16. **P-05 depois do ADR-0005 (nova).** O portão deixou de reprovar contato da Receita ou com cara de pessoa física na exportação e passou a exigir origem e marcações corretas. Confirmar.

Resolvida e retirada: "métricas sem coluna" — o ADR-0003 (D13) fixou o catálogo único de contadores na spec 00 §10, e as consultas m03, m04, m05, m07 e m09 foram reescritas com essas chaves.
