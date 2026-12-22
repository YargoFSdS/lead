"""Testes da DSL de servidor do arnês da T4 (uma linha por forma do `.feature`)."""

from __future__ import annotations

import gzip

import httpx
import pytest

from app.core.clock import FrozenClock
from tests.fixtures.t4.rede import FakeNet
from tests.fixtures.t4.servidor import interpreta

IP = "203.0.113.10"
HOST = "empresa.example"
HTML = "text/html; charset=utf-8"


async def get(net: FakeNet, path: str = "/x") -> tuple[httpx.Response, list[bytes]]:
    """GET em modo de transmissão: devolve os cabeçalhos e os blocos crus do corpo."""
    cliente = httpx.AsyncClient(transport=net.transport(), trust_env=False)
    async with cliente, cliente.stream("GET", f"http://{IP}{path}", headers={"Host": HOST}) as resp:
        chunks = [chunk async for chunk in resp.aiter_raw()]
        return resp, chunks


async def test_responde_200_com_html(net: FakeNet) -> None:
    interpreta(f'responde 200 com HTML para o host "{HOST}"', IP, net)
    resp, chunks = await get(net)
    assert resp.status_code == 200
    assert resp.headers["content-type"] == HTML
    assert sum(len(c) for c in chunks) > 0


async def test_responde_3xx_com_location(net: FakeNet) -> None:
    interpreta(f'responde 301 com Location "https://{HOST}/" para o host "{HOST}"', IP, net)
    resp, _ = await get(net)
    assert resp.status_code == 301
    assert resp.headers["location"] == f"https://{HOST}/"


async def test_responde_3xx_com_location_e_set_cookie(net: FakeNet) -> None:
    interpreta(
        f'responde 302 com Location "/b" e Set-Cookie "sessao=abc" para o host "{HOST}"',
        IP,
        net,
    )
    resp, _ = await get(net)
    assert resp.status_code == 302
    assert resp.headers["location"] == "/b"
    assert resp.headers["set-cookie"] == "sessao=abc"


async def test_redireciona_cadeia_termina_em_200(net: FakeNet) -> None:
    interpreta(
        f'redireciona "/a" para "/b", "/b" para "/c", "/c" para "/d" e "/d" para "/e" '
        f'no host "{HOST}"',
        IP,
        net,
    )
    locais = []
    for caminho in ("/a", "/b", "/c", "/d"):
        resp, _ = await get(net, caminho)
        assert resp.status_code == 302
        locais.append(resp.headers["location"])
    assert locais == ["/b", "/c", "/d", "/e"]
    resp_final, _ = await get(net, "/e")
    assert resp_final.status_code == 200


async def test_content_length_declarado_com_corpo_pequeno(net: FakeNet) -> None:
    interpreta(f'responde 200 com HTML e Content-Length 3000 para o host "{HOST}"', IP, net)
    resp, chunks = await get(net)
    assert resp.headers["content-length"] == "3000"
    assert sum(len(c) for c in chunks) < 3000


async def test_blocos_sem_content_length_somam_o_tamanho(net: FakeNet) -> None:
    interpreta(
        f'transmite HTML sem Content-Length em blocos até 200000 bytes para o host "{HOST}"',
        IP,
        net,
    )
    resp, chunks = await get(net)
    assert "content-length" not in resp.headers
    assert [len(c) for c in chunks] == [65536, 65536, 65536, 3392]


async def test_gzip_descomprime_para_o_tamanho_pedido(net: FakeNet) -> None:
    interpreta(
        f"responde 200 com HTML gzip de 20 bytes que descomprime para 2000 bytes "
        f'para o host "{HOST}"',
        IP,
        net,
    )
    resp, chunks = await get(net)
    assert resp.headers["content-encoding"] == "gzip"
    assert gzip.decompress(b"".join(chunks)) == b"a" * 2000


async def test_corpo_de_tamanho_exato_sem_codificacao(net: FakeNet) -> None:
    interpreta(f'responde 200 com HTML de 1234 bytes para o host "{HOST}"', IP, net)
    resp, chunks = await get(net)
    assert "content-encoding" not in resp.headers
    assert sum(len(c) for c in chunks) == 1234


async def test_entrega_lenta_avanca_o_relogio(net: FakeNet, clock: FrozenClock) -> None:
    interpreta(
        f'entrega o corpo aos poucos e só terminaria em 3 segundos para o host "{HOST}"',
        IP,
        net,
    )
    inicio = clock.monotonic()
    _, chunks = await get(net)
    assert len(chunks) == 3
    assert clock.monotonic() - inicio == pytest.approx(3.0)


async def test_content_type_declarado(net: FakeNet) -> None:
    interpreta(f'responde 200 com Content-Type "text/plain" para o host "{HOST}"', IP, net)
    resp, _ = await get(net)
    assert resp.headers["content-type"] == "text/plain"


async def test_sem_content_type(net: FakeNet) -> None:
    interpreta(f'responde 200 sem Content-Type para o host "{HOST}"', IP, net)
    resp, _ = await get(net)
    assert "content-type" not in resp.headers


async def test_status_simples(net: FakeNet) -> None:
    interpreta(f'responde 503 para o host "{HOST}"', IP, net)
    resp, _ = await get(net)
    assert resp.status_code == 503


async def test_429_com_retry_after(net: FakeNet) -> None:
    interpreta(f'responde 429 com Retry-After "120" para o host "{HOST}"', IP, net)
    resp, _ = await get(net)
    assert resp.status_code == 429
    assert resp.headers["retry-after"] == "120"


async def test_html_contendo_texto(net: FakeNet) -> None:
    interpreta(
        f'responde 200 com HTML contendo "SENTINELA-CORPO rh@{HOST}" para o host "{HOST}"',
        IP,
        net,
    )
    _, chunks = await get(net)
    assert b"SENTINELA-CORPO rh@empresa.example" in b"".join(chunks)


async def test_caminho_opcional_limita_a_rota(net: FakeNet) -> None:
    interpreta(f'responde 200 com HTML para o host "{HOST}" no caminho "/b"', IP, net)
    resp, _ = await get(net, "/b")
    assert resp.status_code == 200
    with pytest.raises(httpx.ConnectError):
        await get(net, "/x")


async def test_forma_desconhecida_levanta(net: FakeNet) -> None:
    with pytest.raises(NotImplementedError, match="T4-02: faz algo novo"):
        interpreta("faz algo novo", IP, net)
