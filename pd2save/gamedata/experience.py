"""The experience page (Forge card #1224, D1224.1-D1224.4): the level table and the experience of one kill.

The level table is Experience.txt: row N holds the total experience at which a character becomes level N + 1, and
its ExpRatio; the MaxLvl row holds the last level and, in its ExpRatio column, the shift the ratio is divided by.

One kill, step by step, as build d966904eb5022c2e does it (D1224.2; read on the kept DLLs, D2MOO names):
1. the monster's level (monsterpages / areapages: the area's level in Nightmare and Hell unless boss or noRatio);
2. its experience at that level: MonStats Exp x the MonLvl experience column / 100 (monsters._scaled, D2Common
   11089 at 6FDA4A00, D2MOO DATATBLS_CalculateMonsterStatsByLevel);
3. + the player-count bonus when it spawns: MulDiv(bonus, experience, 100), bonus 0, 0, 50 ... 350 by players
   (stock MONSTER_GetPlayerCountBonus 6FCCF840, table function 6FCCF5D0; added at 6FCD00A5), for an evil monster;
3b. a champion's or unique's boss setup after it (D1241.1): MonUMod 4 (6FC41E80) +3 levels and x 5, then for a
   champion MonUMod 16 (6FC42DA0) -1 level and exp - 2 x (exp / 5), so x 3; the base stays the spawn level's;
4. PD2's hand-out 10373D70 (stock SUNITDMG_DistributeExperience 6FCFEA00): alone, the whole amount; with two or
   more members counted, total = exp + ((members - 1) x exp x 89 >> 8) in 32 bits, each member's share
   trunc(level x float32(total / level sum)) (10373F42-10373F9F);
5. each share through the stock per-player step 6FCFC030: at most 8,388,607, 1 when 0 or less, 0 at the last
   level, then PD2's level-difference factor 103745D0, then the ExpRatio step 6FCFA9E0, then stat 85's percent,
   amount + MulDiv(stat, amount, 100) when the stat is not 0 (6FCFC082-6FCFC09C, D1241.1);
6. PD2's gate 10373280: nothing below level 80 in its level sets (and nothing with .noexp on).

Every constant of the code is a brain entry's `values` (brain_values.py, D658.1); every table number is read here.
Read-only and pure, like drops.py.
"""

from __future__ import annotations

import struct

from ..tables import Tables, shared_base
from .brain_values import VALUES
from .common import DIFF_SUFFIX, DIFFICULTIES, num
from . import areapages as AP
from . import monsterpages as MPG
from . import monsters as mo

RULE_PENALTY = "kill-experience-level-penalty-pd2"
RULE_STEP = "kill-experience-per-player-step-clamp-expratio-and-item-bonus"
RULE_PLAYERS = "monster-experience-bonus-50-per-extra-player"
RULE_PARTY = "kill-experience-pd2-copy-full-hireling-share"
RULE_GATE = "experience-gain-noexp-and-level-80-areas"
RULE_BOSS = MPG.RULE_LEVEL_BONUS
RULES = (MPG.RULE_AREA_LEVEL, RULE_PLAYERS, RULE_BOSS, RULE_PARTY, RULE_STEP, RULE_PENALTY, RULE_GATE)

PENALTY = VALUES[RULE_PENALTY]
STEP = VALUES[RULE_STEP]
PARTY = VALUES[RULE_PARTY]
GATE = VALUES[RULE_GATE]
PLAYER_BONUS = tuple(VALUES[RULE_PLAYERS]["experience_bonus_by_players"])   # index = players, 0 and 1 give 0
MAX_PLAYERS = len(PLAYER_BONUS) - 1          # a game holds 8 players
MAX_MEMBERS = PARTY["max_members"]           # the party callback's record holds 8 members
BOSS_EXP = VALUES[RULE_PLAYERS]               # unique x 5, a champion's 2 fifths off after it (D1241.2)
BOSS_LEVELS = VALUES[RULE_BOSS]               # leveladd +3, a champion's -1
KINDS = ("normal", "champion", "unique")
MAX_ITEM_EXP = 999                           # the page's input limit for stat 85, not a game number
DEFAULT_LEVEL = 90
DEFAULT_DIFFICULTY = "hell"

