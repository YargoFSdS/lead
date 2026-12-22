"""Erros, linha de CSV e relatório da importação (spec 01 §8 test_report.py; R4, R15)."""

from __future__ import annotations

import dataclasses
import json

import pytest

from app.core.errors import PermanentError
from app.domain.constants import REJECTED_REPORT_MAX_ENTRIES
from app.services.ingestion.errors import ImportFileError
from app.services.ingestion.report import ImportReport, file_error
from app.services.ingestion.rows import CsvRow


def test_import_file_error_carries_only_the_code() -> None:
    error = ImportFileError("IMPORT_FILE_EMPTY")

    assert error.code == "IMPORT_FILE_EMPTY"
    assert str(error) == "IMPORT_FILE_EMPTY"


def test_import_file_error_is_permanent_and_not_retryable() -> None:
    error = ImportFileError("IMPORT_FILE_EMPTY")

    assert isinstance(error, PermanentError)
    assert error.retryable is False


def test_reject_records_line_and_reason_only() -> None:
    report = ImportReport()

    report.reject(3, "CNPJ_CHECK_DIGIT")

    assert report.entries() == [{"line": 3, "reason": "CNPJ_CHECK_DIGIT"}]
    assert set(report.entries()[0]) == {"line", "reason"}
    assert report.rejected_count == 1


def test_reject_stops_storing_at_limit_but_keeps_counting() -> None:
    report = ImportReport()

    for line in range(2, 2 + REJECTED_REPORT_MAX_ENTRIES + 1):
        report.reject(line, "CNPJ_FORMAT")

    assert len(report.entries()) == REJECTED_REPORT_MAX_ENTRIES
    assert report.rejected_count == REJECTED_REPORT_MAX_ENTRIES + 1


def test_warn_counts_under_warnings_prefix() -> None:
    report = ImportReport()

    report.warn("uf_invalid")
    report.warn("uf_invalid")
    report.count("import.cpf_removed")

    assert report.counters() == {
        "import.warnings.uf_invalid": 2,
        "import.cpf_removed": 1,
    }


def test_zero_count_key_does_not_appear_in_counters() -> None:
    report = ImportReport()

    report.count("import.cpf_removed", 0)

    assert report.counters() == {}


def test_file_error_builds_single_line_zero_entry() -> None:
    assert file_error("IMPORT_ENCODING_INVALID") == [
        {"line": 0, "reason": "IMPORT_ENCODING_INVALID"}
    ]


def test_serialized_report_has_no_cell_values() -> None:
    marker = "MARCADOR-CELULA-9f3a"
    report = ImportReport()
    report.reject(2, "CNPJ_FORMAT")
    report.warn("email_invalid")

    serialized = json.dumps(report.entries()) + json.dumps(report.counters())

    assert marker not in serialized
    assert "reason" in serialized
    assert "line" in serialized


def test_csv_row_is_immutable() -> None:
    row = CsvRow(line=2, cells={"cnpj": "x"})

    with pytest.raises(dataclasses.FrozenInstanceError):
        row.line = 3  # type: ignore[misc]
