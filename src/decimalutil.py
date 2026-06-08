from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from typing import Any


def to_decimal(v: Any, places: str = "0.0001") -> Decimal | None:
    if v is None:
        return None
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        d = Decimal(str(v))
    else:
        s = str(v).strip().replace(",", "")
        if s in ("", "-", "—", "--"):
            return None
        try:
            d = Decimal(s)
        except Exception:
            return None
    return d.quantize(Decimal(places), rounding=ROUND_HALF_UP)
