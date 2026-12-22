# Fluxo de desenvolvimento

Como uma ideia vira código pronto neste projeto. Vale para a Fase 0, para cada trilha da Fase 1 e para correções da Fase 2.

## Visão geral

```mermaid
flowchart LR
    S[Spec aprovada] --> P[1. Planejar<br/>planejador · fable]
    P --> G1{Portão do dono:<br/>cenários e plano}
    G1 -->|ok| R[2. Vermelho<br/>implementador · haiku]
    R --> V[3. Verde<br/>implementador · haiku]
    V --> Q{make lint type test}
    Q -->|falha| C[corretor · haiku]
    C --> Q
    Q -->|verde| RV[4. Revisar<br/>revisor · sonnet<br/>revisor-seguranca · fable]
    RV -->|achados| A[5. Aprimorar<br/>implementador · haiku]
    A --> Q
    RV -->|aprovado| G2{Portão do dono:<br/>merge}
    G2 --> M[main]
```

| Passo | Quem | Modelo | Entrada | Saída | Portão |
|---|---|---|---|---|---|
| 0. Spec | `planejador` ou dono | fable | README | `docs/specs/NN-*.md` + `.feature` | `auditor-specs` sem bloqueios; dono aprova |
| 1. Planejar | `planejador` | fable | spec da trilha | `docs/planos/<tn>.md`: tarefas de ≤ 1 h, ordem, arquivos, testes por tarefa | Dono lê o plano (5 min) |
| 2. Vermelho | `implementador` | haiku | 1 tarefa do plano | Steps BDD + testes unitários falhando pelo motivo certo | Teste falha com `AssertionError`/`NotImplementedError` |
| 3. Verde | `implementador` | haiku | mesma tarefa | Código mínimo, testes verdes, commit | `make lint type test` verde |
| 3b. Consertar | `corretor` | haiku | saída do comando que falhou | Diff mínimo | Verde de novo; 3 tentativas, depois escala para `planejador` |
| 4. Revisar | `revisor` (+ `revisor-seguranca` nas trilhas sensíveis) | sonnet / fable | diff da trilha + spec | Achados classificados CRÍTICO / ALTO / MÉDIO / BAIXO | Zero CRÍTICO e ALTO |
| 5. Aprimorar | `implementador` | haiku | achados | Correções com teste que reproduz o achado | Volta ao passo 4 só para os achados |
| 6. Entregar | `implementador` | haiku | — | `docs/entregas/<tn>.md` (modelo em `docs/templates/relatorio-entrega.md`) | Dono faz merge |

**Escalada de modelo.** Haiku é o padrão para implementar. Uma tarefa sobe para sonnet quando: falhou 2 vezes no mesmo teste, envolve concorrência (T7: claim, orçamento) ou segurança (T4: SSRF; T3: portão do matcher). Sobe para fable só para replanejar, nunca para digitar código.

## Fases

### Fase 0 — contratos (sequencial, 1 agente)

1. `auditor-specs` revisa `00-fase0-contratos.md` contra as outras specs e consolida os "Pedidos à Fase 0" de todas elas.
2. Dono aprova a spec 00 (é o único ponto em que um erro se multiplica por oito).
3. `implementador` (sonnet, não haiku: aqui o custo de erro é alto) executa a spec 00 em tarefas, com revisão humana linha a linha.
4. Resultado: esqueleto, contratos, migração, repositórios, fakes, stubs, steps compartilhados, `make lint type test` verde.
5. Em paralelo: dono rotula a amostra (`tests/golden/domains.csv`).

### Fase 1 — oito trilhas em paralelo

- Uma trilha = um worktree = um `planejador` + N `implementador` em sequência.
- T4 (marco 1: fetcher seguro) e T6 (marco 1: resolvedor DNS) entregam primeiro; T3 usa os fakes até lá.
- Paralelismo recomendado: até 4 trilhas ativas por vez para caber no tempo de revisão do dono. Ordem (ADR-0008): **primeiro** T1 (entrada = lista exportada pelo RadarLead) e, logo depois, T2 reduzida (registro a partir da lista) → **onda A** T4, T6, T7 (pode começar junto com a T1) → **onda B** T3, T5, T8.
- Mudança em arquivo congelado: o agente para, preenche `docs/templates/pedido-mudanca-congelado.md`, o dono aplica na `main` e as trilhas fazem rebase.

### Fase 2 — integração e piloto

Spec `09-fase2-integracao-piloto.md`. Integração no Postgres real, provedores reais atrás de `ALLOW_PAID_PROVIDERS`, piloto de 100 e depois 1.000 empresas, relatório e decisões do README §16.

## Ciclo de uma tarefa (o que o implementador faz)

```text
1. Ler: CLAUDE.md, spec da trilha (seções citadas na tarefa), plano da trilha.
2. Escrever/ativar os steps do cenário BDD da tarefa → rodar → vermelho.
3. Escrever testes unitários da regra → rodar → vermelho.
4. Implementar o mínimo → rodar → verde.
5. Refatorar → make lint type test → verde.
6. Commit: "feat(t3): confirma vínculo por CNPJ exato (R1)".
7. Marcar a tarefa no plano como feita; anotar decisões e dúvidas.
```

## Como rodar com Claude Code

- Uma trilha inteira: skill `ciclo-trilha` (`/ciclo-trilha T3`), que orquestra planejar → implementar → revisar → aprimorar com os agentes deste repositório.
- Uma tarefa avulsa: `Agent(subagent_type="implementador", prompt="Tarefa T3-07 de docs/planos/t3.md")`.
- Revisão: `Agent(subagent_type="revisor", prompt="Revise o diff de main...t3 contra docs/specs/03-dominio.md")`.
- Briefs prontos para cada papel: `docs/processo/03-subagentes-e-modelos.md`.

## Ritmo e velocidade

- Tarefas pequenas (≤ 1 h de agente, ≤ 300 linhas de diff) fecham rápido e revisam barato.
- Revisão no fim de cada tarefa grande, não só no fim da trilha: achado cedo custa haiku; achado tarde custa replanejamento.
- O dono só entra em três portões: spec, plano e merge. Todo o resto roda sem esperar.
