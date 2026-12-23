"""Registro do cadastro a partir da lista do RadarLead (spec 02 Parte I, I.7; R10 a R22).

Ativa `registro_da_lista.feature` inteiro (plano T2-02 e T2-03). Os steps comuns à etapa REGISTRY
(elegibilidade, contatos, vínculos, etapa) moram no `conftest.py` da T2. Aqui ficam os steps
deste arquivo: preparação das pastas, a carga, o comando `registry load` e as verificações.
Os `Então` verificam o que a spec manda (T2-03).
"""

from __future__ import annotations

import json
import pathlib
import re
import types
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from pytest_bdd import given, parsers, scenarios, then, when
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import cli
from app.domain.deps import Deps
from app.domain.enums import EmailDomainKind, SharedReason
from app.repositories import domains as domains_repo
from app.repositories.models import DomainRow, RegistryRecordRow
from app.services.registry import loader
from app.services.registry.errors import RegistryLoadError
from tests.acceptance.conftest import ScenarioState
from tests.acceptance.t2.conftest import T2State
from tests.fixtures.t2.radarlead.builders import write_generic_csv, write_radarlead_csv

scenarios("t2/registro_da_lista.feature")

_ISCA = "NAO-LER isca"


# --- Helpers ---------------------------------------------------------------------------------


def _leads(tabela: list[list[str]]) -> list[dict[str, str]]:
    """Tabela do Gherkin (cabeçalho e linhas) para dicionários título → valor."""
    cabecalho, *linhas = tabela
    return [dict(zip(cabecalho, linha, strict=True)) for linha in linhas]


def _pasta(t2: T2State, nome: str) -> Path:
    """Cria a pasta `nome` dentro de `t2.root` e a registra em `t2.folders`."""
    caminho = t2.root / nome
    caminho.mkdir(parents=True, exist_ok=True)
    t2.folders[nome] = caminho
    return caminho


def _instala_espioes(t2: T2State, monkeypatch: pytest.MonkeyPatch) -> None:
    """Anota os lotes lidos e os arquivos abertos dentro de `t2.root` (convenções da T2)."""
    original_lotes: Any = getattr(loader, "iter_list_batches", None)

    def espia_lotes(*args: Any, **kwargs: Any) -> Any:
        for lote in original_lotes(*args, **kwargs):
            t2.batches.append(list(lote))
            yield lote

    original_open: Any = pathlib.Path.open

    def espia_open(self: Path, *args: Any, **kwargs: Any) -> Any:
        if self.is_relative_to(t2.root):
            t2.opened.append(self.name)
        return original_open(self, *args, **kwargs)

    monkeypatch.setattr(loader, "iter_list_batches", espia_lotes, raising=False)
    monkeypatch.setattr(pathlib.Path, "open", espia_open)


@pytest.fixture
def carregar(
    t2: T2State,
    ctx: ScenarioState,
    deps: Deps,
    run: Callable[..., Any],
    monkeypatch: pytest.MonkeyPatch,
) -> Callable[[str, str], None]:
    """Roda a carga da pasta `pasta` com o snapshot `snap` (convenções da T2, plano T2-02)."""

    def _executa(pasta: str, snap: str) -> None:
        ctx.extra["snapshot"] = snap
        _instala_espioes(t2, monkeypatch)
        kwargs: dict[str, Any] = {}
        if t2.is_free_domain is not None:
            kwargs["is_free_domain"] = t2.is_free_domain
        try:
            resumo = run(
                loader.run_load(deps, directory=t2.folders[pasta], snapshot=snap, **kwargs)
            )
        except RegistryLoadError as erro:
            t2.error = erro
        else:
            t2.summaries.append(resumo)

    return _executa


# --- Dado ------------------------------------------------------------------------------------


@given(parsers.parse("as empresas importadas com CNPJ {resto}"))
def _given_empresas(resto: str, ctx: ScenarioState, make_company: Callable[..., Any]) -> None:
    for cnpj in re.findall(r'"([^"]*)"', resto):
        row = make_company(name=cnpj, cnpj=cnpj)
        ctx.companies[cnpj] = row.id
        ctx.cnpjs[cnpj] = cnpj


@given(parsers.parse('uma pasta de lista "{pasta}" com o arquivo "{arquivo}":'))
def _given_pasta_com_arquivo(
    pasta: str, arquivo: str, datatable: list[list[str]], t2: T2State
) -> None:
    pasta_criada = _pasta(t2, pasta)
    t2.cells.extend(write_radarlead_csv(pasta_criada / arquivo, _leads(datatable)))


