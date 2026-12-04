"""Item pictures: the game's own inventory graphics, as PNG.

Each item's inventory graphic is a DC6 file `data\\global\\items\\<invfile>.dc6` in the
install's MPQs (same order as the tables: pd2data.mpq > patch_d2.mpq > base MPQs),
drawn with the act 1 palette `data\\global\\palette\\ACT1\\pal.dat`. Read only: the MPQs
are never written, and the PNGs are cached under data_dir/images/<MPQ fingerprint>/,
so a PD2 patch (new fingerprint) refreshes them.

DC6 layout (as the game's D2CMP reads it): header of six u32 (version, flags,
encoding, terminator, directions, frames per direction), then one u32 offset per
frame; each frame is eight i32 (flip, width, height, x offset, y offset, unknown,
next block, data length) followed by the run-length data. Stdlib only.
"""

from __future__ import annotations

import base64
import os
import re
import struct
import zlib
from pathlib import Path

from .mpq import MpqArchive, MpqError
from .d2s import ACTS, QUEST_LOG
from .tables import install_mpqs, tables_fingerprint

NAME_RE = re.compile(r"[A-Za-z0-9_]{1,48}")
# A tinted picture: "<graphic>__<InvTrans 1-8>_<Colors.txt row 0-20>" (see Item.inv_tint).
TINT_RE = re.compile(r"(?P<name>[A-Za-z0-9_]{1,40}?)__(?P<trans>[1-8])_(?P<colour>[0-9]|1[0-9]|20)")
# The colour-map files of ItemsTxt InvTrans/Transform 1-8, in the game's order (D2MOO
# D2Win/src/D2Comp.cpp loads them by number, ... "invgrey2" 7, "invgreybrown" 8). Each holds
# 21 maps of 256 palette indices, one per Colors.txt row (5376 bytes; D2CMP_MixPalette).
TRANSFORM_DIR = "data\\global\\items\\Palette\\"
TRANSFORMS = ("grey", "grey2", "gold", "brown", "greybrown", "invgrey", "invgrey2", "invgreybrown")
TRANSFORM_COLOURS = 21
MAX_NAMES = 64
ITEM_DIR = "data\\global\\items\\"
SKILL_DIR = "data\\global\\ui\\SPELLS\\"
MAX_ICONS = 200  # more than any class's icon file has frames (the Barbarian's has 156)
PALETTE = "data\\global\\palette\\ACT1\\pal.dat"
MAX_SIDE = 1024  # larger than any inventory graphic; guards against a corrupt header


class DC6Error(ValueError):
    pass


def valid_names(names) -> list[str]:
    """The requested names, checked (pattern and count) and without duplicates, in order."""
    if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
        raise ValueError("names must be a list of strings")
    if len(names) > MAX_NAMES:
        raise ValueError(f"at most {MAX_NAMES} names per call")
    out: list[str] = []
    for n in names:
        if not NAME_RE.fullmatch(n):
            raise ValueError(f"bad graphic name {n[:50]!r} (letters, digits and _ only, 1-40)")
        if n not in out:
            out.append(n)
    return out


def load_palette(data: bytes) -> list[tuple[int, int, int]]:
    """256 colours (r, g, b) from a D2 palette: 256 x BGR (768 bytes; a 1024-byte BGRA
    file is read with stride 4)."""
    if len(data) < 768:
        raise DC6Error(f"palette is {len(data)} bytes, expected 768")
    step = 4 if len(data) == 1024 else 3
    return [(data[i * step + 2], data[i * step + 1], data[i * step]) for i in range(256)]


def dc6_frames(data: bytes) -> int:
    """Number of frames (all directions) in a DC6 file."""
    if len(data) < 24:
        raise DC6Error("DC6 file too short")
    version, _flags, _enc, _term, dirs, frames = struct.unpack_from("<6I", data, 0)
    if version != 6 or dirs < 1 or frames < 1:
        raise DC6Error(f"not a DC6 file (version {version}, {dirs} directions, {frames} frames)")
    if 24 + 4 * dirs * frames > len(data):
        raise DC6Error("DC6 frame table runs past the end of the file")
    return dirs * frames


