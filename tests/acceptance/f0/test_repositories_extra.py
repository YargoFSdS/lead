"""Testes [db] dos repositórios que vão além dos cenários (spec 00 §5.7); síncronos, com `run`."""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.constants import REJECTED_REPORT_MAX_ENTRIES
from app.domain.enums import ImportKind, ImportStatus
from app.repositories import imports as imports_repo
from app.repositories.models import ImportRow
from tests.conftest import TEST_NOW

SHA = hashlib.sha256(b"arquivo").hexdigest()


def _create(run: Callable[..., Any], s: AsyncSession, kind: ImportKind = ImportKind.COMPANIES):
    return run(imports_repo.create_import(s, kind=kind, filename="a.csv", sha256=SHA, now=TEST_NOW))


def test_create_import_idempotente(db_session: AsyncSession, run: Callable[..., Any]) -> None:
    first_id, created = _create(run, db_session)
    second_id, created_again = _create(run, db_session)
    assert created is True
    assert (second_id, created_again) == (first_id, False)
    row = run(imports_repo.get_import(db_session, first_id))
    assert row is not None
    assert row.status == ImportStatus.PROCESSING
    assert run(imports_repo.get_import_by_sha256(db_session, kind=ImportKind.COMPANIES, sha256=SHA))
    assert (
        run(
            imports_repo.get_import_by_sha256(
                db_session, kind=ImportKind.REVIEW_DECISIONS, sha256=SHA
            )
        )
        is None
    )
    other_id, other_created = _create(run, db_session, ImportKind.REVIEW_DECISIONS)
    assert other_created is True
    assert other_id != first_id


def test_reopen_import_zera_e_preserva_created_at(
    db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    import_id, _ = _create(run, db_session)
    run(
        imports_repo.finish_import(
            db_session,
            import_id,
            status=ImportStatus.COMPLETED,
            row_count=3,
            accepted_count=2,
            rejected_count=1,
            rejected_report=[{"line": 2, "reason": "IMPORT_X"}],
        )
    )
    run(imports_repo.reopen_import(db_session, import_id, filename="b.csv"))
    row = run(imports_repo.get_import(db_session, import_id))
    assert row is not None
    assert row.status == ImportStatus.PROCESSING
    assert (row.row_count, row.accepted_count, row.rejected_count) == (0, 0, 0)
    assert row.rejected_report == []
    assert row.filename == "b.csv"
    assert row.created_at == TEST_NOW


def _finish(run: Callable[..., Any], s: AsyncSession, import_id: Any, report: Any) -> None:
    run(
        imports_repo.finish_import(
            s,
            import_id,
            status=ImportStatus.FAILED,
            row_count=0,
            accepted_count=0,
            rejected_count=0,
            rejected_report=report,
        )
    )


def test_finish_import_aceita_erro_do_arquivo(
    db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    import_id, _ = _create(run, db_session)
    _finish(run, db_session, import_id, [{"line": 0, "reason": "IMPORT_X"}])
    row = run(imports_repo.get_import(db_session, import_id))
    assert isinstance(row, ImportRow)
    assert row.status == ImportStatus.FAILED
    assert row.rejected_report == [{"line": 0, "reason": "IMPORT_X"}]


@pytest.mark.parametrize(
    "entry",
    [
        {"line": 1, "reason": "IMPORT_X", "extra": 1},
        {"line": 1},
        {"line": -1, "reason": "IMPORT_X"},
        {"line": "1", "reason": "IMPORT_X"},
        {"line": True, "reason": "IMPORT_X"},
        {"line": 1, "reason": "minusculo"},
        {"line": 1, "reason": 7},
        {"line": 1, "reason": "A" * 65},
    ],
)
def test_finish_import_recusa_relatorio_invalido(
    db_session: AsyncSession, run: Callable[..., Any], entry: dict[str, Any]
) -> None:
    import_id, _ = _create(run, db_session)
    with pytest.raises(ValueError, match=r"relatório|`line`|`reason`"):
        _finish(run, db_session, import_id, [entry])


def test_finish_import_trunca_o_relatorio(
    db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    import_id, _ = _create(run, db_session)
    report = [{"line": i, "reason": "IMPORT_X"} for i in range(REJECTED_REPORT_MAX_ENTRIES + 1)]
    _finish(run, db_session, import_id, report)
    row = run(imports_repo.get_import(db_session, import_id))
    assert row is not None
    assert len(row.rejected_report) == REJECTED_REPORT_MAX_ENTRIES
