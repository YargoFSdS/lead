# language: pt
# reescrito em 2026-12-21 (spec 00 §5.9 e §5.10: evaluate_domains, EvalReport e formato da amostra): aguardando aprovação do dono
@t3
Funcionalidade: Avaliação da descoberta de domínio contra a amostra rotulada
  Para saber se a precisão dos confirmados automaticamente está na meta
  Como dono do produto
  Quero um relatório com precisão, cobertura, fração em revisão e custo

  Contexto:
    Dado a amostra rotulada "golden_exemplo.csv" com 10 empresas importadas
    E as decisões de domínio da fixture "golden_exemplo_decisoes.json" aplicadas ao banco

  @R51
  Cenário: o relatório traz as métricas da amostra
    Dado o uso de busca e de matcher dos jobs da amostra soma "0.05" dólar
    Quando a avaliação de domínios roda sobre a amostra
    Então o relatório informa total 10
    E o relatório informa 5 confirmados automaticamente e 4 corretos
    E o relatório informa precisão 0.8
    E o relatório informa cobertura 0.5
    E o relatório informa fração em revisão 0.2
    E o relatório informa custo "0.05"

  @R51
  Cenário: vínculo confirmado por humano não entra na precisão
    Dado um vínculo CONFIRMED decidido por HUMAN é acrescentado para uma empresa da amostra
    Quando a avaliação de domínios roda sobre a amostra
    Então o relatório informa 5 confirmados automaticamente e 4 corretos

  @R51
  Cenário: confirmado em empresa sem domínio esperado conta como erro
    Dado um vínculo CONFIRMED decidido por RULE é acrescentado para uma empresa da amostra sem domínio esperado
    Quando a avaliação de domínios roda sobre a amostra
    Então o relatório informa 6 confirmados automaticamente e 4 corretos

  @R51
  Cenário: sem nenhum confirmado não há divisão por zero
    Dado nenhuma empresa da amostra tem vínculo CONFIRMED
    Quando a avaliação de domínios roda sobre a amostra
    Então o relatório informa precisão ausente
    E o relatório informa cobertura 0.0

  @R51 @custo
  Cenário: a avaliação só mede e não chama provedor
    Quando a avaliação de domínios roda sobre a amostra
    Então nenhuma chamada paga foi registrada
    E nenhuma página foi buscada
    E nenhum vínculo da amostra foi alterado

  @R51
  Cenário: CNPJ da amostra ausente do banco fica fora do total
    Dado a amostra rotulada "golden_com_cnpj_ausente.csv"
    Quando a avaliação de domínios roda sobre a amostra
    Então o relatório informa total 10

  @R52
  Cenário: domínio esperado é comparado pelo domínio registrável
    Dado a amostra rotulada "golden_com_www.csv"
    Quando a avaliação de domínios roda sobre a amostra
    Então o relatório informa 5 confirmados automaticamente e 4 corretos

  @R52 @privacidade
  Esquema do Cenário: arquivo de amostra inválido é recusado sem copiar a linha
    Dado a amostra rotulada "<arquivo>"
    Quando a avaliação de domínios roda sobre a amostra
    Então a avaliação falha com erro definitivo "DOMAIN_GOLDEN_INVALID"
    E a mensagem do erro cita a linha <linha>
    E a mensagem do erro não contém "<sentinela>"

    Exemplos:
      | arquivo                     | linha | sentinela               |
      | golden_sem_coluna.csv       | 1     | empresa-exemplo.example |
      | golden_cnpj_invalido.csv    | 3     | 11.222.333/0001-82      |
      | golden_dominio_invalido.csv | 4     | dominio invalido        |
