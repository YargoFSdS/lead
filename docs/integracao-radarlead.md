# Integração com o RadarLead — nosso projeto como segunda etapa

> Data: 2026-12-21 · Base: leitura do repositório `radarlead` (commit `10021ab`, 106 arquivos) e das specs deste projeto.
> Status: proposta para os dois sócios decidirem. Nada foi alterado no RadarLead.

## 1. O que o RadarLead já faz

O RadarLead é uma plataforma local em Python 3.11 (Flask, psycopg síncrono, unittest), com três partes:

| Parte | O que faz | Onde |
|---|---|---|
| Base nacional da Receita | Baixa os 37 ZIPs mensais, monta à parte, valida e troca de forma atômica (`cnpj_novo → cnpj_atual → cnpj_anterior`), com histórico. ~73,8 milhões de estabelecimentos no PostgreSQL 18 | `cnpj/` (`cnpj executar`) |
| Motor multi-nicho | **Porta 1:** recorte da Receita por CNAE, UF, porte etc. **Porta 2:** coleta de sites (respeita `robots.txt`), OpenStreetMap, Google Places e CSV externo. **Cruzamento:** classifica cada empresa em `confirmado` / `indício` / `não achado`. **Auditoria:** 9 regras (zero CPF, telefone/e-mail de contador etc.) que bloqueiam exportação e publicação | `motor/`, `nichos/` |
| Interface web + CRM | Busca cadastral, ficha, listas, funil, notas, lembretes, CSV. Lê o PostgreSQL só com `cnpj_reader`; CRM em `workspace.sqlite` | `cnpj/web.py`, `cnpj/workspace*.py` |

O motor publica o resultado no schema **`radar_enriquecimento`** (tabelas `publicacoes`, `leads`, `evidencias`), isolado da troca mensal, e a interface o lê em modo *fail-open* (se o schema não existir, a tela continua funcionando).

### Como ele trata e-mail, telefone e WhatsApp hoje

| Campo | Origem | O que "confirmado" significa lá |
|---|---|---|
| `email_limpo`, `email_estado` | Principalmente o e-mail do **cadastro da Receita** (`e.email`); também e-mails extraídos dos sites (inclui decodificação do *email-protection* do Cloudflare) | Sintaxe válida, sem erro de digitação no domínio e sem padrão de contador (mesmo e-mail ou domínio em mais de 3 empresas). **Não há consulta de DNS/MX nem verificação de entregabilidade**: `email_mx_ok` só é copiado de um mapa pré-coletado, quando existe |
| `telefone_limpo`, `telefone_tipo` | Telefones 1 e 2 do **cadastro da Receita** | Validação própria por regex (10/11 dígitos, DDD, sequências falsas), escolhe celular antes de fixo, descarta telefone de contador |
| `whatsapp`, `whatsapp_estado` | Link `wa.me` / `api.whatsapp.com` no site → `confirmado`. Celular da Receita → `indício` (`whatsapp_fonte = receita_celular`) | "Confirmado" = a empresa publicou o link no site. Nenhuma checagem de que o número existe no WhatsApp |

**Conclusão:** o RadarLead é forte em **descobrir e qualificar** empresas por nicho. A lacuna real está em **validar tecnicamente** os contatos que ele entrega: DNS/MX, catch-all, entregabilidade, telefone pela regra oficial de numeração, deduplicação e supressão por valor, com custo controlado e rastreável. É exatamente o miolo do nosso projeto (T6, T7, T8).

## 2. Sobreposição: o que não precisamos construir

| Nossa trilha | No RadarLead | Proposta |
|---|---|---|
| T2 Receita (carga dos dados abertos) | Base nacional completa, atualizada todo dia às 02:00, com histórico | **Não construir.** Ler `cnpj_atual` com um papel somente leitura. Situação cadastral, CNAE e domínio de e-mail vêm de lá |
| T4 Crawler e extração | `motor sites` + `enriquecer.py` + `web_coleta.py` | **Não construir no MVP.** Consumir os contatos já coletados. Nosso fetcher seguro contra SSRF continua valendo para quando houver crawl próprio (fase 2) |
| T3 Descoberta de domínio | Cruzamento com CNPJ exato no site, domínio próprio, nome + município | **Adiar.** Útil depois, para os leads `não achado` do RadarLead (busca paga + matcher) |
| T1 Ingestão CSV | Exportação CSV/JSON e schema `radar_enriquecimento` | **Trocar:** a entrada principal passa a ser o schema publicado; o CSV fica como alternativa |
| T5 Classificação por departamento | Não existe | Manter (barato, sem custo de API) |
| T6 Validação de e-mail e telefone | Só sintaxe e regex | **Núcleo do produto** |
| T7 Worker e orçamento | Não existe (motor síncrono por comando) | Manter |
| T8 API, exportação e supressão | CSV com proteção de fórmula; sem supressão por valor | Manter, com publicação de volta para o RadarLead |

