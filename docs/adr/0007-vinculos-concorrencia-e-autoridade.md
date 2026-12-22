# ADR-0007 — Vínculos empresa–domínio: concorrência e autoridade

> Status: aceita · Data: 2026-12-21 · Decisão do dono, a partir da revisão adversarial dos repositórios da Fase 0 (falhas reproduzidas no Postgres)
> Atualização 2026-12-21: pontos em aberto P1 a P9 resolvidos pelo dono e aplicados nas specs 00, 03, 04 e 08 e no README §9; P10 resolvido pela opção (b) (ver "Pontos em aberto").

## Contexto
A revisão de segurança dos repositórios de vínculo (`app/repositories/company_domains.py`, `domains.py`, `evidence.py`, `suppression.py`, `jobs.py`) escreveu sondas que **passam quando a falha é demonstrada**. Todas passaram contra o código da Fase 0, no Postgres de teste. O que elas mostraram:

| Sonda | Falha demonstrada |
|---|---|
| p1 | Duas transações rejeitam, cada uma, um vínculo `CONFIRMED` diferente da mesma empresa: a empresa termina `CONFIRMED` sem nenhum vínculo `CONFIRMED` (R34 violado por escrita concorrente) |
| p2 | `decide_link` confirma (sem confirmar a transação) enquanto `mark_shared` marca o domínio: o vínculo termina `CONFIRMED` em domínio `is_shared`, e `mark_shared` devolve `[]` |
| p10 | Uma transação rejeita o único `CONFIRMED` enquanto outra confirma outro vínculo: a empresa sai de `CONFIRMED` tendo vínculo `CONFIRMED` |
| p3, p3b | Depois de `mark_shared`, o LLM reconfirma o vínculo pela exceção da zona cinzenta, `decide_link` apaga o motivo `DOMAIN_SHARED` e a guarda V12 passa a proteger a decisão injetada contra a regra |
| p4 | O LLM cria vínculo que nunca foi proposto (com a origem que quiser) e decide sobre `CANDIDATE` que nenhuma regra avaliou |
| p5 | `attach_evidence` aceita evidência de outro domínio e de outra empresa, e ela abre a guarda V12 |
| p6a, p6b, p6c | "Evidência nova" por relógio (`captured_at > checked_at`) erra nos dois sentidos: conta a evidência que sustentou a decisão quando o `now` de quem decide está atrasado; não conta a contradição lida antes de um LLM lento gravar; e `captured_at` no futuro deixa a guarda aberta para sempre |
| p7, p7b | Exceção do banco (byte nulo, FK inexistente) carrega o trecho da página, com dado pessoal, na mensagem |
| p8 | A regra confirma por cima do LLM e, no passo seguinte, rebaixa a própria decisão: contorna a guarda V12 em dois passos |
| p9 | `reasons` aceita texto livre de qualquer tamanho (dado pessoal, fórmula de planilha) |

As forças em jogo: o texto do site entra no prompt do matcher (injeção de instruções é esperada); o worker roda várias empresas ao mesmo tempo (README §11); e a Fase 0 é o único ponto em que o erro se multiplica por oito trilhas. As sondas ficam fora do repositório; ao implementar, cada uma vira teste `[db]` com a asserção invertida (spec 00 §8).

## Decisão
Endurecer os repositórios de vínculo: ordem fixa de travas, o LLM restrito à zona cinzenta de verdade, evidência nova por sequência em vez de relógio, e entradas validadas sem ecoar valores. Nenhuma dependência, tabela, serviço, endpoint ou variável de ambiente nova; duas colunas novas, na migração `0001`. Os trechos alterados da spec 00 levam a marca `(ADR-0007)`.

