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
from pytest_bdd import given, parsers, then, when
from sqlalchemy import func, select

from app.core.clock import FrozenClock
from app.core.hashing import value_hash
from app.core.tariffs import Tariffs, load_tariffs
from app.domain.deps import Deps
from app.domain.enums import (
    ContactOrigin,
    ContactType,
    EmailCheckStatus,
    PhoneCheckStatus,
    PhoneLineType,
    Step,
    StepOutcome,
)
from app.domain.models import JobOptions
from app.domain.ports import StepHandler
from app.repositories.models import CompanyRow, ContactCheckRow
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
    ler_verificacao,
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


# --- Quando: rodar a etapa ------------------------------------------------------------------------


@when(parsers.re(r"a etapa (?P<etapa>[A-Z_]+) roda para a empresa"))
def _quando_roda_etapa(
    etapa: str,
    ctx: Any,
    deps: Deps,
    handlers: dict[Step, StepHandler],
    db_session: Any,
    run: Callable[..., Any],
) -> None:
    roda_etapa(Step[etapa], ctx.extra["empresa"], ctx, deps, handlers, db_session, run)


@when(parsers.re(r"a etapa (?P<etapa>[A-Z_]+) roda para a empresa nesse job"))
def _quando_roda_etapa_nesse_job(
    etapa: str,
    ctx: Any,
    deps: Deps,
    handlers: dict[Step, StepHandler],
    db_session: Any,
    run: Callable[..., Any],
) -> None:
    assert ctx.job_id is not None, "preparação inválida: não há job no cenário"
    roda_etapa(Step[etapa], ctx.extra["empresa"], ctx, deps, handlers, db_session, run)


# --- Então: verificações --------------------------------------------------------------------------


def _confere_verificacao(
    deps: Deps,
    session: Any,
    run: Callable[..., Any],
    ctx: Any,
    tipo: ContactType,
    valor: str,
    estado: str,
) -> Any:
    """Linha de `contact_checks` com o estado dado; guarda a linha em `ctx.extra["check"]`."""
    linha = ler_verificacao(deps, session, run, tipo, valor)
    assert linha is not None, "não há verificação gravada para o contato"
    assert linha.status == estado, f"estado gravado: {linha.status}, esperado: {estado}"
    ctx.extra["check"] = linha
    return linha


@then(parsers.re(r'a verificação do e-mail "(?P<valor>[^"]*)" fica (?P<estado>[A-Z_]+)'))
def _entao_verificacao_email_fica(
    valor: str,
    estado: str,
    ctx: Any,
    deps: Deps,
    db_session: Any,
    run: Callable[..., Any],
) -> None:
    _confere_verificacao(deps, db_session, run, ctx, ContactType.EMAIL, valor, estado)


@then(parsers.re(r'a verificação do e-mail "(?P<valor>[^"]*)" continua (?P<estado>[A-Z_]+)'))
def _entao_verificacao_email_continua(
    valor: str,
    estado: str,
    ctx: Any,
    deps: Deps,
    db_session: Any,
    run: Callable[..., Any],
) -> None:
    _confere_verificacao(deps, db_session, run, ctx, ContactType.EMAIL, valor, estado)


@then(
    parsers.re(
        r'a verificação do telefone "(?P<valor>[^"]*)" fica (?P<estado>[A-Z_]+)'
        r" com tipo (?P<tipo>[A-Z_]+)"
    )
)
def _entao_verificacao_telefone_fica(
    valor: str,
    estado: str,
    tipo: str,
    ctx: Any,
    deps: Deps,
    db_session: Any,
    run: Callable[..., Any],
) -> None:
    linha = _confere_verificacao(deps, db_session, run, ctx, ContactType.PHONE, valor, estado)
    assert linha.line_type == PhoneLineType[tipo], (
        f"tipo gravado: {linha.line_type}, esperado: {tipo}"
    )


@then(parsers.re(r'não existe verificação para o e-mail "(?P<valor>[^"]*)"'))
def _entao_nao_existe_verificacao_email(
    valor: str, deps: Deps, db_session: Any, run: Callable[..., Any]
) -> None:
    assert ler_verificacao(deps, db_session, run, ContactType.EMAIL, valor) is None


