"""Canal para o adaptador informar o consumo real de um provedor pago."""

from contextvars import ContextVar
from dataclasses import dataclass, field
from decimal import Decimal

_MAX_METADATA_STR = 256


@dataclass
class Charge:
    provider: str
    operation: str
    units: int
    estimated_cost_usd: Decimal
    actual_units: int | None = None
    actual_cost_usd: Decimal | None = None
    metadata: dict[str, str | int | float | bool] = field(default_factory=dict)
    reported: bool = False

    def report(
        self,
        *,
        units: int | None = None,
        actual_cost_usd: Decimal | None = None,
        metadata: dict[str, str | int | float | bool] | None = None,
    ) -> None:
        if units is not None and units < 0:
            raise ValueError("units não pode ser negativo")
        if actual_cost_usd is not None and (not actual_cost_usd.is_finite() or actual_cost_usd < 0):
            raise ValueError("actual_cost_usd deve ser finito e não negativo")
        if metadata and any(
            isinstance(v, str) and len(v) > _MAX_METADATA_STR for v in metadata.values()
        ):
            raise ValueError(f"valor de metadata excede {_MAX_METADATA_STR} caracteres")
        if units is not None:
            self.actual_units = units
        if actual_cost_usd is not None:
            self.actual_cost_usd = actual_cost_usd
        if metadata:
            self.metadata.update(metadata)
        self.reported = True


current_charge: ContextVar[Charge | None] = ContextVar("current_charge", default=None)


def report_usage(
    *,
    units: int | None = None,
    actual_cost_usd: Decimal | None = None,
    metadata: dict[str, str | int | float | bool] | None = None,
) -> None:
    charge = current_charge.get()
    if charge is None:
        return
    charge.report(units=units, actual_cost_usd=actual_cost_usd, metadata=metadata)
