# Pedido de mudança em arquivo congelado

> Trilha: T7 · Data: 2026-12-22 · Status: aprovado pelo dono em 2026-12-22

## Arquivo(s)
`tests/unit/f0/test_stubs.py`, `tests/acceptance/f0/test_repositories_extra.py`

## Mudança pedida
Autorizar a T7 a retirar, no commit da T7-28, os testes que afirmam o comportamento **revogado** do worker mínimo ou que trocam funções privadas dele. Cada um tem substituto em `tests/unit/t7/`.

Em `tests/unit/f0/test_stubs.py`:
- tirar `build_rate_limits` de `P_FABRICAS` (e o ramo `elif` dele);
- remover `test_build_budget_gate_recusa_toda_cobranca_com_custo` (a fábrica passa a devolver o gate real);
- remover `test_run_worker_com_stop_acionado_retorna_sem_dormir` (a partida agora lê o banco, e esse teste não tem banco; o caso vai para `tests/unit/t7/test_runner.py`);
- a tabela `ASSINATURAS` não muda.

Em `tests/acceptance/f0/test_repositories_extra.py`, remover:
- o caso `RetryableError` de `test_run_until_idle_app_error_vira_failed_com_o_codigo_sem_retry` (o worker real faz retry);
- `test_falha_ao_gravar_o_desfecho_marca_o_item_como_failed`, `test_d1_desfecho_repete_em_transacao_nova_apos_impasse`, `test_d1_desfecho_desiste_depois_de_tres_impasses` e `test_d1_erro_comum_no_desfecho_nao_repete` (D7-2 e `_write_outcome`);
- `test_b5_cancelamento_do_worker_devolve_o_item_e_propaga` e `test_n7_cancelamentos_no_meio_do_handler_esgotam_as_tentativas` (D7-1);
- `_after_claim`, `test_item_reservado_antes_do_cancelamento_nao_chega_ao_handler` e `test_etapa_paga_reservada_antes_da_pausa_nao_chega_ao_handler` (D7-4 e `_claim_one`);
- `test_run_worker_sobrevive_a_erro_de_ciclo_e_espera_antes_de_repetir` (D7-3: a espera não usa mais o `Clock`);
- `test_semeadura_concorrente_nao_conta_empresas_em_dobro` (usa `_seed_job`; o caso equivalente está na T7-20).

## Por quê
O worker real (spec 07) revoga o comportamento do worker mínimo da Fase 0 (retry, desfecho, devolução no cancelamento, espera sem `Clock`) e remove as funções privadas que esses testes trocam.

## Impacto em outras trilhas
Nenhum símbolo público muda. Se algum teste da Fase 0 fora desta lista ficar vermelho, a T7-28 para e reporta.

## Alternativa sem mudar o congelado
Manter o worker mínimo, o que contradiz a spec 07 §5 e §6.

## Extensão (2026-12-22)
Em `tests/acceptance/f0/test_repositories_extra.py`, `test_d1_dois_workers_no_mesmo_job_terminam_todos_os_itens_done`: o setup passa a criar o job `RUNNING` (antes `QUEUED`), mantendo a asserção `sum == 30`.
Motivo: o setup antigo (job `QUEUED` com itens já enfileirados) é um estado que o worker real não produz; a varredura do ciclo da T7 cancela itens abertos de job que não está ativo. O objetivo do teste (dois workers no mesmo job levam todos os itens a `DONE`) fica intacto.
Status da extensão: a confirmar pelo dono.
