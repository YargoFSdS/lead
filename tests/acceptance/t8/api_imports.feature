# language: pt
@t8
Funcionalidade: Upload de CSV pela API
  Para carregar empresas e decisões de revisão sem acesso ao servidor
  Como operador do lote
  Quero enviar um CSV limitado em tamanho e receber o relatório da importação

  Contexto:
    Dado a API configurada com a chave "chave-de-teste-0123456789abcdef0123"
    E o limite de upload configurado em 1024 bytes

  @R4
  Cenário: upload de empresas devolve o relatório da importação
    Dado o importador fake aceita 3 linhas e rejeita a linha 4 com motivo "CNPJ_FORMAT"
    Quando o cliente autenticado envia o arquivo "empresas_pequeno.csv" com kind "COMPANIES"
    Então a resposta tem status 201
    E o corpo tem "kind" igual a "COMPANIES"
    E o corpo tem "row_count" 4, "accepted_count" 3 e "rejected_count" 1
    E o relatório de rejeição tem exatamente os campos "line" e "reason" em cada item
    E o importador fake foi chamado 1 vez com kind "COMPANIES"

  @R4
  Cenário: upload de decisões de revisão segue para o importador de decisões
    Dado o importador fake aceita 2 linhas
    Quando o cliente autenticado envia o arquivo "decisoes_validas.csv" com kind "REVIEW_DECISIONS"
    Então a resposta tem status 201
    E o importador fake foi chamado 1 vez com kind "REVIEW_DECISIONS"

  @R4 @privacidade
  Cenário: relatório de rejeição nunca copia dados da linha
    Dado o importador fake rejeita a linha 2 com motivo "CNPJ_FORMAT"
    Quando o cliente autenticado envia o arquivo "empresas_com_linha_invalida.csv" com kind "COMPANIES"
    Então a resposta tem status 201
    E o texto "contato@empresa-beta.example" não aparece no corpo da resposta
    E o texto "contato@empresa-beta.example" não aparece no log

  @R4 @seguranca
  Cenário: arquivo acima do limite declarado é recusado sem ser lido
    Quando o cliente autenticado envia um arquivo de 2048 bytes com kind "COMPANIES"
    Então a resposta tem status 413
    E o corpo é um problema com código "API_PAYLOAD_TOO_LARGE"
    E o importador fake não foi chamado
    E nenhuma linha foi criada na tabela "imports"

  @R4 @seguranca
  Cenário: arquivo acima do limite sem Content-Length é interrompido durante a leitura
    Quando o cliente autenticado envia em blocos, sem Content-Length, um arquivo de 2048 bytes com kind "COMPANIES"
    Então a resposta tem status 413
    E o corpo é um problema com código "API_PAYLOAD_TOO_LARGE"
    E o importador fake não foi chamado

  @R4
  Esquema do Cenário: requisição de upload malformada
    Quando o cliente autenticado envia um upload <defeito>
    Então a resposta tem status <status>
    E o corpo é um problema com código "<codigo>"
    E o importador fake não foi chamado

    Exemplos:
      | defeito                              | status | codigo                 |
      | sem o campo "file"                   | 422    | API_VALIDATION_ERROR       |
      | sem o campo "kind"                   | 422    | API_VALIDATION_ERROR       |
      | com kind "CONTACTS"                  | 422    | API_VALIDATION_ERROR       |
      | com Content-Type "application/json"  | 415    | API_UNSUPPORTED_MEDIA_TYPE |
      | com dois campos "file"               | 422    | API_VALIDATION_ERROR       |

  @R4
  Cenário: erro de formato do arquivo vira problema sem derrubar a API
    Dado o importador fake falha com o erro de arquivo "IMPORT_MISSING_REQUIRED_COLUMN"
    Quando o cliente autenticado envia o arquivo "sem_coluna_cnpj.csv" com kind "COMPANIES"
    Então a resposta tem status 422
    E o corpo é um problema com código "IMPORT_MISSING_REQUIRED_COLUMN"
    E nenhuma linha foi criada na tabela "imports"

  @R4 @privacidade
  Cenário: nome do arquivo é reduzido ao nome-base antes de ser guardado
    Dado o importador fake aceita 1 linha
    Quando o cliente autenticado envia um arquivo com nome "../../etc/base de clientes.csv" e kind "COMPANIES"
    Então a resposta tem status 201
    E o importador fake recebeu o nome de arquivo "base_de_clientes.csv"
