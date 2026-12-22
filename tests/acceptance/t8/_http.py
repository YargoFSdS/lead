"""Cliente HTTP, leitura de CSV e marcadores dos steps da T8 (spec 08, §7 e convenções do plano)."""

from __future__ import annotations

import csv
import io
import uuid
from collections.abc import Callable
from typing import Any

import httpx
from fastapi import FastAPI

CHAVE = "chave-de-teste-0123456789abcdef0123"
CABECALHO_CHAVE = "X-API-Key"
BASE_URL = "http://test"

_MARCAS_NO_TEXTO: tuple[tuple[str, str], ...] = (
    ("<TAB>", "\t"),
    ("<CR>", "\r"),
    ("<LF>", "\n"),
    ("<129 caracteres>", "a" * 129),
)


def call(
    run: Callable[..., Any],
    app: FastAPI,
    method: str,
    path: str,
    *,
    key: str | None,
    json: Any = None,
    content: bytes | None = None,
    headers: dict[str, str] | None = None,
    files: Any = None,
    data: dict[str, str] | None = None,
) -> httpx.Response:
    """Chama a aplicação em processo (ASGI, sem socket).

    `key`: `None` = sem cabeçalho `X-API-Key`; `""` = cabeçalho vazio; outro valor = a chave.
    Exceção da aplicação vira a resposta 500 (`raise_app_exceptions=False`), como no servidor
    real; só `NotImplementedError` (stub de outra tarefa) sai para quem chama.
    """
    cabecalhos = dict(headers or {})
    if key is not None:
        cabecalhos[CABECALHO_CHAVE] = key

    escapou: list[BaseException] = []

    async def _observada(scope: Any, receive: Any, send: Any) -> None:
        try:
            await app(scope, receive, send)
        except BaseException as exc:
            escapou.append(exc)
            raise

    async def _envia() -> httpx.Response:
        transporte = httpx.ASGITransport(app=_observada, raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transporte, base_url=BASE_URL) as cliente:
            return await cliente.request(
                method,
                path,
                json=json,
                content=content,
                headers=cabecalhos,
                files=files,
                data=data,
            )

    resposta: httpx.Response = run(_envia())
    for exc in escapou:
        if isinstance(exc, NotImplementedError):
            raise exc
    return resposta


def parse_csv(resposta: httpx.Response) -> tuple[list[str], list[list[str]]]:
    """Devolve `(cabeçalho, linhas de dados)` do corpo CSV decodificado em UTF-8."""
    texto = resposta.content.decode("utf-8")
    linhas = list(csv.reader(io.StringIO(texto, newline="")))
    if not linhas:
        raise AssertionError("o corpo CSV está vazio")
    return linhas[0], linhas[1:]


def marcador(texto: str) -> str | None:
    """Aplica os marcadores de tabela de teste; `<ausente>` vira `None`, `<vazia>` vira `""`."""
    if texto == "<ausente>":
        return None
    if texto == "<vazia>":
        return ""
    resultado = texto
    while "<uuid-qualquer>" in resultado:
        resultado = resultado.replace("<uuid-qualquer>", str(uuid.uuid4()), 1)
    for marca, valor in _MARCAS_NO_TEXTO:
        resultado = resultado.replace(marca, valor)
    return resultado


def decode_literal(texto: str) -> str | None:
    """Literal entre aspas de um step: tira as aspas de fora, troca `\\"` por `"` e marca.

    Aceita o texto com as aspas de fora (como o step captura) ou sem elas.
    """
    interno = texto[1:-1] if len(texto) >= 2 and texto[0] == texto[-1] == '"' else texto
    return marcador(interno.replace('\\"', '"'))