GAPS = (
    "A unique's minions: what their experience is multiplied by is not read, so pick normal for them.",
    "The players setting: the game counts the living players when the monster spawns, and raises the count in "
    "some games by a setting this page does not read; type the count the monster spawned with.",
    "Who is counted as a party member nearby: a member in the same area, alive and at most 80 units from the "
    "monster (the page does not turn the 80 units into tiles). The other members are all taken at one level.",
    "A mercenary's share is not shown.",
)


class ExperienceError(ValueError):
    """A choice the calculator refuses (its message is the page's)."""


# ---- integer arithmetic as the game's code does it -------------------------------------------------------------

def _tdiv(a: int, b: int) -> int:
    """x86 idiv: the quotient truncated toward zero."""
    q = abs(a) // abs(b)
    return q if (a >= 0) == (b >= 0) else -q


def _i32(x: int) -> int:
    x &= 0xFFFFFFFF
    return x - (1 << 32) if x & 0x80000000 else x


def mul_div(a: int, b: int, c: int) -> int:
    """D2Game 6FC214D0 (stock, MulDiv as D2MOO's UNITS_ApplyRatio family): a x b / c without overflowing 32 bits.
    c 0 gives 0; b above 0x100000 gives (b / c) x a unless c is above b >> 4 (then a 64-bit a x b / c); else a above
    0x10000 gives (a / c) x b unless c is above a >> 4; else (a x b) / c. Every divide truncates."""
    if c == 0:
        return 0
    if b > 0x100000:
        return _tdiv(a * b, c) if c > (b >> 4) else _i32(_tdiv(b, c) * a)
    if a > 0x10000:
        return _tdiv(a * b, c) if c > (a >> 4) else _i32(_tdiv(a, c) * b)
    return _tdiv(_i32(a * b), c)


def _f32(x: float) -> float:
    return struct.unpack("<f", struct.pack("<f", x))[0]


# ---- the steps ---------------------------------------------------------------------------------------------------

def player_bonus(players: int) -> int:
    """The experience percent an evil monster gets for the game's player count (stock 6FCCF5D0, table 6FD1B5F0,
    not patched by PD2: brain monster-experience-bonus-50-per-extra-player)."""
    if not 1 <= players <= MAX_PLAYERS:
        raise ExperienceError(f"players must be 1-{MAX_PLAYERS}")
    return PLAYER_BONUS[players]


def with_player_bonus(exp: int, players: int) -> int:
    """The monster's experience stat at spawn: exp + MulDiv(bonus, exp, 100) (stock 6FCD0094-6FCD00B0)."""
    return exp + mul_div(player_bonus(players), exp, 100)


def boss(exp: int, mlevel: int, kind: str) -> tuple[int, int]:
    """A champion's or unique's experience and level after its boss setup (D1241.1), from the stat 13 the players
    bonus left: MonUMod 4 leveladd 6FC41E80, level + 3 and exp x 5 (32 bits); a champion then MonUMod 16 6FC42DA0,
    level - 1 and exp - 2 x (exp / 5), the divide unsigned (6FC42E33). A normal monster as it is."""
    if kind not in KINDS:
        raise ExperienceError("the monster's kind must be normal, champion or unique")
    if kind == "normal":
        return exp, mlevel
    exp, mlevel = _i32(exp * BOSS_EXP["unique_experience_times"]), mlevel + BOSS_LEVELS["leveladd_levels"]
    if kind == "champion":
        cut = (exp & 0xFFFFFFFF) // BOSS_EXP["champion_experience_fifths_divisor"]
        exp, mlevel = _i32(exp - BOSS_EXP["champion_experience_fifths_off"] * cut), \
            mlevel - BOSS_LEVELS["champion_level_off"]
    return exp, mlevel


