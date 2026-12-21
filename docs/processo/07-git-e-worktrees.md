# Git e worktrees

## Ramos

- `main`: sempre verde. Só o dono faz merge.
- `fase0`: esqueleto e contratos. Merge na `main` antes de qualquer trilha começar.
- `t1-ingestao`, `t2-receita`, … `t8-api`: um ramo por trilha, criado a partir da `main` depois da Fase 0.
- `fix/<assunto>`: correções da Fase 2.

## Worktrees

```bash
git init && git add -A && git commit -m "docs: especificação v2 e processo"   # uma vez
git worktree add ../leed-t4 -b t4-crawler      # um diretório por trilha
git worktree add ../leed-t6 -b t6-validacao
git worktree list
git worktree remove ../leed-t4                 # depois do merge
```

Cada agente de trilha roda com o diretório de trabalho no worktree da trilha. No Claude Code, o `Agent` aceita `isolation: "worktree"` para criar um worktree temporário automaticamente.

## Mudança em arquivo congelado

1. O agente da trilha para e preenche `docs/templates/pedido-mudanca-congelado.md` em `docs/pedidos/`.
2. O dono aplica na `main` (ou rejeita) e avisa.
3. Cada trilha ativa faz `git rebase main` e roda `make test`.

## Merge de trilha

```bash
git switch t3-dominio && git rebase main && make lint type test
git switch main && git merge --no-ff t3-dominio
make lint type test
```

Merge na ordem em que as trilhas ficam prontas. Conflito fora dos caminhos próprios indica violação de posse: investigar antes de resolver.

## Segredos

`.env` nunca entra no git. `tests/golden/` também não (dados reais). Ambos no `.gitignore` desde o primeiro commit.
