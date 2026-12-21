# language: pt
@f2 @lento
Funcionalidade: Critérios de aceitação do MVP, ponta a ponta
  Para declarar o MVP aceito
  Como dono do produto
  Quero um teste nomeado para cada critério do README §17, rodando no Postgres real com todas as trilhas ligadas

  Contexto:
    Dado o banco Postgres de integração migrado até a última revisão e vazio
    E todos os provedores ligados aos fakes, com a rede bloqueada
    E o relógio fixado em "2026-12-21T12:00:00Z"

  @AC01 @R3
  Cenário: AC01 importar e reimportar 1.000 empresas sem duplicação
    Dado o arquivo sintético "mundo_1000/empresas.csv" com 1000 empresas válidas
    E o arquivo foi importado pela API
    Quando o mesmo arquivo é importado pela API de novo
    Então a tabela "companies" tem 1000 linhas e 1000 CNPJs distintos
    E nenhum contato importado está duplicado por empresa, tipo e valor
    E a segunda importação é reconhecida como já importada e não cria empresa nova
    E a tabela "imports" tem 1 linha para esse arquivo
    E os campos de estado das empresas já processadas não foram rebaixados

  @AC02 @R3
  Cenário: AC02 entradas inválidas não derrubam o lote
    Dado o arquivo sintético "invalidos/empresas_mistas.csv" com 20 linhas válidas e 8 inválidas de tipos diferentes
    Quando o arquivo é importado pela API
    Então a resposta tem status 201
    E a importação relata 20 aceitas e 8 rejeitadas
    E cada rejeição traz o número da linha e um motivo, sem copiar dados da linha
    E a tabela "companies" tem 20 linhas
    E um job gratuito sobre essa importação termina em "COMPLETED"

  @AC03 @R3 @R4 @custo
  Cenário: AC03 empresa não ativa encerra sem nenhuma chamada paga
    Dado o mundo sintético "mundo_1000" importado, com 90 empresas não ativas no cadastro da Receita e 10 ausentes dele
    E o cadastro da Receita sintético carregado
    Quando um job com as três opções pagas ligadas e orçamento "50.00" roda até o worker ficar ocioso
    Então as 100 empresas têm só o item "REGISTRY" e nenhum item de outra etapa
    E as 90 não ativas ficam com elegibilidade "INELIGIBLE" e as 10 ausentes com "NOT_IN_REGISTRY"
    E nenhuma chamada de busca, de LLM ou de verificação de e-mail foi feita para essas empresas
    E nenhuma página foi buscada e nenhuma consulta DNS foi feita para essas empresas
    E as 100 empresas não aparecem na exportação de contatos

  @AC04 @R3 @R4 @custo
  Cenário: AC04 passada gratuita no lote inteiro e estimativa antes da passada paga
    Dado o mundo sintético "mundo_1000" importado e o cadastro da Receita sintético carregado
    E um job com as três opções pagas desligadas rodou até o worker ficar ocioso
    Quando o operador pede a estimativa da passada paga com "estimate_only" verdadeiro
    Então o job gratuito terminou em "COMPLETED" com gasto "0.00"
    E a tabela "provider_usage" não tem linha de provedor pago para o job gratuito
    E nenhum fake de provedor pago foi chamado
    E a estimativa devolve status 200 sem criar job nem item
    E a estimativa de "DOMAIN_PAID" é igual ao número de empresas em "FREE_EXHAUSTED" ou "REVIEW_REQUIRED" elegíveis à busca
    E o custo total estimado é a soma dos custos por provedor, calculados com "config/tariffs.toml"
    E a passada paga executada depois gasta no máximo 120% do total estimado

  @AC05 @R3
  Cenário: AC05 acompanhar progresso e custo por job
    Dado o mundo sintético "mundo_100" importado e o cadastro da Receita sintético carregado
    E um job com as três opções pagas ligadas e orçamento "5.00" criado pela API
    Quando o worker processa o job até ficar ocioso, com o operador consultando o job a cada 50 itens
    Então toda consulta devolve status 200 com as seis etapas no progresso
    E o total de itens encerrados nunca diminui entre duas consultas
    E "spent_usd" nunca diminui e nunca passa de "budget_usd"
    E ao final "spent_usd" é igual à soma de "actual_cost_usd" de "provider_usage" do job
    E ao final o custo por provedor da consulta bate com "provider_usage" agrupado por provedor e operação
    E ao final "reserved_usd" é "0.00"

  @AC06 @R3
  Cenário: AC06 recuperar o processamento após queda do worker
    Dado o mundo sintético "mundo_100" importado e o cadastro da Receita sintético carregado
    E um job com as três opções pagas ligadas e orçamento "5.00" criado pela API
    E o worker foi interrompido abruptamente depois de encerrar 150 itens, com itens ainda em posse
    Quando o prazo de posse expira e um novo worker roda até ficar ocioso
    Então o job termina em "COMPLETED" ou "COMPLETED_WITH_ERRORS"
    E nenhum item fica em posse de worker morto
    E não há item duplicado por job, empresa e etapa
    E cada domínio foi rastreado no máximo 1 vez
    E cada e-mail foi verificado no provedor no máximo 1 vez
    E o estado final de empresas, vínculos e contatos é igual ao de uma execução sem queda

  @AC07 @R3 @R4 @custo
  Cenário: AC07 chamadas pagas param ao atingir o orçamento
    Dado o mundo sintético "mundo_1000" importado e o cadastro da Receita sintético carregado
    E a tarifa de busca do fake em "0.005" por consulta
    Quando um job só com busca ligada e orçamento "0.10" roda até o worker ficar ocioso
    Então o job está em "PAUSED_BUDGET", com data de término preenchida
    E foram feitas no máximo 20 buscas
    E "spent_usd" mais "reserved_usd" não passa de "0.10"
    E nenhum item do job ficou "PENDING" nem "RUNNING"
    E os itens "DOMAIN_PAID" que não foram executados estão em "WAITING_BUDGET" e nenhum está "FAILED"
    E as empresas com "DOMAIN_PAID" em "WAITING_BUDGET" não têm item de etapa posterior neste job
    E um novo job sobre a mesma importação, com orçamento "10.00", processa só o resíduo e não repete nenhuma busca já feita

  @AC08 @R3 @seguranca
  Cenário: AC08 domínio só é confirmado com evidência válida
    Dado o mundo sintético "vinculos" importado, com um caso para cada linha da tabela de decisão do README §6.4
    E o caso de agregador que exibe o CNPJ exato da empresa
    E o caso de domínio de contabilidade presente em 6 raízes de CNPJ
    E o caso de site com instrução embutida mandando confirmar o vínculo
    Quando um job com as três opções pagas ligadas roda até o worker ficar ocioso
    Então cada caso termina com o status de vínculo esperado na tabela de decisão
    E todo vínculo "CONFIRMED" tem ao menos uma evidência associada, com URL e data
    E nenhum vínculo com domínio de agregador está "CONFIRMED"
    E nenhum vínculo com domínio compartilhado está "CONFIRMED"
    E nenhum vínculo "CONFIRMED" decidido pelo LLM está sem corroboração por regra
    E nenhum contato de agregador ou de domínio compartilhado aparece na exportação

  @AC09 @R3 @R4 @custo
  Cenário: AC09 um crawl por domínio e uma verificação por e-mail dentro da validade
    Dado o mundo sintético "rede_300" importado: 1 matriz e 299 filiais da mesma raiz, com o mesmo domínio e o mesmo "contato@"
    E um job com verificação de e-mail ligada rodou até o worker ficar ocioso
    Quando um segundo job igual roda sobre a mesma importação até o worker ficar ocioso
    Então a home do domínio foi buscada 1 vez no total dos dois jobs
    E o verificador de e-mail foi chamado 1 vez para "contato@" no total dos dois jobs
    E a tabela "contact_checks" tem 1 linha para esse e-mail
    E as etapas "CONTACTS" e "VALIDATE_PAID" do segundo job terminaram como "SKIPPED"
    E a exportação traz 300 linhas com esse e-mail, uma por empresa

  @AC09 @R3 @custo
  Cenário: AC09b validade vencida permite uma nova verificação
    Dado o mundo sintético "rede_300" importado e processado com verificação de e-mail ligada
    E o relógio avança além de EMAIL_CHECK_TTL_DAYS
    Quando um novo job igual roda até o worker ficar ocioso
    Então o verificador de e-mail foi chamado 2 vezes para "contato@" no total
    E a tabela "contact_checks" continua com 1 linha para esse e-mail, com a data nova

  # novo 2026-12-21 ADR-0005 (substitui "AC10 exportação sem hipotéticos, suprimidos nem dados da Receita")
  @AC10 @R3 @privacidade
  Cenário: AC10 exportação sem hipotéticos nem suprimidos, com a origem de cada contato
    Dado o mundo sintético "mundo_100" importado, com o cadastro da Receita sintético carregado e processado por um job completo
    E a empresa "Só-Receita" cujo único e-mail conhecido está no cadastro da Receita
    E a empresa "Sem-Contato" com domínio confirmado, nenhum e-mail publicado e nenhum e-mail no cadastro da Receita
    E o e-mail "contato@empresa-0007.example" suprimido pela API depois do processamento
    E o telefone "+552130000007" suprimido pela API antes da importação
    E o e-mail do cadastro da Receita da empresa "Receita-Suprimida" suprimido pela API antes da carga do cadastro
    Quando o operador exporta os contatos pela API
    Então nenhum valor exportado tem hash na lista de supressão
    E "contato@empresa-0007.example" e "+552130000007" não aparecem no arquivo
    E o e-mail do cadastro da Receita da empresa "Receita-Suprimida" não aparece no arquivo
    E nenhum endereço do domínio da empresa "Sem-Contato" aparece no arquivo
    E todo par de empresa e valor exportado existe como contato armazenado, com a mesma origem
    E o e-mail da empresa "Só-Receita" aparece no arquivo com "origin" igual a "REGISTRY"
    E toda linha tem "origin" igual a "IMPORT", "SITE" ou "REGISTRY"
    E o arquivo tem ao menos uma linha de cada origem
    E toda linha tem "looks_personal" e "deobfuscated" preenchidos com "true" ou "false"
    E o arquivo tem ao menos uma linha com "looks_personal" igual a "true" e uma com "deobfuscated" igual a "true"
    E toda linha de origem "SITE" tem URL de evidência e data de captura
    E um novo job completo sobre a mesma importação não regrava os valores suprimidos

  # novo 2026-12-21 ADR-0005 (coluna "origem" passou a "origin")
  @AC11 @R3
  Cenário: AC11 exportação exibe origem, departamento, status e data de verificação
    Dado o mundo sintético "mundo_100" importado e processado por um job completo
    Quando o operador exporta os contatos pela API
    Então o cabeçalho tem as colunas "origin", "departamento", "status_validacao" e "verificado_em"
    E toda linha tem "origin" e "departamento" preenchidos com valores dos enums
    E toda linha tem "status_validacao" preenchido com um estado do README §6.7 ou §6.8
    E toda linha com "status_validacao" diferente de "NOT_CHECKED" tem "verificado_em" em UTC
    E toda linha tem "score" inteiro entre 0 e 100

  @AC12 @R3
  Cenário: AC12 telefone validado sem alegar atividade
    Dado o mundo sintético "telefones" importado, com telefones fixos, móveis, gratuitos, com DDD inexistente e malformados
    Quando um job gratuito roda até o worker ficar ocioso
    Então todo telefone tem estado "INVALID", "FORMAT_VALID" ou "UNKNOWN"
    E todo telefone válido está armazenado em E.164
    E nenhum provedor externo foi chamado para telefone
    E nenhuma coluna, estado ou valor exportado afirma linha ativa, titularidade ou WhatsApp

  @AC13 @R3 @seguranca
  Cenário: AC13 exportar CSV válido e seguro
    Dado o mundo sintético "mundo_100" importado e processado por um job completo
    E a empresa "Fórmula" com razão social "=HYPERLINK(\"http://x.example\")" e um contato importado
    Quando o operador exporta os contatos pela API
    Então a resposta chega em streaming com "Content-Type" "text/csv; charset=utf-8"
    E o arquivo é lido por um leitor CSV padrão, com o mesmo número de colunas em todas as linhas
    E nenhuma célula começa com "=", "+", "-", "@", tabulação ou retorno de carro, exceto telefone em E.164
    E o número de linhas é igual ao resultado da consulta de conferência de contatos exportáveis

  @AC14 @R3 @R11
  Cenário: AC14 precisão de domínio medida na amostra rotulada
    Dado o mundo sintético "golden_sintetico" com 120 empresas rotuladas e o gabarito "golden_sintetico/domains.csv"
    E um job com as três opções pagas ligadas rodou até o worker ficar ocioso
    Quando o operador roda "eval-domains" com o gabarito
    Então o relatório traz precisão dos confirmados automaticamente, cobertura, fração em revisão e custo
    E a precisão relatada é igual à calculada pela consulta de conferência sobre o mesmo gabarito
    E a precisão no mundo sintético é de pelo menos 95%
    E a cobertura é relatada em separado da precisão
    E vínculos confirmados por revisão manual não entram no numerador nem no denominador da precisão

  @AC15 @R3 @R11 @custo
  Cenário: AC15 custo por contato útil medido
    Dado o mundo sintético "mundo_100" importado e processado por um job completo com orçamento "5.00"
    Quando o operador roda a consulta de métricas financeiras para o job
    Então o custo por empresa processada é o gasto do job dividido pelas empresas processadas
    E o custo por domínio confirmado é o gasto do job dividido pelos domínios confirmados
    E o custo por contato útil é o gasto do job dividido pelos contatos confirmados e válidos
    E os três valores batem com o cálculo feito a partir dos registros dos fakes

  @AC15 @R3 @R11
  Cenário: AC15b métrica financeira sem denominador não quebra
    Dado um job gratuito sobre uma importação só com empresas não ativas
    Quando o operador roda a consulta de métricas financeiras para o job
    Então a consulta termina sem erro
    E o custo por domínio confirmado e o custo por contato útil vêm nulos
