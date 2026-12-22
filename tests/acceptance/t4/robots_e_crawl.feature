# language: pt
@t4
Funcionalidade: Crawl educado de um domínio confirmado
  Para coletar só o que a empresa publicou e permite ler
  Como operador do lote
  Quero que o crawler respeite robots.txt, visite poucas páginas relevantes e nunca force a entrada

  Contexto:
    Dado o CRAWLER_USER_AGENT "LeadIntelBot/0.1 (+https://operador.example/bot)"
    E a política de IP de teste que aceita as faixas de documentação
    E o DNS falso resolve "empresa.example" para "203.0.113.10"
    E o site "empresa.example" serve as páginas da fixture "site_normal"

  @R13
  Cenário: robots.txt é lido antes de qualquer página
    Quando o crawler percorre o domínio "empresa.example"
    Então a primeira requisição HTTP foi para o caminho "/robots.txt"
    E a requisição do robots.txt levou o cabeçalho User-Agent "LeadIntelBot/0.1 (+https://operador.example/bot)"

  @R13
  Cenário: caminho proibido no robots.txt não é visitado
    Dado o robots.txt de "empresa.example" é a fixture "robots/bloqueia_contato.txt"
    Quando o crawler percorre o domínio "empresa.example"
    Então nenhuma requisição HTTP foi para o caminho "/contato"
    E o resultado do crawl conta 1 página bloqueada por robots
    E as demais páginas selecionadas foram visitadas

  @R13
  Cenário: robots.txt que proíbe tudo encerra o crawl sem visitar páginas
    Dado o robots.txt de "empresa.example" é a fixture "robots/bloqueia_tudo.txt"
    Quando o crawler percorre o domínio "empresa.example"
    Então a única requisição HTTP foi para o caminho "/robots.txt"
    E o resultado do crawl é ROBOTS_DISALLOWED
    E nenhum contato foi extraído

  @R13
  Cenário: grupo específico do nosso agente prevalece sobre o grupo geral
    Dado o robots.txt de "empresa.example" é a fixture "robots/bloqueia_nosso_bot.txt"
    Quando o crawler percorre o domínio "empresa.example"
    Então a única requisição HTTP foi para o caminho "/robots.txt"
    E o resultado do crawl é ROBOTS_DISALLOWED

  @R13
  Esquema do Cenário: resposta do robots.txt decide se o crawl pode seguir
    Dado o robots.txt de "empresa.example" responde <resposta>
    Quando o crawler percorre o domínio "empresa.example"
    Então o resultado do crawl é <resultado>
    E <paginas>

    Exemplos:
      | resposta                           | resultado          | paginas                                              |
      | status 404                         | CRAWLED            | a home foi visitada                                  |
      | status 410                         | CRAWLED            | a home foi visitada                                  |
      | status 200 com corpo vazio         | CRAWLED            | a home foi visitada                                  |
      | status 200 com Content-Type text/html | CRAWLED         | a home foi visitada                                  |
      | status 401                         | ROBOTS_DISALLOWED  | a única requisição HTTP foi para o caminho "/robots.txt" |
      | status 403                         | ROBOTS_DISALLOWED  | a única requisição HTTP foi para o caminho "/robots.txt" |
      | status 429                         | TEMPORARY_FAILURE  | a única requisição HTTP foi para o caminho "/robots.txt" |
      | status 503                         | TEMPORARY_FAILURE  | a única requisição HTTP foi para o caminho "/robots.txt" |
      | timeout                            | TEMPORARY_FAILURE  | a única requisição HTTP foi para o caminho "/robots.txt" |
      | corpo de 600000 bytes              | TEMPORARY_FAILURE  | a única requisição HTTP foi para o caminho "/robots.txt" |

  @R13 @seguranca
  Cenário: robots.txt que redireciona para a rede interna não é seguido
    Dado o robots.txt de "empresa.example" responde 302 com Location "http://169.254.169.254/robots.txt"
    Quando o crawler percorre o domínio "empresa.example"
    Então houve exatamente 1 requisição HTTP
    E o resultado do crawl é TEMPORARY_FAILURE

  @R14
  Cenário: há pausa mínima de 1 segundo entre requisições ao mesmo host
    Quando o crawler percorre o domínio "empresa.example" com o relógio falso
    Então o intervalo entre o fim de cada requisição e o início da seguinte foi de pelo menos 1 segundo
    E nenhum sleep real foi executado

  @R14
  Cenário: Crawl-delay do robots.txt é respeitado até o teto
    Dado o robots.txt de "empresa.example" é a fixture "robots/crawl_delay_5.txt"
    Quando o crawler percorre o domínio "empresa.example" com o relógio falso
    Então o intervalo entre o fim de cada requisição e o início da seguinte foi de pelo menos 5 segundos

  @R14
  Cenário: Crawl-delay acima do teto reduz o crawl à home
    Dado o robots.txt de "empresa.example" é a fixture "robots/crawl_delay_60.txt"
    Quando o crawler percorre o domínio "empresa.example" com o relógio falso
    Então as únicas requisições HTTP foram para os caminhos "/robots.txt" e "/"
    E o resultado do crawl é CRAWLED
    E o resultado do crawl conta 4 páginas bloqueadas por robots

  @R15
  Cenário: a home é visitada primeiro e os links relevantes são escolhidos por categoria
    Quando o crawler percorre o domínio "empresa.example"
    Então as páginas visitadas foram, nesta ordem:
      | caminho           | categoria |
      | /                 | HOME      |
      | /contato          | CONTACT   |
      | /atendimento      | SUPPORT   |
      | /sobre-nos        | ABOUT     |
      | /trabalhe-conosco | CAREERS   |
    E nenhuma requisição HTTP foi para o caminho "/blog"
    E nenhuma requisição HTTP foi para o caminho "/login"
    E nenhuma requisição HTTP foi para o caminho "/produtos"
    E nenhuma requisição HTTP foi para o caminho "/catalogo.pdf"

  @R15
  Cenário: link relevante é reconhecido pelo texto da âncora quando o caminho não diz nada
    Dado a home de "empresa.example" é a fixture "site_ancoras/home.html"
    Quando o crawler percorre o domínio "empresa.example"
    Então a página "/p/17" foi visitada com a categoria CONTACT
    E a página "/p/23" foi visitada com a categoria CAREERS

  @R15
  Cenário: caminhos não são adivinhados quando a home não tem links
    Dado a home de "empresa.example" é a fixture "site_sem_links/home.html"
    Quando o crawler percorre o domínio "empresa.example"
    Então as únicas requisições HTTP foram para os caminhos "/robots.txt" e "/"

  @R16 @seguranca
  Cenário: links para outros sites não são seguidos
    Dado a home de "empresa.example" é a fixture "site_links_externos/home.html"
    Quando o crawler percorre o domínio "empresa.example"
    Então nenhuma consulta DNS foi feita para "rede-social.example"
    E nenhuma consulta DNS foi feita para "outra-empresa.example"
    E nenhuma requisição HTTP foi enviada fora de "empresa.example"

  @R16
  Cenário: variante www do mesmo site é aceita
    Dado o DNS falso resolve "www.empresa.example" para "203.0.113.10"
    E "https://empresa.example/" redireciona para "https://www.empresa.example/"
    Quando o crawler percorre o domínio "empresa.example"
    Então o resultado do crawl é CRAWLED
    E o robots.txt de "www.empresa.example" foi consultado antes de qualquer página desse host
    E os links da home foram seguidos em "www.empresa.example"

  @R16 @seguranca
  Cenário: página que redireciona para outro domínio registrável é descartada
    Dado o DNS falso resolve "outra-empresa.example" para "203.0.113.30"
    E "https://empresa.example/contato" redireciona para "https://outra-empresa.example/contato"
    Quando o crawler percorre o domínio "empresa.example"
    Então nenhum contato foi extraído de "outra-empresa.example"
    E o resultado do crawl conta 1 página descartada por sair do site

  # novo 2026-12-22 (auditoria, D4-3): aguardando aprovação do dono
  @R19
  Cenário: página cuja URL final passa de 300 caracteres é descartada sem extração
    Dado "https://empresa.example/contato" redireciona para uma URL de "empresa.example" com caminho de 320 caracteres
    Quando o crawler percorre o domínio "empresa.example"
    Então o resultado do crawl é CRAWLED
    E nenhuma página do resultado tem URL com mais de 300 caracteres
    E o resultado do crawl conta 1 página com falha

  @R17
  Cenário: no máximo MAX_PAGES_PER_DOMAIN páginas por domínio
    Dado a home de "empresa.example" é a fixture "site_muitos_links/home.html"
    E MAX_PAGES_PER_DOMAIN é 5
    Quando o crawler percorre o domínio "empresa.example"
    Então no máximo 5 páginas foram requisitadas, sem contar o robots.txt

  @R17
  Cenário: o limite configurado menor é respeitado
    Dado MAX_PAGES_PER_DOMAIN é 2
    Quando o crawler percorre o domínio "empresa.example"
    Então as páginas visitadas foram, nesta ordem:
      | caminho  | categoria |
      | /        | HOME      |
      | /contato | CONTACT   |

  @R18
  Cenário: home que depende de JavaScript marca needs_js e o crawl segue adiante
    Dado a home de "empresa.example" é a fixture "site_spa/home.html"
    Quando o crawler percorre o domínio "empresa.example"
    Então o resultado do crawl é CRAWLED
    E o resultado do crawl marca needs_js
    E nenhum erro foi levantado

  @R18
  Cenário: página curta sem sinais de JavaScript não marca needs_js
    Dado a home de "empresa.example" é a fixture "site_minimo/home.html"
    Quando o crawler percorre o domínio "empresa.example"
    Então o resultado do crawl não marca needs_js

  @R19
  Cenário: falha numa página secundária não derruba o crawl
    Dado "https://empresa.example/sobre-nos" responde status 500
    E "https://empresa.example/atendimento" responde com Content-Type "application/pdf"
    Quando o crawler percorre o domínio "empresa.example"
    Então o resultado do crawl é CRAWLED
    E o resultado do crawl conta 2 páginas com falha
    E os contatos de "/contato" foram extraídos

  @R19
  Esquema do Cenário: falha na home decide o resultado do crawl
    Dado "https://empresa.example/" e "http://empresa.example/" respondem <resposta>
    Quando o crawler percorre o domínio "empresa.example"
    Então o resultado do crawl é <resultado>

    Exemplos:
      | resposta    | resultado         |
      | status 404  | HOME_UNAVAILABLE  |
      | status 403  | HOME_UNAVAILABLE  |
      | status 503  | TEMPORARY_FAILURE |
      | timeout     | TEMPORARY_FAILURE |

  @R19
  Cenário: sem HTTPS a home é tentada uma vez em HTTP
    Dado "https://empresa.example/" falha na conexão
    E "http://empresa.example/" responde a fixture "site_normal/home.html"
    Quando o crawler percorre o domínio "empresa.example"
    Então o resultado do crawl é CRAWLED

  @R20 @seguranca
  Cenário: conteúdo da página nunca vira requisição além dos links selecionados
    Dado a home de "empresa.example" é a fixture "malicioso/recursos_embutidos.html"
    Quando o crawler percorre o domínio "empresa.example"
    Então nenhuma requisição HTTP foi para o caminho "/rastreador.js"
    E nenhuma requisição HTTP foi para o caminho "/quadro-interno"
    E nenhuma requisição HTTP foi para o caminho "/destino-meta-refresh"
    E nenhuma consulta DNS foi feita para "metadata.example"
