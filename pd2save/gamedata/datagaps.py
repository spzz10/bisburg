"""The public pages' data-gap report (Forge card #1323, D1323.5): the rows whose page shows a field empty, each with
why the tables leave it empty, or with no reason when they do have the data (a gap the page should fill).

A check walks every row of one kind of page, as its index answer lists them:

- `items_without_a_class`: the drop finder's items no treasure class holds, by name or as an automatic class's base
  (`treasureclasses.links`): their pages have no "from treasure class" line.
- `sources_without_a_place`: the drop finder's sources with no area, map, map tier or map event in any difficulty:
  their rows on the item pages have an empty Area cell.
- `areas_without_monsters`: the area pages (an area level in some difficulty) that list no monster.
- `classes_without_entries`: the treasure class pages that hold nothing.
- `maps_without_a_boss`: the map pages that name no boss.
- `runewords_without_a_base`: the runeword pages with no base to make them in.

`report(t)` runs them all, in about a second. `report(t, full=True)` adds `items_without_a_source` (every item ranked
in each difficulty as its page ranks it, a few minutes; `--jobs`). A gap whose `why` is None is one the tables could
fill: `unexplained(report)` lists them, and pd2save/tests/test_datagaps.py fails on any.

    python3 -m pd2save.gamedata.datagaps [--tables DIR] [--full] [--jobs N] [--json]

Read-only and pure, like drops.py. Stdlib only.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

from ..tables import Tables
from .common import DIFFICULTIES, num
from . import areapages as AP
from . import dropfinder as DF
from . import mappages as MP
from . import monsters as mo
from . import runewords as RW
from . import treasureclasses as TC

# why a row is empty, each a fact of the tables or of a decision that read the game's code
WHY = {
    "no_class": "no treasure class names it or its base, and no automatic class holds its base (what drops it, if "
                "anything, is PD2's code: `items_without_a_source`)",
    "nothing_holds": "no treasure class names it or its base, and no automatic class holds its base: nothing drops it",
    "quest": "a quest item: the quest gives it, no treasure class drops it (ItemDef.quest)",
    "unplaced": "neither a level preset nor the game's code places this super unique (D880.3)",
    "as_superunique": "the level presets and code that place its class make the super unique of that class, which "
                      "has the area; this MonStats row stands nowhere by itself (D867.1, D1347.7)",
    "spawned_by_nothing": "no level preset, spawn list or code of the game places or spawns it (D1347.7)",
    "minion_of_unplaced": "the minion of a boss that nothing places (D1347.6, D1347.7)",
    "event_anywhere": "a map event spawns it in whichever map area the event runs in: no fixed area (D1347.7)",
    "map_spawner_only": "only PD2's random boss spawner makes it, on map levels after a map Dark Wanderer dies, which "
                        "the drop finder does not count (D887.2, D1347.7)",
    "nummon_0": "its Levels.txt row has NumMon 0: nothing of its lists spawns (D920.1)",
    "no_list": "its Levels.txt row lists no monster",
    "empty_row": "its TreasureClassEx row names nothing",
    "names_nothing_known": "its TreasureClassEx row names no class or item that exists",
    "script_map": "a map whose level script places its monsters (D841.1): no boss preset",
    "uber_only": "its level is above every unique's and set item's that a source drops: an uber exclusive, which "
                 "the drop finder ranks only at an uber difficulty",
    "unused_class": "only classes nothing drops hold it",
}

# Drop sources the game's code does not place (D1347.7): kept with the drop finder, whose rankings leave out the ones
# nothing spawns (D1397.1)
UNPLACED_BOSSES = DF.UNPLACED_BOSSES

# Map levels whose monsters PD2's level script places itself, so no boss preset becomes the map's boss (D841.1: the
# Outer Void Map; its fixed map event is 33, D1185)
SCRIPT_MAPS = (180,)

CHECKS = ("items_without_a_class", "sources_without_a_place", "areas_without_monsters", "classes_without_entries",
          "maps_without_a_boss", "runewords_without_a_base")


def _gap(name: str, page: str, why: str | None) -> dict:
    return {"name": name, "page": page, "why": why}


def _classes(t: Tables, e: dict) -> list[str]:
    """The treasure classes that hold a drop finder item: by its own slug, and a unique's or set item's by its base
    too (a ring or an amulet is named, not in an automatic class)."""
    held = TC.links(t)["items"]
    keys = [e["slug"]]
    if e["kind"] in ("unique", "set"):
        keys.append(DF.item_slug(t, e["code"]))
    return [c for k in keys if k for h in [held.get(k) or {}] for c in (h.get("named") or []) + (h.get("auto") or [])]


def items_without_a_class(t: Tables) -> dict:
    ix = DF._index(t)
    gaps = []
    for e in ix.items:
        if _classes(t, e):
            continue
        it = t.item(e["code"])
        gaps.append(_gap(e["name"], f"/drops/item/{e['slug']}", "quest" if it is not None and it.quest else "no_class"))
    return {"rows": len(ix.items), "gaps": gaps}


_placed = DF.placed


def sources_without_a_place(t: Tables) -> dict:
    ix = DF._index(t)
    unplaced = set(ix.unplaced)
    placed_classes = {str(e.get("class") or "").lower() for e in ix.sources
                      if e["kind"] == "superunique" and any((e.get("areas") or {}).values())}
    unplaced_bosses = {str(e["id"]).lower() for e in ix.sources if e["kind"] == "boss" and not _placed(e)}
    minions_of_unplaced = {m.get(f"minion{i}", "").strip().lower() for m in DF._data(t).monstats
                           if m.get("Id", "").strip().lower() in unplaced_bosses for i in (1, 2)} - {""}
    gaps = []
    for e in ix.sources:
        if _placed(e):
            continue
        why = ("unplaced" if e["kind"] == "superunique" and e["name"] in unplaced else
               UNPLACED_BOSSES.get(str(e["id"]).lower()) or
               ("as_superunique" if e["kind"] == "boss" and str(e["id"]).lower() in placed_classes else
                "minion_of_unplaced" if e["kind"] == "boss" and str(e["id"]).lower() in minions_of_unplaced else None))
        gaps.append(_gap(e["name"], f"/drops/monster/{e['slug']}", why))
    return {"rows": len(ix.sources), "gaps": gaps}


def areas_without_monsters(t: Tables) -> dict:
    rows = AP._index(t)
    gaps = []
    for e in rows:
        if e["monster_count"]:
            continue
        r = e["_r"]
        why = ("nummon_0" if not mo.spawns_from_list(r) else
               "no_list" if not any(mo._list(r, p) for p in ("mon", "nmon", "umon")) else None)
        gaps.append(_gap(e["name"], AP.path_of(e["slug"]), why))
    return {"rows": len(rows), "gaps": gaps}


def classes_without_entries(t: Tables) -> dict:
    classes = TC.index(t)["classes"]
    rows = {r.get("Treasure Class", "").strip(): r for r in t.extra("TreasureClassEx.txt")}
    gaps = []
    for c in classes:
        if c.get("entries"):
            continue
        r = rows.get(c["name"]) or {}
        named = [r.get(f"Item{i}", "").strip() for i in range(1, 11) if r.get(f"Item{i}", "").strip()]
        why = ("empty_row" if not named else
               "names_nothing_known" if not any(n in rows or t.item(n) is not None for n in named) else None)
        gaps.append(_gap(c["name"], f"/drops/tc/{c['slug']}", why))
    return {"rows": len(classes), "gaps": gaps}


def maps_without_a_boss(t: Tables) -> dict:
    maps = MP.index(t)["maps"]
    gaps = []
    for m in maps:
        if m.get("bosses"):
            continue
        why = "script_map" if m["id"] in SCRIPT_MAPS else None
        gaps.append(_gap(m["name"], f"/maps/{m['slug']}", why))
    return {"rows": len(maps), "gaps": gaps}


def runewords_without_a_base(t: Tables) -> dict:
    groups = RW.runewords(t)["runewords"]
    gaps = [_gap(g["name"], f"/runewords/{g['slug']}", None) for g in groups
            if not any(v["bases"] for v in g["versions"])]
    return {"rows": len(groups), "gaps": gaps}


# ---------------------------------------------------------------- the full check: every item ranked
_T: Tables | None = None


def _dropped(e: dict) -> tuple[dict, bool]:
    return e, any(DF.rank(_T, e["slug"], difficulty=d, top=1).get("sources_that_drop_it")
                  for d in reversed(DIFFICULTIES))


def items_without_a_source(t: Tables, jobs: int = 1) -> dict:
    """The drop finder's items no source drops in any difficulty (each ranked as its page ranks it, 0 MF, one
    player), each with why: no class holds it, a quest item, an uber exclusive, or only unused classes hold it."""
    global _T
    _T = t
    ix = DF._index(t)
    if jobs > 1:
        import multiprocessing
        with multiprocessing.get_context("fork").Pool(jobs) as pool:
            ranked = list(pool.imap(_dropped, ix.items, chunksize=8))
    else:
        ranked = list(map(_dropped, ix.items))
    got = [e for e, dropped in ranked if not dropped]
    # the highest level (UniqueItems / SetItems lvl) of a unique or set item some source drops: one above it is
    # an uber exclusive, which only an uber difficulty's monsters reach
    top = max((int(e.get("level") or 0) for e, dropped in ranked if dropped and e["kind"] in ("unique", "set")),
              default=0)
    used = {c["slug"] for c in TC.index(t)["classes"] if c.get("used")}
    gaps = []
    for e in got:
        it = t.item(e["code"])
        classes = _classes(t, e)
        why = ("quest" if it is not None and it.quest else "nothing_holds" if not classes else
               "unused_class" if not set(classes) & used else
               "uber_only" if e["kind"] in ("unique", "set") and int(e.get("level") or 0) > top else None)
        gaps.append(_gap(e["name"], f"/drops/item/{e['slug']}", why))
    return {"rows": len(ix.items), "gaps": gaps}


def report(t: Tables, full: bool = False, jobs: int = 1) -> dict:
    out = {name: globals()[name](t) for name in CHECKS}
    if full:
        out["items_without_a_source"] = items_without_a_source(t, jobs)
    return out


def unexplained(rep: dict) -> list[str]:
    return [f"{name}: {g['name']} ({g['page']})" for name, c in rep.items() for g in c["gaps"] if g["why"] is None]


def text(rep: dict) -> str:
    lines = []
    for name, c in rep.items():
        n = len(c["gaps"])
        lines.append(f"{name}: {n} of {c['rows']} rows")
        by: dict = {}
        for g in c["gaps"]:
            by.setdefault(g["why"], []).append(g["name"])
        for why, names in sorted(by.items(), key=lambda kv: (kv[0] is not None, -len(kv[1]))):
            shown = ", ".join(names[:8]) + (f" and {len(names) - 8} more" if len(names) > 8 else "")
            lines.append(f"  {len(names)} {'NOT EXPLAINED: the tables may have it' if why is None else WHY[why]}: "
                         f"{shown}")
    left = unexplained(rep)
    lines.append(f"{len(left)} gaps the tables could fill" if left else "No gap the tables could fill.")
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python3 -m pd2save.gamedata.datagaps")
    ap.add_argument("--tables", help="a tables folder (default: the tests' tables, PD2_TEST_TABLES or the fixture)")
    ap.add_argument("--full", action="store_true", help="rank every item in each difficulty too (minutes)")
    ap.add_argument("--jobs", type=int, default=max(1, min(8, (os.cpu_count() or 2) // 2)))
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    from ..tables import load_tables
    d = a.tables or os.environ.get("PD2_TEST_TABLES") or str(Path(__file__).parents[1] / "tests" / "fixtures" / "tables_s14")
    start = time.time()
    rep = report(load_tables(d), full=a.full, jobs=a.jobs)
    print(json.dumps(rep, indent=1) if a.json else text(rep) + f"\n({time.time() - start:.0f} s, {d})")
    return 1 if unexplained(rep) else 0


if __name__ == "__main__":
    sys.exit(main())
