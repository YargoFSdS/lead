"""Autenticação por chave (spec 08, R1)."""

from __future__ import annotations

import contextlib
import hmac

import pytest

from app.api import auth
from app.api.auth import check_api_key
from app.api.errors import ApiError

CHAVE = "k" * 40


def _recusa(recebida: str | None, configurada: str) -> ApiError:
    with pytest.raises(ApiError) as info:
        check_api_key(recebida, configurada)
    return info.value


def test_chave_certa_passa() -> None:
    check_api_key(CHAVE, CHAVE)


@pytest.mark.parametrize(
    "recebida",
    [None, "", "errada", CHAVE[:-1], CHAVE + "k", CHAVE.upper(), "chave-ç-não-ascii"],
)
def test_recusas_levantam_o_mesmo_erro(recebida: str | None) -> None:
    erro = _recusa(recebida, CHAVE)
    assert erro.code == "API_UNAUTHORIZED"
    assert erro.status == 401


def test_caixa_diferente_com_chave_alfabetica() -> None:
    erro = _recusa("ABC", "abc")
    assert erro.code == "API_UNAUTHORIZED"


@pytest.mark.parametrize("recebida", ["", None])
def test_configurada_vazia_falha_fechada(recebida: str | None) -> None:
    erro = _recusa(recebida, "")
    assert (erro.code, erro.status) == ("API_UNAUTHORIZED", 401)


def test_nao_ascii_nao_levanta_unicode_error() -> None:
    assert _recusa("chave-ç-não-ascii", CHAVE).code == "API_UNAUTHORIZED"
    check_api_key("chave-ç", "chave-ç")


@pytest.mark.parametrize(
    ("recebida", "configurada"),
    [(CHAVE, CHAVE), (None, CHAVE), ("", CHAVE), ("x", ""), (None, ""), ("", "")],
)
def test_uma_comparacao_de_32_bytes(
    monkeypatch: pytest.MonkeyPatch, recebida: str | None, configurada: str
) -> None:
    chamadas: list[tuple[object, object]] = []
    original = hmac.compare_digest

    def espiao(a: bytes, b: bytes) -> bool:
        chamadas.append((a, b))
        return original(a, b)

    monkeypatch.setattr(auth.hmac, "compare_digest", espiao)
    with contextlib.suppress(ApiError):
        check_api_key(recebida, configurada)
    assert len(chamadas) == 1
    a, b = chamadas[0]
    assert isinstance(a, bytes)
    assert isinstance(b, bytes)
    assert len(a) == 32
    assert len(b) == 32


def test_mensagem_nao_contem_chaves() -> None:
    recebida = "segredo-recebido-123"
    configurada = "segredo-configurado-456"
    texto = str(_recusa(recebida, configurada))
    assert recebida not in texto
    assert configurada not in texto
