# Plano — Campanhas no RadarLead (ADR-0009, passo 1)

> Base: `docs/adr/0009-campanhas-no-radarlead.md` (C1–C5 aceitas pelo dono em 2026-12-22) e `docs/adr/0008-radarlead-como-entrada-da-t1.md` · Planejador: fable · Data: 2026-12-22 · Status: aprovado pelo dono em 2026-12-22 (D1–D8 como propostas; P1 seguir com a proposta, revisão do Pedro no ramo); P2–P6 seguem a proposta até o Pedro responder
> Repositório alvo: `/home/usuario/Documentos/radarlead` (commit `10021ab`, ramo `main`). Nada foi alterado lá. Este plano faz o papel de spec: as regras `R#` abaixo são o contrato das tarefas.

## Resumo

O passo 1 cria, dentro do RadarLead, a campanha definida em arquivo, um perfil genérico por CNAE e o comando `radarlead campanha listar | validar <slug> | rodar <slug>`. O `rodar` reusa a Porta 1 e o cruzamento com o mapa local e grava o mesmo CSV de 34 colunas, com o nome `campanha-<slug>-<UF>-<AAAAMMDD>.csv`. São 11 tarefas: testes de aceitação vermelhos → cinco peças independentes → perfil e exportação → orquestração → CLI → documentação. A importação do nosso lado continua manual e a T1 não muda (spec 01, linha 501: "a T1 não interpreta o nome").

Fora do escopo: pasta de entrega e escrita `.part`, job observador, agendador semanal, API, interface, JSON/XLSX/RESUMO por campanha, Porta 2 (sites, OSM, Places) para campanhas.

## O que li no RadarLead e pesa no desenho

| Fato | Onde | Consequência |
|---|---|---|
| Testes são `unittest`, offline, com fakes (`_FakePGConn`, `_linha_lead` em `testes/test_motor_pipeline.py`). Não há pytest nem BDD | `README.md`, `testes/` | Casos escritos como `unittest.TestCase` |
| Não há PyYAML. `requires-python >= 3.11`, então `tomllib` existe | `pyproject.toml`, `requirements.txt` | D1: TOML em vez de YAML |
| `motor/` não pode importar `nichos` (só `__main__.py`) nem conter palavra de nicho | `testes/test_nichos_generico.py`, `TestGuardaArquiteturalMotor` | O registro de nichos entra por parâmetro |
| Regra 7 da auditoria dá **erro** para lead via CNAE secundário que não seja `confirmado` | `motor/auditoria.py`, linhas 339–369 | O perfil genérico (secundário = `indício`) quebra a auditoria. P1 |
| `executar_porta1` guarda todas as candidatas de todas as UFs em memória antes de gravar, e não tem limite | `motor/receita.py`, `executar_porta1` | Guarda de volume antes de extrair (R6) |
| `salvar_leads` nunca apaga; `atualizado_em` é regravado a cada Porta 1 | `motor/banco.py` | Só exportar o que a Porta 1 desta execução viu (R8) |
| `Fonte` traz o mês da base e `Atualizado Em` muda a cada rodada | `motor/receita.py`, `montar_registros` | Ficam fora da comparação "alterada" (R9) |
| Lead sem CNPJ só nasce na Porta 2 (`ext:<fonte>:<id>`) | `motor/cruzamento.py` | C3 vale por não filtrar; no passo 1 nenhum caminho de campanha cria esse lead |
| Há índice `(uf, cnae_principal)` em `estabelecimentos` | `cnpj/leiaute.py`, linha 246 | A contagem da guarda de volume é barata |

## Regras

**Definição**
- **R1.** A campanha é o arquivo `campanhas/<slug>.toml` na raiz do RadarLead. Arquivo que começa com `_` é ignorado. Campos:

| Campo | Regra |
|---|---|
| `slug` | obrigatório; igual ao nome do arquivo; `^[a-z0-9][a-z0-9_-]*$`; até 40 caracteres |
| `nome` | obrigatório; texto não vazio |
| `cnaes` | obrigatório; lista não vazia de **textos**; `limpar_cnae` e depois 7 dígitos; repetido é removido mantendo a ordem; número inteiro é erro |
| `ufs` | obrigatório; o texto `"todas"` ou lista não vazia de siglas de `banco.UFS_BRASIL` (aceita minúsculas) |
| `municipios` | opcional; lista de `"Nome/UF"`; a UF tem de estar em `ufs`; com `municipios`, toda UF de `ufs` precisa de ao menos um município |
| `teto_empresas` | opcional; inteiro ≥ 1; padrão 5000; `true`/`false` é erro |
| `repeticao` | obrigatório; `"uma_vez"` ou `"semanal"` |
| `perfil_nicho` | opcional; slug de um nicho registrado (R4) |

  Chave desconhecida é erro.
