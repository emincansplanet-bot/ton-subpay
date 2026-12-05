"""Configuration. Testnet is the default; mainnet must be switched on explicitly."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

from .address import Address, AddressError

USDT_MASTER_MAINNET = "EQCxE6mUtQJKFnGfaROTKOt1lZbDiiX1kCixRv7Nw2Id_sDs"
CHAIN_ID = {"mainnet": "-239", "testnet": "-3"}
TONAPI_URL = {"mainnet": "https://tonapi.io", "testnet": "https://testnet.tonapi.io"}
TONCENTER_URL = {"mainnet": "https://toncenter.com", "testnet": "https://testnet.toncenter.com"}


def _truthy(raw, default=False) -> bool:
    if raw is None or str(raw).strip() == "":
        return default
    return str(raw).strip().lower() in {"1", "true", "yes", "on"}


def _int(raw, default: int, lo: int, hi: int) -> int:
    try:
        v = int(str(raw).strip()) if raw not in (None, "") else default
    except ValueError:
        v = default
    return min(max(v, lo), hi)


@dataclass(frozen=True)
class TonPayConfig:
    enabled: bool = False
    network: str = "testnet"            # 'testnet' | 'mainnet'
    receive_address: str = ""           # where buyers send funds (any valid TON address form)
    provider: str = "tonapi"            # 'tonapi' | 'toncenter'
    api_key: str = ""                   # optional, raises provider rate limits
    usdt_master: str = ""               # jetton master; mainnet default = Tether USD₮, testnet must be set
    ton_enabled: bool = True
    usdt_enabled: bool = True
    underpay_tolerance_bp: int = 50     # accept up to 0.50% below the quoted amount (wallet rounding / fees)
    accept_late: bool = True            # credit a matching payment that lands after the order expired
    late_grace_s: int = 6 * 3600
    min_confirm_age_s: int = 0          # ignore transfers younger than this (extra finality margin)
    ton_buffer_bp: int = 100            # quote TON 1% high to absorb rate drift while the order is open
    http_timeout_s: float = 15.0

    @classmethod
    def from_env(cls, env: Mapping[str, str | None]) -> "TonPayConfig":
        e = dict(env)
        net = (e.get("TON_NETWORK") or "testnet").strip().lower()
        net = net if net in CHAIN_ID else "testnet"
        usdt = (e.get("TON_USDT_MASTER") or "").strip()
        if not usdt and net == "mainnet":
            usdt = USDT_MASTER_MAINNET
        prov = (e.get("TON_PROVIDER") or "tonapi").strip().lower()
        return cls(
            enabled=_truthy(e.get("TON_ENABLED"), False),
            network=net,
            receive_address=(e.get("TON_RECEIVE_ADDRESS") or "").strip(),
            provider=prov if prov in {"tonapi", "toncenter"} else "tonapi",
            api_key=(e.get("TON_API_KEY") or "").strip(),
            usdt_master=usdt,
            ton_enabled=_truthy(e.get("TON_ACCEPT_TON"), True),
            usdt_enabled=_truthy(e.get("TON_ACCEPT_USDT"), True),
            underpay_tolerance_bp=_int(e.get("TON_UNDERPAY_TOLERANCE_BP"), 50, 0, 500),
            accept_late=_truthy(e.get("TON_ACCEPT_LATE"), True),
            ton_buffer_bp=_int(e.get("TON_QUOTE_BUFFER_BP"), 100, 0, 1000),
        )

    @property
    def testnet(self) -> bool:
        return self.network == "testnet"

    @property
    def chain_id(self) -> str:
        return CHAIN_ID[self.network]

    @property
    def api_base(self) -> str:
        return (TONAPI_URL if self.provider == "tonapi" else TONCENTER_URL)[self.network]

    def problems(self) -> list[str]:
        """Human-readable misconfigurations (empty list == usable)."""
        out = []
        try:
            Address.parse(self.receive_address)
        except AddressError:
            out.append("TON_RECEIVE_ADDRESS is missing or invalid")
        if self.usdt_enabled and self.usdt_master:
            try:
                Address.parse(self.usdt_master)
            except AddressError:
                out.append("TON_USDT_MASTER is invalid")
        if not (self.ton_enabled or self.usdt_enabled):
            out.append("no accepted asset enabled")
        return out

    @property
    def usdt_available(self) -> bool:
        return bool(self.usdt_enabled and self.usdt_master and Address.is_valid(self.usdt_master))

    def assets(self) -> list[str]:
        return (["TON"] if self.ton_enabled else []) + (["USDT"] if self.usdt_available else [])
