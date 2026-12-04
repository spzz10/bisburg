"""Monster pages (Forge card #1223, D1223.1): one page per MonStats row that spawns, and the Monsters index.

A monster spawns where a Levels.txt area that opens in a difficulty lists it (the area pages' rows, areapages._diffs:
a map level and Pandemonium only in Hell) and its NumMon is not 0 (monsters.spawns_from_list, D920.1, D928.1):
Normal's mon1-25, Nightmare's and Hell's nmon1-25, and in Normal the umon1-25 list its champion and unique packs are
drawn from, where the level has packs (MonUMax not 0), as the area pages count them (D990.2).

Every number is monster_info's, from the same functions (D1223.2): the level (monsters._difficulty_block's rule,
brain entry monster-takes-the-area-level-in-nightmare-and-hell: in Nightmare and Hell the area's level unless the row
is a boss or noRatio, else its MonStats Level of the difficulty), life, defense, to-hit, damage and experience at that
level (monsters._scaled: MonStats x the MonLvl expansion column / 100, noRatio rows as they are), resistances and
immunities (monsters._resists: 100 or more), the damage types (monsters._damage, D457.1), treasure classes and MonProp
lines. Where the level is the area's, the numbers are given at each level the monster's areas have.

Read-only and pure, like drops.py.
"""

from __future__ import annotations

from ..tables import Tables, shared_base
from .common import DIFF_SUFFIX, DIFFICULTIES, num
from . import areapages as AP
from . import bosspages as B
from . import drops as D
from . import dropfinder as DF
from . import mappages as MP
from . import monstermods as MM
from . import monsters as mo
from . import treasureclasses as TC

ELEMENTS = AP.ELEMENTS
FLAGS = ("boss", "primeevil", "noRatio", "lUndead", "hUndead", "demon")
ATTACKS = ("a1", "a2", "s1")
RULE_AREA_LEVEL = AP.RULE_AREA_LEVEL
RULE_LEVEL_BONUS = AP.RULE_LEVEL_BONUS
RULE_SPAWN_LIST = AP.RULE_SPAWN_LIST
RULE_SU_AREAS = AP.RULE_SU_AREAS
RULE_SU_PRESETS = "superunique-areas-from-level-presets"
RULE_SU_MODS = "superunique-boss-and-champion-modifier-rules"
RULE_BOSS_AREAS = "boss-areas-from-level-presets"
KINDS = ("boss", "superunique")     # an index row a level file or the game's code places (D1398.1)

GAPS = (
    "Champions, uniques and super uniques: their level bonus is said in words, and the life, damage and modifiers "
    "the game's code gives them (MonUMod.txt and the boss modifiers, which can add an immunity) are not counted: the "
    "numbers are a normal monster's.",
    "Experience is the kill's own before the game shares it in a party and lowers it for a level gap between you "
    "and the monster.",
    "Damage types only: how much each skill or missile hits for hangs on its skill level and on code. A skill's own "
    "code may do more than its row shows.",
    "Map levels: a map's rolled modifiers, and PD2's own map rules that add damage or resistances to its monsters, "
    "are not counted.",
    "Minions and summons are not listed here. Bosses and super uniques have pages of their own, marked boss or super "
    "unique in the index.",
)
# What a boss's or a super unique's page leaves out (D1398.4), with GAPS[1:3] (experience, damage types).
BOSS_GAPS = (
    "What the boss's own fight code adds is not counted: phases, summons, auras and skills only its fight gives. "
    "Its boss fight page, where it has one, says what was read of it.",
    "Its minions and what it summons are not listed.",
)
SU_GAPS = (
    "Its modifiers{mods} are not counted, nor the random one it gets in Nightmare and two in Hell, nor the extra "
    "life, damage and experience the game's code gives every super unique: the numbers are its class's at the "
    "super unique's level. An enchanted modifier adds to that element's resistance, so it can be immune where this "
    "page shows none.",
    "Its minions (SuperUniques.txt MinGrp and MaxGrp) are not listed.",
)
MAP_GAP = GAPS[3]


