"""The drop finder (D854.1): where an item drops best, and what a monster drops, from `drops.drop_chance` alone.

Read-only and pure, like drops.py: works on a loaded `Tables` and never opens a save file. Every chance here is
one `drop_chance` answer as it is; this module only chooses what to ask, groups equal answers and sorts them.

- `index`: every item and every source the finder knows, each with its page address (a slug).
- `find_item`: one item in one difficulty against every source the drop tool models: each boss (MonStats `boss`,
  and the map bosses at their map tier), each super unique, each monster with a death script that no area
  spawns, and each monster of every area's spawn lists as a normal, champion and unique monster (Normal: mon1-25,
  and umon1-25 for the champion and unique packs; Nightmare and Hell: nmon1-25, D2Game MonsterRegion.cpp and
  MonsterChoose.cpp as `monsters.py` reads them), in that area; only as a normal monster where the level has no
  champion or unique packs (Levels.txt MonUMax 0, `has_packs`). Best chance per kill first.
- `source_drops`: one source against the items of one category, at most CHUNK items a call, best first.

What neither counts is said in each answer (`left_out`, `not_counted`, FINDER_GAPS).
"""

from __future__ import annotations

import difflib
import re
import time
from collections import OrderedDict

from .. import forge
from ..tables import Tables, shared_base
from ..tooltip import clean
from . import items as I
from .common import DIFF_SUFFIX, DIFFICULTIES, difficulty_index, num, text
from .drops import (DEATH_SCRIPTS, MAP_BOSSES, MAP_TIERS, MAX_ITEMS, Source, _area_label, _area_level, _data,
                    one_reward_fights, _dropped_rows, _item_name, _mon_name, _resolve_item, _su_homes, _su_name, _Target, drop_chance, limited)
from .monsters import _list, spawns_from_list   # the rule lives beside _list (D928.1)
from .brain_values import VALUES as _BRAIN
from . import dropsockets as DS
from .superunique_areas import BOSS_AREAS
from ..presets import _is_map

CATEGORIES = ("rune", "unique", "set", "other", "base")
CATEGORY_NAMES = {"rune": "Runes", "unique": "Uniques", "set": "Set items", "other": "Other items",
                  "base": "Weapon and armour bases"}
KINDS = ("normal", "champion", "unique")
MAX_ROWS = 25          # groups a ranking returns per difficulty
CHUNK = 60             # items one source_drops call checks at most (bisburg.com: 10 s CPU a worker, D854.6)
MAX_CALLS = 8000       # drop_chance calls one find_item may make (S14 Hell: about 3600)
MF_RANGE, PLAYERS_RANGE = (0, 1000), (1, 8)
# Map bosses' tiers: drops.MAP_BOSSES' sets as the death hook's context builder tests them (D276.1):
# "a".."c" T1-T3, "d" and "e" the dungeons' final and first boss (tier 4), "f" the unique maps (5).
BOSS_SET_TIER = {"a": 1, "b": 2, "c": 3, "d": 4, "e": 4, "f": 5}
# What the finder itself does not ask the drop tool (D854.2). The tool's own gaps come with each answer.
# The first line is said with the names of the super uniques it is about (D867.3: _gaps).
FINDER_GAPS = (
    "Super uniques that neither a level preset file nor the game's code places have no "
    "known area, so in Nightmare and Hell their level is not known: a unique or set item from one cannot be "
    "counted (runes, bases and the like can).",
    "Monsters are counted where an area's spawn lists name them. Monsters an area's map file places, "
    "and minions a monster summons or brings, are not.",
    "Quest drops (a boss's first kill while the quest is open) are not ranked.",
    "Maps are counted without modifiers, except on a map's own ranking and page, where you pick those it carries "
    "that change drops. An area counts as the corrupted zone only on its \"while corrupted\" "
    "ranking (Hell, area level 85).",
    "Chests, weapon racks and other objects are not counted.",
    "Party: the players setting is the game's player count; you alone in the area (party 1).",
)
# Where each map boss stands (D860.2): the map levels whose DS1 placeholder preset (class 738) PD2's rewrite
# 1038BA00 turns into that boss, and the bosses PD2's preset spawn 1038C030 places itself (1038C860: Nemyr
# Monastery's CityofUrehBoss; 1038C7C3: Ureh City's monster preset 740 becomes CityofUrehMiniBoss, D1059.4), build
# d966904eb5022c2e, as brain entries map-duplicated-prefix-spawns-the-map-boss-twice (D841.1) and
# map-level-preset-spawns read them. Levels Id -> MonStats Ids. Only a label: no chance reads it.
# Skovos Stronghold 190 and Demon Road 191 place their boss as a DS1 monster preset by name, not through 738 (D835.2:
# the save host's pd2maps.mpq with PD2's MonPreset.txt and LvlPrest.txt); added for the map pages (D906.2).
BOSS_LEVELS = {
    139: ("SiegeBoss",), 141: ("SewerBoss",), 142: ("ArcaneBoss",), 143: ("unravelerboss",),
    144: ("baalminionboss",), 145: ("megademonboss",), 146: ("IceBoss",), 147: ("MarketBoss",),
    148: ("torajanBoss",), 149: ("BastionBoss",), 150: ("ThroneBoss",), 151: ("TombBoss",),
    152: ("willowispboss", "CowBoss"), 153: ("fingermageboss",), 154: ("CowBoss",), 155: ("act2hireTraitorBoss",),
    156: ("archerBoss",), 158: ("spiderboss",), 160: ("CanyonBoss",), 164: ("willowispboss",),
    165: ("fingermageboss",), 167: ("doomknight3LibraryBoss",), 169: ("westmarchMapBoss",),
    170: ("leoricMapBoss",), 171: ("RadamentBoss",), 172: ("siegebeastMapBoss",), 174: ("lernaeanhydra2",),
    175: ("AshenBoss",), 176: ("ZharTheMad",), 177: ("ZharMiniBossBaboon",), 178: ("ZharMiniBossCantor",),
    179: ("ZharMiniBossBigHead",), 181: ("WarlordMiniBossShaman",), 182: ("WarlordOfBlood",),
    183: ("Rakanoth",), 184: ("Iskatu",), 186: ("SharpToothBoss",), 187: ("KanemithBoss",),
    190: ("SkovosBoss",), 191: ("DemonRoadBoss",), 192: ("ImperialPalaceMiniBoss",),
    194: ("ImperialPalaceBossJerhyn", "ImperialPalaceBoss", "ImperialPalaceBossMinion"),
    193: ("TortureHallsBoss",), 195: ("CityofUrehMiniBoss",), 196: ("CityofUrehBoss",), 197: ("DjinnLightBoss",),
    198: ("DjinnDarkBoss",),
    199: ("DjinnLightBoss",), 200: ("NaKrulBoss",), 201: ("KyovoshadBoss",), 207: ("TombEventBoss",),
    208: ("PoisonedWellBoss",), 209: ("DarkTempleBoss",), 210: ("DescentBoss",),
    185: ("ubermephisto", "uberdiablo", "uberbaal"),        # 1038BA00 on Tristram 185 (Uber Tristram)
    # PD2's spawner, map event 40 (brain room-population-pd2-map-and-event-spawns): Pandemonium 133-135
    133: ("uberandariel",), 134: ("uberduriel",), 135: ("uberizual",),
}
# Bosses PD2's code places on a level that is no map tier's (D1347.5), build d966904eb5022c2e: MonStats Id -> Levels
# Ids. Only a label for a boss's Area cell (`places`), like BOSS_AREAS (the level presets, pd2save.presets): the map
# pages keep BOSS_LEVELS. Diablo Clone: his own preset in UberDiabloLvl's DS1 (LvlPrest 1091), the level his uber
# opening makes (diablo-clone-ai-phases-summons-and-center-nova); the Uber Ancients: map event 44's altar puts one at
# each lit statue in 168 (object-uber-ancients-statues-and-altar); Rathma, Mendeln and their clones: map event 43, by
# phase, in the Necropolis levels 161-163 (rathma-fight-ai-life-steps-and-phases, necropolis-early-entry-step-write-
# unreachable); Lucion in Lucion Arena 188, Horror Archer in Ureh City Map 195, Avunaos on River Of Blood 144 and
# Onion the Accused on Hellcave Fortress 182: PD2's preset spawn and its rewrite 1038BA00 (map-level-preset-spawns).
PD2_BOSS_PLACES = {
    "uberdiablonew": (137,), "uberancientbarb1": (168,), "uberancientbarb2": (168,), "uberancientbarb3": (168,),
    "rathmaPoison": (161,), "rathmaBone": (162,), "rathmaBoneClone": (163,), "rathmaPoisonClone": (163,),
    "Lucion": (188,), "UrehRanger": (195,), "griswoldmap": (144,), "WarlordMiniBossDefiler": (182,),
}
# Monsters a boss's fight spawns that no MonStats minion column names (D1347.6): MonStats Id -> the boss's. The Great
# Worm's poison eggs hatch Blood Maggot Young (great-worm-fight-egg-poison-rings-and-maggots).
FIGHT_SPAWNS = {"torajanBossMaggot": "torajanBoss"}
# Monsters PD2's spawner brings into any map as a map event (brain room-population-pd2-map-and-event-spawns,
# PD2's spawner before the stock room population, same build): MonStats Id -> event. Only a label.
EVENT_PLACES = {"treasurefallenMap": 15, "summonerMap": 12, "nihlathakMap": 11, "darkwandererMap": 14,
                "shadowofhate": 16, "shadowofterror": 16, "shadowofdestruction": 16,
                **{f"Invader{c}": 20 for c in ("Amazon", "Assassin", "Barbarian", "Druid", "Necromancer",
                                               "Paladin", "Sorceress")}}
# Event-only areas (D881.1, from D871.1-D871.3, build d966904eb5022c2e, brain event-only-areas-how-they-are-
# entered). Moor Duel Arena has no way in and keeps nothing found there: never ranked, its spawns go to left_out.
# The map tiers whose levels roll a map event when a map opens (brain map-event-roll-at-map-opening: every T1,
# T2 and T3 level rolls; dungeons get event 9, unique maps a fixed event or none). An event boss with no MonStats
# level of its own (ShadowRathma, D1034.4) stands at its map's area level, so the finder asks it once per
# tier, at that tier's area level (D1048.1).
_EVENT_ROLL = _BRAIN["map-event-roll-at-map-opening"]
_NO_ROLL = set(_EVENT_ROLL["map_event_no_roll_levels"]) | set(_EVENT_ROLL["map_event_dungeon_levels"]) | \
    {int(k) for k in _EVENT_ROLL["map_event_fixed"]}
EVENT_MAP_TIERS = tuple(k for k in sorted(MAP_TIERS) if any(lid not in _NO_ROLL for lid in MAP_TIERS[k]))
# D1578.1: a map event's name, for the drop pages and the planner, in the words of the brain entry that reads the roll
# (map-event-roll-at-map-opening, build d966904eb5022c2e: the jump table 10383ED8 names 11-21, the fixed events of
# 10383987 30-36 go with their unique map). Only labels: which events roll, how often and on which maps is read from
# that entry's values (map_event_chance_percent, map_event_rolled, map_event_forced, map_event_fixed).
EVENT_RULE = "map-event-roll-at-map-opening"
EVENT_NAMES = {11: "Shadow of Mendeln", 12: "Summoner", 14: "Dark Wanderer", 15: "Treasure Fallen",
               16: "Tainted Sun", 18: "Gheed's gamble", 19: "Force Shard altar", 20: "Invasion",
               21: "Tomb portal", 30: "Zhar's Sanctum", 31: "Hellcaves", 32: "Fallen Gardens", 33: "Outer Void",
               34: "Imperial Palace", 35: "Ureh City", 36: "Djinn's Domain"}


