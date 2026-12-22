# ADR-0008 — Lista do RadarLead como entrada principal da T1 e T2 reduzida

> Status: aceita (dono, 2026-12-22) · Data: 2026-12-21
> Aceite: o dono decidiu em 2026-12-22 seguir para a implementação da Fase 1 (T1). Valem as propostas de D1 a D10 como estão na tabela "Decisões que precisam do dono". **D8 segue pendente** da confirmação do Pedro (pergunta 3: todo CNPJ exportado está ativo) e só afeta a spec 02, que continua rascunho. PM2 e PM3 foram aplicados ao README na mesma data; PM1, PM4 e PM5 continuam abertos.
> Base: leitura do código do RadarLead (`motor/exportar.py`, `motor/banco.py`, `motor/cruzamento.py`, `motor/contatos.py`, `motor/pg_sync.py`, commit `10021ab`). Nada foi alterado no RadarLead.

## Contexto

O RadarLead (projeto do sócio Pedro) é a etapa 1 do funil: descobre e qualifica empresas por nicho e já mantém a base nacional da Receita (~73,8 milhões de estabelecimentos). Este projeto é a etapa 2: valida os contatos (`docs/visao-integracao-4-etapas.md`).

Duas forças:

- **Não duplicar a base da Receita.** A T2 original lê 20+ GB de dados abertos para obter situação cadastral, domínio do e-mail e contatos cadastrais. O RadarLead já fez esse trabalho e entrega o resultado por empresa.
- **Começar sem tocar no RadarLead.** A "Opção B" de `docs/integracao-radarlead.md` §3 (troca de arquivos) funciona hoje com o comando `radarlead --nicho <slug> exportar --uf <UF>`.

Restrição: a Fase 0 está em execução. `app/domain/`, `app/repositories/`, `migrations/` e a spec 00 não mudam por este ADR.

### O que o RadarLead exporta de verdade

`exportar` grava, por UF, em `<saida>/por-uf/<UF>/`: `<slug>-<UF>.csv`, `<slug>-<UF>.json`, opcionalmente `.xlsx`, e `RESUMO-<UF>.md`.

**CSV** (`_exportar_uf_csv_json`): UTF-8 **com BOM** (`utf-8-sig`), separador **vírgula**, aspas duplas só quando preciso, quebra de linha CRLF (padrão do `csv.writer`), uma linha de cabeçalho com **34 colunas**, nesta ordem:

`id`, `UF`, `Município`, `Bairro`, `Nome`, `Porte`, `MEI?`, `Estado`, `Via/Origem`, `Prova`, `Telefone`, `Tipo Tel`, `Telefone 2`, `WhatsApp`, `Estado WhatsApp`, `E-mail`, `Tipo E-mail`, `Site`, `CNPJ no Site?`, `Instagram`, `Facebook`, `Outras Redes`, `App Setor`, `URL App Setor`, `Unidades/Rede`, `Parceiros Endereço`, `Qtd Sócios`, `Endereço Completo`, `CEP`, `CNPJ`, `Razão Social`, `Data Abertura`, `Fonte`, `Atualizado Em`.

Fatos conferidos no código:

