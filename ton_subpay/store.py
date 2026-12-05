"""Own SQLite ledger of transfers seen for known payment codes. Idempotency lives here."""

from __future__ import annotations

import sqlite3
import threading
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS ton_transfers (
    key TEXT PRIMARY KEY,
    tx_hash TEXT NOT NULL,
    code TEXT NOT NULL,
    asset TEXT NOT NULL,
    amount INTEGER NOT NULL,
    sender TEXT,
    ts INTEGER NOT NULL,
    verdict TEXT NOT NULL,
    status TEXT NOT NULL,            -- matched | credited | rejected
    first_seen INTEGER NOT NULL,
    credited_at INTEGER
);
CREATE INDEX IF NOT EXISTS ix_ton_transfers_code ON ton_transfers(code);
-- at most one credited transfer per payment code, whatever the provider's id format
CREATE UNIQUE INDEX IF NOT EXISTS ux_ton_one_credit ON ton_transfers(code) WHERE status = 'credited';
"""


class TransferStore:
    def __init__(self, path: str | Path) -> None:
        self._lock = threading.Lock()
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.c = sqlite3.connect(str(path), isolation_level=None, check_same_thread=False, timeout=10)
        self.c.row_factory = sqlite3.Row
        self.c.execute("PRAGMA journal_mode=WAL")
        self.c.executescript(SCHEMA)

    def get(self, key: str):
        return self.c.execute("SELECT * FROM ton_transfers WHERE key = ?", (key,)).fetchone()

    def credited_for(self, code: str):
        return self.c.execute("SELECT * FROM ton_transfers WHERE code = ? AND status = 'credited'", (code,)).fetchone()

    def record(self, t, code: str, asset: str, verdict: str, status: str, now: int) -> bool:
        """Insert once; returns True when the row is new."""
        with self._lock:
            cur = self.c.execute(
                """INSERT OR IGNORE INTO ton_transfers(key, tx_hash, code, asset, amount, sender, ts, verdict, status, first_seen)
                   VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (t.key, t.tx_hash, code, asset, int(t.amount), t.sender, int(t.ts), verdict, status, int(now)))
            return cur.rowcount == 1

    def mark_credited(self, key: str, now: int) -> bool:
        with self._lock:
            try:
                cur = self.c.execute("UPDATE ton_transfers SET status = 'credited', credited_at = ? "
                                     "WHERE key = ? AND status != 'credited'", (int(now), key))
            except sqlite3.IntegrityError:  # another transfer already credited this code
                self.c.execute("UPDATE ton_transfers SET status = 'rejected', verdict = 'duplicate_payment' WHERE key = ?", (key,))
                return False
            return cur.rowcount == 1

    def set_status(self, key: str, status: str, verdict: str | None = None) -> None:
        with self._lock:
            self.c.execute("UPDATE ton_transfers SET status = ?, verdict = COALESCE(?, verdict) WHERE key = ? "
                           "AND status != 'credited'", (status, verdict, key))
