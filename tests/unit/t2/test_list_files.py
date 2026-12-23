"""Descoberta dos arquivos da lista do RadarLead (spec 02 Parte I, R17; I.8 test_list_files)."""

from __future__ import annotations

import os
import pathlib
from collections.abc import Callable
from pathlib import Path

import pytest

from app.services.registry.errors import (
    REGISTRY_DIR_NOT_FOUND,
    REGISTRY_FILES_MISSING,
    REGISTRY_READ_ERROR,
    RegistryLoadError,
)
from app.services.registry.list_files import ListFiles, find_list_files, read_header
from tests.fixtures.t2.radarlead.builders import (
    RADARLEAD_HEADER,
    write_generic_csv,
    write_radarlead_csv,
)

pytestmark = pytest.mark.R17

BOM = b"\xef\xbb\xbf"
LEADS = [{"CNPJ": "11.222.333/0001-81"}]
SEM_ID = tuple(c for c in RADARLEAD_HEADER if c != "id")
SEM_ESTADO = tuple(c for c in RADARLEAD_HEADER if c != "Estado")
SEM_VIA = tuple(c for c in RADARLEAD_HEADER if c != "Via/Origem")


def _nomes(res: ListFiles) -> list[str]:
    return [p.name for p in res.accepted]


def _sem_bom(path: Path) -> None:
    path.write_bytes(path.read_bytes().removeprefix(BOM))


