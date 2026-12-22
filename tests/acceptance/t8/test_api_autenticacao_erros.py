"""Cenários Autenticação e erros da API (spec 08, §7.1; R1, R2, R3, R10, R11).

Steps compartilhados (chave configurada, chamada, status, problema, cabeçalho, texto fora do
corpo e do log) ficam em `conftest.py`. Aqui ficam os que só este `.feature` usa.
"""

from __future__ import annotations

import json
import logging
import re
import uuid
from collections.abc import Callable
from dataclasses import replace
from typing import Any

import pytest
from pydantic import ValidationError
from pytest_bdd import given, parsers, scenarios, then, when

from app.core.settings import Settings
from app.domain.deps import Deps
from app.main import create_app
from app.repositories import jobs as jobs_repo
from tests.acceptance.t8 import _banco, _http
from tests.acceptance.t8._http import CHAVE, marcador
from tests.acceptance.t8.conftest import T8State, _envia, _resposta
from tests.conftest import TEST_DATABASE_URL

scenarios("t8/api_autenticacao_erros.feature")

PEPPER_EXEMPLO = "pepper-de-teste-0123456789abcdef0123"
USER_AGENT_EXEMPLO = "LeadBR-teste/1.0 (+https://empresa.example/bot)"
_JSON_VAZIO = b'{"v": ""}'  # 9 bytes; o preenchimento entra entre as aspas


def _corpo_json_de(tamanho: int) -> bytes:
    """JSON válido com exatamente `tamanho` bytes."""
    corpo = b'{"v": "' + b"a" * (tamanho - len(_JSON_VAZIO)) + b'"}'
    assert len(corpo) == tamanho
    return corpo


def _registro_json(linha: str) -> dict[str, Any] | None:
    """Registro do log se a linha for JSON; linha que não é JSON não é evento."""
    try:
        registro: dict[str, Any] = json.loads(linha)
    except json.JSONDecodeError:
        return None
    return registro


def _rota(texto: str) -> str:
    """Rota de um step, com os marcadores de tabela aplicados (nunca vazia de verdade)."""
    valor = marcador(texto)
    assert valor is not None, "rota ausente não é um caso deste .feature"
    return valor


def _sem_request_id(resposta: Any) -> dict[str, Any]:
    corpo: dict[str, Any] = resposta.json()
    corpo.pop("request_id", None)
    return corpo


# ---------- estado próprio ----------


@pytest.fixture
def configuracao() -> dict[str, Any]:
    """Variáveis do cenário de produção e o resultado (`resultado` ou `erro`) da carga."""
    return {}


# ---------- configuração da aplicação ----------


@given(parsers.re(r'^a aplicação criada com APP_ENV "(?P<ambiente>[^"]*)"$'))
def aplicacao_criada(t8: T8State, deps: Deps, ambiente: str) -> None:
    configuracao_valida = Settings(
        _env_file=None,
        app_env=ambiente,
        database_url=TEST_DATABASE_URL,
        api_key=CHAVE,
        suppression_pepper=PEPPER_EXEMPLO,
        crawler_user_agent=USER_AGENT_EXEMPLO,
    )
    # create_app chama configure_logging, que tira os handlers do logger raiz; restaura-se
    # logo depois para a captura de log do cenário continuar valendo.
    raiz = logging.getLogger()
    handlers, nivel = raiz.handlers[:], raiz.level
    try:
        t8.app = create_app(replace(deps, settings=configuracao_valida))
    finally:
        raiz.handlers[:] = handlers
        raiz.setLevel(nivel)


@given(
    parsers.re(
        r'^APP_ENV "(?P<ambiente>[^"]*)", API_KEY "(?P<api_key>[^"]*)" '
        r'e SUPPRESSION_PEPPER "(?P<pepper>[^"]*)"$'
    )
)
def variaveis_de_producao(
    configuracao: dict[str, Any], ambiente: str, api_key: str, pepper: str
) -> None:
    configuracao.update(app_env=ambiente, api_key=api_key, suppression_pepper=pepper)


