"""Máscara de dados pessoais para log (spec 00, §5.1.4)."""

from __future__ import annotations

import json
import logging
import re
import sys
from datetime import UTC, datetime
from typing import Any

from app.core.errors import AppError

_EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
_CPF_FORMATTED = re.compile(r"(?<![0-9A-Za-z])\d{3}\.\d{3}\.\d{3}-\d{2}(?![0-9A-Za-z])")
_ELEVEN_DIGITS = re.compile(r"(?<![0-9A-Za-z])\d{11}(?![0-9A-Za-z])")
_PHONE_PATTERNS = (
    re.compile(
        r"(?<![0-9A-Za-z-])(?:\+?55[\s.-]?)?(?:\(\d{2}\)|\d{2})[\s.-]?9?\d{4}[\s.-]?\d{4}"
        r"(?![0-9A-Za-z-])"
    ),
    re.compile(r"(?<![0-9A-Za-z-])0?800[\s.-]?\d{3}[\s.-]?\d{4}(?![0-9A-Za-z-])"),
    re.compile(r"\+\d{10,15}(?![0-9A-Za-z])"),
)


def _mask_email(value: str) -> str:
    local, _, domain = value.rpartition("@")
    return (local[:1] or "*") + "***@" + domain.lower()


def _mask_digits(value: str) -> str:
    total = sum(ch.isdigit() for ch in value)
    seen = 0
    out: list[str] = []
    for ch in value:
        if ch.isdigit():
            seen += 1
            out.append(ch if seen > total - 2 else "*")
        else:
            out.append(ch)
    return "".join(out)


def mask(value: str) -> str:
    """Mascara um valor que se sabe ser contato (e-mail, telefone ou CPF)."""
    value = value.strip()
    if "@" in value:
        return _mask_email(value)
    if _CPF_FORMATTED.fullmatch(value):
        return "***.***.***-**"
    return _mask_digits(value)


def mask_text(text: str) -> str:
    """Mascara dados pessoais em texto livre; CNPJ, UUID e datas passam intactos."""
    text = _EMAIL.sub(lambda m: _mask_email(m.group(0)), text)
    text = _CPF_FORMATTED.sub("***.***.***-**", text)
    text = _ELEVEN_DIGITS.sub("***********", text)
    for pattern in _PHONE_PATTERNS:
        text = pattern.sub(lambda m: _mask_digits(m.group(0)), text)
    return text


_STANDARD_ATTRS = frozenset(
    logging.LogRecord("", 0, "", 0, "", None, None).__dict__.keys() | {"message", "asctime"}
)
_CONTACT_FIELDS = frozenset(
    {"email", "e_mail", "telefone", "phone", "cpf", "value", "normalized_value", "contact"}
)
_FIXED_KEYS = frozenset({"ts", "level", "logger", "event", "exc_type", "error_code"})


def _redact(value: Any) -> Any:
    if isinstance(value, str):
        return mask_text(value)
    if isinstance(value, dict):
        return {k: _redact(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_redact(v) for v in value]
    if isinstance(value, tuple):
        return tuple(_redact(v) for v in value)
    return value


class RedactingFilter(logging.Filter):
    """Mascara mensagem e campos extras do registro (R8)."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = mask_text(record.getMessage())
        record.args = None
        for key in set(record.__dict__) - _STANDARD_ATTRS:
            value = record.__dict__[key]
            if key in _CONTACT_FIELDS and isinstance(value, str):
                record.__dict__[key] = mask(value)
            else:
                record.__dict__[key] = _redact(value)
        return True


class JsonFormatter(logging.Formatter):
    """Uma linha de JSON por registro; sem traceback nem texto de exceção."""

    def format(self, record: logging.LogRecord) -> str:
        data: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "event": record.getMessage(),
        }
        for key, value in record.__dict__.items():
            if key not in _STANDARD_ATTRS and key not in _FIXED_KEYS:
                data[key] = value
        if record.exc_info and record.exc_info[1] is not None:
            exc = record.exc_info[1]
            data["exc_type"] = type(exc).__name__
            if isinstance(exc, AppError):
                data["error_code"] = exc.code
        return json.dumps(data, ensure_ascii=False, default=str)


def configure_logging(level: str = "INFO") -> None:
    root = logging.getLogger()
    for handler in root.handlers[:]:
        root.removeHandler(handler)
    handler = logging.StreamHandler(sys.stdout)
    handler.addFilter(RedactingFilter())
    handler.setFormatter(JsonFormatter())
    root.addHandler(handler)
    root.setLevel(level.upper())
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)
