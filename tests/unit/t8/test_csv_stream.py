"""`encode_csv`: codificação incremental do CSV (spec 08, §8; R12, R16).

Sem banco e sem rede.
"""

from __future__ import annotations

import csv
import io
from collections.abc import AsyncIterator, Iterable, Sequence

import pytest

from app.services.export.csv_stream import encode_csv


async def _aiter(linhas: Iterable[Sequence[str]]) -> AsyncIterator[Sequence[str]]:
    for linha in linhas:
        yield linha


async def _coleta(saida: AsyncIterator[bytes]) -> bytes:
    return b"".join([bloco async for bloco in saida])


async def test_cabecalho_sem_linhas_gera_uma_linha_em_crlf() -> None:
    resultado = await _coleta(encode_csv(("a", "b"), _aiter([])))

    assert resultado == b'"a","b"\r\n'


async def test_celula_com_aspas_virgula_e_ponto_e_virgula_volta_como_uma_celula() -> None:
    resultado = await _coleta(encode_csv(("a", "b"), _aiter([('x"y', "1,2;3")])))
    texto = resultado.decode("utf-8")

    assert '"x""y"' in texto
    assert list(csv.reader(io.StringIO(texto, newline=""))) == [["a", "b"], ['x"y', "1,2;3"]]


async def test_todas_as_celulas_entre_aspas_sem_bom_e_com_acentos() -> None:
    resultado = await _coleta(encode_csv(("razao",), _aiter([["Comércio"]])))

    assert resultado == '"razao"\r\n"Comércio"\r\n'.encode()
    assert not resultado.startswith(b"\xef\xbb\xbf")


async def test_linha_com_numero_de_celulas_diferente_do_cabecalho_levanta_value_error() -> None:
    with pytest.raises(ValueError, match="cabeçalho tem 2"):
        await _coleta(encode_csv(("a", "b"), _aiter([("1",)])))


async def test_consumir_o_primeiro_bloco_nao_consome_o_iterador_de_linhas_inteiro() -> None:
    consumidas = 0

    async def linhas() -> AsyncIterator[Sequence[str]]:
        nonlocal consumidas
        for indice in range(1000):
            consumidas += 1
            yield (str(indice), "x")

    saida = encode_csv(("a", "b"), linhas())
    primeiro = await saida.__anext__()

    assert primeiro == b'"a","b"\r\n'
    assert consumidas <= 1
