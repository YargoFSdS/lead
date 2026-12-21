# language: pt
@t7
Funcionalidade: Novas tentativas e erros definitivos
  Para atravessar falhas passageiras sem insistir no que não tem conserto
  Como operador do lote
  Quero retry exponencial com jitter, respeito ao Retry-After e no máximo 3 tentativas

  Contexto:
    Dado um job gratuito RUNNING com uma empresa ativa
    E RETRY_BASE_SECONDS igual a 2 e RETRY_MAX_SECONDS igual a 300
    E o relógio e o gerador aleatório controlados pelo teste

  @R9
  Esquema do Cenário: o intervalo cresce de forma exponencial, com jitter limitado
    Dado que a etapa REGISTRY falha de forma temporária na tentativa <tentativa>
    Quando o worker processa o item REGISTRY da empresa
    Então o item volta a PENDING com o código "PROVIDER_TEMPORARY"
    E a nova tentativa fica agendada entre <minimo> e <maximo> segundos à frente
    E o contador "worker.retries" do job aumenta em 1

    Exemplos:
      | tentativa | minimo | maximo |
      | 1         | 2      | 4      |
      | 2         | 4      | 6      |

  @R9
  Cenário: item agendado para o futuro não é reservado antes da hora
    Dado o item REGISTRY PENDING com nova tentativa agendada para daqui a 10 segundos
    Quando uma tarefa reserva itens
    Então a reserva devolve 0 itens

  @R9
  Cenário: item agendado é reservado quando a hora chega
    Dado o item REGISTRY PENDING com nova tentativa agendada para daqui a 10 segundos
    E o relógio avança 11 segundos
    Quando uma tarefa reserva itens
    Então a reserva devolve 1 item

  @R9
  Cenário: Retry-After maior que o intervalo calculado é respeitado
    Dado que a etapa REGISTRY falha de forma temporária pedindo Retry-After de 60 segundos
    Quando o worker processa o item REGISTRY da empresa
    Então a nova tentativa fica agendada para pelo menos 60 segundos à frente

  @R9
  Cenário: Retry-After abusivo é limitado
    Dado que a etapa REGISTRY falha de forma temporária pedindo Retry-After de 86400 segundos
    Quando o worker processa o item REGISTRY da empresa
    Então a nova tentativa fica agendada para no máximo RETRY_AFTER_MAX_SECONDS segundos à frente

  @R9
  Cenário: a terceira falha temporária é a última
    Dado que a etapa REGISTRY sempre falha de forma temporária com o código "PROVIDER_TEMPORARY"
    Quando o worker processa o job até o fim
    Então a etapa REGISTRY foi executada 3 vezes para a empresa
    E o item fica FAILED com o código "PROVIDER_TEMPORARY"
    E o job fica COMPLETED_WITH_ERRORS

  @R9
  Cenário: sucesso na segunda tentativa segue a cadeia normalmente
    Dado que a etapa REGISTRY falha de forma temporária só na primeira tentativa
    Quando o worker processa o job até o fim
    Então o item REGISTRY fica DONE com 2 tentativas contadas
    E a próxima etapa criada para a empresa é DOMAIN_FREE

  @R10
  Cenário: erro definitivo não é repetido
    Dado que a etapa REGISTRY falha de forma definitiva com o código "REGISTRY_RECORD_INVALID"
    Quando o worker processa o job até o fim
    Então a etapa REGISTRY foi executada 1 vez para a empresa
    E o item fica FAILED com o código "REGISTRY_RECORD_INVALID"
    E o job fica COMPLETED_WITH_ERRORS
    E o contador "worker.retries" do job vale 0

  @R10 @privacidade
  Cenário: exceção inesperada vira erro definitivo sem vazar a mensagem
    Dado que a etapa REGISTRY lança uma exceção inesperada cuja mensagem contém "contato@exemplo.example"
    Quando o worker processa o job até o fim
    Então o item fica FAILED com o código "UNEXPECTED"
    E a etapa REGISTRY foi executada 1 vez para a empresa
    E o texto "contato@exemplo.example" não aparece no log
    E o worker continua processando outros itens

  @R10
  Cenário: código de erro fora do padrão é trocado antes de ser gravado
    Dado que a etapa REGISTRY falha de forma definitiva com o código "codigo invalido!"
    Quando o worker processa o job até o fim
    Então o item fica FAILED com o código "WORKER_INVALID_ERROR_CODE"

  @R10
  Cenário: etapa sem handler registrado falha de forma definitiva
    Dado que não há handler registrado para a etapa REGISTRY
    Quando o worker processa o job até o fim
    Então o item fica FAILED com o código "WORKER_HANDLER_NOT_REGISTERED"

  @R21
  Esquema do Cenário: 429 e tempo esgotado são contados pela classe do erro, não pelo código
    Dado que a etapa REGISTRY falha com <classe> e o código "<codigo>"
    Quando o worker processa o item REGISTRY da empresa
    Então o contador "<contador>" do job aumenta em <aumento>

    Exemplos:
      | classe                   | codigo                    | contador            | aumento |
      | ProviderRateLimitedError | EMAIL_VERIFIER_RATE_LIMIT | worker.rate_limited | 1       |
      | ProviderRateLimitedError | PROVIDER_RATE_LIMITED     | worker.rate_limited | 1       |
      | ProviderTimeoutError     | EMAIL_VERIFIER_TIMEOUT    | worker.timeouts     | 1       |
      | ProviderTimeoutError     | PROVIDER_TIMEOUT          | worker.timeouts     | 1       |
      | RetryableError           | SEARCH_RATE_LIMIT         | worker.rate_limited | 0       |
      | RetryableError           | FETCH_TIMEOUT             | worker.timeouts     | 0       |
