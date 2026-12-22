"""Validação gratuita de e-mail (spec 06, §7.2, R7 a R12, R23).

Ativa `validacao_email_gratuita.feature` inteiro. Os steps comuns (empresa, contatos, supressão,
verificações prévias, etapa `VALIDATE_FREE`, resultado) moram no `conftest.py` da T6; aqui ficam
só os que este arquivo usa: estado de MX dos domínios, consultas DNS e a verificação local.
Vermelho até a T6-13 e a T6-14: `NotImplementedError("T6: ValidateFreeHandler.handle")`.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta
from typing import Any

from pytest_bdd import given, parsers, scenarios, then

from app.core.clock import FrozenClock
from app.domain.deps import Deps
from app.domain.enums import MxStatus
from app.repositories import domains as domains_repo
from app.repositories.domains import get_domain_by_fqdn
from app.repositories.models import DomainRow
from tests.conftest import Fakes

scenarios("t6/validacao_email_gratuita.feature")


def _grava_estado_de_mx(
    deps: Deps,
    session: Any,
    run: Callable[..., Any],
    fqdn: str,
    status: str,
    dias: int,
    *,
    catch_all: bool | None = None,
) -> None:
    """Domínio com estado de MX gravado `dias` atrás (e catch-all, se pedido)."""
    dominio = run(domains_repo.get_or_create_domain(session, fqdn))
    run(
        domains_repo.set_dns_result(
            session,
            dominio.id,
            mx_status=MxStatus[status],
            now=deps.clock.now() - timedelta(days=dias),
        )
    )
    if catch_all is not None:
        run(domains_repo.set_catch_all(session, dominio.id, catch_all))


def _linha_do_dominio(session: Any, run: Callable[..., Any], fqdn: str) -> DomainRow:
    """Linha de `domains` relida do banco (sem cache da sessão)."""
    run(session.flush())
    linha = run(get_domain_by_fqdn(session, fqdn))
    assert linha is not None, f"não há linha de domínio para {fqdn}"
    return linha


# --- Dado -----------------------------------------------------------------------------------------


@given(parsers.re(r'que o MX de "(?P<dominio>[^"]*)" resolve como (?P<status>[A-Z_]+)'))
def _mx_resolve_como(dominio: str, status: str, fakes: Fakes) -> None:
    fakes.dns.set_mx_status(dominio, MxStatus[status])


@given(
    parsers.re(
        r'o domínio "(?P<dominio>[^"]*)" com estado de MX (?P<status>[A-Z_]+)'
        r" verificado há (?P<dias>\d+) dias"
    )
)
def _dominio_com_estado_de_mx(
    dominio: str,
    status: str,
    dias: str,
    deps: Deps,
    db_session: Any,
    run: Callable[..., Any],
) -> None:
    _grava_estado_de_mx(deps, db_session, run, dominio, status, int(dias))


@given(
    parsers.re(
        r'o domínio "(?P<dominio>[^"]*)" marcado como catch-all,'
        r" com estado de MX (?P<status>[A-Z_]+) verificado há (?P<dias>\d+) dias"
    )
)
def _dominio_catch_all_com_estado_de_mx(
    dominio: str,
    status: str,
    dias: str,
    deps: Deps,
    db_session: Any,
    run: Callable[..., Any],
) -> None:
    _grava_estado_de_mx(deps, db_session, run, dominio, status, int(dias), catch_all=True)


# --- Então ----------------------------------------------------------------------------------------


@then(parsers.re(r"nenhuma consulta DNS foi feita"))
def _nenhuma_consulta_dns(fakes: Fakes) -> None:
    assert fakes.dns.mx_calls == []
    assert fakes.dns.host_calls == []


@then(parsers.re(r'o motivo registrado é "(?P<motivo>[^"]*)"'))
def _motivo_registrado(motivo: str, ctx: Any) -> None:
    assert ctx.extra["check"].metadata_minimized["reason"] == motivo


@then(parsers.re(r'o MX foi consultado para "(?P<dominio>[^"]*)"'))
def _mx_consultado_para(dominio: str, fakes: Fakes) -> None:
    assert dominio in fakes.dns.mx_calls, f"consultas de MX: {fakes.dns.mx_calls}"


@then(parsers.re(r'o MX de "(?P<dominio>[^"]*)" foi consultado (?P<n>\d+) vez'))
def _mx_consultado_n_vezes(dominio: str, n: str, fakes: Fakes) -> None:
    assert fakes.dns.mx_calls.count(dominio) == int(n)


@then(
    parsers.re(
        r'o domínio "(?P<dominio>[^"]*)" fica com estado de MX (?P<status>[A-Z_]+)'
        r" e data de verificação"
    )
)
def _dominio_fica_com_estado_de_mx(
    dominio: str,
    status: str,
    db_session: Any,
    run: Callable[..., Any],
) -> None:
    linha = _linha_do_dominio(db_session, run, dominio)
    assert linha.mx_status == MxStatus[status], f"estado de MX gravado: {linha.mx_status}"
    assert linha.checked_at is not None


@then(parsers.re(r'o domínio "(?P<dominio>[^"]*)" deixa de estar marcado como catch-all'))
def _dominio_deixa_catch_all(dominio: str, db_session: Any, run: Callable[..., Any]) -> None:
    linha = _linha_do_dominio(db_session, run, dominio)
    assert linha.catch_all is None


@then(parsers.re(r"a verificação registra que a fase gratuita foi aprovada"))
def _registra_fase_gratuita_aprovada(ctx: Any) -> None:
    linha = ctx.extra["check"]
    assert linha.metadata_minimized.get("stage") == "free_passed"
    assert linha.provider == "local"


@then(parsers.re(r"a verificação expira em EMAIL_CHECK_TTL_DAYS dias"))
def _verificacao_expira_em_ttl(ctx: Any, deps: Deps, clock: FrozenClock) -> None:
    linha = ctx.extra["check"]
    assert linha.expires_at == clock.now() + timedelta(days=deps.settings.email_check_ttl_days)
