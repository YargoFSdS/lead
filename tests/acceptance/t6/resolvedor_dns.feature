# language: pt
@t6
Funcionalidade: Resolvedor DNS
  Para testar domínios e validar e-mails sem gastar
  Como etapa gratuita do pipeline (e como dependência da trilha T3)
  Quero respostas de DNS classificadas em estados definitivos ou temporários

  @R1
  Cenário: host com endereços IPv4 e IPv6
    Dado que o DNS de "exemplo.example" responde A "192.0.2.10" e AAAA "2001:db8::10"
    Quando o host "exemplo.example" é resolvido
    Então a resolução do host fica RESOLVES
    E os endereços são "192.0.2.10" e "2001:db8::10"

  @R1
  Cenário: host que existe mas não tem endereço
    Dado que o DNS de "semip.example" responde sem registros A e sem registros AAAA
    Quando o host "semip.example" é resolvido
    Então a resolução do host fica NO_ADDRESS
    E nenhum endereço é devolvido

  @R2
  Cenário: registros MX são devolvidos em ordem de preferência
    Dado que o DNS de "exemplo.example" responde MX "20 mx2.exemplo.example" e MX "10 mx1.exemplo.example"
    Quando o MX de "exemplo.example" é resolvido
    Então a resolução de MX fica HAS_MX
    E os servidores de e-mail são "mx1.exemplo.example" e "mx2.exemplo.example", nesta ordem

  @R3
  Cenário: sem MX, o endereço do próprio domínio vale como MX implícito
    Dado que o DNS de "implicito.example" responde sem registros MX
    E que o DNS de "implicito.example" responde A "192.0.2.20"
    Quando o MX de "implicito.example" é resolvido
    Então a resolução de MX fica IMPLICIT_MX
    E os servidores de e-mail são "implicito.example"

  @R3
  Cenário: sem MX e sem endereço não há para onde entregar
    Dado que o DNS de "vazio.example" responde sem registros MX
    E que o DNS de "vazio.example" responde sem registros A e sem registros AAAA
    Quando o MX de "vazio.example" é resolvido
    Então a resolução de MX fica NO_MX

  @R4
  Cenário: Null MX declara que o domínio não recebe e-mail
    Dado que o DNS de "nullmx.example" responde MX "0 ."
    E que o DNS de "nullmx.example" responde A "192.0.2.30"
    Quando o MX de "nullmx.example" é resolvido
    Então a resolução de MX fica NULL_MX
    E nenhum servidor de e-mail é devolvido
    E nenhuma consulta A ou AAAA foi feita para "nullmx.example"

  @R5
  Cenário: domínio inexistente é resposta definitiva na consulta de MX
    Dado que o DNS de "naoexiste.example" responde NXDOMAIN
    Quando o MX de "naoexiste.example" é resolvido
    Então a resolução de MX fica NO_MX
    E nenhum servidor de e-mail é devolvido

  @R5
  Cenário: domínio inexistente é resposta definitiva na consulta de endereço
    Dado que o DNS de "naoexiste.example" responde NXDOMAIN
    Quando o host "naoexiste.example" é resolvido
    Então a resolução do host fica NXDOMAIN
    E nenhum endereço é devolvido

  @R5
  Esquema do Cenário: falha do servidor ou demora é erro temporário, nunca domínio inexistente
    Dado que o DNS de "instavel.example" falha com <falha>
    Quando o MX de "instavel.example" é resolvido
    Então a resolução de MX fica TEMPORARY_ERROR

    Exemplos:
      | falha                      |
      | SERVFAIL                   |
      | tempo esgotado             |
      | nenhum servidor disponível |

  @R5
  Cenário: erro temporário na consulta de endereço não vira "sem MX"
    Dado que o DNS de "meio.example" responde sem registros MX
    E que o DNS de "meio.example" falha com tempo esgotado nas consultas A e AAAA
    Quando o MX de "meio.example" é resolvido
    Então a resolução de MX fica TEMPORARY_ERROR

  @R6 @seguranca
  Esquema do Cenário: nome inválido não gera consulta
    Quando o MX de "<nome>" é resolvido
    Então a resolução de MX fica NO_MX
    E nenhuma consulta DNS foi feita

    Exemplos:
      | nome                 |
      |                      |
      | localhost            |
      | 192.0.2.1            |
      | exemplo..example     |
      | -exemplo.example     |
      | exemplo.example/rota |

  @R6 @seguranca
  Cenário: nome inválido na consulta de endereço também não gera consulta
    Quando o host "localhost" é resolvido
    Então a resolução do host fica NXDOMAIN
    E nenhuma consulta DNS foi feita

  @R6
  Cenário: consultas usam nome absoluto, sem lista de busca e com prazo total
    Dado que o DNS de "exemplo.example" responde MX "10 mx1.exemplo.example"
    Quando o MX de "exemplo.example" é resolvido
    Então a consulta foi feita para o nome absoluto "exemplo.example."
    E a consulta não usou lista de busca
    E a consulta levou o prazo total configurado em DNS_LIFETIME_SECONDS
