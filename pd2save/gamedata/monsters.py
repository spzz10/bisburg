"""Monsters, named bosses and areas from the installed build's MonStats.txt, MonLvl.txt,
MonProp.txt, SuperUniques.txt, MonUMod.txt and Levels.txt.

The rules come from the game code (ThePhrozenKeep/D2MOO):
- monster level: `D2Game/src/MONSTER/Monster.cpp` (the monster init): MonStats Level/Level(N)/
  Level(H); in an expansion game in Nightmare and Hell a monster that is neither a boss nor
  noRatio takes the area's level instead (DATATBLS_GetMonsterLevelInArea).
- area level: `D2Common/src/DataTbls/LevelsTbls.cpp` DATATBLS_GetMonsterLevelInArea: MonLvl1Ex-3Ex
  in an expansion game (MonLvl1-3 only in classic). PD2 is an expansion game.
- life, defense, to-hit, damage, experience: `D2Common/src/DataTbls/MonsterTbls.cpp`
  DATATBLS_CalculateMonsterStatsByLevel: MonStats value x MonLvl column for the monster level
  / 100 (DATATBLS_ApplyRatio), the expansion's L- columns in an expansion game; noRatio
  monsters use their MonStats values as they are.
- spawn lists: `D2Game/src/MONSTER/MonsterRegion.cpp`: mon1-25 in Normal, nmon1-25 in
  Nightmare and Hell, each list up to its first empty cell; NumMon (at most 13) of them are
  picked per visit. umon1-25 are the unique/champion picks in Normal only
  (`MonsterChoose.cpp` MONSTERCHOOSE_GetPresetMonsterId).
- treasure classes: `D2Game/src/MONSTER/MonsterMode.cpp`: TreasureClass1-4 = normal, champion,
  unique, quest drop; a superunique drops its own SuperUniques.txt TC.
- immunity: resistance >= 100 (`MonsterUnique.cpp` MONSTERUNIQUE_UMod8_Resistant).
- MonProp.txt: `Monster.cpp`: the row named by MonStats MonProp, props 1-6 per difficulty up to
  the first empty one, each with its chance (0 = always).
"""

from __future__ import annotations

import json

from ..tables import Tables
from ..tooltip import property_stats, stat_lines
from .common import DIFF_SUFFIX, DIFFICULTIES, difficulty_index, num, score, text

MAX_MONSTERS = 3
MAX_AREAS = 5
MAX_AREA_LIST = 8
MAX_LEVEL_LIST = 40
BUDGET = 6000
RESISTS = (("physical", "ResDm"), ("magic", "ResMa"), ("fire", "ResFi"),
           ("lightning", "ResLi"), ("cold", "ResCo"), ("poison", "ResPo"))
TC_KINDS = ("normal", "champion", "unique", "quest")
MONPROP_SUFFIX = ("", " (N)", " (H)")   # MonProp.txt writes "prop1 (N)", with a space
NO_WAYPOINT = 255                       # Levels.txt Waypoint value of an area without one
# The names players call the uber bosses by, keyed by MonStats Id (D472.1). Their NameStr strings do not
# always say it: uberbaal shows "Baal Crab", uberandariel "Lilith", and a table set without the strings shows
# only the Id. Ids from MonStats.txt (class ids 704-709 and 789, fights.UBER_FIGHTS).
COMMON_NAMES = {
    "uberbaal": ("Uber Baal",),
    "ubermephisto": ("Uber Mephisto",),
    "uberdiablo": ("Uber Diablo",),
    "uberandariel": ("Lilith", "Uber Andariel"),
    "uberizual": ("Uber Izual",),
    "uberduriel": ("Uber Duriel",),
    "uberdiablonew": ("Diablo Clone", "DClone"),
}


# ---- table access -------------------------------------------------------------

def _monstats(t: Tables) -> dict[str, dict]:
    key = "_gd_monstats"
    if key not in t._extra:
        t._extra[key] = {r.get("Id", "").strip().lower(): r for r in t.extra("MonStats.txt")
                         if r.get("Id", "").strip()}
    return t._extra[key]


def _monlvl(t: Tables) -> dict[int, dict]:
    key = "_gd_monlvl"
    if key not in t._extra:
        t._extra[key] = {num(r.get("Level", ""), -1): r for r in t.extra("MonLvl.txt")}
    return t._extra[key]


