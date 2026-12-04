"""A kept copy of the install's game-code DLLs, one folder per build (Forge card #422, D422.1).

Cards that settle a rule from the game code read ProjectDiablo.dll with the stock D2Game.dll and
D2Common.dll. The launcher replaces them on a patch, so the save tool keeps each build's files beside
that build's tables: `<data>/gamecode/<MPQ fingerprint>/` with a `SHA256SUMS` and a `version.json`, and
`current`, a link to the install's build. `deploy/savehost/gamecode.sh` pulls these folders to the dev server, where
the cards read them (docs/game-code.md). The install is only read; nothing here runs or parses a DLL.

    python3 -m pd2save.gamecode      # keep the install's build, print the kept folders (current first)
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sys
import time
from pathlib import Path

DIR = "gamecode"
# what the DLL-reading cards have read (D274.1, D319.1, D359.4, D376.1): PD2's own code and the two stock
# 1.13c DLLs it patches and calls into; D2Client.dll for the client side the save's 'hc' block is set from
# (D564.1); D2Launch.dll for the character-select list's .d2s read (D586.1); Fog.dll for the exports
# #10207, #10208 and #10210 PD2 calls (D620.1); D2CMP.dll for the tile lookup #10088 that picks a map's
# fill tile (D710.1); D2Net.dll for the message queue #10035 that D2Game's export 10040 reads (D746.1);
# BH.dll for PD2's loot filter and the item box's _BHOnProperties hooks that D2Client's 102B2060 calls (D796.1);
# D2Win.dll, D2Gfx.dll and D2Lang.dll for the client's text drawing, colour codes, video mode and string lookup
# that the screen entries rest on (D1037.1); Storm.dll for the panels' message dispatch and D2Glide.dll,
# D2Direct3D.dll and D2DDraw.dll, the renderers D2Gfx hands text colours and the perspective view to (D1037.10);
# D2Sound.dll for the volume of a sound's group that PD2's sound player takes from its ordinal 10011 (D1074.1);
# D2Multi.dll for the options it reads and stores through PD2's settings in place of the registry (D1079.1).
# A card that needs another one adds it here.
FILES = ("ProjectDiablo.dll", "D2Game.dll", "D2Common.dll", "D2Client.dll", "D2Launch.dll", "Fog.dll", "D2CMP.dll",
         "D2Net.dll", "BH.dll", "D2Win.dll", "D2Gfx.dll", "D2Lang.dll", "Storm.dll", "D2Glide.dll", "D2Direct3D.dll",
         "D2DDraw.dll", "D2Sound.dll", "D2Multi.dll")
SUMS = "SHA256SUMS"
CURRENT = "current"
NAME_RE = re.compile(r"[0-9a-f]{16}(-[0-9a-f]{8})?")


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sums_text(hashes: dict) -> str:
    """The `sha256sum -c` file of a folder (two spaces, sorted by name)."""
    return "".join(f"{hashes[n]}  {n}\n" for n in sorted(hashes))


def kept(root: Path) -> list[str]:
    """The build folders under root, oldest copy first."""
    root = Path(root)
    if not root.is_dir():
        return []
    dirs = [d for d in root.iterdir() if d.is_dir() and not d.is_symlink()
            and NAME_RE.fullmatch(d.name) and (d / SUMS).is_file()]
    return [d.name for d in sorted(dirs, key=lambda d: ((d / SUMS).stat().st_mtime, d.name))]


def current(root: Path) -> str | None:
    link = Path(root) / CURRENT
    name = os.readlink(link) if link.is_symlink() else ""
    return name if NAME_RE.fullmatch(name) and (link / SUMS).is_file() else None


def install_file(folder: Path, name: str) -> Path:
    """The install's file `name`, found whatever its case: a Wine install keeps Windows' spelling, which is
    not always the one PD2's DLL list uses (`D2gfx.dll` for D2Gfx, D1037.1). It is kept under `name`."""
    p = folder / name
    if p.is_file():
        return p
    try:
        hits = sorted(q for q in folder.iterdir() if q.name.lower() == name.lower() and q.is_file())
    except OSError:
        return p
    return hits[0] if hits else p


def snapshot(game_dir: Path, root: Path, fingerprint: str | None = None, clock=time.time) -> dict:
    """Keep the install's DLLs under root/<fingerprint>, unless that build is kept already; point
    `current` at it. A build whose MPQs are the same but whose DLLs differ (a DLL-only patch: the
    fingerprint is of the MPQs) gets `<fingerprint>-<8 hex of its SHA256SUMS>`. Returns the folder's name,
    whether it is new, and its hashes."""
    from .tables import install_mpqs, tables_fingerprint

    game_dir, root = Path(game_dir), Path(root)
    fp = fingerprint or tables_fingerprint(install_mpqs(game_dir))
    if not NAME_RE.fullmatch(fp):
        raise ValueError(f"not a build fingerprint: {fp!r}")
    src = {n: install_file(game_dir / "ProjectD2", n) for n in FILES}
    missing = [n for n, p in src.items() if not p.is_file()]
    if missing:
        raise FileNotFoundError(f"not in the install: {', '.join(missing)}")
    hashes = {n: sha256_file(p) for n, p in src.items()}
    text = sums_text(hashes)

    def same(d: Path) -> bool:
        try:
            return (d / SUMS).read_text() == text
        except OSError:
            return False

    name = fp
    if (root / name).exists() and not same(root / name):
        name = f"{fp}-{hashlib.sha256(text.encode()).hexdigest()[:8]}"
    target, new = root / name, False
    if not same(target):
        root.mkdir(parents=True, exist_ok=True)
        tmp = root / f".{name}.{os.getpid()}.tmp"
        shutil.rmtree(tmp, ignore_errors=True)
        tmp.mkdir()
        files = {}
        for n, p in src.items():
            shutil.copy2(p, tmp / n)
            st = p.stat()
            files[n] = {"sha256": hashes[n], "size": st.st_size, "mtime": int(st.st_mtime)}
        if {n: sha256_file(tmp / n) for n in FILES} != hashes:    # the launcher was writing them
            shutil.rmtree(tmp, ignore_errors=True)
            raise OSError("the install's DLLs changed while they were copied; try again")
        (tmp / "version.json").write_text(json.dumps(
            {"fingerprint": fp, "name": name, "files": files, "copied": clock()}, indent=1, sort_keys=True))
        (tmp / SUMS).write_text(text)
        for f in tmp.iterdir():
            f.chmod(0o444)
        if target.exists():          # a half-made folder of an earlier try
            shutil.rmtree(target)
        os.replace(tmp, target)
        target.chmod(0o555)
        new = True
    if current(root) != name:
        link = root / f".{CURRENT}.{os.getpid()}.tmp"
        if link.is_symlink() or link.exists():
            link.unlink()
        os.symlink(name, link)
        os.replace(link, root / CURRENT)
    return {"name": name, "fingerprint": fp, "new": new, "sha256": hashes}


def main(argv: list[str]) -> int:
    from .ops import load_config

    cfg = load_config()
    root = Path(cfg["data_dir"]) / DIR
    try:
        now = snapshot(Path(cfg["game_dir"]), root)["name"]
    except (OSError, ValueError) as e:
        print(f"gamecode: {e}", file=sys.stderr)
        return 1
    for name in [now] + [n for n in reversed(kept(root)) if n != now]:
        print(name)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
