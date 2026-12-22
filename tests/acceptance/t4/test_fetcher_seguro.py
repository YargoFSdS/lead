"""Steps de ação e de verificação do fetcher seguro (spec 04 §7.1; plano T4-03).

Os steps de preparação ficam em `conftest.py`. Os passos comuns a outros arquivos (DNS, requisição
HTTP e sleep reais) também estão lá. Aqui ficam só os que são do `fetcher_seguro.feature`.
"""

from __future__ import annotations

import asyncio
import itertools
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any

from pytest_bdd import parsers, scenarios, then, when

from app.core.errors import ConfigError
from app.domain.enums import FetchStatus
from app.providers.http.codes import (
    FETCH_STATUS_BY_CODE,
    FetchCode,
    FetchOutcome,
    code_is_retryable,
)
from tests.fixtures.t4.rede import Sent

if TYPE_CHECKING:
    from tests.acceptance.t4.conftest import T4World

RunFn = Callable[[Awaitable[Any]], Any]
SEGREDO_DA_URL = "senha-ficticia"


def _ultima(t4: T4World) -> FetchOutcome:
    assert t4.outcomes, "nenhuma busca foi feita"
    outcome: FetchOutcome = t4.outcomes[-1]
    return outcome


def _paginas(t4: T4World) -> list[Sent]:
    paginas = t4.net.pages()
    assert paginas, "nenhuma requisição de página foi feita"
    return paginas


def _ultima_pagina(t4: T4World) -> Sent:
    return _paginas(t4)[-1]


def _busca(t4: T4World, run: RunFn, url: str) -> None:
    try:
        outcome: FetchOutcome = run(t4.fetcher().fetch_detailed(url))
    except ConfigError as erro:
        t4.error = erro
        return
    t4.outcomes.append(outcome)


async def _duas_buscas(
    t4: T4World, primeira: str, segunda: str
) -> tuple[FetchOutcome, FetchOutcome]:
    fetcher = t4.fetcher()
    resultado = await asyncio.gather(
        fetcher.fetch_detailed(primeira), fetcher.fetch_detailed(segunda)
    )
    return resultado[0], resultado[1]


@when(parsers.re(r'o fetcher busca "(?P<url>[^"]*)"'))
def _quando_busca(url: str, t4: T4World, run: RunFn) -> None:
    _busca(t4, run, url)


@when(parsers.re(r'o fetcher busca "(?P<url>[^"]*)" com o relógio falso'))
def _quando_busca_relogio(url: str, t4: T4World, run: RunFn) -> None:
    _busca(t4, run, url)


@when(parsers.re(r'o fetcher busca "(?P<primeira>[^"]*)" e depois "(?P<segunda>[^"]*)"'))
def _quando_busca_duas(primeira: str, segunda: str, t4: T4World, run: RunFn) -> None:
    for url in (primeira, segunda):
        _busca(t4, run, url)


@when(
    parsers.re(
        r'o fetcher busca "(?P<primeira>[^"]*)" e depois "(?P<segunda>[^"]*)" com o relógio falso'
    )
)
def _quando_busca_duas_relogio(primeira: str, segunda: str, t4: T4World, run: RunFn) -> None:
    for url in (primeira, segunda):
        _busca(t4, run, url)


@when(
    parsers.re(
        r'2 buscas a "(?P<primeira>[^"]*)" e "(?P<segunda>[^"]*)" são disparadas ao mesmo tempo'
    )
)
def _quando_buscas_simultaneas(primeira: str, segunda: str, t4: T4World, run: RunFn) -> None:
    t4.outcomes.extend(run(_duas_buscas(t4, primeira, segunda)))


@then("a busca tem sucesso")
def _entao_busca_sucesso(t4: T4World) -> None:
    outcome = _ultima(t4)
    assert outcome.code is None
    assert outcome.page.status == FetchStatus.OK


@then("as duas buscas têm sucesso")
def _entao_duas_buscas_sucesso(t4: T4World) -> None:
    assert len(t4.outcomes) == 2
    for outcome in t4.outcomes:
        assert outcome.code is None
        assert outcome.page.status == FetchStatus.OK


