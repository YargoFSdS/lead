# language: pt
@f0 @lento
Funcionalidade: Escritas compartilhadas dos repositórios
  Para que nenhuma trilha destrua o dado de outra
  Como agente de uma trilha
  Quero repositórios cujas escritas preservam origem e qualidade e são seguras sob concorrência

  Contexto:
    Dado a empresa "Exemplo Ltda" com CNPJ "11.222.333/0001-81"

  @R16
  Cenário: gravar a mesma empresa de novo não duplica nem apaga campos
    Dado a empresa "Exemplo Ltda" tem a cidade "Niterói" e o estado de domínio CONFIRMED
    Quando a empresa de CNPJ "11222333000181" é gravada de novo sem cidade e com o nome fantasia "Exemplo"
    Então existe 1 empresa com o CNPJ "11222333000181"
    E a cidade da empresa "Exemplo Ltda" é "Niterói"
    E o nome fantasia da empresa "Exemplo Ltda" é "Exemplo"
    E o estado de domínio da empresa "Exemplo Ltda" é CONFIRMED

  @R16
  Cenário: a origem mais forte do vínculo é preservada
    Dado o candidato "empresa.example" de origem INFORMED para a empresa "Exemplo Ltda"
    Quando o candidato "empresa.example" é proposto de novo com origem SEARCH para a empresa "Exemplo Ltda"
    Então a empresa "Exemplo Ltda" tem 1 vínculo com "empresa.example"
    E a origem do vínculo da empresa "Exemplo Ltda" com "empresa.example" é INFORMED

  @R16
  Cenário: propor um candidato de novo não desfaz a decisão já tomada
    Dado o domínio "empresa.example" confirmado para a empresa "Exemplo Ltda"
    Quando o candidato "empresa.example" é proposto de novo com origem HEURISTIC para a empresa "Exemplo Ltda"
    Então o vínculo da empresa "Exemplo Ltda" com "empresa.example" fica CONFIRMED

  @R26
  Cenário: decisão humana não é sobrescrita por regra nem por IA
    Dado o vínculo da empresa "Exemplo Ltda" com "empresa.example" foi REJECTED por HUMAN
    Quando uma decisão CONFIRMED por RULE é gravada para o vínculo da empresa "Exemplo Ltda" com "empresa.example"
    Então a decisão não é aplicada
    E o vínculo da empresa "Exemplo Ltda" com "empresa.example" fica REJECTED

  @R26
  Cenário: decisão de regra substitui decisão de IA
    Dado o vínculo da empresa "Exemplo Ltda" com "empresa.example" foi REVIEW_REQUIRED por LLM
    Quando uma decisão CONFIRMED por RULE é gravada para o vínculo da empresa "Exemplo Ltda" com "empresa.example"
    Então a decisão é aplicada
    E o vínculo da empresa "Exemplo Ltda" com "empresa.example" fica CONFIRMED

  @R26
  Cenário: IA decide sobre vínculo em revisão decidido por regra
    Dado o vínculo da empresa "Exemplo Ltda" com "empresa.example" foi REVIEW_REQUIRED por RULE
    Quando uma decisão CONFIRMED por LLM é gravada para o vínculo da empresa "Exemplo Ltda" com "empresa.example"
    Então a decisão é aplicada
    E o vínculo da empresa "Exemplo Ltda" com "empresa.example" fica CONFIRMED

  @R26
  Cenário: IA não sobrescreve vínculo confirmado ou rejeitado por regra
    Dado o vínculo da empresa "Exemplo Ltda" com "empresa.example" foi REJECTED por RULE
    Quando uma decisão CONFIRMED por LLM é gravada para o vínculo da empresa "Exemplo Ltda" com "empresa.example"
    Então a decisão não é aplicada
    E o vínculo da empresa "Exemplo Ltda" com "empresa.example" fica REJECTED

  # novo 2026-12-21
  @R26
  Cenário: regra não rebaixa vínculo confirmado por IA sem evidência nova
    Dado o vínculo da empresa "Exemplo Ltda" com "empresa.example" foi CONFIRMED por LLM
    E passam 60 segundos
    Quando uma decisão REVIEW_REQUIRED por RULE é gravada para o vínculo da empresa "Exemplo Ltda" com "empresa.example"
    Então a decisão não é aplicada
    E o vínculo da empresa "Exemplo Ltda" com "empresa.example" fica CONFIRMED
    E o estado de domínio da empresa "Exemplo Ltda" é CONFIRMED

  # novo 2026-12-21
  @R26
  Cenário: evidência anterior à decisão da IA não conta como evidência nova
    Dado o candidato "empresa.example" de origem HEURISTIC para a empresa "Exemplo Ltda"
    E a evidência NAME_MATCH foi anexada ao vínculo da empresa "Exemplo Ltda" com "empresa.example"
    E o vínculo da empresa "Exemplo Ltda" com "empresa.example" foi CONFIRMED por LLM
    E passam 60 segundos
    Quando uma decisão REJECTED por RULE é gravada para o vínculo da empresa "Exemplo Ltda" com "empresa.example"
    Então a decisão não é aplicada
    E o vínculo da empresa "Exemplo Ltda" com "empresa.example" fica CONFIRMED

  # novo 2026-12-21
  @R26
  Cenário: regra confirma vínculo confirmado por IA mesmo sem evidência nova
    Dado o vínculo da empresa "Exemplo Ltda" com "empresa.example" foi CONFIRMED por LLM
    E passam 60 segundos
    Quando uma decisão CONFIRMED por RULE é gravada para o vínculo da empresa "Exemplo Ltda" com "empresa.example"
    Então a decisão é aplicada
    E o vínculo da empresa "Exemplo Ltda" com "empresa.example" fica CONFIRMED

  # novo 2026-12-21
  @R26 @R34
  Cenário: regra com evidência nova rebaixa vínculo confirmado por IA e a empresa deixa de estar confirmada
    Dado o vínculo da empresa "Exemplo Ltda" com "empresa.example" foi CONFIRMED por LLM
    E passam 60 segundos
    E a evidência CNPJ_OTHER_ROOT foi anexada ao vínculo da empresa "Exemplo Ltda" com "empresa.example"
    Quando uma decisão REVIEW_REQUIRED por RULE é gravada para o vínculo da empresa "Exemplo Ltda" com "empresa.example"
    Então a decisão é aplicada
    E o vínculo da empresa "Exemplo Ltda" com "empresa.example" fica REVIEW_REQUIRED
    E o estado de domínio da empresa "Exemplo Ltda" é REVIEW_REQUIRED

  # novo 2026-12-21
  @R34
  Cenário: empresa que perde o único vínculo confirmado deixa de estar confirmada
    Dado o vínculo da empresa "Exemplo Ltda" com "empresa.example" foi CONFIRMED por LLM
    E passam 60 segundos
    E a evidência CNPJ_OTHER_ROOT foi anexada ao vínculo da empresa "Exemplo Ltda" com "empresa.example"
    Quando uma decisão REJECTED por RULE é gravada para o vínculo da empresa "Exemplo Ltda" com "empresa.example"
    Então a decisão é aplicada
    E o vínculo da empresa "Exemplo Ltda" com "empresa.example" fica REJECTED
    E o estado de domínio da empresa "Exemplo Ltda" é FREE_EXHAUSTED

  # novo 2026-12-21 ADR-0007
  @R26
  Esquema do Cenário: em domínio compartilhado só a decisão humana confirma o vínculo
    Dado o vínculo da empresa "Exemplo Ltda" com "empresa.example" foi REVIEW_REQUIRED por RULE
    E o domínio "empresa.example" é compartilhado
    Quando uma decisão CONFIRMED por <autor> é gravada para o vínculo da empresa "Exemplo Ltda" com "empresa.example"
    Então a decisão <resultado>
    E o vínculo da empresa "Exemplo Ltda" com "empresa.example" fica <status>

    Exemplos:
      | autor | resultado      | status          |
      | RULE  | não é aplicada | REVIEW_REQUIRED |
      | LLM   | não é aplicada | REVIEW_REQUIRED |
      | HUMAN | é aplicada     | CONFIRMED       |

  # novo 2026-12-21 ADR-0007
  @R26
  Cenário: IA não decide sobre vínculo rebaixado por domínio compartilhado
    Dado o domínio "empresa.example" confirmado para a empresa "Exemplo Ltda"
    E o domínio "empresa.example" é compartilhado
    Quando uma decisão REJECTED por LLM é gravada para o vínculo da empresa "Exemplo Ltda" com "empresa.example"
    Então a decisão não é aplicada
    E o vínculo da empresa "Exemplo Ltda" com "empresa.example" fica REVIEW_REQUIRED
    E os motivos do vínculo da empresa "Exemplo Ltda" com "empresa.example" incluem "DOMAIN_SHARED"

  # novo 2026-12-21 ADR-0007
  @R26
  Cenário: evidência de outro domínio não é aceita no vínculo
    Dado o candidato "empresa.example" de origem SEARCH para a empresa "Exemplo Ltda"
    E o domínio "alheio.example" cadastrado
    Quando uma evidência do domínio "alheio.example" é anexada ao vínculo da empresa "Exemplo Ltda" com "empresa.example"
    Então a anexação é recusada
    E o número de evidências ligadas ao vínculo da empresa "Exemplo Ltda" com "empresa.example" é 0

  # novo 2026-12-21 ADR-0007
  @R26 @R34
  Cenário: evidência anexada depois da decisão da IA conta como nova mesmo sem o relógio avançar
    Dado o vínculo da empresa "Exemplo Ltda" com "empresa.example" foi CONFIRMED por LLM
    E a evidência CNPJ_OTHER_ROOT foi anexada ao vínculo da empresa "Exemplo Ltda" com "empresa.example"
    Quando uma decisão REVIEW_REQUIRED por RULE é gravada para o vínculo da empresa "Exemplo Ltda" com "empresa.example"
    Então a decisão é aplicada
    E o vínculo da empresa "Exemplo Ltda" com "empresa.example" fica REVIEW_REQUIRED
    E o estado de domínio da empresa "Exemplo Ltda" é REVIEW_REQUIRED

  @R16
  Cenário: resultado pago de verificação não é rebaixado por resultado local dentro da validade
    Dado a verificação DELIVERABLE do provedor "fake" para o e-mail "contato@empresa.example" válida por 90 dias
    Quando a verificação NOT_CHECKED do provedor "local" é gravada para o e-mail "contato@empresa.example"
    Então a verificação do e-mail "contato@empresa.example" continua DELIVERABLE

  @R17 @privacidade
  Cenário: contato suprimido não entra na base
    Dado o valor "contato@empresa.example" está na lista de supressão
    Quando o contato "contato@empresa.example" é gravado como importado para a empresa "Exemplo Ltda"
    Então a gravação do contato é recusada por supressão
    E a empresa "Exemplo Ltda" tem 0 contatos

  @R17 @privacidade
  Cenário: suprimir apaga o contato armazenado e guarda só o hash
    Dado o contato "contato@empresa.example" importado para a empresa "Exemplo Ltda"
    Quando o valor "contato@empresa.example" é suprimido por OPPOSITION
    Então a empresa "Exemplo Ltda" tem 0 contatos
    E a lista de supressão tem 1 registro
    E nenhuma coluna da lista de supressão contém "contato@empresa.example"

  # novo 2026-12-21 ADR-0007
  @R17 @privacidade
  Cenário: suprimir o segundo valor funde as evidências que ficaram com o mesmo trecho
    Dado o domínio "empresa.example" confirmado para a empresa "Exemplo Ltda"
    E a evidência de trecho "Fale com vendas@empresa.example" do contato "vendas@empresa.example" está ligada ao vínculo da empresa "Exemplo Ltda" com "empresa.example"
    E a evidência de trecho "Fale com compras@empresa.example" do contato "compras@empresa.example" está ligada ao vínculo da empresa "Exemplo Ltda" com "empresa.example"
    Quando o valor "vendas@empresa.example" é suprimido por OPPOSITION
    E o valor "compras@empresa.example" é suprimido por OPPOSITION
    Então o número de evidências do domínio "empresa.example" é 1
    E o número de evidências ligadas ao vínculo da empresa "Exemplo Ltda" com "empresa.example" é 1
    E nenhuma evidência do domínio "empresa.example" contém "compras@empresa.example"

  # novo 2026-12-21 ADR-0005
  @R16
  Cenário: contato do cadastro da Receita é gravado como contato da empresa com origem REGISTRY
    Quando o contato "fiscal@empresa.example" é gravado como do cadastro para a empresa "Exemplo Ltda"
    E o contato "+552130000000" é gravado como do cadastro para a empresa "Exemplo Ltda"
    Então a empresa "Exemplo Ltda" tem 2 contatos
    E a origem do contato "fiscal@empresa.example" da empresa "Exemplo Ltda" é REGISTRY
    E a origem do contato "+552130000000" da empresa "Exemplo Ltda" é REGISTRY

  # novo 2026-12-21 ADR-0005
  @R16
  Cenário: o mesmo valor importado e vindo do cadastro é um contato só e mantém a primeira origem
    Dado o contato "contato@empresa.example" importado para a empresa "Exemplo Ltda"
    Quando o contato "contato@empresa.example" é gravado como do cadastro para a empresa "Exemplo Ltda"
    Então a empresa "Exemplo Ltda" tem 1 contatos
    E a origem do contato "contato@empresa.example" da empresa "Exemplo Ltda" é IMPORT

  # novo 2026-12-21 ADR-0005
  @R17 @privacidade
  Cenário: a supressão vale também para contato do cadastro da Receita
    Dado o valor "fiscal@empresa.example" está na lista de supressão
    Quando o contato "fiscal@empresa.example" é gravado como do cadastro para a empresa "Exemplo Ltda"
    Então a gravação do contato é recusada por supressão
    E a empresa "Exemplo Ltda" tem 0 contatos

  # novo 2026-12-21 ADR-0005
  @R16
  Esquema do Cenário: marcações de pessoa física e de desofuscação são gravadas e combinadas na regravação
    Dado o domínio "empresa.example" cadastrado
    E o contato "maria.silva@empresa.example" publicado no domínio "empresa.example" com pessoa física <pf1> e desofuscado <des1>
    Quando o contato "maria.silva@empresa.example" é publicado de novo no domínio "empresa.example" com pessoa física <pf2> e desofuscado <des2>
    Então o domínio "empresa.example" tem 1 contatos
    E o contato "maria.silva@empresa.example" do domínio "empresa.example" está com pessoa física <pf> e desofuscado <des>

    Exemplos:
      | pf1 | des1 | pf2 | des2 | pf  | des |
      | sim | sim  | sim | sim  | sim | sim |
      | sim | sim  | não | não  | sim | não |
      | não | não  | sim | sim  | sim | não |
      | não | não  | não | não  | não | não |

  @R18 @custo
  Cenário: reserva de orçamento é atômica sob concorrência
    Dado um job em execução confirmado no banco com orçamento de "0.010000" dólares
    Quando 5 reservas de "0.005000" dólares são tentadas ao mesmo tempo
    Então exatamente 2 reservas são aceitas
    E o valor reservado do job é "0.010000"

  @R18 @custo
  Cenário: liquidar a reserva move o valor de reservado para gasto
    Dado um job com orçamento de "1.000000" dólares
    E o job está RUNNING
    E uma reserva aceita de "0.005000" dólares
    Quando a reserva é liquidada com custo real de "0.004000" dólares
    Então o valor reservado do job é "0.000000"
    E o valor gasto do job é "0.004000"

  @R18 @custo
  Esquema do Cenário: job que não está em execução não reserva orçamento
    Dado um job com orçamento de "1.000000" dólares
    E o job está <status>
    Quando uma reserva de "0.005000" dólares é tentada
    Então a reserva é recusada
    E o valor reservado do job é "0.000000"

    Exemplos:
      | status        |
      | QUEUED        |
      | PAUSED_BUDGET |
      | CANCELLED     |

  @R18 @custo
  Cenário: reserva órfã é liquidada pelo estimado na partida do worker
    Dado um job com orçamento de "1.000000" dólares
    E o job está RUNNING
    E uma cobrança de "0.005000" dólares que ficou sem liquidar
    Quando as reservas órfãs são liquidadas
    Então o valor reservado do job é "0.000000"
    E o valor gasto do job é "0.005000"
    E o registro de uso da cobrança tem custo real de "0.005000" dólares
    E existe 1 registro de uso para o job

  @R19
  Cenário: dois workers não reservam o mesmo item
    Dado um job em execução confirmado no banco com 10 itens REGISTRY pendentes
    Quando dois workers reservam até 10 itens cada ao mesmo tempo
    Então os dois workers juntos reservaram 10 itens distintos
    E nenhum item foi reservado pelos dois

  @R19
  Cenário: item de worker morto volta para a fila quando a posse vence
    Dado um job com as opções pagas desligadas
    E o job está RUNNING
    E o item REGISTRY da empresa "Exemplo Ltda" foi reservado com posse de 300 segundos
    E passam 301 segundos
    Quando um worker reserva até 10 itens
    Então o item REGISTRY da empresa "Exemplo Ltda" foi reservado de novo
    E o item REGISTRY da empresa "Exemplo Ltda" tem 2 tentativas

  @R19
  Cenário: item dentro do prazo de posse não é reservado por outro worker
    Dado um job com as opções pagas desligadas
    E o job está RUNNING
    E o item REGISTRY da empresa "Exemplo Ltda" foi reservado com posse de 300 segundos
    E passam 299 segundos
    Quando um worker reserva até 10 itens
    Então nenhum item foi reservado

  @R19
  Cenário: item com tentativas esgotadas e posse vencida não volta para a fila
    Dado um job com as opções pagas desligadas
    E o job está RUNNING
    E o item REGISTRY da empresa "Exemplo Ltda" já foi reservado 3 vezes e a posse venceu
    Quando um worker reserva até 10 itens
    Então nenhum item foi reservado

  @R19
  Cenário: item com tentativas esgotadas e posse vencida é encerrado como falha
    Dado um job com as opções pagas desligadas
    E o job está RUNNING
    E o item REGISTRY da empresa "Exemplo Ltda" já foi reservado 3 vezes e a posse venceu
    Quando as posses esgotadas são encerradas
    Então o item REGISTRY da empresa "Exemplo Ltda" fica FAILED
    E o item REGISTRY da empresa "Exemplo Ltda" tem o erro "WORKER_MAX_ATTEMPTS_EXCEEDED"

  @R19 @custo
  Cenário: etapa paga de job pausado não é reservada
    Dado um job com busca, IA e verificação de e-mail ligadas
    E o job está PAUSED_BUDGET
    E o item DOMAIN_PAID da empresa "Exemplo Ltda" está pendente
    E o item VALIDATE_FREE da empresa "Exemplo Ltda" está pendente
    Quando um worker reserva até 10 itens
    Então o worker reservou 1 item
    E o item VALIDATE_FREE da empresa "Exemplo Ltda" fica RUNNING
    E o item DOMAIN_PAID da empresa "Exemplo Ltda" fica PENDING

  @R29
  Cenário: concluir um item cria a etapa seguinte e soma os contadores de uma vez
    Dado um job com as opções pagas desligadas
    E o job está RUNNING
    E o item REGISTRY da empresa "Exemplo Ltda" foi reservado com posse de 300 segundos
    Quando o item reservado é concluído como DONE propondo DOMAIN_FREE e somando 1 em "registry.active"
    Então a conclusão é aceita
    E o item REGISTRY da empresa "Exemplo Ltda" fica DONE
    E o item DOMAIN_FREE da empresa "Exemplo Ltda" fica PENDING
    E o contador "registry.active" do job vale 1

  @R29
  Cenário: quem perdeu a posse não grava o desfecho
    Dado um job com as opções pagas desligadas
    E o job está RUNNING
    E o item REGISTRY da empresa "Exemplo Ltda" foi reservado com posse de 300 segundos
    E passam 301 segundos
    E outro worker reservou o item de novo
    Quando o primeiro worker conclui o item como DONE propondo DOMAIN_FREE e somando 1 em "registry.active"
    Então a conclusão é recusada
    E o item REGISTRY da empresa "Exemplo Ltda" fica RUNNING
    E a empresa "Exemplo Ltda" não tem item DOMAIN_FREE
    E o contador "registry.active" do job vale 0

  @R29 @custo
  Cenário: em job pausado a etapa paga seguinte nasce estacionada
    Dado um job com busca, IA e verificação de e-mail ligadas
    E o job está PAUSED_BUDGET
    E o item DOMAIN_FREE da empresa "Exemplo Ltda" foi reservado com posse de 300 segundos
    Quando o item reservado é concluído como DONE propondo DOMAIN_PAID e somando 1 em "domain.free_exhausted"
    Então a conclusão é aceita
    E o item DOMAIN_PAID da empresa "Exemplo Ltda" fica WAITING_BUDGET

  @R29
  Cenário: em job cancelado a etapa seguinte não nasce
    Dado um job com as opções pagas desligadas
    E o job está RUNNING
    E o item REGISTRY da empresa "Exemplo Ltda" foi reservado com posse de 300 segundos
    E o job está CANCELLED
    Quando o item reservado é concluído como DONE propondo DOMAIN_FREE e somando 1 em "registry.active"
    Então a conclusão é aceita
    E o item REGISTRY da empresa "Exemplo Ltda" fica DONE
    E a empresa "Exemplo Ltda" não tem item DOMAIN_FREE

  # novo 2026-12-21
  @R33 @custo
  Esquema do Cenário: item devolvido à fila segue o estado do job
    Dado um job com busca, IA e verificação de e-mail ligadas
    E o job está RUNNING
    E o item <etapa> da empresa "Exemplo Ltda" foi reservado com posse de 300 segundos
    E o job está <job>
    Quando o item reservado é devolvido à fila com o erro "PROVIDER_TEMPORARY"
    Então a devolução é aceita
    E o item <etapa> da empresa "Exemplo Ltda" fica <item>
    E a empresa "Exemplo Ltda" não tem item CONTACTS

    Exemplos:
      | etapa         | job           | item           |
      | DOMAIN_PAID   | RUNNING       | PENDING        |
      | DOMAIN_PAID   | PAUSED_BUDGET | WAITING_BUDGET |
      | VALIDATE_FREE | PAUSED_BUDGET | PENDING        |
      | DOMAIN_PAID   | CANCELLED     | CANCELLED      |
      | VALIDATE_FREE | CANCELLED     | CANCELLED      |

  # novo 2026-12-21
  @R33 @custo
  Esquema do Cenário: estacionar os itens pagos alcança o item em execução só depois que a posse vence
    Dado um job com busca, IA e verificação de e-mail ligadas
    E o job está RUNNING
    E o item DOMAIN_PAID da empresa "Exemplo Ltda" foi reservado com posse de 300 segundos
    E o job está PAUSED_BUDGET
    E passam <segundos> segundos
    Quando os itens pagos do job são estacionados
    Então o item DOMAIN_PAID da empresa "Exemplo Ltda" fica <item>

    Exemplos:
      | segundos | item           |
      | 299      | RUNNING        |
      | 301      | WAITING_BUDGET |

  # novo 2026-12-21
  @R30 @R33
  Esquema do Cenário: cancelar os itens abertos alcança o item em execução só depois que a posse vence
    Dado um job com as opções pagas desligadas
    E o job está RUNNING
    E o item REGISTRY da empresa "Exemplo Ltda" foi reservado com posse de 300 segundos
    E o job está CANCELLED
    E passam <segundos> segundos
    Quando os itens abertos do job são cancelados
    Então o item REGISTRY da empresa "Exemplo Ltda" fica <item>

    Exemplos:
      | segundos | item      |
      | 299      | RUNNING   |
      | 301      | CANCELLED |

  # novo 2026-12-21
  @R33
  Cenário: a varredura não toca em item com a posse vencida de job em execução
    Dado um job com as opções pagas desligadas
    E o job está RUNNING
    E o item REGISTRY da empresa "Exemplo Ltda" foi reservado com posse de 300 segundos
    E passam 301 segundos
    Quando a varredura de itens presos roda
    Então o item REGISTRY da empresa "Exemplo Ltda" fica RUNNING

  # novo 2026-12-21
  @R33
  Cenário: a varredura cancela o item preso de job cancelado
    Dado um job com as opções pagas desligadas
    E o job está RUNNING
    E o item REGISTRY da empresa "Exemplo Ltda" foi reservado com posse de 300 segundos
    E o job está CANCELLED
    E passam 301 segundos
    Quando a varredura de itens presos roda
    Então o item REGISTRY da empresa "Exemplo Ltda" fica CANCELLED

  @R20
  Cenário: a mesma chave de idempotência devolve o mesmo job
    Dado um job criado com a chave de idempotência "chave-1"
    Quando outro job é criado com a chave de idempotência "chave-1"
    Então existe 1 job no banco
    E a criação devolve o job original

  @R31
  Cenário: o mesmo arquivo do mesmo tipo tem uma única importação
    Dado uma importação COMPANIES criada para um arquivo
    Quando outra importação COMPANIES é criada para o mesmo arquivo
    Então existe 1 importação para esse arquivo
    E a criação devolve a importação original

  @R31
  Cenário: o mesmo arquivo com outro tipo é outra importação
    Dado uma importação COMPANIES criada para um arquivo
    Quando outra importação REVIEW_DECISIONS é criada para o mesmo arquivo
    Então existem 2 importações para esse arquivo

  @R17 @privacidade
  Cenário: suprimir de novo limpa o que reapareceu sem duplicar o registro
    Dado o valor "contato@empresa.example" está na lista de supressão
    Quando o valor "contato@empresa.example" é suprimido por BLOCK
    Então a lista de supressão tem 1 registro
    E o motivo registrado para o valor suprimido é OPPOSITION