def decode_dc6(data: bytes, frame: int = 0) -> tuple[int, int, bytearray]:
    """One frame (default the first; frames of all directions counted in file order):
    (width, height, palette indices row by row from the top). Index 0 is transparent
    (runs with the high bit set leave pixels at 0). Skill icon files hold every icon of a
    class as frames of one direction, indexed by SkillDesc.txt IconCel."""
    total = dc6_frames(data)
    if not 0 <= frame < total:
        raise DC6Error(f"DC6 has {total} frames, no frame {frame}")
    fpos = struct.unpack_from("<I", data, 24 + 4 * frame)[0]
    if fpos + 32 > len(data):
        raise DC6Error("DC6 frame header runs past the end of the file")
    flip, width, height, _ox, _oy, _unk, _next, length = struct.unpack_from("<8i", data, fpos)
    if not (0 < width <= MAX_SIDE and 0 < height <= MAX_SIDE) or length < 0:
        raise DC6Error(f"DC6 frame has bad size {width}x{height} (length {length})")
    start = fpos + 32
    if start + length > len(data):
        raise DC6Error("DC6 frame data runs past the end of the file")
    px = bytearray(width * height)
    step = 1 if flip else -1          # rows are stored bottom-up unless the frame is flipped
    x, y = 0, (0 if flip else height - 1)
    i, end = start, start + length
    while i < end:
        b = data[i]
        i += 1
        if b == 0x80:                 # end of scanline
            x, y = 0, y + step
        elif b & 0x80:                # transparent run
            x += b & 0x7F
        else:                         # b palette indices follow
            run = data[i:i + b]
            i += b
            if 0 <= y < height and x < width:
                n = min(len(run), width - x)
                px[y * width + x:y * width + x + n] = run[:n]
            x += b
    return width, height, px


def png_rgba(width: int, height: int, rgba: bytes) -> bytes:
    """An 8-bit RGBA PNG (filter 0 on every row)."""
    if len(rgba) != width * height * 4:
        raise ValueError("pixel data does not match the size")

    def chunk(tag: bytes, body: bytes) -> bytes:
        return (struct.pack(">I", len(body)) + tag + body
                + struct.pack(">I", zlib.crc32(tag + body) & 0xFFFFFFFF))

    stride = width * 4
    raw = b"".join(b"\0" + rgba[y * stride:(y + 1) * stride] for y in range(height))
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def colour_map(data: bytes, colour: int) -> bytes:
    """Map `colour` (Colors.txt row) of a colour-map file: 256 palette indices."""
    if len(data) < TRANSFORM_COLOURS * 256 or not 0 <= colour < TRANSFORM_COLOURS:
        raise DC6Error(f"colour map has {len(data)} bytes, no colour {colour}")
    return data[colour * 256:(colour + 1) * 256]


def dc6_to_png(dc6: bytes, palette: list[tuple[int, int, int]], frame: int = 0,
               remap: bytes | None = None) -> bytes:
    """A frame as PNG; `remap` (a colour map) replaces each palette index first, as the game
    does when it draws an item with a tint. Index 0 stays transparent."""
    w, h, px = decode_dc6(dc6, frame)
    if remap is not None:
        px = bytes(remap[i] if i else 0 for i in px)
    lut = [bytes((r, g, b, 255)) for r, g, b in palette]
    lut[0] = b"\0\0\0\0"
    return png_rgba(w, h, b"".join(lut[i] for i in px))


# ---- the lobby frame (Forge #593, D593.1) -------------------------------------------------------------
# The Battle.net lobby's bottom bar: a stone slab between two gold rails, a knotwork plaque either side of a
# round medallion whose gem is drawn on top from gembutton.dc6. The page uses it as its header edge.
LOBBY_BG = "data\\global\\ui\\BIGMENU\\bnet.dc6"        # 800x600 background in 256x256 tiles (PD2: pd2assets)
LOBBY_GEM = "data\\global\\ui\\BIGMENU\\gembutton.dc6"  # 4 frames of 12x13: blue lit, blue dim, purple lit, purple dim
LOBBY_NAMES = ("ui_lobby_rail", "ui_lobby_knot_l", "ui_lobby_medallion", "ui_lobby_knot_r", "ui_lobby_gem")
# Where the bar is in bnet.dc6, measured on the Season 14 install (pd2assets and d2exp draw the bar the same):
LOBBY_SLAB = (447, 494)          # rows: gold rail 447-448, slab, gold rail 491-492, shadow 493
LOBBY_CUT = (254, 433, 554, 518)  # the centrepiece: both plaques and the medallion (x0, y0, x1, y1)
LOBBY_SPLIT = (370, 438)         # columns where the medallion starts and ends (it is 68 wide, centred on the gem)
LOBBY_GEM_AT = (398, 461)        # gembutton's frame 0 is painted into the background exactly here
LOBBY_RING = (404, 467, 34.5)    # the medallion's ring: centre and radius
LOBBY_TILE = (100, 228)          # a plain stretch of slab; the rail is this and its mirror image, so it tiles
# The game's gauntlet cursor (Forge #712, D712.2), shown over the lobby gem: ohand.dc6's first frame. The game draws a
# cursor frame with its DC6 offsets from the mouse (x offset across, y offset to the frame's bottom row), so the
# mouse point inside the picture is (-x offset, height - y offset); measured on the Season 14 install: (1, 2).
CURSOR_HAND = "data\\global\\ui\\CURSOR\\ohand.dc6"
CURSOR_NAME = "ui_cursor_hand"
CURSOR_HOT = (1, 2)              # the page's CSS hotspot (app.js GEM_CURSOR_HOT); a file that differs gives no cursor
# The party portraits (Forge #830, D830.1): the class heads the game draws at the top left for each party member, the
# same strip as the hireling's portrait. D2Client (build d966904eb5022c2e) loads them in 6FB0B260 from
# data\global\ui\HIREABLES\<Class>Icon.dc6 and picks one in its party-portrait draw by the roster's class id through
# the jump table 6FB0BCA4: class 0-6 is the file below, in that order. One frame of 46 x 41, gold frame included.
PORTRAIT_DIR = "data\\global\\ui\\HIREABLES\\"
PORTRAIT_FILES = ("AmazonIcon", "SorceressIcon", "NecromancerIcon", "PaladinIcon", "BarbarianIcon", "DruidIcon",
                  "AssassinIcon")
