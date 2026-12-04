"""Map pages (Forge card #906, D906.1): one page per Season 14 map, and the Maps index.

The maps are ProjectDiablo.dll's own tier sets (drops.MAP_TIERS, the std::set globals the death hook's context
builder tests, D276.1): T1, T2 and T3 maps, the dungeons and the unique maps, one page per Levels.txt area in them.
Everything a page says is read from the tables or from rules the repo already took from the game's code:

- tier: drops.MAP_TIERS; area level: Levels.txt MonLvl3Ex (Hell; map levels open only in Hell, D881.1), as the
  drop tool counts it (drops._area_level) before a map's own modifiers.
- monsters: the level's Hell spawn list (Levels.txt nmon1-25, as monsters.py and the drop finder read it) with each
  one's Hell resistances and immunities from MonStats (monsters._resists: 100 or more is immune); none where the
  level's NumMon is 0, which spawns nothing of its list (D916.1, D920.1: a special line says so instead).
- the boss: dropfinder.BOSS_LEVELS (PD2's level-to-boss rewrite 1038BA00 and the DS1 presets, D860.2, D906.2), each
  linked to its boss fight page (bosspages, D855.1) and its drop finder page (D854.3).
- what is special: the boss's death script in its plain sentence (drops.DEATH_PLAIN, D1448.1), the map bosses'
  own items (MAP_BOSS_ITEMS), the dungeon bosses' delayed drops (DUNGEON_BOSS_DELAYED), the extra full drops of
  dungeons and Djinn's Domain, each with the brain entry that read it.
- the runes: each rune's best chance per kill in the map (its boss, its super uniques, each monster of its list as a
  normal, champion and unique monster), every chance one `drop_chance` answer as the drop finder asks it (D860.1).
  Uniques, set items and other items cost the drop tool seconds a source (a unique pool per item level), more than
  one read may spend on bisburg.com (D906.3): the page links the boss's own drop finder page for those.
- the items it is the best place for: every item whose best chance per kill (its drop finder ranking) is reached
  in this map, alone or tied, worked out ahead of time per table set (bestsources.py, D918.1-D918.3).

What the files do not settle, or this page does not count, is said in GAPS and in each page's `gaps`.
Read-only and pure, like drops.py: works on a loaded `Tables` and never opens a save file.
"""

from __future__ import annotations

import re

from ..tables import Tables, shared_base
from .common import DIFF_SUFFIX, num
from . import drops as D
from . import dropfinder as DF
from . import monsters as mo
from . import bosspages as B
from . import bestsources as BS

DIFF = 2                     # Hell
DIFFICULTY = "hell"
# The index's groups in the order it lists them: drops.MAP_TIERS' keys (1-3 tiers, 4 dungeons, 5 unique maps).
GROUPS = (("t1", "Tier 1 maps", 1), ("t2", "Tier 2 maps", 2), ("t3", "Tier 3 maps", 3),
          ("unique", "Unique maps", 5), ("dungeon", "Dungeons", 4))
GROUP_OF = {tier: key for key, _title, tier in GROUPS}
ELEMENTS = tuple(name for name, _col in mo.RESISTS)     # physical, magic, fire, lightning, cold, poison
KINDS = DF.KINDS                                        # normal, champion, unique

# The brain entries a page's special lines come from (the web page links those it may show).
RULE_TIERS = "map-areas-tiers-and-bosses"
RULE_BOSS_ITEMS = "map-boss-items"
RULE_FULL_DROPS = "map-skirmish-and-extra-full-drops"
RULE_DELAYED = "djinn-kulle-delayed-drops"
RULE_MODS = "map-modifier-drops"
RULE_POPULATION = "room-population-pd2-map-and-event-spawns"
RULE_AREA_LEVEL = "map-area-level-bonus"

