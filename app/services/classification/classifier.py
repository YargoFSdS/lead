"""Classificador de contatos por regras (spec 05 §5 e §6.1).

`build_contact_classifier` é o caminho fixo da spec 00 §5.9; até a T5-13 devolve o fake.
"""

from typing import Final

from app.core.settings import Settings
from app.domain.models import ContactClassification, ExtractedContact
from app.domain.ports import ContactClassifier
from app.providers.fakes import FakeContactClassifier

RULESET_VERSION: Final = "cls-v1"


class RuleBasedContactClassifier:
    def classify(self, contact: ExtractedContact) -> ContactClassification:
        raise NotImplementedError("T5: classify")


def build_contact_classifier(settings: Settings) -> ContactClassifier:
    return FakeContactClassifier()