- **R2.** A validação junta todos os erros num único `ValueError("Campanha inválida ('<slug>'): e1; e2")`, no estilo de `PerfilNicho.validar`.

**Perfil**
- **R3.** Perfil genérico (`perfil_nicho` ausente): `slug = "campanha-<slug>"`, `cnaes_principais = cnaes_secundarios = cnaes`, `sql_regex_secundario = ""`, `nome_singular = "Empresa"`, `nome_plural = "Empresas"`, `titulo_planilha = nome`, `secundario_sem_prova_explicita = True`. O classificador:
  - CNAE principal na lista → `entra`, `via_cnae = "principal"`, `estado = "indício"`, `prova = "CNAE XXXX-X/XX principal (campanha <slug>)"`;
  - senão, primeiro CNAE da campanha presente nos secundários (separados por `[,;\s]+`) → `via_cnae = "secundario"`, `estado = "indício"`, `prova = "CNAE XXXX-X/XX secundário (campanha <slug>)"`;
  - senão → `entra = False`, `motivo_fora = "sem CNAE da campanha"`.
  `site_compativel` genérico: domínio de contador → `False`; `cnpj_confirmado` → `True`; palavra do nome com 4+ letras dentro do domínio → `True`; senão `False`. O `confirmado` vindo de outra fonte continua valendo pela hierarquia de `salvar_leads`.
- **R4.** Perfil de nicho, só quando o arquivo pede (`perfil_nicho = "barbearias"`): o nicho tem de existir e todo CNAE da campanha tem de estar em `nicho.todos_cnaes`; o perfil é `dataclasses.replace(nicho, slug="campanha-<slug>")`. Não é automático porque o classificador do nicho é mais estreito que o CNAE (o de barbearias descarta salões do mesmo 9602-5/01): quem pediu o CNAE inteiro receberia menos empresas sem saber. Sem `perfil_nicho`, se algum CNAE pertence a um nicho, `validar` e `rodar` mostram um **aviso** sugerindo o campo.

**Execução**
- **R5.** Banco da campanha: `<RADAR_DADOS>/campanhas/<slug>.sqlite` (`--banco` troca). Saída: `<RADAR_DADOS>/exportacoes/campanha-<slug>/` (`--saida` troca).
- **R6.** Guarda de volume, antes da Porta 1: conta estabelecimentos ativos por CNAE **principal** nas UFs da campanha. Acima de 300.000, ou se a contagem falhar, aborta com código 1 e a contagem por UF; `--forcar-volume` segue adiante.
- **R7.** Uma chamada a `receita.executar_porta1(conn, perfil, ufs=<UFs>, retomar=False, verificar_contadores=<não --sem-contadores>)` e depois `receita.cruzar_mapa_local(conn, perfil)`, que não faz nada se o arquivo não existir. `--sem-porta1` pula R6 e R7 e exporta o que já está no banco.
- **R8.** Selecionáveis: `nicho = perfil.slug`, UF em `ufs`, município na lista quando houver (comparação por `texto.dobrar` do nome, mais a UF) e, quando a Porta 1 rodou, `porta_origem <> 'porta1_receita' OR atualizado_em >= <início da execução>`. Lead sem CNPJ não é filtrado (C3).
- **R9.** Impressão do lead: SHA-256 dos valores, já formatados como no CSV, das colunas `Nome`, `Razão Social`, `CNPJ`, `UF`, `Município`, `Estado`, `Telefone`, `Tipo Tel`, `Telefone 2`, `WhatsApp`, `Estado WhatsApp`, `E-mail`, `Tipo E-mail`, `Site`, unidos por `\x1f`. Pendente:
  - `uma_vez`: todo selecionável;
  - `semanal`: sem entrega registrada (nova) ou com impressão diferente da última entrega (alterada).
- **R10.** Teto: os primeiros `teto_empresas` pendentes na ordem de riqueza que o `exportar` já usa (confirmados e mais completos primeiro), num corte único para todas as UFs. O resumo informa `universo`, `pendentes`, `exportados` e `fora_pelo_teto`.
- **R11.** Antes de gravar, roda `auditoria.auditar(conn, perfil, salvar=True)`. CPF detectado bloqueia com `RuntimeError`, salvo `--forcar` (mesma regra de `exportar_tudo`).
- **R12.** Um arquivo por UF com ao menos um lead: `<saida>/campanha-<slug>-<UF>-<AAAAMMDD>.csv`, data em `America/Sao_Paulo`, escrito pela mesma função do `exportar` (BOM, vírgula, CRLF, 34 colunas, neutralização de fórmula). Se algum arquivo de destino já existir, aborta antes de escrever qualquer um, salvo `--sobrescrever`. Zero leads: nenhum arquivo, código 0.
- **R13.** Depois de todos os arquivos gravados, numa transação: uma linha em `campanha_execucoes` e upsert em `campanha_entregas` para cada lead exportado. Falha antes disso não registra nada.
- **R14.** `uma_vez` com execução já registrada: código 1, mensagem com a data, nada é escrito; `--refazer` roda de novo. `semanal` nunca bloqueia; quem dispara é o operador (sem agendador no passo 1).
- **R15.** Códigos de saída, como no resto da CLI: 0 certo; 2 erro de uso, arquivo inválido ou campanha inexistente; 1 erro de execução. `campanha validar` e `campanha listar` não abrem PostgreSQL.
- **R16.** `motor/` continua sem importar `nichos` e sem palavra de nicho; o CSV de `radarlead --nicho <slug> exportar` não muda um byte.