# What every map page leaves out (D906.4), in the player's words.
GAPS = (
    "A map's rolled modifiers are not counted here: they can raise the area level, change the monsters "
    "(resistances, immunities, added damage) and add drops (more full drops, extra treasure classes, skirmish). "
    "Every chance here is for a map with no modifiers, unless you pick the ones it carries that change drops.",
    "Champions and uniques get random modifiers of their own (fire enchanted and the like), which can add to "
    "their resistances; the resistances here are the monster's own in Hell.",
    "Monsters are the level's own spawn list. Monsters the map's level file places, a monster's minions, and "
    "Project Diablo 2's map events (the Summoner, the Dark Wanderer, the Treasure Fallen, invaders, shadows, "
    "Gheed) are not listed: " + DF.EVENT_ROLL_WORDS + ".",    # D1578.3
    "Chances are per kill in Hell with 0 magic find, one player, you alone in the area.",
)
# D1571.1: GAPS[0] when the page counts modifiers the visitor picked.
MODS_GAP = ("Only the modifiers picked above are counted, and only what they do to drops: the extra full drop, "
            "skirmish and the extra treasure class drops. What else they and the map's other rolled modifiers do "
            "(area level, density, monster rarity, magic find, the monsters' resistances and damage) is not. "
            "\"Best place to farm\" is for maps with no modifiers.")
RULE_NUM_MON_ZERO = "levels-with-nummon-0-spawn-nothing-from-their-list"
# A level whose Levels.txt NumMon is 0 (D916.1, D920.1): its "What is special here" line, citing RULE_NUM_MON_ZERO.
NUM_MON_ZERO = ("None of the {n} monsters its Levels.txt list names spawns here: the level's monster count (NumMon) "
                "is 0, so the game picks none of them, and its rooms get no normal monsters and no champion or unique "
                "packs. What is here comes from its level file (its boss) and from what is summoned.")
BEST_HOW = ("\"Best place to farm\" compares each item's best chance per kill over every place the drop finder knows "
            "(Hell, 0 magic find, one player): it does not count how many of a monster a map has or how fast it is "
            "cleared, and map events (the Treasure Fallen, invaders) can bring a better kill into any map.")
NO_BEST = ("Which items this map is the best place for has not been worked out for these tables yet (it is worked "
           "out ahead of time for each table set).")
NO_PACKS = ("The level has no champion or unique packs (Levels.txt MonUMin and MonUMax 0), so its monsters are "
            "counted here only as normal monsters.")
def path_of(slug: str) -> str:
    return f"/maps/{slug}"


# ---- the index ---------------------------------------------------------------------------------

def _cache(t: Tables) -> dict:
    t = shared_base(t)   # D983.1
    c = t.__dict__.get("_map_pages")
    if c is None:
        c = t.__dict__["_map_pages"] = {}
    return c


def _fight_slugs(t: Tables) -> dict:
    """MonStats Id (lower case) -> the boss fight page slug of the fight it is in (D855.1)."""
    out: dict = {}
    for f in B.index(t)["fights"]:
        for m in f["monsters"]:
            out.setdefault(str(m["id"]).lower(), f["slug"])
    return out


def _monster(t: Tables, r: dict, drops: dict) -> dict:
    res, imm = mo._resists(r, DIFF)
    mid = r.get("Id", "").strip()
    out = {"name": mo._mon_name(t, r), "id": mid, "resists": res, "immune": imm}
    if drops.get(mid.lower()):
        out["drops"] = drops[mid.lower()]
    return out


def _index(t: Tables) -> list:
    c = _cache(t)
    if "index" in c:
        return c["index"]
    d = D._data(t)
    levels = {num(r.get("Id", "")): r for r in d.levels}
    drops = B._drop_slugs(t)
    fights = _fight_slugs(t)
    out = []
    for tier, areas in D.MAP_TIERS.items():
        for lid in areas:
            r = levels.get(lid)
            if r is None:
                continue
            mons = []
            for mid in dict.fromkeys(mo._list(r, "nmon") if DF.spawns_from_list(r) else ()):    # D920.1
                mr = d.mon_by_id.get(mid.lower())
                if mr is not None:
                    mons.append(_monster(t, mr, drops))
            bosses = []
            for mid in DF.BOSS_LEVELS.get(lid, ()):
                mr = d.mon_by_id.get(mid.lower())
                if mr is None:
                    continue
                b = _monster(t, mr, drops)
                if fights.get(mid.lower()):
                    b["fight"] = fights[mid.lower()]
                bosses.append(b)
            immune = sorted({el for m in mons for el in m["immune"]}, key=ELEMENTS.index)
            out.append({"name": D._area_label(t, r), "key": r.get("Name", "").strip(), "id": lid, "tier": tier,
                        "group": GROUP_OF[tier], "area_level": D._area_level(r, DIFF), "immune": immune,
                        "bosses": [{k: b[k] for k in ("name", "id", "fight", "drops") if k in b} for b in bosses],
                        "monster_count": len(mons), "_r": r, "_mons": mons, "_bosses": bosses})
    DF._unique_slugs(out, lambda e: e["key"])
    c["index"] = out
    c["by_slug"] = {e["slug"]: e for e in out}
    return out