PORTRAIT_SIZE = (46, 41)         # the life bar under it is drawn 46 wide; a file of another size gives no portrait
PORTRAIT_NAMES = tuple(f"ui_portrait_{f[:-4].lower()}" for f in PORTRAIT_FILES)   # ui_portrait_amazon, ... by class id


# ---- the quest log (Forge #832, D832.1) -------------------------------------------------------------------
# D2Client's quest log (QuestLog.cpp, build d966904eb5022c2e) draws each quest from `ui\\menu\\<file>.dc6` (27 frames
# of 72 x 86; the file per quest word is d2s.QUEST_LOG) and the act tabs from `ui\\menu\\expquesttabs.dc6` (two
# frames per act: the act shown, then the others). Its frame per state, read in the draw 6FACEF10: a quest never
# started frame 26 (darkened), one started or waiting for its reward frame 0 (full colour), one done frame 24 (grey,
# where its burn ends). The page draws done and not done only (owner, card #832), each as the log draws it.
QUEST_DIR = "data\\global\\ui\\MENU\\"
QUEST_ICON_SIZE = (72, 86)
QUEST_ICON_FRAMES = 27
QUEST_STATE_FRAMES = (26, 0, 24)  # not started, started (not done), done: side by side in that order
QUEST_TABS_FILE = "expquesttabs"
QUEST_TAB_SIZE = (63, 31)
QUEST_TAB_FRAMES = 10            # five acts, two frames each
QUEST_TABS_NAME = "ui_quest_tabs"
# ui_quest_a<act>q<n>: the save's quest n of act (d2s.ACTS order, the page's quest numbers) -> its log file
QUEST_FILES = {f"ui_quest_a{ai + 1}q{qi + 1}": QUEST_LOG[w][0]
               for ai, act in enumerate(ACTS) for qi, w in enumerate(act["quests"])}
QUEST_NAMES = tuple(QUEST_FILES)


# ---- the character screen (Forge #853, D853.2) ---------------------------------------------------------------
# PD2's sheet (ProjectDiablo 102AB860, build d966904eb5022c2e) draws the first four frames of D2Client's
# `Panel\\InvChar6` (loaded at D2Client 6FAD7DD5; PD2 ships its own in pd2assets.mpq) as one 320 x 432 panel:
# 256 x 256 and 64 x 256 on top, 256 x 176 and 64 x 176 under them. Its frames 4-7 are the inventory.
# The stat-points box under the attributes is `Panel\\skillpoints` (one 135 x 23 frame, D2Client 6FAD7E79),
# drawn by 102AB6A0 only while points are left to spend.
CHAR_PANEL_FILE = "data\\global\\ui\\PANEL\\invchar6.dc6"
CHAR_PANEL_FRAMES = 8
CHAR_PANEL_TILES = ((0, 0, 256, 256), (256, 0, 64, 256), (0, 256, 256, 176), (256, 256, 64, 176))  # x, y, w, h
CHAR_PANEL_SIZE = (320, 432)
CHAR_PANEL_NAME = "ui_char_panel"
CHAR_STATBOX_FILE = "data\\global\\ui\\PANEL\\skillpoints.dc6"
CHAR_STATBOX_SIZE = (135, 23)
CHAR_STATBOX_NAME = "ui_char_statbox"
CHAR_NAMES = (CHAR_PANEL_NAME, CHAR_STATBOX_NAME)