| Fato | Onde |
|---|---|
| `CNPJ` sai com máscara (`NN.NNN.NNN/NNNN-NN`) quando tem 14 dígitos; senão, o texto cru | `_cnpj_fmt` |
| `id` é o próprio CNPJ (14 caracteres, sem máscara) quando o lead tem CNPJ; senão `resgate:<fonte>:<id>` ou `ext:<fonte>:<id>` | `cruzamento.py` (`lead_id = cnpj or ...`) |
| Lead pode não ter CNPJ (coluna vazia) | `leads.cnpj TEXT UNIQUE` aceita nulo; "Sem CNPJ" no resumo |
| Célula que começa (depois de espaços) com `=`, `+`, `-`, `@`, tab ou CR recebe um apóstrofo na frente | `_neutralizar_formula` |
| `Estado` é `confirmado`, `indício` ou `não achado` | `estado_lead`; `COR_ESTADO` |
| `Telefone` e `Telefone 2` vêm formatados `(DD) NNNNN-NNNN` ou `(DD) NNNN-NNNN`; `Tipo Tel` é `celular`, `fixo` ou `não achado` | `contatos.normalizar_telefone` |
| `E-mail` vem em minúsculas, só ASCII; `Tipo E-mail` é `proprio`, `webmail`, `contador`, `invalido` ou `não achado`. E-mail classificado `contador` (mesmo e-mail ou domínio em mais de 3 empresas) sai **vazio** | `contatos.normalizar_email`, `avaliar_email_com_contagem` |
| `WhatsApp` só é preenchido quando veio de fonte externa (site, OSM, CSV); celular da Receita gera `Estado WhatsApp = indício` com a coluna `WhatsApp` vazia | `cruzamento.py` |
| `Via/Origem` junta dois campos: `<via_cnae> (<porta_origem>)`, por exemplo `principal (porta1_receita)` | `_via_origem` |
| Todo lead com CNPJ foi selecionado com `situacao_cadastral = '02'` (ativa) na base da Receita do RadarLead | `cruzamento.py` (consultas de candidatos) |
| Razão social e nomes já saem sem CPF; a exportação é bloqueada se a auditoria achar CPF | `texto.limpar_cpf_nome`; `exportar_tudo` |

**O CSV não tem** estas informações que o dono pediu: nome fantasia (há `Nome`, que é o nome de exibição: fantasia quando existe, senão derivado da razão social), CNAE, situação cadastral, origem de cada contato (Receita ou site) e nicho (o nicho está só no nome do arquivo). Todas existem na tabela `leads` do RadarLead (`nome_fantasia`, `cnae_principal`, `email_fonte`, `nicho`, `base_cnpj`), menos a origem do telefone, que não é guardada em coluna própria.

**JSON:** um único documento `{nicho, uf, gerado_em, total, leads: [...]}` com todas as colunas de `leads` e, dentro de cada lead, `socios` (nomes de sócios e titulares) e `evidencias` (trechos de página).

## Decisão

1. **Ordem.** T1 é a primeira trilha depois da Fase 0, seguida da T2 reduzida. As demais seguem a ordem que já estava documentada.
2. **Entrada principal da T1: o CSV de `radarlead exportar`**, como ele é hoje, pelos mesmos pontos de entrada (`import_companies`, `POST /imports`, `import-companies --file`). O formato é reconhecido pelo cabeçalho. O CSV genérico do README §6.1 continua aceito.
3. **O JSON do RadarLead não é lido.** Ele traz nomes de sócios (dado pessoal que este projeto decidiu não ler) e é um documento único, que não cabe na leitura em lotes.
4. **Contatos da lista.** `E-mail`, `Telefone` e `Telefone 2` viram contatos da empresa com `origin = REGISTRY` (ADR-0005); `WhatsApp` vira contato de telefone com `origin = IMPORT`. Detalhe e ressalva na decisão pendente D2.
5. **Chave de devolução: o CNPJ.** O `id` do lead é o CNPJ para todo lead que conseguimos importar; lead sem CNPJ é rejeitado na importação. O nicho e a UF ficam no nome do arquivo (`imports.filename`), e um arquivo é uma importação. Não se cria coluna para `lead_id`, `nicho` ou `Estado`.
6. **T2 reduzida a "registro a partir da lista".** A T2 deixa de ler os dados abertos da Receita. Sobra:
   - `load_registry(deps, *, directory, snapshot)` (assinatura congelada, comando `registry load` inalterado) lê os CSVs do RadarLead de um diretório e grava `registry_records` só para os CNPJs já importados: situação `ACTIVE` (o RadarLead só exporta ativos), domínio do e-mail classificado como `FREE_PROVIDER` ou `CORPORATE`, CNAE e natureza nulos enquanto a lista não os trouxer;
   - o handler da etapa `REGISTRY`, sem mudança de regra.
   - Ficam **suspensos** (texto preservado na spec 02, Parte II): leitura dos arquivos da Receita, contagem de raízes por domínio na base inteira, marcação de domínio compartilhado pelo cadastro e gravação de contatos pela carga (quem grava contato agora é a T1).
