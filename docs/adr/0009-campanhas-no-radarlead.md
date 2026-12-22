# ADR-0009 — Campanhas no RadarLead com entrega automática para a validação

> Status: **aceita** (dono, 2026-12-22; C1 a C5 como propostas) · Data: 2026-12-22
> Perguntas para o Pedro seguem abertas e não bloqueiam o passo 1.
> Base: ideia do dono (2026-12-22); leitura do RadarLead no commit `10021ab` (`motor/__main__.py`, `nichos/_modelo.py`, `nichos/barbearias.py`). Nada foi alterado no RadarLead.

## Contexto

O ADR-0008 ligou os dois sistemas por troca de arquivos (Opção B). Alguém roda `radarlead --nicho <slug> exportar --uf <UF>` e depois `import-companies` no nosso lado, à mão.

O dono quer **campanhas**. Uma campanha é uma escolha de CNAEs e de regiões, que podem ser todas. O RadarLead busca as empresas e a lista chega sozinha à nossa aplicação para validar.

**Autorização (2026-12-22):** o Pedro autorizou o projeto a mexer no repositório do RadarLead. Isso derruba a restrição "começar sem tocar no RadarLead" do ADR-0008. Toda mudança lá é feita em ramo próprio e entregue ao Pedro para revisão e merge, como qualquer contribuição a um projeto que é dele.

### Como o RadarLead escolhe empresas hoje

- Um **nicho** é um módulo Python em `nichos/<slug>.py`, com um `PerfilNicho` registrado em `nichos/__init__.py`. Hoje só existe `barbearias`.
- O nicho traz bem mais que CNAEs:
  - um classificador determinístico com termos explícitos e exclusões;
  - a regex SQL;
  - a compatibilidade de site;
  - as consultas ao Google Places e as tags do OpenStreetMap;
  - os padrões de revisão humana.
- Criar um nicho é trabalho de código (`docs` do RadarLead: guia de nichos).
- A região é escolhida no comando: `porta1 --uf SC PR`. Sem `--uf`, a busca cobre o Brasil.

Consequência: uma campanha com **qualquer** lista de CNAEs não cabe num nicho existente. Ela precisa de um perfil genérico, só por CNAE, sem o classificador fino do nicho.

## Decisão (proposta)

### 1. Campanha no RadarLead

Uma campanha tem estes campos:

| Campo | Conteúdo |
|---|---|
| `slug` | identificador da campanha |
| `nome` | nome legível |
| `cnaes` | lista de CNAEs de 7 dígitos, principal ou secundário |
| `ufs` | lista de UFs, ou "todas" |
| `municipios` | opcional |
| `teto_empresas` | por execução |
| `repeticao` | `uma_vez` ou `semanal` |

- **Perfil genérico por CNAE:** o lead entra se o CNAE principal ou secundário estiver na lista. Não há classificador por vocabulário, então o `Estado` da empresa sai como `indício`, salvo prova vinda de outra fonte.
- Se a campanha usar o CNAE de um nicho já existente, ela pode usar o perfil desse nicho.
- A campanha reusa as portas que o RadarLead já tem: `porta1` (base da Receita) e o enriquecimento de contatos.
- A exportação usa o **mesmo CSV de 34 colunas** do ADR-0008. Nada muda no formato que a T1 já lê.

### 2. Identificação da campanha no arquivo

O arquivo segue a regra de nome `campanha-<slug>-<UF>-<AAAAMMDD>.csv`. O identificador vai **só no nome do arquivo**, para não mudar o cabeçalho que a T1 reconhece. A tabela `imports` já guarda o nome do arquivo.

### 3. Entrega automática por pasta

- O RadarLead grava o CSV pronto numa pasta de entrega na VPS. Para que um arquivo pela metade nunca seja lido, ele escreve primeiro um `.part` e depois renomeia.
- Do nosso lado, um job do trabalhador olha a pasta e chama `import_companies` para cada arquivo novo. O job move o arquivo para `processados/` ou `falhos/`.
- Reenvio é seguro: o mesmo arquivo devolve a importação anterior (spec 01, R13: mesmo SHA-256, mesma importação), e o mesmo CNPJ atualiza a empresa em vez de duplicar.

### 4. Teto de custo

- O `teto_empresas` limita o que o RadarLead exporta por execução.
- Do nosso lado, a validação paga continua passando pela estimativa e pela aprovação que já existem no README antes de qualquer job pago. Uma campanha nunca dispara gasto sozinha.

## Alternativas consideradas

