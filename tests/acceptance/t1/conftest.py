"""Steps da trilha T1 (importação de empresas), usados pelos `.feature` de `tests/acceptance/t1/`.

Steps da importação de arquivo (gerar, importar, resultado), de banco, de log e privacidade, de
supressão, de falha simulada, de lotes e de linha de comando. A captura de log (formatada e bruta)
começa na fixture `t1`, antes do Quando; os steps de "não contém" usam a captura bruta (sem máscara)
e exigem que a importação tenha logado `import.completed` ou `import.failed`.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import re
import shlex
import tempfile
import types
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from pytest_bdd import given, parsers, then, when
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import cli as app_cli
from app.core.clock import FrozenClock
from app.core.errors import AppError
from app.domain.deps import Deps
from app.domain.enums import (
    CompanyDomainState,
    ContactOrigin,
    ContactType,
    DomainLinkStatus,
    DomainSource,
    Eligibility,
    ImportKind,
    ImportStatus,
    SuppressionReason,
)
from app.domain.models import ImportSummary
from app.repositories import companies as companies_repo
from app.repositories import suppression as suppression_repo
from app.repositories.models import CompanyRow, ImportRow
from app.services.ingestion import runner
from tests.acceptance.t1._arquivos import empresas_ficticias, escreve_csv
from tests.acceptance.t1._banco import Banco, todo_texto
from tests.acceptance.t1._captura import CapturaBruta
from tests.conftest import TEST_NOW, Fakes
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
    bruto: CapturaBruta = field(default_factory=CapturaBruta)


@pytest.fixture
def captura_bruta() -> Iterator[CapturaBruta]:
    captura = CapturaBruta()
    logger = logging.getLogger("app")
    logger.addHandler(captura)
    try:
        yield captura
    finally:
        logger.removeHandler(captura)


@pytest.fixture
def t1(tmp_path: Path, log_lines: list[str], captura_bruta: CapturaBruta) -> T1State:
    # `log_lines` e a captura bruta vêm antes de qualquer Quando: dependem só desta fixture.
    del log_lines
    tempdir = tmp_path / "tmp"
    tempdir.mkdir()
    return T1State(arquivos=tmp_path / "arquivos", tempdir=tempdir, bruto=captura_bruta)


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
    if defeito == "com um documento JSON de leads":
        return _DOCUMENTO_JSON.encode()
    raise ValueError(f"defeito desconhecido: {defeito}")


# Export JSON do RadarLead (nunca lido: spec 01 §2). A primeira linha é só `{`.
_DOCUMENTO_JSON = (
    "{\n"
    '  "nicho": "barbearias",\n'
    '  "uf": "SC",\n'
    '  "gerado_em": "2026-12-21T12:00:00",\n'
    '  "total": 1,\n'
    '  "leads": [\n'
    '    {"id": "11222333000181", "CNPJ": "11.222.333/0001-81", "Razão Social": "Exemplo"}\n'
    "  ]\n"
    "}\n"
)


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


def _eventos(log_lines: list[str]) -> list[dict[str, Any]]:
    return [json.loads(linha) for linha in log_lines]


def _ultimo_evento(log_lines: list[str], evento: str) -> dict[str, Any]:
    encontrados = [e for e in _eventos(log_lines) if e.get("event") == evento]
    assert encontrados, f"o log não tem nenhum evento {evento}"
    return encontrados[-1]


def _contadores(log_lines: list[str]) -> dict[str, int]:
    """Contadores da última `import.completed`. Chave ausente vale 0: só chaves > 0 são gravadas."""
    return dict(_ultimo_evento(log_lines, "import.completed").get("counters", {}))


def _com_prefixo(contadores: dict[str, int], prefixo: str) -> dict[str, int]:
    return {
        chave.removeprefix(prefixo): valor
        for chave, valor in contadores.items()
        if chave.startswith(prefixo)
    }


def _aspas(lista: str) -> list[str]:
    return re.findall(r'"([^"]*)"', lista)


def _suprime(
    deps: Deps,
    fakes: Fakes,
    db_session: AsyncSession,
    run: Callable[..., Any],
    tipo: ContactType,
    valor: str,
) -> None:
    run(
        suppression_repo.add_suppression(
            db_session,
            contact_type=tipo,
            normalized_value=valor,
            reason=SuppressionReason.OPPOSITION,
            pepper=deps.settings.pepper,
            now=TEST_NOW,
        )
    )
    fakes.suppression.suppress(tipo, valor)


def _sem_sequencia(
    db_session: AsyncSession, run: Callable[..., Any], t1: T1State, valor: str
) -> None:
    # a mensagem não cita o valor: ele é dado pessoal ou o próprio marcador do cenário
    t1.bruto.exige_importacao_logada()
    assert valor not in todo_texto(db_session, run), "a sequência aparece em alguma tabela"
    assert not t1.bruto.contem(valor), "a sequência aparece no log"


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
def t1_empresa_ja_existe(
    db_session: AsyncSession,
    run: Callable[..., Any],
    make_company: Callable[..., CompanyRow],
    cnpj: str,
    razao: str,
    elegibilidade: str,
    estado: str,
) -> None:
    empresa = make_company(name=razao, cnpj=cnpj)
    run(
        companies_repo.set_eligibility(
            db_session, empresa.id, Eligibility(elegibilidade), now=TEST_NOW
        )
    )
    atualizada = run(
        companies_repo.set_domain_state(
            db_session, empresa.id, CompanyDomainState(estado), now=TEST_NOW
        )
    )
    assert atualizada, "estado de domínio não foi aplicado"


@given(parsers.re(r'que "(?P<dominio>[^"]*)" está na lista de provedores gratuitos'))
def t1_provedor_gratuito(t1: T1State, dominio: str) -> None:
    t1.is_free_domain = lambda candidato: candidato == dominio


@given(parsers.re(r'o e-mail "(?P<valor>[^"]*)" está na lista de supressão'))
def t1_email_suprimido(
    deps: Deps, fakes: Fakes, db_session: AsyncSession, run: Callable[..., Any], valor: str
) -> None:
    _suprime(deps, fakes, db_session, run, ContactType.EMAIL, valor)


@given(parsers.re(r'o telefone "(?P<valor>[^"]*)" está na lista de supressão'))
def t1_telefone_suprimido(
    deps: Deps, fakes: Fakes, db_session: AsyncSession, run: Callable[..., Any], valor: str
) -> None:
    _suprime(deps, fakes, db_session, run, ContactType.PHONE, valor)


@given(parsers.re(r'o e-mail "(?P<valor>[^"]*)" foi suprimido e o contato armazenado foi excluído'))
def t1_email_suprimido_depois(
    deps: Deps, fakes: Fakes, db_session: AsyncSession, run: Callable[..., Any], valor: str
) -> None:
    # add_suppression apaga o contato armazenado na mesma transação
    _suprime(deps, fakes, db_session, run, ContactType.EMAIL, valor)


@given(
    parsers.re(
        r'a importação do arquivo "(?P<nome>[^"]*)" foi interrompida depois do primeiro lote'
    )
)
def t1_importacao_interrompida(
    importar: Callable[[str], None], t1: T1State, monkeypatch: pytest.MonkeyPatch, nome: str
) -> None:
    async def queda(*_args: Any, **_kwargs: Any) -> None:
        raise RuntimeError("queda simulada")

    with monkeypatch.context() as contexto:
        contexto.setattr(runner, "finish_import", queda, raising=False)
        importar(nome)
    assert isinstance(t1.error, RuntimeError), repr(t1.error)
    t1.error = None


@contextlib.contextmanager
def _logger_raiz_preservado() -> Iterator[None]:
    """`configure_logging` troca os handlers do logger raiz; o cenário precisa dos seus de volta."""
    raiz = logging.getLogger()
    handlers = raiz.handlers[:]
    nivel = raiz.level
    try:
        yield
    finally:
        raiz.handlers[:] = handlers
        raiz.setLevel(nivel)


@when(parsers.re(r'o comando "(?P<comando>[^"]*)" é executado'))
def t1_comando_executado(
    t1: T1State,
    deps: Deps,
    run: Callable[..., Any],
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    comando: str,
) -> None:
    # O comando lê o arquivo pelo nome relativo, como no terminal do operador.
    t1.arquivos.mkdir(parents=True, exist_ok=True)
    monkeypatch.chdir(t1.arquivos)
    monkeypatch.setattr(app_cli, "build_deps", lambda: deps)
    # D4 (aprovada): `main` usa asyncio.run, que abriria outro laço; o `run` dos testes é o laço
    # onde a conexão do `deps` vive. Só o nome dentro de app.cli é trocado; app/cli.py não muda.
    monkeypatch.setattr(app_cli, "asyncio", types.SimpleNamespace(run=run))
    monkeypatch.setattr(tempfile, "tempdir", str(t1.tempdir))
    capsys.readouterr()
    with _logger_raiz_preservado():
        t1.cli_code = app_cli.main(shlex.split(comando))
    t1.cli_out, t1.cli_err = capsys.readouterr()


@then(parsers.re(r"existem exatamente (?P<n>\d+) empresas no banco"))
def t1_empresas_no_banco(db_session: AsyncSession, run: Callable[..., Any], n: str) -> None:
    assert len(Banco(db_session, run).empresas()) == int(n)


@then(parsers.re(r"existe exatamente (?P<n>\d+) importação de empresas registrada"))
def t1_importacao_registrada(db_session: AsyncSession, run: Callable[..., Any], n: str) -> None:
    assert len(Banco(db_session, run).importacoes(ImportKind.COMPANIES)) == int(n)


@then(parsers.re(r"existem exatamente (?P<n>\d+) importações de empresas registradas"))
def t1_importacoes_registradas(db_session: AsyncSession, run: Callable[..., Any], n: str) -> None:
    assert len(Banco(db_session, run).importacoes(ImportKind.COMPANIES)) == int(n)


@then(parsers.re(r"não existe importação registrada"))
def t1_nenhuma_importacao_registrada(db_session: AsyncSession, run: Callable[..., Any]) -> None:
    assert Banco(db_session, run).importacoes() == []


@then(parsers.re(r"nenhum CNPJ aparece em mais de uma empresa"))
def t1_nenhum_cnpj_repetido(db_session: AsyncSession, run: Callable[..., Any]) -> None:
    cnpjs = [empresa.cnpj for empresa in Banco(db_session, run).empresas()]
    assert len(set(cnpjs)) == len(cnpjs)


@then(parsers.re(r"nenhuma empresa teve a data de atualização alterada"))
def t1_nenhuma_data_alterada(db_session: AsyncSession, run: Callable[..., Any]) -> None:
    empresas = Banco(db_session, run).empresas()
    assert empresas, "nenhuma empresa no banco"
    assert all(empresa.updated_at == TEST_NOW for empresa in empresas)


@then(parsers.re(r"o resultado aponta para a mesma importação da primeira vez"))
def t1_mesma_importacao(t1: T1State) -> None:
    assert len(t1.summaries) >= 2, "a reimportação não gerou resumo"
    primeiro, ultimo = t1.summaries[0], t1.summaries[-1]
    assert ultimo.import_id == primeiro.import_id
    assert ultimo.already_imported


@then(parsers.re(r'existe uma empresa com CNPJ "(?P<cnpj>[^"]*)" e raiz "(?P<raiz>[^"]*)"'))
def t1_existe_empresa_com_raiz(
    db_session: AsyncSession, run: Callable[..., Any], cnpj: str, raiz: str
) -> None:
    assert Banco(db_session, run).empresa(cnpj).cnpj_root == raiz


@then(parsers.re(r'a empresa "(?P<cnpj>[^"]*)" tem raiz "(?P<raiz>[^"]*)" e é matriz'))
def t1_empresa_matriz(
    db_session: AsyncSession, run: Callable[..., Any], cnpj: str, raiz: str
) -> None:
    empresa = Banco(db_session, run).empresa(cnpj)
    assert empresa.cnpj_root == raiz
    assert empresa.is_head is True


@then(parsers.re(r'a empresa "(?P<cnpj>[^"]*)" tem raiz "(?P<raiz>[^"]*)" e não é matriz'))
def t1_empresa_filial(
    db_session: AsyncSession, run: Callable[..., Any], cnpj: str, raiz: str
) -> None:
    empresa = Banco(db_session, run).empresa(cnpj)
    assert empresa.cnpj_root == raiz
    assert empresa.is_head is False


@then(parsers.re(r'a empresa "(?P<cnpj>[^"]*)" tem razão social "(?P<razao>[^"]*)"'))
def t1_empresa_razao_social(
    db_session: AsyncSession, run: Callable[..., Any], cnpj: str, razao: str
) -> None:
    assert Banco(db_session, run).empresa(cnpj).legal_name == razao


@then(
    parsers.re(
        r'a empresa "(?P<cnpj>[^"]*)" tem razão social "(?P<razao>[^"]*)"'
        r' e nome fantasia "(?P<fantasia>[^"]*)"'
    )
)
def t1_empresa_razao_e_fantasia(
    db_session: AsyncSession, run: Callable[..., Any], cnpj: str, razao: str, fantasia: str
) -> None:
    empresa = Banco(db_session, run).empresa(cnpj)
    assert empresa.legal_name == razao
    assert empresa.trade_name == fantasia


@then(parsers.re(r'a empresa "(?P<cnpj>[^"]*)" tem nome fantasia "(?P<fantasia>[^"]*)"'))
def t1_empresa_nome_fantasia(
    db_session: AsyncSession, run: Callable[..., Any], cnpj: str, fantasia: str
) -> None:
    assert Banco(db_session, run).empresa(cnpj).trade_name == fantasia


@then(
    parsers.re(r'a empresa "(?P<cnpj>[^"]*)" tem cidade "(?P<cidade>[^"]*)" e UF "(?P<uf>[^"]*)"')
)
def t1_empresa_cidade_uf(
    db_session: AsyncSession, run: Callable[..., Any], cnpj: str, cidade: str, uf: str
) -> None:
    empresa = Banco(db_session, run).empresa(cnpj)
    assert empresa.city == cidade
    assert empresa.state == uf


@then(
    parsers.re(
        r'a empresa "(?P<cnpj>[^"]*)" continua com elegibilidade (?P<elegibilidade>[A-Z_]+)'
        r" e estado de domínio (?P<estado>[A-Z_]+)"
    )
)
def t1_empresa_continua(
    db_session: AsyncSession,
    run: Callable[..., Any],
    cnpj: str,
    elegibilidade: str,
    estado: str,
) -> None:
    empresa = Banco(db_session, run).empresa(cnpj)
    assert empresa.eligibility == Eligibility(elegibilidade)
    assert empresa.domain_state == CompanyDomainState(estado)


@then(
    parsers.re(
        r'a empresa "(?P<cnpj>[^"]*)" tem um vínculo CANDIDATE de origem (?P<origem>[A-Z_]+)'
        r' com o domínio "(?P<dominio>[^"]*)"'
    )
)
def t1_empresa_vinculo_candidate(
    db_session: AsyncSession, run: Callable[..., Any], cnpj: str, origem: str, dominio: str
) -> None:
    banco = Banco(db_session, run)
    vinculos = banco.vinculos(banco.empresa(cnpj).id)
    assert any(
        vinculo.status == DomainLinkStatus.CANDIDATE
        and vinculo.source == DomainSource(origem)
        and vinculo.decided_by is None
        and dominio_linkado.fqdn == dominio
        for vinculo, dominio_linkado in vinculos
    ), "vínculo CANDIDATE com a origem e o domínio não encontrado"


@then(parsers.re(r'não existe domínio "(?P<dominio>[^"]*)" na tabela de domínios'))
def t1_nao_existe_dominio(db_session: AsyncSession, run: Callable[..., Any], dominio: str) -> None:
    assert Banco(db_session, run).dominios(dominio) == []


@then(parsers.re(r'nenhum vínculo da empresa "(?P<cnpj>[^"]*)" está CONFIRMED'))
def t1_nenhum_vinculo_confirmado(
    db_session: AsyncSession, run: Callable[..., Any], cnpj: str
) -> None:
    banco = Banco(db_session, run)
    vinculos = banco.vinculos(banco.empresa(cnpj).id)
    assert all(vinculo.status != DomainLinkStatus.CONFIRMED for vinculo, _ in vinculos)


@then(parsers.re(r'a empresa "(?P<cnpj>[^"]*)" não tem nenhum vínculo de domínio'))
def t1_empresa_sem_vinculo(db_session: AsyncSession, run: Callable[..., Any], cnpj: str) -> None:
    banco = Banco(db_session, run)
    assert banco.vinculos(banco.empresa(cnpj).id) == []


@then(parsers.re(r'a empresa "(?P<cnpj>[^"]*)" não tem nenhum contato'))
def t1_empresa_sem_contato(db_session: AsyncSession, run: Callable[..., Any], cnpj: str) -> None:
    banco = Banco(db_session, run)
    assert banco.contatos(banco.empresa(cnpj).id) == []


@then(parsers.re(r"a empresa do arquivo não tem nenhum contato"))
def t1_empresa_do_arquivo_sem_contato(db_session: AsyncSession, run: Callable[..., Any]) -> None:
    banco = Banco(db_session, run)
    empresas = banco.empresas()
    assert len(empresas) == 1, f"{len(empresas)} empresas no banco, não 1"
    assert banco.contatos(empresas[0].id) == []


@then(parsers.re(r'a empresa "(?P<cnpj>[^"]*)" tem exatamente (?P<n>\d+) contatos'))
def t1_empresa_quantos_contatos(
    db_session: AsyncSession, run: Callable[..., Any], cnpj: str, n: str
) -> None:
    banco = Banco(db_session, run)
    assert len(banco.contatos(banco.empresa(cnpj).id)) == int(n)


def _tem_contato(
    banco: Banco, cnpj: str, tipo: ContactType, valor: str, origem: ContactOrigin
) -> bool:
    return any(
        contato.type == tipo and contato.normalized_value == valor and contato.origin == origem
        for contato in banco.contatos(banco.empresa(cnpj).id)
    )


@then(
    parsers.re(
        r'a empresa "(?P<cnpj>[^"]*)" tem o contato de e-mail "(?P<valor>[^"]*)"'
        r" de origem (?P<origem>[A-Z_]+)"
    )
)
def t1_contato_email(
    db_session: AsyncSession, run: Callable[..., Any], cnpj: str, valor: str, origem: str
) -> None:
    banco = Banco(db_session, run)
    assert _tem_contato(banco, cnpj, ContactType.EMAIL, valor, ContactOrigin(origem))


@then(
    parsers.re(
        r'a empresa "(?P<cnpj>[^"]*)" tem o contato de telefone "(?P<valor>[^"]*)"'
        r" de origem (?P<origem>[A-Z_]+)"
    )
)
def t1_contato_telefone(
    db_session: AsyncSession, run: Callable[..., Any], cnpj: str, valor: str, origem: str
) -> None:
    banco = Banco(db_session, run)
    assert _tem_contato(banco, cnpj, ContactType.PHONE, valor, ContactOrigin(origem))


@then(
    parsers.re(
        r'o contato "(?P<valor>[^"]*)" da empresa "(?P<cnpj>[^"]*)"'
        r" não está marcado como pessoa física nem como desofuscado"
    )
)
def t1_contato_sem_marca(
    db_session: AsyncSession, run: Callable[..., Any], valor: str, cnpj: str
) -> None:
    banco = Banco(db_session, run)
    contatos = [c for c in banco.contatos(banco.empresa(cnpj).id) if c.normalized_value == valor]
    assert len(contatos) == 1
    assert contatos[0].looks_personal is False
    assert contatos[0].deobfuscated is False


@then(parsers.re(r'a empresa "(?P<cnpj>[^"]*)" não tem UF, contatos nem vínculos de domínio'))
def t1_empresa_vazia(db_session: AsyncSession, run: Callable[..., Any], cnpj: str) -> None:
    banco = Banco(db_session, run)
    empresa = banco.empresa(cnpj)
    assert empresa.state is None
    assert banco.contatos(empresa.id) == []
    assert banco.vinculos(empresa.id) == []


@then(parsers.re(r'as (?P<n>\d+) empresas pertencem à importação de "(?P<nome>[^"]*)"'))
def t1_empresas_da_importacao(
    db_session: AsyncSession, run: Callable[..., Any], n: str, nome: str
) -> None:
    banco = Banco(db_session, run)
    importacoes = banco.importacoes_por_nome(nome)
    assert len(importacoes) == 1, f"{len(importacoes)} importações com esse nome, não 1"
    empresas = banco.empresas()
    assert len(empresas) == int(n)
    assert all(empresa.import_id == importacoes[0].id for empresa in empresas)


@then(parsers.re(r"o log da importação conta (?P<n>\d+) avisos do tipo \"(?P<tipo>[^\"]*)\""))
def t1_log_conta_avisos(log_lines: list[str], n: str, tipo: str) -> None:
    assert _contadores(log_lines).get(f"import.warnings.{tipo}", 0) == int(n)


@then(parsers.re(r"o log da importação conta 1 aviso de cada tipo: (?P<lista>.+)"))
def t1_log_conta_um_aviso_cada(log_lines: list[str], lista: str) -> None:
    # counters só traz chaves com valor > 0: a comparação exata também diz que não há outro tipo
    esperados = dict.fromkeys(_aspas(lista), 1)
    assert _com_prefixo(_contadores(log_lines), "import.warnings.") == esperados


@then(parsers.re(r"o log da importação conta (?P<n>\d+) contatos suprimidos"))
def t1_log_conta_suprimidos(log_lines: list[str], n: str) -> None:
    assert _contadores(log_lines).get("import.contacts_suppressed", 0) == int(n)


@then(parsers.re(r'o log da importação informa o formato "(?P<formato>[^"]*)"'))
def t1_log_informa_formato(log_lines: list[str], formato: str) -> None:
    assert _ultimo_evento(log_lines, "import.started").get("format") == formato


@then(parsers.re(r"o log da importação conta os estados de lead: (?P<lista>.+)"))
def t1_log_conta_estados(log_lines: list[str], lista: str) -> None:
    # lista no formato: 1 "confirmed", 1 "hint" ...; estado não listado tem de valer 0
    esperados = {nome: int(n) for n, nome in re.findall(r'(\d+) "([^"]*)"', lista)}
    obtidos = _com_prefixo(_contadores(log_lines), "import.lead_state.")
    assert obtidos == esperados


@then(parsers.re(r'a sequência "(?P<valor>[^"]*)" não aparece em nenhuma tabela nem no log'))
def t1_sequencia_ausente(
    db_session: AsyncSession, run: Callable[..., Any], t1: T1State, valor: str
) -> None:
    _sem_sequencia(db_session, run, t1, valor)


@then(parsers.re(r'o marcador "(?P<valor>[^"]*)" não aparece em nenhuma tabela nem no log'))
def t1_marcador_ausente(
    db_session: AsyncSession, run: Callable[..., Any], t1: T1State, valor: str
) -> None:
    _sem_sequencia(db_session, run, t1, valor)


@then(parsers.re(r'nenhum dado lido do arquivo contém o marcador "(?P<valor>[^"]*)"'))
def t1_marcador_nao_lido(t1: T1State, valor: str) -> None:
    assert t1.read_batches, "nenhum lote foi lido"
    for lote in t1.read_batches:
        for linha in lote:
            assert not any(valor in chave for chave in linha.cells), "marcador numa coluna lida"
            assert not any(valor in texto for texto in linha.cells.values())


@then(
    parsers.re(
        r"cada entrada do relatório de rejeições tem somente os campos \"line\" e \"reason\""
    )
)
def t1_entradas_so_line_reason(
    t1: T1State, db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    for entrada in _linha_do_arquivo(t1, db_session, run).rejected_report:
        assert set(entrada) == {"line", "reason"}, sorted(entrada)


@then(parsers.re(r"o relatório e o log não contêm (?P<lista>.+)"))
def t1_relatorio_e_log_sem(
    t1: T1State, db_session: AsyncSession, run: Callable[..., Any], lista: str
) -> None:
    t1.bruto.exige_importacao_logada()
    relatorio = json.dumps(
        _linha_do_arquivo(t1, db_session, run).rejected_report, ensure_ascii=False
    )
    for texto in _aspas(lista):
        assert texto not in relatorio, "texto no relatório de rejeições"
        assert not t1.bruto.contem(texto), "texto no log"


@then(parsers.re(r"o log não contém (?P<lista>.+)"))
def t1_log_sem(t1: T1State, lista: str) -> None:
    t1.bruto.exige_importacao_logada()
    for texto in _aspas(lista):
        assert not t1.bruto.contem(texto), "texto no log"


@then(parsers.re(r'o registro da importação não contém "(?P<texto>[^"]*)"'))
def t1_registro_sem(
    t1: T1State, db_session: AsyncSession, run: Callable[..., Any], texto: str
) -> None:
    registro = _linha_do_arquivo(t1, db_session, run)
    for coluna in ImportRow.__table__.columns:
        assert texto not in str(getattr(registro, coluna.key)), "texto no registro da importação"


@then(parsers.re(r'a importação registra o nome "(?P<nome>[^"]*)" e o SHA-256 do arquivo'))
def t1_registra_nome_e_sha(
    t1: T1State, db_session: AsyncSession, run: Callable[..., Any], nome: str
) -> None:
    registro = _linha_do_arquivo(t1, db_session, run)
    assert registro.filename == nome
    digest = hashlib.sha256(_caminho(t1, _ultimo(t1)).read_bytes()).hexdigest()
    assert registro.sha256 == digest


@then(parsers.re(r"nenhum arquivo criado pela importação resta depois dela"))
def t1_nenhum_arquivo_resta(t1: T1State) -> None:
    # o runner cria o temporário em `tempfile.tempdir` (= t1.tempdir, spec R14/§5); varre-se todo o
    # tmp_path, exceto a pasta dos arquivos de entrada, que a importação não pode mexer
    raiz = t1.tempdir.parent
    restos = [c for c in raiz.rglob("*") if t1.arquivos not in (c, *c.parents)]
    assert [c for c in restos if c != t1.tempdir] == [], "arquivo criado pela importação restou"


@then(parsers.re(r"nenhum lote gravado teve mais de (?P<n>\d+) linhas"))
def t1_lote_maximo(t1: T1State, n: str) -> None:
    assert t1.batch_sizes, "nenhum lote foi gravado"
    assert max(t1.batch_sizes) <= int(n), f"lote de {max(t1.batch_sizes)} linhas"
    # R14: lotes cheios de `n` linhas; o número de lotes é o teto de total / n
    total = sum(t1.batch_sizes)
    esperado = -(-total // int(n))
    assert len(t1.batch_sizes) == esperado, f"{len(t1.batch_sizes)} lotes, não {esperado}"


@then(parsers.re(r"o comando termina com código (?P<codigo>\d+)"))
def t1_comando_codigo(t1: T1State, codigo: str) -> None:
    assert t1.cli_code == int(codigo), f"código {t1.cli_code}, não {codigo}"


@then(
    parsers.re(
        r"a saída contém o identificador da importação, (?P<aceitas>\d+) aceitas"
        r" e (?P<rejeitadas>\d+) rejeitadas"
    )
)
def t1_saida_contem_resumo(
    t1: T1State, db_session: AsyncSession, run: Callable[..., Any], aceitas: str, rejeitadas: str
) -> None:
    # a última linha não vazia é o JSON do resumo; as linhas de log vêm antes
    linhas = [linha for linha in t1.cli_out.splitlines() if linha.strip()]
    assert linhas, "a saída está vazia"
    resumo = json.loads(linhas[-1])
    assert resumo["accepted_count"] == int(aceitas)
    assert resumo["rejected_count"] == int(rejeitadas)
    assert resumo["row_count"] == int(aceitas) + int(rejeitadas)
    ids = [str(linha.id) for linha in Banco(db_session, run).importacoes()]
    assert resumo["import_id"] in ids, "o identificador não existe em imports"


@then(parsers.re(r"a saída não contém nenhum valor de célula do arquivo"))
def t1_saida_sem_celulas(t1: T1State) -> None:
    for valores in t1.cells.values():
        for valor in valores:
            if len(valor) >= 4:
                assert valor not in t1.cli_out, "valor de célula na saída"


@then(parsers.re(r'a saída de erro contém "(?P<texto>[^"]*)"'))
def t1_saida_erro_contem(t1: T1State, texto: str) -> None:
    # R16: `stderr` recebe só o código de erro
    assert t1.cli_err.strip() == texto, "a saída de erro não é só o código esperado"