def path_of(slug: str) -> str:
    return f"/monsters/{slug}"


def _cache(t: Tables) -> dict:
    t = shared_base(t)   # D983.1
    c = t.__dict__.get("_monster_pages")
    if c is None:
        c = t.__dict__["_monster_pages"] = {}
    return c


def _areas_by_id(t: Tables) -> dict:
    """Levels Id -> the area pages' index entry (its slug, name, act, levels and row)."""
    return {e["id"]: e for e in AP._index(t)}


def _spawn_map(t: Tables) -> dict:
    """MonStats Id (lower case) -> {difficulty index: [(area entry, packs only)]}, in Levels.txt order."""
    c = _cache(t)
    if "spawns" in c:
        return c["spawns"]
    out: dict = {}
    for e in AP._index(t):
        r = e["_r"]
        if not mo.spawns_from_list(r):
            continue                       # NumMon 0: none of its lists spawns (D920.1, D928.1)
        for x in AP._diffs(r):
            own = dict.fromkeys(m.lower() for m in mo._list(r, "mon" if x == 0 else "nmon"))
            packs = {}
            if x == 0 and num(r.get("MonUMax", "")):   # Normal's packs come from umon, where it has packs
                packs = dict.fromkeys(m.lower() for m in mo._list(r, "umon"))
            for mid in {**own, **packs}:
                out.setdefault(mid, {}).setdefault(x, []).append((e, mid not in own))
    c["spawns"] = out
    return out


def _level(r: dict, x: int, area_level: int) -> int:
    """The monster's level in an area (monsters._difficulty_block's rule, D990.2)."""
    return AP._monster_level(r, x, area_level)


def _takes_area_level(r: dict, x: int) -> bool:
    return x > 0 and not mo._flag(r, "noRatio") and not mo._flag(r, "boss")


def _index(t: Tables) -> list:
    c = _cache(t)
    if "index" in c:
        return c["index"]
    spawns = _spawn_map(t)
    out = []
    for mid, r in mo._monstats(t).items():     # MonStats order: the first of a name keeps the plain slug
        where = spawns.get(mid)
        if not where:
            continue
        diffs = {}
        for x in sorted(where):
            levels = sorted({_level(r, x, mo._area_level(e["_r"], x)) for e, _p in where[x]})
            res, imm = mo._resists(r, x)
            diffs[DIFFICULTIES[x]] = {"levels": [levels[0], levels[-1]], "resists": res, "immune": imm,
                                      "areas": [e["id"] for e, _p in where[x]]}
        e = {"name": mo._mon_name(t, r), "id": r.get("Id", "").strip(), "type": r.get("MonType", "").strip(),
             "difficulties": diffs, "_r": r}
        flags = [f for f in FLAGS if mo._flag(r, f)]
        if flags:
            e["flags"] = flags
        out.append(e)
    DF._unique_slugs(out, lambda e: e["id"])
    placed = _placed(t, {e["id"].lower() for e in out})
    _more_slugs(placed, {e["slug"] for e in out})    # the spawning monsters keep their slugs (D1398.1)
    out += placed
    c["index"] = out
    c["by_slug"] = {e["slug"]: e for e in out}
    c["by_id"] = {e["id"].lower(): e["slug"] for e in out if e.get("kind") != "superunique"}
    c["by_su"] = {e["id"].lower(): e["slug"] for e in out if e.get("kind") == "superunique"}
    return out


def _more_slugs(entries: list, taken: set) -> None:
    """dropfinder._unique_slugs for entries after the index's own: a slug none of `taken` has."""
    for e in entries:
        s = DF.slug(e["name"]) or "x"
        if s in taken:
            s, base, n = f"{s}-{DF.slug(e['id'])}".strip("-"), f"{s}-{DF.slug(e['id'])}".strip("-"), 2
            while s in taken:
                s, n = f"{base}-{n}", n + 1
        e["slug"] = s
        taken.add(s)


