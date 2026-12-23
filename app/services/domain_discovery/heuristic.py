"""Heurística de nomes de domínio (spec 03, R8–R11)."""


def normalize_name(raw: str) -> list[str]:
    raise NotImplementedError("T3: normalize_name")


def strip_legal_suffixes(tokens: list[str]) -> list[str]:
    raise NotImplementedError("T3: strip_legal_suffixes")


def generate_labels(trade_name: str | None, legal_name: str) -> list[str]:
    raise NotImplementedError("T3: generate_labels")


def generate_candidates(
    trade_name: str | None, legal_name: str, *, tlds: tuple[str, ...], limit: int
) -> list[str]:
    raise NotImplementedError("T3: generate_candidates")