@when(parsers.re(r"^a configuração é carregada$"))
def configuracao_e_carregada(configuracao: dict[str, Any]) -> None:
    try:
        configuracao["resultado"] = Settings(
            _env_file=None,
            app_env=configuracao["app_env"],
            database_url=TEST_DATABASE_URL,
            api_key=configuracao["api_key"],
            suppression_pepper=configuracao["suppression_pepper"],
            crawler_user_agent=USER_AGENT_EXEMPLO,
        )
    except ValidationError as erro:
        configuracao["erro"] = erro


@then(parsers.re(r'^a configuração é recusada com o erro "(?P<codigo>[^"]*)"$'))
def configuracao_recusada(configuracao: dict[str, Any], codigo: str) -> None:
    erro = configuracao.get("erro")
    assert erro is not None, "a configuração foi aceita"
    assert codigo in str(erro)


@then(parsers.re(r"^o valor do segredo não aparece na mensagem de erro$"))
def valor_do_segredo_fora_da_mensagem(configuracao: dict[str, Any]) -> None:
    mensagem = str(configuracao["erro"])
    for segredo in (configuracao["api_key"], configuracao["suppression_pepper"]):
        if segredo:  # "" aparece em qualquer texto; só o segredo preenchido é conferido
            assert segredo not in mensagem
    assert CHAVE not in mensagem
    assert PEPPER_EXEMPLO not in mensagem


# ---------- chamadas ----------


@when(
    parsers.re(
        r'^o cliente chama "(?P<metodo>[^"]*)" em "(?P<rota>[^"]*)" com a chave "(?P<chave>[^"]*)"$'
    )
)
def cliente_chama_com_chave(
    t8: T8State,
    deps: Deps,
    settings: Settings,
    run: Callable[..., Any],
    metodo: str,
    rota: str,
    chave: str,
) -> None:
    try:
        t8.snapshot = _banco.retrato(run, t8.session_factory)
    except ConnectionError:
        t8.snapshot = None  # banco fora (cenário de /health): não há o que conferir no banco
    _envia(t8, deps, settings, run, metodo, _rota(rota), key=marcador(chave))


@when(parsers.re(r'^o cliente autenticado chama "(?P<metodo>[^"]*)" em "(?P<rota>[^"]*)"$'))
def cliente_autenticado_chama(
    t8: T8State,
    deps: Deps,
    settings: Settings,
    run: Callable[..., Any],
    metodo: str,
    rota: str,
) -> None:
    _envia(t8, deps, settings, run, metodo, _rota(rota), key=CHAVE)


@when(
    parsers.re(
        r'^o cliente autenticado chama "(?P<metodo>[^"]*)" em "(?P<rota>[^"]*)" '
        r'com X-Request-ID "(?P<enviado>[^"]*)"$'
    )
)
def cliente_autenticado_com_request_id(
    t8: T8State,
    deps: Deps,
    settings: Settings,
    run: Callable[..., Any],
    metodo: str,
    rota: str,
    enviado: str,
) -> None:
    valor = marcador(enviado)
    cabecalhos = {} if valor is None else {"X-Request-ID": valor}
    _envia(t8, deps, settings, run, metodo, _rota(rota), key=CHAVE, headers=cabecalhos)


@when(
    parsers.re(
        r'^o cliente autenticado envia a "(?P<rota>[^"]*)" um corpo JSON de (?P<tamanho>\d+) bytes$'
    )
)
def cliente_autenticado_envia_json_de_tamanho(
    t8: T8State,
    deps: Deps,
    settings: Settings,
    run: Callable[..., Any],
    rota: str,
    tamanho: str,
) -> None:
    _envia(
        t8,
        deps,
        settings,
        run,
        "POST",
        rota,
        key=CHAVE,
        content=_corpo_json_de(int(tamanho)),
        headers={"Content-Type": "application/json"},
    )


# ---------- falha simulada ----------


