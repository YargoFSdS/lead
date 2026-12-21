# language: pt
@f0 @privacidade
Funcionalidade: Privacidade em logs e hashes
  Para que nenhum dado pessoal vaze em log nem na lista de supressão
  Como responsável pela operação
  Quero máscara obrigatória nos logs e hash com segredo para valores de contato

  @R8
  Esquema do Cenário: mask esconde e-mail, telefone e CPF
    Quando o valor "<valor>" é mascarado
    Então o valor mascarado é "<mascarado>"

    Exemplos:
      | valor                   | mascarado            |
      | contato@empresa.example | c***@empresa.example |
      | +5521999998888          | +***********88       |
      | (21) 99999-8888         | (**) *****-**88      |
      | 123.456.789-09          | ***.***.***-**       |

  @R8
  Cenário: log estruturado mascara a mensagem e os campos extras
    Quando o sistema loga a mensagem "falha ao verificar contato@empresa.example" com o campo "telefone" igual a "(21) 99999-8888"
    Então o log é uma única linha de JSON válido
    E o log contém "c***@empresa.example"
    E o log não contém "contato@empresa.example"
    E o log não contém "99999-8888"

  @R8
  Cenário: CPF em texto livre nunca chega ao log
    Quando o sistema loga a mensagem "linha recusada: FULANO DE TAL 123.456.789-09 e 12345678909"
    Então o log não contém "123.456.789-09"
    E o log não contém "12345678909"

  @R8
  Cenário: CNPJ é chave de negócio e não é mascarado
    Quando o sistema loga a mensagem "empresa 11222333000181 e 12ABC34501DE35 processadas"
    Então o log contém "11222333000181"
    E o log contém "12ABC34501DE35"

  @R6
  Esquema do Cenário: CPF embutido em razão social é removido
    Quando a razão social "<entrada>" tem o CPF removido
    Então a razão social resultante é "<saida>"

    Exemplos:
      | entrada                      | saida           |
      | FULANO DE TAL 123.456.789-09 | FULANO DE TAL   |
      | FULANO DE TAL 12345678909    | FULANO DE TAL   |
      | 12345678909 FULANO DE TAL    | FULANO DE TAL   |
      | EXEMPLO COMERCIO LTDA        | EXEMPLO COMERCIO LTDA |
      | FULANO DE TAL CPF 123.456.789-09    | FULANO DE TAL |
      | FULANO DE TAL - CPF: ***.456.789-** | FULANO DE TAL |
      | FULANO DE TAL ***456789**           | FULANO DE TAL |
      | EXEMPLO S/A 11222333000181          | EXEMPLO S/A 11222333000181 |

  @R7
  Cenário: value_hash é determinístico e depende do pepper
    Dado o pepper "pepper-a"
    Quando o hash do valor "contato@empresa.example" é calculado duas vezes
    Então os dois hashes são iguais
    E o hash tem 64 caracteres hexadecimais minúsculos
    E o hash não contém "contato"

  @R7
  Cenário: pepper diferente gera hash diferente
    Dado o pepper "pepper-a"
    Quando o hash do valor "contato@empresa.example" é calculado com o pepper "pepper-b"
    Então o hash é diferente do calculado com o pepper original
