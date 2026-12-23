"""OllamaStructuredClient com o SDK trocado por dublê, sem rede (spec 03, R54a)."""

from types import SimpleNamespace
from typing import Any, ClassVar

import httpx
import openai
import pytest
from pydantic import BaseModel, ValidationError

import app.providers.llm.ollama_client as mod
from app.core.errors import (
    ProviderPermanentError,
    ProviderTemporaryError,
    ProviderTimeoutError,
)
from app.providers.llm.ollama_client import OllamaStructuredClient
from app.services.domain_discovery.constants import LOCAL_LLM_TIMEOUT_SECONDS


class Out(BaseModel):
    x: int


class FakeCompletions:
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
        self.chat = SimpleNamespace(completions=FakeCompletions(FakeAsyncOpenAI.result))
        FakeAsyncOpenAI.instances.append(self)


@pytest.fixture
def fake_sdk(monkeypatch: pytest.MonkeyPatch) -> type[FakeAsyncOpenAI]:
    FakeAsyncOpenAI.instances = []
    FakeAsyncOpenAI.result = _resposta(Out(x=1), prompt=11, completion=7)
    monkeypatch.setattr(mod, "AsyncOpenAI", FakeAsyncOpenAI)
    return FakeAsyncOpenAI


def _resposta(parsed: Any, *, prompt: int | None, completion: int | None) -> Any:
    usage = (
        None
        if prompt is None
        else SimpleNamespace(prompt_tokens=prompt, completion_tokens=completion)
    )
    message = SimpleNamespace(parsed=parsed)
    return SimpleNamespace(choices=[SimpleNamespace(message=message)], usage=usage)


async def _call(client: OllamaStructuredClient) -> Any:
    return await client.complete_structured(
        system="sys", user="usr", schema=Out, model="qwen2.5:7b", max_output_tokens=600
    )


def _resp(status: int, headers: dict[str, str] | None = None) -> httpx.Response:
    return httpx.Response(status, headers=headers, request=httpx.Request("POST", "http://x.test"))


async def test_chama_parse_com_parametros_da_spec(fake_sdk: type[FakeAsyncOpenAI]) -> None:
    client = OllamaStructuredClient()
    out = await _call(client)
    inst = fake_sdk.instances[0]
    assert inst.chat.completions.calls == [
        {
            "model": "qwen2.5:7b",
            "messages": [
                {"role": "system", "content": "sys"},
                {"role": "user", "content": "usr"},
            ],
            "response_format": Out,
            "temperature": 0,
            "max_completion_tokens": 600,
        }
    ]
    assert "store" not in inst.chat.completions.calls[0]
    assert "instructions" not in inst.chat.completions.calls[0]
    assert out.parsed == Out(x=1)
    assert out.refused is False
    assert (out.usage.input_tokens, out.usage.output_tokens) == (11, 7)
    assert out.model == "qwen2.5:7b"
    assert client.provider == "ollama"


async def test_destino_chave_e_retry_do_sdk(fake_sdk: type[FakeAsyncOpenAI]) -> None:
    OllamaStructuredClient()
    http_client = fake_sdk.instances[0].kwargs.pop("http_client")
    assert fake_sdk.instances[0].kwargs == {
        "api_key": "ollama",
        "base_url": "http://ollama:11434/v1",
        "timeout": LOCAL_LLM_TIMEOUT_SECONDS,
        "max_retries": 0,
    }
    assert http_client.timeout.read == LOCAL_LLM_TIMEOUT_SECONDS
    assert http_client._trust_env is False


def test_destino_fixo_real_sem_rede() -> None:
    client = OllamaStructuredClient()
    assert client._client.max_retries == 0
    assert client._client.api_key == "ollama"
    assert str(client._client.base_url.join("chat/completions")) == (
        "http://ollama:11434/v1/chat/completions"
    )
    assert client._client._client._trust_env is False


def test_ignora_env_de_base_url_e_proxy(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_BASE_URL", "https://evil.example/v1")
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.evil.example:3128")
    client = OllamaStructuredClient()
    assert client._client.base_url.host == "ollama"
    assert client._client._client._trust_env is False


async def test_sucesso_sem_uso_vira_zero(fake_sdk: type[FakeAsyncOpenAI]) -> None:
    fake_sdk.result = _resposta(Out(x=1), prompt=None, completion=None)
    out = await _call(OllamaStructuredClient())
    assert out.parsed == Out(x=1)
    assert (out.usage.input_tokens, out.usage.output_tokens) == (0, 0)


async def test_parsed_none_vira_recusa(fake_sdk: type[FakeAsyncOpenAI]) -> None:
    fake_sdk.result = _resposta(None, prompt=None, completion=None)
    out = await _call(OllamaStructuredClient())
    assert out.parsed is None
    assert out.refused is True


async def test_json_fora_do_schema_vira_parsed_none_sem_recusa(
    fake_sdk: type[FakeAsyncOpenAI],
) -> None:
    try:
        Out.model_validate({"x": "abc"})
    except ValidationError as exc:
        fake_sdk.result = exc
    out = await _call(OllamaStructuredClient())
    assert (out.parsed, out.refused) == (None, False)


async def test_resposta_cortada_por_tamanho_vira_parsed_none(
    fake_sdk: type[FakeAsyncOpenAI],
) -> None:
    fake_sdk.result = openai.LengthFinishReasonError(
        completion=SimpleNamespace(usage=None)  # type: ignore[arg-type]
    )
    out = await _call(OllamaStructuredClient())
    assert (out.parsed, out.refused) == (None, False)
    assert (out.usage.input_tokens, out.usage.output_tokens) == (0, 0)


async def test_filtro_de_conteudo_vira_parsed_none(fake_sdk: type[FakeAsyncOpenAI]) -> None:
    fake_sdk.result = openai.ContentFilterFinishReasonError()
    out = await _call(OllamaStructuredClient())
    assert (out.parsed, out.refused) == (None, False)


@pytest.mark.parametrize(
    ("exc", "expected", "code"),
    [
        (
            openai.APITimeoutError(request=httpx.Request("POST", "http://x.test")),
            ProviderTimeoutError,
            "MATCHER_UNAVAILABLE",
        ),
        (
            openai.APIConnectionError(request=httpx.Request("POST", "http://x.test")),
            ProviderTemporaryError,
            "MATCHER_UNAVAILABLE",
        ),
        (
            openai.InternalServerError("e", response=_resp(500), body=None),
            ProviderTemporaryError,
            "MATCHER_UNAVAILABLE",
        ),
        (
            openai.InternalServerError("e", response=_resp(503), body=None),
            ProviderTemporaryError,
            "MATCHER_UNAVAILABLE",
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
        await _call(OllamaStructuredClient())
    assert info.value.code == code  # type: ignore[attr-defined]
    assert type(info.value) is expected


async def test_bug_de_programacao_nao_e_engolido(fake_sdk: type[FakeAsyncOpenAI]) -> None:
    fake_sdk.result = TypeError("x")
    with pytest.raises(TypeError):
        await _call(OllamaStructuredClient())


def test_repr_sem_segredo() -> None:
    assert "ollama" in repr(OllamaStructuredClient())