@given(parsers.parse('a pasta "{pasta}" também tem o arquivo do RadarLead "{arquivo}":'))
def _given_pasta_tem_arquivo(
    pasta: str, arquivo: str, datatable: list[list[str]], t2: T2State
) -> None:
    pasta_criada = _pasta(t2, pasta)
    t2.cells.extend(write_radarlead_csv(pasta_criada / arquivo, _leads(datatable)))


@given(parsers.re(r'^a pasta "(?P<pasta>[^"]*)" também contém os arquivos (?P<arquivos>.+)$'))
def _given_pasta_com_arquivos(pasta: str, arquivos: str, t2: T2State) -> None:
    pasta_criada = _pasta(t2, pasta)
    for nome in re.findall(r'"([^"]*)"', arquivos):
        (pasta_criada / nome).write_text(_ISCA, encoding="utf-8")


@given(
    parsers.parse('a pasta "{pasta}" também contém um CSV genérico "{arquivo}" com o CNPJ "{cnpj}"')
)
def _given_pasta_com_generico(pasta: str, arquivo: str, cnpj: str, t2: T2State) -> None:
    pasta_criada = _pasta(t2, pasta)
    t2.cells.extend(write_generic_csv(pasta_criada / arquivo, [cnpj]))


@given(
    parsers.re(
        r'^uma pasta de lista "(?P<pasta>[^"]*)" '
        r"(?P<defeito>inexistente|vazia|só com um CSV genérico"
        r'|só com o arquivo "barbearias-SC\.json")$'
    )
)
def _given_pasta_defeituosa(pasta: str, defeito: str, t2: T2State) -> None:
    if defeito == "inexistente":
        t2.folders[pasta] = t2.root / pasta
        return
    pasta_criada = _pasta(t2, pasta)
    if defeito == "só com um CSV genérico":
        write_generic_csv(pasta_criada / "outra.csv", ["11222333000262"])
    elif defeito == 'só com o arquivo "barbearias-SC.json"':
        (pasta_criada / "barbearias-SC.json").write_text(_ISCA, encoding="utf-8")


@given(parsers.parse('que "{dominio}" está na lista de provedores gratuitos'))
def _given_provedor_gratuito(dominio: str, t2: T2State) -> None:
    t2.is_free_domain = lambda domain: domain == dominio


@given(parsers.parse('o domínio "{fqdn}" está marcado como compartilhado com o motivo {motivo}'))
def _given_dominio_compartilhado(
    fqdn: str, motivo: str, db_session: Any, run: Callable[..., Any], clock: Any
) -> None:
    dominio = run(domains_repo.get_or_create_domain(db_session, fqdn))
    run(domains_repo.mark_shared(db_session, dominio.id, SharedReason[motivo], now=clock.now()))


@given(parsers.parse('a carga da lista "{pasta}" com snapshot "{snap}" foi executada'))
def _given_carga_executada(pasta: str, snap: str, carregar: Callable[[str, str], None]) -> None:
    carregar(pasta, snap)


# --- Quando ----------------------------------------------------------------------------------


@when(parsers.parse('a carga da lista "{pasta}" com snapshot "{snap}" é executada'))
def _when_carga_executada(pasta: str, snap: str, carregar: Callable[[str, str], None]) -> None:
    carregar(pasta, snap)


