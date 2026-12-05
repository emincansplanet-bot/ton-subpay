"""Chain data providers. Each returns normalized incoming transfers for one receiving address."""

from __future__ import annotations

import base64
import logging
from typing import Any, Protocol

import httpx

from .address import Address, AddressError, same_address
from .cells import comment_from_boc_b64
from .config import TonPayConfig

log = logging.getLogger(__name__)


class ProviderError(RuntimeError):
    pass


class ChainProvider(Protocol):
    async def incoming(self, address: str, since_ts: int, limit: int = 100) -> list: ...
    async def jetton_wallet(self, owner: str, master: str) -> str | None: ...


def norm_hash(h: str | None) -> str:
    """Hex-lowercase a tx hash given as hex or base64."""
    s = (h or "").strip()
    if len(s) == 64:
        try:
            int(s, 16)
            return s.lower()
        except ValueError:
            pass
    try:
        return base64.b64decode(s + "=" * (-len(s) % 4), altchars=b"-_").hex()
    except Exception:  # noqa: BLE001
        return s


def _raw(a: str | None) -> str | None:
    try:
        return Address.parse(a or "").raw()
    except AddressError:
        return None


class _Http:
    def __init__(self, cfg: TonPayConfig, client: httpx.AsyncClient | None) -> None:
        self.cfg, self._client = cfg, client

    async def get(self, path: str, params: dict | None = None) -> Any:
        headers = {"Authorization": f"Bearer {self.cfg.api_key}"} if (self.cfg.api_key and self.cfg.provider == "tonapi") else {}
        if self.cfg.api_key and self.cfg.provider == "toncenter":
            headers["X-API-Key"] = self.cfg.api_key
        url = self.cfg.api_base.rstrip("/") + path
        try:
            if self._client is not None:
                r = await self._client.get(url, params=params, headers=headers)
            else:
                async with httpx.AsyncClient(timeout=self.cfg.http_timeout_s) as c:
                    r = await c.get(url, params=params, headers=headers)
            r.raise_for_status()
            return r.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise ProviderError(f"{type(exc).__name__} on {path}") from exc


class TonapiProvider:
    """tonapi.io v2: events are already decoded (comments, jetton transfers)."""

    def __init__(self, cfg: TonPayConfig, client: httpx.AsyncClient | None = None) -> None:
        self.cfg, self.http = cfg, _Http(cfg, client)

    async def incoming(self, address: str, since_ts: int, limit: int = 100):
        from .models import IncomingTransfer
        me = _raw(address)
        out: list[IncomingTransfer] = []
        before_lt: str | None = None
        for _page in range(5):
            params: dict[str, Any] = {"limit": min(limit, 100), "start_date": int(since_ts)}
            if before_lt:
                params["before_lt"] = before_lt
            data = await self.http.get(f"/v2/accounts/{Address.parse(address).raw()}/events", params)
            events = data.get("events", [])
            for ev in events:
                if ev.get("in_progress"):
                    continue  # not final yet
                eid, ts = str(ev.get("event_id", "")), int(ev.get("timestamp", 0))
                for i, act in enumerate(ev.get("actions", [])):
                    typ = act.get("type")
                    ok = act.get("status") == "ok"
                    if typ == "TonTransfer":
                        t = act.get("TonTransfer") or {}
                        if _raw((t.get("recipient") or {}).get("address")) != me:
                            continue
                        out.append(IncomingTransfer(
                            key=f"{eid}:{i}", tx_hash=eid, kind="ton",
                            sender=(t.get("sender") or {}).get("address", ""), recipient=address,
                            amount=int(t.get("amount", 0)), jetton_master=None,
                            comment=t.get("comment"), ts=ts, success=ok))
                    elif typ == "JettonTransfer":
                        t = act.get("JettonTransfer") or {}
                        if _raw((t.get("recipient") or {}).get("address")) != me:
                            continue
                        out.append(IncomingTransfer(
                            key=f"{eid}:{i}", tx_hash=eid, kind="jetton",
                            sender=(t.get("sender") or {}).get("address", ""), recipient=address,
                            amount=int(t.get("amount", 0)),
                            jetton_master=(t.get("jetton") or {}).get("address"),
                            comment=t.get("comment"), ts=ts, success=ok))
            nxt = data.get("next_from")
            if not nxt or len(events) < min(limit, 100):
                break
            before_lt = str(nxt)
        return out

    async def jetton_wallet(self, owner: str, master: str) -> str | None:
        try:
            data = await self.http.get(f"/v2/accounts/{Address.parse(owner).raw()}/jettons/{Address.parse(master).raw()}")
        except ProviderError:
            return None
        return (data.get("wallet_address") or {}).get("address")


