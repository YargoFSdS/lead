"""Composição das dependências e dos handlers (spec 00, §5.10; R27)."""

from __future__ import annotations

from app.core.clock import SystemClock
from app.core.db import create_engine, create_session_factory
from app.core.errors import ConfigError
from app.core.settings import Settings, get_settings
from app.core.tariffs import load_tariffs
from app.domain.deps import Deps
from app.domain.enums import Step
from app.domain.ports import StepHandler
from app.providers.dns.factory import build_dns_resolver
from app.providers.email.factory import build_email_verifier
from app.providers.fakes import FakeCompanyMatcher, FakeEmailVerifier, FakeSearchProvider
from app.providers.http.factory import build_page_fetcher
from app.providers.llm.factory import build_company_matcher
from app.providers.search.factory import build_search_provider
from app.services.classification.classifier import build_contact_classifier
from app.services.compliance.suppression import build_suppression_checker
from app.services.crawling import handler as crawling_handler
from app.services.domain_discovery import free_handler as domain_free_handler
from app.services.domain_discovery import paid_handler as domain_paid_handler
from app.services.email_validation import free_handler as validate_free_handler
from app.services.email_validation import paid_handler as validate_paid_handler
from app.services.registry import handler as registry_handler
from app.services.review.decisions import apply_review_decisions
from app.worker.budget import build_budget_gate
from app.worker.limits import build_rate_limits


def build_deps(settings: Settings | None = None) -> Deps:
    settings = settings or get_settings()
    clock = SystemClock()
    engine = create_engine(settings.database_url)  # não abre conexão
    session_factory = create_session_factory(engine)
    tariffs = load_tariffs()
    rate_limits = build_rate_limits(settings, clock=clock)
    budget = build_budget_gate(
        settings, session_factory=session_factory, tariffs=tariffs, clock=clock
    )
    dns = build_dns_resolver(settings)
    fetcher = build_page_fetcher(settings, dns=dns, rate_limits=rate_limits, clock=clock)
    search = (
        FakeSearchProvider()
        if settings.search_provider == "fake"
        else build_search_provider(settings)
    )
    matcher = (
        FakeCompanyMatcher() if settings.llm_provider == "fake" else build_company_matcher(settings)
    )
    email_verifier = (
        FakeEmailVerifier()
        if settings.email_verifier_provider == "fake"
        else build_email_verifier(settings)
    )
    classifier = build_contact_classifier(settings)
    suppression = build_suppression_checker(settings, session_factory=session_factory)
    return Deps(
        settings=settings,
        clock=clock,
        session_factory=session_factory,
        tariffs=tariffs,
        search=search,
        matcher=matcher,
        email_verifier=email_verifier,
        fetcher=fetcher,
        dns=dns,
        classifier=classifier,
        suppression=suppression,
        budget=budget,
        rate_limits=rate_limits,
        review_applier=apply_review_decisions,
    )


def build_handlers(deps: Deps) -> dict[Step, StepHandler]:
    handlers: dict[Step, StepHandler] = {
        Step.REGISTRY: registry_handler.build_handler(deps),
        Step.DOMAIN_FREE: domain_free_handler.build_handler(deps),
        Step.DOMAIN_PAID: domain_paid_handler.build_handler(deps),
        Step.CONTACTS: crawling_handler.build_handler(deps),
        Step.VALIDATE_FREE: validate_free_handler.build_handler(deps),
        Step.VALIDATE_PAID: validate_paid_handler.build_handler(deps),
    }
    for step, handler in handlers.items():
        if handler.step != step:
            raise ConfigError(
                f"handler da etapa {handler.step.value} registrado em {step.value}",
                error_code="CONFIG_HANDLER_MISMATCH",
            )
    return handlers
