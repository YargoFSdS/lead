"""Steps da trilha T1 (importação de empresas), usados pelos `.feature` de `tests/acceptance/t1/`.

T1-01: os steps da importação de arquivo (gerar, importar, resultado do arquivo) têm corpo completo.
Os demais estão declarados com o texto definitivo e `NotImplementedError("T1-NN: …")`; cada um
é ativado na tarefa do NN (02 banco, 03 log/privacidade/supressão/falha/lotes, 05 linha de comando).
"""

from __future__ import annotations

import hashlib
import tempfile
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from pytest_bdd import given, parsers, then, when
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import FrozenClock
from app.core.errors import AppError
from app.domain.deps import Deps
from app.domain.enums import ImportStatus
from app.domain.models import ImportSummary
from app.repositories.models import ImportRow
from app.services.ingestion import runner
from tests.acceptance.t1._arquivos import empresas_ficticias, escreve_csv
from tests.fixtures.cnpj import CnpjFactory

# Variações de formato do arquivo (R1): cada uma diz delimitador, BOM e colunas do cabeçalho.
_VARIACOES: dict[str, dict[str, Any]] = {
    "separado por ponto e vírgula": {"delimitador": ";"},
    "com BOM UTF-8 no início": {"bom": True},
    "só com a coluna cnpj": {"colunas": ["cnpj"]},
    "com colunas em outra ordem e uma coluna extra": {
        "colunas": ["razao_social", "observacao", "cnpj"],
        "extra": True,
    },
    "com cabeçalho em maiúsculas e espaços em volta": {"colunas": [" CNPJ ", " RAZAO_SOCIAL "]},
}


@dataclass
class T1State:
    """Estado de um cenário da T1. Os valores de célula ficam aqui, nunca no log."""

    arquivos: Path  # pasta dos CSV do cenário
    tempdir: Path  # pasta de `tempfile` durante a importação; tem de estar vazia ao fim
    files: dict[str, Path] = field(default_factory=dict)
    rows: dict[str, list[dict[str, str]]] = field(default_factory=dict)
    headers: dict[str, list[str]] = field(default_factory=dict)
    cells: dict[str, list[str]] = field(default_factory=dict)
    summaries: list[ImportSummary] = field(default_factory=list)
    error: Exception | None = None
    last_file: str | None = None
    is_free_domain: Callable[[str], bool] | None = None
    batch_sizes: list[int] = field(default_factory=list)
    read_batches: list[Any] = field(default_factory=list)
    cli_code: int | None = None
    cli_out: str = ""
    cli_err: str = ""


@pytest.fixture
def t1(tmp_path: Path) -> T1State:
    tempdir = tmp_path / "tmp"
    tempdir.mkdir()
    return T1State(arquivos=tmp_path / "arquivos", tempdir=tempdir)


def _caminho(t1: T1State, nome: str) -> Path:
    # O nome é usado como está em `filename=`; no disco fica sob `tmp_path`, sem a barra inicial.
    return t1.arquivos / nome.lstrip("/")


def _registra(
    t1: T1State,
    nome: str,
    cabecalho: list[str],
    linhas: list[dict[str, str]],
    **formato: Any,
) -> None:
    caminho = _caminho(t1, nome)
    t1.cells[nome] = escreve_csv(caminho, cabecalho, linhas, **formato)
    t1.files[nome] = caminho
    t1.rows[nome] = [dict(linha) for linha in linhas]
    t1.headers[nome] = list(cabecalho)
    t1.last_file = nome


def _ultimo(t1: T1State) -> str:
    assert t1.last_file is not None, "nenhum arquivo foi criado antes neste cenário"
    return t1.last_file


def _defeito(defeito: str, cnpj_factory: CnpjFactory) -> bytes:
    if defeito == "sem a coluna cnpj no cabeçalho":
        return "razao_social,cidade\nExemplo Um Ltda,Niterói\n".encode()
    if defeito == "vazio":
        return b""
    if defeito == "com bytes que não são UTF-8 válido no cabeçalho":
        return b"cnpj,raz\xff\xfeo\n"
    if defeito == "com a coluna cnpj repetida no cabeçalho":
        return b"cnpj,razao_social,cnpj\n"
    if defeito == "com 2000 empresas fictícias e bytes que não são UTF-8 válido na linha 1500":
        return _arquivo_com_bytes_invalidos(2000, 1500, cnpj_factory)
    raise NotImplementedError(f"T1-05: {defeito}")