def _public(e: dict) -> dict:
    return {k: v for k, v in e.items() if not k.startswith("_")}


def index(t: Tables) -> dict:
    """Every map with its page slug, tier, area level, its monsters' immunities and its boss, tables only."""
    return {"maps": [_public(e) for e in _index(t)], "groups": [[k, title] for k, title, _t in GROUPS],
            "elements": list(ELEMENTS), "difficulty": DIFFICULTY, "gaps": list(GAPS)}


def find(t: Tables, slug: str) -> dict | None:
    _index(t)
    return _cache(t)["by_slug"].get(str(slug or ""))


def links(t: Tables) -> dict:
    """Levels Id (as text, a JSON key) -> map page slug, for the drop finder to link a map it names (D906.5)."""
    return {str(e["id"]): e["slug"] for e in _index(t)}


def fight_maps(t: Tables) -> dict:
    """Boss fight page slug -> the maps its bosses stand in [{slug, name}], for the boss pages (D906.5)."""
    out: dict = {}
    for e in _index(t):
        for b in e["_bosses"]:
            if b.get("fight"):
                lst = out.setdefault(b["fight"], [])
                if not any(x["slug"] == e["slug"] for x in lst):
                    lst.append({"slug": e["slug"], "name": e["name"]})
    return out


# ---- a map's modifiers (D1571.1) -------------------------------------------------------------------
# The modifiers that change a map's drops and that a player picks into it: the cube's map additions (CubeMain rows
# whose first input is the map, whose second is another item and whose output is the map with mods) and the drop
# affixes its tier rolls (MagicSuffix/MagicPrefix rows, spawnable, whose itypes take the tier's maps). Only stats
# drops.drop_chance counts as a map's drop rules (D276.1) are passed on; the rest of a row (its speed, monster
# rarity, the ear's mark) is named and not counted. No density, area level or magic find: those are not picked in.
MODS_MAX = 4            # a cube addition per item kind and one affix per group; more is never a map's
MOD_KEY_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
QUALITY = {"nor": "normal", "mag": "magic", "rar": "rare", "uni": "unique"}
_CUBE_QUALS = ("low", "nor", "hiq", "mag", "set", "rar", "uni", "crf", "tmp")
_KEY_FILLER = {"orb", "of", "the", "corrupted"}
RULE_CUBE = "cube-candidate-rows-pd2-builder"    # op 30 BLOCK rows, the builder's Fortify rule (D1571.1)
RULE_OPS = "corruption-outcome-roll-ops-16-18"   # op 18: the item's stat equals the row's value


def _key_of(name: str) -> str:
    """An address key from a name the tables give: "Orb of Fortification" -> "fortification", "Corrupted
    Amazon's Ear" -> "amazon-ear", "of the Smith" -> "smith"."""
    return "-".join(w for w in DF.slug(re.sub(r"['’]s\b", "", name)).split("-") if w and w not in _KEY_FILLER)


def _tier_bases(d, tier: int) -> list:
    """The map bases of a tier: Misc rows of ItemTypes "Map T<n>" (t1m-t5m; 4 the dungeons, 5 the unique maps)."""
    return sorted(c for c, it in d.items.items() if it["type"] == f"t{tier}m")


