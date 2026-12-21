# language: pt
@f0 @lento
Funcionalidade: Migração inicial e restrições do banco
  Para que as oito trilhas escrevam no mesmo esquema sem divergência
  Como dono do projeto
  Quero uma migração que sobe e desce por inteiro e um banco que recusa dados inconsistentes

  @R14
  Cenário: a migração sobe num banco vazio
    Dado um banco de migração vazio
    Quando a migração sobe até "head"
    Então existem exatamente as tabelas do modelo de dados:
      | tabela                  |
      | companies               |
      | registry_records        |
      | domains                 |
      | company_domains         |
      | evidence                |
      | company_domain_evidence |
      | contacts                |
      | contact_checks          |
      | imports                 |
      | jobs                    |
      | job_items               |
      | provider_usage          |
      | suppression_list        |

  @R14
  Cenário: a migração desce sem deixar resíduo
    Dado um banco de migração na revisão "head"
    Quando a migração desce até "base"
    Então não resta nenhuma tabela do projeto
    E não resta nenhum tipo enum do projeto

  @R14
  Cenário: a migração sobe de novo depois de descer
    Dado um banco de migração que já subiu e desceu
    Quando a migração sobe até "head"
    Então existem 13 tabelas do projeto

  @R14
  Cenário: modelos ORM e migração não divergem
    Dado um banco de migração na revisão "head"
    Quando os modelos ORM são comparados com o banco
    Então nenhuma diferença é encontrada

  @R13
  Cenário: enums do banco têm os mesmos valores dos enums do código
    Dado um banco de migração na revisão "head"
    Quando os tipos enum do banco são listados
    Então cada tipo enum do banco tem exatamente os valores do enum Python correspondente

  @R15
  Cenário: CNPJ duplicado é recusado pelo banco
    Dado a empresa "Exemplo Ltda" com CNPJ "11.222.333/0001-81"
    Quando outra linha de empresa com CNPJ "11222333000181" é inserida direto no banco
    Então o banco recusa a operação por violação de restrição

  @R15
  Esquema do Cenário: contato precisa de exatamente um dono
    Dado a empresa "Exemplo Ltda" com um CNPJ válido
    E o domínio "empresa.example" cadastrado
    Quando um contato é inserido direto no banco com dono "<dono>"
    Então o banco recusa a operação por violação de restrição

    Exemplos:
      | dono              |
      | empresa e domínio |
      | nenhum            |

  # novo 2026-12-21 ADR-0005 (exemplo "contato de origem REGISTRY com dono domínio")
  @R15
  Esquema do Cenário: o banco recusa valores fora do contrato
    Dado a empresa "Exemplo Ltda" com um CNPJ válido
    Quando a operação inválida "<operacao>" é tentada direto no banco
    Então o banco recusa a operação por violação de restrição

    Exemplos:
      | operacao                                         |
      | empresa com CNPJ em minúsculas                   |
      | empresa com raiz diferente do CNPJ               |
      | domínio com FQDN em maiúsculas                   |
      | verificação de telefone com status DELIVERABLE   |
      | verificação de e-mail com tipo de linha MOBILE   |
      | job com orçamento negativo                       |
      | item de job repetido para a mesma empresa e etapa |
      | vínculo repetido de empresa, domínio e tipo      |
      | importação repetida do mesmo arquivo e tipo      |
      | registro da Receita com tipo de domínio e sem domínio |
      | contato de origem REGISTRY com dono domínio       |
