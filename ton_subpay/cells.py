"""A tiny cell/BOC toolkit: just enough to build comment + jetton-transfer payloads and read text comments.

Cross-checked against pytoniq-core in tests (dev dependency only; not required at runtime).
"""

from __future__ import annotations

import base64
import hashlib
from dataclasses import dataclass, field

from .address import Address

MAX_CELL_BITS = 1023


class CellError(ValueError):
    pass


@dataclass
class Cell:
    data: bytes  # bit-padded with completion tag if len_bits % 8 != 0 is NOT applied here
    bits: int
    refs: list["Cell"] = field(default_factory=list)


class Builder:
    def __init__(self) -> None:
        self._bits: list[int] = []
        self._refs: list[Cell] = []

    def uint(self, value: int, width: int) -> "Builder":
        if value < 0 or value >= (1 << width):
            raise CellError("uint out of range")
        self._bits.extend((value >> i) & 1 for i in range(width - 1, -1, -1))
        return self

    def bit(self, v: int) -> "Builder":
        return self.uint(1 if v else 0, 1)

    def coins(self, value: int) -> "Builder":
        if value < 0:
            raise CellError("negative coins")
        n = (value.bit_length() + 7) // 8
        if n > 15:
            raise CellError("coins too large")
        self.uint(n, 4)
        return self.uint(value, n * 8) if n else self

    def raw_bytes(self, b: bytes) -> "Builder":
        for byte in b:
            self.uint(byte, 8)
        return self

    def address(self, addr: Address | None) -> "Builder":
        if addr is None:
            return self.uint(0, 2)  # addr_none
        self.uint(2, 2).uint(0, 1)  # addr_std, no anycast
        self.uint(addr.workchain & 0xFF, 8)
        return self.raw_bytes(addr.hash)

    def ref(self, c: Cell) -> "Builder":
        if len(self._refs) >= 4:
            raise CellError("too many refs")
        self._refs.append(c)
        return self

    def build(self) -> Cell:
        if len(self._bits) > MAX_CELL_BITS:
            raise CellError("cell overflow")
        bits = list(self._bits)
        n = len(bits)
        if n % 8:
            bits += [1] + [0] * (7 - n % 8)  # completion tag
        data = bytearray()
        for i in range(0, len(bits), 8):
            v = 0
            for b in bits[i:i + 8]:
                v = (v << 1) | b
            data.append(v)
        return Cell(bytes(data), n, list(self._refs))


