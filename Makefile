.PHONY: install lint type test test-unit test-bdd cov eval db-test-up up migrate

install:
	uv sync

lint:
	uv run ruff check .
	uv run ruff format --check .

type:
	uv run mypy

db-test-up:
	docker compose --profile test up -d --wait postgres_test

test: db-test-up
	uv run pytest tests/unit tests/acceptance

test-unit:
	uv run pytest tests/unit

test-bdd: db-test-up
	uv run pytest tests/acceptance

cov: db-test-up
	uv run pytest tests/unit tests/acceptance --cov --cov-report=term-missing --cov-fail-under=85

eval:
	uv run python -m app.cli eval-domains --golden tests/golden/domains.csv

up:
	docker compose up -d --build

migrate:
	docker compose exec api alembic upgrade head