EVENT_PER_KILL = (" A map event's monster is met only in a map that gets the event: weigh its chance per kill by "
                  "how often a map gets it (map_event_per_map) against a place met on every run.")


def _in_100(x: float) -> str:
    return f"{x:.1f}".rstrip("0").rstrip(".")


def _roll_words() -> str:
    """D1578.3: how a map gets its event, in a map page's words, from the brain values."""
    pct, n, forced = (_EVENT_ROLL["map_event_chance_percent"], len(_EVENT_ROLL["map_event_rolled"]),
                      len(_EVENT_ROLL["map_event_forced"]))
    tiers = [TIER_WORDS[k].split()[0] for k in EVENT_MAP_TIERS]
    return (f"a {', '.join(tiers[:-1])} or {tiers[-1]} map rolls one event when it is opened, each of {n} events on "
            f"about {_in_100(pct['other'] / n)} in 100 rare maps ({_in_100(pct['magic'] / n)} magic, "
            f"{_in_100(pct['normal'] / n)} normal), and a Force Mapevent Shard always brings one of {forced}")


def event_info(ev: int, map_tiers=None) -> dict | None:
    """D1578.1: a map event as the drop pages show it: `name` ("the Treasure Fallen event"), `rule` the brain entry
    a page links, `where` the maps it comes on, `per_map` how often a map opened gets it, from the brain values (a
    rolled event: its share of the chance by the map's quality, and with a Force Mapevent Shard; a fixed one: every
    opening of its map). None for an event the entry does not name."""
    if ev not in EVENT_NAMES:
        return None
    name = f"the {EVENT_NAMES[ev]} event"
    rolled, forced = _EVENT_ROLL["map_event_rolled"], _EVENT_ROLL["map_event_forced"]
    fixed = {e: int(lid) for lid, e in _EVENT_ROLL["map_event_fixed"].items()}
    if ev in fixed:
        tier = next((k for k in sorted(MAP_TIERS) if fixed[ev] in MAP_TIERS[k]), None)
        return {"id": ev, "name": name, "rule": EVENT_RULE, "where": f"the {EVENT_NAMES[ev]} map",
                "per_map": "every time that map is opened", **({"tier": tier} if tier else {})}
    if ev not in rolled:
        return None
    tiers = [TIER_WORDS[k].split()[0] for k in (map_tiers or EVENT_MAP_TIERS)]
    where = "any map" if not tiers else \
        f"a {', '.join(tiers[:-1])} or {tiers[-1]} map" if len(tiers) > 1 else f"a {tiers[0]} map"
    pct, n = _EVENT_ROLL["map_event_chance_percent"], len(rolled)
    shard = f"1 in {len(forced)} with a Force Mapevent Shard" if ev in forced else "never with a Force Mapevent Shard"
    return {"id": ev, "name": name, "rule": EVENT_RULE, "where": where,
            "per_map": (f"about {_in_100(pct['other'] / n)} in 100 rare maps opened ({_in_100(pct['magic'] / n)} "
                        f"magic, {_in_100(pct['normal'] / n)} normal), {shard}"),
            "per_map_p": {"rare": pct["other"] / 100 / n, "magic": pct["magic"] / 100 / n,
                          "normal": pct["normal"] / 100 / n, "forced": 1 / len(forced) if ev in forced else 0.0}}
NO_WAY_IN = {166: "Moor Duel Arena: no way in, and nothing can be kept there"}

# Drop sources the game's code does not place, as read for card #1347 (D1347.7), build d966904eb5022c2e: MonStats
# Ids (or SuperUniques keys) -> the reason (datagaps.WHY). No immediate, table or DS1 names the map act bosses, Cantor
# Boss, the test row DungeonTest3 or the Rank Defiler; nothing spawns the super unique Wisp Boss (Canight); map event
# 19's Force Shard altar spawns the Guardian of Fate; The Summoner as a super unique comes only from PD2's random boss
# spawner; the Bear only from Cantor Boss's minion spawner. datagaps reports them; the rankings leave out the ones no
# fight of the game ever meets (NEVER_SPAWNED, D1397.1).
UNPLACED_BOSSES = {
    **dict.fromkeys(("andarielmap", "durielmap", "mephistomap", "diablomap", "baalcrabmap", "cantorboss",
                     "dungeontest3", "putriddefiler5", "wisp boss"), "spawned_by_nothing"),
    "guardianoffate": "event_anywhere", "the summoner": "map_spawner_only",
    "cantorbossbear": "minion_of_unplaced",     # Cantor Boss's MonStats spawn, by its MinionSpawner skill
}
NEVER_SPAWNED = ("Rows nothing in the game spawns: no level preset, spawn list or code places them, nor the boss "
                 "they come with (D1347.7)")
# The others open only in Hell (operate 77 refuses map levels 137-210 outside Hell, 103A98A0; the Pandemonium
# transmute is Hell only, 103667B0), each through an event or an opening: Levels Id -> how a player gets in.
HELL_ONLY = {**dict.fromkeys((133, 134, 135), "needs a Pandemonium key set"),
             **dict.fromkeys((161, 162, 163), "needs Rathma's opening"),
             207: f"a map, when the {EVENT_NAMES[21]} event opens it"}     # D1578.2
TIER_WORDS = {1: "T1 map", 2: "T2 map", 3: "T3 map", 4: "dungeon", 5: "unique map"}
EVENT_ROLL_WORDS = _roll_words()
MAX_SECONDS = 30.0     # wall time one ranking may take (S14 Hell: about 1.5 s on the dev server), D860.3
RANKINGS_MAX = 256     # rankings kept per table set, the least used dropped first (D860.3)
TOP_MAX = 10           # sources `rank` names at most
_clock = time.monotonic
_SLUG = re.compile(r"[^a-z0-9]+")


def slug(name: str) -> str:
    """The address part of a name, as the runeword pages make it (D847.2): "Tyrael's Might" -> "tyraels-might"."""
    return _SLUG.sub("-", clean(name).lower().replace("'", "").replace("’", "")).strip("-")


def _unique_slugs(entries: list[dict], key) -> None:
    """Give each entry a slug no other entry has: its name's; where names meet, the first in the tables' order
    keeps it and each later one adds its table key (key(e)), then a number if that meets one too (D854.3)."""
    taken: set = set()
    later = []
    for e in entries:
        s = slug(e["name"]) or "x"
        if s in taken:
            later.append((e, s))
        else:
            e["slug"] = s
            taken.add(s)
    for e, s in later:
        s2, n = f"{s}-{slug(key(e))}".strip("-"), 2
        while s2 in taken:
            s2, n = f"{s}-{slug(key(e))}-{n}", n + 1
        e["slug"] = s2
        taken.add(s2)


# ----------------------------------------------------------------------------------------------
# the index


def _req(t: Tables, kind: str, idx: int) -> dict:
    """An item page's required level (D1099.1): `req` the level the game checks (items.req_level), and `req_t` the
    table's own where a skill the item gives raises it. `level` stays the item's quality level."""
    r = I.req_level(t, kind, idx)
    out = {"req": r["req_level"]}
    if "table_req_level" in r:
        out["req_t"] = r["table_req_level"]
    return out

def _old_stacks(t: Tables, named: set) -> dict[str, str]:
    """The Misc.txt rows named "<name> Stack" (r01s to r33s, the gem stacks ending in s, shown "... (old)") that no
    TreasureClassEx row (`named`) and no CubeMain input or output names, each to the code of the Misc row named
    "<name>": the item that replaced it (D1532.1). Only these rows: an item nothing drops is not one (D1323.5)."""
    rows = t.extra("Misc.txt")
    by_name = {r.get("name", "").strip(): r.get("code", "").strip() for r in rows}
    cube = set()
    for r in t.extra("CubeMain.txt"):
        for k, v in r.items():
            if k.startswith(("input", "output")):
                cube.update(p.strip().strip('"').strip() for p in (v or "").split(","))
    out = {}
    for r in rows:
        name, code = r.get("name", "").strip(), r.get("code", "").strip()
        if not name.endswith(" Stack") or not code or code in named or code in cube:
            continue
        to = by_name.get(name[:-len(" Stack")].strip())
        if to and to != code:
            out[code] = to
    return out


