# language: pt
@t5
Funcionalidade: Score heurístico de contato na exportação
  Para ordenar contatos por qualidade sem fingir certeza
  Como quem recebe o CSV exportado
  Quero um score de 0 a 100 explicável por quatro parcelas, que nunca premie contato sem origem ou bloqueado

  Contexto:
    Dado a função de score na versão "score-v1"

  @R12
  Cenário: contato com tudo a favor soma 100
    Dado um contato EMAIL de origem SITE com evidência
    E identidade CNPJ_EXACT
    E publicado no domínio confirmado da empresa
    E verificação DELIVERABLE dentro da validade
    E departamento SALES com confiança 0.95
    Quando o score é calculado
    Então o total é 100
    E as parcelas são identidade 30, publicação 30, entregabilidade 25 e departamento 15
    E a versão do score é "score-v1"

  @R13
  Esquema do Cenário: parcela de identidade (até 30)
    Dado um contato EMAIL de origem <origem> com evidência
    E identidade <identidade>
    Quando o score é calculado
    Então a parcela de identidade é <pontos>

    Exemplos:
      | origem | identidade       | pontos |
      | SITE   | CNPJ_EXACT       | 30     |
      | SITE   | HUMAN_REVIEW     | 30     |
      | SITE   | CNPJ_ROOT        | 25     |
      | SITE   | TWO_SIGNALS      | 20     |
      | SITE   | LLM_CORROBORATED | 15     |
      | SITE   | NONE             | 0      |
      | IMPORT | IMPORTED         | 30     |

  # novo 2026-12-21 ADR-0005
  @R14
  Esquema do Cenário: parcela de publicação pontua pela origem do contato (até 30)
    Dado um contato <tipo> de origem <origem> <evidencia>
    E <publicacao>
    Quando o score é calculado
    Então a parcela de publicação é <pontos>

    Exemplos:
      | tipo  | origem   | evidencia     | publicacao                                   | pontos |
      | EMAIL | SITE     | com evidência | publicado no domínio confirmado da empresa   | 30     |
      | EMAIL | SITE     | com evidência | publicado com endereço de outro domínio      | 20     |
      | PHONE | SITE     | com evidência | publicado no domínio confirmado da empresa   | 30     |
      | EMAIL | IMPORT   | sem evidência | sem publicação em site                       | 20     |
      | PHONE | IMPORT   | sem evidência | sem publicação em site                       | 20     |
      | EMAIL | REGISTRY | sem evidência | sem publicação em site                       | 15     |
      | PHONE | REGISTRY | sem evidência | sem publicação em site                       | 15     |

  # novo 2026-12-21 ADR-0005
  @R14
  Esquema do Cenário: cara de pessoa física tira 10 pontos da parcela de publicação
    Dado um contato EMAIL de origem <origem> <evidencia>
    E <publicacao>
    E o contato tem cara de pessoa física
    Quando o score é calculado
    Então a parcela de publicação é <pontos>

    Exemplos:
      | origem   | evidencia     | publicacao                                   | pontos |
      | SITE     | com evidência | publicado no domínio confirmado da empresa   | 20     |
      | SITE     | com evidência | publicado com endereço de outro domínio      | 10     |
      | IMPORT   | sem evidência | sem publicação em site                       | 10     |
      | REGISTRY | sem evidência | sem publicação em site                       | 5      |

  @R15
  Esquema do Cenário: parcela de entregabilidade (até 25)
    Dado um contato <tipo> de origem SITE com evidência
    E verificação <verificacao>
    Quando o score é calculado
    Então a parcela de entregabilidade é <pontos>

    Exemplos:
      | tipo  | verificacao                         | pontos |
      | EMAIL | DELIVERABLE dentro da validade      | 25     |
      | EMAIL | DELIVERABLE vencida                 | 0      |
      | EMAIL | CATCH_ALL dentro da validade        | 10     |
      | EMAIL | UNKNOWN dentro da validade          | 5      |
      | EMAIL | TEMPORARY_ERROR dentro da validade  | 0      |
      | EMAIL | NOT_CHECKED                         | 0      |
      | EMAIL | ausente                             | 0      |
      | EMAIL | UNDELIVERABLE dentro da validade    | 0      |
      | EMAIL | SYNTAX_INVALID dentro da validade   | 0      |
      | EMAIL | DOMAIN_INVALID dentro da validade   | 0      |
      | PHONE | FORMAT_VALID dentro da validade     | 15     |
      | PHONE | UNKNOWN dentro da validade          | 5      |
      | PHONE | INVALID dentro da validade          | 0      |
      | PHONE | ausente                             | 0      |

  @R15
  Cenário: catch-all e unknown nunca valem o mesmo que entregável
    Dado dois contatos idênticos, um com verificação DELIVERABLE e outro com CATCH_ALL
    Quando o score é calculado para os dois
    Então o total do contato CATCH_ALL é menor que o do DELIVERABLE

  @R15
  Cenário: telefone com formato válido nunca chega a 100
    Dado um contato PHONE de origem SITE com evidência
    E identidade CNPJ_EXACT
    E publicado no domínio confirmado da empresa
    E verificação FORMAT_VALID dentro da validade
    E departamento SALES com confiança 0.80
    Quando o score é calculado
    Então o total é 90

  @R16
  Esquema do Cenário: parcela de departamento evidenciado (até 15)
    Dado um contato EMAIL de origem SITE com evidência
    E departamento <departamento> com confiança <confianca>
    Quando o score é calculado
    Então a parcela de departamento é <pontos>

    Exemplos:
      | departamento     | confianca | pontos |
      | SALES            | 0.95      | 15     |
      | HUMAN_RESOURCES  | 0.70      | 15     |
      | FINANCE          | 0.69      | 8      |
      | CUSTOMER_SERVICE | 0.50      | 8      |
      | GENERAL          | 0.95      | 8      |
      | GENERAL          | 0.50      | 8      |
      | UNKNOWN          | 0.0       | 0      |

  @R17 @privacidade
  Cenário: contato suprimido nunca pontua
    Dado um contato EMAIL de origem SITE com evidência
    E identidade CNPJ_EXACT
    E publicado no domínio confirmado da empresa
    E verificação DELIVERABLE dentro da validade
    E departamento SALES com confiança 0.95
    Mas o contato está suprimido
    Quando o score é calculado
    Então o total é 0
    E todas as parcelas são 0
    E o motivo do zero é SUPPRESSED

  # novo 2026-12-21 ADR-0005
  @R17 @privacidade
  Esquema do Cenário: contato suprimido nunca pontua, qualquer que seja a origem ou a marca
    Dado um contato <tipo> de origem <origem> <evidencia>
    E identidade <identidade>
    E verificação <verificacao> dentro da validade
    E <marca>
    Mas o contato está suprimido
    Quando o score é calculado
    Então o total é 0
    E todas as parcelas são 0
    E o motivo do zero é SUPPRESSED

    Exemplos:
      | tipo  | origem   | evidencia     | identidade | verificacao  | marca                                   |
      | EMAIL | REGISTRY | sem evidência | IMPORTED   | DELIVERABLE  | o contato não tem cara de pessoa física |
      | PHONE | REGISTRY | sem evidência | IMPORTED   | FORMAT_VALID | o contato não tem cara de pessoa física |
      | EMAIL | IMPORT   | sem evidência | IMPORTED   | DELIVERABLE  | o contato tem cara de pessoa física     |
      | EMAIL | SITE     | com evidência | CNPJ_EXACT | DELIVERABLE  | o contato tem cara de pessoa física     |

  @R18
  Esquema do Cenário: contato sem origem nunca pontua
    Dado um contato EMAIL <situacao>
    E identidade CNPJ_EXACT
    E verificação DELIVERABLE dentro da validade
    E departamento SALES com confiança 0.95
    Quando o score é calculado
    Então o total é 0
    E todas as parcelas são 0
    E o motivo do zero é NO_ORIGIN

    Exemplos:
      | situacao                      |
      | sem origem                    |
      | de origem SITE sem evidência  |

  # novo 2026-12-21 ADR-0005
  @R13 @R14 @R18
  Cenário: contato do cadastro da Receita pontua sem evidência de site
    Dado um contato EMAIL de origem REGISTRY sem evidência
    E identidade IMPORTED
    E verificação DELIVERABLE dentro da validade
    E departamento FINANCE com confiança 0.95
    Quando o score é calculado
    Então o total é 85
    E as parcelas são identidade 30, publicação 15, entregabilidade 25 e departamento 15

  @R17 @R18
  Cenário: suprimido prevalece sobre os demais motivos
    Dado um contato EMAIL sem origem
    Mas o contato está suprimido
    Quando o score é calculado
    Então o total é 0
    E o motivo do zero é SUPPRESSED

  @R19
  Esquema do Cenário: resultado técnico inválido limita o total a 25
    Dado um contato <tipo> de origem SITE com evidência
    E identidade CNPJ_EXACT
    E publicado no domínio confirmado da empresa
    E verificação <verificacao> dentro da validade
    E departamento SALES com confiança 0.95
    Quando o score é calculado
    Então o total é 25
    E o teto aplicado é INVALID_CHECK

    Exemplos:
      | tipo  | verificacao    |
      | EMAIL | UNDELIVERABLE  |
      | EMAIL | SYNTAX_INVALID |
      | EMAIL | DOMAIN_INVALID |
      | PHONE | INVALID        |

  # novo 2026-12-21 ADR-0005 (totais de IMPORT recalculados; linhas REGISTRY acrescentadas)
  @R12
  Esquema do Cenário: combinações comuns
    Dado um contato <tipo> de origem <origem> <evidencia>
    E identidade <identidade>
    E <publicacao>
    E verificação <verificacao>
    E departamento <departamento> com confiança <confianca>
    Quando o score é calculado
    Então o total é <total>

    Exemplos:
      | tipo  | origem | evidencia     | identidade       | publicacao                                 | verificacao                    | departamento | confianca | total |
      | EMAIL | SITE   | com evidência | CNPJ_EXACT       | publicado no domínio confirmado da empresa | CATCH_ALL dentro da validade   | SALES        | 0.95      | 85    |
      | EMAIL | SITE   | com evidência | TWO_SIGNALS      | publicado no domínio confirmado da empresa | NOT_CHECKED                    | GENERAL      | 0.95      | 58    |
      | EMAIL | SITE   | com evidência | CNPJ_ROOT        | publicado com endereço de outro domínio    | UNKNOWN dentro da validade     | UNKNOWN      | 0.0       | 50    |
      | EMAIL | IMPORT | sem evidência | IMPORTED         | sem publicação em site                     | DELIVERABLE dentro da validade | SALES        | 0.95      | 90    |
      | EMAIL | IMPORT | sem evidência | IMPORTED         | sem publicação em site                     | ausente                        | UNKNOWN      | 0.0       | 50    |
      | PHONE | SITE   | com evidência | LLM_CORROBORATED | publicado no domínio confirmado da empresa | FORMAT_VALID dentro da validade | UNKNOWN     | 0.0       | 60    |
      | PHONE | IMPORT | sem evidência | IMPORTED         | sem publicação em site                     | FORMAT_VALID dentro da validade | FINANCE     | 0.70      | 80    |
      | EMAIL | REGISTRY | sem evidência | IMPORTED       | sem publicação em site                     | DELIVERABLE dentro da validade | FINANCE      | 0.95      | 85    |
      | EMAIL | REGISTRY | sem evidência | IMPORTED       | sem publicação em site                     | ausente                        | UNKNOWN      | 0.0       | 45    |
      | PHONE | REGISTRY | sem evidência | IMPORTED       | sem publicação em site                     | FORMAT_VALID dentro da validade | UNKNOWN     | 0.0       | 60    |

  @R20
  Cenário: a função é pura
    Dado um contato EMAIL de origem SITE com evidência
    E verificação DELIVERABLE dentro da validade
    Quando o score é calculado 2 vezes com a mesma entrada
    Então os dois resultados são iguais
    E nenhuma consulta ao banco foi feita
    E nenhuma chamada de provedor foi feita
    E o relógio do sistema não foi lido

  @R20
  Cenário: o total é sempre um inteiro entre 0 e 100 igual à soma das parcelas
    Quando o score é calculado para todas as combinações válidas de entrada
    Então todo total é um inteiro entre 0 e 100
    E todo total sem motivo de zero e sem teto é a soma das quatro parcelas

  @R21 @privacidade
  Cenário: o resultado do score não carrega o valor do contato
    Dado um contato EMAIL de origem SITE com evidência
    Quando o score é calculado
    Então o resultado contém apenas total, parcelas, motivo do zero, teto e versão
