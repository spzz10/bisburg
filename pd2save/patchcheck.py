"""Update for a new PD2 patch (Forge card #293, D293.1-D293.8): check, re-extract, compare, test, card.

Started only by the owner's button on the owner page (op `patch_update`); nothing here runs on a timer.

* **Version.** The install's version is its MPQ fingerprint (`tables_fingerprint(install_mpqs)`) plus
  the md5 of the files that carry game data or rules (`WATCHED`). The public version is the PD2
  launcher's own live manifest (`https://pd2-client-files.projectdiablo2.com/metadata.json`, an md5 per
  file, the list the launcher compares the install with), fetched by the web service and passed in.
* **Run.** A detached process (`python3 -m pd2save.patchcheck run <dir>`) extracts the install's tables
  into their own versioned folder (`<data>/tables/<fingerprint>`, tablesets.py), compares them with the
  set in use, runs the pd2save suite on them, the game check on every save (read only), a forge round
  trip of every unique, set item and runeword, and the armory import of every recorded fixture. Only
  when every check passes is the new set pinned; otherwise the bot and the web page stay on the old one.
* **Cards.** Whatever needs a person (failing checks, new runeword save ids, new or re-laid-out stats,
  changed formulas, moved save ids, a new ProjectDiablo.dll, and the public site's tables) becomes a
  card in the report. The web service files them in Trilium as #forge notes (webui/patchcards.py).

Never writes a save file: the saves are read; the import sweep and the forge build in memory or in a
temporary folder. Stdlib only.
"""

from __future__ import annotations

import contextlib
try:
    import fcntl
except ImportError:   # Windows (D-owner-2026-12-04-localedit.9): the patch check never runs there
    fcntl = None
import gzip
import hashlib
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
import uuid
from pathlib import Path

from . import gamecode
from .tables import CLASSES, Tables, extract_tables, install_mpqs, load_tables, read_txt, tables_fingerprint
from .tablesets import TableSets

PATCH_DIR = "patch"
WATCHED = ("pd2data.mpq", "patch_d2.mpq", "pd2assets.mpq", "ProjectDiablo.dll")
TABLE_MPQS = ("pd2data.mpq", "patch_d2.mpq", "pd2assets.mpq")
SUITE_TIMEOUT = 30 * 60
LIST_CAP = 150          # rows shown per added / removed / changed list (the counts are always whole)
FIELD_CAP = 12          # changed columns shown per row
TRACE_LINES = 25
MANIFEST_MAX = 1000     # entries of the launcher manifest taken
NAME_RE = re.compile(r"[A-Za-z0-9 ._()/+-]{1,120}")
MD5_RE = re.compile(r"[0-9a-f]{32}")
RUN_RE = re.compile(r"[0-9]{8}-[0-9]{6}-[0-9a-f]{6}")


# ------------------------------------------------------------------ versions
def md5_file(p: Path) -> str:
    h = hashlib.md5()  # noqa: S324 (the launcher's own checksum; not used for security)
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


class Md5Cache:
    """md5 of a file by name, size and mtime, so a status check hashes the 140 MB pd2assets.mpq once."""

    def __init__(self, path: Path):
        self.path = path
        try:
            self.data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.data = {}

    def md5(self, p: Path) -> str:
        st = p.stat()
        key = f"{p.name}:{st.st_size}:{int(st.st_mtime)}"
        if key not in self.data:
            self.data = {k: v for k, v in self.data.items() if not k.startswith(p.name + ":")}
            self.data[key] = md5_file(p)
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(f".{os.getpid()}.tmp")
            tmp.write_text(json.dumps(self.data, indent=1, sort_keys=True), encoding="utf-8")
            os.replace(tmp, self.path)
        return self.data[key]


def install_files(game_dir: Path, cache: Md5Cache) -> dict:
    """The watched files of the install: md5, size and mtime each."""
    pd2 = Path(game_dir) / "ProjectD2"
    out = {}
    for name in WATCHED:
        p = pd2 / name
        if p.is_file():
            st = p.stat()
            out[name] = {"md5": cache.md5(p), "size": st.st_size, "mtime": int(st.st_mtime)}
    return out


def parse_manifest(checksum) -> dict:
    """The launcher manifest's `checksum` list ("<md5>  <name>" lines) as {name: md5}; bad lines dropped."""
    out = {}
    if not isinstance(checksum, list):
        return out
    for line in checksum[:MANIFEST_MAX]:
        if not isinstance(line, str) or len(line) > 200:
            continue
        parts = line.strip().split(None, 1)
        if len(parts) == 2 and MD5_RE.fullmatch(parts[0].lower()) and NAME_RE.fullmatch(parts[1].strip()):
            out[parts[1].strip()] = parts[0].lower()
    return out


def status(game_dir: Path, data_dir: Path, remote: dict | None = None) -> dict:
    """Is the tool current? `remote` is {"checksum": [...], "last_modified": str} from the launcher
    manifest (the web service fetches it), or None when it could not be fetched."""
    data_dir = Path(data_dir)
    sets = TableSets(data_dir / "tables")
    files = install_files(game_dir, Md5Cache(data_dir / PATCH_DIR / "md5cache.json"))
    fp = tables_fingerprint(install_mpqs(Path(game_dir)))
    active = sets.active()
    if active == fp and sets.complete(fp) and not (sets.path(fp) / "version.json").exists():
        # the set in use is this install's: note its files, so a later patch can tell what changed (the DLL)
        _write_json(sets.path(fp) / "version.json", {"fingerprint": fp, "files": files, "recorded": time.time()})
    out = {"install": {"fingerprint": fp, "files": files}, "active": active,
           "adopted": active == fp, "public": None, "last_run": last_run_summary(data_dir)}
    if remote is not None:
        man = parse_manifest(remote.get("checksum"))
        if not man:
            out["public"] = {"ok": False, "error": "the launcher manifest had no checksums"}
        else:
            differ = sorted(n for n in WATCHED if n in man and n in files and man[n] != files[n]["md5"])
            missing = sorted(n for n in WATCHED if n in man and n not in files)
            out["public"] = {"ok": True, "differ": differ, "missing": missing,
                             "last_modified": str(remote.get("last_modified") or "")[:64],
                             "files": {n: man[n] for n in WATCHED if n in man}}
    pub = out["public"]
    if pub and pub.get("ok") and (pub["differ"] or pub["missing"]):
        out["state"] = "published"      # a newer build is out; the launcher has not installed it yet
    elif not out["adopted"]:
        out["state"] = "installed"      # the install is newer than the tables in use
    else:
        out["state"] = "current" if pub and pub.get("ok") else "current_local"
    return out


