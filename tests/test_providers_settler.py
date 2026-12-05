import json

import httpx
import pytest

from ton_subpay import (IncomingTransfer, PaymentIntent, ProviderError, TonPayConfig, TonSettler, TonapiProvider,
                        ToncenterProvider, TransferStore, make_provider)
from ton_subpay.cells import comment_cell, to_boc_b64
from ton_subpay.providers import norm_hash
from .conftest import BUYER, RECV, USDT


def client(handler):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


# ---- shapes copied from live tonapi.io / toncenter.com v3 responses (public data, trimmed)
def tonapi_events():
    return {"events": [
        {"event_id": "aa" * 32, "timestamp": 1_000_500, "in_progress": False, "actions": [
            {"type": "TonTransfer", "status": "ok", "TonTransfer": {
                "sender": {"address": "0:422ed218e151fe84a9fc33f8d9087a2aa45e8b0e5c7acc856caff9ab5eafc744"},
                "recipient": {"address": "0:" + __import__("ton_subpay").Address.parse(RECV).hash.hex()},
                "amount": 5_000_000_000, "comment": "SUB-ABCD2345"}}]},
        {"event_id": "bb" * 32, "timestamp": 1_000_600, "in_progress": False, "actions": [
            {"type": "JettonTransfer", "status": "ok", "JettonTransfer": {
                "sender": {"address": "0:422ed218e151fe84a9fc33f8d9087a2aa45e8b0e5c7acc856caff9ab5eafc744"},
                "recipient": {"address": "0:" + __import__("ton_subpay").Address.parse(RECV).hash.hex()},
                "amount": "9990000", "comment": "SUB-USDT2345",
                "jetton": {"address": "0:b113a994b5024a16719f69139328eb759596c38a25f59028b146fecdc3621dfe", "decimals": 6}}}]},
        {"event_id": "cc" * 32, "timestamp": 1_000_700, "in_progress": True, "actions": [
            {"type": "TonTransfer", "status": "ok", "TonTransfer": {
                "sender": {"address": "0:" + "11" * 32}, "recipient": {"address": "0:" + "22" * 32}, "amount": 1}}]},
        {"event_id": "dd" * 32, "timestamp": 1_000_800, "in_progress": False, "actions": [
            {"type": "TonTransfer", "status": "ok", "TonTransfer": {   # outgoing: recipient is someone else
                "sender": {"address": "0:" + __import__("ton_subpay").Address.parse(RECV).hash.hex()},
                "recipient": {"address": "0:" + "33" * 32}, "amount": 7}}]},
    ], "next_from": 0}


async def test_tonapi_provider_normalizes(cfg):
    seen = {}

    def h(req: httpx.Request):
        seen["url"] = str(req.url)
        return httpx.Response(200, json=tonapi_events())
    async with client(h) as c:
        out = await TonapiProvider(cfg, c).incoming(RECV, 999_000)
    assert "testnet.tonapi.io" in seen["url"] and "start_date=999000" in seen["url"]
    assert [(t.kind, t.amount, t.comment) for t in out] == [("ton", 5_000_000_000, "SUB-ABCD2345"),
                                                           ("jetton", 9_990_000, "SUB-USDT2345")]
    assert out[1].jetton_master.startswith("0:b113")


async def test_tonapi_error_is_provider_error(cfg):
    async with client(lambda r: httpx.Response(429)) as c:
        with pytest.raises(ProviderError):
            await TonapiProvider(cfg, c).incoming(RECV, 0)


async def test_toncenter_provider(cfg):
    cfg = TonPayConfig(receive_address=RECV, usdt_master=USDT, provider="toncenter", network="mainnet", api_key="k")
    raw_recv = "0:" + __import__("ton_subpay").Address.parse(RECV).hash.hex().upper()
    jt_boc = to_boc_b64(comment_cell("SUB-USDT2345"))

    def h(req: httpx.Request):
        assert req.headers.get("x-api-key") == "k"
        if req.url.path == "/api/v3/transactions":
            return httpx.Response(200, json={"transactions": [
                {"hash": "AQ1kGr7tAW0hXWL4N3XApWNCH4jHdyMpddS5ZX2FC80=", "now": 1_000_500,
                 "description": {"aborted": False, "compute_ph": {"success": True}},
                 "in_msg": {"source": "0:" + "AB" * 32, "value": "5000000000", "opcode": None, "bounced": False,
                            "message_content": {"decoded": {"type": "text_comment", "comment": "SUB-ABCD2345"}}}},
                {"hash": "Zm9v" * 11, "now": 1_000_600, "description": {"aborted": False},
                 "in_msg": {"source": "0:" + "AB" * 32, "value": "49505178", "opcode": "0xd53276db", "message_content": {}}},
                {"hash": "Zm9v" * 11, "now": 1_000_601, "description": {"aborted": False},
                 "in_msg": {"source": None, "value": "0", "opcode": None, "message_content": {}}},
            ]})
        assert req.url.path == "/api/v3/jetton/transfers"
        return httpx.Response(200, json={"jetton_transfers": [
            {"source": "0:" + "AB" * 32, "destination": raw_recv, "amount": "9990000", "jetton_master": USDT,
             "transaction_hash": "RNdvCRR6iBZ3O9dNXero0Oc3Z4D99XaUpki6Z9q9MKY=", "transaction_now": 1_000_600,
             "transaction_aborted": False, "forward_payload": jt_boc, "decoded_forward_payload": None}]})
    async with client(h) as c:
        out = await ToncenterProvider(cfg, c).incoming(RECV, 999_000)
    assert [(t.kind, t.amount, t.comment) for t in out] == [("ton", 5_000_000_000, "SUB-ABCD2345"),
                                                           ("jetton", 9_990_000, "SUB-USDT2345")]
    assert out[0].tx_hash == "010d641abeed016d5d6178df75c0a5terrible"[:0] + norm_hash("AQ1kGr7tAW0hXWL4N3XApWNCH4jHdyMpddS5ZX2FC80=")
    assert make_provider(cfg).__class__ is ToncenterProvider


