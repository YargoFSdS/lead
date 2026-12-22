# language: pt
@f0
Funcionalidade: Normalizadores compartilhados
  Para que todas as trilhas tratem CNPJ, domínio, e-mail e telefone do mesmo jeito
  Como agente de uma trilha
  Quero funções puras em app.core.normalize, sem rede

  @R1 @R2
  Esquema do Cenário: CNPJ válido é normalizado
    Quando o CNPJ "<entrada>" é normalizado
    Então o CNPJ normalizado é "<normalizado>"
    E a raiz do CNPJ é "<raiz>"
    E o CNPJ é de matriz: <matriz>

    Exemplos: numéricos
      | entrada            | normalizado    | raiz     | matriz |
      | 11.222.333/0001-81 | 11222333000181 | 11222333 | sim    |
      | 11222333000181     | 11222333000181 | 11222333 | sim    |
      | 11.222.333/0002-62 | 11222333000262 | 11222333 | não    |

    Exemplos: alfanuméricos
      | entrada            | normalizado    | raiz     | matriz |
      | 12.ABC.345/01DE-35 | 12ABC34501DE35 | 12ABC345 | não    |
      | 12.abc.345/01de-35 | 12ABC34501DE35 | 12ABC345 | não    |
      | AB.12C.D34/0001-84 | AB12CD34000184 | AB12CD34 | sim    |
      | ZZ99XX88000110     | ZZ99XX88000110 | ZZ99XX88 | sim    |

  @R1
  Esquema do Cenário: CNPJ inválido é recusado
    Quando o CNPJ "<entrada>" é normalizado
    Então o CNPJ é recusado com o motivo "<motivo>"

    Exemplos:
      | entrada            | motivo           |
      | 11.222.333/0001-80 | CNPJ_CHECK_DIGIT |
      | 12.ABC.345/01DE-36 | CNPJ_CHECK_DIGIT |
      | 12ABC34501DE3A     | CNPJ_FORMAT      |
      | 1122233300018      | CNPJ_FORMAT      |
      | 112223330001811    | CNPJ_FORMAT      |
      | 12ÁBC34501DE35     | CNPJ_FORMAT      |
      | 00000000000000     | CNPJ_REPEATED    |

  @R1
  Cenário: CNPJ vazio é recusado
    Quando o CNPJ "" é normalizado
    Então o CNPJ é recusado com o motivo "CNPJ_FORMAT"

  @R3
  Esquema do Cenário: domínio é normalizado sem consultar a rede
    Quando o endereço "<entrada>" é normalizado como domínio
    Então o FQDN canônico é "<fqdn>"
    E o domínio registrável é "<registravel>"

    Exemplos:
      | entrada                                 | fqdn                  | registravel           |
      | https://www.Empresa.com.br/contato      | empresa.com.br        | empresa.com.br        |
      | loja.empresa.com.br                     | loja.empresa.com.br   | empresa.com.br        |
      | WWW.EMPRESA.EXAMPLE.                    | empresa.example       | empresa.example       |
      | http://user:senha@empresa.example:8080/ | empresa.example       | empresa.example       |
      | açúcar.com.br                           | xn--acar-0oa8i.com.br | xn--acar-0oa8i.com.br |
      # novo 2026-12-21 ADR-0006
      | www.www.empresa.example                 | empresa.example       | empresa.example       |

  @R3 @seguranca
  Esquema do Cenário: endereço que não é domínio público é recusado
    Quando o endereço "<entrada>" é normalizado como domínio
    Então o endereço não é aceito como domínio

    Exemplos:
      | entrada             |
      | localhost           |
      | 192.168.0.1         |
      | http://[::1]/       |
      | com.br              |
      | empresa             |
      | ftp://empresa.example/arquivo |

  @R3
  Cenário: endereço vazio não é domínio
    Quando o endereço "" é normalizado como domínio
    Então o endereço não é aceito como domínio

  @R4
  Esquema do Cenário: e-mail é normalizado
    Quando o e-mail "<entrada>" é normalizado
    Então o e-mail normalizado é "<normalizado>"
    E o domínio do e-mail é "<dominio>"

    Exemplos:
      | entrada                 | normalizado                   | dominio               |
      | Contato@Empresa.Example | contato@empresa.example       | empresa.example       |
      | rh@empresa.com.br       | rh@empresa.com.br             | empresa.com.br        |
      | vendas@açúcar.com.br    | vendas@xn--acar-0oa8i.com.br  | xn--acar-0oa8i.com.br |

  @R4
  Esquema do Cenário: e-mail inválido não é normalizado
    Quando o e-mail "<entrada>" é normalizado
    Então o e-mail não é aceito

    Exemplos:
      | entrada           |
      | contato@@empresa  |
      | contato           |
      | contato@localhost |

  @R4
  Esquema do Cenário: provedor gratuito de e-mail não identifica domínio corporativo
    Quando o domínio "<dominio>" é consultado na lista de provedores gratuitos
    Então o domínio é de provedor gratuito: <gratuito>

    Exemplos:
      | dominio         | gratuito |
      | gmail.com       | sim      |
      | hotmail.com     | sim      |
      | uol.com.br      | sim      |
      | empresa.example | não      |

  @R5
  Esquema do Cenário: telefone brasileiro é normalizado em E.164
    Quando o telefone "<entrada>" é normalizado
    Então o telefone normalizado é "<e164>"

    Exemplos:
      | entrada          | e164           |
      | (21) 2222-3333   | +552122223333  |
      | 21 99999-8888    | +5521999998888 |
      | +55 11 3333-4444 | +551133334444  |
      | 0800 123 4567    | +558001234567  |

  @R5
  Esquema do Cenário: texto que não é telefone possível não é normalizado
    Quando o telefone "<entrada>" é normalizado
    Então o telefone não é aceito

    Exemplos:
      | entrada |
      | 123     |
      | abc     |
