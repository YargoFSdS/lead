"""Cenários de supressão (spec 08, §7.6). Os steps entram nas tarefas seguintes da T8.

O cenário `@pendente` (R26, etapas do pipeline) é escrito aqui e pulado: a implementação real
das etapas está nas trilhas T1, T4 e T6, e a ponta a ponta roda na Fase 2.

Steps compartilhados (configuração da API, `a empresa … ativa`, contatos de site, verificação,
hash inserido, banco inacessível, corpo e log) ficam em `tests/acceptance/t8/conftest.py`.
"""

from __future__ import annotations

import hashlib
import hmac
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any
from uuid import UUID

import pytest
from pytest_bdd import given, parsers, scenario, scenarios, then, when
from sqlalchemy import Text, cast, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import FrozenClock
from app.core.normalize import normalize_email, normalize_phone_br
from app.core.settings import Settings
from app.domain.deps import Deps
from app.domain.enums import ContactOrigin, ContactType, DomainLinkStatus, SuppressionReason
from app.repositories import contacts as contacts_repo
from app.repositories import domains as domains_repo
from app.repositories import suppression as suppression_repo
from app.repositories.models import (
    CompanyDomainEvidenceRow,
    CompanyDomainRow,
    ContactCheckRow,
    ContactRow,
    DomainRow,
    EvidenceRow,
    SuppressionRow,
)
from app.repositories.types import ContactUpsert
from app.services.compliance.checker import PostgresSuppressionChecker
from tests.acceptance.t8 import _http
from tests.acceptance.t8._banco import contar, em_tx
from tests.acceptance.t8.conftest import T8State, t8_app, t8_deps, t8_pepper
from tests.acceptance.t8.factories import attach, raw_site_contact, set_evidence

ROTA_SUPRESSAO = "/api/v1/privacy/suppressions"
DOMINIO = "empresa-alfa.example"


def _supressao(verbo: str) -> str:
    """Regex do passo de supressão; `verbo` é `suprime` (Quando) ou `suprimiu` (Dado)."""
    return (
        rf'^o cliente autenticado {verbo} o "(?P<tipo>[^"]*)" "(?P<valor>[^"]*)"'
        r' com motivo "(?P<motivo>[^"]*)"$'
    )


@dataclass
class _Observado:
    """O que um `Quando` observou e o `Então` confere (verificador, repositório, vínculo)."""

    resultado: Any = None
    erro: BaseException | None = None
    consultas: int = 0
    vinculo_id: UUID | None = None


@pytest.fixture
def observado() -> _Observado:
    return _Observado()


def _digest(valor: str, pepper: bytes) -> str:
    """HMAC-SHA256 calculado no próprio teste (não com `value_hash`, que é o código sob teste)."""
    return hmac.new(pepper, valor.encode("utf-8"), hashlib.sha256).hexdigest()


def _tipo(valor: str) -> ContactType:
    return ContactType.EMAIL if "@" in valor else ContactType.PHONE


def _normalizado(tipo: ContactType, valor: str) -> str:
    normalizado = normalize_email(valor) if tipo is ContactType.EMAIL else normalize_phone_br(valor)
    assert normalizado is not None, "valor do teste deveria ser normalizável"
    return normalizado


def _resposta(t8: T8State) -> Any:
    assert t8.response is not None, (
        f"a aplicação não devolveu resposta (exceção {type(t8.error).__name__})"
    )
    return t8.response


def _suprime(
    t8: T8State, deps: Deps, settings: Settings, run: Any, tipo: str, valor: str, motivo: str
) -> None:
    """Chama `POST /privacy/suppressions` e guarda a resposta; exceção vai para `t8.error`."""
    if t8.app is None:
        t8.app = t8_app(t8, t8_deps(t8, deps, settings))
    corpo = {"type": tipo, "value": valor, "reason": motivo}
    try:
        t8.response = _http.call(run, t8.app, "POST", ROTA_SUPRESSAO, key=t8.api_key, json=corpo)
        t8.error = None
    except NotImplementedError:
        raise  # stub de outra tarefa: falha de verdade, não erro da aplicação
    except Exception as exc:
        t8.error = exc
        t8.response = None


def _verificador(t8: T8State, settings: Settings) -> PostgresSuppressionChecker:
    return PostgresSuppressionChecker(t8.session_factory, pepper=t8_pepper(t8, settings))


def _id_da_empresa(t8: T8State, nome: str) -> UUID:
    registro = t8.names[nome]  # CompanyRow (ou o próprio id, se o step guardou só o id)
    identificador: UUID = registro.id if hasattr(registro, "id") else registro
    return identificador


