"""Read-only reader for Diablo II MPQ archives (format version 0).

Pure standard-library Python (3.10+). Supports what Diablo II / Project Diablo 2
archives actually use:

* MPQ header at offset 0 or any 512-byte boundary (plus the ``MPQ\\x1b`` user-data
  header that points at the real one),
* encrypted hash and block tables,
* file flags IMPLODE (0x100), COMPRESS (0x200), ENCRYPTED (0x10000),
  FIX_KEY (0x20000), SINGLE_UNIT (0x1000000), SECTOR_CRC (0x4000000, ignored),
* per-sector compression masks: PKWare DCL implode (0x08), zlib (0x02),
  bzip2 (0x10) and their combinations in StormLib's order.

Huffman (0x01), IMA ADPCM (0x40/0x80), sparse (0x20) and LZMA (0x12) are not
supported; Diablo II only uses Huffman/ADPCM for .wav files. Requesting such a
file raises :class:`MpqUnsupportedCompression`.

The PKWare DCL "explode" decoder is a Python port of StormLib's
``src/pklib/explode.c`` (Ladislav Zezula), via the PD2Smithy C# port.

Usage::

    with MpqArchive("pd2data.mpq") as mpq:
        data = mpq.read_file("data\\\\global\\\\excel\\\\ItemStatCost.txt")
"""

from __future__ import annotations

import bz2
import os
import struct
import zlib

__all__ = [
    "MpqArchive",
    "MpqError",
    "MpqUnsupportedCompression",
    "explode",
    "hash_string",
]

_M32 = 0xFFFFFFFF

# Hash types
_HASH_TABLE_OFFSET = 0
_HASH_NAME_A = 1
_HASH_NAME_B = 2
_HASH_FILE_KEY = 3

# Block flags
FLAG_IMPLODE = 0x00000100
FLAG_COMPRESS = 0x00000200
FLAG_ENCRYPTED = 0x00010000
FLAG_FIX_KEY = 0x00020000
FLAG_SINGLE_UNIT = 0x01000000
FLAG_DELETE_MARKER = 0x02000000
FLAG_SECTOR_CRC = 0x04000000
FLAG_EXISTS = 0x80000000

# Compression mask bits (first byte of a COMPRESS sector)
COMP_HUFFMAN = 0x01
COMP_ZLIB = 0x02
COMP_PKWARE = 0x08
COMP_BZIP2 = 0x10
COMP_SPARSE = 0x20
COMP_ADPCM_MONO = 0x40
COMP_ADPCM_STEREO = 0x80
COMP_LZMA = 0x12

_HASH_ENTRY_EMPTY = 0xFFFFFFFF
_HASH_ENTRY_DELETED = 0xFFFFFFFE


class MpqError(Exception):
    """Malformed archive or file data."""


class MpqUnsupportedCompression(MpqError):
    """The file uses a compression method this reader does not implement."""


# ---------------------------------------------------------------------------
# Crypto


def _build_crypt_table() -> list[int]:
    table = [0] * 0x500
    seed = 0x00100001
    for i1 in range(0x100):
        i2 = i1
        for _ in range(5):
            seed = (seed * 125 + 3) % 0x2AAAAB
            t1 = (seed & 0xFFFF) << 16
            seed = (seed * 125 + 3) % 0x2AAAAB
            t2 = seed & 0xFFFF
            table[i2] = t1 | t2
            i2 += 0x100
    return table


_CRYPT = _build_crypt_table()
_CRYPT_KEYTAB = _CRYPT[0x400:0x500]


def _normalize_name(name: str) -> bytes:
    name = name.replace("/", "\\")
    try:
        raw = name.encode("latin-1")
    except UnicodeEncodeError:
        raw = name.encode("utf-8")
    # ASCII-only uppercase (bytes.upper() only touches a-z)
    return raw.upper()