def _affix_rows(d, bases: list) -> list:
    """Spawnable MagicSuffix/MagicPrefix rows one of `bases` can roll: [(row, rare too)]."""
    out = []
    for fname in ("MagicSuffix.txt", "MagicPrefix.txt"):
        for r in d.t.extra(fname):
            if r.get("spawnable", "").strip() != "1" or not r.get("Name", "").strip():
                continue
            its = [r.get(f"itype{i}", "").strip() for i in range(1, 8)]
            ets = [r.get(f"etype{i}", "").strip() for i in range(1, 6)]
            if any(any(it and d.t.is_type(c, it) for it in its) and not any(et and d.t.is_type(c, et) for et in ets)
                   for c in bases):
                out.append((r, r.get("rare", "").strip() == "1"))
    return out


def _prop_stats(d, code: str) -> list:
    p = d.t.properties.get(code) or {}
    return [d.stat_by_norm[D.norm(p.get(f"stat{k}", ""))] for k in range(1, 8)
            if D.norm(p.get(f"stat{k}", "")) in d.stat_by_norm]


def _drop_stats(d) -> set:
    """The map stats drop_chance counts as drops: the extra full drop, skirmish and the extra treasure classes."""
    return {D.STAT_DROPBONUS[0], D.STAT_SKIRMISH[0]} | {m[0] for m in D.MAP_MOD_DROPS}


def _tier_quals(d, bases: list, affixed: bool) -> list:
    """The qualities a tier's map comes in: unique where UniqueItems has its bases and no affix takes them (the
    unique maps), else normal, and magic and rare where an affix takes them."""
    uniq = any(r.get("code", "").strip() in bases for r in d.t.extra("UniqueItems.txt"))
    if uniq and not affixed:
        return ["uni"]
    return ["nor"] + (["mag", "rar"] if affixed else []) + (["uni"] if uniq else [])


def _cube_input(spec: str) -> tuple:
    parts = [x.strip() for x in spec.strip().strip('"').split(",") if x.strip()]
    if not parts:
        return None, None, None
    q = next((x for x in parts[1:] if x in _CUBE_QUALS), None)
    qty = next((num(x[4:]) for x in parts[1:] if x.startswith("qty=")), 1)
    return parts[0], q, qty


def _stat_val(d, sid: int, v: int) -> str:
    return f"{d.stats[sid]['Stat']} {v}"


def _says(mods: list) -> list:
    """What each counted stat does to a kill's drops, in plain words (drop_chance's map branch, D276.1)."""
    tc = {name: rname for _sid, name, _i, rname in D.MAP_MOD_DROPS}
    out = []
    for m in mods:
        name, v = m.rsplit(" ", 1)
        if name == D.STAT_SKIRMISH[1]:
            out.append("skirmish: PD2's own drop rolls and the modifier drops count twice, and every kill (a minion's "
                       "excepted) makes one more full drop (a map boss's: 1 in 4)")
        elif name == D.STAT_DROPBONUS[1]:
            out.append(f"{v}% chance per kill of one more full drop")
        elif name in tc:
            out.append(f"{v}% chance per kill of one more drop from treasure class {tc[name]}")
    return out


