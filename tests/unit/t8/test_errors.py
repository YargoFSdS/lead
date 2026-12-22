"""Problemas e conversão de exceção (spec 08, §5.2, §6 R2, §8 `test_errors.py`, §10). Sem banco."""

from __future__ import annotations

import json

import pytest
from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError
from sqlalchemy.exc import DBAPIError, InterfaceError, OperationalError

from app.api.errors import (
    Problem,
    api_error,
    field_error,
    import_file_error,
    problem_response,
    to_problem,
)
from app.core.errors import AppError, PermanentError, TariffNotFoundError
from app.services.ingestion.errors import ImportFileError

RID = "rid-12345678"

# Tabela da spec 08 §10, copiada literalmente: (code, HTTP, title).
TABELA_10 = [
    ("API_UNAUTHORIZED", 401, "Chave de API ausente ou inválida"),
    ("API_MALFORMED_REQUEST", 400, "Requisição malformada (JSON inválido)"),
    ("API_IDEMPOTENCY_KEY_REQUIRED", 400, "Cabeçalho Idempotency-Key obrigatório"),
    ("API_IDEMPOTENCY_KEY_INVALID", 400, "Cabeçalho Idempotency-Key inválido"),
    ("API_NOT_FOUND", 404, "Recurso não encontrado"),
    ("API_IMPORT_NOT_FOUND", 404, "Importação não encontrada"),
    ("API_JOB_NOT_FOUND", 404, "Job não encontrado"),
    ("API_METHOD_NOT_ALLOWED", 405, "Método não permitido"),
    ("API_IDEMPOTENCY_KEY_CONFLICT", 409, "Chave de idempotência já usada com outro pedido"),
    ("API_IMPORT_NOT_READY", 409, "Importação não aceita job"),
    ("API_JOB_NOT_CANCELLABLE", 409, "Job já encerrado"),
    ("API_PAYLOAD_TOO_LARGE", 413, "Corpo acima do limite"),
    ("API_UNSUPPORTED_MEDIA_TYPE", 415, "Tipo de conteúdo não aceito"),
    ("API_VALIDATION_ERROR", 422, "Dados inválidos"),
    ("API_INTERNAL_ERROR", 500, "Erro interno"),
    ("API_SERVICE_UNAVAILABLE", 503, "Serviço indisponível"),
    ("API_ESTIMATE_UNAVAILABLE", 503, "Estimativa indisponível"),
]


@pytest.mark.parametrize(("code", "status", "title"), TABELA_10)
def test_cada_codigo_da_tabela_gera_problem_com_tipo_titulo_e_status(
    code: str, status: int, title: str
) -> None:
    problem = to_problem(api_error(code), RID)

    assert problem.type == f"urn:leadbr:error:{code}"
    assert problem.title == title
    assert problem.status == status
    assert problem.code == code
    assert problem.request_id == RID
    assert problem.detail is None
    assert problem.errors is None


def test_defeito_de_arquivo_import_vira_422_com_titulo_fixo_e_sem_detalhe() -> None:
    problem = to_problem(import_file_error("IMPORT_MISSING_REQUIRED_COLUMN"), RID)

    assert problem.status == 422
    assert problem.title == "Arquivo CSV ilegível"
    assert problem.code == "IMPORT_MISSING_REQUIRED_COLUMN"
    assert problem.detail is None


def test_import_file_error_recusa_codigo_sem_prefixo_import() -> None:
    with pytest.raises(ValueError, match="sem prefixo IMPORT_"):
        import_file_error("OUTRO")


def test_app_error_import_da_t1_chega_como_422_com_o_mesmo_codigo() -> None:
    problem = to_problem(ImportFileError("IMPORT_ENCODING_INVALID"), RID)

    assert problem.status == 422
    assert problem.title == "Arquivo CSV ilegível"
    assert problem.code == "IMPORT_ENCODING_INVALID"


def test_erro_de_validacao_vira_422_sem_o_valor_recebido() -> None:
    email = "contato@empresa-alfa.example"
    exc = RequestValidationError(
        [
            {
                "type": "missing",
                "loc": ("body", "reason"),
                "msg": "Field required",
                "input": {"value": email},
            }
        ]
    )

    problem = to_problem(exc, RID)

    assert problem.status == 422
    assert problem.code == "API_VALIDATION_ERROR"
    assert problem.errors is not None
    assert [item.model_dump() for item in problem.errors] == [
        {"loc": ["body", "reason"], "code": "missing", "message": "Field required"}
    ]
    assert email not in problem_response(problem).body.decode()


def test_mensagem_que_ecoa_o_valor_e_trocada_por_texto_fixo() -> None:
    exc = RequestValidationError(
        [
            {
                "type": "value_error",
                "loc": ("body", "value"),
                "msg": "Value error, valor ruim-xyz-123 não aceito",
                "input": "ruim-xyz-123",
            }
        ]
    )

    problem = to_problem(exc, RID)

    assert problem.errors is not None
    assert problem.errors[0].message == "Valor inválido"
    assert "ruim-xyz-123" not in problem_response(problem).body.decode()