def hash_string(name: str | bytes, hash_type: int) -> int:
    """Standard MPQ string hash (ASCII case-insensitive, '/' == '\\\\')."""
    raw = name if isinstance(name, bytes) else _normalize_name(name)
    seed1 = 0x7FED7FED
    seed2 = 0xEEEEEEEE
    base = hash_type << 8
    crypt = _CRYPT
    for ch in raw:
        seed1 = crypt[base + ch] ^ ((seed1 + seed2) & _M32)
        seed2 = (ch + seed1 + seed2 + (seed2 << 5) + 3) & _M32
    return seed1


def _decrypt(data: bytes, key: int) -> bytes:
    """Decrypt ``data`` in place-style (returns new bytes). Trailing <4 bytes are left as-is."""
    n = len(data) // 4
    if n == 0:
        return bytes(data)
    words = struct.unpack_from("<%dI" % n, data)
    out = [0] * n
    keytab = _CRYPT_KEYTAB
    seed2 = 0xEEEEEEEE
    key &= _M32
    for i in range(n):
        seed2 = (seed2 + keytab[key & 0xFF]) & _M32
        ch = words[i] ^ ((key + seed2) & _M32)
        out[i] = ch
        key = ((((~key) << 21) + 0x11111111) & _M32) | (key >> 11)
        seed2 = (ch + seed2 + (seed2 << 5) + 3) & _M32
    return struct.pack("<%dI" % n, *out) + bytes(data[n * 4:])


# ---------------------------------------------------------------------------
# PKWare DCL explode (port of StormLib src/pklib/explode.c)

