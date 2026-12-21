# language: pt
@t8
Funcionalidade: Autenticação por chave e formato padronizado de erro
  Para que só o operador autorizado acione o sistema e nenhum erro vaze dados
  Como dono da operação
  Quero que toda rota de negócio exija a chave de API e que todo erro siga o mesmo formato

  Contexto:
    Dado a API configurada com a chave "chave-de-teste-0123456789abcdef0123"

  @R1 @seguranca
  Esquema do Cenário: rota protegida recusa requisição sem chave válida
    Quando o cliente chama "<metodo>" em "<rota>" com a chave "<chave>"
    Então a resposta tem status 401
    E o corpo é um problema com código "API_UNAUTHORIZED"
    E o corpo do problema é idêntico ao de qualquer outra recusa de autenticação
    E nenhuma linha foi criada ou alterada no banco

    Exemplos:
      | metodo | rota                                | chave                                 |
      | POST   | /api/v1/imports                     | <ausente>                             |
      | POST   | /api/v1/jobs                        | <ausente>                             |
      | GET    | /api/v1/jobs/<uuid-qualquer>        | chave-errada                          |
      | POST   | /api/v1/jobs/<uuid-qualquer>/cancel | <vazia>                               |
      | POST   | /api/v1/exports                     | chave-de-teste-0123456789abcdef012    |
      | POST   | /api/v1/privacy/suppressions        | chave-de-teste-0123456789abcdef0123x  |
      | POST   | /api/v1/privacy/suppressions        | CHAVE-DE-TESTE-0123456789ABCDEF0123   |

  @R1 @seguranca
  Cenário: chave de API não configurada recusa tudo
    Dado a API configurada com a chave ""
    Quando o cliente chama "POST" em "/api/v1/jobs" com a chave ""
    Então a resposta tem status 401
    E o corpo é um problema com código "API_UNAUTHORIZED"

  @R1 @seguranca
  Cenário: a chave recebida nunca aparece no log
    Quando o cliente chama "POST" em "/api/v1/jobs" com a chave "chave-errada-que-nao-pode-vazar"
    Então a resposta tem status 401
    E o texto "chave-errada-que-nao-pode-vazar" não aparece no log
    E o log registra o evento "api.auth_failed" com o identificador da requisição

  @R2
  Cenário: todo erro segue o formato de problema
    Quando o cliente autenticado chama "GET" em "/api/v1/jobs/nao-e-um-uuid"
    Então a resposta tem status 422
    E o cabeçalho "Content-Type" é "application/problem+json"
    E o corpo tem os campos "type", "title", "status", "code" e "request_id"
    E o campo "type" é "urn:leadbr:error:API_VALIDATION_ERROR"
    E o cabeçalho "X-Request-ID" é igual ao campo "request_id"

  @R2 @privacidade
  Cenário: erro de validação não devolve o valor enviado
    Quando o cliente autenticado envia a "/api/v1/privacy/suppressions" o corpo
      """
      {"type": "EMAIL", "value": "contato@empresa-alfa.example", "reason": "MOTIVO_INEXISTENTE"}
      """
    Então a resposta tem status 422
    E o corpo é um problema com código "API_VALIDATION_ERROR"
    E a lista "errors" aponta o campo "reason"
    E o texto "contato@empresa-alfa.example" não aparece no corpo da resposta
    E o texto "contato@empresa-alfa.example" não aparece no log

  @R2
  Esquema do Cenário: erros de protocolo também são problemas
    Quando o cliente autenticado chama "<metodo>" em "<rota>"
    Então a resposta tem status <status>
    E o corpo é um problema com código "<codigo>"

    Exemplos:
      | metodo | rota                      | status | codigo             |
      | GET    | /api/v1/rota-inexistente  | 404    | API_NOT_FOUND          |
      | DELETE | /api/v1/jobs              | 405    | API_METHOD_NOT_ALLOWED |

  @R2 @seguranca
  Cenário: erro interno não expõe detalhe da exceção
    Dado o repositório de jobs falha com a exceção "senha=segredo-interno host=10.0.0.5"
    Quando o cliente autenticado chama "GET" em "/api/v1/jobs/<uuid-qualquer>"
    Então a resposta tem status 500
    E o corpo é um problema com código "API_INTERNAL_ERROR"
    E o texto "segredo-interno" não aparece no corpo da resposta
    E o texto "10.0.0.5" não aparece no corpo da resposta

  @R3
  Cenário: health responde sem chave quando o banco está acessível
    Quando o cliente chama "GET" em "/api/v1/health" com a chave "<ausente>"
    Então a resposta tem status 200
    E o corpo JSON é exatamente
      """
      {"status": "ok", "database": "ok"}
      """

  @R3
  Cenário: health indica banco indisponível sem detalhar o erro
    Dado o banco de dados está inacessível
    Quando o cliente chama "GET" em "/api/v1/health" com a chave "<ausente>"
    Então a resposta tem status 503
    E o corpo JSON é exatamente
      """
      {"status": "degraded", "database": "error"}
      """

  @R10 @seguranca
  Esquema do Cenário: documentação OpenAPI só existe fora de produção
    Dado a aplicação criada com APP_ENV "<ambiente>"
    Quando o cliente chama "GET" em "<rota>" com a chave "<ausente>"
    Então a resposta tem status <status>

    Exemplos:
      | ambiente    | rota          | status |
      | development | /docs         | 200    |
      | development | /openapi.json | 200    |
      | production  | /docs         | 404    |
      | production  | /redoc        | 404    |
      | production  | /openapi.json | 404    |

  @R10 @seguranca
  Esquema do Cenário: produção não sobe com segredo ausente
    Dado APP_ENV "production", API_KEY "<api_key>" e SUPPRESSION_PEPPER "<pepper>"
    Quando a configuração é carregada
    Então a configuração é recusada com o erro "CONFIG_MISSING_SECRET"
    E o valor do segredo não aparece na mensagem de erro

    Exemplos:
      | api_key                              | pepper                               |
      |                                      | pepper-de-teste-0123456789abcdef0123 |
      | chave-de-teste-0123456789abcdef0123  |                                      |

  @R11 @seguranca
  Cenário: corpo JSON acima do limite é recusado antes de ser interpretado
    Quando o cliente autenticado envia a "/api/v1/jobs" um corpo JSON de 70000 bytes
    Então a resposta tem status 413
    E o corpo é um problema com código "API_PAYLOAD_TOO_LARGE"

  @R11
  Esquema do Cenário: identificador de requisição é aceito ou substituído
    Quando o cliente autenticado chama "GET" em "/api/v1/health" com X-Request-ID "<enviado>"
    Então o cabeçalho "X-Request-ID" da resposta <resultado>

    Exemplos:
      | enviado                              | resultado                                          |
      | 3f2b8c1e-7a55-4c0e-9a57-0d6c1c2b9e11 | é "3f2b8c1e-7a55-4c0e-9a57-0d6c1c2b9e11"           |
      | =cmd\|' /C calc'!A0                  | é um UUID gerado pelo servidor                     |
      | <ausente>                            | é um UUID gerado pelo servidor                     |

  @R11 @seguranca
  Cenário: toda resposta leva cabeçalhos de proteção
    Quando o cliente autenticado chama "GET" em "/api/v1/health"
    Então o cabeçalho "Cache-Control" é "no-store"
    E o cabeçalho "X-Content-Type-Options" é "nosniff"
