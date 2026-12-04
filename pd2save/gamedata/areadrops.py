"""The drop finder's per-area view (Forge card #996, D996.1): every item of one category ranked by its best
chance per kill among the kills of one area in one difficulty.

Every chance is one `drops.drop_chance` answer as it is, asked through `dropfinder._ask` exactly as the drop
finder's per-item ranking asks it (D854.1, D860.1); this module only chooses what to ask and keeps the best.

The kills of an area are the ones its area page lists (D990.2-D990.5) and the drop finder ranks there:
- every monster of the area's spawn lists, as each kind the finder ranks it in that area (Normal mon1-25 as normal
  monsters and umon1-25 as champions and uniques; Nightmare and Hell nmon1-25 as all three; normal only where the
  level has no packs, `dropfinder.has_packs`; none where NumMon is 0, `monsters.spawns_from_list`);
- every super unique its level presets or the game's code place there (D867.1, D880.1), asked in that area in
  Nightmare and Hell and without one in Normal, as `dropfinder._ranking` asks it;
- the area's bosses (`areapages._bosses_of`: the map and event bosses of BOSS_LEVELS and the act boss; the bosses
  the drop finder places there in that difficulty, `areapages._placed_bosses`, D1374.1), and a
  monster of its spawn lists that the finder ranks as a boss (MonStats `boss`, a map boss's class), asked as the
  finder asks a boss: without an area, at its map tier where it has one.

A request checks items from `offset` on until it has spent AREA_SECONDS of CPU (at least one item), so no request
of bisburg.com's capped workspace (10 s of CPU, table load included, D313.4) comes near its limit, whatever the
host's speed; `next` is the offset to ask next, or None.

`corrupted` (D1528.1): the area as the game's corrupted zone, Hell only and never a map area: every kill is asked
with drops.drop_chance's corrupted=True (D276.1: area level 85 before the kind's bonus, PD2's corrupted-zone rolls),
except a map boss's (map_tier), which is asked as before: a map is never the corrupted zone.
`mods` (D1571.1): in a map's area, keys of mappages.mods_menu for its tier, the modifiers the map carries; every
kill of the map is asked with their drop stats as drop_chance's map_mods.
"""

from __future__ import annotations

import time

from ..tables import Tables
from .common import DIFFICULTIES
from . import areapages as AP
from . import dropfinder as F
from . import drops as D
from . import mappages as MP

AREA_SECONDS = 5.0      # CPU one request spends on items at most (then it stops after the item it is on)
AREA_WALL = 8.0         # wall time likewise (LAN: 30 s a request), for a loaded host
CORRUPTED_ROWS = 20     # an item's corrupted ranking keeps its best areas only (D1569.1)
KIND_ORDER = {"boss": 0, "superunique": 1, "unique": 2, "champion": 3, "normal": 4}


def _cpu() -> float:
    return time.process_time()


def _clock() -> float:
    return time.monotonic()


def kills(t: Tables, area: dict, diff: int) -> list[dict]:
    """The kills of an area page's entry `area` in difficulty `diff`, in the drop finder's terms: each a source
    entry of `dropfinder.index` (`e`), the arguments it is asked with (`kw`) and what kind of kill it is."""
    ix = F._index(t)
    lid = area["id"]
    name = DIFFICULTIES[diff]
    out = []
    boss_ids = {m.lower() for m in AP._bosses_of(lid)}
    # D1374.1: and the bosses the area page lists as placed here in this difficulty (the finder's `places`)
    boss_ids |= {m for m, (diffs, _minion) in AP._placed_bosses(t).get(lid, {}).items() if name in diffs}
    # a monster of the spawn lists the finder ranks as a boss (MonStats boss, a map boss's class): asked as a boss
    r = area["_r"]
    if F.spawns_from_list(r):
        lists = ("nmon",) if diff else ("mon", "umon") if F.has_packs(r, 0) else ("mon",)
        boss_ids |= {m.lower() for p in lists for m in F._list(r, p)}
    for e in ix.sources:
        if e["kind"] == "monster":
            for a in e["areas"].get(name, ()):
                if a["id"] == lid:
                    out += [{"e": e, "kw": {"area": str(lid), "kind": k}, "kind": k} for k in a["kinds"]]
        elif e["kind"] == "superunique":
            if any(a["id"] == lid for a in (e.get("areas") or {}).get(name, ())):
                out.append({"e": e, "kw": {"area": str(lid)} if diff else {}, "kind": "superunique"})
        elif e["id"].lower() in boss_ids:
            out.append({"e": e, "kw": {"map_tier": e["map_tier"]} if e.get("map_tier") else {}, "kind": "boss"})
    return out


