"""E-mail: candidatos, normalização e lixo (spec 04 R21, R22; plano, desenho interno)."""

from __future__ import annotations

import re
from enum import StrEnum
from urllib.parse import unquote

from app.core.normalize import normalize_email

# R22: candidato em texto, aplicado ao texto sem remover caracteres invisíveis (R25).
# As bordas recusam letra ou dígito Unicode colado (\w) e as partes são possessivas (`{1,64}+`,
# `++`): sem backtracking, o domínio nunca é recortado para caber na borda
# (`vendas@acme.com.br_setor` não vira `vendas@acme.com`); nenhum recorte parcial vira endereço.
EMAIL_RE = re.compile(
    r"(?<![\w.%+-])[A-Za-z0-9._%+-]{1,64}+@[A-Za-z0-9-]++(?:\.[A-Za-z0-9-]++)++(?![\w-])",
    re.UNICODE,
)


class EmailVerdict(StrEnum):
    OK = "OK"
    JUNK = "JUNK"  # conta em junk_skipped
    TECHNICAL = "TECHNICAL"  # conta em technical_emails_skipped


MAX_EMAIL_LENGTH = 100

_FILE_EXTENSIONS = frozenset(
    {
        "png",
        "jpg",
        "jpeg",
        "gif",
        "webp",
        "svg",
        "bmp",
        "ico",
        "css",
        "js",
        "json",
        "map",
        "woff",
        "woff2",
        "ttf",
        "eot",
        "pdf",
        "html",
        "htm",
        "php",
        "asp",
    }
)

_EXAMPLE_DOMAINS = frozenset(
    {
        "exemplo.com",
        "exemplo.com.br",
        "example.com",
        "example.org",
        "example.net",
        "dominio.com",
        "dominio.com.br",
        "domain.com",
        "seudominio.com",
        "seudominio.com.br",
        "seusite.com.br",
    }
)

_TECHNICAL_LOCALS = frozenset(
    {
        "noreply",
        "no-reply",
        "no_reply",
        "naoresponda",
        "nao-responda",
        "nao_responda",
        "donotreply",
        "do-not-reply",
        "mailer-daemon",
        "postmaster",
        "hostmaster",
        "abuse",
        "bounce",
        "bounces",
        "root",
        "null",
        "devnull",
    }
)

# 20 ou mais caracteres hexadecimais consecutivos na parte local.
_HEX_RUN_RE = re.compile(r"[0-9a-f]{20,}")


def clean_email(candidate: str) -> tuple[str | None, EmailVerdict]:
    value = normalize_email(candidate)
    if value is None:
        return None, EmailVerdict.JUNK
    if len(value) > MAX_EMAIL_LENGTH:
        return None, EmailVerdict.JUNK
    local, _, domain = value.rpartition("@")
    if domain.rsplit(".", 1)[-1] in _FILE_EXTENSIONS:
        return None, EmailVerdict.JUNK
    if _HEX_RUN_RE.search(local) is not None:
        return None, EmailVerdict.JUNK
    if domain in _EXAMPLE_DOMAINS:
        return None, EmailVerdict.JUNK
    if local in _TECHNICAL_LOCALS:
        return None, EmailVerdict.TECHNICAL
    return value, EmailVerdict.OK


# `https://ana:senha@intranet.example/x`: o que vem depois de `://usuario:` é senha, não e-mail;
# a senha pode ter `:` (`https://a:b:senha@host`), então o usuário aceita `:`.
_USERINFO_BEFORE_RE = re.compile(r"://[^\s/@?#]{0,64}:\Z")
_USERINFO_LOOKBACK = 80


def find_emails(text: str) -> list[tuple[str, int, int]]:
    return [
        (m.group(0), m.start(), m.end())
        for m in EMAIL_RE.finditer(text)
        if _USERINFO_BEFORE_RE.search(text[max(0, m.start() - _USERINFO_LOOKBACK) : m.start()])
        is None
    ]


def parse_mailto(href: str) -> list[str]:
    stripped = href.lstrip()
    if stripped[:7].lower() != "mailto:":
        return []
    body = stripped[7:].split("?", 1)[0]
    decoded = unquote(body)
    return [part for part in re.split(r"[,;]", decoded) if part.strip()]
