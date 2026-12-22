"""JSON-LD: leitura de e-mail e telefone em dados estruturados (spec 04 R21, R24, R29).

Usa `json.loads` sobre os blocos já extraídos; nunca levanta por conteúdo.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class JsonLdItem:
    key: str  # "email" | "telephone"
    raw: str
    hint: str | None  # contactType do mesmo objeto, senão @type
    node_type: str | None  # @type do objeto que contém o valor
    in_person: bool  # dentro de nó Person (R24)


def read_jsonld(blocks: Sequence[str]) -> list[JsonLdItem]:
    raise NotImplementedError("T4: read_jsonld")
