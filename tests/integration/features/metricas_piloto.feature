# language: pt
@f2 @lento
Funcionalidade: Invariantes do sistema integrado e métricas do piloto por SQL
  Para confiar nos números do relatório do piloto
  Como dono do produto
  Quero que as consultas de métricas sejam testadas contra um mundo de resultado conhecido

  Contexto:
    Dado o banco Postgres de integração migrado até a última revisão e vazio
    E todos os provedores ligados aos fakes, com a rede bloqueada
    E o mundo sintético "mundo_1000" importado, com o cadastro da Receita sintético carregado
    E uma passada gratuita e uma passada paga com orçamento "50.00" rodaram até o worker ficar ocioso

  @R5 @seguranca @privacidade
  Cenário: invariantes valem depois do pipeline completo
    Quando as consultas de invariantes de "tests/integration/pilot/invariants.sql" são executadas
    Então todas devolvem zero linhas

  @R5 @privacidade
  Cenário: supressão durante o processamento não deixa resíduo
    Dado um terceiro job completo em execução
    Quando o e-mail "contato@empresa-0042.example" é suprimido pela API no meio do job e o worker roda até ficar ocioso
    Então as consultas de invariantes devolvem zero linhas
    E a exportação de contatos não traz "contato@empresa-0042.example"

  # novo 2026-12-21 ADR-0005 (exemplo m13_contatos_por_origem acrescentado)
  @R11
  Esquema do Cenário: consulta de métrica devolve o valor esperado no mundo sintético
    Quando a consulta "<consulta>" de "tests/integration/pilot/metrics.sql" é executada para os jobs do mundo
    Então o resultado é igual ao bloco "<consulta>" de "tests/fixtures/f2/mundo_1000/expected.json"

    Exemplos:
      | consulta                        |
      | m01_empresas                    |
      | m02_dominios_por_origem         |
      | m03_fracao_busca_paga           |
      | m04_dominios_js_compartilhados  |
      | m05_contatos_por_departamento   |
      | m06_emails_por_status           |
      | m07_erros_e_retries             |
      | m08_custo_por_provedor          |
      | m09_revisao_e_supressao         |
      | m10_financeiras                 |
      | m11_vazao_e_fila                |
      | m12_precisao_golden             |
      | m13_contatos_por_origem         |

  @R11 @privacidade
  Cenário: consultas de métricas não devolvem dado de contato
    Quando todas as consultas de "tests/integration/pilot/metrics.sql" são executadas
    Então nenhuma coluna de resultado contém e-mail, telefone ou valor normalizado de contato

  @R10 @custo
  Cenário: comparação de provedores de busca usa a mesma amostra e o mesmo ponto de partida
    Dado três cópias do banco tiradas depois da passada gratuita, uma por provedor de busca fake "A", "B" e "C"
    Quando a passada paga roda em cada cópia com o seu provedor
    Então as três cópias processaram exatamente as mesmas empresas na etapa "DOMAIN_PAID"
    E o relatório de comparação traz, por provedor, precisão, cobertura, buscas, custo e custo por domínio confirmado
    E nenhuma cópia guarda a resposta da busca
