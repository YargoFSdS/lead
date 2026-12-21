# language: pt
@t2
Funcionalidade: Etapa REGISTRY do pipeline
  Para não gastar com empresa que não está ativa
  Como operador do lote
  Quero que a etapa REGISTRY decida a elegibilidade só com o cadastro já carregado, sem nenhuma chamada externa

  Contexto:
    Dado a carga do snapshot "2026-12" foi executada às 10:00

  @R12 @R13 @custo
  Cenário: empresa ativa segue para a descoberta gratuita de domínio
    Dado a empresa "11222333000181" importada às 09:00 com registro do cadastro em situação ACTIVE
    Quando a etapa REGISTRY roda para a empresa
    Então o resultado da etapa é DONE
    E a próxima etapa proposta é DOMAIN_FREE
    E a elegibilidade da empresa fica ELIGIBLE
    E a etapa devolve o contador "registry.active" igual a 1
    E nenhuma chamada paga foi registrada

  @R12 @R13 @custo
  Esquema do Cenário: empresa não ativa encerra o pipeline sem nenhuma chamada paga
    Dado a empresa "11222333000181" importada às 09:00 com registro do cadastro em situação <situacao>
    Quando a etapa REGISTRY roda para a empresa
    Então o resultado da etapa é DONE
    E nenhuma próxima etapa é proposta
    E a elegibilidade da empresa fica INELIGIBLE
    E a etapa devolve o contador "registry.inactive" igual a 1
    E nenhuma chamada paga foi registrada
    E nenhum provedor fake recebeu chamada
    E nenhuma conexão de rede foi tentada

    Exemplos:
      | situacao  |
      | SUSPENDED |
      | UNFIT     |
      | CLOSED    |
      | VOID      |

  @R12 @custo
  Cenário: empresa que não está na base carregada encerra sem custo
    Dado a empresa "44555666000181" importada às 09:00 sem registro do cadastro
    Quando a etapa REGISTRY roda para a empresa
    Então o resultado da etapa é DONE
    E nenhuma próxima etapa é proposta
    E a elegibilidade da empresa fica NOT_IN_REGISTRY
    E a etapa devolve o contador "registry.not_found" igual a 1
    E nenhuma chamada paga foi registrada

  @R12
  Cenário: empresa importada depois da última carga pede nova carga em vez de ser descartada
    Dado a empresa "44555666000181" importada às 11:00 sem registro do cadastro
    Quando a etapa REGISTRY roda para a empresa
    Então a etapa falha com o erro "REGISTRY_LOAD_STALE"
    E o erro da etapa é definitivo
    E a elegibilidade da empresa continua PENDING
    E nenhuma chamada paga foi registrada

  @R12
  Cenário: sem nenhuma carga do cadastro a etapa falha de forma definitiva
    Dado nenhum registro do cadastro existe
    E a empresa "11222333000181" importada às 09:00 sem registro do cadastro
    Quando a etapa REGISTRY roda para a empresa
    Então a etapa falha com o erro "REGISTRY_SNAPSHOT_MISSING"
    E o erro da etapa é definitivo
    E a elegibilidade da empresa continua PENDING

  @R5 @R12
  Cenário: o indicador de matriz do cadastro fica só no registro e não altera a empresa
    Dado a empresa "11222333000262" importada às 09:00 e marcada como não matriz
    E o registro do cadastro da empresa está em situação ACTIVE e indica matriz
    Quando a etapa REGISTRY roda para a empresa
    Então a empresa "11222333000262" continua marcada como não matriz
    E o registro do cadastro da empresa continua indicando matriz
    E a elegibilidade da empresa fica ELIGIBLE

  @R12
  Cenário: rodar a etapa de novo sem mudança no cadastro não regrava e propõe a mesma etapa
    Dado a empresa "11222333000181" importada às 09:00 com registro do cadastro em situação ACTIVE
    E a etapa REGISTRY já rodou para a empresa
    Quando a etapa REGISTRY roda para a empresa
    Então o resultado da etapa é SKIPPED
    E a próxima etapa proposta é DOMAIN_FREE
    E a elegibilidade da empresa fica ELIGIBLE
    E a etapa devolve o contador "registry.active" igual a 1

  @R12
  Cenário: rodar a etapa duas vezes para empresa não ativa mantém o pipeline encerrado
    Dado a empresa "11222333000181" importada às 09:00 com registro do cadastro em situação CLOSED
    E a etapa REGISTRY já rodou para a empresa
    Quando a etapa REGISTRY roda para a empresa
    Então o resultado da etapa é SKIPPED
    E nenhuma próxima etapa é proposta
    E a elegibilidade da empresa fica INELIGIBLE

  @R12
  Cenário: empresa reativada em snapshot novo volta a ser elegível
    Dado a empresa "11222333000181" importada às 09:00 com elegibilidade INELIGIBLE
    E o registro do cadastro da empresa está em situação ACTIVE
    Quando a etapa REGISTRY roda para a empresa
    Então a elegibilidade da empresa fica ELIGIBLE
    E o resultado da etapa é DONE
    E a próxima etapa proposta é DOMAIN_FREE

  # novo 2026-12-21 ADR-0005 (alterado: só o título e as tags; quem cria contato é a carga, não a etapa)
  @R11 @R13
  Cenário: a etapa não cria contato, vínculo nem evidência; contato do cadastro nasce só na carga
    Dado a empresa "11222333000181" importada às 09:00 com registro do cadastro em situação ACTIVE e domínio de e-mail "empresa.example" do tipo CORPORATE
    Quando a etapa REGISTRY roda para a empresa
    Então nenhum contato foi criado
    E nenhum vínculo de domínio foi criado
    E nenhuma evidência foi criada

  # novo 2026-12-21 ADR-0005
  @R12
  Cenário: empresa ativa com contatos do cadastro devolve as contagens por tipo
    Dado a empresa "11222333000181" importada às 09:00 com registro do cadastro em situação ACTIVE
    E a empresa "11222333000181" tem os contatos do cadastro "fiscal@empresa.example", "+552130000000" e "+5511999990000"
    E a empresa "11222333000181" já tem o contato importado "compras@empresa.example"
    Quando a etapa REGISTRY roda para a empresa
    Então o resultado da etapa é DONE
    E a etapa devolve o contador "registry.active" igual a 1
    E a etapa devolve o contador "registry.contacts_email" igual a 1
    E a etapa devolve o contador "registry.contacts_phone" igual a 2
    E a empresa "11222333000181" tem exatamente 4 contatos

  # novo 2026-12-21 ADR-0005
  @R12
  Cenário: empresa ativa sem contato do cadastro não devolve contadores de contato
    Dado a empresa "11222333000181" importada às 09:00 com registro do cadastro em situação ACTIVE
    E a empresa "11222333000181" já tem o contato importado "compras@empresa.example"
    Quando a etapa REGISTRY roda para a empresa
    Então a etapa devolve o contador "registry.active" igual a 1
    E a etapa não devolve o contador "registry.contacts_email"
    E a etapa não devolve o contador "registry.contacts_phone"

  # novo 2026-12-21 ADR-0005
  @R12
  Cenário: empresa não ativa não devolve contadores de contato
    Dado a empresa "11222333000181" importada às 09:00 com registro do cadastro em situação CLOSED
    E a empresa "11222333000181" tem os contatos do cadastro "fiscal@empresa.example", "+552130000000" e "+5511999990000"
    Quando a etapa REGISTRY roda para a empresa
    Então a etapa devolve o contador "registry.inactive" igual a 1
    E a etapa não devolve o contador "registry.contacts_email"
    E a etapa não devolve o contador "registry.contacts_phone"