# ------------------------------------------------------------------ diff
def _sha256(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _files(d: Path) -> dict:
    skip = {"manifest.json", "version.json"}
    # patch-changes*.json: the Patch changes page's comparison kept in the set (pd2save/patchchanges.py, D994.1)
    return {p.name: _sha256(p) for p in d.iterdir() if p.is_file() and not p.name.startswith(".") and p.name not in skip
            and not p.name.startswith("patch-changes")}


def _rows(d: Path, fname: str) -> list[dict]:
    p = d / fname
    return read_txt(p)[1] if p.exists() else []


def _cols(row: dict) -> dict:
    return {k: (v or "").strip() for k, v in row.items() if k and not k.startswith("*") and k.lower() != "eol"}


def _field_changes(old: dict, new: dict) -> list:
    a, b = _cols(old), _cols(new)
    return [[k, a.get(k, ""), b.get(k, "")] for k in sorted(set(a) | set(b)) if a.get(k, "") != b.get(k, "")]


def _cap(rows: list, cap: int | None = LIST_CAP) -> list:
    return rows if cap is None else rows[:cap]


def _index(rows: list[tuple[str, str, dict]]) -> dict:
    """{key: (name, row)}; rows with the same key are told apart by #2, #3 in file order (_keyed's keys)."""
    seen, out = {}, {}
    for key, name, row in rows:
        seen[key] = seen.get(key, 0) + 1
        k = key if seen[key] == 1 else f"{key} #{seen[key]}"
        out[k] = (name, row)
    return out


def _keyed(old: list[tuple[str, str, dict]], new: list[tuple[str, str, dict]], cap: int | None = LIST_CAP,
           field_cap: int | None = FIELD_CAP) -> dict:
    """old/new: (key, display name, row). Rows with the same key are told apart by #2, #3 in file order.
    `cap`/`field_cap` None: every row and every changed column (the Patch changes page, D994.1)."""
    a, b = _index(old), _index(new)
    added = [{"key": k, "name": b[k][0]} for k in b if k not in a]
    removed = [{"key": k, "name": a[k][0]} for k in a if k not in b]
    changed = []
    for k in a:
        if k in b:
            ch = _field_changes(a[k][1], b[k][1])
            if ch:
                changed.append({"key": k, "name": b[k][0], "fields": _cap(ch, field_cap), "fields_total": len(ch)})
    return {"added": _cap(added, cap), "removed": _cap(removed, cap), "changed": _cap(changed, cap),
            "counts": {"added": len(added), "removed": len(removed), "changed": len(changed)}}


def _name(t: Tables, key: str) -> str:
    return t.strings.get(key, key) if key else ""


def _items(t: Tables, d: Path) -> list:
    out = []
    for f in ("Armor.txt", "Weapons.txt", "Misc.txt"):
        for r in _rows(d, f):
            code = r.get("code", "").strip()
            if code:
                out.append((code, t.item_name(code), r))
    return out


def _named(t: Tables, rows: list[dict], col: str) -> list:
    return [(r.get(col, "").strip(), _name(t, r.get(col, "").strip()), r) for r in rows if r.get(col, "").strip()]


def _by_index(t: Tables, rows: list[dict], col: str, start: int = 0) -> list:
    """Rows keyed by their row number (= the id a save holds for affix tables)."""
    return [(str(i), _name(t, r.get(col, "").strip()) or f"row {i}", r) for i, r in enumerate(rows) if i >= start]


def _runewords(t: Tables) -> list:
    out = []
    for r in t.runes:
        key = r.get("Name", "").strip()
        if key:
            sid = t.runeword_save_id(r)
            out.append((key, (r.get("Rune Name") or r.get("*Rune Name") or "").strip() or key, r, sid))
    return out


def _corruption_rows(t: Tables) -> list:
    from . import forge
    out = []
    for r in t.extra("CubeMain.txt"):
        try:
            ok = forge._is_corruption_row(t, r)
        except Exception:
            ok = False
        if ok:
            key = f"{r.get('description', '').strip()} | {r.get('input 1', '').strip()}"
            out.append((key, r.get("description", "").strip(), r))
    return out


def breakpoint_table(t: Tables) -> dict:
    """Every class's cast, hit recovery and block frames, and its attack frames with one weapon of
    each weapon class the tables have: {"Class kind wclass": [[from, frames], ...] or "error: ..."}."""
    from .gamedata import breakpoints as bp
    wclass = {}
    for w in t.extra("Weapons.txt"):
        c, code = w.get("wclass", "").strip(), w.get("code", "").strip()
        if c and code and c not in wclass:
            wclass[c] = code
    out = {}

    def one(key, **kw):
        try:
            r = bp.breakpoints(t, **kw)
            out[key] = [[b["from"], b["frames"]] for b in r.get("breakpoints") or []]
        except Exception as e:   # a lookup the new tables break is a change too
            out[key] = f"error: {str(e)[:120]}"
    for cls in CLASSES:
        for kind in ("fcr", "fhr", "fbr"):
            one(f"{cls} {kind}", char_class=cls, kind=kind)
        for c, code in sorted(wclass.items()):
            one(f"{cls} ias {c}", char_class=cls, kind="ias", weapon=code)
    return out


# Columns whose change changes a number the tool computes (damage, durations, synergies, stat math):
# `formulas` lists them so a person checks the code that mirrors them (D293.5).
FORMULA_FILES_WHOLE = ("CharStats.txt", "DifficultyLevels.txt", "MonLvl.txt", "ItemRatio.txt", "Experience.txt")
SKILL_FORMULA = re.compile(r"calc|^Param\d+$|^(Min|Max)(Lev)?Dam\d*$|^E(Min|Max)(Lev\d+)?$|^E?Len$|^ELevLen\d+$"
                           r"|^HitShift$|^SrcDam$|^(Lev)?ToHit$|^(lvl)?mana$|^manashift$|^minmana$|delay$", re.I)
STAT_FORMULA = re.compile(r"^op( param| base| stat\d)?$|^Multiply$|^Divide$|^ValShift$|^descfunc$|^descval$", re.I)
PROP_FORMULA = re.compile(r"^(func|stat|set|val)\d$")
# ItemStatCost columns that lay a stat out in a save: changed on a stat that exists, items read differently.
LAYOUT = re.compile(r"^(ID|Encode|Signed|CSvBits|CSvParam|CSvSigned|Save .*)$")


def _formula_changes(sections: dict) -> list:
    out = []
    for key, rx, file in (("skills", SKILL_FORMULA, "Skills.txt"), ("stats", STAT_FORMULA, "ItemStatCost.txt"),
                          ("properties", PROP_FORMULA, "Properties.txt"), ("skilldesc", re.compile("calc", re.I),
                                                                           "SkillDesc.txt"),
                          ("missiles", re.compile("calc|dmg|dam", re.I), "Missiles.txt")):
        for row in (sections.get(key) or {}).get("changed", []):
            for col, a, b in row["fields"]:
                if rx.search(col):
                    out.append({"file": file, "row": row["key"], "column": col, "old": a, "new": b})
    return out[:LIST_CAP]


def diff_sets(old_dir: Path, new_dir: Path) -> dict:
    """What changed from the tables in use to the new ones, by category (D293.4)."""
    old_dir, new_dir = Path(old_dir), Path(new_dir)
    a, b = load_tables(old_dir), load_tables(new_dir)
    fa, fb = _files(old_dir), _files(new_dir)
    files = {"added": sorted(set(fb) - set(fa)), "removed": sorted(set(fa) - set(fb)),
             "changed": sorted(n for n in fa if n in fb and fa[n] != fb[n]),
             "same": sum(1 for n in fa if n in fb and fa[n] == fb[n])}
    rw_a, rw_b = _runewords(a), _runewords(b)
    s = {
        "items": _keyed(_items(a, old_dir), _items(b, new_dir)),
        "uniques": _keyed(_named(a, a.uniques, "index"), _named(b, b.uniques, "index")),
        "sets": _keyed(_named(a, a.sets, "index"), _named(b, b.sets, "index")),
        "runewords": _keyed([x[:3] for x in rw_a], [x[:3] for x in rw_b]),
        "magic_prefixes": _keyed(_by_index(a, a.magic_prefixes, "Name", 1), _by_index(b, b.magic_prefixes, "Name", 1)),
        "magic_suffixes": _keyed(_by_index(a, a.magic_suffixes, "Name", 1), _by_index(b, b.magic_suffixes, "Name", 1)),
        "automagic": _keyed(_by_index(a, a.automagic, "Name"), _by_index(b, b.automagic, "Name")),
        "skills": _keyed(_named(a, _rows(old_dir, "Skills.txt"), "skill"), _named(b, _rows(new_dir, "Skills.txt"), "skill")),
        "skilldesc": _keyed(_named(a, _rows(old_dir, "SkillDesc.txt"), "skilldesc"),
                            _named(b, _rows(new_dir, "SkillDesc.txt"), "skilldesc")),
        "stats": _keyed(_named(a, _rows(old_dir, "ItemStatCost.txt"), "Stat"),
                        _named(b, _rows(new_dir, "ItemStatCost.txt"), "Stat")),
        "properties": _keyed(_named(a, _rows(old_dir, "Properties.txt"), "code"),
                             _named(b, _rows(new_dir, "Properties.txt"), "code")),
        "missiles": _keyed(_named(a, _rows(old_dir, "Missiles.txt"), "Missile"),
                           _named(b, _rows(new_dir, "Missiles.txt"), "Missile")),
        "corruptions": _keyed(_corruption_rows(a), _corruption_rows(b)),
    }
    bpa, bpb = breakpoint_table(a), breakpoint_table(b)
    s["breakpoints"] = {
        "changed": _cap([{"key": k, "name": k, "old": bpa.get(k), "new": bpb.get(k)}
                         for k in sorted(set(bpa) | set(bpb)) if bpa.get(k) != bpb.get(k)]),
        "counts": {"changed": sum(1 for k in set(bpa) | set(bpb) if bpa.get(k) != bpb.get(k)), "added": 0,
                   "removed": 0}}
    # Save ids that moved for a row that is in both: a saved item would read as another row.
    ids = {}

    def moved(kind, old_ids: dict, new_ids: dict):
        m = [{"key": k, "old": old_ids[k], "new": new_ids[k]} for k in old_ids if k in new_ids and old_ids[k] != new_ids[k]]
        if m:
            ids[kind] = {"moved": _cap(m), "count": len(m)}
    def first_row(rows: list[dict]) -> dict:   # a key's first row in file order: the id the tool uses
        return {r.get("index", "").strip(): i for i, r in reversed(list(enumerate(rows))) if r.get("index", "").strip()}
    moved("uniques", first_row(a.uniques), first_row(b.uniques))
    moved("sets", first_row(a.sets), first_row(b.sets))
    moved("runewords", {k: sid for k, _, _, sid in reversed(rw_a)}, {k: sid for k, _, _, sid in reversed(rw_b)})
    moved("stats", {r.get("Stat", "").strip(): r.get("ID", "").strip() for r in _rows(old_dir, "ItemStatCost.txt")},
          {r.get("Stat", "").strip(): r.get("ID", "").strip() for r in _rows(new_dir, "ItemStatCost.txt")})
    moved("skills", {r.get("skill", "").strip(): r.get("Id", "").strip() for r in _rows(old_dir, "Skills.txt")},
          {r.get("skill", "").strip(): r.get("Id", "").strip() for r in _rows(new_dir, "Skills.txt")})
    layout = []
    for row in s["stats"]["changed"]:
        cols = [c for c in row["fields"] if LAYOUT.match(c[0])]
        if cols:
            layout.append({"stat": row["key"], "fields": cols})
    new_rw = [{"key": x["key"], "name": x["name"],
               "save_id": next((sid for k, _, _, sid in rw_b if k == x["key"]), None)}
              for x in s["runewords"]["added"]]
    return {"from": old_dir.name, "to": new_dir.name, "files": files, "sections": s, "ids": ids,
            "layout": layout, "new_runewords": new_rw, "formulas": _formula_changes(s),
            "new_stats": [{"key": x["key"], "name": x["name"]} for x in s["stats"]["added"]],
            "empty": not (files["added"] or files["removed"] or files["changed"])}


# ------------------------------------------------------------------ checks (read only)
SET_NOTES = ("version.json", "manifest.json")   # a set's own bookkeeping, not game data


def suite_tables(tables_dir: Path, fixture_tables: Path, dest: Path) -> list[str]:
    """The tables the suite runs on: the set's own files, in the shape of the tables the suite was
    written on (fixtures/tables_s14). Left out, and returned: the string tables the fixtures do not hold
    (the base game's string.tbl and expansionstring.tbl; the tests expect the names and lines as they
    read without them, DECISIONS 27, D342), and the set's bookkeeping files and pictures. They are the
    base game's files or the tool's own, so a PD2 patch is not in them; the saves, forge and import
    checks read the whole set (D396.1)."""
    from .tables import TBL_FILES
    dest.mkdir(parents=True, exist_ok=True)
    left = []
    for f in sorted(Path(tables_dir).iterdir()):
        if not f.is_file() or f.name in SET_NOTES or (f.name in TBL_FILES and not (fixture_tables / f.name).is_file()):
            left.append(f.name)
        else:
            shutil.copyfile(f, dest / f.name)
    return left


def run_suite(checks_dir: Path, tables_dir: Path, timeout: int = SUITE_TIMEOUT) -> dict:
    """pd2save's whole unittest suite (shipped to <data>/checks by deploy/savehost/install.sh) on the
    new tables (PD2_TEST_TABLES, pd2save/tests/__init__.py), laid out as `suite_tables` says."""
    checks_dir = Path(checks_dir)
    if not (checks_dir / "pd2save" / "tests" / "test_core.py").is_file():
        return {"ok": False, "error": f"the test suite is not installed in {checks_dir.name}/ on this host",
                "failures": []}
    tmp = Path(tempfile.mkdtemp(prefix="pd2patch-suite-"))
    t0 = time.time()
    try:
        left = suite_tables(tables_dir, checks_dir / "pd2save" / "tests" / "fixtures" / "tables_s14", tmp / "tables")
        env = dict(os.environ, PD2_TEST_TABLES=str(tmp / "tables"), PYTHONDONTWRITEBYTECODE="1")
        try:
            p = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "pd2save/tests", "-t", "."],
                               cwd=str(checks_dir), env=env, capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            return {"ok": False, "error": f"the suite did not finish in {timeout // 60} minutes", "failures": []}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    out = parse_unittest(p.stderr)
    out.update(ok=p.returncode == 0 and not out["failures"], seconds=round(time.time() - t0, 1), tables_left_out=left)
    if p.returncode != 0 and not out["failures"]:
        out["error"] = "\n".join(p.stderr.strip().splitlines()[-TRACE_LINES:])
    return out


