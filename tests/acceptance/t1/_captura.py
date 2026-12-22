"""Captura bruta do log da importação, sem máscara (spec 01 §10; steps de privacidade da T1).

`log_lines` (tests/conftest.py) passa pelo `RedactingFilter`, que mascara e-mail e telefone
antes de a linha chegar ao teste: afirmar ausência de um e-mail nele seria vácuo. Esta captura
fica no logger `app` (que roda antes dos handlers do logger raiz, e sobrevive ao
`configure_logging`, que só limpa a raiz) e guarda o que o código logou: mensagem, atributos
extras e texto da exceção.
"""

from __future__ import annotations

import logging

_PADRAO = frozenset(logging.LogRecord("", 0, "", 0, "", None, None).__dict__) | {
    "message",
    "asctime",
}
_EVENTOS_FINAIS = ("import.completed", "import.failed")


class CapturaBruta(logging.Handler):
    def __init__(self) -> None:
        super().__init__(logging.DEBUG)
        self.textos: list[str] = []
        self.eventos: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        try:
            mensagem = record.getMessage()
        except Exception:
            mensagem = str(record.msg)
        partes = [mensagem]
        for chave, valor in record.__dict__.items():
            if chave not in _PADRAO:
                partes.append(f"{chave}={valor}")
        if record.exc_info and record.exc_info[1] is not None:
            partes.append(f"{type(record.exc_info[1]).__name__}: {record.exc_info[1]}")
        self.eventos.append(mensagem)
        self.textos.append(" | ".join(partes))

    def exige_importacao_logada(self) -> None:
        """Rede de segurança: sem o evento final da importação, "não contém" seria vácuo."""
        assert any(e in _EVENTOS_FINAIS for e in self.eventos), (
            "o log capturado não tem import.completed nem import.failed: asserção vácua"
        )

    def contem(self, texto: str) -> bool:
        return any(texto in linha for linha in self.textos)
