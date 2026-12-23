# language: pt
# Spec 02 Parte I, §I.7 (ADR-0008). Arquivo criado em 2026-12-23, com a aprovação da spec 02 pelo dono.
# Os 14 cenários são os da spec, sem mudança de texto, e estão A APROVAR pelo dono.
# Única diferença: a tag @radarlead não é usada, porque não está registrada em pyproject.toml
# (congelado, --strict-markers); mesma decisão do dono para a T1 (plano T1, D2).
@t2
Funcionalidade: Registro do cadastro a partir da lista do RadarLead
  Para saber sem custo quais empresas seguem no pipeline, sem carregar a base da Receita
  Como operador do lote
  Quero que a lista exportada pelo RadarLead gere o registro das empresas que importei

  Contexto:
    Dado as empresas importadas com CNPJ "11222333000181", "11222333000262" e "A1B2C3D4000193"

  # novo 2026-12-21 ADR-0008
  @R17 @R19 @R20
  Cenário: só os CNPJs importados ganham registro, todos ativos
    Dado uma pasta de lista "SC" com o arquivo "barbearias-SC.csv":
      | CNPJ               | E-mail                         |
      | 11.222.333/0001-81 | contato@empresa.example        |
      | 11.222.333/0002-62 |                                |
      | A1B2C3D4000193     |                                |
      | 33.444.555/0001-81 | contato@nao-importada.example  |
    Quando a carga da lista "SC" com snapshot "2026-12" é executada
    Então existem exatamente 3 registros do cadastro
    E não existe registro do cadastro para o CNPJ "33444555000181"
    E todos os registros do cadastro têm situação ACTIVE e snapshot "2026-12"
    E o resumo da carga informa 4 linhas lidas e 3 cruzadas
    E o log da carga informa 0 importados sem registro

  # novo 2026-12-21 ADR-0008
  @R20
  Cenário: o registro guarda matriz pela ordem do CNPJ e deixa CNAE, natureza e data vazios
    Dado uma pasta de lista "SC" com o arquivo "barbearias-SC.csv":
      | CNPJ               |
      | 11.222.333/0001-81 |
      | 11.222.333/0002-62 |
    Quando a carga da lista "SC" com snapshot "2026-12" é executada
    Então o registro do CNPJ "11222333000181" indica matriz
    E o registro do CNPJ "11222333000262" não indica matriz
    E o registro do CNPJ "11222333000181" não tem CNAE, natureza jurídica nem data de situação

  # novo 2026-12-21 ADR-0008
  @R20
  Esquema do Cenário: o domínio do e-mail da lista vira sinal classificado
    Dado que "webmail-gratis.example" está na lista de provedores gratuitos
    E o domínio "contabilidade.example" está marcado como compartilhado com o motivo REGISTRY_ROOT_COUNT
    E uma pasta de lista "SC" com o arquivo "barbearias-SC.csv":
      | CNPJ               | E-mail  |
      | 11.222.333/0001-81 | <email> |
    Quando a carga da lista "SC" com snapshot "2026-12" é executada
    Então o registro do CNPJ "11222333000181" tem domínio de e-mail "<dominio>" do tipo <tipo>
    E o registro do CNPJ "11222333000181" não tem contagem de raízes

    Exemplos:
      | email                               | dominio                | tipo          |
      | Contato@Empresa.Example             | empresa.example        | CORPORATE     |
      | maria@webmail-gratis.example        | webmail-gratis.example | FREE_PROVIDER |
      | fiscal@contabilidade.example        | contabilidade.example  | SHARED        |

  # novo 2026-12-21 ADR-0008
  @R20
  Esquema do Cenário: e-mail ausente ou inválido deixa o registro sem domínio
    Dado uma pasta de lista "SC" com o arquivo "barbearias-SC.csv":
      | CNPJ               | E-mail  |
      | 11.222.333/0001-81 | <email> |
    Quando a carga da lista "SC" com snapshot "2026-12" é executada
    Então o registro do CNPJ "11222333000181" tem situação ACTIVE
    E o registro do CNPJ "11222333000181" não tem domínio de e-mail nem tipo de domínio
    E o log da carga informa <invalidos> e-mails sem domínio aproveitável

    Exemplos:
      | email              | invalidos |
      |                    | 0         |
      | sem-arroba.example | 1         |
      | contato@semponto   | 1         |

  # novo 2026-12-21 ADR-0008
  @R18 @R21 @privacidade
  Cenário: a carga só lê CNPJ e e-mail e não grava contato, domínio nem vínculo
    Dado uma pasta de lista "SC" com o arquivo "barbearias-SC.csv":
      | CNPJ               | E-mail                         | Telefone        |
      | 11.222.333/0001-81 | Fiscal.Marcador@Empresa.Example | (48) 99999-0001 |
    Quando a carga da lista "SC" com snapshot "2026-12" é executada
    Então nenhum dado materializado pela carga contém o marcador "NAO-LER"
    E nenhum dado materializado pela carga contém "99999-0001" em qualquer caixa
    E nenhuma coluna do registro do CNPJ "11222333000181" contém "fiscal.marcador" em qualquer caixa
    E o log não contém "fiscal.marcador" em qualquer caixa
    E nenhum contato foi criado
    E nenhum vínculo de domínio foi criado
    E o domínio "empresa.example" não foi criado na tabela de domínios

  # novo 2026-12-21 ADR-0008
  @R17 @privacidade
  Cenário: o JSON, a planilha e o resumo do RadarLead nunca são abertos
    Dado uma pasta de lista "SC" com o arquivo "barbearias-SC.csv":
      | CNPJ               |
      | 11.222.333/0001-81 |
    E a pasta "SC" também contém os arquivos "barbearias-SC.json", "barbearias-SC.xlsx" e "RESUMO-SC.md"
    Quando a carga da lista "SC" com snapshot "2026-12" é executada
    Então somente o arquivo "barbearias-SC.csv" foi aberto
    E existem exatamente 1 registros do cadastro

  # novo 2026-12-21 ADR-0008
  @R17
  Cenário: CSV sem o cabeçalho do RadarLead é ignorado e contado
    Dado uma pasta de lista "SC" com o arquivo "barbearias-SC.csv":
      | CNPJ               |
      | 11.222.333/0001-81 |
    E a pasta "SC" também contém um CSV genérico "outra.csv" com o CNPJ "11222333000262"
    Quando a carga da lista "SC" com snapshot "2026-12" é executada
    Então existem exatamente 1 registros do cadastro
    E não existe registro do cadastro para o CNPJ "11222333000262"
    E o log da carga informa 1 arquivos ignorados

  # novo 2026-12-21 ADR-0008
  @R17
  Esquema do Cenário: pasta inutilizável falha antes de gravar
    Dado uma pasta de lista "SC" <defeito>
    Quando a carga da lista "SC" com snapshot "2026-12" é executada
    Então a carga falha com o erro <erro>
    E existem exatamente 0 registros do cadastro

    Exemplos:
      | defeito                                   | erro                   |
      | inexistente                               | REGISTRY_DIR_NOT_FOUND |
      | vazia                                     | REGISTRY_FILES_MISSING |
      | só com um CSV genérico                    | REGISTRY_FILES_MISSING |
      | só com o arquivo "barbearias-SC.json"     | REGISTRY_FILES_MISSING |

  # novo 2026-12-21 ADR-0008
  @R18 @R19
  Cenário: linha sem CNPJ ou com CNPJ inválido é pulada e contada
    Dado uma pasta de lista "SC" com o arquivo "barbearias-SC.csv":
      | id             | CNPJ               |
      |                | 11.222.333/0001-81 |
      | ext:osm:123456 |                    |
      |                | 11.222.333/0001-80 |
    Quando a carga da lista "SC" com snapshot "2026-12" é executada
    Então existem exatamente 1 registros do cadastro
    E o log da carga informa 2 linhas ilegíveis
    E o log da carga informa 2 importados sem registro

  # novo 2026-12-21 ADR-0008
  @R19
  Cenário: CNPJ repetido em dois arquivos da pasta vale a primeira ocorrência
    Dado uma pasta de lista "SC" com o arquivo "a-SC.csv":
      | CNPJ               | E-mail                   |
      | 11.222.333/0001-81 | contato@primeira.example |
    E a pasta "SC" também tem o arquivo do RadarLead "b-SC.csv":
      | CNPJ               | E-mail                  |
      | 11.222.333/0001-81 | contato@segunda.example |
    Quando a carga da lista "SC" com snapshot "2026-12" é executada
    Então existem exatamente 1 registros do cadastro
    E o registro do CNPJ "11222333000181" tem domínio de e-mail "primeira.example" do tipo CORPORATE

  # novo 2026-12-21 ADR-0008
  @R10 @R20
  Cenário: recarregar a mesma lista não duplica e snapshot mais antigo não regride
    Dado uma pasta de lista "SC" com o arquivo "barbearias-SC.csv":
      | CNPJ               | E-mail                  |
      | 11.222.333/0001-81 | contato@empresa.example |
    E a carga da lista "SC" com snapshot "2026-12" foi executada
    Quando a carga da lista "SC" com snapshot "2026-11" é executada
    Então existem exatamente 1 registros do cadastro
    E todos os registros do cadastro têm situação ACTIVE e snapshot "2026-12"
    E o log da carga informa 1 registros ignorados por snapshot mais antigo

  # novo 2026-12-21 ADR-0008
  @R14 @R16 @privacidade
  Cenário: comando registry load lê a pasta da lista e imprime só contagens
    Dado uma pasta de lista "SC" com o arquivo "barbearias-SC.csv":
      | CNPJ               | E-mail                  |
      | 11.222.333/0001-81 | contato@empresa.example |
    Quando o comando "registry load" é executado com a pasta "SC" e "--snapshot 2026-12"
    Então o comando termina com código 0
    E a saída contém 1 linhas lidas e 1 cruzadas
    E a saída não contém CNPJ, domínio, e-mail nem telefone
    E o log não contém "contato@empresa.example"

  # novo 2026-12-21 ADR-0008
  @R22 @R12 @custo
  Cenário: empresa importada da lista e registrada segue para a descoberta gratuita
    Dado uma pasta de lista "SC" com o arquivo "barbearias-SC.csv":
      | CNPJ               |
      | 11.222.333/0001-81 |
    E a carga da lista "SC" com snapshot "2026-12" foi executada
    Quando a etapa REGISTRY roda para a empresa "11222333000181"
    Então o resultado da etapa é DONE
    E a próxima etapa proposta é DOMAIN_FREE
    E a elegibilidade da empresa fica ELIGIBLE
    E nenhuma chamada paga foi registrada

  # novo 2026-12-21 ADR-0008
  @R22 @R12
  Cenário: empresa importada que não está em nenhuma lista da pasta encerra sem custo
    Dado uma pasta de lista "SC" com o arquivo "barbearias-SC.csv":
      | CNPJ               |
      | 11.222.333/0001-81 |
    E a carga da lista "SC" com snapshot "2026-12" foi executada
    Quando a etapa REGISTRY roda para a empresa "11222333000262"
    Então nenhuma próxima etapa é proposta
    E a elegibilidade da empresa fica NOT_IN_REGISTRY
    E nenhuma chamada paga foi registrada
