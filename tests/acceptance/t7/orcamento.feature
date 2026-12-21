# language: pt
@t7 @custo
Funcionalidade: Orçamento do job
  Para nunca gastar além do combinado
  Como dono do orçamento
  Quero o custo reservado de forma atômica antes de cada chamada paga e liquidado com o custo real

  Contexto:
    Dado a tarifa vigente de "0.0050" dólar por unidade para o provedor "fake-search", operação "search"

  @R13
  Cenário: cobrança dentro do saldo reserva o custo antes da chamada
    Dado um job RUNNING com orçamento de "1.00" dólar
    Quando uma cobrança de 1 unidade de "fake-search"/"search" é aberta para o job
    Então a cobrança é aceita com custo estimado "0.0050"
    E enquanto a cobrança está aberta o valor reservado do job é "0.0050"
    E enquanto a cobrança está aberta existe 1 linha de uso do provedor com custo real nulo
    E o valor gasto do job é "0"

  @R13 @lento
  Cenário: cobranças concorrentes nunca ultrapassam o orçamento
    Dado um job RUNNING com orçamento de "0.0500" dólar
    Quando 50 tarefas abrem ao mesmo tempo uma cobrança de 1 unidade de "fake-search"/"search" e a mantêm aberta
    Então exatamente 10 cobranças são aceitas
    E 40 cobranças são recusadas com o erro "BUDGET_EXCEEDED"
    E o valor reservado do job é "0.0500"
    E existem 10 linhas de uso do provedor

  @R13
  Cenário: o que já foi gasto conta contra o saldo
    Dado um job RUNNING com orçamento de "0.0100" dólar e "0.0080" já gasto
    Quando uma cobrança de 1 unidade de "fake-search"/"search" é aberta para o job
    Então a cobrança é recusada com o erro "BUDGET_EXCEEDED"
    E o valor reservado do job é "0"
    E nenhuma linha de uso do provedor foi gravada

  @R13
  Esquema do Cenário: job que não está em execução não aceita cobrança
    Dado um job <estado> com orçamento de "1.00" dólar
    Quando uma cobrança de 1 unidade de "fake-search"/"search" é aberta para o job
    Então a cobrança é recusada com o erro "BUDGET_EXCEEDED"
    E o valor reservado do job é "0"

    Exemplos:
      | estado        |
      | QUEUED        |
      | PAUSED_BUDGET |
      | CANCELLED     |
      | COMPLETED     |

  @R13
  Cenário: cobrança de custo zero nunca é recusada
    Dado a tarifa vigente de "0" dólar por unidade para o provedor "fake", operação "search"
    E um job RUNNING com orçamento de "0" dólar
    Quando uma cobrança de 1 unidade de "fake"/"search" é aberta para o job
    Então a cobrança é aceita com custo estimado "0"

  @R14
  Cenário: saída normal troca a reserva pelo custo real e registra o uso
    Dado um job RUNNING com orçamento de "1.00" dólar
    E uma cobrança aberta de 1 unidade de "fake-search"/"search"
    Quando o bloco da cobrança termina sem erro
    Então o valor reservado do job é "0"
    E o valor gasto do job é "0.0050"
    E o uso do provedor registra "fake-search", "search", 1 unidade, custo estimado "0.0050" e custo real "0.0050"

  @R14
  Cenário: custo real informado pelo adaptador prevalece sobre a tarifa
    Dado um job RUNNING com orçamento de "1.00" dólar
    E uma cobrança aberta de 1 unidade de "fake-search"/"search"
    Quando o bloco informa o uso de 1 unidade com custo real "0.0031" e termina sem erro
    Então o valor gasto do job é "0.0031"
    E o uso do provedor registra custo estimado "0.0050" e custo real "0.0031"

  @R14
  Cenário: chamada não cobrada devolve o saldo
    Dado um job RUNNING com orçamento de "0.0050" dólar
    E uma cobrança aberta de 1 unidade de "fake-search"/"search"
    Quando o bloco informa o uso de 0 unidades e termina sem erro
    Então o valor gasto do job é "0"
    E o uso do provedor registra 0 unidades e custo real "0"
    E uma nova cobrança de 1 unidade é aceita

  @R14
  Cenário: chamada sem resposta libera a reserva e fica registrada
    Dado um job RUNNING com orçamento de "1.00" dólar
    E uma cobrança aberta de 1 unidade de "fake-search"/"search"
    Quando o bloco da cobrança termina com erro sem informar uso
    Então o erro original é propagado
    E o valor reservado do job é "0"
    E o valor gasto do job é "0"
    E o uso do provedor registra 0 unidades e custo real "0"

  @R14
  Cenário: erro depois de o provedor ter cobrado mantém o gasto
    Dado um job RUNNING com orçamento de "1.00" dólar
    E uma cobrança aberta de 1 unidade de "fake-search"/"search"
    Quando o bloco informa o uso de 1 unidade e termina com erro
    Então o erro original é propagado
    E o valor reservado do job é "0"
    E o valor gasto do job é "0.0050"

  @R14
  Cenário: tarefa cancelada com cobrança aberta não deixa reserva pendurada
    Dado um job RUNNING com orçamento de "1.00" dólar
    E uma cobrança aberta de 1 unidade de "fake-search"/"search"
    Quando a tarefa que abriu a cobrança é cancelada
    Então o valor reservado do job é "0"
    E nenhuma linha de uso do provedor fica com custo real nulo

  @R14
  Cenário: cobrança fora de job só registra o uso
    Quando uma cobrança de 1 unidade de "fake-search"/"search" é aberta sem job e termina sem erro
    Então o uso do provedor registra 1 unidade, custo real "0.0050" e nenhum job

  @R18
  Cenário: operação sem tarifa vigente não pode ser paga
    Dado um job RUNNING com orçamento de "1.00" dólar
    Quando uma cobrança de 1 unidade de "provedor-sem-tarifa"/"search" é aberta para o job
    Então a cobrança falha com o erro "TARIFF_NOT_FOUND"
    E o valor reservado do job é "0"
    E nenhuma linha de uso do provedor foi gravada

  @R18
  Cenário: a tarifa usada é a vigente na data da cobrança
    Dado a tarifa de "0.0030" dólar para "fake-search"/"search" vigente a partir de amanhã
    E um job RUNNING com orçamento de "1.00" dólar
    Quando uma cobrança de 1 unidade de "fake-search"/"search" é aberta para o job
    Então a cobrança é aceita com custo estimado "0.0050"

  @R15
  Cenário: sem saldo o job pausa, o item pago estaciona e as etapas gratuitas continuam
    Dado um job RUNNING com busca habilitada e orçamento de "0.0050" dólar
    E as empresas "Alfa" e "Beta", cuja etapa DOMAIN_FREE propõe a etapa DOMAIN_PAID
    E a empresa "Gama", cuja etapa DOMAIN_FREE propõe a etapa CONTACTS
    E que a etapa DOMAIN_PAID abre uma cobrança de 1 unidade de "fake-search"/"search" antes de cada busca
    Quando o worker processa o job até não haver mais itens executáveis
    Então o job fica PAUSED_BUDGET
    E exatamente 1 busca paga foi feita
    E o item DOMAIN_PAID da empresa que ficou sem saldo está WAITING_BUDGET com o código "BUDGET_EXCEEDED"
    E a empresa que ficou sem saldo não tem item posterior a DOMAIN_PAID
    E os itens CONTACTS e VALIDATE_FREE de "Gama" ficam DONE
    E nenhum item do job está PENDING nem RUNNING
    E o job tem data de término preenchida
    E o contador "worker.budget_denied" do job vale 1
    E o valor gasto do job não ultrapassa "0.0050"

  @R15
  Cenário: ao pausar, os itens pagos que esperavam na fila são estacionados sem executar
    Dado MAX_COMPANY_CONCURRENCY igual a 1
    E um job RUNNING com busca habilitada e orçamento de "0" dólar
    E 3 empresas com o item DOMAIN_PAID PENDING
    E que a etapa DOMAIN_PAID abre uma cobrança de 1 unidade de "fake-search"/"search" antes de cada busca
    Quando o worker processa o job até não haver mais itens executáveis
    Então a etapa DOMAIN_PAID foi executada 1 vez
    E os 3 itens DOMAIN_PAID estão WAITING_BUDGET
    E nenhuma busca paga foi feita

  @R15
  Cenário: job pausado não entrega itens de etapas pagas
    Dado um job PAUSED_BUDGET com 1 item DOMAIN_PAID PENDING e 1 item VALIDATE_FREE PENDING
    Quando uma tarefa reserva itens
    Então a reserva devolve apenas o item VALIDATE_FREE

  @R15
  Cenário: etapa paga criada em job pausado já nasce estacionada
    Dado um job PAUSED_BUDGET com verificação de e-mail habilitada e 1 item VALIDATE_FREE PENDING
    Quando o worker processa o job até não haver mais itens executáveis
    Então o item VALIDATE_FREE da empresa fica DONE
    E o item VALIDATE_PAID da empresa está WAITING_BUDGET
    E a etapa VALIDATE_PAID não foi executada

  @R15
  Cenário: job pausado que esgotou as etapas gratuitas libera a vaga e registra o fim
    Dado MAX_CONCURRENT_JOBS igual a 1
    E um job PAUSED_BUDGET apenas com itens de etapas pagas em WAITING_BUDGET
    E outro job QUEUED
    Quando o worker executa um ciclo
    Então o job pausado continua PAUSED_BUDGET, com data de término preenchida
    E o outro job fica RUNNING

  @R15
  Cenário: pausa por orçamento não volta sozinha para execução
    Dado um job PAUSED_BUDGET com saldo disponível e itens em WAITING_BUDGET
    Quando o worker executa um ciclo
    Então o job continua PAUSED_BUDGET
    E os itens em WAITING_BUDGET não são executados

  # novo 2026-12-21
  @R15 @R9
  Cenário: item pago que entra em nova tentativa em job pausado é estacionado
    Dado MAX_COMPANY_CONCURRENCY igual a 2
    E um job RUNNING com busca habilitada e orçamento de "0" dólar
    E as empresas "Alfa" e "Beta" com o item DOMAIN_PAID PENDING
    E que a etapa DOMAIN_PAID de "Alfa" fica em execução até ser liberada e então falha de forma temporária, sem abrir cobrança
    E que a etapa DOMAIN_PAID de "Beta" abre uma cobrança de 1 unidade de "fake-search"/"search"
    Quando o worker executa os dois itens e a etapa de "Alfa" é liberada depois de o job ficar PAUSED_BUDGET
    Então o job continua PAUSED_BUDGET
    E o item DOMAIN_PAID de "Beta" está WAITING_BUDGET com o código "BUDGET_EXCEEDED"
    E o item DOMAIN_PAID de "Alfa" está WAITING_BUDGET
    E a etapa DOMAIN_PAID foi executada 1 vez para "Alfa"
    E nenhum item do job está PENDING nem RUNNING
    E nenhuma busca paga foi feita

  # novo 2026-12-21
  @R15 @R5
  Cenário: item pago de worker morto em job pausado é estacionado quando a posse expira
    Dado um job PAUSED_BUDGET, totalmente semeado, com 1 item DOMAIN_PAID RUNNING com prazo de posse vencido há 1 segundo e 1 tentativa contada
    E nenhum outro item pendente no job
    Quando o worker executa um ciclo
    Então o item DOMAIN_PAID está WAITING_BUDGET
    E a etapa DOMAIN_PAID não foi executada
    E o job continua PAUSED_BUDGET, com data de término preenchida

  @R23 @lento
  Cenário: reserva órfã de um worker morto é contada como gasto ao reiniciar
    Dado um job RUNNING com "0.0100" reservado, "0.0200" gasto e nenhuma tarefa em execução
    E 2 linhas de uso do provedor desse job com custo estimado "0.0050" e custo real nulo
    Quando um novo worker inicia
    Então o valor reservado do job é "0"
    E o valor gasto do job é "0.0300"
    E as 2 linhas de uso ficam com custo real "0.0050" e o desfecho "orphan"
    E nenhuma linha de uso nova foi criada