FAIL_HEAD = re.compile(r"^(FAIL|ERROR): (\S+) \(([^)]*)\)")
TEST_FILE = re.compile(r"(?:^|\.)(test_\w+)")


def parse_unittest(text: str) -> dict:
    """unittest's stderr: the summary and each failure's test id and the end of its traceback."""
    lines = text.splitlines()
    failures, i = [], 0
    while i < len(lines):
        m = FAIL_HEAD.match(lines[i])
        if m:
            j = i + 1
            while j < len(lines) and not lines[j].startswith(("=" * 20, "-" * 20)):
                j += 1
            j += 1 if j < len(lines) and lines[j].startswith("-" * 20) else 0
            k = j
            while k < len(lines) and not lines[k].startswith("=" * 20) and not (
                    lines[k].startswith("-" * 20) and k + 1 < len(lines) and lines[k + 1].startswith("Ran ")):
                k += 1
            test = m.group(3) if "." in m.group(3) else f"{m.group(3)}.{m.group(2)}"
            mod = TEST_FILE.search(test)   # the test file, also of one that did not import (_FailedTest)
            failures.append({"kind": m.group(1), "test": test, "module": mod.group(1) if mod else test.split(".")[0],
                             "trace": "\n".join(lines[j:k][-TRACE_LINES:])})
            i = k
        else:
            i += 1
    ran = next((int(x.split()[1]) for x in lines if re.match(r"^Ran \d+ tests?", x)), 0)
    summary = next((x for x in reversed(lines) if x.startswith(("OK", "FAILED"))), "")
    return {"ran": ran, "summary": summary, "failures": failures}


