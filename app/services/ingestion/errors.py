"""Erros de defeito de arquivo da importação (spec 01 §5, §10, R15)."""

from __future__ import annotations

from app.core.errors import PermanentError

IMPORT_FILE_EMPTY = "IMPORT_FILE_EMPTY"
IMPORT_ENCODING_INVALID = "IMPORT_ENCODING_INVALID"
IMPORT_MISSING_REQUIRED_COLUMN = "IMPORT_MISSING_REQUIRED_COLUMN"
IMPORT_DUPLICATE_COLUMN = "IMPORT_DUPLICATE_COLUMN"
IMPORT_TOO_MANY_ROWS = "IMPORT_TOO_MANY_ROWS"
IMPORT_CSV_PARSE_ERROR = "IMPORT_CSV_PARSE_ERROR"


class ImportFileError(PermanentError):
    """Defeito do arquivo inteiro. O código é um dos IMPORT_* de R15; a mensagem é só o código."""

    def __init__(self, code: str) -> None:
        super().__init__(code, error_code=code)
