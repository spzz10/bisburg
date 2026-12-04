"""Patch changes (Forge card #994, D994.1-D994.4): every value that changed from the table set in use before to the
one in use now, grouped as the site's Patch changes page shows them.

* **What is compared.** Two shipped table sets only (the `.txt` tables the save tool reads, D315.1): never an MPQ or
  any other game file. Each table is compared row by row with the patch check's own field diff (`patchcheck._keyed`,
  `_field_changes`, `_name` and its row readers), uncapped: the page lists every changed column.
* **Which set is "before".** the save host keeps every set (D293.1) and `active.json`'s history says when each was put in
  use and what was in use then: the earlier set of the set in use is the one its first entry names as `previous`
  (D994.1). A set that was never preceded (the first load) has no earlier set, and the page says so.
* **Where it is kept.** The comparison is worked out once, on the save host, and written into the newer set's own folder as
  `patch-changes-v<VERSION>.json` (D994.1). bisburg.com keeps no earlier set (receive.sh keeps only the tables its two
  releases run): the file goes over with the set, as any other file of it does (deploy/bisburg/follow.py). Readers
  never work anything out: a folder without the file, and with no earlier set beside it, has no earlier set.
* **The format** is this file's VERSION; a new format is a new file name, because bisburg never replaces a file of a
  set it holds (receive.sh), and the reader takes only its own version. v2 (Forge #999, D999.1): a changed row of
  UniqueItems, SetItems, Sets or Runes holds `stats`, each changed property (code/param/min/max) as the game's stat
  lines before and now, rendered here with the item lookup's own renderer (`gamedata.items._block`).

Writes only that one file, never a save. Stdlib only.

    python3 -m pd2save.patchchanges write [<tables folder>]   work out and keep the file of a set (the set in use)
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

from . import patchcheck as pc
from .gamedata import items as GI
from .tables import CLASS_CODES, CLASSES, Tables, load_tables
from .tablesets import TableSets

VERSION = 2   # 2: changed item properties carry their stat lines (D999.1)
FILE = f"patch-changes-v{VERSION}.json"   # patchcheck._files leaves every patch-changes* file out of its file diff

# The page's groups, in its order (the card's own list: runewords, uniques and sets, skills, monsters, cube,
# corruptions and the rest).
GROUPS = (("runewords", "Runewords"), ("uniques-and-sets", "Uniques and sets"), ("skills", "Skills"),
          ("monsters", "Monsters"), ("cube", "Cube recipes"), ("corruptions", "Corruptions"),
          ("other", "Everything else"))
GROUP_KEYS = tuple(k for k, _ in GROUPS)
# Each table's group; a table not named here is "other". CubeMain.txt is split between cube and corruptions.
GROUP_OF = {"Runes.txt": "runewords", "UniqueItems.txt": "uniques-and-sets", "SetItems.txt": "uniques-and-sets",
            "Sets.txt": "uniques-and-sets", "Skills.txt": "skills", "SkillDesc.txt": "skills", "Missiles.txt": "skills",
            "SuperUniques.txt": "monsters"}
TITLES = {"Runes.txt": "Runewords", "UniqueItems.txt": "Unique items", "SetItems.txt": "Set items",
          "Sets.txt": "Set bonuses", "Skills.txt": "Skills", "SkillDesc.txt": "Skill descriptions",
          "Missiles.txt": "Missiles", "MonStats.txt": "Monsters", "MonStats2.txt": "Monster graphics",
          "SuperUniques.txt": "Super uniques", "MonUMod.txt": "Monster modifiers", "MonProp.txt": "Monster properties",
          "MonLvl.txt": "Monster levels", "Armor.txt": "Armor", "Weapons.txt": "Weapons", "Misc.txt": "Other items",
          "MagicPrefix.txt": "Magic prefixes", "MagicSuffix.txt": "Magic suffixes", "AutoMagic.txt": "Automagic",
          "ItemStatCost.txt": "Stats", "Properties.txt": "Properties", "TreasureClassEx.txt": "Treasure classes",
          "Levels.txt": "Areas", "Gems.txt": "Gems", "ItemTypes.txt": "Item types", "Hireling.txt": "Mercenaries",
          "CharStats.txt": "Classes", "Experience.txt": "Experience", "States.txt": "States",
          "breakpoints": "Breakpoints", "cube": "Cube recipes", "corruptions": "Corruption outcomes"}
# A table whose rows are named by a string key in another column than the first (the game's own names).
NAME_COL = {"MonStats.txt": "NameStr", "SuperUniques.txt": "Name", "Levels.txt": "LevelName"}
ITEM_FILES = ("Armor.txt", "Weapons.txt", "Misc.txt")
SPECIAL = {"Runes.txt", "UniqueItems.txt", "SetItems.txt", "Sets.txt", "CubeMain.txt", "MagicPrefix.txt",
           "MagicSuffix.txt", "AutoMagic.txt", *ITEM_FILES}


def _group(fname: str) -> str:
    if fname in GROUP_OF:
        return GROUP_OF[fname]
    return "monsters" if fname.startswith("Mon") else "other"


def _generic(t: Tables, d: Path, fname: str) -> list:
    """(key, name, row) of a table keyed by its first column; the name from NAME_COL's string where it has one."""
    rows = pc._rows(d, fname)
    if not rows:
        return []
    first = next(iter(rows[0]))
    ncol = NAME_COL.get(fname)
    out = []
    for r in rows:
        key = (r.get(first) or "").strip()
        if key:
            out.append((key, (pc._name(t, (r.get(ncol) or "").strip()) if ncol else "") or pc._name(t, key), r))
    return out


