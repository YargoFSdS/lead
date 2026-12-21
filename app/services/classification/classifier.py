"""Classificador de contatos (stub da Fase 0; T5 substitui). Spec 00, §5.9."""

from app.core.settings import Settings
from app.domain.ports import ContactClassifier
from app.providers.fakes import FakeContactClassifier


def build_contact_classifier(settings: Settings) -> ContactClassifier:
    return FakeContactClassifier()
