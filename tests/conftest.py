"""Ganchos globais do pytest (spec 00, §9.1). As demais fixtures chegam nas tarefas seguintes."""

from __future__ import annotations

import ipaddress
import logging
import os
import socket
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import pytest
from pytest_socket import SocketBlockedError
from sqlalchemy.engine import make_url

from app.core.clock import FrozenClock
from app.core.logging import JsonFormatter, RedactingFilter
from app.core.settings import Settings
from tests.fixtures.cnpj import CnpjFactory

TEST_NOW = datetime(2026, 12, 21, 12, 0, 0, tzinfo=UTC)
TEST_DATABASE_URL = os.environ.get(  # o .env NÃO é lido nos testes
    "TEST_DATABASE_URL", "postgresql+asyncpg://app:localdev@localhost:54321/leads_test"
)
DB_DIRS = {"acceptance", "integration"}


def pytest_configure(config: pytest.Config) -> None:
    for i in range(1, 100):
        config.addinivalue_line("markers", f"R{i}: regra R{i} da spec")


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    host = make_url(TEST_DATABASE_URL).host or "localhost"
    for item in items:
        uses_db = "db_engine" in getattr(item, "fixturenames", ())
        if uses_db or DB_DIRS.intersection(item.path.relative_to(config.rootpath).parts):
            item.add_marker(pytest.mark.db)
            item.add_marker(pytest.mark.allow_hosts([host]))


@pytest.fixture
def cnpj_factory() -> CnpjFactory:
    return CnpjFactory(20261221)


class _ListHandler(logging.Handler):
    def __init__(self, lines: list[str]) -> None:
        super().__init__(logging.DEBUG)
        self.lines = lines
        # o pytest-bdd loga em DEBUG o texto dos steps, que citaria o valor sob teste
        self.addFilter(lambda r: not r.name.startswith("pytest_bdd"))
        self.addFilter(RedactingFilter())
        self.setFormatter(JsonFormatter())

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(self.format(record))


@pytest.fixture
def log_lines() -> Iterator[list[str]]:
    lines: list[str] = []
    root = logging.getLogger()
    handler = _ListHandler(lines)
    old_level = root.level
    root.addHandler(handler)
    root.setLevel(logging.DEBUG)
    try:
        yield lines
    finally:
        root.removeHandler(handler)
        root.setLevel(old_level)


@pytest.fixture
def clock() -> FrozenClock:
    return FrozenClock(TEST_NOW)


@pytest.fixture
def settings() -> Settings:
    return Settings(
        _env_file=None,
        app_env="test",
        database_url=TEST_DATABASE_URL,
        api_key="test-api-key",
        suppression_pepper="test-pepper",
        crawler_user_agent="LeadIntelligenceBR-Test/0.1",
    )


def _host_allowed(host: object, allowed: set[str]) -> bool:
    """Aceita loopback, caminhos de AF_UNIX e os hosts liberados pela marca."""
    if host is None or host == "" or isinstance(host, int):
        return True
    text = host.decode() if isinstance(host, bytes) else str(host)
    if text in allowed or text == "localhost":
        return True
    try:
        return ipaddress.ip_address(text.split("%")[0]).is_loopback
    except ValueError:
        return False


def _address_host(address: object) -> object:
    """Host de um endereço de socket; endereços AF_UNIX (str/bytes) não são de rede."""
    if isinstance(address, tuple) and address:
        return address[0]
    return None


@pytest.fixture(autouse=True)
def _guard_name_resolution_and_datagrams(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> None:
    """pytest-socket 0.8.1 com `allow_hosts` só protege `connect`: fecha o resto (R25)."""
    marker = request.node.get_closest_marker("allow_hosts")
    if marker is None:
        return  # `--disable-socket` já cobre tudo
    arg = marker.args[0] if marker.args else marker.kwargs.get("allowed_hosts", [])
    allowed = {arg} if isinstance(arg, str) else set(arg)

    def check(host: object, what: str) -> None:
        if not _host_allowed(host, allowed):
            raise SocketBlockedError(f"A test tried to use {what} with a host not allowed.")

    real_getaddrinfo, real_gethostbyname = socket.getaddrinfo, socket.gethostbyname
    real_connect_ex, real_sendto, real_sendmsg = (
        socket.socket.connect_ex,
        socket.socket.sendto,
        socket.socket.sendmsg,
    )

    def getaddrinfo(host: Any, *args: Any, **kwargs: Any) -> Any:
        check(host, "socket.getaddrinfo")
        return real_getaddrinfo(host, *args, **kwargs)

    def gethostbyname(host: Any) -> Any:
        check(host, "socket.gethostbyname")
        return real_gethostbyname(host)

    def connect_ex(self: socket.socket, address: Any) -> Any:
        check(_address_host(address), "socket.connect_ex")
        return real_connect_ex(self, address)

    def sendto(self: socket.socket, data: Any, *args: Any) -> Any:
        check(_address_host(args[-1]) if args else None, "socket.sendto")
        return real_sendto(self, data, *args)

    def sendmsg(self: socket.socket, buffers: Any, *args: Any) -> Any:
        address = args[2] if len(args) > 2 else None
        check(_address_host(address), "socket.sendmsg")
        return real_sendmsg(self, buffers, *args)

    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
    monkeypatch.setattr(socket, "gethostbyname", gethostbyname)
    monkeypatch.setattr(socket.socket, "connect_ex", connect_ex)
    monkeypatch.setattr(socket.socket, "sendto", sendto)
    monkeypatch.setattr(socket.socket, "sendmsg", sendmsg)
