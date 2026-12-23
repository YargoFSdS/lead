# language: pt
# novo 2026-12-23 (decisão do dono): tentativa em www. quando o domínio sem www. não responde (spec 04 R19).
@t4
Funcionalidade: Home do crawl lida em www. quando o domínio sem www. não responde
  Para coletar contatos de quem só atende com www.
  Como operador do lote
  Quero que o crawler tente o www. uma vez antes de desistir da home

  Contexto:
    Dado o CRAWLER_USER_AGENT "LeadIntelBot/0.1 (+https://operador.example/bot)"
    E a política de IP de teste que aceita as faixas de documentação
    E o DNS falso resolve "empresa.example" para "203.0.113.10"
    E o DNS falso resolve "www.empresa.example" para "203.0.113.10"

  @R19
  Cenário: home sem www. em tempo esgotado e com www. no ar segue o crawl pelo www.
    Dado "https://empresa.example/" e "http://empresa.example/" respondem timeout
    E o site "www.empresa.example" serve as páginas da fixture "site_normal"
    Quando o crawler percorre o domínio "empresa.example"
    Então o resultado do crawl é CRAWLED
    E os contatos de "/contato" foram extraídos

  @R19
  Cenário: www. que não abre não impede a tentativa em http
    Dado "https://empresa.example/" falha na conexão
    E "https://www.empresa.example/" responde status 404
    E "http://empresa.example/" responde a fixture "site_normal/home.html"
    Quando o crawler percorre o domínio "empresa.example"
    Então o resultado do crawl é CRAWLED

  @R19
  Cenário: home com erro definitivo não tenta o www.
    Dado "https://empresa.example/" responde status 404
    Quando o crawler percorre o domínio "empresa.example"
    Então o resultado do crawl é HOME_UNAVAILABLE
    E nenhuma requisição HTTP foi para o host "www.empresa.example"
