# language: pt
# NOVO 2026-12-21 (plano F0, dúvida D3) — aprovado pelo dono com a Fase 0. Não está na spec 00 §7.
# Motivo: 22 steps compartilhados de tests/acceptance/conftest.py (spec 00 §9.2) são contrato
# para as oito trilhas e não são exercitados por nenhum dos seis .feature da Fase 0.
# Este arquivo usa SOMENTE steps de §9.2 (nenhum step local).
@f0
Funcionalidade: Steps compartilhados funcionam antes de as trilhas começarem
  Para que nenhuma trilha descubra um step compartilhado quebrado num arquivo congelado
  Como agente de uma trilha
  Quero que cada step de preparação, gatilho e verificação da Fase 0 rode com os stubs

  # novo 2026-12-21 (plano F0)
  @R21 @R23
  Cenário: uma etapa roda sozinha para uma empresa e propõe a etapa seguinte
    Dado a empresa "Exemplo Ltda" com um CNPJ alfanumérico válido
    Quando a etapa REGISTRY roda para a empresa "Exemplo Ltda"
    Então a etapa não falha
    E o resultado da etapa é DONE
    E a próxima etapa proposta é DOMAIN_FREE
    E a elegibilidade da empresa "Exemplo Ltda" é ELIGIBLE
    E nenhuma chamada paga foi registrada

  # novo 2026-12-21 (plano F0)
  @R21 @R22
  Cenário: a última etapa não propõe etapa seguinte
    Dado a empresa "Exemplo Ltda" com um CNPJ válido
    Quando a etapa VALIDATE_PAID roda para a empresa "Exemplo Ltda"
    Então a etapa não falha
    E o resultado da etapa é DONE
    E nenhuma próxima etapa é proposta

  # novo 2026-12-21 (plano F0)
  @R21 @R12
  Cenário: erro definitivo de uma etapa fica disponível para o cenário conferir
    Dado a empresa "Exemplo Ltda" com um CNPJ válido
    E a etapa DOMAIN_FREE falha com o erro definitivo "DOMAIN_TEST_ERROR" para a empresa "Exemplo Ltda"
    Quando a etapa DOMAIN_FREE roda para a empresa "Exemplo Ltda"
    Então a etapa falha com o erro "DOMAIN_TEST_ERROR"

  # novo 2026-12-21 (plano F0)
  @R24 @custo
  Cenário: os fakes são configurados por steps e os stubs não os consultam
    Dado a empresa "Exemplo Ltda" com um CNPJ válido
    E a empresa "Exemplo Ltda" está ativa no cadastro
    E o cadastro informa o domínio de e-mail "empresa.example" para a empresa "Exemplo Ltda"
    E o relógio marca "2026-12-21T12:00:00+00:00"
    E passam 2 dias
    E o orçamento disponível é de "1.000000" dólares
    E a página "https://empresa.example/" responde com o HTML:
      """
      <html><body><h1>Exemplo Ltda</h1></body></html>
      """
    E a página "https://empresa.example/sobre" responde com o arquivo "f0/pagina_exemplo.html"
    E a página "https://empresa.example/contato" responde com o status TIMEOUT
    E o DNS resolve "empresa.example"
    E o domínio "empresa.example" tem MX
    E a busca por "Exemplo" devolve os resultados:
      | url                      | title        | snippet           |
      | https://empresa.example/ | Exemplo Ltda | Página da empresa |
    E o matcher decide CONFIRMED para "empresa.example"
    E o verificador responde DELIVERABLE para "Contato@Empresa.Example"
    Quando a etapa CONTACTS roda para a empresa "Exemplo Ltda"
    Então a etapa não falha
    E a próxima etapa proposta é VALIDATE_FREE
    E a página "https://empresa.example/" foi buscada 0 vezes
    E foram registradas 0 chamadas de "search" ao provedor "fake"
    E a elegibilidade da empresa "Exemplo Ltda" é ELIGIBLE
    E nenhuma chamada paga foi registrada

  # novo 2026-12-21 (plano F0)
  @R16 @R23
  Cenário: situação no cadastro, contato de site e domínio compartilhado são preparados por steps
    Dado a empresa "Exemplo Ltda" com um CNPJ válido
    E a empresa "Exemplo Ltda" está com situação SUSPENDED no cadastro
    E o domínio "empresa.example" confirmado para a empresa "Exemplo Ltda"
    E o contato "contato@empresa.example" publicado no domínio "empresa.example"
    E o contato "fiscal@empresa.example" do cadastro para a empresa "Exemplo Ltda"
    E o domínio "empresa.example" é compartilhado
    Quando a etapa REGISTRY roda para a empresa "Exemplo Ltda"
    Então a etapa não falha
    E a elegibilidade da empresa "Exemplo Ltda" é INELIGIBLE
    E o vínculo da empresa "Exemplo Ltda" com "empresa.example" não fica CONFIRMED
    E o estado de domínio da empresa "Exemplo Ltda" é REVIEW_REQUIRED
    E o domínio "empresa.example" tem 1 contatos
    E a empresa "Exemplo Ltda" tem 1 contatos
