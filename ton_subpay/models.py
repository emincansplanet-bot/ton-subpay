from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_CEILING, Decimal

TON_DECIMALS = 9
USDT_DECIMALS = 6


@dataclass(frozen=True)
class PaymentIntent:
    """What a buyer must send. `code` doubles as the on-chain comment (memo)."""
    code: str
    asset: str            # 'TON' | 'USDT'
    expected_units: int   # nanoTON, or USDT micro-units (6 decimals)
    address: str          # receiving address
    created_at: int
    expires_at: int


@dataclass(frozen=True)
class IncomingTransfer:
    key: str              # globally unique id of this transfer (provider event/tx hash + index)
    tx_hash: str
    kind: str             # 'ton' | 'jetton'
    sender: str
    recipient: str
    amount: int           # nanoTON or jetton base units
    jetton_master: str | None
    comment: str | None
    ts: int
    success: bool = True


def usd_cents_to_usdt_units(cents: int) -> int:
    return int(cents) * 10_000


def usd_cents_to_nano(cents: int, usd_per_ton: Decimal, buffer_bp: int = 0) -> int:
    if cents <= 0 or usd_per_ton <= 0:
        raise ValueError("bad quote input")
    ton = Decimal(int(cents)) / Decimal(100) / usd_per_ton
    ton *= Decimal(10_000 + int(buffer_bp)) / Decimal(10_000)
    return int((ton * Decimal(10**TON_DECIMALS)).to_integral_value(rounding=ROUND_CEILING))


def fmt_units(units: int, decimals: int, places: int | None = None) -> str:
    d = Decimal(int(units)) / Decimal(10**decimals)
    places = decimals if places is None else places
    s = f"{d:.{places}f}"
    return s.rstrip("0").rstrip(".") if "." in s else s
