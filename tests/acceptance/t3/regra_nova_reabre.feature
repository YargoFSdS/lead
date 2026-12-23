# language: pt
# novo 2026-12-23 (decisão do dono): troca de RULE_VERSION reabre, uma vez, a empresa com site ou e-mail informado (spec 03 R1 iii).
@t3
Funcionalidade: Regra nova reavalia uma vez a empresa com site ou e-mail informado
  Para que uma regra melhor chegue às empresas já decididas
  Como operador do lote
  Quero que a etapa DOMAIN_FREE refaça a camada conhecida uma vez por versão de regra, sem repetir a cada job

  Contexto:
    Dado a empresa "Empresa Exemplo Ltda" com CNPJ "11.222.333/0001-81" ativa no cadastro, em "Niterói"/"RJ"
    E os sufixos de heurística de teste ".example" e ".test"
    E DOMAIN_TTL_DAYS vale 90

  @R1
  Cenário: vínculo informado ilegível de antes da regra atual reabre a empresa
    Dado a empresa tem estado de domínio FREE_EXHAUSTED decidido há 10 dias
    E a empresa tem vínculo CANDIDATE de origem REGISTRY_EMAIL com "empresa-exemplo.example" criado há 10 dias
    E o site "empresa-exemplo.example" serve a fixture "com_cnpj_exato"
    Quando a etapa DOMAIN_FREE roda para a empresa
    Então o vínculo com "empresa-exemplo.example" fica CONFIRMED com origem REGISTRY_EMAIL e decidido por RULE
    E a empresa fica com estado de domínio CONFIRMED

  @R1
  Cenário: empresa já reavaliada com a regra atual não reabre de novo
    Dado a empresa tem estado de domínio FREE_EXHAUSTED decidido há 10 dias
    E a empresa tem vínculo CANDIDATE de origem REGISTRY_EMAIL com "empresa-exemplo.example" criado há 10 dias
    E a etapa DOMAIN_FREE da empresa já foi concluída com a regra atual
    Quando a etapa DOMAIN_FREE roda para a empresa
    Então a etapa termina como SKIPPED
    E nenhuma página foi buscada

  @R1
  Cenário: empresa sem site nem e-mail informado espera a validade
    Dado a empresa tem estado de domínio FREE_EXHAUSTED decidido há 10 dias
    Quando a etapa DOMAIN_FREE roda para a empresa
    Então a etapa termina como SKIPPED
    E nenhuma página foi buscada

  @R1
  Cenário: decisão humana não reabre a empresa
    Dado a empresa tem estado de domínio FREE_EXHAUSTED decidido há 10 dias
    E a empresa tem vínculo REJECTED com "empresa-exemplo.example" decidido por HUMAN
    Quando a etapa DOMAIN_FREE roda para a empresa
    Então a etapa termina como SKIPPED
    E nenhuma página foi buscada
