"""Linha de comando (spec 00, §5.10; R23 parcial, R12). Sem engine real: `build_deps` é trocado."""

from __future__ import annotations

import importlib
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest


@pytest.fixture
def cli(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    mod = importlib.import_module("app.cli")
    monkeypatch.setattr(mod, "build_deps", lambda *a, **k: object())
    return mod


def test_sem_comando_e_erro_de_uso(cli: Any) -> None:
    assert cli.main([]) == 2


def test_import_arquivo_inexistente(cli: Any, tmp_path: Path) -> None:
    assert cli.main(["import-companies", "--file", str(tmp_path / "inexistente.csv")]) == 2


def test_import_stub_nao_implementado(
    cli: Any, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    arq = tmp_path / "empresas.csv"
    arq.write_bytes(b"cnpj\n")
    assert cli.main(["import-companies", "--file", str(arq)]) == 1
    err = capsys.readouterr().err
    assert "not implemented" in err
    assert "Traceback" not in err


def test_registry_snapshot_invalido(cli: Any, tmp_path: Path) -> None:
    argv = ["registry", "load", "--dir", str(tmp_path), "--snapshot", "2026-13"]
    assert cli.main(argv) == 2


def test_registry_diretorio_inexistente(cli: Any, tmp_path: Path) -> None:
    argv = ["registry", "load", "--dir", str(tmp_path / "nada"), "--snapshot", "2026-01"]
    assert cli.main(argv) == 2


def test_registry_stub_nao_implementado(cli: Any, tmp_path: Path) -> None:
    argv = ["registry", "load", "--dir", str(tmp_path), "--snapshot", "2026-01"]
    assert cli.main(argv) == 1


def test_eval_domains_stub_nao_implementado(cli: Any, tmp_path: Path) -> None:
    arq = tmp_path / "golden.csv"
    arq.write_text("cnpj,expected_domain\n")
    assert cli.main(["eval-domains", "--golden", str(arq)]) == 1


def test_eval_domains_arquivo_inexistente(cli: Any, tmp_path: Path) -> None:
    assert cli.main(["eval-domains", "--golden", str(tmp_path / "x.csv")]) == 2


def test_app_error_imprime_so_error_code(
    cli: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from app.core.errors import PermanentError

    async def falha(*_a: object, **_k: object) -> None:
        raise PermanentError("a@b.com", error_code="DOMAIN_GOLDEN_INVALID")

    monkeypatch.setattr(cli, "evaluate_domains", falha)
    arq = tmp_path / "g.csv"
    arq.write_text("x")
    assert cli.main(["eval-domains", "--golden", str(arq)]) == 1
    err = capsys.readouterr().err
    assert "DOMAIN_GOLDEN_INVALID" in err
    assert "a@b.com" not in err


def test_sucesso_imprime_json_de_uma_linha(
    cli: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    class Resumo:
        def model_dump_json(self) -> str:
            return '{"ok":true}'

    async def ok(*_a: object, **_k: object) -> Resumo:
        return Resumo()

    monkeypatch.setattr(cli, "evaluate_domains", ok)
    arq = tmp_path / "g.csv"
    arq.write_text("x")
    assert cli.main(["eval-domains", "--golden", str(arq)]) == 0
    assert capsys.readouterr().out == '{"ok":true}\n'
