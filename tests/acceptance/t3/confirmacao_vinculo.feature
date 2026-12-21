# language: pt
@t3
Funcionalidade: Confirmação do vínculo entre empresa e domínio
  Para não atribuir contatos à empresa errada
  Como operador do lote
  Quero que um domínio só seja confirmado com evidência independente da origem

  Contexto:
    Dado a empresa "Empresa Exemplo Ltda" com CNPJ "11.222.333/0001-81" ativa no cadastro, em "Niterói"/"RJ"

  @R19 @R20 @R21 @R22 @R23 @R24
  Esquema do Cenário: tabela de decisão do vínculo
    Dado o candidato "candidato.example" de origem <origem>
    E o site "candidato.example" serve a fixture "<fixture>"
    Quando o candidato é avaliado na etapa <etapa>
    Então o vínculo com "candidato.example" fica <decisao>
    E o vínculo está marcado como herdado: <herdado>

    Exemplos:
      | origem         | fixture             | etapa       | decisao         | herdado |
      | INFORMED       | com_cnpj_exato      | DOMAIN_FREE | CONFIRMED       | não     |
      | HEURISTIC      | com_cnpj_exato      | DOMAIN_FREE | CONFIRMED       | não     |
      | SEARCH         | com_cnpj_exato      | DOMAIN_PAID | CONFIRMED       | não     |
      | INFORMED       | com_cnpj_mesma_raiz | DOMAIN_FREE | CONFIRMED       | sim     |
      | SEARCH         | com_cnpj_mesma_raiz | DOMAIN_PAID | CONFIRMED       | sim     |
      | INFORMED       | so_nome             | DOMAIN_FREE | CONFIRMED       | não     |
      | IMPORT_EMAIL   | so_nome             | DOMAIN_FREE | CONFIRMED       | não     |
      | REGISTRY_EMAIL | so_nome             | DOMAIN_FREE | CONFIRMED       | não     |
      | HEURISTIC      | so_nome             | DOMAIN_FREE | REVIEW_REQUIRED | não     |
      | SEARCH         | so_nome             | DOMAIN_PAID | REVIEW_REQUIRED | não     |
      | INFORMED       | com_cnpj_outra_raiz | DOMAIN_FREE | REJECTED        | não     |
      | HEURISTIC      | com_cnpj_outra_raiz | DOMAIN_FREE | REJECTED        | não     |
      | INFORMED       | estacionado         | DOMAIN_FREE | REJECTED        | não     |
      | SEARCH         | estacionado         | DOMAIN_PAID | REJECTED        | não     |

  @R12 @R15
  Cenário: o CNPJ é encontrado na página de contato ligada pela home
    Dado o candidato "candidato.example" de origem HEURISTIC
    E o site "candidato.example" serve a fixture "cnpj_no_contato"
    Quando o candidato é avaliado na etapa DOMAIN_FREE
    Então o vínculo com "candidato.example" fica CONFIRMED
    E o vínculo tem evidência do tipo CNPJ_EXACT com URL de origem terminada em "/contato"
    E no máximo 4 páginas de "candidato.example" foram buscadas

  @R15
  Cenário: CNPJ alfanumérico é reconhecido na página
    Dado a empresa "Nova Exemplo Ltda" com CNPJ "12.ABC.345/0001-88" ativa no cadastro, em "Curitiba"/"PR"
    E o candidato "novaexemplo.example" de origem HEURISTIC para a empresa de CNPJ "12.ABC.345/0001-88"
    E o site "novaexemplo.example" serve a fixture "com_cnpj_alfanumerico"
    Quando o candidato é avaliado na etapa DOMAIN_FREE
    Então o vínculo com "novaexemplo.example" fica CONFIRMED

  @R25 @seguranca
  Esquema do Cenário: agregador nunca confirma, mesmo exibindo o CNPJ exato
    Dado o domínio "<dominio>" está na blocklist com categoria <categoria>
    E o candidato "<dominio>" de origem <origem>
    E o site "<dominio>" serve a fixture "agregador"
    Quando o candidato é avaliado na etapa <etapa>
    Então o vínculo com "<dominio>" não fica CONFIRMED
    E nenhuma página de "<dominio>" foi buscada

    Exemplos:
      | dominio                | categoria   | origem    | etapa       |
      | cnpj-agregador.example | AGGREGATOR  | SEARCH    | DOMAIN_PAID |
      | rede-social.example    | SOCIAL      | INFORMED  | DOMAIN_FREE |
      | marketplace.example    | MARKETPLACE | SEARCH    | DOMAIN_PAID |
      | guia-local.example     | DIRECTORY   | HEURISTIC | DOMAIN_FREE |

  @R25
  Cenário: site informado em blocklist fica registrado como rejeitado com o motivo
    Dado o domínio "rede-social.example" está na blocklist com categoria SOCIAL
    E a empresa foi importada com o site "https://rede-social.example/empresaexemplo"
    Quando a etapa DOMAIN_FREE roda para a empresa
    Então o vínculo com "rede-social.example" fica REJECTED
    E os motivos do vínculo incluem "BLOCKLISTED:SOCIAL"

  @R13 @R25 @seguranca
  Cenário: candidato que redireciona para domínio em blocklist é rejeitado
    Dado o domínio "rede-social.example" está na blocklist com categoria SOCIAL
    E o candidato "candidato.example" de origem HEURISTIC
    E o site "candidato.example" redireciona para "https://rede-social.example/empresaexemplo"
    Quando o candidato é avaliado na etapa DOMAIN_FREE
    Então o vínculo com "candidato.example" fica REJECTED
    E os motivos do vínculo incluem "REDIRECT_BLOCKLISTED"

  @R28 @seguranca
  Cenário: diretório desconhecido com CNPJs de muitas raízes não confirma
    Dado o candidato "diretorio-novo.example" de origem SEARCH
    E o site "diretorio-novo.example" serve a fixture "agregador"
    Quando o candidato é avaliado na etapa DOMAIN_PAID
    Então o vínculo com "diretorio-novo.example" fica REVIEW_REQUIRED
    E os motivos do vínculo incluem "MANY_CNPJ_ROOTS"

  @R26 @seguranca
  Cenário: domínio compartilhado com o CNPJ exato vai para revisão
    Dado o domínio "contabilidade.example" está marcado como compartilhado
    E o candidato "contabilidade.example" de origem REGISTRY_EMAIL
    E o site "contabilidade.example" serve a fixture "com_cnpj_exato"
    Quando o candidato é avaliado na etapa DOMAIN_FREE
    Então o vínculo com "contabilidade.example" fica REVIEW_REQUIRED
    E os motivos do vínculo incluem "DOMAIN_SHARED"

  @R26
  Cenário: domínio do cadastro presente em muitas raízes é tratado como compartilhado
    Dado SHARED_DOMAIN_ROOT_THRESHOLD vale 5
    E o cadastro da Receita informa o domínio de e-mail "contabilidade.example" do tipo CORPORATE presente em 6 raízes
    E o site "contabilidade.example" serve a fixture "so_nome"
    Quando a etapa DOMAIN_FREE roda para a empresa
    Então o vínculo com "contabilidade.example" não fica CONFIRMED
    E o domínio "contabilidade.example" fica marcado como compartilhado

  @R27 @seguranca
  Cenário: domínio que passa do limite de raízes vira compartilhado e seus vínculos vão para revisão
    Dado SHARED_DOMAIN_ROOT_THRESHOLD vale 5
    E 5 empresas de raízes distintas têm vínculo CONFIRMED por RULE com "plataforma.example"
    E o candidato "plataforma.example" de origem INFORMED
    E o site "plataforma.example" serve a fixture "com_cnpj_exato"
    Quando o candidato é avaliado na etapa DOMAIN_FREE
    Então o domínio "plataforma.example" fica marcado como compartilhado
    E os 6 vínculos com "plataforma.example" ficam REVIEW_REQUIRED
    E as 6 empresas ficam com estado de domínio REVIEW_REQUIRED

  @R27
  Cenário: exatamente no limite o domínio ainda não é compartilhado
    Dado SHARED_DOMAIN_ROOT_THRESHOLD vale 5
    E 4 empresas de raízes distintas têm vínculo CONFIRMED por RULE com "grupo.example"
    E o candidato "grupo.example" de origem INFORMED
    E o site "grupo.example" serve a fixture "com_cnpj_exato"
    Quando o candidato é avaliado na etapa DOMAIN_FREE
    Então o vínculo com "grupo.example" fica CONFIRMED
    E o domínio "grupo.example" não fica marcado como compartilhado

  @R29
  Cenário: página que depende de JavaScript não confirma nem rejeita
    Dado o candidato "candidato.example" de origem INFORMED
    E o site "candidato.example" serve a fixture "precisa_js"
    Quando o candidato é avaliado na etapa DOMAIN_FREE
    Então o vínculo com "candidato.example" fica CANDIDATE
    E o vínculo com "candidato.example" não tem decisão registrada
    E o domínio "candidato.example" fica marcado como dependente de JavaScript
    E o contador "crawl.needs_js" do resultado da etapa vale 1

  @R18 @R30 @privacidade
  Cenário: a evidência guarda trecho mínimo, sem contato pessoal, e a decisão guarda a versão da regra
    Dado o candidato "candidato.example" de origem INFORMED
    E o site "candidato.example" serve a fixture "so_nome_com_contatos"
    Quando o candidato é avaliado na etapa DOMAIN_FREE
    Então o vínculo com "candidato.example" fica CONFIRMED
    E o vínculo registra a versão da regra vigente
    E nenhum trecho de evidência contém "@"
    E nenhum trecho de evidência contém "5555-0100"
    E nenhum trecho de evidência tem mais de 200 caracteres
    E o valor "5555-0100" não aparece no log

  # novo 2026-12-21
  @R55 @R30
  Esquema do Cenário: a regra só troca a confirmação do LLM quando traz evidência nova
    Dado o vínculo da empresa "Empresa Exemplo Ltda" com "candidato.example" foi CONFIRMED por LLM
    E o candidato "candidato.example" de origem HEURISTIC
    E o site "candidato.example" serve a fixture "<fixture>"
    Quando o candidato é avaliado na etapa DOMAIN_FREE
    Então o vínculo com "candidato.example" fica <decisao> e decidido por <decisor>

    Exemplos:
      | fixture             | decisao   | decisor |
      | so_nome             | CONFIRMED | LLM     |
      | estacionado         | CONFIRMED | LLM     |
      | com_cnpj_exato      | CONFIRMED | RULE    |
      | com_cnpj_outra_raiz | REJECTED  | RULE    |
