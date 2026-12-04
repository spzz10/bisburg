"""The items each map page is the single best drop source for (Forge card #918, D918.1-D918.4).

Every item the drop finder knows is ranked as its item page ranks it (`dropfinder._ranking`: Hell, 0 magic find,
one player, every source the game spawns), and the ranking's best row is the item's best source. When that row is
better than the next one and stands in a map (a monster of a map level's list, a super unique a map level places,
a boss that stands in a map), the map's page lists the item (D918.1). Ranking every item takes minutes (a unique
or set item costs about 2.5 s on the dev server), far more than one page read may spend, so it is done ahead of time, once
per table set, by

    python3 -m pd2save.gamedata.bestsources build [--tables DIR] [--jobs N]

which writes `best_sources/<digest>.json` beside this file: the digest of the table files the rankings read
(DIGEST_FILES), so a page finds the list of exactly the tables it runs on, and says so when there is none (D918.2).
`check` says whether the list of a table set is there and was built with this code.

Read-only and pure, like drops.py. Stdlib only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from pathlib import Path

from ..tables import Tables, shared_base
from .common import DIFF_SUFFIX, num
from . import drops as D
from . import dropfinder as DF

DIR = Path(__file__).parent / "best_sources"
VERSION = 3            # 2: each unique and set item's first row too (`first`, D1174.1); 3: and its first row in
#                        the normal game (`first_game`, dropfinder.in_game, D1487.1)
DIFF, MF, PLAYERS = 2, 0, 1          # the drop finder's default ranking: Hell, 0 MF, one player (D854.1)
# The table files a ranking reads (drops.py, dropfinder.py, monsters.py and the Tables they use): their bytes make
# the digest a list is filed under. A file a set lacks counts as missing, so a set with it is another set.
DIGEST_FILES = ("Armor.txt", "Weapons.txt", "Misc.txt", "ItemTypes.txt", "ItemRatio.txt", "ItemStatCost.txt",
                "Properties.txt", "UniqueItems.txt", "SetItems.txt", "Sets.txt", "TreasureClassEx.txt",
                "MonStats.txt", "MonLvl.txt", "MonProp.txt", "MonUMod.txt", "SuperUniques.txt", "Levels.txt",
                "DifficultyLevels.txt", "Missiles.txt", "Skills.txt", "CubeMain.txt")
# The code the lists come from: `check` says when a list was built with other code (D918.3).
CODE_FILES = ("drops.py", "dropfinder.py", "monsters.py", "common.py", "superunique_areas.py", "bestsources.py")
MAP_LEVELS = frozenset(lid for areas in D.MAP_TIERS.values() for lid in areas)
ORDER = {k: i for i, k in enumerate(DF.CATEGORIES)}
TIE_KEPT = 6            # rows outside the maps an item keeps of a tie for its best chance (the page names them)
TIE_PLACES = 10         # more places than this reach an item's best chance: it is not "best" anywhere (D918.1)
FIRST_KINDS = ("unique", "set")   # the items whose ranking's first row is kept for the index pages (D1174.1)


def digest(t: Tables) -> str | None:
    """The digest of `t`'s table files (DIGEST_FILES), kept on the tables; None for tables with no folder."""
    t = shared_base(t)   # D983.1
    if "_best_digest" in t.__dict__:
        return t.__dict__["_best_digest"]
    out = None
    if t.source and Path(t.source).is_dir():
        h = hashlib.sha256()
        for name in DIGEST_FILES:
            p = Path(t.source) / name
            h.update(f"{name}\0{hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else '-'}\n".encode())
        out = h.hexdigest()[:16]
    t.__dict__["_best_digest"] = out
    return out


def code_digest() -> str:
    h = hashlib.sha256()
    for name in CODE_FILES:
        h.update(name.encode() + b"\0" + (Path(__file__).parent / name).read_bytes())
    return h.hexdigest()[:16]


def item_keys(ix) -> list[str]:
    """Each finder item (ix.items order) by what the tables call it, not by its shown name (string tables differ
    between sets): "unique:Rainbow Facet", a repeat of the same row name numbered in table order ("#2")."""
    keys = ix.__dict__.get("_best_keys")
    if keys is None:
        seen: dict = {}
        keys = []
        for e in ix.items:
            k = f"{e['kind']}:{e['key']}"
            seen[k] = seen.get(k, 0) + 1
            keys.append(k if seen[k] == 1 else f"{k}#{seen[k]}")
        ix.__dict__["_best_keys"] = keys
    return keys