def links(t: Tables) -> list[dict]:
    """Every area page's area for the per-area view's addresses (`/drops/area/<slug>`, D996.1): its slug, name and
    area level in each difficulty it opens in, as the area pages give them (D990.1)."""
    out = []
    for a in AP.index(t)["areas"]:
        e = {"slug": a["slug"], "name": a["name"], "id": a["id"], "act": a["act"], "levels": a["levels"]}
        if corruptible(a):
            e["corruptible"] = True     # D1528.1: has a "while corrupted" ranking
        if a.get("no_way_in"):
            e["no_way_in"] = a["no_way_in"]
        if a.get("way_in"):
            e["way_in"] = a["way_in"]
        out.append(e)
    return out


def corruptible(a: dict) -> bool:
    """D1528.1: an area page's area can be ranked as the corrupted zone: it opens in Hell, is no map area and has a
    way in."""
    return bool((a.get("levels") or {}).get("hell")) and not D._is_map_area(a["id"]) and not a.get("no_way_in")


def _kill_ref(k: dict) -> dict:
    return F._ref(k["e"]) | {"kind": k["kind"]}


def _area_of(t: Tables, area: str, difficulty: str) -> tuple[dict, int]:
    a = AP.find(t, area) if isinstance(area, str) else None
    if a is None:
        raise ValueError("no such area page")
    diff = F.difficulty_index(difficulty) if isinstance(difficulty, str) else None
    if diff is None:
        raise ValueError("difficulty must be normal, nightmare or hell")
    if diff not in AP._diffs(a["_r"]):
        raise ValueError(f"{a['name']} does not open in {difficulty.title()}")
    return a, diff


def area_drops(t: Tables, area: str, difficulty: str = "hell", mf: int = 0, players: int = 1,
               category: str = "rune", offset: int = 0, corrupted: bool = False, mods: list | None = None) -> dict:
    """The items of `category` from `offset` on, each with its best chance per kill in area page `area` (a slug
    from `areapages.index`) and the kills that give it, for as many items as AREA_SECONDS of CPU allow."""
    start, wall = _cpu(), _clock()
    a, diff = _area_of(t, area, difficulty)
    if not isinstance(corrupted, bool):
        raise ValueError("corrupted must be true or false")
    if corrupted and diff != 2:
        raise ValueError("the corrupted zone is ranked in Hell only")
    if corrupted and D._is_map_area(a["id"]):
        raise ValueError("a map is never the corrupted zone")
    tier = D._map_tier_of(a["id"])
    if mods and not tier:
        raise ValueError("modifiers are counted in a map's own area only")
    map_mods, picked = MP.resolve_mods(t, tier, mods) if mods else ([], [])
    F._inputs(DIFFICULTIES[diff], mf, players)
    ix = F._index(t)
    if category not in F.CATEGORIES:
        raise ValueError("category must be one of " + ", ".join(F.CATEGORIES))
    cat = [x for x in ix.items if x["kind"] == category]
    if not isinstance(offset, int) or isinstance(offset, bool) or not 0 <= offset <= len(cat):
        raise ValueError(f"offset must be a whole number from 0 to {len(cat)}")
    ks = corrupted_kills(t, a) if corrupted else [] if a["id"] in F.NO_WAY_IN else kills(t, a, diff)
    if map_mods:     # D1571.1: every kill of the map, its boss (map_tier) and those of its area
        ks = [{**k, "kw": {**k["kw"], "map_mods": map_mods}} if "map_tier" in k["kw"] or "area" in k["kw"] else k
              for k in ks]
    out = {"area": {"slug": a["slug"], "name": a["name"], "id": a["id"]}, "difficulty": DIFFICULTIES[diff],
           "mf": mf, "players": players, "party": 1, "category": category, "offset": offset, "total": len(cat),
           "kills": [_kill_ref(k) for k in ks], "rows": [], "left_out": [], "not_counted": []}
    if corrupted:
        out.update(corrupted=True, area_level=D.CORRUPTED_LEVEL)
    if picked:
        out["mods"] = [{"key": o["key"], "name": o["name"], "mods": o["mods"], "says": o["says"]} for o in picked]
    if a["id"] in F.NO_WAY_IN:
        out.update(next=None, none=F.NO_WAY_IN[a["id"]])
        return out
    if not ks:
        out.update(next=None, none=f"The drop tool models no kill in {a['name']} in {DIFFICULTIES[diff].title()}.")
        return out
    left: dict = {}
    i = offset
    while i < len(cat):
        if i > offset and (_cpu() - start > AREA_SECONDS or _clock() - wall > AREA_WALL
                           or F._cpu_left() <= 0):
            break
        x = cat[i]
        i += 1
        row = _best(t, ix, x, ks, diff, mf, players, left, out["not_counted"])
        if row is not None:
            out["rows"].append(row)
    out["rows"].sort(key=lambda r: (-r["chance"]["probability"], r["item"]["name"]))
    out["next"] = i if i < len(cat) else None
    out["left_out"] = F._left_out(left)
    return out