O MVP encolhe de 8 trilhas para 5 (T1 adaptada, T5, T6, T7, T8), e ganhamos uma base da Receita mantida de graça.

## 3. Como encaixar: arquitetura proposta

```mermaid
flowchart LR
    subgraph RL[RadarLead]
      R[(cnpj_atual)] --> M[motor: porta1 → sites → cruzar → auditar]
      M -->|publicar-web| E[(radar_enriquecimento.leads)]
      UI[Web UI + CRM]
    end
    subgraph LI[Lead Intelligence BR - validação]
      I[T1' ingestão do schema] --> W[T7 worker + orçamento]
      W --> V[T6 DNS/MX · verificação paga · telefone]
      V --> S[(radar_validacao)]
      S --> X[T8 API / CSV / supressão]
    end
    E -->|leitura: validacao_reader| I
    R -->|leitura: situação cadastral| I
    S -->|leitura fail-open: cnpj_reader| UI
```

**Opção recomendada (A): mesmo PostgreSQL, schemas separados**, seguindo o padrão que o RadarLead já usa para enriquecimento:

1. Nosso serviço lê `radar_enriquecimento.leads` e `cnpj_atual` com um papel novo **`validacao_app`**: `SELECT` nesses dois schemas e dono só do seu próprio schema.
2. Grava tudo no schema **`radar_validacao`** (as tabelas da nossa spec 00, prefixadas pelo schema), nunca nos schemas do RadarLead.
3. Expõe uma **view estável de contrato** para o RadarLead ler com `cnpj_reader`:

```sql
-- radar_validacao.v_contatos_validados  (contrato de leitura para o RadarLead)
cnpj            text        -- 14 posições, formato alfanumérico preservado
tipo            text        -- 'email' | 'telefone'
valor           text        -- normalizado (e-mail minúsculo; telefone E.164)
origem          text        -- 'receita' | 'site' | 'externo' (copiado do RadarLead)
status          text        -- email: DELIVERABLE, UNDELIVERABLE, CATCH_ALL, UNKNOWN, DOMAIN_INVALID, SYNTAX_INVALID, NOT_CHECKED
                            -- telefone: FORMAT_VALID, INVALID, UNKNOWN
linha           text        -- telefone: MOBILE, FIXED_LINE, TOLL_FREE, UNKNOWN
whatsapp_nivel  text        -- 'link_publicado' | 'celular_valido' | 'nenhum' (ver §4.2)
suprimido       boolean
verificado_em   timestamptz
valido_ate      timestamptz
```

4. A interface do RadarLead acrescenta um filtro ("e-mail entregável", "telefone válido") e uma coluna na ficha, com *fail-open*: sem o schema, nada quebra. É a mesma técnica de `cnpj/enriquecimento.py`.

**Opção B (para começar já, sem tocar no RadarLead): troca de arquivos.** `radarlead exportar` gera CSV/JSON → nosso `POST /imports` (formato de importação estendido com `origem`, `nicho`, `lead_id`) → nosso `POST /exports` devolve CSV com o status por contato → o RadarLead importa com `externo-importar`. Serve para o piloto; a opção A vem depois.

**Por que não uma chamada HTTP do motor para a nossa API:** o motor é síncrono e roda por comando, e a validação paga é lenta e tem orçamento. Acoplar os dois por banco ou arquivo mantém cada um independente e permite que um fique fora do ar sem derrubar o outro.

### Chave de integração

`(cnpj, tipo, valor_normalizado)`. O mesmo e-mail em vários leads ou nichos é verificado **uma vez** (`contact_checks` por `value_hash`), que é a maior economia: o RadarLead já mostra que contadores repetem o mesmo contato em dezenas de empresas.

