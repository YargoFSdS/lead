"""R26: valores CSS zero que escondem o texto (font-size, opacity, atalho font)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from app.domain.enums import PageKind
from app.services.contact_extraction import extract_contacts

CAPTURED = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)

ESCONDEM = [
    "font-size:0pt",
    "font-size:+0",
    "font-size:-0px",
    "font-size:0e0px",
    "font-size:0.0001px",
    "font-size:calc(0px)",
    "font-size:calc( 0 )",
    "font-size:0 !important",
    "FONT-SIZE : 0PX",
    "font-size:0/**/",
    "font-size:/**/0",
    "font-size:0/* x ; y */px",
    "font-size:\\30 px",
    "font-size:\\000030px",
    "font-size:1e-9px",
    "font-size:0%",
    "opacity:0.0",
    "opacity:0%",
    "opacity:.00",
    "opacity:1e-9",
    "opacity:-1",
    "opacity:0 !important",
    "font:0/0 a",
    "font:italic bold 0px/1 serif",
    "font:700 0/0 a",
    "color:red;font-size:0",
    "/* a */font-size:0",
    # quarta rodada: limiar de 1px, tudo-zero em funções, última declaração vence
    "font-size:0.5px",
    "font-size:0.99px",
    "font-size:0.7pt",
    "font-size:calc(0px + 0px)",
    "font-size:min(0px, 0px)",
    "font-size:max(0px,0px)",
    "font-size:clamp(0px,0px,0px)",
    "font-size:-webkit-calc(0px)",
    "opacity:1;opacity:0",
    "opacity:0;opacity:abc;opacity:0",
    "opacity:0 !important;opacity:1",
    "font-size:12px;font-size:0",
    "font-size:0;font-size:-1px",  # a inválida é ignorada: continua zero
    "font-size:12px;font:0/0 a",
]

APARECEM = [
    "font-size:0.8em",
    "font-size:12px",
    "font-size:1e1px",
    "font-size:calc(1px + 0px)",
    "font-size:\\31 px",
    "opacity:0.5",
    "opacity:1",
    "opacity:1e0",
    "font:12px a",
    "font:700 12px/1 a",
    "font-size:/* 0 */12px",
    "max-height:0;overflow:hidden",
    "color:transparent",
    "line-height:0",
    # quarta rodada
    "font-size:1px",
    "font-size:0.8em",
    "font-size:-1px",  # negativo é inválido: o navegador ignora
    "font-size:-0.5px",
    "font-size:calc(1px + 0px)",
    "font-size:min(0px, 9px)",
    "font-size:var(--z,0)",
    "font-size:\u0660px",  # dígito árabe-índico não é número em CSS
    "font-size:\uff10px",
    "opacity:0;opacity:1",
    "opacity:0;opacity:0.5",
    "opacity:0 !important;opacity:1 !important;opacity:0.5",
    "font-size:0;font-size:12px",
    "font-size:0;font:12px a",
    "font-size:1px;font-size:-5px",
]


def _contatos(estilo: str) -> int:
    html = f'<body><p>ok</p><span style="{estilo}">oculto@empresa.com.br</span>'
    resultado = extract_contacts(
        html,
        page_url="https://empresa.com.br/",
        page_kind=PageKind.HOME,
        site_fqdn="empresa.com.br",
        captured_at=CAPTURED,
    )
    return len(resultado.contacts)


@pytest.mark.parametrize("estilo", ESCONDEM)
def test_valor_zero_esconde(estilo: str) -> None:
    assert _contatos(estilo) == 0


@pytest.mark.parametrize("estilo", APARECEM)
def test_valor_visivel_nao_esconde(estilo: str) -> None:
    assert _contatos(estilo) == 1


def test_comentario_nao_terminado_nao_trava() -> None:
    assert _contatos("font-size:12px;/*" + "x" * 100_000) == 1
