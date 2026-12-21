# language: pt
@t3
Funcionalidade: Busca paga de domínio para o resíduo
  Para controlar o custo da única fonte paga de domínio
  Como operador do lote
  Quero uma busca por empresa, com orçamento reservado antes, sem guardar a resposta do provedor

  Contexto:
    Dado a empresa "Empresa Exemplo Ltda" com CNPJ "11.222.333/0001-81" ativa no cadastro, em "Niterói"/"RJ"
    E a empresa tem estado de domínio FREE_EXHAUSTED
    E um job com busca habilitada, LLM desabilitado e orçamento de "1.00" dólar

  @R32 @R34 @R36 @custo
  Cenário: busca encontra o site com CNPJ e confirma
    Dado a busca devolve a fixture "brave_web_search_ok.json"
    E o site "empresa-exemplo.example" serve a fixture "com_cnpj_exato"
    Quando a etapa DOMAIN_PAID roda para a empresa
    Então a reserva de orçamento do provedor de busca aconteceu antes da chamada de busca
    E exatamente 1 chamada de busca foi feita
    E o uso do provedor de busca foi registrado com 1 unidade
    E o vínculo com "empresa-exemplo.example" fica CONFIRMED com origem SEARCH e decidido por RULE
    E a empresa fica com estado de domínio CONFIRMED
    E a data da última busca da empresa foi registrada

  @R36 @R25 @seguranca
  Cenário: resultados de agregadores e redes sociais são ignorados
    Dado o domínio "cnpj-agregador.example" está na blocklist com categoria AGGREGATOR
    E o domínio "rede-social.example" está na blocklist com categoria SOCIAL
    E a busca devolve a fixture "brave_web_search_so_agregadores.json"
    Quando a etapa DOMAIN_PAID roda para a empresa
    Então nenhuma página foi buscada
    E nenhum vínculo é criado para a empresa
    E a empresa fica com estado de domínio NOT_FOUND

  @R35 @privacidade
  Cenário: a resposta da busca nunca é persistida nem logada
    Dado a busca devolve a fixture "brave_web_search_ok.json"
    E o site "empresa-exemplo.example" serve a fixture "com_cnpj_exato"
    Quando a etapa DOMAIN_PAID roda para a empresa
    Então nenhuma tabela contém o texto "TITULO-SENTINELA-DA-BUSCA"
    E nenhuma tabela contém o texto "DESCRICAO-SENTINELA-DA-BUSCA"
    E o valor "TITULO-SENTINELA-DA-BUSCA" não aparece no log
    E toda evidência do vínculo tem URL de origem em "empresa-exemplo.example"

  @R37
  Cenário: busca sem resultado aproveitável termina em NOT_FOUND
    Dado a busca devolve a fixture "brave_web_search_vazio.json"
    Quando a etapa DOMAIN_PAID roda para a empresa
    Então a empresa fica com estado de domínio NOT_FOUND
    E a próxima etapa proposta é VALIDATE_FREE
    E a data da última busca da empresa foi registrada

  @R32 @R33 @custo
  Cenário: empresa buscada há menos de SEARCH_RETRY_DAYS não é buscada de novo
    Dado SEARCH_RETRY_DAYS vale 180
    E a empresa tem estado de domínio NOT_FOUND e última busca há 30 dias
    Quando a etapa DOMAIN_PAID roda para a empresa
    Então a etapa termina como SKIPPED
    E nenhuma chamada de busca foi feita
    E nenhuma reserva de orçamento foi pedida

  @R32
  Cenário: passado o prazo de SEARCH_RETRY_DAYS a empresa volta a ser buscada
    Dado SEARCH_RETRY_DAYS vale 180
    E a empresa tem estado de domínio NOT_FOUND e última busca há 181 dias
    E a busca devolve a fixture "brave_web_search_vazio.json"
    Quando a etapa DOMAIN_PAID roda para a empresa
    Então exatamente 1 chamada de busca foi feita

  @R33 @custo
  Cenário: no máximo MAX_SEARCHES_PER_COMPANY consultas por execução
    Dado MAX_SEARCHES_PER_COMPANY vale 1
    E a busca devolve a fixture "brave_web_search_vazio.json"
    Quando a etapa DOMAIN_PAID roda duas vezes para a empresa
    Então exatamente 1 chamada de busca foi feita

  @R33 @privacidade
  Cenário: a consulta leva só identidade empresarial
    Dado a busca devolve a fixture "brave_web_search_vazio.json"
    Quando a etapa DOMAIN_PAID roda para a empresa
    Então a consulta enviada à busca foi "Empresa Exemplo Niterói RJ"

  @R34 @custo
  Cenário: sem saldo a busca não acontece
    Dado o orçamento do job está esgotado
    Quando a etapa DOMAIN_PAID roda para a empresa
    Então a etapa termina aguardando orçamento
    E nenhuma chamada de busca foi feita
    E a empresa continua com estado de domínio FREE_EXHAUSTED
    E a data da última busca da empresa não foi registrada

  @R31 @custo
  Cenário: busca desabilitada no job não gasta
    Dado um job com busca desabilitada, LLM desabilitado e orçamento de "1.00" dólar
    Quando a etapa DOMAIN_PAID roda para a empresa
    Então a etapa termina como SKIPPED
    E nenhuma chamada paga foi registrada

  @R31 @R4 @custo
  Cenário: filial herda da raiz antes de gastar com busca
    Dado a empresa "Empresa Exemplo Ltda" com CNPJ "11.222.333/0002-62" ativa no cadastro, em "Campinas"/"SP"
    E a empresa de CNPJ "11.222.333/0002-62" tem estado de domínio FREE_EXHAUSTED
    E a empresa de CNPJ "11.222.333/0001-81" tem vínculo CONFIRMED com "empresa-exemplo.example"
    Quando a etapa DOMAIN_PAID roda para a empresa de CNPJ "11.222.333/0002-62"
    Então o vínculo da empresa de CNPJ "11.222.333/0002-62" com "empresa-exemplo.example" fica CONFIRMED com origem GROUP
    E nenhuma chamada de busca foi feita
    E nenhuma reserva de orçamento foi pedida

  @R39
  Esquema do Cenário: falha do provedor de busca
    Dado a busca falha com <falha>
    Quando a etapa DOMAIN_PAID roda para a empresa
    Então a etapa termina com erro <tipo> "<codigo>"
    E a reserva de orçamento foi liberada sem custo
    E a data da última busca da empresa não foi registrada
    E a empresa continua com estado de domínio FREE_EXHAUSTED

    Exemplos:
      | falha                                 | tipo        | codigo                 |
      | limite de taxa (429 RATE_LIMITED)     | retentável  | SEARCH_RATE_LIMITED    |
      | tempo esgotado                        | retentável  | SEARCH_UNAVAILABLE     |
      | cota esgotada (429 QUOTA_LIMITED)     | definitivo  | SEARCH_QUOTA_EXHAUSTED |
      | chave inválida (422)                  | definitivo  | SEARCH_AUTH            |
