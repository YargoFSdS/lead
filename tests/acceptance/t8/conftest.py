"""Estado, fixtures, montagem da aplicação e steps compartilhados da T8 (spec 08, §7).

Só o que dois ou mais `.feature` usam fica aqui. Steps de um assunto só vão no `test_<assunto>.py`
(o step do módulo vence o do conftest). Steps são síncronos: o assíncrono passa por `run`.
"""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from pydantic import SecretStr
from pytest_bdd import given, parsers, then, when

from app.api.router import build_router_with
from app.api.services import ApiServices
from app.core.settings import Settings
from app.domain.deps import Deps
from app.services.compliance.checker import PostgresSuppressionChecker
from tests.acceptance.t8 import _http
from tests.acceptance.t8._http import CHAVE
from tests.acceptance.t8.fakes import FakeEstimator, FakeImporter, FakeScore


@dataclass
class T8State:
    """Estado mutável de um cenário da T8. Os campos sem uso no cenário ficam com o padrão."""

    api_key: str = CHAVE
    pepper: str | None = None  # None = o pepper do fixture `settings`
    default_budget: str | None = None  # None = o padrão de `Settings`
    session_factory: Any = None  # fixado pela fixture `t8`
    suppression: Any = None  # None = PostgresSuppressionChecker sobre a fábrica do cenário
    importer: FakeImporter = field(default_factory=FakeImporter)
    estimator: FakeEstimator = field(default_factory=FakeEstimator)
    scorer: FakeScore = field(default_factory=FakeScore)
    app: FastAPI | None = None  # montada na primeira chamada HTTP; zerada ao mudar a config
    response: httpx.Response | None = None
    responses: list[httpx.Response] = field(default_factory=list)
    error: BaseException | None = None  # exceção que escapou da aplicação
    csv_header: list[str] | None = None
    csv_rows: list[list[str]] = field(default_factory=list)
    raw: bytes | None = None
    names: dict[str, Any] = field(default_factory=dict)  # "Alfa" -> CompanyRow, "lote-A" -> id
    last_contact: Any = None
    last_evidence_id: Any = None
    review_link_id: Any = None
    decision_rows: Any = None
    report: Any = None
    snapshot: Any = None
    pages: Any = None
    log: list[str] = field(default_factory=list)  # linhas JSON capturadas desde o início


@pytest.fixture
def t8(request: pytest.FixtureRequest, log_lines: list[str]) -> T8State:
    """Estado do cenário. A captura de log (`log_lines`) começa aqui, antes de qualquer step."""
    if request.node.get_closest_marker("lento") and request.node.get_closest_marker("R6"):
        sf = request.getfixturevalue("committed_session_factory")  # precisa de commit real
    else:
        sf = request.getfixturevalue("session_factory")
    return T8State(session_factory=sf, log=log_lines)


def t8_settings(t8: T8State, settings: Settings) -> Settings:
    """`settings` do fixture com a chave, o pepper e o orçamento padrão do cenário."""
    update: dict[str, Any] = {"api_key": SecretStr(t8.api_key)}
    if t8.pepper is not None:
        update["suppression_pepper"] = SecretStr(t8.pepper)
    if t8.default_budget is not None:
        update["job_default_budget_usd"] = Decimal(t8.default_budget)
    return settings.model_copy(update=update)


def t8_pepper(t8: T8State, settings: Settings) -> bytes:
    """Pepper do cenário; toda factory que grava contato, verificação ou hash usa este."""
    return t8_settings(t8, settings).pepper


def t8_deps(t8: T8State, deps: Deps, settings: Settings) -> Deps:
    """`deps` do fixture com as configurações e a fábrica do cenário."""
    if t8.suppression is None:
        suppression = PostgresSuppressionChecker(t8.session_factory, pepper=t8_pepper(t8, settings))
    else:
        suppression = t8.suppression
    return dataclasses.replace(
        deps,
        settings=t8_settings(t8, settings),
        session_factory=t8.session_factory,
        suppression=suppression,
    )


def t8_app(t8: T8State, deps: Deps) -> FastAPI:
    """`FastAPI()` mínima com o roteador da T8 e os dublês de `ApiServices`."""
    services = ApiServices(
        import_companies=t8.importer.companies,
        import_review_decisions=t8.importer.review,
        estimate_job=t8.estimator,
        score_contact=t8.scorer,
    )
    app = FastAPI()
    app.include_router(build_router_with(deps, services), prefix="/api/v1")
    return app


def _app(t8: T8State, deps: Deps, settings: Settings) -> FastAPI:
    """Monta a aplicação sob demanda (primeira chamada HTTP) e a guarda em `t8.app`."""
    if t8.app is None:
        t8.app = t8_app(t8, t8_deps(t8, deps, settings))
    return t8.app