| # | Onde na spec 00 | Decisão |
|---|---|---|
| D1 | §5.7 (`company_domains.py`) | `decide_link` trava nesta ordem: a linha de `companies` (`FOR UPDATE`), a linha de `domains` (`FOR SHARE`, lendo `is_shared`), o vínculo (`FOR UPDATE`). Com `is_shared` verdadeiro, só `HUMAN` grava `CONFIRMED`; qualquer outro autor que peça `CONFIRMED` recebe `False` e nada é gravado. |
| D2 | §5.7 (`company_domains.py`, `domains.py`) | O LLM nunca cria vínculo. `decided_by = LLM` só grava se o vínculo já existe e (a) está `REVIEW_REQUIRED` com `decided_by = RULE` e `reasons` sem `DOMAIN_SHARED`, ou (b) a decisão atual já é de `LLM`. Fora disso, `False`. `mark_shared` **acrescenta** `DOMAIN_SHARED` às `reasons` (não substitui). `decide_link` mantém `DOMAIN_SHARED` nas `reasons` de vínculo rebaixado por compartilhamento enquanto `is_shared` for verdadeiro. |
| D3 | §5.7 (`company_domains.py`, `domains.py`) | `recompute_company_domain_state` trava a empresa (`FOR UPDATE`). `mark_shared` trava as empresas afetadas em ordem de `id`. |
| D4 | §5.7 (`company_domains.py`) | `attach_evidence` recusa com `ValueError`, sem ecoar valores, evidência cujo `domain_id` difere do vínculo ou cujo `company_id` não é nulo e difere do vínculo. |
| D5 | §5.6 (`company_domains`, `company_domain_evidence`), §5.7 (`company_domains.py`, `evidence.py`) | Evidência nova deixa de depender de relógio. `company_domain_evidence` ganha `seq BIGINT GENERATED ALWAYS AS IDENTITY`; `company_domains` ganha `evidence_seq_at_decision BIGINT NULL`, gravado em toda decisão com o maior `seq` anexado ao vínculo naquele momento (0 se não houver). A guarda "`RULE` só rebaixa `CONFIRMED` do `LLM` com evidência nova" passa a ser: existe `company_domain_evidence.seq > evidence_seq_at_decision`. `add_evidence` recusa `captured_at > now`. **Substitui a regra `captured_at > checked_at` do ADR-0004 (V12)**; o restante de V12 (a guarda existe, vale só para `RULE`, e R34) continua. |
| D6 | §5.1.9 (`db.py`), §5.7 (`evidence.py`), §10 | `create_async_engine(..., hide_parameters=True)`. `add_evidence` recusa `\x00` e `\x1f` (P7) no `excerpt` e na `source_url` com `ValueError`, sem ecoar. |
| D7 | §5.6 (`company_domains.reasons`), §5.7 (`company_domains.py`), §10 | Em `decide_link`, a lista de `reasons` tem no máximo 10 itens e o formato depende do autor (redação final, P1): para `RULE` e `LLM`, cada item casa com `^[A-Z][A-Z0-9_]{0,39}(:[A-Za-z0-9_.-]{1,253})?$`; para `HUMAN`, cada item tem de 1 a 500 caracteres e nenhum caractere de controle (a revisão manual da spec 08 grava texto livre). Violação: `ValueError` sem ecoar. |
| D8 | §5.6 (`evidence`) | O `content_hash` da evidência usa o separador `\x1f` em vez de `\|`. |
| D9 | §5.7 (`suppression.py`) | Se a redação do trecho (`[suprimido]`) gera `content_hash` igual ao de outra evidência do mesmo domínio e da mesma empresa, as ligações de `company_domain_evidence` passam para a evidência existente (`ON CONFLICT DO NOTHING`), herdando o `seq` da ligação apagada (P8: `INSERT ... OVERRIDING SYSTEM VALUE`), e a redigida é apagada. |
| D10 | §5.6 (`jobs`), §5.7 (`jobs.py`) | `set_job_status` grava `finished_at = COALESCE(finished_at, now)`: vale a primeira data de término. |

### Limitação aceita (D5)
A evidência anexada ao vínculo **antes** de uma decisão lenta do LLM não conta como nova: o `seq` dela é menor ou igual ao `evidence_seq_at_decision` gravado quando o LLM decide, mesmo que o modelo não a tenha visto (sonda p6b). Reler a mesma página depois também não ajuda: `add_evidence` deduplica e `attach_evidence` não cria ligação nova. Esse caso não é resolvido por regra: fica para a revisão humana.

### Detalhes fixados ao aplicar (escolhas do planejador, a confirmar na revisão)
O texto da decisão não bastava para um implementador sem contexto; a spec fixou o mínimo que faltava.

