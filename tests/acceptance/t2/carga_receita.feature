# language: pt
# SUSPENSO em 2026-12-23 (ADR-0008, PM5, autorizado pelo dono): modo dados abertos da Receita,
# spec 02 Parte II. Nenhum test_*.py aponta para este arquivo; ele fica fora da coleta.
# Não ative os steps. Volta a valer só se a Parte II for reativada.
@t2 @suspenso
Funcionalidade: Carga do cadastro da Receita cruzada com as empresas importadas
  Para saber sem custo quais empresas estão ativas
  Como operador do lote
  Quero carregar os dados abertos do CNPJ guardando só os registros das empresas que importei

  Contexto:
    Dado as empresas importadas com CNPJ "11222333000181", "11222333000262", "22333444000181" e "A1B2C3D4000193"
    E um diretório de snapshot "2026-12" com o arquivo de Estabelecimentos:
      | cnpj           | matriz_filial | situacao | data_situacao | cnae    | email                          |
      | 11222333000181 | 1             | 02       | 20200115      | 6201501 | contato@empresa.example        |
      | 11222333000262 | 2             | 08       | 20231130      | 6201501 |                                |
      | 22333444000181 | 1             | 04       | 20220301      | 4711302 | fiscal@exemplo-dois.example    |
      | A1B2C3D4000193 | 1             | 2        | 20260801      | 6202300 |                                |
      | 33444555000181 | 1             | 02       | 20190510      | 4711302 | contato@nao-importada.example  |
    E o arquivo de Empresas do snapshot:
      | cnpj_basico | natureza_juridica |
      | 11222333    | 2062              |
      | 22333444    | 2135              |
      | A1B2C3D4    | 2062              |
      | 33444555    | 2062              |

  @R3 @R10
  Cenário: só os CNPJs importados entram em registry_records
    Quando a carga do snapshot "2026-12" é executada
    Então existem exatamente 4 registros do cadastro
    E não existe registro do cadastro para o CNPJ "33444555000181"
    E todos os registros do cadastro têm snapshot "2026-12"
    E o resumo da carga informa 5 linhas lidas e 4 cruzadas
    E o log da carga informa 0 importados sem registro

  @R4 @R5
  Esquema do Cenário: situação, data, matriz, CNAE e natureza são guardados
    Quando a carga do snapshot "2026-12" é executada
    Então o registro do CNPJ "<cnpj>" tem situação <situacao>, data "<data>", matriz <matriz>, CNAE "<cnae>" e natureza "<natureza>"

    Exemplos:
      | cnpj           | situacao | data       | matriz | cnae    | natureza |
      | 11222333000181 | ACTIVE   | 2020-01-15 | sim    | 6201501 | 2062     |
      | 11222333000262 | CLOSED   | 2023-11-30 | não    | 6201501 | 2062     |
      | 22333444000181 | UNFIT    | 2022-03-01 | sim    | 4711302 | 2135     |
      | A1B2C3D4000193 | ACTIVE   | 2026-08-01 | sim    | 6202300 | 2062     |

  @R4
  Esquema do Cenário: código de situação cadastral é mapeado com ou sem zero à esquerda
    Dado o estabelecimento "11222333000181" do snapshot tem situação "<codigo>"
    Quando a carga do snapshot "2026-12" é executada
    Então o registro do CNPJ "11222333000181" tem situação <situacao>

    Exemplos:
      | codigo | situacao  |
      | 01     | VOID      |
      | 1      | VOID      |
      | 02     | ACTIVE    |
      | 2      | ACTIVE    |
      | 03     | SUSPENDED |
      | 3      | SUSPENDED |
      | 04     | UNFIT     |
      | 4      | UNFIT     |
      | 08     | CLOSED    |
      | 8      | CLOSED    |

  @R4
  Esquema do Cenário: código de situação desconhecido não gera registro
    Dado o estabelecimento "11222333000181" do snapshot tem situação "<codigo>"
    Quando a carga do snapshot "2026-12" é executada
    Então não existe registro do cadastro para o CNPJ "11222333000181"
    E existem exatamente 3 registros do cadastro
    E o log da carga informa 1 estabelecimentos com situação desconhecida

    Exemplos:
      | codigo |
      | 99     |
      |        |
      | A      |

  @R5
  Esquema do Cenário: data de situação ausente ou inválida fica vazia sem rejeitar o registro
    Dado o estabelecimento "11222333000181" do snapshot tem data de situação "<valor>"
    Quando a carga do snapshot "2026-12" é executada
    Então o registro do CNPJ "11222333000181" tem situação ACTIVE e data de situação vazia

    Exemplos:
      | valor    |
      |          |
      | 0        |
      | 00000000 |
      | 20201345 |

  @R10
  Cenário: recarregar o mesmo snapshot não duplica nem altera os registros
    Dado a carga do snapshot "2026-12" foi executada
    Quando a carga do snapshot "2026-12" é executada
    Então existem exatamente 4 registros do cadastro
    E o conteúdo dos registros é igual ao da primeira carga

  @R10
  Cenário: snapshot mais novo substitui e snapshot mais antigo não regride
    Dado a carga do snapshot "2026-12" foi executada
    E um diretório de snapshot "2026-11" em que o estabelecimento "11222333000181" tem situação "08"
    Quando a carga do snapshot "2026-11" é executada
    Então o registro do CNPJ "11222333000181" tem situação ACTIVE
    E todos os registros do cadastro têm snapshot "2026-12"
    E o log da carga informa 4 registros ignorados por snapshot mais antigo

  @R3
  Cenário: CNPJ importado que não está na base fica sem registro e é contado
    Dado a empresa importada com CNPJ "44555666000181"
    Quando a carga do snapshot "2026-12" é executada
    Então não existe registro do cadastro para o CNPJ "44555666000181"
    E o log da carga informa 1 importados sem registro

  @R1 @R2 @privacidade
  Cenário: só os arquivos de Estabelecimentos e Empresas são abertos
    Dado o diretório do snapshot também contém os arquivos "K0000.SOCIOCSV", "K0000.SIMPLES.CSV" e "LEIAME.txt"
    Quando a carga do snapshot "2026-12" é executada
    Então somente os arquivos de Estabelecimentos e de Empresas foram abertos
    E existem exatamente 4 registros do cadastro

  # novo 2026-12-21 ADR-0005 (substitui "telefones, endereço, nomes e razão social nunca são lidos")
  @R2 @R16 @privacidade
  Cenário: fax, endereço, nomes e razão social nunca são lidos
    Dado todas as colunas não usadas dos arquivos do snapshot estão preenchidas com o marcador "NAO-LER"
    Quando a carga do snapshot "2026-12" é executada
    Então nenhum dado materializado pela carga contém o marcador "NAO-LER"
    E nenhuma tabela nem o log contém o marcador "NAO-LER"

  @R1 @R15
  Esquema do Cenário: diretório de snapshot inutilizável falha antes de gravar
    Dado um diretório de snapshot "2026-12" <defeito>
    Quando a carga do snapshot "2026-12" é executada
    Então a carga falha com o erro <erro>
    E existem exatamente 0 registros do cadastro

    Exemplos:
      | defeito                                   | erro                         |
      | inexistente                               | REGISTRY_DIR_NOT_FOUND       |
      | sem arquivo de Estabelecimentos           | REGISTRY_FILES_MISSING       |
      | sem arquivo de Empresas                   | REGISTRY_FILES_MISSING       |
      | só com arquivos .zip                      | REGISTRY_FILES_NOT_EXTRACTED |
      | com Estabelecimentos de 29 colunas        | REGISTRY_LAYOUT_MISMATCH     |

  @R14
  Esquema do Cenário: identificador de snapshot inválido é recusado
    Quando o comando "registry load --dir <dir> --snapshot <snapshot>" é executado
    Então o comando termina com código 2
    E existem exatamente 0 registros do cadastro

    Exemplos:
      | dir            | snapshot |
      | /data/rfb/2026 | 2026     |
      | /data/rfb/x    | dez-2026 |
      | /data/rfb/x    | 2026-13  |

  # novo 2026-12-21 ADR-0005 (alterado: a saída também não contém telefone)
  @R14
  Cenário: comando registry load carrega e imprime só contagens
    Quando o comando "registry load" é executado com o diretório do snapshot e "--snapshot 2026-12"
    Então o comando termina com código 0
    E a saída contém 5 linhas lidas e 4 cruzadas
    E a saída não contém CNPJ, domínio, e-mail nem telefone

  @R14 @R15
  Cenário: comando registry load com diretório sem os arquivos sai com erro e só o código
    Dado um diretório de snapshot "2026-12" sem arquivo de Empresas
    Quando o comando "registry load" é executado com o diretório do snapshot e "--snapshot 2026-12"
    Então o comando termina com código 1
    E a saída de erro contém "REGISTRY_FILES_MISSING"
    E existem exatamente 0 registros do cadastro

  @R3 @lento
  Cenário: a base é lida em streaming sem ir inteira para o banco nem para a memória
    Dado um arquivo de Estabelecimentos gerado com 200000 linhas fictícias das quais 4 são de empresas importadas
    Quando a carga do snapshot "2026-12" é executada
    Então existem exatamente 4 registros do cadastro
    E nenhuma gravação no banco teve mais de 1000 linhas
    E nenhum lote materializado em Python teve mais de 50000 linhas
