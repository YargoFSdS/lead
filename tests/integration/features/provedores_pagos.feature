# language: pt
@f2
Funcionalidade: Ligação de provedores reais atrás de ALLOW_PAID_PROVIDERS
  Para nunca gastar por engano
  Como dono da operação
  Quero que um provedor real só seja usado com chave preenchida e autorização explícita

  @R6 @custo @seguranca
  Esquema do Cenário: escolha do adaptador conforme a configuração
    Dado <variavel_provedor> igual a "<provedor>"
    E a chave do provedor "<chave>"
    E ALLOW_PAID_PROVIDERS igual a "<allow>"
    Quando a aplicação monta os provedores
    Então <resultado>

    Exemplos:
      | variavel_provedor       | provedor        | chave      | allow | resultado                                                        |
      | SEARCH_PROVIDER         | fake            | vazia      | false | o provedor de busca é o fake                                     |
      | SEARCH_PROVIDER         | fake            | preenchida | true  | o provedor de busca é o fake                                     |
      | SEARCH_PROVIDER         | brave           | preenchida | true  | o provedor de busca é o adaptador Brave                          |
      | SEARCH_PROVIDER         | brave           | preenchida | false | a montagem falha com o erro "CONFIG_PAID_PROVIDER_NOT_ALLOWED"   |
      | SEARCH_PROVIDER         | brave           | vazia      | true  | a montagem falha com o erro "CONFIG_PAID_PROVIDER_NOT_ALLOWED"   |
      | LLM_PROVIDER            | openai          | preenchida | false | a montagem falha com o erro "CONFIG_PAID_PROVIDER_NOT_ALLOWED"   |
      | LLM_PROVIDER            | openai          | preenchida | true  | o matcher é o adaptador OpenAI                                   |
      | EMAIL_VERIFIER_PROVIDER | millionverifier | vazia      | true  | a montagem falha com o erro "CONFIG_PAID_PROVIDER_NOT_ALLOWED"   |
      | EMAIL_VERIFIER_PROVIDER | millionverifier | preenchida | true  | o verificador de e-mail é o adaptador MillionVerifier            |
      | SEARCH_PROVIDER         | inexistente     | preenchida | true  | a montagem falha por valor inválido em "search_provider"         |

  @R6 @seguranca
  Cenário: falha de montagem não mostra a chave
    Dado SEARCH_PROVIDER igual a "brave"
    E BRAVE_API_KEY igual a "segredo-ficticio-123456"
    E ALLOW_PAID_PROVIDERS igual a "false"
    Quando a aplicação monta os provedores
    Então a mensagem de erro não contém "segredo-ficticio-123456"
    E o log não contém "segredo-ficticio-123456"

  @R6 @custo
  Cenário: LLM_MODEL vazio impede o uso do provedor real de IA
    Dado LLM_PROVIDER igual a "openai" com chave preenchida e ALLOW_PAID_PROVIDERS igual a "true"
    E LLM_MODEL vazio
    Quando a aplicação monta os provedores
    Então a montagem falha com o erro "CONFIG_LLM_MODEL_REQUIRED"

  @R6 @R4 @custo @lento
  Cenário: adaptador real respeita orçamento e registra uso, com HTTP simulado
    Dado SEARCH_PROVIDER igual a "brave" com chave fictícia e ALLOW_PAID_PROVIDERS igual a "true"
    E as respostas HTTP da Brave simuladas com a fixture gravada da documentação oficial
    E o mundo sintético "mundo_100" importado e o cadastro da Receita sintético carregado
    Quando um job só com busca ligada e orçamento "0.05" roda até o worker ficar ocioso
    Então o número de requisições HTTP simuladas à Brave é igual ao número de linhas de "provider_usage" para "brave" na operação "search"
    E nenhuma linha de "provider_usage" do job fica com custo real nulo
    E "spent_usd" mais "reserved_usd" não passa de "0.05"
    E nenhuma linha do banco contém título, descrição ou URL vindos da resposta da busca que não sejam do domínio candidato visitado

  @R6 @custo @lento
  Esquema do Cenário: erro do provedor real não consome orçamento em dobro
    Dado SEARCH_PROVIDER igual a "brave" com chave fictícia e ALLOW_PAID_PROVIDERS igual a "true"
    E a Brave simulada responde <resposta> na primeira chamada e sucesso na seguinte
    Quando um job só com busca ligada roda para 1 empresa até o worker ficar ocioso
    Então a empresa termina a etapa "DOMAIN_PAID" com <tentativas> tentativas
    E cada tentativa tem 1 linha em "provider_usage", todas com custo real preenchido
    E "reserved_usd" é "0.00" ao final

    Exemplos:
      | resposta                         | tentativas |
      | 429 com Retry-After de 2 s       | 2          |
      | 503                              | 2          |
      | tempo esgotado                   | 2          |

  @R7 @pago
  Esquema do Cenário: fumaça com provedor real, uma chamada
    Dado as chaves reais presentes no ambiente e ALLOW_PAID_PROVIDERS igual a "true"
    Quando o teste de fumaça faz 1 chamada ao provedor "<provedor>" com o dado fictício "<entrada>"
    Então a resposta é convertida no tipo de domínio sem erro de validação
    E 1 linha de "provider_usage" é gravada com custo real maior ou igual a zero
    E nada da resposta bruta é gravado em banco ou log

    Exemplos:
      | provedor        | entrada                         |
      | brave           | "Empresa Exemplo Ltda" Niterói  |
      | openai          | dossiê sintético "golden_sintetico/dossie_01.json" |
      | millionverifier | contato@example.com             |
