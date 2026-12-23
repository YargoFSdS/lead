"""Adaptador Brave (spec 03, R38 e R39), com respx e sem rede."""

from pathlib import Path
from typing import Any

import httpx
import pytest
import respx

from app.core.clock import FrozenClock
from app.core.errors import (
    AppError,
    ProviderAuthError,
    ProviderPermanentError,
    ProviderRateLimitedError,
    ProviderTemporaryError,
    ProviderTimeoutError,
)
from app.core.tariffs import Tariffs
from app.domain.models import SearchResult
from app.providers.fakes import FakeBudgetGate
from app.providers.search.brave import BraveSearchProvider, parse_brave_response
from app.services.domain_discovery.constants import BRAVE_TIMEOUT_SECONDS

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "t3" / "brave"
URL = "https://api.search.brave.com/res/v1/web/search"
MSG = r".*"
KEY = "chave-falsa-de-teste-123"


def _text(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def _ok(name: str = "brave_web_search_ok.json") -> httpx.Response:
    return httpx.Response(200, text=_text(name), headers={"content-type": "application/json"})


def _provider(client: httpx.AsyncClient) -> BraveSearchProvider:
    return BraveSearchProvider(KEY, client=client)


@pytest.fixture
async def client() -> Any:
    async with httpx.AsyncClient(trust_env=False) as c:
        yield c


async def test_name() -> None:
    assert BraveSearchProvider(KEY).name == "brave"


async def test_request_shape(client: httpx.AsyncClient) -> None:
    with respx.mock(assert_all_called=True) as router:
        route = router.get(URL).mock(return_value=_ok())
        await _provider(client).search("empresa exemplo", limit=7)
    req = route.calls.last.request
    assert req.method == "GET"
    assert req.headers["X-Subscription-Token"] == KEY
    assert req.headers["Accept"] == "application/json"
    assert str(req.url).split("?")[0] == URL
    assert dict(req.url.params) == {
        "q": "empresa exemplo",
        "count": "7",
        "country": "BR",
        "search_lang": "pt-br",
        "ui_lang": "pt-BR",
        "spellcheck": "false",
        "text_decorations": "false",
        "result_filter": "web",
        "extra_snippets": "false",
    }
    assert KEY not in str(req.url)


async def test_ok_fixture_in_order(client: httpx.AsyncClient) -> None:
    with respx.mock() as router:
        router.get(URL).mock(return_value=_ok())
        results = await _provider(client).search("x")
    assert [r.position for r in results] == [1, 2, 3, 4]
    assert [r.url for r in results] == [
        "https://cnpj-agregador.example/11222333000181",
        "https://www.empresa-exemplo.example/sobre?utm=1",
        "https://rede-social.example/empresaexemplo",
        "https://empresa-exemplo.example/contato",
    ]
    assert results[1].title == "TITULO-SENTINELA-DA-BUSCA"
    assert results[1].snippet == "DESCRICAO-SENTINELA-DA-BUSCA"


def test_missing_fields_fixture() -> None:
    import json

    results = parse_brave_response(json.loads(_text("brave_web_search_campos_faltando.json")))
    assert [r.url for r in results] == [
        "https://sem-descricao.example/",
        "https://completo.example/",
    ]
    assert results[0].snippet == ""
    assert [r.position for r in results] == [1, 2]


def test_empty_and_no_web() -> None:
    import json

    assert parse_brave_response(json.loads(_text("brave_web_search_vazio.json"))) == []
    assert parse_brave_response({"query": {}}) == []
    assert parse_brave_response({"web": {"results": []}}) == []


@pytest.mark.parametrize("payload", [[], "texto", None, {"web": []}, {"web": {"results": "x"}}])
def test_malformed_payload(payload: object) -> None:
    with pytest.raises(ProviderPermanentError) as exc:
        parse_brave_response(payload)
    assert exc.value.code == "SEARCH_BAD_RESPONSE"


def test_parse_ignores_non_dict_items_and_non_http() -> None:
    results = parse_brave_response(
        {
            "web": {
                "results": [
                    "x",
                    {"url": 3},
                    {"url": "javascript:x"},
                    {"url": "https://"},
                    {"url": "http://a.example/"},
                ]
            }
        }
    )
    assert results == [SearchResult(position=1, url="http://a.example/", title="", snippet="")]


@pytest.mark.parametrize(
    ("limit", "count"), [(50, "20"), (0, "1"), (-3, "1"), (20, "20"), (1, "1")]
)
async def test_limit_clamped(client: httpx.AsyncClient, limit: int, count: str) -> None:
    with respx.mock() as router:
        route = router.get(URL).mock(return_value=_ok())
        await _provider(client).search("x", limit=limit)
    assert route.calls.last.request.url.params["count"] == count


async def test_result_list_cut_to_limit(client: httpx.AsyncClient) -> None:
    with respx.mock() as router:
        router.get(URL).mock(return_value=_ok())
        results = await _provider(client).search("x", limit=2)
    assert len(results) == 2


@pytest.mark.parametrize("query", ["", "   ", "\n\t"])
async def test_empty_query(client: httpx.AsyncClient, query: str) -> None:
    with respx.mock(assert_all_called=False) as router:
        route = router.get(URL).mock(return_value=_ok())
        with pytest.raises(ValueError, match=MSG):
            await _provider(client).search(query)
    assert route.call_count == 0


async def test_long_query_truncated_on_word_boundary(client: httpx.AsyncClient) -> None:
    words = [f"palavra{i}" for i in range(200)]
    with respx.mock() as router:
        route = router.get(URL).mock(return_value=_ok())
        await _provider(client).search(" ".join(words))
    q = route.calls.last.request.url.params["q"]
    assert len(q) <= 600
    assert len(q.split()) <= 75
    assert set(q.split()) <= set(words)
    assert q.split()[-1] in words


async def test_long_query_by_characters(client: httpx.AsyncClient) -> None:
    words = ["a" * 30] * 40  # 1239 caracteres, 40 palavras
    with respx.mock() as router:
        route = router.get(URL).mock(return_value=_ok())
        await _provider(client).search(" ".join(words))
    q = route.calls.last.request.url.params["q"]
    assert len(q) <= 600
    assert all(w == "a" * 30 for w in q.split())


async def test_single_giant_word_cut_hard(client: httpx.AsyncClient) -> None:
    with respx.mock() as router:
        route = router.get(URL).mock(return_value=_ok())
        await _provider(client).search("b" * 700)
    assert len(route.calls.last.request.url.params["q"]) == 600


def _error(name: str, status: int, **headers: str) -> httpx.Response:
    return httpx.Response(status, text=_text(name), headers=headers)


ERROR_CASES: list[tuple[httpx.Response, type[AppError], str, bool]] = [
    (
        _error("brave_erro_429_rate_limited.json", 429),
        ProviderRateLimitedError,
        "SEARCH_RATE_LIMITED",
        True,
    ),
    (httpx.Response(429), ProviderRateLimitedError, "SEARCH_RATE_LIMITED", True),
    (
        _error("brave_erro_429_quota_limited.json", 429),
        ProviderPermanentError,
        "SEARCH_QUOTA_EXHAUSTED",
        False,
    ),
    (
        _error("brave_erro_422_token_invalido.json", 422),
        ProviderAuthError,
        "SEARCH_AUTH",
        False,
    ),
    (_error("brave_erro_404_sem_plano.json", 404), ProviderAuthError, "SEARCH_AUTH", False),
    (httpx.Response(500, text="boom"), ProviderTemporaryError, "SEARCH_UNAVAILABLE", True),
    (httpx.Response(503), ProviderTemporaryError, "SEARCH_UNAVAILABLE", True),
    (httpx.Response(400, text="{}"), ProviderPermanentError, "SEARCH_BAD_REQUEST", False),
    (httpx.Response(404, text="nada"), ProviderPermanentError, "SEARCH_BAD_REQUEST", False),
]


@pytest.mark.parametrize(("response", "cls", "code", "retryable"), ERROR_CASES)
async def test_http_error_mapping(
    client: httpx.AsyncClient,
    response: httpx.Response,
    cls: type[AppError],
    code: str,
    retryable: bool,
) -> None:
    with respx.mock() as router:
        router.get(URL).mock(return_value=response)
        with pytest.raises(cls) as exc:
            await _provider(client).search("x")
    assert type(exc.value) is cls
    assert exc.value.code == code
    assert exc.value.retryable is retryable
    assert KEY not in str(exc.value)
    assert KEY not in repr(exc.value)


@pytest.mark.parametrize(
    ("error_code", "status", "cls", "code"),
    [
        ("INTERNAL", 400, ProviderTemporaryError, "SEARCH_UNAVAILABLE"),
        ("USAGE_LIMIT_EXCEEDED", 402, ProviderPermanentError, "SEARCH_QUOTA_EXHAUSTED"),
        ("CREDIT_EXHAUSTED", 402, ProviderPermanentError, "SEARCH_QUOTA_EXHAUSTED"),
        ("RESOURCE_NOT_ALLOWED", 403, ProviderAuthError, "SEARCH_AUTH"),
        ("OPTION_NOT_IN_PLAN", 403, ProviderAuthError, "SEARCH_AUTH"),
        ("INVALID_URL", 400, ProviderPermanentError, "SEARCH_BAD_REQUEST"),
    ],
)
async def test_error_code_beats_status(
    client: httpx.AsyncClient, error_code: str, status: int, cls: type[AppError], code: str
) -> None:
    body = {"type": "ErrorResponse", "error": {"code": error_code, "status": status}}
    with respx.mock() as router:
        router.get(URL).mock(return_value=httpx.Response(status, json=body))
        with pytest.raises(cls) as exc:
            await _provider(client).search("x")
    assert type(exc.value) is cls
    assert exc.value.code == code


async def test_retry_after(client: httpx.AsyncClient) -> None:
    with respx.mock() as router:
        router.get(URL).mock(
            return_value=_error("brave_erro_429_rate_limited.json", 429, **{"Retry-After": "7"})
        )
        with pytest.raises(ProviderRateLimitedError) as exc:
            await _provider(client).search("x")
    assert exc.value.retry_after_seconds == 7


@pytest.mark.parametrize(
    ("raw", "expected"), [("inf", 3600), ("1e308", 3600), ("-1", 3600), ("nan", 3600)]
)
async def test_retry_after_tem_teto(client: httpx.AsyncClient, raw: str, expected: float) -> None:
    with respx.mock() as router:
        router.get(URL).mock(
            return_value=_error("brave_erro_429_rate_limited.json", 429, **{"Retry-After": raw})
        )
        with pytest.raises(ProviderRateLimitedError) as exc:
            await _provider(client).search("x")
    assert exc.value.retry_after_seconds == expected


async def test_json_muito_aninhado_vira_bad_response(client: httpx.AsyncClient) -> None:
    with respx.mock() as router:
        router.get(URL).mock(return_value=httpx.Response(200, content=b"[" * 200000))
        with pytest.raises(ProviderPermanentError) as exc:
            await _provider(client).search("x")
    assert exc.value.code == "SEARCH_BAD_RESPONSE"


async def test_retry_after_garbage_ignored(client: httpx.AsyncClient) -> None:
    with respx.mock() as router:
        router.get(URL).mock(
            return_value=_error(
                "brave_erro_429_rate_limited.json", 429, **{"Retry-After": "amanha"}
            )
        )
        with pytest.raises(ProviderRateLimitedError) as exc:
            await _provider(client).search("x")
    assert exc.value.retry_after_seconds is None


async def test_timeout_and_connection(client: httpx.AsyncClient) -> None:
    with respx.mock() as router:
        router.get(URL).mock(side_effect=httpx.ReadTimeout("t"))
        with pytest.raises(ProviderTimeoutError) as exc:
            await _provider(client).search("x")
    assert exc.value.code == "SEARCH_UNAVAILABLE"
    assert exc.value.retryable is True
    with respx.mock() as router:
        router.get(URL).mock(side_effect=httpx.ConnectError("c"))
        with pytest.raises(ProviderTemporaryError) as exc2:
            await _provider(client).search("x")
    assert type(exc2.value) is ProviderTemporaryError
    assert exc2.value.code == "SEARCH_UNAVAILABLE"


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(200, text="isto nao e json"),
        httpx.Response(200, json=[1, 2]),
        httpx.Response(200, json={"web": {"results": 5}}),
    ],
)
async def test_bad_200_body(client: httpx.AsyncClient, response: httpx.Response) -> None:
    with respx.mock() as router:
        router.get(URL).mock(return_value=response)
        with pytest.raises(ProviderPermanentError) as exc:
            await _provider(client).search("x")
    assert exc.value.code == "SEARCH_BAD_RESPONSE"


