# language: pt
@t1
Funcionalidade: Importação de empresas por CSV
  Para enriquecer uma base existente sem duplicar nem perder o que já foi processado
  Como operador do lote
  Quero importar e reimportar arquivos CSV de empresas, com as linhas inválidas relatadas e o resto aproveitado

  @R12 @R14
  Cenário: importar e reimportar 1.000 empresas sem duplicação
    Dado um arquivo CSV "base_1000.csv" com 1000 empresas fictícias de CNPJ válido
    E o arquivo "base_1000.csv" foi importado
    E um arquivo CSV "base_1000_reordenado.csv" com as mesmas 1000 empresas em outra ordem
    Quando o arquivo "base_1000_reordenado.csv" é importado
    Então a importação termina COMPLETED com 1000 linhas aceitas e 0 rejeitadas
    E existem exatamente 1000 empresas no banco
    E nenhum CNPJ aparece em mais de uma empresa

  @R13
  Cenário: reenviar o mesmo arquivo devolve a importação anterior sem reprocessar
    Dado um arquivo CSV "base_1000.csv" com 1000 empresas fictícias de CNPJ válido
    E o arquivo "base_1000.csv" foi importado
    Quando o arquivo "base_1000.csv" é importado
    Então o resultado aponta para a mesma importação da primeira vez
    E existe exatamente 1 importação de empresas registrada
    E nenhuma empresa teve a data de atualização alterada

  @R4
  Cenário: entradas inválidas são relatadas sem derrubar o lote
    Dado um arquivo CSV "misto.csv" com as linhas:
      | cnpj               | razao_social     |
      | 11.222.333/0001-81 | Exemplo Um Ltda  |
      | 22333444000180     | Exemplo Dois SA  |
      | 33.444.555/0001-81 | Exemplo Três ME  |
      |                    | Exemplo Sem CNPJ |
      | 44555666000181     | Exemplo Quatro   |
    Quando o arquivo "misto.csv" é importado
    Então a importação termina COMPLETED com 3 linhas aceitas e 2 rejeitadas
    E o relatório de rejeições contém a linha 3 com o motivo CNPJ_CHECK_DIGIT
    E o relatório de rejeições contém a linha 5 com o motivo IMPORT_CNPJ_MISSING
    E existem exatamente 3 empresas no banco

  @R2
  Esquema do Cenário: CNPJ válido, numérico ou alfanumérico, é aceito e guardado sem máscara
    Dado um arquivo CSV "um.csv" com uma única empresa de CNPJ "<entrada>"
    Quando o arquivo "um.csv" é importado
    Então existe uma empresa com CNPJ "<guardado>" e raiz "<raiz>"

    Exemplos:
      | entrada            | guardado       | raiz     |
      | 11.222.333/0001-81 | 11222333000181 | 11222333 |
      | 11222333000181     | 11222333000181 | 11222333 |
      | 12.ABC.345/01DE-35 | 12ABC34501DE35 | 12ABC345 |
      | 12.abc.345/01de-35 | 12ABC34501DE35 | 12ABC345 |
      | A1B2C3D4000193     | A1B2C3D4000193 | A1B2C3D4 |

  @R2 @R4
  Esquema do Cenário: CNPJ inválido é rejeitado com o motivo certo
    Dado um arquivo CSV "um.csv" com uma única empresa de CNPJ "<entrada>"
    Quando o arquivo "um.csv" é importado
    Então a importação termina COMPLETED com 0 linhas aceitas e 1 rejeitadas
    E o relatório de rejeições contém a linha 2 com o motivo <motivo>
    E existem exatamente 0 empresas no banco

    Exemplos:
      | entrada            | motivo           |
      | 11222333000180     | CNPJ_CHECK_DIGIT |
      | 12ABC34501DE36     | CNPJ_CHECK_DIGIT |
      | 1222333000181      | CNPJ_FORMAT      |
      | 112223330001811    | CNPJ_FORMAT      |
      | 12ABC34501DEX5     | CNPJ_FORMAT      |
      | 11.222.333/0001_81 | CNPJ_FORMAT      |
      | 00000000000000     | CNPJ_REPEATED    |

  @R3
  Cenário: matriz e filial são empresas separadas com a mesma raiz
    Dado um arquivo CSV "grupo.csv" com as linhas:
      | cnpj           | razao_social    |
      | 11222333000181 | Exemplo Um Ltda |
      | 11222333000262 | Exemplo Um Ltda |
    Quando o arquivo "grupo.csv" é importado
    Então existem exatamente 2 empresas no banco
    E a empresa "11222333000181" tem raiz "11222333" e é matriz
    E a empresa "11222333000262" tem raiz "11222333" e não é matriz

  @R11
  Cenário: CNPJ repetido no mesmo arquivo vale só na primeira ocorrência
    Dado um arquivo CSV "repetido.csv" com as linhas:
      | cnpj               | razao_social      |
      | 11.222.333/0001-81 | Exemplo Primeira  |
      | 11222333000181     | Exemplo Repetida  |
    Quando o arquivo "repetido.csv" é importado
    Então a importação termina COMPLETED com 1 linhas aceitas e 1 rejeitadas
    E o relatório de rejeições contém a linha 3 com o motivo IMPORT_DUPLICATE_IN_FILE
    E a empresa "11222333000181" tem razão social "Exemplo Primeira"

  @R12
  Cenário: reimportação não apaga campos nem regride o estado já processado
    Dado a empresa "11222333000181" já existe com razão social "Exemplo Um Ltda", elegibilidade ELIGIBLE e estado de domínio CONFIRMED
    E um arquivo CSV "atualiza.csv" com as linhas:
      | cnpj           | razao_social | cidade  | uf |
      | 11222333000181 |              | Niterói | RJ |
    Quando o arquivo "atualiza.csv" é importado
    Então a empresa "11222333000181" tem razão social "Exemplo Um Ltda"
    E a empresa "11222333000181" tem cidade "Niterói" e UF "RJ"
    E a empresa "11222333000181" continua com elegibilidade ELIGIBLE e estado de domínio CONFIRMED

  @R7
  Cenário: site informado vira candidato de domínio de origem INFORMED, sem o prefixo www
    Dado um arquivo CSV "site.csv" com as linhas:
      | cnpj           | razao_social    | website                          |
      | 11222333000181 | Exemplo Um Ltda | https://www.empresa.example/home |
    Quando o arquivo "site.csv" é importado
    Então a empresa "11222333000181" tem um vínculo CANDIDATE de origem INFORMED com o domínio "empresa.example"
    E não existe domínio "www.empresa.example" na tabela de domínios
    E nenhum vínculo da empresa "11222333000181" está CONFIRMED

  @R8
  Cenário: e-mail corporativo importado vira contato da empresa e candidato de domínio
    Dado um arquivo CSV "email.csv" com as linhas:
      | cnpj           | razao_social    | email                    |
      | 11222333000181 | Exemplo Um Ltda | Contato@Empresa.Example  |
    Quando o arquivo "email.csv" é importado
    Então a empresa "11222333000181" tem o contato de e-mail "contato@empresa.example" de origem IMPORT
    E a empresa "11222333000181" tem um vínculo CANDIDATE de origem IMPORT_EMAIL com o domínio "empresa.example"

  @R8
  Cenário: e-mail de provedor gratuito vira contato mas não vira candidato de domínio
    Dado que "webmail-gratis.example" está na lista de provedores gratuitos
    E um arquivo CSV "gratuito.csv" com as linhas:
      | cnpj           | razao_social    | email                                |
      | 11222333000181 | Exemplo Um Ltda | exemplo.um@webmail-gratis.example    |
    Quando o arquivo "gratuito.csv" é importado
    Então a empresa "11222333000181" tem o contato de e-mail "exemplo.um@webmail-gratis.example" de origem IMPORT
    E a empresa "11222333000181" não tem nenhum vínculo de domínio

  # novo 2026-12-21 ADR-0005
  @R8
  Cenário: e-mail importado com cara de pessoa física é gravado e fica sem marcação
    Dado um arquivo CSV "pessoal.csv" com as linhas:
      | cnpj           | razao_social    | email                        |
      | 11222333000181 | Exemplo Um Ltda | Maria.Silva@Empresa.Example  |
    Quando o arquivo "pessoal.csv" é importado
    Então a empresa "11222333000181" tem o contato de e-mail "maria.silva@empresa.example" de origem IMPORT
    E o contato "maria.silva@empresa.example" da empresa "11222333000181" não está marcado como pessoa física nem como desofuscado
    E o log da importação conta 0 avisos do tipo "email_invalid"

  @R9
  Cenário: telefone importado é guardado em E.164 como contato da empresa
    Dado um arquivo CSV "fone.csv" com as linhas:
      | cnpj           | razao_social    | telefone        |
      | 11222333000181 | Exemplo Um Ltda | (21) 3000-0000  |
    Quando o arquivo "fone.csv" é importado
    Então a empresa "11222333000181" tem o contato de telefone "+552130000000" de origem IMPORT

  @R6 @R7 @R8 @R9
  Cenário: campo opcional inválido é descartado com aviso e a linha é aceita
    Dado um arquivo CSV "opcionais.csv" com as linhas:
      | cnpj           | razao_social    | uf | website           | email      | telefone |
      | 11222333000181 | Exemplo Um Ltda | XX | ftp://interno/abc | sem-arroba | 123      |
    Quando o arquivo "opcionais.csv" é importado
    Então a importação termina COMPLETED com 1 linhas aceitas e 0 rejeitadas
    E o relatório de rejeições está vazio
    E o log da importação conta 1 aviso de cada tipo: "uf_invalid", "website_invalid", "email_invalid" e "phone_invalid"
    E a empresa "11222333000181" não tem UF, contatos nem vínculos de domínio

  @R1
  Esquema do Cenário: variações de formato do arquivo são aceitas
    Dado um arquivo CSV "variacao.csv" com 3 empresas fictícias, <variacao>
    Quando o arquivo "variacao.csv" é importado
    Então a importação termina COMPLETED com 3 linhas aceitas e 0 rejeitadas

    Exemplos:
      | variacao                                        |
      | separado por ponto e vírgula                    |
      | com BOM UTF-8 no início                         |
      | só com a coluna cnpj                            |
      | com colunas em outra ordem e uma coluna extra   |
      | com cabeçalho em maiúsculas e espaços em volta  |

  # novo 2026-12-21
  @R15
  Esquema do Cenário: arquivo ilegível é recusado por inteiro, sem criar empresas, e fica registrado como FAILED
    Dado um arquivo "ruim.csv" <defeito>
    Quando o arquivo "ruim.csv" é importado
    Então a importação é recusada com o erro de arquivo <erro>
    E a importação do arquivo fica registrada como FAILED
    E o relatório de rejeições tem uma única entrada, na linha 0, com o motivo <erro>
    E existem exatamente 0 empresas no banco

    Exemplos:
      | defeito                                         | erro                           |
      | sem a coluna cnpj no cabeçalho                  | IMPORT_MISSING_REQUIRED_COLUMN |
      | vazio                                           | IMPORT_FILE_EMPTY              |
      | com bytes que não são UTF-8 válido no cabeçalho | IMPORT_ENCODING_INVALID        |
      | com a coluna cnpj repetida no cabeçalho         | IMPORT_DUPLICATE_COLUMN        |

  # novo 2026-12-21
  @R15 @R13
  Cenário: reenviar o arquivo com defeito de cabeçalho reaproveita o mesmo registro de importação
    Dado um arquivo "ruim.csv" sem a coluna cnpj no cabeçalho
    E o arquivo "ruim.csv" já foi recusado uma vez
    Quando o arquivo "ruim.csv" é importado
    Então a importação é recusada com o erro de arquivo IMPORT_MISSING_REQUIRED_COLUMN
    E a importação do arquivo fica registrada como FAILED
    E existe exatamente 1 importação de empresas registrada

  @R15
  Cenário: defeito no meio do arquivo recusa a importação e a deixa marcada como FAILED
    Dado um arquivo "quebrado.csv" com 2000 empresas fictícias e bytes que não são UTF-8 válido na linha 1500
    Quando o arquivo "quebrado.csv" é importado
    Então a importação é recusada com o erro de arquivo IMPORT_ENCODING_INVALID
    E a importação do arquivo fica registrada como FAILED
    E o relatório de rejeições tem uma única entrada, na linha 0, com o motivo IMPORT_ENCODING_INVALID
    E nenhum CNPJ aparece em mais de uma empresa

  @R15 @R13
  Cenário: reenviar o arquivo depois de uma falha reprocessa do início
    Dado um arquivo CSV "base_1000.csv" com 1000 empresas fictícias de CNPJ válido
    E a importação do arquivo "base_1000.csv" foi interrompida depois do primeiro lote
    Quando o arquivo "base_1000.csv" é importado
    Então a importação termina COMPLETED com 1000 linhas aceitas e 0 rejeitadas
    E existem exatamente 1000 empresas no banco
    E existe exatamente 1 importação de empresas registrada

  @R14
  Cenário: arquivo grande é processado em lotes
    Dado um arquivo CSV "grande.csv" com 5000 empresas fictícias de CNPJ válido
    Quando o arquivo "grande.csv" é importado
    Então a importação termina COMPLETED com 5000 linhas aceitas e 0 rejeitadas
    E nenhum lote gravado teve mais de 1000 linhas

  @R16
  Cenário: comando import-companies importa o arquivo e imprime só o resumo
    Dado um arquivo CSV "misto.csv" com 3 empresas válidas e 2 linhas de CNPJ inválido
    Quando o comando "import-companies --file misto.csv" é executado
    Então o comando termina com código 0
    E a saída contém o identificador da importação, 3 aceitas e 2 rejeitadas
    E a saída não contém nenhum valor de célula do arquivo

  @R16
  Cenário: comando import-companies com arquivo inexistente falha sem tocar o banco
    Quando o comando "import-companies --file nao_existe.csv" é executado
    Então o comando termina com código 2
    E não existe importação registrada

  # novo 2026-12-21
  @R16 @R15
  Cenário: comando import-companies com arquivo ilegível sai com erro e só o código
    Dado um arquivo "ruim.csv" sem a coluna cnpj no cabeçalho
    Quando o comando "import-companies --file ruim.csv" é executado
    Então o comando termina com código 1
    E a saída de erro contém "IMPORT_MISSING_REQUIRED_COLUMN"
    E a importação do arquivo fica registrada como FAILED
