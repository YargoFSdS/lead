"""Montagem do roteador da API (spec 08, §5.1). Sem prefixo: `create_app` põe `/api/v1`."""

from __future__ import annotations

from fastapi import APIRouter, Request, Response

from app.api.errors import api_error
from app.api.route_class import ROUTE_FALLBACK, make_problem_route
from app.api.routes import exports, health, imports, jobs, privacy
from app.api.services import ApiServices
from app.domain.deps import Deps

HEALTH_TIMEOUT_SECONDS = 2.0

_ALL_METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS", "TRACE", "CONNECT"]


def build_router(deps: Deps) -> APIRouter:
    return build_router_with(deps, ApiServices())


def build_router_with(deps: Deps, services: ApiServices) -> APIRouter:
    router = APIRouter(route_class=make_problem_route(deps))
    health.register(router, deps, HEALTH_TIMEOUT_SECONDS)
    imports.register(router, deps, services)
    jobs.register(router, deps, services)
    exports.register(router, deps, services)
    privacy.register(router, deps, services)
    _register_fallback(router)
    return router


def _register_fallback(router: APIRouter) -> None:
    @router.api_route(
        "/{resto:path}",
        methods=_ALL_METHODS,
        include_in_schema=False,
        name=ROUTE_FALLBACK,
    )
    async def fallback(request: Request, resto: str) -> Response:
        path = "/" + resto
        for route in router.routes:
            if getattr(route, "name", None) == ROUTE_FALLBACK:
                continue
            regex = getattr(route, "path_regex", None)
            if regex is not None and regex.match(path):
                raise api_error("API_METHOD_NOT_ALLOWED")
        raise api_error("API_NOT_FOUND")