# ---- one item ----------------------------------------------------------------------------------

def _no_packs(ix, lid: int) -> bool:
    r = ix.d.__dict__.get("_best_levels")
    if r is None:
        r = ix.d.__dict__["_best_levels"] = {num(x.get("Id", "")): x for x in ix.d.levels}
    row = r.get(lid)
    return row is not None and not num(row.get(f"MonUMax{DIFF_SUFFIX[DIFF]}", ""))


def _possible(ix, g: dict) -> bool:
    """A ranking row that can happen: a map level with no champion or unique packs has only normal monsters
    (Levels.txt MonUMax(H) 0, as the map pages count it, D906.3)."""
    return not (g["kind"] == "monster" and g.get("monster_kind") != "normal" and g["area"]["id"] in MAP_LEVELS
                and _no_packs(ix, g["area"]["id"]))


def _places(g: dict) -> list[int]:
    if g["kind"] == "monster":
        return [g["area"]["id"]]       # a super unique with no area (the game's code places it) stands in none
    if g["kind"] == "superunique":
        return [a["id"] for a in g.get("areas") or ([g["area"]] if g.get("area") else [])]
    return [m["id"] for m in g.get("maps") or []]


def _row(ix, g: dict) -> dict:
    out = {"kill": g["kind"], "sources": [[ix.source_by_slug[s["slug"]]["kind"], ix.source_by_slug[s["slug"]]["id"]]
                                          for s in g["sources"]], "places": _places(g)}
    if g.get("monster_kind"):
        out["monster_kind"] = g["monster_kind"]
    if g.get("map_event"):
        out["map_event"] = g["map_event"]
    return out


def _first(ix, g: dict) -> dict:
    """The ranking's first row by the tables' ids (D1174.1): what `first_places` needs to write it again with the
    names of the tables it runs on (the fixture has no string tables and shares the live set's digest)."""
    out = {"kill": g["kind"], "sources": [[ix.source_by_slug[s["slug"]]["kind"], ix.source_by_slug[s["slug"]]["id"]]
                                          for s in g["sources"]],
           "chance": {k: g["chance"][k] for k in ("probability", "one_in", "fraction") if k in g["chance"]}}
    if g.get("area"):
        out["area"] = g["area"]["id"]
    for k in ("monster_kind", "map_tier", "map_tiers"):
        if g.get(k):
            out[k] = g[k]
    return out


def best(t: Tables, slug: str) -> dict:
    """One finder item's best chance per kill as its ranking gives it, and every row that reaches it (a tie):
    {"chance", "rows": [{kill, sources, places, monster_kind?, map_event?}], "tied": rows reaching it, "maps": the
    map levels among their places}. Of a long tie only the rows in a map and the first others are kept
    (TIE_KEPT)."""
    ix = DF._index(t)
    return _best(ix, DF._ranking(t, slug, DIFF, MF, PLAYERS)["rows"])


def best_and_first(t: Tables, slug: str) -> dict:
    """`best`, and for a unique or set item also `first`: the ranking's own first row (`_first`; None: no source
    drops it), as its drop finder page shows it, before `_possible` drops any row (D1174.1), and `first_game`: its
    first row in the normal game (dropfinder.in_game), the first row of its page with ?source=game (D1487.1). One
    ranking for all three."""
    ix = DF._index(t)
    ranked = DF._ranking(t, slug, DIFF, MF, PLAYERS)["rows"]
    if ix.targets[slug].kind in FIRST_KINDS:
        game = next((g for g in ranked if DF.in_game(g)), None)
        return {**_best(ix, ranked), "first": _first(ix, ranked[0]) if ranked else None,
                "first_game": _first(ix, game) if game else None}
    return _best(ix, ranked)


