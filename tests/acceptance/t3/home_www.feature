# language: pt
# novo 2026-12-23 (decisão do dono): tentativa em www. quando o domínio sem www. não responde (spec 03 R12).
@t3
Funcionalidade: Home lida em www. quando o domínio sem www. não responde
  Para não perder o site de quem só atende com www.
  Como operador do lote
  Quero que a etapa DOMAIN_FREE tente o www. uma vez antes de desistir do candidato

  Contexto:
    Dado a empresa "Padaria Boa Vista Comércio de Alimentos Ltda" com nome fantasia "Padaria Boa Vista", CNPJ "11.222.333/0001-81", ativa no cadastro, em "Niterói"/"RJ"
    E os sufixos de heurística de teste ".example" e ".test"

  @R12
  Cenário: site informado que só atende com www. é confirmado no domínio canônico
    Dado a empresa foi importada com o site "https://empresa-exemplo.example"
    E o site "empresa-exemplo.example" responde com tempo esgotado em https e em http
    E o site "www.empresa-exemplo.example" serve a fixture "com_cnpj_exato"
    Quando a etapa DOMAIN_FREE roda para a empresa
    Então o vínculo com "empresa-exemplo.example" fica CONFIRMED com origem INFORMED e decidido por RULE

  @R12
  Cenário: www. que não abre não impede a segunda tentativa em http
    Dado a empresa foi importada com o site "https://empresa-exemplo.example"
    E o site "empresa-exemplo.example" responde com erro de rede só em https
    E o site "empresa-exemplo.example" serve a fixture "com_cnpj_exato" em http
    Quando a etapa DOMAIN_FREE roda para a empresa
    Então o vínculo com "empresa-exemplo.example" fica CONFIRMED com origem INFORMED e decidido por RULE
    E as homes pedidas para "empresa-exemplo.example" foram, nesta ordem:
      | url                                  |
      | https://empresa-exemplo.example/     |
      | https://www.empresa-exemplo.example/ |
      | http://empresa-exemplo.example/      |

  @R12
  Cenário: home com erro definitivo não tenta o www.
    Dado a empresa foi importada com o site "https://empresa-exemplo.example"
    Quando a etapa DOMAIN_FREE roda para a empresa
    Então nenhuma página de "www.empresa-exemplo.example" foi buscada

  @R11 @R12
  Cenário: candidato de heurística que resolve sem www. mas só atende com www. é avaliado
    Dado o domínio "padariaboavista.example" resolve no DNS
    E o site "padariaboavista.example" responde com tempo esgotado em https e em http
    E o site "www.padariaboavista.example" serve a fixture "com_cnpj_exato"
    Quando a etapa DOMAIN_FREE roda para a empresa
    Então o vínculo com "padariaboavista.example" fica CONFIRMED com origem HEURISTIC e decidido por RULE
