"""T8-25: `apply_decisions` (R21 linhas 7 a 12, R22), sem banco: repositório trocado por dublê."""

from __future__ import annotations

import logging
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest

from app.domain.enums import DecidedBy, DomainLinkKind, DomainLinkStatus, DomainSource
from app.domain.models import ReviewDecisionReport, ReviewDecisionRow
from app.repositories import company_domains as links_repo
from app.repositories.types import LinkDecision
from app.services.review import applier, decisions
from app.services.review.applier import apply_decisions
from tests.unit.t8._dubles import NOW

CD = [UUID(int=i + 1) for i in range(5)]
COMPANY = UUID(int=100)
DOMAIN = UUID(int=200)
S = DomainLinkStatus
H, R, L = DecidedBy.HUMAN, DecidedBy.RULE, DecidedBy.LLM


class SpySession:
    def __init__(self) -> None:
        self.calls: list[str] = []

    async def commit(self) -> None:
        self.calls.append("commit")

    async def rollback(self) -> None:
        self.calls.append("rollback")

    async def begin(self) -> None:
        self.calls.append("begin")


def link(
    cd: UUID,
    status: DomainLinkStatus,
    by: DecidedBy | None,
    *,
    company: UUID = COMPANY,
    domain: UUID = DOMAIN,
    reasons: tuple[str, ...] = ("name_match",),
) -> Any:
    return SimpleNamespace(
        id=cd,
        company_id=company,
        domain_id=domain,
        status=status,
        decided_by=by,
        kind=DomainLinkKind.WEBSITE,
        source=DomainSource.SEARCH,
        inherited=False,
        confidence=0.75,
        reasons=list(reasons),
    )


class Repo:
    def __init__(
        self, links: dict[UUID, Any], *, shared: bool = False, decide: bool = True
    ) -> None:
        self.links = links
        self.shared = shared
        self.decide = decide
        self.reads: list[UUID] = []
        self.decided: list[LinkDecision] = []
        self.decide_kwargs: list[dict[str, Any]] = []
        self.recomputed: list[tuple[UUID, bool]] = []
        self.shared_reads = 0

    async def get_link_by_id(self, session: Any, cd: UUID, **kwargs: Any) -> Any:
        assert not kwargs.get("for_update"), "for_update proibido (D8-2)"
        self.reads.append(cd)
        return self.links.get(cd)

    async def decide_link(self, session: Any, data: LinkDecision, *, now: Any) -> bool:
        self.decided.append(data)
        return self.decide

    async def recompute(self, session: Any, company_id: UUID, *, now: Any, force: bool) -> None:
        self.recomputed.append((company_id, force))

    async def is_shared(self, session: Any, domain_id: UUID) -> bool:
        self.shared_reads += 1
        return self.shared


@pytest.fixture
def install(monkeypatch: pytest.MonkeyPatch) -> Any:
    def _install(repo: Repo) -> Repo:
        monkeypatch.setattr(links_repo, "get_link_by_id", repo.get_link_by_id)
        monkeypatch.setattr(links_repo, "decide_link", repo.decide_link)
        monkeypatch.setattr(links_repo, "recompute_company_domain_state", repo.recompute)
        monkeypatch.setattr(applier, "_read_is_shared", repo.is_shared)
        return repo

    return _install


def row(line: int, cd: UUID, decision: str, note: str | None = None) -> ReviewDecisionRow:
    return ReviewDecisionRow(line=line, company_domain_id=str(cd), decision_raw=decision, note=note)