def _cube_rows(t: Tables, d: Path) -> list:
    """CubeMain rows that are not corruption outcomes, keyed as patchcheck keys those (description | input 1)."""
    corr = {id(r) for _, _, r in pc._corruption_rows(t)}
    out = []
    for r in t.extra("CubeMain.txt"):
        if id(r) in corr:
            continue
        desc, inp = (r.get("description") or "").strip(), (r.get("input 1") or "").strip()
        if desc or inp:
            out.append((f"{desc} | {inp}", desc or inp, r))
    return out


def _sections(a: Tables, b: Tables, old_dir: Path, new_dir: Path) -> list:
    out = []

    def add(group: str, source: str, old: list, new: list) -> None:
        k = pc._keyed(old, new, cap=None, field_cap=None)
        if source in PROP_FILES and k["changed"]:
            _add_stats(source, a, b, pc._index(old), pc._index(new), k["changed"])
        if any(k["counts"].values()):
            out.append({"group": group, "file": source, "title": TITLES.get(source, source.rsplit(".", 1)[0]), **k})

    add("runewords", "Runes.txt", [x[:3] for x in pc._runewords(a)], [x[:3] for x in pc._runewords(b)])
    for f, rows_a, rows_b in (("UniqueItems.txt", a.uniques, b.uniques), ("SetItems.txt", a.sets, b.sets)):
        add("uniques-and-sets", f, pc._named(a, rows_a, "index"), pc._named(b, rows_b, "index"))
    add("uniques-and-sets", "Sets.txt", pc._named(a, pc._rows(old_dir, "Sets.txt"), "index"),
        pc._named(b, pc._rows(new_dir, "Sets.txt"), "index"))
    add("cube", "cube", _cube_rows(a, old_dir), _cube_rows(b, new_dir))
    add("corruptions", "corruptions", pc._corruption_rows(a), pc._corruption_rows(b))
    for f in ITEM_FILES:   # by item code, named as the tools name the base
        add("other", f, _items_of(a, old_dir, f), _items_of(b, new_dir, f))
    add("other", "MagicPrefix.txt", pc._by_index(a, a.magic_prefixes, "Name", 1), pc._by_index(b, b.magic_prefixes, "Name", 1))
    add("other", "MagicSuffix.txt", pc._by_index(a, a.magic_suffixes, "Name", 1), pc._by_index(b, b.magic_suffixes, "Name", 1))
    add("other", "AutoMagic.txt", pc._by_index(a, a.automagic, "Name"), pc._by_index(b, b.automagic, "Name"))
    names = sorted({p.name for d in (old_dir, new_dir) for p in d.glob("*.txt")} - SPECIAL)
    for f in names:
        add(_group(f), f, _generic(a, old_dir, f), _generic(b, new_dir, f))
    bpa, bpb = pc.breakpoint_table(a), pc.breakpoint_table(b)
    ch = [{"key": k, "name": _bp_name(k), "fields": [["frames", _bp_text(bpa.get(k)), _bp_text(bpb.get(k))]],
           "fields_total": 1} for k in sorted(set(bpa) | set(bpb)) if bpa.get(k) != bpb.get(k)]
    if ch:
        out.append({"group": "other", "file": "breakpoints", "title": TITLES["breakpoints"], "added": [], "removed": [],
                    "changed": ch, "counts": {"added": 0, "removed": 0, "changed": len(ch)}})
    order = {g: i for i, g in enumerate(GROUP_KEYS)}
    return sorted(out, key=lambda s: order[s["group"]])   # stable: the tables' own order within a group


