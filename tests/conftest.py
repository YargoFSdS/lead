"""Ganchos globais do pytest (spec 00, §9.1). As demais fixtures chegam nas tarefas seguintes."""

from __future__ import annotations

import logging
import os
from collections.abc import Iterator

import pytest
from sqlalchemy.engine import make_url

from app.core.logging import JsonFormatter, RedactingFilter
from tests.fixtures.cnpj import CnpjFactory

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
        if uses_db or DB_DIRS.intersection(item.path.parts):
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
