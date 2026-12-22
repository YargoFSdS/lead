"""Decisões de revisão, parte pura (spec 08, §6 R21 e R22; T8-24). Sem banco e sem rede."""

from __future__ import annotations

import unicodedata
from uuid import UUID

import pytest

from app.domain.enums import DomainLinkStatus
from app.domain.models import ReviewDecisionRow
from app.services.review.applier import (
    REVIEW_CONFLICTING_DECISIONS,
    REVIEW_INVALID_DECISION,
    REVIEW_INVALID_ID,
    REVIEW_NOTE_TOO_LONG,
    build_reasons,
    clean_note,
    parse_decision,
    prevalidate,
)

VALID_ID = "11111111-1111-4111-8111-111111111111"
OTHER_ID = "22222222-2222-4222-8222-222222222222"
THIRD_ID = "33333333-3333-4333-8333-333333333333"


def _row(
    line: int, company_domain_id: str, decision: str, note: str | None = None
) -> ReviewDecisionRow:
    return ReviewDecisionRow(
        line=line, company_domain_id=company_domain_id, decision_raw=decision, note=note
    )


def _results(rows: list[ReviewDecisionRow]) -> list[tuple[str | None, str | None]]:
    """Por linha: (resultado, motivo) quando há desfecho; (None, None) quando segue."""
    out: list[tuple[str | None, str | None]] = []
    for pre in prevalidate(rows):
        if pre.outcome is None:
            out.append((None, None))
        else:
            out.append((pre.outcome.result, pre.outcome.reason))
    return out


# ---------- parse_decision ----------


@pytest.mark.parametrize("texto", ["CONFIRMAR", "confirmar", " Confirmar ", "CONFIRMED"])
def test_parse_decision_aceita_confirmar_em_qualquer_caixa(texto: str) -> None:
    assert parse_decision(texto) == DomainLinkStatus.CONFIRMED


@pytest.mark.parametrize("texto", ["REJEITAR", "rejected", "  Rejeitar  "])
def test_parse_decision_aceita_rejeitar_em_qualquer_caixa(texto: str) -> None:
    assert parse_decision(texto) == DomainLinkStatus.REJECTED


@pytest.mark.parametrize("texto", ["", "   "])
def test_parse_decision_vazia_devolve_none(texto: str) -> None:
    assert parse_decision(texto) is None


def test_parse_decision_desconhecida_levanta_sem_ecoar_o_valor() -> None:
    with pytest.raises(ValueError, match="invalid decision") as info:
        parse_decision("TALVEZ")

    assert "TALVEZ" not in str(info.value)


# ---------- prevalidate: validação de cada linha ----------


def test_decisao_vazia_com_id_invalido_vira_skipped() -> None:
    assert _results([_row(2, "nao-e-uuid", "   ")]) == [("skipped", None)]


def test_id_que_nao_e_uuid_vira_rejected_invalid_id() -> None:
    assert _results([_row(2, "nao-e-uuid", "CONFIRMAR")]) == [("rejected", REVIEW_INVALID_ID)]


def test_decisao_fora_do_vocabulario_vira_rejected_invalid_decision() -> None:
    assert _results([_row(2, VALID_ID, "TALVEZ")]) == [("rejected", REVIEW_INVALID_DECISION)]


def test_nota_de_501_caracteres_vira_rejected_note_too_long() -> None:
    assert _results([_row(2, VALID_ID, "CONFIRMAR", "a" * 501)]) == [
        ("rejected", REVIEW_NOTE_TOO_LONG)
    ]


def test_nota_de_500_caracteres_segue() -> None:
    assert _results([_row(2, VALID_ID, "CONFIRMAR", "a" * 500)]) == [(None, None)]


def test_linha_valida_segue_sem_desfecho() -> None:
    assert _results([_row(2, VALID_ID, "REJEITAR")]) == [(None, None)]


def test_prevalidate_devolve_uuid_status_e_nota_da_linha_que_segue() -> None:
    pre = prevalidate([_row(2, VALID_ID.upper(), " rejeitar ", "nota")])[0]

    assert pre.line == 2
    assert pre.company_domain_id == UUID(VALID_ID)
    assert pre.status == DomainLinkStatus.REJECTED
    assert pre.note == "nota"
    assert pre.outcome is None


# ---------- prevalidate: conflitos e repetições ----------