1. **D5 — de onde vem o `now` de `add_evidence`.** A função não recebia relógio. A assinatura passa a `add_evidence(session, data, *, now: datetime)`, como toda função de repositório que depende de data (§5.7, regras comuns). O relógio do banco não serve: a Fase 0 proíbe (`Clock` é a única fonte) e os testes usam relógio congelado. **Muda um contrato consumido pelas specs 03 e 04** (ver P3).
2. **D5 — onde entram as colunas.** Na migração `0001_initial.py` e nos modelos ORM, como as colunas do ADR-0005: a Fase 0 ainda não foi para a `main` e não há dado a migrar. `evidence_seq_at_decision` fica nulo enquanto o vínculo é `CANDIDATE`.
3. **D1 — ordem de avaliação de `decide_link`:** validação da entrada (D7), travas, guarda do domínio compartilhado (D1), restrição do LLM (D2), guarda do confirmado por IA (D5), autoridade. A guarda de D1 vem antes de tudo o que grava.
4. **D2 — a quem se aplica "mantém `DOMAIN_SHARED`".** A qualquer autor, inclusive `HUMAN`: o motivo descreve o domínio, não a decisão. O limite de 10 itens (D7) vale para a entrada; o motivo mantido é acrescentado depois.
5. **D3 — ordem de `mark_shared` em relação ao domínio.** Para não inverter a ordem de D1 (empresa antes do domínio): lê as empresas com vínculo ao domínio, trava-as em ordem de `id`, só então grava `is_shared`, e relê os vínculos `CONFIRMED` depois de obter a linha do domínio (é a releitura que fecha a sonda p2). Empresa que só aparece na releitura é travada nesse momento, fora da ordem; o risco residual é o Postgres detectar deadlock e abortar uma das transações (nada inconsistente é gravado).
6. **D3 — isolamento.** As travas pressupõem `READ COMMITTED` (padrão do Postgres): quem espera a trava enxerga o que a outra transação confirmou.
7. **D4 — vínculo ou evidência inexistente** em `attach_evidence`: `ValueError`, também sem ecoar. A validação é de tudo antes de inserir qualquer ligação.
8. **D9 — contatos e contagem.** Contatos que apontavam para a evidência redigida (`contacts.evidence_id`) passam a apontar para a existente, para não ficarem sem evidência (o `ON DELETE SET NULL` os tiraria da exportação). A evidência fundida conta em `SuppressionOutcome.evidence_deleted`, não em `evidence_redacted`. "Mesma empresa" inclui `company_id` nulo dos dois lados.
9. **D6 — o que `hide_parameters` cobre.** Os parâmetros que o SQLAlchemy põe no log e na mensagem da exceção. Não cobre o texto que o próprio banco devolve; por isso as validações de D4, D6 e D7 acontecem antes de qualquer comando SQL.

### Pontos em aberto: resolvidos pelo dono (orquestrador, 2026-12-21)

Todas as escolhas do planejador acima (assinatura de `add_evidence` com `now`; colunas na migração `0001`; ordem de travas de `mark_shared`; contatos reapontados em D9) foram **confirmadas**. As resoluções abaixo estão aplicadas nas specs 00, 03, 04 e 08 e no README §9, com a marca `(ADR-0007)`.