## Desenho

Novos, no RadarLead:

| Arquivo | Conteúdo |
|---|---|
| `campanhas/_modelo.toml` | exemplo comentado (ignorado pela listagem) |
| `motor/campanha.py` | `Campanha` (dataclass congelada), `validar_dados`, `ler_campanha`, `listar_campanhas`, `pasta_campanhas`, `caminho_banco_campanha` |
| `motor/perfil_campanha.py` | `montar_perfil`, `avisos_de_nicho` |
| `motor/campanha_estado.py` | tabelas `campanha_execucoes` e `campanha_entregas`, `impressao`, leitura e gravação |
| `motor/campanha_volume.py` | `estimar_universo`, `LIMITE_UNIVERSO_PADRAO = 300_000` |
| `motor/campanha_exportar.py` | `selecionar`, `exportar_campanha` |
| `motor/campanha_execucao.py` | `rodar_campanha` (orquestra R5–R14) |
| `testes/apoio_campanha.py`, `testes/test_campanha_*.py` | apoio e testes |
| `docs/guia-campanhas.md` | guia de uso |

Alterados: `motor/nicho.py` (um campo), `motor/auditoria.py` (regra 7), `motor/exportar.py` (três nomes públicos), `motor/__main__.py` (subcomando), `README.md`, `CHANGELOG.md`. Sem dependência nova; `pyproject.toml` e `requirements.txt` não mudam (com D1 = TOML).

Assinaturas fixadas (as tarefas se encaixam por elas):

```python
# motor/campanha.py
@dataclass(frozen=True)
class Campanha:
    slug: str; nome: str; cnaes: tuple[str, ...]; ufs: tuple[str, ...]      # "todas" vira as 27 UFs
    municipios: tuple[tuple[str, str], ...]                                 # (nome dobrado, UF)
    teto_empresas: int; repeticao: str; perfil_nicho: str | None
    todas_ufs: bool
def validar_dados(dados: Mapping[str, Any], *, slug_arquivo: str) -> Campanha: ...
def pasta_campanhas() -> Path: ...                         # banco.RAIZ / "campanhas"
def ler_campanha(slug: str, pasta: Path | None = None) -> Campanha: ...   # FileNotFoundError | ValueError
def listar_campanhas(pasta: Path | None = None) -> tuple[list[Campanha], list[tuple[str, str]]]: ...  # (válidas, [(arquivo, erro)])
def caminho_banco_campanha(slug: str) -> Path: ...         # banco.dados_dir() / "campanhas" / f"{slug}.sqlite"

# motor/perfil_campanha.py
def montar_perfil(campanha: Campanha, nichos: Mapping[str, PerfilNicho]) -> PerfilNicho: ...   # ValueError em R4
def avisos_de_nicho(campanha: Campanha, nichos: Mapping[str, PerfilNicho]) -> list[str]: ...

# motor/exportar.py (acréscimos)
ORDEM_RIQUEZA_SQL = _ORDEM_RIQUEZA_SQL
linha_csv = _linha_csv
def escrever_csv(caminho: Path, leads: Iterable[Mapping[str, Any]]) -> int: ...   # usado também por _exportar_uf_csv_json

# motor/campanha_estado.py
COLUNAS_IMPRESSAO: tuple[str, ...]
def garantir_esquema(conn) -> None: ...
def impressao(linha: Sequence[Any], titulos: Sequence[str]) -> str: ...
def ultima_execucao(conn, campanha: str) -> dict[str, Any] | None: ...
def carregar_entregas(conn, campanha: str) -> dict[str, str]: ...          # lead_id -> impressão
def registrar_execucao(conn, campanha: str, *, resumo: Mapping[str, Any], entregas: Mapping[str, str]) -> int: ...

# motor/campanha_volume.py
def estimar_universo(pg_conn, cnaes: Sequence[str], ufs: Sequence[str]) -> dict[str, int]: ...   # UF -> quantidade

# motor/campanha_exportar.py
def selecionar(conn, perfil, campanha, *, visto_desde: str | None, entregas: Mapping[str, str]) -> dict[str, Any]: ...
    # {"leads": [...], "impressoes": {id: hash}, "universo": int, "pendentes": int, "fora_pelo_teto": int}
def exportar_campanha(conn, perfil, campanha, *, pasta_saida: Path, hoje: date, visto_desde: str | None,
                      forcar: bool = False, sobrescrever: bool = False) -> dict[str, Any]: ...

# motor/campanha_execucao.py
def rodar_campanha(conn, campanha, perfil, *, pasta_saida: Path, hoje: date | None = None,
                   com_porta1: bool = True, verificar_contadores: bool = True, refazer: bool = False,
                   forcar: bool = False, forcar_volume: bool = False, sobrescrever: bool = False,
                   limite_universo: int = LIMITE_UNIVERSO_PADRAO,
                   pg_conn_factory: Callable[[], Any] | None = None,
                   avisar: Callable[[str], None] = print) -> dict[str, Any]: ...
```

