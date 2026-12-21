# language: pt
@t8
Funcionalidade: Revisão manual por CSV exportado e reimportado
  Para decidir os vínculos que as regras não conseguiram confirmar
  Como revisor
  Quero baixar a fila de revisão, preencher a decisão e reimportar o mesmo arquivo

  Contexto:
    Dado a API configurada com a chave "chave-de-teste-0123456789abcdef0123"
    E a empresa "Alfa" ativa no cadastro
    E o domínio "alfa.example" com vínculo REVIEW_REQUIRED de origem HEURISTIC para a empresa "Alfa"

  @R20
  Cenário: fila de revisão exporta só vínculos em revisão
    Dado a empresa "Beta" ativa no cadastro
    E o domínio "beta.example" com vínculo CONFIRMED de origem INFORMED para a empresa "Beta"
    E o domínio "beta-loja.example" com vínculo REJECTED de origem SEARCH para a empresa "Beta"
    Quando o cliente autenticado exporta "REVIEW_QUEUE"
    Então a resposta tem status 200
    E a primeira linha do CSV é o cabeçalho da fila de revisão da spec
    E o CSV tem 1 linha de dados
    E a linha tem "dominio" igual a "alfa.example" e "vinculo_origem" igual a "HEURISTIC"
    E as células "decisao" e "motivo_decisao" estão vazias

  @R20
  Cenário: linha da fila traz o necessário para decidir
    Dado o vínculo em revisão tem os motivos "name_match" e "cnpj_not_found"
    E o vínculo em revisão tem a evidência "https://alfa.example/sobre" com trecho "Alfa Comércio de Peças"
    Quando o cliente autenticado exporta "REVIEW_QUEUE"
    Então a linha tem "company_domain_id" igual ao id do vínculo
    E a linha tem "motivos" igual a "name_match; cnpj_not_found"
    E a linha tem "urls_evidencia" igual a "https://alfa.example/sobre"
    E a linha tem "trecho_evidencia" igual a "Alfa Comércio de Peças"
    E a linha tem "dominio_compartilhado" igual a "false"

  @R20 @seguranca
  Cenário: trecho de evidência malicioso é neutralizado na fila
    Dado o vínculo em revisão tem a evidência "https://alfa.example/" com trecho "=cmd|' /C calc'!A0"
    Quando o cliente autenticado exporta "REVIEW_QUEUE"
    Então a linha tem "trecho_evidencia" igual a "'=cmd|' /C calc'!A0"

  @R20
  Cenário: fila de revisão não traz contatos
    Dado o contato de site "contato@alfa.example" no domínio "alfa.example"
    Quando o cliente autenticado exporta "REVIEW_QUEUE"
    Então o valor "contato@alfa.example" não aparece no CSV

  @R21
  Esquema do Cenário: valores aceitos na coluna de decisão
    Dado uma linha de decisão para o vínculo em revisão com decisao "<texto>"
    Quando as decisões são aplicadas
    Então o resultado da linha é "<resultado>"

    Exemplos:
      | texto      | resultado |
      | CONFIRMAR  | applied   |
      | confirmar  | applied   |
      | CONFIRMED  | applied   |
      | rejected   | applied   |
      |  Rejeitar  | applied   |
      | REJEITAR   | applied   |
      |            | skipped   |

  @R21
  Esquema do Cenário: linha de decisão inválida é rejeitada sem afetar as demais
    Dado uma linha de decisão <defeito>
    E uma segunda linha de decisão válida para o vínculo em revisão com decisao "REJEITAR"
    Quando as decisões são aplicadas
    Então a primeira linha é rejeitada com motivo "<motivo>"
    E a segunda linha é aplicada
    E o motivo de rejeição não contém dados da linha

    Exemplos:
      | defeito                                              | motivo                  |
      | com company_domain_id "nao-e-uuid"                   | REVIEW_INVALID_ID              |
      | com company_domain_id inexistente                    | REVIEW_LINK_NOT_FOUND          |
      | com decisao "TALVEZ"                                 | REVIEW_INVALID_DECISION        |
      | com motivo_decisao de 501 caracteres                 | REVIEW_NOTE_TOO_LONG           |
      | para um vínculo com status CONFIRMED por regra       | REVIEW_NOT_IN_REVIEW           |
      | para um vínculo com status REJECTED por regra        | REVIEW_NOT_IN_REVIEW           |

  @R21
  Cenário: o arquivo exportado, preenchido, é aceito como arquivo de decisões
    Dado o cliente autenticado exportou "REVIEW_QUEUE"
    E o revisor preencheu "decisao" com "CONFIRMAR" na linha do domínio "alfa.example"
    Quando o arquivo preenchido é convertido em linhas de decisão e aplicado
    Então o vínculo de "Alfa" com "alfa.example" fica CONFIRMED

  @R21
  Cenário: decisões conflitantes para o mesmo vínculo são todas rejeitadas
    Dado uma linha de decisão para o vínculo em revisão com decisao "CONFIRMAR"
    E uma segunda linha de decisão para o mesmo vínculo com decisao "REJEITAR"
    Quando as decisões são aplicadas
    Então as duas linhas são rejeitadas com motivo "REVIEW_CONFLICTING_DECISIONS"
    E o vínculo de "Alfa" com "alfa.example" continua REVIEW_REQUIRED

  @R22
  Cenário: confirmar manualmente
    Dado uma linha de decisão para o vínculo em revisão com decisao "CONFIRMAR" e motivo_decisao "site confere com o cartão CNPJ"
    Quando as decisões são aplicadas
    Então o vínculo de "Alfa" com "alfa.example" fica CONFIRMED
    E o vínculo tem "decided_by" igual a "HUMAN" e "rule_version" igual a "manual-v1"
    E os motivos do vínculo incluem "manual_review"
    E a empresa "Alfa" fica com estado de domínio CONFIRMED
    E nenhum item de job foi criado
    E nenhum provedor foi chamado

  @R22
  Esquema do Cenário: rejeitar manualmente recalcula o estado da empresa
    Dado <situacao>
    E uma linha de decisão para o vínculo em revisão com decisao "REJEITAR"
    Quando as decisões são aplicadas
    Então o vínculo de "Alfa" com "alfa.example" fica REJECTED
    E a empresa "Alfa" fica com estado de domínio <estado>

    Exemplos:
      | situacao                                                              | estado          |
      | a empresa "Alfa" nunca passou pela busca paga                         | FREE_EXHAUSTED  |
      | a empresa "Alfa" já passou pela busca paga                            | NOT_FOUND       |
      | a empresa "Alfa" tem outro vínculo CONFIRMED com "alfa-oficial.example" | CONFIRMED     |
      | a empresa "Alfa" tem outro vínculo REVIEW_REQUIRED com "alfa2.example"  | REVIEW_REQUIRED |

  @R22
  Cenário: reimportar o mesmo arquivo não muda nada
    Dado uma linha de decisão para o vínculo em revisão com decisao "CONFIRMAR"
    E as decisões já foram aplicadas uma vez
    Quando as decisões são aplicadas
    Então o resultado da linha é "unchanged"
    E a data de decisão do vínculo não mudou

  @R22
  Cenário: o revisor corrige a própria decisão
    Dado uma linha de decisão para o vínculo em revisão com decisao "CONFIRMAR"
    E as decisões já foram aplicadas uma vez
    E uma nova linha de decisão para o mesmo vínculo com decisao "REJEITAR"
    Quando as decisões são aplicadas
    Então o resultado da linha é "applied"
    E o vínculo de "Alfa" com "alfa.example" fica REJECTED
    E a empresa "Alfa" fica com estado de domínio FREE_EXHAUSTED

  @R22 @seguranca
  Cenário: domínio compartilhado não é confirmado por revisão
    Dado o domínio "alfa.example" marcado como compartilhado
    E uma linha de decisão para o vínculo em revisão com decisao "CONFIRMAR"
    Quando as decisões são aplicadas
    Então a linha é rejeitada com motivo "REVIEW_SHARED_DOMAIN"
    E o vínculo de "Alfa" com "alfa.example" continua REVIEW_REQUIRED

  @R22
  Cenário: confirmação manual libera os contatos do domínio na exportação
    Dado o contato de site "contato@alfa.example" no domínio "alfa.example"
    E uma linha de decisão para o vínculo em revisão com decisao "CONFIRMAR"
    E as decisões já foram aplicadas uma vez
    Quando o cliente autenticado exporta "CONTACTS"
    Então o CSV tem a linha da empresa "Alfa" com valor "contato@alfa.example" e origem "SITE"