def _cube_options(t: Tables, d, bases: list, quals: list) -> list:
    """The cube's map additions a tier's map takes: per second-input item, the first CubeMain row (table order,
    as PD2's transmute tries its candidates) that the map of some quality matches. An op 30 row there BLOCKs it
    (nothing made); an op 18 row needs the stat it names to equal its value, 0 on a map with none of it."""
    rows = [r for r in t.extra("CubeMain.txt") if r.get("enabled", "").strip() == "1"
            and num(r.get("numinputs", "")) == 2 and r.get("output", "").strip().strip('"') == "useitem"]
    rule, out, firsts = _drop_stats(d), {}, {}
    for q in quals:
        for r in rows:
            mty, mq, _n = _cube_input(r.get("input 1", ""))
            item, iq, n = _cube_input(r.get("input 2", ""))
            if not mty or not item or n != 1 or item not in d.items or (mq and mq != q):
                continue
            if not any(c == mty or d.t.is_type(c, mty) for c in bases) or (item, q) in firsts:
                continue
            op = num(r.get("op", ""))
            if op == 18 and num(r.get("value", "")) != 0 or op == 16 and num(r.get("value", "")) < 0:
                continue      # the test fails on a map without the stat: the transmute tries the next row
            firsts[(item, q)] = r
    for (item, q), r in firsts.items():
        if num(r.get("op", "")) == 30:
            continue          # BLOCK: this quality takes nothing of it
        counted, also = [], []
        for i in range(1, 6):
            code = r.get(f"mod {i}", "").strip()
            if not code:
                continue
            lo, hi = num(r.get(f"mod {i} min", "")), num(r.get(f"mod {i} max", ""))
            for sid in _prop_stats(d, code):
                (counted if sid in rule and lo == hi and lo > 0 else also).append(_stat_val(d, sid, lo))
        if not counted:
            continue
        name = D._item_name(t, item) or item
        key = _key_of(name)
        o = out.get(key)
        if o is None:
            op = num(r.get("op", ""))
            group = f"stat-{num(r.get('param', ''))}" if op == 18 else f"item-{item}"
            o = out[key] = {"key": key, "kind": "cube", "name": name, "item": item, "group": group,
                            "mods": counted, "says": _says(counted), "also": also, "qualities": [],
                            "row": r.get("description", "").strip()}
        if QUALITY.get(q) and QUALITY[q] not in o["qualities"]:
            o["qualities"].append(QUALITY[q])
    return list(out.values())


def _affix_options(d, rows: list) -> list:
    """The drop affixes a tier rolls, one option per name and value: [{key, name, value, group, mods, tc, magic_only}]."""
    rule = _drop_stats(d)
    tc = {sid: rname for sid, _n, _i, rname in D.MAP_MOD_DROPS}
    by: dict = {}
    for r, rare in rows:
        for i in range(1, 4):
            code = r.get(f"mod{i}code", "").strip()
            sids = [s for s in _prop_stats(d, code) if s in rule] if code else []
            lo, hi = num(r.get(f"mod{i}min", "")), num(r.get(f"mod{i}max", ""))
            for sid in sids:
                for v in range(max(lo, 1), hi + 1):
                    name = r.get("Name", "").strip()
                    k = (name, sid, v)
                    o = by.get(k)
                    if o is None:
                        o = by[k] = {"key": f"{_key_of(name)}-{v}", "kind": "affix", "name": name, "value": v,
                                     "group": f"affix-{r.get('group', '').strip() or name}",
                                     "mods": [_stat_val(d, sid, v)], "says": _says([_stat_val(d, sid, v)]),
                                     "magic_only": True}
                        if sid in tc:
                            o["tc"] = tc[sid]
                    o["magic_only"] = o["magic_only"] and not rare
    out = sorted(by.values(), key=lambda o: (o["name"], o["value"]))
    keys = [o["key"] for o in out]
    return [o for o in out if keys.count(o["key"]) == 1]   # a name setting two drop stats at one value: not offered


def mods_menu(t: Tables, tier: int) -> list:
    """The modifiers a map of `tier` can carry that change its drops, in the order a page lists them (D1571.1)."""
    c = _cache(t).setdefault("mods_menu", {})
    if tier not in c:
        d = D._data(t)
        bases = _tier_bases(d, tier)
        arows = _affix_rows(d, bases)
        c[tier] = _cube_options(t, d, bases, _tier_quals(d, bases, bool(arows))) + _affix_options(d, arows)
    return c[tier]


def resolve_mods(t: Tables, tier: int, keys) -> tuple:
    """Keys of mods_menu(tier) -> (drop_chance's map_mods, the picked options in menu order). One option per
    group: an item the cube adds once, an affix group a map carries one affix of."""
    if keys is None:
        return [], []
    if isinstance(keys, str) or not isinstance(keys, (list, tuple)) or len(keys) > MODS_MAX:
        raise ValueError(f"mods must be a list of at most {MODS_MAX} modifier keys")
    menu = {o["key"]: o for o in mods_menu(t, tier)}
    picked, groups = [], {}
    for k in keys:
        if not isinstance(k, str) or not MOD_KEY_RE.match(k) or len(k) > 60:
            raise ValueError("a modifier key is a short word such as 'fortification' or 'smith-5'")
        o = menu.get(k)
        if o is None:
            title = next((g for _k, g, tt in GROUPS if tt == tier), "maps")
            raise ValueError(f"{k!r} is not a modifier that changes drops on {title.lower()}")
        if o["group"] in groups:
            if groups[o["group"]]["key"] == k:
                continue
            raise ValueError(f"a map carries only one of {groups[o['group']]['name']} and {o['name']}")
        groups[o["group"]] = o
        picked.append(o)
    order = list(menu)
    picked.sort(key=lambda o: order.index(o["key"]))
    return [m for o in picked for m in o["mods"]], picked