def _levels(t: Tables) -> list[dict]:
    return [r for r in t.extra("Levels.txt") if num(r.get("Id", "")) > 0]


def _list(r: dict, prefix: str) -> list[str]:
    """A Levels.txt monster list up to its first empty cell (LevelsTbls.cpp counts them so)."""
    out = []
    for i in range(1, 26):
        v = r.get(f"{prefix}{i}", "").strip()
        if not v:
            break
        out.append(v)
    return out


def spawns_from_list(r: dict) -> bool:
    """Whether a Levels.txt row's monster lists (mon, nmon, umon) spawn there at all: NumMon is not 0 (D920.1).
    With NumMon 0 the game picks none of the list into the level's spawn list, so the room population places no
    normal monster, champion or unique pack from it (D916.1, brain entry
    levels-with-nummon-0-spawn-nothing-from-their-list). On S14: Zhar's Sanctum 176, the Imperial Cellar 194 and
    the Wishing Well 199 (the Diamond Gate 184 lists none). The one copy of the rule: the drop finder, the map
    pages, the area answer and the per-monster area lookups all ask it (D928.1)."""
    return bool(num(r.get("NumMon", "")))


def _spawns(t: Tables) -> dict[str, list[tuple[dict, str]]]:
    """MonStats Id (lower case) -> [(Levels row, "mon" | "nmon" | "umon")]."""
    key = "_gd_spawns"
    if key not in t._extra:
        idx: dict[str, list] = {}
        for r in _levels(t):
            for prefix in ("mon", "nmon", "umon"):
                for m in dict.fromkeys(_list(r, prefix)):
                    idx.setdefault(m.lower(), []).append((r, prefix))
        t._extra[key] = idx
    return t._extra[key]


def _area_name(t: Tables, r: dict) -> str:
    return text(t, r.get("LevelName", "")) or r.get("Name", "").strip()


def _area_level(r: dict, d: int) -> int:
    return num(r.get(f"MonLvl{d + 1}Ex", ""))


def _mon_name(t: Tables, r: dict) -> str:
    return text(t, r.get("NameStr", "")) or r.get("Id", "").strip()


def _common_names(r: dict) -> tuple[str, ...]:
    return COMMON_NAMES.get(r.get("Id", "").strip().lower(), ())


def _flag(r: dict, col: str) -> bool:
    return num(r.get(col, "")) != 0


# ---- monster numbers ----------------------------------------------------------

def _ratio(value: int, mult: int) -> int:
    """DATATBLS_ApplyRatio(value, mult, 100) for the table's (non-negative) values."""
    return value * mult // 100


def _col(r: dict, normal: str, other: str, d: int) -> int:
    """MonStats writes some normal columns differently from their (N)/(H) ones (minHP / MinHP(N))."""
    return num(r.get(normal if d == 0 else other + DIFF_SUFFIX[d], ""))


def _scaled(t: Tables, r: dict, d: int, level: int) -> dict:
    """Life, defense, to-hit, damage and experience at `level` (expansion columns)."""
    lv = _monlvl(t)
    top = max(lv) if lv else 0
    row = lv.get(min(max(level, 0), top), {})   # the game clamps to the last MonLvl row
    s = DIFF_SUFFIX[d]
    no_ratio = _flag(r, "noRatio")

    def sc(value: int, col: str) -> int:
        return value if no_ratio else _ratio(value, num(row.get(f"L-{col}{s}", "")))

    out = {"life": [sc(_col(r, "minHP", "MinHP", d), "HP"), sc(_col(r, "maxHP", "MaxHP", d), "HP")],
           "defense": sc(_col(r, "AC", "AC", d), "AC")}
    for atk in ("A1", "A2", "S1"):
        lo, hi = num(r.get(f"{atk}MinD{s}", "")), num(r.get(f"{atk}MaxD{s}", ""))
        if lo or hi:
            out[f"{atk.lower()}_damage"] = [sc(lo, "DM"), sc(hi, "DM")]
            out[f"{atk.lower()}_to_hit"] = sc(num(r.get(f"{atk}TH{s}", "")), "TH")
    out["experience"] = sc(_col(r, "Exp", "Exp", d), "XP")
    return out


