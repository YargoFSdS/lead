# language: pt
# novo 2026-12-21 ADR-0005 (descrição da funcionalidade alterada)
@t8
Funcionalidade: Exportação de contatos em CSV
  Para entregar todo contato validado e não suprimido, com a origem de cada um
  Como dono da operação
  Quero um CSV em streaming que nunca contenha hipóteses, suprimidos nem fórmulas, e que mostre origin, looks_personal e deobfuscated

  Contexto:
    Dado a API configurada com a chave "chave-de-teste-0123456789abcdef0123"
    E a empresa "Alfa" ativa no cadastro
    E o domínio "empresa-alfa.example" com vínculo CONFIRMED de origem INFORMED para a empresa "Alfa"

  @R12
  Cenário: exportação responde em streaming com os cabeçalhos corretos
    Dado o contato de site "contato@empresa-alfa.example" no domínio "empresa-alfa.example"
    Quando o cliente autenticado exporta "CONTACTS"
    Então a resposta tem status 200
    E o cabeçalho "Content-Type" é "text/csv; charset=utf-8"
    E o cabeçalho "Content-Disposition" começa com "attachment; filename=\"contacts-"
    E o cabeçalho "Cache-Control" é "no-store"
    E a resposta não tem o cabeçalho "Content-Length"
    E a primeira linha do CSV é o cabeçalho de contatos da spec
    E o CSV tem 1 linha de dados

  @R12
  Cenário: exportação sem contatos devolve só o cabeçalho
    Quando o cliente autenticado exporta "CONTACTS"
    Então a resposta tem status 200
    E o CSV tem 0 linhas de dados
    E a primeira linha do CSV é o cabeçalho de contatos da spec

  # novo 2026-12-21 ADR-0005 (exemplos de origins e include_personal acrescentados)
  @R12
  Esquema do Cenário: pedido de exportação inválido falha antes do primeiro byte
    Quando o cliente autenticado envia a "/api/v1/exports" o corpo
      """
      <corpo>
      """
    Então a resposta tem status <status>
    E o corpo é um problema com código "<codigo>"

    Exemplos:
      | corpo                                                               | status | codigo           |
      | {}                                                                  | 422    | API_VALIDATION_ERROR |
      | {"kind": "EVERYTHING"}                                              | 422    | API_VALIDATION_ERROR |
      | {"kind": "CONTACTS", "min_score": 101}                              | 422    | API_VALIDATION_ERROR |
      | {"kind": "CONTACTS", "departments": ["MARKETING"]}                  | 422    | API_VALIDATION_ERROR |
      | {"kind": "REVIEW_QUEUE", "min_score": 50}                           | 422    | API_VALIDATION_ERROR |
      | {"kind": "CONTACTS", "origins": ["RECEITA"]}                        | 422    | API_VALIDATION_ERROR |
      | {"kind": "CONTACTS", "origins": []}                                 | 422    | API_VALIDATION_ERROR |
      | {"kind": "CONTACTS", "include_personal": "nao"}                     | 422    | API_VALIDATION_ERROR |
      | {"kind": "REVIEW_QUEUE", "origins": ["SITE"]}                       | 422    | API_VALIDATION_ERROR |
      | {"kind": "REVIEW_QUEUE", "include_personal": false}                 | 422    | API_VALIDATION_ERROR |
      | {"kind": "CONTACTS", "import_id": "00000000-0000-4000-8000-000000000000"} | 404 | API_IMPORT_NOT_FOUND |

  @R12 @lento
  Cenário: exportação grande é lida em páginas
    Dado 2500 empresas ativas, cada uma com 1 contato importado
    Quando o cliente autenticado exporta "CONTACTS"
    Então o CSV tem 2500 linhas de dados
    E o leitor de exportação buscou as linhas em pelo menos 3 páginas
    E nenhuma página teve mais de 1000 empresas

  @R13
  Cenário: contatos da empresa e dos domínios confirmados
    Dado o contato importado "financeiro@empresa-alfa.example" da empresa "Alfa"
    E o contato de site "rh@empresa-alfa.example" no domínio "empresa-alfa.example"
    E o domínio "alfa-loja.example" com vínculo CONFIRMED de origem SEARCH para a empresa "Alfa"
    E o contato de site "+552133334444" no domínio "alfa-loja.example"
    Quando o cliente autenticado exporta "CONTACTS"
    Então o CSV tem 3 linhas de dados
    E o CSV tem a linha da empresa "Alfa" com valor "financeiro@empresa-alfa.example" e origem "IMPORT"
    E o CSV tem a linha da empresa "Alfa" com valor "rh@empresa-alfa.example" e origem "SITE"
    E o CSV tem a linha da empresa "Alfa" com valor "+552133334444" e domínio "alfa-loja.example"

  # novo 2026-12-21 ADR-0005
  @R13 @R16
  Cenário: contatos do cadastro da Receita são exportados com origem REGISTRY
    Dado o contato da Receita "cadastro@empresa-alfa.example" da empresa "Alfa"
    E o contato da Receita "+552133335555" da empresa "Alfa"
    Quando o cliente autenticado exporta "CONTACTS"
    Então o CSV tem 2 linhas de dados
    E a linha de "cadastro@empresa-alfa.example" tem as colunas
      | coluna         | valor    |
      | tipo_contato   | EMAIL    |
      | origin         | REGISTRY |
      | dominio        |          |
      | vinculo_origem |          |
      | url_evidencia  |          |
      | evidencia_em   |          |
      | looks_personal | false    |
      | deobfuscated   | false    |
    E a linha de "+552133335555" tem "origin" igual a "REGISTRY"

  # novo 2026-12-21 ADR-0005
  @R13
  Cenário: contato da Receita de empresa não ativa não é exportado
    Dado a empresa "Beta" com elegibilidade "INELIGIBLE"
    E o contato da Receita "cadastro@empresa-beta.example" da empresa "Beta"
    Quando o cliente autenticado exporta "CONTACTS"
    Então o valor "cadastro@empresa-beta.example" não aparece no CSV

  # novo 2026-12-21 ADR-0005
  @R13
  Esquema do Cenário: filtro de origens restringe a exportação
    Dado o contato importado "financeiro@empresa-alfa.example" da empresa "Alfa"
    E o contato de site "rh@empresa-alfa.example" no domínio "empresa-alfa.example"
    E o contato da Receita "cadastro@empresa-alfa.example" da empresa "Alfa"
    Quando o cliente autenticado exporta "CONTACTS" com origins <origins>
    Então o CSV tem <linhas> linhas de dados
    E os valores distintos da coluna "origin" são <origens_no_csv>

    Exemplos:
      | origins            | linhas | origens_no_csv          |
      | <ausente>          | 3      | IMPORT, REGISTRY e SITE |
      | ["SITE"]           | 1      | SITE                    |
      | ["REGISTRY"]       | 1      | REGISTRY                |
      | ["IMPORT", "SITE"] | 2      | IMPORT e SITE           |

  # novo 2026-12-21 ADR-0005
  @R13
  Cenário: filtro de origens é aplicado antes da deduplicação
    Dado o contato da Receita "contato@empresa-alfa.example" da empresa "Alfa"
    E o contato de site "contato@empresa-alfa.example" no domínio "empresa-alfa.example"
    Quando o cliente autenticado exporta "CONTACTS" com origins ["REGISTRY"]
    Então o CSV tem 1 linha de dados com valor "contato@empresa-alfa.example"
    E essa linha tem "origin" igual a "REGISTRY"

  # novo 2026-12-21 ADR-0005
  @R13 @R16
  Esquema do Cenário: contato com cara de pessoa física ou desofuscado sai marcado
    Dado o contato de site "<valor>" no domínio "empresa-alfa.example" <marcacao>
    Quando o cliente autenticado exporta "CONTACTS"
    Então a linha de "<valor>" tem "looks_personal" igual a "<looks_personal>"
    E a linha de "<valor>" tem "deobfuscated" igual a "<deobfuscated>"
    E a linha de "<valor>" tem "origin" igual a "SITE"

    Exemplos:
      | valor                            | marcacao                                | looks_personal | deobfuscated |
      | joao.silva@empresa-alfa.example  | com cara de pessoa física               | true           | false        |
      | vendas@empresa-alfa.example      | desofuscado                             | false          | true         |
      | maria.souza@empresa-alfa.example | com cara de pessoa física e desofuscado | true           | true         |
      | contato@empresa-alfa.example     | sem marcação                            | false          | false        |

  # novo 2026-12-21 ADR-0005
  @R13
  Esquema do Cenário: filtro include_personal omite contatos com cara de pessoa física
    Dado o contato de site "joao.silva@empresa-alfa.example" no domínio "empresa-alfa.example" com cara de pessoa física
    E o contato de site "contato@empresa-alfa.example" no domínio "empresa-alfa.example"
    Quando o cliente autenticado exporta "CONTACTS" com include_personal <include_personal>
    Então o CSV tem <linhas> linhas de dados
    E o valor "joao.silva@empresa-alfa.example" <resultado> no CSV

    Exemplos:
      | include_personal | linhas | resultado   |
      | <ausente>        | 2      | aparece     |
      | true             | 2      | aparece     |
      | false            | 1      | não aparece |

  @R13
  Esquema do Cenário: contato de domínio sem vínculo confirmado não sai
    Dado o domínio "outro.example" com vínculo <status> de origem HEURISTIC para a empresa "Alfa"
    E o contato de site "contato@outro.example" no domínio "outro.example"
    Quando o cliente autenticado exporta "CONTACTS"
    Então o valor "contato@outro.example" não aparece no CSV

    Exemplos:
      | status          |
      | CANDIDATE       |
      | REVIEW_REQUIRED |
      | REJECTED        |

  @R13
  Cenário: contato de domínio aparece para cada empresa com vínculo confirmado
    Dado a empresa "Alfa Filial" ativa no cadastro, da mesma raiz de "Alfa"
    E o domínio "empresa-alfa.example" com vínculo CONFIRMED herdado para a empresa "Alfa Filial"
    E o contato de site "contato@empresa-alfa.example" no domínio "empresa-alfa.example"
    Quando o cliente autenticado exporta "CONTACTS"
    Então o CSV tem 2 linhas de dados com valor "contato@empresa-alfa.example"
    E a linha da empresa "Alfa Filial" tem "vinculo_herdado" igual a "true"
    E a linha da empresa "Alfa" tem "vinculo_herdado" igual a "false"

  # novo 2026-12-21 ADR-0005 (coluna "origem" passou a "origin")
  @R13
  Cenário: mesmo valor importado e publicado sai uma vez, pela origem de site
    Dado o contato importado "contato@empresa-alfa.example" da empresa "Alfa"
    E o contato de site "contato@empresa-alfa.example" no domínio "empresa-alfa.example"
    Quando o cliente autenticado exporta "CONTACTS"
    Então o CSV tem 1 linha de dados com valor "contato@empresa-alfa.example"
    E essa linha tem "origin" igual a "SITE"

  # novo 2026-12-21 ADR-0005
  @R13
  Cenário: mesmo valor do cadastro da Receita e publicado sai uma vez, pela origem de site
    Dado o contato da Receita "contato@empresa-alfa.example" da empresa "Alfa"
    E o contato de site "contato@empresa-alfa.example" no domínio "empresa-alfa.example"
    Quando o cliente autenticado exporta "CONTACTS"
    Então o CSV tem 1 linha de dados com valor "contato@empresa-alfa.example"
    E essa linha tem "origin" igual a "SITE"
    E o log da exportação conta 1 linha excluída por "duplicate"

  @R13
  Esquema do Cenário: empresa que não está ativa não é exportada
    Dado a empresa "Beta" com elegibilidade "<elegibilidade>"
    E o contato importado "contato@empresa-beta.example" da empresa "Beta"
    Quando o cliente autenticado exporta "CONTACTS"
    Então o valor "contato@empresa-beta.example" não aparece no CSV

    Exemplos:
      | elegibilidade   |
      | INELIGIBLE      |
      | NOT_IN_REGISTRY |
      | PENDING         |

  @R13 @seguranca
  Cenário: domínio compartilhado não exporta contatos mesmo com vínculo confirmado
    Dado o domínio "contabilidade.example" marcado como compartilhado
    E o domínio "contabilidade.example" com vínculo CONFIRMED de origem REGISTRY_EMAIL para a empresa "Alfa"
    E o contato de site "atendimento@contabilidade.example" no domínio "contabilidade.example"
    Quando o cliente autenticado exporta "CONTACTS"
    Então o valor "atendimento@contabilidade.example" não aparece no CSV
    E o log da exportação conta 1 linha excluída por "shared_domain"

  @R13
  Cenário: filtro por importação restringe às empresas do lote
    Dado a empresa "Gama" ativa no cadastro, de outra importação
    E o contato importado "contato@empresa-gama.example" da empresa "Gama"
    E o contato importado "financeiro@empresa-alfa.example" da empresa "Alfa"
    Quando o cliente autenticado exporta "CONTACTS" filtrando pela importação da empresa "Alfa"
    Então o CSV tem 1 linha de dados
    E o valor "contato@empresa-gama.example" não aparece no CSV

  # novo 2026-12-21 ADR-0005 (substitui "domínio do e-mail do cadastro da Receita nunca vira contato exportado")
  @R14 @privacidade
  Cenário: domínio do e-mail do cadastro da Receita, sozinho, não gera endereço
    Dado o registro da Receita da empresa "Alfa" com domínio de e-mail "empresa-alfa.example"
    E nenhum contato armazenado para a empresa "Alfa" nem para os seus domínios
    Quando o cliente autenticado exporta "CONTACTS"
    Então o CSV tem 0 linhas de dados

  @R14 @privacidade
  Cenário: endereço hipotético sem contato armazenado nunca é exportado
    Dado o contato de site "contato@empresa-alfa.example" no domínio "empresa-alfa.example"
    Quando o cliente autenticado exporta "CONTACTS"
    Então o CSV tem 1 linha de dados
    E os valores "rh@empresa-alfa.example", "ti@empresa-alfa.example" e "financeiro@empresa-alfa.example" não aparecem no CSV

  @R14 @privacidade
  Cenário: contato de site sem evidência é tratado como hipótese
    Dado um contato de site "vendas@empresa-alfa.example" no domínio "empresa-alfa.example" sem evidência associada
    Quando o cliente autenticado exporta "CONTACTS"
    Então o valor "vendas@empresa-alfa.example" não aparece no CSV
    E o log da exportação conta 1 linha excluída por "missing_evidence"

  # novo 2026-12-21 ADR-0005 (substitui "origem fora da lista permitida nunca é exportada", removido)
  @R14
  Cenário: contato importado e contato da Receita saem sem evidência de página
    Dado o contato importado "financeiro@empresa-alfa.example" da empresa "Alfa"
    E o contato da Receita "cadastro@empresa-alfa.example" da empresa "Alfa"
    Quando o cliente autenticado exporta "CONTACTS"
    Então o CSV tem 2 linhas de dados
    E o log da exportação conta 0 linhas excluídas por "missing_evidence"

  @R15 @privacidade
  Cenário: contato suprimido que ainda existe no banco não é exportado
    Dado o contato de site "contato@empresa-alfa.example" no domínio "empresa-alfa.example"
    E o contato de site "rh@empresa-alfa.example" no domínio "empresa-alfa.example"
    E o hash de "contato@empresa-alfa.example" inserido diretamente na lista de supressão
    Quando o cliente autenticado exporta "CONTACTS"
    Então o CSV tem 1 linha de dados
    E o valor "contato@empresa-alfa.example" não aparece no CSV
    E o log da exportação conta 1 linha excluída por "suppressed"

  # novo 2026-12-21 ADR-0005
  @R15 @privacidade
  Esquema do Cenário: supressão vale para qualquer origem e marcação
    Dado <contato>
    E o contato de site "rh@empresa-alfa.example" no domínio "empresa-alfa.example"
    E o hash de "bloqueado@empresa-alfa.example" inserido diretamente na lista de supressão
    Quando o cliente autenticado exporta "CONTACTS"
    Então o CSV tem 1 linha de dados
    E o valor "bloqueado@empresa-alfa.example" não aparece no CSV
    E o log da exportação conta 1 linha excluída por "suppressed"

    Exemplos:
      | contato                                                                                                        |
      | o contato da Receita "bloqueado@empresa-alfa.example" da empresa "Alfa"                                        |
      | o contato importado "bloqueado@empresa-alfa.example" da empresa "Alfa"                                         |
      | o contato de site "bloqueado@empresa-alfa.example" no domínio "empresa-alfa.example" com cara de pessoa física |
      | o contato de site "bloqueado@empresa-alfa.example" no domínio "empresa-alfa.example" desofuscado               |

  @R15 @privacidade
  Cenário: falha ao consultar a supressão interrompe a exportação
    Dado o contato de site "contato@empresa-alfa.example" no domínio "empresa-alfa.example"
    E o verificador de supressão falha com erro de banco
    Quando o cliente autenticado exporta "CONTACTS"
    Então nenhuma linha de dados é entregue
    E o log registra o evento "export.failed"

  @R15
  Esquema do Cenário: resultado tecnicamente inválido fica fora por padrão
    Dado o contato de site "<valor>" no domínio "empresa-alfa.example" com verificação "<status>"
    Quando o cliente autenticado exporta "CONTACTS" com include_invalid <include_invalid>
    Então o valor "<valor>" <resultado> no CSV

    Exemplos:
      | valor                          | status         | include_invalid | resultado    |
      | contato@empresa-alfa.example   | UNDELIVERABLE  | false           | não aparece  |
      | contato@empresa-alfa.example   | DOMAIN_INVALID | false           | não aparece  |
      | contato@empresa-alfa.example   | SYNTAX_INVALID | false           | não aparece  |
      | +5521000                       | INVALID        | false           | não aparece  |
      | contato@empresa-alfa.example   | UNDELIVERABLE  | true            | aparece      |
      | contato@empresa-alfa.example   | CATCH_ALL      | false           | aparece      |
      | contato@empresa-alfa.example   | UNKNOWN        | false           | aparece      |
      | contato@empresa-alfa.example   | NOT_CHECKED    | false           | aparece      |
      | contato@empresa-alfa.example   | DELIVERABLE    | false           | aparece      |

  # novo 2026-12-21 ADR-0005 (coluna "origem" passou a "origin"; looks_personal e deobfuscated acrescentadas)
  @R16
  Cenário: linha exportada mostra origem, departamento, status e data de verificação
    Dado o contato de site "rh@empresa-alfa.example" no domínio "empresa-alfa.example" com departamento "HUMAN_RESOURCES" e confiança 0.9
    E a evidência do contato em "https://empresa-alfa.example/contato" capturada em "2026-12-01T10:00:00Z"
    E a verificação do contato com status "DELIVERABLE" em "2026-12-10T08:30:00Z"
    Quando o cliente autenticado exporta "CONTACTS"
    Então a linha de "rh@empresa-alfa.example" tem as colunas
      | coluna                 | valor                                |
      | tipo_contato           | EMAIL                                |
      | departamento           | HUMAN_RESOURCES                      |
      | confianca_departamento | 0.90                                 |
      | origin                 | SITE                                 |
      | dominio                | empresa-alfa.example                 |
      | vinculo_origem         | INFORMED                             |
      | url_evidencia          | https://empresa-alfa.example/contato |
      | evidencia_em           | 2026-12-01T10:00:00Z                 |
      | status_validacao       | DELIVERABLE                          |
      | verificado_em          | 2026-12-10T08:30:00Z                 |
      | looks_personal         | false                                |
      | deobfuscated           | false                                |

  # novo 2026-12-21 ADR-0005
  @R16
  Cenário: cabeçalho tem as três colunas de origem e marcação e não tem a coluna antiga
    Dado o contato importado "contato@empresa-alfa.example" da empresa "Alfa"
    Quando o cliente autenticado exporta "CONTACTS"
    Então o cabeçalho do CSV tem 23 colunas
    E a coluna 10 do cabeçalho é "origin"
    E as duas últimas colunas do cabeçalho são "looks_personal" e "deobfuscated"
    E o cabeçalho do CSV não tem a coluna "origem"

  @R16
  Cenário: telefone exportado não alega linha ativa
    Dado o contato de site "+552133334444" no domínio "empresa-alfa.example" com verificação "FORMAT_VALID" e tipo de linha "FIXED"
    Quando o cliente autenticado exporta "CONTACTS"
    Então a linha de "+552133334444" tem "status_validacao" igual a "FORMAT_VALID"
    E a linha de "+552133334444" tem "tipo_linha" igual a "FIXED"
    E o cabeçalho do CSV não tem coluna com "ativo", "whatsapp" ou "titular" no nome

  @R16
  Cenário: formato do arquivo
    Dado o contato importado "contato@empresa-alfa.example" da empresa "Alfa"
    Quando o cliente autenticado exporta "CONTACTS"
    Então o CSV está em UTF-8 sem BOM
    E o separador é vírgula e todas as células estão entre aspas duplas
    E as linhas terminam com CRLF
    E o CNPJ da empresa "Alfa" sai com 14 caracteres, como texto

  @R16
  Cenário: ordem das linhas é determinística
    Dado 30 empresas ativas, cada uma com 2 contatos importados
    Quando o cliente autenticado exporta "CONTACTS" duas vezes
    Então os dois arquivos são idênticos byte a byte
    E as linhas estão ordenadas por "cnpj", depois "tipo_contato", depois "valor"

  @R17
  Cenário: score vem da função da trilha de score
    Dado o contato de site "rh@empresa-alfa.example" no domínio "empresa-alfa.example"
    E a função de score fake devolve 73 para qualquer contato
    Quando o cliente autenticado exporta "CONTACTS"
    Então a linha de "rh@empresa-alfa.example" tem "score" igual a "73"
    E a função de score fake foi chamada 1 vez

  @R17
  Cenário: filtro de score mínimo
    Dado o contato de site "rh@empresa-alfa.example" no domínio "empresa-alfa.example"
    E o contato de site "geral@empresa-alfa.example" no domínio "empresa-alfa.example"
    E a função de score fake devolve 80 para "rh@empresa-alfa.example" e 40 para "geral@empresa-alfa.example"
    Quando o cliente autenticado exporta "CONTACTS" com min_score 50
    Então o CSV tem 1 linha de dados
    E o valor "geral@empresa-alfa.example" não aparece no CSV

  @R17 @privacidade
  Cenário: score alto não supera supressão
    Dado o contato de site "rh@empresa-alfa.example" no domínio "empresa-alfa.example"
    E a função de score fake devolve 100 para qualquer contato
    E o hash de "rh@empresa-alfa.example" inserido diretamente na lista de supressão
    Quando o cliente autenticado exporta "CONTACTS"
    Então o CSV tem 0 linhas de dados

  @R18 @seguranca
  Esquema do Cenário: célula que começa com caractere de fórmula é neutralizada
    Dado a empresa "Alfa" tem a razão social <razao_social>
    E o contato importado "contato@empresa-alfa.example" da empresa "Alfa"
    Quando o cliente autenticado exporta "CONTACTS"
    Então a célula "razao_social" da empresa "Alfa" é <celula>

    Exemplos:
      | razao_social                        | celula                               |
      | "=HYPERLINK(\"http://x.example\")"  | "'=HYPERLINK(\"http://x.example\")"  |
      | "+SOMA(A1:A9)"                      | "'+SOMA(A1:A9)"                      |
      | "-2+3"                              | "'-2+3"                              |
      | "@SUM(1)"                           | "'@SUM(1)"                           |
      | "<TAB>=1+1"                         | "' =1+1"                             |
      | "<CR>=1+1"                          | "' =1+1"                             |
      | "   =1+1"                           | "'   =1+1"                           |
      | "＝1+1"                             | "'＝1+1"                             |
      | "Alfa = Beta Ltda"                  | "Alfa = Beta Ltda"                   |
      | "Alfa-Beta Ltda"                    | "Alfa-Beta Ltda"                     |

  @R18 @seguranca
  Cenário: URL de evidência e valor de contato também são neutralizados
    Dado o contato importado "+promo@empresa-alfa.example" da empresa "Alfa"
    Quando o cliente autenticado exporta "CONTACTS"
    Então a célula "valor" dessa linha é "'+promo@empresa-alfa.example"

  # novo 2026-12-21 ADR-0005
  @R18 @seguranca
  Cenário: valor de contato da Receita também é neutralizado
    Dado o contato da Receita "+cadastro@empresa-alfa.example" da empresa "Alfa"
    Quando o cliente autenticado exporta "CONTACTS"
    Então a célula "valor" dessa linha é "'+cadastro@empresa-alfa.example"
    E a célula "origin" dessa linha é "REGISTRY"

  @R18
  Cenário: telefone em E.164 estrito mantém o sinal de mais
    Dado o contato de site "+552133334444" no domínio "empresa-alfa.example"
    Quando o cliente autenticado exporta "CONTACTS"
    Então a célula "valor" dessa linha é "+552133334444"

  @R18 @seguranca
  Cenário: quebra de linha e aspas dentro da célula não criam linhas nem colunas
    Dado a empresa "Alfa" tem a razão social "Alfa \"Matriz\"<LF>=cmd,Ltda"
    E o contato importado "contato@empresa-alfa.example" da empresa "Alfa"
    Quando o cliente autenticado exporta "CONTACTS"
    Então o CSV tem 1 linha de dados
    E a linha tem exatamente o número de colunas do cabeçalho
    E a célula "razao_social" da empresa "Alfa" é "Alfa \"Matriz\" =cmd,Ltda"

  @R19 @privacidade
  Cenário: exportação não escreve contatos no log
    Dado o contato de site "rh@empresa-alfa.example" no domínio "empresa-alfa.example"
    E o contato de site "+552133334444" no domínio "empresa-alfa.example"
    Quando o cliente autenticado exporta "CONTACTS"
    Então o log registra o evento "export.completed" com "rows" 2
    E o texto "rh@empresa-alfa.example" não aparece no log
    E o texto "552133334444" não aparece no log
