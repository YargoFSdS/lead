"""Tabelas dos exemplos de telefone (spec 06 §7.4 e §9). Tudo fictício; copiado do `.feature`.

Usado por testes unitários e pelos cenários BDD de `validacao_telefone.feature`.
"""

# (entrada, E.164 esperado, tipo de linha esperado)
VALID: list[tuple[str, str, str]] = [
    ("(11) 3333-4444", "+551133334444", "FIXED"),
    ("021 3333 4444", "+552133334444", "FIXED"),
    ("+55 21 2555-0100", "+552125550100", "FIXED"),
    ("11 99999-8888", "+5511999998888", "MOBILE"),
    ("(21) 99999-0000", "+5521999990000", "MOBILE"),
    ("0800 123 4567", "+558001234567", "TOLL_FREE"),
    ("4004-1234", "+5540041234", "UNKNOWN"),
    ("0300 123 4567", "+553001234567", "UNKNOWN"),
]

# entradas que devem dar INVALID (sem E.164 e tipo UNKNOWN)
INVALID: list[str] = [
    "abc",
    "",
    "11 9999",
    "3333-4444",
    "(00) 3333-4444",
    "+55 11 1234-5678",
    "11 89999-8888",
    "(11) 3333-4444 ramal 12",
]

# (entrada, E.164 esperado) de outro país: não é validado contra o plano brasileiro
FOREIGN = ("+1 202 555 0100", "+12025550100")