class _Index:
    def __init__(self, t: Tables):
        d = _data(t)
        self.d = d
        misc = {r.get("code", "").strip() for r in t.extra("Misc.txt")}
        named = set()      # Misc items some treasure class names: essences, keys, organs (spawnable 0)
        for r in t.extra("TreasureClassEx.txt"):
            for i in range(1, 11):
                v = r.get(f"Item{i}", "").strip()
                if v in d.items:
                    named.add(v)
        stacks = _old_stacks(t, named)   # D1532.1: legacy "<name> Stack" rows -> the code of their current item
        items, self.targets = [], {}
        for i, r in enumerate(d.unique_rows):
            code = r.get("code", "").strip()
            if code in d.items and num(r.get("enabled", "")) == 1:
                key = r.get("index", "").strip()
                items.append({"name": text(t, key) or key, "kind": "unique", "code": code, "key": key,
                              "base": _item_name(t, code), "level": num(r.get("lvl", "")), "row": i,   # forge id (D935.1)
                              **_req(t, "unique", i), "_t": ("unique", i)})
        for i, r in enumerate(d.set_rows):
            code = r.get("item", "").strip()
            if code in d.items:
                key = r.get("index", "").strip()
                items.append({"name": text(t, key) or key, "kind": "set", "code": code, "key": key,
                              "base": _item_name(t, code), "level": num(r.get("lvl", "")), "row": i,
                              **_req(t, "set", i), "_t": ("set", i)})
        for code in d.item_order:
            it = d.items[code]
            if code in misc:
                if code in stacks or not (it["spawnable"] or code in named):
                    continue
                kind = "rune" if it["type"] == "rune" else "other"
            elif it["spawnable"]:
                kind = "base"
            else:
                continue
            name = _item_name(t, code)
            if not name or name.lower() == "not used":
                continue
            items.append({"name": name, "kind": kind, "code": code, "key": code, "level": it["level"],
                          **({"req": t.item(code).levelreq} if t.item(code) and t.item(code).levelreq else {}),
                          "_t": ("base", None)})
        _unique_slugs(items, lambda e: e["key"])
        for e in items:
            kind, row = e.pop("_t")
            self.targets[e["slug"]] = _Target(kind, code=e["code"], row=row, name=e["name"])
        self.items = items
        self.item_by_slug = {e["slug"]: e for e in items}
        by_code = {e["code"]: e["slug"] for e in items if e["kind"] in ("rune", "other", "base")}
        # D1532.2: the slug each left-out stack row had (its shown name's), to the slug of its current item
        self.moved = {slug(_item_name(t, c)): by_code[to] for c, to in stacks.items()
                      if to in by_code and _item_name(t, c) and slug(_item_name(t, c)) not in self.item_by_slug}

        # sources
        boss_tier = {}
        for k, rows in MAP_BOSSES.items():
            for cls, want in rows:
                if cls < len(d.mon_rows) and d.mon_rows[cls].get("Id", "").strip() == want:
                    boss_tier[cls] = BOSS_SET_TIER[k]
        scripted = {c for c, v in DEATH_SCRIPTS.items()
                    if c < len(d.mon_rows) and d.mon_rows[c].get("Id", "").strip() == v["id"]}
        spawns: dict = {}    # id(MonStats row) -> {diff: [(Levels row, kinds)]}
        shut: dict = {}      # the same for NO_WAY_IN's areas: never ranked, only said in left_out (D881.1)
        for r in d.levels:
            lid = num(r.get("Id", ""))
            if not spawns_from_list(r):     # NumMon 0: nothing of its list spawns (D920.1)
                continue
            for diff in range(3):
                if not _area_level(r, diff) or (lid in HELL_ONLY and diff != 2):
                    continue
                lists = ((("mon", ("normal",)), ("umon", ("champion", "unique"))) if diff == 0 else
                         (("nmon", KINDS),)) if has_packs(r, diff) else ((("mon" if diff == 0 else "nmon"), ("normal",)),)
                got: dict = {}
                for prefix, kinds in lists:
                    for mid in _list(r, prefix):
                        mon = d.mon_by_id.get(mid.lower())
                        if mon is not None:
                            got.setdefault(id(mon), [mon, set()])[1].update(kinds)
                for key, (mon, kinds) in got.items():
                    (shut if lid in NO_WAY_IN else spawns).setdefault(key, {}).setdefault(diff, []).append((r, sorted(kinds, key=KINDS.index)))
        level_by_id = {num(r.get("Id", "")): r for r in d.levels}
        boss_maps: dict = {}     # MonStats Id (lower case) -> the maps it stands in (BOSS_LEVELS)
        for lid, ids in BOSS_LEVELS.items():
            r = level_by_id.get(lid)
            if r is None:
                continue
            tier = next((k for k, v in MAP_TIERS.items() if lid in v), None)
            for mid in ids:
                boss_maps.setdefault(mid.lower(), []).append(
                    {"id": lid, "name": _area_label(t, r)} | ({"tier": tier} if tier else {}))
        sources, self.rows = [], {}
        self.shut: list[dict] = []        # monsters in a NO_WAY_IN area, per difficulty (D881.1)
        self.unplaced: list[str] = []     # super uniques nothing places (FINDER_GAPS[0], D867.3, D880.1)
        for cls, mon in enumerate(d.mon_rows):
            mid = mon.get("Id", "").strip()
            has_tc = any(mon.get(f"TreasureClass{k}{s}", "").strip() for k in (1, 2, 3) for s in DIFF_SUFFIX)
            if not mid or not (has_tc or cls in scripted):
                continue
            boss = bool(num(mon.get("boss", ""))) or cls in boss_tier
            home = spawns.get(id(mon))
            for diff, rows in shut.get(id(mon), {}).items():
                for r, kinds in rows:
                    self.shut.append({"name": _mon_name(t, mon), "id": mid, "diff": diff, "area": num(r.get("Id", "")),
                                      "kinds": kinds, "_s": Source("monster", mon)})
            if boss or (cls in scripted and not home):
                e = {"name": _mon_name(t, mon), "kind": "boss", "id": mid}
                if cls in boss_tier:
                    e["map_tier"] = boss_tier[cls]
                if mid.lower() in boss_maps:
                    e["maps"] = boss_maps[mid.lower()]
                if mid in EVENT_PLACES:
                    e["event"] = EVENT_PLACES[mid]
                    if not num(mon.get("Level" + DIFF_SUFFIX[2], "")):    # maps open in Hell only (HELL_ONLY)
                        e["map_tiers"] = list(EVENT_MAP_TIERS)
                if not any(e.get(k) for k in ("map_tier", "maps", "event")):
                    places = _boss_places(t, d, mid, home or {})
                    if places:
                        e["places"] = places
            elif home:
                e = {"name": _mon_name(t, mon), "kind": "monster", "id": mid, "areas": {
                    DIFFICULTIES[diff]: [{"id": num(r.get("Id", "")), "name": _area_label(t, r),
                                          "level": _area_level(r, diff), "kinds": kinds} | _way_in(r)
                                         for r, kinds in sorted(rows, key=lambda x: -_area_level(x[0], diff))]
                    for diff, rows in sorted(home.items())}}
            else:
                continue
            e["_s"] = Source("monster", mon)
            sources.append(e)
        for su in d.superuniques:
            if not any(su.get(f"TC{s}", "").strip() for s in DIFF_SUFFIX):
                cls_row = d.mon_by_id.get(su.get("Class", "").strip().lower())
                if cls_row is None or not any(cls_row.get(f"TreasureClass3{s}", "").strip() for s in DIFF_SUFFIX):
                    continue
            e = {"name": _su_name(t, su), "kind": "superunique", "id": su.get("Superunique", "").strip(),
                 "class": su.get("Class", "").strip(), "_s": Source("superunique", su)}
            # where its level presets place it (D867.1), highest area level first
            homes = {DIFFICULTIES[diff]: [{"id": num(r.get("Id", "")), "name": _area_label(t, r),
                                           "level": _area_level(r, diff)} for r in _su_homes(d, su, diff)]
                     for diff in range(3)}
            if any(homes.values()):
                e["areas"] = {k: v for k, v in homes.items() if v}
            else:
                cls_row = d.mon_by_id.get(e["class"].lower())
                if cls_row is None or not (num(cls_row.get("boss", "")) or num(cls_row.get("noRatio", ""))):
                    self.unplaced.append(e["name"])     # its Nightmare/Hell level is not known
            sources.append(e)
        # a boss's minion (MonStats minion1, minion2, or FIGHT_SPAWNS) stands where its boss does, brought with it or
        # summoned in its fight (D1347.6): a boss source with no place takes its placed boss's levels
        levels_of: dict = {}
        for e in sources:
            if e["kind"] == "boss":
                ids = [a["id"] for v in (e.get("places") or {}).values() for a in v] + \
                    [m["id"] for m in e.get("maps") or ()]
                levels_of[e["id"].lower()] = tuple(dict.fromkeys(ids))
        for e in sources:
            if e["kind"] != "boss" or any(e.get(k) for k in ("places", "map_tier", "maps", "event")):
                continue
            bosses = [b.get("Id", "").strip().lower() for b in d.monstats if e["id"].lower() in
                      (b.get("minion1", "").strip().lower(), b.get("minion2", "").strip().lower())]
            bosses += [v.lower() for k, v in FIGHT_SPAWNS.items() if k.lower() == e["id"].lower()]
            more = tuple(dict.fromkeys(lid for b in bosses for lid in levels_of.get(b, ())))
            places = _boss_places(t, d, e["id"], {}, more) if more else {}
            if places:
                e["places"] = places
                e["minion_of"] = True
        _unique_slugs(sources, lambda e: e["id"])
        seen: dict = {}
        for e in sources:
            seen[e["name"]] = seen.get(e["name"], 0) + 1
        # MonStats Id (lower case) -> (fight slug, name): the monsters of a fight with one reward (D1582.1)
        self.fight_of = one_reward_fights(t)
        for e in sources:   # two sources with one name: the page tells them apart by the table's id
            if e["kind"] == "boss" and e["id"].lower() in self.fight_of:
                e["tag"] = self.fight_of[e["id"].lower()][1]    # a fight's monster by its fight's name (D1582.2)
            elif seen[e["name"]] > 1:
                e["tag"] = e["id"]
        for e in sources:
            self.rows[e["slug"]] = e.pop("_s")
        self.sources = sources
        self.source_by_slug = {e["slug"]: e for e in sources}


_BOSS_AREAS = {k.lower(): v for k, v in (BOSS_AREAS | PD2_BOSS_PLACES).items()}


def _boss_places(t: Tables, d, mid: str, home: dict, more: tuple = ()) -> dict:
    """Where a boss with no map stands, per difficulty (D1347.4): the areas the level presets or its spawn code put
    it in (BOSS_AREAS, pd2save.presets; PD2_BOSS_PLACES), those whose spawn lists name it and `more` (a minion's:
    its boss's), highest area level first. Only a label for its rows' Area cell: a boss keeps its own level, its
    drop page takes no area, and it stays one kill."""
    out = {}
    for diff in range(3):
        rows = [d.level_by_id[i] for i in tuple(_BOSS_AREAS.get(mid.lower(), ())) + tuple(more) if i in d.level_by_id]
        rows += [r for r, _ in home.get(diff, ())]
        seen, got = set(), []
        for r in sorted(rows, key=lambda r: -_area_level(r, diff)):
            lid = num(r.get("Id", ""))
            if lid in seen or not _area_level(r, diff) or ((lid in HELL_ONLY or _is_map(lid)) and diff != 2) \
                    or lid in NO_WAY_IN:     # a map level opens in Hell only (HELL_ONLY's note)
                continue
            seen.add(lid)
            got.append({"id": lid, "name": _area_label(t, r)} | _way_in(r))
        if got:
            out[DIFFICULTIES[diff]] = got
    return out


def _hell_level(lid: int) -> bool:
    """A level that opens in Hell only: a map level (operate 77 refuses 137-210 outside Hell, 103A98A0) or one of
    HELL_ONLY's event-only areas (D871.2)."""
    return _is_map(lid) or lid in HELL_ONLY


SOURCES = ("all", "game")   # what a ranking ranks: every source, or the normal game's places only (D1451.1)


def in_game(g: dict) -> bool:
    """Whether a ranking row stands in the normal game (D1451.1): in an area of the five acts, which no map, map
    tier or map event brings and which is none of the levels that open in Hell only, through a map (operate 77
    refuses Levels 137-210 outside Hell, 103A98A0) or through an event or opening (HELL_ONLY: the Pandemonium key
    sets, Rathma's opening, map event 21). Those are the maps and the ubers (Uber Tristram, Diablo Clone's level and
    the Uber Ancients' are map levels), told apart by their areas, never by a list of names. A row with no area is
    not placed in the normal game."""
    if any(g.get(k) for k in ("map_tier", "map_tiers", "maps", "map_event")):
        return False
    areas = g.get("areas") or ([g["area"]] if g.get("area") else [])
    return bool(areas) and not any(_hell_level(a["id"]) for a in areas)


def _source(source) -> str:
    if source not in SOURCES:
        raise ValueError("source must be all or game")
    return source


def _rows(r: dict, source: str) -> list:
    return r["rows"] if source == "all" else [g for g in r["rows"] if in_game(g)]


def placed(e: dict) -> bool:
    """Whether the index gives a source any place: an area, a preset place, a map, a map event or a map tier."""
    return bool(any((e.get("areas") or {}).values()) or any((e.get("places") or {}).values()) or e.get("maps")
                or e.get("event") or e.get("map_tier") or e.get("map_tiers"))


