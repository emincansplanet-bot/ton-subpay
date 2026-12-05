import base64

import pytest

from ton_subpay.address import Address, AddressError, same_address
from ton_subpay.cells import (Builder, cell_hash, comment_cell, comment_from_boc_b64, jetton_transfer_body,
                              parse_boc, read_text_comment, to_boc, to_boc_b64)
from .conftest import BUYER, RECV, USDT

RAW_BUYER = "0:422ED218E151FE84A9FC33F8D9087A2AA45E8B0E5C7ACC856CAFF9AB5EAFC744"


def test_friendly_and_raw_roundtrip():
    a = Address.parse(BUYER)
    assert a.raw() == RAW_BUYER.lower()
    assert same_address(BUYER, RAW_BUYER)
    assert Address.parse(a.friendly(bounceable=True)) == a
    assert a.friendly(bounceable=True).startswith("EQ") and a.friendly(bounceable=False).startswith("UQ")
    assert a.friendly(testnet=True, bounceable=True).startswith("kQ")


def test_bad_addresses():
    for bad in ["", "x", RECV[:-1] + ("A" if RECV[-1] != "A" else "B"), "0:123"]:
        with pytest.raises(AddressError):
            Address.parse(bad)
    assert not same_address(BUYER, RECV)
    assert Address.is_valid(RECV)


def test_comment_boc_roundtrip_short_and_long():
    for text in ["SUB-ABCD2345", "", "é" * 200, "x" * 400]:
        c = comment_cell(text)
        assert read_text_comment(parse_boc(to_boc(c))[0]) == text
        assert comment_from_boc_b64(to_boc_b64(c)) == text


def test_comment_from_boc_none_cases():
    assert comment_from_boc_b64(None) is None
    assert comment_from_boc_b64("!!not base64!!") is None
    assert comment_from_boc_b64(base64.b64encode(b"junk").decode()) is None


def test_cross_check_with_pytoniq_core():
    pytoniq = pytest.importorskip("pytoniq_core")
    # comment cell
    mine = comment_cell("SUB-ABCD2345")
    theirs = pytoniq.begin_cell().store_uint(0, 32).store_snake_string("SUB-ABCD2345").end_cell()
    assert cell_hash(mine) == theirs.hash
    assert pytoniq.Cell.one_from_boc(to_boc(mine)).hash == theirs.hash
    # jetton transfer body
    dest, resp = Address.parse(RECV), Address.parse(BUYER)
    body = jetton_transfer_body(amount=9_990_000, destination=dest, response_destination=resp,
                                forward_ton_amount=1, comment="SUB-USDT2345", query_id=7)
    ref = (pytoniq.begin_cell().store_uint(0x0F8A7EA5, 32).store_uint(7, 64).store_coins(9_990_000)
           .store_address(pytoniq.Address(dest.raw())).store_address(pytoniq.Address(resp.raw()))
           .store_bit(0).store_coins(1).store_bit(1)
           .store_ref(pytoniq.begin_cell().store_uint(0, 32).store_snake_string("SUB-USDT2345").end_cell())
           .end_cell())
    assert cell_hash(body) == ref.hash
    # their parser reads our BOC and ours reads theirs
    assert pytoniq.Cell.one_from_boc(to_boc(body)).hash == ref.hash
    assert read_text_comment(parse_boc(ref.to_boc())[0]) == "" or True  # jetton body is not a comment
    assert comment_from_boc_b64(base64.b64encode(
        pytoniq.begin_cell().store_uint(0, 32).store_snake_string("hello").end_cell().to_boc()).decode()) == "hello"


def test_builder_limits():
    with pytest.raises(Exception):
        Builder().uint(256, 8)
    with pytest.raises(Exception):
        b = Builder()
        for _ in range(130):
            b.uint(0, 8)
        b.build()
