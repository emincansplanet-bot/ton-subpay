"""Poll the chain, match transfers to open intents, credit each payment exactly once."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Awaitable, Callable, Sequence

from .config import TonPayConfig
from .matcher import IGNORE, LATE, PAID, UNDERPAID, match
from .models import IncomingTransfer, PaymentIntent
from .providers import ChainProvider, ProviderError
from .store import TransferStore

log = logging.getLogger(__name__)

# sink(intent, transfer, verdict) -> 'credited' | 'already'  (anything else = retry on next poll)
CreditSink = Callable[[PaymentIntent, IncomingTransfer, object], Awaitable[str]]
# notify(intent, transfer, verdict_status) for 'underpaid' / 'late' / 'duplicate'
NoticeSink = Callable[[PaymentIntent, IncomingTransfer, str], Awaitable[None]]


@dataclass
class PollReport:
    seen: int = 0
    credited: list[str] = field(default_factory=list)
    underpaid: list[str] = field(default_factory=list)
    late: list[str] = field(default_factory=list)
    duplicates: list[str] = field(default_factory=list)
    errors: int = 0


class TonSettler:
    def __init__(self, cfg: TonPayConfig, provider: ChainProvider, store: TransferStore, credit: CreditSink,
                 notice: NoticeSink | None = None, clock: Callable[[], float] = time.time) -> None:
        self.cfg, self.provider, self.store = cfg, provider, store
        self.credit, self.notice, self.clock = credit, notice, clock

    async def poll_once(self, intents: Sequence[PaymentIntent]) -> PollReport:
        rep = PollReport()
        if not intents:
            return rep
        now = int(self.clock())
        by_code = {i.code: i for i in intents}
        since = min(i.created_at for i in intents) - 300
        try:
            transfers = []
            for addr in sorted({i.address for i in intents}):
                transfers += await self.provider.incoming(addr, since)
        except ProviderError as exc:
            log.warning("chain provider failed: %s", exc)
            rep.errors += 1
            return rep
        for t in sorted(transfers, key=lambda x: x.ts):
            rep.seen += 1
            intent = by_code.get((t.comment or "").strip())
            if intent is None:
                continue
            await self._handle(intent, t, now, rep)
        return rep

    async def _handle(self, intent: PaymentIntent, t: IncomingTransfer, now: int, rep: PollReport) -> None:
        v = match(intent, t, self.cfg, now)
        if v.status == IGNORE:
            return
        existing = self.store.get(t.key)
        if existing is not None and existing["status"] in ("credited", "rejected"):
            return
        new = self.store.record(t, intent.code, intent.asset, v.status, "matched" if v.status == PAID else "rejected", now)
        if v.status in (UNDERPAID, LATE):
            if new:
                (rep.underpaid if v.status == UNDERPAID else rep.late).append(intent.code)
                await self._notice(intent, t, v.status)
            return
        # PAID: one credit per code, whichever provider id the transfer carries
        if self.store.credited_for(intent.code) is not None:
            self.store.set_status(t.key, "rejected", "duplicate_payment")
            if new:
                rep.duplicates.append(intent.code)
                await self._notice(intent, t, "duplicate")
            return
        try:
            outcome = await self.credit(intent, t, v)
        except Exception:  # noqa: BLE001 - leave 'matched' so the next poll retries
            log.exception("credit sink failed for %s", intent.code)
            rep.errors += 1
            return
        if outcome in ("credited", "already"):
            if self.store.mark_credited(t.key, now) and outcome == "credited":
                rep.credited.append(intent.code)

    async def _notice(self, intent, t, what: str) -> None:
        if self.notice is None:
            return
        try:
            await self.notice(intent, t, what)
        except Exception:  # noqa: BLE001
            log.exception("notice sink failed for %s", intent.code)
