# language: pt
@t6
Funcionalidade: Validação gratuita de e-mail
  Para não pagar verificação de endereços que nunca poderiam receber
  Como operador do lote
  Quero sintaxe, domínio e MX verificados sem custo, uma vez por valor e uma vez por domínio

  Contexto:
    Dado a empresa "Exemplo Ltda" ativa no cadastro
    E um job gratuito em execução para a empresa

  @R7
  Esquema do Cenário: sintaxe inválida encerra a validação do valor
    Dado o contato de e-mail "<valor>" da empresa
    Quando a etapa VALIDATE_FREE roda para a empresa
    Então a verificação do e-mail "<valor>" fica SYNTAX_INVALID
    E nenhuma consulta DNS foi feita
    E nenhuma chamada paga foi registrada

    Exemplos:
      | valor                    |
      | sem-arroba               |
      | contato@exemplo          |
      | contato@exemplo..example |
      | a b@exemplo.example      |

  @R8
  Esquema do Cenário: domínio que não pode receber e-mail fica DOMAIN_INVALID
    Dado o contato de e-mail "contato@<dominio>" da empresa
    E que o MX de "<dominio>" resolve como <mx>
    Quando a etapa VALIDATE_FREE roda para a empresa
    Então a verificação do e-mail "contato@<dominio>" fica DOMAIN_INVALID
    E o motivo registrado é "<motivo>"
    E nenhuma chamada paga foi registrada

    Exemplos:
      | dominio           | mx      | motivo  |
      | nullmx.example    | NULL_MX | null_mx |
      | vazio.example     | NO_MX   | no_mx   |
      | naoexiste.example | NO_MX   | no_mx   |

  @R8
  Cenário: domínio internacionalizado é consultado na forma ASCII
    Dado o contato de e-mail "contato@exãmplo.example" da empresa
    E que o MX de "xn--exmplo-4ta.example" resolve como HAS_MX
    Quando a etapa VALIDATE_FREE roda para a empresa
    Então a verificação do e-mail "contato@exãmplo.example" fica NOT_CHECKED
    E o MX foi consultado para "xn--exmplo-4ta.example"

  @R9
  Esquema do Cenário: MX válido não comprova a caixa
    Dado o contato de e-mail "contato@exemplo.example" da empresa
    E que o MX de "exemplo.example" resolve como <mx>
    Quando a etapa VALIDATE_FREE roda para a empresa
    Então a verificação do e-mail "contato@exemplo.example" fica NOT_CHECKED
    E a verificação registra que a fase gratuita foi aprovada
    E a verificação não fica DELIVERABLE
    E a verificação expira em EMAIL_CHECK_TTL_DAYS dias

    Exemplos:
      | mx          |
      | HAS_MX      |
      | IMPLICIT_MX |

  @R9
  Cenário: erro temporário de DNS não condena o endereço e pede nova tentativa
    Dado o contato de e-mail "contato@instavel.example" da empresa
    E que o MX de "instavel.example" resolve como TEMPORARY_ERROR
    Quando a etapa VALIDATE_FREE roda para a empresa
    Então a verificação do e-mail "contato@instavel.example" fica TEMPORARY_ERROR
    E a verificação já nasce expirada
    E a etapa pede nova tentativa com o código "DNS_TEMPORARY_ERROR"

  @R9
  Cenário: erro temporário em um domínio não impede a validação dos demais valores
    Dado o contato de e-mail "contato@instavel.example" da empresa
    E o contato de e-mail "vendas@exemplo.example" da empresa
    E que o MX de "instavel.example" resolve como TEMPORARY_ERROR
    E que o MX de "exemplo.example" resolve como HAS_MX
    Quando a etapa VALIDATE_FREE roda para a empresa
    Então a verificação do e-mail "vendas@exemplo.example" fica NOT_CHECKED
    E a etapa pede nova tentativa com o código "DNS_TEMPORARY_ERROR"

  @R10
  Cenário: o MX é consultado uma vez por domínio
    Dado os contatos de e-mail "contato@exemplo.example", "vendas@exemplo.example" e "rh@exemplo.example" da empresa
    E que o MX de "exemplo.example" resolve como HAS_MX
    Quando a etapa VALIDATE_FREE roda para a empresa
    Então o MX de "exemplo.example" foi consultado 1 vez
    E o domínio "exemplo.example" fica com estado de MX HAS_MX e data de verificação

  @R10
  Cenário: domínio verificado dentro da validade não é consultado de novo
    Dado o domínio "exemplo.example" com estado de MX HAS_MX verificado há 10 dias
    E o contato de e-mail "novo@exemplo.example" da empresa
    Quando a etapa VALIDATE_FREE roda para a empresa
    Então nenhuma consulta DNS foi feita
    E a verificação do e-mail "novo@exemplo.example" fica NOT_CHECKED

  @R10
  Cenário: domínio com verificação vencida é consultado de novo e esquece o catch-all
    Dado o domínio "exemplo.example" marcado como catch-all, com estado de MX HAS_MX verificado há 91 dias
    E o contato de e-mail "novo@exemplo.example" da empresa
    E que o MX de "exemplo.example" resolve como HAS_MX
    Quando a etapa VALIDATE_FREE roda para a empresa
    Então o MX de "exemplo.example" foi consultado 1 vez
    E o domínio "exemplo.example" deixa de estar marcado como catch-all

  @R11
  Cenário: o mesmo valor em várias empresas é verificado uma vez
    Dado a empresa "Filial Dois Ltda" ativa no cadastro, com o contato de e-mail "contato@exemplo.example"
    E o contato de e-mail "contato@exemplo.example" da empresa
    E que o MX de "exemplo.example" resolve como HAS_MX
    E a etapa VALIDATE_FREE já rodou para a empresa "Filial Dois Ltda"
    Quando a etapa VALIDATE_FREE roda para a empresa
    Então existe uma única verificação para o e-mail "contato@exemplo.example"
    E a etapa termina como SKIPPED

  @R11
  Cenário: resultado pago dentro da validade não é rebaixado pela fase gratuita
    Dado o contato de e-mail "contato@exemplo.example" da empresa
    E a verificação DELIVERABLE do e-mail "contato@exemplo.example" feita há 30 dias
    Quando a etapa VALIDATE_FREE roda para a empresa
    Então a verificação do e-mail "contato@exemplo.example" continua DELIVERABLE
    E a etapa termina como SKIPPED

  @R11
  Cenário: verificação vencida é refeita
    Dado o contato de e-mail "contato@exemplo.example" da empresa
    E a verificação DELIVERABLE do e-mail "contato@exemplo.example" feita há 91 dias
    E que o MX de "exemplo.example" resolve como HAS_MX
    Quando a etapa VALIDATE_FREE roda para a empresa
    Então a verificação do e-mail "contato@exemplo.example" fica NOT_CHECKED
    E a etapa termina como DONE

  @R11
  Cenário: contato herdado de domínio confirmado também é validado
    Dado o domínio "exemplo.example" com vínculo CONFIRMED à empresa
    E o contato de e-mail "sac@exemplo.example" publicado no domínio "exemplo.example"
    E que o MX de "exemplo.example" resolve como HAS_MX
    Quando a etapa VALIDATE_FREE roda para a empresa
    Então a verificação do e-mail "sac@exemplo.example" fica NOT_CHECKED

  # novo 2026-12-21 ADR-0005
  @R11
  Cenário: contato do cadastro da Receita é validado como os demais
    Dado o contato de e-mail "cadastro@exemplo.example" da empresa vindo do cadastro da Receita
    E que o MX de "exemplo.example" resolve como HAS_MX
    Quando a etapa VALIDATE_FREE roda para a empresa
    Então a verificação do e-mail "cadastro@exemplo.example" fica NOT_CHECKED
    E a verificação registra que a fase gratuita foi aprovada
    E a etapa termina como DONE

  # novo 2026-12-21 ADR-0005
  @R11
  Cenário: o mesmo valor vindo da Receita e do site é verificado uma vez
    Dado o domínio "exemplo.example" com vínculo CONFIRMED à empresa
    E o contato de e-mail "contato@exemplo.example" da empresa vindo do cadastro da Receita
    E o contato de e-mail "contato@exemplo.example" publicado no domínio "exemplo.example"
    E que o MX de "exemplo.example" resolve como HAS_MX
    Quando a etapa VALIDATE_FREE roda para a empresa
    Então existe uma única verificação para o e-mail "contato@exemplo.example"
    E o MX de "exemplo.example" foi consultado 1 vez

  # novo 2026-12-21 ADR-0005
  @R11
  Esquema do Cenário: marcação do contato de site não muda a validação
    Dado o domínio "exemplo.example" com vínculo CONFIRMED à empresa
    E o contato de e-mail "joao.silva@exemplo.example" publicado no domínio "exemplo.example" <marcacao>
    E que o MX de "exemplo.example" resolve como HAS_MX
    Quando a etapa VALIDATE_FREE roda para a empresa
    Então a verificação do e-mail "joao.silva@exemplo.example" fica NOT_CHECKED
    E a verificação registra que a fase gratuita foi aprovada

    Exemplos:
      | marcacao                   |
      | com cara de pessoa física  |
      | desofuscado                |

  @R12 @privacidade
  Cenário: valor suprimido não é verificado
    Dado o contato de e-mail "bloqueado@exemplo.example" da empresa
    E o e-mail "bloqueado@exemplo.example" na lista de supressão
    Quando a etapa VALIDATE_FREE roda para a empresa
    Então não existe verificação para o e-mail "bloqueado@exemplo.example"
    E nenhuma consulta DNS foi feita
    E o contador "email.suppressed_skipped" do resultado vale 1

  # novo 2026-12-21 ADR-0005
  @R12 @privacidade
  Cenário: valor suprimido do cadastro da Receita não é verificado
    Dado o contato de e-mail "bloqueado@exemplo.example" da empresa vindo do cadastro da Receita
    E o e-mail "bloqueado@exemplo.example" na lista de supressão
    Quando a etapa VALIDATE_FREE roda para a empresa
    Então não existe verificação para o e-mail "bloqueado@exemplo.example"
    E nenhuma consulta DNS foi feita
    E o contador "email.suppressed_skipped" do resultado vale 1

  @R23 @privacidade
  Cenário: o endereço não aparece nos logs
    Dado o contato de e-mail "contato@exemplo.example" da empresa
    E que o MX de "exemplo.example" resolve como HAS_MX
    Quando a etapa VALIDATE_FREE roda para a empresa
    Então o texto "contato@exemplo.example" não aparece no log
