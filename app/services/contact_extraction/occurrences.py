"""Ocorrência bruta de contato, antes da combinação de R21 (spec 04 §5; plano, desenho interno)."""

from __future__ import annotations

from dataclasses import dataclass

from app.domain.enums import ContactType, EvidenceSourceType


@dataclass(frozen=True, slots=True)
class Occurrence:
    type: ContactType
    value: str  # normalizado
    source: EvidenceSourceType
    order: int  # ordem no documento
    deobfuscated: bool = False
    person_node: bool = False  # veio de nó Person do JSON-LD (R24)
    block_text: str = ""  # texto visível do bloco, espaços colapsados; "" em STRUCTURED_DATA
    published: str = (
        ""  # como aparece em block_text: o valor legível, o texto ofuscado (D1–D3) ou ""
    )
    anchor_text: str = ""  # MAILTO / TEL / D6
    structured_hint: str | None = None
    structured_type: str | None = None
