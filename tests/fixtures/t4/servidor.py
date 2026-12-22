"""DSL do step `o servidor em "<ip>" <resto>`: traduz a frase em rotas da rede falsa (T4-02).

Cada forma é casada com `fullmatch` na frase inteira. Forma desconhecida levanta
`NotImplementedError`, para que um texto novo do `.feature` quebre alto e claro.
"""

from __future__ import annotations

import gzip
import re
from collections.abc import Callable

from tests.fixtures.t4.rede import FakeNet, Reply, html, redirect, status

CHUNK_BYTES = 65_536
HTML_TYPE = "text/html; charset=utf-8"
_ALVO = r' para o host "(?P<host>[^"]*)"(?: no caminho "(?P<caminho>[^"]*)")?'

_Tratador = Callable[[re.Match[str], str, FakeNet], None]


def _serve(net: FakeNet, ip: str, m: re.Match[str], reply: Reply) -> None:
    net.serve(ip, m.group("host"), reply, path=m.group("caminho"))


def _html_simples(m: re.Match[str], ip: str, net: FakeNet) -> None:
    _serve(net, ip, m, html())


def _redirecionamento(m: re.Match[str], ip: str, net: FakeNet) -> None:
    cookie = m.group("cookie")
    headers = {} if cookie is None else {"Set-Cookie": cookie}
    _serve(net, ip, m, redirect(m.group("loc"), status=int(m.group("code")), **headers))


def _cadeia_de_redirecionamentos(m: re.Match[str], ip: str, net: FakeNet) -> None:
    pares = re.findall(r'"([^"]*)" para "([^"]*)"', m.group("pares"))
    origens = {origem for origem, _ in pares}
    for origem, destino in pares:
        net.serve(ip, m.group("host"), redirect(destino, status=302), path=origem)
    for _, destino in pares:
        if destino not in origens:
            net.serve(ip, m.group("host"), html(), path=destino)


def _content_length(m: re.Match[str], ip: str, net: FakeNet) -> None:
    _serve(net, ip, m, html(**{"Content-Length": m.group("n")}))


def _blocos_sem_length(m: re.Match[str], ip: str, net: FakeNet) -> None:
    cheios, resto = divmod(int(m.group("n")), CHUNK_BYTES)
    chunks: list[bytes] = [b"a" * CHUNK_BYTES] * cheios
    if resto:
        chunks.append(b"a" * resto)
    _serve(net, ip, m, Reply(headers={"content-type": HTML_TYPE}, chunks=chunks))


def _gzip(m: re.Match[str], ip: str, net: FakeNet) -> None:
    corpo = gzip.compress(b"a" * int(m.group("m")))
    headers = {"content-type": HTML_TYPE, "content-encoding": "gzip"}
    _serve(net, ip, m, Reply(headers=headers, chunks=(corpo,)))


def _tamanho_exato(m: re.Match[str], ip: str, net: FakeNet) -> None:
    corpo = b"a" * int(m.group("n"))
    _serve(net, ip, m, Reply(headers={"content-type": HTML_TYPE}, chunks=(corpo,)))


def _lento(m: re.Match[str], ip: str, net: FakeNet) -> None:
    bloco = b"a" * CHUNK_BYTES
    chunks = (bloco,) * int(m.group("n"))
    _serve(
        net,
        ip,
        m,
        Reply(headers={"content-type": HTML_TYPE}, chunks=chunks, seconds_per_chunk=1.0),
    )


def _content_type(m: re.Match[str], ip: str, net: FakeNet) -> None:
    _serve(net, ip, m, html(content_type=m.group("ct")))


def _sem_content_type(m: re.Match[str], ip: str, net: FakeNet) -> None:
    _serve(net, ip, m, html(content_type=None))


def _retry_after(m: re.Match[str], ip: str, net: FakeNet) -> None:
    _serve(net, ip, m, status(429, **{"Retry-After": m.group("v")}))


def _contendo(m: re.Match[str], ip: str, net: FakeNet) -> None:
    _serve(net, ip, m, html(f"<html><body><p>{m.group('texto')}</p></body></html>"))


def _status(m: re.Match[str], ip: str, net: FakeNet) -> None:
    _serve(net, ip, m, status(int(m.group("code"))))


_FORMAS: list[tuple[re.Pattern[str], _Tratador]] = [
    (
        re.compile(r'redireciona (?P<pares>.+) no host "(?P<host>[^"]*)"'),
        _cadeia_de_redirecionamentos,
    ),
    (re.compile(r"responde 200 com HTML" + _ALVO), _html_simples),
    (
        re.compile(
            r'responde (?P<code>3\d\d) com Location "(?P<loc>[^"]*)"'
            r'(?: e Set-Cookie "(?P<cookie>[^"]*)")?' + _ALVO
        ),
        _redirecionamento,
    ),
    (re.compile(r"responde 200 com HTML e Content-Length (?P<n>\d+)" + _ALVO), _content_length),
    (
        re.compile(r"transmite HTML sem Content-Length em blocos até (?P<n>\d+) bytes" + _ALVO),
        _blocos_sem_length,
    ),
    (
        re.compile(
            r"responde 200 com HTML gzip de (?P<n>\d+) bytes que descomprime para (?P<m>\d+) bytes"
            + _ALVO
        ),
        _gzip,
    ),
    (re.compile(r"responde 200 com HTML de (?P<n>\d+) bytes" + _ALVO), _tamanho_exato),
    (
        re.compile(r"entrega o corpo aos poucos e só terminaria em (?P<n>\d+) segundos" + _ALVO),
        _lento,
    ),
    (re.compile(r'responde 200 com Content-Type "(?P<ct>[^"]*)"' + _ALVO), _content_type),
    (re.compile(r"responde 200 sem Content-Type" + _ALVO), _sem_content_type),
    (re.compile(r'responde 429 com Retry-After "(?P<v>[^"]*)"' + _ALVO), _retry_after),
    (re.compile(r'responde 200 com HTML contendo "(?P<texto>[^"]*)"' + _ALVO), _contendo),
    (re.compile(r"responde (?P<code>\d{3})" + _ALVO), _status),
]


def interpreta(resto: str, ip: str, net: FakeNet) -> None:
    """Registra na rede falsa as rotas descritas por `resto` para o servidor em `ip`."""
    for padrao, tratador in _FORMAS:
        m = padrao.fullmatch(resto)
        if m is not None:
            tratador(m, ip, net)
            return
    raise NotImplementedError(f"T4-02: {resto}")