_DIST_BITS = bytes([
    0x02, 0x04, 0x04, 0x05, 0x05, 0x05, 0x05, 0x06, 0x06, 0x06, 0x06, 0x06, 0x06, 0x06, 0x06, 0x06,
    0x06, 0x06, 0x06, 0x06, 0x06, 0x06, 0x07, 0x07, 0x07, 0x07, 0x07, 0x07, 0x07, 0x07, 0x07, 0x07,
    0x07, 0x07, 0x07, 0x07, 0x07, 0x07, 0x07, 0x07, 0x07, 0x07, 0x07, 0x07, 0x07, 0x07, 0x07, 0x07,
    0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08,
])
_DIST_CODE = bytes([
    0x03, 0x0D, 0x05, 0x19, 0x09, 0x11, 0x01, 0x3E, 0x1E, 0x2E, 0x0E, 0x36, 0x16, 0x26, 0x06, 0x3A,
    0x1A, 0x2A, 0x0A, 0x32, 0x12, 0x22, 0x42, 0x02, 0x7C, 0x3C, 0x5C, 0x1C, 0x6C, 0x2C, 0x4C, 0x0C,
    0x74, 0x34, 0x54, 0x14, 0x64, 0x24, 0x44, 0x04, 0x78, 0x38, 0x58, 0x18, 0x68, 0x28, 0x48, 0x08,
    0xF0, 0x70, 0xB0, 0x30, 0xD0, 0x50, 0x90, 0x10, 0xE0, 0x60, 0xA0, 0x20, 0xC0, 0x40, 0x80, 0x00,
])
_EX_LEN_BITS = bytes([
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x01, 0x02, 0x03, 0x04, 0x05, 0x06, 0x07, 0x08,
])
_LEN_BASE = (
    0x0000, 0x0001, 0x0002, 0x0003, 0x0004, 0x0005, 0x0006, 0x0007,
    0x0008, 0x000A, 0x000E, 0x0016, 0x0026, 0x0046, 0x0086, 0x0106,
)
_LEN_BITS = bytes([
    0x03, 0x02, 0x03, 0x03, 0x04, 0x04, 0x04, 0x05, 0x05, 0x05, 0x05, 0x06, 0x06, 0x06, 0x07, 0x07,
])
_LEN_CODE = bytes([
    0x05, 0x03, 0x01, 0x06, 0x0A, 0x02, 0x0C, 0x14, 0x04, 0x18, 0x08, 0x30, 0x10, 0x20, 0x40, 0x00,
])
_CH_BITS_ASC = bytes([
    0x0B, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x08, 0x07, 0x0C, 0x0C, 0x07, 0x0C, 0x0C,
    0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0D, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C,
    0x04, 0x0A, 0x08, 0x0C, 0x0A, 0x0C, 0x0A, 0x08, 0x07, 0x07, 0x08, 0x09, 0x07, 0x06, 0x07, 0x08,
    0x07, 0x06, 0x07, 0x07, 0x07, 0x07, 0x08, 0x07, 0x07, 0x08, 0x08, 0x0C, 0x0B, 0x07, 0x09, 0x0B,
    0x0C, 0x06, 0x07, 0x06, 0x06, 0x05, 0x07, 0x08, 0x08, 0x06, 0x0B, 0x09, 0x06, 0x07, 0x06, 0x06,
    0x07, 0x0B, 0x06, 0x06, 0x06, 0x07, 0x09, 0x08, 0x09, 0x09, 0x0B, 0x08, 0x0B, 0x09, 0x0C, 0x08,
    0x0C, 0x05, 0x06, 0x06, 0x06, 0x05, 0x06, 0x06, 0x06, 0x05, 0x0B, 0x07, 0x05, 0x06, 0x05, 0x05,
    0x06, 0x0A, 0x05, 0x05, 0x05, 0x05, 0x08, 0x07, 0x08, 0x08, 0x0A, 0x0B, 0x0B, 0x0C, 0x0C, 0x0C,
    0x0D, 0x0D, 0x0D, 0x0D, 0x0D, 0x0D, 0x0D, 0x0D, 0x0D, 0x0D, 0x0D, 0x0D, 0x0D, 0x0D, 0x0D, 0x0D,
    0x0D, 0x0D, 0x0D, 0x0D, 0x0D, 0x0D, 0x0D, 0x0D, 0x0D, 0x0D, 0x0D, 0x0D, 0x0D, 0x0D, 0x0D, 0x0D,
    0x0D, 0x0D, 0x0D, 0x0D, 0x0D, 0x0D, 0x0D, 0x0D, 0x0D, 0x0D, 0x0D, 0x0D, 0x0D, 0x0D, 0x0D, 0x0D,
    0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C,
    0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C,
    0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C,
    0x0D, 0x0C, 0x0D, 0x0D, 0x0D, 0x0C, 0x0D, 0x0D, 0x0D, 0x0C, 0x0D, 0x0D, 0x0D, 0x0D, 0x0C, 0x0D,
    0x0D, 0x0D, 0x0C, 0x0C, 0x0C, 0x0D, 0x0D, 0x0D, 0x0D, 0x0D, 0x0D, 0x0D, 0x0D, 0x0D, 0x0D, 0x0D,
])
_CH_CODE_ASC = (
    0x0490, 0x0FE0, 0x07E0, 0x0BE0, 0x03E0, 0x0DE0, 0x05E0, 0x09E0,
    0x01E0, 0x00B8, 0x0062, 0x0EE0, 0x06E0, 0x0022, 0x0AE0, 0x02E0,
    0x0CE0, 0x04E0, 0x08E0, 0x00E0, 0x0F60, 0x0760, 0x0B60, 0x0360,
    0x0D60, 0x0560, 0x1240, 0x0960, 0x0160, 0x0E60, 0x0660, 0x0A60,
    0x000F, 0x0250, 0x0038, 0x0260, 0x0050, 0x0C60, 0x0390, 0x00D8,
    0x0042, 0x0002, 0x0058, 0x01B0, 0x007C, 0x0029, 0x003C, 0x0098,
    0x005C, 0x0009, 0x001C, 0x006C, 0x002C, 0x004C, 0x0018, 0x000C,
    0x0074, 0x00E8, 0x0068, 0x0460, 0x0090, 0x0034, 0x00B0, 0x0710,
    0x0860, 0x0031, 0x0054, 0x0011, 0x0021, 0x0017, 0x0014, 0x00A8,
    0x0028, 0x0001, 0x0310, 0x0130, 0x003E, 0x0064, 0x001E, 0x002E,
    0x0024, 0x0510, 0x000E, 0x0036, 0x0016, 0x0044, 0x0030, 0x00C8,
    0x01D0, 0x00D0, 0x0110, 0x0048, 0x0610, 0x0150, 0x0060, 0x0088,
    0x0FA0, 0x0007, 0x0026, 0x0006, 0x003A, 0x001B, 0x001A, 0x002A,
    0x000A, 0x000B, 0x0210, 0x0004, 0x0013, 0x0032, 0x0003, 0x001D,
    0x0012, 0x0190, 0x000D, 0x0015, 0x0005, 0x0019, 0x0008, 0x0078,
    0x00F0, 0x0070, 0x0290, 0x0410, 0x0010, 0x07A0, 0x0BA0, 0x03A0,
    0x0240, 0x1C40, 0x0C40, 0x1440, 0x0440, 0x1840, 0x0840, 0x1040,
    0x0040, 0x1F80, 0x0F80, 0x1780, 0x0780, 0x1B80, 0x0B80, 0x1380,
    0x0380, 0x1D80, 0x0D80, 0x1580, 0x0580, 0x1980, 0x0980, 0x1180,
    0x0180, 0x1E80, 0x0E80, 0x1680, 0x0680, 0x1A80, 0x0A80, 0x1280,
    0x0280, 0x1C80, 0x0C80, 0x1480, 0x0480, 0x1880, 0x0880, 0x1080,
    0x0080, 0x1F00, 0x0F00, 0x1700, 0x0700, 0x1B00, 0x0B00, 0x1300,
    0x0DA0, 0x05A0, 0x09A0, 0x01A0, 0x0EA0, 0x06A0, 0x0AA0, 0x02A0,
    0x0CA0, 0x04A0, 0x08A0, 0x00A0, 0x0F20, 0x0720, 0x0B20, 0x0320,
    0x0D20, 0x0520, 0x0920, 0x0120, 0x0E20, 0x0620, 0x0A20, 0x0220,
    0x0C20, 0x0420, 0x0820, 0x0020, 0x0FC0, 0x07C0, 0x0BC0, 0x03C0,
    0x0DC0, 0x05C0, 0x09C0, 0x01C0, 0x0EC0, 0x06C0, 0x0AC0, 0x02C0,
    0x0CC0, 0x04C0, 0x08C0, 0x00C0, 0x0F40, 0x0740, 0x0B40, 0x0340,
    0x0300, 0x0D40, 0x1D00, 0x0D00, 0x1500, 0x0540, 0x0500, 0x1900,
    0x0900, 0x0940, 0x1100, 0x0100, 0x1E00, 0x0E00, 0x0140, 0x1600,
    0x0600, 0x1A00, 0x0E40, 0x0640, 0x0A40, 0x0A00, 0x1200, 0x0200,
    0x1C00, 0x0C00, 0x1400, 0x0400, 0x1800, 0x0800, 0x1000, 0x0000,
)


