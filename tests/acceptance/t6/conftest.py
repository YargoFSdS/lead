"""Fixtures e steps compartilhados da T6 (spec 06, §7 e §9; decisões P2, P3, P4, P14, P15, P16).

Steps `Dado` (T6-09). Os `Quando` e `Então` comuns entram na T6-10. Steps usados por um único
arquivo de teste ficam no `test_*.py` dele (convenção 7 do plano).
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import phonenumbers
import pytest
from pytest_bdd import given, parsers

from app.core.clock import FrozenClock
from app.core.tariffs import Tariffs, load_tariffs
from app.domain.deps import Deps
from app.domain.enums import (
    ContactOrigin,
    ContactType,
    EmailCheckStatus,
    PhoneCheckStatus,
    PhoneLineType,
    Step,
)
from app.domain.models import JobOptions
from app.domain.ports import StepHandler
from app.repositories.models import CompanyRow
from app.repositories.types import ContactCheckUpsert, ContactUpsert
from app.services.email_validation.free_handler import ValidateFreeHandler
from app.services.email_validation.paid_handler import ValidatePaidHandler
from app.wiring import build_handlers
from tests.acceptance.t6._etapa import (
    cadastra_empresa,
    confirma_dominio,
    cria_job,
    empresa_da_vez,
    gravar_contato,
    gravar_verificacao,
    publica_contato_no_site,
    roda_etapa,
)
from tests.conftest import Fakes
from tests.fixtures.t6.verifier import ScriptedEmailVerifier

TARIFAS_T6 = Path(__file__).resolve().parents[2] / "fixtures" / "t6" / "tariffs_t6.toml"

# Verificação local de contato com sintaxe ou domínio recusados (R7, R8; §6 da spec 06).
_METADADOS_LOCAIS: dict[str, dict[str, str]] = {
    "SYNTAX_INVALID": {"stage": "syntax"},
    "DOMAIN_INVALID": {"stage": "domain", "reason": "no_mx"},
}


@pytest.fixture(scope="session")
def tariffs() -> Tariffs:
    """Tarifa de teste (P16): `fake`/`verify` custa 0.0039 dólar por unidade."""
    return load_tariffs(TARIFAS_T6)


@pytest.fixture
def fakes(fakes: Fakes) -> Fakes:
    """Verificador de e-mail roteirizado (P16); o resto é o da raiz."""
    fakes.email_verifier = ScriptedEmailVerifier()  # type: ignore[assignment]
    return fakes


@pytest.fixture
def handlers(deps: Deps) -> dict[Step, StepHandler]:
    """Handlers da Fase 0, com os de etapa da T6 no lugar dos stubs (P2)."""
    montados = build_handlers(deps)
    montados[Step.VALIDATE_FREE] = ValidateFreeHandler(deps)
    montados[Step.VALIDATE_PAID] = ValidatePaidHandler(deps)
    return montados


@pytest.fixture(autouse=True)
def _captura_log_desde_o_inicio(log_lines: list[str]) -> None:
    """P15: a captura começa antes do primeiro `Dado`, para "não aparece no log" verificar algo."""


# --- Dado: empresa e job -------------------------------------------------------------------------


@given(parsers.re(r'a empresa "(?P<nome>[^"]*)" ativa no cadastro'))
def _empresa_ativa(
    nome: str,
    ctx: Any,
    make_company: Callable[..., CompanyRow],
    db_session: Any,
    run: Callable[..., Any],
    clock: FrozenClock,
) -> None:
    cadastra_empresa(ctx, nome, make_company, db_session, run, clock.now())
    ctx.extra.setdefault("empresa", nome)


@given(
    parsers.re(
        r'a empresa "(?P<nome>[^"]*)" ativa no cadastro, com o contato de e-mail "(?P<valor>[^"]*)"'
    )
)
def _empresa_ativa_com_email(
    nome: str,
    valor: str,
    ctx: Any,
    make_company: Callable[..., CompanyRow],
    db_session: Any,
    deps: Deps,
    run: Callable[..., Any],
    clock: FrozenClock,
) -> None:
    empresa = cadastra_empresa(ctx, nome, make_company, db_session, run, clock.now())
    gravar_contato(
        deps,
        db_session,
        run,
        ContactUpsert(
            type=ContactType.EMAIL,
            normalized_value=valor,
            origin=ContactOrigin.IMPORT,
            company_id=empresa,
        ),
    )


@given(
    parsers.re(
        r'a empresa "(?P<nome>[^"]*)" ativa no cadastro,'
        r' com o contato de telefone "(?P<valor>[^"]*)"'
    )
)
def _empresa_ativa_com_telefone(
    nome: str,
    valor: str,
    ctx: Any,
    make_company: Callable[..., CompanyRow],
    db_session: Any,
    deps: Deps,
    run: Callable[..., Any],
    clock: FrozenClock,
) -> None:
    empresa = cadastra_empresa(ctx, nome, make_company, db_session, run, clock.now())
    gravar_contato(
        deps,
        db_session,
        run,
        ContactUpsert(
            type=ContactType.PHONE,
            normalized_value=valor,
            origin=ContactOrigin.IMPORT,
            company_id=empresa,
        ),
    )


@given(parsers.re(r"um job gratuito em execução para a empresa"))
def _job_gratuito(ctx: Any, db_session: Any, run: Callable[..., Any], clock: FrozenClock) -> None:
    cria_job(ctx, db_session, run, clock.now(), options=JobOptions())


@given(
    parsers.re(
        r'um job com verificação de e-mail habilitada e orçamento de "(?P<valor>[^"]*)" dólar'
    )
)
def _job_com_verificacao(
    valor: str,
    ctx: Any,
    db_session: Any,
    run: Callable[..., Any],
    clock: FrozenClock,
    fakes: Fakes,
) -> None:
    cria_job(
        ctx,
        db_session,
        run,
        clock.now(),
        options=JobOptions(email_verification_enabled=True),
        budget=valor,
    )
    fakes.budget.set_limit(Decimal(valor))


@given(parsers.re(r'a tarifa de verificação de e-mail de "(?P<valor>[^"]*)" dólar por unidade'))
def _tarifa_de_verificacao(valor: str, deps: Deps, clock: FrozenClock) -> None:
    """Só confere a tarifa de teste (P16); o cálculo fica com `deps.tariffs`."""
    assert deps.tariffs.cost("fake", "verify", 1, clock.now().date()) == Decimal(valor)


# --- Dado: contatos da empresa -------------------------------------------------------------------


@given(parsers.re(r'o contato de e-mail "(?P<valor>[^"]*)" da empresa'))
def _contato_email_da_empresa(
    valor: str, ctx: Any, deps: Deps, db_session: Any, run: Callable[..., Any]
) -> None:
    gravar_contato(
        deps,
        db_session,
        run,
        ContactUpsert(
            type=ContactType.EMAIL,
            normalized_value=valor,
            origin=ContactOrigin.IMPORT,
            company_id=empresa_da_vez(ctx),
        ),
    )


@given(parsers.re(r'o contato de telefone "(?P<valor>[^"]*)" da empresa'))
def _contato_telefone_da_empresa(
    valor: str, ctx: Any, deps: Deps, db_session: Any, run: Callable[..., Any]
) -> None:
    gravar_contato(
        deps,
        db_session,
        run,
        ContactUpsert(
            type=ContactType.PHONE,
            normalized_value=valor,
            origin=ContactOrigin.IMPORT,
            company_id=empresa_da_vez(ctx),
        ),
    )


@given(parsers.re(r"os contatos de e-mail (?P<lista>.+) da empresa"))
def _contatos_email_da_empresa(
    lista: str, ctx: Any, deps: Deps, db_session: Any, run: Callable[..., Any]
) -> None:
    for valor in re.findall(r'"([^"]*)"', lista):
        gravar_contato(
            deps,
            db_session,
            run,
            ContactUpsert(
                type=ContactType.EMAIL,
                normalized_value=valor,
                origin=ContactOrigin.IMPORT,
                company_id=empresa_da_vez(ctx),
            ),
        )


@given(
    parsers.re(r'o contato de e-mail "(?P<valor>[^"]*)" da empresa vindo do cadastro da Receita')
)
def _contato_email_da_receita(
    valor: str, ctx: Any, deps: Deps, db_session: Any, run: Callable[..., Any]
) -> None:
    gravar_contato(
        deps,
        db_session,
        run,
        ContactUpsert(
            type=ContactType.EMAIL,
            normalized_value=valor,
            origin=ContactOrigin.REGISTRY,
            company_id=empresa_da_vez(ctx),
        ),
    )


@given(
    parsers.re(r'o contato de telefone "(?P<valor>[^"]*)" da empresa vindo do cadastro da Receita')
)
def _contato_telefone_da_receita(
    valor: str, ctx: Any, deps: Deps, db_session: Any, run: Callable[..., Any]
) -> None:
    gravar_contato(
        deps,
        db_session,
        run,
        ContactUpsert(
            type=ContactType.PHONE,
            normalized_value=valor,
            origin=ContactOrigin.REGISTRY,
            company_id=empresa_da_vez(ctx),
        ),
    )


@given(parsers.re(r'o domínio "(?P<fqdn>[^"]*)" com vínculo CONFIRMED à empresa'))
def _dominio_confirmado(
    fqdn: str, ctx: Any, deps: Deps, db_session: Any, run: Callable[..., Any]
) -> None:
    confirma_dominio(deps, db_session, run, empresa_da_vez(ctx), fqdn)


@given(parsers.re(r'o contato de e-mail "(?P<valor>[^"]*)" publicado no domínio "(?P<fqdn>[^"]*)"'))
def _email_publicado(
    valor: str, fqdn: str, deps: Deps, db_session: Any, run: Callable[..., Any]
) -> None:
    publica_contato_no_site(deps, db_session, run, valor, fqdn)


@given(
    parsers.re(
        r'o contato de e-mail "(?P<valor>[^"]*)" publicado no domínio "(?P<fqdn>[^"]*)"'
        r" com cara de pessoa física"
    )
)
def _email_publicado_pessoa(
    valor: str, fqdn: str, deps: Deps, db_session: Any, run: Callable[..., Any]
) -> None:
    publica_contato_no_site(deps, db_session, run, valor, fqdn, looks_personal=True)


@given(
    parsers.re(
        r'o contato de e-mail "(?P<valor>[^"]*)" publicado no domínio "(?P<fqdn>[^"]*)" desofuscado'
    )
)
def _email_publicado_desofuscado(
    valor: str, fqdn: str, deps: Deps, db_session: Any, run: Callable[..., Any]
) -> None:
    publica_contato_no_site(deps, db_session, run, valor, fqdn, deobfuscated=True)


# --- Dado: supressão e verificações prévias ------------------------------------------------------


@given(parsers.re(r'o e-mail "(?P<valor>[^"]*)" na lista de supressão'))
def _email_suprimido(valor: str, fakes: Fakes) -> None:
    fakes.suppression.suppress(ContactType.EMAIL, valor)


@given(parsers.re(r'o telefone "(?P<valor>[^"]*)" na lista de supressão'))
def _telefone_suprimido(valor: str, fakes: Fakes) -> None:
    fakes.suppression.suppress(ContactType.PHONE, valor)


@given(
    parsers.re(
        r'a verificação (?P<estado>[A-Z_]+) do e-mail "(?P<valor>[^"]*)"'
        r" feita há (?P<dias>\d+) dias"
    )
)
def _verificacao_paga_antiga(
    estado: str,
    valor: str,
    dias: str,
    deps: Deps,
    db_session: Any,
    run: Callable[..., Any],
) -> None:
    """Resultado do provedor `fake`, com expiração contada a partir da data da verificação (R11)."""
    quando = deps.clock.now() - timedelta(days=int(dias))
    gravar_verificacao(
        deps,
        db_session,
        run,
        ContactCheckUpsert(
            type=ContactType.EMAIL,
            normalized_value=valor,
            status=EmailCheckStatus[estado],
            provider="fake",
            expires_at=quando + timedelta(days=deps.settings.email_check_ttl_days),
            metadata_minimized={"stage": "provider"},
        ),
        now=quando,
    )


@given(
    parsers.re(
        r'o contato de e-mail "(?P<valor>[^"]*)" da empresa com verificação (?P<estado>[A-Z_]+)'
    )
)
def _email_da_empresa_com_verificacao(
    valor: str,
    estado: str,
    ctx: Any,
    deps: Deps,
    db_session: Any,
    run: Callable[..., Any],
) -> None:
    """Contato `IMPORT` com verificação local fresca (a etapa gratuita já recusou o valor)."""
    gravar_contato(
        deps,
        db_session,
        run,
        ContactUpsert(
            type=ContactType.EMAIL,
            normalized_value=valor,
            origin=ContactOrigin.IMPORT,
            company_id=empresa_da_vez(ctx),
        ),
    )
    agora = deps.clock.now()
    assert estado in _METADADOS_LOCAIS, f"estado sem verificação local prevista: {estado}"
    gravar_verificacao(
        deps,
        db_session,
        run,
        ContactCheckUpsert(
            type=ContactType.EMAIL,
            normalized_value=valor,
            status=EmailCheckStatus[estado],
            provider="local",
            expires_at=agora + timedelta(days=deps.settings.email_check_ttl_days),
            metadata_minimized=dict(_METADADOS_LOCAIS[estado]),
        ),
        now=agora,
    )


@given(
    parsers.re(r'o contato de telefone "(?P<valor>[^"]*)" da empresa com verificação FORMAT_VALID')
)
def _telefone_da_empresa_com_formato(
    valor: str, ctx: Any, deps: Deps, db_session: Any, run: Callable[..., Any]
) -> None:
    gravar_contato(
        deps,
        db_session,
        run,
        ContactUpsert(
            type=ContactType.PHONE,
            normalized_value=valor,
            origin=ContactOrigin.IMPORT,
            company_id=empresa_da_vez(ctx),
        ),
    )
    gravar_verificacao(
        deps,
        db_session,
        run,
        ContactCheckUpsert(
            type=ContactType.PHONE,
            normalized_value=valor,
            status=PhoneCheckStatus.FORMAT_VALID,
            provider="local",
            line_type=PhoneLineType.MOBILE,
            expires_at=None,
            metadata_minimized={"stage": "format", "lib": phonenumbers.__version__},
        ),
        now=deps.clock.now(),
    )


@given(parsers.re(r'a etapa VALIDATE_FREE já rodou para a empresa "(?P<nome>[^"]*)"'))
def _etapa_gratuita_ja_rodou(
    nome: str,
    ctx: Any,
    deps: Deps,
    handlers: dict[Step, StepHandler],
    db_session: Any,
    run: Callable[..., Any],
) -> None:
    roda_etapa(Step.VALIDATE_FREE, nome, ctx, deps, handlers, db_session, run)
    assert ctx.error is None, f"preparação inválida: {ctx.error!r}"
    ctx.result = None