def _resists(r: dict, d: int) -> tuple[dict, list[str]]:
    res = {name: num(r.get(col + DIFF_SUFFIX[d], "")) for name, col in RESISTS}
    return res, [name for name, v in res.items() if v >= 100]


def _tcs(r: dict, d: int) -> dict:
    out = {}
    for i, kind in enumerate(TC_KINDS, 1):
        v = r.get(f"TreasureClass{i}{DIFF_SUFFIX[d]}", "").strip()
        if v:
            out[kind] = v
    return out


def _props(t: Tables, r: dict, d: int) -> list[str]:
    pid = r.get("MonProp", "").strip()
    if not pid:
        return []
    row = next((p for p in t.extra("MonProp.txt") if p.get("Id", "").strip() == pid), None)
    if row is None:
        return []
    out, s = [], MONPROP_SUFFIX[d]
    for i in range(1, 7):
        code = row.get(f"prop{i}{s}", "").strip()
        if not code:
            break
        par = num(row.get(f"par{i}{s}", ""))
        lo, hi = num(row.get(f"min{i}{s}", "")), num(row.get(f"max{i}{s}", ""))
        chance = num(row.get(f"chance{i}{s}", ""))
        try:
            words = "; ".join(stat_lines(t, property_stats(t, code, par, lo, lo)))
        except Exception:  # an odd property must not break the answer
            words = ""
        raw = code + (f" param {par}" if par else "") + f" {lo}" + (f"-{hi}" if hi != lo else "")
        if chance:
            raw += f", {chance}% chance"
        out.append(f"{words} [{raw}]" if words else f"[{raw}]")
    return out


def _areas_for(t: Tables, mid: str, d: int) -> list[tuple[str, int]]:
    """(area name, area level) where monster `mid` spawns in difficulty d (deduplicated)."""
    lists = ("mon", "umon") if d == 0 else ("nmon",)
    seen: dict[str, int] = {}
    for lr, prefix in _spawns(t).get(mid.lower(), []):
        if prefix in lists and spawns_from_list(lr):     # NumMon 0: its lists spawn nothing (D928.1)
            seen.setdefault(_area_name(t, lr), _area_level(lr, d))
    return list(seen.items())


def _difficulty_block(t: Tables, r: dict, d: int, own_areas: bool = True) -> dict:
    out: dict = {}
    takes_area = d > 0 and not _flag(r, "noRatio") and not _flag(r, "boss")
    areas = _areas_for(t, r.get("Id", ""), d) if own_areas else []
    if takes_area:
        levels = sorted({lv for _, lv in areas if lv})
        if levels:
            lo, hi = levels[0], levels[-1]
            out["level"] = lo if lo == hi else f"{lo}-{hi} (the area's level)"
            if lo == hi:
                out.update(_scaled(t, r, d, lo))
            else:
                out["at_level"] = {str(lo): _scaled(t, r, d, lo), str(hi): _scaled(t, r, d, hi)}
        else:
            own = num(r.get(f"Level{DIFF_SUFFIX[d]}", ""))
            out["level"] = "the area's level"
            out[f"at_table_level_{own}"] = _scaled(t, r, d, own)
    else:
        lv = num(r.get(f"Level{DIFF_SUFFIX[d]}", ""))
        out["level"] = lv
        out.update(_scaled(t, r, d, lv))
    res, imm = _resists(r, d)
    out["resists"] = res
    if imm:
        out["immune"] = imm
    tcs = _tcs(r, d)
    if tcs:
        out["treasure_classes"] = tcs
    props = _props(t, r, d)
    if props:
        out["monprop"] = props
    if areas:
        out["areas"] = [f"{n} ({lv})" for n, lv in areas[:MAX_AREA_LIST]]
        if len(areas) > MAX_AREA_LIST:
            out["areas_total"] = len(areas)
    return out


