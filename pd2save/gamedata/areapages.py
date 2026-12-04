"""Area pages (Forge card #990, D990.1): one page per Levels.txt area, and the Areas index.

Everything a page says is read from the tables or from rules the repo already took from the game's code:

- area level: Levels.txt MonLvl1Ex-3Ex (an expansion game's columns), as monsters.area_info and the drop tool read
  it; a map level (drops._is_map_area) and Pandemonium (dropfinder.HELL_ONLY) only in Hell (D881.1).
- monster density and champion/unique packs: Levels.txt MonDen and MonUMin/MonUMax of the difficulty; the
  monster types a visit gets: NumMon of the list, at most 13 and at most the list's length (brain entry
  levels-with-nummon-0-spawn-nothing-from-their-list, which read the spawn-list pick).
- monsters: Normal mon1-25 (umon1-25 the champions' and uniques' list), Nightmare and Hell nmon1-25, as the drop
  finder and monsters.area_info read them; none where NumMon is 0 (monsters.spawns_from_list, D920.1, D928.1).
  Each with its MonStats resistances of the difficulty (100 or more is an immunity, monsters._resists) and its
  level (brain entries monster-takes-the-area-level-in-nightmare-and-hell, unique-and-champion-monster-level-bonus).
- super uniques: where their level presets place them, and the ones the game's code spawns (superunique_areas,
  D867.1, D880.1), with their level (D880.2).
- bosses: the map and event bosses of dropfinder.BOSS_LEVELS (D860.2, D906.2) and the act bosses of
  newchar.BOSS_AREAS, then the bosses the drop finder places here (its `places`: level presets, PD2's code, a
  minion's boss, D1347.4, D1374.1) in the difficulties it places them in, each linked to its drop finder page and
  boss fight page.

What the files do not settle is said in GAPS. Read-only and pure, like drops.py.
"""

from __future__ import annotations

from ..tables import Tables, shared_base
from ..newchar import BOSS_AREAS
from .common import DIFF_SUFFIX, DIFFICULTIES, num
from . import drops as D
from . import dropfinder as DF
from . import monsters as mo
from . import bosspages as B
from . import mappages as MP

ELEMENTS = tuple(name for name, _col in mo.RESISTS)     # physical, magic, fire, lightning, cold, poison
SLUG_MAX = 120
MAX_KINDS = 13               # the spawn list holds at most 13 monster types (RULE_SPAWN_LIST)
# The act bosses' MonStats Ids, in BOSS_AREAS' order (act I to V).
ACT_BOSSES = ("andariel", "duriel", "mephisto", "diablo", "baalcrab")

RULE_SPAWN_LIST = "levels-with-nummon-0-spawn-nothing-from-their-list"
RULE_AREA_LEVEL = "monster-takes-the-area-level-in-nightmare-and-hell"
RULE_LEVEL_BONUS = "unique-and-champion-monster-level-bonus"
RULE_SU_AREAS = "superunique-areas-of-code-spawns"
# A super unique stands 3 levels above what its class would be at in its area (D880.2, the brain entries
# superunique-areas-from-level-presets and unique-and-champion-monster-level-bonus); the monster pages use it too.
SU_LEVEL_BONUS = 3

# What every area page leaves out (D990.3), in the player's words.
GAPS = (
    "Champions and uniques get random modifiers of their own (fire enchanted, cold enchanted and the like), which "
    "can add to their resistances and make an immunity the table does not show; the resistances here are the "
    "monster's own.",
    "Monsters are the level's own spawn lists. Monsters the level's file places (other than the super uniques and "
    "bosses listed), a monster's minions and what is summoned, and Project Diablo 2's map events (the Summoner, "
    "the Dark Wanderer, the Treasure Fallen, invaders, shadows, Gheed) are not listed.",
    "How many monsters an area holds is not counted: it depends on the level's rooms and on the density roll of "
    "each spot, which this page does not work out. The density is the table's own number.",
    "Super uniques' own modifiers (SuperUniques.txt Mod1-3) are not shown, so their immunities are not either; "
    "their drop finder page has their drops.",
)
MAP_GAP = ("This is a Project Diablo 2 map level: it opens only in Hell, and a map's rolled modifiers can raise its "
           "area level and change its monsters. The level here is the map's own, before any modifier.")
NUM_MON_ZERO = MP.NUM_MON_ZERO     # the same words as the map pages (D920.2)
NO_PACKS = ("The level has no champion or unique packs in this difficulty (Levels.txt MonUMin and MonUMax 0), so "
            "its monsters come as normal monsters only.")


def path_of(slug: str) -> str:
    return f"/areas/{slug}"


def _cache(t: Tables) -> dict:
    t = shared_base(t)   # D983.1
    c = t.__dict__.get("_area_pages")
    if c is None:
        c = t.__dict__["_area_pages"] = {}
    return c


