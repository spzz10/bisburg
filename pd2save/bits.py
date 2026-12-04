"""Little-endian, LSB-first bit reader/writer (the bit order Diablo II saves use)."""

from __future__ import annotations


class BitReader:
    def __init__(self, data: bytes, pos_bits: int = 0):
        self.data = data
        self.pos = pos_bits
        self.total = len(data) * 8

    def read(self, n: int) -> int:
        if n == 0:
            return 0
        if self.pos + n > self.total:
            raise EOFError(f"read past end: need {n} bits at {self.pos}, have {self.total}")
        pos = self.pos
        if pos >= 0 and n > 0:   # the bytes it spans as one little-endian number, shifted and masked: the same bits (D976.7)
            end = pos + n
            self.pos = end
            return (int.from_bytes(self.data[pos >> 3:(end + 7) >> 3], "little") >> (pos & 7)) & ((1 << n) - 1)
        val = 0
        shift = 0
        while shift < n:
            byte_i, bit_i = divmod(pos, 8)
            take = min(8 - bit_i, n - shift)
            chunk = (self.data[byte_i] >> bit_i) & ((1 << take) - 1)
            val |= chunk << shift
            shift += take
            pos += take
        self.pos = pos
        return val

    def read_bit(self) -> bool:
        return bool(self.read(1))

    def read_bytes(self, n: int) -> bytes:
        if self.pos % 8 == 0:
            start = self.pos // 8
            if start + n > len(self.data):
                raise EOFError("read past end")
            self.pos += n * 8
            return bytes(self.data[start:start + n])
        return bytes(self.read(8) for _ in range(n))

    def skip(self, n: int) -> None:
        if self.pos + n > self.total:
            raise EOFError("skip past end")
        self.pos += n

    def align(self) -> None:
        self.pos = (self.pos + 7) & ~7

    @property
    def byte_pos(self) -> int:
        return self.pos // 8

    def remaining(self) -> int:
        return self.total - self.pos


class BitWriter:
    def __init__(self) -> None:
        self.buf = bytearray()
        self.pos = 0

    def write(self, value: int, n: int) -> None:
        if n == 0:
            return
        if value < 0 or value >= (1 << n):
            raise ValueError(f"value {value} does not fit in {n} bits")
        need = (self.pos + n + 7) // 8
        if len(self.buf) < need:
            self.buf.extend(b"\0" * (need - len(self.buf)))
        shift = 0
        pos = self.pos
        while shift < n:
            byte_i, bit_i = divmod(pos, 8)
            take = min(8 - bit_i, n - shift)
            chunk = (value >> shift) & ((1 << take) - 1)
            self.buf[byte_i] |= chunk << bit_i
            shift += take
            pos += take
        self.pos = pos

    def write_bit(self, b: bool) -> None:
        self.write(1 if b else 0, 1)

    def write_bytes(self, data: bytes) -> None:
        if self.pos % 8 == 0:
            self.buf[self.pos // 8:] = b""
            self.buf.extend(data)
            self.pos += len(data) * 8
        else:
            for b in data:
                self.write(b, 8)

    def align(self) -> None:
        self.pos = (self.pos + 7) & ~7
        need = self.pos // 8
        if len(self.buf) < need:
            self.buf.extend(b"\0" * (need - len(self.buf)))

    def getvalue(self) -> bytes:
        return bytes(self.buf[: (self.pos + 7) // 8])


def get_bits(data: bytes, pos: int, n: int) -> int:
    if pos >= 0 and n > 0 and pos + n <= len(data) * 8:   # BitReader.read's own sum, without a reader (D976.7)
        return (int.from_bytes(data[pos >> 3:(pos + n + 7) >> 3], "little") >> (pos & 7)) & ((1 << n) - 1)
    return BitReader(data, pos).read(n)


def set_bits(data: bytearray, pos: int, n: int, value: int) -> None:
    """Overwrite n bits at bit offset pos in place."""
    if value < 0 or value >= (1 << n):
        raise ValueError(f"value {value} does not fit in {n} bits")
    for i in range(n):
        byte_i, bit_i = divmod(pos + i, 8)
        if (value >> i) & 1:
            data[byte_i] |= 1 << bit_i
        else:
            data[byte_i] &= ~(1 << bit_i) & 0xFF
