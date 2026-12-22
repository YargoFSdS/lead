"""Dublê de `dns.asyncresolver.Resolver` para os testes da T6 (spec 06 §9). Fictício; sem rede.

O roteiro é por (nome sem ponto final em minúsculas, tipo em maiúsculas). Consulta sem roteiro
devolve resposta sem registros (`rrset is None`), como `raise_on_no_answer=False` do dnspython.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import dns.rrset


@dataclass(slots=True)
class _Resposta:
    rrset: dns.rrset.RRset | None


def _chave_nome(nome: str) -> str:
    return nome.strip().rstrip(".").lower()


def _com_ponto_final(registro: str) -> str:
    """Põe ponto final no servidor de um MX: "10 mx1.exemplo.example" vira "...example."."""
    preferencia, _, servidor = registro.partition(" ")
    if servidor.endswith("."):
        return registro
    return f"{preferencia} {servidor}."


class ScriptedResolver:
    timeout: float
    calls: list[tuple[str, str, dict[str, Any]]]

    def __init__(self) -> None:
        self.timeout = 2.0
        self.calls = []
        self._registros: dict[tuple[str, str], tuple[str, ...]] = {}
        self._falhas: dict[tuple[str, str], Exception] = {}

    def add(self, name: str, rdtype: str, *records: str) -> None:
        chave = (_chave_nome(name), rdtype.upper())
        self._registros[chave] = self._registros.get(chave, ()) + records

    def fail(self, name: str, rdtype: str, exc: Exception) -> None:
        self._falhas[(_chave_nome(name), rdtype.upper())] = exc

    def fail_all(self, name: str, exc: Exception) -> None:
        for rdtype in ("A", "AAAA", "MX"):
            self.fail(name, rdtype, exc)

    async def resolve(self, qname: Any, rdtype: Any, **kwargs: Any) -> Any:
        self.calls.append((str(qname), str(rdtype), dict(kwargs)))
        chave = (_chave_nome(str(qname)), str(rdtype).upper())
        if chave in self._falhas:
            raise self._falhas[chave]
        registros = self._registros.get(chave, ())
        if not registros:
            return _Resposta(rrset=None)
        if chave[1] == "MX":
            registros = tuple(_com_ponto_final(r) for r in registros)
        rrset = dns.rrset.from_text(str(qname), 300, "IN", chave[1], *registros)
        return _Resposta(rrset=rrset)