# ---- what is special ---------------------------------------------------------------------------

def _set_of(cls: int, want: str) -> str | None:
    for k, rows in D.MAP_BOSSES.items():
        if (cls, want) in rows:
            return k
    return None


def _special(t: Tables, e: dict) -> list:
    """The map's own drop rules: [{"text", "rule"}], each read by the brain entry `rule`."""
    d = D._data(t)
    out = []
    lid, tier = e["id"], e["tier"]
    listed = len([m for m in dict.fromkeys(mo._list(e["_r"], "nmon")) if d.mon_by_id.get(m.lower()) is not None])
    if listed and not DF.spawns_from_list(e["_r"]):
        out.append({"text": NUM_MON_ZERO.format(n=listed), "rule": RULE_NUM_MON_ZERO})
    if tier == 4:
        out.append({"text": "Every kill here drops one more full drop of its own.", "rule": RULE_FULL_DROPS})
    if lid in D.DJINN_AREAS:
        out.append({"text": "Every kill in Djinn's Domain drops one more full drop of its own.", "rule": RULE_FULL_DROPS})
    for b in e["_bosses"]:
        row = d.mon_by_id.get(b["id"].lower())
        cls = next((i for i, x in enumerate(d.mon_rows) if x is row), -1)
        k = _set_of(cls, b["id"])
        name = b["name"]
        for code, n in D.MAP_BOSS_ITEMS.get(k, ()):
            out.append({"text": f"{name} drops a {D._item_name(t, code) or code} 1 time in {n}, besides its "
                                "treasure class.", "rule": RULE_BOSS_ITEMS})
        if k in D.DUNGEON_BOSS_DELAYED:
            n, _idx, tc = D.DUNGEON_BOSS_DELAYED[k]
            out.append({"text": f"{name} drops {n} more items of treasure class {tc} over the next seconds, "
                                f"{D.DELAYED_PER_CALL} at a time, with 0 magic find.", "rule": RULE_DELAYED})
        ds = D.DEATH_SCRIPTS.get(cls)
        # D1448.1: the script's plain sentence and entry (drops.DEATH_PLAIN, D1396.1); one that drops nothing
        # has none and gets no line (D860.5)
        if ds is not None and ds["id"] == b["id"] and ds["plain"]:
            out.append({"text": f"{name}: {ds['plain']}", "rule": ds["rule"]})
    seen, uniq = set(), []
    for s in out:
        if s["text"] not in seen:
            seen.add(s["text"])
            uniq.append(s)
    return uniq


# ---- the runes ---------------------------------------------------------------------------------

def _kills(t: Tables, e: dict) -> list:
    """The map's kills the drop finder asks: [(finder source, its ask arguments, kind or None)]: the bosses
    (at their map tier), the super uniques its level presets place, each monster of its Hell list as a kind."""
    ix = DF._index(t)
    lid = e["id"]
    out = []
    boss_ids = {b["id"].lower() for b in e["_bosses"]}
    for s in ix.sources:
        if s["kind"] == "boss" and s["id"].lower() in boss_ids:
            out.append((s, {"map_tier": s["map_tier"]} if s.get("map_tier") else {}, None))
        elif s["kind"] == "superunique" and any(a["id"] == lid for a in (s.get("areas") or {}).get(DIFFICULTY, ())):
            out.append((s, {"area": str(lid)}, None))
        elif s["kind"] == "monster":
            for a in s["areas"].get(DIFFICULTY, ()):
                if a["id"] == lid:
                    for kind in a["kinds"]:     # normal only where the level has no packs (DF.has_packs)
                        out.append((s, {"area": str(lid), "kind": kind}, kind))
    return out


