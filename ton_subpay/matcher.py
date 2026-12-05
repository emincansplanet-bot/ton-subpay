"""Decide whether one incoming transfer pays one payment intent. Pure functions, no I/O."""

from __future__ import annotations

from dataclasses import dataclass

from .address import same_address
from .config import TonPayConfig
from .models import IncomingTransfer, PaymentIntent

PAID, UNDERPAID, LATE, IGNORE = "paid", "underpaid", "late", "ignore"


@dataclass(frozen=True)
class Verdict:
    status: str       # paid | underpaid | late | ignore
    reason: str = ""
    late: bool = False
    overpaid: bool = False


def match(intent: PaymentIntent, t: IncomingTransfer, cfg: TonPayConfig, now: int) -> Verdict:
    if not t.success:
        return Verdict(IGNORE, "failed")
    if (t.comment or "").strip() != intent.code:
        return Verdict(IGNORE, "memo")
    if not same_address(t.recipient, intent.address):
        return Verdict(IGNORE, "recipient")
    if intent.asset == "TON":
        if t.kind != "ton" or not cfg.ton_enabled:
            return Verdict(IGNORE, "asset")
    elif intent.asset == "USDT":
        if t.kind != "jetton" or not cfg.usdt_available or not same_address(t.jetton_master, cfg.usdt_master):
            return Verdict(IGNORE, "asset")
    else:
        return Verdict(IGNORE, "asset")
    if t.ts < intent.created_at - 120:
        return Verdict(IGNORE, "predates_order")  # replay of an old transfer with a reused memo
    if cfg.min_confirm_age_s > 0 and now - t.ts < cfg.min_confirm_age_s:
        return Verdict(IGNORE, "too_fresh")
    late = t.ts > intent.expires_at
    if late and (not cfg.accept_late or t.ts > intent.expires_at + cfg.late_grace_s):
        return Verdict(LATE, "expired")
    floor = intent.expected_units * (10_000 - cfg.underpay_tolerance_bp) // 10_000
    if t.amount < floor:
        return Verdict(UNDERPAID, "amount", late=late)
    return Verdict(PAID, "", late=late, overpaid=t.amount > intent.expected_units)
