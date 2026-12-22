"""Adaptador MillionVerifier: requisição e tradução do resultado (spec 06, R18; T6-17).

Só `respx`; nenhuma chamada real, chave de teste fixa.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx

from app.core.clock import FrozenClock
from app.core.errors import (
    AppError,
    ConfigError,
    ProviderAuthError,
    ProviderPermanentError,
    ProviderRateLimitedError,
    ProviderTemporaryError,
    ProviderTimeoutError,
)
from app.core.settings import Settings
from app.core.tariffs import load_tariffs
from app.domain.enums import EmailCheckStatus
from app.providers.email import millionverifier as mv_module
from app.providers.email.factory import build_email_verifier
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
def _httpx_em_debug() -> Iterator[None]:
    # Pior caso: o teste NÃO chama `configure_logging` e os loggers do httpx ficam em DEBUG.
    # O adaptador precisa evitar o vazamento por conta própria (achado da T6-18).
    antes = {n: logging.getLogger(n).level for n in ("httpx", "httpcore")}
    for nome in antes:
        logging.getLogger(nome).setLevel(logging.DEBUG)
    yield
    for nome, nivel in antes.items():
        logging.getLogger(nome).setLevel(nivel)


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


_TEXTO_ERRO = "erro ficticio de teste"


async def _falha(
    cliente: httpx.AsyncClient,
    *,
    resposta: httpx.Response | None = None,
    efeito: Exception | None = None,
    caplog: pytest.LogCaptureFixture | None = None,
) -> tuple[AppError, Any]:
    if caplog is not None:
        caplog.set_level(logging.DEBUG)
    adaptador = MillionVerifierEmailVerifier(api_key=_CHAVE, client=cliente)
    with respx.mock(assert_all_mocked=True) as roteador:
        rota = roteador.get(url__regex=_ROTA)
        if efeito is not None:
            rota.mock(side_effect=efeito)
        else:
            rota.mock(return_value=resposta)
        with pytest.raises(AppError) as info:
            async with _gate().charge(
                job_id=None, provider="millionverifier", operation="verify"
            ) as cobranca:
                await adaptador.verify(_EMAIL)
    erro = info.value
    assert cobranca.reported is False
    assert erro.__cause__ is None
    for segredo in (_CHAVE, _EMAIL, "api.millionverifier.com", _TEXTO_ERRO):
        assert segredo not in str(erro)
        assert segredo not in repr(erro)
    if caplog is not None:
        for segredo in (_CHAVE, _EMAIL, _TEXTO_ERRO):
            assert segredo not in caplog.text
    return erro, cobranca


@pytest.mark.parametrize(
    "resposta",
    [
        httpx.Response(200, json=_corpo("erro_campo_error.json")),
        httpx.Response(200, json={"error": "x"}),
        httpx.Response(400),
        httpx.Response(404),
        httpx.Response(418),
    ],
)
async def test_recusa_definitiva(
    cliente: httpx.AsyncClient, caplog: pytest.LogCaptureFixture, resposta: httpx.Response
) -> None:
    erro, _ = await _falha(cliente, resposta=resposta, caplog=caplog)
    assert type(erro) is ProviderPermanentError
    assert erro.code == "EMAIL_VERIFIER_REJECTED"
    assert erro.retryable is False


@pytest.mark.parametrize("status", [401, 403])
async def test_auth(
    cliente: httpx.AsyncClient, caplog: pytest.LogCaptureFixture, status: int
) -> None:
    erro, _ = await _falha(cliente, resposta=httpx.Response(status), caplog=caplog)
    assert type(erro) is ProviderAuthError
    assert erro.code == "EMAIL_VERIFIER_AUTH"
    assert erro.retryable is False


@pytest.mark.parametrize(
    ("cabecalhos", "esperado"),
    [
        ({"Retry-After": "30"}, 30),
        ({}, None),
        ({"Retry-After": "abc"}, None),
        ({"Retry-After": "Tue, 22 Dec 2026 10:00:00 GMT"}, None),
    ],
)
async def test_rate_limit(
    cliente: httpx.AsyncClient,
    caplog: pytest.LogCaptureFixture,
    cabecalhos: dict[str, str],
    esperado: int | None,
) -> None:
    erro, _ = await _falha(cliente, resposta=httpx.Response(429, headers=cabecalhos), caplog=caplog)
    assert type(erro) is ProviderRateLimitedError
    assert erro.code == "EMAIL_VERIFIER_RATE_LIMIT"
    assert erro.retry_after_seconds == esperado
    assert erro.retryable is True


@pytest.mark.parametrize("status", [500, 502, 503])
async def test_indisponivel_por_status(
    cliente: httpx.AsyncClient, caplog: pytest.LogCaptureFixture, status: int
) -> None:
    erro, _ = await _falha(cliente, resposta=httpx.Response(status), caplog=caplog)
    assert type(erro) is ProviderTemporaryError
    assert erro.code == "EMAIL_VERIFIER_UNAVAILABLE"
    assert erro.retryable is True


@pytest.mark.parametrize("excecao", [httpx.ReadTimeout, httpx.ConnectTimeout])
async def test_timeout(
    cliente: httpx.AsyncClient, caplog: pytest.LogCaptureFixture, excecao: type[Exception]
) -> None:
    efeito = excecao(f"{_CHAVE} {_EMAIL}")
    erro, _ = await _falha(cliente, efeito=efeito, caplog=caplog)
    assert type(erro) is ProviderTimeoutError
    assert erro.code == "EMAIL_VERIFIER_TIMEOUT"
    assert erro.retryable is True


async def test_erro_de_conexao(
    cliente: httpx.AsyncClient, caplog: pytest.LogCaptureFixture
) -> None:
    erro, _ = await _falha(cliente, efeito=httpx.ConnectError(f"{_CHAVE} {_EMAIL}"), caplog=caplog)
    assert type(erro) is ProviderTemporaryError
    assert erro.code == "EMAIL_VERIFIER_UNAVAILABLE"
    assert erro.retryable is True


@pytest.mark.parametrize(
    "resposta",
    [
        httpx.Response(200, content=b"<html>"),
        httpx.Response(200, json=[]),
        httpx.Response(200, json={}),
        httpx.Response(200, json={"result": 6}),
        httpx.Response(200, content=(_FIXTURES / "malformada.json").read_bytes()),
        httpx.Response(204),
        httpx.Response(302, headers={"Location": "https://outro.example/"}),
    ],
)
async def test_resposta_fora_do_contrato(
    cliente: httpx.AsyncClient, caplog: pytest.LogCaptureFixture, resposta: httpx.Response
) -> None:
    erro, _ = await _falha(cliente, resposta=resposta, caplog=caplog)
    assert type(erro) is ProviderTemporaryError
    assert erro.code == "EMAIL_VERIFIER_BAD_RESPONSE"
    assert erro.retryable is True


async def test_httpx_e_httpcore_em_debug_nao_vazam(
    cliente: httpx.AsyncClient, caplog: pytest.LogCaptureFixture
) -> None:
    # Reproduz o achado: o httpx em INFO grava "HTTP Request: GET <url com api=CHAVE&email=...>".
    caplog.set_level(logging.DEBUG, logger="httpx")
    caplog.set_level(logging.DEBUG, logger="httpcore")
    caplog.set_level(logging.DEBUG)
    await _verifica(cliente, httpx.Response(200, json=_corpo("ok.json")))
    await _verifica(cliente, httpx.Response(200, json=_corpo("resultado_novo.json")))
    texto = caplog.text + "".join(r.getMessage() for r in caplog.records)
    assert _CHAVE not in texto
    assert _EMAIL not in texto
    assert "api.millionverifier.com" not in texto


async def test_filtro_nao_engole_log_de_outro_host(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG, logger="httpx")
    async with httpx.AsyncClient() as c:
        MillionVerifierEmailVerifier(api_key=_CHAVE, client=c)
        with respx.mock(assert_all_mocked=True) as roteador:
            roteador.get("https://outro.example/x").mock(return_value=httpx.Response(200))
            await c.get("https://outro.example/x")
    assert "outro.example" in caplog.text


def _settings(**extra: Any) -> Settings:
    base: dict[str, Any] = {
        "_env_file": None,
        "app_env": "test",
        "email_verifier_provider": "millionverifier",
        "allow_paid_providers": True,
        "millionverifier_api_key": _CHAVE,
    }
    return Settings(**{**base, **extra})


def test_fabrica_devolve_adaptador_sem_abrir_conexao() -> None:
    verificador = build_email_verifier(_settings())
    assert isinstance(verificador, MillionVerifierEmailVerifier)
    assert verificador.name == "millionverifier"


def test_fabrica_provedor_desconhecido() -> None:
    class _Desconhecido:
        email_verifier_provider = "outro"

    with pytest.raises(ConfigError):
        build_email_verifier(_Desconhecido())  # type: ignore[arg-type]


# --- achados da revisao de seguranca final (M1, M2, M3, B1 a B4) --------------------------------


async def test_json_profundo_nao_escapa_como_recursion_error(cliente: httpx.AsyncClient) -> None:
    resposta = httpx.Response(200, content=b"[" * 60_000)
    erro, _ = await _falha(cliente, resposta=resposta)
    assert type(erro) is ProviderTemporaryError
    assert erro.code == "EMAIL_VERIFIER_BAD_RESPONSE"


async def test_gzip_invalido_nao_escapa_como_decoding_error(cliente: httpx.AsyncClient) -> None:
    resposta = httpx.Response(
        200, stream=httpx.ByteStream(b"nao e gzip"), headers={"Content-Encoding": "gzip"}
    )
    erro, _ = await _falha(cliente, resposta=resposta)
    assert type(erro) is ProviderTemporaryError
    assert erro.code == "EMAIL_VERIFIER_BAD_RESPONSE"


async def test_decoding_error_do_transporte_e_mapeado(
    cliente: httpx.AsyncClient, caplog: pytest.LogCaptureFixture
) -> None:
    req = httpx.Request(
        "GET", f"https://api.millionverifier.com/api/v3?api={_CHAVE}&email={_EMAIL}"
    )
    efeito = httpx.DecodingError("zlib", request=req)
    erro, _ = await _falha(cliente, efeito=efeito, caplog=caplog)
    assert type(erro) is ProviderTemporaryError
    assert erro.code == "EMAIL_VERIFIER_BAD_RESPONSE"
    assert erro.__context__ is None


async def test_erro_http_generico_vira_indisponivel(cliente: httpx.AsyncClient) -> None:
    erro, _ = await _falha(cliente, efeito=httpx.TooManyRedirects("x"))
    assert type(erro) is ProviderTemporaryError
    assert erro.code == "EMAIL_VERIFIER_UNAVAILABLE"


async def test_retry_after_gigante_nao_levanta_value_error(cliente: httpx.AsyncClient) -> None:
    resposta = httpx.Response(429, headers={"Retry-After": "9" * 5000})
    erro, _ = await _falha(cliente, resposta=resposta)
    assert type(erro) is ProviderRateLimitedError
    assert erro.retry_after_seconds is None or erro.retry_after_seconds <= 3600


@pytest.mark.parametrize("valor", ["9" * 30, "999999", "100000"])
async def test_retry_after_tem_teto(cliente: httpx.AsyncClient, valor: str) -> None:
    resposta = httpx.Response(429, headers={"Retry-After": valor})
    erro, _ = await _falha(cliente, resposta=resposta)
    assert type(erro) is ProviderRateLimitedError
    assert erro.retry_after_seconds is None or erro.retry_after_seconds <= 3600


async def test_retry_after_dentro_do_teto_e_preservado(cliente: httpx.AsyncClient) -> None:
    erro, _ = await _falha(cliente, resposta=httpx.Response(429, headers={"Retry-After": "3600"}))
    assert type(erro) is ProviderRateLimitedError
    assert erro.retry_after_seconds == 3600


async def test_resposta_de_5_mb_e_recusada(cliente: httpx.AsyncClient) -> None:
    corpo = b'{"result": "ok", "pad": "' + b"x" * (5 * 1024 * 1024) + b'"}'
    erro, _ = await _falha(cliente, resposta=httpx.Response(200, content=corpo))
    assert type(erro) is ProviderTemporaryError
    assert erro.code == "EMAIL_VERIFIER_BAD_RESPONSE"


async def test_resposta_que_goteja_estoura_o_prazo_total(
    cliente: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Prazo total = timeout (2 s) + folga (-1.9 s) = 0.1 s; a resposta pinga por muito mais.
    monkeypatch.setattr(mv_module, "_FOLGA_CLIENTE_SEGUNDOS", -1.9)

    async def _goteja() -> AsyncIterator[bytes]:
        for _ in range(1000):
            await asyncio.sleep(0.05)
            yield b" "

    adaptador = MillionVerifierEmailVerifier(api_key=_CHAVE, client=cliente, timeout_seconds=2)
    with respx.mock(assert_all_mocked=True) as roteador:
        roteador.get(url__regex=_ROTA).mock(return_value=httpx.Response(200, content=_goteja()))
        with pytest.raises(ProviderTimeoutError) as info:
            await asyncio.wait_for(adaptador.verify(_EMAIL), timeout=3)
    assert info.value.code == "EMAIL_VERIFIER_TIMEOUT"
    assert info.value.__context__ is None
    assert info.value.__cause__ is None


async def test_pede_identity_e_nao_segue_redirecionamento() -> None:
    async with httpx.AsyncClient(follow_redirects=True) as c:
        adaptador = MillionVerifierEmailVerifier(api_key=_CHAVE, client=c)
        with respx.mock(assert_all_mocked=True) as roteador:
            rota = roteador.get(url__regex=_ROTA).mock(
                return_value=httpx.Response(302, headers={"Location": "https://outro.example/x"})
            )
            with pytest.raises(ProviderTemporaryError) as info:
                await adaptador.verify(_EMAIL)
    assert info.value.code == "EMAIL_VERIFIER_BAD_RESPONSE"
    assert rota.call_count == 1
    assert rota.calls.last.request.headers["Accept-Encoding"] == "identity"


@pytest.mark.parametrize("efeito", [httpx.ReadTimeout("x"), httpx.ConnectError("x")])
async def test_erro_de_transporte_nao_deixa_contexto(
    cliente: httpx.AsyncClient, efeito: Exception
) -> None:
    erro, _ = await _falha(cliente, efeito=efeito)
    assert erro.__context__ is None
    assert erro.__cause__ is None


@pytest.mark.parametrize("base_url", ["http://api.millionverifier.com", "ftp://x.example"])
async def test_base_url_exige_https(cliente: httpx.AsyncClient, base_url: str) -> None:
    with pytest.raises(ValueError, match="https"):
        MillionVerifierEmailVerifier(api_key=_CHAVE, client=cliente, base_url=base_url)


@pytest.mark.parametrize(
    "base_url", ["http://localhost:8080", "http://mv.example", "https://x.com"]
)
async def test_base_url_aceita_https_e_hosts_de_teste(
    cliente: httpx.AsyncClient, base_url: str
) -> None:
    MillionVerifierEmailVerifier(api_key=_CHAVE, client=cliente, base_url=base_url)


async def test_result_fora_do_padrao_nao_vai_ao_log(
    cliente: httpx.AsyncClient, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    await _verifica(cliente, httpx.Response(200, json={"result": "Joao <j@x.example> 11999"}))
    avisos = [r for r in caplog.records if r.getMessage() == "t6.verifier.unmapped_result"]
    assert len(avisos) == 1
    assert avisos[0].result == "nonconforming"  # type: ignore[attr-defined]
    assert "j@x.example" not in caplog.text


@pytest.mark.parametrize(
    "nome", ["httpcore.connection", "httpcore.http11", "httpcore.http2", "httpcore.proxy"]
)
async def test_loggers_filhos_do_httpcore_nao_vazam(
    cliente: httpx.AsyncClient, caplog: pytest.LogCaptureFixture, nome: str
) -> None:
    MillionVerifierEmailVerifier(api_key=_CHAVE, client=cliente)
    caplog.set_level(logging.DEBUG)
    logging.getLogger(nome).debug("send_request_headers url=%s", f"/api/v3?api={_CHAVE}")
    logging.getLogger(nome).debug("outra coisa inocente")
    assert _CHAVE not in caplog.text
    assert "outra coisa inocente" in caplog.text


def test_fabrica_endurece_o_cliente_http() -> None:
    verificador = build_email_verifier(_settings())
    cliente = verificador._client  # type: ignore[attr-defined]
    assert cliente.follow_redirects is False
    assert cliente._trust_env is False
    pool = cliente._transport._pool
    assert pool._max_connections is not None
    assert pool._max_keepalive_connections is not None


@pytest.mark.parametrize(
    ("status", "codigo"),
    [
        (429, "EMAIL_VERIFIER_RATE_LIMIT"),
        (503, "EMAIL_VERIFIER_UNAVAILABLE"),
        (401, "EMAIL_VERIFIER_AUTH"),
    ],
)
async def test_log_de_falha_so_com_codigo_e_status(
    cliente: httpx.AsyncClient, caplog: pytest.LogCaptureFixture, status: int, codigo: str
) -> None:
    await _falha(cliente, resposta=httpx.Response(status, content=b"corpo-secreto"), caplog=caplog)
    registros = [r for r in caplog.records if r.getMessage() == "t6.verifier.failure"]
    assert len(registros) == 1
    assert registros[0].error_code == codigo  # type: ignore[attr-defined]
    assert registros[0].http_status == status  # type: ignore[attr-defined]
    assert "corpo-secreto" not in caplog.text
