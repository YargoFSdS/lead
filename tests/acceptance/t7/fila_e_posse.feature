# language: pt
@t7
Funcionalidade: Fila de itens e prazo de posse
  Para processar lotes grandes sem repetir nem perder trabalho
  Como operador do lote
  Quero que cada item seja executado por uma única tarefa por vez e volte à fila se o worker morrer

  Contexto:
    Dado um lote importado com 20 empresas ativas
    E um job gratuito RUNNING sobre o lote, já semeado

  @R4 @lento
  Cenário: duas tarefas concorrentes nunca reservam o mesmo item
    Quando 2 tarefas reservam 10 itens cada uma ao mesmo tempo
    Então 20 itens distintos ficam RUNNING
    E nenhum item foi entregue a mais de uma tarefa
    E cada item reservado tem prazo de posse no futuro e 1 tentativa contada

  @R4 @lento
  Cenário: reserva não espera por item travado por outra transação
    Dado que outra transação mantém travados 5 itens PENDING
    Quando uma tarefa reserva 20 itens
    Então a reserva devolve 15 itens sem esperar

  @R5 @lento
  Cenário: item de worker morto volta para a fila quando a posse expira
    Dado um item RUNNING com prazo de posse vencido há 1 segundo e 1 tentativa contada
    Quando uma tarefa reserva itens
    Então esse item é entregue de novo, com 2 tentativas contadas e novo prazo de posse

  @R5 @lento
  Cenário: item com posse ainda válida não é entregue a outra tarefa
    Dado um item RUNNING com prazo de posse daqui a 60 segundos
    E nenhum outro item pendente no job
    Quando uma tarefa reserva itens
    Então a reserva devolve 0 itens

  @R5 @lento
  Cenário: tarefa que perdeu a posse não sobrescreve o resultado de quem assumiu
    Dado um item reservado pela tarefa "A" cuja posse expirou
    E o mesmo item reservado de novo pela tarefa "B"
    Quando a tarefa "A" tenta concluir o item como DONE
    Então a conclusão da tarefa "A" é recusada
    E o item continua RUNNING em posse da tarefa "B"
    E nenhuma etapa seguinte foi criada pela tarefa "A"
    E os contadores devolvidos pela etapa da tarefa "A" não foram somados ao job

  @R5 @R9 @lento
  Cenário: item que esgotou as tentativas por quedas sucessivas não volta à fila
    Dado um item RUNNING com prazo de posse vencido e 3 tentativas contadas
    Quando o worker executa um ciclo
    Então o item fica FAILED com o código "WORKER_MAX_ATTEMPTS_EXCEEDED"
    E o item não é entregue a nenhuma tarefa

  @R5
  Cenário: etapa que excede o tempo máximo é interrompida antes de a posse vencer
    Dado que a etapa REGISTRY demora mais que STEP_TIMEOUT_SECONDS para uma empresa
    Quando o worker processa o item dessa empresa
    Então o item volta a PENDING com o código "WORKER_STEP_TIMEOUT" e nova tentativa agendada
    E o contador "worker.timeouts" do job vale 1

  @R6
  Cenário: o worker respeita MAX_COMPANY_CONCURRENCY
    Dado MAX_COMPANY_CONCURRENCY igual a 3
    E que cada etapa REGISTRY fica em execução até ser liberada
    Quando o worker processa o job
    Então no máximo 3 etapas estiveram em execução ao mesmo tempo
    E o worker nunca manteve mais de 3 itens RUNNING em seu nome

  @R6
  Cenário: uma empresa nunca tem duas etapas em execução no mesmo job
    Quando o worker processa o job até o fim
    Então em nenhum momento houve dois itens RUNNING da mesma empresa