SQL da estimativa (o apelido `total_estimado` é obrigatório: os fakes dos testes existentes reconhecem `count(*) as n` como a consulta de unidades):

```sql
SELECT uf, count(*) AS total_estimado
FROM estabelecimentos
WHERE situacao_cadastral = '02' AND uf = ANY(%(ufs)s) AND cnae_principal = ANY(%(cnaes)s)
GROUP BY uf
```

Tabelas no SQLite da campanha (criadas por `garantir_esquema`, fora de `banco.ESQUEMA`):

```sql
CREATE TABLE IF NOT EXISTS campanha_execucoes (
  id INTEGER PRIMARY KEY AUTOINCREMENT, campanha TEXT NOT NULL, iniciado_em TEXT NOT NULL,
  concluido_em TEXT NOT NULL, base_cnpj TEXT, repeticao TEXT NOT NULL, teto INTEGER NOT NULL,
  universo INTEGER NOT NULL, exportados INTEGER NOT NULL, fora_pelo_teto INTEGER NOT NULL,
  arquivos_json TEXT NOT NULL DEFAULT '[]');
CREATE TABLE IF NOT EXISTS campanha_entregas (
  campanha TEXT NOT NULL, lead_id TEXT NOT NULL, impressao TEXT NOT NULL,
  execucao_id INTEGER NOT NULL, entregue_em TEXT NOT NULL, PRIMARY KEY (campanha, lead_id));
```

CLI: `radarlead [--banco X] campanha listar [--campanhas PASTA]`, `campanha validar <slug> [--campanhas PASTA]`, `campanha rodar <slug> [--campanhas PASTA] [--saida PASTA] [--sem-porta1] [--sem-contadores] [--refazer] [--forcar] [--forcar-volume] [--sobrescrever]`.

## Convenções para o implementador

1. Trabalhe só em `/home/usuario/Documentos/radarlead`, no ramo `campanhas-passo1` criado a partir de `main` (`10021ab`). Um commit por tarefa; sem `push` e sem merge: o ramo vai para a revisão do Pedro.
2. Idioma do código e dos testes: português, como o projeto. Estilo: `unittest.TestCase`, `tempfile.TemporaryDirectory`, nada de rede nem de PostgreSQL real. Reuse `_FakePGConn` e `_linha_lead` com `from test_motor_pipeline import ...` (veja o cabeçalho de `testes/test_nichos_generico.py`).
3. Teste primeiro: escreva os casos da tarefa, veja falhar, depois o código.
4. `ALVO` = `.venv/bin/python -m unittest discover -s testes -p "test_campanha*.py" -v`. `TUDO` = `.venv/bin/python -m unittest discover -s testes && .venv/bin/python scripts/verificar_seguranca.py`. Os dois rodam de dentro de `/home/usuario/Documentos/radarlead`. Em toda tarefa a suíte que já existia tem de continuar verde.
5. Não edite `motor/receita.py`, `motor/banco.py`, `nichos/` nem os testes existentes. Se parecer necessário, pare e reporte.
6. Nunca ponha e-mail, telefone ou nome de sócio em mensagem de log ou de erro.

## Tarefas