def never_spawned(e: dict) -> bool:
    """A source with no place that the game's code never spawns, nor the boss it comes with (D1347.7, D1397.1)."""
    return UNPLACED_BOSSES.get(str(e["id"]).lower()) in ("spawned_by_nothing", "minion_of_unplaced") and not placed(e)


def hell_only(e: dict) -> bool:
    """Whether a boss source stands only where a level opens in Hell only (D1375.1), from the places the index knows
    for it: its `places` (D1347.4, which leave the Hell-only levels out of Normal and Nightmare) only in Hell, or
    its maps (BOSS_LEVELS), map tier or map event (all map levels or HELL_ONLY's) and nothing else. A boss with no
    known place is not: what is not known is not taken away."""
    if e["kind"] != "boss":
        return False
    if e.get("places"):
        return set(e["places"]) == {DIFFICULTIES[2]}
    if not any(e.get(k) for k in ("maps", "map_tier", "event")):
        return False
    return all(_hell_level(m["id"]) for m in e.get("maps") or ())


def has_packs(r: dict, diff: int) -> bool:
    """Whether a Levels.txt row has champion or unique packs in a difficulty: MonUMax is not 0 (D906.3, D919.1).
    Where it is 0 (on S14 only Na-Krul's Abyss) the level's monsters are ranked as normal monsters only."""
    return bool(num(r.get(f"MonUMax{DIFF_SUFFIX[diff]}", "")))


def _way_in(r: dict) -> dict:
    """An event-only area's way in (HELL_ONLY), for the area's entry; nothing for an area one walks into."""
    w = HELL_ONLY.get(num(r.get("Id", "")))
    return {"way_in": w} if w else {}


def _area_ref(a: dict) -> dict:
    return {k: a[k] for k in ("id", "name", "way_in") if k in a}


def _index(t: Tables) -> _Index:
    d = _data(t)
    ix = d.__dict__.get("_finder_index")
    if ix is None:
        ix = d.__dict__["_finder_index"] = _Index(d.t)   # D983.1: built on the set the drop data is
    return ix


def index(t: Tables) -> dict:
    """Every item and source the finder knows, each with its slug (its page address, D854.3)."""
    ix = _index(t)
    from . import rollcheck   # rollcheck imports this module
    rolls = rollcheck.refs(t)   # D1323.1: a unique or set item the roll checker lists, which its page links
    items = [{**e, "rolls": f"{e['kind']}:{e['slug']}" in rolls} if e["kind"] in ("unique", "set") else e
             for e in ix.items]
    # D1415.1: a boss met in Hell only says so, and its drop page offers Hell only
    sources = [{**e, "hell_only": True} if hell_only(e) else e for e in ix.sources]
    return {"items": items, "sources": sources, "categories": list(CATEGORIES),
            "category_names": CATEGORY_NAMES, "gaps": _gaps(ix), "moved": dict(ix.moved)}


def _gaps(ix: _Index) -> list[str]:
    """FINDER_GAPS, its first line naming the super uniques it is about (D867.3), or left out when none is."""
    if not ix.unplaced:
        return list(FINDER_GAPS[1:])
    names = sorted(set(ix.unplaced))
    shown = ", ".join(names[:12]) + (f" and {len(names) - 12} more" if len(names) > 12 else "")
    return [f"{FINDER_GAPS[0]} These are {shown}."] + list(FINDER_GAPS[1:])


def item_slug(t: Tables, code: str) -> str | None:
    """The page slug of a base item code (a rune for the Runewords page, D854.4)."""
    for e in _index(t).items:
        if e["kind"] in ("rune", "base", "other") and e["code"] == code:
            return e["slug"]
    return None


# ----------------------------------------------------------------------------------------------
# asking the drop tool


def _inputs(difficulty, mf, players) -> int:
    diff = difficulty_index(difficulty) if isinstance(difficulty, str) else None
    if diff is None:
        raise ValueError("difficulty must be normal, nightmare or hell")
    for name, v, (lo, hi) in (("mf", mf, MF_RANGE), ("players", players, PLAYERS_RANGE)):
        if not isinstance(v, int) or isinstance(v, bool) or not lo <= v <= hi:
            raise ValueError(f"{name} must be a whole number from {lo} to {hi}")
    return diff


def _special(res: dict) -> list[dict]:
    """The ProjectDiablo.dll rules this answer counts beyond the plain treasure class drop, as a drop page shows
    them (D1396.1): [{"text": a player's words, "source": the tool's words with the code addresses, "rule": the
    brain entry, "kind"}], without the death scripts that drop nothing (D860.5)."""
    return [dict(x) for x in (res.get("pd2_rules") or {}).get("shown") or ()]


# The tool's notes a drop page shows under its best row, in a player's words (D1396.1): (start of the tool's note,
# the words or None for the note's own, the brain entry). A note none of these starts loses its code parentheses.
_NOTES = (
    ("map extras are for the killed monster itself",
     "In a map only the monster you kill gets the map's extra drops; its minions get none.",
     "map-skirmish-and-extra-full-drops"),
    ("each unique drops once per game",
     "Each unique drops once per game: a unique roll that picks one already dropped makes the item rare instead. "
     "The chances here are for a game where it has not dropped yet.", "unique-roll-already-dropped-row-becomes-rare"),
    ("the drop stops after", f"A kill drops at most {MAX_ITEMS} items; the chance counts that exactly.", None),
    ("the boss drops ", None, "dungeon-boss-delayed-drops"),
    ("PD2's own roll counts", None, "pd2-rolls-count-joined-players"),
    ("class ", "Its death script is not counted: this table set's monster row there is not the monster PD2's code "
     "expects.", "death-script-switch"),
)
_NOTES_UNSHOWN = ("area is not used here",)    # about the tool's arguments, not the game
_CODE_PARENS = re.compile(r"\s*\([^()]*(?:\.dll|\b[0-9A-Fa-f]{8}\b|\+0x)[^()]*\)")


def _note(x: str) -> dict:
    """One of the tool's notes as a drop page shows it: {"text", "rule"?, "source"? (the tool's words, when they
    differ)}."""
    text, rule = None, None
    for start, words, r in _NOTES:
        if x.startswith(start) and (start != "class " or "death script" in x):
            text, rule = words, r
            break
    text = text or _CODE_PARENS.sub("", x)
    text = text[:1].upper() + text[1:]
    out = {"text": text}
    if rule:
        out["rule"] = rule
    if text != x:
        out["source"] = x
    return out


def shown(chance: dict) -> str:
    """A chance as the page says it (D854.5): the tool's "1 in N" rounded for reading, never computed anew."""
    n = chance.get("one_in")
    if not n:
        return "never"
    if n < 1.05:
        return "about every kill"
    if n < 10:
        return f"about 1 in {n:.1f}"
    return f"about 1 in {int(round(n)):,}"


def _chance(res: dict) -> dict:
    return {**res["chance"], "text": shown(res["chance"])}


def _key(res: dict) -> tuple:
    ch = res["chance"]
    return ch.get("fraction") or (ch["probability"], ch["one_in"])


def _why(e: dict, msg: str, diff: int) -> str:
    """A refusal of the drop tool in a player's words, the same for every source it is about."""
    level = "moves up by monster level" in msg or "needs the item level" in msg
    if level and e["kind"] == "superunique":
        return (f"Super uniques in {DIFFICULTIES[diff].title()} that neither a level preset nor the game's code "
                "places, so their level is not known")
    if level:
        return "No area spawns these, so their level is not known"
    return msg.replace(e["name"], "this source") if e["name"] else msg


def _ask(t, ix, e, target, diff, mf, players, left: dict, **kw):
    try:
        res = drop_chance(t, ix.rows[e["slug"]], target, DIFFICULTIES[diff], mf=mf, players=players, paths=False,
                         **kw)
    except ValueError as ex:
        msg = str(ex)
        if "has no treasure class in" in msg or "has no quest drop" in msg:
            return None      # no drop in this difficulty: not a source here
        why = _why(e, msg, diff)
        o = left.setdefault(why, {"why": why, "count": 0, "sources": []})
        o["count"] += 1
        if e["name"] not in o["sources"] and len(o["sources"]) < 8:
            o["sources"].append(e["name"])
        return None
    return res if res["chance"]["probability"] > 0 else None


def _ref(e: dict) -> dict:
    return {k: e[k] for k in ("slug", "name", "tag") if k in e}


def _left_out(left: dict) -> list[dict]:
    return sorted(left.values(), key=lambda o: -o["count"])