def _placed(t: Tables, have: set) -> list:
    """The bosses and super uniques the index adds (D1398.1), in the drop finder's order: a boss source (MonStats)
    with an area of its own, where a level preset or the game's code places it (dropfinder `places`, D1347.4) or a
    map level its boss list names (`maps`, Hell only: map levels open in Hell only), and not already a page; and a
    super unique with an area (dropfinder `areas`, D867.1, D880.1). The level is monster_info's rule at that area
    (a boss its own MonStats level), a super unique's its class's plus AP.SU_LEVEL_BONUS (D880.2)."""
    d = D._data(t)
    areas = _areas_by_id(t)
    ix = DF._index(t)
    out = []
    for src in ix.sources:
        kind = src.get("kind")
        if kind == "boss":
            r = d.mon_by_id.get(str(src.get("id") or "").lower())
            if r is None or src["id"].lower() in have:
                continue
            where = {k: [a["id"] for a in v] for k, v in (src.get("places") or {}).items()}
            if src.get("maps"):
                where["hell"] = list(dict.fromkeys(where.get("hell", []) + [m["id"] for m in src["maps"]]))
            bonus = 0
        elif kind == "superunique":
            r = d.mon_by_id.get(str(src.get("class") or "").lower())
            if r is None:
                continue
            where = {k: [a["id"] for a in v] for k, v in (src.get("areas") or {}).items()}
            bonus = AP.SU_LEVEL_BONUS
        else:
            continue
        places = {DIFFICULTIES.index(k): [(areas[i], False) for i in v if i in areas] for k, v in where.items()}
        places = {x: v for x, v in sorted(places.items()) if v}
        if not places:
            continue
        diffs = {}
        for x, ps in places.items():
            levels = sorted({_level(r, x, mo._area_level(e["_r"], x)) + bonus for e, _p in ps})
            res, imm = mo._resists(r, x)
            diffs[DIFFICULTIES[x]] = {"levels": [levels[0], levels[-1]], "resists": res, "immune": imm,
                                      "areas": [e["id"] for e, _p in ps]}
        e = {"name": src["name"], "id": src["id"], "type": r.get("MonType", "").strip(), "kind": kind,
             "difficulties": diffs, "_r": r, "_places": places, "_bonus": bonus}
        if kind == "superunique":
            e["class"] = {"id": r.get("Id", "").strip(), "name": mo._mon_name(t, r)}
            e["_su"] = ix.rows[src["slug"]].row
        flags = [f for f in FLAGS if mo._flag(r, f)]
        if flags:
            e["flags"] = flags
        out.append(e)
    fight_of = D.one_reward_fights(t)    # the Uber Ancients: named by their fight beside a same-name monster (D1582.2)
    for e in out:
        if e["id"].lower() in fight_of:
            e["tag"] = fight_of[e["id"].lower()][1]
    return out


def _public(e: dict) -> dict:
    return {k: v for k, v in e.items() if not k.startswith("_")}


def slugs(t: Tables) -> dict:
    """MonStats Id (lower case) -> its monster page slug, for the pages that link one (the area and boss pages)."""
    _index(t)
    return _cache(t)["by_id"]


def su_slugs(t: Tables) -> dict:
    """SuperUniques key (lower case) -> its monster page slug (D1398.1), for the area pages' super uniques."""
    _index(t)
    return _cache(t)["by_su"]


def index(t: Tables) -> dict:
    """Every monster that spawns: its page slug, name, MonStats Id, and per difficulty its level span, immunities
    and the Levels Ids of its areas; with the areas' names and slugs for the filter. Tables only."""
    ms = [_public(e) for e in _index(t)]
    used = {a for e in ms for d in e["difficulties"].values() for a in d["areas"]}
    areas = [{"id": a["id"], "slug": a["slug"], "name": a["name"], "act": a["act"]}
             for a in AP._index(t) if a["id"] in used]
    return {"monsters": ms, "count": len(ms), "areas": areas, "elements": list(ELEMENTS),
            "difficulties": list(DIFFICULTIES),
            "spawn_counts": {k: sum(1 for e in ms if k in e["difficulties"]) for k in DIFFICULTIES}}