| # | Estado | Resolução |
|---|---|---|
| P1 | **Resolvido** | A validação de `reasons` depende do autor (D7 acima). `RULE` e `LLM`: `^[A-Z][A-Z0-9_]{0,39}(:[A-Za-z0-9_.-]{1,253})?$`, no máximo 10. `HUMAN`: até 10 itens de 1 a 500 caracteres, sem caractere de controle. A spec 08 (R22) mantém `manual_review` e `manual_note: <texto>` (só em decisão `HUMAN`); monta a lista sem empilhar notas antigas, corta o texto da nota em 200 caracteres sem controles e fica em 10 itens descartando os mais antigos. A T8 já sanitiza fórmula de planilha no CSV; a spec 08 reforça (R18, R20): a coluna `motivos` é sanitizada **por item** antes da junção, porque agora traz texto livre. Conferido: `manual_review` em minúsculas não aparece como motivo de `RULE` ou `LLM` em nenhuma spec; os motivos em minúsculas das fixtures de R20 da spec 08 (`name_match`, `cnpj_not_found`) são gravados direto no banco pela fixture, não por `decide_link`. |
| P2 | **Resolvido** | O sufixo de um motivo aceita `[A-Za-z0-9_.-]{1,253}` (P10, opção b): `BLOCKLISTED:SOCIAL`, `CORROBORATION:CITY_STATE`, `NAME_SCORE:0.92` e `REDIRECTED_FROM:<fqdn>` continuam válidos como na spec 03 e nos `.feature`; espaço, `=`, `@`, `+`, aspas e controle seguem recusados. |
| P3 | **Resolvido** | Specs 03 (R18, tabela de repositórios) e 04 (seção 4, R33) citam `add_evidence(session, data, *, now)` e `sha256_hex(f"{kind}\x1f{source_url}\x1f{excerpt}")`. |
| P4 | **Resolvido** | Spec 03, R55 (último parágrafo): a guarda é a ligação com `seq` > `evidence_seq_at_decision`; a ordem "grava, anexa, só então decide" continua. |
| P5 | **Resolvido** | O step compartilhado `o vínculo da empresa … foi {status} por {decided_by}` (§9.2 da spec 00) monta o estado por `propose_link` → `decide_link(REVIEW_REQUIRED, RULE)` → `decide_link(status, LLM)`, só quando `decided_by` é `LLM`; para `RULE` e `HUMAN` basta `propose_link` + `decide_link`. Nenhum `.feature` muda. Quem implementa é o implementador (tarefa do plano da Fase 0), em `tests/acceptance/conftest.py`. |
| P6 | **Aceito** | D2 (b) como o dono escreveu: o LLM pode decidir de novo sobre vínculo próprio rebaixado por `mark_shared`, mas nunca `CONFIRMED` (D1). Rejeitar é o lado seguro. Registrado em spec 00 §5.7, passo 4. |
| P7 | **Resolvido** | `add_evidence` recusa também `\x1f` no trecho e na URL: `ValueError("invalid evidence text")`, sem ecoar o valor. |
| P8 | **Resolvido** | Na fusão de D9, a linha reapontada de `company_domain_evidence` herda o `seq` da linha apagada (`INSERT … OVERRIDING SYSTEM VALUE`): a fusão não conta como evidência nova. É a única escrita do projeto que informa `seq`. |
| P9 | **Resolvido** | Spec 00 alinhada: §5.1.9 (`hide_parameters=True`), §6 (R26 por `seq`), §7.5 (cópia de `repositorios.feature` com os cinco cenários, idêntica ao arquivo), §9.2 (step de P5; os sete steps novos ficam locais em `f0/test_repositorios.py`, descritos em §7.5), §10, §11 e "Acréscimos ao README §9"; README §9 ganhou as duas colunas. |
| P10 | **Resolvido (opção b)** | Sufixo alargado para `[A-Za-z0-9_.-]{1,253}`; nenhum `.feature` muda; a spec 03 volta às formas originais dos motivos. |

### Avisos para a T3 (sem mudança de contrato agora)

- **Dois passos (sonda p8).** A regra não pode confirmar um vínculo `CONFIRMED` por `LLM` para, depois, rebaixar a própria decisão: o primeiro passo troca `decided_by` para `RULE` e a guarda deixa de valer. A spec 03 (R55, linha "`CONFIRMED` … grava") deve tratar a sequência como um rebaixamento só, sujeito à mesma exigência de evidência nova.
- **Compartilhamento em massa por busca envenenada.** `count_linked_roots` conta vínculo `CANDIDATE`; resultados de busca fabricados podem ligar muitas raízes a um domínio legítimo e provocar `mark_shared` (que nunca é desfeito) em massa. A spec 03 (R27) deve contar só vínculos com evidência ligada.

### Cenários e steps novos
Cinco cenários em `tests/acceptance/f0/repositorios.feature`, com `# novo 2026-12-21 ADR-0007` (D1, D2, D4, D5, D9); aguardam aprovação do dono. D3, D6, D7, D8 e D10, e as corridas de D1, são cobertos por testes `[db]` (spec 00 §8). Steps que ainda não existem:

- `os motivos do vínculo da empresa "{nome}" com "{fqdn}" incluem "{motivo}"` (Então)
- `uma evidência do domínio "{outro}" é anexada ao vínculo da empresa "{nome}" com "{fqdn}"` (Quando; guarda se houve `ValueError`)
- `a anexação é recusada` (Então)
- `o número de evidências ligadas ao vínculo da empresa "{nome}" com "{fqdn}" é {n:d}` (Então)
- `a evidência de trecho "{trecho}" do contato "{valor}" está ligada ao vínculo da empresa "{nome}" com "{fqdn}"` (Dado; `add_evidence` com `company_id` nulo, `source_url` fixa `https://{fqdn}/contato` e o mesmo `kind` nas duas chamadas; `upsert_contact` de origem `SITE` com essa evidência; `attach_evidence`)
- `o número de evidências do domínio "{fqdn}" é {n:d}` (Então)
- `nenhuma evidência do domínio "{fqdn}" contém "{valor}"` (Então)

## Alternativas consideradas
| Alternativa | Por que não |
|---|---|
| Isolamento `SERIALIZABLE` nas transações de vínculo em vez de travas explícitas | Troca erro silencioso por falha de serialização em todo chamador; cada trilha teria de repetir a transação, e o padrão único de transação da Fase 0 (§5.1.9) não prevê repetição |
| Trava consultiva (`pg_advisory_xact_lock`) por empresa | Mecanismo novo, invisível no esquema; a trava de linha em `companies` dá a mesma serialização com o que já existe |
| Manter "evidência nova" por relógio e exigir `now` monotônico de quem chama | As três sondas p6 mostram que o erro vem de relógios de processos diferentes e de leituras fora de ordem; nenhuma disciplina de chamada resolve |
| Gravar em `company_domain_evidence` uma data do banco (`DEFAULT now()`) | A Fase 0 proíbe `server_default` de data (§5.6) e o teste com relógio congelado deixaria de ser determinístico; a sequência não depende de relógio nenhum |
| Contar como nova a evidência anexada durante a chamada ao LLM (comparar com o `seq` lido antes da chamada) | Obrigaria o matcher a carregar o `seq` do início da leitura até a gravação: mudança no contrato `CompanyMatcher`. Fica como limitação aceita, resolvida por revisão humana |
| Deixar o LLM confirmar domínio compartilhado quando a evidência for forte | README §6: domínio compartilhado nunca confirma automaticamente; o texto do site compartilhado é justamente o que o atacante controla |
| D7: só limitar o tamanho de `reasons`, sem padrão | Texto livre curto ainda carrega e-mail, telefone e fórmula de planilha para a exportação da revisão (spec 08, coluna `motivos`) |
| D9: deixar a redação falhar no índice único | A supressão é pedido do titular: não pode falhar porque dois trechos ficaram iguais depois de redigidos |
| D10: a última data de término vale | Job pausado que terminou o trabalho gratuito e foi cancelado dias depois teria a duração inflada nas métricas do piloto (spec 09) |

## Consequências
- **Fica mais fácil:** R34 passa a valer também sob concorrência, não só ao fim de cada transação isolada; "domínio compartilhado nunca confirma automaticamente" deixa de depender de quem chama; a guarda de evidência nova vira uma comparação de inteiros, testável sem avançar relógio; exceções dos repositórios de vínculo e de evidência não carregam trecho de página.
- **Fica mais difícil:** toda decisão de vínculo serializa por empresa (uma transação por vez por empresa; aceitável porque as transações são curtas e sem rede, §5.1.9); `mark_shared` trava todas as empresas ligadas ao domínio; o matcher da T3 só grava sobre vínculo que a regra já pôs em revisão, então a T3 precisa garantir essa ordem; `add_evidence` ganha um parâmetro e os motivos passam a ter formato fechado, o que mexe nas specs 03, 04 e 08 (P1 a P4).
- **Risco residual:** deadlock detectado pelo Postgres em `mark_shared` concorrente com `decide_link` de empresa que só aparece na releitura (aborta uma transação, não corrompe); a limitação de D5; os dois avisos para a T3.
- **Quando reavaliar:** se a fila de revisão humana do piloto mostrar muitos vínculos presos pela limitação de D5; se o piloto registrar deadlocks em `mark_shared`; quando a spec 03 fechar os dois avisos.