def _vinculo(t8: T8State, run: Any, nome: str, fqdn: str) -> tuple[UUID, DomainLinkStatus]:
    """Id e status do vínculo da empresa com o domínio, lidos numa transação própria."""
    empresa_id = _id_da_empresa(t8, nome)
    consulta = (
        select(CompanyDomainRow.id, CompanyDomainRow.status)
        .join(DomainRow, DomainRow.id == CompanyDomainRow.domain_id)
        .where(CompanyDomainRow.company_id == empresa_id, DomainRow.fqdn == fqdn)
    )

    async def _busca(sessao: AsyncSession) -> tuple[UUID, DomainLinkStatus]:
        linha = (await sessao.execute(consulta)).one()
        return linha[0], linha[1]

    return em_tx(run, t8.session_factory, _busca)


def _trecho(run: Any, sf: Any, evidence_id: UUID) -> str:
    async def _le(sessao: AsyncSession) -> str:
        consulta = select(EvidenceRow.excerpt).where(EvidenceRow.id == evidence_id)
        return (await sessao.execute(consulta)).scalar_one()

    return em_tx(run, sf, _le)


def _textos_da_lista(run: Any, sf: Any) -> list[str]:
    """Todas as colunas de `suppression_list`, cada uma como texto."""
    colunas = [cast(coluna, Text) for coluna in SuppressionRow.__table__.columns]

    async def _le(sessao: AsyncSession) -> list[str]:
        linhas = (await sessao.execute(select(*colunas))).all()
        return [str(valor) for linha in linhas for valor in linha if valor is not None]

    return em_tx(run, sf, _le)


# ---------- configuração ----------


@given(parsers.re(r'^SUPPRESSION_PEPPER configurado como "(?P<pepper>[^"]*)"$'))
def pepper_configurado(t8: T8State, pepper: str) -> None:
    t8.pepper = pepper
    t8.app = None


# ---------- supressão ----------


@when(parsers.re(_supressao("suprime")))
def cliente_suprime(
    t8: T8State, deps: Deps, settings: Settings, run: Any, tipo: str, valor: str, motivo: str
) -> None:
    _suprime(t8, deps, settings, run, tipo, valor, motivo)


@given(parsers.re(_supressao("suprimiu")))
def cliente_suprimiu(
    t8: T8State, deps: Deps, settings: Settings, run: Any, tipo: str, valor: str, motivo: str
) -> None:
    _suprime(t8, deps, settings, run, tipo, valor, motivo)
    assert _resposta(t8).status_code in (200, 201)


@given(
    parsers.re(
        r'^um contato de site "(?P<valor>[^"]*)" foi inserido diretamente no banco'
        r" depois da supressão$"
    )
)
def contato_inserido_direto(
    t8: T8State, settings: Settings, run: Any, clock: FrozenClock, valor: str
) -> None:
    raw_site_contact(
        run,
        t8.session_factory,
        now=clock.now(),
        valor=valor,
        fqdn=DOMINIO,
        pepper=t8_pepper(t8, settings),
    )


@given(parsers.re(r"^a gravação da supressão falha com erro de banco depois de apagar o contato$"))
def gravacao_falha(monkeypatch: pytest.MonkeyPatch) -> None:
    original = suppression_repo.add_suppression

    async def falha_depois_de_apagar(session: AsyncSession, **kwargs: Any) -> Any:
        await original(session, **kwargs)  # apaga o contato e grava a supressão...
        raise OperationalError("falha simulada", {}, Exception("falha simulada"))  # ...e falha

    monkeypatch.setattr(suppression_repo, "add_suppression", falha_depois_de_apagar)


@given(parsers.re(r'^a evidência do contato tem o trecho "(?P<trecho>[^"]*)"$'))
def evidencia_tem_trecho(t8: T8State, run: Any, trecho: str) -> None:
    set_evidence(run, t8.session_factory, evidence_id=t8.last_evidence_id, excerpt=trecho)


@given(
    parsers.re(
        r'^a mesma evidência sustenta o vínculo da empresa "(?P<nome>[^"]*)"'
        r' com o domínio "(?P<fqdn>[^"]*)"$'
    )
)
def mesma_evidencia_sustenta(
    t8: T8State, run: Any, observado: _Observado, nome: str, fqdn: str
) -> None:
    vinculo_id, _ = _vinculo(t8, run, nome, fqdn)
    attach(run, t8.session_factory, link_id=vinculo_id, evidence_id=t8.last_evidence_id)
    observado.vinculo_id = vinculo_id


