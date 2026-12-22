# ADR-0006 — Ajustes da Fase 0 encontrados na execução

> Status: aceita · Data: 2026-12-21 · Decisão do dono, a partir da errata do plano `docs/planos/f0.md` (E1–E4) e das revisões intermediárias da Fase 0 (D1–D7)

## Contexto
A spec `docs/specs/00-fase0-contratos.md` foi aprovada antes de qualquer linha de código. Ao executá-la apareceram dois tipos de problema:

- **Errata (E1–E4):** texto da spec que não funciona com as versões reais das ferramentas (pytest-socket 0.8.1, Ruff atual, uv).
- **Lacunas de contrato e de segurança (D1–D7):** pontos em que a spec deixava escolha ao implementador (`Charge.report` chamado duas vezes, conteúdo de `metadata`, `www.` repetido) ou em que a defesa descrita era mais fraca do que o texto dava a entender (regras de saída do worker, rede compartilhada entre API e worker, `env_file` inteiro para os dois serviços, pepper curto em produção, imagem Docker).

Como a Fase 0 é o único ponto em que um erro se multiplica por oito trilhas, as respostas ficam registradas aqui e são aplicadas ao texto da spec com a marca `(ADR-0006)`.

## Decisão
Aplicar à spec 00 os onze ajustes abaixo. Nenhum cria dependência, tabela, serviço, endpoint ou variável de ambiente.

| # | Onde na spec | Decisão |
|---|---|---|
| E1 | §3.1, §4 | Sai `filterwarnings = ["ignore::pytest_socket.SocketBlockedWarning"]`: a classe não existe no pytest-socket 0.8.1 e o pytest não iniciava. |
| E2 | §3.1 | `extend-exclude = ["migrations/versions", "*.md"]`: o Ruff atual formata blocos Python dentro de Markdown e reprovava README e specs. |
| E3 | §2, §3, §3.1 | Arquivo `.python-version` com `3.12`: sem ele o uv escolhia outra versão para o ambiente virtual. |
| E4 | §3.1, §4, §9.1, §11 | Com `allow_hosts`, o pytest-socket guarda só `connect`. `tests/conftest.py` ganha a fixture autouse `_guard_name_resolution_and_datagrams`, que nos testes marcados com `allow_hosts` guarda `getaddrinfo`, `gethostbyname`, `connect_ex`, `sendto` e `sendmsg` e deixa passar só loopback e os hosts da marca. O gancho de coleta usa `item.path.relative_to(config.rootpath).parts`. |
| D1 | §5.1.8, §5.4.8 (item 10), §8 | `Charge.report` **soma** `units` e `actual_cost_usd` entre chamadas no mesmo bloco de cobrança (uma chamada por requisição HTTP enviada); `metadata` é mesclada. `report` depois de o bloco ter sido liquidado levanta `RuntimeError`, sem dado no texto. Unidades negativas e custo negativo ou não finito levantam `ValueError`. |
| D2 | §5.1.8, §8 | `metadata` só aceita as chaves `model`, `prompt_version`, `input_tokens`, `output_tokens`, `http_status`, `credits`, `reason`, `outcome`. Valor: `str` de até 64 caracteres, `int` ou `Decimal` finito. Fora disso, `ValueError` sem o valor na mensagem. |
| D3 | §3, §3.3 (camada 2), §11 | `docker/egress-rules.sh <ponte> <resolvedor>` monta as regras de forma atômica (cadeia nova, troca do salto, `iptables -w 5`, validação do resolvedor e da interface). Além de `DOCKER-USER`, a cadeia `INPUT` filtra a ponte (`-i <ponte>`): aceita `ESTABLISHED,RELATED` e DNS ao resolvedor só se ele for IP do host, e derruba o resto. No IPv6 a ponte é derrubada em `DOCKER-USER` e em `INPUT`. Às seis redes bloqueadas somam-se `0.0.0.0/8`, `192.0.0.0/24`, `198.18.0.0/15`, `224.0.0.0/4`, `240.0.0.0/4` e `168.63.129.16/32`. |
| D4 | §3.3 (Compose), §11 | A rede `backend` vira duas redes internas: `db_api` (api + postgres) e `db_worker` (worker + postgres); o worker não alcança a API. A parte "segredos por serviço" desta decisão (sem `env_file`, cada serviço só com os seus segredos) foi **desfeita por P1 = B**, abaixo: `api` e `worker` recebem o `.env` inteiro (`env_file: .env`). Vale de D4 só a separação de redes. |
| D5 | §5.1.1, §6 (R9), §8, §10, §15 (Q11) | Em `app_env="production"`, `suppression_pepper` com menos de 32 bytes é recusado com o código novo `CONFIG_WEAK_SECRET`. |
| D6 | §5.1.6, §8 | `normalize_fqdn` remove **todos** os prefixos `www.` repetidos do início (`www.www.empresa.example` → `empresa.example`) e é idempotente. |
| D7 | §3, §3.4 | `Dockerfile` com `# syntax=docker/dockerfile:1`, `ghcr.io/astral-sh/uv:0.11.7` fixado, e `tests/` copiado por `RUN --mount=type=bind` só com `INSTALL_DEV=true`. `.dockerignore` com padrões recursivos (`**/.env`, `**/.env.*`, `!.env.example`, `**/__pycache__`, `**/*.pyc`). |