CASES = [
    pytest.param(None, "CONFIRMAR", False, "rejected", "REVIEW_LINK_NOT_FOUND", id="inexistente"),
    pytest.param((S.CONFIRMED, H), "CONFIRMAR", False, "unchanged", None, id="humano-igual-conf"),
    pytest.param((S.REJECTED, H), "REJEITAR", False, "unchanged", None, id="humano-igual-rej"),
    pytest.param((S.CONFIRMED, H), "REJEITAR", False, "applied", None, id="humano-corrige-rej"),
    pytest.param((S.REJECTED, H), "CONFIRMAR", False, "applied", None, id="humano-corrige-conf"),
    pytest.param(
        (S.CANDIDATE, None), "CONFIRMAR", False, "rejected", "REVIEW_NOT_IN_REVIEW", id="cand"
    ),
    pytest.param(
        (S.CONFIRMED, R), "REJEITAR", False, "rejected", "REVIEW_NOT_IN_REVIEW", id="conf-rule"
    ),
    pytest.param(
        (S.REJECTED, R), "CONFIRMAR", False, "rejected", "REVIEW_NOT_IN_REVIEW", id="rej-rule"
    ),
    pytest.param(
        (S.CONFIRMED, L), "REJEITAR", False, "rejected", "REVIEW_NOT_IN_REVIEW", id="conf-llm"
    ),
    pytest.param(
        (S.REJECTED, L), "CONFIRMAR", False, "rejected", "REVIEW_NOT_IN_REVIEW", id="rej-llm"
    ),
    pytest.param(
        (S.REVIEW_REQUIRED, R),
        "CONFIRMAR",
        True,
        "rejected",
        "REVIEW_SHARED_DOMAIN",
        id="conf-shared",
    ),
    pytest.param((S.REVIEW_REQUIRED, R), "REJEITAR", True, "applied", None, id="rej-shared"),
    pytest.param((S.REVIEW_REQUIRED, R), "CONFIRMAR", False, "applied", None, id="review-conf"),
    pytest.param((S.REVIEW_REQUIRED, None), "REJEITAR", False, "applied", None, id="review-rej"),
]


@pytest.mark.parametrize(("state", "decision", "shared", "result", "reason"), CASES)
async def test_tabela_r21(
    install: Any,
    state: tuple[DomainLinkStatus, DecidedBy | None] | None,
    decision: str,
    shared: bool,
    result: str,
    reason: str | None,
) -> None:
    links = {} if state is None else {CD[0]: link(CD[0], *state)}
    repo = install(Repo(links, shared=shared))

    report = await apply_decisions(SpySession(), [row(2, CD[0], decision)], now=NOW)  # type: ignore[arg-type]

    outcome = report.outcomes[0]
    assert (outcome.line, outcome.result, outcome.reason) == (2, result, reason)
    assert len(repo.decided) == (1 if result == "applied" else 0)
    assert len(repo.recomputed) == (1 if result == "applied" else 0)


async def test_decide_link_recebe_dados_do_vinculo(install: Any) -> None:
    repo = install(Repo({CD[0]: link(CD[0], S.REVIEW_REQUIRED, R)}))

    await apply_decisions(SpySession(), [row(2, CD[0], "confirmar", "ok\nbom")], now=NOW)  # type: ignore[arg-type]

    d = repo.decided[0]
    assert d.decided_by == DecidedBy.HUMAN
    assert d.rule_version == "manual-v1"
    assert d.status == S.CONFIRMED
    assert (d.company_id, d.domain_id) == (COMPANY, DOMAIN)
    assert (d.kind, d.source, d.inherited, d.confidence) == (
        DomainLinkKind.WEBSITE,
        DomainSource.SEARCH,
        False,
        0.75,
    )
    assert d.reasons == ("name_match", "manual_review", "manual_note: ok bom")
    assert repo.recomputed == [(COMPANY, True)]


async def test_sessao_sem_commit_rollback_begin(install: Any) -> None:
    install(Repo({CD[0]: link(CD[0], S.REVIEW_REQUIRED, R)}))
    session = SpySession()

    await apply_decisions(session, [row(2, CD[0], "CONFIRMAR")], now=NOW)  # type: ignore[arg-type]

    assert session.calls == []


