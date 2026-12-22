"""Precedência do `RuleBasedContactClassifier`: R5 (e-mail), R6 (telefone), R8, R9 e R11.

Spec 05 §6.1 e §8 (plano T5, tarefa T5-11). Os testes chamam só `classify`; nenhum toca rede,
banco ou relógio.
"""

from __future__ import annotations

import logging
from typing import Any

import pytest
from _pytest.logging import LogCaptureFixture

from app.domain.enums import ContactType, Department, EvidenceSourceType, PageKind
from app.domain.models import ContactClassification, ExtractedContact
from app.services.classification import RuleBasedContactClassifier

BASE_PAGE_URL = "https://empresa.example/"


def _contato(**campos: Any) -> ExtractedContact:
    """Contato-base do plano T5: e-mail `contato@` publicado em OTHER, sem contexto."""
    base: dict[str, Any] = {
        "type": ContactType.EMAIL,
        "normalized_value": "contato@empresa.example",
        "page_url": BASE_PAGE_URL,
        "page_kind": PageKind.OTHER,
        "source_type": EvidenceSourceType.PAGE_TEXT,
        "context": "",
        "structured_hint": None,
        "site_registrable_domain": "empresa.example",
    }
    base.update(campos)
    return ExtractedContact(**base)


def _classifica(contato: ExtractedContact) -> ContactClassification:
    return RuleBasedContactClassifier().classify(contato)


def _esperado(
    department: Department, confidence: float, rule_id: str | None
) -> ContactClassification:
    return ContactClassification(department=department, confidence=confidence, rule_id=rule_id)


# R5: uma linha do pseudocódigo por caso.


def test_r5_linha_2_parte_local_especifica_vence_o_rotulo() -> None:
    contato = _contato(normalized_value="rh@empresa.example", context="Departamento Financeiro:")

    assert _classifica(contato) == _esperado(
        Department.HUMAN_RESOURCES, 0.95, "cls-v1/local-exact/HUMAN_RESOURCES"
    )


def test_r5_linha_2_parte_local_especifica_vence_o_contexto_estruturado() -> None:
    contato = _contato(
        normalized_value="vendas@empresa.example", structured_hint="customer service"
    )

    assert _classifica(contato) == _esperado(Department.SALES, 0.95, "cls-v1/local-exact/SALES")


def test_r5_linha_3_4_geral_e_especificado_pelo_contexto_estruturado() -> None:
    contato = _contato(structured_hint="sales")

    assert _classifica(contato) == _esperado(Department.SALES, 0.80, "cls-v1/structured/SALES")


def test_r5_linha_3_4_geral_e_especificado_pelo_rotulo_vizinho() -> None:
    contato = _contato(context="Departamento Financeiro:")

    assert _classifica(contato) == _esperado(
        Department.FINANCE, 0.70, "cls-v1/context-label/FINANCE"
    )


def test_r5_linha_3_estruturado_vence_o_rotulo_quando_ambos_sao_especificos() -> None:
    contato = _contato(structured_hint="sales", context="Financeiro:")

    assert _classifica(contato) == _esperado(Department.SALES, 0.80, "cls-v1/structured/SALES")


def test_r5_linha_3_literal_estruturado_geral_vence_rotulo_especifico() -> None:
    # P7: `ctx` é o estruturado se existir, mesmo GENERAL; o rótulo específico não entra.
    contato = _contato(
        normalized_value="xpto@empresa.example",
        structured_hint="pabx",
        context="Financeiro:",
    )

    assert _classifica(contato) == _esperado(Department.GENERAL, 0.80, "cls-v1/structured/GENERAL")


def test_r5_linha_5_parte_local_geral_vence_rotulo_geral() -> None:
    contato = _contato(context="Fale com a gente")

    assert _classifica(contato) == _esperado(Department.GENERAL, 0.95, "cls-v1/local-exact/GENERAL")


