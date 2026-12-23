"""Candidatos conhecidos, frescor e pré-checagem da decisão (spec 03, R2, R3, R5)."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.domain.enums import (
    DecidedBy,
    DomainLinkKind,
    DomainLinkStatus,
    DomainSource,
    EmailDomainKind,
)
from app.services.domain_discovery.candidates import (
    Candidate,
    KnownCandidate,
    collect_known,
    is_decision_fresh,
    precheck,
)
from app.services.domain_discovery.constants import RULE_VERSION
from app.services.domain_discovery.views import LinkView, RegistryView

NOW = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)
TTL_DAYS = 90
FREE_FQDN = "correio-gratis.example"


def _no_free(fqdn: str) -> bool:
    return False


def _free(fqdn: str) -> bool:
    return fqdn == FREE_FQDN


def _link(
    fqdn: str,
    source: DomainSource,
    kind: DomainLinkKind,
    *,
    status: DomainLinkStatus = DomainLinkStatus.CANDIDATE,
    decided_by: DecidedBy | None = None,
    rule_version: str | None = None,
    checked_at: datetime | None = None,
) -> LinkView:
    return LinkView(
        link_id=uuid4(),
        domain_id=uuid4(),
        fqdn=fqdn,
        kind=kind,
        source=source,
        status=status,
        decided_by=decided_by,
        rule_version=rule_version,
        checked_at=checked_at,
        created_at=NOW,
        reasons=(),
        domain_is_shared=False,
    )


def _registry(domain: str | None, kind: EmailDomainKind | None) -> RegistryView:
    return RegistryView(email_domain=domain, email_domain_kind=kind, email_domain_root_count=None)


def test_ordem_das_origens_informed_import_email_e_registry() -> None:
    links = [
        _link("importado.example", DomainSource.IMPORT_EMAIL, DomainLinkKind.EMAIL),
        _link("site.example", DomainSource.INFORMED, DomainLinkKind.WEBSITE),
    ]

    result = collect_known(links, ["lista.example"], None, is_free_email=_no_free)

    assert [c.candidate.source for c in result] == [
        DomainSource.INFORMED,
        DomainSource.IMPORT_EMAIL,
        DomainSource.REGISTRY_EMAIL,
    ]


def test_vinculo_candidate_de_informed_e_import_email_entra_como_candidato() -> None:
    links = [
        _link("site.example", DomainSource.INFORMED, DomainLinkKind.WEBSITE),
        _link("importado.example", DomainSource.IMPORT_EMAIL, DomainLinkKind.EMAIL),
    ]

    result = collect_known(links, [], None, is_free_email=_no_free)

    assert result == [
        KnownCandidate(
            candidate=Candidate("site.example", DomainSource.INFORMED, DomainLinkKind.WEBSITE),
            also_kinds=(),
        ),
        KnownCandidate(
            candidate=Candidate(
                "importado.example", DomainSource.IMPORT_EMAIL, DomainLinkKind.EMAIL
            ),
            also_kinds=(),
        ),
    ]


def test_mesmo_fqdn_em_informed_e_import_email_vira_um_candidato_com_tipo_extra() -> None:
    links = [
        _link("mesmo.example", DomainSource.INFORMED, DomainLinkKind.WEBSITE),
        _link("mesmo.example", DomainSource.IMPORT_EMAIL, DomainLinkKind.EMAIL),
    ]

    result = collect_known(links, [], None, is_free_email=_no_free)

    assert result == [
        KnownCandidate(
            candidate=Candidate("mesmo.example", DomainSource.INFORMED, DomainLinkKind.WEBSITE),
            also_kinds=(DomainLinkKind.EMAIL,),
        )
    ]


def test_provedor_gratuito_em_contato_some() -> None:
    result = collect_known([], [FREE_FQDN], None, is_free_email=_free)

    assert result == []


def test_vinculo_candidate_de_provedor_gratuito_e_ignorado() -> None:
    links = [_link(FREE_FQDN, DomainSource.IMPORT_EMAIL, DomainLinkKind.EMAIL)]

    result = collect_known(links, [], None, is_free_email=_free)

    assert result == []


def test_cadastro_nao_corporate_vence_o_contato_do_mesmo_dominio() -> None:
    registry = _registry("x.example", EmailDomainKind.SHARED)

    result = collect_known([], ["x.example"], registry, is_free_email=_no_free)

    assert result == []


def test_mesmo_dominio_de_contato_e_cadastro_corporate_vira_um_candidato() -> None:
    registry = _registry("exemplo-lista.example", EmailDomainKind.CORPORATE)

    result = collect_known([], ["exemplo-lista.example"], registry, is_free_email=_no_free)

    assert result == [
        KnownCandidate(
            candidate=Candidate(
                "exemplo-lista.example", DomainSource.REGISTRY_EMAIL, DomainLinkKind.EMAIL
            ),
            also_kinds=(),
        )
    ]


def test_dominio_de_contato_registry_vira_candidato_email() -> None:
    result = collect_known([], ["exemplo-lista.example"], None, is_free_email=_no_free)

    assert result == [
        KnownCandidate(
            candidate=Candidate(
                "exemplo-lista.example", DomainSource.REGISTRY_EMAIL, DomainLinkKind.EMAIL
            ),
            also_kinds=(),
        )
    ]


def test_dois_dominios_de_contato_em_ordem_alfabetica_depois_de_informed() -> None:
    links = [_link("site.example", DomainSource.INFORMED, DomainLinkKind.WEBSITE)]

    result = collect_known(links, ["zeta.example", "alfa.example"], None, is_free_email=_no_free)

    assert [c.candidate.fqdn for c in result] == [
        "site.example",
        "alfa.example",
        "zeta.example",
    ]
    assert [c.candidate.source for c in result] == [
        DomainSource.INFORMED,
        DomainSource.REGISTRY_EMAIL,
        DomainSource.REGISTRY_EMAIL,
    ]


def test_cadastro_corporate_sem_contato_entra_como_candidato() -> None:
    registry = _registry("cadastro.example", EmailDomainKind.CORPORATE)

    result = collect_known([], [], registry, is_free_email=_no_free)

    assert [c.candidate.fqdn for c in result] == ["cadastro.example"]


def test_vinculo_decidido_por_humano_nao_vira_candidato() -> None:
    links = [
        _link(
            "humano.example",
            DomainSource.INFORMED,
            DomainLinkKind.WEBSITE,
            status=DomainLinkStatus.CONFIRMED,
            decided_by=DecidedBy.HUMAN,
            rule_version=RULE_VERSION,
            checked_at=NOW,
        )
    ]

    result = collect_known(links, [], None, is_free_email=_no_free)

    assert result == []


def test_vinculo_de_origem_heuristica_nao_entra_na_camada_conhecida() -> None:
    links = [_link("heuristica.example", DomainSource.HEURISTIC, DomainLinkKind.WEBSITE)]

    result = collect_known(links, [], None, is_free_email=_no_free)

    assert result == []


@pytest.mark.parametrize(
    ("checked_at", "rule_version", "expected"),
    [
        (NOW - timedelta(days=10), RULE_VERSION, True),
        (NOW - timedelta(days=10), "t3-rules-0", False),
        (NOW - timedelta(days=91), RULE_VERSION, False),
        (NOW - timedelta(days=90), RULE_VERSION, False),
        (NOW - timedelta(days=90) + timedelta(seconds=1), RULE_VERSION, True),
        (None, RULE_VERSION, False),
    ],
)
def test_is_decision_fresh_tabela_da_reavaliacao(
    checked_at: datetime | None, rule_version: str, expected: bool
) -> None:
    link = _link(
        "fresco.example",
        DomainSource.INFORMED,
        DomainLinkKind.WEBSITE,
        status=DomainLinkStatus.REJECTED,
        decided_by=DecidedBy.RULE,
        rule_version=rule_version,
        checked_at=checked_at,
    )

    result = is_decision_fresh(link, now=NOW, rule_version=RULE_VERSION, ttl_days=TTL_DAYS)

    assert result is expected


def test_is_decision_fresh_candidate_sem_checagem_nao_e_fresco() -> None:
    link = _link("nunca.example", DomainSource.INFORMED, DomainLinkKind.WEBSITE)

    result = is_decision_fresh(link, now=NOW, rule_version=RULE_VERSION, ttl_days=TTL_DAYS)

    assert result is False


def test_precheck_sem_vinculo_avalia() -> None:
    assert precheck(None, now=NOW, rule_version=RULE_VERSION, ttl_days=TTL_DAYS) == "EVALUATE"


def test_precheck_decisao_humana_devolve_human() -> None:
    link = _link(
        "humano.example",
        DomainSource.INFORMED,
        DomainLinkKind.WEBSITE,
        status=DomainLinkStatus.REJECTED,
        decided_by=DecidedBy.HUMAN,
        rule_version=RULE_VERSION,
        checked_at=NOW,
    )

    assert precheck(link, now=NOW, rule_version=RULE_VERSION, ttl_days=TTL_DAYS) == "HUMAN"


def test_precheck_decisao_fresca_devolve_fresh() -> None:
    link = _link(
        "fresco.example",
        DomainSource.INFORMED,
        DomainLinkKind.WEBSITE,
        status=DomainLinkStatus.CONFIRMED,
        decided_by=DecidedBy.RULE,
        rule_version=RULE_VERSION,
        checked_at=NOW - timedelta(days=1),
    )

    assert precheck(link, now=NOW, rule_version=RULE_VERSION, ttl_days=TTL_DAYS) == "FRESH"


def test_precheck_candidate_avalia() -> None:
    link = _link("candidato.example", DomainSource.INFORMED, DomainLinkKind.WEBSITE)

    assert precheck(link, now=NOW, rule_version=RULE_VERSION, ttl_days=TTL_DAYS) == "EVALUATE"