def char_panel(dc6: bytes, palette: list[tuple[int, int, int]]) -> bytes | None:
    """The character screen's panel (InvChar6 frames 0-3 put together, 320 x 432), or None if the file is not
    CHAR_PANEL_FRAMES frames whose first four are the measured tiles (a redrawn panel is left out, not shown cut)."""
    try:
        if dc6_frames(dc6) != CHAR_PANEL_FRAMES:
            return None
        pw, ph = CHAR_PANEL_SIZE
        canvas = bytearray(pw * ph)
        for f, (x0, y0, w, h) in enumerate(CHAR_PANEL_TILES):
            fw, fh, px = decode_dc6(dc6, f)
            if (fw, fh) != (w, h):
                return None
            for y in range(h):
                canvas[(y0 + y) * pw + x0:(y0 + y) * pw + x0 + w] = px[y * w:(y + 1) * w]
    except (DC6Error, struct.error):
        return None
    lut = [bytes((*c, 255)) for c in palette]
    lut[0] = b"\0\0\0\0"
    return png_rgba(pw, ph, b"".join(lut[c] for c in canvas))


def char_statbox(dc6: bytes, palette: list[tuple[int, int, int]]) -> bytes | None:
    """The stat-points box (skillpoints.dc6, one 135 x 23 frame), or None if the file is not that."""
    return frame_strip(dc6, palette, [0], CHAR_STATBOX_SIZE, 1)


def frame_strip(dc6: bytes, palette: list[tuple[int, int, int]], frames: list[int], size: tuple[int, int],
                count: int) -> bytes | None:
    """Frames `frames` of a DC6 of exactly `count` frames, all `size`, side by side in one PNG, or None if the file
    is not that (a PD2 patch that redraws it is left out, not shown cut)."""
    try:
        if dc6_frames(dc6) != count:
            return None
        w, h = size
        cels = []
        for f in frames:
            fw, fh, px = decode_dc6(dc6, f)
            if (fw, fh) != size:
                return None
            cels.append(px)
    except (DC6Error, struct.error):
        return None
    lut = [bytes((*c, 255)) for c in palette]
    lut[0] = b"\0\0\0\0"
    return png_rgba(w * len(cels), h, b"".join(lut[c[y * w + x]] for y in range(h) for c in cels for x in range(w)))


def quest_icon(dc6: bytes, palette: list[tuple[int, int, int]]) -> bytes | None:
    """A quest's icon as the log draws it never started, started and done, side by side (216 x 86)."""
    return frame_strip(dc6, palette, list(QUEST_STATE_FRAMES), QUEST_ICON_SIZE, QUEST_ICON_FRAMES)


def quest_tabs(dc6: bytes, palette: list[tuple[int, int, int]]) -> bytes | None:
    """The quest log's act tabs, all ten frames side by side (630 x 31)."""
    return frame_strip(dc6, palette, list(range(QUEST_TAB_FRAMES)), QUEST_TAB_SIZE, QUEST_TAB_FRAMES)


def _lobby_metal(c: tuple[int, int, int]) -> bool:
    """A pixel of the frame's metal (grey or gold, outlines included), not the lobby's black or its turf."""
    r, g, b = c
    if g > r + 2 or (g >= r and g > b + 6):   # the turf under the bar is green
        return False
    return max(r, g, b) >= 22