def test_r5_linha_5_parte_local_geral_vence_tipo_de_pagina() -> None:
    contato = _contato(page_kind=PageKind.CAREERS)

    assert _classifica(contato) == _esperado(Department.GENERAL, 0.95, "cls-v1/local-exact/GENERAL")


def test_r5_linha_6_rotulo_geral_vence_quando_nada_especifico_existe() -> None:
    contato = _contato(normalized_value="xpto@empresa.example", context="Fale conosco")

    assert _classifica(contato) == _esperado(
        Department.GENERAL, 0.70, "cls-v1/context-label/GENERAL"
    )


def test_r5_linha_7_marca_do_site_vence_tipo_de_pagina() -> None:
    contato = _contato(
        normalized_value="empresaexemplo@mailgratis.example",
        page_kind=PageKind.CAREERS,
        site_registrable_domain="empresaexemplo.example",
    )

    assert _classifica(contato) == _esperado(Department.GENERAL, 0.60, "cls-v1/local-brand/GENERAL")


def test_r5_linha_8_tipo_de_pagina_decide_quando_nao_ha_mais_nada() -> None:
    contato = _contato(normalized_value="xpto@empresa.example", page_kind=PageKind.CAREERS)

    assert _classifica(contato) == _esperado(
        Department.HUMAN_RESOURCES, 0.50, "cls-v1/page-kind/HUMAN_RESOURCES"
    )


def test_r5_linha_9_sem_nenhuma_regra_devolve_unknown_sem_rule_id() -> None:
    contato = _contato(normalized_value="xpto@empresa.example", page_kind=PageKind.OTHER)

    assert _classifica(contato) == _esperado(Department.UNKNOWN, 0.0, None)


# R6: telefone usa structured, context-label e page-kind; nunca a parte local.


def test_telefone_estruturado_vence_o_rotulo() -> None:
    contato = _contato(
        type=ContactType.PHONE,
        normalized_value="+55 11 3555-0142",
        structured_hint="technical support",
        context="Financeiro:",
    )

    assert _classifica(contato) == _esperado(
        Department.TECHNOLOGY, 0.80, "cls-v1/structured/TECHNOLOGY"
    )


def test_telefone_rotulo_vence_o_tipo_de_pagina() -> None:
    contato = _contato(
        type=ContactType.PHONE,
        normalized_value="+55 11 3555-0142",
        page_kind=PageKind.CAREERS,
        context="Financeiro:",
    )

    assert _classifica(contato) == _esperado(
        Department.FINANCE, 0.70, "cls-v1/context-label/FINANCE"
    )


def test_telefone_tipo_de_pagina_decide_sem_rotulo() -> None:
    contato = _contato(
        type=ContactType.PHONE,
        normalized_value="+55 11 3555-0142",
        page_kind=PageKind.CAREERS,
        context="Ligue para",
    )

    assert _classifica(contato) == _esperado(
        Department.HUMAN_RESOURCES, 0.50, "cls-v1/page-kind/HUMAN_RESOURCES"
    )


def test_telefone_sem_nenhum_sinal_devolve_unknown() -> None:
    contato = _contato(type=ContactType.PHONE, normalized_value="+55 11 3555-0142")

    assert _classifica(contato) == _esperado(Department.UNKNOWN, 0.0, None)


def test_telefone_nunca_usa_regra_de_parte_local() -> None:
    contato = _contato(type=ContactType.PHONE, normalized_value="vendas")

    assert _classifica(contato) == _esperado(Department.UNKNOWN, 0.0, None)


# Tipo de página: `None` é igual a `OTHER`; campo ausente também.


def test_page_kind_none_tem_a_mesma_saida_que_other() -> None:
    entradas = [
        {"normalized_value": "xpto@empresa.example"},
        {"normalized_value": "contato@empresa.example", "context": "Financeiro:"},
        {"type": ContactType.PHONE, "normalized_value": "+55 11 3555-0142"},
    ]
    for campos in entradas:
        com_none = _classifica(_contato(page_kind=None, **campos))
        com_other = _classifica(_contato(page_kind=PageKind.OTHER, **campos))
        assert com_none == com_other