def _gen_decode_tab(start_indexes: bytes, length_bits: bytes) -> bytes:
    positions = bytearray(0x100)
    for i, bits in enumerate(length_bits):
        step = 1 << bits
        for idx in range(start_indexes[i], 0x100, step):
            positions[idx] = i
    return bytes(positions)


_LENGTH_CODES = _gen_decode_tab(_LEN_CODE, _LEN_BITS)
_DIST_POS_CODES = _gen_decode_tab(_DIST_CODE, _DIST_BITS)


def _gen_asc_tabs():
    bits = bytearray(_CH_BITS_ASC)
    t2c34 = bytearray(0x100)
    t2d34 = bytearray(0x100)
    t2e34 = bytearray(0x80)
    t2eb4 = bytearray(0x100)
    for count in range(0xFF, -1, -1):
        b = bits[count]
        code = _CH_CODE_ASC[count]
        if b <= 8:
            add = 1 << b
            acc = code
            while True:
                t2c34[acc] = count
                acc += add
                if acc >= 0x100:
                    break
        elif code & 0xFF:
            t2c34[code & 0xFF] = 0xFF
            if code & 0x3F:
                b -= 4
                bits[count] = b
                add = 1 << b
                acc = code >> 4
                while True:
                    t2d34[acc] = count
                    acc += add
                    if acc >= 0x100:
                        break
            else:
                b -= 6
                bits[count] = b
                add = 1 << b
                acc = code >> 6
                while True:
                    t2e34[acc] = count
                    acc += add
                    if acc >= 0x80:
                        break
        else:
            b -= 8
            bits[count] = b
            add = 1 << b
            acc = code >> 8
            while True:
                t2eb4[acc] = count
                acc += add
                if acc >= 0x100:
                    break
    return bytes(bits), bytes(t2c34), bytes(t2d34), bytes(t2e34), bytes(t2eb4)


