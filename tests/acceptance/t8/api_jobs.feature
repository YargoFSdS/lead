# language: pt
@t8
Funcionalidade: Criação, estimativa, acompanhamento e cancelamento de jobs
  Para processar lotes com custo previsível
  Como operador do lote
  Quero criar jobs de forma idempotente, estimar antes de gastar, acompanhar e cancelar

  Contexto:
    Dado a API configurada com a chave "chave-de-teste-0123456789abcdef0123"
    E uma importação de empresas concluída "lote-A" com 5 empresas

  @R5
  Cenário: criar job devolve 202 sem esperar o lote
    Quando o cliente autenticado cria um job para "lote-A" com a chave de idempotência "pedido-001" e o corpo
      """
      {"max_companies": 5, "budget_usd": "20.00",
       "options": {"search_enabled": false, "llm_enabled": false, "email_verification_enabled": false}}
      """
    Então a resposta tem status 202
    E o corpo tem "status" igual a "QUEUED"
    E o cabeçalho "Location" aponta para "/api/v1/jobs/<job_id>"
    E existe 1 job no banco com status "QUEUED" e orçamento "20.00"
    E nenhum item de job foi processado durante a requisição
    E nenhum provedor foi chamado

  @R5
  Cenário: valores padrão do job
    Dado JOB_DEFAULT_BUDGET_USD configurado em "10.00"
    Quando o cliente autenticado cria um job para "lote-A" com a chave de idempotência "pedido-002" e o corpo
      """
      {}
      """
    Então a resposta tem status 202
    E o job criado tem orçamento "10.00"
    E o job criado tem as três opções pagas desligadas
    E o job criado não tem limite de empresas

  @R5
  Esquema do Cenário: corpo inválido não cria job
    Quando o cliente autenticado cria um job para "lote-A" com a chave de idempotência "pedido-003" e o campo <campo> igual a <valor>
    Então a resposta tem status 422
    E o corpo é um problema com código "API_VALIDATION_ERROR"
    E não existe job no banco

    Exemplos:
      | campo                    | valor     |
      | budget_usd               | "-1.00"   |
      | budget_usd               | "10.001"  |
      | budget_usd               | 10.5      |
      | budget_usd               | "abc"     |
      | max_companies            | 0         |
      | max_companies            | -5        |
      | estimate_only            | "talvez"  |
      | options.search_enabled   | "sim"     |
      | options.opcao_inventada  | true      |
      | campo_inventado          | 1         |

  @R5
  Cenário: importação inexistente
    Quando o cliente autenticado cria um job para a importação "00000000-0000-4000-8000-000000000000" com a chave de idempotência "pedido-004"
    Então a resposta tem status 404
    E o corpo é um problema com código "API_IMPORT_NOT_FOUND"
    E não existe job no banco

  @R5
  Cenário: importação que não é de empresas não aceita job
    Dado uma importação de decisões de revisão concluída "decisoes-A"
    Quando o cliente autenticado cria um job para "decisoes-A" com a chave de idempotência "pedido-005"
    Então a resposta tem status 409
    E o corpo é um problema com código "API_IMPORT_NOT_READY"

  @R6
  Cenário: repetir a mesma chave com o mesmo corpo devolve o mesmo job
    Dado o cliente autenticado criou um job para "lote-A" com a chave de idempotência "pedido-006"
    Quando o cliente autenticado repete a mesma requisição com a chave de idempotência "pedido-006"
    Então a resposta tem status 202
    E o "job_id" é o mesmo da primeira resposta
    E o cabeçalho "Idempotent-Replay" é "true"
    E existe 1 job no banco

  @R6
  Cenário: mesma chave com corpo diferente é conflito
    Dado o cliente autenticado criou um job para "lote-A" com a chave de idempotência "pedido-007" e orçamento "5.00"
    Quando o cliente autenticado cria um job para "lote-A" com a chave de idempotência "pedido-007" e orçamento "50.00"
    Então a resposta tem status 409
    E o corpo é um problema com código "API_IDEMPOTENCY_KEY_CONFLICT"
    E existe 1 job no banco com orçamento "5.00"

  @R6
  Esquema do Cenário: chave de idempotência ausente ou malformada
    Quando o cliente autenticado cria um job para "lote-A" com a chave de idempotência "<chave>"
    Então a resposta tem status 400
    E o corpo é um problema com código "<codigo>"
    E não existe job no banco

    Exemplos:
      | chave                     | codigo                    |
      | <ausente>                 | API_IDEMPOTENCY_KEY_REQUIRED  |
      | <vazia>                   | API_IDEMPOTENCY_KEY_INVALID   |
      | chave com espaço          | API_IDEMPOTENCY_KEY_INVALID   |
      | <129 caracteres>          | API_IDEMPOTENCY_KEY_INVALID   |
      | contato@empresa.example   | API_IDEMPOTENCY_KEY_INVALID   |

  @R6 @lento
  Cenário: requisições simultâneas com a mesma chave criam um único job
    Quando 10 requisições simultâneas criam um job para "lote-A" com a chave de idempotência "pedido-008"
    Então todas as respostas têm status 202
    E todas as respostas têm o mesmo "job_id"
    E existe 1 job no banco

  @R7 @custo
  Cenário: estimativa não executa nem persiste nada
    Dado o estimador fake devolve 5 empresas, 2 em "DOMAIN_PAID" e 9 em "VALIDATE_PAID", com total "0.05"
    Quando o cliente autenticado pede estimativa para "lote-A" sem chave de idempotência com as três opções pagas ligadas
    Então a resposta tem status 200
    E o corpo tem "companies" 5
    E o corpo tem "by_step" com "DOMAIN_PAID" 2 e "VALIDATE_PAID" 9
    E o corpo tem "estimated_cost_usd" com as chaves "search", "llm", "email_verification" e "total"
    E todos os valores de custo são textos com duas casas decimais
    E não existe job no banco
    E não existe item de job no banco
    E nenhum provedor foi chamado
    E nenhum uso de provedor foi registrado

  # Teste de leitura: os itens são gravados direto no banco pelo step. A combinação PENDING e WAITING_BUDGET
  # na mesma etapa paga não é estado que o worker produz (job pausado não guarda item pago PENDING, spec 07 R15);
  # aqui só se confere que a rota conta e devolve o que está gravado.
  # novo 2026-12-21
  @R8
  Cenário: progresso por etapa, custo e contadores
    Dado um job "job-1" em "RUNNING" para "lote-A" com orçamento "20.00", reservado "0.50" e gasto "1.25"
    E o job "job-1" tem os itens
      | step          | status  | quantidade |
      | REGISTRY      | DONE    | 5          |
      | DOMAIN_FREE   | DONE    | 3          |
      | DOMAIN_FREE   | RUNNING | 1          |
      | DOMAIN_PAID   | PENDING | 1          |
      | DOMAIN_PAID   | WAITING_BUDGET | 2   |
      | CONTACTS      | SKIPPED | 2          |
      | CONTACTS      | FAILED  | 1          |
    E o job "job-1" tem uso do provedor "brave" na operação "search" com 3 unidades, estimado "0.015" e real "0.015"
    Quando o cliente autenticado consulta o job "job-1"
    Então a resposta tem status 200
    E o corpo tem "status" igual a "RUNNING"
    E o corpo tem "budget_usd" "20.00", "reserved_usd" "0.50" e "spent_usd" "1.25"
    E o progresso de "DOMAIN_FREE" tem "DONE" 3 e "RUNNING" 1
    E o progresso de "DOMAIN_PAID" tem "PENDING" 1 e "WAITING_BUDGET" 2
    E o progresso de "VALIDATE_PAID" tem todos os status em 0
    E o progresso lista as seis etapas do pipeline
    E o custo por provedor tem "brave" / "search" com 3 unidades
    E o corpo tem o objeto "counters" do job

  @R8
  Cenário: job inexistente
    Quando o cliente autenticado consulta o job "00000000-0000-4000-8000-000000000000"
    Então a resposta tem status 404
    E o corpo é um problema com código "API_JOB_NOT_FOUND"

  @R9
  Esquema do Cenário: cancelar job ativo interrompe novas tarefas
    Dado um job "job-2" em "<estado>" para "lote-A"
    Quando o cliente autenticado cancela o job "job-2"
    Então a resposta tem status 200
    E o corpo tem "status" igual a "CANCELLED"
    E o job "job-2" está "CANCELLED" no banco

    Exemplos:
      | estado        |
      | QUEUED        |
      | RUNNING       |
      | PAUSED_BUDGET |

  @R9
  Cenário: cancelar duas vezes é idempotente
    Dado um job "job-3" em "CANCELLED" para "lote-A"
    Quando o cliente autenticado cancela o job "job-3"
    Então a resposta tem status 200
    E o corpo tem "status" igual a "CANCELLED"

  @R9
  Esquema do Cenário: job encerrado não pode ser cancelado
    Dado um job "job-4" em "<estado>" para "lote-A"
    Quando o cliente autenticado cancela o job "job-4"
    Então a resposta tem status 409
    E o corpo é um problema com código "API_JOB_NOT_CANCELLABLE"
    E o job "job-4" está "<estado>" no banco

    Exemplos:
      | estado                |
      | COMPLETED             |
      | COMPLETED_WITH_ERRORS |
      | FAILED                |

  @R9
  Cenário: cancelar job inexistente
    Quando o cliente autenticado cancela o job "00000000-0000-4000-8000-000000000000"
    Então a resposta tem status 404
    E o corpo é um problema com código "API_JOB_NOT_FOUND"
