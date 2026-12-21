# language: pt
@t7 @custo
Funcionalidade: Estimativa antes de gastar
  Para decidir a passada paga com o preço na mão
  Como dono do orçamento
  Quero a contagem por etapa paga e o custo estimado, sem executar nada

  Contexto:
    Dado as tarifas vigentes:
      | provedor        | operação     | custo por unidade |
      | brave           | search       | 0.0050            |
      | openai          | match        | 0.0010            |
      | millionverifier | verify       | 0.0039            |
    E os provedores configurados "brave" para busca, "openai" para IA e "millionverifier" para verificação de e-mail
    E um lote importado com:
      | empresas | elegibilidade | estado de domínio |
      | 4        | ELIGIBLE      | FREE_EXHAUSTED    |
      | 2        | ELIGIBLE      | REVIEW_REQUIRED   |
      | 3        | ELIGIBLE      | CONFIRMED         |
      | 5        | INELIGIBLE    | PENDING           |
      | 1        | NOT_IN_REGISTRY | PENDING         |
    E 10 e-mails distintos aprovados na fase gratuita, pertencentes às empresas elegíveis do lote

  @R17
  Cenário: estimativa com todas as opções pagas
    Quando a estimativa é pedida com busca, IA e verificação de e-mail habilitadas
    Então a estimativa informa 15 empresas
    E a estimativa por etapa é DOMAIN_PAID 6 e VALIDATE_PAID 10
    E o custo estimado de busca é "0.02"
    E o custo estimado de IA é "0.01"
    E o custo estimado de verificação de e-mail é "0.04"
    E o custo estimado total é "0.07"
    E as premissas incluem "1 busca por empresa" e "tarifas de config/tariffs.toml"

  @R17
  Cenário: estimativa não executa nem grava nada
    Quando a estimativa é pedida com busca, IA e verificação de e-mail habilitadas
    Então nenhum job foi criado
    E nenhum item de job foi criado
    E nenhuma chamada paga foi registrada
    E nenhuma reserva de orçamento foi feita

  @R17
  Cenário: opção desligada não entra na conta
    Quando a estimativa é pedida apenas com verificação de e-mail habilitada
    Então a estimativa por etapa é DOMAIN_PAID 0 e VALIDATE_PAID 10
    E o custo estimado de busca é "0.00"
    E o custo estimado de IA é "0.00"
    E o custo estimado total é "0.04"

  @R17
  Cenário: passada gratuita custa zero
    Quando a estimativa é pedida sem nenhuma opção paga
    Então a estimativa por etapa é DOMAIN_PAID 0 e VALIDATE_PAID 0
    E o custo estimado total é "0.00"

  @R17
  Cenário: e-mail já verificado dentro da validade ou em domínio catch-all não é contado
    Dado que 2 dos e-mails já têm verificação DELIVERABLE dentro da validade
    E que 3 dos e-mails são de um domínio marcado como catch-all
    Quando a estimativa é pedida apenas com verificação de e-mail habilitada
    Então a estimativa por etapa é DOMAIN_PAID 0 e VALIDATE_PAID 5

  @R17
  Cenário: o mesmo e-mail em várias empresas é contado uma vez
    Dado que 1 dos e-mails também pertence a outras 3 empresas elegíveis do lote
    Quando a estimativa é pedida apenas com verificação de e-mail habilitada
    Então a estimativa por etapa é DOMAIN_PAID 0 e VALIDATE_PAID 10

  @R17
  Cenário: a estimativa respeita max_companies na ordem da semeadura
    Quando a estimativa é pedida com busca habilitada e max_companies igual a 5
    Então a estimativa informa 5 empresas
    E a contagem de DOMAIN_PAID considera apenas as 5 primeiras empresas na ordem de raiz de CNPJ

  @R17
  Cenário: lote que ainda não passou pela fase gratuita é estimado pelo teto
    Dado um lote importado com 8 empresas de elegibilidade PENDING e estado de domínio PENDING
    Quando a estimativa é pedida com busca habilitada para esse lote
    Então a estimativa por etapa é DOMAIN_PAID 8 e VALIDATE_PAID 0
    E as premissas incluem "8 empresas ainda sem passada gratuita contadas como busca (teto)"

  @R18
  Cenário: sem tarifa vigente não há estimativa
    Dado que não há tarifa vigente para "brave"/"search"
    Quando a estimativa é pedida com busca habilitada
    Então a estimativa falha com o código "TARIFF_NOT_FOUND"
