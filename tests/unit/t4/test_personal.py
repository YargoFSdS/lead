"""R24: e-mail com cara de pessoa física (tabela de 6 linhas e listas de nomes). Sem rede."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from app.services.contact_extraction import personal
from app.services.contact_extraction.personal import looks_personal


def _words(text: str) -> list[str]:
    return text.split()


DATA = Path(personal.__file__).resolve().parent / "data"

GIVEN_SPEC = _words(
    """
adriana adriano alessandra alessandro alex alexandre alice aline amanda ana anderson andre
andrea andreia angela antonio aparecida arthur augusto barbara beatriz bernardo bianca bruna
bruno caio camila carla carlos carolina cecilia celia cesar claudia claudio cristiane cristiano
cristina daniel daniela danilo davi debora denise diego diogo douglas edson eduardo elaine
eliane elisa emerson erica eduarda fabiana fabio fatima felipe fernanda fernando flavia flavio
francisca francisco gabriel gabriela geraldo gilberto giovana gisele guilherme gustavo heitor
helena henrique hugo igor isabel isabela ivan jaqueline jefferson jessica joana joao joaquim
jorge jose josue juliana juliano julio karina larissa laura leandro leonardo leticia lilian
livia lorena lucas lucia luciana luciano luis luiz luiza manoel manuel marcela marcelo marcia
marcio marcos margarida maria mariana marina mario marta mateus matheus mauricio mauro michele
miguel monica murilo natalia nathalia nelson nicolas otavio pamela patricia paula paulo pedro
priscila rafael rafaela raimundo raquel regina reinaldo renan renata renato ricardo rita roberta
roberto rodrigo rogerio ronaldo rosana rosangela samuel sandra sara sebastiao sergio silvana
silvia simone sonia sophia stefany tatiana tais talita teresa thais thiago tiago valeria vanessa
vera vicente victor vinicius vitor viviane wagner wellington wesley william yasmin
"""
)

SURNAMES_SPEC = _words(
    """
