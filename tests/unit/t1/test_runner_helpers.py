"""Funções puras do runner da importação (spec 01 §5; R17: só o nome, sem controle)."""

from __future__ import annotations

import pytest

from app.services.ingestion.runner import _safe_filename


@pytest.mark.parametrize(
    ("bruto", "esperado"),
    [
        ("base.csv", "base.csv"),
        ("/a/b/base.csv", "base.csv"),
        ("C:\\Users\\fulano\\leads.csv", "leads.csv"),
        ("dir/", "upload.csv"),
        ("/", "upload.csv"),
        ("", "upload.csv"),
        ("\\", "upload.csv"),
        ("a\u2028b.csv", "ab.csv"),  # separador de linha (Zl)
        ("a\u2029b.csv", "ab.csv"),  # separador de parágrafo (Zp)
        ("x\udcffy.csv", "xy.csv"),  # substituto solto (Cs), inválido em UTF-8
        ("x\u202ey.csv", "xy.csv"),  # controle de direção (Cf)
        ("\u2028/", "upload.csv"),
    ],
)
def test_safe_filename_remove_diretorio_e_caracteres_problematicos(
    bruto: str, esperado: str
) -> None:
    resultado = _safe_filename(bruto)

    assert resultado == esperado
    assert resultado.encode("utf-8") == esperado.encode("utf-8")


def test_safe_filename_so_de_substitutos_cai_no_padrao() -> None:
    assert _safe_filename("\udcff\udcfe") == "upload.csv"


@pytest.mark.parametrize(
    ("bruto", "esperado"),
    [
        ("..", "upload.csv"),
        (".", "upload.csv"),
        ("  ", "upload.csv"),
        (" . . ", "upload.csv"),
        ("a/..", "upload.csv"),
        ("  leads.csv  ", "leads.csv"),
        ('a:b<c>d"e|f?g*h.csv', "abcdefgh.csv"),
        ("C:leads.csv", "Cleads.csv"),
    ],
)
def test_safe_filename_nunca_devolve_nome_so_de_pontos_ou_espacos(
    bruto: str, esperado: str
) -> None:
    assert _safe_filename(bruto) == esperado


async def test_in_thread_cancelled_does_not_leave_unretrieved_exception(
    caplog: pytest.LogCaptureFixture,
) -> None:
    import asyncio
    import gc
    import logging
    import threading

    from app.services.ingestion.runner import _in_thread

    entrou = threading.Event()
    liberar = threading.Event()

    def falha() -> None:
        entrou.set()
        liberar.wait(5)
        raise RuntimeError("SEGREDO-123.456.789-01")

    caplog.set_level(logging.DEBUG, logger="asyncio")
    tarefa = asyncio.create_task(_in_thread(falha))
    await asyncio.to_thread(entrou.wait, 5)
    asyncio.get_running_loop().call_later(0.1, liberar.set)
    tarefa.cancel()
    with pytest.raises(asyncio.CancelledError):
        await tarefa
    gc.collect()
    await asyncio.sleep(0)
    gc.collect()

    assert "never retrieved" not in caplog.text
    assert "SEGREDO" not in caplog.text