def _diffs(r: dict) -> list:
    """The difficulties the area opens in: those with an area level; a map level and Pandemonium only Hell."""
    lid = num(r.get("Id", ""))
    if D._is_map_area(lid) or lid in DF.HELL_ONLY:
        return [2] if D._area_level(r, 2) else []
    return [d for d in range(3) if D._area_level(r, d)]


def _monster_level(r: dict, d: int, area_level: int) -> int:
    """A normal monster's level (RULE_AREA_LEVEL): in Nightmare and Hell the area level unless its MonStats row is a
    boss or noRatio; else (and in Normal) its MonStats Level of the difficulty."""
    if d and not (mo._flag(r, "boss") or mo._flag(r, "noRatio")):
        return area_level
    return num(r.get("Level" + DIFF_SUFFIX[d], ""))


def _spawn_areas(t: Tables) -> dict:
    """MonStats Id (lower case) -> {difficulty: {Levels Id}} of each drop finder source that a drop page takes an area
    for (D1080.2): a "monster" source, in the areas the finder spawns it in (dropfinder drop_source). A source of
    another kind (a boss, such as the Putrid Defilers and Toadflax) refuses an area."""
    c = _cache(t)
    if "spawn_areas" not in c:
        out: dict = {}
        for e in DF.index(t)["sources"]:
            if e.get("kind") == "monster" and e.get("id"):
                out.setdefault(str(e["id"]).lower(), {k: {a["id"] for a in v} for k, v in (e.get("areas") or {}).items()})
        c["spawn_areas"] = out
    return c["spawn_areas"]


def _mon(t: Tables, r: dict, d: int, area_level: int, drops: dict, fights: dict, area_id: int = 0) -> dict:
    res, imm = mo._resists(r, d)
    mid = r.get("Id", "").strip()
    out = {"name": mo._mon_name(t, r), "id": mid, "level": _monster_level(r, d, area_level),
           "resists": res, "immune": imm}
    if drops.get(mid.lower()):
        out["drops"] = drops[mid.lower()]
        if area_id not in _spawn_areas(t).get(mid.lower(), {}).get(DIFFICULTIES[d], ()):
            out["drops_area"] = False   # its drop page refuses this area: link it without one (D1080.2)
    if fights.get(mid.lower()):
        out["fight"] = fights[mid.lower()]
    return out


def _su_by_area(t: Tables) -> dict:
    """Levels Id -> [SuperUniques row] standing in it (D867.1, D880.1), in the table's order."""
    d = D._data(t)
    out: dict = {}
    for su in d.superuniques:
        for lid in d.su_areas.get(su.get("Superunique", "").strip().lower(), ()):
            out.setdefault(lid, []).append(su)
    return out


def _su_drop_slugs(t: Tables) -> dict:
    """SuperUniques key (lower case) -> its drop finder page slug (D854.3)."""
    return {str(e["id"]).lower(): e["slug"] for e in DF.index(t)["sources"]
            if e.get("kind") == "superunique" and e.get("id")}


def _bosses_of(lid: int) -> tuple:
    ids = list(DF.BOSS_LEVELS.get(lid, ()))
    if lid in BOSS_AREAS:
        ids.append(ACT_BOSSES[BOSS_AREAS.index(lid)])
    return tuple(dict.fromkeys(ids))


def _placed_bosses(t: Tables) -> dict:
    """Levels Id -> {MonStats Id (lower case): ([difficulty names], minion_of)} of each drop finder boss source the
    finder gives `places` (D1347.4: the level presets, PD2's code, a minion's boss), in the index's order (D1374.1).
    The area's drop view (areadrops.kills) takes them as kills in those difficulties, as the page lists them (D996.1)."""
    c = _cache(t)
    if "placed_bosses" not in c:
        out: dict = {}
        for e in DF.index(t)["sources"]:
            if e.get("kind") != "boss" or not e.get("id"):
                continue
            for diff in DIFFICULTIES:
                for a in (e.get("places") or {}).get(diff) or ():
                    got = out.setdefault(a["id"], {}).setdefault(str(e["id"]).lower(), ([], bool(e.get("minion_of"))))
                    if diff not in got[0]:
                        got[0].append(diff)
        c["placed_bosses"] = out
    return c["placed_bosses"]


def _page_bosses(t: Tables, lid: int) -> list:
    """The bosses an area page lists: (MonStats Id, difficulty names or None for every one, minion_of): the map and
    act bosses (`_bosses_of`), then the ones the drop finder places here (`_placed_bosses`, D1374.1)."""
    out = [(mid, None, False) for mid in _bosses_of(lid)]
    seen = {mid.lower() for mid, _d, _m in out}
    for mid, (diffs, minion) in _placed_bosses(t).get(lid, {}).items():
        if mid not in seen:
            out.append((mid, tuple(diffs), minion))
    return out