### RC-01 — Ramo, linha de base e testes de aceitação vermelhos
- **Regras:** R5, R7, R8, R10, R12, R13, R14, R15, C3
- **Casos** (`testes/test_campanha_aceitacao.py`, todos por `cli.main([...])` com `--campanhas`, `--saida`, `--banco` em pasta temporária e `mock.patch.object(receita, "conectar_pg", ...)` devolvendo `_FakePGConn`):
  - `test_rodar_gera_csv_de_34_colunas_com_nome_da_campanha`: 3 estabelecimentos de SC (principal, secundário, sem CNAE) → código 0; existe `campanha-teste-SC-<AAAAMMDD>.csv`; começa com BOM; cabeçalho igual a `[t for _, t in exportar.CSV_COLUNAS]`; 2 linhas; `Estado` = `indício` nas duas
  - `test_rodar_respeita_teto`: `teto_empresas = 1` → 1 linha; a saída cita `fora_pelo_teto`
  - `test_uma_vez_recusa_segunda_execucao_sem_refazer`: segunda chamada → código 1; arquivo intocado
  - `test_semanal_segunda_execucao_so_traz_novas_e_alteradas`: segunda rodada com 1 empresa nova e 1 telefone trocado, `hoje` diferente → arquivo novo com 2 linhas
  - `test_lead_sem_cnpj_entra_no_csv`: lead `ext:osm:1` gravado no banco, `--sem-porta1` → linha com `CNPJ` vazio
  - `test_validar_e_listar_sem_postgres`: `validar` 0 para arquivo bom e 2 para ruim; `listar` mostra o slug
- **Arquivos:** `testes/test_campanha_aceitacao.py`, `testes/apoio_campanha.py` (`escrever_campanha(pasta, **campos)`, `estabelecimento(**campos)`, `fabrica_pg(estabelecimentos)` no molde de `_pg_porta1` de `test_nichos_generico.py`, respondendo também à consulta `total_estimado`)
- **Modelo:** haiku
- **Pronto quando:** `TUDO` rodado antes de qualquer mudança e o resultado anotado no relatório; depois, `ALVO` coleta os 6 testes e todos falham por `SystemExit` do argparse (subcomando `campanha` inexistente), nunca por `ImportError`.
- [ ] feita

### RC-02 — Definição da campanha
- **Regras:** R1, R2, R5
- **Testes** (`testes/test_campanha_definicao.py`):
  - arquivo mínimo válido → `Campanha` com `teto_empresas == 5000`
  - `cnaes = ["9602-5/01", "9602501"]` → `("9602501",)`
  - `cnaes = [9602501]` → erro com "texto"
  - `ufs = "todas"` → 27 UFs e `todas_ufs is True`; `ufs = ["sc", "PR"]` → `("SC", "PR")`; `ufs = ["XX"]` → erro; `ufs = []` → erro
  - `municipios = ["Florianópolis/SC"]` com `ufs = ["SC"]` → `(("florianopolis", "SC"),)`; UF fora de `ufs` → erro; `ufs = ["SC", "PR"]` com município só de SC → erro; sem a barra → erro
  - `teto_empresas = 0`, `true`, `"10"` → erro
  - `repeticao = "mensal"` → erro; ausente → erro
  - slug diferente do nome do arquivo → erro; chave `tetoo` → erro citando a chave
  - dois defeitos juntos → uma mensagem com os dois
  - `listar_campanhas`: ignora `_modelo.toml`; devolve o inválido na segunda lista
  - `ler_campanha("nao-existe")` → `FileNotFoundError`
- **Arquivos:** `motor/campanha.py`, `testes/test_campanha_definicao.py`, `campanhas/_modelo.toml`
- **Modelo:** haiku
- **Paralela com:** RC-03, RC-05, RC-06, RC-07
- **Depende de:** D1 (formato). A leitura do arquivo fica só em `ler_campanha`; `validar_dados` recebe dicionário.
- **Pronto quando:** `ALVO` com os testes desta tarefa verdes; suíte antiga verde.
- [ ] feita

### RC-03 — Auditoria aceita secundário sem prova quando o perfil declara
- **Regras:** R3, R16
- **Testes** (`testes/test_campanha_auditoria.py`):
  - perfil com `secundario_sem_prova_explicita=True`, lead `via_cnae="secundario"`, `estado_lead="indício"`, prova preenchida → regra `consistencia_cnae_secundario` com 0 ocorrências
  - mesmo perfil, prova vazia → 1 ocorrência
  - `BARBEARIAS` (campo no padrão `False`) com o mesmo lead → 1 ocorrência, como hoje
- **Arquivos:** `motor/nicho.py` (campo `secundario_sem_prova_explicita: bool = False`, depois de `exigir_prova_em_principal`), `motor/auditoria.py` (só a regra 7), `testes/test_campanha_auditoria.py`
- **Modelo:** sonnet (muda regra de qualidade do Pedro)
- **Paralela com:** RC-02, RC-05, RC-06, RC-07
- **Depende de:** P1. Sem o sim do Pedro, não começa.
- **Pronto quando:** testes verdes e `TUDO` verde.
- [ ] feita