def lobby_frame(bg: bytes, gem: bytes, palette: list[tuple[int, int, int]]) -> dict | None:
    """The lobby frame as PNGs {name: png} (LOBBY_NAMES), or None if the art is not the one measured:
    a rail tile (256 x 47, tiles across), the left plaque, the medallion and the right plaque (85 high, the slab
    at rows 14-60 of them), and the gem's four frames side by side (48 x 13). Read only; stdlib only."""
    try:
        frames = [decode_dc6(bg, i) for i in range(dc6_frames(bg))]
        gems = [decode_dc6(gem, i) for i in range(dc6_frames(gem))]
    except DC6Error:
        return None
    if len(gems) != 4 or any((w, h) != (12, 13) for w, h, _ in gems):
        return None
    # the tiles, left to right and top to bottom, rows of 800
    W, H = 800, 600
    px = bytearray(W * H)
    x = y = row_h = 0
    for w, h, tile in frames:
        if y + h > H or x + w > W:
            return None
        for ty in range(h):
            px[(y + ty) * W + x:(y + ty) * W + x + w] = tile[ty * w:(ty + 1) * w]
        x, row_h = x + w, max(row_h, h)
        if x >= W:
            x, y, row_h = 0, y + row_h, 0
    if y != H:
        return None
    # the measured places must hold what was measured: gem frame 0 painted in, gold rails across the slab
    gx, gy = LOBBY_GEM_AT
    g0 = gems[0][2]
    if any(g0[j * 12 + i] and g0[j * 12 + i] != px[(gy + j) * W + gx + i] for j in range(13) for i in range(12)):
        return None
    s0, s1 = LOBBY_SLAB

    def rgb(i: int) -> tuple[int, int, int]:
        return palette[i] if i else (0, 0, 0)

    def gold(yy: int) -> bool:
        return sum(1 for xx in range(*LOBBY_TILE) if min(rgb(px[yy * W + xx])) >= 40) * 2 > LOBBY_TILE[1] - LOBBY_TILE[0]

    if not (gold(s0) or gold(s0 + 1)) or not (gold(s1 - 3) or gold(s1 - 2)):
        return None
    x0, y0, x1, y1 = LOBBY_CUT
    outside = lambda xx, yy: not (x0 <= xx < x1 and y0 <= yy < y1) or s0 <= yy < s1   # noqa: E731
    # the lobby's black and turf, flooded in from the edge of the cut through anything that is not metal
    seen: set = set()
    todo = [(xx, yy) for xx in range(x0, x1) for yy in (y0, y1 - 1)]
    todo += [(xx, yy) for yy in range(y0, y1) for xx in (x0, x1 - 1)]
    while todo:
        xx, yy = todo.pop()
        if (xx, yy) in seen or outside(xx, yy) or _lobby_metal(rgb(px[yy * W + xx])):
            continue
        seen.add((xx, yy))
        todo += [(xx + 1, yy), (xx - 1, yy), (xx, yy + 1), (xx, yy - 1)]
    # what is left above and below the slab is frame only where it hangs on to the slab (no stray turf)
    keep: set = set()
    todo = [(xx, yy) for xx in range(x0, x1) for yy in (s0 - 1, s1)]
    while todo:
        xx, yy = todo.pop()
        if (xx, yy) in keep or (xx, yy) in seen or outside(xx, yy):
            continue
        keep.add((xx, yy))
        todo += [(xx + 1, yy), (xx - 1, yy), (xx, yy + 1), (xx, yy - 1)]
    # the lobby's pillar runs down into the ring; cut it off at the ring
    cx, cy, r = LOBBY_RING
    keep = {(xx, yy) for xx, yy in keep
            if yy >= s0 - 3 or not (cx - 49 <= xx < cx + 52) or (xx - cx) ** 2 + (yy - cy) ** 2 <= r * r}

    def png_of(xa: int, xb: int, ya: int, yb: int, solid: bool = False) -> bytes:
        out = bytearray()
        for yy in range(ya, yb):
            for xx in range(xa, xb):
                i = px[yy * W + xx]
                on = solid or s0 <= yy < s1 or (xx, yy) in keep
                out += bytes((*rgb(i), 255)) if on and i else b"\0\0\0\0"
        return png_rgba(xb - xa, yb - ya, bytes(out))

    ta, tb = LOBBY_TILE
    tile = bytearray()
    for yy in range(s0, s1):
        line = [bytes((*rgb(px[yy * W + xx]), 255)) for xx in range(ta, tb)]
        tile += b"".join(line) + b"".join(reversed(line))
    lut = [bytes((*c, 255)) for c in palette]
    lut[0] = b"\0\0\0\0"
    strip = b"".join(lut[g[2][j * 12 + i]] for j in range(13) for g in gems for i in range(12))
    ma, mb = LOBBY_SPLIT
    return {
        "ui_lobby_rail": png_rgba(2 * (tb - ta), s1 - s0, bytes(tile)),
        "ui_lobby_knot_l": png_of(x0, ma, y0, y1),
        "ui_lobby_medallion": png_of(ma, mb, y0, y1),
        "ui_lobby_knot_r": png_of(mb, x1, y0, y1),
        "ui_lobby_gem": png_rgba(48, 13, strip),
    }


def cursor_hand(dc6: bytes, palette: list[tuple[int, int, int]]) -> bytes | None:
    """The gauntlet cursor (ohand.dc6 frame 0) as a PNG, or None if its mouse point is not CURSOR_HOT (the page
    places the picture by that point, so a redrawn cursor is left out rather than shown off its point)."""
    try:
        if dc6_frames(dc6) < 1:
            return None
        fpos = struct.unpack_from("<I", dc6, 24)[0]
        _flip, _w, height, ox, oy = struct.unpack_from("<5i", dc6, fpos)
        if (-ox, height - oy) != CURSOR_HOT:
            return None
        return dc6_to_png(dc6, palette, 0)
    except (DC6Error, struct.error):
        return None


def class_portrait(dc6: bytes, palette: list[tuple[int, int, int]]) -> bytes | None:
    """A party portrait (one of PORTRAIT_FILES) as a PNG, drawn with the item pictures' act 1 palette, or None if
    the file is not one frame of PORTRAIT_SIZE (a PD2 patch that redraws them is left out, not shown cut)."""
    try:
        if dc6_frames(dc6) != 1:
            return None
        w, h, _px = decode_dc6(dc6, 0)
        if (w, h) != PORTRAIT_SIZE:
            return None
        return dc6_to_png(dc6, palette, 0)
    except (DC6Error, struct.error):
        return None