def _immune_of(d, r: dict, x: int, listed: bool) -> tuple:
    """(the elements some monster type of the area is immune to in difficulty x, how many types) (D1568.1): the
    types the area page's immunity mix counts (`_difficulty`), each with its MonStats resistances of x: Normal's mon
    list, and its umon list where the level has packs (MonUMax), Nightmare's and Hell's nmon list."""
    if not listed:
        return [], 0
    s = DIFF_SUFFIX[x]
    ids = list(mo._list(r, "mon" if x == 0 else "nmon"))
    if x == 0 and num(r.get(f"MonUMax{s}", "")):
        ids += list(mo._list(r, "umon"))
    imm: set = set()
    n = 0
    for mid in dict.fromkeys(i.lower() for i in ids):
        mr = d.mon_by_id.get(mid)
        if mr is not None:
            n += 1
            imm.update(mo._resists(mr, x)[1])
    return sorted(imm, key=ELEMENTS.index), n


def _index(t: Tables) -> list:
    c = _cache(t)
    if "index" in c:
        return c["index"]
    d = D._data(t)
    maps = MP.links(t)
    su_at = _su_by_area(t)
    out = []
    for r in mo._levels(t):
        ds = _diffs(r)
        if not ds:
            continue            # a town: no area level in any difficulty
        lid = num(r.get("Id", ""))
        listed = mo.spawns_from_list(r)
        hell = ds[-1]
        mons = []
        for mid in dict.fromkeys(mo._list(r, "mon" if hell == 0 else "nmon") if listed else ()):
            mr = d.mon_by_id.get(mid.lower())
            if mr is not None:
                mons.append(mo._resists(mr, hell)[1])
        by = {DIFFICULTIES[x]: _immune_of(d, r, x, listed) for x in ds}   # D1568.1
        e = {"name": D._area_label(t, r), "key": r.get("Name", "").strip(), "id": lid,
             "act": num(r.get("Act", "")) + 1,
             "levels": {DIFFICULTIES[x]: D._area_level(r, x) for x in ds},
             "waypoint": num(r.get("Waypoint", ""), mo.NO_WAYPOINT) != mo.NO_WAYPOINT,
             "immune": sorted({el for imm in mons for el in imm}, key=ELEMENTS.index),
             "immune_of": DIFFICULTIES[hell], "monster_count": len(mons),
             "immune_by": {k: v[0] for k, v in by.items()}, "types_by": {k: v[1] for k, v in by.items()},
             "superuniques": len(su_at.get(lid, ())), "bosses": len(_page_bosses(t, lid)), "_r": r}
        if str(lid) in maps:
            e["map"] = maps[str(lid)]
        if lid in DF.HELL_ONLY:
            e["way_in"] = DF.HELL_ONLY[lid]
        if lid in DF.NO_WAY_IN:
            e["no_way_in"] = DF.NO_WAY_IN[lid]
        out.append(e)
    DF._unique_slugs(out, lambda e: e["key"])
    c["index"] = out
    c["by_slug"] = {e["slug"]: e for e in out}
    return out


def _public(e: dict) -> dict:
    return {k: v for k, v in e.items() if not k.startswith("_")}


def index(t: Tables) -> dict:
    """Every area with its page slug, act, area levels, its last difficulty's monster immunities and each
    difficulty's (`immune_by`, D1568.1), tables only."""
    areas = [_public(e) for e in _index(t)]
    return {"areas": areas, "count": len(areas), "acts": sorted({e["act"] for e in areas}),
            "elements": list(ELEMENTS), "difficulties": list(DIFFICULTIES), "gaps": list(GAPS)}


def find(t: Tables, slug: str) -> dict | None:
    _index(t)
    return _cache(t)["by_slug"].get(str(slug or ""))


def _difficulty(t: Tables, r: dict, x: int, drops: dict, fights: dict) -> dict:
    d = D._data(t)
    s = DIFF_SUFFIX[x]
    alvl = D._area_level(r, x)
    listed = mo.spawns_from_list(r)
    blk: dict = {"difficulty": DIFFICULTIES[x], "area_level": alvl,
                 "density": num(r.get(f"MonDen{s}", ""))}
    umin, umax = num(r.get(f"MonUMin{s}", "")), num(r.get(f"MonUMax{s}", ""))
    blk["packs"] = [umin, umax] if listed else [0, 0]

    def mons(prefix: str) -> list:
        out = []
        for mid in dict.fromkeys(mo._list(r, prefix) if listed else ()):
            mr = d.mon_by_id.get(mid.lower())
            if mr is not None:
                out.append(_mon(t, mr, x, alvl, drops, fights, num(r.get("Id", ""))))
        return out
    blk["monsters"] = mons("mon" if x == 0 else "nmon")
    if x == 0:
        blk["pack_monsters"] = mons("umon")      # Normal's champions and uniques come from umon (D854.1)
    n = len(blk["monsters"])
    blk["kinds_per_visit"] = min(num(r.get("NumMon", "")), MAX_KINDS, n) if n else 0
    # the umon list spawns only as packs: counted where the level has packs (MonUMax not 0)
    every = blk["monsters"] + (blk.get("pack_monsters", []) if umax else [])
    seen: dict = {}
    for m in every:
        seen.setdefault(m["id"], m)
    blk["immunity_mix"] = {el: sum(1 for m in seen.values() if el in m["immune"]) for el in ELEMENTS}
    blk["immune_none"] = sum(1 for m in seen.values() if not m["immune"])
    blk["types"] = len(seen)
    return blk


