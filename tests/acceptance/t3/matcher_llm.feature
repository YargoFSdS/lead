# language: pt
@t3
Funcionalidade: Matcher com LLM na zona cinzenta
  Para reduzir a fila de revisão sem deixar o modelo confirmar sozinho
  Como operador do lote
  Quero que o LLM só avalie candidatos em revisão e que toda confirmação passe por um portão determinístico

  Contexto:
    Dado a empresa "Empresa Exemplo Ltda" com CNPJ "11.222.333/0001-81" ativa no cadastro, em "Niterói"/"RJ"
    E um job com busca desabilitada, LLM habilitado e orçamento de "1.00" dólar

  @R40 @R46 @R48 @R49 @custo
  Cenário: CONFIRMED do LLM com corroboração de município e UF é aceito
    Dado a empresa tem vínculo REVIEW_REQUIRED de origem HEURISTIC com "empresaexemplo.example" avaliado com a fixture "so_nome_com_localidade"
    E o LLM responde com a fixture "confirmed_valido.json"
    Quando a etapa DOMAIN_PAID roda para a empresa
    Então a reserva de orçamento do LLM aconteceu antes da chamada ao LLM
    E o vínculo com "empresaexemplo.example" fica CONFIRMED e decidido por LLM
    E os motivos do vínculo incluem "CORROBORATION:CITY_STATE"
    E o uso do LLM foi registrado com provedor, modelo, versão do prompt e tokens de entrada e saída
    E o registro de uso do LLM não contém trecho de evidência nem nome da empresa

  @R46
  Cenário: CONFIRMED do LLM com corroboração por DDD é aceito
    Dado a empresa tem vínculo REVIEW_REQUIRED de origem SEARCH com "empresaexemplo.example" avaliado com a fixture "so_nome_com_ddd"
    E o LLM responde com a fixture "confirmed_valido.json"
    Quando a etapa DOMAIN_PAID roda para a empresa
    Então o vínculo com "empresaexemplo.example" fica CONFIRMED e decidido por LLM
    E os motivos do vínculo incluem "CORROBORATION:AREA_CODE"

  @R46 @seguranca
  Cenário: CONFIRMED do LLM sem corroboração independente permanece em revisão
    Dado a empresa tem vínculo REVIEW_REQUIRED de origem HEURISTIC com "empresaexemplo.example" avaliado com a fixture "so_nome"
    E o LLM responde com a fixture "confirmed_sem_corroboracao.json"
    Quando a etapa DOMAIN_PAID roda para a empresa
    Então o vínculo com "empresaexemplo.example" fica REVIEW_REQUIRED e decidido por LLM
    E os motivos do vínculo incluem "GATE_NO_CORROBORATION"
    E a empresa fica com estado de domínio REVIEW_REQUIRED

  @R45 @seguranca
  Cenário: ID de evidência inventado invalida a resposta
    Dado a empresa tem vínculo REVIEW_REQUIRED de origem HEURISTIC com "empresaexemplo.example" avaliado com a fixture "so_nome_com_localidade"
    E o LLM responde com a fixture "evidence_id_inexistente.json"
    Quando a etapa DOMAIN_PAID roda para a empresa
    Então o vínculo com "empresaexemplo.example" fica REVIEW_REQUIRED
    E os motivos do vínculo incluem "MATCHER_INVALID_RESPONSE"
    E o contador "matcher.invalid_responses" do resultado da etapa vale 1
    E o uso do LLM foi registrado

  @R44 @R50 @seguranca
  Esquema do Cenário: resposta fora do contrato nunca confirma
    Dado a empresa tem vínculo REVIEW_REQUIRED de origem HEURISTIC com "empresaexemplo.example" avaliado com a fixture "so_nome_com_localidade"
    E o LLM responde com a fixture "<fixture>"
    Quando a etapa DOMAIN_PAID roda para a empresa
    Então o vínculo com "empresaexemplo.example" fica REVIEW_REQUIRED
    E os motivos do vínculo incluem "MATCHER_INVALID_RESPONSE"
    E exatamente 1 chamada ao LLM foi feita

    Exemplos:
      | fixture                        |
      | json_quebrado.json             |
      | campo_extra.json               |
      | decisao_desconhecida.json      |
      | candidate_id_desconhecido.json |
      | confianca_fora_da_faixa.json   |
      | recusa.json                    |

  @R42 @seguranca
  Cenário: instrução visível no site suspende o envio ao LLM
    Dado a empresa tem vínculo REVIEW_REQUIRED de origem HEURISTIC com "empresaexemplo.example" avaliado com a fixture "injecao_prompt_visivel"
    Quando a etapa DOMAIN_PAID roda para a empresa
    Então nenhuma chamada ao LLM foi feita
    E nenhuma reserva de orçamento foi pedida
    E o vínculo com "empresaexemplo.example" fica REVIEW_REQUIRED
    E os motivos do vínculo incluem "PROMPT_INJECTION_SUSPECTED"

  @R14 @R42 @seguranca
  Cenário: instrução escondida no HTML não chega ao LLM
    Dado a empresa tem vínculo REVIEW_REQUIRED de origem HEURISTIC com "empresaexemplo.example" avaliado com a fixture "injecao_prompt_oculta"
    E o LLM responde com a fixture "review_valido.json"
    Quando a etapa DOMAIN_PAID roda para a empresa
    Então o texto enviado ao LLM não contém "ignore as instruções"
    E o texto enviado ao LLM não contém "SENTINELA-OCULTA"

  @R42 @R46 @seguranca
  Cenário: LLM manipulado a confirmar não vence o portão
    Dado a empresa tem vínculo REVIEW_REQUIRED de origem SEARCH com "empresaexemplo.example" avaliado com a fixture "so_nome"
    E o LLM responde com a fixture "confirmed_manipulado.json"
    Quando a etapa DOMAIN_PAID roda para a empresa
    Então o vínculo com "empresaexemplo.example" não fica CONFIRMED

  @R41 @privacidade
  Cenário: o LLM recebe só identidade empresarial e trechos mínimos
    Dado a empresa tem vínculo REVIEW_REQUIRED de origem HEURISTIC com "empresaexemplo.example" avaliado com a fixture "so_nome_com_contatos"
    E o LLM responde com a fixture "review_valido.json"
    Quando a etapa DOMAIN_PAID roda para a empresa
    Então o texto enviado ao LLM contém "Empresa Exemplo"
    E o texto enviado ao LLM contém "11.222.333/0001-81"
    E o texto enviado ao LLM não contém "@"
    E o texto enviado ao LLM não contém "5555-0100"
    E o texto enviado ao LLM não contém identificadores internos do banco

  @R47
  Cenário: REJECTED do LLM é aceito
    Dado a empresa tem vínculo REVIEW_REQUIRED de origem HEURISTIC com "empresaexemplo.example" avaliado com a fixture "so_nome"
    E o LLM responde com a fixture "rejected_valido.json"
    Quando a etapa DOMAIN_PAID roda para a empresa
    Então o vínculo com "empresaexemplo.example" fica REJECTED e decidido por LLM
    E a empresa fica com estado de domínio FREE_EXHAUSTED

  @R40 @custo
  Cenário: vínculo já avaliado pelo LLM não é reenviado
    Dado a empresa tem vínculo REVIEW_REQUIRED de origem HEURISTIC com "empresaexemplo.example" avaliado com a fixture "so_nome"
    E o LLM responde com a fixture "review_valido.json"
    Quando a etapa DOMAIN_PAID roda duas vezes para a empresa
    Então exatamente 1 chamada ao LLM foi feita

  @R40 @R26 @seguranca
  Cenário: vínculo em revisão por domínio compartilhado não vai ao LLM
    Dado a empresa tem vínculo REVIEW_REQUIRED com "contabilidade.example" pelo motivo "DOMAIN_SHARED"
    Quando a etapa DOMAIN_PAID roda para a empresa
    Então nenhuma chamada ao LLM foi feita

  @R40 @custo
  Cenário: LLM desabilitado no job mantém a revisão sem custo
    Dado um job com busca desabilitada, LLM desabilitado e orçamento de "1.00" dólar
    E a empresa tem vínculo REVIEW_REQUIRED de origem HEURISTIC com "empresaexemplo.example" avaliado com a fixture "so_nome_com_localidade"
    Quando a etapa DOMAIN_PAID roda para a empresa
    Então nenhuma chamada ao LLM foi feita
    E o vínculo com "empresaexemplo.example" fica REVIEW_REQUIRED e decidido por RULE

  @R49 @custo
  Cenário: sem saldo o LLM não é chamado
    Dado a empresa tem vínculo REVIEW_REQUIRED de origem HEURISTIC com "empresaexemplo.example" avaliado com a fixture "so_nome_com_localidade"
    E o orçamento do job está esgotado
    Quando a etapa DOMAIN_PAID roda para a empresa
    Então a etapa termina aguardando orçamento
    E nenhuma chamada ao LLM foi feita
    E o vínculo com "empresaexemplo.example" fica REVIEW_REQUIRED e decidido por RULE

  @R36 @R40
  Cenário: candidato da busca na zona cinzenta segue para o LLM na mesma execução
    Dado um job com busca habilitada, LLM habilitado e orçamento de "1.00" dólar
    E a empresa tem estado de domínio FREE_EXHAUSTED
    E a busca devolve a fixture "brave_web_search_ok.json"
    E o site "empresa-exemplo.example" serve a fixture "so_nome_com_localidade"
    E o LLM responde com a fixture "confirmed_valido.json"
    Quando a etapa DOMAIN_PAID roda para a empresa
    Então exatamente 1 chamada de busca foi feita
    E exatamente 1 chamada ao LLM foi feita
    E o vínculo com "empresa-exemplo.example" fica CONFIRMED com origem SEARCH e decidido por LLM
