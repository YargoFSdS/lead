"""Steps de score_contato.feature (spec 05, §7.2). Sem banco, rede nem relógio."""

import dataclasses
import inspect
import socket
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import timedelta
from types import ModuleType
from typing import Any

import pytest
from pytest_bdd import given, parsers, scenarios, then, when

import app.services.scoring.model as model_modulo
import app.services.scoring.score as score_modulo
from app.domain.enums import (
    ContactOrigin,
    ContactType,
    Department,
    EmailCheckStatus,
    IdentityBasis,
    PhoneCheckStatus,
)
from app.domain.models import ContactScoreInput
from app.services.scoring.model import SCORE_VERSION, ContactScore, ScoreCap, ZeroReason
from app.services.scoring.score import score_breakdown, score_contact
from tests.fixtures.t5.score_inputs import EXPECTED_COUNT, NOW, SweepReport, sweep

scenarios("t5/score_contato.feature")

CLOCK_FUNCTIONS = (
    "time",
    "time_ns",
    "monotonic",
    "monotonic_ns",
    "perf_counter",
    "perf_counter_ns",
)
DB_PREFIXES = ("sqlalchemy", "app.repositories")
PROVIDER_PREFIXES = ("app.providers", "httpx", "openai")
PARCELAS = {
    "identidade": "identity",
    "publicação": "publication",
    "entregabilidade": "deliverability",
    "departamento": "department",
}


def _padroes() -> dict[str, Any]:
    return {
        "contact_type": ContactType.EMAIL,
        "origin": None,
        "has_evidence": False,
        "suppressed": False,
        "identity_basis": IdentityBasis.NONE,
        "published_on_company_domain": False,
        "check_status": None,
        "check_expires_at": None,
        "now": NOW,
        "department": Department.UNKNOWN,
        "department_confidence": 0.0,
        "looks_personal": False,
        "deobfuscated": False,
    }


@dataclass
class Estado:
    kwargs: dict[str, Any]
    total: int | None = None
    breakdown: ContactScore | None = None
    pair: tuple[ContactScoreInput, ContactScoreInput] | None = None
    pair_totals: tuple[int, int] | None = None
    second: tuple[int, ContactScore] | None = None
    probes: dict[str, int] = field(default_factory=lambda: {"socket": 0, "clock": 0})
    report: SweepReport | None = None


@pytest.fixture
def sc() -> Estado:
    return Estado(kwargs=_padroes())


def _entrada(sc: Estado) -> ContactScoreInput:
    return ContactScoreInput(**sc.kwargs)


def _referencias(modulos: tuple[ModuleType, ...], prefixos: tuple[str, ...]) -> list[str]:
    """Globais dos módulos cujo tipo ou função vem de um dos prefixos."""
    achados: list[str] = []
    for modulo in modulos:
        for nome, valor in vars(modulo).items():
            origem = getattr(valor, "__module__", None) or getattr(valor, "__name__", "")
            if isinstance(origem, str) and origem.startswith(prefixos):
                achados.append(f"{modulo.__name__}.{nome}")
    return achados


def _contador(sc: Estado, original: Callable[..., Any]) -> Callable[..., Any]:
    def contado(*args: Any, **kwargs: Any) -> Any:
        sc.probes["clock"] += 1
        return original(*args, **kwargs)

    return contado


# ---------- Dado ----------


@given(parsers.re(r"^a função de score na versão \"(?P<versao>[^\"]*)\"$"))
def _dado_versao(versao: str) -> None:
    assert versao == SCORE_VERSION


@given(
    parsers.re(
        r"^um contato (?P<tipo>EMAIL|PHONE) "
        r"(?:sem origem|de origem (?P<origem>SITE|IMPORT|REGISTRY) (?P<ev>com|sem) evidência)$"
    )
)
def _dado_contato(sc: Estado, tipo: str, origem: str | None, ev: str | None) -> None:
    sc.kwargs["contact_type"] = ContactType[tipo]
    if origem is None:
        sc.kwargs["origin"] = None
        sc.kwargs["has_evidence"] = False
    else:
        sc.kwargs["origin"] = ContactOrigin[origem]
        sc.kwargs["has_evidence"] = ev == "com"


@given(parsers.re(r"^identidade (?P<base>[A-Z_]+)$"))
def _dado_identidade(sc: Estado, base: str) -> None:
    sc.kwargs["identity_basis"] = IdentityBasis[base]


@given(parsers.re(r"^publicado no domínio confirmado da empresa$"))
def _dado_publicado_confirmado(sc: Estado) -> None:
    sc.kwargs["published_on_company_domain"] = True