class ToncenterProvider:
    """toncenter v3: TON comments come decoded, jetton comments are decoded from forward_payload."""

    def __init__(self, cfg: TonPayConfig, client: httpx.AsyncClient | None = None) -> None:
        self.cfg, self.http = cfg, _Http(cfg, client)

    async def incoming(self, address: str, since_ts: int, limit: int = 100):
        from .models import IncomingTransfer
        raw = Address.parse(address).raw()
        out: list[IncomingTransfer] = []
        tx = await self.http.get("/api/v3/transactions", {"account": raw, "start_utime": int(since_ts),
                                                          "limit": min(limit, 100), "sort": "desc"})
        for t in tx.get("transactions", []):
            m = t.get("in_msg") or {}
            if not m.get("source") or m.get("bounced"):
                continue  # external-in or bounced
            dec = (m.get("message_content") or {}).get("decoded") or {}
            comment = dec.get("comment") if dec.get("type") == "text_comment" else None
            desc = t.get("description") or {}
            ok = not desc.get("aborted", False) and (desc.get("compute_ph") or {}).get("success", True)
            if m.get("opcode") not in (None, "0x00000000"):
                continue  # jetton notifications etc. are read via /jetton/transfers
            h = norm_hash(t.get("hash"))
            out.append(IncomingTransfer(
                key=f"{h}:in", tx_hash=h, kind="ton", sender=m["source"], recipient=address,
                amount=int(m.get("value", 0)), jetton_master=None, comment=comment,
                ts=int(t.get("now", 0)), success=bool(ok)))
        jt = await self.http.get("/api/v3/jetton/transfers", {"owner_address": raw, "direction": "in",
                                                              "start_utime": int(since_ts), "limit": min(limit, 100),
                                                              "sort": "desc"})
        for t in jt.get("jetton_transfers", []):
            if not same_address(t.get("destination"), raw):
                continue
            dfp = t.get("decoded_forward_payload") or {}
            comment = dfp.get("comment") if isinstance(dfp, dict) and dfp.get("type") == "text_comment" else None
            if comment is None:
                comment = comment_from_boc_b64(t.get("forward_payload") if isinstance(t.get("forward_payload"), str) else None)
            h = norm_hash(t.get("transaction_hash"))
            out.append(IncomingTransfer(
                key=f"{h}:jt", tx_hash=h, kind="jetton", sender=t.get("source", ""), recipient=address,
                amount=int(t.get("amount", 0)), jetton_master=t.get("jetton_master"), comment=comment,
                ts=int(t.get("transaction_now", 0)), success=not t.get("transaction_aborted", False)))
        return out

    async def jetton_wallet(self, owner: str, master: str) -> str | None:
        try:
            data = await self.http.get("/api/v3/jetton/wallets", {"owner_address": Address.parse(owner).raw(),
                                                                  "jetton_address": Address.parse(master).raw(), "limit": 1})
        except ProviderError:
            return None
        ws = data.get("jetton_wallets") or []
        return ws[0].get("address") if ws else None


def make_provider(cfg: TonPayConfig, client: httpx.AsyncClient | None = None) -> ChainProvider:
    return ToncenterProvider(cfg, client) if cfg.provider == "toncenter" else TonapiProvider(cfg, client)
