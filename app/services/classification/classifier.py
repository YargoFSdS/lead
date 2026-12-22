"""Classificador de contatos por regras (spec 05 §5 e §6.1).

`build_contact_classifier` é o caminho fixo da spec 00 §5.9.
"""

from typing import TYPE_CHECKING, Final

from app.core.settings import Settings
from app.domain.enums import ContactType, Department
from app.domain.models import ContactClassification, ExtractedContact
from app.domain.ports import ContactClassifier
from app.services.classification.context_rules import match_label, match_page_kind, match_structured
from app.services.classification.local_rules import match_brand, match_local
from app.services.classification.rules import CONFIDENCE, RuleMatch

RULESET_VERSION: Final = "cls-v1"


class RuleBasedContactClassifier:
    def classify(self, contact: ExtractedContact) -> ContactClassification:
        if contact.type is ContactType.EMAIL:
            return _classify_email(contact)
        return _classify_phone(contact)


def _context_rule(contact: ExtractedContact) -> RuleMatch | None:
    # R6: estruturado se existir (mesmo GENERAL), senão rótulo vizinho.
    structured = match_structured(contact.structured_hint)
    if structured is not None:
        return structured
    return match_label(contact.context)


def _classify_email(contact: ExtractedContact) -> ContactClassification:
    # R5, uma linha do pseudocódigo por bloco.
    local = match_local(contact.normalized_value)  # 1: R2, senão R3, senão R4
    if local is not None and local.department is not Department.GENERAL:  # 2
        return _to_classification(local)
    ctx = _context_rule(contact)  # 3
    if ctx is not None and ctx.department is not Department.GENERAL:  # 4
        return _to_classification(ctx)
    if local is not None and local.department is Department.GENERAL:  # 5
        return _to_classification(local)
    if ctx is not None and ctx.department is Department.GENERAL:  # 6
        return _to_classification(ctx)
    brand = match_brand(contact.normalized_value, contact.site_registrable_domain)  # 7
    if brand is not None:
        return _to_classification(brand)
    return _to_classification(match_page_kind(contact.page_kind))  # 8 e 9


def _classify_phone(contact: ExtractedContact) -> ContactClassification:
    # R6 para telefone: structured → context-label → page-kind → UNKNOWN; sem parte local.
    ctx = _context_rule(contact)
    if ctx is not None:
        return _to_classification(ctx)
    return _to_classification(match_page_kind(contact.page_kind))


def _to_classification(match: RuleMatch | None) -> ContactClassification:
    if match is None:
        return ContactClassification(department=Department.UNKNOWN, confidence=0.0, rule_id=None)
    return ContactClassification(
        department=match.department,
        confidence=CONFIDENCE[match.kind],
        rule_id=f"{RULESET_VERSION}/{match.kind.value}/{match.department.value}",
    )


def build_contact_classifier(settings: Settings) -> ContactClassifier:
    return RuleBasedContactClassifier()


if TYPE_CHECKING:
    _c: ContactClassifier = RuleBasedContactClassifier()