7. **Opção A fica para depois do piloto** (ler `radar_enriquecimento.leads` e `cnpj_atual` direto do PostgreSQL do RadarLead). Ela exige mudança em arquivos congelados e ganha ADR próprio.
8. **O contrato do arquivo fica em `docs/provider-contracts.md`**, seção "RadarLead — exportação CSV". As specs 01 e 02 citam essa seção.

Nenhuma dependência, tabela, coluna, enum, endpoint, comando ou variável de ambiente nova.

## Alternativas consideradas

| Alternativa | Por que não |
|---|---|
| Opção A agora (ler o banco do RadarLead) | Exige DSN e papel de banco novos em `Settings` e `.env.example` (congelados), e schema `radar_validacao`; trava o piloto atrás de uma mudança na Fase 0 e de trabalho do Pedro |
| Ler o JSON em vez do CSV (tem todas as colunas) | Traz nomes de sócios; documento único sem leitura em lotes; exigiria parser em streaming (dependência nova) |
| Pedir ao Pedro um CSV novo antes de começar | Bloqueia a T1; o CSV atual já tem CNPJ, razão social, município, UF, e-mail e telefones. As colunas que faltam entram como pedido (abaixo) e a spec diz o que acontece sem elas |
| A T1 gravar também `registry_records` durante a importação | `RegistryRecordUpsert.snapshot` é obrigatório e `import_companies(deps, *, stream, filename)` não recebe snapshot; inventar o mês pelo relógio quebraria a regra "snapshot mais antigo não regride" |
| Manter só o stub da Fase 0 na etapa `REGISTRY` (marca tudo `ELIGIBLE`) e adiar a T2 inteira | Funciona para o piloto, mas deixa um `_stub` em produção, não registra o domínio do e-mail (sinal da T3) e remove a guarda "empresa importada depois da última carga". É a alternativa mais barata; fica como opção do dono (D3) |
| Carregar a base da Receita do nosso lado (T2 original) | 20+ GB duplicados para obter o que a lista já traz |
| Guardar `lead_id`, `nicho` e `Estado` em colunas novas | `companies` e `imports` são congelados; o CNPJ e o nome do arquivo bastam para o piloto |

## Consequências

**Mais fácil**

- O piloto roda com um arquivo que o Pedro já sabe gerar; nada muda no RadarLead.
- A T2 cai de 16 regras e duas passadas sobre a base nacional para um leitor de CSV pequeno e o handler.
- Zero mudança em arquivo congelado para começar.

**Mais difícil ou perdido**

- **CNAE, natureza jurídica e situação cadastral por linha** não chegam: `registry_records.cnae_main` e `legal_nature_code` ficam nulos e a situação é `ACTIVE` por construção, com a data da base do RadarLead informada pelo operador (`--snapshot`).
- **Domínio compartilhado pelo cadastro** (`SHARED`, contagem de raízes na base inteira) deixa de existir. Compensação parcial: o RadarLead já esvazia e-mail de contador (mais de 3 empresas). O critério da T3 (raízes vinculadas em `company_domains`) continua.
- **Origem do contato é aproximada** (D2): o CSV não diz se o e-mail veio da Receita ou do site.
- **`Estado` do lead (`confirmado`/`indício`) não é guardado**, só contado no log da importação.
- **CSV genérico sem RadarLead:** as empresas importadas só pelo CSV genérico não ganham registro pela T2 reduzida e encerram como `NOT_IN_REGISTRY` (D4).
- O operador roda dois comandos sobre o mesmo arquivo (`import-companies` e `registry load`), nessa ordem.

**Quando reavaliar:** depois do piloto de 100 empresas (medir quantos leads vêm sem CNPJ, quantos e-mails/telefones por empresa, quantos `WhatsApp` não normalizam); quando o Pedro confirmar as colunas extras; ao decidir a Opção A.

## Pedidos de mudança em congelados

Nenhum é necessário para implementar as specs 01 e 02 como estão. Ficam registrados para o dono aplicar quando aprovar este ADR (texto) ou decidir a Opção A (código):

