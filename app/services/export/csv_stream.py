"""Codificação incremental do CSV (spec 08, §5.3; R12, R16).

UTF-8 sem BOM, separador vírgula, toda célula entre aspas duplas (aspas internas dobradas),
fim de linha CRLF. O cabeçalho sai primeiro, antes de qualquer linha de dados.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence

_EOL = "\r\n"


def _encode_line(cells: Sequence[str]) -> bytes:
    quoted = ['"' + cell.replace('"', '""') + '"' for cell in cells]
    return (",".join(quoted) + _EOL).encode("utf-8")


async def encode_csv(
    header: Sequence[str], rows: AsyncIterator[Sequence[str]]
) -> AsyncIterator[bytes]:
    width = len(header)
    yield _encode_line(header)
    async for row in rows:
        if len(row) != width:
            raise ValueError(f"linha com {len(row)} células; cabeçalho tem {width}")
        yield _encode_line(row)