def _envia(
    t8: T8State,
    deps: Deps,
    settings: Settings,
    run: Callable[..., Any],
    metodo: str,
    rota: str,
    *,
    key: str | None = CHAVE,
    **kwargs: Any,
) -> None:
    """Chama a rota e guarda a resposta; exceção que escapou da aplicação vai para `t8.error`."""
    app = _app(t8, deps, settings)
    try:
        t8.response = _http.call(run, app, metodo, rota, key=key, **kwargs)
        t8.error = None
    except NotImplementedError:
        raise  # stub de outra tarefa: falha de verdade, não erro da aplicação
    except Exception as exc:
        t8.error = exc
        t8.response = None


def _resposta(t8: T8State) -> httpx.Response:
    assert t8.response is not None, (
        f"a aplicação não devolveu resposta (exceção {type(t8.error).__name__})"
    )
    return t8.response


def _texto_json(valor: Any) -> str:
    """Texto do valor JSON para comparar com o `Então`: string como está, o resto em JSON."""
    if isinstance(valor, str):
        return valor
    return json.dumps(valor)


# ---------- configuração ----------


@given(parsers.re(r'^a API configurada com a chave "(?P<chave>[^"]*)"$'))
def api_configurada(t8: T8State, chave: str) -> None:
    t8.api_key = chave
    t8.app = None


@given(parsers.re(r"^o banco de dados está inacessível$"))
def banco_inacessivel(t8: T8State) -> None:
    def _fora() -> None:
        raise ConnectionError("banco fora")

    t8.session_factory = _fora
    t8.app = None


# ---------- chamadas ----------


@when(parsers.re(r'^o cliente autenticado envia a "(?P<rota>[^"]*)" o corpo$'))
def envia_corpo(
    t8: T8State,
    deps: Deps,
    settings: Settings,
    run: Callable[..., Any],
    rota: str,
    docstring: str,
) -> None:
    _envia(
        t8,
        deps,
        settings,
        run,
        "POST",
        rota,
        content=docstring.encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )


# ---------- verificações ----------


@then(parsers.re(r"^a resposta tem status (?P<status>\d+)$"))
def status_da_resposta(t8: T8State, status: str) -> None:
    assert _resposta(t8).status_code == int(status)


@then(parsers.re(r'^o corpo é um problema com código "(?P<codigo>[^"]*)"$'))
def corpo_e_problema(t8: T8State, codigo: str) -> None:
    resposta = _resposta(t8)
    assert resposta.headers.get("content-type", "").startswith("application/problem+json")
    corpo = resposta.json()
    assert corpo["type"] == f"urn:leadbr:error:{codigo}"
    assert corpo["code"] == codigo


@then(parsers.re(r'^o cabeçalho "(?P<nome>[^"]*)" é "(?P<valor>[^"]*)"$'))
def cabecalho_e(t8: T8State, nome: str, valor: str) -> None:
    assert _resposta(t8).headers.get(nome) == valor


@then(parsers.re(r'^o texto "(?P<texto>[^"]*)" não aparece no corpo da resposta$'))
def texto_fora_do_corpo(t8: T8State, texto: str) -> None:
    assert texto not in _resposta(t8).text


@then(parsers.re(r'^o texto "(?P<texto>[^"]*)" não aparece no log$'))
def texto_fora_do_log(t8: T8State, texto: str) -> None:
    agulhas = {texto, json.dumps(texto)[1:-1]}  # cru e como o JSON do log o escreve
    for linha in t8.log:
        for agulha in agulhas:
            assert agulha not in linha, "um valor que não pode aparecer no log apareceu"


@then(parsers.re(r'^o corpo tem "(?P<campo>[^"]*)" igual a "(?P<valor>[^"]*)"$'))
def corpo_tem_campo(t8: T8State, campo: str, valor: str) -> None:
    corpo = _resposta(t8).json()
    assert _texto_json(corpo[campo]) == valor


@then(parsers.re(r'^o log registra o evento "(?P<evento>[^"]*)"$'))
def log_registra_evento(t8: T8State, evento: str) -> None:
    eventos: list[Any] = []
    for linha in t8.log:
        try:
            registro = json.loads(linha)
        except json.JSONDecodeError:
            continue  # linha que não é JSON não é evento
        eventos.append(registro.get("event"))
    assert evento in eventos


@then(parsers.re(r"^nenhum provedor foi chamado$"))
def nenhum_provedor_foi_chamado(fakes: Any) -> None:
    assert not fakes.search.calls
    assert not fakes.matcher.calls
    assert not fakes.email_verifier.calls
    assert not fakes.budget.charges
