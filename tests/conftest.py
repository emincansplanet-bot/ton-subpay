import pytest

from ton_subpay import PaymentIntent, TonPayConfig

# Real, well-formed addresses (public): receiving wallet = Emin's example form; USDT master mainnet.
RECV = "UQAryHjRz4iZUNfyOT49VF6e5CJB1WnKc-GHxpjwZvH3cRBc"
BUYER = "EQBCLtIY4VH-hKn8M_jZCHoqpF6LDlx6zIVsr_mrXq_HRJxG"
USDT = "EQCxE6mUtQJKFnGfaROTKOt1lZbDiiX1kCixRv7Nw2Id_sDs"
OTHER_JETTON = "EQCvxJy4eG8hyHBFsZ7eePxrRsUQSFE_jpptRAYBmcG_DOGS"


@pytest.fixture
def cfg():
    return TonPayConfig(enabled=True, network="testnet", receive_address=RECV, usdt_master=USDT)


@pytest.fixture
def intent():
    return PaymentIntent(code="SUB-ABCD2345", asset="TON", expected_units=5_000_000_000, address=RECV,
                         created_at=1_000_000, expires_at=1_007_200)


@pytest.fixture
def usdt_intent():
    return PaymentIntent(code="SUB-USDT2345", asset="USDT", expected_units=9_990_000, address=RECV,
                         created_at=1_000_000, expires_at=1_007_200)