@given(parsers.re(r"^publicado com endereço de outro domínio$"))
def _dado_publicado_outro(sc: Estado) -> None:
    sc.kwargs["published_on_company_domain"] = False


@given(parsers.re(r"^sem publicação em site$"))
def _dado_sem_publicacao(sc: Estado) -> None:
    sc.kwargs["published_on_company_domain"] = False


@given(
    parsers.re(
        r"^verificação (?P<estado>ausente|[A-Z_]+)(?: (?P<validade>dentro da validade|vencida))?$"
    )
)
def _dado_verificacao(sc: Estado, estado: str, validade: str | None) -> None:
    if estado == "ausente":
        sc.kwargs["check_status"] = None
        sc.kwargs["check_expires_at"] = None
        return
    if sc.kwargs["contact_type"] is ContactType.EMAIL:
        sc.kwargs["check_status"] = EmailCheckStatus[estado]
    else:
        sc.kwargs["check_status"] = PhoneCheckStatus[estado]
    if validade == "dentro da validade":
        sc.kwargs["check_expires_at"] = NOW + timedelta(days=1)
    elif validade == "vencida":
        sc.kwargs["check_expires_at"] = NOW - timedelta(days=1)
    else:
        sc.kwargs["check_expires_at"] = None


@given(parsers.re(r"^departamento (?P<dep>[A-Z_]+) com confiança (?P<conf>\d+\.\d+)$"))
def _dado_departamento(sc: Estado, dep: str, conf: str) -> None:
    sc.kwargs["department"] = Department[dep]
    sc.kwargs["department_confidence"] = float(conf)


@given(parsers.re(r"^o contato tem cara de pessoa física$"))
def _dado_cara_de_pessoa(sc: Estado) -> None:
    sc.kwargs["looks_personal"] = True


@given(parsers.re(r"^o contato não tem cara de pessoa física$"))
def _dado_sem_cara_de_pessoa(sc: Estado) -> None:
    sc.kwargs["looks_personal"] = False


@given(parsers.re(r"^o contato está suprimido$"))
def _dado_suprimido(sc: Estado) -> None:
    sc.kwargs["suppressed"] = True


@given(
    parsers.re(r"^dois contatos idênticos, um com verificação DELIVERABLE e outro com CATCH_ALL$")
)
def _dado_par(sc: Estado) -> None:
    base = {
        **sc.kwargs,
        "contact_type": ContactType.EMAIL,
        "origin": ContactOrigin.SITE,
        "has_evidence": True,
        "check_expires_at": NOW + timedelta(days=1),
    }
    sc.pair = (
        ContactScoreInput(**{**base, "check_status": EmailCheckStatus.DELIVERABLE}),
        ContactScoreInput(**{**base, "check_status": EmailCheckStatus.CATCH_ALL}),
    )


# ---------- Quando ----------


@when(parsers.re(r"^o score é calculado$"))
def _quando_calcula(sc: Estado) -> None:
    entrada = _entrada(sc)
    sc.total = score_contact(entrada)
    sc.breakdown = score_breakdown(entrada)
    assert sc.total == sc.breakdown.total


@when(parsers.re(r"^o score é calculado para os dois$"))
def _quando_calcula_os_dois(sc: Estado) -> None:
    assert sc.pair is not None
    sc.pair_totals = (score_contact(sc.pair[0]), score_contact(sc.pair[1]))


@when(parsers.re(r"^o score é calculado 2 vezes com a mesma entrada$"))
def _quando_calcula_duas_vezes(sc: Estado) -> None:
    entrada = _entrada(sc)

    def socket_proibido(*args: Any, **kwargs: Any) -> None:
        sc.probes["socket"] += 1
        raise AssertionError("socket aberto durante o score")

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(socket, "socket", socket_proibido)
        for nome in CLOCK_FUNCTIONS:
            mp.setattr(time, nome, _contador(sc, getattr(time, nome)))
        primeiro = (score_contact(entrada), score_breakdown(entrada))
        segundo = (score_contact(entrada), score_breakdown(entrada))
    sc.total, sc.breakdown = primeiro
    sc.second = segundo


@when(parsers.re(r"^o score é calculado para todas as combinações válidas de entrada$"))
def _quando_varredura(sc: Estado) -> None:
    sc.report = sweep()


# ---------- Então ----------


@then(parsers.re(r"^o total é (?P<n>\d+)$"))
def _entao_total(sc: Estado, n: str) -> None:
    assert sc.total == int(n)


