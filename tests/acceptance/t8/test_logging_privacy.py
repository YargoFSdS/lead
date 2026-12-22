"""Privacidade de log de ponta a ponta (spec 08, §8, §10 e §11; R1, R19, R23).

Um fluxo completo com os dublês da T8 (upload, job, estimativa, progresso, cancelamento,
exportação de contatos e da fila, supressão, uma recusa 401 e um 422) e, sobre as linhas de log
capturadas pela fixture `log_lines`, as afirmações de §8: nenhuma linha tem `@`, sequência de 8 ou
mais dígitos, a chave de API, o pepper, a razão social, URL ou trecho de evidência, nem o nome
original do arquivo; e os nove eventos esperados aparecem ao menos uma vez.

Sem rede e sem dados reais: nomes, e-mails, telefones e domínios são fictícios (`.example`).
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any
from uuid import UUID

import pytest

from app.core.clock import FrozenClock
from app.core.settings import Settings
from app.domain.deps import Deps
from tests.acceptance.t8 import factories as f
from tests.acceptance.t8._http import CHAVE
from tests.acceptance.t8.conftest import T8State, _envia, t8_pepper
from tests.fixtures.cnpj import CnpjFactory

Run = Callable[..., Any]

ROTA = "/api/v1"
CABECALHO_IDEMPOTENCIA = "Idempotency-Key"
CHAVE_DO_JOB = "privacidade-log-job-0001"

# valores que não podem aparecer em nenhuma linha de log (spec 08, §10 "Nunca é logado")
RAZAO_SOCIAL = "Empresa Alfa Comercio Ltda"
FQDN = "empresa-alfa.example"
URL_EVIDENCIA = f"https://{FQDN}/contato"
EMAIL_DO_SITE = "contato.alfa@empresa-alfa.example"
EMAIL_NO_CORPO_INVALIDO = "ana.lima@empresa-alfa.example"
TELEFONE_DO_SITE = "11988776655"
NOME_ARQUIVO = f"lote-{EMAIL_DO_SITE}-{TELEFONE_DO_SITE}.csv"
CHAVE_ERRADA = "chave-errada-do-cliente-xyz"
CONTEUDO_ARQUIVO = b"cnpj,razao_social\n11222333000181,Empresa Alfa Comercio Ltda\n"

EVENTOS_ESPERADOS = (
    "api.request",
    "api.auth_failed",
    "import.uploaded",
    "job.created",
    "job.estimated",
    "job.cancelled",
    "export.started",
    "export.completed",
    "suppression.applied",
)

# UUID do servidor (ids e `request_id`). `mask_text` pode trocar 11 dígitos do fim de um UUID
# por asteriscos (`_ELEVEN_DIGITS`), então os grupos aceitam `*`: assim o UUID sai inteiro da
# linha antes da checagem de sequência de dígitos, sem depender do valor aleatório gerado.
_UUID_NA_LINHA = re.compile(
    r"[0-9a-fA-F*]{8}-[0-9a-fA-F*]{4}-[0-9a-fA-F*]{4}-[0-9a-fA-F*]{4}-[0-9a-fA-F*]{12}"
)
_OITO_DIGITOS = re.compile(r"\d{8,}")


@dataclass
class _Fluxo:
    """Resultado de um fluxo completo: o que o `Então` pode querer conferir."""

    import_id: str
    job_id: str


@pytest.fixture(autouse=True)
def _cliente_http_em_warning() -> Iterator[None]:
    """O httpx do cliente de teste loga cada requisição em INFO, com a URL, e isso não é log da
    aplicação. `configure_logging` (produção) já põe `httpx`/`httpcore` em WARNING; o teste faz o
    mesmo, e só durante o cenário."""
    nomes = ("httpx", "httpcore")
    antigos = {nome: logging.getLogger(nome).level for nome in nomes}
    for nome in nomes:
        logging.getLogger(nome).setLevel(logging.WARNING)
    yield
    for nome, nivel in antigos.items():
        logging.getLogger(nome).setLevel(nivel)


def _confere(t8: T8State, status: int) -> None:
    """A aplicação respondeu e com o status esperado."""
    assert t8.response is not None, "a aplicação não devolveu resposta"
    assert t8.response.status_code == status, f"status {t8.response.status_code}, esperado {status}"


def _json(t8: T8State) -> Any:
    assert t8.response is not None, "a aplicação não devolveu resposta"
    return t8.response.json()


def _executa_fluxo(
    t8: T8State,
    deps: Deps,
    settings: Settings,
    run: Run,
    clock: FrozenClock,
    cnpj_factory: CnpjFactory,
) -> _Fluxo:
    """Passa pelas sete rotas de negócio e pelas duas recusas, com a chave do cenário."""
    sf = t8.session_factory
    pepper = t8_pepper(t8, settings)

    # upload: nome do arquivo com e-mail e telefone; a rota só devolve o nome reduzido
    _envia(
        t8,
        deps,
        settings,
        run,
        "POST",
        f"{ROTA}/imports",
        key=CHAVE,
        files={"file": (NOME_ARQUIVO, CONTEUDO_ARQUIVO, "text/csv")},
        data={"kind": "COMPANIES"},
    )
    _confere(t8, 201)
    import_id = _json(t8)["import_id"]

    # empresa do lote e contatos publicados no site (valor e URL entram na evidência)
    f.new_company(
        run,
        sf,
        now=clock.now(),
        name=RAZAO_SOCIAL,
        cnpj=cnpj_factory.numeric(),
        import_id=UUID(import_id),
    )
    f.site_contact(
        run,
        sf,
        now=clock.now(),
        valor=EMAIL_DO_SITE,
        fqdn=FQDN,
        pepper=pepper,
    )
    f.site_contact(
        run,
        sf,
        now=clock.now(),
        valor=TELEFONE_DO_SITE,
        fqdn=FQDN,
        pepper=pepper,
    )

    # criação do job (com Idempotency-Key) e estimativa
    corpo_job = {"import_id": import_id, "options": {}}
    _envia(
        t8,
        deps,
        settings,
        run,
        "POST",
        f"{ROTA}/jobs",
        key=CHAVE,
        json=corpo_job,
        headers={CABECALHO_IDEMPOTENCIA: CHAVE_DO_JOB},
    )
    _confere(t8, 202)
    job_id = _json(t8)["job_id"]

    _envia(
        t8,
        deps,
        settings,
        run,
        "POST",
        f"{ROTA}/jobs",
        key=CHAVE,
        json={"import_id": import_id, "estimate_only": True, "options": {}},
    )
    _confere(t8, 200)

    # progresso e cancelamento
    _envia(t8, deps, settings, run, "GET", f"{ROTA}/jobs/{job_id}", key=CHAVE)
    _confere(t8, 200)
    _envia(t8, deps, settings, run, "POST", f"{ROTA}/jobs/{job_id}/cancel", key=CHAVE)
    _confere(t8, 200)

    # exportação de contatos e da fila de revisão
    _envia(
        t8,
        deps,
        settings,
        run,
        "POST",
        f"{ROTA}/exports",
        key=CHAVE,
        json={"kind": "CONTACTS"},
    )
    _confere(t8, 200)
    _envia(
        t8,
        deps,
        settings,
        run,
        "POST",
        f"{ROTA}/exports",
        key=CHAVE,
        json={"kind": "REVIEW_QUEUE"},
    )
    _confere(t8, 200)

    # supressão do e-mail do site
    _envia(
        t8,
        deps,
        settings,
        run,
        "POST",
        f"{ROTA}/privacy/suppressions",
        key=CHAVE,
        json={"type": "EMAIL", "value": EMAIL_DO_SITE, "reason": "OPPOSITION"},
    )
    _confere(t8, 201)

    # recusa 401: chave errada, sem eco no log
    _envia(t8, deps, settings, run, "GET", f"{ROTA}/jobs/{job_id}", key=CHAVE_ERRADA)
    _confere(t8, 401)

    # recusa 422: corpo com e-mail e motivo inválido
    _envia(
        t8,
        deps,
        settings,
        run,
        "POST",
        f"{ROTA}/privacy/suppressions",
        key=CHAVE,
        json={"type": "EMAIL", "value": EMAIL_NO_CORPO_INVALIDO, "reason": "SEM-MOTIVO"},
    )
    _confere(t8, 422)

    return _Fluxo(import_id=import_id, job_id=job_id)


def _linhas_de_evento(linhas: list[str]) -> list[str]:
    """Campo `event` de cada linha que é JSON (linha que não é JSON não é evento)."""
    eventos: list[str] = []
    for linha in linhas:
        try:
            registro = json.loads(linha)
        except json.JSONDecodeError:
            continue
        eventos.append(str(registro.get("event")))
    return eventos


def test_fluxo_completo_nao_loga_dado_pessoal(
    t8: T8State,
    deps: Deps,
    settings: Settings,
    run: Run,
    clock: FrozenClock,
    cnpj_factory: CnpjFactory,
    log_lines: list[str],
) -> None:
    _executa_fluxo(t8, deps, settings, run, clock, cnpj_factory)
    assert log_lines, "o fluxo não gerou nenhuma linha de log"

    pepper = t8_pepper(t8, settings).decode("utf-8")
    proibidos = (
        CHAVE,
        CHAVE_ERRADA,
        pepper,
        RAZAO_SOCIAL,
        URL_EVIDENCIA,
        "https://",
        "http://",
        "Contato:",  # trecho de evidência ("Contato: <valor>")
        EMAIL_DO_SITE,
        EMAIL_NO_CORPO_INVALIDO,
        TELEFONE_DO_SITE,
        NOME_ARQUIVO,
    )

    for linha in log_lines:
        assert "@" not in linha, "uma linha de log contém '@'"
        semuuid = _UUID_NA_LINHA.sub("", linha)
        assert _OITO_DIGITOS.search(semuuid) is None, "uma linha de log tem 8 ou mais dígitos"
        for texto in proibidos:
            assert texto not in linha, f"um valor proibido apareceu no log: {texto[:4]}..."


def test_fluxo_completo_registra_os_eventos_esperados(
    t8: T8State,
    deps: Deps,
    settings: Settings,
    run: Run,
    clock: FrozenClock,
    cnpj_factory: CnpjFactory,
    log_lines: list[str],
) -> None:
    _executa_fluxo(t8, deps, settings, run, clock, cnpj_factory)

    eventos = set(_linhas_de_evento(log_lines))
    faltam = [evento for evento in EVENTOS_ESPERADOS if evento not in eventos]
    assert not faltam, f"eventos sem nenhuma linha de log: {faltam}"