@given(parsers.re(r'^o repositório de jobs falha com a exceção "(?P<mensagem>[^"]*)"$'))
def repositorio_de_jobs_falha(monkeypatch: pytest.MonkeyPatch, mensagem: str) -> None:
    async def falha(*_args: Any, **_kwargs: Any) -> None:
        raise RuntimeError(mensagem)

    monkeypatch.setattr(jobs_repo, "get_job", falha)


# ---------- verificações ----------


@then(parsers.re(r"^o corpo do problema é idêntico ao de qualquer outra recusa de autenticação$"))
def corpo_igual_a_outra_recusa(t8: T8State, run: Callable[..., Any]) -> None:
    assert t8.app is not None, "a aplicação não foi montada pelo passo de chamada"
    primeira = _resposta(t8)
    outra = _http.call(run, t8.app, "POST", "/api/v1/jobs", key=None)
    assert outra.status_code == primeira.status_code
    assert outra.headers.get("content-type") == primeira.headers.get("content-type")
    assert _sem_request_id(outra) == _sem_request_id(primeira)


@then(parsers.re(r"^nenhuma linha foi criada ou alterada no banco$"))
def nenhuma_linha_alterada(t8: T8State, run: Callable[..., Any]) -> None:
    assert _banco.retrato(run, t8.session_factory) == t8.snapshot


@then(
    parsers.re(r'^o log registra o evento "(?P<evento>[^"]*)" com o identificador da requisição$')
)
def log_registra_evento_com_request_id(t8: T8State, evento: str) -> None:
    request_id = _resposta(t8).headers.get("X-Request-ID")
    assert request_id is not None, "a resposta não traz X-Request-ID"
    for linha in t8.log:
        registro = _registro_json(linha)
        if registro is None:
            continue
        if registro.get("event") == evento and registro.get("request_id") == request_id:
            return
    raise AssertionError(f"evento {evento!r} sem o request_id da resposta")


@then(parsers.re(r'^o cabeçalho "(?P<nome>[^"]*)" da resposta é "(?P<valor>[^"]*)"$'))
def cabecalho_da_resposta_e(t8: T8State, nome: str, valor: str) -> None:
    assert _resposta(t8).headers.get(nome) == valor


@then(parsers.re(r'^o cabeçalho "(?P<nome>[^"]*)" da resposta é um UUID gerado pelo servidor$'))
def cabecalho_da_resposta_e_uuid_gerado(t8: T8State, nome: str) -> None:
    valor = _resposta(t8).headers.get(nome) or ""
    try:
        versao: int | None = uuid.UUID(valor).version
    except ValueError:
        versao = None
    assert versao == 4, "o cabeçalho não é um UUID v4 gerado pelo servidor"


@then(parsers.re(r'^o cabeçalho "(?P<nome>[^"]*)" é igual ao campo "(?P<campo>[^"]*)"$'))
def cabecalho_igual_ao_campo(t8: T8State, nome: str, campo: str) -> None:
    resposta = _resposta(t8)
    assert resposta.headers.get(nome) == resposta.json()[campo]


@then(parsers.re(r"^o corpo tem os campos (?P<campos>.+)$"))
def corpo_tem_campos(t8: T8State, campos: str) -> None:
    corpo = _resposta(t8).json()
    for campo in re.findall(r'"([^"]*)"', campos):
        assert campo in corpo, f"campo {campo!r} ausente do problema"


@then(parsers.re(r'^o campo "(?P<campo>[^"]*)" é "(?P<valor>[^"]*)"$'))
def campo_e(t8: T8State, campo: str, valor: str) -> None:
    assert _resposta(t8).json()[campo] == valor


@then(parsers.re(r'^a lista "(?P<lista>[^"]*)" aponta o campo "(?P<campo>[^"]*)"$'))
def lista_aponta_campo(t8: T8State, lista: str, campo: str) -> None:
    itens = _resposta(t8).json()[lista]
    assert any(campo in item["loc"] for item in itens)


@then(parsers.re(r"^o corpo JSON é exatamente$"))
def corpo_json_exato(t8: T8State, docstring: str) -> None:
    assert _resposta(t8).json() == json.loads(docstring)