# ---- damage types (D457.1) ----------------------------------------------------
# A monster's damage, as the tables give it: its attack modes (MonStats A1/A2/S1 *MinD/MaxD) are
# physical, each El1-3 column adds its element to its mode (El*Mode), and each Skill1-8 deals what
# its Skills.txt row and the server missiles it fires (srvmissile, srvmissilea-c, and on in
# Missiles.txt through ExplosionMissile, SubMissile1-3, HitSubMissile1-4) give: MinDam/MaxDam
# (MinDamage/MaxDamage) physical, EType with EMin/EMax its element, SrcDam the monster's own attack
# damage, and a missile that names a Skill takes that skill's damage (D2MOO SKILLS_* / MISSILE_*
# damage setup). Types only: the amounts hang on the skill level and on code.

DAMAGE_TYPES = ("physical", "fire", "lightning", "cold", "poison", "magic")
ETYPE = {"fire": "fire", "burn": "fire", "ltng": "lightning", "cold": "cold", "frze": "cold",
         "pois": "poison", "mag": "magic", "magic": "magic"}
EFFECT = {"frze": "freezes", "stun": "stuns", "life": "drains life", "mana": "drains mana",
          "stam": "drains stamina", "rand": "a random element"}
ATTACK_MODES = ("A1", "A2", "S1")
CURSE_FUNC = 30          # Skills.txt srvdofunc of every curse row (AmpDmg, LowRes, Baal Lowres, ...)
MISSILE_LINKS = ("ExplosionMissile", "SubMissile1", "SubMissile2", "SubMissile3",
                 "HitSubMissile1", "HitSubMissile2", "HitSubMissile3", "HitSubMissile4")
SKILL_MISSILES = ("srvmissile", "srvmissilea", "srvmissileb", "srvmissilec")
# MonUMod.txt rows whose boss mod adds an element to every hit (D2MOO MonsterUnique.cpp:
# fire/lightning/cold enchanted, poisonous, mana burn).
UMOD_DAMAGE = {"fire": "fire", "lightning": "lightning", "cold": "cold", "poisonhit": "poison",
               "manahit": "magic"}


def _skills_by_key(t: Tables) -> dict[str, dict]:
    key = "_gd_skill_keys"
    if key not in t._extra:
        t._extra[key] = {r.get("skill", "").strip().lower(): r for r in t.skills.values()
                         if r.get("skill", "").strip()}
    return t._extra[key]


def _missiles(t: Tables) -> dict[str, dict]:
    key = "_gd_missiles"
    if key not in t._extra:
        t._extra[key] = {r.get("Missile", "").strip().lower(): r for r in t.extra("Missiles.txt")
                         if r.get("Missile", "").strip()}
    return t._extra[key]


def _own_damage(r: dict, phys: tuple[str, str], emin: str, emax: str) -> tuple[set, set]:
    """Types and effects of one Skills.txt or Missiles.txt row's own damage columns."""
    types, effects = set(), set()
    if num(r.get(phys[0], "")) or num(r.get(phys[1], "")):
        types.add("physical")
    et = r.get("EType", "").strip().lower()
    if et and (num(r.get(emin, "")) or num(r.get(emax, ""))):
        if et in ETYPE:
            types.add(ETYPE[et])
        if et in EFFECT:
            effects.add(EFFECT[et])
    return types, effects


def _skill_damage(t: Tables, key: str, seen: set) -> tuple[set, set]:
    r = _skills_by_key(t).get(key.strip().lower())
    if r is None or ("s", key.lower()) in seen:
        return set(), set()
    seen.add(("s", key.lower()))
    if num(r.get("srvdofunc", "")) == CURSE_FUNC:
        return set(), {"curse"}
    types, effects = _own_damage(r, ("MinDam", "MaxDam"), "EMin", "EMax")
    if num(r.get("SrcDam", "")):
        types.add("its attack damage")
    for col in SKILL_MISSILES:
        mt, me = _missile_damage(t, r.get(col, ""), seen)
        types |= mt
        effects |= me
    return types, effects


def _missile_damage(t: Tables, name: str, seen: set) -> tuple[set, set]:
    name = (name or "").strip().lower()
    r = _missiles(t).get(name)
    if r is None or ("m", name) in seen:
        return set(), set()
    seen.add(("m", name))
    types, effects = _own_damage(r, ("MinDamage", "MaxDamage"), "EMin", "Emax")
    sk = r.get("Skill", "").strip()
    if sk:
        st, se = _skill_damage(t, sk, seen)
        types |= st
        effects |= se
    for col in MISSILE_LINKS:
        mt, me = _missile_damage(t, r.get(col, ""), seen)
        types |= mt
        effects |= me
    return types, effects