def find(t: Tables, slug: str) -> dict | None:
    _index(t)
    return _cache(t)["by_slug"].get(str(slug or ""))


def _stats(t: Tables, r: dict, x: int, level: int) -> dict:
    """monster_info's numbers at `level` (monsters._scaled), with the attacks' to-hit and damage in one list."""
    s = mo._scaled(t, r, x, level)
    out = {"level": level, "life": s["life"], "defense": s["defense"], "experience": s["experience"], "attacks": []}
    for a in ATTACKS:
        if f"{a}_damage" in s:
            out["attacks"].append({"mode": a.upper(), "damage": s[f"{a}_damage"], "to_hit": s[f"{a}_to_hit"]})
    return out


def _difficulty(t: Tables, r: dict, x: int, places: list, drops: str = "", bonus: int = 0,
                takes_area: tuple | None = None, tcs: dict | None = None) -> dict:
    takes = _takes_area_level(r, x)
    areas = []
    # D1323.2: the areas its drop page takes (a "monster" source's spawn areas); another source (a boss, such as the
    # Putrid Defilers and Toadflax) refuses an area, so its "drops here" link goes without one. A super unique's
    # page passes its own (D1398.1).
    if takes_area is None:
        takes_area = AP._spawn_areas(t).get(r.get("Id", "").strip().lower(), {}).get(DIFFICULTIES[x], ()) \
            if drops else ()
    for e, packs_only in places:
        alvl = mo._area_level(e["_r"], x)
        a = {"id": e["id"], "slug": e["slug"], "name": e["name"], "act": e["act"], "area_level": alvl,
             "level": _level(r, x, alvl) + bonus}
        if packs_only:
            a["packs_only"] = True
        if drops and e["id"] not in takes_area:
            a["drops_area"] = False
        areas.append(a)
    levels = sorted({a["level"] for a in areas})
    res, imm = mo._resists(r, x)
    blk = {"difficulty": DIFFICULTIES[x], "level_rule": "area" if takes else "own",
           "table_level": num(r.get("Level" + DIFF_SUFFIX[x], "")), "levels": levels,
           **({"level_bonus": bonus} if bonus else {}),
           "stats": [_stats(t, r, x, lv) for lv in levels], "resists": res, "immune": imm, "areas": areas}
    tcs = mo._tcs(r, x) if tcs is None else tcs
    if tcs:
        blk["treasure_classes"] = tcs
        # D1227.1: the treasure class pages' slugs (/drops/tc/<slug>), of the classes the index has a page for
        pages = TC._explorer(t).slug
        got = {k: pages[v] for k, v in tcs.items() if v in pages}
        if got:
            blk["treasure_class_slugs"] = got
    props = mo._props(t, r, x)
    if props:
        blk["monprop"] = props
    return blk


def page(t: Tables, slug: str) -> dict:
    """One monster's page: per difficulty it spawns in, its level rule and levels, monster_info's numbers at each
    level, resistances and immunities, its areas; its damage types; what the page leaves out."""
    e = find(t, slug)
    if e is None:
        raise ValueError("no such monster page")
    if e.get("kind") in KINDS:
        return _placed_page(t, e)
    r = e["_r"]
    mid = e["id"].lower()
    drops = B._drop_slugs(t).get(mid, "")
    fight = MP._fight_slugs(t).get(mid, "")
    where = _spawn_map(t)[mid]
    out = {**_public(e), "damage": mo._damage(t, r),
           "difficulty_blocks": [_difficulty(t, r, x, where[x], drops) for x in sorted(where)],
           "rules": [RULE_AREA_LEVEL, RULE_LEVEL_BONUS, RULE_SPAWN_LIST], "gaps": list(GAPS)}
    also = [c for c in mo._common_names(r) if c != e["name"]]
    if also:
        out["also_called"] = also
    if drops:
        out["drops"] = drops
    if fight:
        out["fight"] = fight
    same = [{"slug": o["slug"], "id": o["id"], **({"tag": o["tag"]} if o.get("tag") else {})}
            for o in _index(t) if o["name"] == e["name"] and o is not e]
    if same:
        out["same_name"] = same
    return out


