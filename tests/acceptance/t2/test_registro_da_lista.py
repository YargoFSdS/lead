"""Registro do cadastro a partir da lista do RadarLead (spec 02 Parte I, I.7; R10 a R22).

Ativa `registro_da_lista.feature` inteiro (plano T2-02 e T2-03). Os steps comuns à etapa REGISTRY
(elegibilidade, contatos, vínculos, etapa) moram no `conftest.py` da T2. Aqui ficam os steps
deste arquivo: preparação das pastas, a carga, o comando `registry load` e as verificações.
Os `Então` de T2-02 levantam `NotImplementedError("T2-03: …")` até a T2-03.
"""

from __future__ import annotations

import pathlib
import re
import types
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from pytest_bdd import given, parsers, scenarios, then, when

from app import cli
from app.domain.deps import Deps
from app.domain.enums import SharedReason
from app.repositories import domains as domains_repo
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
    t2: T2State, deps: Deps, run: Callable[..., Any], monkeypatch: pytest.MonkeyPatch
) -> Callable[[str, str], None]:
    """Roda a carga da pasta `pasta` com o snapshot `snap` (convenções da T2, plano T2-02)."""

    def _executa(pasta: str, snap: str) -> None:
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


@then(parsers.parse("existem exatamente {n:d} registros do cadastro"))
def _then_quantidade_registros(n: int) -> None:
    raise NotImplementedError("T2-03: existem exatamente N registros do cadastro")


@then(parsers.parse('não existe registro do cadastro para o CNPJ "{cnpj}"'))
def _then_sem_registro(cnpj: str) -> None:
    raise NotImplementedError("T2-03: não existe registro do cadastro para o CNPJ")


@then(parsers.parse('todos os registros do cadastro têm situação {status} e snapshot "{snap}"'))
def _then_situacao_snapshot(status: str, snap: str) -> None:
    raise NotImplementedError("T2-03: todos os registros do cadastro têm situação")


@then(parsers.parse("o resumo da carga informa {lidas:d} linhas lidas e {cruzadas:d} cruzadas"))
def _then_resumo(lidas: int, cruzadas: int) -> None:
    raise NotImplementedError("T2-03: o resumo da carga informa")


@then(parsers.parse("o log da carga informa {n:d} {coisa}"))
def _then_log_carga(n: int, coisa: str) -> None:
    raise NotImplementedError("T2-03: o log da carga informa N …")


@then(parsers.parse('o registro do CNPJ "{cnpj}" indica matriz'))
def _then_indica_matriz(cnpj: str) -> None:
    raise NotImplementedError("T2-03: o registro do CNPJ indica matriz")


@then(parsers.parse('o registro do CNPJ "{cnpj}" não indica matriz'))
def _then_nao_indica_matriz(cnpj: str) -> None:
    raise NotImplementedError("T2-03: o registro do CNPJ não indica matriz")


@then(
    parsers.parse(
        'o registro do CNPJ "{cnpj}" não tem CNAE, natureza jurídica nem data de situação'
    )
)
def _then_sem_cnae(cnpj: str) -> None:
    raise NotImplementedError("T2-03: não tem CNAE, natureza jurídica nem data de situação")


@then(parsers.parse('o registro do CNPJ "{cnpj}" tem domínio de e-mail "{dominio}" do tipo {tipo}'))
def _then_dominio_do_tipo(cnpj: str, dominio: str, tipo: str) -> None:
    raise NotImplementedError("T2-03: tem domínio de e-mail do tipo")


@then(parsers.parse('o registro do CNPJ "{cnpj}" não tem contagem de raízes'))
def _then_sem_raizes(cnpj: str) -> None:
    raise NotImplementedError("T2-03: não tem contagem de raízes")


@then(parsers.parse('o registro do CNPJ "{cnpj}" tem situação {status}'))
def _then_tem_situacao(cnpj: str, status: str) -> None:
    raise NotImplementedError("T2-03: tem situação")


@then(parsers.parse('o registro do CNPJ "{cnpj}" não tem domínio de e-mail nem tipo de domínio'))
def _then_sem_dominio(cnpj: str) -> None:
    raise NotImplementedError("T2-03: não tem domínio de e-mail nem tipo de domínio")


@then(
    parsers.parse('nenhuma coluna do registro do CNPJ "{cnpj}" contém "{texto}" em qualquer caixa')
)
def _then_nenhuma_coluna(cnpj: str, texto: str) -> None:
    raise NotImplementedError("T2-03: nenhuma coluna do registro contém")


@then(parsers.parse('nenhum dado materializado pela carga contém o marcador "{marcador}"'))
def _then_sem_marcador(marcador: str) -> None:
    raise NotImplementedError("T2-03: nenhum dado materializado pela carga contém o marcador")


@then(parsers.parse('nenhum dado materializado pela carga contém "{texto}" em qualquer caixa'))
def _then_sem_texto_materializado(texto: str) -> None:
    raise NotImplementedError("T2-03: nenhum dado materializado pela carga contém o texto")


@then(parsers.parse('o log não contém "{texto}" em qualquer caixa'))
def _then_log_sem_texto(texto: str) -> None:
    raise NotImplementedError("T2-03: o log não contém em qualquer caixa")


@then(parsers.parse('o domínio "{fqdn}" não foi criado na tabela de domínios'))
def _then_dominio_nao_criado(fqdn: str) -> None:
    raise NotImplementedError("T2-03: o domínio não foi criado na tabela de domínios")


@then(parsers.parse('somente o arquivo "{arquivo}" foi aberto'))
def _then_somente_aberto(arquivo: str) -> None:
    raise NotImplementedError("T2-03: somente o arquivo foi aberto")


@then(parsers.parse("a carga falha com o erro {codigo}"))
def _then_carga_falha(codigo: str) -> None:
    raise NotImplementedError("T2-03: a carga falha com o erro")


@then(parsers.parse("o comando termina com código {n:d}"))
def _then_codigo_comando(n: int) -> None:
    raise NotImplementedError("T2-03: o comando termina com código")


@then(parsers.parse("a saída contém {lidas:d} linhas lidas e {cruzadas:d} cruzadas"))
def _then_saida_contagens(lidas: int, cruzadas: int) -> None:
    raise NotImplementedError("T2-03: a saída contém N linhas lidas e M cruzadas")


@then(parsers.parse("a saída não contém CNPJ, domínio, e-mail nem telefone"))
def _then_saida_sem_dados() -> None:
    raise NotImplementedError("T2-03: a saída não contém CNPJ, domínio, e-mail nem telefone")
