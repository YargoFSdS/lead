"""Canal para o adaptador informar o consumo real de um provedor pago."""

import re
from contextvars import ContextVar
from dataclasses import dataclass, field
from decimal import Decimal

from app.core.logging import mask_text

_MAX_METADATA_STR = 64
_MAX_METADATA_INT = 10**9  # um telefone ou CPF cabe em `int` e passaria como "consumo"
_ALLOWED_METADATA_KEYS = frozenset(
    {
        "model",
        "prompt_version",
        "input_tokens",
        "output_tokens",
        "http_status",
        "credits",
        "reason",
        "outcome",
        "stage",
        "lib",
    }
)
_SAFE_STR = re.compile(r"[A-Za-z0-9_.:/-]*")
type MetadataValue = str | int | Decimal


def _validate_metadata(metadata: dict[str, MetadataValue]) -> None:
    for key, value in metadata.items():
        if key not in _ALLOWED_METADATA_KEYS:
            raise ValueError("chave de metadata fora da lista permitida")
        if isinstance(value, bool):
            raise ValueError(f"valor de metadata inválido: {key}")
        if isinstance(value, str):
            if len(value) > _MAX_METADATA_STR:
                raise ValueError(f"valor de metadata excede {_MAX_METADATA_STR} caracteres: {key}")
            if _SAFE_STR.fullmatch(value) is None or mask_text(value) != value:
                raise ValueError(f"valor de metadata inválido: {key}")
        elif isinstance(value, Decimal):
            if not value.is_finite():
                raise ValueError(f"valor de metadata não finito: {key}")
            if abs(value) >= _MAX_METADATA_INT:
                raise ValueError(f"valor de metadata acima do teto: {key}")
        elif not isinstance(value, int) or abs(value) >= _MAX_METADATA_INT:
            raise ValueError(f"valor de metadata inválido: {key}")


validate_metadata = _validate_metadata  # mesma regra do `Charge.report`, para outros chamadores


@dataclass
class Charge:
    provider: str
    operation: str
    units: int
    estimated_cost_usd: Decimal
    actual_units: int | None = None
    actual_cost_usd: Decimal | None = None
    metadata: dict[str, MetadataValue] = field(default_factory=dict)
    reported: bool = False
    settled: bool = False

    def report(
        self,
        *,
        units: int | None = None,
        actual_cost_usd: Decimal | None = None,
        metadata: dict[str, MetadataValue] | None = None,
    ) -> None:
        if self.settled:
            raise RuntimeError("report após a liquidação do bloco de cobrança")
        if units is not None and units < 0:
            raise ValueError("units não pode ser negativo")
        if actual_cost_usd is not None and (not actual_cost_usd.is_finite() or actual_cost_usd < 0):
            raise ValueError("actual_cost_usd deve ser finito e não negativo")
        if metadata:
            _validate_metadata(metadata)
        if units is not None:
            self.actual_units = (self.actual_units or 0) + units
        if actual_cost_usd is not None:
            self.actual_cost_usd = (self.actual_cost_usd or Decimal(0)) + actual_cost_usd
        if metadata:
            self.metadata.update(metadata)
        self.reported = True


current_charge: ContextVar[Charge | None] = ContextVar("current_charge", default=None)


def report_usage(
    *,
    units: int | None = None,
    actual_cost_usd: Decimal | None = None,
    metadata: dict[str, MetadataValue] | None = None,
) -> None:
    charge = current_charge.get()
    if charge is None:
        return
    charge.report(units=units, actual_cost_usd=actual_cost_usd, metadata=metadata)