def _arquivo_com_bytes_invalidos(n: int, linha_ruim: int, cnpj_factory: CnpjFactory) -> bytes:
    """CSV de `n` empresas; a linha `linha_ruim` (cabeçalho = 1) tem bytes fora do UTF-8."""
    partes = [b"cnpj,razao_social\n"]
    for indice, empresa in enumerate(empresas_ficticias(cnpj_factory, n), start=1):
        razao = empresa["razao_social"].encode()
        if indice + 1 == linha_ruim:
            razao = b"Empresa \xff\xfe Ltda"
        partes.append(empresa["cnpj"].encode() + b"," + razao + b"\n")
    return b"".join(partes)


def _espiar_runner(t1: T1State, monkeypatch: pytest.MonkeyPatch) -> None:
    """Anota os lotes gravados e lidos, sem mudar o resultado. Só troca o que `runner` já tiver."""
    if hasattr(runner, "bulk_upsert_companies"):
        original_upsert = runner.bulk_upsert_companies

        async def espia_upsert(session: Any, rows: Any, **kwargs: Any) -> Any:
            t1.batch_sizes.append(len(rows))
            return await original_upsert(session, rows, **kwargs)

        monkeypatch.setattr(runner, "bulk_upsert_companies", espia_upsert)
    if hasattr(runner, "iter_batches"):
        original_iter = runner.iter_batches

        def espia_lotes(*args: Any, **kwargs: Any) -> Iterator[Any]:
            for lote in original_iter(*args, **kwargs):
                t1.read_batches.append(lote)
                yield lote

        monkeypatch.setattr(runner, "iter_batches", espia_lotes)


@pytest.fixture
def importar(
    t1: T1State,
    deps: Deps,
    run: Callable[..., Any],
    clock: FrozenClock,
    monkeypatch: pytest.MonkeyPatch,
) -> Callable[[str], None]:
    """Importa o CSV do cenário como empresas; guarda o resumo ou o erro em `t1`."""
    _espiar_runner(t1, monkeypatch)

    def _importar(nome: str) -> None:
        monkeypatch.setattr(tempfile, "tempdir", str(t1.tempdir))
        t1.last_file = nome
        t1.error = None
        extra: dict[str, Any] = {}
        if t1.is_free_domain is not None:
            extra["is_free_domain"] = t1.is_free_domain
        with _caminho(t1, nome).open("rb") as stream:
            try:
                resumo = run(
                    runner.run_companies_import(deps, stream=stream, filename=nome, **extra)
                )
            except NotImplementedError:
                raise
            except Exception as exc:
                t1.error = exc
            else:
                t1.summaries.append(resumo)
        clock.advance(60)

    return _importar


def _linha_do_arquivo(t1: T1State, db_session: AsyncSession, run: Callable[..., Any]) -> ImportRow:
    """Registro de `imports` do último arquivo, achado pelo SHA-256 dos bytes (qualquer kind)."""
    digest = hashlib.sha256(_caminho(t1, _ultimo(t1)).read_bytes()).hexdigest()
    consulta = select(ImportRow).where(ImportRow.sha256 == digest)
    resultado = run(db_session.execute(consulta.execution_options(populate_existing=True)))
    linhas = list(resultado.scalars().all())
    assert len(linhas) == 1, f"{len(linhas)} registros de importação para o arquivo"
    return linhas[0]


# --- Dado / Dados (geração de arquivos) -------------------------------------------------------


@given(
    parsers.re(r'um arquivo CSV "(?P<nome>[^"]*)" com (?P<n>\d+) empresas fictícias de CNPJ válido')
)
def t1_csv_com_empresas_validas(t1: T1State, cnpj_factory: CnpjFactory, nome: str, n: str) -> None:
    _registra(t1, nome, ["cnpj", "razao_social"], empresas_ficticias(cnpj_factory, int(n)))


