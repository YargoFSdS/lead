# ADR-0005 — Remoção de quatro travas de privacidade

> Status: aceita · Data: 2026-12-21 · Decisão do dono, motivada pela integração com o RadarLead (`docs/integracao-radarlead.md` §4.1–4.3)

## Contexto
O projeto é, por ora, de estudo, sem uso comercial dos dados (dono, 2026-12-21). O objetivo é cobrir o máximo de contatos e medir tudo.

A especificação v2 restringia o produto a contatos institucionais publicados no site. O RadarLead, de quem este produto passa a ser a etapa de validação, entrega principalmente contatos do cadastro da Receita, e parte deles tem cara de pessoa física. Com as travas, a maior parte do volume do RadarLead ficaria de fora.

## Decisão
Removidas:

| # | Trava antiga | Regra nova |
|---|---|---|
| 1 | Do cadastro da Receita só o domínio do e-mail, como sinal; telefone e parte local nunca lidos; nunca exportado | E-mail e telefones 1 e 2 do cadastro são lidos, gravados como contatos da empresa com `origin = REGISTRY`, validados e exportados. O domínio do e-mail continua sendo sinal para a descoberta de domínio |
| 2 | E-mail com cara de pessoa física em site não é persistido | É persistido e exportado com `looks_personal = true` |
| 3 | Endereço ofuscado não é desofuscado | É desofuscado (Cloudflare `email-protection`, "arroba/ponto", entidades HTML) com `deobfuscated = true`. Texto em imagem continua fora (sem OCR) |
| 4 | Exportação só de contato institucional; dado da Receita nunca exportado | Exporta todo contato validado e não suprimido, com as colunas `origin`, `looks_personal` e `deobfuscated`; o operador filtra |

Mantidas, porque não reduzem volume e são exigidas para atender o titular ou para segurança:
- Lista de supressão (oposição e exclusão), checada na importação, na carga da Receita, no crawl, antes da verificação paga e na exportação, para qualquer origem.
- Máscara de e-mail, telefone e CPF nos logs; CPF removido da razão social; quadro societário não lido.
- Proibição de gerar endereços por adivinhação (`rh@`, `ti@`): só entra contato encontrado em alguma fonte.
- Proteção contra formula injection, SSRF e prompt injection.

## Consequências
- O uso comercial de contatos `REGISTRY` e `looks_personal` passa a depender da base legal da operação concreta; a avaliação jurídica do README §4 ("Pendentes do dono") continua aberta e é responsabilidade dos sócios.
- Specs 00, 01, 02, 04, 05, 06, 08 e 09 e seus cenários são ajustados.
- O score de contato não pode mais usar "publicação institucional" como critério binário: passa a pontuar por origem (spec 05).
