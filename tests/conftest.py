"""Ganchos e fixtures globais do pytest (spec 00, §9.1)."""

from __future__ import annotations

import asyncio
import contextlib
import ipaddress
import logging
import os
import socket
import uuid
from collections.abc import Awaitable, Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TypeVar

import pytest
from alembic import command
from alembic.config import Config
from pytest_socket import SocketBlockedError
from sqlalchemy import Connection, text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import (
    AsyncConnection,
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

from app.core.clock import FrozenClock
from app.core.logging import JsonFormatter, RedactingFilter
from app.core.settings import Settings
from app.core.tariffs import Tariffs, load_tariffs
from app.domain.deps import Deps
from app.domain.enums import ImportKind, Step
from app.domain.ports import StepHandler
from app.providers.fakes import (
    FakeBudgetGate,
    FakeCompanyMatcher,
    FakeContactClassifier,
    FakeDnsResolver,
    FakeEmailVerifier,
    FakePageFetcher,
    FakeRateLimits,
    FakeReviewApplier,
    FakeSearchProvider,
    FakeSuppressionChecker,
)
from app.repositories import companies as companies_repo
from app.repositories import imports as imports_repo
from app.repositories.models import Base, CompanyRow
from app.repositories.types import CompanyUpsert
from app.wiring import build_handlers
from tests.fixtures.cnpj import CnpjFactory

T = TypeVar("T")
TEST_NOW = datetime(2026, 12, 21, 12, 0, 0, tzinfo=UTC)
TEST_DATABASE_URL = os.environ.get(  # o .env NÃO é lido nos testes
    "TEST_DATABASE_URL", "postgresql+asyncpg://app:localdev@localhost:54321/leads_test"
)
DB_DIRS = {"acceptance", "integration"}
ALLOWED_DB_HOSTS = {"localhost", "127.0.0.1", "::1", "postgres_test"}
ALEMBIC_INI = Path(__file__).parent.parent / "alembic.ini"


def validate_test_database_url(url_text: str) -> None:
    """Recusa URL que possa apontar para banco que não seja o de teste (sem citar a senha)."""
    try:
        url = make_url(url_text)
    except Exception:  # a exceção do SQLAlchemy poderia ecoar a URL inteira
        raise pytest.UsageError("TEST_DATABASE_URL não é uma URL de banco válida") from None
    problems: list[str] = []
    if url.host not in ALLOWED_DB_HOSTS:
        problems.append(f"host {url.host!r} fora de {sorted(ALLOWED_DB_HOSTS)}")
    if not (url.database or "").endswith("_test"):
        problems.append(f"nome do banco {url.database!r} não termina em '_test'")
    if {"host", "hostaddr"} & set(url.query):
        problems.append("a query não pode ter 'host=' nem 'hostaddr='")
    if problems:
        raise pytest.UsageError("TEST_DATABASE_URL recusada: " + "; ".join(problems))


def pytest_configure(config: pytest.Config) -> None:
    validate_test_database_url(TEST_DATABASE_URL)
    for i in range(1, 100):
        config.addinivalue_line("markers", f"R{i}: regra R{i} da spec")


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    host = make_url(TEST_DATABASE_URL).host or "localhost"
    for item in items:
        if (
            item.get_closest_marker("enable_socket") is not None
            or "socket_enabled" in getattr(item, "fixturenames", ())
            or item.get_closest_marker("allow_hosts") is not None
        ):
            raise pytest.UsageError(
                f"{item.nodeid}: não pode reabrir a rede (enable_socket, socket_enabled ou "
                "allow_hosts); só o conftest libera o host do banco"
            )
        uses_db = "db_engine" in getattr(item, "fixturenames", ())
        in_repo = item.path.is_relative_to(config.rootpath)
        parts = item.path.relative_to(config.rootpath).parts if in_repo else ()
        if uses_db or DB_DIRS.intersection(parts):
            item.add_marker(pytest.mark.db)
            item.add_marker(pytest.mark.allow_hosts([host]))


@pytest.fixture(scope="session")
def _runner() -> Iterator[asyncio.Runner]:
    with asyncio.Runner() as runner:
        yield runner


@pytest.fixture(scope="session")
def run(_runner: asyncio.Runner) -> Callable[[Awaitable[T]], T]:
    """Executa um aguardável no laço único dos testes síncronos (steps BDD e testes [db])."""

    async def _await(aw: Awaitable[T]) -> T:
        return await aw

    def _run(aw: Awaitable[T]) -> T:
        return _runner.run(_await(aw))

    return _run


def _alembic(connection: Connection, action: str, revision: str) -> None:
    cfg = Config(str(ALEMBIC_INI))
    cfg.attributes["connection"] = connection
    getattr(command, action)(cfg, revision)


@pytest.fixture(scope="session")
def db_engine(run: Callable[..., Any]) -> Iterator[AsyncEngine]:
    engine = create_async_engine(TEST_DATABASE_URL, poolclass=NullPool)

    async def _reset_schema() -> None:
        async with engine.begin() as conn:
            await conn.execute(text("DROP SCHEMA public CASCADE"))
            await conn.execute(text("CREATE SCHEMA public"))
            await conn.run_sync(_alembic, "upgrade", "head")

    run(_reset_schema())
    yield engine
    run(engine.dispose())


@pytest.fixture
def db_connection(db_engine: AsyncEngine, run: Callable[..., Any]) -> Iterator[AsyncConnection]:
    conn = run(db_engine.connect())
    run(conn.begin())
    yield conn
    if conn.in_transaction():  # `committed_session_factory` pode já ter desfeito
        run(conn.rollback())
    run(conn.close())


@pytest.fixture
def session_factory(db_connection: AsyncConnection) -> async_sessionmaker[AsyncSession]:
    """Fábrica cujas sessões vivem dentro da transação do teste: commit vira SAVEPOINT."""
    return async_sessionmaker(
        bind=db_connection, join_transaction_mode="create_savepoint", expire_on_commit=False
    )


@pytest.fixture
def db_session(
    session_factory: async_sessionmaker[AsyncSession], run: Callable[..., Any]
) -> Iterator[AsyncSession]:
    session = session_factory()
    yield session
    run(session.close())


@pytest.fixture
def committed_session_factory(
    db_engine: AsyncEngine, db_connection: AsyncConnection, run: Callable[..., Any]
) -> Iterator[async_sessionmaker[AsyncSession]]:
    """Sessões em conexões reais (commit de verdade); só para testes de concorrência.

    Depende de `db_connection` para desfazer a transação dela antes do TRUNCATE (que, do contrário,
    esperaria o bloqueio dela para sempre); `lock_timeout` faz falhar em vez de travar.
    """
    yield async_sessionmaker(bind=db_engine, expire_on_commit=False)
    if db_connection.in_transaction():
        run(db_connection.rollback())
    names = ", ".join(f'"{t.name}"' for t in Base.metadata.sorted_tables)

    async def _truncate() -> None:
        async with db_engine.begin() as conn:
            await conn.execute(text("SET LOCAL lock_timeout = '10s'"))
            await conn.execute(text(f"TRUNCATE {names} RESTART IDENTITY CASCADE"))

    run(_truncate())


@pytest.fixture
def migrations_engine(run: Callable[..., Any]) -> Iterator[AsyncEngine]:
    """Engine em `<banco de teste>_migrations`; `public` zerado antes e depois."""
    url = make_url(TEST_DATABASE_URL)
    engine = create_async_engine(url.set(database=f"{url.database}_migrations"), poolclass=NullPool)

    async def _reset() -> None:
        async with engine.begin() as conn:
            await conn.execute(text("DROP SCHEMA public CASCADE"))
            await conn.execute(text("CREATE SCHEMA public"))

    try:
        run(_reset())
    except Exception as exc:
        if "does not exist" in str(exc):
            pytest.fail(
                f"o banco {url.database}_migrations não existe: crie-o "
                f'(CREATE DATABASE "{url.database}_migrations") antes de rodar estes testes',
                pytrace=False,
            )
        raise
    yield engine
    run(_reset())
    run(engine.dispose())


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
        max_company_concurrency=1,
    )


