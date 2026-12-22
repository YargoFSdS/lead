"""Limites de upload e nome de arquivo (spec 08, §6 R4, §8 `test_upload_limits.py`). Sem banco."""

from __future__ import annotations

import logging
import re

import pytest

from app.api.errors import ApiError
from app.api.uploads import (
    UPLOAD_CHUNK_BYTES,
    check_declared_length,
    count_limited,
    safe_upload_filename,
)

PADRAO = re.compile(r"^[A-Za-z0-9._-]{1,100}$")


class Fonte:
    def __init__(self, total: int) -> None:
        self.restante = total
        self.leituras = 0

    async def read(self, size: int) -> bytes:
        self.leituras += 1
        n = min(size, self.restante)
        self.restante -= n
        return b"x" * n


def test_declarado_acima_do_limite_levanta_413() -> None:
    with pytest.raises(ApiError) as exc:
        check_declared_length("5121", 5120)
    assert exc.value.code == "API_PAYLOAD_TOO_LARGE"
    assert exc.value.status == 413


@pytest.mark.parametrize("valor", ["5120", None, "abc"])
def test_declarado_aceito_ou_nao_decide(valor: str | None) -> None:
    check_declared_length(valor, 5120)


async def test_exatamente_no_limite_aceito() -> None:
    assert await count_limited(Fonte(1024).read, 1024) == 1024


async def test_um_byte_acima_do_limite_levanta_413() -> None:
    with pytest.raises(ApiError) as exc:
        await count_limited(Fonte(1025).read, 1024)
    assert exc.value.code == "API_PAYLOAD_TOO_LARGE"


async def test_para_no_primeiro_bloco_que_ultrapassa() -> None:
    fonte = Fonte(3 * UPLOAD_CHUNK_BYTES)
    with pytest.raises(ApiError):
        await count_limited(fonte.read, 100_000)
    assert fonte.leituras == 2


@pytest.mark.parametrize(
    ("bruto", "esperado"),
    [
        ("../../etc/base de clientes.csv", "base_de_clientes.csv"),
        ("C:\\tmp\\a.csv", "a.csv"),
        ("", "upload.csv"),
        (None, "upload.csv"),
        ("///", "upload.csv"),
        ("a" * 300, "a" * 100),
        ("campanha-restaurantes-RJ-20261222.csv", "campanha-restaurantes-RJ-20261222.csv"),
    ],
)
def test_nome_sanitizado(bruto: str | None, esperado: str) -> None:
    assert safe_upload_filename(bruto) == esperado


@pytest.mark.parametrize(
    ("bruto", "proibidos"),
    [
        ("lista joao.silva@empresa.example.csv", ["joao.silva", "@"]),
        ("clientes 21 98888-7777.csv", ["98888", "7777"]),
        ("cpf 123.456.789-01.csv", ["123", "456", "789"]),
    ],
)
def test_nome_mascarado(bruto: str, proibidos: list[str]) -> None:
    resultado = safe_upload_filename(bruto)
    assert PADRAO.match(resultado)
    for p in proibidos:
        assert p not in resultado


def test_nao_loga(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.DEBUG):
        safe_upload_filename("lista joao.silva@empresa.example.csv")
    assert caplog.records == []
