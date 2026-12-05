"""TON address helpers: parse raw / user-friendly forms, compare by (workchain, hash)."""

from __future__ import annotations

import base64
import re
from dataclasses import dataclass

_RAW = re.compile(r"^(-?\d+):([0-9a-fA-F]{64})$")


class AddressError(ValueError):
    pass


def crc16_xmodem(data: bytes) -> int:
    crc = 0
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc


@dataclass(frozen=True)
class Address:
    workchain: int
    hash: bytes  # 32 bytes

    @classmethod
    def parse(cls, text: str) -> "Address":
        s = (text or "").strip()
        m = _RAW.match(s)
        if m:
            return cls(int(m.group(1)), bytes.fromhex(m.group(2)))
        if len(s) != 48:
            raise AddressError("not a TON address")
        try:
            raw = base64.urlsafe_b64decode(s.replace("+", "-").replace("/", "_"))
        except Exception as exc:  # noqa: BLE001
            raise AddressError("bad base64") from exc
        if len(raw) != 36:
            raise AddressError("bad length")
        if crc16_xmodem(raw[:34]).to_bytes(2, "big") != raw[34:]:
            raise AddressError("bad checksum")
        wc = raw[1] - 256 if raw[1] > 127 else raw[1]
        return cls(wc, bytes(raw[2:34]))

    @classmethod
    def is_valid(cls, text: str) -> bool:
        try:
            cls.parse(text)
            return True
        except AddressError:
            return False

    def raw(self) -> str:
        return f"{self.workchain}:{self.hash.hex()}"

    def friendly(self, *, bounceable: bool = False, testnet: bool = False) -> str:
        tag = (0x11 if bounceable else 0x51) | (0x80 if testnet else 0)
        body = bytes([tag, self.workchain & 0xFF]) + self.hash
        return base64.urlsafe_b64encode(body + crc16_xmodem(body).to_bytes(2, "big")).decode()


def same_address(a: str | None, b: str | None) -> bool:
    try:
        return Address.parse(a or "") == Address.parse(b or "")
    except AddressError:
        return False
