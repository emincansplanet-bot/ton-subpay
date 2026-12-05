# ton-subpay

Accept **TON / GRAM** and **USDT on TON** in a Telegram bot (or any Python app). Small, dependency-light (only `httpx` at runtime), tested without a network, **testnet by default**.

Toncoin was renamed **Gram (GRAM)** in June 2026. The chain is still called TON; this library talks to TON APIs and wallets. User-facing labels can say "GRAM (TON network)".

MIT licensed. Built for **CURSEDsub**, a paid Telegram channel-access bot (that product is not open source).

## What it does

1. **Quote** a USD price in TON (live rate, locked per order, +1% buffer) or USDT (1:1, 6 decimals).
2. **Payment request**: wallet deep links (`ton://transfer/...` and the `https://app.tonkeeper.com/transfer/...` universal link that works as a Telegram URL button) and a **TON Connect `sendTransaction`** payload (TON memo, or a USDT jetton `transfer` body with the memo in `forward_payload`). The order code is the memo.
3. **Verify on-chain** by polling `tonapi.io` or `toncenter.com` (v3) for incoming transfers to your address, matching memo + asset + amount (with tolerance), and rejecting fake jettons, failed or in-progress transactions, and replays of old transfers.
4. **Credit exactly once**: a SQLite ledger keyed by transfer id, plus one-credit-per-order, plus your own idempotent sink (for example `orders.credited_at IS NULL`). Under-payments, late payments and duplicate payments are reported to a notice callback instead of being credited silently.

## Architecture

```
quote (rates.py)
    → payment links / TON Connect payload (links.py, cells.py, address.py)
        → poll tonapi or toncenter (providers.py)
            → match memo + asset + amount (matcher.py)
                → ledger + exactly-once credit (store.py, settler.py)
```

| Module | Role |
| --- | --- |
| `config.py` | `TonPayConfig` from environment variables. Network defaults to **testnet**. |
| `rates.py` | USD→TON quotes (live or static) with a lock and buffer. USDT is 1:1. |
| `links.py` | `ton://` URI, Tonkeeper universal link, TON Connect `sendTransaction` payload. |
| `cells.py`, `address.py` | BOC / cell encoding and TON address formats (no runtime dependency on a TON SDK). |
| `providers.py` | `tonapi.io` and `toncenter` v3 adapters. |
| `matcher.py` | Decide whether a transfer pays a given intent. |
| `store.py` | SQLite transfer ledger. |
| `settler.py` | `poll_once`: fetch, match, credit at most once, emit notices. |
| `models.py` | `PaymentIntent`, `IncomingTransfer`, unit helpers. |

Known limits in v0.1: one shared receiving address plus a memo (no per-order addresses); a top-up after an underpayment is not summed with the first transfer (it is flagged for manual handling); polling only, no webhook mode yet.

## Install

```bash
pip install "git+https://github.com/emincansplanet-bot/ton-subpay.git"
```

Or from a checkout:

```bash
pip install -e .
```

## How to run tests

Python 3.10+. Tests do not need the network.

```bash
pip install -e ".[dev]"
pytest
```

The `dev` extra installs `pytest`, `pytest-asyncio`, and `pytoniq-core`. `pytoniq-core` is used only to cross-check that this library's cell/BOC encoding is byte-identical to a reference implementation. It is not required to use the package.

CI runs the same `pytest` command on Python 3.10 and 3.12 via GitHub Actions (`.github/workflows/tests.yml`).

## Usage

```python
import os
import ton_subpay as tp

cfg = tp.TonPayConfig.from_env(os.environ)          # TON_NETWORK=testnet by default
provider = tp.make_provider(cfg)
store = tp.TransferStore("ton_transfers.db")

async def credit(intent, transfer, verdict) -> str:  # must be idempotent
    # grant access / mark the order paid
    return "credited"                                # or "already"

settler = tp.TonSettler(cfg, provider, store, credit)
report = await settler.poll_once(open_intents)       # call every ~20 s
```

Build a payment request with `tp.ton_uri`, `tp.tonkeeper_link`, or `tp.ton_connect_request`.

## Configuration

Set these in the environment (or pass a mapping to `TonPayConfig.from_env`):

| Variable | Meaning |
| --- | --- |
| `TON_ENABLED` | Enable the rail (`1` / `true`). |
| `TON_NETWORK` | `testnet` (default) or `mainnet`. |
| `TON_RECEIVE_ADDRESS` | Address buyers pay to. |
| `TON_PROVIDER` | `tonapi` (default) or `toncenter`. |
| `TON_API_KEY` | Optional API key for higher rate limits. |
| `TON_USDT_MASTER` | USDT jetton master. Mainnet defaults to Tether USD₮; on testnet you must set a test jetton. |
| `TON_ACCEPT_TON` | Accept TON/GRAM (default on). |
| `TON_ACCEPT_USDT` | Accept USDT-on-TON (default on). |
| `TON_UNDERPAY_TOLERANCE_BP` | Underpay tolerance in basis points (default 50 = 0.50%). |
| `TON_QUOTE_BUFFER_BP` | TON quote buffer in basis points (default 100 = 1%). |
| `TON_ACCEPT_LATE` | Credit a matching payment that arrives after the order expired (default on). |

Do not commit a `.env`, a receiving-wallet seed, or an API key. This library never holds a spending key; it only watches an address.

## License

MIT. Copyright (c) 2026 Emin Can Yoldaş.