_ASC_TABS = None  # built lazily


def explode(data: bytes, out_size: int | None = None) -> bytes:
    """Decompress PKWare DCL "implode" data (binary or ASCII mode).

    Decoding stops at the end-of-stream code or once ``out_size`` bytes have
    been produced. Raises :class:`MpqError` on corrupt input.
    """
    global _ASC_TABS
    n = len(data)
    if n < 3:
        raise MpqError("PKWare DCL: input too short")
    ctype = data[0]
    dbits = data[1]
    if dbits < 4 or dbits > 6:
        raise MpqError("PKWare DCL: invalid dictionary size %d" % dbits)
    if ctype == 0:
        ascii_mode = False
    elif ctype == 1:
        ascii_mode = True
        if _ASC_TABS is None:
            _ASC_TABS = _gen_asc_tabs()
        ch_bits, t2c34, t2d34, t2e34, t2eb4 = _ASC_TABS
    else:
        raise MpqError("PKWare DCL: invalid compression mode %d" % ctype)
    dmask = (1 << dbits) - 1

    src = bytes(data) + b"\x00" * 16
    limit = n + 4  # bytes we may read past the real end (zero padding) before failing
    total_bits = n * 8
    ip = 2
    bb = 0
    nb = 0
    out = bytearray()
    want = out_size if out_size is not None else -1
    length_codes = _LENGTH_CODES
    len_bits = _LEN_BITS
    ex_len_bits = _EX_LEN_BITS
    len_base = _LEN_BASE
    dist_pos_codes = _DIST_POS_CODES
    dist_bits = _DIST_BITS

    while True:
        if len(out) == want:
            break
        # Need at most 30 bits per symbol; keep >= 32 buffered.
        while nb < 32:
            bb |= src[ip] << nb
            ip += 1
            nb += 8
        if (ip - 2) * 8 - nb > total_bits - 16 and ip > limit:
            raise MpqError("PKWare DCL: unexpected end of input")
        if bb & 1:
            # Repetition: length code
            bb >>= 1
            lc = length_codes[bb & 0xFF]
            k = len_bits[lc]
            bb >>= k
            nb -= 1 + k
            eb = ex_len_bits[lc]
            if eb:
                lc = len_base[lc] + (bb & ((1 << eb) - 1))
                bb >>= eb
                nb -= eb
            if lc == 0x205:  # end of stream (literal 0x305)
                break
            rep = lc + 2
            # Distance
            dpc = dist_pos_codes[bb & 0xFF]
            k = dist_bits[dpc]
            bb >>= k
            nb -= k
            if rep == 2:
                dist = ((dpc << 2) | (bb & 3)) + 1
                bb >>= 2
                nb -= 2
            else:
                dist = ((dpc << dbits) | (bb & dmask)) + 1
                bb >>= dbits
                nb -= dbits
            start = len(out) - dist
            if start < 0:
                raise MpqError("PKWare DCL: repetition distance out of range")
            if dist >= rep:
                out += out[start:start + rep]
            else:
                chunk = out[start:]
                reps, rem = divmod(rep, dist)
                out += chunk * reps + chunk[:rem]
        elif not ascii_mode:
            out.append((bb >> 1) & 0xFF)
            bb >>= 9
            nb -= 9
        else:
            bb >>= 1
            nb -= 1
            low = bb & 0xFF
            if low:
                value = t2c34[low]
                if value == 0xFF:
                    if bb & 0x3F:
                        bb >>= 4
                        nb -= 4
                        value = t2d34[bb & 0xFF]
                    else:
                        bb >>= 6
                        nb -= 6
                        value = t2e34[bb & 0x7F]
            else:
                bb >>= 8
                nb -= 8
                value = t2eb4[bb & 0xFF]
            k = ch_bits[value]
            bb >>= k
            nb -= k
            out.append(value)

    consumed_bits = (ip - 2) * 8 - nb
    if consumed_bits > (n - 2) * 8:
        raise MpqError("PKWare DCL: unexpected end of input")
    if out_size is not None:
        if len(out) < out_size:
            raise MpqError(
                "PKWare DCL: stream ended after %d of %d bytes" % (len(out), out_size)
            )
        del out[out_size:]
    return bytes(out)