def _espiar_open(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Anota o nome de cada arquivo aberto com Path.open (chamar depois de gravar os arquivos)."""
    abertos: list[str] = []
    original = pathlib.Path.open

    def espiao(self: pathlib.Path, *args: object, **kwargs: object) -> object:
        abertos.append(self.name)
        return original(self, *args, **kwargs)

    monkeypatch.setattr(pathlib.Path, "open", espiao)
    return abertos


# --- aceitos -----------------------------------------------------------------


def test_accepts_barbearias_csv_and_uppercase_extension(tmp_path: Path) -> None:
    write_radarlead_csv(tmp_path / "barbearias-SC.csv", LEADS)
    write_radarlead_csv(tmp_path / "X.CSV", LEADS)

    res = find_list_files(tmp_path)

    assert sorted(_nomes(res)) == ["X.CSV", "barbearias-SC.csv"]
    assert res.ignored == 0


@pytest.mark.parametrize("com_bom", [True, False], ids=["com-bom", "sem-bom"])
def test_accepts_with_and_without_bom(tmp_path: Path, com_bom: bool) -> None:
    caminho = tmp_path / "lista.csv"
    write_radarlead_csv(caminho, LEADS)
    if not com_bom:
        _sem_bom(caminho)

    res = find_list_files(tmp_path)

    assert _nomes(res) == ["lista.csv"]


def test_accepts_semicolon_delimited_list(tmp_path: Path) -> None:
    write_radarlead_csv(tmp_path / "lista.csv", LEADS, delimiter=";")

    res = find_list_files(tmp_path)

    assert _nomes(res) == ["lista.csv"]
    assert res.ignored == 0


def test_accepts_header_in_another_order(tmp_path: Path) -> None:
    write_radarlead_csv(tmp_path / "lista.csv", LEADS, header=tuple(reversed(RADARLEAD_HEADER)))

    assert _nomes(find_list_files(tmp_path)) == ["lista.csv"]


def test_accepts_header_in_uppercase(tmp_path: Path) -> None:
    cabecalho = ("ID", "CNPJ", "ESTADO", "VIA/ORIGEM")
    tmp_path.joinpath("lista.csv").write_text(",".join(cabecalho) + "\n", encoding="utf-8")

    assert _nomes(find_list_files(tmp_path)) == ["lista.csv"]


def test_accepted_files_come_in_name_order(tmp_path: Path) -> None:
    write_radarlead_csv(tmp_path / "b.csv", LEADS)
    write_radarlead_csv(tmp_path / "a.csv", LEADS)

    assert _nomes(find_list_files(tmp_path)) == ["a.csv", "b.csv"]


def test_accepts_when_only_second_line_is_not_utf8(tmp_path: Path) -> None:
    caminho = tmp_path / "lista.csv"
    caminho.write_bytes(b"id,cnpj,estado,via/origem\n" + b"\xff\xfe\n")

    assert _nomes(find_list_files(tmp_path)) == ["lista.csv"]


# --- ignorados e contados ----------------------------------------------------


@pytest.mark.parametrize(
    "gravar",
    [
        pytest.param(lambda p: write_generic_csv(p, ["11222333000181"]), id="generico"),
        pytest.param(lambda p: write_radarlead_csv(p, LEADS, header=SEM_ID), id="sem-id"),
        pytest.param(lambda p: write_radarlead_csv(p, LEADS, header=SEM_ESTADO), id="sem-estado"),
        pytest.param(lambda p: write_radarlead_csv(p, LEADS, header=SEM_VIA), id="sem-via"),
        pytest.param(lambda p: p.write_bytes(b""), id="zero-bytes"),
        pytest.param(lambda p: p.write_bytes(b"   \n"), id="so-espacos"),
        pytest.param(
            lambda p: p.write_bytes(b"id,cnpj,estado,via/origem," + b"x" * 70_000 + b"\n"),
            id="primeira-linha-maior-que-64-kib",
        ),
    ],
)
def test_counts_as_ignored_files_without_signature(
    tmp_path: Path, gravar: Callable[[Path], object]
) -> None:
    write_radarlead_csv(tmp_path / "ok.csv", LEADS)
    gravar(tmp_path / "ruim.csv")

    res = find_list_files(tmp_path)

    assert _nomes(res) == ["ok.csv"]
    assert res.ignored == 1


def test_never_opens_non_csv_names_subfolders_or_links(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pasta = tmp_path / "lista"
    pasta.mkdir()
    write_radarlead_csv(pasta / "ok.csv", LEADS)
    (pasta / "lista.json").write_text('{"leads": [{"socios": ["NAO-LER"]}]}', encoding="utf-8")
    (pasta / "planilha.xlsx").write_bytes(b"PK\x03\x04")
    (pasta / "RESUMO.md").write_text("NAO-LER\n", encoding="utf-8")
    (pasta / "dados.zip").write_bytes(b"PK\x03\x04")
    (pasta / "sub").mkdir()
    write_radarlead_csv(pasta / "sub" / "dentro.csv", LEADS)
    (pasta / "pasta.csv").mkdir()
    fora = tmp_path / "fora.csv"
    write_radarlead_csv(fora, LEADS)
    (pasta / "link.csv").symlink_to(fora)

    abertos = _espiar_open(monkeypatch)
    res = find_list_files(pasta)

    assert _nomes(res) == ["ok.csv"]
    assert res.ignored == 0
    assert "ok.csv" in abertos
    for nome in ("lista.json", "planilha.xlsx", "RESUMO.md", "dados.zip"):
        assert nome not in abertos
    for nome in ("sub", "dentro.csv", "pasta.csv", "link.csv", "fora.csv"):
        assert nome not in abertos


def test_read_header_detects_semicolon_and_lowercases_names(tmp_path: Path) -> None:
    caminho = tmp_path / "lista.csv"
    caminho.write_bytes(b"id;CNPJ;Estado;Via/Origem\r\n")

    assert read_header(caminho) == (";", ("id", "cnpj", "estado", "via/origem"))


def test_read_header_uses_comma_when_line_has_both_delimiters(tmp_path: Path) -> None:
    caminho = tmp_path / "lista.csv"
    caminho.write_bytes(b"id;a,b\n")

    resultado = read_header(caminho)

    assert resultado is not None
    assert resultado[0] == ","


# --- erros -------------------------------------------------------------------


def test_missing_directory_raises_dir_not_found(tmp_path: Path) -> None:
    with pytest.raises(RegistryLoadError) as excinfo:
        find_list_files(tmp_path / "nao-existe")

    assert excinfo.value.code == REGISTRY_DIR_NOT_FOUND


def test_file_path_raises_dir_not_found(tmp_path: Path) -> None:
    caminho = tmp_path / "lista.csv"
    write_radarlead_csv(caminho, LEADS)

    with pytest.raises(RegistryLoadError) as excinfo:
        find_list_files(caminho)

    assert excinfo.value.code == REGISTRY_DIR_NOT_FOUND


@pytest.mark.parametrize(
    "preparar",
    [
        pytest.param(lambda p: None, id="pasta-vazia"),
        pytest.param(
            lambda p: write_generic_csv(p / "outra.csv", ["11222333000262"]), id="generico"
        ),
        pytest.param(lambda p: (p / "lista.json").write_text("{}", encoding="utf-8"), id="so-json"),
    ],
)
def test_no_accepted_file_raises_files_missing(
    tmp_path: Path, preparar: Callable[[Path], object]
) -> None:
    preparar(tmp_path)

    with pytest.raises(RegistryLoadError) as excinfo:
        find_list_files(tmp_path)

    assert excinfo.value.code == REGISTRY_FILES_MISSING


def test_invalid_utf8_header_raises_read_error_without_leaking(tmp_path: Path) -> None:
    caminho = tmp_path / "lista.csv"
    caminho.write_bytes(b"id,cnpj,est\xff\xfeado,MARCADOR-CABECALHO\n")

    with pytest.raises(RegistryLoadError) as excinfo:
        find_list_files(tmp_path)

    erro = excinfo.value
    assert erro.code == REGISTRY_READ_ERROR
    assert str(erro) == REGISTRY_READ_ERROR
    assert "MARCADOR-CABECALHO" not in repr(erro)
    assert erro.__cause__ is None


@pytest.mark.skipif(os.geteuid() == 0, reason="root lê arquivo sem permissão")
def test_unreadable_file_raises_read_error(tmp_path: Path) -> None:
    caminho = tmp_path / "lista.csv"
    write_radarlead_csv(caminho, LEADS)
    caminho.chmod(0)
    try:
        with pytest.raises(RegistryLoadError) as excinfo:
            find_list_files(tmp_path)
    finally:
        caminho.chmod(0o644)

    assert excinfo.value.code == REGISTRY_READ_ERROR


@pytest.mark.skipif(os.geteuid() == 0, reason="root lista pasta sem permissão")
def test_unreadable_directory_raises_read_error(tmp_path: Path) -> None:
    pasta = tmp_path / "lista"
    pasta.mkdir()
    write_radarlead_csv(pasta / "ok.csv", LEADS)
    pasta.chmod(0)
    try:
        with pytest.raises(RegistryLoadError) as excinfo:
            find_list_files(pasta)
    finally:
        pasta.chmod(0o755)

    assert excinfo.value.code == REGISTRY_READ_ERROR
