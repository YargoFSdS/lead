# Subagentes e roteamento de modelos

## Política de modelos

| Trabalho | Modelo | Por quê |
|---|---|---|
| Planejar, escrever spec, escrever cenários BDD, replanejar após falha | **fable** | Erro de plano se multiplica em todas as tarefas seguintes |
| Revisão de segurança (T3 matcher, T4, T6 provedores, T8) e auditoria de specs | **fable** | Achar o que ninguém pensou |
| Revisão de código e aderência à spec | sonnet | Bom custo-benefício para leitura crítica de diff |
| Implementar tarefa do plano (TDD), escrever steps, fixtures | **haiku** | Tarefa já decidida; o trabalho é executar |
| Consertar lint/tipo/teste | **haiku** | Diff mínimo, feedback imediato do comando |
| Fase 0, claim/orçamento da T7, fetcher SSRF da T4, portão do matcher | sonnet | Exceção: implementação onde o erro é caro |

Regra de bolso: **fable decide, haiku executa, sonnet confere.** Se um haiku precisa decidir algo que a spec não diz, a tarefa estava mal planejada: devolva ao `planejador`.

## Os agentes (`.claude/agents/`)

| Agente | Modelo | Ferramentas | Escreve em |
|---|---|---|---|
| `planejador` | fable | leitura, Write | `docs/planos/`, `tests/acceptance/<tn>/*.feature` (antes do portão) |
| `implementador` | haiku | todas | caminhos próprios da trilha + `tests/unit/<tn>/`, `tests/acceptance/<tn>/test_*.py`, `tests/fixtures/<tn>/` |
| `corretor` | haiku | todas | mesmos caminhos do implementador |
| `revisor` | sonnet | leitura, Bash | nada (devolve relatório) |
| `revisor-seguranca` | fable | leitura, Bash | nada (devolve relatório) |
| `auditor-specs` | fable | leitura, Write | `docs/auditoria/` |

## Briefs

Um subagente só sabe o que está no prompt e nos arquivos que ele lê. Todo brief tem: **objetivo**, **arquivos a ler**, **caminhos permitidos**, **critério de pronto**, **formato da resposta**.

### Planejar uma trilha

```text
Você é o planejador da trilha {T}. Leia CLAUDE.md, README.md §2 §4 §5,
docs/specs/00-fase0-contratos.md e docs/specs/{spec}. Produza docs/planos/{tn}.md
no modelo docs/templates/plano-de-trilha.md: tarefas de até 1 h, cada uma com
regras cobertas (R#), cenários BDD, testes unitários, arquivos tocados e modelo
recomendado (haiku por padrão; sonnet se concorrência/segurança). Não escreva código.
Responda com o número de tarefas, a ordem e as dúvidas para o dono.
```

### Implementar uma tarefa

```text
Você é o implementador. Tarefa {ID} de docs/planos/{tn}.md. Leia CLAUDE.md,
docs/processo/02-bdd-e-tdd.md, a tarefa e as seções da spec que ela cita.
Siga TDD: teste vermelho, código mínimo, verde, refatorar. Só edite os caminhos
listados na tarefa. Não edite .feature nem arquivos congelados. Termine com
`make lint type test` verde e um commit. Responda em até 10 linhas: o que fez,
testes adicionados, decisões, dúvidas. Se ficar bloqueado, pare e explique.
```

### Revisar

```text
Você é o revisor. Revise `git diff main...{branch}` contra docs/specs/{spec} e
docs/processo/04-revisao-de-codigo.md. Rode `make lint type test`. Para cada achado:
severidade, arquivo:linha, regra violada, cenário de falha concreto, correção sugerida.
Não altere arquivos. Termine com APROVADO ou MUDANÇAS NECESSÁRIAS.
```

## Paralelismo

- Agentes independentes saem na mesma mensagem (em paralelo).
- Trilhas diferentes rodam em worktrees diferentes (`docs/processo/07-git-e-worktrees.md`); duas tarefas da **mesma** trilha rodam em sequência, salvo se o plano marcar arquivos disjuntos.
- Revisor nunca é o mesmo agente que escreveu o código. Para trilhas sensíveis, `revisor` e `revisor-seguranca` rodam em paralelo.
- Prefira 1 agente com tarefa bem descrita a 5 agentes com tarefas vagas: cada passagem de contexto perde detalhe.

## Antipadrões

- Pedir ao haiku "implemente a trilha T3 inteira".
- Deixar o implementador editar o `.feature` para o teste passar.
- Aceitar "testes passando" sem a saída do comando no relatório.
- Agente revisor recebendo a conclusão do implementador ("confirme que está certo") em vez do diff e da spec.
- Mais de 3 tentativas do `corretor` no mesmo erro: pare e replaneje.
