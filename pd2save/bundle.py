"""Character bundles for other players (Forge #188): PlugY stash files, the export zip, its readme,
and unpacking what another player sends.

Stdlib only. Nothing here writes a save file: the zip and the readme are built in memory, and
uploads are only decoded and checked here; `SaveManager` does the rest (ops.py).

PlugY's file layout is from PlugY's own source (ChaosMarc/PlugY, master, 2026-11-21:
ExtendedSaveFile.cpp, SharedSaveFile.cpp, InfinityStash.cpp loadStash/saveStash):
  <name>.d2x (personal pages):  "CSTM" "01" u32 pages, then the pages
  _LOD_<name>.sss / _LOD_HC_<name>.sss (shared pages):
                               "SSS\\0" "01" u32 pages, or "SSS\\0" "02" u32 gold u32 pages
  a page:                      "ST" [u32 flags] name\\0 "JM" u16 count, items
The flags are always written; on read PlugY takes them only when the name is not followed by "JM",
and so does this reader. The items are the game's own item records (D2LoadInventory, save version
0x60), the same as in a .d2s, so the .d2s item parser reads them.
"""

from __future__ import annotations

import base64
import binascii
import io
import struct
import zipfile
import zlib
from dataclasses import dataclass, field
from pathlib import PurePosixPath

from . import pdblock
from .items import Item, ItemParseError, parse_item_list
from .tables import Tables

PLUGY_PERSONAL_MAGIC = b"CSTM"
PLUGY_SHARED_MAGIC = b"SSS\0"
PAGE_TAG = b"ST"
LIST_TAG = b"JM"
MAX_PLUGY_PAGES = (
    10000  # PlugY's own page limit is far below this; a bigger count is a broken file
)

# What another player may send (Discord attachments, or the members of one zip).
UPLOAD_KINDS = {
    ".d2s": "character",
    ".d2x": "plugy_personal",
    ".sss": "plugy_shared",
    ".stash": "pd2_shared",
    ".zip": "zip",
}
# PD2's own file next to pd2_shared.stash / pd2_hc_shared.stash (Season 14 writes it, 20 bytes, on the first
# single-player save; docs/public-site-delivery.md). Its layout is not known, so it is never read or written:
# an upload that carries it (say, a zip of a whole Save folder) gets it skipped and named in "ignored" (D316.1).
COMPENDIUM_FILE = "pd2_shared.compendium"
COMPENDIUM_FILES = (COMPENDIUM_FILE, "pd2_hc_shared.compendium")
PD2_STASH_FILES = ("pd2_shared.stash", "pd2_hc_shared.stash")
MAX_UPLOAD_FILES = 6
MAX_ZIP_MEMBERS = 8
MAX_FILE_BYTES = 256 * 1024  # one save file; a full PD2 character is far smaller
MAX_NAME_LEN = 64

# Fixed time for every zip member, so the same files always give the same zip (and the same SHA-256).
ZIP_TIME = (2026, 1, 1, 0, 0, 0)


class BundleError(ValueError):
    """An upload or a PlugY file that cannot be used; the message says why, for the person who sent it."""


@dataclass
class PlugyPage:
    name: str
    flags: int | None
    items: list[Item]


@dataclass
class PlugyStash:
    kind: str  # "personal" (.d2x) or "shared" (.sss)
    version: str  # "01" or "02"
    gold: int = 0  # shared stash gold (version "02" only)
    pages: list[PlugyPage] = field(default_factory=list)

    def items(self) -> list[tuple[str, Item]]:
        """(where, item) for every item on every page, in file order."""
        out = []
        for n, p in enumerate(self.pages, 1):
            label = f"PlugY {self.kind} page {n}" + (f" ({p.name})" if p.name else "")
            out += [(label, it) for it in p.items]
        return out


