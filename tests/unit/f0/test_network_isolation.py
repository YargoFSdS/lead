"""R25: rede e DNS bloqueados, inclusive nos testes com a marca allow_hosts."""

from __future__ import annotations

import contextlib
import os
import socket
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from pytest_socket import (
    SocketBlockedError,
    SocketConnectBlockedError,
    disable_socket,
    enable_socket,
    socket_allow_hosts,
)

from tests.conftest import allowed_network_hosts

REPO = Path(__file__).resolve().parents[3]
BLOQUEIO = (SocketBlockedError, SocketConnectBlockedError)


def test_unitario_bloqueia_dns() -> None:
    with pytest.raises(SocketBlockedError):
        socket.getaddrinfo("empresa.example", 80)


def test_unitario_bloqueia_conexao() -> None:
    with pytest.raises(BLOQUEIO), socket.socket() as s:
        s.connect(("203.0.113.10", 80))


@contextlib.contextmanager
def allowed_network_hosts_loopback() -> Iterator[None]:
    """Reproduz o modo dos testes com banco: pytest-socket com allow_hosts e a guarda do conftest.

    Só loopback é liberado; as marcas de rede ficam proibidas pelo conftest, por isso a
    configuração do pytest-socket é feita aqui, e desfeita no `finally`.
    """
    enable_socket()
    socket_allow_hosts(["localhost"], allow_unix_socket=True)
    try:
        with allowed_network_hosts({"localhost"}):
            yield
    finally:
        disable_socket(allow_unix_socket=True)


def test_com_allow_hosts_bloqueia_getaddrinfo() -> None:
    with allowed_network_hosts_loopback(), pytest.raises(SocketBlockedError):
        socket.getaddrinfo("empresa.example", 80)


def test_com_allow_hosts_bloqueia_gethostbyname() -> None:
    with allowed_network_hosts_loopback(), pytest.raises(SocketBlockedError):
        socket.gethostbyname("empresa.example")


def test_com_allow_hosts_bloqueia_gethostbyname_ex() -> None:
    with allowed_network_hosts_loopback(), pytest.raises(SocketBlockedError):
        socket.gethostbyname_ex("empresa.example")


def test_com_allow_hosts_bloqueia_gethostbyaddr() -> None:
    with allowed_network_hosts_loopback(), pytest.raises(SocketBlockedError):
        socket.gethostbyaddr("203.0.113.10")


def test_com_allow_hosts_bloqueia_getnameinfo() -> None:
    with allowed_network_hosts_loopback(), pytest.raises(SocketBlockedError):
        socket.getnameinfo(("203.0.113.10", 80), 0)


def test_com_allow_hosts_bloqueia_connect_ex_sendto_sendmsg() -> None:
    with allowed_network_hosts_loopback(), socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        with pytest.raises(BLOQUEIO):
            s.connect_ex(("203.0.113.10", 80))
        with pytest.raises(BLOQUEIO):
            s.sendto(b"x", ("203.0.113.10", 80))
        with pytest.raises(BLOQUEIO):
            s.sendmsg([b"x"], [], 0, ("203.0.113.10", 80))


def test_com_allow_hosts_libera_o_host_permitido() -> None:
    with allowed_network_hosts_loopback():
        assert socket.getaddrinfo("localhost", 80)
        assert socket.getaddrinfo("127.0.0.1", 80)
        assert socket.gethostbyname_ex("localhost")


def test_guarda_sobrevive_ao_monkeypatch_undo(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(socket, "getaddrinfo", socket.getaddrinfo)
    monkeypatch.undo()
    with allowed_network_hosts_loopback(), pytest.raises(SocketBlockedError):
        socket.getaddrinfo("empresa.example", 80)


def _collect(
    tmp_path: Path, source: str, env_url: str | None = None
) -> subprocess.CompletedProcess[str]:
    test_file = tmp_path / "test_x.py"
    test_file.write_text(source)
    env = {**os.environ}
    if env_url is not None:
        env["TEST_DATABASE_URL"] = env_url
    return subprocess.run(  # noqa: S603
        [sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "tests.conftest",
         "--rootdir", str(REPO), "-c", str(REPO / "pyproject.toml"), str(test_file)],
        cwd=REPO, env=env, capture_output=True, text=True, timeout=120, check=False,
    )  # fmt: skip


@pytest.mark.parametrize(
    "source",
    [
        "import pytest\n@pytest.mark.enable_socket\ndef test_a(): pass\n",
        "def test_a(socket_enabled): pass\n",
        "import pytest\n@pytest.mark.allow_hosts(['example.com'])\ndef test_a(): pass\n",
    ],
)
def test_coleta_falha_se_teste_reabre_a_rede(tmp_path: Path, source: str) -> None:
    result = _collect(tmp_path, source)
    assert result.returncode != 0
    assert "não pode reabrir a rede" in result.stdout + result.stderr


def test_coleta_ok_sem_marcas_de_rede(tmp_path: Path) -> None:
    result = _collect(tmp_path, "def test_a(): pass\n")
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize(
    "url",
    [
        "postgresql+asyncpg://app:segredo-xyz@db.exemplo.com:5432/leads_test",
        "postgresql+asyncpg://app:segredo-xyz@localhost:54321/leads",
        "postgresql+asyncpg://app:segredo-xyz@localhost:54321/leads_test?host=db.exemplo.com",
        "postgresql+asyncpg://app:segredo-xyz@/leads_test",
    ],
)
def test_url_de_banco_ruim_aborta_a_coleta_sem_vazar_a_senha(tmp_path: Path, url: str) -> None:
    result = _collect(tmp_path, "def test_a(): pass\n", env_url=url)
    out = result.stdout + result.stderr
    assert result.returncode != 0
    assert "TEST_DATABASE_URL recusada" in out
    assert "segredo-xyz" not in out
