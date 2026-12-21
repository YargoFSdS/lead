# language: pt
@t1 @privacidade
Funcionalidade: Privacidade na importação
  Para não guardar nem espalhar dado pessoal que veio junto com a base
  Como responsável pela operação
  Quero que CPF, linhas rejeitadas, arquivo bruto e contatos suprimidos nunca fiquem no sistema

  @R5
  Esquema do Cenário: CPF embutido no nome é removido antes de gravar
    Dado um arquivo CSV "mei.csv" com uma empresa de CNPJ "11222333000181" e razão social "<entrada>"
    Quando o arquivo "mei.csv" é importado
    Então a empresa "11222333000181" tem razão social "<guardado>"
    E a sequência "<cpf>" não aparece em nenhuma tabela nem no log

    Exemplos:
      | entrada                                 | guardado               | cpf            |
      | MARIA EXEMPLO 12345678909               | MARIA EXEMPLO          | 12345678909    |
      | MARIA EXEMPLO 123.456.789-09            | MARIA EXEMPLO          | 123.456.789-09 |
      | 123.456.789-09 MARIA EXEMPLO            | MARIA EXEMPLO          | 123.456.789-09 |
      | MARIA EXEMPLO CPF 12345678909 COMERCIO  | MARIA EXEMPLO COMERCIO | 12345678909    |
      | MARIA EXEMPLO ***.456.789-**            | MARIA EXEMPLO          | 456.789        |

  @R5
  Cenário: CPF embutido no nome fantasia também é removido
    Dado um arquivo CSV "mei.csv" com uma empresa de CNPJ "11222333000181" e nome fantasia "LOJA EXEMPLO 12345678909"
    Quando o arquivo "mei.csv" é importado
    Então a empresa "11222333000181" tem nome fantasia "LOJA EXEMPLO"
    E a sequência "12345678909" não aparece em nenhuma tabela nem no log

  @R4
  Cenário: relatório de rejeições traz linha e motivo e nenhum dado da linha
    Dado um arquivo CSV "rejeitadas.csv" com as linhas:
      | cnpj           | razao_social               | email                        | telefone      |
      | 11222333000180 | MARCADOR-NOME-REJEITADO    | marcador@rejeitado.example   | 21988887777   |
      | MARCADOR-CNPJ  | Exemplo Dois               |                              |               |
    Quando o arquivo "rejeitadas.csv" é importado
    Então a importação termina COMPLETED com 0 linhas aceitas e 2 rejeitadas
    E cada entrada do relatório de rejeições tem somente os campos "line" e "reason"
    E o relatório e o log não contêm "11222333000180", "MARCADOR-NOME-REJEITADO", "marcador@rejeitado.example", "21988887777" nem "MARCADOR-CNPJ"

  @R4 @R6 @R7 @R8 @R9
  Cenário: avisos de campo opcional viram só contagem e não copiam o valor descartado
    Dado um arquivo CSV "avisos.csv" com as linhas:
      | cnpj           | website                 | email            |
      | 11222333000181 | ftp://marcador-site/x   | marcador-email   |
    Quando o arquivo "avisos.csv" é importado
    Então o relatório de rejeições está vazio
    E o log da importação conta 1 aviso de cada tipo: "website_invalid" e "email_invalid"
    E o relatório e o log não contêm "marcador-site" nem "marcador-email"

  @R17
  Cenário: o arquivo bruto não é guardado
    Dado um arquivo CSV "/tmp/pasta-do-operador/base.csv" com 3 empresas fictícias de CNPJ válido
    Quando o arquivo "/tmp/pasta-do-operador/base.csv" é importado
    Então a importação registra o nome "base.csv" e o SHA-256 do arquivo
    E o registro da importação não contém "pasta-do-operador"
    E nenhum arquivo criado pela importação resta depois dela

  @R17
  Cenário: e-mail e telefone importados não aparecem em claro no log
    Dado um arquivo CSV "contatos.csv" com as linhas:
      | cnpj           | email                    | telefone       |
      | 11222333000181 | contato@empresa.example  | (21) 3000-0000 |
    Quando o arquivo "contatos.csv" é importado
    Então o log não contém "contato@empresa.example", "30000000" nem "3000-0000"

  @R10
  Cenário: contato suprimido não entra pela importação
    Dado o e-mail "contato@empresa.example" está na lista de supressão
    E o telefone "+552130000000" está na lista de supressão
    E um arquivo CSV "suprimidos.csv" com as linhas:
      | cnpj           | razao_social    | email                    | telefone       |
      | 11222333000181 | Exemplo Um Ltda | Contato@Empresa.Example  | (21) 3000-0000 |
    Quando o arquivo "suprimidos.csv" é importado
    Então a importação termina COMPLETED com 1 linhas aceitas e 0 rejeitadas
    E a empresa "11222333000181" não tem nenhum contato
    E a empresa "11222333000181" não tem nenhum vínculo de domínio
    E o log da importação conta 2 contatos suprimidos
    E o relatório de rejeições está vazio

  @R10
  Cenário: suprimir depois de importar impede a reentrada na reimportação
    Dado um arquivo CSV "base.csv" com as linhas:
      | cnpj           | razao_social    | email                    |
      | 11222333000181 | Exemplo Um Ltda | contato@empresa.example  |
    E o arquivo "base.csv" foi importado
    E o e-mail "contato@empresa.example" foi suprimido e o contato armazenado foi excluído
    E um arquivo CSV "base_v2.csv" com as mesmas linhas de "base.csv" em outra ordem de colunas
    Quando o arquivo "base_v2.csv" é importado
    Então a empresa "11222333000181" não tem nenhum contato