def _placed_page(t: Tables, e: dict) -> dict:
    """A boss's or a super unique's page (D1398.1): as a monster's, at the areas where it stands, with its level rule
    (a boss's own MonStats level; a super unique's class at its area plus SU_LEVEL_BONUS), its drop page, its
    modifiers (a super unique's SuperUniques.txt Mod1-3, named and not counted) and what the page leaves out."""
    r = e["_r"]
    kind = e["kind"]
    places = e["_places"]
    if kind == "superunique":
        drops = AP._su_drop_slugs(t).get(e["id"].lower(), "")
        # its drop page takes an area in Nightmare and Hell, one of its own (dropfinder.source_drops, D867.3)
        src = DF._index(t).source_by_slug.get(drops) or {}
        takes = {x: tuple(a["id"] for a in (src.get("areas") or {}).get(DIFFICULTIES[x], ())) if x else ()
                 for x in places}
        # what it drops from: its SuperUniques.txt TC of the difficulty, else its class's TreasureClass3
        # (drops.class_name, MONSTERMODE_DropTreasure)
        tcs = {x: {"super unique": v} if (v := D.class_name(D._data(t), "superunique", e["_su"], x)) else {}
               for x in places}
        mods = MM.su_mods(t, e["_su"])
        named = ", ".join(m["name"] for m in mods)
        gaps = [SU_GAPS[0].format(mods=f" ({named}, SuperUniques.txt Mod1-3)" if mods else
                                  " (it has none in SuperUniques.txt Mod1-3)"), SU_GAPS[1]]
        rules = [RULE_SU_PRESETS, RULE_SU_AREAS, RULE_LEVEL_BONUS, RULE_AREA_LEVEL, RULE_SU_MODS]
    else:
        drops = B._drop_slugs(t).get(e["id"].lower(), "")
        takes = {x: () for x in places}    # a boss's drop page takes no area (D1347.4)
        # a placed boss is killed as itself, never as a champion or unique: its TreasureClass1 of the difficulty,
        # and its quest class (TreasureClass4) where it has one (drops.KIND_COLUMN)
        tcs = {x: {("boss" if k == "normal" else k): v for k, v in mo._tcs(r, x).items() if k in ("normal", "quest")}
               for x in places}
        mods = []
        gaps = list(BOSS_GAPS)
        rules = [RULE_BOSS_AREAS, RULE_AREA_LEVEL]
    gaps += list(GAPS[1:3])
    if any(D._is_map_area(a["id"]) for ps in places.values() for a, _p in ps):
        gaps.append(MAP_GAP)
    out = {**_public(e), "damage": mo._damage(t, r),
           "difficulty_blocks": [_difficulty(t, r, x, ps, drops, e["_bonus"], takes[x], tcs[x])
                                 for x, ps in places.items()],
           "rules": rules, "gaps": gaps}
    if mods:
        out["mods"] = mods
    if drops:
        out["drops"] = drops
    fight = MP._fight_slugs(t).get(r.get("Id", "").strip().lower(), "") if kind == "boss" else ""
    if fight:
        out["fight"] = fight
    if kind == "superunique":
        cp = slugs(t).get(r.get("Id", "").strip().lower())
        if cp:
            out["class"] = {**e["class"], "page": cp}
    same = [{"slug": o["slug"], "id": o["id"], **({"tag": o["tag"]} if o.get("tag") else {})}
            for o in _index(t) if o["name"] == e["name"] and o is not e]
    if same:
        out["same_name"] = same
    return out