### Detalhes fixados ao aplicar (escolhas do planejador, a confirmar na revisão)
O texto da decisão não bastava para um implementador sem contexto; a spec fixou o mínimo que faltava:

1. **D1 — como o `Charge` sabe que foi liquidado:** campo novo `settled: bool = False`; o `BudgetGate` (real e fake) marca `True` na saída do bloco, por qualquer caminho, antes de calcular a liquidação.
2. **D1 — ordem:** valida tudo antes de alterar qualquer campo (chamada recusada não deixa efeito parcial); argumento `None` não altera a soma.
3. **D2 — tipo:** a anotação de `Charge.metadata` e de `report`/`report_usage` passa de `str | int | float | bool` para `str | int | Decimal`.
4. **D4 — variáveis sem segredo (superado por P1 = B):** o planejador havia proposto um bloco `x-app-env` para levar as variáveis sem segredo aos dois serviços. Com `env_file: .env` em `api` e `worker`, o bloco não existe (conferido em `compose.yaml`). Permanece o motivo: os dois processos chamam o mesmo `build_deps` e o mesmo validador (§5.1.1, §5.10).
5. **D4 — `postgres_test`:** a decisão diz que ele não muda, mas a rede `backend`, onde ele estava, deixou de existir. Ficou em `[db_api, frontend]`, para `docker compose exec api pytest` continuar alcançando-o por nome.
6. **D5 — ordem e medida:** a regra vem depois de `CONFIG_MISSING_SECRET` (pepper vazio continua sendo "ausente"); o tamanho é contado em bytes do valor em UTF-8.

### Pontos em aberto (a decisão contradiz outro ponto; o planejador não escolheu)

| # | Contradição | Proposta |
|---|---|---|
| P1 | **D4 × R9 (§5.1.1) × §5.10.** O validador de `Settings` é o mesmo nos dois processos. Com os segredos separados: (a) em produção o worker não tem `API_KEY` → `CONFIG_MISSING_SECRET`; (b) com provedor real a API não tem a chave do provedor → `CONFIG_PAID_PROVIDER_NOT_ALLOWED`; e a API precisa saber o nome do provedor para `estimate_job` (spec 07 R17). As duas falhas são na subida e sem gasto; em desenvolvimento com fakes nada muda. Bloqueia o piloto, não a Fase 1. | Separar a exigência por processo sem variável nova: `build_deps(settings, *, role: Literal["api", "worker", "cli"])`; o validador de `Settings` deixa de exigir `api_key` e as chaves de provedor, e `build_deps` passa a exigir `api_key` só com `role="api"` e as chaves só com `role != "api"` (na API os provedores pagos viram um objeto que só tem `name` e levanta se chamado). É mudança de contrato congelado: precisa de decisão do dono. |
| P2 | **D2 × §5.7.** `Charge.metadata` aceita `Decimal`, mas `settle_usage(..., metadata_minimized: Mapping[str, str \| int \| float \| bool])` grava em `JSONB`, que não serializa `Decimal`. A spec não diz quem converte. | O `BudgetGate` converte `Decimal` em `str` (`format(valor, "f")`) ao montar `metadata_minimized`; §5.7 não muda. |
| P3 | **D2 — `bool`.** Em Python `bool` é subclasse de `int`; a decisão não diz se `True` é aceito como valor. | Recusar (`ValueError`), como o catálogo de contadores já faz (§8, `test_counters.py`). |
| P4 | **D2 × §5.4.8 item 9.** `outcome = "orphan"` é gravado pelo repositório direto em `metadata_minimized`, não por `report`. Não há contradição, mas a lista fechada de chaves hoje só é conferida em `report`. | Deixar como está; a chave `outcome` na lista existe para o `BudgetGate` usá-la por `report` se precisar. |
| P5 | **D5 × `configuracao.feature`.** O exemplo `\|  \| pepper-forte \|` do cenário "produção exige segredos preenchidos" continua correto (a chave da API vazia vence), mas chama de "forte" um pepper de 12 bytes. | Trocar o valor do exemplo por um de 32 bytes ou mais quando o cenário novo de D5 for aprovado. |
| P6 | **D5 × trilhas.** Todo teste que monta `Settings(app_env="production", …)` precisa de pepper com 32 bytes ou mais (spec 08, cenário "documentação OpenAPI só existe fora de produção"; `test_health.py` da Fase 0). O cenário da T8 "produção não sobe com segredo ausente" já usa 36 bytes. | Avisar a T8; nenhum `.feature` precisa mudar. |