@dataclass
class Fakes:
    search: FakeSearchProvider
    matcher: FakeCompanyMatcher
    email_verifier: FakeEmailVerifier
    fetcher: FakePageFetcher
    dns: FakeDnsResolver
    classifier: FakeContactClassifier
    suppression: FakeSuppressionChecker
    budget: FakeBudgetGate
    rate_limits: FakeRateLimits
    review_applier: FakeReviewApplier


@pytest.fixture(scope="session")
def tariffs() -> Tariffs:
    return load_tariffs()


@pytest.fixture
def fakes(tariffs: Tariffs, clock: FrozenClock) -> Fakes:
    return Fakes(
        search=FakeSearchProvider(),
        matcher=FakeCompanyMatcher(),
        email_verifier=FakeEmailVerifier(),
        fetcher=FakePageFetcher(),
        dns=FakeDnsResolver(),
        classifier=FakeContactClassifier(),
        suppression=FakeSuppressionChecker(),
        budget=FakeBudgetGate(tariffs, clock),
        rate_limits=FakeRateLimits(),
        review_applier=FakeReviewApplier(),
    )


@pytest.fixture
def deps(
    settings: Settings,
    clock: FrozenClock,
    session_factory: async_sessionmaker[AsyncSession],
    tariffs: Tariffs,
    fakes: Fakes,
) -> Deps:
    return Deps(
        settings=settings,
        clock=clock,
        session_factory=session_factory,
        tariffs=tariffs,
        search=fakes.search,
        matcher=fakes.matcher,
        email_verifier=fakes.email_verifier,
        fetcher=fakes.fetcher,
        dns=fakes.dns,
        classifier=fakes.classifier,
        suppression=fakes.suppression,
        budget=fakes.budget,
        rate_limits=fakes.rate_limits,
        review_applier=fakes.review_applier,
    )


