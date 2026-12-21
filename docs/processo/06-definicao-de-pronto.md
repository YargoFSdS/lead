# Definição de preparado e de pronto

## Preparado (antes de implementar)

Uma **spec** está preparada quando:
- [ ] Segue `docs/specs/_modelo-spec.md` em todas as seções.
- [ ] Regras numeradas, verificáveis, sem "deveria" nem "talvez".
- [ ] Cada regra aparece em pelo menos um cenário `.feature` ou caso unitário.
- [ ] "Pedidos à Fase 0" atendidos ou recusados pelo dono.
- [ ] `auditor-specs` sem bloqueio; dono marcou `Status: aprovada`.

Uma **tarefa** está preparada quando:
- [ ] Cabe em ≤ 1 h de agente e ≤ 300 linhas de diff.
- [ ] Lista regras, cenários, testes, arquivos e modelo.
- [ ] Não exige decisão que a spec não tomou.

## Pronto

Uma **tarefa** está pronta quando:
- [ ] Testes escritos antes do código e agora verdes.
- [ ] `make lint type test` verde, saída colada no relatório.
- [ ] Commit no padrão de `05-padroes-de-codigo.md`.

Uma **trilha** está pronta quando:
- [ ] Todas as tarefas prontas; todos os stubs do diretório substituídos.
- [ ] Todos os cenários da spec §7 verdes; nenhum `@pendente` da própria trilha.
- [ ] Cobertura ≥ 85% nos caminhos da trilha; 100% das regras citadas por algum teste.
- [ ] Zero rede, zero chave, zero custo nos testes (`pytest --disable-socket`).
- [ ] Revisão com zero CRÍTICO e ALTO; `revisor-seguranca` aprovado quando a trilha é sensível.
- [ ] `docs/provider-contracts.md` atualizado se a trilha tem adaptador de terceiro.
- [ ] Relatório de entrega em `docs/entregas/<tn>.md`.
- [ ] Matriz de rastreabilidade atualizada.

O **MVP** está pronto quando os critérios do README §17 passam nos testes de integração da Fase 2 e o relatório do piloto foi aprovado pelo dono.