@given(
    parsers.re(r'um arquivo CSV "(?P<nome>[^"]*)" com as mesmas (?P<n>\d+) empresas em outra ordem')
)
def t1_csv_mesmas_empresas_invertidas(t1: T1State, nome: str, n: str) -> None:
    anterior = _ultimo(t1)
    linhas = list(reversed(t1.rows[anterior]))
    assert len(linhas) == int(n), f"o arquivo anterior tem {len(linhas)} linhas, não {n}"
    _registra(t1, nome, t1.headers[anterior], linhas)


@given(parsers.re(r'um arquivo CSV "(?P<nome>[^"]*)" com as linhas:'))
def t1_csv_com_tabela(t1: T1State, nome: str, datatable: list[list[str]]) -> None:
    cabecalho, *dados = datatable
    _registra(t1, nome, cabecalho, [dict(zip(cabecalho, linha, strict=True)) for linha in dados])


@given(
    parsers.re(r'um arquivo CSV "(?P<nome>[^"]*)" com uma única empresa de CNPJ "(?P<cnpj>[^"]*)"')
)
def t1_csv_uma_empresa(t1: T1State, nome: str, cnpj: str) -> None:
    linha = {"cnpj": cnpj, "razao_social": "Exemplo Única Ltda"}
    _registra(t1, nome, ["cnpj", "razao_social"], [linha])


@given(
    parsers.re(
        r'um arquivo CSV "(?P<nome>[^"]*)" com uma empresa de CNPJ "(?P<cnpj>[^"]*)"'
        r' e razão social "(?P<razao>[^"]*)"'
    )
)
def t1_csv_empresa_com_razao(t1: T1State, nome: str, cnpj: str, razao: str) -> None:
    linha = {"cnpj": cnpj, "razao_social": razao}
    _registra(t1, nome, ["cnpj", "razao_social"], [linha])


@given(
    parsers.re(
        r'um arquivo CSV "(?P<nome>[^"]*)" com uma empresa de CNPJ "(?P<cnpj>[^"]*)"'
        r' e nome fantasia "(?P<fantasia>[^"]*)"'
    )
)
def t1_csv_empresa_com_fantasia(t1: T1State, nome: str, cnpj: str, fantasia: str) -> None:
    linha = {"cnpj": cnpj, "nome_fantasia": fantasia}
    _registra(t1, nome, ["cnpj", "nome_fantasia"], [linha])


@given(
    parsers.re(
        r'um arquivo CSV "(?P<nome>[^"]*)" com (?P<n>\d+) empresas fictícias, (?P<variacao>.+)'
    )
)
def t1_csv_variacao_de_formato(
    t1: T1State, cnpj_factory: CnpjFactory, nome: str, n: str, variacao: str
) -> None:
    opcoes = _VARIACOES[variacao]
    colunas: list[str] = opcoes.get("colunas", ["cnpj", "razao_social"])
    linhas = empresas_ficticias(cnpj_factory, int(n))
    if opcoes.get("extra"):
        linhas = [{**linha, "observacao": "Observação de teste"} for linha in linhas]
    _registra(
        t1,
        nome,
        colunas,
        linhas,
        delimitador=opcoes.get("delimitador", ","),
        bom=opcoes.get("bom", False),
    )


@given(
    parsers.re(
        r'um arquivo CSV "(?P<nome>[^"]*)" com (?P<validas>\d+) empresas válidas'
        r" e (?P<invalidas>\d+) linhas de CNPJ inválido"
    )
)
def t1_csv_validas_e_invalidas(
    t1: T1State, cnpj_factory: CnpjFactory, nome: str, validas: str, invalidas: str
) -> None:
    linhas = empresas_ficticias(cnpj_factory, int(validas))
    linhas += [
        {"cnpj": cnpj_factory.invalid_check_digit(), "razao_social": f"Empresa Inválida {i}"}
        for i in range(1, int(invalidas) + 1)
    ]
    _registra(t1, nome, ["cnpj", "razao_social"], linhas)


@given(
    parsers.re(
        r'um arquivo CSV "(?P<nome>[^"]*)" com as mesmas linhas de "(?P<origem>[^"]*)"'
        r" em outra ordem de colunas"
    )
)
def t1_csv_mesmas_linhas_outra_ordem(t1: T1State, nome: str, origem: str) -> None:
    colunas = list(reversed(t1.headers[origem]))
    _registra(t1, nome, colunas, t1.rows[origem])


