"""Fixtures da amostra rotulada da T3 (spec 03 §9 "Avaliação"; R51, R52)."""

import csv
import json
from pathlib import Path

from app.core.normalize import is_valid_cnpj

GOLDEN = Path(__file__).resolve().parents[2] / "fixtures" / "t3" / "golden"
CABECALHO = ["cnpj", "expected_domain"]


def _linhas(nome: str) -> list[list[str]]:
    with (GOLDEN / nome).open(encoding="utf-8", newline="") as arquivo:
        return list(csv.reader(arquivo))


def _amostra(nome: str) -> dict[str, str]:
    linhas = _linhas(nome)
    return {linha[0]: linha[1] for linha in linhas[1:]}


def test_golden_exemplo_tem_cabecalho_e_dez_linhas() -> None:
    linhas = _linhas("golden_exemplo.csv")
    assert linhas[0] == CABECALHO
    assert len(linhas) - 1 == 10


def test_golden_exemplo_oito_com_dominio_e_dois_sem() -> None:
    dominios = _amostra("golden_exemplo.csv").values()
    assert sum(1 for d in dominios if d) == 8
    assert sum(1 for d in dominios if not d) == 2


def test_golden_exemplo_cnpjs_validos_e_distintos() -> None:
    cnpjs = list(_amostra("golden_exemplo.csv"))
    assert all(is_valid_cnpj(c) for c in cnpjs)
    assert len(set(cnpjs)) == 10


def test_decisoes_batem_com_a_tabela_da_spec() -> None:
    esperado = _amostra("golden_exemplo.csv")
    decisoes = json.loads((GOLDEN / "golden_exemplo_decisoes.json").read_text(encoding="utf-8"))
    vinculos = decisoes["vinculos"]
    confirmados = [v for v in vinculos if v["status"] == "CONFIRMED"]
    revisao = [v for v in vinculos if v["status"] == "REVIEW_REQUIRED"]
    assert len(confirmados) == 5
    assert all(v["decided_by"] == "RULE" for v in confirmados)
    certos = [v for v in confirmados if esperado[v["cnpj"]] == v["fqdn"]]
    assert len(certos) == 4
    erros = [v for v in confirmados if not esperado[v["cnpj"]]]
    assert len(erros) == 1
    assert len(revisao) == 2
    com_vinculo = {v["cnpj"] for v in vinculos}
    assert len(set(esperado) - com_vinculo) == 3
    estados = decisoes["estados"]
    assert sorted(e["cnpj"] for e in estados) == sorted(v["cnpj"] for v in revisao)
    assert all(e["domain_state"] == "REVIEW_REQUIRED" for e in estados)


def test_golden_com_cnpj_ausente_acrescenta_uma_linha_valida() -> None:
    base = _amostra("golden_exemplo.csv")
    ausente = _amostra("golden_com_cnpj_ausente.csv")
    assert len(ausente) == 11
    extra = set(ausente) - set(base)
    assert extra == {"55.666.777/0001-81"}
    assert is_valid_cnpj("55.666.777/0001-81")


def test_golden_com_www_usa_prefixo_em_todo_dominio() -> None:
    amostra = _amostra("golden_com_www.csv")
    assert len(amostra) == 10
    preenchidos = [d for d in amostra.values() if d]
    assert len(preenchidos) == 8
    assert all(d.startswith(("WWW.", "loja.")) for d in preenchidos)


def test_golden_sem_coluna_tem_cabecalho_errado_na_linha_1() -> None:
    linhas = _linhas("golden_sem_coluna.csv")
    assert linhas[0] == ["cnpj", "dominio"]
    assert linhas[1][1] == "empresa-exemplo.example"


def test_golden_cnpj_invalido_tem_defeito_na_linha_3() -> None:
    linhas = _linhas("golden_cnpj_invalido.csv")
    assert linhas[0] == CABECALHO
    assert linhas[2][0] == "11.222.333/0001-82"
    assert not is_valid_cnpj(linhas[2][0])
    outros = [linha[0] for i, linha in enumerate(linhas[1:], start=2) if i != 3]
    assert all(is_valid_cnpj(c) for c in outros)


def test_golden_dominio_invalido_tem_defeito_na_linha_4() -> None:
    linhas = _linhas("golden_dominio_invalido.csv")
    assert linhas[0] == CABECALHO
    assert linhas[3][1] == "dominio invalido"
    dominios = [linha[1] for i, linha in enumerate(linhas[1:], start=2) if i != 4]
    assert all(" " not in d for d in dominios)