class ImageStore:
    """Inventory graphics from an install, cached as PNG per MPQ fingerprint."""

    def __init__(self, game_dir: str | os.PathLike, cache_root: str | os.PathLike):
        self.mpqs = list(reversed(install_mpqs(Path(game_dir))))   # highest priority first
        self.cache = Path(cache_root) / tables_fingerprint(list(reversed(self.mpqs)))
        self._open: list = []
        self._palette: list[tuple[int, int, int]] | None = None

    def _archives(self) -> list[MpqArchive]:
        if not self._open:
            self._open = [MpqArchive(str(p)) for p in self.mpqs]
        return self._open

    def close(self) -> None:
        for a in self._open:
            a.close()
        self._open = []

    def _find(self, inner: str) -> bytes | None:
        for a in self._archives():
            data = a.read_file(inner)
            if data:
                return data
        return None

    def palette(self) -> list[tuple[int, int, int]]:
        if self._palette is None:
            data = self._find(PALETTE)
            if data is None:
                raise DC6Error(f"{PALETTE} is not in the install's MPQs")
            self._palette = load_palette(data)
        return self._palette

    def _write(self, path: Path, data: bytes) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
        tmp.write_bytes(data)
        os.replace(tmp, path)

    def png(self, name: str) -> bytes | None:
        """The PNG of graphic `name` (case-insensitive), or None if the install has none."""
        key = name.lower()
        hit, miss = self.cache / f"{key}.png", self.cache / f"{key}.none"
        if hit.exists():
            return hit.read_bytes()
        if miss.exists():
            return None
        if key in LOBBY_NAMES:
            return self._lobby(key)
        if key == CURSOR_NAME:
            dc6 = self._find(CURSOR_HAND)
            png = cursor_hand(dc6, self.palette()) if dc6 else None
            self._write(hit if png else miss, png or b"")
            return png
        if key in QUEST_NAMES or key == QUEST_TABS_NAME:
            dc6 = self._find(QUEST_DIR + (QUEST_FILES.get(key) or QUEST_TABS_FILE) + ".dc6")
            png = (quest_tabs if key == QUEST_TABS_NAME else quest_icon)(dc6, self.palette()) if dc6 else None
            self._write(hit if png else miss, png or b"")
            return png
        if key in CHAR_NAMES:
            panel = key == CHAR_PANEL_NAME
            dc6 = self._find(CHAR_PANEL_FILE if panel else CHAR_STATBOX_FILE)
            png = (char_panel if panel else char_statbox)(dc6, self.palette()) if dc6 else None
            self._write(hit if png else miss, png or b"")
            return png
        if key in PORTRAIT_NAMES:
            dc6 = self._find(PORTRAIT_DIR + PORTRAIT_FILES[PORTRAIT_NAMES.index(key)] + ".dc6")
            png = class_portrait(dc6, self.palette()) if dc6 else None
            self._write(hit if png else miss, png or b"")
            return png
        tint = TINT_RE.fullmatch(key)
        remap = None
        if tint:
            cmap = self._find(TRANSFORM_DIR + TRANSFORMS[int(tint["trans"]) - 1] + ".dat")
            if cmap is not None:  # no map file in this install: the plain picture
                remap = colour_map(cmap, int(tint["colour"]))
            key = tint["name"]
        dc6 = self._find(ITEM_DIR + key + ".dc6")
        if dc6 is None:
            self._write(miss, b"")
            return None
        png = dc6_to_png(dc6, self.palette(), remap=remap)
        self._write(hit, png)
        return png

    def _lobby(self, key: str) -> bytes | None:
        """One of the lobby frame's pictures (LOBBY_NAMES). All five are drawn at once and cached
        like the item pictures; an install whose lobby art is not the one measured has none."""
        bg, gem = self._find(LOBBY_BG), self._find(LOBBY_GEM)
        pics = lobby_frame(bg, gem, self.palette()) if bg and gem else None
        for name in LOBBY_NAMES:
            png = (pics or {}).get(name)
            self._write(self.cache / (f"{name}.png" if png else f"{name}.none"), png or b"")
        return (pics or {}).get(key)

    def skill_icons(self, icon_file: str, cels: list[int]) -> dict:
        """Frames `cels` of skill icon file `icon_file` (data\\global\\ui\\SPELLS\\<file>.dc6,
        e.g. AmSkillicon; frame = SkillDesc.txt IconCel) as base64 PNGs, drawn with the same
        act 1 palette as the item pictures. {"icons": {cel: png}, "missing": [cels]}."""
        if not NAME_RE.fullmatch(icon_file):
            raise ValueError(f"bad icon file name {icon_file[:50]!r}")
        if len(cels) > MAX_ICONS or not all(isinstance(c, int) and not isinstance(c, bool)
                                            and 0 <= c < MAX_ICONS for c in cels):
            raise ValueError(f"icon frames must be at most {MAX_ICONS} numbers 0-{MAX_ICONS - 1}")
        key = icon_file.lower()
        icons: dict[str, str] = {}
        missing: list[int] = []
        dc6: bytes | None = None
        try:
            for cel in sorted(set(cels)):
                hit = self.cache / "skills" / f"{key}_{cel}.png"
                miss = self.cache / "skills" / f"{key}_{cel}.none"
                png = None
                if hit.exists():
                    png = hit.read_bytes()
                elif not miss.exists():
                    try:
                        if dc6 is None:
                            dc6 = self._find(SKILL_DIR + key + ".dc6") or b""
                        if dc6 and cel >= dc6_frames(dc6):
                            png = None                     # the file has no such frame
                        else:
                            png = dc6_to_png(dc6, self.palette(), cel) if dc6 else None
                        self._write(hit if png else miss, png or b"")
                    except (DC6Error, MpqError):  # unreadable: no icon now, not remembered
                        png = None
                if png:
                    icons[str(cel)] = base64.b64encode(png).decode("ascii")
                else:
                    missing.append(cel)
        finally:
            self.close()
        return {"file": icon_file, "icons": icons, "missing": missing}

    def get(self, names: list[str]) -> dict:
        images: dict[str, str] = {}
        missing: list[str] = []
        try:
            for n in valid_names(names):
                try:
                    png = self.png(n)
                except (DC6Error, MpqError):  # unreadable in this install: no picture
                    png = None
                if png is None:
                    missing.append(n)
                else:
                    images[n] = base64.b64encode(png).decode("ascii")
        finally:
            self.close()
        return {"images": images, "missing": missing}


