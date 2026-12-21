# CLAUDE.md — Lead Intelligence BR

Instruções para qualquer agente (Claude Code, subagentes) que trabalhe neste repositório.

## Fontes da verdade, em ordem

1. `README.md` — produto, arquitetura, decisões congeladas (§4), regras para subagentes (§18).
2. `docs/specs/NN-*.md` — spec da trilha. Em conflito com o README, vale o README: pare e avise.
3. `tests/acceptance/**/*.feature` — cenários aprovados. São contrato: não edite para fazer um teste passar.
4. `docs/processo/` — como trabalhamos (fluxo, BDD/TDD, subagentes, revisão, padrões, pronto).

## Regras que não se negociam

- **Testes primeiro.** Cenário BDD e teste unitário vermelhos antes de qualquer código de produção.
- **Sem rede, sem chave, sem custo nos testes.** Provedores pagos só como fakes.
- **Só os seus caminhos.** Cada trilha edita apenas os diretórios da sua spec. Arquivos congelados (`app/domain/`, `app/core/`, `app/repositories/`, `migrations/`, `app/wiring.py`, `app/cli.py`, `config/`) só mudam por pedido ao dono — use `docs/templates/pedido-mudanca-congelado.md`.
- **Nada fora da spec:** nenhuma dependência, tabela, serviço ou endpoint novo.
- **Não invente APIs de terceiros.** Valide na documentação oficial (Context7 ou site do provedor) e registre em `docs/provider-contracts.md`.
- **Privacidade:** nunca logar e-mail, telefone, CPF ou trecho de página com dado pessoal; use `mask()` de `app/core`.
- **Pronto** = `make lint type test` verde + cenários e casos da spec cobertos + revisão aprovada (`docs/processo/06-definicao-de-pronto.md`).

## Comandos

```bash
make install      # dependências (uv)
make lint         # ruff check + ruff format --check
make type         # mypy --strict em app/
make test         # pytest unit + acceptance, sem rede
make test-unit    # só tests/unit
make test-bdd     # só tests/acceptance
make cov          # cobertura por trilha
```

## Subagentes deste projeto (`.claude/agents/`)

| Agente | Modelo | Papel |
|---|---|---|
| `planejador` | fable | Lê spec, quebra em tarefas, escreve cenários BDD e plano |
| `implementador` | haiku | Ciclo TDD numa tarefa pequena e bem definida |
| `corretor` | haiku | Conserta lint, tipo e teste quebrado com diff mínimo |
| `revisor` | sonnet | Revisão de código e aderência à spec |
| `revisor-seguranca` | fable | Revisão de trilhas sensíveis (T3 matcher, T4, T6 provedores, T8) |
| `auditor-specs` | fable | Consistência entre README, specs, contratos e features |

Fluxo completo: `docs/processo/01-fluxo-de-desenvolvimento.md`. Para rodar o ciclo de uma trilha: skill `ciclo-trilha`.

## Estilo

Python 3.12, tipado (`mypy --strict`), async onde há I/O, funções puras para regra de negócio, nomes de código em inglês e documentação em português. Detalhes em `docs/processo/05-padroes-de-codigo.md`.