### Pontos em aberto resolvidos pelo dono (2026-12-21)

- **P1 → opção B.** A separação de segredos por serviço de D4 é desfeita: `api` e `worker` voltam a receber o `.env` inteiro (`env_file: .env`), e o validador de `Settings` não muda. Fica de D4 só a separação de redes (`db_api` e `db_worker`): o worker não alcança a API. `build_deps` não muda.
- **P2, P3, P4:** adotadas as propostas da tabela acima (o `BudgetGate` converte `Decimal` em `str`; `bool` é recusado como valor de metadado; `outcome = "orphan"` fica como está).

### Ajustes de segurança da revisão do núcleo (2026-12-21, decididos pelo orquestrador dentro do "sim" do dono)

- `Settings`: `hide_input_in_errors=True`; `get_settings()` relança só os códigos; pepper de produção recusa `DEV_PEPPER`; checagens de segredo com `.strip()`; `allow_inf_nan=False`; `CRAWLER_USER_AGENT` sem caracteres de controle.
- `tariffs`: provedor diferente de `fake` não pode ter tarifa zero; `on` do tipo `datetime` é recusado.
- `logging`: `mask_text` também é aplicado à linha JSON final; padrões extras de telefone e CPF brasileiros (só para log, depois dos normativos); erro de formatação não sobe para quem loga.
- `tests/conftest.py`: `TEST_DATABASE_URL` só aceita host local ou `postgres_test` e banco terminado em `_test`; a guarda de rede cobre `gethostbyname_ex`, `gethostbyaddr`, `getnameinfo` e recusa `enable_socket` e `allow_hosts` manuais.
- `egress-rules.sh`: aplicação transacional por `iptables-restore --noflush`, cadeia por interface.

### Avisos para as trilhas (sem mudança de spec agora)

- **T3/T4:** `normalize_fqdn` aceita nomes que resolvem para rede interna (`127.0.0.1.nip.io`, `localtest.me`, `*.home.arpa`); a validação do IP resolvido e a fixação do IP no fetcher são a barreira. Sufixos privados da PSL (`github.io`, `wixsite.com`, `blogspot.com`): o registrável é a plataforma, então nenhuma corroboração de identidade pode se apoiar em `registrable_domain` nesses casos. Homógrafos (`xn--` com escrita mista) devem ser sinal para o matcher. Buscar sempre a partir do FQDN normalizado, nunca da URL bruta (`\@`, `\n`).
- **T2/T5:** `strip_cpf` não pega CPF com espaços entre blocos, com zero à esquerda perdido (10 dígitos), colado a letras ou mascarado com `X`/`#`; rótulos `C.P.F.`, `CPF/MF`, `CPF nº` sobram. Reavaliar com dados reais.
- **T8:** e-mail que começa com `-` e todo telefone E.164 (`+`) precisam da sanitização de fórmula no CSV. `+tag` e caracteres de largura total no e-mail não são dobrados: contornam a supressão por hash (decisão da spec, registrar no relatório da T8).
- **T6:** o adaptador pago chama `report_usage` uma vez por requisição HTTP; `run_in_executor` não copia o contexto (usar `contextvars.copy_context().run`).
- **app/main.py:** loggers com handler próprio e `propagate=False` (uvicorn) escapam do filtro do raiz; configurar o log do uvicorn para usar o raiz.

