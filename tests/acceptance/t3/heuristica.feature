# language: pt
@t3
Funcionalidade: Candidatos de domínio por heurística a partir do nome
  Para achar o site sem pagar busca
  Como operador do lote
  Quero candidatos gerados do nome da empresa, testados por DNS e pela página, sem confirmar só pelo nome

  Contexto:
    Dado a empresa "Padaria Boa Vista Comércio de Alimentos Ltda" com nome fantasia "Padaria Boa Vista", CNPJ "11.222.333/0001-81", ativa no cadastro, em "Niterói"/"RJ"
    E os sufixos de heurística de teste ".example" e ".test"

  @R9 @R10
  Cenário: candidatos saem do nome normalizado, sem sufixo societário, na ordem definida
    Dado MAX_HEURISTIC_CANDIDATES vale 6
    E nenhum candidato de heurística resolve no DNS
    Quando a etapa DOMAIN_FREE roda para a empresa
    Então os candidatos consultados no DNS foram, nesta ordem:
      | fqdn                      |
      | padariaboavista.example   |
      | padariaboavista.test      |
      | boavista.example          |
      | boavista.test             |
      | padaria-boa-vista.example |
      | padaria-boa-vista.test    |

  @R10 @custo
  Cenário: o limite de candidatos é respeitado
    Dado MAX_HEURISTIC_CANDIDATES vale 2
    E nenhum candidato de heurística resolve no DNS
    Quando a etapa DOMAIN_FREE roda para a empresa
    Então exatamente 2 candidatos de heurística foram consultados no DNS

  @R11
  Cenário: candidato que não resolve no DNS é descartado sem persistir
    Dado nenhum candidato de heurística resolve no DNS
    Quando a etapa DOMAIN_FREE roda para a empresa
    Então nenhum vínculo é criado para a empresa
    E nenhuma página foi buscada
    E o contador "domain.heuristic_dns_miss" do resultado da etapa vale 6

  @R19
  Cenário: candidato por heurística com o CNPJ exato na página confirma
    Dado o domínio "padariaboavista.example" resolve no DNS
    E o site "padariaboavista.example" serve a fixture "com_cnpj_exato"
    Quando a etapa DOMAIN_FREE roda para a empresa
    Então o vínculo com "padariaboavista.example" fica CONFIRMED com origem HEURISTIC e decidido por RULE
    E o vínculo tem evidência do tipo CNPJ_EXACT com URL de origem em "padariaboavista.example"

  @R22 @R6 @custo
  Cenário: candidato por heurística com nome compatível e sem CNPJ vai para revisão
    Dado o domínio "padariaboavista.example" resolve no DNS
    E o site "padariaboavista.example" serve a fixture "so_nome_padaria"
    Quando a etapa DOMAIN_FREE roda para a empresa
    Então o vínculo com "padariaboavista.example" fica REVIEW_REQUIRED com origem HEURISTIC
    E a empresa fica com estado de domínio REVIEW_REQUIRED
    E nenhuma chamada paga foi registrada

  @R16 @R24
  Cenário: o nome no próprio domínio não conta como evidência
    Dado o domínio "padariaboavista.example" resolve no DNS
    E o site "padariaboavista.example" serve a fixture "estacionado"
    Quando a etapa DOMAIN_FREE roda para a empresa
    Então o vínculo com "padariaboavista.example" fica REJECTED
    E a empresa fica com estado de domínio FREE_EXHAUSTED

  @R23
  Cenário: homônima com CNPJ de outra raiz é rejeitada
    Dado o domínio "padariaboavista.example" resolve no DNS
    E o site "padariaboavista.example" serve a fixture "padaria_outra_raiz"
    Quando a etapa DOMAIN_FREE roda para a empresa
    Então o vínculo com "padariaboavista.example" fica REJECTED
    E os motivos do vínculo incluem "CNPJ_OTHER_ROOT"

  @R11
  Cenário: falha temporária de DNS sem nenhum vínculo decidido pede nova tentativa
    Dado o DNS responde erro temporário para todos os candidatos de heurística
    Quando a etapa DOMAIN_FREE roda para a empresa
    Então a etapa termina com erro retentável "DOMAIN_TRANSIENT"
    E a empresa continua com estado de domínio PENDING

  @R8 @privacidade
  Cenário: CPF embutido na razão social nunca vira candidato nem aparece em log
    Dado a empresa "Fulano de Tal 12345678909" com CNPJ "44.555.666/0001-81" ativa no cadastro, em "Recife"/"PE"
    E nenhum candidato de heurística resolve no DNS
    Quando a etapa DOMAIN_FREE roda para a empresa de CNPJ "44.555.666/0001-81"
    Então nenhum candidato consultado no DNS contém "12345678909"
    E o valor "12345678909" não aparece no log