def _parse_save(path: Path, data: bytes, t: Tables) -> dict:
    from . import gamecheck
    from .d2s import Character, SharedStash
    try:
        if path.suffix.lower() == ".d2s":
            obj = Character.parse(data, t)
            again = obj.to_bytes()
            problems = gamecheck.character_problems(obj, t)
        else:
            obj = SharedStash.parse(data, t)
            again = obj.to_bytes()
            problems = gamecheck.stash_problems(obj, t)
    except Exception as e:
        return {"parses": False, "error": f"{type(e).__name__}: {str(e)[:200]}", "problems": []}
    out = {"parses": True, "problems": [str(p)[:200] for p in problems]}
    if again != data:
        out["problems"].append("does not re-serialise to itself")
    return out


def check_saves(save_dir: Path, old: Tables, new: Tables) -> dict:
    """The game check on every save, with the old and the new tables. Reads the files only."""
    save_dir = Path(save_dir)
    files = sorted(save_dir.glob("*.d2s"), key=lambda p: p.name.lower())
    if (save_dir / "pd2_shared.stash").is_file():
        files.append(save_dir / "pd2_shared.stash")
    rows, broken = [], []
    for f in files:
        data = f.read_bytes()
        a, b = _parse_save(f, data, old), _parse_save(f, data, new)
        new_problems = [p for p in b["problems"] if p not in a["problems"]]
        regress = (a["parses"] and not b["parses"]) or bool(new_problems)
        row = {"file": f.name, "old": a, "new": b, "regression": regress}
        rows.append(row)
        if regress:
            broken.append({"file": f.name, "error": b.get("error"), "problems": new_problems})
    return {"ok": not broken, "files": len(rows), "broken": broken,
            "already": [r["file"] for r in rows if not r["old"]["parses"] and not r["new"]["parses"]],
            "rows": rows}