@when(
    parsers.re(
        r'^o repositório de contatos recebe o contato de site "(?P<valor>[^"]*)"'
        r' para o domínio "(?P<fqdn>[^"]*)"$'
    )
)
def repositorio_recebe(
    t8: T8State,
    settings: Settings,
    run: Any,
    clock: FrozenClock,
    observado: _Observado,
    valor: str,
    fqdn: str,
) -> None:
    tipo = _tipo(valor)
    normalizado = _normalizado(tipo, valor)
    pepper = t8_pepper(t8, settings)
    now = clock.now()

    async def _grava(sessao: AsyncSession) -> UUID | None:
        dominio = await domains_repo.get_or_create_domain(sessao, fqdn)
        dados = ContactUpsert(
            type=tipo,
            normalized_value=normalizado,
            origin=ContactOrigin.SITE,
            domain_id=dominio.id,
        )
        return await contacts_repo.upsert_contact(sessao, dados, pepper=pepper, now=now)

    observado.resultado = em_tx(run, t8.session_factory, _grava)


@when(
    parsers.re(
        r'^o verificador de supressão é consultado com o "(?P<tipo>[^"]*)" "(?P<valor>[^"]*)"$'
    )
)
def verificador_consultado(
    t8: T8State, settings: Settings, run: Any, observado: _Observado, tipo: str, valor: str
) -> None:
    contato = ContactType(tipo)
    normalizado = _normalizado(contato, valor)
    checker = _verificador(t8, settings)
    try:
        observado.resultado = run(checker.is_suppressed(contato, normalizado))
        observado.erro = None
    except NotImplementedError:
        raise
    except Exception as exc:  # falha fechada: o verificador levanta, não responde "não suprimido"
        observado.erro = exc
        observado.resultado = None


@when(parsers.re(r"^o verificador de supressão filtra os e-mails (?P<lista>.+)$"))
def verificador_filtra(
    t8: T8State,
    settings: Settings,
    run: Any,
    monkeypatch: pytest.MonkeyPatch,
    observado: _Observado,
    lista: str,
) -> None:
    valores = re.findall(r'"([^"]*)"', lista)
    original = suppression_repo.suppressed_hashes

    async def espiao(
        session: AsyncSession, contact_type: ContactType, hashes: Sequence[str]
    ) -> set[str]:
        observado.consultas += 1
        return await original(session, contact_type, hashes)

    monkeypatch.setattr(suppression_repo, "suppressed_hashes", espiao)
    itens = [(ContactType.EMAIL, _normalizado(ContactType.EMAIL, v)) for v in valores]
    observado.resultado = run(_verificador(t8, settings).filter_suppressed(itens))


# ---------- verificações ----------


@then(
    parsers.re(
        r"^a lista de supressão tem (?P<n>\d+) registros?"
        r'(?: de tipo "(?P<tipo>[^"]*)" e motivo "(?P<motivo>[^"]*)")?$'
    )
)
def lista_tem(
    t8: T8State, run: Any, n: str, tipo: str | None = None, motivo: str | None = None
) -> None:
    sf = t8.session_factory
    assert contar(run, sf, SuppressionRow) == int(n)
    if tipo is not None and motivo is not None:
        filtro = (
            SuppressionRow.type == ContactType(tipo),
            SuppressionRow.reason == SuppressionReason(motivo),
        )
        assert contar(run, sf, SuppressionRow, *filtro) == int(n)


@then(
    parsers.re(r'^o hash gravado é o HMAC-SHA256 de "(?P<valor>[^"]*)" com o pepper configurado$')
)
def hash_gravado_e_hmac(t8: T8State, settings: Settings, run: Any, valor: str) -> None:
    digest = _digest(valor, t8_pepper(t8, settings))
    filtro = SuppressionRow.value_hash == digest
    assert contar(run, t8.session_factory, SuppressionRow, filtro) == 1


@then(
    parsers.re(r'^o texto "(?P<texto>[^"]*)" não aparece em nenhuma coluna da lista de supressão$')
)
def texto_fora_da_lista(t8: T8State, run: Any, texto: str) -> None:
    for valor in _textos_da_lista(run, t8.session_factory):
        assert texto not in valor, "o valor em claro apareceu na lista de supressão"


@then(
    parsers.re(
        r'^o corpo tem "(?P<campo>[^"]*)" (?P<n>\d+)'
        r'(?: e "(?P<campo2>[^"]*)" (?P<n2>\d+))?$'
    )
)
def corpo_tem_contagens_supressao(
    t8: T8State, campo: str, n: str, campo2: str | None = None, n2: str | None = None
) -> None:
    corpo = _resposta(t8).json()
    assert corpo[campo] == int(n)
    if campo2 is not None and n2 is not None:
        assert corpo[campo2] == int(n2)


@then(parsers.re(r'^o corpo tem "(?P<campo>[^"]*)" igual a (?P<valor>true|false)$'))
def corpo_tem_booleano(t8: T8State, campo: str, valor: str) -> None:
    assert _resposta(t8).json()[campo] is (valor == "true")


