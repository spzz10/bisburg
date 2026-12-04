"""Versioned table sets and the one the tool uses (Forge card #293, D293.1).

`extract_tables` writes each PD2 build's tables into `<data>/tables/<MPQ fingerprint>/`. Before this
card the save tool used whatever the install's fingerprint was, so a patch switched the bot and the
web page to new, unchecked tables on the next request. Now `<data>/tables/active.json` names the set
in use, and only these change it:

* the first load with no `active.json` pins the install's current set (what was in use already);
* a patch check run (pd2save/patchcheck.py) whose checks all pass pins the new set;
* the owner's switch (`tables_use`), only to a set that passed a check run or was in use before.

Sets are never deleted here (deleting old tables is the owner's call). Stdlib only.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

from .tables import REQUIRED, extract_tables

STATE_FILE = "active.json"
HISTORY_KEPT = 50


class TableSetError(ValueError):
    pass


def _valid_name(fp: str) -> bool:
    return isinstance(fp, str) and 1 <= len(fp) <= 64 and all(c.isalnum() for c in fp)


class TableSets:
    def __init__(self, root: str | os.PathLike, clock=time.time):
        self.root = Path(root)
        self.clock = clock

    # ------------------------------------------------------------ state file
    def state(self) -> dict:
        try:
            data = json.loads((self.root / STATE_FILE).read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _write(self, data: dict) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        tmp = self.root / f".{STATE_FILE}.{os.getpid()}.tmp"
        tmp.write_text(json.dumps(data, indent=1, sort_keys=True), encoding="utf-8")
        os.replace(tmp, self.root / STATE_FILE)

    def active(self) -> str | None:
        fp = self.state().get("active")
        return fp if _valid_name(fp) else None

    def path(self, fp: str) -> Path:
        if not _valid_name(fp):
            raise TableSetError(f"not a table set name: {str(fp)[:70]!r}")
        return self.root / fp

    def complete(self, fp: str) -> bool:
        p = self.path(fp)
        return all((p / f).is_file() for f in REQUIRED) and (p / "manifest.json").is_file()

    # ------------------------------------------------------------ changes
    def _set_active(self, fp: str, why: str) -> dict:
        data = self.state()
        old = data.get("active")
        hist = list(data.get("history") or [])
        hist.append({"fingerprint": fp, "previous": old, "time": self.clock(), "why": str(why)[:300]})
        data.update(active=fp, history=hist[-HISTORY_KEPT:])
        self._write(data)
        return data

    def pin(self, fp: str, why: str) -> dict:
        """Make `fp` the set in use (the first load, or a check run that passed)."""
        if not self.complete(fp):
            raise TableSetError(f"table set {fp} is not complete")
        return self._set_active(fp, why)

    def record_check(self, fp: str, run: str, passed: bool) -> None:
        data = self.state()
        checks = dict(data.get("checks") or {})
        checks[fp] = {"run": run, "passed": bool(passed), "time": self.clock()}
        data["checks"] = checks
        self._write(data)

    def was_active(self, fp: str) -> bool:
        data = self.state()
        return data.get("active") == fp or any(h.get("fingerprint") == fp for h in data.get("history") or [])

    def passed(self, fp: str) -> bool:
        return bool(((self.state().get("checks") or {}).get(fp) or {}).get("passed"))

    def use(self, fp: str, why: str = "owner switched") -> dict:
        """The owner's switch: back to a set used before, or to one whose check run passed. Never to a
        set that failed its checks and was never in use (the failing check keeps the previous set)."""
        if not self.complete(fp):
            raise TableSetError(f"no complete table set {fp}")
        if not (self.was_active(fp) or self.passed(fp)):
            raise TableSetError(f"table set {fp} has not passed a patch check and was never in use")
        return self._set_active(fp, why)

    # ------------------------------------------------------------ reads
    def list(self) -> list[dict]:
        data = self.state()
        checks = data.get("checks") or {}
        used = {h.get("fingerprint"): h.get("time") for h in data.get("history") or []}
        out = []
        if not self.root.is_dir():
            return out
        for p in sorted(self.root.iterdir()):
            if not p.is_dir() or not _valid_name(p.name):
                continue
            fp = p.name
            info = {}
            try:
                info = json.loads((p / "version.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                pass
            out.append({
                "fingerprint": fp, "active": fp == data.get("active"), "complete": self.complete(fp),
                "made": int((p / "manifest.json").stat().st_mtime) if (p / "manifest.json").exists() else None,
                "last_used": used.get(fp), "check": checks.get(fp),
                "can_use": self.complete(fp) and fp != data.get("active") and (self.was_active(fp) or self.passed(fp)),
                "files": info.get("files"),
            })
        out.sort(key=lambda s: (not s["active"], -(s["made"] or 0)))
        return out


def resolve(root: str | os.PathLike, game_dir: str | os.PathLike | None) -> Path:
    """The table folder the save tool loads: the pinned set; with none pinned yet, the install's
    current set, which is pinned then (it is what the tool used before D293.1).

    A pinned set that is the install's own build is filled in by `extract_tables` when the code wants
    a file it lacks (as before). A pinned set of an older build than the install is loaded as it is:
    its MPQs are gone, so a newer file list cannot be filled, and the missing table reads as empty."""
    sets = TableSets(root)
    fp = sets.active()
    if fp and sets.complete(fp):
        if game_dir:
            try:
                from .tables import install_mpqs, tables_fingerprint
                if tables_fingerprint(install_mpqs(Path(game_dir))) == fp:
                    return extract_tables(Path(game_dir), Path(root))
            except FileNotFoundError:
                pass
        return sets.path(fp)
    if not game_dir:
        raise FileNotFoundError("no table set in use and no game_dir to extract one from")
    tdir = extract_tables(Path(game_dir), Path(root))
    sets.pin(tdir.name, "first load: the install's tables (D293.1)")
    return tdir
