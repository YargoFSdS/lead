# language: pt
@t7
Funcionalidade: Estados do job
  Para acompanhar e controlar o processamento
  Como operador do lote
  Quero que o job só mude de estado pelas transições previstas

  @R1
  Esquema do Cenário: transições permitidas e proibidas
    Dado um job no estado <de>
    Quando é pedida a transição para <para>
    Então a transição é <resultado>

    Exemplos:
      | de                    | para                  | resultado |
      | QUEUED                | RUNNING               | aceita    |
      | QUEUED                | CANCELLED             | aceita    |
      | QUEUED                | FAILED                | recusada  |
      | QUEUED                | COMPLETED             | recusada  |
      | QUEUED                | PAUSED_BUDGET         | recusada  |
      | RUNNING               | PAUSED_BUDGET         | aceita    |
      | RUNNING               | COMPLETED             | aceita    |
      | RUNNING               | COMPLETED_WITH_ERRORS | aceita    |
      | RUNNING               | FAILED                | aceita    |
      | RUNNING               | CANCELLED             | aceita    |
      | RUNNING               | QUEUED                | recusada  |
      | PAUSED_BUDGET         | CANCELLED             | aceita    |
      | PAUSED_BUDGET         | FAILED                | aceita    |
      | PAUSED_BUDGET         | RUNNING               | recusada  |
      | PAUSED_BUDGET         | COMPLETED             | recusada  |
      | COMPLETED             | RUNNING               | recusada  |
      | COMPLETED_WITH_ERRORS | RUNNING               | recusada  |
      | FAILED                | RUNNING               | recusada  |
      | CANCELLED             | RUNNING               | recusada  |
      | CANCELLED             | COMPLETED             | recusada  |

  @R1 @lento
  Cenário: duas transições concorrentes a partir do mesmo estado, só uma vence
    Dado um job RUNNING
    Quando são pedidas ao mesmo tempo as transições para COMPLETED e para CANCELLED
    Então exatamente uma transição é aceita
    E o estado final do job é o da transição aceita

  @R2
  Cenário: jobs entram em execução por ordem de criação, até MAX_CONCURRENT_JOBS
    Dado MAX_CONCURRENT_JOBS igual a 2
    E os jobs QUEUED "J1", "J2" e "J3", criados nessa ordem
    Quando o worker executa um ciclo
    Então "J1" e "J2" ficam RUNNING com data de início preenchida
    E "J3" continua QUEUED

  @R2
  Cenário: vaga liberada é ocupada pelo próximo da fila
    Dado MAX_CONCURRENT_JOBS igual a 1
    E o job "J1" RUNNING com todos os itens concluídos
    E o job "J2" QUEUED
    Quando o worker executa um ciclo
    Então "J1" fica COMPLETED
    E "J2" fica RUNNING

  @R16
  Cenário: job com todos os itens concluídos ou pulados fica COMPLETED
    Dado um job gratuito RUNNING, totalmente semeado, com itens apenas DONE e SKIPPED
    Quando o worker executa um ciclo
    Então o job fica COMPLETED com data de término preenchida

  @R16
  Cenário: job com algum item falho fica COMPLETED_WITH_ERRORS
    Dado um job gratuito RUNNING, totalmente semeado, com 9 itens DONE e 1 item FAILED
    Quando o worker executa um ciclo
    Então o job fica COMPLETED_WITH_ERRORS

  @R16
  Cenário: job não termina enquanto a semeadura não acabou
    Dado SEED_PAGE_SIZE igual a 500
    E um lote importado com 1200 empresas ativas
    E um job gratuito RUNNING sobre o lote com a primeira página semeada e todos os seus itens concluídos
    Quando o worker executa um ciclo
    Então o job continua RUNNING
    E o job tem itens REGISTRY da segunda página

  @R16
  Cenário: lote vazio termina sem erro
    Dado um lote importado sem nenhuma empresa aceita
    E um job gratuito QUEUED sobre o lote
    Quando o worker processa o job até o fim
    Então o job fica COMPLETED
    E o job não tem itens

  @R16
  Cenário: falha de coordenação derruba só o job afetado
    Dado os jobs gratuitos RUNNING "J1" e "J2", cada um com 3 empresas ativas ainda não semeadas
    E que a leitura de empresas para semear "J1" falha de forma inesperada
    Quando o worker executa um ciclo
    Então "J1" fica FAILED com data de término preenchida
    E o contador "worker.job_errors" de "J1" vale 1
    E "J1" não tem item PENDING
    E "J2" continua RUNNING

  @R15 @R16
  Cenário: job pausado por orçamento nunca vira COMPLETED
    Dado um job PAUSED_BUDGET, totalmente semeado, com itens apenas DONE e WAITING_BUDGET
    Quando o worker executa um ciclo
    Então o job continua PAUSED_BUDGET, com data de término preenchida

  @R12
  Cenário: cancelamento interrompe novas tarefas e deixa terminar as que estão em andamento
    Dado MAX_COMPANY_CONCURRENCY igual a 2
    E um job gratuito RUNNING com 10 empresas ativas
    E 2 etapas em execução que só terminam quando liberadas
    Quando o job é cancelado e as etapas em execução são liberadas
    Então o job fica CANCELLED com data de término preenchida
    E os 2 itens que estavam em execução ficam DONE
    E nenhuma etapa seguinte foi criada para essas 2 empresas
    E os 8 itens que estavam PENDING ficam CANCELLED
    E nenhuma etapa começou depois do cancelamento

  @R12
  Cenário: job cancelado na fila nunca é semeado
    Dado um job gratuito QUEUED sobre um lote com 10 empresas
    Quando o job é cancelado
    E o worker executa um ciclo
    Então o job fica CANCELLED
    E o job não tem itens

  @R12 @custo
  Cenário: cancelamento não deixa reserva pendurada
    Dado um job RUNNING com busca habilitada e 1 etapa DOMAIN_PAID em execução com cobrança aberta
    Quando o job é cancelado e a etapa em execução é liberada
    Então o valor reservado do job é "0"
    E nenhuma linha de uso do provedor fica com custo real nulo
    E nenhuma etapa seguinte foi criada para a empresa

  # novo 2026-12-21
  @R12 @R9
  Cenário: item que entra em nova tentativa em job cancelado termina cancelado
    Dado um job gratuito RUNNING com uma empresa ativa
    E 1 etapa REGISTRY em execução que só termina quando liberada e então falha de forma temporária
    Quando o job é cancelado e a etapa em execução é liberada
    Então o job fica CANCELLED
    E o item REGISTRY fica CANCELLED
    E a etapa REGISTRY foi executada 1 vez para a empresa
    E nenhum item do job está PENDING nem RUNNING

  # novo 2026-12-21
  @R12 @R5
  Cenário: item de worker morto em job cancelado é cancelado quando a posse expira
    Dado um job gratuito CANCELLED com 1 item REGISTRY RUNNING com prazo de posse vencido há 1 segundo e 1 tentativa contada
    Quando o worker executa um ciclo
    Então o item REGISTRY fica CANCELLED
    E a etapa REGISTRY não foi executada
    E nenhum item do job está PENDING nem RUNNING

  @R21
  Cenário: contadores do job refletem o que aconteceu com cada item
    Dado um job gratuito RUNNING com 3 empresas ativas
    E que a etapa REGISTRY devolve o contador "registry.inactive" igual a 1 para uma das empresas
    Quando o worker processa o job até o fim
    Então o job tem 3 itens REGISTRY em DONE
    E o contador "registry.inactive" do job vale 1
    E o contador "worker.companies_seeded" do job vale 3
    E todas as chaves de contador do job pertencem ao catálogo da Fase 0

  @R21 @lento
  Cenário: incrementos concorrentes de contador não se perdem
    Dado um job gratuito RUNNING
    Quando 20 tarefas incrementam o contador "worker.retries" do job ao mesmo tempo
    Então o contador "worker.retries" do job vale 20
