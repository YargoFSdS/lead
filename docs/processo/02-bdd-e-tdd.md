# BDD e TDD

Duas camadas de teste, escritas **antes** do código:

| Camada | Pergunta | Ferramenta | Onde | Quem escreve |
|---|---|---|---|---|
| Aceite (BDD) | A trilha faz o que o produto promete? | pytest-bdd + Gherkin em português | `tests/acceptance/<tn>/` | Planejador (cenários) e implementador (steps) |
| Unidade (TDD) | Esta função se comporta como a regra diz? | pytest + respx | `tests/unit/<tn>/` | Implementador, teste antes do código |
| Integração | As trilhas funcionam juntas no Postgres real? | pytest + Postgres do Compose | `tests/integration/` | Fase 2 |
| Avaliação | O resultado está certo nos dados reais? | `app.cli eval-domains` | `tests/golden/` (fora do git) | Dono, no piloto |

## 1. BDD: cenários em Gherkin

### Formato

```gherkin
# language: pt
@t3
Funcionalidade: Confirmação do vínculo entre empresa e domínio
  Para não atribuir contatos à empresa errada
  Como operador do lote
  Quero que um domínio só seja confirmado com evidência independente da origem

  Contexto:
    Dado a empresa "Exemplo Ltda" com CNPJ "11.222.333/0001-81" ativa no cadastro

  @R4
  Cenário: candidato por heurística com nome compatível e sem CNPJ vai para revisão
    Dado o candidato "exemplo.example" de origem HEURISTIC
    E a página do candidato contém o nome "Exemplo" e nenhum CNPJ
    Quando a etapa DOMAIN_FREE roda para a empresa
    Então o vínculo fica REVIEW_REQUIRED
    E nenhuma chamada paga foi registrada

  @R2 @seguranca
  Esquema do Cenário: agregador nunca confirma
    Dado o candidato "<dominio>" marcado como blocklist
    E a página do candidato contém o CNPJ exato da empresa
    Quando a etapa DOMAIN_FREE roda para a empresa
    Então o vínculo não fica CONFIRMED

    Exemplos:
      | dominio              |
      | cnpj-agregador.example |
      | rede-social.example  |
```

### Regras

1. `# language: pt` na primeira linha (pytest-bdd 8+). Palavras-chave: `Funcionalidade`, `Contexto`, `Cenário`, `Esquema do Cenário`, `Exemplos`, `Dado`, `Quando`, `Então`, `E`, `Mas`.
2. Um arquivo `.feature` por assunto, não por classe. Nome em português, sem acento no nome do arquivo (`confirmacao_vinculo.feature`).
3. Tags obrigatórias: trilha (`@t1`…`@t8`) e regra da spec (`@R1`…). Tags opcionais: `@seguranca`, `@privacidade`, `@custo`, `@lento` (várias conexões com commit real, ex.: concorrência da fila; usa a fixture `db_committed`), `@pendente` (cenário escrito, implementação em outra trilha).
4. Cenários descrevem **comportamento observável** (estado no banco, chamada de provedor fake, linha exportada, contador), nunca detalhes internos (nome de função, SQL).
5. `Quando` tem um único gatilho. `Então` verifica resultado e, quando a regra envolve custo ou privacidade, também o que **não** aconteceu ("nenhuma chamada paga", "o valor não aparece no log").
6. Dados sempre fictícios: domínios `.example`, CNPJs válidos gerados por `tests/fixtures/cnpj.py`, nomes genéricos.
7. Todo critério de aceitação do README §17 tem ao menos um cenário em alguma trilha. A rastreabilidade fica em `docs/processo/matriz-rastreabilidade.md`.
8. Cenário vira contrato: depois de aprovado pelo dono, o implementador **não edita** o `.feature`. Se discordar, para e reporta.

### Steps

- Arquivo `tests/acceptance/<tn>/test_<assunto>.py` com `scenarios("<tn>/<assunto>.feature")` (o caminho é relativo a `bdd_features_base_dir = tests/acceptance`, configurado na Fase 0).
- **Steps são síncronos.** O pytest-bdd não executa `async def` em steps. Para chamar código assíncrono, use a fixture `run` da Fase 0 (`asyncio.Runner` de sessão): `run(handler.handle(ctx))`.
- Steps reutilizáveis de várias trilhas (criar empresa, carregar registro, conferir `provider_usage`) ficam em `tests/acceptance/conftest.py`, criado na Fase 0. Trilhas só adicionam steps no seu diretório.
- Banco nos testes: **testes unitários** não tocam banco (usam fakes e funções puras). **Testes de aceite** rodam contra o Postgres do Compose (`TEST_DATABASE_URL`), cada teste dentro de uma transação desfeita ao final (fixture `db_session` da Fase 0). Nada de SQLite: `FOR UPDATE SKIP LOCKED`, índices parciais e `CHECK` precisam do Postgres real.
- Provedores nos testes de aceite: sempre os fakes de `app/providers/fakes.py`, que registram as chamadas para o `Então` conferir.

## 2. TDD: ciclo vermelho → verde → refatorar

1. **Vermelho.** Escreva o teste da próxima regra. Rode e veja falhar pelo motivo certo (`AssertionError` ou `NotImplementedError` do stub, não `ImportError`).
2. **Verde.** Escreva o mínimo de código para passar. Nada de generalização antecipada.
3. **Refatorar.** Com tudo verde, limpe nomes, duplicação e tipos. Rode de novo.
4. Commit pequeno a cada ciclo verde: `test: …` e `feat: …` podem ir juntos.

Ordem dentro de uma trilha: cenários BDD (vermelhos, todos) → testes unitários de cada regra → implementação regra a regra → cenários ficam verdes no fim.

### Padrões de teste

- **Sem rede.** `pytest-socket` (ou o mecanismo da spec 00) bloqueia sockets; HTTP é simulado com `respx`; DNS com `FakeDnsResolver`.
- **Sem chave, sem custo.** Provedores pagos só existem como fakes nos testes. Adaptadores reais são testados contra fixtures JSON gravadas a partir da documentação oficial.
- **Determinístico.** Relógio injetado (`Clock`), aleatoriedade com semente, nenhum `sleep` real (retry usa relógio fake).
- **Nomes que dizem a regra:** `test_heuristic_candidate_with_name_only_goes_to_review`.
- **Arrange / Act / Assert** visíveis; um comportamento por teste; `pytest.mark.parametrize` para tabelas de decisão.
- **Testes de propriedade** (hypothesis) para normalizadores: CNPJ, domínio, telefone, e-mail. Opcional, recomendado.
- **Cobertura:** 85% de linhas por trilha, 100% das regras numeradas da spec citadas em algum teste. Cobertura alta sem regra coberta não conta.
- **Casos maliciosos** são testes de primeira classe: HTML com prompt injection, CSV com fórmula, redirecionamento para IP privado, resposta de LLM com ID de evidência inventado.

## 3. Avaliação (IA e heurísticas)

Regra e matcher são avaliados contra a amostra rotulada, não só contra testes:

- `app.cli eval-domains --golden tests/golden/domains.csv` imprime precisão dos confirmados automaticamente, cobertura, fração em revisão e custo.
- Mudança de limiar, de prompt do matcher ou de regra de confirmação só entra com o relatório antes/depois anexado ao PR.
- Meta do MVP: precisão ≥ 95% entre os confirmados automaticamente.
- Fixtures de LLM: respostas gravadas em `tests/fixtures/t3/llm/`, incluindo respostas inválidas (JSON quebrado, campo extra, ID de evidência inexistente, `CONFIRMED` sem corroboração).