@given(parsers.re(r'um arquivo "(?P<nome>[^"]*)" (?P<defeito>.+)'))
def t1_arquivo_com_defeito(t1: T1State, cnpj_factory: CnpjFactory, nome: str, defeito: str) -> None:
    caminho = _caminho(t1, nome)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_bytes(_defeito(defeito, cnpj_factory))
    t1.files[nome] = caminho
    t1.rows[nome] = []
    t1.headers[nome] = []
    t1.cells[nome] = []
    t1.last_file = nome


# --- Dado / Quando / Então (importação do arquivo) ---------------------------------------------


@given(parsers.re(r'o arquivo "(?P<nome>[^"]*)" foi importado'))
def t1_arquivo_foi_importado(importar: Callable[[str], None], t1: T1State, nome: str) -> None:
    importar(nome)
    assert t1.error is None, repr(t1.error)


@given(parsers.re(r'o arquivo "(?P<nome>[^"]*)" já foi recusado uma vez'))
def t1_arquivo_ja_recusado(importar: Callable[[str], None], t1: T1State, nome: str) -> None:
    importar(nome)
    assert isinstance(t1.error, AppError), repr(t1.error)
    assert t1.error.code.startswith("IMPORT_"), t1.error.code
    t1.error = None


@when(parsers.re(r'o arquivo "(?P<nome>[^"]*)" é importado'))
def t1_arquivo_e_importado(importar: Callable[[str], None], nome: str) -> None:
    importar(nome)


@then(
    parsers.re(
        r"a importação termina COMPLETED com (?P<aceitas>\d+) linhas aceitas"
        r" e (?P<rejeitadas>\d+) rejeitadas"
    )
)
def t1_termina_completed(
    t1: T1State, db_session: AsyncSession, run: Callable[..., Any], aceitas: str, rejeitadas: str
) -> None:
    assert t1.error is None, repr(t1.error)
    resumo = t1.summaries[-1]
    linha = _linha_do_arquivo(t1, db_session, run)
    assert linha.id == resumo.import_id
    assert linha.status == ImportStatus.COMPLETED
    assert resumo.accepted_count == int(aceitas) == linha.accepted_count
    assert resumo.rejected_count == int(rejeitadas) == linha.rejected_count
    assert linha.row_count == resumo.accepted_count + resumo.rejected_count


@then(
    parsers.re(
        r"o relatório de rejeições contém a linha (?P<linha>\d+) com o motivo (?P<motivo>[A-Z_]+)"
    )
)
def t1_relatorio_contem_linha(
    t1: T1State, db_session: AsyncSession, run: Callable[..., Any], linha: str, motivo: str
) -> None:
    relatorio = _linha_do_arquivo(t1, db_session, run).rejected_report
    assert {"line": int(linha), "reason": motivo} in relatorio, relatorio


@then(parsers.re(r"o relatório de rejeições está vazio"))
def t1_relatorio_vazio(t1: T1State, db_session: AsyncSession, run: Callable[..., Any]) -> None:
    assert _linha_do_arquivo(t1, db_session, run).rejected_report == []


@then(parsers.re(r"a importação é recusada com o erro de arquivo (?P<erro>[A-Z_]+)"))
def t1_recusada_com_erro(t1: T1State, erro: str) -> None:
    assert isinstance(t1.error, AppError), repr(t1.error)
    assert t1.error.code == erro, t1.error.code
    assert str(t1.error) == erro