def _ranking(t: Tables, item: str, diff: int, mf: int, players: int, gone: bool = False) -> dict:
    """Every source's answer for one finder item, best first, kept per table set (D860.3): at most RANKINGS_MAX
    rankings, the least used dropped first. Bounded by MAX_CALLS drop_chance calls and MAX_SECONDS of wall
    time. The groups carry the tool's not_counted ("_nc") and notes ("_notes") for the callers to pick from, and
    what was asked of their first source ("_ask"); callers copy, never change, what they get. `gone`: the target is
    a unique whose row already dropped in the game (D1050.2), so only a class or script naming its row makes it."""
    d = _data(t)
    kept = d.__dict__.setdefault("_finder_rankings", OrderedDict())
    key = (item, diff, mf, players) + ((True,) if gone else ())
    if key in kept:
        kept.move_to_end(key)
        return kept[key]
    ix = _index(t)
    target = ix.targets[item]
    if gone:
        target = _Target(target.kind, target.code, target.row, target.name, target.tc, dropped=True)
    name_of = DIFFICULTIES[diff]
    left: dict = {}
    groups: dict = {}
    calls = 0
    end = _clock() + MAX_SECONDS
    kinds: dict = {}      # source kind -> sources asked (what was checked, D860.4)

    def ask(e, **kw):
        nonlocal calls
        calls += 1
        if calls > MAX_CALLS or _clock() > end:
            raise ValueError("the drop finder's work limit was reached")
        return _ask(t, ix, e, target, diff, mf, players, left, **kw)

    for e in ix.sources:
        if never_spawned(e):
            # no fight with it happens (D1397.1): asked, and said in left_out when its row would drop the item
            res = ask(e)
            if res is not None:
                o = left.setdefault(NEVER_SPAWNED, {"why": NEVER_SPAWNED, "count": 0, "sources": []})
                o["count"] += 1
                if len(o["sources"]) < 8:
                    o["sources"].append(f"{e['name']} ({e['id']})")
            continue
        if e["kind"] == "monster":
            areas = e["areas"].get(name_of, ())
            if areas:
                kinds["monster"] = kinds.get("monster", 0) + 1
            for a in areas:
                for kind in a["kinds"]:
                    res = ask(e, area=str(a["id"]), kind=kind)
                    if res is None:
                        continue
                    g = groups.setdefault(("area", a["id"], kind, _key(res)), {
                        "kind": "monster", "monster_kind": kind, "area": _area_ref(a),
                        "monster_level": res.get("monster_level"), "chance": _chance(res),
                        "special": _special(res), "sources": [],
                        "_nc": (res.get("pd2_rules") or {}).get("not_counted") or [], "_notes": res.get("notes", []),
                        "_ask": (e["slug"], {"area": str(a["id"]), "kind": kind})})
                    if not any(s["slug"] == e["slug"] for s in g["sources"]):
                        g["sources"].append(_ref(e))
        elif e["kind"] == "superunique" and diff and e.get("areas", {}).get(name_of):
            # one row per answer: the areas where it stands at one level give one chance (D867.3)
            kinds["superunique"] = kinds.get("superunique", 0) + 1
            for a in e["areas"][name_of]:
                res = ask(e, area=str(a["id"]))
                if res is None:
                    continue
                k = ("su", e["slug"], _key(res))
                if k in groups:
                    groups[k]["areas"].append({"id": a["id"], "name": a["name"]})
                    continue
                groups[k] = {
                    "kind": "superunique", "area": {"id": a["id"], "name": a["name"]},
                    "areas": [{"id": a["id"], "name": a["name"]}],
                    "monster_level": res.get("monster_level"), "chance": _chance(res), "special": _special(res),
                    "sources": [_ref(e)],
                    "_nc": (res.get("pd2_rules") or {}).get("not_counted") or [], "_notes": res.get("notes", []),
                    "_ask": (e["slug"], {"area": str(a["id"])})}
        elif e.get("map_tiers") and diff == 2:
            # an event boss at its map's area level (D1048.1): one row per answer, tiers that agree share it
            kinds[e["kind"]] = kinds.get(e["kind"], 0) + 1
            for tier in e["map_tiers"]:
                res = ask(e, map_tier=tier)
                if res is None:
                    continue
                k = ("tiers", e["slug"], _key(res))
                if k in groups:
                    groups[k]["map_tiers"].append(tier)
                    groups[k]["map_tier"] = None
                    groups[k]["monster_level"] = None    # tiers differ in level, not in this answer
                    continue
                groups[k] = {
                    "kind": e["kind"], "area": None, "map_tier": tier, "map_tiers": [tier],
                    "monster_level": res.get("monster_level"), "chance": _chance(res), "special": _special(res),
                    "sources": [_ref(e)], "map_event": e["event"],
                    "_nc": (res.get("pd2_rules") or {}).get("not_counted") or [], "_notes": res.get("notes", []),
                    "_ask": (e["slug"], {"map_tier": tier})}
        else:
            if diff != 2 and hell_only(e):
                continue     # every place it stands opens in Hell only (D1375.1)
            fight = ix.fight_of.get(e["id"].lower()) if e["kind"] == "boss" else None
            if fight and ("fight", fight[0]) in groups:
                continue     # D1582.1: the fight's reward is one, already ranked with its first monster
            kinds[e["kind"]] = kinds.get(e["kind"], 0) + 1
            kw = {"map_tier": e["map_tier"]} if e.get("map_tier") else {}
            res = ask(e, **kw)
            if res is None:
                continue
            if fight:
                # one row for the fight (D1582.1): named and linked as the fight, its chance per fight; the source
                # keeps the first monster's slug, which the planner and the AI's ranking look sources up by
                home = (e.get("places") or {}).get(name_of)
                groups[("fight", fight[0])] = {
                    "kind": e["kind"], "area": _area_ref(home[0]) if home else None, "map_tier": None,
                    "monster_level": res.get("monster_level"), "per": "fight",
                    "chance": {**_chance(res), "text": shown(res["chance"]) + " per fight"}, "special": _special(res),
                    "sources": [{"slug": e["slug"], "name": fight[1], "fight": fight[0]}],
                    "_nc": (res.get("pd2_rules") or {}).get("not_counted") or [], "_notes": res.get("notes", []),
                    "_ask": (e["slug"], kw)}
                continue
            # D1323.4: a super unique in Normal, whose level is its own, still stands where its presets place it: the
            # row shows that area (the first), as in Nightmare and Hell, and stays one kill (no `areas`, _units); so
            # does a boss where the presets, its spawn code or the spawn lists put it (`places`, D1347.4)
            home = ((e.get("areas") if e["kind"] == "superunique" else e.get("places")) or {}).get(name_of)
            groups[("one", e["slug"])] = {
                "kind": e["kind"], "area": _area_ref(home[0]) if home else None,
                "map_tier": e.get("map_tier"),
                "monster_level": res.get("monster_level"), "chance": _chance(res), "special": _special(res),
                "sources": [_ref(e)], **({"maps": e["maps"]} if e.get("maps") else {}),
                **({"map_event": e["event"]} if e.get("event") else {}),
                "_nc": (res.get("pd2_rules") or {}).get("not_counted") or [], "_notes": res.get("notes", []),
                "_ask": (e["slug"], kw)}
    for e in ix.shut:      # a NO_WAY_IN area's monsters: asked, and said in left_out when they drop it (D881.1)
        if e["diff"] != diff:
            continue
        for kind in e["kinds"]:
            calls += 1
            if calls > MAX_CALLS or _clock() > end:
                raise ValueError("the drop finder's work limit was reached")
            try:
                res = drop_chance(t, e["_s"], target, name_of, mf=mf, players=players, area=str(e["area"]),
                                  kind=kind, paths=False)
            except ValueError:
                continue
            if res["chance"]["probability"] > 0:
                why = NO_WAY_IN[e["area"]]
                o = left.setdefault(why, {"why": why, "count": 0, "sources": []})
                o["count"] += 1
                if e["name"] not in o["sources"] and len(o["sources"]) < 8:
                    o["sources"].append(e["name"])
                break
    rows = sorted(groups.values(), key=lambda g: (-g["chance"]["probability"], g["sources"][0]["name"]))
    out = {"rows": rows, "left_out": _left_out(left), "checked": calls, "kinds": kinds}
    kept[key] = out
    while len(kept) > RANKINGS_MAX:
        kept.popitem(last=False)
    return out


def _public(g: dict) -> dict:
    return {k: v for k, v in g.items() if not k.startswith("_")}


def find_item(t: Tables, item: str, difficulty: str = "hell", mf: int = 0, players: int = 1,
              limit: int = MAX_ROWS, dropped: list | None = None, source: str = "all") -> dict:
    """Where `item` (a slug from `index`) drops in `difficulty`, best chance per kill first (D854.1); `source`
    "game" ranks only the rows in_game keeps, before the cut to `limit` (D1451.1). `dropped`:
    unique items (names or UniqueItems rows) already dropped in this game, as drop_chance takes them (D1040.2,
    D1050.2): a dropped unique target is ranked by what still makes it, and each shown row of a unique or base
    target gets `becomes_rare`, the share of that source's drop the already-dropped uniques make rare instead."""
    diff = _inputs(difficulty, mf, players)
    source = _source(source)
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= MAX_ROWS:
        raise ValueError(f"limit must be a whole number from 1 to {MAX_ROWS}")
    ix = _index(t)
    entry = ix.item_by_slug.get(item) if isinstance(item, str) else None
    if entry is None:
        raise ValueError("no such item in the drop finder")
    d = _data(t)
    try:
        rows_gone = _dropped_rows(d, dropped)
    except ValueError as ex:
        raise ValueError(f"uniques already dropped: {ex}") from None
    target = ix.targets[item]
    gone = bool(target.kind == "unique" and target.row in rows_gone and limited(d, target.code, target.row))
    r = _ranking(t, item, diff, mf, players, gone)
    every = _rows(r, source)
    rows = every[:limit]
    not_counted: list[str] = []
    for g in rows:
        for x in g["_nc"]:
            if x not in not_counted:
                not_counted.append(x)
    shown_rows = [_public(g) for g in rows]
    for g, pub in zip(rows, shown_rows):
        if not g.get("area") and not g.get("maps") and _place(g):
            pub["place"] = _place(g)      # where a row with no area stands: a map event's or a map tier's words (D1397.2)
        if g.get("map_event") and event_info(g["map_event"], g.get("map_tiers")):
            pub["event"] = event_info(g["map_event"], g.get("map_tiers"))     # D1578.1: named, its odds per map
    out = {"item": _item_ref(entry), "difficulty": DIFFICULTIES[diff], "mf": mf, "players": players, "party": 1,
           "rows": shown_rows, "found": len(every), "checked": r["checked"],
           "left_out": r["left_out"], "not_counted": not_counted,
           "best_notes": [_note(x) for x in rows[0]["_notes"] if x not in _NOTES_UNSHOWN] if rows else [], "gaps": _gaps(ix)}
    if source != "all":
        out["source"] = source
    if dropped is not None:
        out["dropped"] = [{"row": i, "name": t.unique_name(i)} for i in sorted(rows_gone)]
        out["target_dropped"] = gone
    gone_rows = sorted(rows_gone) if dropped is not None and rows_gone else None
    if target.kind == "base" and _runeword_base(t, target.code):
        # D1507.3: each row's normal or superior, ethereal and socket-count chances, from the quality shares on the
        # row's likeliest path (the same answer gives becomes_rare, D1050.2); and the places best for those
        split = _splits(t, ix, r, target, diff, mf, players, gone_rows)
        for g, pub in zip(rows, shown_rows):
            q, extra = split[id(g)]
            pub.update(extra)
            if gone_rows:
                pub["becomes_rare"] = None if q is None else q.get("unique_becomes_rare", 0.0)
        best = sorted((g for g in every if (split[id(g)][1].get("normal_or_superior") or {}).get("probability")),
                      key=lambda g: (-split[id(g)][1]["normal_or_superior"]["probability"], g["sources"][0]["name"]))
        out["normal_or_superior_rows"] = [{**_public(g), **split[id(g)][1]} for g in best[:BEST_PLAIN_ROWS]]
        for g, pub in zip(best[:BEST_PLAIN_ROWS], out["normal_or_superior_rows"]):
            if not g.get("area") and not g.get("maps") and _place(g):
                pub["place"] = _place(g)
            if g.get("map_event") and event_info(g["map_event"], g.get("map_tiers")):
                pub["event"] = event_info(g["map_event"], g.get("map_tiers"))     # D1578.1
        out["base_split"] = {"ethereal_ok": forge.can_be_ethereal(t, target.code), "note": SPLIT_NOTE}
    elif gone_rows:      # a unique, or a ring, amulet, charm or jewel base (D1050.2)
        for g, pub in zip(rows, shown_rows):
            pub["becomes_rare"] = _becomes_rare(t, ix, g, target, diff, mf, players, gone_rows)
    return out


def _runeword_base(t, code: str) -> bool:
    """A weapon or an armour (D1507.3): what drops normal, superior, ethereal or socketed; a rune, gem or charm gets
    no split."""
    d = t.item(code)
    return bool(d and d.kind in ("weapon", "armor"))


BEST_PLAIN_ROWS = 10   # the places best for a normal or superior base, beside the ranking (D1507.3)


def _splits(t, ix, r, target, diff, mf, players, gone_rows) -> dict:
    """{id(row): (likeliest-path quality or None, its _runeword_ready fields)} for every row of a base ranking, kept
    with the ranking per already-dropped list (the ranking's key holds the item, difficulty, MF and players)."""
    kept = r.setdefault("_splits", {})
    key = tuple(gone_rows or ())
    got = kept.get(key)
    if got is None:
        eth = forge.can_be_ethereal(t, target.code)
        got = {}
        for g in r["rows"]:
            q = _likeliest_quality(t, ix, g, target, diff, mf, players, gone_rows)
            got[id(g)] = (q, _runeword_ready(t, target.code, g, q, diff, eth))
        if len(kept) >= 4:
            kept.clear()
        kept[key] = got
    return got


