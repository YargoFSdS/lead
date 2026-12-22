# language: pt
@f0
Funcionalidade: Configuração, tarifas e isolamento de rede
  Para que nenhum ambiente gaste dinheiro ou acesse a rede por engano
  Como dono do projeto
  Quero provedores pagos desligados por padrão, tarifas fora do código e testes sem rede

  @R9 @R27 @custo
  Cenário: sem chaves o ambiente sobe com fakes
    Dado a configuração padrão do arquivo .env.example
    Quando as dependências são compostas
    Então o provedor de busca é o fake
    E o matcher é o fake
    E o verificador de e-mail é o fake

  @R9 @custo
  Esquema do Cenário: provedor real exige chave e ALLOW_PAID_PROVIDERS
    Dado a variável "<variavel>" igual a "<provedor>"
    E a variável "<chave>" igual a "<valor_da_chave>"
    E a variável "ALLOW_PAID_PROVIDERS" igual a "<permitido>"
    Quando a configuração é carregada
    Então a configuração é recusada com o erro "CONFIG_PAID_PROVIDER_NOT_ALLOWED"

    Exemplos:
      | variavel                | provedor        | chave                   | valor_da_chave | permitido |
      | SEARCH_PROVIDER         | brave           | BRAVE_API_KEY           | chave-de-teste | false     |
      | SEARCH_PROVIDER         | brave           | BRAVE_API_KEY           |                | true      |
      | LLM_PROVIDER            | openai          | OPENAI_API_KEY          | chave-de-teste | false     |
      | LLM_PROVIDER            | openai          | OPENAI_API_KEY          |                | true      |
      | EMAIL_VERIFIER_PROVIDER | millionverifier | MILLIONVERIFIER_API_KEY | chave-de-teste | false     |
      | EMAIL_VERIFIER_PROVIDER | millionverifier | MILLIONVERIFIER_API_KEY |                | true      |

  @R9
  Cenário: provedor real com chave e permissão é aceito na configuração
    Dado a variável "SEARCH_PROVIDER" igual a "brave"
    E a variável "BRAVE_API_KEY" igual a "chave-de-teste"
    E a variável "ALLOW_PAID_PROVIDERS" igual a "true"
    Quando a configuração é carregada
    Então a configuração é aceita

  @R9 @seguranca
  Esquema do Cenário: produção exige segredos preenchidos
    Dado a variável "APP_ENV" igual a "production"
    E a variável "API_KEY" igual a "<api_key>"
    E a variável "SUPPRESSION_PEPPER" igual a "<pepper>"
    E a variável "CRAWLER_USER_AGENT" igual a "LeadIntelligenceBR/0.1 (+https://empresa.example/bot)"
    Quando a configuração é carregada
    Então a configuração é recusada com o erro "CONFIG_MISSING_SECRET"

    Exemplos:
      | api_key      | pepper       |
      |              | pepper-forte |
      | chave-da-api |              |

  @R9 @seguranca
  Cenário: segredos não aparecem na representação da configuração
    Dado a variável "API_KEY" igual a "segredo-da-api"
    Quando a configuração é carregada
    Então a representação textual da configuração não contém "segredo-da-api"

  @R10 @custo
  Cenário: custo vem da tarifa vigente na data
    Dado o arquivo de tarifas "f0/tariffs_teste.toml"
    Quando o custo de 1000 unidades de "search" do provedor "brave" é calculado em "2026-12-21"
    Então o custo calculado é "5.000000"

  @R10 @custo
  Cenário: tarifa antiga vale para data antiga
    Dado o arquivo de tarifas "f0/tariffs_teste.toml"
    Quando o custo de 1000 unidades de "search" do provedor "brave" é calculado em "2026-06-30"
    Então o custo calculado é "3.000000"

  @R10 @custo
  Cenário: operação sem tarifa não pode ser cobrada
    Dado o arquivo de tarifas "f0/tariffs_teste.toml"
    Quando o custo de 1 unidades de "search" do provedor "desconhecido" é calculado em "2026-12-21"
    Então o cálculo falha com o erro "TARIFF_NOT_FOUND"

  @R25 @seguranca
  Cenário: teste não alcança a rede
    Quando um teste tenta abrir uma conexão TCP com "203.0.113.10" na porta 80
    Então a conexão é bloqueada pelo ambiente de teste

  @R25 @seguranca
  Cenário: teste não resolve nomes na rede
    Quando um teste tenta resolver o nome "empresa.example" pelo DNS do sistema
    Então a resolução é bloqueada pelo ambiente de teste

  @R24 @custo
  Cenário: fakes de provedores pagos não fabricam fatos por padrão
    Quando os fakes são consultados sem nenhuma configuração de cenário
    Então a busca fake devolve 0 resultados
    E o matcher fake devolve REVIEW_REQUIRED para todo candidato
    E o verificador fake devolve UNKNOWN
    E cada fake registrou exatamente 1 chamada

  # novo 2026-12-21 ADR-0006
  @R9 @seguranca
  Cenário: produção recusa pepper fraco
    Dado a variável "APP_ENV" igual a "production"
    E a variável "API_KEY" igual a "chave-da-api"
    E a variável "SUPPRESSION_PEPPER" igual a "pepper-curto"
    E a variável "CRAWLER_USER_AGENT" igual a "LeadIntelligenceBR/0.1 (+https://empresa.example/bot)"
    Quando a configuração é carregada
    Então a configuração é recusada com o erro "CONFIG_WEAK_SECRET"

  # novo 2026-12-21 ADR-0006
  @R25 @seguranca
  Cenário: teste com banco liberado não envia datagrama para fora
    Quando um teste com banco liberado tenta enviar um datagrama UDP para "203.0.113.10" na porta 53
    Então o envio é bloqueado pelo ambiente de teste

  # novo 2026-12-21 ADR-0006
  @R24 @custo
  Cenário: consumo de duas requisições do mesmo bloco é somado
    Dado uma cobrança aberta do provedor "brave" para a operação "search"
    Quando o consumo de 0 unidades com http_status 503 é informado
    E o consumo de 1 unidades com http_status 200 é informado
    Então o consumo registrado é de 1 unidades
    E o metadado "http_status" registrado é 200

  # novo 2026-12-21 ADR-0006
  @R24 @custo
  Cenário: consumo informado depois da liquidação é recusado
    Dado uma cobrança aberta do provedor "brave" para a operação "search"
    Quando o consumo de 1 unidades com http_status 200 é informado
    E a cobrança é liquidada
    E o consumo de 5 unidades com http_status 200 é informado
    Então o informe é recusado
    E o consumo registrado é de 1 unidades

  # novo 2026-12-21 ADR-0006
  @R24 @custo
  Cenário: metadado fora da lista não é aceito
    Dado uma cobrança aberta do provedor "brave" para a operação "search"
    Quando o metadado "query" com valor "empresa exemplo" é informado
    Então o informe é recusado
    E a mensagem do erro não contém "empresa exemplo"
