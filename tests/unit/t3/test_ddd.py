"""Tabela DDD_BY_UF (spec 03, R46)."""

from app.services.company_matching.ddd import DDD_BY_UF


def test_tem_27_ufs() -> None:
    assert len(DDD_BY_UF) == 27


def test_nenhum_ddd_repetido_entre_ufs() -> None:
    todos = [d for ddds in DDD_BY_UF.values() for d in ddds]
    assert len(todos) == len(set(todos))


def test_total_de_67_ddds() -> None:
    assert sum(len(v) for v in DDD_BY_UF.values()) == 67


def test_rj() -> None:
    assert DDD_BY_UF["RJ"] == (21, 22, 24)
