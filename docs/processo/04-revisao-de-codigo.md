# Revisão de código

Toda tarefa grande e toda trilha passam por revisão de um agente que não escreveu o código. Trilhas sensíveis (T3 matcher, T4, T6 provedores, T8) passam também pelo `revisor-seguranca`.

## Severidades

| Nível | Definição | Bloqueia merge |
|---|---|---|
| CRÍTICO | Vaza dado pessoal, gasta dinheiro sem orçamento, confirma vínculo errado automaticamente, SSRF, perda de dados | Sim |
| ALTO | Viola regra numerada da spec, quebra idempotência, teste que não testa o que diz, chamada de rede em teste | Sim |
| MÉDIO | Tipagem fraca (`Any`), duplicação, erro engolido, log sem contexto, caso de borda sem teste | Corrigir na trilha se barato |
| BAIXO | Nome, estilo não pego pelo ruff, comentário | Não |

Cada achado tem: severidade, `arquivo:linha`, regra ou item do checklist, **cenário de falha concreto** (entrada → resultado errado) e correção sugerida. Achado sem cenário de falha é rebaixado para BAIXO.

## Checklist geral

**Aderência**
- [ ] Cada regra `R#` da spec tem teste que a cita no nome ou na tag.
- [ ] Nenhum arquivo fora dos caminhos próprios; nenhum arquivo congelado alterado.
- [ ] Nenhuma dependência, tabela, endpoint ou serviço fora da spec.
- [ ] `.feature` aprovados inalterados.

**Testes**
- [ ] Testes escritos antes (histórico de commits mostra `test:` antes ou junto de `feat:`).
- [ ] Testes falham se a regra for removida (mutação mental: apague a linha-chave; algum teste quebra?).
- [ ] Sem rede, sem `sleep`, sem relógio real, sem dado real.
- [ ] Casos de borda e de falha da spec §8 presentes.

**Código**
- [ ] `mypy --strict` sem `type: ignore` sem justificativa.
- [ ] Regra de negócio em função pura; I/O nas bordas.
- [ ] Handlers idempotentes: rodar duas vezes produz o mesmo estado e nenhuma chamada paga a mais.
- [ ] Erros com `error_code`, distinção retentável × definitivo.
- [ ] Transações curtas; nada de I/O de rede dentro de transação aberta.

## Checklist de segurança e privacidade

- [ ] Nenhum e-mail, telefone, CPF, trecho de página ou payload de provedor em log sem `mask()`.
- [ ] Payload da busca não persistido; HTML não persistido.
- [ ] Todo contato gravado com `origin` (`IMPORT`, `SITE`, `REGISTRY`) e, quando couber, `looks_personal` e `deobfuscated` (ADR-0005). Quadro societário nunca lido.
- [ ] Nenhum endereço gerado por adivinhação: todo contato tem fonte.
- [ ] Supressão checada nos quatro pontos (importação, crawl, verificação paga, exportação).
- [ ] Fetcher: bloqueio de IPs privados/reservados (v4 e v6), revalidação a cada redirect, IP fixado, limites de tamanho/tempo/MIME.
- [ ] Texto de site tratado como dado; resposta do LLM validada (schema estrito, IDs de evidência existentes, portão determinístico).
- [ ] CSV exportado sanitizado contra formula injection.
- [ ] Chave de API comparada em tempo constante; segredos só via Settings.

## Checklist de custo

- [ ] Toda chamada paga passa por `BudgetGate.reserve` antes e `reconcile` depois.
- [ ] Nenhum preço no código; tarifas de `config/tariffs.toml`.
- [ ] Cache/validade respeitados (`DOMAIN_TTL_DAYS`, `EMAIL_CHECK_TTL_DAYS`, `SEARCH_RETRY_DAYS`).
- [ ] Verificação uma vez por valor; crawl uma vez por domínio; catch-all conhecido não reverifica.
- [ ] `ALLOW_PAID_PROVIDERS=false` impede qualquer adaptador real.

## Como o implementador responde à revisão

1. Para cada CRÍTICO/ALTO: escrever primeiro um teste que reproduz o achado (vermelho), depois corrigir.
2. Achado que contradiz a spec: não corrigir; levar ao dono.
3. Achado discordado: responder com evidência (teste, trecho da spec), não com "ok".
4. Pedir nova revisão só dos achados, não da trilha inteira.
