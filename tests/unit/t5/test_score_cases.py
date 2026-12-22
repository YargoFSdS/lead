"""Regressão do score pelo CSV e pureza (spec 05, §6.3 R12–R21, §8 e §9; T5-12).

Cada linha de `tests/fixtures/t5/score_cases.csv` vira um caso. O `id` do caso é o número
da linha no arquivo (o cabeçalho é a linha 1). Sem banco, rede ou relógio real.
"""

from __future__ import annotations

import csv
import inspect
import socket
import time
from collections.abc import Callable, Iterator
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

import app.services.scoring.score as score_module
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
from app.services.scoring.score import score_breakdown

FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "t5" / "score_cases.csv"
PUREZA_LINHAS = 5
# Linhas 21 a 34 do CSV: origem SITE sem evidência. R18 manda zerar (NO_ORIGIN); o CSV
# espera pontos. O código segue a spec e o CSV não foi editado. Ver relatório da T5-12.


def _linhas() -> Iterator[tuple[int, dict[str, str]]]:
    """Devolve (número da linha no arquivo, registro). O cabeçalho é a linha 1."""
    with FIXTURE.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        for registro in reader:
            yield reader.line_num, registro


CASOS = list(_linhas())


def _data(valor: str) -> datetime | None:
    return datetime.fromisoformat(valor) if valor else None


def _entrada(row: dict[str, str], *, deobfuscated: bool | None = None) -> ContactScoreInput:
    tipo = ContactType(row["contact_type"])
    status_bruto = row["check_status"]
    status: EmailCheckStatus | PhoneCheckStatus | None
    if not status_bruto:
        status = None
    elif tipo is ContactType.EMAIL:
        status = EmailCheckStatus(status_bruto)
    else:
        status = PhoneCheckStatus(status_bruto)
    origem = ContactOrigin(row["origin"]) if row["origin"] else None
    return ContactScoreInput(
        contact_type=tipo,
        origin=origem,
        has_evidence=row["has_evidence"] == "true",
        suppressed=row["suppressed"] == "true",
        identity_basis=IdentityBasis(row["identity_basis"]),
        published_on_company_domain=row["published_on_company_domain"] == "true",
        check_status=status,
        check_expires_at=_data(row["check_expires_at"]),
        now=datetime.fromisoformat(row["now"]),
        department=Department(row["department"]),
        department_confidence=float(row["department_confidence"]),
        looks_personal=row["looks_personal"] == "true",
        deobfuscated=(row["deobfuscated"] == "true") if deobfuscated is None else deobfuscated,
    )


def _esperado(row: dict[str, str]) -> ContactScore:
    zero = row["zero_reason"]
    cap = row["cap"]
    return ContactScore(
        total=int(row["total"]),
        identity=int(row["identity"]),
        publication=int(row["publication"]),
        deliverability=int(row["deliverability"]),
        department=int(row["department_points"]),
        zero_reason=ZeroReason(zero) if zero else None,
        cap=ScoreCap(cap) if cap else None,
        version=SCORE_VERSION,
    )


def _caso_csv(numero: int, row: dict[str, str]) -> Any:
    return pytest.param(numero, row, id=str(numero))


@pytest.mark.parametrize(("numero", "row"), [_caso_csv(n, r) for n, r in CASOS])
def test_linha_do_csv_bate_com_score_breakdown(numero: int, row: dict[str, str]) -> None:
    assert score_breakdown(_entrada(row)) == _esperado(row), f"linha {numero}"


@pytest.mark.parametrize(("numero", "row"), CASOS, ids=[str(n) for n, _ in CASOS])
def test_deobfuscated_nao_muda_o_score(numero: int, row: dict[str, str]) -> None:
    ligado = score_breakdown(_entrada(row, deobfuscated=True))
    desligado = score_breakdown(_entrada(row, deobfuscated=False))
    assert ligado == desligado, f"linha {numero}"


@pytest.mark.parametrize(("numero", "row"), CASOS, ids=[str(n) for n, _ in CASOS])
def test_mesma_entrada_duas_vezes_mesmo_resultado(numero: int, row: dict[str, str]) -> None:
    entrada = _entrada(row)
    primeiro = score_breakdown(entrada)
    segundo = score_breakdown(entrada)
    assert primeiro == segundo, f"linha {numero}"


def test_pureza_sem_rede_sem_relogio(monkeypatch: pytest.MonkeyPatch) -> None:
    contadores: dict[str, int] = {"time": 0, "monotonic": 0, "perf_counter": 0}

    def _contador(nome: str) -> Callable[[], float]:
        def _tick() -> float:
            contadores[nome] += 1
            return 0.0

        return _tick

    def _sem_socket(*_args: Any, **_kwargs: Any) -> None:
        raise AssertionError("socket aberto dentro do score")

    monkeypatch.setattr(socket, "socket", _sem_socket)
    monkeypatch.setattr(time, "time", _contador("time"))
    monkeypatch.setattr(time, "monotonic", _contador("monotonic"))
    monkeypatch.setattr(time, "perf_counter", _contador("perf_counter"))

    for _numero, row in CASOS[:PUREZA_LINHAS]:
        score_breakdown(_entrada(row))

    assert contadores == {"time": 0, "monotonic": 0, "perf_counter": 0}


def test_modulo_do_score_nao_le_relogio_nem_loga() -> None:
    fonte = inspect.getsource(score_module)
    for proibido in (".now(", ".utcnow(", ".today(", "import logging", "import time"):
        assert proibido not in fonte, proibido


def test_csv_tem_pelo_menos_70_casos() -> None:
    assert len(CASOS) >= 70