@then(parsers.re(r'não existe verificação para o telefone "(?P<valor>[^"]*)"'))
def _entao_nao_existe_verificacao_telefone(
    valor: str, deps: Deps, db_session: Any, run: Callable[..., Any]
) -> None:
    assert ler_verificacao(deps, db_session, run, ContactType.PHONE, valor) is None


def _conta_verificacoes(
    deps: Deps, session: Any, run: Callable[..., Any], tipo: ContactType, valor: str
) -> int:
    """Quantas linhas de `contact_checks` existem para a chave `(tipo, value_hash)` do valor."""
    run(session.flush())
    chave = value_hash(valor, deps.settings.pepper)
    stmt = (
        select(func.count())
        .select_from(ContactCheckRow)
        .where(ContactCheckRow.type == tipo, ContactCheckRow.value_hash == chave)
    )
    return int(run(session.scalar(stmt)) or 0)


@then(parsers.re(r'existe uma única verificação para o e-mail "(?P<valor>[^"]*)"'))
def _entao_unica_verificacao_email(
    valor: str, deps: Deps, db_session: Any, run: Callable[..., Any]
) -> None:
    assert _conta_verificacoes(deps, db_session, run, ContactType.EMAIL, valor) == 1


@then(parsers.re(r'existe uma única verificação para o telefone "(?P<valor>[^"]*)"'))
def _entao_unica_verificacao_telefone(
    valor: str, deps: Deps, db_session: Any, run: Callable[..., Any]
) -> None:
    assert _conta_verificacoes(deps, db_session, run, ContactType.PHONE, valor) == 1


@then(parsers.re(r"a verificação já nasce expirada"))
def _entao_ja_nasce_expirada(ctx: Any, clock: FrozenClock) -> None:
    linha = ctx.extra["check"]
    assert linha.expires_at is not None
    assert linha.expires_at <= clock.now()


@then(parsers.re(r"a verificação não fica DELIVERABLE"))
def _entao_nao_fica_deliverable(ctx: Any) -> None:
    linha = ctx.extra.get("check")
    assert linha is None or linha.status != EmailCheckStatus.DELIVERABLE


# --- Então: resultado da etapa --------------------------------------------------------------------


@then(parsers.re(r"a etapa termina como (?P<desfecho>[A-Z_]+)"))
def _entao_etapa_termina(desfecho: str, ctx: Any) -> None:
    assert ctx.error is None, f"a etapa falhou com o código {ctx.error.code}"
    assert ctx.result is not None, "a etapa não devolveu resultado"
    assert ctx.result.outcome == StepOutcome[desfecho]


@then(parsers.re(r'a etapa pede nova tentativa com o código "(?P<codigo>[^"]*)"'))
def _entao_pede_nova_tentativa(codigo: str, ctx: Any) -> None:
    assert ctx.error is not None, "a etapa não falhou"
    assert ctx.error.retryable, "o erro não pede nova tentativa"
    assert ctx.error.code == codigo


@then(parsers.re(r'o contador "(?P<chave>[^"]*)" do resultado vale (?P<valor>\d+)'))
def _entao_contador_vale(chave: str, valor: str, ctx: Any) -> None:
    assert ctx.result is not None, "a etapa não devolveu resultado"
    assert ctx.result.counters.get(chave, 0) == int(valor)


@then(parsers.re(r'o texto "(?P<texto>[^"]*)" não aparece no log'))
def _entao_texto_fora_do_log(texto: str, log_lines: list[str]) -> None:
    # a mensagem de falha não ecoa o texto: ele é dado pessoal
    achados = [linha for linha in log_lines if texto in linha]
    assert not achados, f"{len(achados)} linha(s) do log contêm o texto proibido"


# --- Então: orçamento -----------------------------------------------------------------------------


@then(parsers.re(r"nenhuma reserva de orçamento foi feita"))
def _entao_nenhuma_reserva(fakes: Fakes) -> None:
    assert fakes.budget.charges == []
    assert fakes.budget.denied == []
