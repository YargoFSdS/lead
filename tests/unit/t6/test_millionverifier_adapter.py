"""Adaptador MillionVerifier: requisição e tradução do resultado (spec 06, R18; T6-17).

Só `respx`; nenhuma chamada real, chave de teste fixa.
"""

from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx

from app.core.clock import FrozenClock
from app.core.tariffs import load_tariffs
from app.domain.enums import EmailCheckStatus
from app.providers.email.millionverifier import MillionVerifierEmailVerifier
from app.providers.fakes import FakeBudgetGate

_FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "t6" / "millionverifier"
_CHAVE = "chave-de-teste-nao-real"
_EMAIL = "contato@exemplo.example"
_ROTA = r"^https://api\.millionverifier\.com/api/v3(\?.*)?$"
_AGORA = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)


def _corpo(nome: str) -> dict[str, Any]:
    return json.loads((_FIXTURES / nome).read_text(encoding="utf-8"))  # type: ignore[no-any-return]


@pytest.fixture(autouse=True)
def _httpx_em_warning() -> None:
    # `configure_logging` (spec 00 §5.1.4) fixa estes loggers em WARNING; o teste não o chama.
    for nome in ("httpx", "httpcore"):
        logging.getLogger(nome).setLevel(logging.WARNING)


@pytest.fixture
async def cliente() -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient() as c:
        yield c


def _gate() -> FakeBudgetGate:
    return FakeBudgetGate(load_tariffs(), FrozenClock(_AGORA))


async def _verifica(
    cliente: httpx.AsyncClient,
    resposta: httpx.Response,
    email: str = _EMAIL,
    *,
    cobrar: bool = True,
) -> tuple[Any, Any, Any]:
    adaptador = MillionVerifierEmailVerifier(api_key=_CHAVE, client=cliente)
    with respx.mock(assert_all_mocked=True) as roteador:
        rota = roteador.get(url__regex=_ROTA).mock(return_value=resposta)
        if not cobrar:
            return await adaptador.verify(email), None, rota.calls.last.request
        async with _gate().charge(
            job_id=None, provider="millionverifier", operation="verify"
        ) as cobranca:
            resultado = await adaptador.verify(email)
        return resultado, cobranca, rota.calls.last.request


@pytest.mark.parametrize(
    ("fixture", "status", "unidades", "motivo"),
    [
        ("ok.json", EmailCheckStatus.DELIVERABLE, 1, None),
        ("catch_all.json", EmailCheckStatus.CATCH_ALL, 0, None),
        ("unknown.json", EmailCheckStatus.UNKNOWN, 0, None),
        ("error_result.json", EmailCheckStatus.TEMPORARY_ERROR, 0, "provider_error"),
        ("disposable.json", EmailCheckStatus.UNDELIVERABLE, 1, "disposable"),
        ("invalid.json", EmailCheckStatus.UNDELIVERABLE, 1, None),
        ("resultado_novo.json", EmailCheckStatus.UNKNOWN, 1, "unmapped_result"),
    ],
)
async def test_traducao_por_fixture(
    cliente: httpx.AsyncClient,
    caplog: pytest.LogCaptureFixture,
    fixture: str,
    status: EmailCheckStatus,
    unidades: int,
    motivo: str | None,
) -> None:
    caplog.set_level(logging.DEBUG)
    resultado, cobranca, _ = await _verifica(cliente, httpx.Response(200, json=_corpo(fixture)))
    assert resultado.status == status
    assert cobranca.actual_units == unidades
    assert resultado.metadata_minimized.get("reason") == motivo
    assert cobranca.reported is True
    assert cobranca.metadata == {"http_status": 200}
    avisos = [r for r in caplog.records if r.getMessage() == "t6.verifier.unmapped_result"]
    if fixture == "resultado_novo.json":
        assert len(avisos) == 1
        assert avisos[0].levelno == logging.WARNING
    else:
        assert avisos == []


