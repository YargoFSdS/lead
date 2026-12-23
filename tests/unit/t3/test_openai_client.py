"""OpenAIStructuredClient com o SDK trocado por dublê, sem rede (spec 03 §6.9, R50)."""

from types import SimpleNamespace
from typing import Any, ClassVar

import httpx
import openai
import pytest
from pydantic import BaseModel, ValidationError

import app.providers.llm.openai_client as mod
from app.core.errors import (
    ProviderAuthError,
    ProviderPermanentError,
    ProviderRateLimitedError,
    ProviderTemporaryError,
    ProviderTimeoutError,
)
from app.providers.llm.openai_client import OpenAIStructuredClient
from app.services.domain_discovery.constants import LLM_TIMEOUT_SECONDS


class Out(BaseModel):
    x: int


class FakeResponses:
    def __init__(self, result: Any) -> None:
        self.result = result
        self.calls: list[dict[str, Any]] = []

    async def parse(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        if isinstance(self.result, BaseException):
            raise self.result
        return self.result


class FakeAsyncOpenAI:
    instances: ClassVar[list["FakeAsyncOpenAI"]] = []
    result: Any = None

    def __init__(self, **kwargs: Any) -> None:
        self.kwargs = kwargs
        self.responses = FakeResponses(FakeAsyncOpenAI.result)
        FakeAsyncOpenAI.instances.append(self)


@pytest.fixture
def fake_sdk(monkeypatch: pytest.MonkeyPatch) -> type[FakeAsyncOpenAI]:
    FakeAsyncOpenAI.instances = []
    FakeAsyncOpenAI.result = SimpleNamespace(
        output_parsed=Out(x=1), usage=SimpleNamespace(input_tokens=11, output_tokens=7)
    )
    monkeypatch.setattr(mod, "AsyncOpenAI", FakeAsyncOpenAI)
    return FakeAsyncOpenAI


async def _call(client: OpenAIStructuredClient) -> Any:
    return await client.complete_structured(
        system="sys", user="usr", schema=Out, model="m1", max_output_tokens=600
    )


def _resp(status: int, headers: dict[str, str] | None = None) -> httpx.Response:
    return httpx.Response(status, headers=headers, request=httpx.Request("POST", "https://x.test"))


async def test_chama_parse_com_parametros_da_spec(fake_sdk: type[FakeAsyncOpenAI]) -> None:
    client = OpenAIStructuredClient("sk-secret")
    out = await _call(client)
    inst = fake_sdk.instances[0]
    http_client = inst.kwargs.pop("http_client")
    assert inst.kwargs == {
        "api_key": "sk-secret",
        "base_url": "https://api.openai.com/v1",
        "timeout": LLM_TIMEOUT_SECONDS,
        "max_retries": 0,
    }
    assert http_client.trust_env is False
    assert inst.responses.calls == [
        {
            "model": "m1",
            "instructions": "sys",
            "input": "usr",
            "text_format": Out,
            "max_output_tokens": 600,
            "store": False,
        }
    ]
    assert "tools" not in inst.responses.calls[0]
    assert out.parsed == Out(x=1)
    assert out.refused is False
    assert (out.usage.input_tokens, out.usage.output_tokens) == (11, 7)
    assert out.model == "m1"
    assert client.provider == "openai"


async def test_output_parsed_none_vira_recusa(fake_sdk: type[FakeAsyncOpenAI]) -> None:
    fake_sdk.result = SimpleNamespace(output_parsed=None, usage=None)
    out = await _call(OpenAIStructuredClient("k"))
    assert out.parsed is None
    assert out.refused is True
    assert (out.usage.input_tokens, out.usage.output_tokens) == (0, 0)


async def test_json_invalido_vira_parsed_none_sem_recusa(
    fake_sdk: type[FakeAsyncOpenAI],
) -> None:
    try:
        Out.model_validate({"x": "abc"})
    except Exception as exc:
        fake_sdk.result = exc
    out = await _call(OpenAIStructuredClient("k"))
    assert out.parsed is None
    assert out.refused is False


@pytest.mark.parametrize(
    ("exc", "expected", "code"),
    [
        (
            openai.APITimeoutError(request=httpx.Request("POST", "https://x.test")),
            ProviderTimeoutError,
            "MATCHER_UNAVAILABLE",
        ),
        (
            openai.APIConnectionError(request=httpx.Request("POST", "https://x.test")),
            ProviderTemporaryError,
            "MATCHER_UNAVAILABLE",
        ),
        (
            openai.InternalServerError("e", response=_resp(503), body=None),
            ProviderTemporaryError,
            "MATCHER_UNAVAILABLE",
        ),
        (
            openai.AuthenticationError("e", response=_resp(401), body=None),
            ProviderAuthError,
            "MATCHER_AUTH",
        ),
        (
            openai.PermissionDeniedError("e", response=_resp(403), body=None),
            ProviderAuthError,
            "MATCHER_AUTH",
        ),
        (
            openai.BadRequestError("e", response=_resp(400), body=None),
            ProviderPermanentError,
            "MATCHER_BAD_REQUEST",
        ),
        (
            openai.NotFoundError("e", response=_resp(404), body=None),
            ProviderPermanentError,
            "MATCHER_BAD_REQUEST",
        ),
    ],
)
async def test_mapeia_excecoes_do_sdk(
    fake_sdk: type[FakeAsyncOpenAI], exc: Exception, expected: type[Exception], code: str
) -> None:
    fake_sdk.result = exc
    with pytest.raises(expected) as info:
        await _call(OpenAIStructuredClient("k"))
    assert info.value.code == code  # type: ignore[attr-defined]
    assert type(info.value) is expected
    assert "k" not in str(info.value)


async def test_429_com_retry_after(fake_sdk: type[FakeAsyncOpenAI]) -> None:
    fake_sdk.result = openai.RateLimitError(
        "e", response=_resp(429, {"retry-after": "12"}), body=None
    )
    with pytest.raises(ProviderRateLimitedError) as info:
        await _call(OpenAIStructuredClient("k"))
    assert info.value.code == "MATCHER_UNAVAILABLE"
    assert info.value.retry_after_seconds == 12.0


async def test_429_sem_retry_after_ou_invalido(fake_sdk: type[FakeAsyncOpenAI]) -> None:
    for headers in ({}, {"retry-after": "amanha"}):
        fake_sdk.result = openai.RateLimitError("e", response=_resp(429, headers), body=None)
        with pytest.raises(ProviderRateLimitedError) as info:
            await _call(OpenAIStructuredClient("k"))
        assert info.value.retry_after_seconds is None


def test_chave_nao_aparece_no_repr() -> None:
    client = OpenAIStructuredClient("sk-secret")
    assert "sk-secret" not in repr(client)
    assert "sk-secret" not in str(client._api_key)


async def test_200_malformado_vira_parsed_none_sem_recusa(
    fake_sdk: type[FakeAsyncOpenAI],
) -> None:
    try:
        Out.model_validate_json("{")
    except ValidationError as exc:
        fake_sdk.result = exc
    out = await _call(OpenAIStructuredClient("k"))
    assert (out.parsed, out.refused) == (None, False)


@pytest.mark.parametrize("exc", [TypeError("x"), AttributeError("y"), ValueError("z")])
async def test_bug_de_programacao_nao_e_engolido(
    fake_sdk: type[FakeAsyncOpenAI], exc: Exception
) -> None:
    fake_sdk.result = exc
    with pytest.raises(type(exc)):
        await _call(OpenAIStructuredClient("k"))


def test_ignora_env_de_base_url_e_proxy(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_BASE_URL", "https://evil.example/v1")
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.evil.example:3128")
    client = OpenAIStructuredClient("k")
    assert client._client.base_url.host == "api.openai.com"
    assert client._client._client._trust_env is False


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("inf", 3600.0), ("1e12", 3600.0), ("-5", 3600.0), ("nan", 3600.0), ("7", 7.0)],
)
async def test_retry_after_tem_teto(
    fake_sdk: type[FakeAsyncOpenAI], raw: str, expected: float
) -> None:
    fake_sdk.result = openai.RateLimitError(
        "e", response=_resp(429, {"retry-after": raw}), body=None
    )
    with pytest.raises(ProviderRateLimitedError) as info:
        await _call(OpenAIStructuredClient("k"))
    assert info.value.retry_after_seconds == expected