@then(parsers.re(r"a busca falha com o código (?P<codigo>[A-Z_]+)"))
def _entao_busca_falha(codigo: str, t4: T4World) -> None:
    code = FetchCode(codigo)
    outcome = _ultima(t4)
    assert outcome.code == code
    assert outcome.page.status == FETCH_STATUS_BY_CODE[code]
    assert outcome.page.text is None


@then("o erro é retentável")
def _entao_erro_retentavel(t4: T4World) -> None:
    outcome = _ultima(t4)
    assert outcome.code is not None
    assert code_is_retryable(outcome.code, outcome.page.http_status) is True


@then("o erro não é retentável")
def _entao_erro_nao_retentavel(t4: T4World) -> None:
    outcome = _ultima(t4)
    assert outcome.code is not None
    assert code_is_retryable(outcome.code, outcome.page.http_status) is False


@then(parsers.re(r"o erro carrega o status (?P<n>\d+)$"))
def _entao_erro_carrega_status(n: str, t4: T4World) -> None:
    assert _ultima(t4).page.http_status == int(n)


@then(parsers.re(r"o erro carrega retry_after de (?P<n>\d+) segundos"))
def _entao_erro_retry_after(n: str, t4: T4World) -> None:
    assert _ultima(t4).page.retry_after_seconds == float(n)


@then(parsers.re(r"o erro informa que a recusa ocorreu no salto (?P<n>\d+)"))
def _entao_erro_salto(n: str, t4: T4World) -> None:
    assert _ultima(t4).hop == int(n)


@then(parsers.re(r'houve exatamente (?P<n>\d+) consulta DNS para "(?P<host>[^"]*)"'))
def _entao_consultas_dns(n: str, host: str, t4: T4World) -> None:
    assert t4.fakes.dns.host_calls.count(host) == int(n)


@then("nenhuma requisição de página foi feita")
def _entao_sem_requisicao_pagina(t4: T4World) -> None:
    assert t4.net.pages() == []


@then(parsers.re(r"houve exatamente (?P<n>\d+) requisi(?:ção|ções) de página"))
def _entao_n_requisicoes_pagina(n: str, t4: T4World) -> None:
    assert len(t4.net.pages()) == int(n)


@then(parsers.re(r'nenhuma requisição HTTP foi enviada a "(?P<ip>[^"]*)"'))
def _entao_sem_requisicao_para_ip(ip: str, t4: T4World) -> None:
    assert all(s.ip != ip for s in t4.net.sent)


@then(parsers.re(r'nenhuma requisição de página foi enviada a "(?P<ip>[^"]*)"'))
def _entao_sem_pagina_para_ip(ip: str, t4: T4World) -> None:
    assert all(s.ip != ip for s in t4.net.pages())


@then(
    parsers.re(
        r'houve exatamente (?P<n>\d+) requisição para "(?P<caminho>[^"]*)" de "(?P<host>[^"]*)"'
    )
)
def _entao_n_requisicoes_caminho(n: str, caminho: str, host: str, t4: T4World) -> None:
    consultas = [s for s in t4.net.sent if s.host == host and s.path.split("?", 1)[0] == caminho]
    assert len(consultas) == int(n)


@then("a senha da URL não aparece no log nem na mensagem do erro")
def _entao_senha_oculta(t4: T4World, log_lines: list[str]) -> None:
    assert all(SEGREDO_DA_URL not in linha for linha in log_lines)
    for outcome in t4.outcomes:
        assert SEGREDO_DA_URL not in repr(outcome)
    if t4.error is not None:
        assert SEGREDO_DA_URL not in str(t4.error)


@then(parsers.re(r'a requisição de página foi enviada à URL "(?P<url>[^"]*)"'))
def _entao_primeira_pagina_url(url: str, t4: T4World) -> None:
    assert _paginas(t4)[0].url == url


