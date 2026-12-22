"""Testes da rede falsa da T4 (sem socket: tudo em memória)."""

from __future__ import annotations

import asyncio

import httpx
import pytest

from app.core.clock import FrozenClock
from app.providers.fakes import FakeRateLimits
from tests.fixtures.t4.concorrencia import LockingRateLimits
from tests.fixtures.t4.rede import FakeNet, Reply, html, redirect, status

IP = "203.0.113.10"
HOST = "empresa.example"


def client(net: FakeNet) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=net.transport())


async def get(net: FakeNet, url: str, host: str = HOST) -> httpx.Response:
    async with client(net) as c:
        return await c.get(url, headers={"Host": host})


async def test_serve_registra_requisicao(net: FakeNet) -> None:
    net.serve(IP, HOST, html("<p>oi</p>"))
    resp = await get(net, f"http://{IP}/x")
    assert resp.status_code == 200
    assert resp.text == "<p>oi</p>"
    sent = net.sent[0]
    assert (sent.ip, sent.host, sent.path, sent.method, sent.scheme) == (
        IP,
        HOST,
        "/x",
        "GET",
        "http",
    )
    assert sent.body_bytes > 0
    assert sent.ended_at is not None
    assert sent.url == f"http://{IP}/x"
    assert sent.headers["host"] == HOST


async def test_rota_com_caminho_vence_sem_caminho(net: FakeNet) -> None:
    net.serve(IP, HOST, html("especifica"), path="/x")
    net.serve(IP, HOST, html("geral"))
    assert (await get(net, f"http://{IP}/x?q=1")).text == "especifica"
    assert (await get(net, f"http://{IP}/y")).text == "geral"


async def test_rota_igual_vale_a_ultima(net: FakeNet) -> None:
    net.serve(IP, HOST, html("a"))
    net.serve(IP, HOST, html("b"))
    assert (await get(net, f"http://{IP}/")).text == "b"


async def test_rota_com_esquema_vence_sem_esquema(net: FakeNet) -> None:
    net.serve(IP, HOST, html("qualquer"))
    net.serve(IP, HOST, html("https"), scheme="https")
    assert (await get(net, f"https://{IP}/")).text == "https"
    assert (await get(net, f"http://{IP}/")).text == "qualquer"


async def test_robots_padrao_404(net: FakeNet) -> None:
    resp = await get(net, f"http://{IP}/robots.txt")
    assert resp.status_code == 404
    assert resp.headers["content-type"].startswith("text/plain")
    assert net.pages() == []


async def test_robots_todo_host_e_host_especifico(net: FakeNet) -> None:
    net.robots(None, status(503))
    assert (await get(net, f"http://{IP}/robots.txt")).status_code == 503
    net.robots(HOST, html("x", content_type="text/plain"))
    assert (await get(net, f"http://{IP}/robots.txt?a=1")).text == "x"
    assert (await get(net, f"http://{IP}/robots.txt", host="outro.example")).status_code == 503


async def test_sem_rota_levanta_connect_error(net: FakeNet) -> None:
    net.serve(IP, HOST, html())
    with pytest.raises(httpx.ConnectError):
        await get(net, "http://203.0.113.99/")
    with pytest.raises(httpx.ConnectError):
        await get(net, f"http://{IP}/", host="outro.example")


async def test_chunks_avancam_o_relogio(net: FakeNet, clock: FrozenClock) -> None:
    net.serve(IP, HOST, Reply(chunks=[b"a" * 10] * 3, seconds_per_chunk=2))
    async with (
        client(net) as c,
        c.stream("GET", f"http://{IP}/", headers={"Host": HOST}) as resp,
    ):
        got = [b async for b in resp.aiter_raw(65_536)]
    assert b"".join(got) == b"a" * 30
    assert clock.monotonic() == 6
    assert net.sent[0].body_bytes == 30


async def test_seconds_before_e_fechar_sem_ler(net: FakeNet, clock: FrozenClock) -> None:
    net.serve(IP, HOST, Reply(chunks=[b"abc"], seconds_before=3))
    async with client(net) as c, c.stream("GET", f"http://{IP}/", headers={"Host": HOST}):
        pass
    assert clock.monotonic() == 3
    assert net.sent[0].body_started is False
    assert net.sent[0].ended_at is not None


async def test_server_addr_vira_network_stream(net: FakeNet) -> None:
    net.serve(IP, HOST, Reply(server_addr=("10.0.0.5", 80)))
    resp = await get(net, f"http://{IP}/")
    stream = resp.extensions["network_stream"]
    assert stream.get_extra_info("server_addr") == ("10.0.0.5", 80)


async def test_force_server_addr(net: FakeNet) -> None:
    net.serve(IP, HOST, html())
    net.force_server_addr("10.9.9.9")
    resp = await get(net, f"https://{IP}/")
    assert resp.extensions["network_stream"].get_extra_info("server_addr")[0] == "10.9.9.9"


async def test_redirect_e_status(net: FakeNet) -> None:
    net.serve(IP, HOST, redirect("https://x.example/", Set_Cookie="c=1"), path="/a")
    async with client(net) as c:
        resp = await c.get(f"http://{IP}/a", headers={"Host": HOST})
    assert resp.status_code == 302
    assert resp.headers["location"] == "https://x.example/"
    assert resp.headers["set-cookie"] == "c=1"
    assert status(429, **{"Retry-After": "5"}).headers == {"retry-after": "5"}


async def test_raises_apos_registrar(net: FakeNet) -> None:
    net.serve(IP, HOST, Reply(raises=httpx.ReadTimeout("t")))
    with pytest.raises(httpx.ReadTimeout):
        await get(net, f"http://{IP}/")
    assert len(net.sent) == 1


async def test_max_in_flight_por_host(net: FakeNet) -> None:
    net.serve(IP, HOST, Reply(chunks=[b"a", b"b"]))
    await asyncio.gather(get(net, f"http://{IP}/1"), get(net, f"http://{IP}/2"))
    assert net.max_in_flight[HOST] == 2


async def test_locking_rate_limits_exclui() -> None:
    async def work(rl: FakeRateLimits) -> None:
        async with rl.host("a"):
            await asyncio.sleep(0)
            await asyncio.sleep(0)

    locking = LockingRateLimits()
    await asyncio.gather(work(locking), work(locking))
    assert locking.max_concurrent[("host", "a")] == 1
    plain = FakeRateLimits()
    await asyncio.gather(work(plain), work(plain))
    assert plain.max_concurrent[("host", "a")] == 2
