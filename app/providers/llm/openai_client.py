"""Cliente OpenAI de saída estruturada (spec 03, §6.9, R50)."""

import math

from openai import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    AsyncOpenAI,
    AuthenticationError,
    DefaultAsyncHttpxClient,
    InternalServerError,
    PermissionDeniedError,
    RateLimitError,
)
from pydantic import BaseModel, SecretStr, ValidationError

from app.core.errors import (
    ProviderAuthError,
    ProviderPermanentError,
    ProviderRateLimitedError,
    ProviderTemporaryError,
    ProviderTimeoutError,
)
from app.providers.llm.base import LlmCompletion, LlmUsage
from app.services.domain_discovery.constants import (
    LLM_TIMEOUT_SECONDS,
    RETRY_AFTER_MAX_SECONDS,
)

_UNAVAILABLE = "MATCHER_UNAVAILABLE"
_BASE_URL = "https://api.openai.com/v1"


def _retry_after(exc: APIStatusError) -> float | None:
    raw = exc.response.headers.get("retry-after")
    if raw is None:
        return None
    try:
        value = float(raw)
    except ValueError:
        return None
    if not math.isfinite(value) or value < 0:
        return float(RETRY_AFTER_MAX_SECONDS)
    return min(value, float(RETRY_AFTER_MAX_SECONDS))


class OpenAIStructuredClient:
    provider: str = "openai"

    def __init__(self, api_key: str) -> None:
        self._api_key = SecretStr(api_key)
        # Destino fixo e sem variáveis de ambiente (OPENAI_BASE_URL, HTTPS_PROXY).
        self._client = AsyncOpenAI(
            api_key=api_key,
            base_url=_BASE_URL,
            timeout=LLM_TIMEOUT_SECONDS,
            max_retries=0,
            http_client=DefaultAsyncHttpxClient(trust_env=False, timeout=LLM_TIMEOUT_SECONDS),
        )

    def __repr__(self) -> str:
        return "OpenAIStructuredClient(provider='openai')"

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
            response = await self._client.responses.parse(
                model=model,
                instructions=system,
                input=user,
                text_format=schema,
                max_output_tokens=max_output_tokens,
                store=False,
            )
        except ValidationError:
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
            LlmUsage(usage.input_tokens, usage.output_tokens)
            if usage is not None
            else LlmUsage(0, 0)
        )
        parsed = response.output_parsed
        return LlmCompletion(
            parsed=parsed if isinstance(parsed, BaseModel) else None,
            refused=parsed is None,
            usage=tokens,
            model=model,
        )