### Ciclo

1. O RadarLead publica ou republica um nicho (`publicacoes.versao` muda).
2. Nosso worker detecta a versão nova e cria um job **gratuito** (sintaxe, DNS/MX, telefone) para os contatos novos ou vencidos.
3. `POST /jobs` com `estimate_only` mostra o custo da passada paga; um sócio aprova; o job pago roda só no resíduo.
4. A view se atualiza; o RadarLead mostra os novos status na próxima leitura.

## 4. Decisões que os sócios precisam tomar

### 4.1 Contatos vindos do cadastro da Receita — **decidido (ADR-0005)**

O dono removeu a trava: e-mail e telefones 1 e 2 da Receita são lidos, validados e exportados com `origin = REGISTRY`. Isso casa com o que o RadarLead já entrega. A avaliação jurídica da operação continua pendente (README §4).

### 4.2 "Validar WhatsApp"

Nosso README proíbe consultar presença em aplicativos de mensagem. Não existe, na API oficial do WhatsApp Business, uma consulta pública de "este número tem WhatsApp"; as ferramentas que fazem isso usam automação não oficial, violam os termos da Meta e arriscam banimento dos números usados. Proposta: **não verificar existência**, e entregar um **nível de evidência** honesto:

| `whatsapp_nivel` | Regra |
|---|---|
| `link_publicado` | A empresa publicou `wa.me` ou `api.whatsapp.com` no próprio site, e o número do link é celular válido pelo `phonenumbers` |
| `celular_valido` | Número é celular brasileiro válido (E.164, DDD existente, plano de numeração), sem link publicado. Possível WhatsApp, não confirmado |
| `nenhum` | Fixo, inválido ou ausente |

Se os sócios quiserem verificação real de presença no futuro, isso exige ADR próprio, provedor contratado com termos que permitam o uso e o parecer jurídico.

### 4.3 E-mail protegido pelo Cloudflare — **decidido (ADR-0005)**

Desofuscação liberada e marcada com `deobfuscated = true`; e-mail com cara de pessoa física é guardado com `looks_personal = true`. O que o RadarLead já coletou é aceito sem descarte.

### 4.4 Infraestrutura

Os dois sistemas no **mesmo servidor e no mesmo PostgreSQL 18**, cada um com seu papel e seu schema. Nosso `compose.yaml` deixa de ter Postgres próprio em produção e aponta para o do RadarLead (em desenvolvimento e testes, continuamos com o Postgres de teste isolado).

## 5. O que muda nos nossos documentos

| Documento | Mudança |
|---|---|
| README §1, §3, §4, §6, §16 | Posicionar o produto como etapa de validação do RadarLead; T2 vira leitura de `cnpj_atual`; T3 e T4 vão para a fase 2; decisões 4.1–4.4 |
| ADR-0005 | Registrar a integração (opção A, piloto com B) e as decisões 4.1–4.4 |
| Spec 00 | Schema `radar_validacao`, papel `validacao_app`, view `v_contatos_validados`, `ContactOrigin` com `RECEITA`/`SITE`/`EXTERNO`, campo `whatsapp_nivel` |
| Spec 01 | Nova entrada: ingestão de `radar_enriquecimento.leads` por `versao` de publicação; CSV estendido |
| Spec 02 | Substituída por um leitor de `cnpj_atual` (situação cadastral) |
| Specs 03, 04 | Marcadas como fase 2 |
| Spec 06 | `whatsapp_nivel`; e-mails de origem `receita` |
| Spec 08 | View de contrato, regra de exportação por origem |
| Spec 09 | Piloto com um nicho real do RadarLead (ex.: barbearias de uma UF) |

## 6. Próximo passo sugerido

1. Os sócios decidem 4.2 e 4.4 (4.1 e 4.3 já decididas no ADR-0005).
2. Um agente `planejador` (fable) escreve o ADR-0005 e reescreve as specs afetadas; `auditor-specs` confere.
3. Piloto pela opção B com um nicho já publicado, para medir quantos contatos o RadarLead entrega por empresa, quantos vêm da Receita e quanto custa a passada paga.
4. Opção A depois do piloto, com o Pedro acrescentando o filtro e a coluna na interface do RadarLead.