def test_invalid_text_fixture_is_not_json() -> None:
    import json

    with pytest.raises(ValueError, match=MSG):
        json.loads(_text("brave_resposta_invalida.txt"))


async def _charged(
    tariffs: Tariffs,
    clock: FrozenClock,
    client: httpx.AsyncClient,
    response: httpx.Response | Exception,
) -> tuple[Any, BaseException | None]:
    gate = FakeBudgetGate(tariffs, clock)
    error: BaseException | None = None
    with respx.mock() as router:
        if isinstance(response, Exception):
            router.get(URL).mock(side_effect=response)
        else:
            router.get(URL).mock(return_value=response)
        try:
            async with gate.charge(job_id=None, provider="brave", operation="search"):
                await _provider(client).search("x")
        except AppError as e:
            error = e
    return gate.charges[0], error


async def test_usage_200(tariffs: Tariffs, clock: FrozenClock, client: httpx.AsyncClient) -> None:
    charge, err = await _charged(tariffs, clock, client, _ok())
    assert err is None
    assert charge.actual_units == 1
    assert charge.metadata == {"http_status": 200}


async def test_usage_200_with_bad_body_still_one_unit(
    tariffs: Tariffs, clock: FrozenClock, client: httpx.AsyncClient
) -> None:
    charge, err = await _charged(tariffs, clock, client, httpx.Response(200, text="nope"))
    assert isinstance(err, ProviderPermanentError)
    assert charge.actual_units == 1
    assert charge.metadata == {"http_status": 200}


