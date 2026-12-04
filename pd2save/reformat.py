"""Rewrite at format 104 the items pd2save wrote at format 103 in the current stat widths (D684.1).

Until D632.1 pd2save built its items at 103 with the current Save Bits columns; the game reads 103 with
the S13 columns (items.column_set), so it reads such an item wrong. items.parse_item reads them as written
(D632.4, `Item.cols` is then not `column_set(version)`). This changes their 10-bit format field (item bits
48 to 57) to ITEM_VERSION, the lowest format the game reads with the current columns, and nothing else
but the file's checksum (bytes 12 to 15), which covers those bits: every other bit stays as it is. The write goes through SaveManager._commit (backup, game check,
gamecheck).

    python3 -m pd2save.reformat                   dry run: what it would change, writes nothing
    python3 -m pd2save.reformat --apply NAME...   rewrite those files (character names, or "shared"),
                                                  after a verified copy of each into --copies
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import time
from pathlib import Path

from .bits import set_bits
from .d2s import Character, SharedStash, finalize
from . import itemedit
from .items import ITEM_VERSION, Item, column_set, parse_item
from .ops import HC_STASH_FILE, STASH_FILE, SaveManager
from .tables import Tables

VERSION_AT, VERSION_BITS = 48, 10   # the format field, after the 16-bit "JM" and the 32 flag bits
CHECKSUM_BITS = (96, 127)           # the file's checksum, bytes 12 to 15 (d2s.checksum)


class ReformatError(ValueError):
    pass


def stale(it: Item) -> bool:
    """An item read in other widths than its format's (D632.4): a 103 item in the current columns."""
    return it.cols is not None and it.cols != column_set(it.version)


def _walk(items, section: str):
    for it in items:
        yield section, it
        yield from _walk(it.children, section + " socket")


def _sections(obj) -> list[tuple[str, list[Item]]]:
    if isinstance(obj, SharedStash):
        return [("stash", obj.items.items)]
    out = [("items", obj.items.items)]
    if obj.corpses:
        out.append(("corpse", obj.corpses.items))
    if obj.merc_items:
        out.append(("merc", obj.merc_items.items))
    return out


def _parse(path: Path, data: bytes, t: Tables):
    if path.suffix == ".stash" or path.name in (STASH_FILE, HC_STASH_FILE):
        return SharedStash.parse(data, t)
    return Character.parse(data, t)


def _stats(it: Item) -> list:
    return [(s["stat"], s.get("param"), s["value"]) for s in it.stats]


def rewritten_head(it: Item, t: Tables) -> bytes:
    """The item's own bytes (no children) with only its format field set to ITEM_VERSION; checked
    against itemedit.encode, the in-place rewrite of D632.3/D632.4, which must give the same bytes."""
    if not stale(it) or column_set(ITEM_VERSION) != it.cols:
        raise ReformatError(f"{it.code}: not a format-{it.version} item in the current widths")
    head = bytearray(it.raw)
    set_bits(head, VERSION_AT, VERSION_BITS, ITEM_VERSION)
    if bytes(head) != itemedit.encode(itemedit.decode(it, t), t):
        raise ReformatError(f"{it.code}: itemedit.encode would write other bits than the format field")
    return bytes(head)


def plan_file(path: Path, data: bytes, t: Tables) -> dict:
    """What the rewrite of one save file would change, and the new bytes; writes nothing."""
    obj = _parse(path, data, t)
    found = [(sec, it) for name, items in _sections(obj) for sec, it in _walk(items, name) if stale(it)]
    new = bytearray(data)
    changes = []
    for sec, it in found:
        raw = bytes(it.raw)
        off = data.find(raw)
        if off < 0 or data.find(raw, off + 1) >= 0:
            raise ReformatError(f"{path.name}: {it.code} is not found exactly once in the file")
        head = rewritten_head(it, t)
        new[off:off + len(head)] = head
        d = it.describe(t)
        changes.append({"section": sec, "code": it.code, "name": d.get("name"), "byte": off,
                        "bits": [off * 8 + VERSION_AT, off * 8 + VERSION_AT + VERSION_BITS - 1],
                        "format": [it.version, ITEM_VERSION], "stats": _stats(it),
                        "lines": d.get("lines") or d.get("stats")})
    if changes:
        new = bytearray(finalize(new))   # the checksum over the new bytes; the size field is unchanged
    res = {"file": path.name, "changes": changes, "new": bytes(new)}
    if changes:
        res.update(_verify(path, data, bytes(new), obj, changes, t))
    return res