SPLIT_NOTE = ("Normal or superior, ethereal and the socket counts use the quality odds on each place's likeliest "
              "treasure class path. Bosses and other classes that drop only magic or better items give never. "
              "Ethereal is 5 in 100 of the normal or superior drops where the base can be ethereal; sockets come 33 "
              "times in 100, each count from 1 to the most as likely, but never more than the base's size allows.")
ETHEREAL_IN = _BRAIN["ethereal-roll-set-items-and-plus-25-percent"]["drop_chance"]   # 5 in 100


def _likeliest_quality(t, ix, g, target, diff, mf, players, dropped) -> dict | None:
    """The tool's quality shares on one ranking row's likeliest path, for its first source (`quality_on_likeliest_path`
    of a base target); None when it gives none."""
    slug, kw = g["_ask"]
    try:
        res = drop_chance(t, ix.rows[slug], target, DIFFICULTIES[diff], mf=mf, players=players, paths=True,
                          dropped=dropped, **kw)
    except ValueError:
        return None
    return (res.get("breakdown") or {}).get("quality_on_likeliest_path")


def _per_kill(p: float) -> dict:
    out = {"probability": float(f"{p:.4g}"), "one_in": None}
    if p > 0:
        n = 1 / p
        out["one_in"] = round(n, 1) if n < 1000 else int(round(n))
    out["text"] = shown(out)
    return out


def _runeword_ready(t, code, g, q, diff, eth) -> dict:
    """A base row's `normal_or_superior` chance per kill (its chance x the superior and normal shares), `ethereal`
    (that x 5 in 100, where the base can be ethereal) and `sockets` ([{sockets, chance per kill}] of a normal or
    superior drop at the row's item level, the monster level): D1507.3. {} when the tool gives no quality."""
    if q is None or "normal" not in q:
        return {}
    ns = g["chance"]["probability"] * (q.get("superior", 0.0) + q.get("normal", 0.0))
    out = {"normal_or_superior": _per_kill(ns)}
    if eth:
        out["ethereal"] = _per_kill(ns * ETHEREAL_IN[0] / ETHEREAL_IN[1])
    lvl = g.get("monster_level")
    if isinstance(lvl, int) and ns > 0:
        out["sockets"] = [{"sockets": k, **_per_kill(ns * float(c))} for k, c in DS.counts(t, code, lvl, diff)]
    return out


def _becomes_rare(t, ix, g, target, diff, mf, players, dropped: list) -> float | None:
    """The share of one ranking row's drop that the already-dropped uniques make rare instead (D1050.2), as
    drop_chance gives it for the row's first source: a unique target's `already_dropped.becomes_rare` (of its unique
    pick), a base target's `unique_becomes_rare` (of the base's drops, on the likeliest path); None when the tool
    gives none."""
    slug, kw = g["_ask"]
    try:
        res = drop_chance(t, ix.rows[slug], target, DIFFICULTIES[diff], mf=mf, players=players,
                          paths=target.kind == "base", dropped=dropped, **kw)
    except ValueError:
        return None
    bd = res.get("breakdown") or {}
    if target.kind == "unique":
        return ((bd.get("pick_among_uniques") or {}).get("already_dropped") or {}).get("becomes_rare")
    q = bd.get("quality_on_likeliest_path")
    return None if q is None else q.get("unique_becomes_rare", 0.0)


def _item_ref(entry: dict) -> dict:
    return {k: entry[k] for k in ("slug", "name", "kind", "code", "level") if k in entry} \
        | ({"base": entry["base"]} if "base" in entry else {})


# ----------------------------------------------------------------------------------------------
# the chat's ranking (D860.1): one item by name, the best few sources, what was checked and left out

_ADDR = re.compile(r"\s*\((?:ProjectDiablo\.dll|D2Game|D2Common)[^)]*\)")
_NORM = re.compile(r"[^a-z0-9]+")
KIND_WORDS = {"boss": "bosses (act, uber, map, dungeon and unique-map bosses, and monsters with a death script)",
              "superunique": "super uniques", "monster": "monsters an area or map spawns (normal, champion "
                                                          "and unique)"}


def find_slug(t: Tables, name: str) -> tuple[str, list[str]]:
    """The finder slug for an item as a player names it: the drop tool's own name lookup first (a slug, a
    code, a name, "Ber" for the Ber Rune), then the closest finder name for a misspelling ("tyrreals
    might"). Returns (slug, other names it could have meant). ValueError when nothing is close."""
    ix = _index(t)
    s = (name or "").strip() if isinstance(name, str) else ""
    if not s or len(s) > 80:
        raise ValueError("give an item name (at most 80 characters)")
    if s in ix.item_by_slug:
        return s, []
    if s in ix.moved:   # D1532.2: an old stack row's slug is its current item
        return ix.moved[s], []
    try:
        tgt = _resolve_item(ix.d, s)
    except ValueError:
        tgt = None
    if tgt is not None and tgt.kind != "tc":
        for e in ix.items:
            got = ix.targets[e["slug"]]
            if got.kind == tgt.kind and (got.row == tgt.row if tgt.kind in ("unique", "set") else
                                          got.code == tgt.code):
                return e["slug"], []
    want = _NORM.sub("", clean(s).lower().replace("'", ""))
    names = {}
    for e in ix.items:
        names.setdefault(_NORM.sub("", e["name"].lower().replace("'", "")), []).append(e)
    close = difflib.get_close_matches(want, list(names), n=4, cutoff=0.75)
    if not close:
        raise ValueError(f"no item matches {s[:40]!r}")
    order = {"unique": 0, "set": 1, "rune": 2, "other": 3, "base": 4}
    best = sorted(names[close[0]], key=lambda e: order.get(e["kind"], 9))
    others = [names[c][0]["name"] for c in close[1:]]
    return best[0]["slug"], others


def _place(g: dict) -> str | None:
    if g.get("area"):
        a = g["area"]
        return a["name"] + (f" ({a['way_in']})" if a.get("way_in") else "")
    maps = g.get("maps") or []
    if maps:
        return ", ".join(m["name"] + (f" ({TIER_WORDS[m['tier']]})" if m.get("tier") else "") for m in maps[:3])
    if g.get("map_event"):
        # a rolled event comes on any map whose level rolls one: the tiers EVENT_MAP_TIERS names (D1397.2), named
        # and with its odds per map opened (D1578.1)
        ev = event_info(g["map_event"], g.get("map_tiers"))
        return f"{ev['where']} with {ev['name']}: {ev['per_map']}" if ev else "a map, with a map event"
    if g.get("map_tier"):
        return f"a {TIER_WORDS[g['map_tier']]}"
    return None


def _why_special(g: dict) -> list[str]:
    """What makes a source more than a plain treasure class drop, without the code addresses (D860.5)."""
    out = []
    for x in g["special"]:
        if x.get("kind") == "map":
            continue       # every map boss has these; they tell nothing about this one
        x = _ADDR.sub("", x["text"])
        out.append(x if len(x) <= 240 else x[:240].rsplit(" ", 1)[0] + " ...")
    return out[:2]


def rank(t: Tables, item: str, difficulty: str = "hell", mf: int = 0, players: int = 1, top: int = 3) -> dict:
    """The chat's "where / best place to find X" answer (D860.1): `find_item`'s ranking of every source the
    drop tool models, for an item by name, cut to the `top` best sources with where they stand, what makes
    each special, what kinds of source were checked and what was left out and why."""
    diff = _inputs(difficulty, mf, players)
    if not isinstance(top, int) or isinstance(top, bool) or not 1 <= top <= TOP_MAX:
        raise ValueError(f"top must be a whole number from 1 to {TOP_MAX}")
    sl, others = find_slug(t, item)
    entry = _index(t).item_by_slug[sl]
    r = _ranking(t, sl, diff, mf, players)
    ix = _index(t)
    picked, seen = [], set()
    for g in r["rows"]:
        if len(picked) == top:
            break
        if g["kind"] in ("boss", "superunique"):
            # a super unique and the MonStats boss row it is made of (The Summoner, class summoner) are one kill
            e = ix.source_by_slug[g["sources"][0]["slug"]]
            one = ((e.get("class") or e["id"]).lower(), g["chance"]["probability"])
            if one in seen:
                continue
            seen.add(one)
        picked.append(g)
    best = []
    for i, g in enumerate(picked, 1):
        names = [s["name"] for s in g["sources"]]
        row = {"rank": i, "source": ", ".join(names[:3]) + (f" and {len(names) - 3} more" if len(names) > 3 else ""),
               "source_kind": g["kind"] if g["kind"] != "monster" else f"{g['monster_kind']} monster",
               "where": _place(g), "chance": g["chance"]["text"], "one_in": g["chance"].get("one_in"),
               "probability": g["chance"]["probability"]}
        if g.get("monster_level"):
            row["monster_level"] = g["monster_level"]
        if g.get("map_event"):
            row["map_event"] = g["map_event"]
            ev = event_info(g["map_event"], g.get("map_tiers"))
            if ev:
                row["map_event_name"], row["map_event_per_map"] = ev["name"], ev["per_map"]     # D1578.1
        sp = _why_special(g)
        if sp:
            row["special"] = sp
        best.append(row)
    nc: list = []
    for g in picked:
        for x in g["_nc"]:
            if x not in nc:
                nc.append(x)
    out = {"item": _item_ref(entry), "difficulty": DIFFICULTIES[diff], "mf": mf, "players": players,
           "best": best, "sources_that_drop_it": len(r["rows"]), "drop_chance_calls": r["checked"],
           "checked": [f"{n} {KIND_WORDS[k]}" for k, n in sorted(r["kinds"].items(), key=lambda x: x[0])],
           "left_out": [{"why": o["why"], "count": o["count"], "examples": o["sources"][:4]} for o in r["left_out"]],
           "not_ranked": list(FINDER_GAPS[1:]), "not_counted": nc[:6]}
    if others:
        out["also_close"] = others
    kinds = {b["source_kind"] for b in best}
    if len(kinds) > 1 or any(b.get("map_event") for b in best) or \
            (any(b.get("where") for b in best) and any(not b.get("where") for b in best)):
        out["per_kill"] = ("Chances are per kill: these sources differ in how long a kill or a run takes, "
                           "so the best per kill need not be the best per hour.")
        if any(b.get("map_event_per_map") for b in best):
            out["per_kill"] += EVENT_PER_KILL     # D1578.1
    if not best:
        out["none"] = f"Nothing the drop tool models drops {entry['name']} in {DIFFICULTIES[diff].title()}."
    return out


def _low_life_edge(e: dict) -> bool:
    """The source's death script has drops a think below 1% of its life adds (D1202.1: treasurefallenMap's
    ("full", 9, 1)), so `low_life_think` changes its answer (D1207.1)."""
    return any(v["id"] == e.get("id") and any(f[0] == "full" and len(f) > 2 and f[2] for f in v["effects"])
               for v in DEATH_SCRIPTS.values())


