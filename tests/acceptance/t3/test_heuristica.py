"""Steps de `heuristica.feature` e `heuristica_auditoria.feature`.

Spec 03 §6.2 (R8 a R11); plano T3-09.

Os `Dado` e `Então` comuns (empresa, DNS, sites, estado, contador, log) vêm de
`tests/acceptance/t3/conftest.py`. Aqui ficam só os passos que a heurística precisa: a ordem e
o conjunto de candidatos consultados no DNS e a evidência do vínculo.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any
from urllib.parse import urlsplit

from pytest_bdd import parsers, scenarios, then
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.normalize import normalize_fqdn
from app.domain.enums import EvidenceKind
from app.repositories.models import CompanyDomainRow
from tests.conftest import Fakes
from tests.fixtures.t3.banco import evidence_of_link

scenarios("t3/heuristica.feature", "t3/heuristica_auditoria.feature")


def _consultados_no_dns(fakes: Fakes) -> list[str]:
    """Candidatos consultados no DNS: sem os nomes `www.` e sem repetição, na ordem da consulta."""
    vistos: list[str] = []
    for host in fakes.dns.host_calls:
        if host.startswith("www.") or host in vistos:
            continue
        vistos.append(host)
    return vistos


@then(parsers.re(r"^os candidatos consultados no DNS foram, nesta ordem:$"))
def _heur_ordem_dos_candidatos(datatable: list[list[str]], fakes: Fakes) -> None:
    _cabecalho, *linhas = datatable
    esperados = [linha[0] for linha in linhas]
    consultados = _consultados_no_dns(fakes)
    assert consultados == esperados, f"consultados {consultados}, esperados {esperados}"


@then(parsers.re(r"^exatamente (?P<n>\d+) candidatos de heurística foram consultados no DNS$"))
def _heur_quantidade_consultados(n: str, fakes: Fakes) -> None:
    consultados = _consultados_no_dns(fakes)
    assert len(consultados) == int(n), f"{len(consultados)} consultado(s), esperado {n}"


@then(parsers.re(r'^nenhum candidato consultado no DNS contém "(?P<valor>[^"]*)"$'))
def _heur_nenhum_consultado_contem(valor: str, fakes: Fakes) -> None:
    achados = [host for host in fakes.dns.host_calls if valor in host]
    assert not achados, f"candidato(s) consultado(s) com o trecho proibido: {len(achados)}"


@then(
    parsers.re(
        r"^o vínculo tem evidência do tipo (?P<tipo>[A-Z_]+) "
        r'com URL de origem em "(?P<fqdn>[^"]*)"$'
    )
)
def _heur_evidencia_do_vinculo(
    tipo: str,
    fqdn: str,
    t3: Any,
    db_session: AsyncSession,
    run: Callable[..., Any],
) -> None:
    link = t3.last_link
    assert isinstance(link, CompanyDomainRow), "nenhum vínculo foi verificado antes deste passo"
    dominio = normalize_fqdn(fqdn)
    assert dominio is not None, f"domínio inválido no cenário: {fqdn}"
    evidencias = run(evidence_of_link(db_session, link.id))
    tipos = [item.kind for item in evidencias]
    assert EvidenceKind(tipo) in tipos, f"evidências do vínculo: {tipos}, esperado {tipo}"
    urls = [
        item.source_url
        for item in evidencias
        if item.kind == EvidenceKind(tipo)
        and urlsplit(item.source_url).hostname in (dominio, f"www.{dominio}")
    ]
    assert urls, f"nenhuma evidência {tipo} com URL de origem em {dominio}"
