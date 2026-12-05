"""Payment requests a wallet understands: deep links and TON Connect sendTransaction payloads."""

from __future__ import annotations

from urllib.parse import quote, urlencode

from .address import Address
from .cells import comment_cell, jetton_transfer_body, to_boc_b64
from .config import TonPayConfig
from .models import PaymentIntent

JETTON_GAS_NANO = 50_000_000       # TON attached to a jetton transfer for gas
JETTON_FORWARD_NANO = 1            # >0 so the receiving wallet emits a transfer notification


def _addr(cfg: TonPayConfig, a: str) -> str:
    return Address.parse(a).friendly(bounceable=False, testnet=cfg.testnet)


def _jetton_master(cfg: TonPayConfig) -> str:
    return Address.parse(cfg.usdt_master).friendly(bounceable=True, testnet=cfg.testnet)


def ton_uri(cfg: TonPayConfig, intent: PaymentIntent) -> str:
    """ton://transfer/... (native scheme; not accepted as a Telegram inline-button URL)."""
    q = {"amount": intent.expected_units, "text": intent.code}
    if intent.asset == "USDT":
        q = {"jetton": _jetton_master(cfg), **q}
    return f"ton://transfer/{_addr(cfg, intent.address)}?{urlencode(q, quote_via=quote)}"


def tonkeeper_link(cfg: TonPayConfig, intent: PaymentIntent) -> str:
    """https universal link; works as a Telegram inline URL button and opens Tonkeeper."""
    return ton_uri(cfg, intent).replace("ton://transfer/", "https://app.tonkeeper.com/transfer/", 1)


def ton_connect_request(cfg: TonPayConfig, intent: PaymentIntent, *, now: int, ttl_s: int = 600,
                        sender_owner: str | None = None, sender_jetton_wallet: str | None = None) -> dict:
    """TON Connect `sendTransaction` request body.

    USDT needs the buyer's own address and their jetton wallet address (resolve with the provider);
    the comment travels in the jetton transfer's forward_payload.
    """
    valid_until = int(now) + int(ttl_s)
    if intent.asset == "TON":
        msg = {"address": _addr(cfg, intent.address), "amount": str(intent.expected_units),
               "payload": to_boc_b64(comment_cell(intent.code))}
    else:
        if not (sender_owner and sender_jetton_wallet):
            raise ValueError("USDT payments need sender_owner and sender_jetton_wallet")
        body = jetton_transfer_body(amount=intent.expected_units, destination=Address.parse(intent.address),
                                    response_destination=Address.parse(sender_owner),
                                    forward_ton_amount=JETTON_FORWARD_NANO, comment=intent.code)
        msg = {"address": _addr(cfg, sender_jetton_wallet), "amount": str(JETTON_GAS_NANO),
               "payload": to_boc_b64(body)}
    return {"valid_until": valid_until, "network": cfg.chain_id, "messages": [msg]}