def test_json_invalido_vira_400_malformada_sem_errors() -> None:
    exc = RequestValidationError(
        [{"type": "json_invalid", "loc": ("body", 1), "msg": "JSON decode error", "input": {}}]
    )

    problem = to_problem(exc, RID)

    assert problem.status == 400
    assert problem.code == "API_MALFORMED_REQUEST"
    assert problem.errors is None


@pytest.mark.parametrize(
    "exc",
    [
        RuntimeError("senha=segredo-interno host=10.0.0.5"),
        ValueError("senha=segredo-interno host=10.0.0.5"),
        OperationalError("senha=segredo-interno host=10.0.0.5", {}, Exception("x")),
    ],
)
def test_excecao_generica_vira_500_sem_a_mensagem(exc: BaseException) -> None:
    problem = to_problem(exc, RID)
    corpo = problem_response(problem).body.decode()

    assert problem.status == 500
    assert problem.code == "API_INTERNAL_ERROR"
    assert "segredo-interno" not in corpo
    assert "10.0.0.5" not in corpo


@pytest.mark.parametrize(
    "exc",
    [
        PermanentError("x", error_code="CRAWL_QUALQUER"),
        TariffNotFoundError(),
        NotImplementedError("T8: x"),
        AppError("x"),
    ],
)
def test_app_error_sem_tratamento_especifico_vira_500(exc: BaseException) -> None:
    problem = to_problem(exc, RID)

    assert problem.status == 500
    assert problem.code == "API_INTERNAL_ERROR"


@pytest.mark.parametrize(
    "exc",
    [
        ConnectionError("x"),
        TimeoutError(),
        OSError("x"),
        InterfaceError("x", {}, Exception("x")),
        DBAPIError("x", {}, Exception("x"), connection_invalidated=True),
    ],
)
def test_falha_de_conexao_vira_503(exc: BaseException) -> None:
    problem = to_problem(exc, RID)

    assert problem.status == 503
    assert problem.code == "API_SERVICE_UNAVAILABLE"


def test_erro_de_banco_comum_vira_500() -> None:
    problem = to_problem(OperationalError("x", {}, Exception("x")), RID)

    assert problem.status == 500
    assert problem.code == "API_INTERNAL_ERROR"


def test_problem_rejeita_campo_extra() -> None:
    with pytest.raises(ValidationError):
        Problem(
            type="urn:leadbr:error:API_NOT_FOUND",
            title="Recurso não encontrado",
            status=404,
            code="API_NOT_FOUND",
            request_id=RID,
            extra=1,  # type: ignore[call-arg]
        )


def test_problem_response_usa_problem_json_e_omite_campos_nulos() -> None:
    resposta = problem_response(to_problem(api_error("API_NOT_FOUND"), RID))
    corpo = json.loads(resposta.body)

    assert resposta.status_code == 404
    assert resposta.headers["content-type"] == "application/problem+json"
    assert "detail" not in corpo
    assert "errors" not in corpo
    assert corpo["code"] == "API_NOT_FOUND"


def test_api_error_com_field_errors_aparece_em_errors() -> None:
    item = field_error(["body", "value"], "value_error", "Valor de contato inválido")

    problem = to_problem(api_error("API_VALIDATION_ERROR", field_errors=[item]), RID)

    assert problem.errors is not None
    assert problem.errors[0].loc == ["body", "value"]
    assert problem.errors[0].code == "value_error"
    assert problem.errors[0].message == "Valor de contato inválido"


def test_api_error_e_permanent_error_com_codigo_e_status() -> None:
    erro = api_error("API_UNAUTHORIZED")

    assert isinstance(erro, PermanentError)
    assert erro.code == "API_UNAUTHORIZED"
    assert erro.status == 401


@pytest.mark.parametrize(
    ("status", "code"),
    [
        (400, "API_MALFORMED_REQUEST"),
        (404, "API_NOT_FOUND"),
        (405, "API_METHOD_NOT_ALLOWED"),
        (413, "API_PAYLOAD_TOO_LARGE"),
        (415, "API_UNSUPPORTED_MEDIA_TYPE"),
        (422, "API_VALIDATION_ERROR"),
    ],
)
def test_http_exception_4xx_vira_codigo_existente(status: int, code: str) -> None:
    from starlette.exceptions import HTTPException as StarletteHTTPException

    problem = to_problem(StarletteHTTPException(status, detail="texto livre"), RID)

    assert problem.status == status
    assert problem.code == code
    assert "texto livre" not in problem_response(problem).body.decode()


def test_http_exception_desconhecida_vira_500() -> None:
    from starlette.exceptions import HTTPException as StarletteHTTPException

    assert to_problem(StarletteHTTPException(418), RID).code == "API_INTERNAL_ERROR"


def test_extra_forbidden_nao_ecoa_a_chave_do_cliente() -> None:
    chave = "joao.pessoa@x.example"
    exc = RequestValidationError(
        [
            {
                "type": "extra_forbidden",
                "loc": ("body", chave),
                "msg": "Extra inputs are not permitted",
                "input": "v",
            }
        ]
    )

    problem = to_problem(exc, RID)

    assert problem.errors is not None
    assert problem.errors[0].loc == ["body"]
    assert chave not in problem_response(problem).body.decode()