def _best(ix, ranked: list) -> dict:
    rows = [g for g in ranked if _possible(ix, g)]
    if not rows:
        return {"maps": []}
    key = DF._key({"chance": rows[0]["chance"]})
    top = [_row(ix, g) for g in rows if DF._key({"chance": g["chance"]}) == key]
    places = {("area", lid) for r in top for lid in r["places"]} | \
        {("source", tuple(map(tuple, r["sources"]))) for r in top if not r["places"]}
    if len(places) > TIE_PLACES:
        return {"maps": [], "spread": len(places)}
    kept, other = [], 0
    for r in top:
        in_map = any(lid in MAP_LEVELS for lid in r["places"])
        if in_map or other < TIE_KEPT:
            kept.append(r)
            other += not in_map
    ch = rows[0]["chance"]
    maps = sorted({lid for r in kept for lid in r["places"] if lid in MAP_LEVELS})
    return {"chance": {k: ch[k] for k in ("probability", "one_in", "fraction") if k in ch}, "rows": kept,
            "tied": len(top), "places": len(places), "maps": maps}


# ---- the build ---------------------------------------------------------------------------------

_T = None


def _work(args):
    part, jobs = args
    ix = DF._index(_T)
    out = {}
    for i, (e, key) in enumerate(zip(ix.items, item_keys(ix))):
        if i % jobs == part:
            out[key] = best_and_first(_T, e["slug"])
    return out


def build(t: Tables, jobs: int = 1, log=None) -> dict:
    """Every finder item's best source, inverted to map level -> items (D918.1)."""
    global _T
    start = time.time()
    ix = DF._index(t)
    keys = item_keys(ix)
    _T = t
    if jobs > 1:
        import multiprocessing
        with multiprocessing.get_context("fork").Pool(jobs) as pool:
            got: dict = {}
            for part in pool.imap_unordered(_work, [(p, jobs) for p in range(jobs)]):
                got.update(part)
    else:
        got = _work((0, 1))
    kind_of = {k: e["kind"] for k, e in zip(keys, ix.items)}
    kept: dict = {}
    maps: dict = {}
    first = {k: got[k].pop("first") for k in keys if "first" in got[k]}   # D1174.1
    first_game = {k: got[k].pop("first_game") for k in keys if "first_game" in got[k]}   # D1487.1
    counts = {"in_a_map": 0, "only_in_a_map": 0, "elsewhere": 0, "many_places": 0, "nowhere": 0}
    for key in keys:
        b = got[key]
        if "spread" in b:
            counts["many_places"] += 1
            continue
        if "chance" not in b:
            counts["nowhere"] += 1
            continue
        if not b["maps"]:
            counts["elsewhere"] += 1
            continue
        counts["in_a_map"] += 1
        counts["only_in_a_map"] += b["places"] == 1
        kept[key] = b
        for lid in b["maps"]:
            maps.setdefault(str(lid), []).append(key)
    for ks in maps.values():
        ks.sort(key=lambda k: (ORDER[kind_of[k]], -kept[k]["chance"]["probability"], k))
    if log:
        log(f"{len(keys)} items ranked in {time.time() - start:.0f} s with {jobs} jobs: {counts}")
    return {"version": VERSION, "tables": digest(t), "code": code_digest(),
            "inputs": {"difficulty": DF.DIFFICULTIES[DIFF], "mf": MF, "players": PLAYERS},
            "items": len(keys), "counts": counts, "best": {k: kept[k] for k in sorted(kept)},
            "maps": {k: maps[k] for k in sorted(maps, key=int)}, "first": {k: first[k] for k in sorted(first)},
            "first_game": {k: first_game[k] for k in sorted(first_game)}}


def path_for(fp: str) -> Path:
    return DIR / f"{fp}.json"


def write(data: dict) -> Path:
    DIR.mkdir(exist_ok=True)
    p = path_for(data["tables"])
    tmp = p.with_suffix(".tmp")
    def dump(v):
        return json.dumps(v, sort_keys=True, separators=(",", ":"))
    head = {k: v for k, v in data.items() if k not in ("best", "maps", "first", "first_game")}
    lines = [dump(head)[:-1] + ',"best":{']
    lines += [f"{dump(k)}:{dump(v)}," for k, v in data["best"].items()]
    lines[-1] = lines[-1].rstrip(",") if data["best"] else lines[-1]
    lines.append('},"maps":{')
    lines += [f"{dump(k)}:{dump(v)}," for k, v in data["maps"].items()]
    lines[-1] = lines[-1].rstrip(",") if data["maps"] else lines[-1]
    for part in ("first", "first_game"):
        if part in data:
            lines.append('},' + dump(part) + ':{')
            lines += [f"{dump(k)}:{dump(v)}," for k, v in data[part].items()]
            lines[-1] = lines[-1].rstrip(",") if data[part] else lines[-1]
    lines.append("}}")
    text = "\n".join(lines) + "\n"
    if json.loads(text) != json.loads(dump(data)):
        raise AssertionError("the list did not write back as built")
    tmp.write_text(text)
    os.replace(tmp, p)
    return p


