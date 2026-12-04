"""Read the unit presets of a Diablo II level preset file (.ds1). Pure standard library, read-only.

A DS1 is a preset map piece (LvlPrest.txt File1-File6). After its header and tile layers it lists the units
placed in it: monsters (type 1, an index into the act's MonPreset.txt rows) and objects (type 2, ObjPreset).
Only those are read here; the tiles are skipped by their size. The layout is the one D2Common's DS1 loader
reads (6FD5B560 in 1.13c, D710.1): version, width - 1, height - 1, act (version 8+), substitution type
(10+), the tile file names (3+), two unused words (9-13), the wall and floor layer counts (4+; one floor
before 16), the layers back to back (width x height words each), then the units (version 2+), each type, id,
x, y and, from version 6, flags.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass

MONSTER, OBJECT = 1, 2


@dataclass(frozen=True)
class Preset:
    type: int      # 1 monster, 2 object
    id: int        # row of that act's MonPreset.txt (monsters) or ObjPreset (objects)
    x: int         # sub-tile position in the file
    y: int


@dataclass(frozen=True)
class Ds1:
    version: int
    width: int     # in tiles
    height: int
    act: int       # 0-based, as the file stores it (0 before version 8)
    presets: tuple


class Ds1Error(ValueError):
    pass


def parse(data: bytes) -> Ds1:
    """The header and unit presets of one DS1 file's bytes."""
    pos = 0

    def word() -> int:
        nonlocal pos
        if pos + 4 > len(data):
            raise Ds1Error("DS1 ends early")
        (v,) = struct.unpack_from("<i", data, pos)
        pos += 4
        return v

    version = word()
    if not 1 <= version <= 18:
        raise Ds1Error(f"not a DS1 (version {version})")
    width, height = word() + 1, word() + 1
    if not (0 < width <= 1024 and 0 < height <= 1024):
        raise Ds1Error(f"not a DS1 ({width} x {height} tiles)")
    act = min(word(), 4) if version >= 8 else 0      # D2Common keeps acts above V as act V
    subst = word() if version >= 10 else 0
    if version >= 3:
        for _ in range(word()):
            end = data.find(b"\0", pos)
            if end < 0:
                raise Ds1Error("DS1 ends inside its file names")
            pos = end + 1
    if 9 <= version <= 13:
        pos += 8
    if version >= 4:
        walls = word()
        floors = word() if version >= 16 else 1
        layers = walls * 2 + floors + 1 + (1 if subst in (1, 2) else 0)   # wall + orientation, floors, shadow, tag
    else:
        layers = 5          # wall, floor, orientation, tag, shadow
    pos += layers * width * height * 4
    presets = []
    if version >= 2:
        for _ in range(word()):
            kind, pid, x, y = word(), word(), word(), word()
            if version >= 6:
                word()
            presets.append(Preset(kind, pid, x, y))
    return Ds1(version, width, height, act, tuple(presets))
