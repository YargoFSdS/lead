# language: pt
@t4 @lento
Funcionalidade: Etapa CONTACTS do pipeline
  Para que cada domínio seja lido uma vez e seus contatos sirvam a todas as empresas vinculadas
  Como operador do lote
  Quero que a etapa CONTACTS seja idempotente, respeite a supressão e nunca guarde HTML

  Contexto:
    Dado o CRAWLER_USER_AGENT "LeadIntelBot/0.1 (+https://operador.example/bot)"
    E a política de IP de teste que aceita as faixas de documentação
    E o DNS falso resolve "empresa.example" para "203.0.113.10"
    E o site "empresa.example" serve as páginas da fixture "site_normal"
    E o relógio falso marca "2026-12-21T12:00:00Z"
    E uma empresa ativa "matriz" com vínculo CONFIRMED ao domínio "empresa.example"

  @R30 @R33
  Cenário: primeira execução grava contatos do domínio com evidência
    Quando a etapa CONTACTS roda para a empresa "matriz"
    Então a etapa termina DONE
    E a próxima etapa proposta é VALIDATE_FREE
    E o domínio "empresa.example" tem crawled_at "2026-12-21T12:00:00Z"
    E existe o contato EMAIL "vendas@empresa.example" com origem SITE ligado ao domínio "empresa.example"
    E esse contato não tem company_id
    E esse contato tem evidência com source_url "https://empresa.example/contato" e captured_at "2026-12-21T12:00:00Z"
    E esse contato tem value_hash preenchido

  @R30
  Cenário: segunda empresa do mesmo domínio não dispara novo crawl
    Dado uma empresa ativa "filial" com vínculo CONFIRMED ao domínio "empresa.example"
    E a etapa CONTACTS já rodou para a empresa "matriz"
    Quando a etapa CONTACTS roda para a empresa "filial"
    Então a etapa termina SKIPPED pelo motivo DOMAIN_FRESH
    E nenhuma requisição HTTP foi feita nesta execução
    E a quantidade de contatos do domínio "empresa.example" não mudou

  @R30
  Cenário: crawl dentro de DOMAIN_TTL_DAYS é pulado
    Dado DOMAIN_TTL_DAYS é 90
    E a etapa CONTACTS já rodou para a empresa "matriz"
    E o relógio falso avançou 89 dias
    Quando a etapa CONTACTS roda para a empresa "matriz"
    Então a etapa termina SKIPPED pelo motivo DOMAIN_FRESH
    E nenhuma requisição HTTP foi feita nesta execução

  @R30 @R33
  Cenário: crawl vencido é refeito sem duplicar contatos
    Dado DOMAIN_TTL_DAYS é 90
    E a etapa CONTACTS já rodou para a empresa "matriz"
    E o relógio falso avançou 91 dias
    Quando a etapa CONTACTS roda para a empresa "matriz"
    Então a etapa termina DONE
    E o contato EMAIL "contato@empresa.example" do domínio "empresa.example" existe 1 vez
    E esse contato manteve first_seen_at "2026-12-21T12:00:00Z"
    E esse contato tem last_seen_at posterior a first_seen_at

  @R30
  Cenário: duas execuções simultâneas para o mesmo domínio fazem um crawl só
    Dado uma empresa ativa "filial" com vínculo CONFIRMED ao domínio "empresa.example"
    Quando a etapa CONTACTS roda ao mesmo tempo para as empresas "matriz" e "filial"
    Então exatamente 1 requisição HTTP foi feita para o caminho "/robots.txt"
    E uma etapa termina DONE e a outra termina SKIPPED

  @R30
  Cenário: falha temporária não marca o domínio como percorrido
    Dado "https://empresa.example/" e "http://empresa.example/" respondem status 503
    Quando a etapa CONTACTS roda para a empresa "matriz"
    Então a etapa falha de forma retentável com o código CRAWL_TEMPORARY_FAILURE
    E o domínio "empresa.example" continua sem crawled_at
    E nenhum contato foi gravado

  # novo 2026-12-22 (auditoria, D4-1): aguardando aprovação do dono
  @R34 @R30
  Cenário: falha temporária na última tentativa não interrompe a cadeia da empresa
    Dado "https://empresa.example/" e "http://empresa.example/" respondem status 503
    Quando a etapa CONTACTS roda para a empresa "matriz" na tentativa 3
    Então a etapa termina DONE
    E a próxima etapa proposta é VALIDATE_FREE
    E o domínio "empresa.example" continua sem crawled_at
    E nenhum contato foi gravado
    E o log registra o evento "crawl.gave_up"

  # novo 2026-12-22 (auditoria, D4-1): aguardando aprovação do dono
  @R34 @R10
  Cenário: domínio confirmado que não resolve no DNS desiste na última tentativa e a empresa segue
    Dado uma empresa ativa "so-email" com vínculo CONFIRMED ao domínio "semsite.example"
    E o DNS falso responde NXDOMAIN para "semsite.example"
    Quando a etapa CONTACTS roda para a empresa "so-email" na tentativa 3
    Então a etapa termina DONE
    E a próxima etapa proposta é VALIDATE_FREE
    E o domínio "semsite.example" continua sem crawled_at
    E nenhuma requisição HTTP foi feita
    E o log registra o evento "crawl.gave_up"

  # novo em 2026-12-21 (ADR-0003 D09): aguardando aprovação do dono
  @R30
  Cenário: crawl interrompido não deixa o domínio marcado
    Dado o crawl do domínio "empresa.example" é interrompido por cancelamento depois da home
    Quando a etapa CONTACTS roda para a empresa "matriz"
    Então o domínio "empresa.example" continua sem crawled_at
    E nenhum contato foi gravado
    Quando a etapa CONTACTS roda de novo para a empresa "matriz" sem interrupção
    Então a etapa termina DONE
    E o domínio "empresa.example" tem crawled_at preenchido

  # novo 2026-12-21
  @R34 @R30
  Cenário: etapa interrompida no segundo domínio mantém o primeiro e a nova tentativa continua de onde parou
    Dado o DNS falso resolve "outra.example" para "203.0.113.11"
    E o site "outra.example" serve as páginas da fixture "site_normal"
    E a empresa "matriz" tem também vínculo CONFIRMED ao domínio "outra.example"
    E o crawl do domínio "outra.example" é interrompido por cancelamento depois da home
    Quando a etapa CONTACTS roda para a empresa "matriz"
    Então o domínio "empresa.example" tem crawled_at preenchido
    E o domínio "outra.example" continua sem crawled_at
    E o log registra o evento "crawl.interrupted" com 1 de 2 domínios concluídos
    Quando a etapa CONTACTS roda de novo para a empresa "matriz" sem interrupção
    Então a etapa termina DONE
    E nenhuma requisição HTTP foi feita para "empresa.example" nesta execução
    E o domínio "outra.example" tem crawled_at preenchido

  @R34
  Esquema do Cenário: empresa sem domínio confirmado não gera crawl
    Dado uma empresa ativa "pendente" com vínculo <status> ao domínio "duvida.example"
    Quando a etapa CONTACTS roda para a empresa "pendente"
    Então a etapa termina SKIPPED pelo motivo NO_CONFIRMED_DOMAIN
    E a próxima etapa proposta é VALIDATE_FREE
    E nenhuma consulta DNS foi feita
    E nenhuma requisição HTTP foi feita

    Exemplos:
      | status          |
      | CANDIDATE       |
      | REVIEW_REQUIRED |
      | REJECTED        |

  @R34 @seguranca
  Cenário: domínio compartilhado não é percorrido
    Dado o domínio "empresa.example" está marcado como compartilhado
    Quando a etapa CONTACTS roda para a empresa "matriz"
    Então a etapa termina SKIPPED pelo motivo SHARED_DOMAIN
    E nenhuma requisição HTTP foi feita

  @R34
  Cenário: robots.txt que proíbe tudo conclui a etapa sem contatos e é contado
    Dado o robots.txt de "empresa.example" é a fixture "robots/bloqueia_tudo.txt"
    Quando a etapa CONTACTS roda para a empresa "matriz"
    Então a etapa termina DONE
    E o domínio "empresa.example" tem crawled_at preenchido
    E nenhum contato foi gravado
    E o contador do job crawl.robots_blocked vale 1

  @R18 @R35
  Cenário: domínio que depende de JavaScript é marcado e contado
    Dado a home de "empresa.example" é a fixture "site_spa/home.html"
    Quando a etapa CONTACTS roda para a empresa "matriz"
    Então a etapa termina DONE
    E o domínio "empresa.example" tem needs_js verdadeiro
    E o contador do job crawl.needs_js vale 1

  @R31 @privacidade
  Cenário: contato suprimido encontrado no site não é gravado
    Dado o EMAIL "vendas@empresa.example" está na lista de supressão
    E o PHONE "+552135550100" está na lista de supressão
    Quando a etapa CONTACTS roda para a empresa "matriz"
    Então a etapa termina DONE
    E não existe contato EMAIL "vendas@empresa.example"
    E não existe contato PHONE "+552135550100"
    E nenhuma evidência contém "vendas@empresa.example"
    E nenhuma evidência contém "3555-0100"
    E o contador do job contacts.suppressed vale 2
    E o log não contém "vendas@empresa.example"

  # novo 2026-12-21 ADR-0005
  @R24 @R32 @R33 @R35
  Cenário: e-mail com cara de pessoa física é classificado e gravado com a marca looks_personal
    Dado a página "/sobre-nos" de "empresa.example" é a fixture "privacidade/equipe.html"
    Quando a etapa CONTACTS roda para a empresa "matriz"
    Então a etapa termina DONE
    E existe o contato EMAIL "joao.silva@empresa.example" com origem SITE ligado ao domínio "empresa.example"
    E esse contato tem looks_personal verdadeiro
    E esse contato tem evidência com source_url "https://empresa.example/sobre-nos" e captured_at "2026-12-21T12:00:00Z"
    E existe o contato EMAIL "maria.souza@empresa.example" com origem SITE ligado ao domínio "empresa.example"
    E esse contato tem looks_personal verdadeiro
    E existe o contato EMAIL "contato@empresa.example" com origem SITE ligado ao domínio "empresa.example"
    E esse contato tem looks_personal falso
    E o classificador falso recebeu "joao.silva@empresa.example" com looks_personal verdadeiro
    E o contador do job contacts.personal vale 2
    E o log não contém "joao.silva@empresa.example"

  # novo 2026-12-21 ADR-0005
  @R24 @R31 @privacidade
  Cenário: e-mail com cara de pessoa física que está suprimido não é gravado
    Dado a página "/sobre-nos" de "empresa.example" é a fixture "privacidade/equipe.html"
    E o EMAIL "joao.silva@empresa.example" está na lista de supressão
    Quando a etapa CONTACTS roda para a empresa "matriz"
    Então a etapa termina DONE
    E não existe contato EMAIL "joao.silva@empresa.example"
    E nenhuma linha de nenhuma tabela contém "joao.silva"
    E o contador do job contacts.suppressed vale 1
    E o contador do job contacts.personal vale 1
    E o log não contém "joao.silva"

  # novo 2026-12-21 ADR-0005
  @R25 @R33 @R35
  Cenário: endereço desofuscado é gravado com a marca deobfuscated e sem nenhuma requisição extra
    Dado a página "/contato" de "empresa.example" é a fixture "ofuscacao/protecoes.html"
    Quando a etapa CONTACTS roda para a empresa "matriz"
    Então a etapa termina DONE
    E existe o contato EMAIL "vendas@empresa.example" com origem SITE ligado ao domínio "empresa.example"
    E esse contato tem deobfuscated verdadeiro
    E existe o contato EMAIL "contato@empresa.example" com origem SITE ligado ao domínio "empresa.example"
    E esse contato tem deobfuscated falso
    E o contador do job contacts.deobfuscated vale 2
    E nenhuma requisição HTTP foi para o caminho "/cdn-cgi/l/email-protection"

  @R28 @privacidade
  Cenário: o HTML nunca é armazenado
    Quando a etapa CONTACTS roda para a empresa "matriz"
    Então nenhuma linha de nenhuma tabela contém "SENTINELA-HTML-NAO-PERSISTIR"
    E nenhuma linha de nenhuma tabela contém "<html"
    E nenhuma linha de nenhuma tabela contém "<body"
    E todo excerpt de evidência tem no máximo 160 caracteres
    E o log não contém "SENTINELA-HTML-NAO-PERSISTIR"

  @R32
  Cenário: cada contato gravado leva departamento, confiança e regra do classificador
    Dado o classificador falso responde HUMAN_RESOURCES com confiança 0.95 e regra "fake/rh" para "rh@empresa.example"
    Quando a etapa CONTACTS roda para a empresa "matriz"
    Então o contato EMAIL "rh@empresa.example" tem departamento HUMAN_RESOURCES, confiança 0.95 e rule_id "fake/rh"
    E o classificador falso recebeu a categoria de página CAREERS para "rh@empresa.example"

  @R32 @R35
  Cenário: departamentos são contados no job, inclusive UNKNOWN
    Dado o classificador falso responde UNKNOWN para todo contato
    Quando a etapa CONTACTS roda para a empresa "matriz"
    Então o contador do job contacts.department.unknown é igual ao número de contatos gravados

  @R33
  Cenário: contato do site não duplica contato importado da empresa
    Dado a empresa "matriz" tem o contato importado EMAIL "contato@empresa.example"
    Quando a etapa CONTACTS roda para a empresa "matriz"
    Então existe 1 contato EMAIL "contato@empresa.example" com origem IMPORT ligado à empresa "matriz"
    E existe 1 contato EMAIL "contato@empresa.example" com origem SITE ligado ao domínio "empresa.example"

  @R33
  Cenário: reexecução após a validade não duplica contato nem evidência
    Dado a etapa CONTACTS já rodou para a empresa "matriz"
    E o relógio falso avançou 91 dias
    Quando a etapa CONTACTS roda para a empresa "matriz"
    Então a quantidade de contatos do domínio "empresa.example" não mudou
    E a quantidade de evidências do domínio "empresa.example" não mudou

  @R34 @custo
  Cenário: a etapa CONTACTS nunca gera custo
    Quando a etapa CONTACTS roda para a empresa "matriz"
    Então nenhuma linha foi criada em provider_usage
    E nenhuma chamada paga foi registrada