@when(
    parsers.re(
        r'^o comando "registry load" é executado com a pasta "(?P<pasta>[^"]*)" '
        r'e "--snapshot (?P<snap>[^"]*)"$'
    )
)
def _when_comando_registry_load(
    pasta: str,
    snap: str,
    t2: T2State,
    deps: Deps,
    run: Callable[..., Any],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _instala_espioes(t2, monkeypatch)
    monkeypatch.setattr(cli, "build_deps", lambda: deps)
    monkeypatch.setattr(cli, "asyncio", types.SimpleNamespace(run=run))
    monkeypatch.setattr(cli, "configure_logging", lambda *_args, **_kwargs: None)
    caminho = t2.folders.get(pasta, t2.root / pasta)
    t2.cli_code = cli.main(["registry", "load", "--dir", str(caminho), "--snapshot", snap])
    capturado = capsys.readouterr()
    t2.cli_out = capturado.out
    t2.cli_err = capturado.err


# --- Então (verificações: T2-03) -------------------------------------------------------------

_MAPA_LOG: dict[str, str] = {
    "importados sem registro": "imported_without_record",
    "e-mails sem domínio aproveitável": "email_domain_invalid",
    "arquivos ignorados": "files_ignored",
    "linhas ilegíveis": "rows_malformed",
    "registros ignorados por snapshot mais antigo": "skipped_older_snapshot",
}


def _registros(db_session: AsyncSession, run: Callable[..., Any]) -> list[RegistryRecordRow]:
    db_session.expire_all()
    return list(run(db_session.scalars(select(RegistryRecordRow))).all())


def _registro(
    cnpj: str, db_session: AsyncSession, run: Callable[..., Any]
) -> RegistryRecordRow | None:
    db_session.expire_all()
    consulta = select(RegistryRecordRow).where(RegistryRecordRow.cnpj == cnpj)
    return run(db_session.scalars(consulta)).one_or_none()


def _registro_da_empresa(
    cnpj: str, db_session: AsyncSession, run: Callable[..., Any]
) -> RegistryRecordRow:
    registro = _registro(cnpj, db_session, run)
    assert registro is not None, "o CNPJ pedido não tem registro do cadastro"
    return registro


def _textos_materializados(t2: T2State) -> list[str]:
    assert t2.batches, "a carga não leu nenhum lote"
    textos: list[str] = []
    for lote in t2.batches:
        for linha in lote:
            for chave, valor in linha.items():
                textos.append(chave)
                if valor is not None:
                    textos.append(valor)
    return textos


@then(parsers.parse("existem exatamente {n:d} registros do cadastro"))
def _then_quantidade_registros(n: int, db_session: AsyncSession, run: Callable[..., Any]) -> None:
    assert len(_registros(db_session, run)) == n


@then(parsers.parse('não existe registro do cadastro para o CNPJ "{cnpj}"'))
def _then_sem_registro(cnpj: str, db_session: AsyncSession, run: Callable[..., Any]) -> None:
    assert _registro(cnpj, db_session, run) is None


@then(parsers.parse('todos os registros do cadastro têm situação {status} e snapshot "{snap}"'))
def _then_situacao_snapshot(
    status: str, snap: str, db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    registros = _registros(db_session, run)
    assert registros, "não há registro do cadastro para verificar"
    for registro in registros:
        assert registro.status.value == status
        assert registro.snapshot == snap


@then(parsers.parse("o resumo da carga informa {lidas:d} linhas lidas e {cruzadas:d} cruzadas"))
def _then_resumo(lidas: int, cruzadas: int, t2: T2State, ctx: ScenarioState) -> None:
    assert t2.summaries, "a carga não devolveu resumo"
    resumo = t2.summaries[-1]
    assert resumo.rows_scanned == lidas
    assert resumo.rows_matched == cruzadas
    assert resumo.snapshot == ctx.extra["snapshot"]


@then(parsers.parse("o log da carga informa {n:d} {coisa}"))
def _then_log_carga(n: int, coisa: str, log_lines: list[str]) -> None:
    campo = _MAPA_LOG.get(coisa)
    if campo is None:
        raise AssertionError(f"frase fora do mapa de convenções: {coisa}")
    eventos = [json.loads(linha) for linha in log_lines]
    concluidos = [e for e in eventos if e.get("event") == "registry.load.completed"]
    assert concluidos, "o log não tem registry.load.completed"
    assert concluidos[-1][campo] == n


@then(parsers.parse('o registro do CNPJ "{cnpj}" indica matriz'))
def _then_indica_matriz(cnpj: str, db_session: AsyncSession, run: Callable[..., Any]) -> None:
    assert _registro_da_empresa(cnpj, db_session, run).is_head is True


@then(parsers.parse('o registro do CNPJ "{cnpj}" não indica matriz'))
def _then_nao_indica_matriz(cnpj: str, db_session: AsyncSession, run: Callable[..., Any]) -> None:
    assert _registro_da_empresa(cnpj, db_session, run).is_head is False


@then(
    parsers.parse(
        'o registro do CNPJ "{cnpj}" não tem CNAE, natureza jurídica nem data de situação'
    )
)
def _then_sem_cnae(cnpj: str, db_session: AsyncSession, run: Callable[..., Any]) -> None:
    registro = _registro_da_empresa(cnpj, db_session, run)
    assert registro.cnae_main is None
    assert registro.legal_nature_code is None
    assert registro.status_date is None


@then(parsers.parse('o registro do CNPJ "{cnpj}" tem domínio de e-mail "{dominio}" do tipo {tipo}'))
def _then_dominio_do_tipo(
    cnpj: str, dominio: str, tipo: str, db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    registro = _registro_da_empresa(cnpj, db_session, run)
    assert registro.email_domain == dominio
    assert registro.email_domain_kind == EmailDomainKind[tipo]


@then(parsers.parse('o registro do CNPJ "{cnpj}" não tem contagem de raízes'))
def _then_sem_raizes(cnpj: str, db_session: AsyncSession, run: Callable[..., Any]) -> None:
    assert _registro_da_empresa(cnpj, db_session, run).email_domain_root_count is None


@then(parsers.parse('o registro do CNPJ "{cnpj}" tem situação {status}'))
def _then_tem_situacao(
    cnpj: str, status: str, db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    assert _registro_da_empresa(cnpj, db_session, run).status.value == status


@then(parsers.parse('o registro do CNPJ "{cnpj}" não tem domínio de e-mail nem tipo de domínio'))
def _then_sem_dominio(cnpj: str, db_session: AsyncSession, run: Callable[..., Any]) -> None:
    registro = _registro_da_empresa(cnpj, db_session, run)
    assert registro.email_domain is None
    assert registro.email_domain_kind is None


@then(
    parsers.parse('nenhuma coluna do registro do CNPJ "{cnpj}" contém "{texto}" em qualquer caixa')
)
def _then_nenhuma_coluna(
    cnpj: str, texto: str, db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    registro = _registro_da_empresa(cnpj, db_session, run)
    for coluna in RegistryRecordRow.__table__.columns:
        valor = getattr(registro, coluna.key)
        assert texto.lower() not in str(valor).lower()


@then(parsers.parse('nenhum dado materializado pela carga contém o marcador "{marcador}"'))
def _then_sem_marcador(marcador: str, t2: T2State) -> None:
    for texto in _textos_materializados(t2):
        assert marcador not in texto


@then(parsers.parse('nenhum dado materializado pela carga contém "{texto}" em qualquer caixa'))
def _then_sem_texto_materializado(texto: str, t2: T2State) -> None:
    for materializado in _textos_materializados(t2):
        assert texto.lower() not in materializado.lower()


@then(parsers.parse('o log não contém "{texto}" em qualquer caixa'))
def _then_log_sem_texto(texto: str, log_lines: list[str]) -> None:
    for linha in log_lines:
        assert texto.lower() not in linha.lower()


@then(parsers.parse('o domínio "{fqdn}" não foi criado na tabela de domínios'))
def _then_dominio_nao_criado(fqdn: str, db_session: AsyncSession, run: Callable[..., Any]) -> None:
    db_session.expire_all()
    encontrados = run(db_session.scalars(select(DomainRow).where(DomainRow.fqdn == fqdn))).first()
    assert encontrados is None


@then(parsers.parse('somente o arquivo "{arquivo}" foi aberto'))
def _then_somente_aberto(arquivo: str, t2: T2State) -> None:
    assert t2.opened, "nenhum arquivo foi aberto"
    assert set(t2.opened) == {arquivo}


@then(parsers.parse("a carga falha com o erro {codigo}"))
def _then_carga_falha(codigo: str, t2: T2State) -> None:
    assert isinstance(t2.error, RegistryLoadError)
    assert t2.error.code == codigo
    assert str(t2.error) == codigo


@then(parsers.parse("o comando termina com código {n:d}"))
def _then_codigo_comando(n: int, t2: T2State) -> None:
    assert t2.cli_code == n


@then(parsers.parse("a saída contém {lidas:d} linhas lidas e {cruzadas:d} cruzadas"))
def _then_saida_contagens(lidas: int, cruzadas: int, t2: T2State) -> None:
    linhas = [linha for linha in t2.cli_out.splitlines() if linha.strip()]
    assert linhas, "o comando não imprimiu nada"
    dados = json.loads(linhas[-1])
    assert dados["rows_scanned"] == lidas
    assert dados["rows_matched"] == cruzadas


@then(parsers.parse("a saída não contém CNPJ, domínio, e-mail nem telefone"))
def _then_saida_sem_dados(t2: T2State, ctx: ScenarioState) -> None:
    saida = t2.cli_out
    assert "@" not in saida
    for celula in t2.cells:
        if len(celula) >= 4:
            assert celula not in saida
    for cnpj in ctx.companies:
        assert cnpj not in saida