async def test_grava_em_ordem_crescente_e_relata_na_ordem_do_arquivo(install: Any) -> None:
    companies = {CD[0]: UUID(int=30), CD[1]: UUID(int=20), CD[2]: UUID(int=10)}
    links = {cd: link(cd, S.REVIEW_REQUIRED, R, company=comp) for cd, comp in companies.items()}
    repo = install(Repo(links))
    rows = [row(2, CD[0], "CONFIRMAR"), row(3, CD[1], "CONFIRMAR"), row(4, CD[2], "REJEITAR")]

    report = await apply_decisions(SpySession(), rows, now=NOW)  # type: ignore[arg-type]

    assert [d.company_id for d in repo.decided] == [UUID(int=10), UUID(int=20), UUID(int=30)]
    assert repo.reads == [CD[0], CD[1], CD[2]]
    assert [o.line for o in report.outcomes] == [2, 3, 4]
    assert all(o.result == "applied" for o in report.outcomes)


async def test_decide_link_falso_vira_rejected_sem_recompute(install: Any) -> None:
    repo = install(Repo({CD[0]: link(CD[0], S.REVIEW_REQUIRED, R)}, decide=False))

    report = await apply_decisions(SpySession(), [row(2, CD[0], "CONFIRMAR")], now=NOW)  # type: ignore[arg-type]

    assert report.outcomes[0].result == "rejected"
    assert report.outcomes[0].reason == "REVIEW_NOT_IN_REVIEW"
    assert (report.applied, report.rejected) == (0, 1)
    assert repo.recomputed == []


async def test_contagens_e_prevalidacao(install: Any) -> None:
    links = {
        CD[0]: link(CD[0], S.REVIEW_REQUIRED, R),
        CD[1]: link(CD[1], S.CONFIRMED, H),
    }
    repo = install(Repo(links))
    rows = [
        row(2, CD[0], "CONFIRMAR"),
        row(3, CD[1], "CONFIRMAR"),
        row(4, CD[2], ""),
        row(5, CD[3], "TALVEZ"),
    ]

    report = await apply_decisions(SpySession(), rows, now=NOW)  # type: ignore[arg-type]

    assert (report.applied, report.unchanged, report.skipped, report.rejected) == (1, 1, 1, 1)
    assert [o.result for o in report.outcomes] == ["applied", "unchanged", "skipped", "rejected"]
    assert len(repo.recomputed) == 1
    assert repo.reads == [CD[0], CD[1]]


async def test_rows_vazio(install: Any) -> None:
    repo = install(Repo({}))

    report = await apply_decisions(SpySession(), [], now=NOW)  # type: ignore[arg-type]

    assert (report.applied, report.unchanged, report.skipped, report.rejected) == (0, 0, 0, 0)
    assert report.outcomes == ()
    assert repo.reads == []
    assert repo.shared_reads == 0


async def test_log_sem_nota(install: Any, caplog: pytest.LogCaptureFixture) -> None:
    install(Repo({CD[0]: link(CD[0], S.REVIEW_REQUIRED, R)}))

    with caplog.at_level(logging.DEBUG):
        await apply_decisions(
            SpySession(),  # type: ignore[arg-type]
            [row(2, CD[0], "CONFIRMAR", "segredo-da-nota")],
            now=NOW,
        )

    records = [r for r in caplog.records if r.getMessage() == "review.decisions_applied"]
    assert len(records) == 1
    rec = records[0]
    assert (rec.applied, rec.unchanged, rec.skipped, rec.rejected) == (1, 0, 0, 0)  # type: ignore[attr-defined]
    assert "segredo-da-nota" not in caplog.text


async def test_apply_review_decisions_delega_a_apply_decisions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sentinela = ReviewDecisionReport(applied=1, unchanged=0, skipped=0, rejected=0, outcomes=())
    chamadas: list[tuple[Any, Any, Any]] = []

    async def espiao(session: Any, rows: Any, *, now: Any) -> ReviewDecisionReport:
        chamadas.append((session, rows, now))
        return sentinela

    monkeypatch.setattr(decisions, "apply_decisions", espiao)
    sessao = SpySession()
    linhas: tuple[ReviewDecisionRow, ...] = ()

    resultado = await decisions.apply_review_decisions(sessao, linhas, now=NOW)  # type: ignore[arg-type]

    assert resultado is sentinela
    assert chamadas == [(sessao, linhas, NOW)]
