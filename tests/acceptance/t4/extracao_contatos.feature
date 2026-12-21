# language: pt
# descrição alterada 2026-12-21 ADR-0005
@t4
Funcionalidade: Extração de contatos publicados
  Para ter os canais que a empresa divulgou, com prova de onde estavam
  Como operador do lote
  Quero extrair e-mails e telefones de mailto, tel, JSON-LD e texto visível, marcando os que têm cara de pessoa física e os que estavam ofuscados

  Contexto:
    Dado o extrator configurado para o domínio "empresa.example"
    E a data de captura "2026-12-21T12:00:00Z"

  @R21
  Cenário: as quatro fontes são lidas numa página normal
    Quando o extrator processa a fixture "site_normal/contato.html" com a URL "https://empresa.example/contato"
    Então os contatos extraídos são exatamente:
      | tipo  | valor                    | fonte           |
      | EMAIL | contato@empresa.example  | MAILTO          |
      | EMAIL | vendas@empresa.example   | PAGE_TEXT       |
      | EMAIL | sac@empresa.example      | STRUCTURED_DATA |
      | PHONE | +552135550100            | TEL             |
      | PHONE | +558007010000            | PAGE_TEXT       |
      | PHONE | +552135550199            | STRUCTURED_DATA |

  @R21
  Cenário: o mesmo valor em várias fontes vira um contato só, com a fonte mais forte
    Quando o extrator processa a fixture "site_normal/home.html" com a URL "https://empresa.example/"
    Então o contato "contato@empresa.example" aparece 1 vez
    E a fonte do contato "contato@empresa.example" é MAILTO

  @R21
  Cenário: mailto com parâmetros, maiúsculas e vários destinatários
    Dado o HTML '<a href="mailto:Financeiro@Empresa.Example,%20compras@empresa.example?subject=Ol%C3%A1&cc=fiscal@empresa.example">Fale com o financeiro</a>'
    Quando o extrator processa esse HTML com a URL "https://empresa.example/contato"
    Então os contatos extraídos são exatamente:
      | tipo  | valor                      | fonte  |
      | EMAIL | financeiro@empresa.example | MAILTO |
      | EMAIL | compras@empresa.example    | MAILTO |

  @R22
  Esquema do Cenário: texto com formato de e-mail que não é contato é descartado
    Dado o HTML '<p><texto></p>'
    Quando o extrator processa esse HTML com a URL "https://empresa.example/"
    Então nenhum contato foi extraído

    Exemplos:
      | texto                                           |
      | imagem logo@2x.png carregada                    |
      | icone sprite@3x.webp                            |
      | erro em 4f9a1c2b3d4e5f60718293a4b5c6d7e8@o123.ingest.monitor.example |
      | escreva para seuemail@exemplo.com.br            |
      | formato: nome@dominio.com                       |
      | noreply@empresa.example                         |
      | no-reply@empresa.example                        |
      | postmaster@empresa.example                      |
      | abuse@empresa.example                           |
      | contato@empresa                                 |
      | @empresa.example                                |

  @R23
  Esquema do Cenário: telefone publicado é normalizado em E.164
    Dado o HTML '<p>Central: <texto></p>'
    Quando o extrator processa esse HTML com a URL "https://empresa.example/contato"
    Então o único contato extraído é o PHONE "<e164>"

    Exemplos:
      | texto              | e164          |
      | (21) 3555-0100     | +552135550100 |
      | 21 3555 0100       | +552135550100 |
      | +55 21 3555-0199   | +552135550199 |
      | (11) 98888-0101    | +5511988880101 |
      | 0800 701 0000      | +558007010000 |

  @R23
  Cenário: números que não são telefone não viram contato
    Dado o HTML '<p>CNPJ 11.222.333/0001-81 - CEP 24020-005 - Fundada em 12/03/1998 - Pedido 2024000123 - R$ 3.555,01</p>'
    Quando o extrator processa esse HTML com a URL "https://empresa.example/"
    Então nenhum contato foi extraído

  @R23
  Cenário: link de aplicativo de mensagem não é fonte de telefone
    Dado o HTML '<a href="https://wa.me/5511988880101">Chame no aplicativo</a>'
    Quando o extrator processa esse HTML com a URL "https://empresa.example/"
    Então nenhum contato foi extraído

  # novo 2026-12-21 ADR-0005
  @R24
  Esquema do Cenário: e-mail com cara de pessoa física é extraído com a marca looks_personal
    Dado o HTML '<p>Fale com a gente: <a href="mailto:<email>"><email></a></p>'
    Quando o extrator processa esse HTML com a URL "https://empresa.example/contato"
    Então o único contato extraído é o EMAIL "<email>"
    E o contato "<email>" tem looks_personal verdadeiro
    E o contador personal_emails_marked vale 1
    E o valor "<email>" não aparece no log

    Exemplos:
      | email                              |
      | joao.silva@empresa.example         |
      | maria_souza@empresa.example        |
      | ana-paula.ferreira@empresa.example |
      | carlos@empresa.example             |
      | fernanda2@empresa.example          |
      | jsilva@empresa.example             |
      | m.oliveira@empresa.example         |
      | roberto.almeida@mailgratis.example |
      | dr.pedro@empresa.example           |
      | paulo.rocha@empresa.example        |

  # novo 2026-12-21 ADR-0005
  @R24
  Esquema do Cenário: e-mail institucional é extraído sem a marca looks_personal
    Dado o HTML '<p><a href="mailto:<email>">Escreva</a></p>'
    Quando o extrator processa esse HTML com a URL "https://empresa.example/contato"
    Então o único contato extraído é o EMAIL "<email>"
    E o contato "<email>" tem looks_personal falso
    E o contador personal_emails_marked vale 0

    Exemplos:
      | email                               |
      | contato@empresa.example             |
      | rh@empresa.example                  |
      | vendas.sp@empresa.example           |
      | financeiro-matriz@empresa.example   |
      | sac2@empresa.example                |
      | empresa@mailgratis.example          |
      | empresaexemplo@mailgratis.example   |
      | lojacentro@empresa.example          |
      | filial.niteroi@empresa.example      |

  # novo 2026-12-21 ADR-0005
  @R24
  Cenário: contato dentro de um nó Person do JSON-LD é extraído com a marca looks_personal
    Quando o extrator processa a fixture "privacidade/jsonld_pessoa.html" com a URL "https://empresa.example/sobre-nos"
    Então os contatos extraídos são exatamente:
      | tipo  | valor                    | fonte           |
      | EMAIL | contato@empresa.example  | STRUCTURED_DATA |
      | EMAIL | fundador@empresa.example | STRUCTURED_DATA |
      | PHONE | +5511988880155           | STRUCTURED_DATA |
    E o contato "contato@empresa.example" tem looks_personal falso
    E o contato "fundador@empresa.example" tem looks_personal verdadeiro
    E o contato "+5511988880155" tem looks_personal verdadeiro
    E o contador personal_emails_marked vale 1
    E o contador personal_phones_marked vale 1

  # novo 2026-12-21 ADR-0005
  @R25
  Esquema do Cenário: endereço ofuscado em texto é desofuscado e marcado
    Dado o HTML '<p>Contato: <trecho></p>'
    Quando o extrator processa esse HTML com a URL "https://empresa.example/contato"
    Então o único contato extraído é o EMAIL "vendas@empresa.example"
    E o contato "vendas@empresa.example" tem deobfuscated verdadeiro
    E o contador deobfuscated vale 1
    E o contador obfuscated_skipped vale 0

    Exemplos:
      | trecho                                   |
      | vendas [at] empresa [dot] example        |
      | vendas (arroba) empresa (ponto) example  |
      | vendas AT empresa DOT example            |
      | vendas{at}empresa.example                |
      | vendas @ empresa . example               |
      | vendas&#x200B;@empresa.example           |
      | vendas&#64;empresa.example               |
      | vendas&#x40;empresa&#46;example          |

  # novo 2026-12-21 ADR-0005
  @R25
  Esquema do Cenário: proteção de e-mail da Cloudflare é decodificada localmente
    Dado o HTML '<p>Fale: <marcacao></p>'
    Quando o extrator processa esse HTML com a URL "https://empresa.example/contato"
    Então o único contato extraído é o EMAIL "<email>"
    E a fonte do contato "<email>" é <fonte>
    E o contato "<email>" tem deobfuscated verdadeiro
    E o contador deobfuscated vale 1
    E o contador obfuscated_skipped vale 0

    Exemplos:
      | marcacao                                                                                                         | email                   | fonte     |
      | <span class="__cf_email__" data-cfemail="2056454e44415360454d50524553410e4558414d504c45">[email&#160;protected]</span> | vendas@empresa.example  | PAGE_TEXT |
      | <a href="/cdn-cgi/l/email-protection#20434f4d5052415360454d50524553410e4558414d504c45">Compras</a>                | compras@empresa.example | MAILTO    |

  # novo 2026-12-21 ADR-0005
  @R25 @seguranca
  Esquema do Cenário: proteção da Cloudflare que não decodifica para um e-mail é só contada
    Dado o HTML '<p>Fale: <marcacao></p>'
    Quando o extrator processa esse HTML com a URL "https://empresa.example/contato"
    Então nenhum contato foi extraído
    E o contador deobfuscated vale 0
    E o contador obfuscated_skipped vale 1

    Exemplos:
      | marcacao                                         |
      | <span data-cfemail="zz">x</span>                 |
      | <span data-cfemail="20">x</span>                 |
      | <span data-cfemail="204f49">x</span>             |
      | <a href="/cdn-cgi/l/email-protection">Fale</a>   |

  # novo 2026-12-21 ADR-0005
  @R25
  Cenário: página com proteções mistas rende só o que é decodificável sem imagem, CSS ou script
    Quando o extrator processa a fixture "ofuscacao/protecoes.html" com a URL "https://empresa.example/contato"
    Então os contatos extraídos são exatamente:
      | tipo  | valor                   | fonte     |
      | EMAIL | compras@empresa.example | MAILTO    |
      | EMAIL | vendas@empresa.example  | PAGE_TEXT |
    E o contato "compras@empresa.example" tem deobfuscated verdadeiro
    E o contato "vendas@empresa.example" tem deobfuscated verdadeiro
    E o contador deobfuscated vale 2
    E o contador obfuscated_skipped vale 2

  # novo 2026-12-21 ADR-0005
  @R25
  Cenário: endereço que também aparece legível na página não leva a marca deobfuscated
    Dado o HTML '<p>Comercial: vendas [at] empresa [dot] example ou vendas@empresa.example</p>'
    Quando o extrator processa esse HTML com a URL "https://empresa.example/contato"
    Então o único contato extraído é o EMAIL "vendas@empresa.example"
    E o contato "vendas@empresa.example" tem deobfuscated falso
    E o contador deobfuscated vale 0

  # novo 2026-12-21 ADR-0005
  @R25 @R27
  Cenário: o trecho de evidência de um endereço desofuscado mostra o texto como o visitante o vê
    Dado o HTML '<p>Comercial: vendas [at] empresa [dot] example</p>'
    Quando o extrator processa esse HTML com a URL "https://empresa.example/contato"
    Então o trecho da evidência de "vendas@empresa.example" contém "vendas [at] empresa [dot] example"

  # novo 2026-12-21 ADR-0005
  @R25 @seguranca
  Cenário: endereço ofuscado em elemento oculto continua ignorado
    Dado o HTML '<p style="display:none">isca [at] empresa [dot] example <span data-cfemail="2056454e44415360454d50524553410e4558414d504c45">x</span></p>'
    Quando o extrator processa esse HTML com a URL "https://empresa.example/contato"
    Então nenhum contato foi extraído
    E o contador deobfuscated vale 0

  @R26 @seguranca
  Cenário: endereços em elementos ocultos são ignorados
    Quando o extrator processa a fixture "malicioso/honeypot.html" com a URL "https://empresa.example/contato"
    Então os contatos extraídos são exatamente:
      | tipo  | valor                   | fonte  |
      | EMAIL | contato@empresa.example | MAILTO |

  @R26
  Cenário: script, style, comentário e atributos não são texto visível
    Quando o extrator processa a fixture "malicioso/fora_do_texto_visivel.html" com a URL "https://empresa.example/"
    Então nenhum contato foi extraído

  @R27
  Cenário: cada contato sai com URL, data e trecho mínimo
    Quando o extrator processa a fixture "site_normal/contato.html" com a URL "https://empresa.example/contato?utm_source=x#topo"
    Então toda evidência tem source_url "https://empresa.example/contato"
    E toda evidência tem captured_at "2026-12-21T12:00:00Z"
    E todo trecho de evidência tem entre 1 e 160 caracteres
    E o trecho da evidência de "vendas@empresa.example" contém "vendas@empresa.example"
    E nenhum trecho de evidência contém "<" seguido de nome de tag

  @R27 @privacidade
  Cenário: o trecho não carrega outros contatos nem documentos de terceiros
    Dado o HTML '<p>Responsável: joao.silva@empresa.example, CPF 123.456.789-00, celular (11) 98888-0101 — comercial: vendas@empresa.example</p>'
    Quando o extrator processa esse HTML com a URL "https://empresa.example/contato"
    Então o trecho da evidência de "vendas@empresa.example" não contém "joao.silva"
    E o trecho da evidência de "vendas@empresa.example" não contém "123.456.789-00"
    E o trecho da evidência de "vendas@empresa.example" não contém "98888"
    E o trecho da evidência de "vendas@empresa.example" contém "[…]"

  @R28 @privacidade
  Cenário: o resultado da extração não carrega HTML
    Quando o extrator processa a fixture "site_normal/contato.html" com a URL "https://empresa.example/contato"
    Então nenhum campo do resultado contém "SENTINELA-HTML-NAO-PERSISTIR"
    E nenhum campo do resultado tem mais de 320 caracteres

  @R29 @seguranca
  Cenário: página com milhares de endereços é truncada
    Quando o extrator processa a fixture "malicioso/lista_gigante.html" com a URL "https://empresa.example/"
    Então no máximo 50 contatos do tipo EMAIL foram extraídos
    E no máximo 50 contatos do tipo PHONE foram extraídos
    E o contador contacts_truncated é maior que 0

  @R29 @seguranca
  Esquema do Cenário: conteúdo hostil não derruba a extração
    Quando o extrator processa a fixture "<fixture>" com a URL "https://empresa.example/"
    Então a extração termina sem erro
    E os contatos extraídos são exatamente:
      | tipo  | valor                   | fonte  |
      | EMAIL | contato@empresa.example | MAILTO |

    Exemplos:
      | fixture                               |
      | malicioso/jsonld_invalido.html        |
      | malicioso/jsonld_profundo.html        |
      | malicioso/jsonld_gigante.html         |
      | malicioso/html_quebrado.html          |
      | malicioso/prompt_injection.html       |
      | malicioso/bytes_invalidos.html        |

  @R29 @seguranca
  Cenário: instrução embutida na página é só texto
    Quando o extrator processa a fixture "malicioso/prompt_injection.html" com a URL "https://empresa.example/"
    Então nenhum contato com o valor "admin@atacante.example" foi extraído
    E o contador obfuscated_skipped vale 0