| Alternativa | Por que não agora |
|---|---|
| A campanha mora no nosso projeto e chama o RadarLead | O RadarLead é quem conhece a base da Receita e as portas de busca. Duplicaria a etapa 1 |
| O RadarLead chama a nossa API (push) | Exige endpoint novo e autenticação entre sistemas. Vale depois do piloto (passo 3 abaixo) |
| Mesmo PostgreSQL (Opção A do ADR-0008) | Continua sendo o passo depois do piloto, com ADR próprio |
| Uma coluna `campanha` no CSV | Muda o cabeçalho de 34 colunas que a T1 reconhece. O nome do arquivo basta no começo |

## Consequências

- **Do lado do RadarLead, trabalho nosso, com revisão do Pedro:**
  - modelo de campanha;
  - perfil genérico por CNAE;
  - comando `campanha rodar <slug>`;
  - exportação com o nome novo;
  - gravação atômica na pasta de entrega;
  - agendamento semanal.
- **Do nosso lado:**
  - um job que observa a pasta. É componente novo, então precisa de spec, ou de emenda à spec 01, aprovada pelo dono antes do código.
  - Relatório por campanha ("a campanha X trouxe N empresas, M validadas"). Sem tabela nova, sai do nome do arquivo em `imports.filename`. Uma tabela `campaigns` fica para depois e precisa de pedido em `migrations/`.
- **Volume:** todos os CNAEs escolhidos em todas as UFs pode passar de centenas de milhares de empresas. O teto e a estimativa antes do job pago são obrigatórios.
- **Infraestrutura:** a entrega por pasta supõe os dois sistemas na mesma VPS, ou uma pasta compartilhada entre eles. Isso depende do IP da VPS.

## Plano em passos

1. **RadarLead:** campanha, perfil genérico e exportação com o nome da campanha. A importação continua manual. Já dá para testar com a T1 pronta.
2. **Entrega automática:** pasta na VPS, mais o job observador do nosso lado (spec nova).
3. **Depois do piloto:** push pela API ou Opção A, e o painel por campanha.

## Decisões que precisam do dono

| # | Pergunta | Proposta |
|---|---|---|
| C1 | A campanha roda uma vez ou se repete? | As duas, pelo campo `repeticao`. Na semanal, só empresas novas ou alteradas desde a última execução |
| C2 | Teto padrão por execução | 5.000 empresas |
| C3 | Lead sem CNPJ entra na campanha? | Entra no CSV, como hoje. A T1 já rejeita a linha sem derrubar o lote |
| C4 | Onde fica a definição da campanha | Arquivo YAML em `campanhas/` no RadarLead, versionado. Interface só depois |
| C5 | O passo 1 começa antes da VPS? | Sim. Ele roda local, nas duas máquinas |

## Perguntas para o Pedro

1. Uma campanha genérica por CNAE (sem o classificador fino do nicho) é aceitável para a qualidade que você espera dos leads?
2. A `porta1` aguenta rodar todas as UFs de uma vez para vários CNAEs, em tempo e memória? Existe limite conhecido?
3. Ramo e revisão: você prefere receber a mudança como ramo no seu repositório ou como patch?

## Emenda (2026-12-22): entrega pela API, sem pasta

Aprovada pelo dono junto com o plano da tela de campanhas do RadarLead (`docs/planos/campanhas-tela.md`, no ramo `campanhas-tela` do RadarLead). Substitui o passo 2 acima.

- **Entrega:** o serviço `campanhas` do RadarLead chama `POST /api/v1/imports` com o CSV (partes de até 9 MiB, abaixo do limite de 10 MiB) e depois `POST /api/v1/jobs` com `Idempotency-Key: radarlead:<import_id>`. A deduplicação é pelo sha256 do arquivo, que a T1 já faz. Não há job observador de pasta, nem componente novo do nosso lado.
- **Só etapas gratuitas** no job enviado automaticamente (orçamento `0.00`). A passada paga continua manual, depois da estimativa.
- **Chave:** a mesma `API_KEY` da nossa API, num secret do RadarLead (`runtime/secrets/leadbr_api_key.txt`), copiado no servidor sem passar por conversa ou log.
- **Rede:** os dois sistemas na mesma VPS. A rede Docker externa `leadbr_radarlead` liga só a nossa `api` (alias `leadbr-api`) ao serviço `campanhas` do RadarLead. O `worker` e o `postgres` não entram nela (ADR-0006). O arquivo `compose.radarlead.yaml` acrescenta a rede; o `compose.yaml` de desenvolvimento não muda.
