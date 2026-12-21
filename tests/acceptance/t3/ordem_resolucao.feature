# language: pt
@t3
Funcionalidade: Ordem de resolução do domínio na passada gratuita
  Para gastar com busca só no resíduo
  Como operador do lote
  Quero que a etapa DOMAIN_FREE tente as origens gratuitas em ordem e nunca chame provedor pago

  Contexto:
    Dado a empresa "Empresa Exemplo Ltda" com CNPJ "11.222.333/0001-81" ativa no cadastro, em "Niterói"/"RJ"
    E os sufixos de heurística de teste ".example" e ".test"

  @R2 @R21 @R6 @custo
  Cenário: site informado com nome compatível confirma e encerra a ordem
    Dado a empresa foi importada com o site "https://empresa-exemplo.example"
    E o site "empresa-exemplo.example" serve a fixture "so_nome"
    Quando a etapa DOMAIN_FREE roda para a empresa
    Então o vínculo com "empresa-exemplo.example" fica CONFIRMED com origem INFORMED e decidido por RULE
    E a empresa fica com estado de domínio CONFIRMED
    E a próxima etapa proposta é CONTACTS
    E nenhum candidato de origem HEURISTIC foi consultado no DNS
    E nenhuma chamada paga foi registrada

  @R2
  Cenário: site e domínio de e-mail diferentes são avaliados e geram vínculos separados
    Dado a empresa foi importada com o site "https://empresa-exemplo.example"
    E a empresa foi importada com o e-mail "contato@grupoexemplo.example"
    E o site "empresa-exemplo.example" serve a fixture "so_nome"
    E o site "grupoexemplo.example" serve a fixture "com_cnpj_exato"
    Quando a etapa DOMAIN_FREE roda para a empresa
    Então o vínculo com "empresa-exemplo.example" fica CONFIRMED com origem INFORMED e tipo WEBSITE
    E o vínculo com "grupoexemplo.example" fica CONFIRMED com origem IMPORT_EMAIL e tipo EMAIL

  @R2
  Cenário: domínio do e-mail do cadastro da Receita é candidato quando corporativo
    Dado o cadastro da Receita informa o domínio de e-mail "exemplo-registro.example" do tipo CORPORATE
    E o site "exemplo-registro.example" serve a fixture "so_nome"
    Quando a etapa DOMAIN_FREE roda para a empresa
    Então o vínculo com "exemplo-registro.example" fica CONFIRMED com origem REGISTRY_EMAIL

  @R3
  Esquema do Cenário: provedor gratuito de e-mail nunca vira candidato
    Dado a empresa foi importada com o e-mail "empresaexemplo@<provedor>"
    E "<provedor>" está na lista de provedores gratuitos de e-mail
    Quando a etapa DOMAIN_FREE roda para a empresa
    Então nenhum vínculo é criado com "<provedor>"
    E nenhuma página de "<provedor>" foi buscada

    Exemplos:
      | provedor               |
      | correio-gratis.example |
      | webmail-livre.example  |

  @R4
  Cenário: filial herda o domínio confirmado da matriz sem ler página
    Dado a empresa "Empresa Exemplo Ltda" com CNPJ "11.222.333/0002-62" ativa no cadastro, em "Campinas"/"SP"
    E a empresa de CNPJ "11.222.333/0001-81" tem vínculo CONFIRMED com "empresa-exemplo.example"
    Quando a etapa DOMAIN_FREE roda para a empresa de CNPJ "11.222.333/0002-62"
    Então o vínculo da empresa de CNPJ "11.222.333/0002-62" com "empresa-exemplo.example" fica CONFIRMED com origem GROUP
    E o vínculo está marcado como herdado
    E nenhuma página foi buscada
    E nenhuma chamada paga foi registrada

  @R4 @R26 @seguranca
  Cenário: domínio compartilhado não é herdado pela raiz
    Dado a empresa "Empresa Exemplo Ltda" com CNPJ "11.222.333/0002-62" ativa no cadastro, em "Campinas"/"SP"
    E a empresa de CNPJ "11.222.333/0001-81" tem vínculo CONFIRMED com "contabilidade.example"
    E o domínio "contabilidade.example" está marcado como compartilhado
    Quando a etapa DOMAIN_FREE roda para a empresa de CNPJ "11.222.333/0002-62"
    Então nenhum vínculo de origem GROUP é criado para a empresa de CNPJ "11.222.333/0002-62"

  @R5
  Cenário: decisão humana não é sobrescrita
    Dado a empresa foi importada com o site "https://empresa-exemplo.example"
    E a empresa tem vínculo REJECTED com "empresa-exemplo.example" decidido por HUMAN
    E o site "empresa-exemplo.example" serve a fixture "com_cnpj_exato"
    Quando a etapa DOMAIN_FREE roda para a empresa
    Então o vínculo com "empresa-exemplo.example" continua REJECTED e decidido por HUMAN
    E nenhuma página de "empresa-exemplo.example" foi buscada

  @R7 @R6 @custo
  Cenário: sem nenhuma origem gratuita a empresa fica FREE_EXHAUSTED
    Dado nenhum candidato de heurística resolve no DNS
    Quando a etapa DOMAIN_FREE roda para a empresa
    Então a empresa fica com estado de domínio FREE_EXHAUSTED
    E a próxima etapa proposta é DOMAIN_PAID
    E nenhum vínculo é criado para a empresa
    E nenhuma chamada paga foi registrada
    E nenhuma reserva de orçamento foi pedida

  @R1
  Cenário: resultado dentro da validade termina como SKIPPED
    Dado a empresa tem estado de domínio CONFIRMED decidido há 10 dias
    E DOMAIN_TTL_DAYS vale 90
    Quando a etapa DOMAIN_FREE roda para a empresa
    Então a etapa termina como SKIPPED
    E nenhuma página foi buscada

  @R1
  Cenário: empresa não ativa não é processada
    Dado a empresa "Baixada Exemplo Ltda" com CNPJ "33.444.555/0001-81" não ativa no cadastro
    Quando a etapa DOMAIN_FREE roda para a empresa de CNPJ "33.444.555/0001-81"
    Então a etapa termina como SKIPPED
    E nenhuma página foi buscada

  @R1
  Cenário: rodar duas vezes não duplica vínculos nem evidências
    Dado a empresa foi importada com o site "https://empresa-exemplo.example"
    E o site "empresa-exemplo.example" serve a fixture "com_cnpj_exato"
    E DOMAIN_TTL_DAYS vale 0
    Quando a etapa DOMAIN_FREE roda duas vezes para a empresa
    Então existe exatamente 1 vínculo da empresa com "empresa-exemplo.example"
    E existe exatamente 1 evidência do tipo CNPJ_EXACT para esse vínculo
