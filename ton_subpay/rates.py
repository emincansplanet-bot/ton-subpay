"""USD/TON price source. USDT needs none (1 USDT = 1 USD, quoted 1:1)."""

from __future__ import annotations

import time
from decimal import Decimal
from typing import Protocol

import httpx


class RateError(RuntimeError):
    pass


class RateProvider(Protocol):
    async def usd_per_ton(self) -> Decimal: ...


class StaticRate:
    """Fixed price: tests, and testnet where TON has no market price."""
    def __init__(self, usd: str | Decimal = "2.00") -> None:
        self._v = Decimal(str(usd))

    async def usd_per_ton(self) -> Decimal:
        return self._v


class TonapiRates:
    def __init__(self, base_url: str = "https://tonapi.io", api_key: str = "", ttl_s: int = 60,
                 client: httpx.AsyncClient | None = None, timeout: float = 10.0) -> None:
        self.base, self.key, self.ttl = base_url.rstrip("/"), api_key, ttl_s
        self._client, self._timeout = client, timeout
        self._cache: tuple[float, Decimal] | None = None

    async def usd_per_ton(self) -> Decimal:
        now = time.monotonic()
        if self._cache and now - self._cache[0] < self.ttl:
            return self._cache[1]
        headers = {"Authorization": f"Bearer {self.key}"} if self.key else {}
        try:
            if self._client is not None:
                r = await self._client.get(f"{self.base}/v2/rates", params={"tokens": "ton", "currencies": "usd"},
                                           headers=headers)
            else:
                async with httpx.AsyncClient(timeout=self._timeout) as c:
                    r = await c.get(f"{self.base}/v2/rates", params={"tokens": "ton", "currencies": "usd"}, headers=headers)
            r.raise_for_status()
            price = Decimal(str(r.json()["rates"]["TON"]["prices"]["USD"]))
        except (httpx.HTTPError, KeyError, ValueError, ArithmeticError) as exc:
            if self._cache:  # serve a stale quote for up to 10 minutes rather than fail checkout
                if now - self._cache[0] < 600:
                    return self._cache[1]
            raise RateError("TON price unavailable") from exc
        if price <= 0:
            raise RateError("bad TON price")
        self._cache = (now, price)
        return price