@then(parsers.re(r"a importação do arquivo fica registrada como FAILED"))
def t1_registrada_como_failed(
    t1: T1State, db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    assert _linha_do_arquivo(t1, db_session, run).status == ImportStatus.FAILED


@then(
    parsers.re(
        r"o relatório de rejeições tem uma única entrada, na linha 0,"
        r" com o motivo (?P<erro>[A-Z_]+)"
    )
)
def t1_unica_entrada_linha_zero(
    t1: T1State, db_session: AsyncSession, run: Callable[..., Any], erro: str
) -> None:
    linha = _linha_do_arquivo(t1, db_session, run)
    assert linha.rejected_report == [{"line": 0, "reason": erro}]


# --- Steps de outras tarefas (declarados; ativados em T1-02, T1-03 e T1-05) --------------------


@given(
    parsers.re(
        r'a empresa "(?P<cnpj>[^"]*)" já existe com razão social "(?P<razao>[^"]*)",'
        r" elegibilidade (?P<elegibilidade>[A-Z_]+) e estado de domínio (?P<estado>[A-Z_]+)"
    )
)
def t1_empresa_ja_existe(cnpj: str, razao: str, elegibilidade: str, estado: str) -> None:
    raise NotImplementedError("T1-02: a empresa já existe com razão social, elegibilidade e estado")


@given(parsers.re(r'que "(?P<dominio>[^"]*)" está na lista de provedores gratuitos'))
def t1_provedor_gratuito(dominio: str) -> None:
    raise NotImplementedError("T1-02: que domínio está na lista de provedores gratuitos")


@given(parsers.re(r'o e-mail "(?P<valor>[^"]*)" está na lista de supressão'))
def t1_email_suprimido(valor: str) -> None:
    raise NotImplementedError("T1-03: o e-mail está na lista de supressão")


@given(parsers.re(r'o telefone "(?P<valor>[^"]*)" está na lista de supressão'))
def t1_telefone_suprimido(valor: str) -> None:
    raise NotImplementedError("T1-03: o telefone está na lista de supressão")


@given(parsers.re(r'o e-mail "(?P<valor>[^"]*)" foi suprimido e o contato armazenado foi excluído'))
def t1_email_suprimido_depois(valor: str) -> None:
    raise NotImplementedError("T1-03: o e-mail foi suprimido e o contato armazenado foi excluído")


@given(
    parsers.re(
        r'a importação do arquivo "(?P<nome>[^"]*)" foi interrompida depois do primeiro lote'
    )
)
def t1_importacao_interrompida(nome: str) -> None:
    raise NotImplementedError("T1-03: a importação foi interrompida depois do primeiro lote")


@when(parsers.re(r'o comando "(?P<comando>[^"]*)" é executado'))
def t1_comando_executado(comando: str) -> None:
    raise NotImplementedError("T1-05: o comando é executado")


@then(parsers.re(r"existem exatamente (?P<n>\d+) empresas no banco"))
def t1_empresas_no_banco(n: str) -> None:
    raise NotImplementedError("T1-02: existem exatamente N empresas no banco")


@then(parsers.re(r"existe exatamente (?P<n>\d+) importação de empresas registrada"))
def t1_importacao_registrada(n: str) -> None:
    raise NotImplementedError("T1-02: existe exatamente N importação de empresas registrada")


@then(parsers.re(r"não existe importação registrada"))
def t1_nenhuma_importacao_registrada() -> None:
    raise NotImplementedError("T1-02: não existe importação registrada")


@then(parsers.re(r"nenhum CNPJ aparece em mais de uma empresa"))
def t1_nenhum_cnpj_repetido() -> None:
    raise NotImplementedError("T1-02: nenhum CNPJ aparece em mais de uma empresa")


@then(parsers.re(r"nenhuma empresa teve a data de atualização alterada"))
def t1_nenhuma_data_alterada() -> None:
    raise NotImplementedError("T1-02: nenhuma empresa teve a data de atualização alterada")


@then(parsers.re(r"o resultado aponta para a mesma importação da primeira vez"))
def t1_mesma_importacao() -> None:
    raise NotImplementedError("T1-02: o resultado aponta para a mesma importação da primeira vez")


@then(parsers.re(r'existe uma empresa com CNPJ "(?P<cnpj>[^"]*)" e raiz "(?P<raiz>[^"]*)"'))
def t1_existe_empresa_com_raiz(cnpj: str, raiz: str) -> None:
    raise NotImplementedError("T1-02: existe uma empresa com CNPJ e raiz")


@then(parsers.re(r'a empresa "(?P<cnpj>[^"]*)" tem raiz "(?P<raiz>[^"]*)" e é matriz'))
def t1_empresa_matriz(cnpj: str, raiz: str) -> None:
    raise NotImplementedError("T1-02: a empresa tem raiz e é matriz")


@then(parsers.re(r'a empresa "(?P<cnpj>[^"]*)" tem raiz "(?P<raiz>[^"]*)" e não é matriz'))
def t1_empresa_filial(cnpj: str, raiz: str) -> None:
    raise NotImplementedError("T1-02: a empresa tem raiz e não é matriz")


@then(parsers.re(r'a empresa "(?P<cnpj>[^"]*)" tem razão social "(?P<razao>[^"]*)"'))
def t1_empresa_razao_social(cnpj: str, razao: str) -> None:
    raise NotImplementedError("T1-02: a empresa tem razão social")


@then(parsers.re(r'a empresa "(?P<cnpj>[^"]*)" tem nome fantasia "(?P<fantasia>[^"]*)"'))
def t1_empresa_nome_fantasia(cnpj: str, fantasia: str) -> None:
    raise NotImplementedError("T1-02: a empresa tem nome fantasia")


@then(
    parsers.re(r'a empresa "(?P<cnpj>[^"]*)" tem cidade "(?P<cidade>[^"]*)" e UF "(?P<uf>[^"]*)"')
)
def t1_empresa_cidade_uf(cnpj: str, cidade: str, uf: str) -> None:
    raise NotImplementedError("T1-02: a empresa tem cidade e UF")


@then(
    parsers.re(
        r'a empresa "(?P<cnpj>[^"]*)" continua com elegibilidade (?P<elegibilidade>[A-Z_]+)'
        r" e estado de domínio (?P<estado>[A-Z_]+)"
    )
)
def t1_empresa_continua(cnpj: str, elegibilidade: str, estado: str) -> None:
    raise NotImplementedError("T1-02: a empresa continua com elegibilidade e estado")


@then(
    parsers.re(
        r'a empresa "(?P<cnpj>[^"]*)" tem um vínculo CANDIDATE de origem (?P<origem>[A-Z_]+)'
        r' com o domínio "(?P<dominio>[^"]*)"'
    )
)
def t1_empresa_vinculo_candidate(cnpj: str, origem: str, dominio: str) -> None:
    raise NotImplementedError("T1-02: a empresa tem vínculo CANDIDATE com o domínio")


@then(parsers.re(r'não existe domínio "(?P<dominio>[^"]*)" na tabela de domínios'))
def t1_nao_existe_dominio(dominio: str) -> None:
    raise NotImplementedError("T1-02: não existe domínio na tabela de domínios")


@then(parsers.re(r'nenhum vínculo da empresa "(?P<cnpj>[^"]*)" está CONFIRMED'))
def t1_nenhum_vinculo_confirmado(cnpj: str) -> None:
    raise NotImplementedError("T1-02: nenhum vínculo da empresa está CONFIRMED")


@then(parsers.re(r'a empresa "(?P<cnpj>[^"]*)" não tem nenhum vínculo de domínio'))
def t1_empresa_sem_vinculo(cnpj: str) -> None:
    raise NotImplementedError("T1-02: a empresa não tem nenhum vínculo de domínio")


@then(parsers.re(r'a empresa "(?P<cnpj>[^"]*)" não tem nenhum contato'))
def t1_empresa_sem_contato(cnpj: str) -> None:
    raise NotImplementedError("T1-02: a empresa não tem nenhum contato")


@then(
    parsers.re(
        r'a empresa "(?P<cnpj>[^"]*)" tem o contato de e-mail "(?P<valor>[^"]*)"'
        r" de origem (?P<origem>[A-Z_]+)"
    )
)
def t1_contato_email(cnpj: str, valor: str, origem: str) -> None:
    raise NotImplementedError("T1-02: a empresa tem o contato de e-mail de origem")


@then(
    parsers.re(
        r'a empresa "(?P<cnpj>[^"]*)" tem o contato de telefone "(?P<valor>[^"]*)"'
        r" de origem (?P<origem>[A-Z_]+)"
    )
)
def t1_contato_telefone(cnpj: str, valor: str, origem: str) -> None:
    raise NotImplementedError("T1-02: a empresa tem o contato de telefone de origem")


@then(
    parsers.re(
        r'o contato "(?P<valor>[^"]*)" da empresa "(?P<cnpj>[^"]*)"'
        r" não está marcado como pessoa física nem como desofuscado"
    )
)
def t1_contato_sem_marca(valor: str, cnpj: str) -> None:
    raise NotImplementedError(
        "T1-02: o contato não está marcado como pessoa física nem desofuscado"
    )


@then(parsers.re(r'a empresa "(?P<cnpj>[^"]*)" não tem UF, contatos nem vínculos de domínio'))
def t1_empresa_vazia(cnpj: str) -> None:
    raise NotImplementedError("T1-02: a empresa não tem UF, contatos nem vínculos de domínio")


@then(parsers.re(r"o log da importação conta (?P<n>\d+) avisos do tipo \"(?P<tipo>[^\"]*)\""))
def t1_log_conta_avisos(n: str, tipo: str) -> None:
    raise NotImplementedError("T1-03: o log da importação conta N avisos do tipo")


@then(parsers.re(r"o log da importação conta 1 aviso de cada tipo: (?P<lista>.+)"))
def t1_log_conta_um_aviso_cada(lista: str) -> None:
    raise NotImplementedError("T1-03: o log da importação conta 1 aviso de cada tipo")


@then(parsers.re(r"o log da importação conta (?P<n>\d+) contatos suprimidos"))
def t1_log_conta_suprimidos(n: str) -> None:
    raise NotImplementedError("T1-03: o log da importação conta N contatos suprimidos")


@then(parsers.re(r'a sequência "(?P<valor>[^"]*)" não aparece em nenhuma tabela nem no log'))
def t1_sequencia_ausente(valor: str) -> None:
    raise NotImplementedError("T1-03: a sequência não aparece em nenhuma tabela nem no log")


@then(parsers.re(r'cada entrada do relatório de rejeições tem somente os campos "line" e "reason"'))
def t1_entradas_so_line_reason() -> None:
    raise NotImplementedError("T1-03: cada entrada do relatório tem somente line e reason")


@then(parsers.re(r"o relatório e o log não contêm (?P<lista>.+)"))
def t1_relatorio_e_log_sem(lista: str) -> None:
    raise NotImplementedError("T1-03: o relatório e o log não contêm")


@then(parsers.re(r"o log não contém (?P<lista>.+)"))
def t1_log_sem(lista: str) -> None:
    raise NotImplementedError("T1-03: o log não contém")


@then(parsers.re(r'o registro da importação não contém "(?P<texto>[^"]*)"'))
def t1_registro_sem(texto: str) -> None:
    raise NotImplementedError("T1-03: o registro da importação não contém")


@then(parsers.re(r'a importação registra o nome "(?P<nome>[^"]*)" e o SHA-256 do arquivo'))
def t1_registra_nome_e_sha(nome: str) -> None:
    raise NotImplementedError("T1-03: a importação registra o nome e o SHA-256")


@then(parsers.re(r"nenhum arquivo criado pela importação resta depois dela"))
def t1_nenhum_arquivo_resta() -> None:
    raise NotImplementedError("T1-03: nenhum arquivo criado pela importação resta depois dela")


@then(parsers.re(r"nenhum lote gravado teve mais de (?P<n>\d+) linhas"))
def t1_lote_maximo(n: str) -> None:
    raise NotImplementedError("T1-03: nenhum lote gravado teve mais de N linhas")


@then(parsers.re(r"o comando termina com código (?P<codigo>\d+)"))
def t1_comando_codigo(codigo: str) -> None:
    raise NotImplementedError("T1-05: o comando termina com código")


@then(
    parsers.re(
        r"a saída contém o identificador da importação, (?P<aceitas>\d+) aceitas"
        r" e (?P<rejeitadas>\d+) rejeitadas"
    )
)
def t1_saida_contem_resumo(aceitas: str, rejeitadas: str) -> None:
    raise NotImplementedError("T1-05: a saída contém o identificador da importação e o resumo")


@then(parsers.re(r"a saída não contém nenhum valor de célula do arquivo"))
def t1_saida_sem_celulas() -> None:
    raise NotImplementedError("T1-05: a saída não contém nenhum valor de célula do arquivo")


@then(parsers.re(r'a saída de erro contém "(?P<texto>[^"]*)"'))
def t1_saida_erro_contem(texto: str) -> None:
    raise NotImplementedError("T1-05: a saída de erro contém")