def _catalog(t: Tables) -> list[tuple[str, int, str]]:
    from . import forge
    out = []
    for i, r in enumerate(t.uniques):
        code = r.get("code", "").strip()
        if code and t.item(code) is not None and r.get("enabled", "").strip() == "1":
            out.append(("unique", i, _name(t, r.get("index", "").strip())))
    for i, r in enumerate(t.sets):
        code = r.get("item", "").strip()
        if code and t.item(code) is not None:
            out.append(("set", i, _name(t, r.get("index", "").strip())))
    for e in forge.options(t, "runeword", limit=500)["results"]:
        if not e.get("unavailable"):
            out.append(("runeword", e["id"], e["name"]))
    return out


def forge_sweep(t: Tables) -> dict:
    """Every enabled unique, set item and runeword (on its first legal base) built with perfect rolls,
    written to bytes and read back: the same bytes, and a tooltip. A ForgeError is a refusal (the
    forge says why); anything else, or other bytes, is a failure."""
    from . import forge
    from .items import parse_item
    built, refused, failed = 0, [], []
    for kind, rid, name in _catalog(t):
        spec = {"quality": kind, "id": rid}
        try:
            if kind == "runeword":
                bases = forge.options(t, "base", quality="runeword", id=rid, limit=1)["results"]
                if not bases:
                    refused.append({"kind": kind, "name": name, "why": "no base can hold it"})
                    continue
                spec["base"] = bases[0]["code"]
            it, _ = forge.build(t, spec, random.Random(7))
            raw = it.to_bytes()
            again = parse_item(raw, 0, t)[0]
            if again.to_bytes() != raw:
                failed.append({"kind": kind, "name": name, "error": "reads back as other bytes"})
            elif not again.describe(t).get("lines"):
                failed.append({"kind": kind, "name": name, "error": "no tooltip lines"})
            else:
                built += 1
        except forge.ForgeError as e:
            refused.append({"kind": kind, "name": name, "why": str(e)[:200]})
        except Exception as e:
            failed.append({"kind": kind, "name": name, "error": f"{type(e).__name__}: {str(e)[:200]}"})
    return {"ok": not failed, "built": built, "refused": refused[:LIST_CAP], "refused_count": len(refused),
            "failed": failed[:LIST_CAP], "failed_count": len(failed)}


def recorded_armory(fixtures: Path) -> dict:
    """The recorded armory answers the suite also imports (fixtures/armory_sweep.json.gz, fixtures/armory)."""
    chars = {}
    sweep = fixtures / "armory_sweep.json.gz"
    if sweep.is_file():
        chars.update(json.loads(gzip.decompress(sweep.read_bytes())))
    for p in sorted((fixtures / "armory").glob("*.json")) if (fixtures / "armory").is_dir() else []:
        try:
            chars[p.stem] = json.loads(p.read_text(encoding="utf-8"))
        except ValueError:
            pass
    return chars


def import_sweep(t: Tables, fixtures: Path, template: Path) -> dict:
    """Each recorded armory character imported (in memory, `import_preview`) on a temporary Save folder:
    no gaps, and the result passes `_validate` (re-serialise and gamecheck). The rare-affix search is
    stubbed as the suite's own sweep does (it has its own tests and is most of the time)."""
    from . import affixmatch
    from .ops import SaveManager
    chars = recorded_armory(Path(fixtures))
    if not chars or not Path(template).is_file():
        return {"ok": False, "error": "the recorded armory fixtures or the template are not installed", "failed": []}
    tmp = Path(tempfile.mkdtemp(prefix="pd2patch-"))
    failed, done = [], 0
    real = affixmatch.match
    try:
        (tmp / "Save").mkdir()
        (tmp / "data" / "templates").mkdir(parents=True)
        shutil.copy(template, tmp / "data" / "templates" / Path(template).name)
        mgr = SaveManager(tmp / "Save", None, tmp / "data", tables=t, game_running=lambda: False,
                          writes_enabled=False)
        affixmatch.match = lambda *a, **k: None
        for name, data in sorted(chars.items()):
            try:
                rep = mgr.run("import_preview", {"armory": data})
                if rep.get("gaps"):
                    failed.append({"name": name, "error": "items left out: " + "; ".join(map(str, rep["gaps"][:3]))[:300]})
                else:
                    done += 1
            except Exception as e:
                failed.append({"name": name, "error": f"{type(e).__name__}: {str(e)[:250]}"})
    finally:
        affixmatch.match = real
        shutil.rmtree(tmp, ignore_errors=True)
    return {"ok": not failed, "imported": done, "characters": len(chars), "failed": failed[:LIST_CAP],
            "failed_count": len(failed)}


# ------------------------------------------------------------------ cards
def _lines(rows, fmt, cap=40) -> str:
    out = [fmt(r) for r in rows[:cap]]
    if len(rows) > cap:
        out.append(f"... and {len(rows) - cap} more (in the report on the owner page)")
    return "\n".join(out)