def _best(t: Tables, ix, x: dict, ks: list, diff: int, mf: int, players: int, left: dict, not_counted: list):
    """Item `x`'s row among kills `ks`: its best chance per kill and the kills that give it; None when none can."""
    target = ix.targets[x["slug"]]
    best, top, n = None, [], 0
    for k in ks:
        res = F._ask(t, ix, k["e"], target, diff, mf, players, left, **k["kw"])
        if res is None:
            continue
        n += 1
        for nc in (res.get("pd2_rules") or {}).get("not_counted") or ():
            if nc not in not_counted:
                not_counted.append(nc)
        p = res["chance"]["probability"]
        if best is None or p > best["chance"]["probability"]:
            best, top = res, [k]
        elif p == best["chance"]["probability"] and F._key(res) == F._key(best):
            top.append(k)
    if best is None:
        return None
    top.sort(key=lambda k: (KIND_ORDER[k["kind"]], k["e"]["name"]))
    return {"item": {k: x[k] for k in ("slug", "name", "kind", "level") if k in x}
            | ({"base": x["base"]} if "base" in x else {}),
            "chance": F._chance(best), "special": F._special(best), "monster_level": best.get("monster_level"),
            "best": [_kill_ref(k) for k in top], "from": n}


def corrupted_kills(t: Tables, a: dict) -> list[dict]:
    """The kills of an area page's area in Hell as the corrupted zone (D1528.1): every kill asked with
    drop_chance's corrupted=True except a map boss's (map_tier)."""
    ks = [] if a["id"] in F.NO_WAY_IN else kills(t, a, 2)
    return [k if "map_tier" in k["kw"] else {**k, "kw": {**k["kw"], "corrupted": True}} for k in ks]


def item_corrupted(t: Tables, item: str, areas: list, mf: int = 0, players: int = 1) -> dict:
    """D1569.1: one item ranked over the areas a corrupted zone takes (`areas`: Levels.txt ids, the caller's
    list, corruptzones.ZONE_LEVELS), each area as the corrupted zone in Hell: per area the row `area_drops(...,
    corrupted=True)` gives the item there, the best CORRUPTED_ROWS kept, best chance per kill first (`ranked`: how
    many areas give it at all). An item none of them can drop has no rows. `corrupted_answer` makes the same answer
    from those rankings (bisburg's prebuild, D1569.2)."""
    if not isinstance(areas, list) or not all(isinstance(i, int) and not isinstance(i, bool) for i in areas):
        raise ValueError("areas must be a list of area ids")
    F._inputs(DIFFICULTIES[2], mf, players)
    ix = F._index(t)
    x = next((y for y in ix.items if y["slug"] == item), None) if isinstance(item, str) else None
    if x is None:
        raise ValueError("no such item in the drop finder")
    zones = corrupted_zones(t, areas)
    pairs = []
    for z in zones:   # each area's own left_out and not_counted are its ranking's, not shown here
        a = AP.find(t, z["slug"])
        row = _best(t, ix, x, corrupted_kills(t, a), 2, mf, players, {}, [])
        if row is not None:
            pairs.append((a, row))
    return corrupted_answer(x, len(zones), pairs, mf, players)


def corrupted_zones(t: Tables, areas) -> list[dict]:
    """The area pages' areas among Levels.txt ids `areas` that can be ranked as the corrupted zone (D1528.1)."""
    want = set(areas)
    return [a for a in links(t) if a["id"] in want and a.get("corruptible")]


def corrupted_answer(x: dict, zones: int, pairs: list, mf: int = 0, players: int = 1) -> dict:
    """`item_corrupted`'s answer for finder item `x` over `zones` areas, from `pairs`: (area, the item's row of
    that area's corrupted Hell ranking) for each area that gives it. The prebuild makes it so from the prebuilt
    rankings (D1569.2): no drop chance is asked."""
    rows = sorted((corrupted_row(a, r) for a, r in pairs), key=corrupted_order)
    return {"item": {k: x[k] for k in ("slug", "name", "kind", "level") if k in x}, "difficulty": DIFFICULTIES[2],
            "mf": mf, "players": players, "party": 1, "corrupted": True, "area_level": D.CORRUPTED_LEVEL,
            "areas": zones, "ranked": len(rows), "rows": rows[:CORRUPTED_ROWS]}


def corrupted_row(a: dict, row: dict) -> dict:
    """An area's row of `item_corrupted`, from the item's row of the area's corrupted ranking."""
    return {"area": {"slug": a["slug"], "name": a["name"], "id": a["id"]},
            **{k: row[k] for k in ("chance", "special", "monster_level", "best", "from")}}


def corrupted_order(r: dict):
    return (-r["chance"]["probability"], r["area"]["name"], r["area"]["slug"])