# ---- the page ----------------------------------------------------------------------------------

_LOADED: dict = {}


def load(t: Tables) -> dict | None:
    """The list filed for `t`'s tables, read once a process; None when none was built for them."""
    fp = digest(t)
    if fp is None:
        return None
    if fp not in _LOADED:
        p = path_for(fp)
        data = json.loads(p.read_text()) if p.is_file() else None
        _LOADED[fp] = data if data and data.get("version") == VERSION and data.get("tables") == fp else None
    return _LOADED[fp]


def for_map(t: Tables, lid: int) -> list | None:
    """The items whose best chance per kill is reached in map level `lid`, as a page shows them: [{item, chance,
    sources (the kills here), monster_kind?, only (no other place reaches it), maps (other map levels that do),
    elsewhere (other places that do: area or source names), more (tied places not named)}]; None when no list was
    built for these tables."""
    data = load(t)
    if data is None:
        return None
    ix = DF._index(t)
    items = ix.__dict__.get("_best_items")
    if items is None:
        items = ix.__dict__["_best_items"] = dict(zip(item_keys(ix), ix.items))
        ix.__dict__["_best_sources"] = {(e["kind"], e["id"]): e for e in ix.sources}
        ix.__dict__["_best_levels_by_id"] = {num(r.get("Id", "")): r for r in ix.d.levels}
    sources, levels = ix.__dict__["_best_sources"], ix.__dict__["_best_levels_by_id"]

    def src(rows):
        keys = dict.fromkeys(tuple(s) for r in rows for s in r["sources"])
        return [sources[k] for k in keys if k in sources]

    out = []
    for key in data["maps"].get(str(lid), ()):
        e, b = items.get(key), data["best"].get(key)
        if e is None or b is None:
            continue
        here = [r for r in b["rows"] if lid in r["places"]]
        rest = [r for r in b["rows"] if lid not in r["places"]]
        maps = sorted({m for r in b["rows"] for m in r["places"] if m in MAP_LEVELS and m != lid})
        elsewhere: list = []
        for r in rest:
            outside = [m for m in r["places"] if m not in MAP_LEVELS]
            if outside:            # a monster or super unique of another area
                names = [D._area_label(t, levels[m]) for m in outside if m in levels]
            elif not r["places"]:  # a boss that stands in no map: an act, uber or event boss
                names = [s["name"] for s in src([r])]
            else:                  # only other map levels: named in `maps`
                names = []
            elsewhere += [n for n in names if n not in elsewhere]
        for r in here:     # a super unique that also stands outside the maps
            for m in r["places"]:
                if m not in MAP_LEVELS and m in levels and D._area_label(t, levels[m]) not in elsewhere:
                    elsewhere.append(D._area_label(t, levels[m]))
        row = {"item": {"slug": e["slug"], "name": e["name"], "kind": e["kind"]},
               "chance": {**b["chance"], "text": DF.shown(b["chance"])},
               "sources": [DF._ref(s) for s in src(here)], "maps": maps, "elsewhere": elsewhere,
               "more": b["tied"] - len(b["rows"])}
        kinds = {r.get("monster_kind") for r in here} - {None}
        if len(kinds) == 1:
            row["monster_kind"] = kinds.pop()
        row["only"] = not (maps or elsewhere or row["more"])
        out.append(row)
    return out


