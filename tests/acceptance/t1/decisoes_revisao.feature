# language: pt
@t1
Funcionalidade: Leitura do CSV de decisões de revisão manual
  Para fechar a fila de revisão sem endpoints próprios
  Como revisor
  Quero reenviar o CSV da fila com a decisão preenchida e ter cada linha entregue a quem aplica a decisão

  # A T1 lê o arquivo e registra a importação; validar e aplicar cada decisão é da T8
  # (apply_review_decisions). Nestes cenários o aplicador é o FakeReviewApplier da Fase 0, que guarda as
  # linhas recebidas e devolve o relatório configurado.

  @R18
  Cenário: cada linha de dados vira uma linha de decisão com número de linha e textos crus
    Dado um CSV de revisão "decisoes.csv" com as linhas:
      | company_domain_id                    | decisao   | motivo_decisao        |
      | 00000000-0000-4000-8000-000000000001 | CONFIRMAR | site confere          |
      | 00000000-0000-4000-8000-000000000002 | rejeitar  |                       |
      | 00000000-0000-4000-8000-000000000003 |           |                       |
    Quando o CSV de revisão "decisoes.csv" é importado
    Então o aplicador de decisões recebeu exatamente as linhas:
      | linha | company_domain_id                    | decisao   | motivo       |
      | 2     | 00000000-0000-4000-8000-000000000001 | CONFIRMAR | site confere |
      | 3     | 00000000-0000-4000-8000-000000000002 | rejeitar  |              |
      | 4     | 00000000-0000-4000-8000-000000000003 |           |              |

  @R18
  Cenário: a T1 não julga o conteúdo das células
    Dado um CSV de revisão "decisoes.csv" com as linhas:
      | company_domain_id | decisao |
      | nao-e-uuid        | TALVEZ  |
    Quando o CSV de revisão "decisoes.csv" é importado
    Então o aplicador de decisões recebeu exatamente as linhas:
      | linha | company_domain_id | decisao | motivo |
      | 2     | nao-e-uuid        | TALVEZ  |        |

  @R18
  Esquema do Cenário: a fila exportada e preenchida é lida em qualquer variação de formato
    Dado a fila de revisão exportada com 19 colunas e 2 vínculos, com "decisao" preenchida, <variacao>
    Quando o CSV de revisão é importado
    Então o aplicador de decisões recebeu 2 linhas
    E nenhuma linha recebida traz conteúdo das colunas de contexto

    Exemplos:
      | variacao                                 |
      | separada por vírgula                     |
      | separada por ponto e vírgula             |
      | com BOM UTF-8 e quebras de linha CRLF    |
      | com as colunas reordenadas pela planilha |
      | com o cabeçalho em maiúsculas            |

  @R18
  Cenário: apóstrofo de proteção contra fórmula é retirado do motivo
    Dado um CSV de revisão "decisoes.csv" com as linhas:
      | company_domain_id                    | decisao   | motivo_decisao   |
      | 00000000-0000-4000-8000-000000000001 | CONFIRMAR | '=confere        |
    Quando o CSV de revisão "decisoes.csv" é importado
    Então o aplicador de decisões recebeu a linha 2 com o motivo "=confere"

  @R19
  Cenário: o relatório do aplicador vira a contagem e o relatório da importação
    Dado um CSV de revisão "decisoes.csv" com 4 linhas de decisão
    E o aplicador de decisões responde: linha 2 aplicada, linha 3 sem alteração, linha 4 ignorada, linha 5 rejeitada por "REVIEW_INVALID_DECISION"
    Quando o CSV de revisão "decisoes.csv" é importado
    Então a importação de revisão termina COMPLETED com 3 linhas aceitas e 1 rejeitadas
    E o relatório de rejeições contém a linha 5 com o motivo REVIEW_INVALID_DECISION
    E o log da importação informa 1 aplicada, 1 sem alteração e 1 ignorada

  # novo 2026-12-21
  @R15 @R18
  Esquema do Cenário: CSV de revisão sem coluna obrigatória é recusado sem chamar o aplicador
    Dado um CSV de revisão "incompleto.csv" sem a coluna "<coluna>"
    Quando o CSV de revisão "incompleto.csv" é importado
    Então a importação é recusada com o erro de arquivo IMPORT_MISSING_REQUIRED_COLUMN
    E o aplicador de decisões não foi chamado
    E a importação do arquivo fica registrada como FAILED
    E o relatório de rejeições tem uma única entrada, na linha 0, com o motivo IMPORT_MISSING_REQUIRED_COLUMN

    Exemplos:
      | coluna            |
      | company_domain_id |
      | decisao           |

  # novo 2026-12-21
  @R20 @R15
  Cenário: CSV de revisão acima do limite de linhas é recusado sem chamar o aplicador
    Dado um CSV de revisão "enorme.csv" com 50001 linhas de decisão
    Quando o CSV de revisão "enorme.csv" é importado
    Então a importação é recusada com o erro de arquivo IMPORT_TOO_MANY_ROWS
    E o aplicador de decisões não foi chamado
    E a importação do arquivo fica registrada como FAILED
    E o relatório de rejeições tem uma única entrada, na linha 0, com o motivo IMPORT_TOO_MANY_ROWS

  @R20
  Cenário: reenviar o mesmo CSV de revisão reaplica as decisões no mesmo registro de importação
    Dado um CSV de revisão "decisoes.csv" com 2 linhas de decisão
    E o CSV de revisão "decisoes.csv" foi importado
    Quando o CSV de revisão "decisoes.csv" é importado
    Então o aplicador de decisões foi chamado 2 vezes
    E existe exatamente 1 importação de decisões de revisão registrada

  @R19
  Cenário: falha do aplicador não deixa importação concluída
    Dado um CSV de revisão "decisoes.csv" com 2 linhas de decisão
    E o aplicador de decisões falha com erro de banco
    Quando o CSV de revisão "decisoes.csv" é importado
    Então o erro é propagado
    E nenhuma importação de decisões de revisão fica COMPLETED

  @R17 @R19 @privacidade
  Cenário: motivo da decisão não vai para o relatório nem para o log
    Dado um CSV de revisão "decisoes.csv" com as linhas:
      | company_domain_id                    | decisao   | motivo_decisao           |
      | 00000000-0000-4000-8000-000000000001 | CONFIRMAR | MARCADOR-MOTIVO-REVISOR  |
    Quando o CSV de revisão "decisoes.csv" é importado
    Então o relatório da importação e o log não contêm "MARCADOR-MOTIVO-REVISOR"

  @R19 @seguranca @custo
  Cenário: importar decisões não dispara chamada paga
    Dado um CSV de revisão "decisoes.csv" com 2 linhas de decisão
    Quando o CSV de revisão "decisoes.csv" é importado
    Então nenhuma chamada paga foi registrada

  @R19 @pendente @lento
  Cenário: de ponta a ponta, CONFIRMAR no arquivo confirma o vínculo em revisão
    Dado a empresa "Exemplo Um Ltda" com CNPJ "11222333000181"
    E um vínculo da empresa com o domínio "exemplo-um.example" em REVIEW_REQUIRED
    E um CSV de revisão com a decisão "CONFIRMAR" para esse vínculo
    Quando o CSV de revisão é importado com o aplicador real da T8
    Então o vínculo fica CONFIRMED
    E o estado de domínio da empresa "11222333000181" é CONFIRMED