| # | Onde | Pedido | Tipo | Bloqueia? |
|---|---|---|---|---|
| PM1 | Spec 00 §5.6 (`companies`, `registry_records`), §5.7 (`registry.py`), §15 | Onde diz que os contatos `REGISTRY` são "gravados pela carga da T2", passar a dizer "pela T1, na importação da lista do RadarLead (ADR-0008); pela carga da T2 só no modo dados abertos, suspenso" | Texto | Não. `ContactUpsert` já aceita `origin = REGISTRY` com `company_id`; nenhuma assinatura muda |
| PM2 | README §1 (escopo), §3 (diagrama), §6.1, §6.2, §8 (tabela de integrações), §12 (exemplo de `registry load`), §14 | Descrever a lista do RadarLead como entrada principal e a T2 como registro a partir da lista. O §16 (ordem) já foi ajustado junto com este ADR | Texto do README (fonte da verdade nº 1) | **Aplicado em 2026-12-22.** Bloqueava aprovar as specs 01 e 02; a spec 01 foi aprovada na mesma data |
| PM3 | README §4 (decisões congeladas) | Nenhuma linha da tabela é contrariada. Sugestão de linha nova: "Entrada principal \| Lista exportada pelo RadarLead (CSV), por troca de arquivos \| ADR-0008; Opção A depois do piloto" | Decisão congelada | **Aplicado em 2026-12-22** |
| PM4 | Spec 09 (Fase 2) | Piloto com um nicho real do RadarLead; primeira carga real da Receita deixa de existir | Texto | Não |
| PM5 | `tests/acceptance/t2/*.feature` já escritos (`carga_receita`, `sinal_dominio`, `contatos_cadastro`) | Marcar como suspensos (por exemplo `@suspenso`, fora do `make test`) quando a spec 02 for aprovada. São contrato: só o dono autoriza | Cenários aprovados | Não agora; sim antes de ativar os steps da T2 |
| PM6 (futuro, Opção A) | `app/core/settings.py`, `.env.example`, `compose.yaml`, `migrations/`, spec 00 | DSN de leitura do banco do RadarLead, papel `validacao_app`, schema `radar_validacao`, view `v_contatos_validados` | Código congelado | Só a Opção A; ADR próprio |
| PM7 (futuro, se o piloto pedir) | `migrations/`, `app/repositories/` | Coluna para guardar `Estado` do lead e o nicho por empresa, e campo `whatsapp_nivel` (`docs/integracao-radarlead.md` §4.2) | Código congelado | Não |

## Decisões que precisam do dono

Aceitas pelo dono em 2026-12-22 com a proposta da terceira coluna: D1 a D7, D9 e D10. **D8 continua pendente**: depende da resposta do Pedro à pergunta 3 e só muda a spec 02 (a T1 não grava situação cadastral).

| # | Pergunta | Proposta desta spec |
|---|---|---|
| D1 | Aprovar o CSV atual do RadarLead como entrada principal, sem esperar colunas novas? | Sim |
| D2 | Origem dos contatos da lista. O CSV não diz de onde veio cada e-mail ou telefone. | `E-mail`, `Telefone` e `Telefone 2` entram como `REGISTRY` (a maior parte vem do cadastro; é o rótulo mais cauteloso: pontua menos e mantém a ressalva jurídica do ADR-0005). `WhatsApp` entra como `IMPORT` (no RadarLead essa coluna só é preenchida por fonte externa). Se o Pedro acrescentar `Fonte E-mail`, valor diferente de `Receita Federal` vira `IMPORT`. Alternativa: tudo `IMPORT` até existir coluna de origem |
| D3 | T2 reduzida (leitor da lista + handler real) ou manter o stub da Fase 0 até a Opção A? | T2 reduzida: é pequena, tira o stub e guarda o sinal de domínio |
| D4 | CSV genérico sem RadarLead fica sem registro e encerra como `NOT_IN_REGISTRY`. | Aceitar no piloto (a entrada do piloto é o RadarLead). Se o CSV genérico for usado sozinho, reativar o modo dados abertos ou criar coluna `situacao` no formato genérico (muda README §6.1) |
| D5 | Importar também os leads `indício` e `não achado`? | Sim, todos. O estado é contado no log; filtrar é do operador, antes de exportar no RadarLead |
| D6 | `Nome` (nome de exibição) vai para `trade_name`? | Sim, até existir a coluna `Nome Fantasia` |
| D7 | Leads sem CNPJ são rejeitados (`IMPORT_CNPJ_MISSING`). | Sim (princípio 5 do README: CNPJ é a chave). O piloto mede quantos são |
| D8 | A lista não traz situação cadastral: todo lead com CNPJ é registrado `ACTIVE`, com base no que o código do RadarLead faz. | Aceitar, condicionado à resposta do Pedro à pergunta 3 **antes do piloto** |
| D9 | `cnae_main` e `legal_nature_code` ficam nulos em `registry_records`. | Aceitar: nenhuma trilha os usa no piloto |
| D10 | Sem a contagem de raízes na base inteira, nenhum domínio vira compartilhado pelo cadastro. | Aceitar: o RadarLead já esvazia e-mail de contador e a T3 tem critério próprio |

