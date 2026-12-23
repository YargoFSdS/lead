# language: pt
# novo 2026-12-23 (plano da T3): cenário da auditoria de 2026-12-22 copiado da spec 03 §7.2, sem mudança de texto.
# Substitui o cenário @R11 "falha temporária de DNS sem nenhum vínculo decidido pede nova tentativa" de
# heuristica.feature, que contradiz a R7/R11 da spec (decisão D3-2) e continua em disco até o dono aprovar a troca.
# AGUARDANDO APROVAÇÃO DO DONO.
@t3
Funcionalidade: Candidatos de domínio por heurística a partir do nome (rodada da auditoria de 2026-12-22)
  Para achar o site sem pagar busca
  Como operador do lote
  Quero que uma falha temporária de DNS num candidato chutado não interrompa a cadeia da empresa

  Contexto:
    Dado a empresa "Padaria Boa Vista Comércio de Alimentos Ltda" com nome fantasia "Padaria Boa Vista", CNPJ "11.222.333/0001-81", ativa no cadastro, em "Niterói"/"RJ"
    E os sufixos de heurística de teste ".example" e ".test"

  # alterado 2026-12-22 (auditoria, D3-2): antes era "falha temporária de DNS sem nenhum vínculo decidido pede
  # nova tentativa", com erro retentável DOMAIN_TRANSIENT e estado PENDING.
  @R11 @R7
  Cenário: falha temporária de DNS em candidato de heurística descarta o candidato sem falhar a etapa
    Dado o DNS responde erro temporário para todos os candidatos de heurística
    Quando a etapa DOMAIN_FREE roda para a empresa
    Então a etapa termina como DONE
    E nenhum vínculo é criado para a empresa
    E nenhuma página foi buscada
    E a empresa fica com estado de domínio FREE_EXHAUSTED
    E a próxima etapa proposta é DOMAIN_PAID
    E o contador "domain.heuristic_dns_miss" do resultado da etapa vale 0
    E o log registra o evento "domain.candidate_transient"