# The tables whose rows hold item properties (code, param, min, max column groups), as the item lookup reads them.
PROP_FILES = ("UniqueItems.txt", "SetItems.txt", "Sets.txt", "Runes.txt")
_SET_BONUS_COLS = [(f"aprop{n}{x}", f"apar{n}{x}", f"amin{n}{x}", f"amax{n}{x}") for n in range(1, 6) for x in "ab"]
NO_LINE = "(shows no line)"


def _prop_cols(source: str) -> list:
    if source == "UniqueItems.txt":
        return GI._U_COLS
    if source == "SetItems.txt":
        return GI._S_COLS + _SET_BONUS_COLS
    if source == "Sets.txt":
        return [c for n in range(2, 6) for c in GI.set_partial_cols(n)] + GI.SET_FULL_COLS
    return GI.RW_COLS


def _ctx(t: Tables, source: str, row: dict, cache: dict):
    """The item lookup's context for a row: a unique's or set item's own base and level (GI._unique, GI._set_item);
    runewords and set bonuses have none (GI._runeword)."""
    col = {"UniqueItems.txt": "code", "SetItems.txt": "item"}.get(source)
    code = (row.get(col) or "").strip() if col else ""
    lvl = GI.num(row.get("lvl", "")) if col else None
    key = (id(t), code, lvl)
    if key not in cache:
        cache[key] = GI._Ctx(t, t.item(code) if code else None, lvl)
    return cache[key]


def _prop_lines(t: Tables, ctx, row: dict, cols: tuple) -> list:
    """One property's stat lines as the item lookup writes them ("+(20-30)% Enhanced Damage"); none for an empty
    property, NO_LINE for one the game shows nothing for."""
    if not (row.get(cols[0]) or "").strip():
        return []
    return GI._block(t, ctx, GI._props(row, [cols]))[0]["lines"] or [NO_LINE]


def _add_stats(source: str, a: Tables, b: Tables, old: dict, new: dict, changed: list) -> None:
    """Each changed row's changed properties (any of its four columns), old and new as stat lines (D999.1)."""
    groups, cache = _prop_cols(source), {}
    for r in changed:
        cols = {f[0] for f in r["fields"]}
        ra, rb = old[r["key"]][1], new[r["key"]][1]
        out = []
        for g in groups:
            if not cols.intersection(g):
                continue
            try:
                lo, ln = _prop_lines(a, _ctx(a, source, ra, cache), ra, g), _prop_lines(b, _ctx(b, source, rb, cache), rb, g)
            except Exception:   # a property the renderer cannot take: the raw columns still show
                continue
            out.append({"prop": g[0], "old": lo, "new": ln})
        if out:
            r["stats"] = out


BP_KIND = {"fcr": "faster cast rate", "fhr": "faster hit recovery", "fbr": "faster block rate", "ias": "attack speed"}


def _bp_name(key: str) -> str:
    """patchcheck.breakpoint_table's "Class kind [weapon class]" as the page says it."""
    parts = key.split(" ")
    if len(parts) >= 2 and parts[1] in BP_KIND:
        return " · ".join([parts[0], BP_KIND[parts[1]]] + ([f"weapon class {' '.join(parts[2:])}"] if parts[2:] else []))
    return key


def _bp_text(v) -> str:
    """A breakpoint table as one line: "0: 15, 9: 14, ..." (from the stat's value: frames); its error as it is."""
    if isinstance(v, list):
        return ", ".join(f"{a}: {b}" for a, b in v)
    return "" if v is None else str(v)


def _items_of(t: Tables, d: Path, fname: str) -> list:
    out = []
    for r in pc._rows(d, fname):
        code = (r.get("code") or "").strip()
        if code:
            out.append((code, t.item_name(code), r))
    return out


