# language: pt
@f0
Funcionalidade: Pipeline de ponta a ponta com stubs
  Para que as oito trilhas comecem em paralelo no primeiro dia
  Como dono do projeto
  Quero que o esqueleto da Fase 0 percorra todas as etapas com stubs, sem rede e sem custo

  Contexto:
    Dado a empresa "Exemplo Ltda" com um CNPJ válido
    E a filial "Exemplo Filial" da mesma raiz de "Exemplo Ltda"

  @R23 @R22 @custo
  Cenário: passada gratuita percorre só as etapas gratuitas
    Dado um job com as opções pagas desligadas
    Quando o worker processa a fila até esvaziar
    Então o job fica COMPLETED
    E o item REGISTRY da empresa "Exemplo Ltda" fica DONE
    E o item DOMAIN_FREE da empresa "Exemplo Ltda" fica DONE
    E o item VALIDATE_FREE da empresa "Exemplo Ltda" fica DONE
    E a empresa "Exemplo Ltda" não tem item DOMAIN_PAID
    E a empresa "Exemplo Ltda" não tem item CONTACTS
    E a empresa "Exemplo Ltda" não tem item VALIDATE_PAID
    E o job tem 6 itens no total
    E nenhuma chamada paga foi registrada

  @R23 @R22 @custo
  Cenário: passada paga percorre as seis etapas com stubs sem gastar
    Dado um job com busca, IA e verificação de e-mail ligadas
    Quando o worker processa a fila até esvaziar
    Então o job fica COMPLETED
    E o item REGISTRY da empresa "Exemplo Filial" fica DONE
    E o item DOMAIN_FREE da empresa "Exemplo Filial" fica DONE
    E o item DOMAIN_PAID da empresa "Exemplo Filial" fica DONE
    E o item CONTACTS da empresa "Exemplo Filial" fica DONE
    E o item VALIDATE_FREE da empresa "Exemplo Filial" fica DONE
    E o item VALIDATE_PAID da empresa "Exemplo Filial" fica DONE
    E o job tem 12 itens no total
    E nenhuma chamada paga foi registrada

  @R23 @R21
  Cenário: rodar o worker de novo não reprocessa nada
    Dado um job com as opções pagas desligadas
    E o worker já processou a fila até esvaziar
    Quando o worker processa a fila até esvaziar
    Então o worker processou 0 itens nesta rodada
    E o job tem 6 itens no total
    E o job fica COMPLETED

  @R21 @R12
  Cenário: erro definitivo de uma empresa não derruba o lote
    Dado um job com as opções pagas desligadas
    E a etapa DOMAIN_FREE falha com o erro definitivo "DOMAIN_TEST_ERROR" para a empresa "Exemplo Filial"
    Quando o worker processa a fila até esvaziar
    Então o item DOMAIN_FREE da empresa "Exemplo Filial" fica FAILED
    E o item DOMAIN_FREE da empresa "Exemplo Filial" tem o erro "DOMAIN_TEST_ERROR"
    E a empresa "Exemplo Filial" não tem item VALIDATE_FREE
    E o item VALIDATE_FREE da empresa "Exemplo Ltda" fica DONE
    E o job fica COMPLETED_WITH_ERRORS

  @R21
  Cenário: etapa SKIPPED ainda propõe a etapa seguinte
    Dado um job com as opções pagas desligadas
    E a etapa REGISTRY devolve SKIPPED propondo DOMAIN_FREE para a empresa "Exemplo Ltda"
    Quando o worker processa a fila até esvaziar
    Então o item REGISTRY da empresa "Exemplo Ltda" fica SKIPPED
    E o item DOMAIN_FREE da empresa "Exemplo Ltda" fica DONE
    E o job fica COMPLETED

  @R21 @custo
  Cenário: etapa paga sem saldo estaciona o item e pausa o job
    Dado um job com busca, IA e verificação de e-mail ligadas
    E a etapa DOMAIN_PAID fica sem saldo para a empresa "Exemplo Ltda"
    Quando o worker processa a fila até esvaziar
    Então o item DOMAIN_PAID da empresa "Exemplo Ltda" fica WAITING_BUDGET
    E a empresa "Exemplo Ltda" não tem item CONTACTS
    E o item DOMAIN_FREE da empresa "Exemplo Filial" fica DONE
    E o item DOMAIN_PAID da empresa "Exemplo Filial" fica WAITING_BUDGET
    E o job fica PAUSED_BUDGET
    E o job tem data de término
    E nenhuma chamada paga foi registrada

  @R28
  Cenário: contador do catálogo é somado ao job
    Dado um job com as opções pagas desligadas
    E a etapa REGISTRY devolve DONE somando 1 em "registry.active" para a empresa "Exemplo Ltda"
    Quando o worker processa a fila até esvaziar
    Então o contador "registry.active" do job vale 1

  @R28
  Esquema do Cenário: contador fora do catálogo é recusado
    Quando um resultado de etapa é criado somando 1 em "<chave>"
    Então a criação do resultado é recusada

    Exemplos:
      | chave                           |
      | registry_active                 |
      | t4.contacts_by_department.SALES |
      | items.REGISTRY.DONE             |
      | retries                         |

  @R30
  Cenário: cancelar um job na fila impede o processamento
    Dado um job com as opções pagas desligadas
    Quando o job é cancelado
    E o worker processa a fila até esvaziar
    Então o cancelamento é aceito
    E o job fica CANCELLED
    E o worker processou 0 itens nesta rodada

  @R30
  Cenário: job já concluído não é cancelado
    Dado um job com as opções pagas desligadas
    E o worker já processou a fila até esvaziar
    Quando o job é cancelado
    Então o cancelamento é recusado
    E o job fica COMPLETED

  # novo 2026-12-21
  @R32 @custo
  Cenário: job pausado com semeadura incompleta continua sendo semeado e termina o trabalho gratuito
    Dado um job com busca, IA e verificação de e-mail ligadas
    E o job está PAUSED_BUDGET
    Quando o worker processa a fila até esvaziar
    Então o item REGISTRY da empresa "Exemplo Ltda" fica DONE
    E o item DOMAIN_FREE da empresa "Exemplo Ltda" fica DONE
    E o item DOMAIN_PAID da empresa "Exemplo Ltda" fica WAITING_BUDGET
    E a empresa "Exemplo Ltda" não tem item CONTACTS
    E a empresa "Exemplo Ltda" não tem item VALIDATE_FREE
    E o job tem 6 itens no total
    E o job fica PAUSED_BUDGET
    E o job tem data de término
    E nenhuma chamada paga foi registrada

  # novo 2026-12-21
  @R32 @R33 @custo
  Cenário: job pausado não termina enquanto um item pago está em execução dentro do prazo de posse
    Dado um job com busca, IA e verificação de e-mail ligadas
    E o job está RUNNING
    E o item DOMAIN_PAID da empresa "Exemplo Ltda" foi reservado com posse de 300 segundos
    E o job está PAUSED_BUDGET
    Quando o worker processa a fila até esvaziar
    Então o item DOMAIN_PAID da empresa "Exemplo Ltda" fica RUNNING
    E o job fica PAUSED_BUDGET
    E o job não tem data de término

  # novo 2026-12-21
  @R32 @R33 @custo
  Cenário: job pausado termina quando a posse do item pago preso vence
    Dado um job com busca, IA e verificação de e-mail ligadas
    E o job está RUNNING
    E o item DOMAIN_PAID da empresa "Exemplo Ltda" foi reservado com posse de 300 segundos
    E o job está PAUSED_BUDGET
    E passam 301 segundos
    Quando o worker processa a fila até esvaziar
    Então o item DOMAIN_PAID da empresa "Exemplo Ltda" fica WAITING_BUDGET
    E a empresa "Exemplo Ltda" não tem item CONTACTS
    E o job fica PAUSED_BUDGET
    E o job tem data de término
