import base64
from decimal import Decimal

import pytest

from ton_subpay import (IncomingTransfer, TonPayConfig, match, ton_connect_request, ton_uri, tonkeeper_link,
                        usd_cents_to_nano, usd_cents_to_usdt_units, fmt_units)
from ton_subpay.cells import comment_from_boc_b64, parse_boc
from .conftest import BUYER, OTHER_JETTON, RECV, USDT


def tr(**kw):
    base = dict(key="k1", tx_hash="h1", kind="ton", sender=BUYER, recipient=RECV, amount=5_000_000_000,
                jetton_master=None, comment="SUB-ABCD2345", ts=1_000_500, success=True)
    base.update(kw)
    return IncomingTransfer(**base)


def test_quotes():
    assert usd_cents_to_usdt_units(999) == 9_990_000
    assert usd_cents_to_nano(1000, Decimal("2.5")) == 4_000_000_000
    assert usd_cents_to_nano(1000, Decimal("2.5"), 100) == 4_040_000_000
    assert usd_cents_to_nano(1, Decimal("3")) == 3_333_334  # always rounded up
    with pytest.raises(ValueError):
        usd_cents_to_nano(0, Decimal("2"))
    assert fmt_units(4_040_000_000, 9, 4) == "4.04" and fmt_units(9_990_000, 6) == "9.99"


def test_uri_and_universal_link(cfg, intent, usdt_intent):
    u = ton_uri(cfg, intent)
    assert u.startswith("ton://transfer/0Q")  # testnet non-bounceable and "amount=5000000000" in u and "text=SUB-ABCD2345" in u
    assert tonkeeper_link(cfg, intent).startswith("https://app.tonkeeper.com/transfer/")
    uj = ton_uri(cfg, usdt_intent)
    assert "jetton=" in uj and "amount=9990000" in uj


def test_ton_connect_ton_and_usdt(cfg, intent, usdt_intent):
    req = ton_connect_request(cfg, intent, now=1000)
    assert req["network"] == "-3" and req["valid_until"] == 1600
    m = req["messages"][0]
    assert m["amount"] == "5000000000"
    assert comment_from_boc_b64(m["payload"]) == "SUB-ABCD2345"
    with pytest.raises(ValueError):
        ton_connect_request(cfg, usdt_intent, now=1000)
    req = ton_connect_request(cfg, usdt_intent, now=1000, sender_owner=BUYER, sender_jetton_wallet=RECV)
    body = parse_boc(base64.b64decode(req["messages"][0]["payload"]))[0]
    assert body.refs and comment_from_boc_b64(req["messages"][0]["payload"]) == "SUB-USDT2345"
    mainnet = TonPayConfig(network="mainnet", receive_address=RECV, usdt_master=USDT)
    assert ton_connect_request(mainnet, intent, now=1)["network"] == "-239"


def test_match_paid_and_variants(cfg, intent):
    assert match(intent, tr(), cfg, 1_001_000).status == "paid"
    assert match(intent, tr(amount=5_000_000_001), cfg, 1_001_000).overpaid
    assert match(intent, tr(amount=4_980_000_000), cfg, 1_001_000).status == "paid"          # within 0.5%
    assert match(intent, tr(amount=4_000_000_000), cfg, 1_001_000).status == "underpaid"
    assert match(intent, tr(comment=" SUB-ABCD2345 "), cfg, 1_001_000).status == "paid"
    for bad in (tr(comment="SUB-OTHER"), tr(comment=None), tr(success=False), tr(recipient=BUYER),
                tr(kind="jetton", jetton_master=USDT), tr(ts=900_000)):
        assert match(intent, bad, cfg, 1_001_000).status == "ignore"


def test_match_late_policy(intent):
    late_ts = intent.expires_at + 600
    on = TonPayConfig(receive_address=RECV, accept_late=True)
    off = TonPayConfig(receive_address=RECV, accept_late=False)
    v = match(intent, tr(ts=late_ts), on, late_ts + 1)
    assert v.status == "paid" and v.late
    assert match(intent, tr(ts=late_ts), off, late_ts + 1).status == "late"
    assert match(intent, tr(ts=intent.expires_at + on.late_grace_s + 1), on, 9_999_999).status == "late"


def test_match_usdt_asset_rules(cfg, usdt_intent):
    ok = tr(kind="jetton", jetton_master=USDT, amount=9_990_000, comment="SUB-USDT2345")
    assert match(usdt_intent, ok, cfg, 1_001_000).status == "paid"
    fake = tr(kind="jetton", jetton_master=OTHER_JETTON, amount=9_990_000, comment="SUB-USDT2345")
    assert match(usdt_intent, fake, cfg, 1_001_000).status == "ignore"       # scam jetton with right memo
    plain_ton = tr(kind="ton", amount=99_000_000_000, comment="SUB-USDT2345")
    assert match(usdt_intent, plain_ton, cfg, 1_001_000).status == "ignore"
    no_usdt = TonPayConfig(receive_address=RECV, usdt_master="")
    assert match(usdt_intent, ok, no_usdt, 1_001_000).status == "ignore"


def test_config_from_env():
    c = TonPayConfig.from_env({})
    assert (c.enabled, c.network, c.usdt_master) == (False, "testnet", "")
    assert c.problems() and not c.assets() == []  # TON listed, but address missing
    m = TonPayConfig.from_env({"TON_ENABLED": "1", "TON_NETWORK": "MAINNET", "TON_RECEIVE_ADDRESS": RECV})
    assert m.network == "mainnet" and m.usdt_master == USDT and m.assets() == ["TON", "USDT"] and not m.problems()
    assert TonPayConfig.from_env({"TON_NETWORK": "weird"}).network == "testnet"
    assert TonPayConfig.from_env({"TON_PROVIDER": "x"}).provider == "tonapi"
    assert TonPayConfig.from_env({"TON_RECEIVE_ADDRESS": RECV, "TON_NETWORK": "testnet"}).api_base == "https://testnet.tonapi.io"


def test_clock_skew_does_not_hide_payments(intent):
    cfg = TonPayConfig(receive_address=RECV)                         # min_confirm_age_s = 0
    assert match(intent, tr(ts=1_001_005), cfg, 1_001_000).status == "paid"   # chain is 5 s ahead of us
    strict = TonPayConfig(receive_address=RECV, min_confirm_age_s=30)
    assert match(intent, tr(ts=1_000_990), strict, 1_001_000).reason == "too_fresh"
    assert match(intent, tr(ts=1_000_900), strict, 1_001_000).status == "paid"
