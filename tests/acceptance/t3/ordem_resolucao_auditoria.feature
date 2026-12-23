# language: pt
# novo 2026-12-23 (plano da T3): cenários da auditoria de 2026-12-22 copiados da spec 03 §7.1, sem mudança de texto.
# Arquivo separado porque ordem_resolucao.feature já é contrato aprovado. AGUARDANDO APROVAÇÃO DO DONO.
@t3
Funcionalidade: Ordem de resolução do domínio na passada gratuita (rodada da auditoria de 2026-12-22)
  Para gastar com busca só no resíduo
  Como operador do lote
  Quero que a etapa DOMAIN_FREE aproveite o e-mail da lista, retome de onde parou e não trave em falha temporária

  Contexto:
    Dado a empresa "Empresa Exemplo Ltda" com CNPJ "11.222.333/0001-81" ativa no cadastro, em "Niterói"/"RJ"
    E os sufixos de heurística de teste ".example" e ".test"

  # novo 2026-12-22 (auditoria, D3-4; ADR-0008)
  @R2 @privacidade
  Cenário: domínio do e-mail da lista do RadarLead gravado em contatos é candidato sem depender do cadastro
    Dado a empresa tem o contato de e-mail "contato@exemplo-lista.example" de origem REGISTRY
    E não existe registro do cadastro da Receita para a empresa
    E o site "exemplo-lista.example" serve a fixture "so_nome"
    Quando a etapa DOMAIN_FREE roda para a empresa
    Então o vínculo com "exemplo-lista.example" fica CONFIRMED com origem REGISTRY_EMAIL e tipo EMAIL
    E a empresa fica com estado de domínio CONFIRMED
    E o valor "contato@exemplo-lista.example" não aparece no log
    E nenhuma chamada paga foi registrada

  # novo 2026-12-22 (auditoria, D3-4)
  @R2 @R3
  Cenário: e-mail da lista em provedor gratuito não vira candidato
    Dado a empresa tem o contato de e-mail "empresaexemplo@correio-gratis.example" de origem REGISTRY
    E "correio-gratis.example" está na lista de provedores gratuitos de e-mail
    E nenhum candidato de heurística resolve no DNS
    Quando a etapa DOMAIN_FREE roda para a empresa
    Então nenhum vínculo é criado com "correio-gratis.example"
    E nenhuma página de "correio-gratis.example" foi buscada

  # novo 2026-12-22 (auditoria, D3-2)
  @R7 @R29
  Esquema do Cenário: site informado com falha temporária pede nova tentativa e, na última, segue como ilegível
    Dado a empresa foi importada com o site "https://empresa-exemplo.example"
    E o site "empresa-exemplo.example" responde com erro de rede em https e em http
    E nenhum candidato de heurística resolve no DNS
    Quando a etapa DOMAIN_FREE roda para a empresa na tentativa <tentativa>
    Então <resultado>
    E o vínculo com "empresa-exemplo.example" fica CANDIDATE

    Exemplos:
      | tentativa | resultado                                              |
      | 1         | a etapa termina com erro retentável "DOMAIN_TRANSIENT" |
      | 2         | a etapa termina com erro retentável "DOMAIN_TRANSIENT" |
      | 3         | a empresa fica com estado de domínio FREE_EXHAUSTED    |

  # novo 2026-12-22 (auditoria, D3-2)
  @R12
  Cenário: site informado que só responde em http é lido na segunda tentativa
    Dado a empresa foi importada com o site "https://empresa-exemplo.example"
    E o site "empresa-exemplo.example" responde com erro de rede só em https
    E o site "empresa-exemplo.example" serve a fixture "com_cnpj_exato" em http
    Quando a etapa DOMAIN_FREE roda para a empresa
    Então o vínculo com "empresa-exemplo.example" fica CONFIRMED com origem INFORMED e decidido por RULE

  # novo 2026-12-22 (auditoria, D3-6)
  @R1
  Cenário: site novo importado depois da decisão fura a validade
    Dado a empresa tem estado de domínio FREE_EXHAUSTED decidido há 10 dias
    E DOMAIN_TTL_DAYS vale 90
    E a empresa foi importada com o site "https://empresa-exemplo.example"
    E o site "empresa-exemplo.example" serve a fixture "com_cnpj_exato"
    Quando a etapa DOMAIN_FREE roda para a empresa
    Então o vínculo com "empresa-exemplo.example" fica CONFIRMED com origem INFORMED e decidido por RULE
    E a empresa fica com estado de domínio CONFIRMED

  # novo 2026-12-22 (auditoria, D3-5)
  @R2 @R56
  Cenário: nova tentativa não reavalia vínculo já decidido com a regra atual
    Dado a empresa foi importada com o site "https://empresa-exemplo.example"
    E o site "empresa-exemplo.example" serve a fixture "estacionado"
    E nenhum candidato de heurística resolve no DNS
    E DOMAIN_TTL_DAYS vale 90
    Quando a etapa DOMAIN_FREE roda para a empresa
    E o estado de domínio da empresa volta a PENDING
    E a etapa DOMAIN_FREE roda para a empresa na tentativa 2
    Então o vínculo com "empresa-exemplo.example" fica REJECTED
    E a home de "empresa-exemplo.example" foi buscada exatamente 1 vez

  # novo 2026-12-22 (auditoria, D3-5)
  @R56
  Esquema do Cenário: orçamento de tempo estourado pede nova tentativa e, na última, encerra com o que tem
    Dado MAX_HEURISTIC_CANDIDATES vale 6
    E todos os candidatos de heurística resolvem no DNS e servem a fixture "estacionado"
    E cada candidato avaliado consome 100 segundos do relógio falso
    Quando a etapa DOMAIN_FREE roda para a empresa na tentativa <tentativa>
    Então <resultado>
    E exatamente 2 vínculos da empresa ficam REJECTED

    Exemplos:
      | tentativa | resultado                                                |
      | 1         | a etapa termina com erro retentável "DOMAIN_TIME_BUDGET" |
      | 3         | a empresa fica com estado de domínio FREE_EXHAUSTED      |