def parse_plugy(data: bytes, t: Tables) -> PlugyStash:
    """A PlugY .d2x or .sss file. Every page must parse and the file must end where the last page
    ends; anything else is refused (nothing is guessed)."""
    if not isinstance(data, (bytes, bytearray)) or len(data) < 10:
        raise BundleError("PlugY file too short")
    magic, ver = bytes(data[:4]), bytes(data[4:6])
    off = 6
    gold = 0
    if magic == PLUGY_PERSONAL_MAGIC:
        kind = "personal"
        if ver != b"01":
            raise BundleError(
                f"PlugY personal stash version {ver!r} is not known (PlugY writes '01')"
            )
    elif magic == PLUGY_SHARED_MAGIC:
        kind = "shared"
        if ver == b"02":
            gold = struct.unpack_from("<I", data, off)[0]
            off += 4
        elif ver != b"01":
            raise BundleError(
                f"PlugY shared stash version {ver!r} is not known (PlugY writes '01' or '02')"
            )
    else:
        raise BundleError("not a PlugY stash file (no 'CSTM' or 'SSS' header)")
    if len(data) < off + 4:
        raise BundleError("PlugY file ends before its page count")
    n = struct.unpack_from("<I", data, off)[0]
    off += 4
    if n > MAX_PLUGY_PAGES:
        raise BundleError(f"PlugY file claims {n} pages")
    pages = []
    for i in range(n):
        if bytes(data[off : off + 2]) != PAGE_TAG:
            raise BundleError(f"PlugY page {i + 1}: no 'ST' tag at byte {off}")
        off += 2
        flags = None
        end = data.find(b"\0", off)
        if end < 0:
            raise BundleError(f"PlugY page {i + 1}: name not terminated")
        if (
            bytes(data[end + 1 : end + 3]) != LIST_TAG
        ):  # PlugY's own test: flags only when "JM" does not follow
            if len(data) < off + 4:
                raise BundleError(f"PlugY page {i + 1}: ends inside its flags")
            flags = struct.unpack_from("<I", data, off)[0]
            off += 4
            end = data.find(b"\0", off)
            if end < 0:
                raise BundleError(f"PlugY page {i + 1}: name not terminated")
        name = bytes(data[off:end]).decode("latin-1")
        off = end + 1
        try:
            lst, off = parse_item_list(bytes(data), off, t)
        except (ItemParseError, EOFError, IndexError, ValueError) as e:
            raise BundleError(
                f"PlugY page {i + 1}: items do not parse with the installed PD2 tables: {e}"
            ) from e
        pages.append(PlugyPage(name=name, flags=flags, items=lst.items))
    if off != len(data):
        raise BundleError(f"PlugY file has {len(data) - off} bytes after its last page")
    return PlugyStash(kind=kind, version=ver.decode("ascii"), gold=gold, pages=pages)


def plugy_files(stem: str, hardcore: bool) -> tuple[str, list[str]]:
    """PlugY's file names for a character (SavePlayerData.cpp): the personal file, and the shared
    files it may use (the separate hardcore one only when PlugY is set up that way, so both)."""
    shared = (
        ["_LOD_HC_SharedStashSave.sss", "_LOD_SharedStashSave.sss"]
        if hardcore
        else ["_LOD_SharedStashSave.sss"]
    )
    return f"{stem}.d2x", shared


# ------------------------------------------------------------------ the PD2 block at the end of a .d2s
# The library keeps this block as raw bytes (DECISIONS 6). For another player's file it must also be a block
# PD2's reader takes (pdblock.parse: the layout read from the game code, D515.1) and of a version a
# game-written save here has (0x0A81 before Season 14, 0x0A82 in it; six fixture saves, D515.9). Planner
# exports (hiimpd2) have no block.
PD_TAIL_VERSIONS = (0x0A81, 0x0A82)


def pd_tail_problem(tail: bytes) -> str | None:
    if not tail:
        return None
    try:
        b = pdblock.parse(tail)
    except pdblock.PdBlockError as e:
        return f"the PD2 block at the end of the file is not one the game reads ({e})"
    if b.version not in PD_TAIL_VERSIONS:
        return f"the PD2 block at the end of the file is version {b.version:#06x}; known: 0x0a81, 0x0a82"
    return None


