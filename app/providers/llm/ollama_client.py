"""Cliente do modelo local Ollama de saída estruturada (spec 03, R54a).

Mesmo contrato do `OpenAIStructuredClient`, com destino fixo na rede interna `llm` do Compose e
com `chat.completions.parse`, porque a API de respostas do Ollama não aceita saída estruturada.
"""

from openai import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    AsyncOpenAI,
    AuthenticationError,
    ContentFilterFinishReasonError,
    DefaultAsyncHttpxClient,
    InternalServerError,
    LengthFinishReasonError,
    PermissionDeniedError,
    RateLimitError,
)
from pydantic import BaseModel, ValidationError

from app.core.errors import (
    ProviderAuthError,
    ProviderPermanentError,
    ProviderRateLimitedError,
    ProviderTemporaryError,
    ProviderTimeoutError,
)
from app.providers.llm.base import LlmCompletion, LlmUsage
from app.providers.llm.openai_client import _retry_after
from app.services.domain_discovery.constants import LOCAL_LLM_TIMEOUT_SECONDS

_UNAVAILABLE = "MATCHER_UNAVAILABLE"
_BASE_URL = "http://ollama:11434/v1"
# O servidor local não confere a chave; a constante só satisfaz o SDK.
_CHAVE_LOCAL = "ollama"


class OllamaStructuredClient:
    provider: str = "ollama"

    def __init__(self) -> None:
        # Destino fixo e sem variáveis de ambiente (OPENAI_BASE_URL, HTTPS_PROXY).
        self._client = AsyncOpenAI(
            api_key=_CHAVE_LOCAL,
            base_url=_BASE_URL,
            timeout=LOCAL_LLM_TIMEOUT_SECONDS,
            max_retries=0,
            http_client=DefaultAsyncHttpxClient(trust_env=False, timeout=LOCAL_LLM_TIMEOUT_SECONDS),
        )

    def __repr__(self) -> str:
        return "OllamaStructuredClient(provider='ollama')"

    async def complete_structured(
        self,
        *,
        system: str,
        user: str,
        schema: type[BaseModel],
        model: str,
        max_output_tokens: int,
    ) -> LlmCompletion:
        try:
            response = await self._client.chat.completions.parse(
                model=model,
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                response_format=schema,
                temperature=0,
                max_completion_tokens=max_output_tokens,
            )
        except (ValidationError, LengthFinishReasonError, ContentFilterFinishReasonError):
            return LlmCompletion(parsed=None, refused=False, usage=LlmUsage(0, 0), model=model)
        except APITimeoutError:
            raise ProviderTimeoutError("", error_code=_UNAVAILABLE) from None
        except APIConnectionError:
            raise ProviderTemporaryError("", error_code=_UNAVAILABLE) from None
        except RateLimitError as exc:
            raise ProviderRateLimitedError(
                "", error_code=_UNAVAILABLE, retry_after_seconds=_retry_after(exc)
            ) from None
        except InternalServerError:
            raise ProviderTemporaryError("", error_code=_UNAVAILABLE) from None
        except (AuthenticationError, PermissionDeniedError):
            raise ProviderAuthError("", error_code="MATCHER_AUTH") from None
        except APIStatusError as exc:
            if exc.status_code >= 500:
                raise ProviderTemporaryError("", error_code=_UNAVAILABLE) from None
            raise ProviderPermanentError("", error_code="MATCHER_BAD_REQUEST") from None
        usage = response.usage
        tokens = (
            LlmUsage(usage.prompt_tokens, usage.completion_tokens)
            if usage is not None
            else LlmUsage(0, 0)
        )
        parsed = response.choices[0].message.parsed
        return LlmCompletion(
            parsed=parsed if isinstance(parsed, BaseModel) else None,
            refused=parsed is None,
            usage=tokens,
            model=model,
        )