def _d1d2(c: Cell) -> bytes:
    return bytes([len(c.refs), (c.bits // 8) + ((c.bits + 7) // 8)])


def cell_hash(c: Cell) -> bytes:
    h = hashlib.sha256()
    h.update(_d1d2(c))
    h.update(c.data)
    for r in c.refs:
        h.update(((_depth(r)).to_bytes(2, "big")))
    for r in c.refs:
        h.update(cell_hash(r))
    return h.digest()


def _depth(c: Cell) -> int:
    return 0 if not c.refs else 1 + max(_depth(r) for r in c.refs)


def to_boc(root: Cell) -> bytes:
    """Serialize a cell tree (generic BOC, no index, no crc)."""
    order: list[Cell] = []
    seen: dict[int, int] = {}

    def visit(c: Cell) -> None:
        if id(c) in seen:
            return
        seen[id(c)] = -1
        order.append(c)
        for r in c.refs:
            visit(r)

    visit(root)
    # parents must come before children: DFS preorder satisfies it for trees (our payloads are trees)
    index = {id(c): i for i, c in enumerate(order)}
    body = bytearray()
    for c in order:
        body += _d1d2(c) + c.data
        for r in c.refs:
            body.append(index[id(r)])  # size_bytes = 1 (< 256 cells)
    if len(order) > 255:
        raise CellError("too many cells")
    off_bytes = max(1, (len(body).bit_length() + 7) // 8)
    out = bytearray(b"\xb5\xee\x9c\x72")
    out.append(0x01)  # no idx, no crc, size = 1 byte
    out.append(off_bytes)
    out.append(len(order))
    out.append(1)  # roots
    out.append(0)  # absent
    out += len(body).to_bytes(off_bytes, "big")
    out.append(0)  # root index
    out += body
    return bytes(out)


def to_boc_b64(root: Cell) -> str:
    return base64.b64encode(to_boc(root)).decode()


# ---------------------------------------------------------------- parsing
def parse_boc(raw: bytes) -> list[Cell]:
    """Parse a BOC into its root cells (supports idx/crc flags; no exotic/level handling)."""
    if len(raw) < 6 or raw[:4] != b"\xb5\xee\x9c\x72":
        raise CellError("bad BOC magic")
    flags = raw[4]
    has_idx = bool(flags & 0x80)
    size = flags & 0x07
    off = raw[5]
    p = 6

    def rd(n: int) -> int:
        nonlocal p
        v = int.from_bytes(raw[p:p + n], "big")
        p += n
        return v

    cells_n, roots_n, _absent, tot = rd(size), rd(size), rd(size), rd(off)
    roots = [rd(size) for _ in range(roots_n)]
    if has_idx:
        p += cells_n * off
    end = p + tot
    if end > len(raw):
        raise CellError("truncated BOC")
    raw_cells: list[tuple[bytes, int, list[int]]] = []
    for _ in range(cells_n):
        d1, d2 = raw[p], raw[p + 1]
        p += 2
        refs_n = d1 & 7
        dlen = (d2 + 1) // 2
        data = raw[p:p + dlen]
        p += dlen
        bits = len(data) * 8
        if d2 % 2:  # completion tag present
            last = data[-1]
            tz = (last & -last).bit_length() - 1
            bits = len(data) * 8 - tz - 1
        refs = [rd_idx for rd_idx in raw[p:p + refs_n * size]] if size == 1 else [
            int.from_bytes(raw[p + i * size:p + (i + 1) * size], "big") for i in range(refs_n)]
        p += refs_n * size
        raw_cells.append((data, bits, refs))
    built: dict[int, Cell] = {}
    for i in range(cells_n - 1, -1, -1):  # children have higher indexes
        data, bits, refs = raw_cells[i]
        built[i] = Cell(data, bits, [built[r] for r in refs])
    return [built[r] for r in roots]


def _bits_of(c: Cell) -> list[int]:
    out = []
    for byte in c.data:
        out.extend((byte >> i) & 1 for i in range(7, -1, -1))
    return out[:c.bits]


def _bytes_from_bits(bits: list[int]) -> bytes:
    n = len(bits) - len(bits) % 8
    return bytes(int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, n, 8))


def read_text_comment(c: Cell) -> str | None:
    """Decode a snake-format text comment (32 zero bits + utf-8). None if the cell is not a comment."""
    bits = _bits_of(c)
    if len(bits) < 32 or any(bits[:32]):
        return None
    chunks = [_bytes_from_bits(bits[32:])]
    cur = c
    for _ in range(16):  # snake continuation depth guard
        if not cur.refs:
            break
        cur = cur.refs[0]
        chunks.append(_bytes_from_bits(_bits_of(cur)))
    try:
        return b"".join(chunks).decode("utf-8")
    except UnicodeDecodeError:
        return None


def comment_cell(text: str) -> Cell:
    """Snake text comment cell (op 0 + utf-8), splitting across refs when > 127 bytes."""
    raw = text.encode("utf-8")
    first = 127 - 4
    parts = [raw[:first]]
    rest = raw[first:]
    while rest:
        parts.append(rest[:127])
        rest = rest[127:]
    cell: Cell | None = None
    for i in range(len(parts) - 1, -1, -1):
        b = Builder()
        if i == 0:
            b.uint(0, 32)
        b.raw_bytes(parts[i])
        if cell is not None:
            b.ref(cell)
        cell = b.build()
    assert cell is not None
    return cell


def comment_from_boc_b64(b64: str | None) -> str | None:
    if not b64:
        return None
    try:
        roots = parse_boc(base64.b64decode(b64))
    except (CellError, ValueError, IndexError):
        return None
    for r in roots[:1]:
        txt = read_text_comment(r)
        if txt is not None:
            return txt
        # forward_payload encoded as Either: 1 bit + ref -> comment lives in the first ref
        if r.refs:
            return read_text_comment(r.refs[0])
    return None


JETTON_TRANSFER_OP = 0x0F8A7EA5


def jetton_transfer_body(*, amount: int, destination: Address, response_destination: Address,
                         forward_ton_amount: int, comment: str, query_id: int = 0) -> Cell:
    b = (Builder().uint(JETTON_TRANSFER_OP, 32).uint(query_id, 64).coins(amount)
         .address(destination).address(response_destination).bit(0).coins(forward_ton_amount)
         .bit(1).ref(comment_cell(comment)))
    return b.build()
