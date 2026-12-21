---
name: ciclo-trilha
description: Executa o ciclo completo de uma trilha do Lead Intelligence BR (planejar com fable, implementar com haiku em TDD, revisar, aprimorar) usando os subagentes do projeto. Use quando o usuário pedir para implementar, continuar ou revisar uma trilha (T1..T8) ou a Fase 0, ex. "/ciclo-trilha T3".
---

# Ciclo de uma trilha

Argumento: a trilha (`F0`, `T1`…`T8`). Você é o orquestrador: não escreve código de produção; delega e confere.

Leia antes: `CLAUDE.md`, `docs/processo/01-fluxo-de-desenvolvimento.md`, `docs/processo/03-subagentes-e-modelos.md`.

## 0. Pré-condições
- A spec da trilha existe e está com `Status: aprovada`. Se não: pare e peça ao dono.
- Para T1..T8: a Fase 0 está na `main` e `make lint type test` está verde.
- Existe um worktree/ramo para a trilha (`docs/processo/07-git-e-worktrees.md`). Se não houver git, avise e siga no diretório atual.

## 1. Planejar (fable)
Se `docs/planos/<tn>.md` não existe ou está desatualizado, chame `Agent(subagent_type="planejador")` com o brief "Planejar uma trilha" de `03-subagentes-e-modelos.md`.
Mostre ao dono: número de tarefas, ordem e dúvidas. **Portão:** espere o "ok" do dono no plano e nos cenários novos.

## 2. Implementar (haiku), tarefa por tarefa
Para cada tarefa não marcada, na ordem:
- Chame `Agent(subagent_type="implementador", model=<modelo da tarefa>)` com o brief "Implementar uma tarefa". Tarefas marcadas como paralelas com arquivos disjuntos podem sair na mesma mensagem.
- Confira você mesmo: rode `make lint type test`. Não aceite "passou" sem saída.
- Falhou → `Agent(subagent_type="corretor")`. Três falhas seguidas na mesma tarefa → suba o modelo para sonnet uma vez; se ainda falhar, volte ao `planejador` para replanejar a tarefa.
- A cada 3–4 tarefas ou ao fim de uma tarefa sensível, rode uma revisão parcial (passo 3) só do intervalo de commits.

## 3. Revisar
- Sempre: `Agent(subagent_type="revisor")` sobre `git diff main...HEAD`.
- Trilhas sensíveis (T3, T4, T6, T8, F0): `Agent(subagent_type="revisor-seguranca")` **em paralelo** na mesma mensagem.
- Não passe ao revisor a sua opinião nem o resumo do implementador: só a spec e o diff.

## 4. Aprimorar
- Agrupe os achados CRÍTICO e ALTO em tarefas; para cada uma, `implementador` escreve primeiro o teste que reproduz o achado, depois corrige.
- Achado que contradiz a spec → leve ao dono, não corrija.
- Revisão de novo só dos achados. Repita até zero CRÍTICO/ALTO.

## 5. Entregar
- `implementador` (haiku) escreve `docs/entregas/<tn>.md` no modelo `docs/templates/relatorio-entrega.md` e atualiza `docs/processo/matriz-rastreabilidade.md`.
- Rode `make lint type test` e `make cov` uma última vez e mostre o resumo ao dono.
- **Portão:** o dono faz o merge.

## Ao reportar ao dono
Curto: tarefas feitas/total, estado do build (com números), achados de revisão por severidade, decisões que precisam dele.