### RC-04 — Perfil da campanha
- **Regras:** R3, R4, R16
- **Testes** (`testes/test_campanha_perfil.py`):
  - `montar_perfil` genérico → `perfil.validar()` não levanta; `slug == "campanha-teste"`
  - `classificar("9602501", "", ...)` → `entra`, `principal`, `indício`, prova `"CNAE 9602-5/01 principal (campanha teste)"`
  - `classificar("4711302", "9602501,4729699", ...)` → `secundario`, `indício`
  - `classificar("4711302", "", ...)` → `entra is False`
  - `site_compativel`: domínio de contador → `False`; `cnpj_confirmado=True` → `True`; nome "Padaria Aurora" e domínio `aurorapaes.com.br` → `True`; sem relação → `False`
  - `perfil_nicho="barbearias"` com `{"barbearias": BARBEARIAS}` → `classificar is BARBEARIAS.classificar` e slug `campanha-teste`
  - `perfil_nicho="barbearias"` com CNAE fora do nicho → `ValueError`; nicho inexistente → `ValueError`
  - `avisos_de_nicho`: CNAE do nicho sem `perfil_nicho` → 1 aviso citando o slug do nicho; com `perfil_nicho` → lista vazia
  - o módulo não tem `import nichos` (o teste importa `BARBEARIAS` de `nichos` e passa o dicionário)
- **Arquivos:** `motor/perfil_campanha.py`, `testes/test_campanha_perfil.py`
- **Modelo:** haiku
- **Depende de:** RC-02, RC-03
- **Paralela com:** RC-08
- **Pronto quando:** testes verdes; `test_nichos_generico.py` (guarda arquitetural) verde.
- [ ] feita

### RC-05 — Escrita do CSV reutilizável
- **Regras:** R12, R16
- **Testes** (`testes/test_campanha_csv.py`):
  - `escrever_csv(caminho, [lead])` → bytes começam com BOM, cabeçalho de 34 títulos na ordem de `CSV_COLUNAS`, quebra de linha `\r\n`, devolve 1
  - célula `=SOMA(1)` → sai com apóstrofo na frente
  - `exportar_tudo` de um banco com 2 leads gera `<slug>-SC.csv` byte a byte igual a `escrever_csv` chamado com os mesmos leads
  - `exportar.linha_csv is exportar._linha_csv` e `exportar.ORDEM_RIQUEZA_SQL == exportar._ORDEM_RIQUEZA_SQL`
- **Arquivos:** `motor/exportar.py` (acrescenta os três nomes; `_exportar_uf_csv_json` passa a chamar `escrever_csv`; nada mais muda), `testes/test_campanha_csv.py`
- **Modelo:** sonnet (toca o exportador)
- **Paralela com:** RC-02, RC-03, RC-06, RC-07
- **Pronto quando:** testes verdes e `TestExportacao` de `test_motor_pipeline.py` verde sem alteração.
- [ ] feita

### RC-06 — Estado da campanha
- **Regras:** R9, R13
- **Testes** (`testes/test_campanha_estado.py`):
  - `garantir_esquema` duas vezes → sem erro; as duas tabelas existem
  - `impressao` de duas linhas que só diferem em `Fonte` e `Atualizado Em` → iguais; diferem em `Telefone` → diferentes
  - `ultima_execucao` em banco vazio → `None`; depois de `registrar_execucao` → dicionário com `exportados`
  - `registrar_execucao` com 2 entregas → `carregar_entregas` devolve as 2; nova execução com impressão trocada para um lead → o valor é atualizado e continua 1 linha por lead
  - duas campanhas no mesmo banco não se misturam
- **Arquivos:** `motor/campanha_estado.py`, `testes/test_campanha_estado.py`
- **Modelo:** haiku
- **Paralela com:** RC-02, RC-03, RC-05, RC-07
- **Pronto quando:** testes verdes.
- [ ] feita

### RC-07 — Estimativa de volume
- **Regras:** R6
- **Testes** (`testes/test_campanha_volume.py`, com `_FakePGConn`):
  - fake devolve `[{"uf": "SC", "total_estimado": 10}, {"uf": "PR", "total_estimado": 5}]` → `{"SC": 10, "PR": 5}`
  - UF sem linha → ausente do dicionário
  - os parâmetros enviados são `{"ufs": [...], "cnaes": [...]}` e o SQL contém `total_estimado` e `situacao_cadastral = '02'`
  - fake que levanta exceção → a exceção sobe (quem trata é a RC-09)
- **Arquivos:** `motor/campanha_volume.py`, `testes/test_campanha_volume.py`
- **Modelo:** sonnet (orçamento de volume)
- **Paralela com:** RC-02, RC-03, RC-05, RC-06
- **Pronto quando:** testes verdes.
- [ ] feita

