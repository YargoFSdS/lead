# Modelo de spec de trilha

Toda spec em `docs/specs/` segue estas seções, nesta ordem. Uma spec é escrita para o agente que vai implementar a trilha (modelo barato, sem contexto além do README, da spec 00 e desta spec): ela precisa ser **executável sem interpretação**. Onde houver escolha, a spec escolhe.

```markdown
# <NN> — <Nome da trilha> (<Tn>)

> Dono: <trilha>. Lê: README §2, §4, §5 e a seção indicada abaixo; `00-fase0-contratos.md`.
> Status: rascunho | aprovada | congelada

## 1. Objetivo
Uma frase. O que a trilha entrega e para qual etapa (`Step`) do pipeline.

## 2. Escopo
**Dentro:** lista.
**Fora:** lista (o que um agente poderia ser tentado a fazer e não deve).

## 3. Caminhos próprios
Diretórios e arquivos que a trilha cria ou edita. Nada fora daqui.

## 4. Contratos consumidos
Tipos, protocolos, repositórios e configurações da Fase 0 que a trilha usa, com o caminho de importação exato
(ex.: `from app.domain.enums import DomainLinkStatus`).

## 5. Contratos expostos
Funções, classes e `StepHandler` que outras trilhas ou o worker chamam. Assinaturas completas, tipadas.

## 6. Regras de negócio
Numeradas (R1, R2, …). Cada regra é verificável e citada por pelo menos um cenário BDD ou teste.
Tabelas de decisão quando houver combinação de condições.

## 7. Cenários de aceite (BDD)
Arquivo(s) `tests/acceptance/<tn>/<assunto>.feature` em Gherkin português (`# language: pt`),
reproduzidos aqui por inteiro. Cada cenário tem tag da regra (`@R3`) e da trilha (`@t3`).

## 8. Testes unitários obrigatórios (TDD)
Lista de casos por módulo: entrada → saída esperada. Inclui casos de borda e de falha.
Arquivos em `tests/unit/<tn>/`.

## 9. Fixtures
Arquivos em `tests/fixtures/<tn>/` (HTML, CSV, JSON de provedor) que a trilha cria. Todos fictícios
(domínios `.example`, CNPJs de teste válidos gerados, nunca dados reais).

## 10. Erros, limites e observabilidade
Códigos de erro (`error_code`), o que é retentável, contadores que a trilha incrementa, o que é logado
e o que **nunca** é logado.

## 11. Segurança e privacidade
Riscos específicos da trilha e como os testes os cobrem.

## 12. Pedidos à Fase 0
Qualquer tipo, coluna, configuração ou fixture compartilhada que a trilha precisa e a spec 00 ainda não
tem. Vazio quando a spec 00 já cobre tudo.

## 13. Critério de pronto
`make lint type test` verde, sem rede; todos os cenários da seção 7 e casos da seção 8 passando;
itens específicos da trilha.

## 14. Fora de escopo e decisões adiadas
O que o piloto (Fase 2) decide.
```