def cards(report: dict) -> list[dict]:
    """The cards for what the update cannot do by itself (D293.6). Each has a stable key (the new
    tables' fingerprint + what it is about) so filing twice files it once."""
    to = report.get("candidate") or "?"
    frm = report.get("active_before") or "?"
    d = report.get("diff") or {}
    ch = report.get("checks") or {}
    out = []

    def card(kind, title, why, evidence, blocking=False, public=False):
        out.append({"key": f"{to}:{kind}", "kind": kind, "title": title, "why": why, "evidence": evidence,
                    "blocking": blocking, "public": public})
    head = f"PD2 tables {frm} -> {to}"
    same = frm == to   # "Run the checks again" on the set in use: nothing is new
    suite = ch.get("suite") or {}
    if suite and not suite.get("ok"):
        fails = suite.get("failures") or []
        by_mod = {}
        for f in fails:
            by_mod.setdefault(f["module"], []).append(f)
        if not fails:
            card("suite", f"pd2bot: the pd2save suite does not run on the new patch's tables ({to})",
                 "The patch check could not run the test suite on the new tables.", suite.get("error") or "", True)
        for mod, fs in sorted(by_mod.items())[:10]:
            card(f"suite:{mod}", f"pd2bot: {len(fs)} test(s) in {mod} fail on " +
                 (f"the PD2 tables in use ({to})" if same else f"the new PD2 patch's tables ({to})"),
                 f"PD2 tables {to}: the checks were run again on the tables in use and these tests fail there, so "
                 "no patch changed anything: it is the code, the test or what is installed on the save host."
                 if same else
                 f"{head}: these tests pass on the tables in use and fail on the new ones. Find what the patch "
                 "changed, fix the code (or the test, if the game really changed), with the game data as the source.",
                 _lines(fs, lambda f: f"{f['kind']} {f['test']}\n{f['trace']}", 5), True)
        if len(by_mod) > 10:
            rest = [f for m, fs in sorted(by_mod.items())[10:] for f in fs]
            card("suite:more", f"pd2bot: {len(rest)} more failing tests on the new PD2 patch's tables ({to})",
                 f"{head}: further failing test modules.", _lines(rest, lambda f: f"{f['kind']} {f['test']}"), True)
    saves = ch.get("saves") or {}
    if saves.get("broken"):
        card("saves", f"pd2bot: {len(saves['broken'])} save(s) fail the game check on the new patch's tables ({to})",
             f"{head}: the owner's saves read cleanly with the tables in use and not with the new ones (read "
             "only; nothing was written). Find which table change breaks them.",
             _lines(saves["broken"], lambda b: f"{b['file']}: {b.get('error') or '; '.join(b['problems'][:4])}"), True)
    fg = ch.get("forge") or {}
    if fg.get("failed"):
        card("forge", f"pd2bot: {fg['failed_count']} forge round trips fail on the new patch's tables ({to})",
             f"{head}: these items build but do not read back to the same bytes or a tooltip.",
             _lines(fg["failed"], lambda f: f"{f['kind']} {f['name']}: {f['error']}"), True)
    newly = fg.get("new_refusals") or []
    if newly:
        card("forge:refusals", f"pd2bot: {len(newly)} items the forge built before are refused on the new tables ({to})",
             f"{head}: check each refusal is what the new game data says, not a reading gap.",
             _lines(newly, lambda f: f"{f['kind']} {f['name']}: {f['why']}"))
    imp = ch.get("import") or {}
    if imp and not imp.get("ok"):
        card("import", f"pd2bot: the armory import fails for {imp.get('failed_count', 0)} recorded characters on the "
             f"new tables ({to})", f"{head}: recorded armory answers (pd2save/tests/fixtures) no longer convert.",
             imp.get("error") or _lines(imp.get("failed") or [], lambda f: f"{f['name']}: {f['error']}"), True)
    if d.get("layout"):
        card("layout", f"pd2bot: the new patch changes how {len(d['layout'])} stats are saved ({to})",
             f"{head}: ItemStatCost save columns changed for stats that exist. Items carrying them read "
             "differently; check the item reader (DECISIONS 16 format versions) against an item the new game saved.",
             _lines(d["layout"], lambda r: f"{r['stat']}: " + ", ".join(f"{c} {a!r}->{b!r}" for c, a, b in r["fields"])),
             True)
    if d.get("new_stats"):
        card("stats", f"pd2bot: the new patch adds {len(d['new_stats'])} stats ({to})",
             f"{head}: new ItemStatCost rows. Check the tooltip, the sheet, the forge and the armory import know "
             "them (description function, what they add up to).",
             _lines(d["new_stats"], lambda s: f"{s['key']} ({s['name']})"))
    if d.get("new_runewords") or (d.get("ids") or {}).get("runewords"):
        rows = [f"new: {r['name']} ({r['key']}), save id {r['save_id']}" for r in d.get("new_runewords") or []]
        rows += [f"moved: {m['key']} {m['old']} -> {m['new']}" for m in ((d.get("ids") or {}).get("runewords") or {}).get("moved", [])]
        card("runewords", f"pd2bot: check runeword save ids on the new patch ({to})",
             f"{head}: new runewords, or runewords whose save id (their patchstring.tbl index, Tables.runeword_save_id) "
             "moved. Confirm each id on an item the new game saved before forging them.", _lines(rows, str))
    moved = {k: v for k, v in (d.get("ids") or {}).items() if k != "runewords"}
    if moved:
        rows = [f"{k}: {m['key']} {m['old']} -> {m['new']}" for k, v in moved.items() for m in v["moved"]]
        card("ids", f"pd2bot: the new patch moves {len(rows)} saved ids (uniques, sets, stats, skills) ({to})",
             f"{head}: rows that exist in both builds sit at another index, so their saved id changed. Check old "
             "saves still read as the same items, and the tool's own lists.", _lines(rows, str))
    if d.get("formulas"):
        card("formulas", f"pd2bot: the new patch changes {len(d['formulas'])} formula values ({to})",
             f"{head}: skill, stat, property or missile formulas the sheet, simulator and tooltips mirror changed. "
             "Check the code that mirrors each one.",
             _lines(d["formulas"], lambda f: f"{f['file']} {f['row']} {f['column']}: {f['old']!r} -> {f['new']!r}"))
    dll = report.get("dll_changed")
    if dll:
        card("dll", f"pd2bot: ProjectDiablo.dll changed with the new patch ({to})",
             f"{head}: the game code changed. Re-check the facts taken from it: the drop rules (DECISIONS 59, card "
             "#248), the S14 map list offset (DECISIONS 23) and anything else citing ProjectDiablo.dll.",
             f"md5 {dll.get('old')} -> {dll.get('new')}")
        b, was = report.get("gamecode") or "<the new build>", report.get("gamecode_before")
        card("brain", f"pd2bot: diff the PD2 brain against the new build ({b})",
             f"{head}: ProjectDiablo.dll changed, so the PD2 brain's entries no longer hold until read again (D486.3). "
             "On the dev server: deploy/savehost/gamecode.sh (copies the build), .venv/bin/python -m brain.inventory --build "
             f"current (writes brain/patches/{b}.json and marks it current), then python3 -m brain.builddiff "
             f"{was + ' ' if was and was != b else ''}{b}: the patch sites and slot fills that were added, removed, "
             "moved or changed, and every brain entry now stale with the reason. Commit the new list; each stale "
             "entry is renewed by a card that reads its sites again on the new build.",
             f"build {was or '?'} -> {b}")
    pub = report.get("public") or {}
    if pub.get("exists") and pub.get("tables") != to:
        wait = "" if report.get("passed") else (" First: the local cards for this patch; the LAN page still uses "
                                                f"{frm}.")
        card("public:tables", f"BISburg: ship the new PD2 patch's tables ({to}) to bisburg.com",
             f"The public page runs tables {pub.get('tables') or '?'}; the owner page has {to}. Pre-render its pictures "
             "(python3 -m pd2save.images prerender, D315.1), make the level-1 armory template on them "
             "(D287.14), and promote them with deploy/bisburg/promote.sh. Promoting is the owner's call." + wait,
             f"public tables {pub.get('tables')}, new tables {to}, LAN check passed: {bool(report.get('passed'))}",
             public=True)
        card("public:checks", f"BISburg: run the public profile's checks on the new PD2 patch's tables ({to})",
             "Before the promotion: the web suite with PD2_WEB_TEST_PROFILE=public and PD2_WEB_TABLES on the new "
             "tables, deploy/bisburg/check_ship.py on the shipped tree, and an upload, an armory import and a "
             "download through the public worker (pd2save/workspace.py) on them." + wait,
             f"public tables {pub.get('tables')}, new tables {to}", public=True)
    return out


