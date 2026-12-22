"""Planejamento puro do lote de empresas (spec 01 §5, §6 R2 a R6 e R11; desenho interno da T1).

Funções puras: não importam banco, HTTP nem relógio. Recebem tudo por parâmetro.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace

from app.core.normalize import (
    CnpjError,
    email_domain,
    normalize_cnpj,
    normalize_email,
    normalize_fqdn,
    normalize_phone_br,
    strip_cpf,
)
from app.domain.enums import ContactOrigin, ContactType, DomainLinkKind, DomainSource
from app.services.ingestion.radarlead import RadarLeadRow, is_plain_phone_cell
from app.services.ingestion.rows import CsvRow
from app.services.ingestion.text import clean_text, normalize_uf

REJECT_CNPJ_MISSING = "IMPORT_CNPJ_MISSING"
REJECT_DUPLICATE_IN_FILE = "IMPORT_DUPLICATE_IN_FILE"
WARN_UF_INVALID = "uf_invalid"
WARN_VALUE_TRUNCATED = "value_truncated"
WARN_WEBSITE_INVALID = "website_invalid"
WARN_EMAIL_INVALID = "email_invalid"
WARN_PHONE_INVALID = "phone_invalid"
WARN_WHATSAPP_INVALID = "whatsapp_invalid"


@dataclass(frozen=True, slots=True)
class PlannedCompany:
    cnpj: str
    legal_name: str | None
    trade_name: str | None
    city: str | None
    state: str | None


@dataclass(frozen=True, slots=True)
class PlannedContact:
    cnpj: str
    type: ContactType
    value: str
    origin: ContactOrigin


@dataclass(frozen=True, slots=True)
class PlannedLink:
    cnpj: str
    fqdn: str
    kind: DomainLinkKind
    source: DomainSource
    from_contact: tuple[ContactType, str] | None  # contato de que o vínculo deriva


@dataclass(frozen=True, slots=True)
class BatchPlan:
    companies: tuple[PlannedCompany, ...] = ()
    contacts: tuple[PlannedContact, ...] = ()
    links: tuple[PlannedLink, ...] = ()
    rejections: tuple[tuple[int, str], ...] = ()  # (line, reason)
    warnings: Mapping[str, int] = field(default_factory=dict)
    cpf_removed: int = 0
    contacts_suppressed: int = 0
    lead_states: Mapping[str, int] = field(default_factory=dict)


def plan_batch(
    rows: Sequence[CsvRow],
    *,
    seen_cnpjs: set[str],
    is_free_domain: Callable[[str], bool],
) -> BatchPlan:
    """Planeja um lote do CSV genérico. Acrescenta a `seen_cnpjs` os CNPJs aceitos."""
    companies: list[PlannedCompany] = []
    contacts: list[PlannedContact] = []
    links: list[PlannedLink] = []
    rejections: list[tuple[int, str]] = []
    warnings: dict[str, int] = {}
    cpf_removed = 0

    for row in rows:
        outcome = _plan_company(row, seen_cnpjs, warnings)
        if isinstance(outcome, str):
            rejections.append((row.line, outcome))
            continue
        company, row_cpf = outcome
        cpf_removed += row_cpf
        companies.append(company)
        row_contacts, row_links = _plan_contacts(company.cnpj, row.cells, is_free_domain, warnings)
        contacts.extend(row_contacts)
        links.extend(row_links)

    return BatchPlan(
        companies=tuple(companies),
        contacts=tuple(contacts),
        links=tuple(links),
        rejections=tuple(rejections),
        warnings=warnings,
        cpf_removed=cpf_removed,
    )


def plan_radarlead_batch(
    rows: Sequence[RadarLeadRow],
    *,
    seen_cnpjs: set[str],
    is_free_domain: Callable[[str], bool],
) -> BatchPlan:
    """Planeja um lote da lista do RadarLead (R22 a R26).

    Acrescenta a `seen_cnpjs` os CNPJs aceitos.

    `is_free_domain` não muda nada aqui: o e-mail da lista é sempre `REGISTRY` e nunca gera
    vínculo (R24). O parâmetro existe para a assinatura ser a da spec §5.
    """
    companies: list[PlannedCompany] = []
    contacts: list[PlannedContact] = []
    links: list[PlannedLink] = []
    rejections: list[tuple[int, str]] = []
    warnings: dict[str, int] = {}
    lead_states: dict[str, int] = {}
    cpf_removed = 0

    for lead in rows:
        row = lead.row
        outcome = _plan_company(row, seen_cnpjs, warnings)
        if isinstance(outcome, str):
            rejections.append((row.line, outcome))
            continue
        company, row_cpf = outcome
        cpf_removed += row_cpf
        companies.append(company)
        _count(lead_states, lead.lead_state)
        link = _plan_website(company.cnpj, row.cells, warnings)
        if link is not None:
            links.append(link)
        contacts.extend(_plan_list_contacts(company.cnpj, lead, warnings))

    return BatchPlan(
        companies=tuple(companies),
        contacts=tuple(contacts),
        links=tuple(links),
        rejections=tuple(rejections),
        warnings=warnings,
        cpf_removed=cpf_removed,
        lead_states=lead_states,
    )


def drop_suppressed(plan: BatchPlan, suppressed: set[tuple[ContactType, str]]) -> BatchPlan:
    """R10: retira os contatos suprimidos e os vínculos derivados deles. Não muda `plan`."""
    dropped = [c for c in plan.contacts if (c.type, c.value) in suppressed]
    if not dropped:
        return plan
    kept_contacts = tuple(c for c in plan.contacts if (c.type, c.value) not in suppressed)
    kept_links = tuple(
        link
        for link in plan.links
        if link.from_contact is None or link.from_contact not in suppressed
    )
    return replace(
        plan,
        contacts=kept_contacts,
        links=kept_links,
        contacts_suppressed=plan.contacts_suppressed + len(dropped),
    )


def _plan_company(
    row: CsvRow,
    seen_cnpjs: set[str],
    warnings: dict[str, int],
) -> tuple[PlannedCompany, int] | str:
    """R2, R5, R6 e R11 de uma linha: (empresa, CPFs removidos) ou o motivo da rejeição."""
    raw_cnpj = row.cells.get("cnpj", "").strip()
    if not raw_cnpj:
        return REJECT_CNPJ_MISSING
    try:
        cnpj = normalize_cnpj(raw_cnpj)
    except CnpjError as error:
        return error.reason
    if cnpj in seen_cnpjs:
        return REJECT_DUPLICATE_IN_FILE
    seen_cnpjs.add(cnpj)

    legal_name, legal_cut, legal_cpf = _clean_name(row.cells.get("razao_social"))
    trade_name, trade_cut, trade_cpf = _clean_name(row.cells.get("nome_fantasia"))
    city, city_cut = clean_text(row.cells.get("cidade"))
    state = _clean_state(row.cells.get("uf"), warnings)

    for truncated in (legal_cut, trade_cut, city_cut):
        if truncated:
            _count(warnings, WARN_VALUE_TRUNCATED)
    company = PlannedCompany(cnpj, legal_name, trade_name, city, state)
    return company, legal_cpf + trade_cpf


def _plan_website(
    cnpj: str,
    cells: Mapping[str, str],
    warnings: dict[str, int],
) -> PlannedLink | None:
    """R7: site informado vira vínculo WEBSITE/INFORMED, ou aviso `website_invalid`."""
    website = cells.get("website")
    if not website:
        return None
    fqdn = normalize_fqdn(website)
    if fqdn is None:
        _count(warnings, WARN_WEBSITE_INVALID)
        return None
    return PlannedLink(cnpj, fqdn, DomainLinkKind.WEBSITE, DomainSource.INFORMED, None)


def _plan_list_contacts(
    cnpj: str,
    lead: RadarLeadRow,
    warnings: dict[str, int],
) -> list[PlannedContact]:
    """R24 e R25 de uma linha aceita da lista: e-mail, telefone, telefone 2 e WhatsApp, nessa ordem.

    Valor normalizado repetido na mesma linha vira um contato só, com a origem da primeira célula.
    """
    found: list[PlannedContact] = []
    cells = lead.row.cells

    raw_email = cells.get("email")
    if raw_email:
        email = normalize_email(raw_email)
        if email is None:
            _count(warnings, WARN_EMAIL_INVALID)
        else:
            _add_contact(
                found, PlannedContact(cnpj, ContactType.EMAIL, email, ContactOrigin.REGISTRY)
            )

    for raw_phone in (cells.get("telefone"), lead.phone_2):
        if not raw_phone:
            continue
        phone = normalize_phone_br(raw_phone)
        if phone is None:
            _count(warnings, WARN_PHONE_INVALID)
        else:
            _add_contact(
                found, PlannedContact(cnpj, ContactType.PHONE, phone, ContactOrigin.REGISTRY)
            )

    whatsapp = _plan_whatsapp(cnpj, lead.whatsapp, warnings)
    if whatsapp is not None:
        _add_contact(found, whatsapp)
    return found


def _plan_whatsapp(
    cnpj: str,
    raw: str | None,
    warnings: dict[str, int],
) -> PlannedContact | None:
    """R25 (D1): só a forma de telefone chega a `normalize_phone_br`; o resto é aviso."""
    if raw is None or not raw.strip():
        return None
    text = raw.strip()
    if is_plain_phone_cell(text):
        phone = normalize_phone_br(text)
        if phone is not None:
            return PlannedContact(cnpj, ContactType.PHONE, phone, ContactOrigin.IMPORT)
    _count(warnings, WARN_WHATSAPP_INVALID)
    return None


def _add_contact(contacts: list[PlannedContact], contact: PlannedContact) -> None:
    """Um contato por (tipo, valor) dentro da linha; a primeira ocorrência prevalece."""
    if all((c.type, c.value) != (contact.type, contact.value) for c in contacts):
        contacts.append(contact)


def _plan_contacts(
    cnpj: str,
    cells: Mapping[str, str],
    is_free_domain: Callable[[str], bool],
    warnings: dict[str, int],
) -> tuple[list[PlannedContact], list[PlannedLink]]:
    """R7 (site), R8 (e-mail) e R9 (telefone) de uma linha aceita."""
    contacts: list[PlannedContact] = []
    links: list[PlannedLink] = []

    website_link = _plan_website(cnpj, cells, warnings)
    if website_link is not None:
        links.append(website_link)

    raw_email = cells.get("email")
    if raw_email:
        email = normalize_email(raw_email)
        if email is None:
            _count(warnings, WARN_EMAIL_INVALID)
        else:
            contacts.append(PlannedContact(cnpj, ContactType.EMAIL, email, ContactOrigin.IMPORT))
            fqdn = normalize_fqdn(email_domain(email))
            if fqdn is not None and not is_free_domain(fqdn):
                links.append(
                    PlannedLink(
                        cnpj,
                        fqdn,
                        DomainLinkKind.EMAIL,
                        DomainSource.IMPORT_EMAIL,
                        (ContactType.EMAIL, email),
                    )
                )

    raw_phone = cells.get("telefone")
    if raw_phone:
        phone = normalize_phone_br(raw_phone)
        if phone is None:
            _count(warnings, WARN_PHONE_INVALID)
        else:
            contacts.append(PlannedContact(cnpj, ContactType.PHONE, phone, ContactOrigin.IMPORT))

    return contacts, links


def _clean_name(raw: str | None) -> tuple[str | None, bool, int]:
    """R5 e R6 para razão social e nome fantasia: (valor, truncou, CPF removido: 0 ou 1)."""
    if raw is None:
        return None, False, 0
    # Três passos: `strip_cpf` com o Cf ainda no texto (ele separa o CPF do vizinho), `clean_text`
    # (o Cf some e pode remontar um CPF partido por ele) e `strip_cpf` de novo. O teto de 255 só
    # vem depois, para não cortar um CPF ao meio.
    first = strip_cpf(raw)
    cleaned, _ = clean_text(first, max_len=len(first) + 1)
    if cleaned is None:
        return None, False, 0
    without_cpf = strip_cpf(cleaned)
    removed = first != raw or without_cpf != cleaned
    value, truncated = clean_text(without_cpf)
    return value, truncated, 1 if removed else 0


def _clean_state(raw: str | None, warnings: dict[str, int]) -> str | None:
    if raw is None:
        return None
    state = normalize_uf(raw)
    if state is None:
        _count(warnings, WARN_UF_INVALID)
    return state


def _count(counter: dict[str, int], key: str) -> None:
    counter[key] = counter.get(key, 0) + 1
