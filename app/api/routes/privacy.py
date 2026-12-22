"""Rota de supressão (spec 08, §5.2 bloco 7, R23 a R25).

O valor enviado nunca é logado nem devolvido, nem em erro.
"""

from __future__ import annotations

from fastapi import APIRouter, Response

from app.api.errors import api_error, field_error
from app.api.schemas import SuppressionRequest, SuppressionResponse
from app.api.services import ApiServices
from app.domain.deps import Deps
from app.services.compliance.suppression import InvalidContactValue, suppress_contact


def register(router: APIRouter, deps: Deps, services: ApiServices) -> None:
    @router.post(
        "/privacy/suppressions",
        name="create_suppression",
        status_code=201,
        response_model=SuppressionResponse,
    )
    async def create_suppression(
        body: SuppressionRequest, response: Response
    ) -> SuppressionResponse:
        try:
            outcome = await suppress_contact(
                deps, contact_type=body.type, raw_value=body.value, reason=body.reason
            )
        except InvalidContactValue:
            raise api_error(
                "API_VALIDATION_ERROR",
                field_errors=[field_error(["body", "value"], "value_invalid", "Valor inválido")],
            ) from None
        if not outcome.created:
            response.status_code = 200
        return SuppressionResponse(
            type=body.type,
            status="SUPPRESSED",
            already_suppressed=not outcome.created,
            deleted_contacts=outcome.contacts_deleted,
            deleted_checks=outcome.checks_deleted,
            deleted_evidence=outcome.evidence_deleted,
            redacted_evidence=outcome.evidence_redacted,
        )