# ---------------------------------------------------------------------------
# Sector decompression


def _decompress_sector(data: bytes, out_size: int) -> bytes:
    """Decompress a COMPRESS-flag sector (first byte is the compression mask)."""
    if not data:
        raise MpqError("empty compressed sector")
    mask = data[0]
    payload = data[1:]
    if mask == COMP_LZMA:
        raise MpqUnsupportedCompression("LZMA compression (0x12) is not supported")
    unsupported = mask & (COMP_HUFFMAN | COMP_SPARSE | COMP_ADPCM_MONO | COMP_ADPCM_STEREO)
    if unsupported or mask & ~(COMP_ZLIB | COMP_PKWARE | COMP_BZIP2 | unsupported):
        names = []
        if mask & COMP_HUFFMAN:
            names.append("Huffman")
        if mask & (COMP_ADPCM_MONO | COMP_ADPCM_STEREO):
            names.append("ADPCM")
        if mask & COMP_SPARSE:
            names.append("sparse")
        raise MpqUnsupportedCompression(
            "unsupported compression mask 0x%02X (%s); Huffman/ADPCM are only used "
            "for .wav files" % (mask, ", ".join(names) or "unknown bits")
        )
    if mask == 0:
        raise MpqError("compressed sector has empty compression mask")
    # StormLib decompression order: bzip2, pkware, zlib.
    if mask & COMP_BZIP2:
        try:
            payload = bz2.decompress(payload)
        except (OSError, ValueError) as exc:
            raise MpqError("bzip2 decompression failed: %s" % exc) from exc
    if mask & COMP_PKWARE:
        last = not (mask & COMP_ZLIB)
        payload = explode(payload, out_size if last else None)
    if mask & COMP_ZLIB:
        try:
            payload = zlib.decompress(payload)
        except zlib.error as exc:
            raise MpqError("zlib decompression failed: %s" % exc) from exc
    if len(payload) != out_size:
        raise MpqError(
            "sector decompressed to %d bytes, expected %d" % (len(payload), out_size)
        )
    return payload


# ---------------------------------------------------------------------------
# Archive