# ---- pre-rendered pictures for the public page (Forge #315, D315.1) -------------------------

PRERENDER_DIR = "images"          # <tables folder>/images/<name>.png, shipped with the tables
PRERENDER_INDEX = "images.json"   # what was rendered and what the install lacks


def _num(v: str, default: int = 0) -> int:
    try:
        return int(str(v).strip())
    except ValueError:
        return default


def dye_colours(t) -> set[int]:
    """The Colors.txt rows a transform_dye value can give (Item.inv_tint, 102FB070: value - 1, 0 past
    20), for every value from min to max of each CubeMain output mod of property "dye"."""
    from .items import DYE_TOP_COLOUR
    out: set[int] = set()
    for r in t.extra("CubeMain.txt"):
        for k, v in r.items():
            if k and v.strip() == "dye":
                lo, hi = _num(r.get(f"{k} min", ""), 0), _num(r.get(f"{k} max", ""), 0)
                out |= {(n - 1 if n - 1 <= DYE_TOP_COLOUR else 0) for n in range(max(lo, 1), max(hi, lo) + 1)}
    return out


def picture_names(t) -> set[str]:
    """Every `inv` name an item can ask for (Item.picture): each base's graphics (invfile, its
    type's VarInvGfx InvGfx1..n, uniqueinvfile, setinvfile), each unique and set row's own,
    and the tinted ones. The tints are the ones Item.inv_tint can give: for a base whose
    InvTrans is a map file (1-8), its plain graphics in every colour a magic affix's
    transformcolor or a gem's transform names, and each unique or set row's graphic in its
    own invtransform; and every graphic of a base with a map file in each colour a transform_dye value of
    a CubeMain row can give (D1201.1). Lower case, only names the route accepts (NAME_RE / TINT_RE)."""
    ncol = min(len(t.colors) or TRANSFORM_COLOURS, TRANSFORM_COLOURS)
    colours = {t.color_index(r.get("transformcolor", "")) for r in t.magic_prefixes + t.magic_suffixes}
    colours |= {_num(g.get("transform", ""), -1) for g in t.gems.values()}
    colours = {c for c in colours if 0 <= c < ncol}
    dyes = {c for c in dye_colours(t) if 0 <= c < ncol}

    def plain(d) -> set[str]:
        row = t.type_row.get(d.type.strip(), {})
        out = {d.invfile}
        out |= {row.get(f"InvGfx{i}", "").strip() for i in range(1, _num(row.get("VarInvGfx", "")) + 1)}
        return {g for g in out if g}

    names: set[str] = set()
    for d in t.items.values():
        own = plain(d)
        names |= own | {g for g in (d.uniqueinvfile, d.setinvfile) if g}
        if 1 <= d.invtrans <= 8:
            names |= {f"{g}__{d.invtrans}_{c}" for g in own for c in colours | dyes}
    for rows, key, fallback in ((t.uniques, "code", "uniqueinvfile"), (t.sets, "item", "setinvfile")):
        for r in rows:
            d = t.item(r.get(key, "")) if r.get(key, "").strip() else None
            if d is None:
                continue
            g = r.get("invfile", "").strip() or getattr(d, fallback)
            own = {g} if g else plain(d)
            names |= own
            c = t.color_index(r.get("invtransform", ""))
            if 1 <= d.invtrans <= 8:
                names |= {f"{g}__{d.invtrans}_{k}" for g in own for k in dyes | ({c} if 0 <= c < ncol else set())}
    return {n.lower() for n in names if NAME_RE.fullmatch(n) or TINT_RE.fullmatch(n.lower())}