def kind_rule(kind: str) -> dict:
    """A kind's multiplier and levels, for the page's words: {'kind', 'times', 'levels'} (D1241.1)."""
    exp, lv = boss(100, 0, kind)
    return {"kind": kind, "times": exp // 100, "levels": lv}


def item_bonus(exp: int, stat: int) -> int:
    """Stat 85 (item_addexperience) after the ExpRatio step (6FCFC082-6FCFC09C): exp + MulDiv(stat, exp, 100),
    nothing when the stat is 0."""
    return _i32(exp + mul_div(stat, exp, 100)) if stat else exp


def party_total(exp: int, members: int) -> int:
    """PD2 10373F42-10373F4F (as stock 6FCFEA00): exp + ((members - 1) x exp x 89 >> 8), every step in 32 bits
    (two imul, a logical shift), read as unsigned by the split."""
    p = (((members - 1) * exp) & 0xFFFFFFFF) * PARTY["party_bonus_per_member"] & 0xFFFFFFFF
    return ((p >> 8) + exp) & 0xFFFFFFFF


def party_share(total: int, level: int, level_sum: int) -> int:
    """PD2 10373F52-10373F9F: r = float32(total) / float32(level sum) in single precision, the member's share
    trunc(level x r) in double precision (CRT dtoui 103B8AB0). Not floor(total x level / sum): levels 10 and 20
    sharing 99 get 32 and 65."""
    r = _f32(_f32(float(total)) / _f32(float(level_sum)))
    return int(level * r)


def level_factor(plevel: int, mlevel: int) -> tuple[int, int, str]:
    """PD2's level-difference factor 103745D0 (brain kill-experience-level-penalty-pd2): (multiplier, divisor, which
    rule). d = min(|mlevel - plevel|, 10). A monster at or below the character: the stock table x/256 by d; above
    it: a character below 20 (or a monster level 0 or less) the stock table, 20 to 24 PD2's band 256 x
    floor(3 x plevel / (plevel + 5d)) - 64 held to 13-256, 25 or more x plevel / mlevel."""
    gap = PENALTY["max_gap"]
    if plevel >= mlevel:
        return PENALTY["at_or_below"][min(plevel - mlevel, gap)], 256, "at_or_below"
    d = min(mlevel - plevel, gap)
    if plevel < PENALTY["band_from_level"] or mlevel <= 0:
        return PENALTY["above"][d], 256, "above"
    if plevel < PENALTY["ratio_from_level"]:
        f = _tdiv(PENALTY["band_times_level"] * plevel, plevel + PENALTY["band_per_gap"] * d) * 256 \
            - PENALTY["band_minus"]
        return min(max(f, PENALTY["band_floor"]), 256), 256, "band"
    return plevel, mlevel, "level_ratio"


def apply_level_factor(exp: int, plevel: int, mlevel: int) -> int:
    """103745D0 then 1037C530: a table factor of 256 returns the experience as it is; else trunc(exp x multiplier /
    max(divisor, 1)) in double precision, at most 2^31 - 1."""
    mult, div, kind = level_factor(plevel, mlevel)
    if kind in ("at_or_below", "above") and mult == 256:
        return exp
    v = float(exp) * float(mult) / float(max(div, 1))
    return 0x7FFFFFFF if v > 2147483647.0 else int(v)


def apply_exp_ratio(exp: int, ratio: int, shift: int) -> int:
    """The stock ExpRatio step 6FCFA9E0: 0 or less as it is; a shift outside 1-31 leaves it; when exp is above
    0x7FFFFFFF >> ((ratio >> shift) + shift) it is (exp >> shift) x ratio, else (exp x ratio) >> shift."""
    if exp <= 0 or not 0 < shift < 32:
        return exp
    if exp > (0x7FFFFFFF >> ((ratio >> shift) + shift)):
        return _i32((exp >> shift) * ratio)
    return _i32(exp * ratio) >> shift


def per_player(exp: int, plevel: int, mlevel: int, ratio: int, shift: int, max_level: int, item_exp: int = 0) -> dict:
    """The stock per-player step 6FCFC030 for one player's share with the player's stat 85 `item_exp`: every
    amount it passes through (brain kill-experience-per-player-step-clamp-expratio-and-item-bonus)."""
    clamped = min(exp, STEP["max_amount"])
    out = {"in": exp, "clamped": clamped}
    if clamped <= 0:
        return {**out, "floor_one": True, "after_level": 1, "after_ratio": 1, "gain": 1}
    if plevel >= max_level:
        return {**out, "max_level": True, "after_level": 0, "after_ratio": 0, "gain": 0}
    lv = apply_level_factor(clamped, plevel, mlevel)
    rt = apply_exp_ratio(lv, ratio, shift)
    it = item_bonus(rt, item_exp)
    return {**out, "after_level": lv, "after_ratio": rt, **({"after_items": it} if item_exp else {}), "gain": it}


def gated(area_id: int | None, plevel: int) -> bool:
    """PD2's gate 10373280: no experience below level 80 in its level sets (the level before the gain)."""
    return area_id in set(GATE["no_exp_areas"]) and plevel < GATE["no_exp_below_level"]


# ---- the tables --------------------------------------------------------------------------------------------------

def _experience(t: Tables) -> dict:
    """Experience.txt: {'max_level', 'shift', 'rows': {level: (total, ratio)}, 'same': every class column alike}."""
    t = shared_base(t)
    c = t.__dict__.get("_experience_page")
    if c is not None:
        return c
    rows, max_level, shift, same = {}, 0, 0, True
    for r in t.extra("Experience.txt"):
        lvl = r.get("Level", "").strip()
        cols = [k for k in r if k not in ("Level", "ExpRatio", "*eol")]
        vals = {num(r.get(k, "")) for k in cols if r.get(k, "").strip()}
        if lvl == "MaxLvl":
            max_level, shift = num(r.get("Amazon", "")), num(r.get("ExpRatio", ""))
        elif lvl.isdigit():
            rows[int(lvl)] = (num(r.get("Amazon", "")), num(r.get("ExpRatio", "")))
            same = same and len(vals) <= 1
    if not rows or not max_level:
        raise ExperienceError("the tables have no Experience.txt")
    c = t.__dict__["_experience_page"] = {"max_level": max_level, "shift": shift, "rows": rows, "same": same}
    return c


def levels(t: Tables) -> list[dict]:
    """Every character level: the total experience it starts at, what the next level needs, and its ExpRatio (the
    row whose Level is that level, D2Common 10989 at 6FDAE840)."""
    e = _experience(t)
    out = []
    for lvl in range(1, e["max_level"] + 1):
        start, ratio = e["rows"].get(lvl - 1, (0, 0))[0], e["rows"].get(lvl, (0, 0))[1]
        nxt = e["rows"].get(lvl, (None, 0))[0] if lvl < e["max_level"] else None
        out.append({"level": lvl, "total": start, "next": None if nxt is None else nxt - start, "ratio": ratio})
    return out


def _area_monsters(t: Tables) -> dict:
    """(difficulty index, Levels Id) -> [(monster page entry, packs only)], in MonStats order."""
    t = shared_base(t)
    c = t.__dict__.get("_experience_areas")
    if c is not None:
        return c
    c = {}
    for e in MPG._index(t):
        if e.get("kind") in MPG.KINDS:
            continue     # a placed boss or super unique (D1398.1): the area's monsters are its spawn lists'
        for x, places in MPG._spawn_map(t)[e["id"].lower()].items():
            for a, packs in places:
                c.setdefault((x, a["id"]), []).append((e, packs))
    t.__dict__["_experience_areas"] = c
    return c


def _areas(t: Tables, x: int) -> list[dict]:
    """The area pages' areas with spawning monsters in difficulty x, in Levels.txt order."""
    have = _area_monsters(t)
    return [a for a in AP._index(t) if (x, a["id"]) in have]


def _default_area(t: Tables, x: int) -> dict | None:
    """The highest area level of the difficulty (the first in Levels.txt order on a tie), not a gated one."""
    best = None
    for a in _areas(t, x):
        if a["id"] in set(GATE["no_exp_areas"]):
            continue
        if best is None or a["levels"][DIFFICULTIES[x]] > best["levels"][DIFFICULTIES[x]]:
            best = a
    return best


def index(t: Tables) -> dict:
    """The page's table and the calculator's choices: every level, the areas of each difficulty with their levels,
    the player and party limits and the default choice. Tables only."""
    e = _experience(t)
    areas = {}
    for x, d in enumerate(DIFFICULTIES):
        areas[d] = [{"slug": a["slug"], "name": a["name"], "act": a["act"], "level": a["levels"][d],
                     **({"gated": True} if a["id"] in set(GATE["no_exp_areas"]) else {})} for a in _areas(t, x)]
    firsts = {d: (_default_area(t, x) or {}).get("slug") for x, d in enumerate(DIFFICULTIES)}
    return {"levels": levels(t), "max_level": e["max_level"], "ratio_divisor": 1 << e["shift"],
            "same_for_all_classes": e["same"], "difficulties": list(DIFFICULTIES), "areas": areas,
            "max_players": MAX_PLAYERS, "max_members": MAX_MEMBERS,
            "kinds": [kind_rule(k) for k in KINDS], "max_item_exp": MAX_ITEM_EXP, "gate_level": GATE["no_exp_below_level"],
            "default": {"level": min(DEFAULT_LEVEL, e["max_level"]), "difficulty": DEFAULT_DIFFICULTY,
                        "area": firsts[DEFAULT_DIFFICULTY]},
            "default_areas": firsts,
            "rules": list(RULES), "gaps": list(GAPS)}


# ---- one kill ----------------------------------------------------------------------------------------------------

def _int_in(name: str, v, lo: int, hi: int) -> int:
    if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
        raise ExperienceError(f"{name} must be {lo}-{hi}")
    return v


def calc(t: Tables, level: int, difficulty: str, area: str, monster: str = "", mlvl: int | None = None,
         players: int = 1, members: int = 1, others: int | None = None, item_exp: int = 0,
         kind: str = "normal") -> dict:
    """The experience one kill of `monster` (a monster page slug; the area's first when it does not spawn there)
    in `area` (an area page slug) of `difficulty` gives a character of `level`, with `players` in the game and
    `members` party members counted (you included), the others at level `others` (default yours). `mlvl` sets the
    monster's level instead of the area's rule (its spawn level: a champion or unique of `kind` gets its levels on
    top). `item_exp` is your items' +% experience (stat 85). Each step's amount, then kills to the next level."""
    e = _experience(t)
    top = e["max_level"]
    level = _int_in("level", level, 1, top)
    players = _int_in("players", players, 1, MAX_PLAYERS)
    members = _int_in("party members", members, 1, MAX_MEMBERS)
    if members > players:
        raise ExperienceError("party members nearby cannot be more than the players in the game")
    others = level if others is None else _int_in("the other members' level", others, 1, top)
    item_exp = _int_in("items' +% experience", item_exp, 0, MAX_ITEM_EXP)
    if kind not in KINDS:
        raise ExperienceError("the monster's kind must be normal, champion or unique")
    if difficulty not in DIFFICULTIES:
        raise ExperienceError("no such difficulty")
    x = DIFFICULTIES.index(difficulty)
    a = AP.find(t, area)
    here = _area_monsters(t).get((x, a["id"])) if a is not None else None
    if not here:
        raise ExperienceError(f"no monsters spawn there in {difficulty.title()}")
    pick = next(((m, p) for m, p in here if m["slug"] == monster), here[0])
    m, packs = pick
    r = m["_r"]
    area_level = a["levels"][difficulty]
    rule_level = MPG._level(r, x, area_level)
    if mlvl is not None:
        mlvl = _int_in("monster level", mlvl, 1, max(mo._monlvl(t)))
    spawn_level = rule_level if mlvl is None else mlvl

    # 2. the monster's experience at its level (monsters._scaled: MonStats Exp x MonLvl / 100, noRatio as it is)
    base = mo._scaled(t, r, x, spawn_level)["experience"]
    lv_row = mo._monlvl(t).get(min(max(spawn_level, 0), max(mo._monlvl(t))), {})
    no_ratio = mo._flag(r, "noRatio")
    # 3. the player-count bonus: an evil monster only (MonStats byte +0x4C, Align, is 0: 6FCCF840)
    evil = num(r.get("Align", "")) == 0
    bonused = with_player_bonus(base, players) if evil else base
    # 3b. a champion's or unique's boss setup, after the bonus (D1241.1); its level counts from here on
    spawned, mlevel = boss(bonused, spawn_level, kind)
    # 4. PD2's hand-out
    lvls = [level] + [others] * (members - 1)
    if members > 1:
        total = party_total(spawned, members)
        share, other_share = party_share(total, level, sum(lvls)), party_share(total, others, sum(lvls))
    else:
        total, share, other_share = spawned, spawned, None
    shift, ratio = e["shift"], e["rows"].get(level, (0, 0))[1]
    mine = per_player(share, level, mlevel, ratio, shift, top, item_exp)
    mult, div, how = level_factor(level, mlevel)
    gate = gated(a["id"], level)
    gain = 0 if gate else mine["gain"]
    out = {
        "choice": {"level": level, "difficulty": difficulty, "area": a["slug"], "monster": m["slug"],
                   "mlvl": mlvl, "players": players, "members": members, "others": others,
                   "item_exp": item_exp, "kind": kind},
        "area": {"slug": a["slug"], "name": a["name"], "act": a["act"], "level": area_level,
                 **({"gated": True} if a["id"] in set(GATE["no_exp_areas"]) else {})},
        "monsters": [{"slug": o["slug"], "name": o["name"], "id": o["id"],
                      "level": MPG._level(o["_r"], x, area_level), **({"packs_only": True} if p else {})}
                     for o, p in here],
        "monster": {"slug": m["slug"], "name": m["name"], "id": m["id"], "level": mlevel, "spawn_level": spawn_level,
                    "rule_level": rule_level, "kind": kind,
                    "level_rule": "typed" if mlvl is not None else ("area" if MPG._takes_area_level(r, x) else "own"),
                    "table_level": num(r.get("Level" + DIFF_SUFFIX[x], "")), **({"packs_only": True} if packs else {})},
        "base": {"exp": base, "monstats_exp": mo._col(r, "Exp", "Exp", x), "no_ratio": no_ratio,
                 "monlvl": num(lv_row.get(f"L-XP{DIFF_SUFFIX[x]}", "")), "monlvl_level": num(lv_row.get("Level", ""))},
        "players": {"players": players, "evil": evil, "bonus": player_bonus(players) if evil else 0, "exp": bonused},
        "kind": {**kind_rule(kind), "exp": spawned},
        "party": {"members": members, "levels": lvls, "level_sum": sum(lvls), "total": total, "share": share,
                  **({"others_share": other_share} if other_share is not None else {})},
        "step": mine,
        "level_factor": {"gap": abs(mlevel - level), "multiplier": mult, "divisor": div, "kind": how,
                         "max_gap": PENALTY["max_gap"]},
        "ratio": {"ratio": ratio, "divisor": 1 << shift},
        "items": {"item_exp": item_exp},
        "gate": {"gated": gate, "level": GATE["no_exp_below_level"]},
        "gain": gain,
    }
    if other_share is not None:
        o = per_player(other_share, others, mlevel, e["rows"].get(others, (0, 0))[1], shift, top)
        out["others_gain"] = 0 if gated(a["id"], others) else o["gain"]
    row = levels(t)[level - 1]
    out["to_next"] = row["next"]
    out["kills"] = None if not row["next"] or not gain else -(-row["next"] // gain)
    return out
