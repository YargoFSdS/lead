"""Máscara de dados pessoais para log (spec 00, §5.1.4)."""

from __future__ import annotations

import json
import logging
import re
import sys
from datetime import UTC, datetime
from typing import Any

from app.core.errors import AppError
from app.core.normalize import CPF_EXTRA as _CPF_EXTRA
from app.core.normalize import CPF_SEP as _SEP

_EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
_CPF_FORMATTED = re.compile(r"(?<![0-9A-Za-z])\d{3}\.\d{3}\.\d{3}-\d{2}(?![0-9A-Za-z])")
_ELEVEN_DIGITS = re.compile(r"(?<![0-9])\d{11}(?![0-9])")
_PHONE_PATTERNS = (
    re.compile(
        r"(?<![0-9A-Za-z-])(?:\+?55[\s.-]?)?(?:\(\d{2}\)|\d{2})[\s.-]?9?\d{4}[\s.-]?\d{4}"
        r"(?![0-9A-Za-z-])"
    ),
    re.compile(r"(?<![0-9A-Za-z-])0?800[\s.-]?\d{3}[\s.-]?\d{4}(?![0-9A-Za-z-])"),
    re.compile(r"\+\d{10,15}(?![0-9A-Za-z])"),
)


# Padrões adicionais só para log (ADR-0006), aplicados depois dos normativos da spec.
_PHONE_EXTRA = (
    # sem DDD, com hífen: 98765-4321, 3456-7890
    re.compile(r"(?<![0-9A-Za-z./\u2013-])9?\d{4}[-\u2013]\d{4}(?![0-9A-Za-z./\u2013-])"),
    # 0 ou 0xx antes do DDD, 9 separado, separadores variados
    re.compile(
        rf"(?<![0-9A-Za-z./\u2013-])(?:\+?55{_SEP}{{0,2}})?(?:0(?:\d{{2}})?{_SEP}{{0,2}})?"
        rf"(?:\(\d{{2}}\)|\d{{2}}){_SEP}{{0,2}}9?{_SEP}{{0,2}}\d{{4}}{_SEP}{{0,2}}\d{{4}}"
        r"(?![0-9A-Za-z./\u2013-])"
    ),
)
_EMAIL_ENCODED = re.compile(r"[A-Za-z0-9._%+\-]+%40[A-Za-z0-9.\-]+\.[A-Za-z]{2,}", re.IGNORECASE)
# UUID canônico (8-4-4-4-12 hex) com bordas: não pode colar em letra, dígito ou
# caractere de e-mail. Os spans de UUID ficam intactos; o resto do texto é mascarado.
_UUID_SPAN = re.compile(
    r"(?<![0-9A-Za-z@%+_])"
    r"([0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12})"
    r"(?!\.?[0-9A-Za-z@%+_])"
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
    # índices pares: texto fora de UUID (mascarado); índices ímpares: UUID (intacto)
    pieces = _UUID_SPAN.split(text)
    return "".join(
        piece if index % 2 else _mask_contacts(piece) for index, piece in enumerate(pieces)
    )


def _mask_contacts(text: str) -> str:
    text = _EMAIL.sub(lambda m: _mask_email(m.group(0)), text)
    text = _CPF_FORMATTED.sub("***.***.***-**", text)
    text = _ELEVEN_DIGITS.sub("***********", text)
    for pattern in _PHONE_PATTERNS:
        text = pattern.sub(lambda m: _mask_digits(m.group(0)), text)
    text = _EMAIL_ENCODED.sub(
        lambda m: _mask_email(re.sub("%40", "@", m.group(0), flags=re.IGNORECASE)), text
    )
    text = _CPF_EXTRA.sub("***.***.***-**", text)
    for pattern in _PHONE_EXTRA:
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


def _safe_message(record: logging.LogRecord) -> str:
    try:
        return record.getMessage()
    except Exception:  # formatação inválida não pode derrubar quem loga
        return mask_text(str(record.msg))


class RedactingFilter(logging.Filter):
    """Mascara mensagem e campos extras do registro (R8)."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = mask_text(_safe_message(record))
        record.args = None
        for key in set(record.__dict__) - _STANDARD_ATTRS:
            value = record.__dict__[key]
            if key.lower() in _CONTACT_FIELDS and isinstance(value, (str, int)):
                record.__dict__[key] = mask(str(value))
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
            "event": _safe_message(record),
        }
        for key, value in record.__dict__.items():
            if key not in _STANDARD_ATTRS and key not in _FIXED_KEYS:
                data[key] = value
        if record.exc_info and record.exc_info[1] is not None:
            exc = record.exc_info[1]
            data["exc_type"] = type(exc).__name__
            if isinstance(exc, AppError):
                data["error_code"] = exc.code
        line = mask_text(json.dumps(data, ensure_ascii=False, default=str))
        try:
            json.loads(line)
        except ValueError:
            # a máscara atingiu um número solto e quebrou o JSON: grava só os campos fixos
            fixed = {k: data[k] for k in _FIXED_KEYS if k in data}
            line = mask_text(json.dumps({**fixed, "redacted": True}, ensure_ascii=False))
        return line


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