def prerender_names(t) -> list[str]:
    """Every picture `prerender` draws for these tables, in its order: `picture_names`, the page's lobby frame
    (D593.1) and gauntlet cursor (D712.2), the party portraits (D830.1), the quest log (D832.1) and the character
    screen (D853.2). deploy/bisburg/follow.py compares it with the pictures bisburg.com has (D891.3), so a card
    that adds a name here is what makes the next promote draw and ship the pictures again."""
    names = sorted(picture_names(t)) + list(LOBBY_NAMES) + [CURSOR_NAME]
    names += list(PORTRAIT_NAMES)
    names += list(QUEST_NAMES) + [QUEST_TABS_NAME]
    names += list(CHAR_NAMES)
    return names


def prerender(game_dir: str | os.PathLike, tables_dir: str | os.PathLike) -> dict:
    """Draw every picture of picture_names, the page's lobby frame (LOBBY_NAMES), its gauntlet cursor and the party
    portraits (PORTRAIT_NAMES) into <tables_dir>/images/<name>.png, read from the install's MPQs (read only). The tables folder must be
    this install's (its name is the MPQ fingerprint), so the pictures and the tables always come from the same MPQs. The folder is
    built beside the old one and swapped in by rename; only PNGs and images.json go in it."""
    import json
    import shutil
    import tempfile

    from .tables import load_tables

    tables_dir = Path(tables_dir)
    fp = tables_fingerprint(install_mpqs(Path(game_dir)))
    if tables_dir.name != fp:
        raise ValueError(f"{tables_dir} is not this install's tables folder (its fingerprint is {fp})")
    names = prerender_names(load_tables(tables_dir))
    out, work = tables_dir / PRERENDER_DIR, tables_dir / f".{PRERENDER_DIR}.{os.getpid()}.tmp"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir()
    missing: list[str] = []
    size = 0
    with tempfile.TemporaryDirectory() as cache:
        store = ImageStore(game_dir, cache)
        try:
            for n in names:
                try:
                    png = store.png(n)
                except (DC6Error, MpqError):
                    png = None
                if png is None:
                    missing.append(n)
                    continue
                (work / f"{n}.png").write_bytes(png)
                size += len(png)
        finally:
            store.close()
    index = {"fingerprint": fp, "count": len(names) - len(missing), "bytes": size, "missing": missing}
    (work / PRERENDER_INDEX).write_text(json.dumps(index, indent=1))
    old = tables_dir / f".{PRERENDER_DIR}.old"
    shutil.rmtree(old, ignore_errors=True)
    if out.exists():
        os.replace(out, old)
    os.replace(work, out)
    shutil.rmtree(old, ignore_errors=True)
    return {"folder": str(out), **{k: v for k, v in index.items() if k != "missing"}, "missing": len(missing)}


def main(argv: list[str] | None = None) -> int:
    """python3 -m pd2save.images prerender [<tables folder>]: on the machine with the install (the save host), before
    deploy/bisburg/promote.sh ships that tables folder (by deploy/bisburg/follow.py after each LAN deploy, D891.3,
    or by a person). `names <tables folder>` prints the names prerender draws for it. Without a folder,
    the config's game_dir and its current tables folder (extracted if needed)."""
    import json
    import sys

    from .ops import load_config
    from .tables import extract_tables

    argv = sys.argv[1:] if argv is None else argv
    if len(argv) == 2 and argv[0] == "names":
        # The names prerender would draw for that tables folder, as JSON (D891.3); reads the tables only.
        from .tables import load_tables
        print(json.dumps(prerender_names(load_tables(Path(argv[1])))))
        return 0
    if not argv or argv[0] != "prerender" or len(argv) > 2:
        print("usage: python3 -m pd2save.images prerender [<tables folder>] | names <tables folder>", file=sys.stderr)
        return 2
    cfg = load_config()
    if not cfg.get("game_dir"):
        print("no game_dir in the pd2save config", file=sys.stderr)
        return 1
    tables = Path(argv[1]) if len(argv) == 2 else extract_tables(Path(cfg["game_dir"]), Path(cfg["data_dir"]) / "tables")
    print(json.dumps(prerender(cfg["game_dir"], tables)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
