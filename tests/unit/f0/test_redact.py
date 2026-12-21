"""`redact_excerpt` (spec 00 §5.7, R17): o valor suprimido não pode ser recuperável do trecho."""

from __future__ import annotations

import re
import unicodedata

import pytest

from app.domain.enums import ContactType
from app.repositories.suppression import REDACTED, redact_excerpt

_EMAIL = "joao.silva@exemplo.com.br"
_PHONE = "+5511987654321"


@pytest.mark.parametrize(
    "excerpt",
    [
        "joao.silva@exemplo.com.br",
        "joao.silva [at] exemplo.com.br",
        "joao.silva(arroba)exemplo.com.br",
        "joao.silva&#64;exemplo.com.br",
        "mailto:joao.silva%40exemplo.com.br",
        "joao.silva @ exemplo.com.br",
        "joao.silva@EXEMPLO.com.br",
        "joao.silva\u200b@exemplo.com.br",
        "joao.silva\uff20exemplo.com.br",
        "joao.silva [at] exemplo [dot] com [dot] br",
    ],
)
def test_email_nao_recuperavel(excerpt: str) -> None:
    out = redact_excerpt(ContactType.EMAIL, _EMAIL, f"fale com {excerpt} hoje")
    low = unicodedata.normalize("NFKC", out).lower()
    assert "joao" not in low
    assert "exemplo" not in low
    assert REDACTED in out


@pytest.mark.parametrize(
    "excerpt",
    [
        "(11) 98765-4321",
        "+55 11 98765 4321",
        "(011) 98765-4321",
        "0xx11 98765-4321",
        "11 9 8765/4321",
        "98765-4321",
        "11-98765\u20134321",
        "tel:011987654321",
        "+55 (0) 11 98765-4321",
        "\uff11\uff11 \uff19\uff18\uff17\uff16\uff15-\uff14\uff13\uff12\uff11",
        "wa.me/5511987654321?text=oi",
        "11_98765_4321",
    ],
)
def test_telefone_nao_recuperavel(excerpt: str) -> None:
    out = redact_excerpt(ContactType.PHONE, _PHONE, f"ligue {excerpt} agora")
    assert re.search(r"\d", unicodedata.normalize("NFKC", out)) is None
    assert REDACTED in out


def test_preserva_o_que_nao_e_o_valor() -> None:
    text = "fale com CONTATO@Empresa.example ou vendas@x.example"
    out = redact_excerpt(ContactType.EMAIL, "contato@empresa.example", text)
    assert out == f"fale com {REDACTED} ou vendas@x.example"
    phone = redact_excerpt(ContactType.PHONE, "+5521999998888", "21 3000-0000 e 21 99999-8888")
    assert phone == f"21 3000-0000 e {REDACTED}"


def test_sem_ocorrencia_devolve_igual() -> None:
    assert redact_excerpt(ContactType.EMAIL, _EMAIL, "nada aqui &amp; 50%") == "nada aqui &amp; 50%"