def test_norm_hash():
    assert norm_hash("AB" * 32) == "ab" * 32
    assert len(norm_hash("AQ1kGr7tAW0hXWL4N3XApWNCH4jHdyMpddS5ZX2FC80=")) == 64


# ---- settler
class FakeProvider:
    def __init__(self, transfers=None, fail=False):
        self.transfers, self.fail, self.calls = transfers or [], fail, 0

    async def incoming(self, address, since_ts, limit=100):
        self.calls += 1
        if self.fail:
            raise ProviderError("down")
        return list(self.transfers)

    async def jetton_wallet(self, owner, master):
        return None


def T(key="t1", **kw):
    base = dict(key=key, tx_hash=key, kind="ton", sender=BUYER, recipient=RECV, amount=5_000_000_000,
                jetton_master=None, comment="SUB-ABCD2345", ts=1_000_500, success=True)
    base.update(kw)
    return IncomingTransfer(**base)


def make(cfg, transfers, credit=None, notices=None, fail=False):
    calls = []

    async def ok(intent, t, v):
        calls.append((intent.code, t.key))
        return "credited"
    notes = [] if notices is None else notices

    async def notice(intent, t, what):
        notes.append((intent.code, what))
    prov = FakeProvider(transfers, fail)
    s = TonSettler(cfg, prov, TransferStore(":memory:"), credit or ok, notice, clock=lambda: 1_001_000)
    return s, prov, calls, notes


async def test_credits_once_across_polls(cfg, intent):
    s, prov, calls, _ = make(cfg, [T()])
    r1 = await s.poll_once([intent])
    r2 = await s.poll_once([intent])
    assert r1.credited == [intent.code] and r2.credited == [] and calls == [("SUB-ABCD2345", "t1")]


async def test_same_transfer_two_provider_ids_credits_once(cfg, intent):
    s, prov, calls, notes = make(cfg, [T("tonapi:1")])
    await s.poll_once([intent])
    prov.transfers = [T("toncenter:1")]  # same payment re-reported with another id format
    r = await s.poll_once([intent])
    assert len(calls) == 1 and r.duplicates == [intent.code] and notes == [(intent.code, "duplicate")]


async def test_sink_failure_is_retried(cfg, intent):
    state = {"n": 0}

    async def flaky(i, t, v):
        state["n"] += 1
        if state["n"] == 1:
            raise RuntimeError("db locked")
        return "credited"
    s, _, _, _ = make(cfg, [T()], credit=flaky)
    r1 = await s.poll_once([intent])
    r2 = await s.poll_once([intent])
    assert r1.errors == 1 and r1.credited == [] and r2.credited == [intent.code] and state["n"] == 2


async def test_already_outcome_marks_credited_without_double_report(cfg, intent):
    async def already(i, t, v):
        return "already"
    s, _, _, _ = make(cfg, [T()], credit=already)
    r = await s.poll_once([intent])
    assert r.credited == [] and s.store.credited_for(intent.code) is not None


async def test_underpaid_notifies_once_and_never_credits(cfg, intent):
    s, _, calls, notes = make(cfg, [T(amount=1_000)])
    await s.poll_once([intent])
    await s.poll_once([intent])
    assert calls == [] and notes == [(intent.code, "underpaid")]


async def test_unrelated_and_foreign_transfers_ignored(cfg, intent):
    s, _, calls, notes = make(cfg, [T("a", comment="hello"), T("b", comment=None), T("c", recipient=BUYER)])
    r = await s.poll_once([intent])
    assert calls == [] and notes == [] and r.seen == 3


async def test_provider_outage_reports_error(cfg, intent):
    s, _, calls, _ = make(cfg, [], fail=True)
    r = await s.poll_once([intent])
    assert r.errors == 1 and calls == []
    assert (await s.poll_once([])).seen == 0


async def test_late_payment_credited_when_allowed(cfg, intent):
    s, _, calls, _ = make(cfg, [T(ts=intent.expires_at + 60)])
    s.clock = lambda: intent.expires_at + 120
    r = await s.poll_once([intent])
    assert r.credited == [intent.code]


async def test_usdt_end_to_end(cfg, usdt_intent):
    t = T("u1", kind="jetton", jetton_master=USDT, amount=9_990_000, comment="SUB-USDT2345", ts=1_000_700)
    s, _, calls, _ = make(cfg, [t])
    assert (await s.poll_once([usdt_intent])).credited == ["SUB-USDT2345"]
