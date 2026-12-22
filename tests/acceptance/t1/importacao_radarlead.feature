# language: pt
# Spec 01 §7 (ADR-0008). Arquivo criado em 2026-12-22, com a aprovação da spec 01 pelo dono.
# Os 18 cenários são os da spec, sem mudança de texto. Única diferença: a tag @radarlead não é usada,
# porque não está registrada em pyproject.toml (congelado, --strict-markers).
@t1
Funcionalidade: Importação da lista exportada pelo RadarLead
  Para validar os contatos das empresas que o RadarLead descobriu
  Como operador do lote
  Quero importar o CSV de "radarlead exportar" como ele é, sem editar o arquivo

  # novo 2026-12-21 ADR-0008
  @R21 @R22
  Cenário: a exportação do RadarLead é reconhecida pelo cabeçalho e vira empresas
    Dado um arquivo do RadarLead "barbearias-SC.csv" com os leads:
      | CNPJ               | Razão Social           | Nome            | Município     | UF |
      | 11.222.333/0001-81 | Exemplo Um Ltda        | Barbearia Um    | Florianópolis | SC |
      | 22.333.444/0001-81 | Exemplo Dois Comercio  | Barbearia Dois  | Joinville     | SC |
    Quando o arquivo "barbearias-SC.csv" é importado
    Então a importação termina COMPLETED com 2 linhas aceitas e 0 rejeitadas
    E a empresa "11222333000181" tem razão social "Exemplo Um Ltda" e nome fantasia "Barbearia Um"
    E a empresa "11222333000181" tem cidade "Florianópolis" e UF "SC"
    E a importação registra o nome "barbearias-SC.csv" e o SHA-256 do arquivo
    E o log da importação informa o formato "radarlead"

  # novo 2026-12-21 ADR-0008
  @R21
  Esquema do Cenário: sem a assinatura completa o arquivo é tratado como CSV genérico
    Dado um arquivo CSV "quase.csv" com o cabeçalho do RadarLead sem a coluna "<coluna>" e 1 lead com e-mail "contato@empresa.example"
    Quando o arquivo "quase.csv" é importado
    Então o log da importação informa o formato "generic"
    E a empresa do arquivo não tem nenhum contato

    Exemplos:
      | coluna     |
      | id         |
      | Estado     |
      | Via/Origem |

  # novo 2026-12-21 ADR-0008
  @R24
  Cenário: e-mail e telefones da lista viram contatos de origem REGISTRY
    Dado um arquivo do RadarLead "lista.csv" com os leads:
      | CNPJ               | E-mail                  | Telefone        | Telefone 2      |
      | 11.222.333/0001-81 | contato@empresa.example | (48) 99999-0001 | (48) 3000-0002  |
    Quando o arquivo "lista.csv" é importado
    Então a empresa "11222333000181" tem exatamente 3 contatos
    E a empresa "11222333000181" tem o contato de e-mail "contato@empresa.example" de origem REGISTRY
    E a empresa "11222333000181" tem o contato de telefone "+5548999990001" de origem REGISTRY
    E a empresa "11222333000181" tem o contato de telefone "+554830000002" de origem REGISTRY

  # novo 2026-12-21 ADR-0008
  @R24
  Cenário: e-mail da lista não gera vínculo de domínio na importação
    Dado um arquivo do RadarLead "lista.csv" com os leads:
      | CNPJ               | E-mail                  |
      | 11.222.333/0001-81 | contato@empresa.example |
    Quando o arquivo "lista.csv" é importado
    Então a empresa "11222333000181" tem o contato de e-mail "contato@empresa.example" de origem REGISTRY
    E a empresa "11222333000181" não tem nenhum vínculo de domínio

  # novo 2026-12-21 ADR-0008
  @R22 @R7
  Cenário: site da lista vira candidato INFORMED e "CNPJ no Site?" não confirma nada
    Dado um arquivo do RadarLead "lista.csv" com os leads:
      | CNPJ               | Site                         | CNPJ no Site? |
      | 11.222.333/0001-81 | https://www.empresa.example/ | sim           |
    Quando o arquivo "lista.csv" é importado
    Então a empresa "11222333000181" tem um vínculo CANDIDATE de origem INFORMED com o domínio "empresa.example"
    E nenhum vínculo da empresa "11222333000181" está CONFIRMED

  # novo 2026-12-21 ADR-0008
  @R25
  Cenário: WhatsApp em número vira contato de telefone de origem IMPORT
    Dado um arquivo do RadarLead "lista.csv" com os leads:
      | CNPJ               | WhatsApp           |
      | 11.222.333/0001-81 | '+55 48 99999-0003 |
    Quando o arquivo "lista.csv" é importado
    Então a empresa "11222333000181" tem o contato de telefone "+5548999990003" de origem IMPORT

  # novo 2026-12-21 ADR-0008
  @R25
  Cenário: WhatsApp que não é número é descartado com aviso, sem extrair nada do link
    Dado um arquivo do RadarLead "lista.csv" com os leads:
      | CNPJ               | WhatsApp                      |
      | 11.222.333/0001-81 | https://wa.me/5548999990003   |
    Quando o arquivo "lista.csv" é importado
    Então a importação termina COMPLETED com 1 linhas aceitas e 0 rejeitadas
    E a empresa "11222333000181" não tem nenhum contato
    E o log da importação conta 1 avisos do tipo "whatsapp_invalid"

  # novo 2026-12-21 ADR-0008
  @R24
  Cenário: o mesmo número em Telefone e WhatsApp vira um contato só, de origem REGISTRY
    Dado um arquivo do RadarLead "lista.csv" com os leads:
      | CNPJ               | Telefone        | WhatsApp      |
      | 11.222.333/0001-81 | (48) 99999-0001 | 48999990001   |
    Quando o arquivo "lista.csv" é importado
    Então a empresa "11222333000181" tem exatamente 1 contatos
    E a empresa "11222333000181" tem o contato de telefone "+5548999990001" de origem REGISTRY

  # novo 2026-12-21 ADR-0008
  @R23
  Cenário: o apóstrofo de proteção contra fórmula é retirado antes de ler a célula
    Dado um arquivo do RadarLead "lista.csv" com os leads:
      | CNPJ               | Razão Social       | Nome             |
      | 11.222.333/0001-81 | '=Exemplo Um Ltda  | 'Aspas Barbearia |
    Quando o arquivo "lista.csv" é importado
    Então a empresa "11222333000181" tem razão social "=Exemplo Um Ltda" e nome fantasia "'Aspas Barbearia"

  # novo 2026-12-21 ADR-0008
  @R26
  Cenário: lead sem CNPJ é rejeitado sem derrubar o lote
    Dado um arquivo do RadarLead "lista.csv" com os leads:
      | id                | CNPJ               | Nome           |
      |                   | 11.222.333/0001-81 | Barbearia Um   |
      | ext:osm:123456    |                    | Barbearia Rua  |
      | resgate:osm:789   |                    | Barbearia Vila |
    Quando o arquivo "lista.csv" é importado
    Então a importação termina COMPLETED com 1 linhas aceitas e 2 rejeitadas
    E o relatório de rejeições contém a linha 3 com o motivo IMPORT_CNPJ_MISSING
    E o relatório de rejeições contém a linha 4 com o motivo IMPORT_CNPJ_MISSING
    E existem exatamente 1 empresas no banco

  # novo 2026-12-21 ADR-0008
  @R26
  Cenário: leads de qualquer estado são importados e o estado é só contado
    Dado um arquivo do RadarLead "lista.csv" com os leads:
      | CNPJ               | Estado      |
      | 11.222.333/0001-81 | confirmado  |
      | 22.333.444/0001-81 | indício     |
      | 33.444.555/0001-81 | não achado  |
      | 44.555.666/0001-81 | Outro Valor |
    Quando o arquivo "lista.csv" é importado
    Então a importação termina COMPLETED com 4 linhas aceitas e 0 rejeitadas
    E existem exatamente 4 empresas no banco
    E o log da importação conta os estados de lead: 1 "confirmed", 1 "hint", 1 "not_found" e 1 "other"

  # novo 2026-12-21 ADR-0008
  @R27 @privacidade
  Cenário: colunas que não são usadas nunca saem do arquivo
    Dado um arquivo do RadarLead "lista.csv" com 3 leads fictícios de CNPJ válido
    Quando o arquivo "lista.csv" é importado
    Então nenhum dado lido do arquivo contém o marcador "NAO-LER"
    E o marcador "NAO-LER" não aparece em nenhuma tabela nem no log

  # novo 2026-12-21 ADR-0008
  @R24 @R10 @privacidade
  Cenário: contato suprimido não entra pela lista do RadarLead
    Dado o e-mail "contato@empresa.example" está na lista de supressão
    E o telefone "+5548999990001" está na lista de supressão
    E um arquivo do RadarLead "lista.csv" com os leads:
      | CNPJ               | E-mail                  | Telefone        | Telefone 2     |
      | 11.222.333/0001-81 | contato@empresa.example | (48) 99999-0001 | (48) 3000-0002 |
    Quando o arquivo "lista.csv" é importado
    Então a empresa "11222333000181" tem exatamente 1 contatos
    E a empresa "11222333000181" tem o contato de telefone "+554830000002" de origem REGISTRY
    E o log da importação conta 2 contatos suprimidos

  # novo 2026-12-21 ADR-0008
  @R24 @R17 @privacidade
  Cenário: e-mail e telefone da lista não aparecem em claro no log
    Dado um arquivo do RadarLead "lista.csv" com os leads:
      | CNPJ               | E-mail                  | Telefone        |
      | 11.222.333/0001-81 | contato@empresa.example | (48) 99999-0001 |
    Quando o arquivo "lista.csv" é importado
    Então o log não contém "contato@empresa.example", "999990001" nem "99999-0001"

  # novo 2026-12-21 ADR-0008
  @R28 @R12
  Cenário: reexportar o mesmo nicho atualiza as empresas sem duplicar
    Dado um arquivo do RadarLead "barbearias-SC.csv" com 100 leads fictícios de CNPJ válido
    E o arquivo "barbearias-SC.csv" foi importado
    E um arquivo do RadarLead "barbearias-SC-v2.csv" com os mesmos 100 leads e mais 10 leads novos
    Quando o arquivo "barbearias-SC-v2.csv" é importado
    Então a importação termina COMPLETED com 110 linhas aceitas e 0 rejeitadas
    E existem exatamente 110 empresas no banco
    E existem exatamente 2 importações de empresas registradas
    E as 110 empresas pertencem à importação de "barbearias-SC-v2.csv"

  # novo 2026-12-21 ADR-0008
  @R21 @R8
  Cenário: o CSV genérico continua gravando origem IMPORT e o vínculo IMPORT_EMAIL
    Dado um arquivo CSV "generico.csv" com as linhas:
      | cnpj           | razao_social    | email                   |
      | 11222333000181 | Exemplo Um Ltda | contato@empresa.example |
    Quando o arquivo "generico.csv" é importado
    Então o log da importação informa o formato "generic"
    E a empresa "11222333000181" tem o contato de e-mail "contato@empresa.example" de origem IMPORT
    E a empresa "11222333000181" tem um vínculo CANDIDATE de origem IMPORT_EMAIL com o domínio "empresa.example"

  # novo 2026-12-21 ADR-0008
  @R21 @R15
  Cenário: o arquivo JSON do RadarLead não é aceito
    Dado um arquivo "barbearias-SC.json" com um documento JSON de leads
    Quando o arquivo "barbearias-SC.json" é importado
    Então a importação é recusada com o erro de arquivo IMPORT_MISSING_REQUIRED_COLUMN
    E existem exatamente 0 empresas no banco

  # novo 2026-12-21 ADR-0008
  @R16 @R21
  Cenário: o comando import-companies importa a lista do RadarLead sem opção extra
    Dado um arquivo do RadarLead "barbearias-SC.csv" com 3 leads fictícios de CNPJ válido
    Quando o comando "import-companies --file barbearias-SC.csv" é executado
    Então o comando termina com código 0
    E a saída contém o identificador da importação, 3 aceitas e 0 rejeitadas
    E a saída não contém nenhum valor de célula do arquivo
