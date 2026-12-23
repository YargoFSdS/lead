"""Esqueleto da T8 (plano T8-01): stubs levantam `NotImplementedError("T8: …")`.

Sem banco e sem rede: os dublês de `_dubles.py` substituem a sessão e os provedores.
"""

from __future__ import annotations

from app.api.post_import import after_companies_import
from app.api.router import build_router
from app.api.services import ApiServices
from app.services.export.contacts import (
    ContactExportFilters,
    ExportStats,
)
from app.services.ingestion.importer import import_companies, import_review_decisions
from app.services.scoring.score import score_contact
from app.worker.estimate import estimate_job
from app.worker.job_state import cancel_job
from tests.unit.t8._dubles import make_deps


def test_build_router_continua_com_a_rota_health() -> None:
    caminhos = {getattr(rota, "path", None) for rota in build_router(make_deps()).routes}

    assert "/health" in caminhos


def test_api_services_padrao_aponta_para_as_funcoes_dos_caminhos_fixos() -> None:
    services = ApiServices()

    assert services.import_companies is import_companies
    assert services.import_review_decisions is import_review_decisions
    assert services.estimate_job is estimate_job
    assert services.cancel_job is cancel_job
    assert services.score_contact is score_contact
    assert services.after_companies_import is after_companies_import


def test_filtros_de_exportacao_tem_os_padroes_da_spec() -> None:
    filtros = ContactExportFilters()

    assert filtros.import_id is None
    assert filtros.types is None
    assert filtros.departments is None
    assert filtros.min_score == 0
    assert filtros.include_invalid is False
    assert filtros.origins is None
    assert filtros.include_personal is True


def test_estatisticas_de_exportacao_comecam_zeradas() -> None:
    stats = ExportStats()

    assert stats.rows == 0
    assert stats.excluded == {}
