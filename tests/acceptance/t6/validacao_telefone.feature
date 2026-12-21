# language: pt
@t6
Funcionalidade: Validação de telefone
  Para entregar telefones em formato confiável sem prometer o que não foi verificado
  Como operador do lote
  Quero números normalizados em E.164, classificados por tipo e nunca declarados ativos

  Contexto:
    Dado a empresa "Exemplo Ltda" ativa no cadastro
    E um job gratuito em execução para a empresa

  @R19 @R20 @R21
  Esquema do Cenário: número brasileiro válido é normalizado e classificado
    Quando o telefone "<entrada>" é validado
    Então o estado do telefone é FORMAT_VALID
    E o número em E.164 é "<e164>"
    E o tipo de linha é <tipo>

    Exemplos:
      | entrada          | e164           | tipo      |
      | (11) 3333-4444   | +551133334444  | FIXED     |
      | 021 3333 4444    | +552133334444  | FIXED     |
      | +55 21 2555-0100 | +552125550100  | FIXED     |
      | 11 99999-8888    | +5511999998888 | MOBILE    |
      | (21) 99999-0000  | +5521999990000 | MOBILE    |
      | 0800 123 4567    | +558001234567  | TOLL_FREE |
      | 4004-1234        | +5540041234    | UNKNOWN   |
      | 0300 123 4567    | +553001234567  | UNKNOWN   |

  @R20
  Esquema do Cenário: número impossível ou fora do plano de numeração é inválido
    Quando o telefone "<entrada>" é validado
    Então o estado do telefone é INVALID
    E nenhum número em E.164 é devolvido
    E o tipo de linha é UNKNOWN

    Exemplos:
      | entrada                 | observação                  |
      | abc                     | não é número                |
      |                         | vazio                       |
      | 11 9999                 | curto demais                |
      | 3333-4444               | sem DDD                     |
      | (00) 3333-4444          | DDD inexistente             |
      | +55 11 1234-5678        | prefixo fora do plano       |
      | 11 89999-8888           | celular fora do plano       |
      | (11) 3333-4444 ramal 12 | texto junto do número       |

  @R20
  Cenário: número de outro país não é validado contra o plano brasileiro
    Quando o telefone "+1 202 555 0100" é validado
    Então o estado do telefone é UNKNOWN
    E o número em E.164 é "+12025550100"
    E o tipo de linha é UNKNOWN

  @R22
  Cenário: telefone válido em formato nunca é declarado ativo
    Dado o contato de telefone "+5511999998888" da empresa
    Quando a etapa VALIDATE_FREE roda para a empresa
    Então a verificação do telefone "+5511999998888" fica FORMAT_VALID com tipo MOBILE
    E a verificação não contém indicação de linha ativa, titularidade ou aplicativo de mensagem
    E nenhuma chamada de rede foi feita para validar o telefone
    E nenhuma chamada paga foi registrada

  @R22
  Cenário: o mesmo telefone em várias empresas é validado uma vez
    Dado a empresa "Filial Dois Ltda" ativa no cadastro, com o contato de telefone "+551133334444"
    E o contato de telefone "+551133334444" da empresa
    E a etapa VALIDATE_FREE já rodou para a empresa "Filial Dois Ltda"
    Quando a etapa VALIDATE_FREE roda para a empresa
    Então existe uma única verificação para o telefone "+551133334444"
    E a etapa termina como SKIPPED

  # novo 2026-12-21 ADR-0005
  @R22
  Cenário: telefone do cadastro da Receita é validado como os demais
    Dado o contato de telefone "+551133334444" da empresa vindo do cadastro da Receita
    Quando a etapa VALIDATE_FREE roda para a empresa
    Então a verificação do telefone "+551133334444" fica FORMAT_VALID com tipo FIXED
    E a verificação não contém indicação de linha ativa, titularidade ou aplicativo de mensagem
    E nenhuma chamada paga foi registrada

  @R22
  Cenário: telefone não participa da etapa paga
    Dado um job com verificação de e-mail habilitada e orçamento de "1.00" dólar
    E o contato de telefone "+5511999998888" da empresa com verificação FORMAT_VALID
    Quando a etapa VALIDATE_PAID roda para a empresa nesse job
    Então a etapa termina como SKIPPED
    E nenhuma reserva de orçamento foi feita

  @R12 @privacidade
  Cenário: telefone suprimido não é verificado
    Dado o contato de telefone "+5511999998888" da empresa
    E o telefone "+5511999998888" na lista de supressão
    Quando a etapa VALIDATE_FREE roda para a empresa
    Então não existe verificação para o telefone "+5511999998888"

  @R23 @privacidade
  Cenário: o número não aparece nos logs
    Dado o contato de telefone "+5511999998888" da empresa
    Quando a etapa VALIDATE_FREE roda para a empresa
    Então o texto "5511999998888" não aparece no log
    E o texto "99999-8888" não aparece no log
