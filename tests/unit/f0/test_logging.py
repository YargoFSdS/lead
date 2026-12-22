"""Máscara de dados pessoais (R8): `mask` e `mask_text`."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass

import pytest

from app.core.errors import AppError
from app.core.logging import (
    JsonFormatter,
    RedactingFilter,
    configure_logging,
    get_logger,
    mask,
    mask_text,
)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("contato@empresa.example", "c***@empresa.example"),
        ("+5521999998888", "+***********88"),
        ("(21) 99999-8888", "(**) *****-**88"),
        ("123.456.789-09", "***.***.***-**"),
        ("@empresa.example", "****@empresa.example"),
        ("sem dados", "sem dados"),
        ("  Contato@EMPRESA.example ", "C***@empresa.example"),
    ],
)
def test_mask(value: str, expected: str) -> None:
    assert mask(value) == expected


@pytest.mark.parametrize(
    "text",
    [
        "11222333000181",
        "11.222.333/0001-81",
        "12ABC34501DE35",
        "12.ABC.345/01DE-35",
        "3f2b8c1e-5521-4999-9888-551199998888",
        "2026-12-21T12:00:00+00:00",
        "2026-12-21T12:00:00.123456+00:00",
        "2026-12-21",
        "0.005000",
        "54321",
        "cnpj 11.222.333/0001-81 e 11222333000181 e 12.ABC.345/01DE-35 fim",
        "id 3f2b8c1e-5521-4999-9888-551199998888 ok",
        "custo 0.005000 usd, 54321 itens",
        "id 7f96314e-8e9b-4c0f-b0ca-c12345678901 ok",
        "7f96314e-8e9b-4c0f-b0ca-c12345678901",
        "job 7f96314e-8e9b-4c0f-b0ca-c12345678901.",
        "7f96314e-8e9b-4c0f-b0ca-123456789012",
        "id 7F96314E-8E9B-4C0F-B0CA-C12345678901 ok",
    ],
)
def test_mask_text_keeps(text: str) -> None:
    assert mask_text(text) == text


@pytest.mark.parametrize(
    ("text", "forbidden"),
    [
        ("tel 21 2222-3333 ok", "2222-3333"),
        ("tel +55 (21) 2222-3333 ok", "2222-3333"),
        ("tel 0800 123 4567 ok", "123 4567"),
        ("tel +5521999998888 ok", "999998888"),
        ("escreva para contato@empresa.example hoje", "contato@"),
        ("cpf 123.456.789-09 fim", "123.456.789-09"),
        ("cpf 12345678909 fim", "12345678909"),
        ("tel 98765-4321 ok", "98765-4321"),
        ("tel 3456-7890 ok", "3456-7890"),
        ("tel (11) 9 8765-4321 ok", "8765-4321"),
        ("tel 11 9 8765 4321 ok", "8765 4321"),
        ("tel 011 98765-4321 ok", "98765-4321"),
        ("tel 0 11 98765-4321 ok", "98765-4321"),
        ("tel 021 11 3456-7890 ok", "3456-7890"),
        ("tel 11.98765.4321 ok", "98765.4321"),
        ("tel 11/98765/4321 ok", "98765/4321"),
        ("tel 11\u201398765\u20134321 ok", "98765\u20134321"),
        ("cpf 123 456 789 09 fim", "123 456 789"),
        ("cpf 123/456/789/09 fim", "123/456/789"),
        ("cpf 123-456-789-09 fim", "123-456-789"),
        ("cpf 123\u2013456\u2013789\u201309 fim", "123\u2013456"),
        ("mail contato%40empresa.example fim", "contato%40"),
        ("cpf 12345678909 id 7f96314e-8e9b-4c0f-b0ca-c12345678901", "12345678909"),
        ("id 7f96314e-8e9b-4c0f-b0ca-c12345678901 tel 21 2222-3333", "2222-3333"),
        ("7f96314e-8e9b-4c0f-b0ca-c12345678901 11987654321", "11987654321"),
        ("7f96314e-8e9b-4c0f-b0ca-c12345678901-12345678909", "12345678909"),
        ("7f96314e-8e9b-4c0f-b0ca-c12345678901;cpf 123.456.789-09", "123.456.789-09"),
        (
            "7f96314e-8e9b-4c0f-b0ca-c12345678901@empresa.example",
            "7f96314e-8e9b-4c0f-b0ca-c12345678901",
        ),
    ],
)
def test_mask_text_masks(text: str, forbidden: str) -> None:
    out = mask_text(text)
    assert forbidden not in out
    assert out != text


def test_mask_text_preserves_uuid_next_to_cpf() -> None:
    out = mask_text("cpf 12345678909 id 7f96314e-8e9b-4c0f-b0ca-c12345678901")
    assert out == "cpf *********** id 7f96314e-8e9b-4c0f-b0ca-c12345678901"


def test_mask_text_email_in_sentence() -> None:
    out = mask_text("falha em contato@empresa.example agora")
    assert out == "falha em c***@empresa.example agora"


@dataclass
class _Dc:
    email: str


def _record(msg: str = "x", *args: object, exc: BaseException | None = None, **extra: object):
    rec = logging.LogRecord("t.log", logging.INFO, __file__, 1, msg, args or None, None)
    if exc is not None:
        rec.exc_info = (type(exc), exc, exc.__traceback__)
    for k, v in extra.items():
        setattr(rec, k, v)
    return rec


def _emit(rec: logging.LogRecord) -> dict[str, object]:
    assert RedactingFilter().filter(rec)
    line = JsonFormatter().format(rec)
    assert "\n" not in line
    return json.loads(line)  # type: ignore[no-any-return]


def test_json_formatter_fixed_keys_and_extra() -> None:
    data = _emit(_record("olá %s", "mundo", job_id="abc"))
    assert data["event"] == "olá mundo"
    assert data["level"] == "INFO"
    assert data["logger"] == "t.log"
    assert str(data["ts"]).endswith("+00:00")
    assert data["job_id"] == "abc"


def test_exc_info_value_error_has_no_message_nor_traceback() -> None:
    try:
        raise ValueError("contato@empresa.example")
    except ValueError as exc:
        rec = _record("falhou", exc=exc)
    rec.exc_text = "Traceback ... contato@empresa.example"
    line = JsonFormatter().format(rec)
    assert json.loads(line)["exc_type"] == "ValueError"
    assert "contato@empresa.example" not in line
    assert "Traceback" not in line


def test_exc_info_app_error_has_error_code() -> None:
    data = _emit(_record("falhou", exc=AppError("x", error_code="BOOM")))
    assert data["exc_type"] == "AppError"
    assert data["error_code"] == "BOOM"


def test_filter_masks_named_extra_fields() -> None:
    data = _emit(_record(email="contato@empresa.example", telefone="(21) 99999-8888"))
    assert data["email"] == "c***@empresa.example"
    assert data["telefone"] == "(**) *****-**88"


def test_filter_masks_nested_extra() -> None:
    data = _emit(_record(info={"a": ["contato@empresa.example", ("x@y.example",)]}))
    assert "contato@empresa.example" not in json.dumps(data)
    assert "x@y.example" not in json.dumps(data)


def test_filter_masks_message_args() -> None:
    data = _emit(_record("x %s", "contato@empresa.example"))
    assert data["event"] == "x c***@empresa.example"


def test_configure_logging_idempotent_and_quiets_http() -> None:
    root = logging.getLogger()
    saved = (root.handlers[:], root.level)
    try:
        configure_logging("DEBUG")
        configure_logging("INFO")
        assert len(root.handlers) == 1
        assert logging.getLogger("httpx").level == logging.WARNING
        assert logging.getLogger("httpcore").level == logging.WARNING
        assert get_logger("a.b").name == "a.b"
    finally:
        root.handlers[:] = saved[0]
        root.setLevel(saved[1])


@pytest.mark.parametrize(
    "extra",
    [
        {"info": {"contato@empresa.example": 1}},
        {"info": {"contato@empresa.example"}},
        {"info": b"contato@empresa.example"},
        {"info": _Dc("contato@empresa.example")},
        {"info": ValueError("contato@empresa.example")},
        {"info": ["a", {"k": ValueError("contato@empresa.example")}]},
        {"Email": "contato@empresa.example"},
        {"phone": 5511987654321},
        {"PHONE": 5511987654321},
        {"Telefone": "+5521999998888"},
    ],
)
def test_filter_and_formatter_redact_non_str_carriers(extra: dict[str, object]) -> None:
    rec = _record(**extra)
    assert RedactingFilter().filter(rec)
    line = JsonFormatter().format(rec)
    json.loads(line)
    for secret in ("contato@", "5511987654321", "999998888"):
        assert secret not in line


def test_formatter_masks_final_line_even_without_filter() -> None:
    line = JsonFormatter().format(_record(info={"contato@empresa.example": {"x"}}))
    assert "contato@" not in line
    json.loads(line)


def test_contact_int_in_contact_field_becomes_masked_string() -> None:
    data = _emit(_record(phone=5511987654321))
    assert data["phone"] == "***********21"


def test_formatter_keeps_json_valid_when_number_would_be_masked() -> None:
    line = JsonFormatter().format(_record(count=12345678909))
    assert isinstance(json.loads(line), dict)
    assert "12345678909" not in line


def test_message_format_error_does_not_raise() -> None:
    rec = _record("x %d", "a@b.example")
    assert RedactingFilter().filter(rec)
    line = JsonFormatter().format(rec)
    assert "a@b.example" not in line
    json.loads(line)


def test_message_format_error_through_logger() -> None:
    lg = logging.getLogger("t.fmt_error")
    handler = logging.Handler()
    handler.addFilter(RedactingFilter())
    seen: list[str] = []
    handler.emit = lambda r: seen.append(JsonFormatter().format(r))  # type: ignore[method-assign]
    lg.addHandler(handler)
    lg.propagate = False
    lg.setLevel(logging.INFO)
    try:
        lg.info("x %d", "a@b.example")
    finally:
        lg.removeHandler(handler)
    assert len(seen) == 1
    assert "a@b.example" not in seen[0]


def test_configure_logging_redacts_end_to_end(capsys: pytest.CaptureFixture[str]) -> None:
    root = logging.getLogger()
    saved = (root.handlers[:], root.level)
    try:
        configure_logging("INFO")
        get_logger("t.e2e").info("x contato@empresa.example", extra={"telefone": "+5521999998888"})
        out = capsys.readouterr().out
    finally:
        for handler in root.handlers[:]:
            root.removeHandler(handler)
        root.handlers[:] = saved[0]
        root.setLevel(saved[1])
    lines = out.strip().splitlines()
    assert len(lines) == 1
    data = json.loads(lines[0])
    assert data["event"] == "x c***@empresa.example"
    assert "contato@" not in out
    assert "999998888" not in out