@then(parsers.re(r'^não existe contato com o hash de "(?P<valor>[^"]*)"$'))
def nao_existe_contato(t8: T8State, settings: Settings, run: Any, valor: str) -> None:
    digest = _digest(valor, t8_pepper(t8, settings))
    filtro = ContactRow.value_hash == digest
    assert contar(run, t8.session_factory, ContactRow, filtro) == 0


@then(parsers.re(r'^não existe verificação com o hash de "(?P<valor>[^"]*)"$'))
def nao_existe_verificacao(t8: T8State, settings: Settings, run: Any, valor: str) -> None:
    digest = _digest(valor, t8_pepper(t8, settings))
    filtro = ContactCheckRow.value_hash == digest
    assert contar(run, t8.session_factory, ContactCheckRow, filtro) == 0


@then(parsers.re(r'^o contato "(?P<valor>[^"]*)" continua armazenado$'))
def contato_continua(t8: T8State, settings: Settings, run: Any, valor: str) -> None:
    digest = _digest(valor, t8_pepper(t8, settings))
    filtro = ContactRow.value_hash == digest
    assert contar(run, t8.session_factory, ContactRow, filtro) == 1


@then(parsers.re(r"^a evidência do contato não existe mais$"))
def evidencia_nao_existe(t8: T8State, run: Any) -> None:
    filtro = EvidenceRow.id == t8.last_evidence_id
    assert contar(run, t8.session_factory, EvidenceRow, filtro) == 0


@then(parsers.re(r"^a evidência continua existindo e ligada ao vínculo$"))
def evidencia_continua(t8: T8State, run: Any, observado: _Observado) -> None:
    sf = t8.session_factory
    assert contar(run, sf, EvidenceRow, EvidenceRow.id == t8.last_evidence_id) == 1
    ligacao = (
        CompanyDomainEvidenceRow.company_domain_id == observado.vinculo_id,
        CompanyDomainEvidenceRow.evidence_id == t8.last_evidence_id,
    )
    assert contar(run, sf, CompanyDomainEvidenceRow, *ligacao) == 1


@then(parsers.re(r'^o trecho da evidência é "(?P<trecho>[^"]*)"$'))
def trecho_da_evidencia(t8: T8State, run: Any, trecho: str) -> None:
    assert _trecho(run, t8.session_factory, t8.last_evidence_id) == trecho


@then(
    parsers.re(
        r'^o vínculo da empresa "(?P<nome>[^"]*)" com o domínio "(?P<fqdn>[^"]*)"'
        r" continua (?P<status>[A-Z_]+)$"
    )
)
def vinculo_continua(t8: T8State, run: Any, nome: str, fqdn: str, status: str) -> None:
    _, atual = _vinculo(t8, run, nome, fqdn)
    assert atual == DomainLinkStatus(status)


@then(parsers.re(r"^nenhum contato é gravado$"))
def nenhum_contato_gravado(t8: T8State, run: Any) -> None:
    assert contar(run, t8.session_factory, ContactRow) == 0


@then(parsers.re(r"^o repositório não devolve identificador de contato$"))
def repositorio_nao_devolve(observado: _Observado) -> None:
    assert observado.resultado is None


@then(parsers.re(r"^o verificador responde (?P<resposta>sim|não)$"))
def verificador_responde(observado: _Observado, resposta: str) -> None:
    assert observado.erro is None, "o verificador falhou e não deveria"
    esperado = resposta == "sim"
    assert observado.resultado is esperado


@then(parsers.re(r"^o verificador levanta erro$"))
def verificador_levanta(observado: _Observado) -> None:
    assert observado.erro is not None


@then(parsers.re(r'^o verificador não responde "não suprimido"$'))
def verificador_nao_responde_nao_suprimido(observado: _Observado) -> None:
    assert observado.erro is not None
    assert observado.resultado is not False


@then(parsers.re(r'^o verificador devolve exatamente o e-mail "(?P<valor>[^"]*)"$'))
def verificador_devolve_exato(observado: _Observado, valor: str) -> None:
    esperado = {(ContactType.EMAIL, _normalizado(ContactType.EMAIL, valor))}
    assert observado.resultado == esperado


@then(parsers.re(r"^o verificador fez (?P<n>\d+) consultas? ao banco$"))
def verificador_consultas(observado: _Observado, n: str) -> None:
    assert observado.consultas == int(n)


@pytest.mark.skip(reason="@pendente: T1, T4 e T6; ponta a ponta na Fase 2")
@scenario(
    "t8/supressao.feature",
    "etapas do pipeline consultam a supressão antes de agir",
)
def test_etapas_do_pipeline_consultam_a_supressao_antes_de_agir() -> None:
    """Pulado: ver o módulo."""


scenarios("t8/supressao.feature")