def runes(t: Tables, e: dict, map_mods: list | None = None) -> list:
    """Each rune's best chance per kill in this map, highest rune first: [{item, chance, source, monster_kind}].
    map_mods: drop_chance's, for every kill (D1571.1)."""
    ix = DF._index(t)
    kills = [(s, {**kw, "map_mods": map_mods} if map_mods else kw, kind) for s, kw, kind in _kills(t, e)]
    out = []
    for it in ix.items:
        if it["kind"] != "rune":
            continue
        target = ix.targets[it["slug"]]
        best = None
        for s, kw, kind in kills:
            res = DF._ask(t, ix, s, target, DIFF, 0, 1, {}, **kw)
            if res is None:
                continue
            p = res["chance"]["probability"]
            if best is None or p > best[0]:
                best = (p, res, s, kind)
        if best is None:
            continue
        _p, res, s, kind = best
        row = {"item": {"slug": it["slug"], "name": it["name"]}, "chance": DF._chance(res),
               "source": DF._ref(s) | {"kind": s["kind"]}}
        if kind:
            row["monster_kind"] = kind
        out.append(row)
    out.reverse()          # the tables' rune order is lowest first (r01 El); the page lists the highest first
    return out


# ---- one page ----------------------------------------------------------------------------------

def page(t: Tables, slug: str, mods: list | None = None) -> dict:
    """One map's page: the index entry with its monsters, bosses, special rules, runes and gaps. mods: keys of
    mods_menu (D1571.1), the modifiers the map carries; its runes are then counted with them."""
    e = find(t, slug)
    if e is None:
        raise ValueError("no such map page")
    map_mods, picked = resolve_mods(t, e["tier"], mods)
    r = e["_r"]
    kinds: dict = {}
    for s, _kw, kind in _kills(t, e):
        if kind:
            kinds.setdefault(s["id"].lower(), []).append(kind)
    mons = [m | {"kinds": kinds.get(m["id"].lower(), [])} for m in e["_mons"]]
    nm = num(r.get("NumMon", ""))
    sfx = DIFF_SUFFIX[DIFF]
    blk = {"density": num(r.get(f"MonDen{sfx}", "")), "packs": [num(r.get(f"MonUMin{sfx}", "")), num(r.get(f"MonUMax{sfx}", ""))],
           "num_mon": nm, "picked": min(nm, 13, len(mons))}    # monsters.py: NumMon (at most 13) of the list a visit
    best = BS.for_map(t, e["id"])
    if best is not None:
        _index(t)
        by_id = {x["id"]: x for x in _cache(t)["index"]}
        for row in best:
            row["maps"] = [{"slug": by_id[m]["slug"], "name": by_id[m]["name"]} for m in row["maps"] if m in by_id]
    from . import areapages as AP     # it imports this module (its map levels link their map pages)
    area = next(({"slug": a["slug"], **({"ranked": False} if a.get("no_way_in") else {})}
                 for a in AP.index(t)["areas"] if a["id"] == e["id"]), None)    # D1399.3: its area page and ranking
    gaps = ([MODS_GAP] if picked else []) + list(GAPS[0:1] if not picked else ()) + list(GAPS[1:]) \
        + [BEST_HOW if best is not None else NO_BEST] + ([NO_PACKS] if mons and not blk["packs"][1] else [])
    mods_out = {"menu": mods_menu(t, e["tier"]), "on": [o["key"] for o in picked],
                "counted": [{"key": o["key"], "name": o["name"], "mods": o["mods"], "says": o["says"]} for o in picked]}
    return {**_public(e), "monsters": mons, "bosses": e["_bosses"], "level": blk, "special": _special(t, e),
            "runes": runes(t, e, map_mods), "best": best, "mods": mods_out, "rules": {"tiers": RULE_TIERS, "mods": RULE_MODS, "area_level": RULE_AREA_LEVEL,
                                            "population": RULE_POPULATION},
            "difficulty": DIFFICULTY, "gaps": gaps, **({"area": area} if area else {})}