@pytest.fixture
def handlers(deps: Deps) -> dict[Step, StepHandler]:
    return build_handlers(deps)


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


@contextlib.contextmanager
def allowed_network_hosts(hosts: set[str]) -> Iterator[None]:
    """Guarda de rede dos testes com banco (R25): só loopback e `hosts`.

    O pytest-socket 0.8.1 com `allow_hosts` só protege `connect`; aqui se fecham também a
    resolução de nomes e os datagramas. O patch é próprio (atribuição direta, não `monkeypatch`),
    então `monkeypatch.undo()` de um teste não o desfaz; ao sair, restaura o que havia.
    """

    def check(host: object, what: str) -> None:
        if not _host_allowed(host, hosts):
            raise SocketBlockedError(f"A test tried to use {what} with a host not allowed.")

    def wrap_host(name: str) -> Callable[..., Any]:
        real = getattr(socket, name)

        def guarded(host: Any, *args: Any, **kwargs: Any) -> Any:
            check(host, f"socket.{name}")
            return real(host, *args, **kwargs)

        return guarded

    real_getnameinfo = socket.getnameinfo
    real_connect_ex, real_sendto, real_sendmsg = (
        socket.socket.connect_ex,
        socket.socket.sendto,
        socket.socket.sendmsg,
    )

    def getnameinfo(sockaddr: Any, flags: Any) -> Any:
        check(_address_host(sockaddr), "socket.getnameinfo")
        return real_getnameinfo(sockaddr, flags)

    def connect_ex(self: socket.socket, address: Any) -> Any:
        check(_address_host(address), "socket.connect_ex")
        return real_connect_ex(self, address)

    def sendto(self: socket.socket, data: Any, *args: Any) -> Any:
        check(_address_host(args[-1]) if args else None, "socket.sendto")
        return real_sendto(self, data, *args)

    def sendmsg(self: socket.socket, buffers: Any, *args: Any) -> Any:
        check(_address_host(args[2] if len(args) > 2 else None), "socket.sendmsg")
        return real_sendmsg(self, buffers, *args)

    functions = {
        "getaddrinfo": wrap_host("getaddrinfo"),
        "gethostbyname": wrap_host("gethostbyname"),
        "gethostbyname_ex": wrap_host("gethostbyname_ex"),
        "gethostbyaddr": wrap_host("gethostbyaddr"),
        "getnameinfo": getnameinfo,
    }
    methods = {"connect_ex": connect_ex, "sendto": sendto, "sendmsg": sendmsg}
    cls = socket.socket
    saved_functions = {name: getattr(socket, name) for name in functions}
    saved_methods = {name: getattr(cls, name) for name in methods}
    for name, fn in functions.items():
        setattr(socket, name, fn)
    for name, method in methods.items():
        setattr(cls, name, method)
    try:
        yield
    finally:
        for name, fn in saved_functions.items():
            setattr(socket, name, fn)
        for name, method in saved_methods.items():
            setattr(cls, name, method)


@pytest.fixture(autouse=True)
def _guard_name_resolution_and_datagrams(request: pytest.FixtureRequest) -> Iterator[None]:
    marker = request.node.get_closest_marker("allow_hosts")
    if marker is None:
        yield  # `--disable-socket` já cobre tudo
        return
    arg = marker.args[0] if marker.args else marker.kwargs.get("allowed_hosts", [])
    with allowed_network_hosts({arg} if isinstance(arg, str) else set(arg)):
        yield


@pytest.fixture
def make_company(
    db_session: AsyncSession, run: Callable[..., Any], cnpj_factory: CnpjFactory
) -> Callable[..., CompanyRow]:
    """`make_company(name="Exemplo Ltda", cnpj=None, **campos)`; uma importação por teste."""
    import_id: list[uuid.UUID] = []

    def _make(name: str = "Exemplo Ltda", cnpj: str | None = None, **campos: Any) -> CompanyRow:
        if not import_id:
            created_id, _ = run(
                imports_repo.create_import(
                    db_session,
                    kind=ImportKind.COMPANIES,
                    filename="make_company.csv",
                    sha256=uuid.uuid4().hex * 2,
                    now=TEST_NOW,
                )
            )
            import_id.append(created_id)
        data = CompanyUpsert(
            cnpj=cnpj or cnpj_factory.numeric(),
            import_id=import_id[0],
            **{"legal_name": name, **campos},
        )
        company_id, _ = run(companies_repo.upsert_company(db_session, data, now=TEST_NOW))
        row = run(companies_repo.get_company(db_session, company_id))
        assert row is not None
        return row

    return _make