# ------------------------------------------------------------------ runs
def _patch_dir(data_dir: Path) -> Path:
    return Path(data_dir) / PATCH_DIR


def _write_json(p: Path, data: dict) -> None:
    tmp = p.with_name(f".{p.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, indent=1, default=str), encoding="utf-8")
    os.replace(tmp, p)


def _read_json(p: Path) -> dict:
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def runs(data_dir: Path) -> list[Path]:
    d = _patch_dir(data_dir) / "runs"
    return sorted((p for p in d.iterdir() if p.is_dir() and RUN_RE.fullmatch(p.name)), reverse=True) if d.is_dir() else []


def _alive(pid) -> bool:
    try:
        os.kill(int(pid), 0)
        return True
    except (OSError, TypeError, ValueError):
        return False


def _state(run: Path) -> dict:
    st = _read_json(run / "state.json")
    if st.get("status") in ("queued", "running") and not _alive(st.get("pid")):
        st["status"] = "died"
        st["error"] = st.get("error") or "the check process stopped before it finished"
    return st


def last_run_summary(data_dir: Path) -> dict | None:
    rs = runs(data_dir)
    if not rs:
        return None
    st = _state(rs[0])
    return {"id": rs[0].name, **{k: st.get(k) for k in ("status", "step", "started", "finished", "candidate",
                                                         "passed", "error")}}


@contextlib.contextmanager
def _flock(path: Path, blocking: bool = True):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


def start(save_dir: Path, game_dir: Path, data_dir: Path, checks_dir: Path, public: dict | None = None,
          clock=time.time, spawn=None) -> dict:
    """Start one check run in its own process (the owner's button). One at a time."""
    pdir = _patch_dir(data_dir)
    with _flock(pdir / "start.lock"):
        for r in runs(data_dir)[:5]:
            st = _state(r)
            if st.get("status") in ("queued", "running"):
                return {"started": False, "running": r.name, "error": "a patch check is already running"}
        now = clock()
        rid = time.strftime("%Y%m%d-%H%M%S", time.gmtime(now)) + "-" + uuid.uuid4().hex[:6]
        run = pdir / "runs" / rid
        run.mkdir(parents=True)
        req = {"save_dir": str(save_dir), "game_dir": str(game_dir), "data_dir": str(data_dir),
               "checks_dir": str(checks_dir), "public": _clean_public(public)}
        _write_json(run / "request.json", req)
        _write_json(run / "state.json", {"status": "queued", "started": now, "step": "starting", "pid": os.getpid()})
        pid = (spawn or _spawn)(run, Path(checks_dir))
        st = _read_json(run / "state.json")
        if st.get("status") == "queued":
            st["pid"] = pid
            _write_json(run / "state.json", st)
    return {"started": True, "run": rid}


def _clean_public(p) -> dict:
    if not isinstance(p, dict):
        return {"exists": False}
    tables = p.get("tables")
    tables = tables if isinstance(tables, str) and re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", tables) else None
    return {"exists": p.get("exists") is True and tables is not None, "tables": tables,
            "url": str(p.get("url") or "")[:100]}


def _spawn(run: Path, checks_dir: Path) -> int:
    """The run's own process, detached from the SSH session (new session, no inherited stdio)."""
    code = checks_dir if (checks_dir / "pd2save" / "patchcheck.py").is_file() else Path(__file__).resolve().parents[1]
    log = open(run / "log.txt", "ab")
    try:
        p = subprocess.Popen([sys.executable, "-m", "pd2save.patchcheck", "run", str(run)], cwd=str(code),
                             stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True,
                             close_fds=True, env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
    finally:
        log.close()
    return p.pid


class Run:
    """One check run, in its own process. Steps update state.json; the end writes report.json."""

    def __init__(self, run: Path, clock=time.time):
        self.dir = Path(run)
        self.req = _read_json(self.dir / "request.json")
        self.clock = clock
        self.state = _read_json(self.dir / "state.json")
        self.state.update(status="running", pid=os.getpid(), steps=[])

    def step(self, name: str, **info) -> None:
        self.state["step"] = name
        self.state["steps"].append({"step": name, "time": self.clock(), **info})
        _write_json(self.dir / "state.json", self.state)

    def finish(self, report: dict) -> dict:
        report["cards"] = cards(report)
        _write_json(self.dir / "report.json", report)
        self.state.update(status="done", finished=self.clock(), step="done", passed=report.get("passed"),
                          candidate=report.get("candidate"), cards=len(report["cards"]))
        _write_json(self.dir / "state.json", self.state)
        return report

    def fail(self, error: str) -> None:
        self.state.update(status="failed", finished=self.clock(), error=error[-2000:])
        _write_json(self.dir / "state.json", self.state)

    def go(self, suite=run_suite, forge=None, imports=None) -> dict:
        forge = forge or forge_sweep
        imports = imports or import_sweep
        req = self.req
        data_dir, game_dir = Path(req["data_dir"]), Path(req["game_dir"])
        save_dir, checks_dir = Path(req["save_dir"]), Path(req["checks_dir"])
        sets = TableSets(data_dir / "tables", self.clock)
        with _flock(_patch_dir(data_dir) / "run.lock", blocking=False):
            active = sets.active()
            if not active or not sets.complete(active):
                raise RuntimeError("no table set is in use yet (open the page once, then press the button again)")
            self.step("extract")
            cand_dir = extract_tables(game_dir, data_dir / "tables")
            cand = cand_dir.name
            files = install_files(game_dir, Md5Cache(_patch_dir(data_dir) / "md5cache.json"))
            if not (cand_dir / "version.json").exists():
                _write_json(cand_dir / "version.json", {"fingerprint": cand, "files": files, "extracted": self.clock()})
            report = {"run": self.dir.name, "active_before": active, "candidate": cand, "changed": cand != active,
                      "started": self.state.get("started"), "public": req.get("public") or {"exists": False}}
            try:    # this build's DLLs are kept beside its tables, for the cards that read them (D422.1)
                report["gamecode_before"] = gamecode.current(data_dir / gamecode.DIR)
                report["gamecode"] = gamecode.snapshot(game_dir, data_dir / gamecode.DIR, cand, self.clock)["name"]
            except (OSError, ValueError) as e:
                report["gamecode_error"] = str(e)[:300]
            old_files = _read_json(sets.path(active) / "version.json").get("files") or {}
            od, nd = (old_files.get("ProjectDiablo.dll") or {}).get("md5"), (files.get("ProjectDiablo.dll") or {}).get("md5")
            if cand != active and od and nd and od != nd:
                report["dll_changed"] = {"old": od, "new": nd}
            self.step("diff")
            report["diff"] = diff_sets(sets.path(active), cand_dir)
            old_t, new_t = load_tables(sets.path(active)), load_tables(cand_dir)
            checks = report["checks"] = {}
            self.step("suite")
            checks["suite"] = suite(checks_dir, cand_dir)
            self.step("saves")
            checks["saves"] = check_saves(save_dir, old_t, new_t)
            self.step("forge")
            checks["forge"] = forge(new_t)
            if cand != active:
                before = {(r["kind"], r["name"]) for r in forge(old_t)["refused"]}
                checks["forge"]["new_refusals"] = [r for r in checks["forge"]["refused"]
                                                   if (r["kind"], r["name"]) not in before]
            self.step("import")
            fx = checks_dir / "pd2save" / "tests" / "fixtures"
            checks["import"] = imports(new_t, fx, fx / "saves_ok" / "eeeee.d2s")
            blocking = [k for k, v in checks.items() if not v.get("ok")]
            if report["diff"].get("layout"):
                blocking.append("layout")
            report["blocking"] = blocking
            report["passed"] = not blocking
            sets.record_check(cand, self.dir.name, report["passed"])
            if report["passed"] and cand != active:
                sets.pin(cand, f"patch check {self.dir.name} passed")
                report["switched"] = True
            else:
                report["switched"] = False
            report["active_after"] = sets.active()
            report["finished"] = self.clock()
            self.step("cards")
            return self.finish(report)


def run_main(run_dir: str) -> int:
    try:
        os.nice(10)   # the save host is the owner's gaming PC: the checks yield to the game
    except OSError:
        pass
    r = Run(Path(run_dir))
    try:
        r.go()
        return 0
    except BlockingIOError:
        r.fail("another patch check holds the lock")
    except Exception:
        r.fail(traceback.format_exc())
    return 1


def report(data_dir: Path, run: str | None = None, full: bool = False) -> dict:
    """The newest run (or `run`): its state, and when it is done its report (without the per-save
    rows and per-test traces unless `full`)."""
    rs = runs(data_dir)
    if run is not None:
        if not isinstance(run, str) or not RUN_RE.fullmatch(run):
            raise ValueError("not a run id")
        rs = [r for r in rs if r.name == run]
    if not rs:
        return {"run": None}
    r = rs[0]
    out = {"run": r.name, "state": _state(r)}
    rep = _read_json(r / "report.json")
    if rep:
        if not full:
            sv = (rep.get("checks") or {}).get("saves")
            if sv:
                sv.pop("rows", None)
        filed = _read_json(_patch_dir(data_dir) / "filed.json")
        for c in rep.get("cards") or []:
            if c["key"] in filed:
                c["filed"] = filed[c["key"]]
        out["report"] = rep
    return out


def mark_filed(data_dir: Path, filed: dict, clock=time.time) -> dict:
    """Record cards the web service filed in Trilium: {card key: note id}."""
    if not isinstance(filed, dict) or len(filed) > 100:
        raise ValueError("filed must be an object of at most 100 card keys")
    p = _patch_dir(data_dir) / "filed.json"
    with _flock(_patch_dir(data_dir) / "filed.lock"):
        data = _read_json(p)
        for k, v in filed.items():
            if not (isinstance(k, str) and len(k) <= 120 and isinstance(v, str) and re.fullmatch(r"[A-Za-z0-9]{1,40}", v)):
                raise ValueError("bad card key or note id")
            data[k] = {"note": v, "time": clock()}
        p.parent.mkdir(parents=True, exist_ok=True)
        _write_json(p, data)
    return {"filed": len(filed), "total": len(data)}


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "run":
        raise SystemExit(run_main(sys.argv[2]))
    print("usage: python3 -m pd2save.patchcheck run <run folder>", file=sys.stderr)
    raise SystemExit(2)
