# language: pt
# SUSPENSO em 2026-12-23 (ADR-0008, PM5, autorizado pelo dono): modo dados abertos da Receita,
# spec 02 Parte II. Nenhum test_*.py aponta para este arquivo; ele fica fora da coleta.
# Não ative os steps. Volta a valer só se a Parte II for reativada.
@t2 @suspenso
Funcionalidade: Sinal de domínio do e-mail do cadastro da Receita
  Para ganhar um candidato de domínio de graça a partir do cadastro público
  Como operador do lote
  Quero que o domínio do e-mail cadastrado seja guardado e classificado como sinal, separado do contato

  # novo 2026-12-21 ADR-0005 (substitui "só o domínio do e-mail é guardado")
  @R6 @privacidade
  Cenário: o registro do cadastro guarda só o domínio do e-mail e o log não mostra o endereço
    Dado a empresa importada com CNPJ "11222333000181"
    E o estabelecimento "11222333000181" do snapshot "2026-12" tem o e-mail "Fiscal.Marcador@Empresa.Example"
    Quando a carga do snapshot "2026-12" é executada
    Então o registro do CNPJ "11222333000181" tem domínio de e-mail "empresa.example" do tipo CORPORATE
    E nenhuma coluna do registro do CNPJ "11222333000181" contém "fiscal.marcador" em qualquer caixa
    E o log não contém "fiscal.marcador" em qualquer caixa

  # novo 2026-12-21 ADR-0005
  @R2 @R6 @privacidade
  Cenário: e-mail e telefone de estabelecimento não importado nunca são materializados
    Dado a empresa importada com CNPJ "11222333000181"
    E um diretório de snapshot "2026-12" com o arquivo de Estabelecimentos:
      | cnpj           | situacao | email                              | ddd1 | telefone1 |
      | 11222333000181 | 02       | contato@rede.example               | 21   | 30000000  |
      | 22333444000181 | 02       | marcador-nao-importado@rede.example | 31   | 39998888  |
    Quando a carga do snapshot "2026-12" é executada
    Então o registro do CNPJ "11222333000181" tem contagem de raízes 2
    E nenhum dado materializado pela carga contém "marcador-nao-importado" em qualquer caixa
    E nenhum dado materializado pela carga contém "39998888" em qualquer caixa
    E nenhuma tabela nem o log contém "marcador-nao-importado" em qualquer caixa

  @R6
  Esquema do Cenário: e-mail ausente ou malformado não gera domínio
    Dado a empresa importada com CNPJ "11222333000181"
    E o estabelecimento "11222333000181" do snapshot "2026-12" tem o e-mail "<email>"
    Quando a carga do snapshot "2026-12" é executada
    Então o registro do CNPJ "11222333000181" não tem domínio de e-mail nem tipo de domínio

    Exemplos:
      | email                                  |
      |                                        |
      | sem-arroba.example                     |
      | contato@                               |
      | contato@semponto                       |
      | contato@empresa.example;x@outra.example |
      | contato@dominio com espaco.example     |
      | contato@-invalido.example              |
      | contato@emprêsa.example                |

  @R7
  Cenário: domínio de provedor gratuito é marcado FREE_PROVIDER e não vira candidato
    Dado que "webmail-gratis.example" está na lista de provedores gratuitos
    E a empresa importada com CNPJ "11222333000181"
    E o estabelecimento "11222333000181" do snapshot "2026-12" tem o e-mail "exemplo@webmail-gratis.example"
    Quando a carga do snapshot "2026-12" é executada
    Então o registro do CNPJ "11222333000181" tem domínio de e-mail "webmail-gratis.example" do tipo FREE_PROVIDER
    E o registro do CNPJ "11222333000181" não tem contagem de raízes
    E o domínio "webmail-gratis.example" não foi criado na tabela de domínios

  @R7
  Esquema do Cenário: provedores gratuitos conhecidos estão na lista padrão
    Então o domínio "<dominio>" é reconhecido como provedor gratuito

    Exemplos:
      | dominio        |
      | gmail.com      |
      | outlook.com    |
      | hotmail.com    |
      | yahoo.com.br   |
      | uol.com.br     |
      | bol.com.br     |
      | terra.com.br   |
      | icloud.com     |

  @R8 @R9
  Cenário: domínio presente em mais raízes que o limite é marcado como compartilhado
    Dado SHARED_DOMAIN_ROOT_THRESHOLD é 5
    E a empresa importada com CNPJ "10000001000190"
    E o snapshot "2026-12" tem estabelecimentos com e-mail em "contabilidade.example" nos CNPJs:
      | cnpj           |
      | 10000001000190 |
      | 10000002000134 |
      | 10000003000189 |
      | 10000004000123 |
      | 10000005000178 |
      | 10000006000112 |
    Quando a carga do snapshot "2026-12" é executada
    Então o registro do CNPJ "10000001000190" tem domínio de e-mail "contabilidade.example" do tipo SHARED
    E o registro do CNPJ "10000001000190" tem contagem de raízes 6
    E o domínio "contabilidade.example" está marcado como compartilhado com o motivo REGISTRY_ROOT_COUNT

  @R8
  Cenário: domínio exatamente no limite continua corporativo
    Dado SHARED_DOMAIN_ROOT_THRESHOLD é 5
    E a empresa importada com CNPJ "20000001000143"
    E o snapshot "2026-12" tem estabelecimentos com e-mail em "grupo.example" nos CNPJs:
      | cnpj           |
      | 20000001000143 |
      | 20000002000198 |
      | 20000003000132 |
      | 20000004000187 |
      | 20000005000121 |
    Quando a carga do snapshot "2026-12" é executada
    Então o registro do CNPJ "20000001000143" tem domínio de e-mail "grupo.example" do tipo CORPORATE
    E o registro do CNPJ "20000001000143" tem contagem de raízes 5
    E o domínio "grupo.example" não está marcado como compartilhado

  @R8
  Cenário: a contagem é por raiz, considera a base inteira e ignora caixa
    Dado SHARED_DOMAIN_ROOT_THRESHOLD é 5
    E as empresas importadas com CNPJ "11222333000181" e "11222333000262"
    E o snapshot "2026-12" tem estabelecimentos com os e-mails:
      | cnpj           | email                   |
      | 11222333000181 | contato@rede.example    |
      | 11222333000262 | filial@REDE.example     |
      | 22333444000181 | contato@Rede.Example    |
    Quando a carga do snapshot "2026-12" é executada
    Então o registro do CNPJ "11222333000181" tem contagem de raízes 2
    E o registro do CNPJ "11222333000262" tem contagem de raízes 2
    E não existe registro do cadastro para o CNPJ "22333444000181"

  @R9
  Cenário: domínio já marcado como compartilhado não é desmarcado por snapshot posterior
    Dado o domínio "contabilidade.example" está marcado como compartilhado com o motivo REGISTRY_ROOT_COUNT
    E a empresa importada com CNPJ "10000001000190"
    E o snapshot "2027-01" tem estabelecimentos com e-mail em "contabilidade.example" nos CNPJs:
      | cnpj           |
      | 10000001000190 |
      | 10000002000134 |
    Quando a carga do snapshot "2027-01" é executada
    Então o domínio "contabilidade.example" está marcado como compartilhado com o motivo REGISTRY_ROOT_COUNT
    E o registro do CNPJ "10000001000190" tem domínio de e-mail "contabilidade.example" do tipo SHARED

  # novo 2026-12-21 ADR-0005 (substitui "a carga do cadastro nunca cria contato nem vínculo de domínio")
  @R11
  Cenário: a carga do cadastro não cria vínculo de domínio nem evidência
    Dado a empresa importada com CNPJ "11222333000181"
    E o estabelecimento "11222333000181" do snapshot "2026-12" tem o e-mail "contato@empresa.example"
    Quando a carga do snapshot "2026-12" é executada
    Então nenhum vínculo de domínio foi criado
    E nenhuma evidência foi criada
    E nenhuma verificação de contato foi criada
