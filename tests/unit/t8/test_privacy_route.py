"""Rota de supressão (spec 08, §5.2 bloco 7, R23 a R25): aplicação mínima, serviço dublê."""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from fastapi import APIRouter, FastAPI

from app.api.route_class import make_problem_route
from app.api.routes import privacy
from app.api.services import ApiServices
from app.core.settings import Settings
from app.domain.enums import ContactType, SuppressionReason
from app.repositories.types import SuppressionOutcome
from app.services.compliance.suppression import InvalidContactValue
from tests.unit.t8._dubles import make_deps

CHAVE = "chave-de-teste-0123456789abcdef0123"
VALOR = "contato@empresa-alfa.example"
H = {"X-API-Key": CHAVE}
CORPO = {"type": "EMAIL", "value": VALOR, "reason": "OPPOSITION"}


def _outcome(created: bool) -> SuppressionOutcome:
    return SuppressionOutcome(
        created=created,
        contacts_deleted=1,
        checks_deleted=2,
        evidence_deleted=3,
        evidence_redacted=4,
    )


def _client() -> httpx.AsyncClient:
    settings = Settings(_env_file=None, api_key=CHAVE)  # type: ignore[arg-type]
    deps = make_deps(settings=settings)
    router = APIRouter(route_class=make_problem_route(deps))
    privacy.register(router, deps, ApiServices())
    app = FastAPI()
    app.include_router(router, prefix="/api/v1")
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    return httpx.AsyncClient(transport=transport, base_url="http://t/api/v1")


def _troca(monkeypatch: pytest.MonkeyPatch, resultado: Any) -> list[dict[str, Any]]:
    chamadas: list[dict[str, Any]] = []

    async def falso(deps: Any, **kwargs: Any) -> SuppressionOutcome:
        chamadas.append(kwargs)
        if isinstance(resultado, BaseException):
            raise resultado
        return resultado  # type: ignore[no-any-return]

    monkeypatch.setattr(privacy, "suppress_contact", falso)
    return chamadas


@pytest.mark.parametrize(("created", "status"), [(True, 201), (False, 200)])
async def test_status_e_contadores(
    monkeypatch: pytest.MonkeyPatch, created: bool, status: int
) -> None:
    chamadas = _troca(monkeypatch, _outcome(created))
    r = await _client().post("/privacy/suppressions", json=CORPO, headers=H)
    assert r.status_code == status
    assert r.json() == {
        "type": "EMAIL",
        "status": "SUPPRESSED",
        "already_suppressed": not created,
        "deleted_contacts": 1,
        "deleted_checks": 2,
        "deleted_evidence": 3,
        "redacted_evidence": 4,
    }
    assert chamadas == [
        {
            "contact_type": ContactType.EMAIL,
            "raw_value": VALOR,
            "reason": SuppressionReason.OPPOSITION,
        }
    ]
    assert VALOR not in r.text


async def test_valor_invalido_422_sem_eco(monkeypatch: pytest.MonkeyPatch) -> None:
    _troca(monkeypatch, InvalidContactValue())
    r = await _client().post("/privacy/suppressions", json=CORPO, headers=H)
    assert r.status_code == 422
    corpo = r.json()
    assert corpo["code"] == "API_VALIDATION_ERROR"
    assert corpo["errors"][0]["loc"] == ["body", "value"]
    assert VALOR not in r.text


async def test_motivo_invalido_nao_ecoa_valor(monkeypatch: pytest.MonkeyPatch) -> None:
    chamadas = _troca(monkeypatch, _outcome(True))
    corpo = {**CORPO, "reason": "MOTIVO_INEXISTENTE"}
    r = await _client().post("/privacy/suppressions", json=corpo, headers=H)
    assert r.status_code == 422
    assert r.json()["errors"][0]["loc"] == ["body", "reason"]
    assert VALOR not in r.text
    assert chamadas == []


@pytest.mark.parametrize("corpo", [b"\xff\xfe{", b"[" * 60000])
async def test_corpo_ilegivel_vira_400_malformada(corpo: bytes) -> None:
    async with _client() as client:
        r = await client.post(
            "/privacy/suppressions",
            content=corpo,
            headers={**H, "Content-Type": "application/json"},
        )
    assert r.status_code == 400
    assert r.json()["code"] == "API_MALFORMED_REQUEST"
