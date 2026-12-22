"""Steps de `classificacao_contatos.feature` (spec 05 §7.1; plano T5, convenções 6 e 7).

Os steps são só ponte: montam o `ExtractedContact` a partir do texto do cenário, chamam o
classificador e conferem o resultado. Nenhum valor esperado vem do código.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

import pytest
from pytest_bdd import given, parsers, scenarios, then, when

from app.domain.enums import ContactType, Department, EvidenceSourceType, PageKind
from app.domain.models import ContactClassification, ExtractedContact
from app.services.classification import RULESET_VERSION, RuleBasedContactClassifier, unknown_rate

scenarios("t5/classificacao_contatos.feature")

PAGINA = "https://empresa.example/"
SITE_PADRAO = "empresa.example"
SEM_TIPO_DE_PAGINA = " sem tipo de página"


@dataclass
class Cls:
    """Estado do cenário de classificação (plano T5, convenção de steps)."""

    classifier: RuleBasedContactClassifier | None = None
    contact: ExtractedContact | None = None
    results: list[ContactClassification] = field(default_factory=list)
    elapsed_ms: float = 0.0
    counts: dict[Department, int] = field(default_factory=dict)
    rate: Decimal | None = None


def _classificador(cls: Cls) -> RuleBasedContactClassifier:
    assert cls.classifier is not None, "o Dado do classificador não rodou"
    return cls.classifier


def _ultima(cls: Cls) -> ContactClassification:
    return cls.results[-1]


def montar(tipo: str, valor: str, resto: str) -> ExtractedContact:
    """Monta o contato do cenário a partir do texto que sobra depois do valor (spec 05 §7)."""
    campos: dict[str, Any] = {
        "type": ContactType[tipo],
        "normalized_value": valor,
        "page_url": PAGINA,
        "source_type": EvidenceSourceType.PAGE_TEXT,
        "page_kind": PageKind.OTHER,
        "site_registrable_domain": SITE_PADRAO,
        "context": "",
        "structured_hint": None,
        "looks_personal": False,
        "deobfuscated": False,
    }
    if resto == "vindo do cadastro da Receita":
        campos.update(
            page_kind=None,
            context="",
            structured_hint=None,
            site_registrable_domain=None,
        )
        return ExtractedContact(**campos)

    m = re.match(r'do site "([^"]*)" ', resto)
    if m is not None:
        campos["site_registrable_domain"] = m.group(1)
        resto = resto[m.end() :]

    m = re.match(r"marcado (looks_personal e deobfuscated|looks_personal|deobfuscated) ", resto)
    if m is not None:
        for marca in m.group(1).split(" e "):
            campos[marca] = True
        resto = resto[m.end() :]

    m = re.search(r" na página (HOME|CONTACT|ABOUT|CAREERS|SUPPORT|PRIVACY|OTHER)$", resto)
    if m is not None:
        campos["page_kind"] = PageKind[m.group(1)]
        resto = resto[: m.start()]
    elif resto.endswith(SEM_TIPO_DE_PAGINA):
        campos["page_kind"] = None
        resto = resto[: -len(SEM_TIPO_DE_PAGINA)]

    if resto in ("sem contexto", "com nenhum contexto"):
        pass
    elif (m := re.fullmatch(r'com contactType "(.*)"', resto)) is not None:
        campos["structured_hint"] = m.group(1)
    elif (m := re.fullmatch(r'com rótulo "(.*)"', resto)) is not None:
        campos["context"] = m.group(1)
    elif (
        m := re.fullmatch(
            r'com um rótulo de (\d+) caracteres iniciado por "([^"]*)" '
            r'e terminado em "([^"]*)"',
            resto,
        )
    ) is not None:
        tamanho, inicio, fim = int(m.group(1)), m.group(2), m.group(3)
        contexto = inicio + " " + "." * (tamanho - len(inicio) - len(fim) - 2) + " " + fim
        assert len(contexto) == tamanho
        campos["context"] = contexto
    elif (
        m := re.fullmatch(r'com um contactType de (\d+) caracteres iniciado por "([^"]*)"', resto)
    ) is not None:
        tamanho, inicio = int(m.group(1)), m.group(2)
        campos["structured_hint"] = inicio + " " + "x" * (tamanho - len(inicio) - 1)
    else:
        raise AssertionError(f"contexto não reconhecido: {resto!r}")
    return ExtractedContact(**campos)


@pytest.fixture
def cls() -> Cls:
    return Cls()


@given(parsers.re(r'^o classificador por regras na versão "(?P<versao>[^"]*)"$'))
def _dado_classificador(cls: Cls, versao: str) -> None:
    assert versao == RULESET_VERSION
    cls.classifier = RuleBasedContactClassifier()


@when(
    parsers.re(
        r"^o classificador recebe (?:(?P<vezes>\d+) vezes )?o (?P<tipo>EMAIL|PHONE) "
        r'"(?P<valor>[^"]*)" (?P<resto>.+)$'
    )
)
def _quando_classificador_recebe(
    cls: Cls,
    log_lines: list[str],
    vezes: str | None,
    tipo: str,
    valor: str,
    resto: str,
) -> None:
    # `log_lines` entra aqui de propósito: a captura de log começa antes da chamada (R11).
    contato = montar(tipo, valor, resto)
    cls.contact = contato
    classificador = _classificador(cls)
    for _ in range(int(vezes or "1") - 1):
        cls.results.append(classificador.classify(contato))
    inicio = time.perf_counter()
    resposta = classificador.classify(contato)
    cls.elapsed_ms = (time.perf_counter() - inicio) * 1000
    cls.results.append(resposta)


@then(parsers.re(r"^o departamento é (?P<dep>[A-Z_]+)$"))
def _entao_departamento(cls: Cls, dep: str) -> None:
    assert _ultima(cls).department is Department[dep]


@then(parsers.re(r"^a confiança é (?P<valor>\d+\.\d+)$"))
def _entao_confianca(cls: Cls, valor: str) -> None:
    assert _ultima(cls).confidence == float(valor)


@then(parsers.re(r'^o rule_id é "(?P<rule_id>[^"]*)"$'))
def _entao_rule_id(cls: Cls, rule_id: str) -> None:
    assert _ultima(cls).rule_id == rule_id


@then(parsers.re(r"^o rule_id é ausente$"))
def _entao_rule_id_ausente(cls: Cls) -> None:
    assert _ultima(cls).rule_id is None


@then(parsers.re(r'^o rule_id não contém "(?P<texto>[^"]*)"$'))
def _entao_rule_id_nao_contem(cls: Cls, texto: str) -> None:
    rule_id = _ultima(cls).rule_id
    assert rule_id is not None
    assert texto not in rule_id


@then(parsers.re(r"^todas as respostas são idênticas$"))
def _entao_todas_identicas(cls: Cls) -> None:
    assert len(cls.results) == 1000
    primeira = cls.results[0]
    assert all(resposta == primeira for resposta in cls.results)


@then(parsers.re(r"^a classificação termina em menos de (?P<ms>\d+) milissegundos$"))
def _entao_tempo(cls: Cls, ms: str) -> None:
    assert cls.elapsed_ms < int(ms)


@then(parsers.re(r"^a resposta contém apenas departamento, confiança e rule_id$"))
def _entao_so_tres_campos(cls: Cls) -> None:
    resposta = _ultima(cls)
    assert type(resposta) is ContactClassification
    assert set(type(resposta).model_fields) == {"department", "confidence", "rule_id"}


@then(parsers.re(r"^nenhum valor de contato novo foi criado$"))
def _entao_sem_valor_novo(cls: Cls) -> None:
    texto = _ultima(cls).model_dump_json()
    assert "@" not in texto
    assert "empresa.example" not in texto


@then(parsers.re(r"^a resposta é idêntica à do mesmo contato sem marca$"))
def _entao_identica_sem_marca(cls: Cls) -> None:
    assert cls.contact is not None
    sem_marca = cls.contact.model_copy(update={"looks_personal": False, "deobfuscated": False})
    assert _classificador(cls).classify(sem_marca) == _ultima(cls)


@given(parsers.re(r"^a contagem de contatos por departamento (?P<contagem>.+)$"))
def _dado_contagem(cls: Cls, contagem: str) -> None:
    if contagem == "vazia":
        cls.counts = {}
        return
    contagens: dict[Department, int] = {}
    for par in contagem.split(", "):
        nome, _, numero = par.partition("=")
        contagens[Department[nome]] = int(numero)
    cls.counts = contagens


@when(parsers.re(r"^calculo a taxa de UNKNOWN$"))
def _quando_calculo_taxa(cls: Cls) -> None:
    cls.rate = unknown_rate(cls.counts)


@then(parsers.re(r"^a taxa é (?P<taxa>ausente|\d+\.\d{4})$"))
def _entao_taxa(cls: Cls, taxa: str) -> None:
    if taxa == "ausente":
        assert cls.rate is None
    else:
        assert cls.rate == Decimal(taxa)
        assert str(cls.rate) == taxa