def source_drops(t: Tables, source: str, difficulty: str = "hell", mf: int = 0, players: int = 1,
                 area: int | None = None, kind: str | None = None, category: str = "rune",
                 offset: int = 0, low_life_think: bool = False) -> dict:
    """What `source` (a slug from `index`) drops of `category`: items offset..offset+CHUNK of that category in
    the index's order, best chance per kill first (D854.1). `next` is the offset of the next call, or None.
    `low_life_think` (D1207.1): drops.drop_chance's option, for a source whose death script has that edge; the
    answer's `low_life_think` says whether the source has it (absent: it has not)."""
    if not isinstance(low_life_think, bool):
        raise ValueError("low_life_think must be true or false")
    diff = _inputs(difficulty, mf, players)
    ix = _index(t)
    e = ix.source_by_slug.get(source) if isinstance(source, str) else None
    if e is None:
        raise ValueError("no such monster in the drop finder")
    if category not in CATEGORIES:
        raise ValueError("category must be one of " + ", ".join(CATEGORIES))
    cat = [x for x in ix.items if x["kind"] == category]
    if not isinstance(offset, int) or isinstance(offset, bool) or not 0 <= offset <= len(cat) \
            or offset % CHUNK:
        raise ValueError(f"offset must be a multiple of {CHUNK} from 0 to {len(cat)}")
    name_of = DIFFICULTIES[diff]
    if diff != 2 and hell_only(e):
        # D1415.1: every place the index knows for it opens in Hell only (D1375.1), so no kill in this difficulty
        raise ValueError(f"{e['name']} is met only in Hell: every place it stands opens in Hell only")
    kw: dict = {}
    where = None
    if e["kind"] == "monster":
        areas = e["areas"].get(name_of) or []
        if not areas:
            raise ValueError(f"{e['name']} does not spawn in any area in {name_of}")
        if area is None:
            a = areas[0]
        else:
            a = next((x for x in areas if isinstance(area, int) and x["id"] == area), None)
            if a is None:
                raise ValueError(f"{e['name']} does not spawn in that area in {name_of}")
        kind = kind or a["kinds"][0]
        if kind not in a["kinds"]:
            raise ValueError(f"in {a['name']} {e['name']} comes as " + ", ".join(a["kinds"]))
        kw = {"area": str(a["id"]), "kind": kind}
        where = _area_ref(a)
    elif e["kind"] == "superunique" and diff and (e.get("areas") or {}).get(name_of):
        # where its level presets place it (D867.3): the highest area unless one is asked for
        if kind is not None:
            raise ValueError("kind is for a monster an area spawns")
        areas = e["areas"][name_of]
        a = areas[0] if area is None else next((x for x in areas if isinstance(area, int) and x["id"] == area), None)
        if a is None:
            raise ValueError(f"{e['name']} does not stand in that area")
        kw = {"area": str(a["id"])}
        where = {"id": a["id"], "name": a["name"]}
    else:
        if area is not None or kind is not None:
            raise ValueError("area and kind are for a monster an area spawns")
        if e.get("map_tier"):
            kw["map_tier"] = e["map_tier"]
        elif e.get("map_tiers") and diff == 2:
            kw["map_tier"] = e["map_tiers"][-1]     # an event boss: the highest tier's area level (D1048.1)
    edge = _low_life_edge(e)
    if edge and low_life_think:
        kw["low_life_think"] = True
    left: dict = {}
    rows, level, notes, not_counted = [], None, None, []
    for x in cat[offset:offset + CHUNK]:
        res = _ask(t, ix, e, ix.targets[x["slug"]], diff, mf, players, left, **kw)
        if res is None:
            continue
        if notes is None:
            level, notes = res.get("monster_level"), res.get("level_from")
        for n in (res.get("pd2_rules") or {}).get("not_counted") or ():
            if n not in not_counted:
                not_counted.append(n)
        rows.append({"item": {k: x[k] for k in ("slug", "name", "kind", "level") if k in x}
                     | ({"base": x["base"]} if "base" in x else {}),
                     "chance": _chance(res), "special": _special(res)})
    rows.sort(key=lambda r: (-r["chance"]["probability"], r["item"]["name"]))
    nxt = offset + CHUNK if offset + CHUNK < len(cat) else None
    return {"source": {k: e[k] for k in ("slug", "name", "kind", "id", "map_tier", "tag") if k in e},
            "difficulty": name_of, "mf": mf, "players": players, "party": 1, "area": where,
            "monster_kind": kw.get("kind"), "monster_level": level, "level_from": notes,
            "category": category, "offset": offset, "next": nxt, "total": len(cat), "rows": rows,
            "left_out": _left_out(left), "not_counted": not_counted} \
        | ({"low_life_think": low_life_think} if edge else {})


# ----------------------------------------------------------------------------------------------
# the chat's group ranking (D873.1): "best area for Vex to Zod", "where to farm keys"

GROUP_MAX = 16          # items one group ranking takes (Lem to Zod is 14 runes)
GROUP_SECONDS = 20.0    # wall time one group ranking may spend on rankings not kept yet (LAN: 30 s a request)
CPU_MARGIN = 1.5        # CPU seconds a capped process (bisburg.com's workspace, RLIMIT_CPU) keeps in hand
# Named groups the game's own files define (D873.2): "keys" are the inputs of the cube row that opens a
# Pandemonium portal, CubeMain op 28, param 1, min diff 2 (PD2's 103667B0, brain pandemonium-portal-pd2-choice).
# "high runes" and "mid runes" are the owner's words, not the game's (owner 2026-11-24, D873.7): high runes are
# Lo to Zod, mid runes Lem to the rune below the high runes (Ohm), by Misc.txt rune code in the tables' order.
HIGH_RUNES = ("r28", "r33")     # Lo, Zod
MID_FROM = "r20"                # Lem
GROUPS = ("keys", "high_runes", "mid_runes")
GROUP_HOW = ("chance per kill that at least one item of the group drops: 1 - (1 - p1)(1 - p2)..., each p one "
             "drop_chance answer for one item at this source, the items taken as dropping independently of "
             "each other (for rare items the same as adding the chances up)")
_cpu = time.process_time


def _cpu_left() -> float:
    """CPU seconds this process may still use before its RLIMIT_CPU soft limit, less CPU_MARGIN; infinite
    when it has none (the save host's save tool). bisburg.com's workspace caps itself at 10 s, table load included."""
    try:
        import resource
        soft = resource.getrlimit(resource.RLIMIT_CPU)[0]
    except (ImportError, OSError, ValueError, AttributeError):
        return float("inf")
    if soft == resource.RLIM_INFINITY or soft < 0:
        return float("inf")
    return soft - _cpu() - CPU_MARGIN


def _keys(t: Tables) -> list[str]:
    """The Pandemonium keys as CubeMain names them: the inputs of the enabled op 28, param 1, min diff 2 row."""
    out: list[str] = []
    for r in t.extra("CubeMain.txt"):
        if (num(r.get("enabled", "")) == 1 and r.get("op", "").strip() == "28" and r.get("param", "").strip() == "1"
                and r.get("min diff", "").strip() == "2"):
            for i in range(1, 8):
                code = r.get(f"input {i}", "").strip().strip('"').split(",")[0].strip()
                if code and code not in out:
                    out.append(code)
    if not out:
        raise ValueError("this build's CubeMain has no Pandemonium key row")
    return out


def _rune_range(t: Tables, spec: str) -> list[str]:
    """The runes from one to the other in the tables' order ("Vex to Zod", "Pul to Zod"): finder slugs."""
    parts = re.split(r"\s+(?:to|through|-)\s+|\s*-\s*(?=\S)", spec.strip(), maxsplit=1, flags=re.I) \
        if isinstance(spec, str) else []
    if len(parts) != 2 or not all(p.strip() for p in parts):
        raise ValueError("runes is two runes, the lowest first, e.g. 'Vex to Zod'")
    runes = [e for e in _index(t).items if e["kind"] == "rune"]
    at = {e["slug"]: i for i, e in enumerate(runes)}
    ends = []
    for p in parts:
        sl, _ = find_slug(t, p.strip())
        if sl not in at:
            raise ValueError(f"{p.strip()[:40]!r} is not a rune")
        ends.append(at[sl])
    lo, hi = sorted(ends)
    return [e["slug"] for e in runes[lo:hi + 1]]


def _named_runes(t: Tables, group: str) -> tuple[list[str], str]:
    """high_runes or mid_runes (D873.7): finder slugs in rune order and the label naming the range."""
    runes = [e for e in _index(t).items if e["kind"] == "rune"]
    at = {e["code"]: i for i, e in enumerate(runes)}
    if HIGH_RUNES[0] not in at or HIGH_RUNES[1] not in at or MID_FROM not in at:
        raise ValueError("this build's tables lack a rune the high and mid runes are named by")
    lo, hi = (at[HIGH_RUNES[0]], at[HIGH_RUNES[1]]) if group == "high_runes" else (at[MID_FROM], at[HIGH_RUNES[0]] - 1)
    got = runes[lo:hi + 1]
    word = "high runes" if group == "high_runes" else "mid runes"
    return [e["slug"] for e in got], f"{word} ({got[0]['name']} to {got[-1]['name']})"


def group_slugs(t: Tables, items=None, runes=None, group=None) -> tuple[list[str], str]:
    """The finder slugs of a group and its label: `group` (GROUPS), a rune range, item names, or several of
    these together, each item once; runes in rune order, lowest first, then the rest as given (D873.3)."""
    ix = _index(t)
    slugs: list[str] = []
    label = []
    if group is not None:
        g = re.sub(r"[\s-]+", "_", str(group).strip().lower())
        if g not in GROUPS:
            raise ValueError("group must be one of " + ", ".join(GROUPS))
        if g == "keys":
            for c in _keys(t):
                sl = next((e["slug"] for e in ix.items if e["kind"] in ("other", "base", "rune") and e["code"] == c),
                          None)
                if sl is None:
                    raise ValueError(f"the drop finder has no item {c}")
                slugs.append(sl)
            label.append("the Pandemonium keys")
        else:
            got, word = _named_runes(t, g)
            slugs += got
            label.append(word)
    if runes is not None:
        slugs += _rune_range(t, runes)
        label.append(f"runes {str(runes).strip()[:40]}")
    if items is not None:
        if not isinstance(items, (list, tuple)) or not all(isinstance(x, str) for x in items):
            raise ValueError("items is a list of item names")
        if len(items) > GROUP_MAX:
            raise ValueError(f"at most {GROUP_MAX} items")
        for x in items:
            slugs.append(find_slug(t, x)[0])
        if items:
            label.append("items asked")
    out = list(dict.fromkeys(slugs))
    if not out:
        raise ValueError("give items, runes or group")
    if len(out) > GROUP_MAX:
        raise ValueError(f"at most {GROUP_MAX} items in a group")
    order = {e["slug"]: i for i, e in enumerate(e for e in ix.items if e["kind"] == "rune")}
    rune_part = sorted((s for s in out if s in order), key=order.get)
    return rune_part + [s for s in out if s not in order], ", ".join(label)


def combine(ps) -> float:
    """At least one of independent events with chances `ps` (D873.1): 1 - (1 - p1)(1 - p2)..., 4 digits."""
    miss = 1.0
    for p in ps:
        if not 0 <= p <= 1:
            raise ValueError("a chance is from 0 to 1")
        miss *= 1 - p
    return float(f"{1 - miss:.4g}")


