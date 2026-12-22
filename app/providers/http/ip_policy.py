"""R4: política de IP (pura)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class IpPolicy:
    allow_documentation_ranges: bool = False  # True SOMENTE em testes

    def is_allowed(self, address: str) -> bool:
        raise NotImplementedError("T4: IpPolicy.is_allowed")

    def choose(self, addresses: Sequence[str]) -> str | None:
        raise NotImplementedError("T4: IpPolicy.choose")