def test_mesmo_id_com_decisoes_diferentes_rejeita_todas_as_linhas() -> None:
    rows = [_row(2, VALID_ID, "CONFIRMAR"), _row(3, VALID_ID, "REJEITAR")]

    assert _results(rows) == [
        ("rejected", REVIEW_CONFLICTING_DECISIONS),
        ("rejected", REVIEW_CONFLICTING_DECISIONS),
    ]


def test_mesma_decisao_tres_vezes_primeira_segue_as_outras_sao_unchanged() -> None:
    rows = [
        _row(2, VALID_ID, "CONFIRMAR"),
        _row(3, VALID_ID, "confirmar"),
        _row(4, VALID_ID, "CONFIRMED"),
    ]

    assert _results(rows) == [(None, None), ("unchanged", None), ("unchanged", None)]


def test_id_em_maiusculas_e_minusculas_e_o_mesmo_vinculo() -> None:
    rows = [_row(2, VALID_ID.upper(), "CONFIRMAR"), _row(3, VALID_ID.lower(), "REJEITAR")]

    assert _results(rows) == [
        ("rejected", REVIEW_CONFLICTING_DECISIONS),
        ("rejected", REVIEW_CONFLICTING_DECISIONS),
    ]


def test_agrupamento_ignora_linha_com_decisao_invalida() -> None:
    rows = [_row(2, VALID_ID, "TALVEZ"), _row(3, VALID_ID, "REJEITAR")]

    assert _results(rows) == [("rejected", REVIEW_INVALID_DECISION), (None, None)]


def test_agrupamento_ignora_linha_com_nota_longa() -> None:
    rows = [
        _row(2, VALID_ID, "CONFIRMAR", "a" * 501),
        _row(3, VALID_ID, "REJEITAR"),
    ]

    assert _results(rows) == [("rejected", REVIEW_NOTE_TOO_LONG), (None, None)]


def test_ordem_de_saida_e_a_de_entrada_com_line_preservado() -> None:
    rows = [
        _row(7, OTHER_ID, "REJEITAR"),
        _row(3, VALID_ID, "TALVEZ"),
        _row(9, THIRD_ID, ""),
    ]

    pre = prevalidate(rows)

    assert [p.line for p in pre] == [7, 3, 9]
    assert [p.outcome.result if p.outcome else None for p in pre] == [None, "rejected", "skipped"]


# ---------- clean_note ----------


@pytest.mark.parametrize(
    ("entrada", "esperado"),
    [
        ("a\nb\tc", "a b c"),
        ("a\x00b", "ab"),
        ("\n\t", None),
        ("", None),
        (None, None),
    ],
)
def test_clean_note_troca_ou_remove_controles(entrada: str | None, esperado: str | None) -> None:
    assert clean_note(entrada) == esperado


def test_clean_note_corta_em_200_caracteres() -> None:
    resultado = clean_note("x" * 300)

    assert resultado is not None
    assert len(resultado) == 200


# ---------- build_reasons ----------


def test_motivos_sem_nota_acrescentam_so_manual_review() -> None:
    assert build_reasons(["NAME_MATCH"], None) == ("NAME_MATCH", "manual_review")


def test_nota_acrescenta_manual_note_com_o_texto() -> None:
    assert build_reasons(["NAME_MATCH"], "confere") == (
        "NAME_MATCH",
        "manual_review",
        "manual_note: confere",
    )


def test_nota_so_de_controles_nao_acrescenta_item() -> None:
    assert build_reasons([], "\n\t\x00") == ("manual_review",)


def test_motivos_manuais_anteriores_saem_e_os_novos_entram() -> None:
    atuais = ["NAME_MATCH", "manual_review", "manual_note: antiga"]

    assert build_reasons(atuais, "nova") == (
        "NAME_MATCH",
        "manual_review",
        "manual_note: nova",
    )


def test_dez_atuais_mais_dois_novos_fica_com_dez_perdendo_os_mais_antigos() -> None:
    atuais = [f"motivo-{i}" for i in range(10)]

    resultado = build_reasons(atuais, "nota")

    assert len(resultado) == 10
    assert resultado[-2:] == ("manual_review", "manual_note: nota")
    assert "motivo-0" not in resultado
    assert "motivo-1" not in resultado
    assert resultado[0] == "motivo-2"


def test_nenhum_motivo_tem_caractere_de_controle_e_todo_item_cabe_em_500() -> None:
    resultado = build_reasons(["NAME_MATCH"], "a\x00b\nc" + "d" * 400)

    for item in resultado:
        assert 1 <= len(item) <= 500
        assert all(unicodedata.category(c) != "Cc" for c in item)