### RC-08 — Seleção e exportação da campanha
- **Regras:** R8, R9, R10, R11, R12, C3
- **Testes** (`testes/test_campanha_exportar.py`, leads gravados com `_linha_lead(nicho="campanha-teste", ...)`):
  - 3 leads, teto 2 → 2 exportados, `fora_pelo_teto == 1`, o `confirmado` vem antes do `indício`
  - leads em SC e PR → dois arquivos com os nomes de R12; campanha só com `ufs = ["SC"]` → o de PR fica de fora
  - `municipios = ["Florianópolis/SC"]` → lead de Joinville fora; lead com município `FLORIANOPOLIS` dentro
  - `visto_desde` posterior ao `atualizado_em` de um lead `porta1_receita` → fora; lead `porta2_resgate` antigo → dentro; `visto_desde=None` → todos
  - `semanal` com entregas iguais → 0 exportados e nenhum arquivo; uma impressão diferente → 1 exportado
  - `uma_vez` ignora as entregas
  - lead `ext:osm:1` com `cnpj=None` → linha com `CNPJ` vazio e `id` `ext:osm:1`
  - arquivo de destino já existe → `FileExistsError` e nenhum outro arquivo criado; `sobrescrever=True` → grava
  - lead com CPF na razão social → `RuntimeError`; `forcar=True` → grava
  - o resultado traz `arquivos`, `exportados`, `universo`, `pendentes`, `fora_pelo_teto`, `impressoes`
  - nenhum `.json` nem `.xlsx` é criado
- **Arquivos:** `motor/campanha_exportar.py`, `testes/test_campanha_exportar.py`
- **Modelo:** sonnet
- **Depende de:** RC-02, RC-05, RC-06
- **Paralela com:** RC-04
- **Pronto quando:** testes verdes.
- [ ] feita

### RC-09 — Orquestração `rodar_campanha`
- **Regras:** R6, R7, R13, R14
- **Testes** (`testes/test_campanha_execucao.py`, com `fabrica_pg` de `apoio_campanha.py`):
  - caminho feliz: Porta 1 falsa com 2 empresas → 1 arquivo, 1 linha em `campanha_execucoes`, 2 em `campanha_entregas`
  - estimativa acima de `limite_universo` → `RuntimeError` citando a contagem; nenhuma consulta de extração foi feita; `forcar_volume=True` → segue
  - estimativa que levanta exceção → `RuntimeError`; `forcar_volume=True` → segue
  - `com_porta1=False` → nenhuma chamada à fábrica de PG; exporta o que há no banco
  - `uma_vez` já executada → `RuntimeError` com a data; `refazer=True` → roda
  - `semanal`: segunda rodada sem mudança → 0 exportados e mesmo assim 1 execução nova registrada
  - exportação que falha (arquivo existente) → nada em `campanha_execucoes`
  - `executar_porta1` é chamado com `retomar=False`
- **Arquivos:** `motor/campanha_execucao.py`, `testes/test_campanha_execucao.py`
- **Modelo:** sonnet (toca a Porta 1 e a guarda de volume)
- **Depende de:** RC-04, RC-07, RC-08
- **Pronto quando:** testes verdes.
- [ ] feita

### RC-10 — Subcomando `campanha` na CLI
- **Regras:** R4 (aviso), R5, R15
- **Testes:** os 6 de `testes/test_campanha_aceitacao.py` (RC-01) e mais, em `testes/test_campanha_cli.py`:
  - `campanha rodar nao-existe` → código 2 e o slug no stderr
  - `campanha validar` com CNAE de nicho e sem `perfil_nicho` → código 0 e aviso no stdout
  - `campanha listar` com um arquivo inválido → lista as válidas, erro no stderr, código 1
  - `RuntimeError` de `rodar_campanha` → código 1 e mensagem no stderr
  - `radarlead nichos` continua igual
- **Arquivos:** `motor/__main__.py` (funções `cmd_campanha_listar`, `cmd_campanha_validar`, `cmd_campanha_rodar`, subparser aninhado e três linhas de exemplo na docstring; passa `nichos.NICHOS` para `montar_perfil`), `testes/test_campanha_cli.py`
- **Modelo:** haiku
- **Depende de:** RC-09
- **Pronto quando:** `ALVO` inteiro verde e `TUDO` verde.
- [ ] feita

### RC-11 — Documentação e verificação final
- **Regras:** todas
- **Arquivos:** `docs/guia-campanhas.md` (campos, exemplos, os três comandos, o que é "nova ou alterada", teto, guarda de volume), `README.md` (três linhas na tabela do motor, linha na tabela de guias, `campanhas/` na estrutura de pastas), `CHANGELOG.md`
- **Modelo:** haiku
- **Depende de:** RC-10
- **Pronto quando:** `TUDO` verde com a saída colada no relatório; `git status` limpo; lista dos commits do ramo para o Pedro.
- [ ] feita

Ordem: RC-01 → {RC-02, RC-03, RC-05, RC-06, RC-07} → {RC-04, RC-08} → RC-09 → RC-10 → RC-11.