@then(parsers.re(r'a segunda requisição de página foi enviada à URL "(?P<url>[^"]*)"'))
def _entao_segunda_pagina_url(url: str, t4: T4World) -> None:
    assert _paginas(t4)[1].url == url


@then(parsers.re(r'a requisição levou o cabeçalho Host "(?P<valor>[^"]*)"'))
def _entao_cabecalho_host(valor: str, t4: T4World) -> None:
    assert _ultima_pagina(t4).headers["host"] == valor


@then(parsers.re(r'a requisição levou o cabeçalho User-Agent "(?P<valor>[^"]*)"'))
def _entao_cabecalho_user_agent(valor: str, t4: T4World) -> None:
    assert _ultima_pagina(t4).headers["user-agent"] == valor


@then(parsers.re(r'a requisição levou a extensão sni_hostname "(?P<host>[^"]*)"'))
def _entao_sni(host: str, t4: T4World) -> None:
    assert _ultima_pagina(t4).extensions.get("sni_hostname") == host


@then("a requisição usou o método GET")
def _entao_metodo_get(t4: T4World) -> None:
    assert _ultima_pagina(t4).method == "GET"


@then("nenhuma requisição levou o cabeçalho Cookie")
def _entao_sem_cookie(t4: T4World) -> None:
    assert all("cookie" not in s.headers for s in t4.net.sent)


@then("nenhuma requisição levou o cabeçalho Authorization")
def _entao_sem_authorization(t4: T4World) -> None:
    assert all("authorization" not in s.headers for s in t4.net.sent)


@then(parsers.re(r'a página devolvida tem final_url "(?P<url>[^"]*)"'))
def _entao_final_url(url: str, t4: T4World) -> None:
    assert _ultima(t4).page.final_url == url


@then(parsers.re(r"a página devolvida tem status (?P<status>[A-Z_]+)$"))
def _entao_pagina_status(status: str, t4: T4World) -> None:
    assert _ultima(t4).page.status == FetchStatus(status)


@then("a página devolvida não tem texto")
def _entao_pagina_sem_texto(t4: T4World) -> None:
    assert _ultima(t4).page.text is None


@then("o corpo da resposta não foi lido")
def _entao_corpo_nao_lido(t4: T4World) -> None:
    # Vale também quando nenhuma página foi requisitada (ADDRESS_MISMATCH no robots).
    assert all(not s.body_started for s in t4.net.sent)


@then(parsers.re(r"no máximo (?P<n>\d+) bytes do corpo foram lidos"))
def _entao_limite_bytes(n: str, t4: T4World) -> None:
    assert sum(s.body_bytes for s in t4.net.sent) <= int(n)


@then(parsers.re(r'a busca levanta o erro de configuração "(?P<codigo>[A-Z_]+)"'))
def _entao_erro_configuracao(codigo: str, t4: T4World) -> None:
    assert isinstance(t4.error, ConfigError)
    assert t4.error.code == codigo


@then(
    parsers.re(r'em nenhum instante houve mais de 1 requisição em andamento para "(?P<host>[^"]*)"')
)
def _entao_uma_por_vez(host: str, t4: T4World) -> None:
    assert t4.net.max_in_flight.get(host, 0) <= 1


@then(
    parsers.re(
        r'entre o fim de cada requisição a "(?P<host>[^"]*)" e o início da seguinte '
        r"passou pelo menos (?P<n>\d+) segundo do relógio falso"
    )
)
def _entao_pausa_entre_requisicoes(host: str, n: str, t4: T4World) -> None:
    do_host = [s for s in t4.net.sent if s.host == host]
    for anterior, seguinte in itertools.pairwise(do_host):
        assert anterior.ended_at is not None
        assert seguinte.started_at - anterior.ended_at >= int(n)


@then(parsers.re(r"o relógio falso registrou pelo menos (?P<n>\d+) segundos de pausa"))
def _entao_relogio_pausas(n: str, t4: T4World) -> None:
    assert sum(t4.fetcher_clock.slept) >= int(n)


scenarios("t4/fetcher_seguro.feature")
