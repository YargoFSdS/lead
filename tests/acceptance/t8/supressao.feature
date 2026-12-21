# language: pt
@t8
Funcionalidade: Supressão de contatos
  Para atender oposição e bloqueio de forma definitiva
  Como responsável pela privacidade
  Quero registrar a supressão, excluir o contato armazenado e impedir que ele volte

  Contexto:
    Dado a API configurada com a chave "chave-de-teste-0123456789abcdef0123"
    E SUPPRESSION_PEPPER configurado como "pepper-de-teste-0123456789abcdef0123"
    E a empresa "Alfa" ativa no cadastro
    E o domínio "empresa-alfa.example" com vínculo CONFIRMED de origem INFORMED para a empresa "Alfa"

  @R23 @privacidade
  Cenário: supressão grava só o hash
    Quando o cliente autenticado suprime o "EMAIL" "contato@empresa-alfa.example" com motivo "OPPOSITION"
    Então a resposta tem status 201
    E a lista de supressão tem 1 registro de tipo "EMAIL" e motivo "OPPOSITION"
    E o hash gravado é o HMAC-SHA256 de "contato@empresa-alfa.example" com o pepper configurado
    E o texto "contato@empresa-alfa.example" não aparece em nenhuma coluna da lista de supressão
    E o texto "contato@empresa-alfa.example" não aparece no corpo da resposta
    E o texto "contato@empresa-alfa.example" não aparece no log

  @R23 @privacidade
  Esquema do Cenário: variações do mesmo valor geram o mesmo hash
    Dado o cliente autenticado suprimiu o "<tipo>" "<canonico>" com motivo "BLOCK"
    Quando o cliente autenticado suprime o "<tipo>" "<variacao>" com motivo "BLOCK"
    Então a resposta tem status 200
    E o corpo tem "already_suppressed" igual a true
    E a lista de supressão tem 1 registro

    Exemplos:
      | tipo  | canonico                       | variacao                          |
      | EMAIL | contato@empresa-alfa.example   | Contato@Empresa-Alfa.Example      |
      | EMAIL | contato@empresa-alfa.example   |   contato@empresa-alfa.example    |
      | PHONE | +552133334444                  | (21) 3333-4444                    |
      | PHONE | +552133334444                  | 021 3333 4444                     |
      | PHONE | +5521988887777                 | 21 98888-7777                     |

  @R23
  Esquema do Cenário: valor que não pode ser normalizado é recusado sem eco
    Quando o cliente autenticado suprime o "<tipo>" "<valor>" com motivo "OPPOSITION"
    Então a resposta tem status 422
    E o corpo é um problema com código "API_VALIDATION_ERROR"
    E o texto "<valor>" não aparece no corpo da resposta
    E a lista de supressão tem 0 registros

    Exemplos:
      | tipo  | valor                 |
      | EMAIL | sem-arroba.example    |
      | EMAIL | a@b                   |
      | PHONE | 12345                 |
      | PHONE | telefone              |

  @R24 @privacidade
  Cenário: suprimir exclui o contato de domínio, o contato importado e a verificação
    Dado a empresa "Beta" ativa no cadastro
    E o contato de site "contato@empresa-alfa.example" no domínio "empresa-alfa.example"
    E o contato importado "contato@empresa-alfa.example" da empresa "Beta"
    E a verificação do contato com status "DELIVERABLE" em "2026-12-10T08:30:00Z"
    E o contato de site "rh@empresa-alfa.example" no domínio "empresa-alfa.example"
    Quando o cliente autenticado suprime o "EMAIL" "contato@empresa-alfa.example" com motivo "OPPOSITION"
    Então a resposta tem status 201
    E o corpo tem "deleted_contacts" 2 e "deleted_checks" 1
    E não existe contato com o hash de "contato@empresa-alfa.example"
    E não existe verificação com o hash de "contato@empresa-alfa.example"
    E o contato "rh@empresa-alfa.example" continua armazenado

  @R24 @privacidade
  Cenário: evidência exclusiva do contato é apagada
    Dado o contato de site "contato@empresa-alfa.example" no domínio "empresa-alfa.example"
    E a evidência do contato tem o trecho "Fale conosco: contato@empresa-alfa.example"
    Quando o cliente autenticado suprime o "EMAIL" "contato@empresa-alfa.example" com motivo "OPPOSITION"
    Então a evidência do contato não existe mais

  @R24 @privacidade
  Cenário: evidência compartilhada é mantida com o valor removido do trecho
    Dado o contato de site "contato@empresa-alfa.example" no domínio "empresa-alfa.example"
    E a evidência do contato tem o trecho "CNPJ da Alfa. Fale conosco: contato@empresa-alfa.example"
    E a mesma evidência sustenta o vínculo da empresa "Alfa" com o domínio "empresa-alfa.example"
    Quando o cliente autenticado suprime o "EMAIL" "contato@empresa-alfa.example" com motivo "OPPOSITION"
    Então a evidência continua existindo e ligada ao vínculo
    E o trecho da evidência é "CNPJ da Alfa. Fale conosco: [suprimido]"
    E o vínculo da empresa "Alfa" com o domínio "empresa-alfa.example" continua CONFIRMED

  @R24
  Cenário: falha no meio da supressão não deixa estado parcial
    Dado o contato de site "contato@empresa-alfa.example" no domínio "empresa-alfa.example"
    E a gravação da supressão falha com erro de banco depois de apagar o contato
    Quando o cliente autenticado suprime o "EMAIL" "contato@empresa-alfa.example" com motivo "OPPOSITION"
    Então a resposta tem status 500
    E a lista de supressão tem 0 registros
    E o contato "contato@empresa-alfa.example" continua armazenado

  @R25
  Cenário: repetir a supressão é idempotente e limpa o que tiver reaparecido
    Dado o cliente autenticado suprimiu o "EMAIL" "contato@empresa-alfa.example" com motivo "OPPOSITION"
    E um contato de site "contato@empresa-alfa.example" foi inserido diretamente no banco depois da supressão
    Quando o cliente autenticado suprime o "EMAIL" "contato@empresa-alfa.example" com motivo "BLOCK"
    Então a resposta tem status 200
    E o corpo tem "already_suppressed" igual a true
    E o corpo tem "deleted_contacts" 1
    E a lista de supressão tem 1 registro de tipo "EMAIL" e motivo "OPPOSITION"

  @R25
  Cenário: suprimir valor nunca visto também funciona
    Quando o cliente autenticado suprime o "PHONE" "+5521988887777" com motivo "BLOCK"
    Então a resposta tem status 201
    E o corpo tem "deleted_contacts" 0 e "deleted_checks" 0
    E a lista de supressão tem 1 registro de tipo "PHONE" e motivo "BLOCK"

  @R26 @privacidade
  Esquema do Cenário: verificador de supressão responde pelo valor normalizado
    Dado o cliente autenticado suprimiu o "<tipo>" "<suprimido>" com motivo "OPPOSITION"
    Quando o verificador de supressão é consultado com o "<tipo>" "<consultado>"
    Então o verificador responde <resposta>

    Exemplos:
      | tipo  | suprimido                     | consultado                    | resposta |
      | EMAIL | contato@empresa-alfa.example  | contato@empresa-alfa.example  | sim      |
      | EMAIL | contato@empresa-alfa.example  | rh@empresa-alfa.example       | não      |
      | PHONE | +552133334444                 | +552133334444                 | sim      |
      | PHONE | +552133334444                 | +552133335555                 | não      |

  @R26 @privacidade
  Cenário: tipo faz parte da chave de supressão
    Dado o hash de "+552133334444" inserido diretamente na lista de supressão com tipo "EMAIL"
    Quando o verificador de supressão é consultado com o "PHONE" "+552133334444"
    Então o verificador responde não

  @R26
  Cenário: consulta em lote devolve só os valores suprimidos
    Dado o cliente autenticado suprimiu o "EMAIL" "contato@empresa-alfa.example" com motivo "OPPOSITION"
    Quando o verificador de supressão filtra os e-mails "contato@empresa-alfa.example", "rh@empresa-alfa.example" e "ti@empresa-alfa.example"
    Então o verificador devolve exatamente o e-mail "contato@empresa-alfa.example"
    E o verificador fez 1 consulta ao banco

  @R26 @seguranca
  Cenário: verificador de supressão falha fechado
    Dado o banco de dados está inacessível
    Quando o verificador de supressão é consultado com o "EMAIL" "contato@empresa-alfa.example"
    Então o verificador levanta erro
    E o verificador não responde "não suprimido"

  @R26 @privacidade
  Cenário: contato suprimido não volta a ser gravado pelo repositório
    Dado o cliente autenticado suprimiu o "EMAIL" "contato@empresa-alfa.example" com motivo "OPPOSITION"
    Quando o repositório de contatos recebe o contato de site "contato@empresa-alfa.example" para o domínio "empresa-alfa.example"
    Então nenhum contato é gravado
    E o repositório não devolve identificador de contato

  # novo 2026-12-21 ADR-0005 (exemplo da T2 acrescentado)
  @R26 @privacidade @pendente
  Esquema do Cenário: etapas do pipeline consultam a supressão antes de agir
    Dado o cliente autenticado suprimiu o "EMAIL" "contato@empresa-alfa.example" com motivo "OPPOSITION"
    Quando <etapa> encontra "contato@empresa-alfa.example"
    Então <efeito>

    Exemplos:
      | etapa                                   | efeito                                                |
      | a importação de empresas (T1)           | o contato não é gravado e o log da importação conta 1 contato suprimido |
      | a gravação dos contatos do cadastro da Receita (T2) | o contato não é gravado                   |
      | o crawl do domínio (T4)                 | o contato não é gravado e o contador "contacts.suppressed" do job sobe  |
      | a verificação paga de e-mail (T6)       | o verificador de e-mail não é chamado                 |