## Dúvidas para o dono

| # | Dúvida | Proposta do planejador |
|---|---|---|
| D1 | C4 diz YAML, mas o RadarLead não tem PyYAML e fixa todas as dependências | **TOML** (`campanhas/<slug>.toml`, `tomllib` da biblioteca padrão): zero dependência no projeto do Pedro e sem as conversões silenciosas do YAML. Se o dono mantiver YAML, muda só `ler_campanha` na RC-02 e entram duas linhas (`PyYAML` fixado em `pyproject.toml` e `requirements.txt`) |
| D2 | Como o teto se reparte entre UFs | Corte único por execução, pela ordem de riqueza; em `uma_vez` o que passa do teto fica de fora e aparece no resumo |
| D3 | `semanal` sem agendador | No passo 1 `semanal` só muda o que sai (novas e alteradas); o disparo é manual. Agendador entra no passo 2 |
| D4 | O que conta como "alterada" | Mudança em identidade ou contato (14 colunas de R9). `Fonte` e `Atualizado Em` não contam, senão toda empresa voltaria a cada mês |
| D5 | Formato de `municipios` | `"Nome/UF"`, porque há nomes repetidos entre estados |
| D6 | Duas execuções no mesmo dia geram o mesmo nome | Recusar se o arquivo já existe; `--sobrescrever` libera |
| D7 | Campo novo `perfil_nicho`, fora da tabela do ADR | Aceitar: é a forma de o "pode usar o perfil do nicho" ser escolha explícita (R4) |
| D8 | Limite da guarda de volume | 300.000 estabelecimentos por execução; `--forcar-volume` passa |

## Perguntas para o Pedro

| # | Pergunta | Proposta |
|---|---|---|
| P1 | A regra 7 da auditoria reprova secundário `indício`. Pode haver um campo no perfil que relaxe isso só para campanhas? (bloqueia RC-03 e RC-04) | Campo `secundario_sem_prova_explicita`, padrão `False`; nenhum nicho atual muda. Alternativa: campanha só por CNAE principal |
| P2 | Campanha com `perfil_nicho` usa banco próprio e perde o enriquecimento que já está no banco do nicho | Banco próprio no passo 1 (não mexe nos dados de produção dele); reavaliar depois |
| P3 | A Porta 1 aguenta todas as UFs com perfil que aceita tudo? Vale limitar no SQL? A tabela `_contagens` existe no PostgreSQL? | Guarda de 300.000 agora; se ele preferir, trocar a contagem por `_contagens` e criar limite dentro de `extrair_uf` num passo seguinte |
| P4 | Leitura de sites para campanhas (o filtro de site genérico é fraco) | Fora do passo 1 |
| P5 | Ramo `campanhas-passo1` no repositório dele ou patch? Estilo de commit? | Ramo local, um commit por tarefa, sem push |
| P6 | Duas tabelas novas no SQLite da campanha, fora de `banco.ESQUEMA` | Aceitar; alternativa pior: reusar `_progresso` |

## Riscos

| Risco | Mitigação |
|---|---|
| "Todas as UFs" com CNAE largo: a Porta 1 carrega tudo em memória (cada candidata é um dicionário de ~30 campos) | R6 aborta acima de 300.000; a contagem só vê CNAE principal, então o secundário pode somar mais. P3 |
| Tempo: o secundário sem regex varre `estabelecimentos` com `LIKE`, e a checagem de contadores faz outra varredura nacional | Uma única chamada à Porta 1 por execução (uma varredura de cada); `--sem-contadores` existe, mas deixa passar e-mail de contador: não usar em entrega real |
| A consulta de contagem não foi testada contra o PostgreSQL real, só contra fake | Primeira execução real com `ufs = ["SC"]` e um CNAE pequeno; conferir a contagem com `consultas/base.sql` |
| SQLite por campanha cresce sem limpeza e `SELECT` da seleção percorre o banco inteiro | Aceitável até centenas de milhares de linhas; limpeza fica para depois do piloto |
| Qualidade: o genérico marca tudo como `indício` e não filtra falsos positivos | A T1 importa `indício` (ADR-0008, D5); pergunta 1 do ADR-0009 ao Pedro |
| Lead que deixou de estar ativo permanece no banco da campanha | R8 só exporta o que a Porta 1 da execução viu; com `--sem-porta1` essa garantia não existe (documentar no guia) |
| Mudar `auditoria.py` e `exportar.py` afeta os nichos do Pedro | Padrão `False` no campo novo; teste byte a byte na RC-05; suíte antiga verde em toda tarefa |
| Do nosso lado, a spec 02 (`registry load`) pode depender do padrão `<slug>-<UF>.csv`; não conferi | Conferir antes do primeiro `registry load` com arquivo de campanha |