## Alternativas consideradas
| Alternativa | Por que não |
|---|---|
| E4: liberar o Postgres com `enable_socket` nos testes de banco | Abre toda a rede nesses testes; a regra "sem rede nos testes" deixaria de valer justamente onde há mais código rodando |
| E4: trocar o pytest-socket por outra biblioteca | Dependência nova fora da spec; a fixture resolve com a biblioteca padrão |
| D1: `report` sobrescreve (o último vale) | Um bloco com retentativa HTTP perderia as unidades já cobradas na primeira requisição: custo real menor que o cobrado |
| D1: proibir a segunda chamada de `report` | Obrigaria o adaptador a acumular por conta própria; cada trilha faria de um jeito |
| D2: `metadata` livre, só com revisão humana | É o caminho por onde consulta de busca ou resposta de modelo chegaria a `provider_usage`; lista fechada falha no teste, não na auditoria |
| D3: só `DOCKER-USER` | `DOCKER-USER` filtra o que é encaminhado; o tráfego do contêiner para o próprio host (gateway da ponte, serviços do host) passa por `INPUT` e ficava aberto |
| D3: `iptables -F` e recriar as regras | Entre apagar e recriar há uma janela sem filtro; se o script falha no meio, fica sem filtro |
| D4: manter `backend` única e confiar na autenticação da API | O worker processa conteúdo de sites de terceiros; se for comprometido, não deve ter rota para a API nem a chave dela |
| D4: `env_file` nos dois e sobrescrever com vazio o que não é do serviço | O `.env` inteiro continuaria sendo a fonte de cada contêiner; uma variável nova com segredo vazaria para os dois por padrão |
| D5: só avisar em log | Pepper curto torna o HMAC da lista de supressão atacável por força bruta; aviso não impede a subida |
| D6: manter "um prefixo" e documentar que não é idempotente | `www.www.x` e `www.x` virariam dois `domains.fqdn` para o mesmo site, e a propriedade de idempotência do teste era falsa |
| D7: `COPY tests/` condicional por estágio | Mais um estágio de build para o mesmo efeito; o `--mount=type=bind` não cria camada |

## Consequências
- **Mais fácil:** o `uv sync` e o `pytest` sobem numa máquina limpa (E1–E3); um teste de banco não resolve nome nem manda datagrama para fora (E4); o custo real de um bloco com várias requisições fecha com o cobrado (D1); dado pessoal não entra em `provider_usage` por `metadata` (D2); worker comprometido não alcança a API (redes `db_api` e `db_worker`, D4), o host nem redes reservadas (D3); em compensação, API e worker veem o `.env` inteiro (P1 = B); pepper fraco não chega a produção (D5); um site tem um `fqdn` só (D6).
- **Mais difícil:** variável nova em `Settings` passa a ser listada em dois lugares (`Settings` e `.env.example`; o Compose lê o `.env` inteiro por `env_file`, P1 = B); o Dockerfile exige BuildKit; quem escreve adaptador precisa conhecer a lista fechada de chaves de `metadata` (chave nova é pedido à Fase 0, §12 da spec).
- **Código já escrito a alinhar** (não é parte deste ADR; fica para as tarefas da Fase 0): `app/core/usage.py` (hoje sobrescreve, aceita `str` de 256 e qualquer chave, não tem `settled`), `app/core/settings.py` (`CONFIG_WEAK_SECRET`), `app/core/normalize.py` (remove um `www.` só), `compose.yaml` (já com `db_api` e `db_worker` e `env_file` nos dois serviços, P1 = B), `docker/egress-rules.sh` (ainda com seis redes). `Dockerfile`, `.dockerignore`, `.python-version`, `pyproject.toml` e `tests/conftest.py` já estão na forma decidida.
- **Cenários BDD a aprovar** (nenhum `.feature` foi editado; são contrato e mudam só com aprovação do dono):
  - `tests/acceptance/f0/normalizadores.feature` (`@R3`): linha nova nos exemplos de "domínio é normalizado sem consultar a rede" — `www.www.empresa.example` → `empresa.example`; e cenário novo "normalizar duas vezes dá o mesmo FQDN".
  - `tests/acceptance/f0/configuracao.feature` (`@R9 @seguranca`): cenário novo "produção recusa pepper fraco" (`CONFIG_WEAK_SECRET`); (`@R25 @seguranca`): cenário novo "teste com banco liberado não resolve nomes na rede" e "teste com banco liberado não envia datagrama para fora".
  - `tests/acceptance/f0/pipeline_stubs.feature` ou `configuracao.feature` (`@R24 @custo`): cenários novos "consumo informado em duas requisições do mesmo bloco é somado", "consumo informado depois da liquidação é recusado" e "metadado fora da lista não é aceito".
- **Quando reavaliar:** P1 antes do piloto (sem ela o `docker compose up` em produção com provedor real não sobe); a lista de redes de D3 quando o host do piloto for escolhido (o `168.63.129.16/32` é específico de um provedor de nuvem); a versão fixada do uv a cada atualização do `uv.lock`.
