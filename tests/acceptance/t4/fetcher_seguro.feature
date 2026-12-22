# language: pt
@t4 @marco1 @seguranca
Funcionalidade: Fetcher seguro contra SSRF
  Para que uma URL vinda de planilha, de busca ou de uma página de terceiros nunca alcance a rede interna
  Como operador do lote
  Quero que toda requisição de saída seja validada, fixada no IP validado e limitada

  Contexto:
    Dado o CRAWLER_USER_AGENT "LeadIntelBot/0.1 (+https://operador.example/bot)"
    E a política de IP de teste que aceita as faixas de documentação
    E o DNS falso resolve "empresa.example" para "203.0.113.10"
    E o robots.txt de todo host responde 404

  @R1
  Esquema do Cenário: esquema que não é HTTP(S) é recusado sem tocar a rede
    Quando o fetcher busca "<url>"
    Então a busca falha com o código SCHEME_NOT_ALLOWED
    E nenhuma consulta DNS foi feita
    E nenhuma requisição HTTP foi feita

    Exemplos:
      | url                         |
      | file:///etc/passwd          |
      | ftp://empresa.example/a     |
      | gopher://empresa.example/   |
      | javascript:alert(1)         |
      | data:text/html,oi           |
      | //empresa.example/sem-esquema |

  @R2
  Esquema do Cenário: URL com credenciais é recusada sem tocar a rede
    Quando o fetcher busca "<url>"
    Então a busca falha com o código CREDENTIALS_IN_URL
    E nenhuma consulta DNS foi feita
    E nenhuma requisição HTTP foi feita
    E a senha da URL não aparece no log nem na mensagem do erro

    Exemplos:
      | url                                         |
      | https://usuario:senha-ficticia@empresa.example/ |
      | https://usuario@empresa.example/            |
      | http://empresa.example@127.0.0.1/           |

  @R3
  Esquema do Cenário: host que não é um nome público é recusado sem tocar a rede
    Quando o fetcher busca "<url>"
    Então a busca falha com o código <codigo>
    E nenhuma consulta DNS foi feita
    E nenhuma requisição HTTP foi feita

    Exemplos:
      | url                              | codigo           |
      | http://127.0.0.1/                | HOST_NOT_ALLOWED |
      | http://203.0.113.10/             | HOST_NOT_ALLOWED |
      | http://2130706433/               | HOST_NOT_ALLOWED |
      | http://0x7f.0.0.1/               | HOST_NOT_ALLOWED |
      | http://017700000001/             | HOST_NOT_ALLOWED |
      | http://127.1/                    | HOST_NOT_ALLOWED |
      | http://[::1]/                    | HOST_NOT_ALLOWED |
      | http://[::ffff:127.0.0.1]/       | HOST_NOT_ALLOWED |
      | http://localhost/                | HOST_NOT_ALLOWED |
      | http://intranet/                 | HOST_NOT_ALLOWED |
      | http://servico.internal/         | HOST_NOT_ALLOWED |
      | http://impressora.local/         | HOST_NOT_ALLOWED |
      | http://painel.localhost/         | HOST_NOT_ALLOWED |
      | https://empresa.example:8443/    | PORT_NOT_ALLOWED |
      | http://empresa.example:22/       | PORT_NOT_ALLOWED |
      | http://empresa.example:6379/     | PORT_NOT_ALLOWED |

  @R4
  Esquema do Cenário: nome que resolve para endereço não público é bloqueado antes da conexão
    Dado o DNS falso resolve "armadilha.example" para "<endereco>"
    Quando o fetcher busca "http://armadilha.example/"
    Então a busca falha com o código ADDRESS_BLOCKED
    E nenhuma requisição HTTP foi feita

    Exemplos:
      | endereco            |
      | 127.0.0.1           |
      | 127.255.255.254     |
      | 10.0.0.5            |
      | 172.16.0.1          |
      | 192.168.1.1         |
      | 169.254.169.254     |
      | 100.64.0.1          |
      | 0.0.0.0             |
      | 198.18.0.1          |
      | 224.0.0.1           |
      | 240.0.0.1           |
      | 255.255.255.255     |
      | ::1                 |
      | ::                  |
      | fe80::1             |
      | fc00::1             |
      | fd12:3456:789a::1   |
      | ff02::1             |
      | ::ffff:127.0.0.1    |
      | ::ffff:10.0.0.5     |
      | 64:ff9b::7f00:1     |
      | 2002:7f00:1::1      |
      | 2001::1             |

  @R4
  Cenário: basta um endereço não público na resposta DNS para bloquear o nome inteiro
    Dado o DNS falso resolve "misto.example" para "203.0.113.20" e "10.0.0.5"
    Quando o fetcher busca "http://misto.example/"
    Então a busca falha com o código ADDRESS_BLOCKED
    E nenhuma requisição HTTP foi feita

  @R4
  Cenário: a política de produção também bloqueia as faixas de documentação
    Dado a política de IP de produção
    Quando o fetcher busca "http://empresa.example/"
    Então a busca falha com o código ADDRESS_BLOCKED
    E nenhuma requisição HTTP foi feita

  @R4
  Esquema do Cenário: falha de DNS vira erro tipado
    Dado o DNS falso responde <resposta> para "sumiu.example"
    Quando o fetcher busca "http://sumiu.example/"
    Então a busca falha com o código <codigo>
    E o erro <retentavel> retentável
    E nenhuma requisição HTTP foi feita

    Exemplos:
      | resposta  | codigo        | retentavel |
      | NXDOMAIN  | DNS_NOT_FOUND | não é      |
      | sem endereços | DNS_NOT_FOUND | não é  |
      | timeout   | DNS_ERROR     | é          |

  @R5
  Cenário: a conexão é feita no IP validado, com Host e SNI do nome original
    Dado o servidor em "203.0.113.10" responde 200 com HTML para o host "empresa.example"
    Quando o fetcher busca "https://empresa.example/contato"
    Então a busca tem sucesso
    E a requisição de página foi enviada à URL "https://203.0.113.10/contato"
    E a requisição levou o cabeçalho Host "empresa.example"
    E a requisição levou a extensão sni_hostname "empresa.example"
    E a página devolvida tem final_url "https://empresa.example/contato"

  @R5
  Cenário: DNS rebinding não muda o destino da conexão
    Dado o DNS falso responde "203.0.113.10" na primeira consulta de "troca.example" e "127.0.0.1" nas seguintes
    E o servidor em "203.0.113.10" responde 200 com HTML para o host "troca.example"
    Quando o fetcher busca "http://troca.example/"
    Então a busca tem sucesso
    E houve exatamente 1 consulta DNS para "troca.example"
    E a requisição de página foi enviada à URL "http://203.0.113.10/"
    E nenhuma requisição HTTP foi enviada a "127.0.0.1"

  @R5
  Cenário: conexão que termina em IP diferente do validado é descartada
    Dado o servidor em "203.0.113.10" responde 200 com HTML para o host "empresa.example"
    Mas o transporte informa que o endereço remoto da conexão é "10.0.0.5"
    Quando o fetcher busca "http://empresa.example/"
    Então a busca falha com o código ADDRESS_MISMATCH
    E o corpo da resposta não foi lido

  @R5
  Cenário: proxy do ambiente é ignorado
    Dado as variáveis de ambiente HTTP_PROXY e HTTPS_PROXY apontam para "http://proxy.example:3128"
    E o servidor em "203.0.113.10" responde 200 com HTML para o host "empresa.example"
    Quando o fetcher busca "http://empresa.example/"
    Então a busca tem sucesso
    E a requisição de página foi enviada à URL "http://203.0.113.10/"

  @R6
  Cenário: redirecionamento válido para outro host é seguido com nova validação e nova fixação
    Dado o DNS falso resolve "www.empresa.example" para "203.0.113.11"
    E o servidor em "203.0.113.10" responde 301 com Location "https://www.empresa.example/" para o host "empresa.example"
    E o servidor em "203.0.113.11" responde 200 com HTML para o host "www.empresa.example"
    Quando o fetcher busca "http://empresa.example/"
    Então a busca tem sucesso
    E houve exatamente 1 consulta DNS para "www.empresa.example"
    E a segunda requisição de página foi enviada à URL "https://203.0.113.11/"
    E a página devolvida tem final_url "https://www.empresa.example/"

  @R6
  Esquema do Cenário: redirecionamento inseguro é recusado
    Dado o DNS falso resolve "interno.example" para "192.168.0.10"
    E o servidor em "203.0.113.10" responde 302 com Location "<location>" para o host "empresa.example"
    Quando o fetcher busca "http://empresa.example/"
    Então a busca falha com o código <codigo>
    E o erro informa que a recusa ocorreu no salto 1
    E houve exatamente 1 requisição de página

    Exemplos:
      | location                                      | codigo             |
      | http://169.254.169.254/latest/meta-data/      | HOST_NOT_ALLOWED   |
      | http://127.0.0.1:8000/admin                   | HOST_NOT_ALLOWED   |
      | http://localhost/                             | HOST_NOT_ALLOWED   |
      | http://interno.example/                       | ADDRESS_BLOCKED    |
      | file:///etc/passwd                            | SCHEME_NOT_ALLOWED |
      | ftp://empresa.example/                        | SCHEME_NOT_ALLOWED |
      | https://usuario:senha-ficticia@empresa.example/ | CREDENTIALS_IN_URL |
      | http://empresa.example:8080/                  | PORT_NOT_ALLOWED   |

  @R6
  Cenário: Location relativa é resolvida contra a URL do salto atual
    Dado o servidor em "203.0.113.10" responde 302 com Location "/pt/contato" para o host "empresa.example" no caminho "/contato"
    E o servidor em "203.0.113.10" responde 200 com HTML para o host "empresa.example" no caminho "/pt/contato"
    Quando o fetcher busca "https://empresa.example/contato"
    Então a busca tem sucesso
    E a página devolvida tem final_url "https://empresa.example/pt/contato"

  @R6
  Cenário: mais de 3 redirecionamentos encerram a busca
    Dado o servidor em "203.0.113.10" redireciona "/a" para "/b", "/b" para "/c", "/c" para "/d" e "/d" para "/e" no host "empresa.example"
    Quando o fetcher busca "http://empresa.example/a"
    Então a busca falha com o código TOO_MANY_REDIRECTS
    E houve exatamente 4 requisições de página

  @R6
  Cenário: cookie recebido num salto não é enviado no seguinte
    Dado o servidor em "203.0.113.10" responde 302 com Location "/b" e Set-Cookie "sessao=abc" para o host "empresa.example" no caminho "/a"
    E o servidor em "203.0.113.10" responde 200 com HTML para o host "empresa.example" no caminho "/b"
    Quando o fetcher busca "http://empresa.example/a"
    Então a busca tem sucesso
    E nenhuma requisição levou o cabeçalho Cookie

  @R7
  Cenário: resposta com Content-Length acima do limite é recusada sem ler o corpo
    Dado o servidor em "203.0.113.10" responde 200 com HTML e Content-Length 3000000 para o host "empresa.example"
    Quando o fetcher busca "http://empresa.example/"
    Então a busca falha com o código RESPONSE_TOO_LARGE
    E o corpo da resposta não foi lido

  @R7
  Cenário: corpo sem Content-Length é interrompido ao passar do limite
    Dado o servidor em "203.0.113.10" transmite HTML sem Content-Length em blocos até 5000000 bytes para o host "empresa.example"
    Quando o fetcher busca "http://empresa.example/"
    Então a busca falha com o código RESPONSE_TOO_LARGE
    E no máximo 2162688 bytes do corpo foram lidos

  @R7
  Cenário: corpo comprimido pequeno que se expande além do limite é interrompido
    Dado o servidor em "203.0.113.10" responde 200 com HTML gzip de 20000 bytes que descomprime para 20000000 bytes para o host "empresa.example"
    Quando o fetcher busca "http://empresa.example/"
    Então a busca falha com o código RESPONSE_TOO_LARGE

  @R7
  Cenário: corpo exatamente no limite é aceito
    Dado o servidor em "203.0.113.10" responde 200 com HTML de 2097152 bytes para o host "empresa.example"
    Quando o fetcher busca "http://empresa.example/"
    Então a busca tem sucesso

  @R7
  Cenário: prazo total de 15 segundos vale para a busca inteira, incluindo redirecionamentos
    Dado o servidor em "203.0.113.10" entrega o corpo aos poucos e só terminaria em 60 segundos para o host "empresa.example"
    Quando o fetcher busca "http://empresa.example/" com o relógio falso
    Então a busca falha com o código TIMEOUT
    E o erro é retentável

  @R8
  Esquema do Cenário: só HTML é aceito
    Dado o servidor em "203.0.113.10" responde 200 com Content-Type "<content_type>" para o host "empresa.example"
    Quando o fetcher busca "http://empresa.example/"
    Então <resultado>

    Exemplos:
      | content_type                    | resultado                                   |
      | text/html                       | a busca tem sucesso                         |
      | text/html; charset=ISO-8859-1   | a busca tem sucesso                         |
      | TEXT/HTML; Charset=UTF-8        | a busca tem sucesso                         |
      | application/xhtml+xml           | a busca tem sucesso                         |
      | application/pdf                 | a busca falha com o código MIME_NOT_ALLOWED |
      | application/octet-stream        | a busca falha com o código MIME_NOT_ALLOWED |
      | image/png                       | a busca falha com o código MIME_NOT_ALLOWED |
      | application/json                | a busca falha com o código MIME_NOT_ALLOWED |
      | text/plain                      | a busca falha com o código MIME_NOT_ALLOWED |

  @R8
  Cenário: resposta sem Content-Type é recusada
    Dado o servidor em "203.0.113.10" responde 200 sem Content-Type para o host "empresa.example"
    Quando o fetcher busca "http://empresa.example/"
    Então a busca falha com o código MIME_NOT_ALLOWED
    E o corpo da resposta não foi lido

  @R9
  Cenário: a requisição se identifica e não carrega estado
    Dado o servidor em "203.0.113.10" responde 200 com HTML para o host "empresa.example"
    Quando o fetcher busca "http://empresa.example/"
    Então a requisição usou o método GET
    E a requisição levou o cabeçalho User-Agent "LeadIntelBot/0.1 (+https://operador.example/bot)"
    E nenhuma requisição levou o cabeçalho Cookie
    E nenhuma requisição levou o cabeçalho Authorization

  @R9
  Cenário: sem CRAWLER_USER_AGENT configurado nada sai para a rede
    Dado o CRAWLER_USER_AGENT ""
    Quando o fetcher busca "http://empresa.example/"
    Então a busca levanta o erro de configuração "FETCH_USER_AGENT_NOT_CONFIGURED"
    E nenhuma consulta DNS foi feita
    E nenhuma requisição HTTP foi feita

  @R10
  Esquema do Cenário: status que não é 2xx vira erro tipado
    Dado o servidor em "203.0.113.10" responde <status> para o host "empresa.example"
    Quando o fetcher busca "http://empresa.example/"
    Então a busca falha com o código HTTP_STATUS
    E o erro carrega o status <status>
    E o erro <retentavel> retentável

    Exemplos:
      | status | retentavel |
      | 404    | não é      |
      | 410    | não é      |
      | 403    | não é      |
      | 401    | não é      |
      | 429    | é          |
      | 500    | é          |
      | 503    | é          |

  @R10
  Cenário: Retry-After é repassado no erro
    Dado o servidor em "203.0.113.10" responde 429 com Retry-After "120" para o host "empresa.example"
    Quando o fetcher busca "http://empresa.example/"
    Então a busca falha com o código HTTP_STATUS
    E o erro carrega retry_after de 120 segundos

  # novo em 2026-12-21
  @R10
  Esquema do Cenário: a falha chega a quem chamou como FetchStatus do contrato da Fase 0
    Dado <situacao>
    Quando o fetcher busca "<url>"
    Então a página devolvida tem status <status>
    E a página devolvida não tem texto

    Exemplos:
      | situacao                                                                                       | url                                    | status             |
      | o servidor em "203.0.113.10" responde 404 para o host "empresa.example"                        | http://empresa.example/                | HTTP_ERROR         |
      | o servidor em "203.0.113.10" responde 200 com Content-Type "application/pdf" para o host "empresa.example" | http://empresa.example/    | UNSUPPORTED_MIME   |
      | o servidor em "203.0.113.10" responde 200 com HTML e Content-Length 3000000 para o host "empresa.example"  | http://empresa.example/    | TOO_LARGE          |
      | o robots.txt de "empresa.example" proíbe "/privado" para todos os agentes                      | https://empresa.example/privado/pagina | BLOCKED_ROBOTS     |
      | o robots.txt de "empresa.example" responde 503                                                 | https://empresa.example/               | TIMEOUT            |
      | o DNS falso resolve "armadilha.example" para "10.0.0.5"                                        | http://armadilha.example/              | BLOCKED_SSRF       |
      | o DNS falso responde NXDOMAIN para "sumiu.example"                                             | http://sumiu.example/                  | NETWORK_ERROR      |
      | o servidor em "203.0.113.10" entrega o corpo aos poucos e só terminaria em 60 segundos para o host "empresa.example" | http://empresa.example/ | TIMEOUT    |
      | o servidor em "203.0.113.10" redireciona "/a" para "/b", "/b" para "/c", "/c" para "/d" e "/d" para "/e" no host "empresa.example" | http://empresa.example/a | TOO_MANY_REDIRECTS |

  @R11
  Cenário: duas buscas simultâneas ao mesmo host nunca se sobrepõem
    Dado o servidor em "203.0.113.10" responde 200 com HTML para o host "empresa.example"
    Quando 2 buscas a "http://empresa.example/" e "http://empresa.example/contato" são disparadas ao mesmo tempo
    Então as duas buscas têm sucesso
    E em nenhum instante houve mais de 1 requisição em andamento para "empresa.example"

  @R13
  Cenário: caminho proibido pelo robots.txt não é requisitado
    Dado o robots.txt de "empresa.example" proíbe "/privado" para todos os agentes
    Quando o fetcher busca "https://empresa.example/privado/pagina"
    Então a busca falha com o código ROBOTS_DISALLOWED
    E o erro não é retentável
    E nenhuma requisição de página foi feita

  @R13
  Cenário: robots.txt indisponível adia a busca
    Dado o robots.txt de "empresa.example" responde 503
    Quando o fetcher busca "https://empresa.example/"
    Então a busca falha com o código ROBOTS_UNAVAILABLE
    E o erro é retentável
    E nenhuma requisição de página foi feita

  @R13
  Cenário: o robots.txt de uma origem é buscado uma vez e reaproveitado
    Dado o servidor em "203.0.113.10" responde 200 com HTML para o host "empresa.example"
    Quando o fetcher busca "https://empresa.example/" e depois "https://empresa.example/contato"
    Então as duas buscas têm sucesso
    E houve exatamente 1 requisição para "/robots.txt" de "empresa.example"

  @R13 @seguranca
  Cenário: o robots.txt do destino de um redirecionamento também é respeitado
    Dado o DNS falso resolve "www.empresa.example" para "203.0.113.11"
    E o robots.txt de "www.empresa.example" proíbe "/" para todos os agentes
    E o servidor em "203.0.113.10" responde 301 com Location "https://www.empresa.example/" para o host "empresa.example"
    Quando o fetcher busca "https://empresa.example/"
    Então a busca falha com o código ROBOTS_DISALLOWED
    E o erro informa que a recusa ocorreu no salto 1
    E nenhuma requisição de página foi enviada a "203.0.113.11"

  @R13 @seguranca
  Cenário: robots.txt que redireciona para a rede interna não é seguido
    Dado o robots.txt de "empresa.example" responde 302 com Location "http://169.254.169.254/robots.txt"
    Quando o fetcher busca "https://empresa.example/"
    Então a busca falha com o código ROBOTS_UNAVAILABLE
    E nenhuma requisição de página foi feita
    E nenhuma requisição HTTP foi enviada a "169.254.169.254"

  @R14
  Cenário: requisições seguidas ao mesmo host respeitam a pausa mínima
    Dado o servidor em "203.0.113.10" responde 200 com HTML para o host "empresa.example"
    Quando o fetcher busca "https://empresa.example/" e depois "https://empresa.example/contato" com o relógio falso
    Então entre o fim de cada requisição a "empresa.example" e o início da seguinte passou pelo menos 1 segundo do relógio falso
    E nenhum sleep real foi executado

  # novo 2026-12-22 (auditoria, D4-2): aguardando aprovação do dono
  @R7 @R14
  Cenário: a pausa entre requisições ao mesmo host não conta no prazo de 15 segundos
    Dado o robots.txt de "empresa.example" é a fixture "robots/crawl_delay_10.txt"
    E "https://empresa.example/" redireciona para "https://empresa.example/inicio"
    E o servidor em "203.0.113.10" responde 200 com HTML para o host "empresa.example"
    Quando o fetcher busca "https://empresa.example/" com o relógio falso
    Então a busca tem sucesso
    E o relógio falso registrou pelo menos 20 segundos de pausa
    E nenhum sleep real foi executado

  @R12 @privacidade
  Cenário: corpo, query string e contatos da página não vão para o log nem para o erro
    Dado o servidor em "203.0.113.10" responde 200 com HTML contendo "SENTINELA-CORPO rh@empresa.example" para o host "empresa.example"
    Quando o fetcher busca "http://empresa.example/contato?token=SENTINELA-QUERY"
    Então a busca tem sucesso
    E o log não contém "SENTINELA-CORPO"
    E o log não contém "SENTINELA-QUERY"
    E o log não contém "rh@empresa.example"
