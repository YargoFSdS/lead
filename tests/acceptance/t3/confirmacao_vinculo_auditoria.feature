# language: pt
# novo 2026-12-23 (plano da T3): cenário da auditoria de 2026-12-22 copiado da spec 03 §7.3, sem mudança de texto.
# Arquivo separado porque confirmacao_vinculo.feature já é contrato aprovado. AGUARDANDO APROVAÇÃO DO DONO.
@t3
Funcionalidade: Confirmação do vínculo entre empresa e domínio (rodada da auditoria de 2026-12-22)
  Para não atribuir contatos à empresa errada
  Como operador do lote
  Quero que um candidato fraco com página ilegível não deixe vínculo que conte como raiz do domínio

  Contexto:
    Dado a empresa "Empresa Exemplo Ltda" com CNPJ "11.222.333/0001-81" ativa no cadastro, em "Niterói"/"RJ"

  # novo 2026-12-22 (auditoria, D3-8)
  @R29 @R27 @seguranca
  Esquema do Cenário: candidato de heurística ou de busca com página ilegível não deixa vínculo
    Dado o candidato "candidato.example" de origem <origem>
    E o site "candidato.example" serve a fixture "precisa_js"
    Quando o candidato é avaliado na etapa <etapa>
    Então nenhum vínculo é criado com "candidato.example"
    E o domínio "candidato.example" fica marcado como dependente de JavaScript
    E o log registra o evento "domain.unreadable"

    Exemplos:
      | origem    | etapa       |
      | HEURISTIC | DOMAIN_FREE |
      | SEARCH    | DOMAIN_PAID |
