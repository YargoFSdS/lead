"""ProblemRoute: o que é transversal numa rota (spec 08, §5.1, R1, R2, R11, §10).

Subclasse de `APIRoute` usada como `route_class` do roteador. Não registra middleware nem
tratador de exceção na aplicação. Ordem por requisição: request id, autenticação, limite de
corpo, handler, conversão de erro em `Problem`, cabeçalhos, log `api.request`.
"""

from __future__ import annotations

import logging
import re
import time
import uuid
from collections.abc import Callable, Coroutine
from typing import Any, Final

from fastapi import Request, Response
from fastapi.routing import APIRoute
from starlette.types import Message

from app.api.auth import check_api_key
from app.api.errors import ApiError, api_error, problem_response, to_problem
from app.domain import constants
from app.domain.deps import Deps

logger = logging.getLogger(__name__)

ROUTE_HEALTH: Final = "health"
ROUTE_IMPORTS: Final = "create_import"
ROUTE_FALLBACK: Final = "fallback"
PUBLIC_ROUTES: Final = frozenset({ROUTE_HEALTH, ROUTE_FALLBACK})
UPLOAD_ENVELOPE_SLACK: Final = 4096

_REQUEST_ID = re.compile(r"[A-Za-z0-9-]{8,64}")


def resolve_request_id(received: str | None) -> str:
    """Aceita o `X-Request-ID` recebido só se casar com `^[A-Za-z0-9-]{8,64}$` (R11)."""
    if received is not None and _REQUEST_ID.fullmatch(received):
        return received
    return str(uuid.uuid4())


def body_limit(route_name: str) -> int:
    """Limite de corpo da rota. Lê as constantes na hora (testes as trocam)."""
    if route_name == ROUTE_IMPORTS:
        return constants.MAX_UPLOAD_BYTES + UPLOAD_ENVELOPE_SLACK
    return constants.MAX_JSON_BODY_BYTES


def _declared_too_large(request: Request, limit: int) -> bool:
    raw = request.headers.get("content-length")
    if raw is None or not raw.isascii() or not raw.isdigit():
        return False
    return int(raw) > limit


def make_problem_route(deps: Deps) -> type[APIRoute]:
    """Devolve a classe `ProblemRoute` ligada a `deps` (chave de API vem de `deps.settings`)."""

    class ProblemRoute(APIRoute):
        def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
            original = super().get_route_handler()
            name = self.name
            template = self.path_format

            async def handler(request: Request) -> Response:
                started = time.perf_counter()
                request_id = resolve_request_id(request.headers.get("x-request-id"))
                request.state.request_id = request_id
                limit = body_limit(name)
                received = 0
                exceeded = False
                status = 500

                async def counting_receive() -> Message:
                    nonlocal received, exceeded
                    message = await request.receive()
                    if message["type"] == "http.request":
                        received += len(message.get("body", b""))
                        if received > limit:
                            exceeded = True
                            raise api_error("API_PAYLOAD_TOO_LARGE")
                    return message

                try:
                    if name not in PUBLIC_ROUTES:
                        _authenticate(request, deps)
                    if _declared_too_large(request, limit):
                        raise api_error("API_PAYLOAD_TOO_LARGE")
                    response = await original(Request(request.scope, counting_receive))
                except Exception as exc:
                    error = api_error("API_PAYLOAD_TOO_LARGE") if exceeded else exc
                    if isinstance(error, ApiError) and error.code == "API_UNAUTHORIZED":
                        logger.warning(
                            "api.auth_failed",
                            extra={
                                "request_id": request_id,
                                "method": request.method,
                                "route": template,
                            },
                        )
                    problem = to_problem(error, request_id)
                    if problem.status >= 500:
                        # JsonFormatter grava só exc_type e error_code; sem mensagem nem traceback.
                        logger.error(
                            "api.error",
                            exc_info=error,
                            extra={"request_id": request_id, "route": template},
                        )
                    response = problem_response(problem)
                status = response.status_code
                response.headers["X-Request-ID"] = request_id
                response.headers["Cache-Control"] = "no-store"
                response.headers["X-Content-Type-Options"] = "nosniff"
                logger.info(
                    "api.request",
                    extra={
                        "request_id": request_id,
                        "method": request.method,
                        "route": template,
                        "status": status,
                        "duration_ms": round((time.perf_counter() - started) * 1000, 3),
                        "bytes": received,
                    },
                )
                return response

            return handler

    return ProblemRoute


def _authenticate(request: Request, deps: Deps) -> None:
    check_api_key(request.headers.get("x-api-key"), deps.settings.api_key.get_secret_value())
