# language: pt
@t6
Funcionalidade: Verificação paga de e-mail
  Para pagar por entregabilidade só quando vale a pena
  Como operador do lote
  Quero uma única verificação por valor, com custo reservado antes e liquidado depois

  Contexto:
    Dado a empresa "Exemplo Ltda" ativa no cadastro
    E um job com verificação de e-mail habilitada e orçamento de "1.00" dólar
    E a tarifa de verificação de e-mail de "0.0039" dólar por unidade

  @R13 @R15 @R16 @custo
  Cenário: e-mail aprovado na fase gratuita é verificado uma vez
    Dado o e-mail "contato@exemplo.example" da empresa aprovado na fase gratuita
    E o verificador responde DELIVERABLE cobrável para "contato@exemplo.example"
    Quando a etapa VALIDATE_PAID roda para a empresa
    Então a verificação do e-mail "contato@exemplo.example" fica DELIVERABLE
    E a verificação registra o provedor e a data, e expira em EMAIL_CHECK_TTL_DAYS dias
    E o verificador foi chamado 1 vez
    E o custo de "0.0039" foi reservado antes da chamada e liquidado depois dela
    E o uso do provedor registra 1 unidade com custo real "0.0039"

  @R13 @custo
  Esquema do Cenário: quem não passou pela fase gratuita não é enviado ao provedor
    Dado o contato de e-mail "contato@exemplo.example" da empresa com verificação <estado>
    Quando a etapa VALIDATE_PAID roda para a empresa
    Então o verificador não foi chamado
    E nenhuma reserva de orçamento foi feita
    E a verificação do e-mail "contato@exemplo.example" continua <estado>

    Exemplos:
      | estado         |
      | SYNTAX_INVALID |
      | DOMAIN_INVALID |

  @R13 @custo
  Cenário: contato sem verificação gratuita registrada não é enviado ao provedor
    Dado o contato de e-mail "contato@exemplo.example" da empresa
    Quando a etapa VALIDATE_PAID roda para a empresa
    Então o verificador não foi chamado
    E não existe verificação para o e-mail "contato@exemplo.example"

  @R13 @custo
  Cenário: job sem verificação de e-mail habilitada não gasta
    Dado um job gratuito em execução para a empresa
    E o e-mail "contato@exemplo.example" da empresa aprovado na fase gratuita
    Quando a etapa VALIDATE_PAID roda para a empresa nesse job
    Então a etapa termina como SKIPPED
    E o verificador não foi chamado

  @R11 @custo
  Esquema do Cenário: resultado dentro da validade não é pago de novo
    Dado o contato de e-mail "contato@exemplo.example" da empresa
    E a verificação <estado> do e-mail "contato@exemplo.example" feita há 30 dias
    Quando a etapa VALIDATE_PAID roda para a empresa
    Então a etapa termina como SKIPPED
    E o verificador não foi chamado
    E nenhuma reserva de orçamento foi feita

    Exemplos:
      | estado        |
      | DELIVERABLE   |
      | UNDELIVERABLE |
      | CATCH_ALL     |
      | UNKNOWN       |

  @R11 @custo
  Cenário: o mesmo valor em duas empresas processadas ao mesmo tempo é pago uma vez
    Dado a empresa "Filial Dois Ltda" ativa no cadastro, com o contato de e-mail "contato@exemplo.example"
    E o e-mail "contato@exemplo.example" da empresa aprovado na fase gratuita
    E o verificador responde DELIVERABLE cobrável para "contato@exemplo.example"
    Quando a etapa VALIDATE_PAID roda ao mesmo tempo para as duas empresas
    Então o verificador foi chamado 1 vez
    E existe uma única verificação para o e-mail "contato@exemplo.example"

  # novo 2026-12-21 ADR-0005
  @R11 @R13 @custo
  Cenário: e-mail do cadastro da Receita aprovado na fase gratuita é verificado e pago uma vez
    Dado o e-mail "cadastro@exemplo.example" da empresa, vindo do cadastro da Receita, aprovado na fase gratuita
    E o verificador responde DELIVERABLE cobrável para "cadastro@exemplo.example"
    Quando a etapa VALIDATE_PAID roda para a empresa
    Então a verificação do e-mail "cadastro@exemplo.example" fica DELIVERABLE
    E o verificador foi chamado 1 vez
    E o uso do provedor registra 1 unidade com custo real "0.0039"

  # novo 2026-12-21 ADR-0005
  @R11 @custo
  Cenário: valor vindo da Receita que outra empresa já verificou não é pago de novo
    Dado a empresa "Filial Dois Ltda" ativa no cadastro, com o contato de e-mail "contato@exemplo.example"
    E o contato de e-mail "contato@exemplo.example" da empresa vindo do cadastro da Receita
    E a verificação DELIVERABLE do e-mail "contato@exemplo.example" feita há 30 dias
    Quando a etapa VALIDATE_PAID roda para a empresa
    Então a etapa termina como SKIPPED
    E o verificador não foi chamado
    E nenhuma reserva de orçamento foi feita

  @R12 @privacidade @custo
  Cenário: valor suprimido depois da fase gratuita não é enviado ao provedor
    Dado o e-mail "bloqueado@exemplo.example" da empresa aprovado na fase gratuita
    E o e-mail "bloqueado@exemplo.example" na lista de supressão
    Quando a etapa VALIDATE_PAID roda para a empresa
    Então o verificador não foi chamado
    E nenhuma reserva de orçamento foi feita
    E o contador "email.suppressed_skipped" do resultado vale 1

  @R14 @R16 @custo
  Cenário: catch-all marca o domínio e nunca vira entregável
    Dado o e-mail "contato@pegatudo.example" da empresa aprovado na fase gratuita
    E o verificador responde CATCH_ALL não cobrável para "contato@pegatudo.example"
    Quando a etapa VALIDATE_PAID roda para a empresa
    Então a verificação do e-mail "contato@pegatudo.example" fica CATCH_ALL
    E a verificação não fica DELIVERABLE
    E o domínio "pegatudo.example" fica marcado como catch-all
    E o uso do provedor registra 0 unidades cobradas com custo real "0"

  @R14 @custo
  Cenário: domínio já conhecido como catch-all não consome novas verificações
    Dado o domínio "pegatudo.example" marcado como catch-all
    E os e-mails "vendas@pegatudo.example" e "rh@pegatudo.example" da empresa aprovados na fase gratuita
    Quando a etapa VALIDATE_PAID roda para a empresa
    Então as verificações dos e-mails "vendas@pegatudo.example" e "rh@pegatudo.example" ficam CATCH_ALL
    E o verificador não foi chamado
    E nenhuma reserva de orçamento foi feita

  @R14 @custo
  Cenário: no mesmo lote, o primeiro catch-all poupa os demais endereços do domínio
    Dado os e-mails "a@pegatudo.example", "b@pegatudo.example" e "c@pegatudo.example" da empresa aprovados na fase gratuita
    E o verificador responde CATCH_ALL não cobrável para qualquer endereço de "pegatudo.example"
    Quando a etapa VALIDATE_PAID roda para a empresa
    Então o verificador foi chamado 1 vez
    E as verificações dos e-mails "a@pegatudo.example", "b@pegatudo.example" e "c@pegatudo.example" ficam CATCH_ALL

  # novo 2026-12-22 (auditoria, D6-2)
  @R14 @R10 @custo
  Cenário: marca de catch-all com verificação de domínio vencida não é usada como atalho
    Dado o domínio "pegatudo.example" marcado como catch-all há 91 dias
    E DOMAIN_TTL_DAYS é 90
    E o e-mail "vendas@pegatudo.example" da empresa aprovado na fase gratuita
    E o verificador responde DELIVERABLE cobrável para "vendas@pegatudo.example"
    Quando a etapa VALIDATE_PAID roda para a empresa
    Então o verificador foi chamado 1 vez
    E a verificação do e-mail "vendas@pegatudo.example" fica DELIVERABLE
    E o contador "email.catch_all_cached" do resultado vale 0

  # novo 2026-12-22 (auditoria, D6-1)
  @R16 @R12 @privacidade @custo
  Cenário: valor suprimido entre a chamada paga e a gravação não é gravado nem contado como verificado
    Dado o e-mail "contato@exemplo.example" da empresa aprovado na fase gratuita
    E o verificador responde DELIVERABLE cobrável para "contato@exemplo.example"
    E o e-mail "contato@exemplo.example" entra na lista de supressão durante a chamada ao verificador
    Quando a etapa VALIDATE_PAID roda para a empresa
    Então a etapa termina como DONE
    E a verificação do e-mail "contato@exemplo.example" continua NOT_CHECKED
    E o contador "email.status.deliverable" do resultado vale 0
    E o contador "email.suppressed_skipped" do resultado vale 1
    E o texto "contato@exemplo.example" não aparece no log
    E nenhuma reserva fica aberta

  @R16
  Esquema do Cenário: resultado do provedor vira estado do contato
    Dado o e-mail "contato@exemplo.example" da empresa aprovado na fase gratuita
    E o verificador responde <resultado> para "contato@exemplo.example"
    Quando a etapa VALIDATE_PAID roda para a empresa
    Então a verificação do e-mail "contato@exemplo.example" fica <estado>

    Exemplos:
      | resultado     | estado        |
      | DELIVERABLE   | DELIVERABLE   |
      | UNDELIVERABLE | UNDELIVERABLE |
      | CATCH_ALL     | CATCH_ALL     |
      | UNKNOWN       | UNKNOWN       |

  @R15 @custo
  Cenário: sem saldo, nenhuma chamada paga acontece e o que já foi feito fica salvo
    Dado um job com verificação de e-mail habilitada e orçamento de "0.0039" dólar
    E os e-mails "a@exemplo.example" e "b@outro.example" da empresa aprovados na fase gratuita
    E o verificador responde DELIVERABLE cobrável para qualquer endereço
    Quando a etapa VALIDATE_PAID roda para a empresa nesse job
    Então o verificador foi chamado 1 vez
    E a verificação do e-mail "a@exemplo.example" fica DELIVERABLE
    E a verificação do e-mail "b@outro.example" continua NOT_CHECKED
    E a etapa falha com o erro "BUDGET_EXCEEDED"

  @R15 @custo
  Cenário: resultado não cobrado devolve a reserva
    Dado o e-mail "contato@exemplo.example" da empresa aprovado na fase gratuita
    E o verificador responde UNKNOWN não cobrável para "contato@exemplo.example"
    Quando a etapa VALIDATE_PAID roda para a empresa
    Então a verificação do e-mail "contato@exemplo.example" fica UNKNOWN
    E nenhuma reserva fica aberta
    E o valor gasto no orçamento é "0"

  @R17
  Esquema do Cenário: falha temporária do provedor libera a reserva e pede nova tentativa
    Dado o e-mail "contato@exemplo.example" da empresa aprovado na fase gratuita
    E o verificador falha com <falha> para "contato@exemplo.example"
    Quando a etapa VALIDATE_PAID roda para a empresa
    Então a verificação do e-mail "contato@exemplo.example" fica TEMPORARY_ERROR
    E a verificação já nasce expirada
    E nenhuma reserva fica aberta
    E o valor gasto no orçamento é "0"
    E a etapa pede nova tentativa com o código "<codigo>"

    Exemplos:
      | falha                          | codigo                     |
      | tempo esgotado                 | EMAIL_VERIFIER_TIMEOUT     |
      | limite de requisições (429)    | EMAIL_VERIFIER_RATE_LIMIT  |
      | erro do servidor (503)         | EMAIL_VERIFIER_UNAVAILABLE |

  @R17
  Cenário: limite de requisições repassa o Retry-After
    Dado o e-mail "contato@exemplo.example" da empresa aprovado na fase gratuita
    E o verificador falha com limite de requisições e Retry-After de 30 segundos
    Quando a etapa VALIDATE_PAID roda para a empresa
    Então a etapa pede nova tentativa em pelo menos 30 segundos
    E as chamadas ao provedor do verificador ficam adiadas por 30 segundos

  @R17
  Cenário: nova tentativa retoma o valor que ficou em erro temporário
    Dado o contato de e-mail "contato@exemplo.example" da empresa
    E a verificação TEMPORARY_ERROR do provedor para o e-mail "contato@exemplo.example"
    E o verificador responde DELIVERABLE cobrável para "contato@exemplo.example"
    Quando a etapa VALIDATE_PAID roda para a empresa
    Então a verificação do e-mail "contato@exemplo.example" fica DELIVERABLE

  @R17
  Cenário: recusa definitiva do provedor não é repetida
    Dado o e-mail "contato@exemplo.example" da empresa aprovado na fase gratuita
    E o verificador recusa a chamada de forma definitiva
    Quando a etapa VALIDATE_PAID roda para a empresa
    Então a etapa falha com o erro "EMAIL_VERIFIER_REJECTED"
    E nenhuma reserva fica aberta
    E a verificação do e-mail "contato@exemplo.example" continua NOT_CHECKED

  @R18 @seguranca
  Esquema do Cenário: adaptador MillionVerifier traduz a resposta documentada
    Dado a resposta gravada "<fixture>" do MillionVerifier para "contato@exemplo.example"
    Quando o adaptador MillionVerifier verifica "contato@exemplo.example"
    Então o resultado tem estado <estado>
    E o adaptador informa <unidades> unidade cobrada

    Exemplos:
      | fixture             | estado          | unidades |
      | ok.json             | DELIVERABLE     | 1        |
      | catch_all.json      | CATCH_ALL       | 0        |
      | unknown.json        | UNKNOWN         | 0        |
      | disposable.json     | UNDELIVERABLE   | 1        |
      | invalid.json        | UNDELIVERABLE   | 1        |
      | error_result.json   | TEMPORARY_ERROR | 0        |
      | resultado_novo.json | UNKNOWN         | 1        |

  @R18 @seguranca
  Cenário: a chave do provedor e o endereço nunca vão para o log
    Dado a resposta gravada "ok.json" do MillionVerifier para "contato@exemplo.example"
    Quando o adaptador MillionVerifier verifica "contato@exemplo.example"
    Então a requisição foi um GET para "https://api.millionverifier.com/api/v3" com os parâmetros "api", "email" e "timeout"
    E a chave de API não aparece no log
    E o texto "contato@exemplo.example" não aparece no log

  @R18 @seguranca
  Cenário: resposta malformada do provedor não vira estado inventado
    Dado a resposta gravada "malformada.json" do MillionVerifier para "contato@exemplo.example"
    Quando o adaptador MillionVerifier verifica "contato@exemplo.example"
    Então o adaptador falha de forma temporária com o código "EMAIL_VERIFIER_BAD_RESPONSE"

  @R18 @seguranca
  Esquema do Cenário: falha da chamada vira o erro de provedor da classe certa
    Dado que o MillionVerifier responde com <resposta>
    Quando o adaptador MillionVerifier verifica "contato@exemplo.example"
    Então o adaptador levanta <classe> com o código "<codigo>"

    Exemplos:
      | resposta         | classe                   | codigo                     |
      | tempo esgotado   | ProviderTimeoutError     | EMAIL_VERIFIER_TIMEOUT     |
      | HTTP 429         | ProviderRateLimitedError | EMAIL_VERIFIER_RATE_LIMIT  |
      | HTTP 503         | ProviderTemporaryError   | EMAIL_VERIFIER_UNAVAILABLE |
      | HTTP 401         | ProviderAuthError        | EMAIL_VERIFIER_AUTH        |
      | HTTP 400         | ProviderPermanentError   | EMAIL_VERIFIER_REJECTED    |
