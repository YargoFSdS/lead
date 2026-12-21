# language: pt
@t7
Funcionalidade: Retomada após queda e desligamento gracioso
  Para que reiniciar o worker nunca custe trabalho nem dinheiro em dobro
  Como operador do lote
  Quero que o processamento continue de onde parou

  @R23 @lento
  Cenário: job interrompido por queda termina depois do reinício
    Dado um lote importado com 30 empresas ativas
    E um job gratuito RUNNING sobre o lote
    E um worker que cai de forma abrupta depois de concluir 12 itens, deixando 3 itens RUNNING
    Quando um novo worker inicia depois que a posse dos 3 itens expira
    E o novo worker processa o job até o fim
    Então o job fica COMPLETED
    E cada empresa tem exatamente um item por etapa
    E os 3 itens interrompidos ficam DONE com 2 tentativas contadas
    E nenhum item concluído antes da queda foi executado de novo

  @R23 @lento
  Cenário: queda entre o fim da etapa e a gravação do resultado repete a etapa sem duplicar efeito
    Dado um job gratuito RUNNING com uma empresa ativa
    E um worker que cai depois de a etapa REGISTRY terminar e antes de o item ser gravado como DONE
    Quando um novo worker inicia depois que a posse expira
    E o novo worker processa o job até o fim
    Então a etapa REGISTRY foi executada 2 vezes para a empresa
    E a empresa tem exatamente um item por etapa
    E o job fica COMPLETED

  @R23 @lento
  Cenário: o novo worker não espera a posse de itens que ele mesmo não tem
    Dado um job gratuito RUNNING com 5 itens PENDING e 1 item RUNNING com posse válida de outro worker
    Quando um novo worker inicia e executa um ciclo
    Então os 5 itens PENDING são processados
    E o item em posse do outro worker não é tocado

  @R22
  Cenário: desligamento gracioso espera as tarefas em andamento
    Dado um job gratuito RUNNING com 10 empresas ativas
    E 2 etapas em execução que terminam em 5 segundos
    E SHUTDOWN_GRACE_SECONDS igual a 30
    Quando o worker recebe o sinal de término
    Então o worker não reserva novos itens
    E as 2 etapas em execução terminam e seus itens ficam DONE
    E o worker encerra com código de saída 0
    E o job continua RUNNING

  @R22
  Cenário: tarefa que não termina no prazo é cancelada e devolvida à fila
    Dado um job gratuito RUNNING com uma empresa ativa
    E 1 etapa em execução que não termina
    E SHUTDOWN_GRACE_SECONDS igual a 30
    Quando o worker recebe o sinal de término e o prazo de 30 segundos se esgota
    Então a etapa é cancelada
    E o item volta a PENDING, sem tentativa descontada e sem prazo de posse
    E o worker encerra com código de saída 0

  @R22 @custo
  Cenário: desligamento libera a reserva da chamada paga interrompida
    Dado um job RUNNING com busca habilitada e 1 etapa DOMAIN_PAID em execução com cobrança aberta
    E a etapa não termina dentro do prazo de desligamento
    Quando o worker recebe o sinal de término e o prazo se esgota
    Então o valor reservado do job é "0"
    E o valor gasto do job é "0"
    E o uso do provedor fica liquidado com 0 unidades e custo real "0"
    E o item DOMAIN_PAID volta a PENDING, sem tentativa descontada e sem prazo de posse

  @R22
  Cenário: segundo sinal encerra imediatamente
    Dado um job gratuito RUNNING com 1 etapa em execução que não termina
    Quando o worker recebe o sinal de término duas vezes
    Então o worker encerra sem esperar o prazo
    E o item interrompido volta à fila quando a posse expira

  @R24 @privacidade
  Cenário: logs do worker não carregam dados de contato
    Dado um job gratuito RUNNING com uma empresa cuja razão social contém "contato@exemplo.example"
    Quando o worker processa o job até o fim
    Então cada linha de log é um JSON com "event", "job_id" e, quando houver, "job_item_id", "step" e "error_code"
    E o texto "contato@exemplo.example" não aparece no log