def _units(rows: list[dict]):
    """One item's ranking rows as kills: (unit key, row) per monster in an area, super unique in an area, or
    boss. A row lists every monster with that answer, so each monster becomes its own unit."""
    for g in rows:
        if g["kind"] == "monster":
            for s in g["sources"]:
                yield ("area", g["area"]["id"], g["monster_kind"], s["slug"]), g, s
        elif g.get("areas"):      # a super unique where its level presets place it (D867.3)
            for a in g["areas"]:
                yield ("su", g["sources"][0]["slug"], a["id"]), g, g["sources"][0]
        elif g.get("map_tiers"):  # an event boss in a map of each tier (D1048.1)
            for k in g["map_tiers"]:
                yield ("tier", g["sources"][0]["slug"], k), g, g["sources"][0]
        else:
            yield ("one", g["sources"][0]["slug"]), g, g["sources"][0]


def plan_part(t: Tables, item: str, difficulty: str = "hell", mf: int = 0, players: int = 1,
              source: str = "all") -> dict:
    """One item's whole ranking for the farming planner (D1115.1): every row `find_item` ranks (not only the first
    MAX_ROWS), in the same order, in a short form pd2web keeps one of per item and settings and combines for a list
    itself (webui/dropplan.py), so a list of six items asks for six rankings at most, each one worker call on
    bisburg.com. A row: `k` kind, `mk` monster kind, `a` area id, `as` a super unique's area ids, `mt` map tier,
    `mts` an event boss's map tiers, `maps` [id, name, tier], `ev` map event, `evt` the tiers a rolled event with no
    `mts` comes on (D1427.1), `lvl` monster level, `p` probability
    and `t` the finder's text of it, `s` indices into `src` ([slug, name, tag]), `sp` how many special rules it
    counts, `nc` indices into `not_counted`. `areas` names every area id: [id, name, way in]; `tier_words`
    [tier, TIER_WORDS words]. `source` "game": only
    the rows in_game keeps (D1451.1)."""
    diff = _inputs(difficulty, mf, players)
    source = _source(source)
    ix = _index(t)
    entry = ix.item_by_slug.get(item) if isinstance(item, str) else None
    if entry is None:
        raise ValueError("no such item in the drop finder")
    r = _ranking(t, item, diff, mf, players)
    nc: list[str] = []
    src: dict = {}
    areas: dict = {}

    def area(a) -> int:
        if a["id"] not in areas:
            areas[a["id"]] = [a["id"], a["name"], a.get("way_in") or ""]
        return a["id"]

    rows = []
    for g in _rows(r, source):
        row = {"k": g["kind"], "p": g["chance"]["probability"], "t": g["chance"]["text"],
               "s": [src.setdefault(s["slug"], (len(src), [s["slug"], s["name"], s.get("tag") or ""]))[0]
                     for s in g["sources"]]}
        if g.get("monster_kind"):
            row["mk"] = g["monster_kind"]
        if g.get("area"):
            row["a"] = area(g["area"])
        if g.get("areas"):
            row["as"] = [area(a) for a in g["areas"]]
        if g.get("map_tier"):
            row["mt"] = g["map_tier"]
        if g.get("map_tiers"):
            row["mts"] = list(g["map_tiers"])
        if g.get("maps"):
            row["maps"] = [[m.get("id"), m.get("name"), m.get("tier")] for m in g["maps"]]
        if g.get("map_event"):
            row["ev"] = g["map_event"]
            if not g.get("map_tiers") and g["map_event"] in _EVENT_ROLL["map_event_rolled"]:
                row["evt"] = list(EVENT_MAP_TIERS)     # the tiers _place names for it (D1397.2, D1427.1)
        if g.get("monster_level") is not None:
            row["lvl"] = g["monster_level"]
        if g.get("special"):
            row["sp"] = len(g["special"])
        idx = []
        for x in g["_nc"]:
            if x not in nc:
                nc.append(x)
            idx.append(nc.index(x))
        if idx:
            row["nc"] = idx
        rows.append(row)
    return {"item": _item_ref(entry), "difficulty": DIFFICULTIES[diff], "mf": mf, "players": players,
            "rows": rows, "found": len(rows), "checked": r["checked"], "left_out": r["left_out"],
            "not_counted": nc, "src": [v[1] for v in sorted(src.values())], "areas": list(areas.values()),
            "how": GROUP_HOW, "tier_words": [[k, w] for k, w in sorted(TIER_WORDS.items())],
            "events": {str(ev): {k: v for k, v in info.items() if k in ("name", "rule", "per_map")}
                       for ev in sorted({x["ev"] for x in rows if "ev" in x})
                       for info in [event_info(ev)] if info},      # D1578.1: each event's name and odds per map
            **({"source": source} if source != "all" else {})}


def rank_group(t: Tables, items=None, runes=None, group=None, difficulty: str = "hell", mf: int = 0,
               players: int = 1, top: int = 3) -> dict:
    """The chat's "best area for a group of items" answer (D873.1): each item's ranking of every source as
    `rank` makes it (kept, D860.3), combined per kill and source (`combine`), the best `top` kills first, with
    the items that make most of each chance. Rankings not kept yet stop at GROUP_SECONDS of wall time or at
    the process's CPU limit; the items not reached are said in `items_not_ranked`."""
    diff = _inputs(difficulty, mf, players)
    if not isinstance(top, int) or isinstance(top, bool) or not 1 <= top <= TOP_MAX:
        raise ValueError(f"top must be a whole number from 1 to {TOP_MAX}")
    slugs, label = group_slugs(t, items, runes, group)
    ix = _index(t)
    kept = _data(t).__dict__.setdefault("_finder_rankings", OrderedDict())
    start, est = _clock(), 0.0
    ranked, not_ranked = [], []
    for sl in slugs:
        if (sl, diff, mf, players) not in kept:
            left = min(GROUP_SECONDS - (_clock() - start), _cpu_left())
            if ranked and est > left:
                not_ranked.append(sl)
                continue
            t0 = _clock()
            try:
                r = _ranking(t, sl, diff, mf, players)
            except ValueError:
                not_ranked.append(sl)
                continue
            est = max(est, _clock() - t0)
        else:
            r = _ranking(t, sl, diff, mf, players)
        ranked.append((sl, r))
    if not ranked:
        raise ValueError("the drop finder's work limit was reached")
    # kill -> {"g": a row of it, "s": the source, "p": {item slug: probability}, "rows": {item slug: row}}
    kills: dict = {}
    for sl, r in ranked:
        for key, g, s in _units(r["rows"]):
            k = kills.setdefault(key, {"g": g, "s": s, "p": {}, "rows": {}})
            k["p"][sl] = g["chance"]["probability"]
            k["rows"][sl] = g
    for k in kills.values():
        k["c"] = combine(k["p"].values())
        k["by"] = sorted(k["p"], key=lambda x: -k["p"][x])
        k["g"] = k["rows"][k["by"][0]]       # the item that makes most of it gives the place and the rules
    # kills with one answer in one area and kind are one row, as in `rank`
    rows: dict = {}
    for key, k in kills.items():
        g = k["g"]
        rk = (("area", key[1], key[2]) if key[0] == "area" else key[:2]) + (k["c"], tuple(sorted(k["p"].items())))
        row = rows.get(rk)
        if row is None:
            rows[rk] = row = {"k": k, "names": []}
        if k["s"]["name"] not in row["names"]:
            row["names"].append(k["s"]["name"])
        if key[0] == "su":
            row.setdefault("areas", []).append(key[2])
    order = sorted(rows.values(), key=lambda r: (-r["k"]["c"], r["names"][0]))
    picked, seen = [], set()
    for row in order:
        if len(picked) == top:
            break
        g = row["k"]["g"]
        if g["kind"] in ("boss", "superunique"):
            e = ix.source_by_slug[row["k"]["s"]["slug"]]
            one = ((e.get("class") or e["id"]).lower(), row["k"]["c"])
            if one in seen:
                continue
            seen.add(one)
        picked.append(row)
    name = {sl: ix.item_by_slug[sl]["name"] for sl in slugs}
    best = []
    for i, row in enumerate(picked, 1):
        k, g, names = row["k"], row["k"]["g"], row["names"]
        p = k["c"]
        b = {"rank": i,
             "source": ", ".join(names[:3]) + (f" and {len(names) - 3} more" if len(names) > 3 else ""),
             "source_kind": g["kind"] if g["kind"] != "monster" else f"{g['monster_kind']} monster",
             "where": _place(g), "chance": shown({"one_in": (1 / p) if p else None}), "probability": p,
             "one_in": (round(1 / p, 1) if 1 / p < 1000 else int(round(1 / p))) if p else None,
             "items": [{"item": name[x], "chance": k["rows"][x]["chance"]["text"]} for x in k["by"][:3]]}
        if len(k["by"]) > 3:
            b["items_more"] = len(k["by"]) - 3
        if g.get("monster_level"):
            b["monster_level"] = g["monster_level"]
        if g.get("map_event"):
            b["map_event"] = g["map_event"]
            ev = event_info(g["map_event"], g.get("map_tiers"))
            if ev:
                b["map_event_name"], b["map_event_per_map"] = ev["name"], ev["per_map"]     # D1578.1
        sp = _why_special(g)
        if sp:
            b["special"] = sp
        best.append(b)
    left: dict = {}
    nc: list = []
    for _sl, r in ranked:
        for o in r["left_out"]:
            x = left.setdefault(o["why"], {"why": o["why"], "count": 0, "examples": []})
            x["count"] = max(x["count"], o["count"])
            for s in o["sources"]:
                if s not in x["examples"] and len(x["examples"]) < 4:
                    x["examples"].append(s)
    for row in picked:
        for g in row["k"]["rows"].values():
            for x in g["_nc"]:
                if x not in nc:
                    nc.append(x)
    kinds = ranked[0][1]["kinds"]
    out = {"group": label, "items": [name[sl] for sl, _ in ranked], "difficulty": DIFFICULTIES[diff], "mf": mf,
           "players": players, "how": GROUP_HOW, "best": best,
           "sources_that_drop_any": len(rows), "drop_chance_calls": sum(r["checked"] for _, r in ranked),
           "checked": [f"{n} {KIND_WORDS[k]}" for k, n in sorted(kinds.items(), key=lambda x: x[0])],
           "left_out": sorted(left.values(), key=lambda o: -o["count"]),
           "not_ranked": list(FINDER_GAPS[1:]), "not_counted": nc[:6]}
    none = [name[sl] for sl, r in ranked if not r["rows"]]
    if none:
        out["items_none"] = none
    if not_ranked:
        out["items_not_ranked"] = [name[sl] for sl in not_ranked]
        out["items_not_ranked_why"] = ("not ranked within this call's time; ask again with only these items, "
                                       "or fewer items")
    kinds_shown = {b["source_kind"] for b in best}
    if len(kinds_shown) > 1 or any(b.get("map_event") for b in best) or \
            (any(b.get("where") for b in best) and any(not b.get("where") for b in best)):
        out["per_kill"] = ("Chances are per kill: these sources differ in how long a kill or a run takes, "
                           "so the best per kill need not be the best per hour.")
        if any(b.get("map_event_per_map") for b in best):
            out["per_kill"] += EVENT_PER_KILL     # D1578.1
    if not best:
        out["none"] = f"Nothing the drop tool models drops any of these in {DIFFICULTIES[diff].title()}."
    return out