async def test_result_em_maiusculas(cliente: httpx.AsyncClient) -> None:
    corpo = {**_corpo("ok.json"), "result": "OK"}
    resultado, _, _ = await _verifica(cliente, httpx.Response(200, json=corpo))
    assert resultado.status == EmailCheckStatus.DELIVERABLE


async def test_campos_do_resultado(cliente: httpx.AsyncClient) -> None:
    resultado, _, _ = await _verifica(cliente, httpx.Response(200, json=_corpo("disposable.json")))
    adaptador = MillionVerifierEmailVerifier(api_key=_CHAVE, client=cliente)
    assert resultado.provider == "millionverifier"
    assert resultado.email == _EMAIL
    assert adaptador.name == "millionverifier"
    assert not hasattr(resultado, "billable")
    assert not hasattr(resultado, "reason")
    assert set(resultado.metadata_minimized) <= {"reason"}


async def test_fora_do_bloco_charge(cliente: httpx.AsyncClient) -> None:
    resultado, _, _ = await _verifica(
        cliente, httpx.Response(200, json=_corpo("ok.json")), cobrar=False
    )
    assert resultado.status == EmailCheckStatus.DELIVERABLE


async def test_requisicao(cliente: httpx.AsyncClient) -> None:
    email = "a+b@exemplo.example"
    _, _, req = await _verifica(cliente, httpx.Response(200, json=_corpo("ok.json")), email)
    assert req.method == "GET"
    assert req.url.path == "/api/v3"
    assert set(req.url.params.keys()) == {"api", "email", "timeout"}
    assert req.url.params["timeout"] == "20"
    assert req.url.params["email"] == email
    assert req.url.params["api"] == _CHAVE


async def test_checked_at_do_cabecalho_date(cliente: httpx.AsyncClient) -> None:
    resp = httpx.Response(
        200, json=_corpo("ok.json"), headers={"Date": "Tue, 22 Dec 2026 10:00:00 GMT"}
    )
    resultado, _, _ = await _verifica(cliente, resp)
    assert resultado.checked_at == datetime(2026, 12, 22, 10, 0, tzinfo=UTC)


@pytest.mark.parametrize("cabecalho", [None, "ilegivel"])
async def test_checked_at_padrao(cliente: httpx.AsyncClient, cabecalho: str | None) -> None:
    headers = {} if cabecalho is None else {"Date": cabecalho}
    resp = httpx.Response(200, json=_corpo("ok.json"), headers=headers)
    resultado, _, _ = await _verifica(cliente, resp)
    assert resultado.checked_at == datetime(2000, 1, 1, tzinfo=UTC)


async def test_didyoumean_ignorado(
    cliente: httpx.AsyncClient, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    base, _, _ = await _verifica(cliente, httpx.Response(200, json=_corpo("ok.json")))
    corpo = {**_corpo("ok.json"), "didyoumean": "sugestao-secreta@exemplo.example"}
    resultado, _, _ = await _verifica(cliente, httpx.Response(200, json=corpo))
    assert resultado == base
    assert "sugestao-secreta" not in repr(resultado)
    assert "sugestao-secreta" not in caplog.text


async def test_privacidade_no_log(
    cliente: httpx.AsyncClient, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    for nome in ("ok.json", "resultado_novo.json"):
        await _verifica(cliente, httpx.Response(200, json=_corpo(nome)))
    assert _CHAVE not in caplog.text
    assert _EMAIL not in caplog.text


@pytest.mark.parametrize(("valor", "valido"), [(1, False), (61, False), (2, True), (60, True)])
async def test_limites_do_timeout(cliente: httpx.AsyncClient, valor: float, valido: bool) -> None:
    if valido:
        MillionVerifierEmailVerifier(api_key=_CHAVE, client=cliente, timeout_seconds=valor)
    else:
        with pytest.raises(ValueError, match="entre 2 e 60"):
            MillionVerifierEmailVerifier(api_key=_CHAVE, client=cliente, timeout_seconds=valor)