def _order(types: set) -> list[str]:
    return [x for x in DAMAGE_TYPES if x in types] + sorted(types - set(DAMAGE_TYPES))


def _phrase(types: set, effects: set) -> str:
    return ", ".join(_order(types) + sorted(effects)) or "no damage in the tables"


def _attack_damage(r: dict) -> tuple[list[str], set]:
    """MonStats attack modes and El1-3: ["A1: physical, fire", ...] and the types."""
    per: dict[str, tuple[set, set]] = {}
    for mode in ATTACK_MODES:
        if any(num(r.get(f"{mode}{c}{s}", "")) for c in ("MinD", "MaxD") for s in DIFF_SUFFIX):
            per.setdefault(mode, (set(), set()))[0].add("physical")
    for k in (1, 2, 3):
        et = r.get(f"El{k}Type", "").strip().lower()
        mode = r.get(f"El{k}Mode", "").strip().upper()
        if not et or not mode:
            continue
        if not any(num(r.get(f"El{k}{c}{s}", "")) for c in ("Pct", "MinD", "MaxD", "Dur")
                   for s in DIFF_SUFFIX):
            continue
        types, effects = per.setdefault(mode, (set(), set()))
        if et in ETYPE:
            types.add(ETYPE[et])
        if et in EFFECT:
            effects.add(EFFECT[et])
    lines, union = [], set()
    for mode, (types, effects) in sorted(per.items()):
        lines.append(f"{mode}: {_phrase(types, effects)}")
        union |= types
    return lines, union


def _damage(t: Tables, r: dict, summons: bool = True) -> dict:
    """{"types", "attacks", "skills"} of a MonStats row (D457.1)."""
    attacks, union = _attack_damage(r)
    skills, summoned = [], set()
    for k in range(1, 9):
        key = r.get(f"Skill{k}", "").strip()
        if not key:
            continue
        srow = _skills_by_key(t).get(key.lower(), {})
        types, effects = _skill_damage(t, key, set())
        if "its attack damage" in types:   # SrcDam: the attack's physical and the mode's elements
            types.discard("its attack damage")
            types.add("physical")
            for line in attacks:
                if line.startswith(r.get(f"Sk{k}mode", "").strip().upper() + ":"):
                    types |= {x for x in DAMAGE_TYPES if x in line}
        line = f"{key} ({r.get(f'Sk{k}mode', '').strip()}): {_phrase(types, effects)}"
        if "curse" in effects:
            stat = srow.get("aurastat1", "").strip()
            line = f"{key}: curse" + (f" ({stat})" if stat else "")
        summon = srow.get("summon", "").strip()
        if summon:
            line = f"{key}: summons {summon}"
            base = _monstats(t).get(summon.lower())
            if summons and base is not None:
                sub = _damage(t, base, summons=False)
                line += f" ({', '.join(sub['types']) or 'no damage in the tables'})"
                types |= set(sub["types"])
        if not (types or effects or summon):
            continue          # teleports and the like: nothing a resistance stops
        skills.append(line)
        (summoned if summon else union).update(types)
    out = {"types": _order(union)}
    if summoned - union:
        out["with_summons"] = _order(union | summoned)
    if attacks:
        out["attacks"] = attacks
    if skills:
        out["skills"] = skills
    return out


def _resist_penalty(t: Tables) -> dict[str, int]:
    """DifficultyLevels.txt ResistPenalty per difficulty (the player's resistances)."""
    rows = t.extra("DifficultyLevels.txt")
    return {DIFFICULTIES[i]: num(r.get("ResistPenalty", "")) for i, r in enumerate(rows[:3])}


# ---- superuniques -------------------------------------------------------------

def _umod_names(t: Tables) -> dict[int, str]:
    return {num(r.get("id", ""), -1): r.get("uniquemod", "").strip() for r in t.extra("MonUMod.txt")}


def _umod_constant(t: Tables, row: int) -> int:
    """MonUMod.txt row `row`'s constants value (rows in file order, as the game indexes them)."""
    rows = t.extra("MonUMod.txt")
    return num(rows[row].get("constants", "")) if 0 <= row < len(rows) else 0