def _shown_first(ix, f: dict) -> dict | None:
    """A kept first row (`_first`) as the drop finder's page writes its first row, from `ix`'s own names: the first
    source with how many more (droppages.ranking_table), its place (`dropfinder._place`, the chat's `where`) and the
    chance's words; None when a source it names is not in these tables."""
    srcs = [ix.__dict__["_best_sources"].get(tuple(k)) for k in f["sources"]]
    if not srcs or None in srcs:
        return None
    e = srcs[0]
    g: dict = {"kind": f["kill"], "area": None}
    if f.get("area") is not None:
        homes = (e.get("areas") or e.get("places") or {}).get(DF.DIFFICULTIES[DIFF]) or []   # a boss: D1347.4
        a = next((x for x in homes if x.get("id") == f["area"]), None)
        if a is None:
            return None
        g["area"] = DF._area_ref(a) if f["kill"] == "monster" else {"id": a["id"], "name": a["name"]}
    else:
        for k in ("map_tier", "map_tiers"):
            if f.get(k):
                g[k] = f[k]
        if not f.get("map_tiers") and e.get("map_tier"):
            g["map_tier"] = e["map_tier"]
        if e.get("maps"):
            g["maps"] = e["maps"]
        if e.get("event"):
            g["map_event"] = e["event"]
    name = str(e.get("name") or "") + (f" ({e['tag']})" if e.get("tag") else "")
    out = {"kill": f["kill"], "source": name, "more": len(srcs) - 1, "where": DF._place(g), "chance": DF.shown(f["chance"]),
           "probability": f["chance"].get("probability")}
    if f.get("monster_kind"):
        out["monster_kind"] = f["monster_kind"]
    return out


def first_places(t: Tables) -> dict:
    """The index pages' "best place" cells (D1174.1): every unique and set item of the drop finder by its page slug,
    its ranking's first row (Hell, 0 MF, one player) as `_shown_first` writes it, or {"none": why} when no source
    drops it at these settings: "quest" (its base is a quest item, ItemDef.quest), "quest_cube" (and a CubeMain row
    makes that base) or "other" (the uber exclusives, which the drop finder ranks only with an uber difficulty).
    `game` holds the same for the ranking's first row in the normal game (D1487.1: the "Without maps and ubers"
    switch); an item with no such row says why the same way, or "other" when only maps and ubers drop it.
    {"built": False} when no list was built for these tables, or it was built before VERSION 3."""
    data = load(t)
    if data is None or not isinstance(data.get("first"), dict) or not isinstance(data.get("first_game"), dict):
        return {"built": False, "items": {}, "game": {}}
    ix = DF._index(t)
    if "_best_sources" not in ix.__dict__:
        ix.__dict__["_best_sources"] = {(e["kind"], e["id"]): e for e in ix.sources}
    # a quest item's base that a cube row makes (CubeMain output, its code before any modifier): the Horadric Staff
    cubed = {str(r.get("output") or "").split(",")[0].strip().strip('"') for r in t.extra("CubeMain.txt")
             if str(r.get("enabled") or "") == "1"}

    def why(e) -> dict:
        it = t.item(str(e.get("code") or ""))
        quest = bool(it is not None and it.quest)
        return {"none": ("quest_cube" if quest and e["code"] in cubed else "quest") if quest else "other"}

    items: dict = {}
    game: dict = {}
    for e, key in zip(ix.items, item_keys(ix)):
        if e["kind"] not in FIRST_KINDS:
            continue
        for kept, out in ((data["first"], items), (data["first_game"], game)):
            if key not in kept:
                continue
            f = kept[key]
            shown = why(e) if f is None else _shown_first(ix, f)
            if shown is not None:
                out[e["slug"]] = shown
    return {"built": True, "inputs": data.get("inputs"), "items": items, "game": game}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python3 -m pd2save.gamedata.bestsources")
    ap.add_argument("what", choices=("build", "check"))
    ap.add_argument("--tables", help="a tables folder (default: the tests' tables, PD2_TEST_TABLES or the fixture)")
    ap.add_argument("--jobs", type=int, default=max(1, min(8, (os.cpu_count() or 2) // 2)))
    a = ap.parse_args(argv)
    if a.tables:
        from ..tables import load_tables
        t = load_tables(Path(a.tables))
    else:
        from ..tests import TABLES_DIR
        from ..tables import load_tables
        t = load_tables(TABLES_DIR)
    fp = digest(t)
    if a.what == "check":
        p = path_for(fp)
        if not p.is_file():
            print(f"tables {fp}: no list built")
            return 1
        data = json.loads(p.read_text())
        same = data.get("code") == code_digest()
        print(f"tables {fp}: list built, {data.get('items')} items, {data.get('counts')}; "
              + ("built with this code" if same else "built with other code (rebuild when the drop rules changed)"))
        return 0 if same else 2
    data = build(t, a.jobs, log=lambda s: print(s, file=sys.stderr))
    print(write(data))
    return 0


if __name__ == "__main__":
    sys.exit(main())