def _superunique(t: Tables, su: dict, ds: list, r: dict, slugs: dict) -> dict:
    """A super unique of this area: its name, class, drop page and level per difficulty (D880.2: in Nightmare and
    Hell the area level + 3 unless its class is a boss or noRatio, which keeps MonStats' level + 3; Normal its
    class's MonStats Level + 3)."""
    d = D._data(t)
    key = su.get("Superunique", "").strip()
    cls = d.mon_by_id.get(su.get("Class", "").strip().lower())
    out = {"name": D._su_name(t, su), "id": key,
           "class": mo._mon_name(t, cls) if cls is not None else su.get("Class", "").strip()}
    if slugs.get(key.lower()):
        out["drops"] = slugs[key.lower()]
    if cls is not None:
        out["levels"] = {DIFFICULTIES[x]: _monster_level(cls, x, D._area_level(r, x)) + SU_LEVEL_BONUS
                         for x in ds}
    return out


def page(t: Tables, slug: str) -> dict:
    """One area's page: the index entry with each difficulty's monsters, packs and immunity mix, its super uniques
    and bosses, and what the page leaves out."""
    e = find(t, slug)
    if e is None:
        raise ValueError("no such area page")
    r = e["_r"]
    d = D._data(t)
    drops = B._drop_slugs(t)
    fights = MP._fight_slugs(t)
    ds = _diffs(r)
    diffs = [_difficulty(t, r, x, drops, fights) for x in ds]
    from . import monsterpages as MO     # D1223.5: each listed monster's own page (it imports this module)
    pages = MO.slugs(t)
    for b in diffs:
        for m in b["monsters"] + b.get("pack_monsters", []):
            if pages.get(m["id"].lower()):
                m["page"] = pages[m["id"].lower()]
    sus = [_superunique(t, su, ds, r, _su_drop_slugs(t)) for su in _su_by_area(t).get(e["id"], [])]
    su_pages = MO.su_slugs(t)
    for out, su in zip(sus, _su_by_area(t).get(e["id"], [])):    # D1228.1: its class's monster page, where one spawns
        cls = su.get("Class", "").strip().lower()
        if pages.get(cls):
            out["class_page"] = pages[cls]
        if su_pages.get(out["id"].lower()):
            out["page"] = su_pages[out["id"].lower()]     # D1398.1: its own monster page
    bosses = []
    for mid, only, minion in _page_bosses(t, e["id"]):
        mr = d.mon_by_id.get(mid.lower())
        if mr is None:
            continue
        b = {"name": mo._mon_name(t, mr), "id": mr.get("Id", "").strip(),
             "levels": {DIFFICULTIES[x]: _monster_level(mr, x, D._area_level(r, x)) for x in ds
                        if only is None or DIFFICULTIES[x] in only}}     # D1374.1: where it is placed
        if minion:
            b["minion"] = True     # it stands here with its boss (D1347.6)
        if drops.get(mid.lower()):
            b["drops"] = drops[mid.lower()]
        if fights.get(mid.lower()):
            b["fight"] = fights[mid.lower()]
        if pages.get(mid.lower()):
            b["page"] = pages[mid.lower()]      # D1398.1: its monster page
        bosses.append(b)
    special = []
    n_listed = len({m.lower() for p in ("mon", "nmon", "umon") for m in mo._list(r, p)})
    if n_listed and not mo.spawns_from_list(r):
        special.append({"text": NUM_MON_ZERO.format(n=n_listed), "rule": RULE_SPAWN_LIST})
    gaps = list(GAPS)
    if D._is_map_area(e["id"]):
        gaps.insert(0, MAP_GAP)
    rules = [RULE_SPAWN_LIST, RULE_AREA_LEVEL, RULE_LEVEL_BONUS] + ([RULE_SU_AREAS] if sus else [])
    return {**_public(e), "internal_name": e["key"], "difficulty_blocks": diffs, "superuniques": sus,
            "bosses": bosses, "special": special, "rules": rules, "gaps": gaps}
