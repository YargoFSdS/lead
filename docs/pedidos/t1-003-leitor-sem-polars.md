# Pedido t1-003: leitor de CSV da T1 sem Polars

> Trilha: T1 · Data: 2026-12-22 · Status: aprovado pelo dono (2026-12-22); aplicado. `polars` continua no `pyproject.toml`, porque a spec 02 (rascunho) o usa; o aviso dos riscos foi para a spec 02

## Arquivo(s)
Texto: `README.md` (linha "Dados tabulares | Polars"), `docs/specs/01-ingestao.md` (R14 e trechos que citam `pl.scan_csv` e "único módulo que importa Polars"). Código já mudado na trilha: `app/services/ingestion/reader.py`. Dependência `polars` em `pyproject.toml` (congelado) fica sem uso em `app/`.

## Mudança pedida
Aceitar que a leitura em lotes da T1 use o módulo `csv` da biblioteca padrão em streaming, com tetos explícitos (célula, linha física, bytes por lote), em vez do Polars. Atualizar o README e a spec 01 para dizer isso. Decidir se `polars` sai do `pyproject.toml` ou fica para outras trilhas.

## Por quê
A revisão de segurança da T1 provou, com o Polars 2.2.0:

- **Descompressão automática:** `pl.scan_csv` descomprime zlib/gzip sozinho. Um arquivo de 150 KiB passava pelo cabeçalho e virava 50 mil linhas; 6 MiB viravam 3 milhões. Não há parâmetro para desligar.
- **Memória proporcional ao arquivo:** `collect_batches` segura o arquivo inteiro: 569 MB de CSV custavam 1,1 GB de RAM, contra a R14 ("memória de um lote"). `read_csv_batched` foi removido nesta versão.
- **Erro com o resto do arquivo:** uma aspa aberta gerava uma mensagem de erro com o resto do arquivo (918 MB), presa na exceção.

Com o `csv` em streaming, o mesmo arquivo de 569 MB usa 8 MB, a bomba zlib é recusada no cabeçalho e o erro não carrega trecho do arquivo. A projeção das colunas lidas (R27) continua: só as colunas usadas entram em `CsvRow` e em exceção.

## Impacto em outras trilhas
Nenhum símbolo público muda (`open_companies_csv`, `open_review_csv`, `iter_batches`, `CsvRow`). Outras trilhas que pensavam usar Polars (exportação da T8) devem reavaliar os mesmos riscos.

## Alternativa sem mudar o texto congelado
Voltar ao Polars reabre dois achados ALTO (A1, A2) da revisão de segurança. Não há alternativa segura conhecida na versão 2.2.0.