# ------------------------------------------------------------------ zip
def make_zip(files: list[tuple[str, bytes]]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as z:
        for name, data in files:
            info = zipfile.ZipInfo(name, date_time=ZIP_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            z.writestr(info, data)
    return buf.getvalue()


def _safe_name(name: str) -> str:
    """A plain file name: no folders, no odd characters (it is only used to pick the file's kind)."""
    if not isinstance(name, str) or not name or len(name) > MAX_NAME_LEN:
        raise BundleError("file name missing or too long")
    if "/" in name or "\\" in name or name in (".", "..") or "\0" in name:
        raise BundleError(f"bad file name {name[:40]!r}: a plain file name only")
    return name


def kind_of(name: str) -> str:
    base = _safe_name(name)
    if base.lower() in COMPENDIUM_FILES:
        return "pd2_compendium"
    dot = base.rfind(".")
    kind = UPLOAD_KINDS.get(base[dot:].lower()) if dot > 0 else None
    if kind is None:
        raise BundleError(
            f"{base}: not a save file this bot takes "
            "(.d2s, .d2x, .sss, pd2_shared.stash, pd2_hc_shared.stash or .zip)"
        )
    return kind


def _unzip(name: str, data: bytes) -> list[tuple[str, bytes]]:
    """The save files in one zip. Sizes are checked before anything is read, and each read is
    bounded, so a zip that claims small sizes and inflates to more is refused too."""
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, ValueError) as e:
        raise BundleError(f"{name}: not a readable zip file") from e
    out = []
    with z:
        members = [i for i in z.infolist() if not i.is_dir()]
        if len(members) > MAX_ZIP_MEMBERS:
            raise BundleError(
                f"{name}: {len(members)} files inside; at most {MAX_ZIP_MEMBERS}"
            )
        for info in members:
            base = PurePosixPath(info.filename.replace("\\", "/")).name
            if base.lower() == "readme.txt":
                continue
            if info.flag_bits & 0x1:
                raise BundleError(f"{name}: {base} is encrypted")
            if info.file_size > MAX_FILE_BYTES:
                raise BundleError(
                    f"{name}: {base} is larger than {MAX_FILE_BYTES} bytes"
                )
            kind = kind_of(base)
            if kind == "zip":
                raise BundleError(f"{name}: a zip inside a zip is not taken")
            try:
                with z.open(info) as f:
                    body = f.read(MAX_FILE_BYTES + 1)
            except (
                zipfile.BadZipFile,
                OSError,
                RuntimeError,
                ValueError,
                zlib.error,
            ) as e:  # D313.8
                raise BundleError(f"{name}: {base} does not unpack: {e}") from e
            if len(body) > MAX_FILE_BYTES:
                raise BundleError(
                    f"{name}: {base} is larger than {MAX_FILE_BYTES} bytes"
                )
            out.append((base, body))
    return out


def unpack_upload(files) -> dict:
    """{file name: base64} as sent -> {"character": (name, bytes), "pd2_shared": [...],
    "plugy_personal": [...], "plugy_shared": [...], "ignored": [names]}. Exactly one .d2s; at most one
    file of each other kind. pd2_shared.compendium / pd2_hc_shared.compendium is skipped unread and named in
    "ignored" (D316.1). Only decoding and sorting happen here; the contents are checked by the caller."""
    if not isinstance(files, dict) or not files:
        raise BundleError("no files sent")
    if len(files) > MAX_UPLOAD_FILES:
        raise BundleError(f"{len(files)} files sent; at most {MAX_UPLOAD_FILES}")
    plain: list[tuple[str, bytes]] = []
    for name, b64 in files.items():
        base = _safe_name(name)
        if not isinstance(b64, str):
            raise BundleError(f"{base}: contents must be base64 text")
        try:
            data = base64.b64decode(b64, validate=True)
        except (binascii.Error, ValueError) as e:
            raise BundleError(f"{base}: not valid base64") from e
        if len(data) > MAX_FILE_BYTES:
            raise BundleError(f"{base} is larger than {MAX_FILE_BYTES} bytes")
        if kind_of(base) == "zip":
            plain += _unzip(base, data)
        else:
            plain.append((base, data))
    out: dict = {
        "character": None,
        "pd2_shared": None,
        "plugy_personal": None,
        "plugy_shared": None,
        "ignored": [],
    }
    for base, data in plain:
        kind = kind_of(base)
        if kind == "pd2_compendium":
            out["ignored"].append(base)
            continue
        if kind == "pd2_shared" and base.lower() not in PD2_STASH_FILES:
            raise BundleError(
                f"{base}: the PD2 shared stash file is called pd2_shared.stash or pd2_hc_shared.stash"
            )
        if out[kind] is not None:
            what = "character (.d2s)" if kind == "character" else base
            raise BundleError(
                f"more than one {what} sent; send one character at a time"
            )
        out[kind] = (base, data)
    if out["character"] is None:
        raise BundleError("no character (.d2s) file sent")
    return out


# ------------------------------------------------------------------ readme
def readme(
    *,
    name: str,
    char: dict,
    files: list[str],
    game_data: str,
    item_formats: dict,
    exported: str,
    carried: list[dict],
    left: list[dict],
    kept_plugy: list[str],
) -> str:
    """The README.txt that goes into the zip: where each file goes and what it is for."""
    fmts = ", ".join(f"{v} x{n}" for v, n in sorted(item_formats.items())) or "no items"
    lines = [
        f"{name} - Project Diablo 2 single-player character",
        f"Level {char.get('level')} {char.get('class')}"
        + (", hardcore" if char.get("hardcore") else ", softcore")
        + (", expansion" if char.get("expansion") else "")
        + f". Exported {exported} by pd2bot.",
        "",
        "FILES",
        f"  {name}.d2s  the character: worn items, inventory, belt, cube, personal stash, mercenary.",
    ]
    if f"{name}.d2x" in files:
        lines.append(
            f"  {name}.d2x  PlugY extra stash pages of this character (only for PD2 with PlugY)."
        )
    if "pd2_shared.stash" in files:
        lines.append(
            "  pd2_shared.stash  the sender's PD2 shared stash (all of its tabs, gold and currency)."
        )
    if "pd2_hc_shared.stash" in files:
        lines.append(
            "  pd2_hc_shared.stash  the sender's PD2 hardcore shared stash (all of its tabs, gold and currency)."
        )
    for f in files:
        if f.endswith(".sss"):
            lines.append(
                f"  {f}  the sender's PlugY shared stash (only for PD2 with PlugY)."
            )
    lines += [
        "",
        "WHERE THEY GO",
        "  1. Close the game.",
        "  2. Put the files in the Save folder of your Project Diablo 2 install: the Diablo II folder you",
        "     play PD2 from, then Save (where your other single-player .d2s files are). Not Save\\ProjectD2.",
        f"  3. Start PD2, choose Single Player and pick {name}.",
        f"  If you already have a character called {name}, rename the file first (Name.d2s, letters only,",
        "  one - or _ allowed): the game takes the name from the file; or let pd2bot import it, which renames it.",
    ]
    if any(f in files for f in PD2_STASH_FILES) or any(
        f.endswith(".sss") for f in files
    ):
        lines += [
            "  A shared stash file REPLACES your own shared stash. Copy yours somewhere safe first, or leave",
            "  this one out: the character plays fine without it.",
        ]
    if f"{name}.d2x" in files or kept_plugy:
        lines += [
            "  Without PlugY the .d2x and .sss files do nothing; the character still loads, without",
            "  those pages.",
        ]
    lines += [
        "",
        "WHICH GAME",
        "  Project Diablo 2, single player, on Windows (or Wine). Made with the sender's PD2 install",
        f"  (game data {game_data}). Item formats in the file: {fmts}.",
        "  Seasons: PD2 keeps the item layouts of Seasons 12 and 13 in its tables (ItemStatCost.txt",
        "  'Save Bits S12' / 'S13'), so a character from Season 12 or later should load in this season",
        "  or a later one. Older characters may not (items PD2 changed since, such as maps); a character",
        "  from a newer PD2 build than yours will not: update PD2 first.",
        "  Not for: online PD2 (online characters live on PD2's servers), Diablo II: Resurrected",
        "  (different save format), or plain Diablo II 1.13c/1.14d (PD2's items and skills are not in it).",
    ]
    if carried:
        lines += ["", f"SHARED STASH ITEMS MOVED INTO THIS CHARACTER ({len(carried)})"]
        lines += [f"  {c['name']}: {c['from']} -> {c['to']}" for c in carried]
    if left:
        lines += ["", f"LEFT BEHIND ({len(left)}): not in this file"]
        lines += [f"  {x['name']} ({x['from']}): {x['reason']}" for x in left]
    return "\r\n".join(lines) + "\r\n"
