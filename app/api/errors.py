"""Problemas HTTP (RFC 9457) e conversão de exceção em Problem (spec 08, §5.2, §6 R2, §10)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Final

from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DBAPIError, InterfaceError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.schemas import ApiModel
from app.core.errors import AppError, PermanentError


class ProblemFieldError(ApiModel):
    loc: list[str | int]
    code: str
    message: str


class Problem(ApiModel):
    type: str
    title: str
    status: int
    detail: str | None = None
    code: str
    request_id: str
    errors: list[ProblemFieldError] | None = None


# code -> (status, title): tabela da spec 08 §10, literal. Os IMPORT_* não entram aqui.
PROBLEMS: Final[dict[str, tuple[int, str]]] = {
    "API_UNAUTHORIZED": (401, "Chave de API ausente ou inválida"),
    "API_MALFORMED_REQUEST": (400, "Requisição malformada (JSON inválido)"),
    "API_IDEMPOTENCY_KEY_REQUIRED": (400, "Cabeçalho Idempotency-Key obrigatório"),
    "API_IDEMPOTENCY_KEY_INVALID": (400, "Cabeçalho Idempotency-Key inválido"),
    "API_NOT_FOUND": (404, "Recurso não encontrado"),
    "API_IMPORT_NOT_FOUND": (404, "Importação não encontrada"),
    "API_JOB_NOT_FOUND": (404, "Job não encontrado"),
    "API_METHOD_NOT_ALLOWED": (405, "Método não permitido"),
    "API_IDEMPOTENCY_KEY_CONFLICT": (409, "Chave de idempotência já usada com outro pedido"),
    "API_IMPORT_NOT_READY": (409, "Importação não aceita job"),
    "API_JOB_NOT_CANCELLABLE": (409, "Job já encerrado"),
    "API_PAYLOAD_TOO_LARGE": (413, "Corpo acima do limite"),
    "API_UNSUPPORTED_MEDIA_TYPE": (415, "Tipo de conteúdo não aceito"),
    "API_VALIDATION_ERROR": (422, "Dados inválidos"),
    "API_INTERNAL_ERROR": (500, "Erro interno"),
    "API_SERVICE_UNAVAILABLE": (503, "Serviço indisponível"),
    "API_ESTIMATE_UNAVAILABLE": (503, "Estimativa indisponível"),
}

# 4xx lançado pelo framework (ex.: corpo ilegível = 400) -> código já existente da tabela.
HTTP_STATUS_CODES: Final[dict[int, str]] = {
    400: "API_MALFORMED_REQUEST",
    404: "API_NOT_FOUND",
    405: "API_METHOD_NOT_ALLOWED",
    413: "API_PAYLOAD_TOO_LARGE",
    415: "API_UNSUPPORTED_MEDIA_TYPE",
    422: "API_VALIDATION_ERROR",
}

IMPORT_FILE_STATUS: Final = 422
IMPORT_FILE_TITLE: Final = "Arquivo CSV ilegível"
IMPORT_PREFIX: Final = "IMPORT_"
INVALID_VALUE_MESSAGE: Final = "Valor inválido"
MIN_ECHO_CHARS: Final = 3


class ApiError(PermanentError):
    status: int
    field_errors: tuple[ProblemFieldError, ...]

    def __init__(
        self,
        code: str,
        status: int,
        *,
        field_errors: Sequence[ProblemFieldError] = (),
    ) -> None:
        super().__init__(code, error_code=code)
        self.status = status
        self.field_errors = tuple(field_errors)


def api_error(code: str, *, field_errors: Sequence[ProblemFieldError] = ()) -> ApiError:
    if code not in PROBLEMS:
        raise ValueError(f"código de problema desconhecido: {code}")
    status, _ = PROBLEMS[code]
    return ApiError(code, status, field_errors=field_errors)


def import_file_error(code: str) -> ApiError:
    if not code.startswith(IMPORT_PREFIX):
        raise ValueError(f"código de arquivo sem prefixo IMPORT_: {code}")
    return ApiError(code, IMPORT_FILE_STATUS)


def field_error(loc: Sequence[str | int], code: str, message: str) -> ProblemFieldError:
    return ProblemFieldError(loc=list(loc), code=code, message=message)


def to_problem(exc: BaseException, request_id: str) -> Problem:
    """Converte exceção em Problem (R2). Nunca usa `str(exc)`: a mensagem não sai na resposta."""
    if isinstance(exc, ApiError):
        return _from_api_error(exc, request_id)
    if isinstance(exc, AppError) and exc.code.startswith(IMPORT_PREFIX):
        return _build(exc.code, IMPORT_FILE_STATUS, IMPORT_FILE_TITLE, request_id)
    if isinstance(exc, RequestValidationError):
        return _from_validation_error(exc, request_id)
    if isinstance(exc, StarletteHTTPException) and exc.status_code in HTTP_STATUS_CODES:
        return _known(HTTP_STATUS_CODES[exc.status_code], request_id)
    if _is_service_unavailable(exc):
        return _known("API_SERVICE_UNAVAILABLE", request_id)
    return _known("API_INTERNAL_ERROR", request_id)


def problem_response(problem: Problem) -> JSONResponse:
    return JSONResponse(
        status_code=problem.status,
        content=problem.model_dump(mode="json", exclude_none=True),
        media_type="application/problem+json",
    )


def _from_api_error(exc: ApiError, request_id: str) -> Problem:
    if exc.code.startswith(IMPORT_PREFIX):
        title = IMPORT_FILE_TITLE
    elif exc.code in PROBLEMS:
        title = PROBLEMS[exc.code][1]
    else:
        return _known("API_INTERNAL_ERROR", request_id)
    errors = list(exc.field_errors) or None
    return _build(exc.code, exc.status, title, request_id, errors)


def _from_validation_error(exc: RequestValidationError, request_id: str) -> Problem:
    erros = exc.errors()
    if any(erro.get("type") == "json_invalid" for erro in erros):
        return _known("API_MALFORMED_REQUEST", request_id)
    itens = [_field_item(erro) for erro in erros]
    return _build(
        "API_VALIDATION_ERROR",
        PROBLEMS["API_VALIDATION_ERROR"][0],
        PROBLEMS["API_VALIDATION_ERROR"][1],
        request_id,
        itens or None,
    )


def _field_item(erro: Mapping[str, object]) -> ProblemFieldError:
    """Copia só `loc` e `type`; a mensagem do Pydantic sai, a menos que ecoe o valor recebido."""
    raw_loc = erro.get("loc")
    partes = raw_loc if isinstance(raw_loc, (tuple, list)) else ()
    loc: list[str | int] = [p if isinstance(p, str | int) else str(p) for p in partes]
    if erro.get("type") == "extra_forbidden":
        loc = loc[:-1]  # o último item é a chave enviada pelo cliente: não ecoar
    msg = str(erro.get("msg", ""))
    message = INVALID_VALUE_MESSAGE if _echoes_input(msg, erro.get("input")) else msg
    return ProblemFieldError(loc=loc, code=str(erro.get("type", "value_error")), message=message)


def _echoes_input(msg: str, value: object) -> bool:
    return any(len(folha) >= MIN_ECHO_CHARS and folha in msg for folha in _leaves(value))


def _leaves(value: object) -> list[str]:
    if value is None:
        return []
    if isinstance(value, Mapping):
        return [folha for item in value.values() for folha in _leaves(item)]
    if isinstance(value, (list, tuple)):
        return [folha for item in value for folha in _leaves(item)]
    return [str(value)]


def _is_service_unavailable(exc: BaseException) -> bool:
    """Falha de conexão com o banco ou de rede (D3). Outro erro de banco é 500."""
    if isinstance(exc, (OSError, InterfaceError)):
        return True
    return isinstance(exc, DBAPIError) and exc.connection_invalidated


def _known(code: str, request_id: str) -> Problem:
    status, title = PROBLEMS[code]
    return _build(code, status, title, request_id)


def _build(
    code: str,
    status: int,
    title: str,
    request_id: str,
    errors: list[ProblemFieldError] | None = None,
) -> Problem:
    return Problem(
        type=f"urn:leadbr:error:{code}",
        title=title,
        status=status,
        code=code,
        request_id=request_id,
        errors=errors,
    )
