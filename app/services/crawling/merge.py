"""R21, R29, R33: junção dos contatos das páginas do domínio (esqueleto da T4-19; T4-38)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace

from app.domain.enums import ContactType, EvidenceSourceType
from app.services.contact_extraction.extractor import SiteContact

# R21: MAILTO/TEL > STRUCTURED_DATA > PAGE_TEXT.
_FORCA_FONTE: dict[EvidenceSourceType, int] = {
    EvidenceSourceType.MAILTO: 3,
    EvidenceSourceType.TEL: 3,
    EvidenceSourceType.STRUCTURED_DATA: 2,
    EvidenceSourceType.PAGE_TEXT: 1,
}

# R21: a saída é ordenada por tipo (EMAIL antes de PHONE).
_ORDEM_TIPO: dict[ContactType, int] = {ContactType.EMAIL: 0, ContactType.PHONE: 1}


@dataclass(frozen=True, slots=True)
class Merged:
    contacts: tuple[SiteContact, ...]
    truncated: int


@dataclass(frozen=True, slots=True)
class _Unido:
    primeira: int  # ordem da primeira ocorrência do valor (critério do teto, R29)
    vencedora: int  # ordem da ocorrência vencedora (critério de saída, R21)
    contato: SiteContact


def merge_contacts(
    pages: Sequence[Sequence[SiteContact]],
    *,
    cap_per_type: int = 50,
) -> Merged:
    grupos: dict[tuple[ContactType, str], list[tuple[int, SiteContact]]] = {}
    ordem = 0
    for pagina in pages:
        for item in pagina:
            chave = (item.contact.type, item.contact.normalized_value)
            grupos.setdefault(chave, []).append((ordem, item))
            ordem += 1

    unidos = sorted(
        (_unir(ocorrencias) for ocorrencias in grupos.values()),
        key=lambda u: u.primeira,
    )

    mantidos: list[_Unido] = []
    contagem: dict[ContactType, int] = {}
    truncados = 0
    for unido in unidos:
        tipo = unido.contato.contact.type
        if contagem.get(tipo, 0) < cap_per_type:
            contagem[tipo] = contagem.get(tipo, 0) + 1
            mantidos.append(unido)
        else:
            truncados += 1

    mantidos.sort(
        key=lambda u: (
            _ORDEM_TIPO[u.contato.contact.type],
            -_FORCA_FONTE[u.contato.contact.source_type],
            u.vencedora,
        )
    )
    return Merged(tuple(u.contato for u in mantidos), truncados)


def _unir(ocorrencias: list[tuple[int, SiteContact]]) -> _Unido:
    """Escolhe a ocorrência vencedora e combina as marcas (R21).

    Vencedora: fonte mais forte; em empate, a legível antes da desofuscada; em empate, a primeira.
    `looks_personal` é OU entre as ocorrências; `deobfuscated` é E entre elas.
    """
    ordem_vencedora, vencedor = min(
        ocorrencias,
        key=lambda par: (
            -_FORCA_FONTE[par[1].contact.source_type],
            par[1].contact.deobfuscated,
            par[0],
        ),
    )
    pessoal = any(item.contact.looks_personal for _, item in ocorrencias)
    desofuscado = all(item.contact.deobfuscated for _, item in ocorrencias)
    contato = vencedor.contact.model_copy(
        update={"looks_personal": pessoal, "deobfuscated": desofuscado}
    )
    return _Unido(
        primeira=ocorrencias[0][0],
        vencedora=ordem_vencedora,
        contato=replace(vencedor, contact=contato),
    )