@then(
    parsers.re(
        r"^as parcelas são identidade (?P<i>\d+), publicação (?P<p>\d+), "
        r"entregabilidade (?P<e>\d+) e departamento (?P<d>\d+)$"
    )
)
def _entao_parcelas(sc: Estado, i: str, p: str, e: str, d: str) -> None:
    assert sc.breakdown is not None
    assert sc.breakdown.identity == int(i)
    assert sc.breakdown.publication == int(p)
    assert sc.breakdown.deliverability == int(e)
    assert sc.breakdown.department == int(d)


@then(parsers.re(r"^a versão do score é \"(?P<versao>[^\"]*)\"$"))
def _entao_versao(sc: Estado, versao: str) -> None:
    assert sc.breakdown is not None
    assert sc.breakdown.version == versao


@then(
    parsers.re(
        r"^a parcela de (?P<nome>identidade|publicação|entregabilidade|departamento) "
        r"é (?P<pontos>\d+)$"
    )
)
def _entao_parcela(sc: Estado, nome: str, pontos: str) -> None:
    assert sc.breakdown is not None
    assert getattr(sc.breakdown, PARCELAS[nome]) == int(pontos)


@then(parsers.re(r"^todas as parcelas são 0$"))
def _entao_parcelas_zero(sc: Estado) -> None:
    assert sc.breakdown is not None
    zeros = (
        sc.breakdown.identity,
        sc.breakdown.publication,
        sc.breakdown.deliverability,
        sc.breakdown.department,
    )
    assert zeros == (0, 0, 0, 0)


@then(parsers.re(r"^o motivo do zero é (?P<motivo>[A-Z_]+)$"))
def _entao_motivo(sc: Estado, motivo: str) -> None:
    assert sc.breakdown is not None
    assert sc.breakdown.zero_reason is ZeroReason[motivo]


@then(parsers.re(r"^o teto aplicado é (?P<teto>[A-Z_]+)$"))
def _entao_teto(sc: Estado, teto: str) -> None:
    assert sc.breakdown is not None
    assert sc.breakdown.cap is ScoreCap[teto]


@then(parsers.re(r"^o total do contato CATCH_ALL é menor que o do DELIVERABLE$"))
def _entao_catch_all_menor(sc: Estado) -> None:
    assert sc.pair_totals is not None
    deliverable, catch_all = sc.pair_totals
    assert catch_all < deliverable


@then(parsers.re(r"^os dois resultados são iguais$"))
def _entao_dois_iguais(sc: Estado) -> None:
    assert sc.second is not None
    assert sc.second == (sc.total, sc.breakdown)


@then(parsers.re(r"^nenhuma consulta ao banco foi feita$"))
def _entao_sem_banco(sc: Estado) -> None:
    assert sc.probes["socket"] == 0
    achados = _referencias((model_modulo, score_modulo), DB_PREFIXES)
    assert achados == []


@then(parsers.re(r"^nenhuma chamada de provedor foi feita$"))
def _entao_sem_provedor(sc: Estado) -> None:
    assert sc.probes["socket"] == 0
    achados = _referencias((model_modulo, score_modulo), PROVIDER_PREFIXES)
    assert achados == []


@then(parsers.re(r"^o relógio do sistema não foi lido$"))
def _entao_sem_relogio(sc: Estado) -> None:
    assert sc.probes["clock"] == 0
    fonte = inspect.getsource(score_modulo)
    assert not any(trecho in fonte for trecho in (".now(", ".utcnow(", ".today("))


@then(parsers.re(r"^todo total é um inteiro entre 0 e 100$"))
def _entao_total_faixa(sc: Estado) -> None:
    assert sc.report is not None
    assert sc.report.count == EXPECTED_COUNT
    assert not [v for v in sc.report.violations if v.startswith(("range:", "contact:"))], (
        sc.report.violations
    )


@then(parsers.re(r"^todo total sem motivo de zero e sem teto é a soma das quatro parcelas$"))
def _entao_total_soma(sc: Estado) -> None:
    assert sc.report is not None
    assert not [v for v in sc.report.violations if v.startswith("sum:")], sc.report.violations


@then(parsers.re(r"^o resultado contém apenas total, parcelas, motivo do zero, teto e versão$"))
def _entao_so_campos(sc: Estado) -> None:
    nomes = {f.name for f in dataclasses.fields(ContactScore)}
    assert nomes == {
        "total",
        "identity",
        "publication",
        "deliverability",
        "department",
        "zero_reason",
        "cap",
        "version",
    }