def _verify(path: Path, old: bytes, new: bytes, obj, changes: list, t: Tables) -> dict:
    """Every changed bit is in a rewritten item's format field or in the checksum, and the file reads
    the same apart from them."""
    if len(old) != len(new):
        raise ReformatError(f"{path.name}: the size would change")
    allowed = {b for c in changes for b in range(c["bits"][0], c["bits"][1] + 1)}
    changed = [i * 8 + k for i, (a, b) in enumerate(zip(old, new)) if a != b for k in range(8) if (a ^ b) >> k & 1]
    if not set(changed) <= allowed | set(range(CHECKSUM_BITS[0], CHECKSUM_BITS[1] + 1)):
        raise ReformatError(f"{path.name}: bits outside the format fields and the checksum would change")
    back = _parse(path, new, t)
    before = [it for name, items in _sections(obj) for _, it in _walk(items, name)]
    after = [it for name, items in _sections(back) for _, it in _walk(items, name)]
    if len(before) != len(after):
        raise ReformatError(f"{path.name}: the item count would change")
    for a, b in zip(before, after):
        if _stats(a) != _stats(b) or a.code != b.code or a.describe(t) != b.describe(t):
            raise ReformatError(f"{path.name}: {a.code} would read differently")
        if stale(b) or (stale(a) and (b.version, b.cols) != (ITEM_VERSION, column_set(ITEM_VERSION))):
            raise ReformatError(f"{path.name}: {a.code} would not read at format {ITEM_VERSION}")
    return {"changed_bits": [b for b in changed if b in allowed],
            "checksum": [old[12:16].hex(), new[12:16].hex()], "size": len(old),
            "sha256": [hashlib.sha256(old).hexdigest(), hashlib.sha256(new).hexdigest()]}


def _files(mgr: SaveManager) -> list[Path]:
    return sorted(mgr.save_dir.glob("*.d2s")) + [p for p in (mgr.save_dir / STASH_FILE,
                                                               mgr.save_dir / HC_STASH_FILE) if p.exists()]


def scan(mgr: SaveManager) -> list[dict]:
    """The plan of every save file with a stale item; files that do not parse are listed with the error."""
    out = []
    for p in _files(mgr):
        try:
            res = plan_file(p, p.read_bytes(), mgr.tables)
            if res["changes"]:
                mgr._validate(p, res["new"])   # what _commit checks (re-serialises, gamecheck); writes nothing
                res["gamecheck"] = "ok"
        except Exception as e:  # noqa: BLE001 - a scan reports, never stops
            out.append({"file": p.name, "error": f"{type(e).__name__}: {e}"})
            continue
        if res["changes"]:
            out.append(res)
    return out


def apply(mgr: SaveManager, names: list[str], copies: Path) -> list[dict]:
    """Rewrite the named files: a verified copy of each original into `copies` first, then _commit."""
    want = {n.lower() for n in names}
    plans = [r for r in scan(mgr) if "error" not in r and Path(r["file"]).stem.lower() in want]
    missing = want - {Path(r["file"]).stem.lower() for r in plans}
    if missing:
        raise ReformatError(f"nothing to rewrite in: {', '.join(sorted(missing))}")
    copies.mkdir(parents=True, exist_ok=True)
    done = []
    for r in plans:
        p = mgr.save_dir / r["file"]
        src = p.read_bytes()
        if hashlib.sha256(src).hexdigest() != r["sha256"][0]:
            raise ReformatError(f"{p.name} changed since the scan; nothing written for it")
        dst = copies / p.name
        if dst.exists() and dst.read_bytes() != src:
            raise ReformatError(f"{dst} already holds another file; not overwritten")
        shutil.copy2(p, dst)
        if dst.read_bytes() != src:
            raise ReformatError(f"copy of {p.name} did not verify; nothing written for it")
        res = mgr._commit([(p, r["new"])], "reformat_items",
                          {"file": p.name, "items": [c["code"] for c in r["changes"]], "card": 684})
        if p.read_bytes() != r["new"]:
            raise ReformatError(f"{p.name} reads back differently")
        done.append({"file": p.name, "backup": res["backup"], "copy": str(dst),
                     "sha256": hashlib.sha256(r["new"]).hexdigest()})
    return done


def _report(r: dict) -> dict:
    return {k: v for k, v in r.items() if k != "new"}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python3 -m pd2save.reformat", description=__doc__.split("\n\n")[0])
    ap.add_argument("--apply", nargs="+", metavar="NAME")
    ap.add_argument("--copies", type=Path,
                    default=Path.home() / f".local/share/pd2save/reformat-originals-{time.strftime('%Y%m%d')}")
    a = ap.parse_args(argv)
    mgr = SaveManager.from_config()
    if a.apply:
        out = apply(mgr, a.apply, a.copies)
    else:
        out = [_report(r) for r in scan(mgr)]
    json.dump(out, sys.stdout, indent=1, default=str)
    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
