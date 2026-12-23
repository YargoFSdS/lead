# language: pt
# SUSPENSO em 2026-12-23 (ADR-0008, PM5, autorizado pelo dono): modo dados abertos da Receita,
# spec 02 Parte II. Nenhum test_*.py aponta para este arquivo; ele fica fora da coleta.
# Não ative os steps. Volta a valer só se a Parte II for reativada.
@t2 @suspenso
Funcionalidade: Contatos do cadastro da Receita
  Para validar e exportar também os contatos que a empresa declarou no cadastro público
  Como operador do lote
  Quero que o e-mail e os telefones 1 e 2 do estabelecimento virem contatos da empresa com origem REGISTRY

  Contexto:
    Dado a empresa importada com CNPJ "11222333000181"

  # novo 2026-12-21 ADR-0005
  @R11
  Cenário: e-mail e telefones 1 e 2 viram contatos da empresa com origem REGISTRY
    Dado um diretório de snapshot "2026-12" com o arquivo de Estabelecimentos:
      | cnpj           | situacao | email                   | ddd1 | telefone1 | ddd2 | telefone2 |
      | 11222333000181 | 02       | Fiscal@Empresa.Example  | 21   | 30000000  | 11   | 999990000 |
    Quando a carga do snapshot "2026-12" é executada
    Então a empresa "11222333000181" tem exatamente 3 contatos
    E a empresa "11222333000181" tem o contato de e-mail "fiscal@empresa.example" de origem REGISTRY
    E a empresa "11222333000181" tem o contato de telefone "+552130000000" de origem REGISTRY
    E a empresa "11222333000181" tem o contato de telefone "+5511999990000" de origem REGISTRY
    E nenhum contato da empresa "11222333000181" está marcado como pessoa física nem como desofuscado
    E o log da carga informa 1 contatos de e-mail e 2 contatos de telefone
    E o registro do CNPJ "11222333000181" tem domínio de e-mail "empresa.example" do tipo CORPORATE

  # novo 2026-12-21 ADR-0005
  @R11
  Cenário: e-mail em provedor gratuito também vira contato
    Dado que "webmail-gratis.example" está na lista de provedores gratuitos
    E um diretório de snapshot "2026-12" com o arquivo de Estabelecimentos:
      | cnpj           | situacao | email                               |
      | 11222333000181 | 02       | maria.exemplo@webmail-gratis.example |
    Quando a carga do snapshot "2026-12" é executada
    Então a empresa "11222333000181" tem o contato de e-mail "maria.exemplo@webmail-gratis.example" de origem REGISTRY
    E o registro do CNPJ "11222333000181" tem domínio de e-mail "webmail-gratis.example" do tipo FREE_PROVIDER

  # novo 2026-12-21 ADR-0005
  @R11
  Esquema do Cenário: e-mail ou telefone inválido não vira contato e é contado
    Dado um diretório de snapshot "2026-12" com o arquivo de Estabelecimentos:
      | cnpj           | situacao | email   | ddd1   | telefone1   |
      | 11222333000181 | 02       | <email> | <ddd1> | <telefone1> |
    Quando a carga do snapshot "2026-12" é executada
    Então a empresa "11222333000181" tem exatamente <contatos> contatos
    E o log da carga informa <email_inv> e-mails inválidos e <fone_inv> telefones inválidos
    E existem exatamente 1 registros do cadastro

    Exemplos:
      | email                                   | ddd1 | telefone1 | contatos | email_inv | fone_inv |
      | sem-arroba.example                      | 21   | 30000000  | 1        | 1         | 0        |
      | contato@empresa.example;x@outra.example | 21   | 30000000  | 1        | 1         | 0        |
      | contato@empresa.example                 | 21   | 123       | 1        | 0         | 1        |
      | contato@empresa.example                 |      | 30000000  | 1        | 0         | 1        |
      | contato@empresa.example                 | 21   |           | 1        | 0         | 0        |
      |                                         |      |           | 0        | 0         | 0        |

  # novo 2026-12-21 ADR-0005
  @R11
  Cenário: telefone repetido nas duas posições vira um contato só
    Dado um diretório de snapshot "2026-12" com o arquivo de Estabelecimentos:
      | cnpj           | situacao | ddd1 | telefone1 | ddd2 | telefone2 |
      | 11222333000181 | 02       | 21   | 30000000  | 21   | 30000000  |
    Quando a carga do snapshot "2026-12" é executada
    Então a empresa "11222333000181" tem exatamente 1 contatos

  # novo 2026-12-21 ADR-0005
  @R11 @privacidade
  Cenário: contato suprimido não entra pela carga do cadastro
    Dado o valor "fiscal@empresa.example" está na lista de supressão
    E o valor "+552130000000" está na lista de supressão
    E um diretório de snapshot "2026-12" com o arquivo de Estabelecimentos:
      | cnpj           | situacao | email                   | ddd1 | telefone1 | ddd2 | telefone2 |
      | 11222333000181 | 02       | Fiscal@Empresa.Example  | 21   | 30000000  | 11   | 999990000 |
    Quando a carga do snapshot "2026-12" é executada
    Então a empresa "11222333000181" tem exatamente 1 contatos
    E a empresa "11222333000181" tem o contato de telefone "+5511999990000" de origem REGISTRY
    E o log da carga informa 2 contatos suprimidos
    E existem exatamente 1 registros do cadastro

  # novo 2026-12-21 ADR-0005
  @R11
  Esquema do Cenário: estabelecimento não ativo ou de situação desconhecida não gera contato
    Dado um diretório de snapshot "2026-12" com o arquivo de Estabelecimentos:
      | cnpj           | situacao   | email                   | ddd1 | telefone1 |
      | 11222333000181 | <situacao> | fiscal@empresa.example  | 21   | 30000000  |
    Quando a carga do snapshot "2026-12" é executada
    Então a empresa "11222333000181" tem exatamente 0 contatos

    Exemplos:
      | situacao |
      | 01       |
      | 03       |
      | 04       |
      | 08       |
      | 99       |

  # novo 2026-12-21 ADR-0005
  @R10 @R11
  Cenário: recarregar o mesmo snapshot não duplica contatos
    Dado um diretório de snapshot "2026-12" com o arquivo de Estabelecimentos:
      | cnpj           | situacao | email                   | ddd1 | telefone1 |
      | 11222333000181 | 02       | fiscal@empresa.example  | 21   | 30000000  |
    E a carga do snapshot "2026-12" foi executada
    Quando a carga do snapshot "2026-12" é executada
    Então a empresa "11222333000181" tem exatamente 2 contatos

  # novo 2026-12-21 ADR-0005
  @R10 @R11
  Cenário: carga de snapshot mais antigo não acrescenta contatos
    Dado um diretório de snapshot "2026-12" com o arquivo de Estabelecimentos:
      | cnpj           | situacao | email                   |
      | 11222333000181 | 02       | fiscal@empresa.example  |
    E a carga do snapshot "2026-12" foi executada
    E um diretório de snapshot "2026-11" com o arquivo de Estabelecimentos:
      | cnpj           | situacao | email                   |
      | 11222333000181 | 02       | antigo@empresa.example  |
    Quando a carga do snapshot "2026-11" é executada
    Então a empresa "11222333000181" tem exatamente 1 contatos
    E a empresa "11222333000181" tem o contato de e-mail "fiscal@empresa.example" de origem REGISTRY

  # novo 2026-12-21 ADR-0005
  @R11
  Cenário: valor que já veio na importação continua um contato só, com origem IMPORT
    Dado a empresa "11222333000181" já tem o contato importado "fiscal@empresa.example"
    E um diretório de snapshot "2026-12" com o arquivo de Estabelecimentos:
      | cnpj           | situacao | email                   |
      | 11222333000181 | 02       | fiscal@empresa.example  |
    Quando a carga do snapshot "2026-12" é executada
    Então a empresa "11222333000181" tem exatamente 1 contatos
    E a empresa "11222333000181" tem o contato de e-mail "fiscal@empresa.example" de origem IMPORT

  # novo 2026-12-21 ADR-0005
  @R11
  Cenário: matriz e filial recebem cada uma os contatos do próprio estabelecimento
    Dado a empresa importada com CNPJ "11222333000262"
    E um diretório de snapshot "2026-12" com o arquivo de Estabelecimentos:
      | cnpj           | situacao | email                   |
      | 11222333000181 | 02       | matriz@empresa.example  |
      | 11222333000262 | 02       | filial@empresa.example  |
    Quando a carga do snapshot "2026-12" é executada
    Então a empresa "11222333000181" tem exatamente 1 contatos
    E a empresa "11222333000181" tem o contato de e-mail "matriz@empresa.example" de origem REGISTRY
    E a empresa "11222333000262" tem exatamente 1 contatos
    E a empresa "11222333000262" tem o contato de e-mail "filial@empresa.example" de origem REGISTRY

  # novo 2026-12-21 ADR-0005
  @R2 @R11 @privacidade
  Cenário: o fax nunca é lido nem vira contato
    Dado um diretório de snapshot "2026-12" com o arquivo de Estabelecimentos:
      | cnpj           | situacao | ddd1 | telefone1 | ddd_fax | fax      |
      | 11222333000181 | 02       | 21   | 30000000  | 21      | 37776666 |
    Quando a carga do snapshot "2026-12" é executada
    Então a empresa "11222333000181" tem exatamente 1 contatos
    E nenhum dado materializado pela carga contém "37776666" em qualquer caixa
    E nenhuma tabela nem o log contém "37776666" em qualquer caixa

  # novo 2026-12-21 ADR-0005
  @R14 @R16 @privacidade
  Cenário: e-mail e telefone do cadastro não aparecem no log nem na saída do comando
    Dado um diretório de snapshot "2026-12" com o arquivo de Estabelecimentos:
      | cnpj           | situacao | email                   | ddd1 | telefone1 |
      | 11222333000181 | 02       | fiscal@empresa.example  | 21   | 30000000  |
    Quando o comando "registry load" é executado com o diretório do snapshot e "--snapshot 2026-12"
    Então o comando termina com código 0
    E a empresa "11222333000181" tem exatamente 2 contatos
    E o log não contém "fiscal@empresa.example"
    E o log não contém "30000000"
    E a saída não contém CNPJ, domínio, e-mail nem telefone

  # novo 2026-12-21 ADR-0005
  @R11
  Cenário: a carga não inventa endereço para empresa sem e-mail no cadastro
    Dado um diretório de snapshot "2026-12" com o arquivo de Estabelecimentos:
      | cnpj           | situacao | email |
      | 11222333000181 | 02       |       |
    Quando a carga do snapshot "2026-12" é executada
    Então a empresa "11222333000181" tem exatamente 0 contatos
    E o registro do CNPJ "11222333000181" não tem domínio de e-mail nem tipo de domínio
