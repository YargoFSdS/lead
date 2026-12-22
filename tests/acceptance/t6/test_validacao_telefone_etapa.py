"""Validação de telefone na etapa (spec 06, §7.4, R22 e R23, R12 em telefone).

Seis cenários de `validacao_telefone.feature` que passam pela etapa, ligados por nome (P1). Os
três cenários puros ficam em `test_validacao_telefone.py`. Steps usados só aqui: os de
"sem indicação de linha ativa" e "nenhuma chamada de rede". Vermelhos até a T6-13 (handler
gratuito) e a T6-15 (handler pago).
"""

from __future__ import annotations

from typing import Any

from pytest_bdd import parsers, scenario, then

from tests.conftest import Fakes

# Chaves e valores de texto que nunca podem aparecer numa verificação de telefone (R22).
_TERMOS_PROIBIDOS = ("active", "ativ", "carrier", "owner", "whatsapp")


@then(
    parsers.re(
        r"a verificação não contém indicação de linha ativa, titularidade ou aplicativo de mensagem"
    )
)
def _sem_indicacao_de_linha_ativa(ctx: Any) -> None:
    linha = ctx.extra["check"]
    metadados = linha.metadata_minimized
    assert set(metadados) <= {"stage", "lib"}, f"chaves não permitidas: {sorted(metadados)}"
    for chave, valor in metadados.items():
        for texto in (str(chave), str(valor)):
            minusculo = texto.lower()
            for termo in _TERMOS_PROIBIDOS:
                assert termo not in minusculo, f"termo proibido em metadado: {termo}"
    assert linha.provider == "local"


@then(parsers.re(r"nenhuma chamada de rede foi feita para validar o telefone"))
def _nenhuma_chamada_de_rede(fakes: Fakes) -> None:
    assert fakes.dns.mx_calls == []
    assert fakes.dns.host_calls == []
    assert fakes.fetcher.calls == []
    assert fakes.email_verifier.calls == []


@scenario(
    "t6/validacao_telefone.feature",
    "telefone válido em formato nunca é declarado ativo",
)
def test_telefone_valido_em_formato_nunca_e_declarado_ativo() -> None:
    """R22: `FORMAT_VALID`, sem indicação de linha ativa e sem rede."""


@scenario(
    "t6/validacao_telefone.feature",
    "o mesmo telefone em várias empresas é validado uma vez",
)
def test_o_mesmo_telefone_em_varias_empresas_e_validado_uma_vez() -> None:
    """R22: uma verificação por valor, com a etapa pulada na segunda empresa."""


@scenario(
    "t6/validacao_telefone.feature",
    "telefone do cadastro da Receita é validado como os demais",
)
def test_telefone_do_cadastro_da_receita_e_validado_como_os_demais() -> None:
    """R22 e ADR-0005: origem REGISTRY não muda a validação."""


@scenario(
    "t6/validacao_telefone.feature",
    "telefone não participa da etapa paga",
)
def test_telefone_nao_participa_da_etapa_paga() -> None:
    """R22: a etapa paga pula o telefone e não reserva orçamento."""


@scenario(
    "t6/validacao_telefone.feature",
    "telefone suprimido não é verificado",
)
def test_telefone_suprimido_nao_e_verificado() -> None:
    """R12: valor suprimido não ganha verificação."""


@scenario(
    "t6/validacao_telefone.feature",
    "o número não aparece nos logs",
)
def test_o_numero_nao_aparece_nos_logs() -> None:
    """R23: o número não aparece no log."""
