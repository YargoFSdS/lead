"""Impressão digital das regras (spec 03, R53; plano T3-48)."""

import re
from pathlib import Path

import pytest

from app.services.company_matching import dossier
from app.services.domain_discovery import blocklist, heuristic, name_similarity, pages
from app.services.domain_discovery import constants as c


def test_impressao_digital_bate_com_o_valor_registrado() -> None:
    assert c.rules_fingerprint() == c.RULES_FINGERPRINT


def test_impressao_digital_e_sha256_hexadecimal() -> None:
    fingerprint = c.rules_fingerprint()
    assert len(fingerprint) == 64
    assert all(ch in "0123456789abcdef" for ch in fingerprint)


def test_chamadas_repetidas_dao_o_mesmo_valor() -> None:
    assert c.rules_fingerprint() == c.rules_fingerprint()


def test_mudar_limiar_de_nome_muda_a_impressao_digital(monkeypatch: pytest.MonkeyPatch) -> None:
    antes = c.rules_fingerprint()
    monkeypatch.setattr(c, "NAME_MATCH_THRESHOLD", 0.86)
    assert c.rules_fingerprint() != antes


def test_mudar_palavra_generica_muda_a_impressao_digital(monkeypatch: pytest.MonkeyPatch) -> None:
    antes = c.rules_fingerprint()
    monkeypatch.setattr(heuristic, "GENERIC_WORDS", (*heuristic.GENERIC_WORDS, "palavra-nova"))
    assert c.rules_fingerprint() != antes


def test_mudar_termo_de_categoria_da_r12_muda_a_impressao_digital(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    antes = c.rules_fingerprint()
    termos = (*pages._CATEGORY_TERMS, (pages.PageKind.HOME, ("termo novo",)))
    monkeypatch.setattr(pages, "_CATEGORY_TERMS", termos)
    assert c.rules_fingerprint() != antes


def test_mudar_padrao_de_injecao_da_r42_muda_a_impressao_digital(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    antes = c.rules_fingerprint()
    monkeypatch.setattr(dossier, "_VERBS_IGNORE", frozenset({"ignore", "descarte"}))
    assert c.rules_fingerprint() != antes


def test_mudar_padrao_de_similaridade_de_nome_da_r15_a_r17_muda_a_impressao_digital(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    antes = c.rules_fingerprint()
    monkeypatch.setattr(name_similarity, "_URL", re.compile(r"https?://\S+"))
    assert c.rules_fingerprint() != antes


def test_mudar_conteudo_da_blocklist_muda_a_impressao_digital(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    antes = c.rules_fingerprint()
    original = blocklist._DEFAULT_PATH.read_bytes()
    alterada = tmp_path / "domain_blocklist.txt"
    alterada.write_bytes(original + b"# comentario acrescentado\n")
    monkeypatch.setattr(blocklist, "_DEFAULT_PATH", alterada)
    assert c.rules_fingerprint() != antes


def test_mudar_tempo_do_step_nao_muda_a_impressao_digital(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    antes = c.rules_fingerprint()
    monkeypatch.setattr(c, "STEP_TIME_BUDGET_SECONDS", c.STEP_TIME_BUDGET_SECONDS + 100)
    assert c.rules_fingerprint() == antes