@pytest.mark.parametrize("status", [429, 500, 422, 404, 400])
async def test_usage_error_zero_units(
    tariffs: Tariffs, clock: FrozenClock, client: httpx.AsyncClient, status: int
) -> None:
    charge, err = await _charged(tariffs, clock, client, httpx.Response(status, text="{}"))
    assert isinstance(err, AppError)
    assert charge.actual_units == 0
    assert charge.metadata == {"http_status": status}


async def test_usage_no_response(
    tariffs: Tariffs, clock: FrozenClock, client: httpx.AsyncClient
) -> None:
    charge, err = await _charged(tariffs, clock, client, httpx.ReadTimeout("t"))
    assert isinstance(err, ProviderTimeoutError)
    assert charge.actual_units == 0
    assert charge.metadata == {}


async def test_usage_not_reported_for_empty_query(
    tariffs: Tariffs, clock: FrozenClock, client: httpx.AsyncClient
) -> None:
    gate = FakeBudgetGate(tariffs, clock)
    with pytest.raises(ValueError, match=MSG):
        async with gate.charge(job_id=None, provider="brave", operation="search") as charge:
            await _provider(client).search("  ")
    assert charge.reported is False


async def test_own_client_is_created_and_closed() -> None:
    with respx.mock() as router:
        route = router.get(URL).mock(return_value=_ok())
        results = await BraveSearchProvider(KEY).search("x")
    assert route.call_count == 1
    assert len(results) == 4


async def test_own_client_config(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}
    real = httpx.AsyncClient

    def spy(*args: Any, **kwargs: Any) -> httpx.AsyncClient:
        seen.update(kwargs)
        return real(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", spy)
    with respx.mock() as router:
        router.get(URL).mock(return_value=_ok())
        await BraveSearchProvider(KEY).search("x")
    assert seen["trust_env"] is False
    assert seen["timeout"] == BRAVE_TIMEOUT_SECONDS
    assert seen.get("follow_redirects") is not True


def test_repr_does_not_leak_key() -> None:
    assert KEY not in repr(BraveSearchProvider(KEY))
