"""Forma da fixture tests/fixtures/t5/score_cases.csv (T5-06; spec 05 §9, §6.3 e §7.2).

Só confere a forma e a coerência interna das linhas. Não chama `score_contact`
nem `score_breakdown`: o valor esperado de cada linha foi digitado à mão.
"""

from __future__ import annotations

import csv
from datetime import datetime
from pathlib import Path

from app.domain.enums import ContactOrigin, EmailCheckStatus, PhoneCheckStatus

FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "t5" / "score_cases.csv"

HEADER = (
    "contact_type,origin,has_evidence,suppressed,identity_basis,"
    "published_on_company_domain,check_status,check_expires_at,now,department,"
    "department_confidence,looks_personal,deobfuscated,total,identity,publication,"
    "deliverability,department_points,zero_reason,cap"
)
NOW = "2026-12-21T12:00:00+00:00"
BOOLEANS = (
    "has_evidence",
    "suppressed",
    "published_on_company_domain",
    "looks_personal",
    "deobfuscated",
)
ZERO_REASONS = {"", "SUPPRESSED", "NO_ORIGIN"}
CAPS = {"", "INVALID_CHECK"}


def _rows() -> list[dict[str, str]]:
    with FIXTURE.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _header_line() -> str:
    with FIXTURE.open(encoding="utf-8", newline="") as handle:
        return handle.readline().rstrip("\r\n")


def _as_int(row: dict[str, str], name: str) -> int:
    return int(row[name])


def test_cabecalho_exato() -> None:
    assert _header_line() == HEADER


def test_tamanho_minimo_e_recortes_obrigatorios() -> None:
    rows = _rows()
    assert len(rows) >= 70
    assert sum(1 for r in rows if r["origin"] == "REGISTRY") >= 8
    assert sum(1 for r in rows if r["looks_personal"] == "true") >= 8


def test_booleanos_so_true_ou_false() -> None:
    for row in _rows():
        for name in BOOLEANS:
            assert row[name] in {"true", "false"}, (name, row)


def test_origem_vazia_ou_valor_valido() -> None:
    valid = {origin.value for origin in ContactOrigin}
    for row in _rows():
        assert row["origin"] == "" or row["origin"] in valid, row


def test_check_status_valido_para_o_tipo_da_linha() -> None:
    email = {status.value for status in EmailCheckStatus}
    phone = {status.value for status in PhoneCheckStatus}
    for row in _rows():
        status = row["check_status"]
        if row["contact_type"] == "EMAIL":
            assert status == "" or status in email, row
        else:
            assert row["contact_type"] == "PHONE", row
            assert status == "" or status in phone, row


def test_agora_fixo_e_validade_iso_com_fuso() -> None:
    for row in _rows():
        assert row["now"] == NOW, row
        expires = row["check_expires_at"]
        if expires:
            parsed = datetime.fromisoformat(expires)
            assert parsed.tzinfo is not None, row


def test_parcelas_e_total_dentro_das_faixas() -> None:
    for row in _rows():
        total = _as_int(row, "total")
        assert 0 <= total <= 100, row
        assert 0 <= _as_int(row, "identity") <= 30, row
        assert 0 <= _as_int(row, "publication") <= 30, row
        assert 0 <= _as_int(row, "deliverability") <= 25, row
        assert 0 <= _as_int(row, "department_points") <= 15, row
        assert row["zero_reason"] in ZERO_REASONS, row
        assert row["cap"] in CAPS, row


def test_coerencia_interna_do_total() -> None:
    for row in _rows():
        parts = sum(
            _as_int(row, name)
            for name in ("identity", "publication", "deliverability", "department_points")
        )
        total = _as_int(row, "total")
        if row["zero_reason"]:
            assert total == 0, row
            assert all(
                _as_int(row, n) == 0
                for n in ("identity", "publication", "deliverability", "department_points")
            ), row
        elif row["cap"]:
            assert total == min(parts, 25), row
        else:
            assert total == parts, row