def _superunique(t: Tables, su: dict, ds: list[int]) -> dict:
    base = _monstats(t).get(su.get("Class", "").strip().lower())
    names = _umod_names(t)
    out: dict = {"name": text(t, su.get("Name", "")) or su.get("Superunique", "").strip(),
                 "kind": "superunique"}
    mods = [names.get(num(su.get(f"Mod{i}", "")), "") for i in (1, 2, 3)]
    mods = [m for m in mods if m and m != "none"]
    if mods:
        out["boss_mods"] = mods
    lo, hi = num(su.get("MinGrp", "")), num(su.get("MaxGrp", ""))
    if hi:
        out["minions"] = lo if lo == hi else f"{lo}-{hi}"
    if base is None:
        out["base"] = su.get("Class", "").strip() + " (not in MonStats.txt)"
        return out
    out["base"] = f"{_mon_name(t, base)} ({base.get('Id', '').strip()})"
    dmg = _damage(t, base)
    added = {UMOD_DAMAGE[m] for m in mods if m in UMOD_DAMAGE}
    if added - set(dmg["types"]):
        dmg["boss_mods_add"] = _order(added)
        for k in ("types", "with_summons"):
            if k in dmg:
                dmg[k] = _order(set(dmg[k]) | added)
    out["damage"] = dmg
    diffs = {}
    for d in ds:
        # Where a superunique stands is in the game's level presets, not in the tables, so
        # its level in Nightmare/Hell is only "the area's level".
        blk = _difficulty_block(t, base, d, own_areas=False)
        blk.pop("treasure_classes", None)
        tc = su.get("TC" + DIFF_SUFFIX[d], "").strip()
        if tc:
            blk["treasure_class"] = tc
        # MONSTERUNIQUE_UMod2_HealthBonus: a unique's life + MonUMod row (difficulty + 7)
        # constants percent.
        pct = _umod_constant(t, d + 7)
        for key in [k for k in blk if k == "life" or k.startswith("at_")]:
            target = blk if key == "life" else blk[key]
            if "life" in target:
                target["life_as_unique"] = [v + v * pct // 100 for v in target["life"]]
        diffs[DIFFICULTIES[d]] = blk
    out["difficulties"] = diffs
    return out


# ---- public -------------------------------------------------------------------

NOTES = [
    "Nightmare/Hell: a regular monster takes the area's level; bosses and noRatio monsters keep "
    "their own (D2MOO Monster.cpp). Life/defense/to-hit/damage/experience = MonStats x MonLvl "
    "expansion column at that level / 100 (D2MOO MonsterTbls.cpp).",
    "Champions and uniques get more on top (D2MOO MonsterUnique.cpp): uniques +3 levels, "
    "champions +2; life + MonUMod 'champion/unique +hp%' constants. Not added except "
    "life_as_unique on superuniques. Boss mods such as fire enchanted add resistance in game "
    "code; resists here are the table's.",
    "Immune = resistance >= 100. Area names are followed by the area level.",
]


DAMAGE_NOTE = (
    "damage: the types each attack (MonStats A1/A2/S1, El1-3 by their mode), skill (Skill1-8: its "
    "Skills.txt row and the missiles it fires, through their explosion/sub missiles) and summon "
    "deals, from the tables; 'curse' skills deal none and skills with no damage in the tables are "
    "left out. Types only: amounts hang on skill level.")
DAMAGE_CODE_NOTE = (
    "What the tables do not show: in a map PD2's own code (ProjectDiablo.dll, D304.1) puts the "
    "map's mods on its monsters, so map_mon_*mindam adds fire/lightning/cold/poison/magic to "
    "every hit, map_mon_phys_as_extra_* adds part of the physical as an element and skirmish "
    "mode adds +40 fire/lightning/cold/poison and +20 magic mastery: read the map's mods. Boss "
    "mods (fire/lightning/cold enchanted, mana burn) add their element in game code. A skill's "
    "own code may do more than its row shows; no PD2 change of a monster skill's damage type "
    "was traced (D457.1).")


def monster_info(t: Tables, query: str, difficulty: str | None = None) -> dict:
    """Monsters and superuniques matching `query`: per difficulty their level, resists and
    immunities, life/defense/damage/experience through MonLvl.txt, treasure classes, MonProp
    lines and spawn areas. {"query", "total", "monsters": [...], "notes"}."""
    q = (query or "").strip()
    if not q:
        raise ValueError("give a monster or boss name to look up")
    d = difficulty_index(difficulty)
    ds = [d] if d is not None else [0, 1, 2]
    if not _monstats(t):
        raise ValueError("this build's tables have no MonStats.txt")

    cands: list[tuple[int, int, int, str, dict]] = []   # (-score, group, order, kind, row)
    spawns = _spawns(t)
    for i, su in enumerate(t.extra("SuperUniques.txt")):
        s = score(q, text(t, su.get("Name", "")), su.get("Superunique", ""))
        if s:
            cands.append((-s, 0, i, "su", su))
    rows = [r for r in _monstats(t).values()
            if _flag(r, "enabled") and r.get("NameStr", "").strip()]
    for i, r in enumerate(rows):
        s = score(q, _mon_name(t, r), r.get("NameStr", ""), *_common_names(r))
        if s:
            # Monsters that spawn somewhere or are bosses before summons and unused copies.
            group = 1 if (r.get("Id", "").strip().lower() in spawns or _flag(r, "boss")) else 2
            cands.append((-s, group, i, "mon", r))
    if not cands:   # last try: the internal Id ("reanimatedhorde5")
        for i, r in enumerate(rows):
            s = score(q, r.get("Id", ""))
            if s:
                cands.append((-s, 1, i, "mon", r))
    cands.sort(key=lambda c: c[:3])
    if cands and cands[0][0] == -4:
        cands = [c for c in cands if c[0] == -4]

    out: dict = {"query": q[:80], "total": len(cands)}
    if d is not None:
        out["difficulty"] = DIFFICULTIES[d]
    found, size = [], 0
    for _, _, _, kind, r in cands[:MAX_MONSTERS]:
        if kind == "su":
            m = _superunique(t, r, ds)
        else:
            m = {"name": _mon_name(t, r), "id": r.get("Id", "").strip()}
            also = [c for c in _common_names(r) if c != m["name"]]
            if also:
                m["also_called"] = also
            ty = r.get("MonType", "").strip()
            if ty:
                m["type"] = ty
            flags = [f for f in ("boss", "primeevil", "noRatio", "lUndead", "hUndead", "demon")
                     if _flag(r, f)]
            if flags:
                m["flags"] = flags
            m["damage"] = _damage(t, r)
            m["difficulties"] = {DIFFICULTIES[x]: _difficulty_block(t, r, x) for x in ds}
        size += len(json.dumps(m))
        if found and size > BUDGET:
            break
        found.append(m)
    if len(cands) > len(found):
        out["shown"] = len(found)
    out["monsters"] = found
    pen = _resist_penalty(t)
    shown = [DIFFICULTIES[x] for x in ds]
    out["notes"] = NOTES + [
        DAMAGE_NOTE,
        "Your resistances in " + ", ".join(f"{k} {v}" for k, v in pen.items() if k in shown)
        + " (DifficultyLevels.txt ResistPenalty): a fight needs the resistances of the types "
        "in damage.types (with_summons when its summons are around), not the others.",
        DAMAGE_CODE_NOTE]
    return out


def _area(t: Tables, r: dict, ds: list[int]) -> dict:
    out: dict = {"name": _area_name(t, r), "id": num(r.get("Id", "")),
                 "internal_name": r.get("Name", "").strip(), "act": num(r.get("Act", "")) + 1,
                 "waypoint": num(r.get("Waypoint", ""), NO_WAYPOINT) != NO_WAYPOINT}
    names = _monstats(t)

    def mons(ids: list[str]) -> list[str]:
        seen = {}
        for m in ids:
            row = names.get(m.lower())
            seen.setdefault(_mon_name(t, row) if row else m, None)
        return list(seen)

    listed = spawns_from_list(r)    # NumMon 0: none of its mon, nmon or umon list spawns (D920.1, D928.1)
    n_listed = len({m.lower() for p in ("mon", "nmon", "umon") for m in _list(r, p)})
    if n_listed and not listed:
        out["no_listed_monsters_spawn"] = (
            f"NumMon is 0: none of the {n_listed} monsters its Levels.txt lists name spawns here, so the rooms "
            "get no normal monsters and no champion or unique packs; what is here comes from the level file "
            "and from summons (brain entry levels-with-nummon-0-spawn-nothing-from-their-list)")
    diffs = {}
    for d in ds:
        s = DIFF_SUFFIX[d]
        blk: dict = {"area_level": _area_level(r, d)}
        den = num(r.get(f"MonDen{s}", ""))
        if den:
            blk["monster_density"] = den
        umin, umax = num(r.get(f"MonUMin{s}", "")), num(r.get(f"MonUMax{s}", ""))
        if umax and listed:
            blk["champion_unique_packs"] = umin if umin == umax else f"{umin}-{umax}"
        lst = _list(r, "mon" if d == 0 else "nmon") if listed else []
        if lst:
            blk["monsters"] = mons(lst)
            # MonsterRegion.cpp: NumMon (at most 13) of the list are picked per visit.
            blk["kinds_per_visit"] = min(num(r.get("NumMon", "")), 13, len(lst))
        if d == 0:
            u = _list(r, "umon") if listed else []
            if u:
                blk["unique_picks"] = mons(u)
        diffs[DIFFICULTIES[d]] = blk
    out["difficulties"] = diffs
    return out


def area_info(t: Tables, query: str = "", difficulty: str | None = None,
              min_level: int | None = None) -> dict:
    """Areas matching `query` (Levels.txt): act, waypoint, area level, density, champion/unique
    packs and the monsters that spawn, per difficulty. With `min_level` (and no query): the
    areas whose level in the given difficulty (Hell if none) is at least that, highest first."""
    q = (query or "").strip()
    d = difficulty_index(difficulty)
    if min_level is not None:
        try:
            min_level = int(min_level)
        except (TypeError, ValueError):
            raise ValueError("min_level must be a number") from None
        if not 1 <= min_level <= 200:
            raise ValueError("min_level must be 1-200")
    if not q and min_level is None:
        raise ValueError("give an area name, or min_level for the areas of at least that level")
    rows = _levels(t)
    if not rows:
        raise ValueError("this build's tables have no Levels.txt")

    if min_level is not None:
        dd = 2 if d is None else d
        hits = [r for r in rows if _area_level(r, dd) >= min_level
                and (not q or score(q, _area_name(t, r), r.get("Name", "")))]
        hits.sort(key=lambda r: (-_area_level(r, dd), num(r.get("Id", ""))))
        lst = [f"{_area_name(t, r)} ({_area_level(r, dd)}{', waypoint' if num(r.get('Waypoint', ''), NO_WAYPOINT) != NO_WAYPOINT else ''})"
               for r in hits[:MAX_LEVEL_LIST]]
        out = {"difficulty": DIFFICULTIES[dd], "min_level": min_level, "total": len(hits),
               "areas": lst}
        if len(hits) > len(lst):
            out["shown"] = len(lst)
        return out

    scored = []
    for i, r in enumerate(rows):
        s = score(q, _area_name(t, r), r.get("LevelName", ""), r.get("Name", ""))
        if s:
            scored.append((-s, i, r))
    scored.sort(key=lambda x: x[:2])
    if scored and scored[0][0] == -4:
        scored = [x for x in scored if x[0] == -4]
    ds = [d] if d is not None else [0, 1, 2]
    found, size = [], 0
    for _, _, r in scored[:MAX_AREAS]:
        a = _area(t, r, ds)
        size += len(json.dumps(a))
        if found and size > BUDGET:
            break
        found.append(a)
    out: dict = {"query": q[:80], "total": len(scored)}
    if len(scored) > len(found):
        out["shown"] = len(found)
    out["areas"] = found
    out["notes"] = ["area_level: Levels.txt MonLvl1Ex-3Ex, the expansion's columns (D2MOO "
                    "LevelsTbls.cpp). Normal uses the mon list, Nightmare/Hell the nmon list; "
                    "unique_picks (umon) only in Normal (D2MOO MonsterRegion.cpp, MonsterChoose.cpp)."]
    return out