Consequência de D2 e D3 juntas: o e-mail da lista **não** gera vínculo `IMPORT_EMAIL` na importação (spec 01 R24); o sinal de domínio vai por `registry_records` (spec 02 R20) e a T3 cria o candidato `REGISTRY_EMAIL`. Se o dono escolher manter o stub em D3, a spec 01 R24 volta a propor `IMPORT_EMAIL`.

## Perguntas para o Pedro

Formato de hoje (confirmar o que lemos no código):

1. O CSV de `exportar` é sempre UTF-8 com BOM, separado por vírgula, com as 34 colunas e os títulos acima? Algum nicho muda título ou ordem?
2. `id` é sempre o CNPJ de 14 caracteres quando o lead tem CNPJ? Podemos devolver o resultado usando só o CNPJ?
3. Todo lead **com CNPJ** estava ativo (`situacao_cadastral = '02'`) na base usada? Existe caso de lead exportado com empresa baixada ou inapta?
4. Como você marca `confirmado` e `indício` na coluna `Estado`? Existe outro valor além de `confirmado`, `indício` e `não achado`? E em `Estado WhatsApp`?
5. O que vem na coluna `WhatsApp`: só dígitos, número formatado ou o link `wa.me/...` inteiro?
6. Qual é o formato de `base_cnpj` (a data da base da Receita)? Precisamos do mês (`AAAA-MM`) para o `--snapshot`. Ele aparece no `RESUMO-<UF>.md`; pode ir também no CSV?
7. Para CNPJ alfanumérico, a coluna `CNPJ` sai sem máscara. Isso é intencional?

Colunas que gostaríamos de receber (os títulos são proposta nossa, a confirmar; todas já existem na sua tabela `leads`, menos a última):

8. `Nome Fantasia` (`nome_fantasia`), `CNAE Principal` (`cnae_principal`), `Situação Cadastral` (código da Receita), `Nicho` (`nicho`), `Base CNPJ` (`base_cnpj`).
9. `Fonte E-mail` (`email_fonte`: `Receita Federal` ou a URL/fonte externa).
10. `Fonte Telefone`: hoje você guarda de onde veio cada telefone? Não achamos coluna para isso.

Amostra e volta:

11. Pode gerar um CSV de exemplo com cerca de 50 empresas de um nicho já publicado (por exemplo barbearias de SC), com casos variados: com e sem e-mail, celular e fixo, `confirmado` e `indício`, com `WhatsApp` preenchido, um lead sem CNPJ? Ele fica fora do git, só para conferir o mapeamento.
12. Para devolver o resultado: `externo-importar` aceita um CSV com `cnpj`, `email`, `telefone` e colunas extras de status (`status_email`, `status_telefone`), ou prefere outro formato de volta?
13. Um mesmo CNPJ pode aparecer em dois nichos? Se sim, importamos os dois arquivos e a empresa fica associada ao último; isso atrapalha você?
