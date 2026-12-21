"""R25: rede e DNS bloqueados, inclusive nos testes com a marca allow_hosts."""

from __future__ import annotations

import socket

import pytest
from pytest_socket import SocketBlockedError, SocketConnectBlockedError

BLOQUEIO = (SocketBlockedError, SocketConnectBlockedError)


def test_unitario_bloqueia_dns() -> None:
    with pytest.raises(SocketBlockedError):
        socket.getaddrinfo("empresa.example", 80)


def test_unitario_bloqueia_conexao() -> None:
    with pytest.raises(BLOQUEIO), socket.socket() as s:
        s.connect(("203.0.113.10", 80))


@pytest.mark.allow_hosts(["localhost"])
def test_com_allow_hosts_bloqueia_getaddrinfo() -> None:
    with pytest.raises(SocketBlockedError):
        socket.getaddrinfo("empresa.example", 80)


@pytest.mark.allow_hosts(["localhost"])
def test_com_allow_hosts_bloqueia_gethostbyname() -> None:
    with pytest.raises(SocketBlockedError):
        socket.gethostbyname("empresa.example")


@pytest.mark.allow_hosts(["localhost"])
def test_com_allow_hosts_bloqueia_connect_ex_sendto_sendmsg() -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        with pytest.raises(BLOQUEIO):
            s.connect_ex(("203.0.113.10", 80))
        with pytest.raises(BLOQUEIO):
            s.sendto(b"x", ("203.0.113.10", 80))
        with pytest.raises(BLOQUEIO):
            s.sendmsg([b"x"], [], 0, ("203.0.113.10", 80))


@pytest.mark.allow_hosts(["localhost"])
def test_com_allow_hosts_libera_o_host_permitido() -> None:
    assert socket.getaddrinfo("localhost", 80)
    assert socket.getaddrinfo("127.0.0.1", 80)
