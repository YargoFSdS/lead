# language: pt
@t7
Funcionalidade: Semeadura do lote e encadeamento das etapas
  Para gastar primeiro o que é grátis e aproveitar a herança por raiz de CNPJ
  Como operador do lote
  Quero o lote semeado em páginas ordenadas e cada etapa criada só quando a anterior termina

  @R3
  Cenário: lote é semeado em páginas, por raiz, com a matriz primeiro
    Dado SEED_PAGE_SIZE igual a 500
    E um lote importado com 1200 empresas, entre elas a matriz e 2 filiais da raiz "A"
    E um job gratuito QUEUED sobre o lote
    Quando o worker semeia o job por completo
    Então o job tem 1200 itens da etapa REGISTRY e nenhum item de outra etapa
    E nenhuma leitura de empresas trouxe mais de 500 linhas
    E os itens foram criados em ordem de raiz de CNPJ
    E o item da matriz da raiz "A" foi criado antes dos itens das filiais
    E a semeadura do job fica marcada como terminada
    E o contador "worker.companies_seeded" do job vale 1200

  @R3
  Cenário: a semeadura respeita max_companies
    Dado um lote importado com 50 empresas ativas
    E um job gratuito QUEUED sobre o lote com max_companies igual a 10
    Quando o worker semeia o job por completo
    Então o job tem 10 itens da etapa REGISTRY
    E as 10 empresas semeadas são as primeiras na ordem de raiz de CNPJ

  @R3
  Cenário: a semeadura só avança quando a fila de entrada baixa
    Dado SEED_PAGE_SIZE igual a 500
    E um lote importado com 1200 empresas ativas
    E um job gratuito QUEUED sobre o lote
    Quando o worker executa um ciclo sem concluir nenhum item
    Então o job tem 500 itens da etapa REGISTRY

  @R3 @R23 @lento
  Cenário: semeadura interrompida continua de onde parou, sem duplicar
    Dado SEED_PAGE_SIZE igual a 500
    E um lote importado com 1200 empresas ativas
    E um job gratuito RUNNING sobre o lote, interrompido depois de semear 500 empresas, com o cursor de semeadura gravado
    Quando um novo worker semeia o job por completo
    Então o job tem 1200 itens da etapa REGISTRY
    E nenhuma empresa tem dois itens da mesma etapa
    E a primeira leitura de empresas do novo worker começou depois do cursor gravado

  # novo 2026-12-21
  @R3 @R15
  Cenário: job pausado por orçamento com a semeadura incompleta continua semeando e termina
    Dado SEED_PAGE_SIZE igual a 500
    E um lote importado com 1200 empresas ativas
    E um job PAUSED_BUDGET sobre o lote com a primeira página semeada, todos os seus itens concluídos e a semeadura ainda não terminada
    E que a etapa REGISTRY devolve DONE e não propõe etapa seguinte
    Quando o worker processa o job até não haver mais itens executáveis
    Então o job tem 1200 itens da etapa REGISTRY
    E todos os itens da etapa REGISTRY ficam DONE
    E a semeadura do job fica marcada como terminada
    E o job continua PAUSED_BUDGET, com data de término preenchida

  @R7
  Esquema do Cenário: a etapa seguinte nasce quando a anterior termina
    Dado um job RUNNING com as opções <opcoes>
    E uma empresa do lote com o item <etapa> PENDING
    E que a etapa <etapa> devolve <resultado> propondo a etapa <proposta>
    Quando o worker processa o item <etapa> da empresa
    Então a próxima etapa criada para a empresa é <proxima>

    Exemplos:
      | opcoes                     | etapa         | resultado | proposta      | proxima       |
      | nenhuma                    | REGISTRY      | DONE      | nenhuma       | nenhuma       |
      | nenhuma                    | REGISTRY      | DONE      | DOMAIN_FREE   | DOMAIN_FREE   |
      | nenhuma                    | REGISTRY      | SKIPPED   | DOMAIN_FREE   | DOMAIN_FREE   |
      | nenhuma                    | DOMAIN_FREE   | DONE      | CONTACTS      | CONTACTS      |
      | nenhuma                    | DOMAIN_FREE   | SKIPPED   | CONTACTS      | CONTACTS      |
      | nenhuma                    | DOMAIN_FREE   | DONE      | DOMAIN_PAID   | VALIDATE_FREE |
      | email_verification_enabled | DOMAIN_FREE   | DONE      | DOMAIN_PAID   | VALIDATE_FREE |
      | search_enabled             | DOMAIN_FREE   | DONE      | DOMAIN_PAID   | DOMAIN_PAID   |
      | search_enabled             | DOMAIN_FREE   | SKIPPED   | DOMAIN_PAID   | DOMAIN_PAID   |
      | llm_enabled                | DOMAIN_FREE   | DONE      | DOMAIN_PAID   | DOMAIN_PAID   |
      | search_enabled             | DOMAIN_PAID   | DONE      | CONTACTS      | CONTACTS      |
      | search_enabled             | DOMAIN_PAID   | DONE      | VALIDATE_FREE | VALIDATE_FREE |
      | llm_enabled                | DOMAIN_PAID   | SKIPPED   | VALIDATE_FREE | VALIDATE_FREE |
      | nenhuma                    | CONTACTS      | DONE      | VALIDATE_FREE | VALIDATE_FREE |
      | nenhuma                    | CONTACTS      | SKIPPED   | VALIDATE_FREE | VALIDATE_FREE |
      | nenhuma                    | VALIDATE_FREE | DONE      | VALIDATE_PAID | nenhuma       |
      | search_enabled             | VALIDATE_FREE | DONE      | VALIDATE_PAID | nenhuma       |
      | email_verification_enabled | VALIDATE_FREE | DONE      | VALIDATE_PAID | VALIDATE_PAID |
      | email_verification_enabled | VALIDATE_FREE | SKIPPED   | VALIDATE_PAID | VALIDATE_PAID |
      | email_verification_enabled | VALIDATE_PAID | DONE      | nenhuma       | nenhuma       |

  @R7
  Cenário: o worker não consulta o estado da empresa para encadear
    Dado um job RUNNING com as opções search_enabled
    E uma empresa do lote com estado de domínio CONFIRMED e o item DOMAIN_FREE PENDING
    E que a etapa DOMAIN_FREE devolve DONE propondo a etapa DOMAIN_PAID
    Quando o worker processa o item DOMAIN_FREE da empresa
    Então a próxima etapa criada para a empresa é DOMAIN_PAID

  @R7
  Esquema do Cenário: empresa não ativa ou ausente do cadastro encerra sem nenhuma etapa paga
    Dado um job RUNNING com todas as opções pagas habilitadas
    E que a etapa REGISTRY marca a empresa como <elegibilidade> e não propõe etapa seguinte
    Quando o worker processa o job até o fim
    Então a empresa tem apenas o item REGISTRY
    E o job fica COMPLETED
    E nenhuma chamada paga foi registrada
    E nenhuma reserva de orçamento foi feita

    Exemplos:
      | elegibilidade   |
      | INELIGIBLE      |
      | NOT_IN_REGISTRY |

  @R7
  Cenário: etapa que falha de forma definitiva encerra a cadeia da empresa
    Dado um job gratuito RUNNING com uma empresa ativa
    E que a etapa DOMAIN_FREE falha de forma definitiva para a empresa
    Quando o worker processa o job até o fim
    Então nenhuma etapa posterior a DOMAIN_FREE foi criada para a empresa

  @R7 @lento
  Cenário: concluir a etapa e criar a seguinte é uma única operação
    Dado um job gratuito RUNNING com uma empresa ativa
    E que a gravação da etapa seguinte falha ao concluir a etapa REGISTRY
    Quando o worker processa o item REGISTRY da empresa
    Então o item REGISTRY não fica DONE
    E o item volta a ser executado depois que a posse expira

  @R8
  Cenário: empresas já iniciadas têm prioridade sobre empresas novas
    Dado MAX_COMPANY_CONCURRENCY igual a 1
    E um job gratuito RUNNING com as empresas "Alfa", "Beta" e "Gama" semeadas nessa ordem
    Quando o worker processa o job até o fim
    Então todas as etapas de "Alfa" terminam antes da etapa REGISTRY de "Beta"
    E todas as etapas de "Beta" terminam antes da etapa REGISTRY de "Gama"

  @R8
  Cenário: entre jobs ativos, a vez é alternada
    Dado MAX_COMPANY_CONCURRENCY igual a 1
    E dois jobs gratuitos RUNNING, "J1" e "J2", cada um com 3 empresas ativas
    Quando o worker executa 2 reservas seguidas
    Então a primeira reserva entrega um item de "J1" e a segunda um item de "J2"

  @R11
  Cenário: etapa dentro da validade termina como SKIPPED e a cadeia continua
    Dado um job gratuito RUNNING com uma empresa ativa
    E que a etapa REGISTRY devolve SKIPPED para a empresa, com o contador "registry.active" igual a 1
    Quando o worker processa o item REGISTRY da empresa
    Então o item REGISTRY fica SKIPPED
    E o contador "registry.active" do job vale 1
    E a próxima etapa criada para a empresa é DOMAIN_FREE

  @R11
  Cenário: segunda passada sobre o mesmo lote só processa o resíduo
    Dado um lote importado com 5 empresas ativas, já processado por um job gratuito COMPLETED
    E um novo job com verificação de e-mail habilitada sobre o mesmo lote
    E que as etapas gratuitas devolvem SKIPPED para todas as empresas
    Quando o worker processa o novo job até o fim
    Então os itens das etapas gratuitas do novo job ficam SKIPPED
    E apenas os itens VALIDATE_PAID ficam DONE