class MpqArchive:
    """Read-only MPQ v0 archive.

    ``read_file`` / ``has_file`` take archive paths with backslashes
    (forward slashes are accepted too); lookup is case-insensitive.
    """

    def __init__(self, path: str | os.PathLike):
        self.path = os.fspath(path)
        self._fp = open(self.path, "rb")
        try:
            self._fp.seek(0, os.SEEK_END)
            self._file_size = self._fp.tell()
            self._load()
        except BaseException:
            self._fp.close()
            raise

    # -- context manager / lifetime -----------------------------------------

    def close(self) -> None:
        if self._fp is not None:
            self._fp.close()
            self._fp = None

    def __enter__(self) -> "MpqArchive":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def __repr__(self) -> str:
        return "MpqArchive(%r)" % self.path

    # -- low level -----------------------------------------------------------

    def _read_at(self, offset: int, size: int) -> bytes:
        if self._fp is None:
            raise ValueError("MPQ archive is closed")
        self._fp.seek(offset)
        return self._fp.read(size)

    def _find_header(self) -> int:
        offset = 0
        chunk_size = 1 << 20
        while offset < self._file_size:
            chunk = self._read_at(offset, chunk_size)
            if not chunk:
                break
            for rel in range(0, len(chunk) - 3, 512):
                sig = chunk[rel:rel + 4]
                pos = offset + rel
                if sig == b"MPQ\x1a":
                    return pos
                if sig == b"MPQ\x1b":
                    hdr = self._read_at(pos, 16)
                    if len(hdr) == 16:
                        header_offs = struct.unpack_from("<I", hdr, 8)[0]
                        target = pos + header_offs
                        if self._read_at(target, 4) == b"MPQ\x1a":
                            return target
            offset += chunk_size
        raise MpqError("%s: no MPQ header found" % self.path)

    def _load(self) -> None:
        base = self._find_header()
        hdr = self._read_at(base, 32)
        if len(hdr) < 32:
            raise MpqError("truncated MPQ header")
        (
            _sig,
            header_size,
            _archive_size,
            fmt_version,
            sector_shift,
            hash_pos,
            block_pos,
            hash_count,
            block_count,
        ) = struct.unpack("<4sIIHHIIII", hdr)
        # Diablo II archives are v0; some protectors scribble header_size/version,
        # StormLib treats such archives as v0 anyway, so we only warn via attribute.
        self.format_version = fmt_version
        self.header_size = header_size
        self.archive_offset = base
        self.sector_size = 512 << sector_shift
        if hash_count == 0 or hash_count & (hash_count - 1):
            # StormLib tolerates non power-of-two; masking needs size-1 semantics.
            pass
        self._hash_count = hash_count
        self._hash_table = self._load_table(
            base + hash_pos, hash_count, "(hash table)"
        )
        self._block_table = self._load_table(
            base + block_pos, block_count, "(block table)"
        )
        self._listfile_cache: list[str] | None = None

    def _load_table(self, pos: int, count: int, key_name: str) -> list[tuple]:
        size = count * 16
        raw = self._read_at(pos, size)
        if len(raw) < size:
            # Truncated table (seen in some protected archives): zero-pad.
            raw = raw[: len(raw) // 16 * 16]
            count = len(raw) // 16
        dec = _decrypt(raw, hash_string(key_name, _HASH_FILE_KEY))
        return [struct.unpack_from("<4I", dec, i * 16) for i in range(count)]

    def _find_block(self, name: str) -> tuple | None:
        if not self._hash_table:
            return None
        raw = _normalize_name(name)
        start = hash_string(raw, _HASH_TABLE_OFFSET)
        name_a = hash_string(raw, _HASH_NAME_A)
        name_b = hash_string(raw, _HASH_NAME_B)
        count = len(self._hash_table)
        # Power-of-two tables use masking; fall back to modulo otherwise.
        if count & (count - 1) == 0:
            idx = start & (count - 1)
        else:
            idx = start % count
        fallback = None
        nblocks = len(self._block_table)
        for _ in range(count):
            h_a, h_b, loc_plat, block_index = self._hash_table[idx]
            if block_index == _HASH_ENTRY_EMPTY:
                break
            if (
                block_index != _HASH_ENTRY_DELETED
                and h_a == name_a
                and h_b == name_b
                and block_index < nblocks
            ):
                locale = loc_plat & 0xFFFF
                block = self._block_table[block_index]
                if block[3] & FLAG_EXISTS:
                    if locale == 0:
                        return block
                    if fallback is None:
                        fallback = block
            idx = (idx + 1) % count
        return fallback

    # -- public API ----------------------------------------------------------

    def has_file(self, name: str) -> bool:
        return self._find_block(name) is not None

    def read_file(self, name: str) -> bytes | None:
        """Return the file's contents, or ``None`` if it is not in the archive."""
        block = self._find_block(name)
        if block is None:
            return None
        return self._read_block(block, name)

    def listfile(self) -> list[str]:
        """Names from the archive's ``(listfile)``, or [] if it has none."""
        if self._listfile_cache is None:
            names: list[str] = []
            try:
                data = self.read_file("(listfile)")
            except MpqError:
                data = None
            if data:
                text = data.decode("latin-1")
                for line in text.replace("\r", "\n").replace(";", "\n").split("\n"):
                    line = line.strip()
                    if line:
                        names.append(line)
            self._listfile_cache = names
        return list(self._listfile_cache)

    # -- file extraction -----------------------------------------------------

    def _read_block(self, block: tuple, name: str) -> bytes:
        file_pos, csize, fsize, flags = block
        if flags & FLAG_DELETE_MARKER:
            return b""
        pos = self.archive_offset + file_pos
        if fsize == 0:
            return b""

        key = 0
        encrypted = bool(flags & FLAG_ENCRYPTED)
        if encrypted:
            base = _normalize_name(name).rsplit(b"\\", 1)[-1]
            key = hash_string(base, _HASH_FILE_KEY)
            if flags & FLAG_FIX_KEY:
                key = ((key + file_pos) & _M32) ^ fsize

        compressed = bool(flags & (FLAG_COMPRESS | FLAG_IMPLODE))

        if flags & FLAG_SINGLE_UNIT:
            raw = self._read_at(pos, csize)
            if len(raw) < csize:
                raise MpqError("%s: truncated file data" % name)
            if encrypted:
                raw = _decrypt(raw, key)
            if compressed and csize < fsize:
                return self._decompress(raw, fsize, flags)
            return raw[:fsize]

        sector_size = self.sector_size
        nsectors = (fsize + sector_size - 1) // sector_size

        if not compressed:
            raw = self._read_at(pos, fsize)
            if len(raw) < fsize:
                raise MpqError("%s: truncated file data" % name)
            if not encrypted:
                return raw
            parts = []
            for i in range(nsectors):
                parts.append(
                    _decrypt(raw[i * sector_size:(i + 1) * sector_size], (key + i) & _M32)
                )
            return b"".join(parts)

        # Sector offset table (nsectors + 1 entries; +1 more if SECTOR_CRC).
        nentries = nsectors + 1
        table_raw = self._read_at(pos, nentries * 4)
        if len(table_raw) < nentries * 4:
            raise MpqError("%s: truncated sector offset table" % name)
        if encrypted:
            table_raw = _decrypt(table_raw, (key - 1) & _M32)
        offsets = struct.unpack("<%dI" % nentries, table_raw)
        if offsets[0] != nentries * 4 and offsets[0] != (nentries + 1) * 4:
            # Not necessarily fatal, but a wrong key produces garbage here.
            if offsets[0] > csize or any(
                offsets[i + 1] < offsets[i] for i in range(nsectors)
            ):
                raise MpqError(
                    "%s: invalid sector offset table (wrong decryption key?)" % name
                )
        if offsets[-1] > csize or any(
            offsets[i + 1] < offsets[i] for i in range(nsectors)
        ):
            raise MpqError("%s: invalid sector offset table" % name)

        blob = self._read_at(pos, offsets[-1])
        parts = []
        remaining = fsize
        for i in range(nsectors):
            expected = min(sector_size, remaining)
            sector = blob[offsets[i]:offsets[i + 1]]
            if encrypted:
                sector = _decrypt(sector, (key + i) & _M32)
            if len(sector) < expected:
                sector = self._decompress(sector, expected, flags)
            elif len(sector) > expected:
                sector = sector[:expected]
            parts.append(sector)
            remaining -= expected
        return b"".join(parts)

    @staticmethod
    def _decompress(data: bytes, out_size: int, flags: int) -> bytes:
        if flags & FLAG_COMPRESS:
            return _decompress_sector(data, out_size)
        # IMPLODE: whole sector is PKWare DCL, no compression-type byte.
        return explode(data, out_size)