def compare(old_dir: str | os.PathLike, new_dir: str | os.PathLike, clock=time.time) -> dict:
    """Every change from the set `old_dir` to `new_dir`, as the file keeps it."""
    old_dir, new_dir = Path(old_dir), Path(new_dir)
    a, b = load_tables(old_dir), load_tables(new_dir)
    return {"v": VERSION, "from": old_dir.name, "to": new_dir.name, "made": int(clock()),
            "sections": _sections(a, b, old_dir, new_dir)}


def earlier_set(tables_dir: str | os.PathLike) -> Path | None:
    """The set in use before `tables_dir` was first put in use (D994.1), from its folder's `active.json` history;
    None when it was never preceded, the earlier set is gone or incomplete, or there is no history (bisburg.com)."""
    d = Path(tables_dir).resolve()
    sets = TableSets(d.parent)
    for h in sets.state().get("history") or []:
        if isinstance(h, dict) and h.get("fingerprint") == d.name:
            prev = h.get("previous")
            try:
                ok = bool(prev) and prev != d.name and sets.complete(prev)
            except Exception:
                ok = False
            return sets.path(prev) if ok else None
    return None


def read(tables_dir: str | os.PathLike) -> dict | None:
    """The kept comparison of this set, or None (no file, another version, or a file of another set)."""
    d = Path(tables_dir).resolve()
    try:
        data = json.loads((d / FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("v") != VERSION or data.get("to") != d.name:
        return None
    return data


def ensure(tables_dir: str | os.PathLike, clock=time.time) -> dict | None:
    """The kept comparison; where there is none yet and the earlier set is beside this one (the save host), it is worked
    out and kept first. None: there is no earlier set to compare with."""
    d = Path(tables_dir).resolve()
    got = read(d)
    if got is not None:
        return got
    prev = earlier_set(d)
    if prev is None:
        return None
    data = compare(prev, d, clock)
    tmp = d / f".{FILE}.{os.getpid()}.tmp"
    try:
        tmp.write_text(json.dumps(data, separators=(",", ":"), sort_keys=True), encoding="utf-8")
        os.replace(tmp, d / FILE)
    except OSError:   # a folder this process may not write: the answer stands, it is only not kept
        tmp.unlink(missing_ok=True)
    return data


def _counts(secs: list) -> dict:
    return {k: sum(s["counts"][k] for s in secs) for k in ("added", "removed", "changed")}


def _page_paths(t: Tables, fname: str) -> dict:
    """A table's row key (as `_sections` keys it) -> the address of the page that row has on the site now, for the
    Patch changes rows' links (D1017.6). Only pages both profiles have; a table with no such pages gives {}."""
    from .gamedata import areapages as AP, basepages as BP, dropfinder as DF, runewords as RW, skillpages as SP
    if fname == "Runes.txt":
        out = {}
        for g in RW.runewords(t)["runewords"]:
            for v in g["versions"]:
                key = (t.runes[v["row"]].get("Name") or "").strip()
                if key:
                    out.setdefault(key, f"/runewords/{g['slug']}")
        return out
    if fname in ("UniqueItems.txt", "SetItems.txt"):
        kind, rows = ("unique", t.uniques) if fname == "UniqueItems.txt" else ("set", t.sets)
        return {(rows[e["row"]].get("index") or "").strip(): f"/drops/item/{e['slug']}"
                for e in DF.index(t)["items"] if e["kind"] == kind and 0 <= e["row"] < len(rows)}
    if fname in ("Weapons.txt", "Armor.txt"):
        return {c: f"/bases/{s}" for c, s in BP.slugs(t).items()}
    if fname == "Misc.txt":   # runes, gems and the rest the drop finder lists
        return {e["code"]: f"/drops/item/{e['slug']}" for e in DF.index(t)["items"]
                if e["kind"] in ("rune", "other") and e.get("code")}
    if fname == "Skills.txt":
        sl = SP.slugs(t)
        return {(r.get("skill") or "").strip(): f"/skills/{sl[sid]}" for sid, r in t.skills.items() if sid in sl}
    if fname in ("MonStats.txt", "SuperUniques.txt"):
        kinds = ("monster", "boss") if fname == "MonStats.txt" else ("superunique",)
        return {str(e["id"]).lower(): f"/drops/monster/{e['slug']}" for e in DF.index(t)["sources"]
                if e.get("kind") in kinds and e.get("id")}
    if fname == "Levels.txt":
        return {e["key"]: f"/areas/{e['slug']}" for e in AP.index(t)["areas"] if e.get("key")}
    return {}


LOWER_KEYS = ("MonStats.txt", "SuperUniques.txt")   # the drop finder keys monsters by lower-case id


def link_rows(t: Tables, sections: list) -> list:
    """Each changed or added row of these sections, with `page`: the address of its own page where it has one
    (D1017.6). The rows a set took out have none. Worked out on a group's read from the tables in use, so the kept
    comparison (FILE) is unchanged."""
    out = []
    for s in sections:
        paths = _page_paths(t, s.get("file") or "")
        if not paths:
            out.append(s)
            continue
        s = dict(s)
        for kind in ("changed", "added"):
            rows = []
            for r in s.get(kind) or []:
                key = str(r.get("key") or "")
                p = paths.get(key.lower() if s["file"] in LOWER_KEYS else key)
                rows.append({**r, "page": p} if p else r)
            s[kind] = rows
        out.append(s)
    return out


# The tables whose rows a class filter can keep (D1200.2), and which class each row is for, worked out on a group's
# read from the tables in use (as `link_rows`), so the kept comparison (FILE) is unchanged.
SKILL_MISSILE_COLS = ("srvmissile", "srvmissilea", "srvmissileb", "srvmissilec", "cltmissile", "cltmissilea",
                      "cltmissileb", "cltmissilec", "cltmissiled")
ITEM_STAT_FILES = ("UniqueItems.txt", "SetItems.txt", "Sets.txt", "Runes.txt")


def _skill_classes(t: Tables, fname: str) -> dict:
    """Skills, SkillDesc and Missiles rows by key -> the class codes whose Skills.txt rows (charclass) are, name or
    use them: a skill by its `skill`, a description by `skilldesc`, a missile by the srv/clt missile columns."""
    out: dict = {}
    for r in t.skills.values():
        code = (r.get("charclass") or "").strip()
        if code not in CLASS_CODES:
            continue
        cols = {"Skills.txt": ("skill",), "SkillDesc.txt": ("skilldesc",), "Missiles.txt": SKILL_MISSILE_COLS}[fname]
        for c in cols:
            k = (r.get(c) or "").strip()
            if k:
                out.setdefault(k, set()).add(code)
    return out


def _item_skill_classes(t: Tables) -> tuple:
    """The stat search's rows (D992.1) -> the classes each gives skills to: a +skills stat of the class, a tree or a
    skill of it (classpages.stat_scope, the class pages' rule, D1086.2) and a chance-to-cast or charged skill of it
    (`c`, D1002.1). By page (uniques, set items, runewords) and by set name (a set's own bonuses)."""
    from .gamedata import classpages as CP, statsearch as SS
    by_page: dict = {}
    by_set: dict = {}
    for r in SS.cached(t)["rows"]:
        got = set()
        for key in r.get("s") or ():
            sid_s, _, param_s = key.partition(":")
            if not param_s or not sid_s.isdigit() or not param_s.isdigit():
                continue
            sd = t.stats_by_id.get(int(sid_s))
            sc = CP.stat_scope(t, sd, int(param_s)) if sd is not None else None
            if sc is not None:
                got.add(CLASS_CODES[sc[0]])
        for c in r.get("c") or ():
            code = (t.skills.get(c[0]) or {}).get("charclass", "").strip()
            if code in CLASS_CODES:
                got.add(code)
        if not got:
            continue
        if r.get("k") == "bonus" and r.get("d") == "Set":   # a set's own partial or full bonus (Sets.txt)
            by_set.setdefault(str(r.get("n") or ""), set()).update(got)
        elif r.get("p"):
            by_page.setdefault(str(r["p"]), set()).update(got)
    return by_page, by_set


def _wear_of(t: Tables, fname: str) -> dict:
    """A unique's or set item's key (`index`) -> the class only whose characters may wear its base (forge.wear_class,
    D1096.6, D1100.1); bases by their code in `_row_classes`."""
    from . import forge
    rows, col = (t.uniques, "code") if fname == "UniqueItems.txt" else (t.sets, "item")
    out, seen = {}, {}
    for r in rows:
        k, code = (r.get("index") or "").strip(), (r.get(col) or "").strip()
        if not k:
            continue
        seen[k] = seen.get(k, 0) + 1   # rows of one index are "<index> #2" ... as patchcheck._keyed keys them
        if code:
            out[k if seen[k] == 1 else f"{k} #{seen[k]}"] = forge.wear_class(t, code)
    return out


def class_rows(t: Tables, sections: list) -> list:
    """Each changed or added row of these sections with `cls`, the class codes it is for, where it is for some
    (D1200.2): a class's skills (and their descriptions and missiles), its own row of CharStats and its breakpoints,
    a base only it may wear, a unique or set item on such a base, and an item (unique, set item, set, runeword) that
    gives its skills. The rows a set took out have none. Run after `link_rows` (an item's skills are found by its page)."""
    from . import forge
    items = None
    out = []
    for s in sections:
        f = s.get("file") or ""
        if f in ("Skills.txt", "SkillDesc.txt", "Missiles.txt"):
            known = _skill_classes(t, f)
            of = lambda r, known=known: known.get(str(r.get("key") or ""), set())
        elif f in ITEM_FILES:
            of = lambda r: {c} if (c := forge.wear_class(t, str(r.get("key") or "").strip())) else set()
        elif f == "CharStats.txt":
            of = lambda r: {CLASS_CODES[CLASSES.index(k)]} if (k := str(r.get("key") or "")) in CLASSES else set()
        elif f == "breakpoints":
            of = lambda r: {CLASS_CODES[i] for i, n in enumerate(CLASSES) if str(r.get("key") or "").startswith(n + " ")}
        elif f in ITEM_STAT_FILES:
            if items is None:
                items = _item_skill_classes(t)
            wear = _wear_of(t, f) if f in ("UniqueItems.txt", "SetItems.txt") else {}

            def of(r, wear=wear, f=f):
                got = set(items[0].get(str(r.get("page") or ""), ()))
                if f == "Sets.txt":
                    got |= items[1].get(str(r.get("name") or ""), set()) | items[1].get(str(r.get("key") or ""), set())
                if wear.get(str(r.get("key") or "")):
                    got.add(wear[str(r["key"])])
                return got
        else:
            out.append(s)
            continue
        s = dict(s)
        for kind in ("changed", "added"):
            rows = []
            for r in s.get(kind) or []:
                got = of(r)
                rows.append({**r, "cls": [c for c in CLASS_CODES if c in got]} if got else r)
            s[kind] = rows
        out.append(s)
    return out


def page(tables_dir: str | os.PathLike, group: str | None = None) -> dict:
    """The page's answer: whether there is an earlier set, each group's counts and tables; with `group`, that group's
    every change. A group the comparison has nothing in answers with empty sections."""
    if group is not None and group not in GROUP_KEYS:
        raise ValueError(f"no group {str(group)[:30]!r}")
    data = ensure(tables_dir)
    out: dict = {"groups_all": [{"key": k, "name": n} for k, n in GROUPS], "earlier": data is not None}
    if data is None:
        return out
    secs = data.get("sections") or []
    out.update({"from": data.get("from"), "to": data.get("to"), "made": data.get("made")})
    out["groups"] = [{"key": k, "name": n, "counts": _counts([s for s in secs if s["group"] == k]),
                      "tables": [{"file": s["file"], "title": s["title"], "counts": s["counts"]}
                                 for s in secs if s["group"] == k]} for k, n in GROUPS]
    out["counts"] = _counts(secs)
    if group is not None:
        out["group"] = {"key": group, "name": dict(GROUPS)[group], "sections": [s for s in secs if s["group"] == group]}
    return out


def main(argv: list[str]) -> int:
    if not argv or argv[0] != "write" or len(argv) > 2:
        print(__doc__.strip().splitlines()[-1].strip(), file=sys.stderr)
        return 2
    if len(argv) == 2:
        d = Path(argv[1])
    else:
        from .ops import SaveManager
        d = Path(str(SaveManager.from_config().tables.source or ""))
    had = read(d) is not None
    data = ensure(d)
    if data is None:
        print(f"patch changes: tables {d.resolve().name} have no earlier set")
    else:
        n = _counts(data["sections"])
        print(f"patch changes: tables {data['from']} -> {data['to']}: {n['changed']} changed, {n['added']} added, "
              f"{n['removed']} removed rows ({'kept already' if had else 'written'})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