almeida alves andrade araujo azevedo barbosa barros batista borges campos cardoso carvalho
castro cavalcanti coelho correia costa cunha dias duarte fernandes ferreira figueiredo freitas
garcia gomes goncalves guimaraes henriques lima lopes macedo machado marques martins medeiros
melo mendes miranda monteiro moraes moreira moura nascimento nogueira nunes oliveira pacheco
pereira pinto ramos reis ribeiro rocha rodrigues santana santos silva silveira siqueira soares
souza sousa tavares teixeira vasconcelos vieira xavier
"""
)

EXCLUDED = [
    "vitoria",
    "franca",
    "rosa",
    "aurora",
    "iris",
    "gloria",
    "leal",
    "prado",
    "nobre",
    "central",
    "braga",
    "niteroi",
]

PERSONAL_EMAILS = [
    "joao.silva@empresa.example",
    "maria_souza@empresa.example",
    "ana-paula.ferreira@empresa.example",
    "carlos@empresa.example",
    "fernanda2@empresa.example",
    "jsilva@empresa.example",
    "m.oliveira@empresa.example",
    "roberto.almeida@mailgratis.example",
    "dr.pedro@empresa.example",
    "paulo.rocha@empresa.example",
]

INSTITUTIONAL_EMAILS = [
    "contato@empresa.example",
    "rh@empresa.example",
    "vendas.sp@empresa.example",
    "financeiro-matriz@empresa.example",
    "sac2@empresa.example",
    "empresa@mailgratis.example",
    "empresaexemplo@mailgratis.example",
    "lojacentro@empresa.example",
    "filial.niteroi@empresa.example",
]


def _check(email: str, site: str = "empresa.example") -> bool:
    local, _ = email.split("@")
    return looks_personal(local, site_fqdn=site)


@pytest.mark.parametrize("email", PERSONAL_EMAILS)
def test_feature_personal_examples(email: str) -> None:
    assert _check(email) is True


@pytest.mark.parametrize("email", INSTITUTIONAL_EMAILS)
def test_feature_institutional_examples(email: str) -> None:
    # nos exemplos de mailgratis o site continua sendo empresa.example
    assert _check(email) is False


# Regra 1: o rótulo do site (>= 5 letras) contido no compact vence tudo.
def test_rule1_label_in_compact_is_not_personal() -> None:
    assert looks_personal("empresa", site_fqdn="empresa.example") is False
    assert looks_personal("empresaexemplo", site_fqdn="empresa.example") is False
    assert looks_personal("joao.empresa", site_fqdn="empresa.example") is False
    assert looks_personal("dr.empresa", site_fqdn="www.empresa.example") is False


def test_rule1_label_ignores_hyphens_and_uses_registrable_domain() -> None:
    assert looks_personal("casadopao", site_fqdn="www.casa-do-pao.example") is False


def test_rule1_short_label_does_not_activate() -> None:
    # rótulo "joao" tem 4 caracteres: a regra 1 não vale e a regra 3 marca
    assert looks_personal("joao", site_fqdn="joao.example") is True
    assert looks_personal("carlos", site_fqdn="abc.example") is True


def test_rule1_label_of_exactly_five_activates() -> None:
    assert looks_personal("paulo", site_fqdn="paulo.example") is False


def test_rule1_invalid_site_does_not_raise() -> None:
    assert looks_personal("carlos", site_fqdn="") is True
    assert looks_personal("contato", site_fqdn="") is False


# Regra 2: título pessoal + outro token.
@pytest.mark.parametrize(
    "title", ["dr", "dra", "sr", "sra", "srta", "prof", "profa", "eng", "enga"]
)
def test_rule2_titles_with_other_token(title: str) -> None:
    assert looks_personal(f"{title}.zzz", site_fqdn="empresa.example") is True


def test_rule2_title_alone_is_not_enough() -> None:
    assert looks_personal("dr", site_fqdn="empresa.example") is False
    assert looks_personal("eng", site_fqdn="empresa.example") is False


# Regra 3 e 4: tokens nas listas.
def test_rule3_given_name_token() -> None:
    assert looks_personal("vendas.carlos", site_fqdn="empresa.example") is True


def test_rule4_surname_token_wins_over_function() -> None:
    assert looks_personal("vendas.santos", site_fqdn="empresa.example") is True
    assert looks_personal("joao.vendas", site_fqdn="empresa.example") is True


# Regra 5: colados.
def test_rule5_glued_forms() -> None:
    assert looks_personal("joaosilva", site_fqdn="empresa.example") is True
    assert looks_personal("jsilva", site_fqdn="empresa.example") is True
    assert looks_personal("mariaf", site_fqdn="empresa.example") is True
    assert looks_personal("m.f", site_fqdn="empresa.example") is False
    assert looks_personal("f.m", site_fqdn="empresa.example") is False


def test_rule5_glued_across_tokens_uses_compact() -> None:
    assert looks_personal("j-silva", site_fqdn="empresa.example") is True


def test_rule5_non_matches() -> None:
    assert looks_personal("joaosilvax", site_fqdn="empresa.example") is False
    assert looks_personal("xsilvax", site_fqdn="empresa.example") is False
    assert looks_personal("xyz", site_fqdn="empresa.example") is False


# Regra 6 e preparação.
def test_rule6_function_addresses() -> None:
    for local in ("contato", "rh", "vendas.sp", "lojacentro", "filial.niteroi", "financeiro"):
        assert looks_personal(local, site_fqdn="empresa.example") is False


def test_plus_tag_is_removed() -> None:
    assert looks_personal("carlos+newsletter", site_fqdn="empresa.example") is True
    assert looks_personal("contato+carlos", site_fqdn="empresa.example") is False


def test_accents_and_case_are_normalized() -> None:
    assert looks_personal("João.Silva", site_fqdn="empresa.example") is True
    assert looks_personal("JOSÉ", site_fqdn="empresa.example") is True
    assert looks_personal("Ávila.CONTATO", site_fqdn="empresa.example") is False


def test_digits_are_removed_from_token_ends_only() -> None:
    assert looks_personal("carlos2", site_fqdn="empresa.example") is True
    assert looks_personal("1carlos", site_fqdn="empresa.example") is True
    assert looks_personal("ca2rlos", site_fqdn="empresa.example") is False
    assert looks_personal("123", site_fqdn="empresa.example") is False


def test_empty_local_part_is_false() -> None:
    assert looks_personal("", site_fqdn="empresa.example") is False
    assert looks_personal("...", site_fqdn="empresa.example") is False
    assert looks_personal("+tag", site_fqdn="empresa.example") is False


def test_returns_plain_bool() -> None:
    assert type(looks_personal("carlos", site_fqdn="empresa.example")) is bool
    assert type(looks_personal("rh", site_fqdn="empresa.example")) is bool


@pytest.mark.parametrize("word", EXCLUDED)
def test_excluded_words_are_not_personal(word: str) -> None:
    assert looks_personal(word, site_fqdn="empresa.example") is False


# Listas.
def _lines(name: str) -> list[str]:
    return (DATA / name).read_text(encoding="utf-8").splitlines()


@pytest.mark.parametrize(
    ("name", "required"), [("given_names_br.txt", GIVEN_SPEC), ("surnames_br.txt", SURNAMES_SPEC)]
)
def test_lists_contain_all_spec_terms_and_no_excluded(name: str, required: list[str]) -> None:
    terms = set(_lines(name))
    assert set(required) <= terms
    assert not terms & set(EXCLUDED)


@pytest.mark.parametrize("name", ["given_names_br.txt", "surnames_br.txt"])
def test_list_format_one_term_lowercase_ascii_unique(name: str) -> None:
    lines = _lines(name)
    assert lines
    assert all(re.fullmatch(r"[a-z]+", ln) for ln in lines)
    assert len(lines) == len(set(lines))


def test_given_and_surnames_are_loaded_from_files() -> None:
    assert "carlos" in personal._given_names()
    assert "silva" in personal._surnames()