def test_extracted_contact_sem_page_kind_nao_levanta_e_devolve_unknown() -> None:
    contato = ExtractedContact(
        type=ContactType.EMAIL,
        normalized_value="xpto@empresa.example",
        page_url=BASE_PAGE_URL,
        source_type=EvidenceSourceType.PAGE_TEXT,
        site_registrable_domain="empresa.example",
    )

    assert _classifica(contato) == _esperado(Department.UNKNOWN, 0.0, None)


# source_type e page_url não entram em nenhuma regra.


@pytest.mark.parametrize("source_type", list(EvidenceSourceType))
def test_source_type_nao_muda_a_saida(source_type: EvidenceSourceType) -> None:
    referencia = _classifica(_contato(context="Financeiro:"))

    assert _classifica(_contato(context="Financeiro:", source_type=source_type)) == referencia


def test_page_url_nao_muda_a_saida() -> None:
    referencia = _classifica(_contato(context="Financeiro:"))

    outra_url = _contato(context="Financeiro:", page_url="https://outro.example/contato")

    assert _classifica(outra_url) == referencia


# Entrada "do cadastro": sem tipo de página, sem contexto, sem domínio do site.


def test_entrada_do_cadastro_com_parte_local_especifica_casa() -> None:
    contato = _contato(
        normalized_value="financeiro@empresa.example",
        page_kind=None,
        site_registrable_domain=None,
    )

    assert _classifica(contato) == _esperado(Department.FINANCE, 0.95, "cls-v1/local-exact/FINANCE")


def test_entrada_do_cadastro_sem_site_nao_casa_marca() -> None:
    contato = _contato(
        normalized_value="empresaexemplo@mailgratis.example",
        page_kind=None,
        site_registrable_domain=None,
    )

    assert _classifica(contato) == _esperado(Department.UNKNOWN, 0.0, None)


def test_entrada_do_cadastro_telefone_devolve_unknown() -> None:
    contato = _contato(
        type=ContactType.PHONE,
        normalized_value="+55 11 3555-0142",
        page_kind=None,
        site_registrable_domain=None,
    )

    assert _classifica(contato) == _esperado(Department.UNKNOWN, 0.0, None)


# Valor malformado: não levanta.


@pytest.mark.parametrize("valor", ["", "@"])
def test_valor_malformado_devolve_unknown_sem_excecao(valor: str) -> None:
    contato = _contato(normalized_value=valor)

    assert _classifica(contato) == _esperado(Department.UNKNOWN, 0.0, None)


# R9: a saída não carrega endereço nem outro e-mail do contexto.


def test_r9_email_no_contexto_nao_aparece_na_saida() -> None:
    contato = _contato(context="RH: rh@empresa.example")

    resultado = _classifica(contato)

    assert resultado == _esperado(
        Department.HUMAN_RESOURCES, 0.70, "cls-v1/context-label/HUMAN_RESOURCES"
    )
    assert "@" not in resultado.model_dump_json()


# R11: classificar não loga.


def test_r11_classify_nao_emite_log(caplog: LogCaptureFixture) -> None:
    classificador = RuleBasedContactClassifier()
    entradas = [
        _contato(context="Financeiro:"),
        _contato(normalized_value="rh@empresa.example"),
        _contato(normalized_value="xpto@empresa.example", page_kind=PageKind.CAREERS),
        _contato(type=ContactType.PHONE, normalized_value="+55 11 3555-0142", context="Fale"),
        _contato(normalized_value="xpto@empresa.example", structured_hint="sales"),
    ]
    caplog.set_level(logging.DEBUG)

    for indice in range(20):
        classificador.classify(entradas[indice % len(entradas)])

    assert caplog.records == []
