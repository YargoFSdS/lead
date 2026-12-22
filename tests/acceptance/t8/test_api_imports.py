"""Cenários Importação pela API (spec 08, §7.2 e §9).

Os passos HTTP passam por `_envia` do conftest da T8 (a aplicação e a chave ficam lá). Os passos
do importador fake mudam `t8.importer`. Status, problema, texto no corpo e no log ficam no conftest.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

import pytest
from pytest_bdd import given, parsers, scenarios, then, when

from app.core.settings import Settings
from app.domain import constants
from app.domain.deps import Deps
from app.repositories.models import ImportRow
from tests.acceptance.t8._banco import contar
from tests.acceptance.t8.conftest import T8State, _envia

scenarios("t8/api_imports.feature")

UPLOADS = Path(__file__).resolve().parents[2] / "fixtures" / "t8" / "uploads"
ROTA_IMPORTS = "/api/v1/imports"
FRONTEIRA = "fronteira-t8-api-imports"
TAMANHO_DO_BLOCO = 512  # tamanho de cada bloco do corpo enviado sem Content-Length


def _arquivo(nome: str) -> bytes:
    """Conteúdo de um CSV de `tests/fixtures/t8/uploads/`."""
    return (UPLOADS / nome).read_bytes()


def _envia_upload(
    t8: T8State, deps: Deps, settings: Settings, run: Callable[..., Any], **kwargs: Any
) -> None:
    """POST em `/api/v1/imports` com a chave do cenário; o que a rota devolve vai para `t8`."""
    _envia(t8, deps, settings, run, "POST", ROTA_IMPORTS, key=t8.api_key, **kwargs)


async def _em_blocos(corpo: bytes) -> AsyncIterator[bytes]:
    """Gerador assíncrono: httpx envia sem Content-Length (transferência em partes)."""
    for inicio in range(0, len(corpo), TAMANHO_DO_BLOCO):
        yield corpo[inicio : inicio + TAMANHO_DO_BLOCO]


def _multipart_grande(kind: str, tamanho: int) -> bytes:
    """Corpo multipart montado à mão, com a fronteira fixa e um `file` de `tamanho` bytes."""
    cabeca = (
        f"--{FRONTEIRA}\r\n"
        'Content-Disposition: form-data; name="kind"\r\n\r\n'
        f"{kind}\r\n"
        f"--{FRONTEIRA}\r\n"
        'Content-Disposition: form-data; name="file"; filename="grande.csv"\r\n'
        "Content-Type: text/csv\r\n\r\n"
    ).encode()
    cauda = f"\r\n--{FRONTEIRA}--\r\n".encode()
    return cabeca + b"a" * tamanho + cauda


def _kwargs_do_defeito(defeito: str) -> dict[str, Any]:
    """Argumentos do envio para cada defeito do Esquema do Cenário de upload malformado."""
    arquivo = ("empresas_pequeno.csv", _arquivo("empresas_pequeno.csv"), "text/csv")
    if defeito == 'sem o campo "file"':
        # só `files` faz o httpx montar multipart; `data` sozinho iria como urlencoded (415)
        return {"files": {"kind": (None, "COMPANIES")}}
    if defeito == 'sem o campo "kind"':
        return {"files": {"file": arquivo}}
    if defeito == 'com kind "CONTACTS"':
        return {"files": {"file": arquivo}, "data": {"kind": "CONTACTS"}}
    if defeito == 'com Content-Type "application/json"':
        return {
            "content": b'{"kind": "COMPANIES"}',
            "headers": {"Content-Type": "application/json"},
        }
    if defeito == 'com dois campos "file"':
        return {"files": [("file", arquivo), ("file", arquivo)], "data": {"kind": "COMPANIES"}}
    raise AssertionError(f"defeito sem envio definido: {defeito!r}")


# ---------- configuração ----------


@given(parsers.re(r"^o limite de upload configurado em (?P<limite>\d+) bytes$"))
def limite_de_upload(monkeypatch: pytest.MonkeyPatch, limite: str) -> None:
    monkeypatch.setattr(constants, "MAX_UPLOAD_BYTES", int(limite))


@given(
    parsers.re(
        r"^o importador fake aceita (?P<aceitas>\d+) linhas? e rejeita a linha (?P<linha>\d+)"
        r' com motivo "(?P<motivo>[^"]*)"$'
    )
)
def importador_aceita_e_rejeita(t8: T8State, aceitas: str, linha: str, motivo: str) -> None:
    t8.importer.accepted = int(aceitas)
    t8.importer.rejected = [(int(linha), motivo)]


@given(parsers.re(r"^o importador fake aceita (?P<aceitas>\d+) linhas?$"))
def importador_aceita(t8: T8State, aceitas: str) -> None:
    t8.importer.accepted = int(aceitas)


@given(
    parsers.re(r'^o importador fake rejeita a linha (?P<linha>\d+) com motivo "(?P<motivo>[^"]*)"$')
)
def importador_rejeita(t8: T8State, linha: str, motivo: str) -> None:
    t8.importer.accepted = 1
    t8.importer.rejected = [(int(linha), motivo)]


@given(parsers.re(r'^o importador fake falha com o erro de arquivo "(?P<codigo>[^"]*)"$'))
def importador_falha(t8: T8State, codigo: str) -> None:
    t8.importer.file_error = codigo


# ---------- chamadas ----------


@when(
    parsers.re(
        r'^o cliente autenticado envia o arquivo "(?P<arquivo>[^"]*)" com kind "(?P<kind>[^"]*)"$'
    )
)
def envia_arquivo_da_fixture(
    t8: T8State,
    deps: Deps,
    settings: Settings,
    run: Callable[..., Any],
    arquivo: str,
    kind: str,
) -> None:
    _envia_upload(
        t8,
        deps,
        settings,
        run,
        files={"file": (arquivo, _arquivo(arquivo), "text/csv")},
        data={"kind": kind},
    )


@when(
    parsers.re(
        r"^o cliente autenticado envia um arquivo de (?P<tamanho>\d+) bytes"
        r' com kind "(?P<kind>[^"]*)"$'
    )
)
def envia_arquivo_grande(
    t8: T8State,
    deps: Deps,
    settings: Settings,
    run: Callable[..., Any],
    tamanho: str,
    kind: str,
) -> None:
    _envia_upload(
        t8,
        deps,
        settings,
        run,
        files={"file": ("grande.csv", b"a" * int(tamanho), "text/csv")},
        data={"kind": kind},
    )


@when(
    parsers.re(
        r"^o cliente autenticado envia em blocos, sem Content-Length, um arquivo de "
        r'(?P<tamanho>\d+) bytes com kind "(?P<kind>[^"]*)"$'
    )
)
def envia_em_blocos(
    t8: T8State,
    deps: Deps,
    settings: Settings,
    run: Callable[..., Any],
    tamanho: str,
    kind: str,
) -> None:
    corpo = _multipart_grande(kind, int(tamanho))
    _envia_upload(
        t8,
        deps,
        settings,
        run,
        content=_em_blocos(corpo),
        headers={"Content-Type": f"multipart/form-data; boundary={FRONTEIRA}"},
    )


@when(
    parsers.re(
        r"^o cliente autenticado envia um upload "
        r'(?P<defeito>sem o campo "file"|sem o campo "kind"|com kind "CONTACTS"'
        r'|com Content-Type "application/json"|com dois campos "file")$'
    )
)
def envia_upload_malformado(
    t8: T8State,
    deps: Deps,
    settings: Settings,
    run: Callable[..., Any],
    defeito: str,
) -> None:
    _envia_upload(t8, deps, settings, run, **_kwargs_do_defeito(defeito))


@when(
    parsers.re(
        r'^o cliente autenticado envia um arquivo com nome "(?P<nome>[^"]*)"'
        r' e kind "(?P<kind>[^"]*)"$'
    )
)
def envia_com_nome(
    t8: T8State,
    deps: Deps,
    settings: Settings,
    run: Callable[..., Any],
    nome: str,
    kind: str,
) -> None:
    _envia_upload(
        t8,
        deps,
        settings,
        run,
        files={"file": (nome, _arquivo("empresas_pequeno.csv"), "text/csv")},
        data={"kind": kind},
    )


# ---------- verificações ----------


@then(
    parsers.re(
        r'^o corpo tem "row_count" (?P<total>\d+), "accepted_count" (?P<aceitas>\d+)'
        r' e "rejected_count" (?P<rejeitadas>\d+)$'
    )
)
def corpo_tem_contagens(t8: T8State, total: str, aceitas: str, rejeitadas: str) -> None:
    assert t8.response is not None, f"a aplicação não devolveu resposta ({t8.error!r})"
    corpo = t8.response.json()
    assert corpo["row_count"] == int(total)
    assert corpo["accepted_count"] == int(aceitas)
    assert corpo["rejected_count"] == int(rejeitadas)


@then(
    parsers.re(
        r'^o relatório de rejeição tem exatamente os campos "(?P<campo_a>[^"]*)"'
        r' e "(?P<campo_b>[^"]*)" em cada item$'
    )
)
def relatorio_tem_campos_exatos(t8: T8State, campo_a: str, campo_b: str) -> None:
    assert t8.response is not None, f"a aplicação não devolveu resposta ({t8.error!r})"
    relatorio = t8.response.json()["rejected_report"]
    assert relatorio, "o relatório de rejeição deveria ter itens"
    for item in relatorio:
        assert set(item) == {campo_a, campo_b}


@then(
    parsers.re(
        r"^o importador fake foi chamado (?P<vezes>\d+) (?:vez|vezes)"
        r' com kind "(?P<kind>[^"]*)"$'
    )
)
def importador_foi_chamado(t8: T8State, vezes: str, kind: str) -> None:
    kinds = [chamada_kind for chamada_kind, _ in t8.importer.calls]
    assert kinds == [kind] * int(vezes)


@then(parsers.re(r"^o importador fake não foi chamado$"))
def importador_nao_foi_chamado(t8: T8State) -> None:
    assert t8.importer.calls == []


@then(parsers.re(r'^o importador fake recebeu o nome de arquivo "(?P<nome>[^"]*)"$'))
def importador_recebeu_nome(t8: T8State, nome: str) -> None:
    assert [filename for _, filename in t8.importer.calls] == [nome]


@then(parsers.re(r'^nenhuma linha foi criada na tabela "imports"$'))
def nenhuma_importacao_criada(t8: T8State, run: Callable[..., Any]) -> None:
    assert contar(run, t8.session_factory, ImportRow) == 0
