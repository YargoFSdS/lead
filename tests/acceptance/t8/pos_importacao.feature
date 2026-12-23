# language: pt
# novo 2026-12-23 (decisão do dono): carga do cadastro automática depois do upload de empresas (spec 08 R4 item 8). O job continua sendo criado pelo cliente.
@t8
Funcionalidade: Pós-importação automática da lista de empresas
  Para que o job criado pelo RadarLead encontre o cadastro sem passo manual
  Como operador do lote
  Quero que o upload de empresas carregue o cadastro na mesma requisição

  Contexto:
    Dado a API configurada com a chave "chave-de-teste-0123456789abcdef0123"
    E o limite de upload configurado em 1024 bytes

  @R4
  Cenário: upload de empresas aciona a carga do cadastro
    Dado o importador fake aceita 3 linhas
    E a pós-importação fake carrega o cadastro
    Quando o cliente autenticado envia o arquivo "empresas_pequeno.csv" com kind "COMPANIES"
    Então a resposta tem status 201
    E o corpo tem "registry_loaded" verdadeiro
    E a pós-importação fake foi chamada 1 vez

  @R4
  Cenário: lista que não é do RadarLead não carrega o cadastro
    Dado o importador fake aceita 3 linhas
    E a pós-importação fake não reconhece a lista
    Quando o cliente autenticado envia o arquivo "empresas_pequeno.csv" com kind "COMPANIES"
    Então a resposta tem status 201
    E o corpo tem "registry_loaded" falso

  @R4
  Cenário: decisões de revisão não acionam a pós-importação
    Dado o importador fake aceita 2 linhas
    Quando o cliente autenticado envia o arquivo "decisoes_validas.csv" com kind "REVIEW_DECISIONS"
    Então a resposta tem status 201
    E o corpo tem "registry_loaded" falso
    E a pós-importação fake não foi chamada

  @R4 @privacidade
  Cenário: falha na pós-importação não derruba a importação
    Dado o importador fake aceita 3 linhas
    E a pós-importação fake falha com o código "REGISTRY_SNAPSHOT_INVALID"
    Quando o cliente autenticado envia o arquivo "empresas_com_linha_invalida.csv" com kind "COMPANIES"
    Então a resposta tem status 201
    E o corpo tem "registry_loaded" falso
    E o log tem o evento "import.post_import_failed" com o código "REGISTRY_SNAPSHOT_INVALID"
    E o texto "contato@empresa-beta.example" não aparece no log

  @R4
  Cenário: arquivo ilegível não aciona a pós-importação
    Dado o importador fake falha com o erro de arquivo "IMPORT_MISSING_REQUIRED_COLUMN"
    Quando o cliente autenticado envia o arquivo "sem_coluna_cnpj.csv" com kind "COMPANIES"
    Então a resposta tem status 422
    E a pós-importação fake não foi chamada
