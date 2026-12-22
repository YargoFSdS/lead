"""Acumulador do relatório de uma importação (spec 01 §5, R4, §10)."""

from __future__ import annotations

from app.domain.constants import REJECTED_REPORT_MAX_ENTRIES


class ImportReport:
    """Acumulador mutável. Só recebe linha, código e chave: nunca valor de célula."""

    rejected_count: int

    def __init__(self) -> None:
        self.rejected_count = 0
        self._entries: list[dict[str, int | str]] = []
        self._counters: dict[str, int] = {}

    def reject(self, line: int, reason: str) -> None:
        self.rejected_count += 1
        if len(self._entries) < REJECTED_REPORT_MAX_ENTRIES:
            self._entries.append({"line": line, "reason": reason})

    def count(self, key: str, n: int = 1) -> None:
        self._counters[key] = self._counters.get(key, 0) + n

    def warn(self, code: str, n: int = 1) -> None:
        self.count(f"import.warnings.{code}", n)

    def entries(self) -> list[dict[str, int | str]]:
        return [dict(entry) for entry in self._entries]

    def counters(self) -> dict[str, int]:
        return {key: value for key, value in self._counters.items() if value > 0}


def file_error(code: str) -> list[dict[str, int | str]]:
    return [{"line": 0, "reason": code}]
