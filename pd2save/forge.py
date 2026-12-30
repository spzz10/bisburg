"""Item forge: build any legal unique, set, runeword, magic, rare or crafted item from the installed
build's own tables (Forge card #235, DECISIONS 44).

A *spec* (plain JSON) says what to make; `plan` checks every part of it against the tables and the
game's own rules and returns the item, its variable rolls and the corruption outcomes it can have;
`build` returns the Item. Nothing here writes a file: `SaveManager.op_forge_item` places the item and
writes it through `_commit` like every other change.

Spec fields (all but `quality` optional):
  quality    "unique" | "set" | "runeword" | "magic" | "rare" | "crafted" | "superior"
  id         unique / set: row of UniqueItems / SetItems (as items carry it); runeword: row of
             Runes.txt (index into Tables.runes); crafted: CubeMain row of the recipe (Tables.cubemain);
             superior: QualityItems.txt row (default: the first that fits the base)
  base       item code. unique / set: the row's own code (default) or one of its upgrade tiers;
             the others: any base the quality and row allow
  ilvl       item level (default 99, crafted: the highest the recipe can give)
  ethereal   bool
  sockets    sockets before any corruption (runeword: = its number of runes)
  fillers    socketed items in order: a gem or rune code, or a jewel spec (dict)
  prefixes, suffixes   MagicPrefix / MagicSuffix row ids (magic: at most one of each)
  rare_name  [prefix name id, suffix name id] as saves carry them (rare / crafted)
  corruption CubeMain row of the corruption outcome (see `plan(...)["corruptions"]`)
  desecration  amulets: CubeMain row of the desecration outcome (see `plan(...)["desecrations"]`);
             needs a corruption (D288.1)
  rolls      {roll key: value}; every roll left out is perfect
  class      0-6 (Amazon..Assassin): the class a random-class-skills roll (func 36, Hellfire Torch) picks
             when `rolls` leaves that roll out
  gfx        picture id 0-7 for rings, amulets, charms and jewels
  automagic  the base's automagic affix as items carry it (AutoMagic.txt row + 1); 0 = none; left out:
             the legal one with the highest level, on bases with an "auto prefix" group (not unique/set)
  superior   runeword only: QualityItems.txt row of a superior base (left out: a normal base)

Rules, each from the tables or the game code (D2MOO, ThePhrozenKeep/D2MOO master):
  * a roll is any value from min to max of its property (min and max swapped when max < min, as every
    ITEMMODS_PropertyFuncNN does); "perfect" is the end with the larger magnitude; a roll func 17 saves
    as its stat (a cold length) stops at that stat's save width, as a saved item cannot hold more;
  * which property funcs roll and how a value becomes stats: ITEMMODS_PropertyFunc01-36
    (D2Common/src/Items/ItemMods.cpp); funcs not ported are refused, never guessed;
  * affix level: ITEMS_ComputeCraftedMagicAffixLevel; which affixes an item can have: the affix's
    spawnable, frequency, level/maxlevel, rare, class, itype/etype columns and group
    (ITEMS_RollMagicAffixesNew, ITEMMODS_CanItemHaveMagicAffix, ITEMMODS_CanItemHaveRareAffix), with PD2's
    changes (ProjectDiablo 103890F0, magic-affix-roll-pd2-weights-and-filters, D657.1): no version-0 affix,
    and rare column 0 not on rare or crafted items, 2 not on crafted items, 3 only on rare items;
  * magic items 1-2 affixes; both a prefix and a suffix whenever one fits from item level 65 (rings,
    amulets, jewels 85, charms 90) (PD2's 103855D0, magic-items-get-both-affixes-at-high-item-level, D657.2);
  * rare items 3-6 affixes, at least 4 from item level 45, 5 from 65, 6 from 85, jewels always 4
    (PD2's 10384080 in the stock rare roll, rare-affix-count-by-item-level, D543.1); crafted items 1-4
    with the minimum rising with item level (ITEMS_RollCraftedItem); at most three prefixes and three suffixes;
  * ethereal: weapons and armour with durability, never inferior items (ITEMS_RollEthereal...); set
    items too in PD2, which removes the stock set-item test (brain ethereal-roll-set-items-and-plus-25-percent, D494.1);
    saved defense x5/4 in PD2 (vanilla x3/2, items.ETHEREAL_DEFENSE); max durability the base's full one
    in PD2 (vanilla /2 + 1, ITEMMODS_ApplyEthereality; items.base_max_durability, D296.1);
  * max sockets: ItemTypes MaxSock1/25/40 by item level, capped by the base's gemsockets
    (ITEMS_GetMaxSockets) and by its size (PropertyFunc14);
  * sockets before corruption: normal and superior items drop with any number up to that; other items
    get them from their own "sock" property or from the CubeMain socket recipes that take them;
  * superior: a QualityItems.txt row's mod1/mod2, rows allowed by ITEMMODS_CanItemBeHighQuality, the
    first 4 only for throwing weapons and bases without durability (ITEMS_RollSuperiorItem);
  * automagic: an AutoMagic.txt row of the base's "auto prefix" group, checked like any affix
    (ITEMS_RollMagicAffixesNew with nAutoMagicGroup); none on unique and set items;
  * corruption: CubeMain's own rows. Cubing an item with a Worldstone Shard rolls `corruptor`
    (the "add corrupt factor" row, 1-1000); the cube then takes the first enabled row, in file order,
    that takes the item and whose op 16 threshold covers the roll. Chance of an outcome = the part of
    the roll range it covers. Outcomes that change the item ("usetype,rar": it becomes a random rare)
    are listed but cannot be forged.
"""

from __future__ import annotations

import copy
import random
import re
import struct
from fractions import Fraction
from math import floor

from . import tooltip
from .armory import Gap, _write_stats
from .bits import BitWriter
from .items import (
    FLAG_ETHEREAL,
    FLAG_RUNEWORD,
    ITEM_HEADER,
    ITEM_VERSION,
    MODE_SOCKET,
    PAGE_INVENTORY,
    STAT_ARMORCLASS,
    STAT_DURABILITY,
    STAT_MAXDURABILITY,
    STAT_NUMSOCKETS,
    Item,
    ItemParseError,
    _template_flags,
    _widths,
    base_max_durability,
    build_item,
    column_set,
    ethereal_defense,
    max_sockets,
    parse_item,
)
from .tables import Tables, copied

QUALITY_IDS = {
    "magic": 4,
    "set": 5,
    "rare": 6,
    "unique": 7,
    "crafted": 8,
    "runeword": 2,
    "superior": 3,
}
QUALITIES = tuple(QUALITY_IDS)
MAX_LEVEL = (
    99  # HARDCODEDCST_MAX_LEVEL (D2MOO); also the highest item level the forge makes
)
DONE_CORRUPTOR = 1001  # what most corruption outcome rows set `corruptnum` to, one above their 1-1000 roll;
# the map rows (t1me-t4me) set 3001, one above 1-3000 (CubeMain.txt, D751.1)
MAX_FILLER_DEPTH = 1  # a jewel in a socket cannot itself have sockets
# PD2's cube fails a CubeMain row with version == 200 when any item in the cube is a circlet base;
# every helm crafting row is version 200, so circlets cannot be crafted.
CIRCLETS = ("ci0", "ci1", "ci2", "ci3")


class ForgeError(ValueError):
    """The spec asks for something the installed build cannot make."""


def _i(v, default: int = 0) -> int:
    try:
        return int(str(v).strip()) if v is not None and str(v).strip() else default
    except ValueError:
        return default


def _int_arg(v, what: str) -> int:
    if (
        isinstance(v, bool)
        or not isinstance(v, (int, float))
        or (isinstance(v, float) and not v.is_integer())
    ):
        if isinstance(v, str) and re.fullmatch(r"-?\d+", v.strip()):
            return int(v)
        raise ForgeError(f"{what} must be a whole number")
    return int(v)


def perfect(lo: int, hi: int) -> int:
    """The best roll of a range: the end with the larger magnitude (+20% over +10%, -50% requirements
    over -25%)."""
    lo, hi = min(lo, hi), max(lo, hi)
    return lo if abs(lo) > abs(hi) else hi


# Funcs whose min/max columns are not a signed value (skill on event: chance and level; charges: count and
# level, a negative count being a formula; random skill or class: the roll picks one; a random Sorceress
# skill with its cast chance and level), so they say nothing about which way a property is better.
_NO_SIGN = {11, 12, 19, 25, 36}


def better_direction(t: Tables, code: str) -> int:
    """+1 when a larger value of the property is better, -1 when a smaller one is (DECISIONS 49).

    No table says which way a stat is good, so it is read from how the installed build rolls the
    property: the sign it carries in most rows of UniqueItems, SetItems (with the set bonuses),
    Runes, MagicPrefix and MagicSuffix. "ease" (requirements) is negative in 42 rows and positive in
    3, so -30% beats -20%; "vit" is positive in 35 rows, so Vitality -20 beats -30 (a drawback);
    "light" is positive in 71 rows, so Light Radius -4 beats -8. A tie or a property no row rolls
    counts as larger-is-better."""
    cache = t.__dict__.setdefault("_better_direction", None)
    if cache is None:
        pos: dict = {}
        neg: dict = {}

        def vote(c, a, b):
            c = (c or "").strip().lower()
            if not c or c.startswith("*"):
                return
            row = t.properties.get(c)
            if row is None or any(
                _i(row.get(f"func{i}")) in _NO_SIGN for i in range(1, 8)
            ):
                return
            a, b = _i(a), _i(b)
            v = a if abs(a) > abs(b) else b
            if v > 0:
                pos[c] = pos.get(c, 0) + 1
            elif v < 0:
                neg[c] = neg.get(c, 0) + 1

        for r in t.uniques:
            for i in range(1, 13):
                vote(r.get(f"prop{i}"), r.get(f"min{i}"), r.get(f"max{i}"))
        for r in t.sets:
            for i in range(1, 10):
                vote(r.get(f"prop{i}"), r.get(f"min{i}"), r.get(f"max{i}"))
            for n in range(1, 6):
                for ab in "ab":
                    vote(
                        r.get(f"aprop{n}{ab}"),
                        r.get(f"amin{n}{ab}"),
                        r.get(f"amax{n}{ab}"),
                    )
        for r in t.runes:
            for i in range(1, 8):
                vote(r.get(f"T1Code{i}"), r.get(f"T1Min{i}"), r.get(f"T1Max{i}"))
        for rows in (t.magic_prefixes, t.magic_suffixes):
            for r in rows:
                for i in (1, 2, 3):
                    vote(r.get(f"mod{i}code"), r.get(f"mod{i}min"), r.get(f"mod{i}max"))
        cache = {c: -1 for c, n in neg.items() if n > pos.get(c, 0)}
        t.__dict__["_better_direction"] = cache
    return cache.get((code or "").strip().lower(), 1)


# ---------------------------------------------------------------------------------- properties

# funcs whose value comes from min..max (13 = a durability percent: its stat, and the item's durability is
# set to its new maximum, ITEMMODS_PropertyFunc13)
ROLLING = {1, 2, 3, 5, 6, 7, 8, 10, 12, 13, 14, 17, 21, 22, 24, 25, 36}
FIXED = {11, 15, 16, 19, 20, 23}  # funcs whose min/max are not a roll
SUPPORTED = ROLLING | FIXED

# PD2's func 25 (Properties.txt sorc-skill-rand-ctc, Ormus' Robes): the roll is an index into these 20
# Sorceress attack skills; the item gets +par to that skill and a chance to cast it when casting
# (`sorc_random_skill_ctc`). Ice Bolt, Ice Blast, Frost Nova, Glacial Spike, Blizzard, Ice Barrage, Frozen
# Orb, Charged Bolt, Lightning, Nova, Chain Lightning, Telekinesis, Fire Bolt, Fire Ball, Blaze, Fire Wall,
# Meteor, Lesser Hydra, Hydra, Combustion.
SORC_RANDOM_SKILLS = (
    39,
    45,
    44,
    55,
    59,
    369,
    64,
    38,
    49,
    48,
    53,
    43,
    36,
    47,
    46,
    51,
    56,
    383,
    62,
    376,
)


def _skill_param(t: Tables, raw: str) -> int:
    """A par column: a number, or a skill given by name (Skills.txt `skill`)."""
    raw = (raw or "").strip()
    if not raw or re.fullmatch(r"-?\d+", raw):
        return _i(raw)
    low = raw.lower()
    for sid, r in t.skills.items():
        if r.get("skill", "").strip().lower() == low:
            return sid
    raise ForgeError(f"skill {raw!r} is not in the installed Skills.txt")


def _cdiv(a: int, b: int) -> int:
    """a / b as the game's C code divides: toward zero."""
    q = abs(a) // abs(b)
    return q if (a < 0) == (b < 0) else -q


def sorc_random_skill_ctc(
    t: Tables, skill_id: int, base_chance: int, base_level: int
) -> tuple[int, int]:
    """(chance, level) of func 25's cast-on-cast skill: a skill with a cooldown (Skills.txt delay: Blaze, Fire
    Wall, Blizzard, Meteor, Combustion) casts at 67% of the chance (min column), and the level (max column)
    drops by one for every 6 required levels past 6, each division toward zero: Ormus' Robes (12, 26) casts
    Frozen Orb (required level 30) at 12% and level 22, Meteor (24, delay) at 8% and level 23."""
    row = t.skills.get(skill_id)
    if row is None:
        return base_chance, base_level
    chance = _cdiv(base_chance * 67, 100) if _i(row.get("delay")) > 0 else base_chance
    lvl = base_level + _cdiv(_i(row.get("reqlevel")) - 6, -6)
    return chance, lvl


def _skill_level_from_ilvl(t: Tables, skill: int, mx: int, ilvl: int) -> int:
    """Skill level of a skill-on-event (func 11) or charged (func 19) property whose max column is 0 or
    negative: from the item level (skill-level-from-item-level-func-11-19, D2Common 6FD983D7 and 6FD974C6).
    Every division rounds toward zero (D691.5): 'of Magic Arrows' (max -10) at item level 50 is level 5."""
    row = t.skills.get(skill, {})
    req = _i(row.get("reqlevel"))
    maxlvl = _i(row.get("maxlvl"))
    maxlvl = maxlvl if maxlvl > 0 else 20
    ilvl = max(1, ilvl)
    if mx < 0:
        div = max(1, -_cdiv(max(1, MAX_LEVEL - req), mx))
        return max(1, _cdiv(ilvl - req, div))
    return min(max(1, _cdiv(ilvl - req, 4) + 1), maxlvl)


class Prop:
    """One property of a row (code, par, min, max) and where it came from."""

    def __init__(
        self, t: Tables, code: str, par: str, vmin, vmax, key: str, source: str
    ):
        self.code = code.strip()
        self.row = t.properties.get(self.code.lower())
        if self.row is None:
            raise ForgeError(
                f"{source}: property {self.code!r} is not in the installed Properties.txt"
            )
        self.funcs = [
            (
                _i(self.row.get(f"func{i}")),
                self.row.get(f"stat{i}", "").strip(),
                self.row.get(f"val{i}", "").strip(),
            )
            for i in range(1, 8)
        ]
        self.funcs = [f for f in self.funcs if f[0]]
        bad = [f for f, _, _ in self.funcs if f not in SUPPORTED]
        if bad:
            raise ForgeError(
                f"{source}: property {self.code} uses game function {bad[0]}, which the forge "
                "does not reproduce"
            )
        self.par_raw = (par or "").strip()
        self.par = _skill_param(t, self.par_raw)
        self.min, self.max = _i(vmin), _i(vmax)
        self.key, self.source = key, source
        self._t = t
        # the roll range: min to max, cut to what a stat's save field holds where func 17 (no par)
        # saves the roll itself as that stat, in every column set so an older item's edit fits too
        # (Baranar's Star's and Winter's cold length stop at 255: coldlength is 8 bits). min and max
        # stay as they are: funcs 15 and 16 save them (Adds 50-300 cold damage).
        lo, hi = min(self.min, self.max), max(self.min, self.max)
        if any(f == 25 for f, _, _ in self.funcs):
            # func 25: min and max are the cast chance and level; the roll is the skill's index
            lo, hi = 0, len(SORC_RANDOM_SKILLS) - 1
        self._lo, self._hi = lo, hi
        if not self.par:
            for f, stat, _ in self.funcs:
                sd = t.stat(stat) if f == 17 and stat else None
                for bits, add, _ in sd.sets.values() if sd is not None else ():
                    if bits > 0:
                        lo, hi = max(lo, -add), min(hi, (1 << bits) - 1 - add)
            # an empty range keeps min-max, so the save-width refusal still fires
            if lo <= hi:
                self._lo, self._hi = lo, hi

    @property
    def lo(self) -> int:
        return self._lo

    @property
    def hi(self) -> int:
        return self._hi

    @property
    def perfect(self) -> int:
        """The best value of the range: its larger end, or its smaller one for a property where smaller is
        better (`better_direction`)."""
        return self.hi if better_direction(self._t, self.code) > 0 else self.lo

    def rolls(self) -> bool:
        """True if the game picks this property's value from a range."""
        if self.lo == self.hi:
            return False
        for f, _, _ in self.funcs:
            if f == 17 and self.par:
                continue
            if f in ROLLING:
                return True
        return False

    def stats(
        self,
        t: Tables,
        bdef,
        is_weapon: bool,
        value: int | None,
        ilvl: int,
        out: dict,
        state: dict,
        throw: bool = True,
    ) -> None:
        """Add this property's stats with roll `value` (None = perfect) into out {(id, param): v}.
        `state` collects item-level effects: sockets, ethereal. `throw` False: no throw-damage copies
        (159/160) of min/max damage, for reading an item saved without them (`throw_saved`)."""
        v = self.perfect if value is None else value
        prev = v
        tmp: list[dict] = []

        def damage(value: int, one: str, two: str) -> None:
            # funcs 5 and 6 (6FD987C0, 6FD98630) also add the throw damage 159/160, floored by the base's
            # missile damage, on an item that is not a weapon (6FD74430, type 45) or is a throwing weapon
            # (6FD74C30): the same add as 160 at 6FD9879D, which the S14 game saved on its Throwing Axe of
            # Gore (22 = 160 = 8, D737.5), so on a charm or jewel too (D804.2). `throw=False` leaves them out
            # for an item saved without them (an older writer's, D691.7).
            tooltip._damage(t, tmp, bdef, is_weapon, value, one, two, throw=throw)

        for func, stat, val in self.funcs:
            if func in (1, 2, 8, 13):  # param 0: the game does not pass par (D691.6)
                tooltip._add(t, tmp, stat, v)
            elif func == 3:
                tooltip._add(t, tmp, stat, prev)
            elif func == 5:
                damage(v, "mindamage", "secondary_mindamage")
            elif func == 6:
                damage(v, "maxdamage", "secondary_maxdamage")
            elif func == 7:
                tooltip._add(t, tmp, "item_maxdamage_percent", v)
                tooltip._add(t, tmp, "item_mindamage_percent", v)
            elif func == 10:  # skill tab: par = class * 3 + tab
                tooltip._add(t, tmp, stat, v, (self.par % 3) | ((self.par // 3) << 3))
            elif func == 11:  # skill on event: par = skill, min = chance, max = level
                chance = self.min if self.min > 0 else 5
                lvl = (
                    self.max
                    if self.max > 0
                    else _skill_level_from_ilvl(t, self.par, self.max, ilvl)
                )
                tooltip._add(t, tmp, stat, chance, (self.par << 6) | (lvl & 0x3F))
            elif func == 12:  # random skill: the roll picks the skill, par is its level
                tooltip._add(t, tmp, stat, self.par, v)
            elif (
                func == 25
            ):  # random Sorceress skill: the roll picks it (SORC_RANDOM_SKILLS), +par
                # to it and a chance to cast it on casting
                sid = SORC_RANDOM_SKILLS[v]
                chance, lvl = sorc_random_skill_ctc(t, sid, self.min, self.max)
                if self.par:
                    tooltip._add(t, tmp, "item_singleskill", self.par, sid)
                if chance:
                    tooltip._add(
                        t, tmp, "item_skilloncast", chance, (sid << 6) | (lvl & 0x3F)
                    )
            elif func == 14:  # sockets
                state["sockets"] = v if v > 0 else self.par
            elif func == 15:
                if stat == "mindamage":
                    damage(self.min, "mindamage", "secondary_mindamage")
                else:
                    tooltip._add(t, tmp, stat, self.min)
            elif func == 16:
                if stat == "maxdamage":
                    damage(self.max, "maxdamage", "secondary_maxdamage")
                else:
                    tooltip._add(t, tmp, stat, self.max)
            elif func == 17:  # per level / length: the par column, else the roll
                # (which stops at the stat's save width, `lo`/`hi`: a saved item cannot hold more)
                tooltip._add(t, tmp, stat, self.par or v)
            elif (
                func == 19
            ):  # charges, full: the top of the game's roll of count / 8 + 1 to count
                lvl = (
                    self.max
                    if self.max > 0
                    else _skill_level_from_ilvl(t, self.par, self.max, ilvl)
                )
                n = self.min
                if n < 0:
                    n = lvl * -n // 8 - n
                n = 5 if self.min == 0 else min(max(n, 1), 255)
                tooltip._add(t, tmp, stat, (n << 8) | n, (self.par << 6) | (lvl & 0x3F))
            elif func == 20:
                tooltip._add(t, tmp, "item_indesctructible", 1)
            elif func == 21:  # class skills: the class is the property's val column
                tooltip._add(t, tmp, stat, v, _i(val))
            elif func in (22, 24):
                tooltip._add(t, tmp, stat, v, self.par)
            elif func == 23:
                state["ethereal"] = True
            elif (
                func == 36
            ):  # random class skills: the roll picks the class; the level is the Properties
                # row's val column (PD2's randclassskill1-3 carry 2/2/3 there; the S14 game saved Hellfire
                # Torch as +2 to one class); par is not read and a val of 0 adds nothing (6FD98220, D691.6)
                if _i(val):
                    tooltip._add(t, tmp, stat, _i(val), v)
            prev = v
        for e in tmp:
            k = (e["id"], e.get("param", 0))
            out[k] = out.get(k, 0) + e["value"]


def throw_saved(t: Tables, ids) -> bool:
    """False when an item's saved stat ids hold min or max damage (21-24) and neither throw-damage copy
    (159/160): a writer that left them out made it (D691.7: older charms and jewels), so reading its rolls
    takes no 159/160 (`Prop.stats(throw=False)`). True otherwise: the game's funcs 5 and 6 add them (D804.2)."""

    def sid(name: str) -> int:
        sd = t.stat(name)
        return sd.id if sd is not None else -1

    ids = set(ids)
    dmg = {
        sid(n)
        for n in (
            "mindamage",
            "maxdamage",
            "secondary_mindamage",
            "secondary_maxdamage",
        )
    }
    throw = {sid("item_throw_mindamage"), sid("item_throw_maxdamage")}
    return not (ids & dmg) or bool(ids & throw)


def defense_bumps(t: Tables, code: str, props: list) -> int:
    """How often the game raises an armour's base defense when these properties are applied: every func 2
    on an enhanced-defense or defense stat, and a superior bonus's func 1 on one, calls sub_6FD92CF0
    (D2MOO D2Common ItemMods.cpp), which sets the base defense to max(defense + 1, the base's maxac + 1).
    So an armour with n of them saves the base's maxac + n, whatever its roll was (seen on real items:
    every enhanced-defense armour in the armory fixtures that is not upgraded has maxac + 1, a unique
    corrupted to more enhanced defense maxac + 2)."""
    d = t.item(code)
    if not d or not d.maxac or not t.is_type(code, "armo"):
        return 0
    n = 0
    for p in props:
        for f, stat, _ in getattr(p, "funcs", ()):
            if stat in ("item_armor_percent", "armorclass") and (
                f == 2 or (f == 1 and p.key.startswith("q"))
            ):
                n += 1
    return n


def upgrade_defense(
    t: Tables, steps: list, defense: int, ethereal: bool = False
) -> int:
    """An armour's base defense (before ethereal) after these cube upgrade steps (`upgrade_steps`): each
    step keeps its place in the old base's minac-maxac range at the same place in the new one (PD2's
    transmute, ProjectDiablo.dll 10365805 / 10365A08, D496.3; D524.1 as amended by D595.1). `defense` is
    the base defense, or the saved one when `ethereal`: the game divides that by 1.25 (D633.1), and each
    step is its own transmute, which saves its result x 1.25 truncated before the next one reads it."""
    for i, st in enumerate(steps):
        if ethereal and i:
            defense = ethereal_defense(defense)
        defense = mapped_defense(
            t.item(st["from"]), t.item(st["to"]), defense, ethereal
        )
    return defense


def upgrade_durability(maxdur: int) -> tuple[int, int] | None:
    """(lo, hi) of the durability a cube upgrade gives on a base whose saved max durability is `maxdur`
    (`base_max_durability`), or None without one. The item-stats init the upgrade runs (D2Game
    d966904eb5022c2e 6FC311D2 for armour, 6FC312A2 for weapons) sets durability (stat 72) to h + a roll
    below h, h = the Items durability byte >> 1, at most 255, the roll (6FC211D0) being 0 when h is 0:
    so h to 2h - 1 (uhn's 45: 22-43). Not the item's own durability percent: no property is applied again
    (cube-upgrade-rerolls-base, D762.1)."""
    if not maxdur:
        return None
    h = maxdur >> 1
    return min(h, 255), min(h + max(h - 1, 0), 255)


def upgrade_quantity(t: Tables, code: str) -> int:
    """The quantity (stat 70) a cube upgrade gives a stackable unique or set item on base `code`: the
    item-stats init rolls one between the min and total max stack but makes it 1 for an item of quality
    4-9 (D2Game 6FC31287, D2Common #10516), and PD2's transmute then gives a throwable (its type's
    ItemTypes Throwable) 50 (ProjectDiablo.dll 10365B5D). D762.2."""
    d = t.item(code)
    return 50 if _i(t.type_row.get(d.type.strip(), {}).get("Throwable")) == 1 else 1


def _f32(x: float) -> float:
    """x rounded to a 32-bit float, as the game's SSE single-precision code holds it."""
    return struct.unpack("<f", struct.pack("<f", x))[0]


def mapped_defense(old, new, defense: int, ethereal: bool = False) -> int:
    """`defense` at its place of old's minac-maxac in new's, as PD2's transmute computes it (ProjectDiablo.dll
    d966904eb5022c2e, 10365805-10365A65, D595.1), in 32-bit floats as the game does:
    the old defense d is the saved defense (stat 31), or when `ethereal` that saved defense / 1.25, divided
    in doubles and held as a float, no truncation (10365839, D633.1);
    the old range R is maxac - minac, or 1 when the base has none (maxac + 1 - minac); the band of
    d +- 0.5 as a place, a = max(0, (d - 0.5 - minac) / R) and b = min(1, (d + 0.5 - minac) / R),
    is clamped at each end on its own; the game picks a + r / 100, r = its roll below trunc(100 (b - a)),
    which is 0 when that is 1 or less (or b < a); the new defense is new minac + roundf(place x new range),
    the base defense before ethereal (the caller saves it x 1.25 truncated, as 10365A4A does).
    So the place is not held at 1: an enhanced-defense armour's maxac + 1 has a > 1 and no roll, and maps
    above the new maxac. Where the game does roll (two or more steps), pd2save takes the band's middle,
    (d - minac) / R, half rounded up, so an edit is repeatable (D524.1), with d the exact saved x 4/5 there,
    not its float, so an exact half rounds up (D633.2). The middle is held at the band's low end 0: an
    ethereal item's saved x 4/5 can be a little under minac."""
    lo, hi = min(old.minac, old.maxac), max(old.minac, old.maxac)
    nlo, nhi = min(new.minac, new.maxac), max(new.minac, new.maxac)
    top = hi if hi != lo else hi + 1
    r = top - lo
    d = _f32(_f32(defense) / 1.25) if ethereal else _f32(defense)
    a = max(0.0, _f32(1.0 - _f32(_f32(top - _f32(d - 0.5)) / r)))
    b = min(1.0, _f32(1.0 - _f32(_f32(top - _f32(d + 0.5)) / r)))
    if (
        _f32(_f32(b - a) * 100.0) >= 2.0
    ):  # the game rolls: the band's middle, in exact fractions
        x = (
            Fraction(defense * 4, 5) if ethereal else Fraction(defense)
        )  # pd2save's own pick (D633.2)
        place = max((x - lo) / r, Fraction(0))
        return nlo + floor(place * (nhi - nlo) + Fraction(1, 2))
    x = _f32(_f32(nhi - nlo) * a)
    return nlo + int(x + 0.5)  # roundf, x >= 0


def effective_maxdur(t: Tables, maxdur: int, stats: dict) -> int:
    """STATLIST_GetMaxDurabilityFromUnit: the saved max plus flat maxdurability plus item_maxdurability_percent
    of the saved max (what ITEMMODS_PropertyFunc13 sets the durability to)."""
    flat = pct = 0
    for (sid, _p), v in stats.items():
        name = t.stat(sid).name if t.stat(sid) else ""
        if name == "maxdurability":
            flat += v
        elif name == "item_maxdurability_percent":
            pct += v
    return max(1, maxdur + flat + maxdur * pct // 100)


def _row_props(
    t: Tables, row: dict, cols: tuple, n: int, key: str, source: str, start: int = 1
) -> list[Prop]:
    """Props of a row, columns cols = (code, par, min, max) with the number appended."""
    out = []
    for i in range(start, start + n):
        code = row.get(f"{cols[0]}{i}", "").strip()
        if code and not code.startswith("*"):
            out.append(
                Prop(
                    t,
                    code,
                    row.get(f"{cols[1]}{i}", ""),
                    row.get(f"{cols[2]}{i}"),
                    row.get(f"{cols[3]}{i}"),
                    f"{key}{i}",
                    source,
                )
            )
    return out


def _affix_props(t: Tables, row: dict, key: str, source: str) -> list[Prop]:
    """MagicPrefix/MagicSuffix mods: mod1code, mod1param, mod1min, mod1max ... mod3."""
    out = []
    for i in (1, 2, 3):
        code = row.get(f"mod{i}code", "").strip()
        if code:
            out.append(
                Prop(
                    t,
                    code,
                    row.get(f"mod{i}param", ""),
                    row.get(f"mod{i}min"),
                    row.get(f"mod{i}max"),
                    f"{key}{i}",
                    source,
                )
            )
    return out


def _cube_props(t: Tables, row: dict, key: str, source: str) -> list[Prop]:
    out = []
    for n in range(1, 6):
        code = row.get(f"mod {n}", "").strip()
        if code:
            ch = row.get(f"mod {n} chance", "").strip()
            if ch and _i(ch) < 100:
                raise ForgeError(
                    f"{source}: mod {code} is only added by chance; not forged"
                )
            out.append(
                Prop(
                    t,
                    code,
                    row.get(f"mod {n} param", ""),
                    row.get(f"mod {n} min"),
                    row.get(f"mod {n} max"),
                    f"{key}{n}",
                    source,
                )
            )
    return out


# ---------------------------------------------------------------------------------- base facts


def _cube(t: Tables) -> list[dict]:
    """CubeMain.txt rows in file order (the cube tries them in that order)."""
    return t.extra("CubeMain.txt")


def _type_row(t: Tables, code: str) -> dict:
    d = t.item(code)
    return t.type_row.get(d.type.strip(), {}) if d else {}


def gear(t: Tables, code: str) -> bool:
    return t.is_type(code, "weap") or t.is_type(code, "armo")


def quiver(t: Tables, code: str) -> bool:
    """Arrows and bolts (ItemTypes misl: bowq, xboq). They are Misc.txt items, so they save no defense or
    durability (the serializer writes those for armo/weap only) but a quantity, and take sockets by
    their ItemTypes MaxSock columns and gemsockets (D298.1)."""
    return t.is_type(code, "misl")


def can_be_ethereal(t: Tables, code: str) -> bool:
    d = t.item(code)
    return bool(d) and gear(t, code) and not d.nodurability and d.durability > 0


def can_be_ethereal_at_quality(
    t: Tables,
    code: str,
    quality: int,
    unique_id: int | None = -1,
    set_id: int | None = -1,
    *,
    runeword: bool = False,
) -> bool:
    """Whether an item of `code` and `quality` can be ethereal: either its base can drop ethereal
    (`can_be_ethereal`), or it is a set, rare, unique or crafted (non-runeword) item whose
    `CubeMain.txt` upgrade chain reaches `code` from an ethereal lower tier (such as an upgraded
    Phase Blade)."""
    code = str(code or "").strip()
    if quality == 1 or not gear(t, code):
        return False
    if can_be_ethereal(t, code):
        return True
    if runeword or quality not in (5, 6, 7, 8):
        return False
    if quality in (5, 7):
        uid = -1 if unique_id is None else unique_id
        sid = -1 if set_id is None else set_id
        own = upgraded_from(t, quality, uid, sid, code)
        if own is None or not can_be_ethereal(t, own):
            return False
        probe = {
            "code": own,
            "quality": quality,
            "sockets": 0,
            "ethereal": True,
            "runeword": False,
            "unique_id": uid if quality == 7 else None,
            "set_id": sid if quality == 5 else None,
        }
        try:
            upgrade_steps(t, probe, code)
            return True
        except ForgeError:
            return False
    d = t.item(code)
    tiers = list(d.tiers) if d else []
    if code not in tiers:
        return False
    for lo in tiers[: tiers.index(code)]:
        if not can_be_ethereal(t, lo):
            continue
        probe = {
            "code": lo,
            "quality": quality,
            "sockets": 0,
            "ethereal": True,
            "runeword": False,
        }
        try:
            upgrade_steps(t, probe, code)
            return True
        except ForgeError:
            continue
    return False


def affix_level(t: Tables, code: str, ilvl: int) -> int:
    """ITEMS_ComputeCraftedMagicAffixLevel (D2MOO D2Game ItemsMagic.cpp)."""
    d = t.item(code)
    qlvl = d.qlvl if d else 0
    lvl = max(ilvl, qlvl)
    if d and d.magiclvl:
        req = d.magiclvl + lvl
    else:
        half = qlvl // 2
        dist = MAX_LEVEL - half
        req = 2 * lvl - half - dist if lvl >= dist else lvl - half
    return min(max(req, 1), MAX_LEVEL)


def wear_class(t: Tables, code: str) -> str:
    """The class code ("ama", ...) only whose characters may wear base `code`, "" for everyone: its first type's own
    ItemTypes.txt Class, no Equiv walk, as the game's requirement check reads it (D2Common 6FD74280; brain
    class-items-mercenaries-may-use, D1096.2, D1096.6). So a dagger, whose type knif counts as the Assassin's asm, is
    everyone's. The affix roll's class test reads the same function (PD2 1038940B, D1100.1), so the forge's affix
    legality, the affix lists, the base ranking and the runeword bases use it too; nothing follows Equiv for a class."""
    d = t.item(code)
    if d is None:
        return ""
    return t.type_row.get((d.type or "").strip(), {}).get("Class", "").strip()


def _types_of(t: Tables, code: str) -> list[str]:
    d = t.item(code)
    if not d:
        return []
    out, todo = [], [d.type.strip(), d.type2.strip()]
    while todo:
        ty = todo.pop(0)
        if ty and ty not in out:
            out.append(ty)
            todo.extend(t.type_equiv.get(ty, ()))
    return out


def can_be_rare(t: Tables, code: str) -> bool:
    return _type_row(t, code).get("Rare", "").strip() == "1"


def normal_allowed(t: Tables, code: str) -> bool:
    """A base the game makes in normal quality (runeword bases): not a type that is only magic."""
    d = t.item(code)
    if not d or d.quest or not (gear(t, code) or quiver(t, code)):
        return False
    for ty in (d.type, d.type2):
        if t.type_row.get(ty.strip(), {}).get("Magic", "").strip() == "1":
            return False
    return True


def _types_ok(
    t: Tables, code: str, row: dict, inc: str, exc: str, n_inc: int, n_exc: int
) -> bool:
    for i in range(1, n_exc + 1):
        e = row.get(f"{exc}{i}", "").strip()
        if e and t.is_type(code, e):
            return False
    return any(
        row.get(f"{inc}{i}", "").strip() and t.is_type(code, row[f"{inc}{i}"].strip())
        for i in range(1, n_inc + 1)
    )


def forgeable_base(t: Tables, code: str) -> bool:
    """Weapons, armour, quivers, rings, amulets, charms and jewels; not quest items or simple items."""
    d = t.item(code)
    if not d or d.quest or d.compactsave:
        return False
    if gear(t, code) or quiver(t, code):
        return True
    return any(t.is_type(code, ty) for ty in ("ring", "amul", "char", "jewl"))


# ---------------------------------------------------------------------------------- affixes


def affix_ok(
    t: Tables, suffix: bool, idx: int, code: str, ilvl: int, quality: int
) -> str | None:
    """None if MagicPrefix/MagicSuffix row idx can roll on this base at this item level and quality,
    else why not."""
    row = t.magic_affix(suffix, idx)
    if row is None:
        return "no such affix"
    return _affix_row_ok(t, row, code, ilvl, quality)


def _rare_column_ok(rare: int, quality: int) -> str | None:
    """PD2's rare column test (ProjectDiablo 1038932E in its affix roll 103890F0, build d966904eb5022c2e;
    brain entry magic-affix-roll-pd2-weights-and-filters, D657.1): 0 not on rare, crafted or tempered items
    (qualities 6, 8, 9), 2 not on crafted or tempered items, 3 only on rare items; 1 and any other value
    anywhere."""
    if rare == 0 and quality in (6, 8, 9):
        return "magic items only"
    if rare == 2 and quality in (8, 9):
        return "not on crafted items"
    if rare == 3 and quality != 6:
        return "rare items only"
    return None


def _affix_row_ok(
    t: Tables, row: dict, code: str, ilvl: int, quality: int
) -> str | None:
    """The checks PD2's affix roll (ProjectDiablo 103890F0, the stock ITEMS_RollMagicAffixesNew with PD2's
    changes; magic-affix-roll-pd2-weights-and-filters) makes on one MagicPrefix/MagicSuffix/AutoMagic row."""
    if _i(row.get("spawnable")) != 1:
        return "not spawnable"
    if (
        _i(row.get("version")) == 0
    ):  # 103892A2: PD2 never rolls a version-0 affix (D657.1)
        return "never rolls in PD2 (version 0)"
    if _i(row.get("frequency")) <= 0:
        return "never rolls (frequency 0)"
    alvl = affix_level(t, code, ilvl)
    lvl, maxlvl = _i(row.get("level")), _i(row.get("maxlevel"))
    if lvl > alvl:
        return f"needs affix level {lvl} (this item: {alvl})"
    if maxlvl and alvl > maxlvl:
        return f"only up to affix level {maxlvl} (this item: {alvl})"
    why = _rare_column_ok(_i(row.get("rare")), quality)
    if why:
        return why
    cls = row.get("classspecific", "").strip()
    if cls and wear_class(t, code) not in ("", cls):
        return f"only on {cls} items"
    first = t.properties.get(row.get("mod1code", "").strip().lower(), {})
    if (
        first.get("stat1", "").strip() == "item_numsockets"
        and max_sockets(t, code, ilvl) <= 0
    ):
        return "a socket affix on an item that cannot have sockets"
    if not _types_ok(t, code, row, "itype", "etype", 7, 5):
        return "not on this kind of item"
    return None


# ---------------------------------------------------------------------------------- superior, automagic

# ITEMMODS_CanItemBeHighQuality (D2MOO D2Common ItemMods.cpp): the QualityItems.txt column that lets a
# row on a base whose first type is exactly this one
_HIQ_TYPES = (
    ("shield", "shie"),
    ("scepter", "scep"),
    ("wand", "wand"),
    ("staff", "staf"),
    ("bow", "bow"),
    ("bow", "xbow"),
    ("boots", "boot"),
    ("gloves", "glov"),
    ("belt", "belt"),
)


def superior_ok(t: Tables, idx: int, code: str) -> str | None:
    """None if QualityItems.txt row idx can be a superior bonus of this base, else why not.
    ITEMS_RollSuperiorItem (D2MOO D2Game ItemsMagic.cpp) rolls only the first 4 rows for a throwing
    weapon (its type's ItemTypes "Throwable") or a base without durability, and a row must pass
    ITEMMODS_CanItemBeHighQuality: its weapon column for weapons other than staves, bows, crossbows,
    scepters and wands, its armor column for armour other than shields, boots, gloves and belts, else
    the column of that exact type."""
    row = t.quality_item(idx)
    d = t.item(code)
    if row is None:
        return "no such superior row"
    if not d or not normal_allowed(t, code):
        return "this base is never superior"
    throwable = _i(t.type_row.get(d.type.strip(), {}).get("Throwable")) == 1
    if (throwable or d.nodurability) and idx >= 4:
        return "throwing weapons and bases without durability only get the first 4 superior rows"
    ty = d.type.strip()
    if (
        _i(row.get("weapon"))
        and t.is_type(code, "weap")
        and ty not in ("staf", "bow", "xbow", "scep", "wand")
    ):
        return None
    if (
        _i(row.get("armor"))
        and t.is_type(code, "armo")
        and ty not in ("shie", "boot", "glov", "belt")
    ):
        return None
    if any(_i(row.get(col)) and ty == want for col, want in _HIQ_TYPES):
        return None
    return "this bonus is not for this kind of item"


def superior_rows(t: Tables, code: str) -> list[int]:
    return [i for i in range(len(t.quality_items)) if superior_ok(t, i, code) is None]


def superior_label(t: Tables, idx: int) -> str:
    row = t.quality_item(idx) or {}
    return (
        ", ".join(
            e
            for e in (row.get("effect1", "").strip(), row.get("effect2", "").strip())
            if e
        )
        or f"#{idx}"
    )


def superior_props(t: Tables, row: dict) -> list[Prop]:
    """A QualityItems.txt row's mod1/mod2 (ITEMMODS_AssignProperty PROPMODE_GRADE: two properties; the
    old ToHit/Dam%/AC%/Dur% columns are not read by the game, DATATBLS_LoadQualityItemsTxt)."""
    label = ", ".join(
        e for e in (row.get("effect1", "").strip(), row.get("effect2", "").strip()) if e
    )
    return _affix_props(t, row, "q", f"superior ({label})" if label else "superior")


def automagic_props(t: Tables, row: dict) -> list[Prop]:
    """An AutoMagic.txt row's mods, applied like an affix's (PROPMODE_AFFIX)."""
    name = row.get("Name", "").strip()
    return _affix_props(
        t, row, "am", f"automagic {tooltip.clean(t.strings.get(name, name))}"
    )


def automagic_ok(
    t: Tables, aid: int, code: str, ilvl: int, quality: int, groups=()
) -> str | None:
    """None if saved automagic id `aid` (AutoMagic.txt row aid - 1) can be this base's automagic affix.
    The game rolls it from the AutoMagic rows of the base's "auto prefix" group with the same checks as
    any affix (ITEMS_RollMagicAffixesNew with nAutoMagicGroup); unique and set items have none (no unique
    or set item the game saved in the fixtures has one, every other quality on such bases does).
    `groups`: the groups of the item's prefixes and suffixes. The automagic roll comes after them and skips a
    row of the group of one of them (automagic-rolls-after-prefixes-and-suffixes, D911.1, D914.1)."""
    row = t.automagic_row(aid)
    d = t.item(code)
    if row is None:
        return "no such automagic row"
    if quality in (5, 7):
        return "unique and set items have no automagic affix"
    if not d or not d.auto_prefix:
        return "this base has no automagic affix"
    if _i(row.get("group")) != d.auto_prefix:
        return f"not of this base's automagic group ({d.auto_prefix})"
    if d.auto_prefix in groups:
        return (
            f"a prefix or suffix of its group ({d.auto_prefix}) is on the item, and the game then rolls "
            "no automagic affix"
        )
    return _affix_row_ok(t, row, code, ilvl, quality)


def automagic_ids(
    t: Tables, code: str, ilvl: int, quality: int, groups=()
) -> list[int]:
    return [
        i
        for i in range(1, len(t.automagic) + 1)
        if automagic_ok(t, i, code, ilvl, quality, groups) is None
    ]


def best_automagic(t: Tables, ids: list[int]) -> int:
    """The default automagic affix: the legal row with the highest level (Archer's +3 over Bowyer's +2),
    the first in file order on a tie; 0 when none is legal."""
    best = 0
    for i in ids:
        if not best or _i(t.automagic_row(i).get("level")) > _i(
            t.automagic_row(best).get("level")
        ):
            best = i
    return best


def rare_name_ok(t: Tables, name_id: int, prefix: bool, code: str) -> bool:
    """ITEMMODS_CanItemHaveRareAffix for a rare name id ([none] + RareSuffix + RarePrefix)."""
    nsuf = len(t.rare_suffixes)
    if prefix != (name_id > nsuf):
        return False
    row = t.rare_name_row(name_id)
    if not row or not row.get("name", "").strip():
        return False
    return _types_ok(t, code, row, "itype", "etype", 7, 4)


def rare_names(t: Tables, code: str) -> tuple[list[int], list[int]]:
    key = ("_forge_rare_names", code)  # kept per Tables (D357.1); a copy goes out
    if key not in t._extra:
        t._extra[key] = _rare_names_raw(t, code)
    return tuple(list(x) for x in t._extra[key])


def _rare_names_raw(t: Tables, code: str) -> tuple[list[int], list[int]]:
    nsuf = len(t.rare_suffixes)
    pre = [
        nsuf + 1 + i
        for i in range(len(t.rare_prefixes))
        if rare_name_ok(t, nsuf + 1 + i, True, code)
    ]
    suf = [1 + i for i in range(nsuf) if rare_name_ok(t, 1 + i, False, code)]
    return pre, suf


def crafted_affix_range(ilvl: int) -> tuple[int, int]:
    """ITEMS_RollCraftedItem: up to 4 affixes; at least 1, 2 above item level 30, 3 above 50, 4 above 70."""
    lo = 1 + (ilvl > 30) + (ilvl > 50) + (ilvl > 70)
    return lo, 4


def rare_affix_range(t: Tables, code: str, ilvl: int) -> tuple[int, int]:
    """PD2's rare affix count (ProjectDiablo 10384080, called from the stock rare roll at D2Game 6FC352BF,
    build d966904eb5022c2e; brain entry rare-affix-count-by-item-level, D543.1): a jewel always 4;
    anything else 6 at item level 85 or more, 5-6 at 65-84, 4-6 at 45-64, 3-6 below 45."""
    if t.is_type(code, "jewl"):
        return 4, 4
    return (6 if ilvl >= 85 else 5 if ilvl >= 65 else 4 if ilvl >= 45 else 3), 6


# PD2's wrapper of the magic item's prefix and suffix roll (ProjectDiablo 103855D0, called from the stock
# magic-item roll D2Game 6FC303C0 at +0x1040D and +0x1047D, build d966904eb5022c2e; brain entry
# magic-items-get-both-affixes-at-high-item-level, D657.2) forces the roll, in this order: (ItemTypes row
# without the "Expansion" divider, the code it has in this build, the lowest forced item level; 0 = always).
# Its type test is D2Common #10744, which follows Equiv1/Equiv2 (a small charm is a charm). Any other item is
# forced from FORCED_AFFIX_LEVEL. A row whose code moved gives no rule (never forced) rather than a wrong one.
FORCED_AFFIX_TYPES = (
    (105, "map", 0),
    (13, "char", 90),
    (10, "ring", 85),
    (12, "amul", 85),
    (58, "jewl", 85),
)
FORCED_AFFIX_LEVEL = 65


def magic_forced_level(t: Tables, code: str) -> int | None:
    """The lowest item level from which PD2 gives a magic item of this base both a prefix and a suffix
    whenever one fits (0: always), None when the ItemTypes rows the rule names moved in these tables."""
    rows = [
        r
        for r in t.extra("ItemTypes.txt")
        if r.get("ItemType", "").strip() != "Expansion"
    ]
    for idx, ty, lvl in FORCED_AFFIX_TYPES:
        if not (0 <= idx < len(rows)) or rows[idx].get("Code", "").strip() != ty:
            return None
    for _idx, ty, lvl in FORCED_AFFIX_TYPES:
        if t.is_type(code, ty):
            return lvl
    return FORCED_AFFIX_LEVEL


def _forced_other_affix(
    t: Tables, code: str, ilvl: int, q: int, suffix: bool, group: int
) -> str | None:
    """The name of an affix of the other kind than the one a forced magic item holds that could roll beside
    it (legal and not of its group), None when none fits."""
    rows = t.magic_prefixes if suffix else t.magic_suffixes
    for idx in range(1, len(rows)):
        if affix_ok(t, not suffix, idx, code, ilvl, q) is None:
            g = _i(t.magic_affix(not suffix, idx).get("group"))
            if not (g and g == group):
                return tooltip.clean(t.magic_affix_name(not suffix, idx)) or f"#{idx}"
    return None


# ---------------------------------------------------------------------------------- the cube


def _input_matches(t: Tables, inp: str, it: dict) -> bool:
    """A CubeMain input ("weap,nos,uni", "Annihilus", "helm,sock,rar") against an item described by
    it = {code, quality, sockets, ethereal, runeword, unique_id, set_id}. Modifiers as
    DATATBLS_CubeMainInputLinker reads them (D2MOO D2Common HoradricCube.cpp); an unknown modifier
    ends the list there, as the game does."""
    parts = [p.strip() for p in (inp or "").strip().strip('"').split(",") if p.strip()]
    if not parts:
        return False
    head, code = parts[0], it["code"]
    if head == "any":
        pass
    elif head in t.type_row:
        if not t.is_type(code, head):
            return False
    elif t.item(head) is not None:
        if code != head:
            return False
    else:
        u = next(
            (i for i, r in enumerate(t.uniques) if r.get("index", "").strip() == head),
            None,
        )
        if u is not None:
            if it["quality"] != 7 or it.get("unique_id") != u:
                return False
        else:
            s = next(
                (i for i, r in enumerate(t.sets) if r.get("index", "").strip() == head),
                None,
            )
            if s is None or it["quality"] != 5 or it.get("set_id") != s:
                return False
    quals = {
        "low": 1,
        "nor": 2,
        "hiq": 3,
        "mag": 4,
        "set": 5,
        "rar": 6,
        "uni": 7,
        "crf": 8,
        "tmp": 9,
    }
    d = t.item(code)
    for m in parts[1:]:
        m = m.split("=")[0]
        if m == "qty":
            continue
        if m in quals:
            if it["quality"] != quals[m]:
                return False
        elif m == "nos":
            if it["sockets"]:
                return False
        elif m == "sock":
            if not it["sockets"]:
                return False
        elif m == "noe":
            if it["ethereal"]:
                return False
        elif m == "eth":
            if not it["ethereal"]:
                return False
        elif m in ("bas", "exc", "eli"):
            tiers = d.tiers if d else ()
            n = ("bas", "exc", "eli").index(m)
            if len(tiers) <= n or tiers[n] != code:
                return False
        elif m == "nru":
            if it["runeword"]:
                return False
        elif m == "upg":
            return False  # an upgraded item; the forge does not track upgrades
        else:
            break
    return True


# ---------------------------------------------------------------------------------- base upgrades (D308.1)

UPGRADE_TIERS = {
    "exc": 1,
    "eli": 2,
}  # CubeMain output flags "exc" / "eli": the base's ubercode / ultracode


def _output_parts(r: dict) -> list[str]:
    return [
        p.strip()
        for p in (r.get("output") or "").strip().strip('"').split(",")
        if p.strip()
    ]


def upgrade_recipe(t: Tables, it: dict) -> int | None:
    """The CubeMain row that upgrades this set, rare, unique or crafted item one tier, or None. The
    cube takes the first enabled row, in file order, that takes the item; an upgrade row's output is
    "useitem" with the flag "exc" or "eli" (D2MOO D2Game PlrTrade.cpp: the item keeps its stats and
    gets the base's ubercode / ultracode)."""
    if it.get("quality") not in (5, 6, 7, 8) or it.get("runeword"):
        return None
    for i, r in enumerate(_cube(t)):
        if r.get("enabled", "").strip() != "1":
            continue
        out = _output_parts(r)
        if (
            not out
            or out[0] != "useitem"
            or not any(p in UPGRADE_TIERS for p in out[1:])
        ):
            continue
        if _input_matches(t, r.get("input 1", ""), it):
            return i
    return None


def upgrade_steps(t: Tables, it: dict, target: str) -> list[dict]:
    """The cube recipes, in order, that take the item from its base to `target` (one per tier):
    [{"row", "from", "to", "label", "ingredients", "props"}]. Raises ForgeError when no recipe chain
    of the installed tables makes `target` from it."""
    code = str(it.get("code") or "").strip()
    d = t.item(code)
    tiers = list(d.tiers) if d else []
    name = tooltip.clean(t.item_name(target)) or target
    if target == code:
        raise ForgeError(f"the item already is a {name}")
    if (
        code not in tiers
        or target not in tiers
        or tiers.index(target) < tiers.index(code)
    ):
        raise ForgeError(
            f"{tooltip.clean(t.item_name(code)) or code} does not upgrade to {name} "
            f"(its tiers: {', '.join(tiers) or 'none'})"
        )
    out = []
    cur = dict(it)
    while cur["code"] != target:
        row = upgrade_recipe(t, cur)
        if row is None:
            qlabel = {5: "set", 6: "rare", 7: "unique", 8: "crafted"}.get(
                cur.get("quality"), "item"
            )
            raise ForgeError(
                f"no cube recipe of the installed build upgrades a "
                f"{tooltip.clean(t.item_name(cur['code'])) or cur['code']} "
                f"{qlabel} item"
            )
        r = _cube(t)[row]
        if r.get("op", "").strip():
            raise ForgeError(
                f"cube recipe {row} has a condition (op {r.get('op').strip()}) not checked here"
            )
        n = next(UPGRADE_TIERS[p] for p in _output_parts(r)[1:] if p in UPGRADE_TIERS)
        if n >= len(tiers) or tiers.index(cur["code"]) >= n:
            raise ForgeError(f"cube recipe {row} does not upgrade a {cur['code']}")
        new = tiers[n]
        step = len(out) + 1
        ingredients = []
        for k in range(2, 8):
            inp = r.get(f"input {k}", "").strip().strip('"')
            if inp:
                parts = [p.strip() for p in inp.split(",")]
                qty = next(
                    (_i(p.split("=")[1]) for p in parts[1:] if p.startswith("qty=")), 1
                )
                ingredients.append(
                    {
                        "code": parts[0],
                        "name": _ingredient_name(t, parts[0]),
                        "qty": qty,
                    }
                )
        out.append(
            {
                "row": row,
                "from": cur["code"],
                "to": new,
                "label": (r.get("description") or "").strip(),
                "ingredients": ingredients,
                "props": _cube_props(t, r, f"g{step}:", f"upgrade recipe {row}"),
            }
        )
        cur = dict(cur, code=new)
    return out


def _ingredient_name(t: Tables, code: str) -> str:
    """A cube input's name: the item's, or for an item type ("r18g", "gg4d") its first item's name."""
    if t.item(code) is not None:
        return tooltip.clean(t.item_name(code)) or code
    if code in t.type_row:
        key = ("_forge_type_first", code)  # kept per Tables (D357.1)
        if key not in t._extra:
            t._extra[key] = next((k for k in t.items if t.is_type(k, code)), None)
        hit = t._extra[key]
        if hit:
            return tooltip.clean(t.item_name(hit)) or code
    return code


def upgrade_targets(t: Tables, it: dict) -> list[dict]:
    """Every higher tier the cube's recipes reach from the item, with the steps to it (none: [])."""
    d = t.item(str(it.get("code") or "").strip())
    tiers = list(d.tiers) if d else []
    if it.get("code") not in tiers:
        return []
    out = []
    for target in tiers[tiers.index(it["code"]) + 1 :]:
        try:
            out.append({"base": target, "steps": upgrade_steps(t, it, target)})
        except ForgeError:
            break
    return out


def upgrade_view(t: Tables, it: dict) -> list[dict]:
    """upgrade_targets for forms and the chat: per target base its name, requirements and, per recipe,
    the ingredients and the lines the recipe's own mods add (e.g. a staff's +20% faster cast rate)."""
    out = []
    for e in upgrade_targets(t, it):
        d = t.item(e["base"])
        out.append(
            {
                "base": e["base"],
                "name": tooltip.clean(t.item_name(e["base"])) or e["base"],
                "levelreq": d.levelreq,
                "reqstr": d.reqstr,
                "reqdex": d.reqdex,
                "steps": [
                    {
                        "row": s["row"],
                        "from": s["from"],
                        "to": s["to"],
                        "label": s["label"],
                        "ingredients": s["ingredients"],
                        "lines": _outcome_view(t, dict(it, code=s["to"]), s["props"])[
                            "lines"
                        ]
                        if s["props"]
                        else [],
                    }
                    for s in e["steps"]
                ],
            }
        )
    return out


def upgraded_from(
    t: Tables, quality: int, unique_id: int, set_id: int, code: str
) -> str | None:
    """The row's own base when a unique or set item sits on another (higher) tier of it, else None."""
    rows, rid, col = (
        (t.uniques, unique_id, "code") if quality == 7 else (t.sets, set_id, "item")
    )
    if quality not in (5, 7) or not 0 <= rid < len(rows):
        return None
    own = rows[rid].get(col, "").strip()
    return own if own and own != code.strip() else None


def _probe_key(it: dict) -> tuple:
    """An item probe ({code, quality, ilvl, ...}) as a key to keep a result under."""
    return tuple(sorted(it.items()))


def _is_shard_row(r: dict) -> bool:
    return any(
        r.get(f"input {k}", "").strip().strip('"').split(",")[0] in ("wss", "cwss")
        for k in range(2, 8)
    )


def corruption_outcomes(t: Tables, it: dict) -> list[dict]:
    return copied(kept_corruption_outcomes(t, it))  # a copy goes out


def kept_corruption_outcomes(t: Tables, it: dict) -> list[dict]:
    """corruption_outcomes as kept per Tables (D357.1), not a copy: for a caller that only reads it (D976.7)."""
    key = ("_forge_corruption_outcomes", _probe_key(it))
    if key not in t._extra:
        t._extra[key] = _corruption_outcomes_raw(t, it)
    return t._extra[key]


def _corruption_outcomes_raw(t: Tables, it: dict) -> list[dict]:
    """The corruption outcomes the item can have, in the cube's order, with their chance."""
    if any(it.get(k) for k in ("corrupted",)):
        return []
    rmin, rmax = None, None
    for r in _cube(t):
        if (
            r.get("enabled", "").strip() != "1"
            or r.get("op", "").strip() != "18"
            or not _is_shard_row(r)
        ):
            continue
        if r.get("param", "").strip() != str(_corruptor_id(t)) or not _input_matches(
            t, r.get("input 1", ""), it
        ):
            continue
        for n in range(1, 6):
            if r.get(f"mod {n}", "").strip() == "corruptnum":
                rmin, rmax = _i(r.get(f"mod {n} min")), _i(r.get(f"mod {n} max"))
        break
    if rmin is None:
        return []
    out, covered = [], rmin - 1
    for i, r in enumerate(_cube(t)):
        if not _is_corruption_row(t, r):
            continue
        if not _input_matches(t, r.get("input 1", ""), it):
            continue
        top = min(_i(r.get("value")), rmax)
        if top <= covered:
            continue
        share = top - covered
        chance = share / (rmax - rmin + 1)
        covered = top
        # weight / of: the chance as the roll's own whole numbers, for the odds calculator (pd2save/odds.py, D937.1)
        entry = {
            "id": i,
            "chance": round(chance * 100, 2),
            "weight": share,
            "of": rmax - rmin + 1,
            "output": r.get("output", "").strip().strip('"'),
        }
        if entry["output"] != "useitem":
            entry["forgeable"] = False
            entry["result"] = f"the item becomes {entry['output']}"
            if _is_start_row(r):
                rare = _bricked_rare(it, r)
                entry["rare_outcomes"] = _rare_outcomes(t, rare)
                n = len(entry["rare_outcomes"])
                entry["result"] = "the item turns into a random rare" + (
                    f" with one of {n} corruption outcomes (PD2's roll)" if n else ""
                )
            elif entry["output"].endswith(",rar"):
                entry["result"] = "the item turns into a random rare"
        else:
            entry.update(_outcome_mods(t, it, r))
        out.append(entry)
        if covered >= rmax:
            break
    return out


def _is_corruption_row(t: Tables, r: dict) -> bool:
    """A Worldstone Shard outcome row: enabled, op 16 on the cube's `corruptor` roll."""
    return (
        r.get("enabled", "").strip() == "1"
        and r.get("op", "").strip() == "16"
        and _is_shard_row(r)
        and r.get("param", "").strip() == str(_corruptor_id(t))
    )


def _outcome_mods(t: Tables, it: dict, r: dict) -> dict:
    """An outcome row's mods on the item (without corrupt/corruptnum), its tooltip lines and rolls."""
    try:
        props = [
            p
            for p in _cube_props(t, r, "x", "corruption")
            if p.code not in ("corrupt", "corruptnum")
        ]
        return dict(
            {"forgeable": True, "mods": [p.code for p in props]},
            **_outcome_view(t, it, props),
        )
    except ForgeError as e:
        return {"forgeable": False, "result": str(e)}


# PD2's corruption roll 10364A40 in mode 0 (brain `corruption-outcome-roll-ops-16-18`, D525.5, D573.2,
# D572.1): the transmute runs it on the new rare a "destroyed (rare)" outcome makes (1036727E). It walks the
# enabled op 16/18 rows on stat 361 (corruptor) with a value above 0, a Worldstone Shard input 2 when that
# names an item, and an input 1 that takes the item. A start row (10364BB5: output usetype, quality rare, its
# third mod slot empty) draws the roll value + rand() % (1000 - value); every later start row that takes the
# item draws it again; the first later row whose value is above the roll (10364C18) is the outcome, and its
# output mods go on the item (10364C96). pd2save's input matcher stands in for the game's 10364840 (D573.2).


def _is_pd2_roll_row(t: Tables, r: dict) -> bool:
    if r.get("enabled", "").strip() != "1" or r.get("op", "").strip() not in (
        "16",
        "18",
    ):
        return False
    if r.get("param", "").strip() != str(_corruptor_id(t)) or _i(r.get("value")) <= 0:
        return False
    in2 = r.get("input 2", "").strip().strip('"').split(",")[0].strip()
    return in2 in ("", "wss", "cwss")


def _is_start_row(r: dict) -> bool:
    out = [p.strip() for p in r.get("output", "").strip().strip('"').split(",")]
    return out[0] == "usetype" and "rar" in out[1:] and not r.get("mod 3", "").strip()


def _bricked_rare(it: dict, r: dict) -> dict:
    """The item a start row's output makes: a fresh rare of the same base (usetype,rar), not corrupted, no
    sockets, ethereal as the input; its item level is the stock cube output's (cube-output-item-level,
    D735.1) with a level-99 character and the input's item level."""
    ilvl = cube_output_ilvl(r, it.get("ilvl", MAX_LEVEL))
    return {
        "code": it["code"],
        "quality": QUALITY_IDS["rare"],
        "ilvl": ilvl,
        "sockets": 0,
        "ethereal": bool(it.get("ethereal")),
        "runeword": False,
        "unique_id": None,
        "set_id": None,
    }


def _rare_outcomes(t: Tables, rare: dict) -> list[dict]:
    """The corruption outcome 10364A40 (mode 0) gives the bricked item's new rare, with its chance."""
    rolls: dict[
        int, Fraction
    ] = {}  # roll value -> chance it is still waiting for an outcome
    out = []
    for i, r in enumerate(_cube(t)):
        if not _is_pd2_roll_row(t, r) or not _input_matches(
            t, r.get("input 1", ""), rare
        ):
            continue
        v = _i(r.get("value"))
        if _is_start_row(r):
            if v < 1000:
                left = sum(rolls.values(), Fraction(0)) if rolls else Fraction(1)
                rolls = {x: left / (1000 - v) for x in range(v, 1000)}
            continue
        hit = sum((p for x, p in rolls.items() if v > x), Fraction(0))
        if not hit:
            continue
        rolls = {x: p for x, p in rolls.items() if v <= x}
        entry = {
            "id": i,
            "chance": round(float(hit) * 100, 2),
            "weight": hit.numerator,
            "of": hit.denominator,
            "output": r.get("output", "").strip().strip('"'),
        }
        entry.update(
            _outcome_mods(t, rare, r)
            if entry["output"] == "useitem"
            else {"forgeable": False, "result": f"the item becomes {entry['output']}"}
        )
        out.append(entry)
        if not rolls:
            break
    return out


def outcome_block(
    t: Tables, stats: dict, ends: tuple, cols: int, shown: dict | None = None
) -> str | None:
    """Why the item's save cannot hold what an outcome adds, in plain words, or None when it can. `stats`: the
    item's main stat list {(id, param): value}, the one list a corruption's stats are saved in. `ends`: what
    the outcome adds with every roll at its low and at its high end. A stat blocks only when both ends pass the
    same edge of its save field: then no roll fits. `shown`: the outcome's stats as its `lines` show them."""
    low, high = ends
    shown = high if shown is None else shown
    for k in sorted(low.keys() & high.keys()):
        held = stats.get(k, 0)
        a, b = held + low[k], held + high[k]
        if not a or not b:
            continue  # a stat that comes to 0 is not saved
        bits, add, _ = _widths(t, k[0], cols)
        if not (max(a, b) + add < 0 or min(a, b) + add >= 1 << bits):
            continue
        info = tooltip.stat_line_info(
            t,
            [
                {
                    "id": sid,
                    "stat": t.stat(sid).name,
                    "value": v,
                    "param": param if t.stat(sid).param_bits else None,
                }
                for (sid, param), v in shown.items()
            ],
        )
        line = "; ".join(x[0] for x in info if k[0] in x[1]) or "; ".join(
            x[0] for x in info
        )
        if bits == 1 and held and line:
            return (
                f"the item already has {line}, and an item's save holds that only once"
            )
        return (
            f"{line or 'what it adds'} on top of what the item has is more than an item's "
            "save can hold"
        )
    return None


def _outcome_props(t: Tables, row: int, key: str = "x") -> list[Prop]:
    """The properties outcome row `row` adds, without its markers (a desecration's row gives the same ones)."""
    return [
        p
        for p in _cube_props(t, _cube(t)[row], key, "corruption")
        if p.code not in ("corrupt", "corruptnum")
    ]


def _outcome_adds(t: Tables, row: int, code: str, ilvl: int, throw: bool) -> tuple:
    """(low, high, shown): the stats outcome row `row` adds to a `code` item (without corrupt/corruptnum),
    every roll at its low end, its high end and the value its lines show. Kept per Tables: read only."""
    key = ("_forge_outcome_adds", row, code, ilvl, throw)
    if key not in t._extra:
        props = _outcome_props(t, row)
        bdef, weapon = t.item(code), t.is_type(code, "weap")

        def at(end: str) -> dict:
            out: dict = {}
            for p in props:
                p.stats(t, bdef, weapon, getattr(p, end), ilvl, out, {}, throw)
            return out

        t._extra[key] = (at("lo"), at("hi"), at("perfect"))
    return t._extra[key]


def mark_blocked(
    t: Tables,
    outcome: dict,
    stats: dict,
    code: str,
    ilvl: int,
    cols: int,
    throw: bool = True,
) -> dict:
    """The corruption or desecration outcome as it is, or a copy marked `blocked` (and not `forgeable`) with the reason when
    its stats do not fit beside the item's `stats`. `cols`: the item's save-width column set. Never
    changes `outcome`: it may be the kept, shared entry."""
    if not outcome.get("forgeable"):
        return outcome
    low, high, shown = _outcome_adds(t, outcome["id"], code, ilvl, throw)
    why = outcome_block(t, stats, (low, high), cols, shown)
    if why is None:
        return outcome
    return dict(outcome, forgeable=False, blocked=True, result=why)


def _adds_fit(t: Tables, stats: dict, adds: dict, cols: int) -> bool:
    """Whether every stat of `adds` fits its save field on top of `stats` (a sum of 0 is not saved)."""
    for k, v in adds.items():
        total = stats.get(k, 0) + v
        if total:
            bits, add, _ = _widths(t, k[0], cols)
            if not 0 <= total + add < 1 << bits:
                return False
    return True


def _roll_adds(
    t: Tables, p: Prop, value: int, code: str, ilvl: int, throw: bool
) -> dict:
    """The stats property `p` alone adds to a `code` item at roll `value`."""
    out: dict = {}
    p.stats(t, t.item(code), t.is_type(code, "weap"), value, ilvl, out, {}, throw)
    return out


def _adds_line(t: Tables, adds: dict) -> str:
    return "; ".join(
        tooltip.stat_lines(
            t,
            [
                {
                    "id": sid,
                    "stat": t.stat(sid).name,
                    "value": v,
                    "param": param if t.stat(sid).param_bits else None,
                }
                for (sid, param), v in adds.items()
            ],
        )
    )


def limit_rolls(
    t: Tables,
    outcome: dict,
    stats: dict,
    code: str,
    ilvl: int,
    cols: int,
    throw: bool = True,
) -> dict:
    """The outcome as it is when every roll fits the item's save on top of its `stats`, or a copy whose rolls
    run only over the values that fit: `perfect_value` is the fitting value nearest the table's best, and the
    lines are shown at it. A stat's sum follows the roll, so the values that fit are one run. Never changes
    `outcome`: it may be the kept, shared entry."""
    if not outcome.get("forgeable") or not outcome.get("rolls"):
        return outcome
    low, high, _ = _outcome_adds(t, outcome["id"], code, ilvl, throw)
    if _adds_fit(t, stats, low, cols) and _adds_fit(t, stats, high, cols):
        return outcome
    props = _outcome_props(t, outcome["id"], outcome["rolls"][0]["key"][0])
    runs: dict = {}
    best: dict = {}
    for p in props:
        if not p.rolls():
            continue
        fit = [
            v
            for v in range(p.lo, p.hi + 1)
            if _adds_fit(t, stats, _roll_adds(t, p, v, code, ilvl, throw), cols)
        ]
        if not fit:  # its stats pass the save field at different ends: no one roll fits
            line = _adds_line(t, _roll_adds(t, p, p.perfect, code, ilvl, throw))
            why = (
                f"{line or 'what it adds'} on top of what the item has is more than an "
                "item's save can hold"
            )
            return dict(outcome, forgeable=False, blocked=True, result=why)
        if len(fit) <= p.hi - p.lo:
            runs[p.key] = {"min": fit[0], "max": fit[-1]}
            best[p.key] = min(fit, key=lambda v: abs(v - p.perfect))
    if not runs:
        return outcome
    view = _outcome_view(t, {"code": code, "ilvl": ilvl}, props, best)
    rolls = [dict(r, **runs.get(r["key"], {})) for r in view["rolls"]]
    return dict(outcome, lines=view["lines"], rolls=rolls)


def fit_outcome(
    t: Tables,
    outcome: dict,
    stats: dict,
    code: str,
    ilvl: int,
    cols: int,
    throw: bool = True,
) -> dict:
    """The outcome as the item's save can take it: blocked (`mark_blocked`), with its rolls cut to what fits
    (`limit_rolls`), or the same object when nothing is in the way."""
    args = (stats, code, ilvl, cols, throw)
    return limit_rolls(t, mark_blocked(t, outcome, *args), *args)


def fit_rolls(
    t: Tables,
    outcome: dict,
    props: list[Prop],
    asked: dict,
    what: str,
    code: str,
    ilvl: int,
    throw: bool = True,
) -> tuple[dict, list[str]]:
    """({roll key: value}, notes) for the rolls of a picked outcome (from `fit_outcome`) that `asked` leaves
    out and whose best value the save cannot hold: they take the best one that fits. An asked value that does
    not fit is refused, never cut. `what`: "corruption" or "desecration"."""
    shown = {r["key"]: r for r in outcome.get("rolls") or []}
    auto: dict = {}
    notes: list[str] = []
    for p in props:
        r = shown.get(p.key)
        if r is None or (r["min"], r["max"]) == (p.lo, p.hi):
            continue
        if p.key not in asked:
            if r["perfect_value"] != p.perfect:
                auto[p.key] = r["perfect_value"]
                notes.append(
                    f"{r['line']} is the most this item's save holds on top of what it already has"
                )
        elif not r["min"] <= asked[p.key] <= r["max"]:
            line = _adds_line(t, _roll_adds(t, p, asked[p.key], code, ilvl, throw))
            run = (
                f"only {r['min']} fits"
                if r["min"] == r["max"]
                else f"{r['min']} to {r['max']} fits"
            )
            raise ForgeError(
                f"that {what} roll cannot be added: {line or 'what it adds'} on top of what the "
                f"item has is more than an item's save can hold ({run})"
            )
    return auto, notes


def _sockets_made(t: Tables, n: int, code: str, ilvl: int) -> int:
    """The sockets a "sock" property of value `n` makes on the base: at least 1, at most what it can have."""
    return min(max(n, 1), max_sockets(t, code, ilvl))


def _socket_lines(t: Tables, state: dict, code: str, ilvl: int) -> list[str]:
    """The line of the sockets that `_apply` left in `state`; they are no stat, so stat_lines has none."""
    if "sockets" not in state:
        return []
    return [f"Sockets ({_sockets_made(t, state['sockets'], code, ilvl)})"]


def affix_sockets(t: Tables, suffix: bool, idx: int, code: str, ilvl: int) -> list[int]:
    """Every socket count the affix's own roll can make on the base at this item level, [] when it gives none."""
    out = set()
    for p in _affix_props(t, t.magic_affix(suffix, idx), "m", ""):
        if p.code == "sock":
            for v in range(p.lo, p.hi + 1):
                state: dict = {}
                p.stats(t, t.item(code), t.is_type(code, "weap"), v, ilvl, {}, state)
                out.add(_sockets_made(t, state["sockets"], code, ilvl))
    return sorted(out)


def _outcome_view(t: Tables, it: dict, shown: list, vals: dict | None = None) -> dict:
    """Tooltip lines and rolls of a corruption or desecration outcome's properties on the item. Each roll's
    `perfect_value` is the value its lines show: `Prop.perfect` (the better end, -30 of requirements
    -30..-20, -20 of a Vitality -30..-20 drawback), which `_apply` gives every roll left out of `vals`."""
    tmp, st = Plan(), {}
    got = _apply(
        t,
        shown,
        vals or {},
        t.item(it["code"]),
        t.is_type(it["code"], "weap"),
        it.get("ilvl", MAX_LEVEL),
        st,
        tmp,
    )
    lines = tooltip.stat_lines(
        t,
        [
            {
                "id": k[0],
                "stat": t.stat(k[0]).name,
                "value": v,
                "param": k[1] if t.stat(k[0]).param_bits else None,
            }
            for k, v in got.items()
        ],
    )
    lines = _socket_lines(t, st, it["code"], it.get("ilvl", MAX_LEVEL)) + lines
    return {
        "lines": lines,
        "rolls": [
            {
                "key": x["key"],
                "min": x["min"],
                "max": x["max"],
                "perfect_value": x["value"],
                "line": x["line"],
            }
            for x in tmp.rolls
        ],
    }


# ---------------------------------------------------------------------------------- desecration
#
# Desecration (D288.1): PD2's second amulet "slam", done at the Temple of the Triune after the Lucion
# fight, not in the cube (CubeMain has no row that sets `desecrated`; ProjectDiablo.dll's own code does it).
# What it writes was read off real items (389 desecrated amulets on 800 pd2.tools ladder characters and
# the armory fixtures, 2026-11-21): `desecrated` = the `corrupt` value of one of the amulet corruption
# outcomes of CubeMain's highest tier ("Tier 3" in the AMULETS block: +1 skills, +10% FCR, +10% FRW, +10%
# curse resistance, +30-40% ED, CBF, +2% all max resists, +7-10 all res; the PD2 wiki's "high-rarity amulet
# corruption mods", Desecration page oldid 22877), its property with the outcome's own range, and
# `desecrator` = the done marker the corruption rows give `corruptnum` (1001 on 388 of them, 1 on one older item;
# unlike `corruptor`, the game keeps it). Every one of them was also corrupted; the desecration may be the
# same mod as the corruption (72 of 389: the two add up in one stat, e.g. +2 to All Skills). Unique, rare,
# magic and crafted amulets carry it. Which of the eight comes is ProjectDiablo.dll's roll 10364A40 in mode 1,
# read from its code (D573.2, D601.1; `desecration_chances`, D628.1): 18 or 19 of its 149 rolls each. How often a desecration succeeds is published by Lucion's
# tier (DESECRATION_SUCCESS, D317.1, confirmed from the code by D601.3). On a failure the amulet is lost and the
# player gets a new item level 99 rare amulet in its place, already corrupted and desecrated (1036EC30, D601.3,
# D646.1; brain entry orifice-and-object-621). That outcome is never forged.

DESECRATION_TYPE = (
    "amul"  # the only item type desecrated (wiki "Desecration"; 389 of 389 real items)
)


def desecration_rows(t: Tables) -> list[int]:
    key = ("_forge_desecration_rows", None)  # kept per Tables (D357.1); a copy goes out
    if key not in t._extra:
        t._extra[key] = _desecration_rows_raw(t)
    return list(t._extra[key])


def _desecration_rows_raw(t: Tables) -> list[int]:
    """CubeMain rows of the corruption outcomes desecration draws from: the amulet outcomes of the last
    "Tier N" group of CubeMain's amulet corruptions (disabled label rows "Tier 1", "Tier 2", ...)."""
    groups: list[list[int]] = []
    cur: list[int] | None = None
    for i, r in enumerate(_cube(t)):
        d = r.get("description", "").strip()
        if r.get("enabled", "").strip() != "1" and re.fullmatch(r"Tier \d+", d):
            cur = []
            groups.append(cur)
            continue
        if cur is None or not _is_corruption_row(t, r):
            continue
        head = r.get("input 1", "").strip().strip('"').split(",")[0].strip()
        if (
            head == DESECRATION_TYPE
            and r.get("output", "").strip().strip('"') == "useitem"
            and any(r.get(f"mod {n}", "").strip() == "corrupt" for n in range(1, 6))
        ):
            cur.append(i)
    groups = [g for g in groups if g]
    return groups[-1] if groups else []


def _corrupt_value(r: dict) -> int | None:
    for n in range(1, 6):
        if r.get(f"mod {n}", "").strip() == "corrupt":
            return _i(r.get(f"mod {n} min"))
    return None


def desecration_props(t: Tables, row: int, key: str = "d") -> list[Prop]:
    """The properties a desecration with pool row `row` adds: the outcome's own properties, `desecrate`
    with the outcome's `corrupt` value and `desecratenum` with its `corruptnum` value (the done marker)."""
    if row not in desecration_rows(t):
        raise ForgeError(
            "that is not a desecration outcome (see the desecrations list)"
        )
    r = _cube(t)[row]
    out = []
    for p in _cube_props(t, r, key, "desecration"):
        if p.code == "corrupt":
            p = Prop(t, "desecrate", "", p.min, p.max, p.key, "desecration")
        elif p.code == "corruptnum":
            p = Prop(t, "desecratenum", "", p.min, p.max, p.key, "desecration")
        out.append(p)
    return out


def desecration_why(t: Tables, it: dict) -> str | None:
    """Why the item cannot be desecrated, or None. it: {code, corrupted, desecrated, mirrored, ...}.
    The Lucion Vault altar (object 621, brain `orifice-and-object-621`, D656.1) takes only an amulet that is
    corrupted (stat 360), not desecrated (206) and not mirrored (486)."""
    if not t.is_type(it["code"], DESECRATION_TYPE):
        return "only amulets are desecrated"
    if it.get("desecrated"):
        return "it is already desecrated"
    if not it.get("corrupted"):
        return "only a corrupted amulet is desecrated (corrupt it first)"
    if it.get("mirrored"):
        return "a mirrored amulet is not desecrated (the Lucion Vault altar refuses it)"
    if not desecration_rows(t):
        return "the installed CubeMain.txt has no amulet corruption tiers to draw desecrations from"
    return None


def desecration_outcomes(t: Tables, it: dict) -> list[dict]:
    key = (
        "_forge_desecration_outcomes",
        _probe_key(it),
    )  # kept per Tables (D357.1); a copy goes out
    if key not in t._extra:
        t._extra[key] = _desecration_outcomes_raw(t, it)
    return copy.deepcopy(t._extra[key])


# PD2's corruption roll 10364A40 in mode 1, the desecration (brain `corruption-outcome-roll-ops-16-18`, D573.2,
# D601.1): the same walk as mode 0 (above), but a start row draws 851 + rand() % 149, rolls 851-999, whatever
# its own value. The outcome is the first later row whose value is above the roll (10364C18). Its test meant to
# pass over the item's own corruption outcome never fires (10364C45, D573.3), so the item's corruption does
# not change the chances.
DESECRATION_ROLL_FIRST, DESECRATION_ROLL_COUNT = (
    851,
    149,
)  # 10364A40 mode 1: 851 + rand() % 149


def desecration_chances(t: Tables, it: dict) -> dict[int, Fraction]:
    """CubeMain row -> chance (exact, of 1) that mode 1 of 10364A40 gives that outcome to the amulet `it`."""
    rolls: dict[
        int, Fraction
    ] = {}  # roll value -> chance it is still waiting for an outcome
    out: dict[int, Fraction] = {}
    started = False
    for i, r in enumerate(_cube(t)):
        if not _is_pd2_roll_row(t, r) or not _input_matches(
            t, r.get("input 1", ""), it
        ):
            continue
        v = _i(r.get("value"))
        if _is_start_row(r):
            left = sum(rolls.values()) if started else Fraction(1)
            rolls = {
                x: left / DESECRATION_ROLL_COUNT
                for x in range(
                    DESECRATION_ROLL_FIRST,
                    DESECRATION_ROLL_FIRST + DESECRATION_ROLL_COUNT,
                )
            }
            started = True
            continue
        hit = sum((p for x, p in rolls.items() if v > x), Fraction(0))
        if hit:
            rolls = {x: p for x, p in rolls.items() if v <= x}
            out[i] = out.get(i, Fraction(0)) + hit
    return out


def _desecration_outcomes_raw(t: Tables, it: dict) -> list[dict]:
    """The eight (or however many the tables give) desecration outcomes of an amulet, each with its
    lines and rolls. `chance` is the percent PD2's roll gives it (`desecration_chances`, D628.1), None for a
    pool row the roll never reaches; the success chance of a desecration as a whole is
    `desecration_success()` (D317.1)."""
    if not t.is_type(it["code"], DESECRATION_TYPE) or not desecration_rows(t):
        return []
    chances = desecration_chances(t, it)
    out = []
    for i in desecration_rows(t):
        r = _cube(t)[i]
        hit = chances.get(i)
        entry = {
            "id": i,
            "mod": _corrupt_value(r),
            "chance": None if hit is None else round(float(hit) * 100, 2),
            "forgeable": True,
        }
        try:
            props = desecration_props(t, i)
            shown = [p for p in props if p.code not in ("desecrate", "desecratenum")]
            entry["mods"] = [p.code for p in shown]
            entry.update(_outcome_view(t, it, shown))
        except ForgeError as e:
            entry["forgeable"] = False
            entry["result"] = str(e)
        out.append(entry)
    return out


# How often a desecration succeeds, in percent, by the Lucion tier fought (D317.1). Not in the tables or in
# readable game code, so this is the one game fact carried as a constant: PD2 patch notes, Season 13 ("Lucion
# desecrate chances increased from 40/50/60% (t0/t1/t2) to 50/60/60%"); the Season 14 notes do not change it,
# and the wiki's Desecration page (oldid 22877) gives the same. A new season's patch notes must be checked
# against it (a test pins it).
DESECRATION_SUCCESS = {0: 50, 1: 60, 2: 60}
DESECRATION_SUCCESS_SOURCE = (
    "PD2 patch notes, Season 13, unchanged in Season 14; wiki: Desecration"
)


def _tiers_text(by_tier: dict) -> str:
    """{0: 50, 1: 60, 2: 60} -> "50% at Lucion tier 0, 60% at tiers 1 and 2"."""
    groups: list[tuple[list, int]] = []
    for tier, pct in sorted(by_tier.items()):
        if groups and groups[-1][1] == pct:
            groups[-1][0].append(tier)
        else:
            groups.append(([tier], pct))
    parts = []
    for ts, pct in groups:
        names = (
            str(ts[0])
            if len(ts) == 1
            else ", ".join(map(str, ts[:-1])) + f" and {ts[-1]}"
        )
        parts.append(
            f"{pct}% at {'Lucion ' if not parts else ''}tier{'s' if len(ts) > 1 else ''} {names}"
        )
    return ", ".join(parts)


def desecration_success() -> dict:
    """How often a desecration succeeds, per Lucion tier, with its source (D317.1). Only the success
    chance; each outcome's own is its `chance` in `desecration_outcomes` (D628.1)."""
    return {
        "by_tier": [
            {"tier": k, "percent": v} for k, v in sorted(DESECRATION_SUCCESS.items())
        ],
        "text": "Succeeds " + _tiers_text(DESECRATION_SUCCESS),
        "source": DESECRATION_SUCCESS_SOURCE,
        "note": DESECRATION_OUTCOME_NOTE,
    }


DESECRATION_OUTCOME_NOTE = (
    "Which of the outcomes it gives is rolled by ProjectDiablo.dll, not by the game files: "
    "they are about equally likely (read from its code, not checked in the game). "
    "A failed desecration takes the amulet and gives a new item level 99 rare amulet in its place, "
    "already corrupted and desecrated (not forged)."
)
DESECRATION_ODDS = (
    f"A desecration succeeds {_tiers_text(DESECRATION_SUCCESS)} ({DESECRATION_SUCCESS_SOURCE}). "
    + DESECRATION_OUTCOME_NOTE
)


def _socket_refusal(t: Tables, it0: dict, legal: list, asked: int, depth: int) -> str:
    """Why `asked` sockets are refused, and what would get there: a socket corruption of this item
    that gives exactly that many (its CubeMain row id), or the base's maximum when even a
    corruption stops below it (an upgraded base may allow more)."""
    msg = f"this item can have {', '.join(map(str, legal))} sockets (asked: {asked})"
    if depth:
        return msg
    hits, top = [], 0
    for o in corruption_outcomes(t, dict(it0, sockets=0)):
        for line in o.get("lines") or []:
            m = re.fullmatch(r"Sockets \((\d+)\)", line)
            if m and o.get("forgeable"):
                top = max(top, int(m.group(1)))
                if int(m.group(1)) == asked:
                    hits.append(f"{o['id']} ({o['chance']:g}%)")
    if hits:
        return (
            msg + f"; a socket corruption gives {asked}: corruption {', '.join(hits)}"
        )
    if top:
        return msg + (
            f"; a corruption gives at most {top} on this base (the base's maximum); "
            "an upgraded base with more sockets may allow more"
        )
    return msg


def _corruptor_id(t: Tables) -> int:
    sd = t.stat("corruptor")
    return sd.id if sd else -1


def socket_counts(t: Tables, it: dict) -> list[int]:
    """Socket counts an item can have before corruption: normal / superior drops up to the max; other
    qualities from their CubeMain socket recipes (rows with a `sock` mod, no shard)."""
    mx = max_sockets(t, it["code"], it["ilvl"])
    if mx <= 0:
        return [0]
    if it["quality"] in (2, 3):
        return list(range(0, mx + 1))
    got = {0}
    probe = dict(it, sockets=0)
    for r in _cube(t):
        if r.get("enabled", "").strip() != "1" or _is_shard_row(r):
            continue
        sock = next(
            (n for n in range(1, 6) if r.get(f"mod {n}", "").strip() == "sock"), None
        )
        if sock is None or r.get("output", "").strip().strip('"') != "useitem":
            continue
        if not _input_matches(t, r.get("input 1", ""), probe):
            continue
        lo, hi = sorted((_i(r.get(f"mod {sock} min")), _i(r.get(f"mod {sock} max"))))
        for n in range(max(lo, 1), hi + 1):
            got.add(min(n, mx))
    return sorted(got)


def craft_recipes(
    t: Tables, code: str | None = None, ethereal: bool | None = None
) -> list[dict]:
    key = (
        "_forge_craft_recipes",
        (code, ethereal),
    )  # kept per Tables (D357.1); a copy goes out
    if key not in t._extra:
        t._extra[key] = _craft_recipes_raw(t, code, ethereal)
    return [dict(r) for r in t._extra[key]]


def craft_key(r: dict) -> tuple:
    """What makes two crafting rows one recipe for craft_recipes: the first input's type, ethereal or not, the
    mods, and whether version is 200 (circlet-blocking; rows alike in these are listed once, under the first)."""
    parts = r.get("input 1", "").strip().strip('"').split(",")
    mods = tuple(
        sorted(
            (
                r.get(f"mod {n}", ""),
                r.get(f"mod {n} param", ""),
                r.get(f"mod {n} min", ""),
                r.get(f"mod {n} max", ""),
            )
            for n in range(1, 6)
        )
    )
    return (parts[0], "eth" in parts, mods, r.get("version", "").strip() == "200")


def _craft_recipes_raw(
    t: Tables, code: str | None = None, ethereal: bool | None = None
) -> list[dict]:
    """Enabled crafting recipes (CubeMain rows whose output is crafted), optionally only those that
    take this base; identical results are listed once (the first row)."""
    out, seen = [], set()
    for i, r in enumerate(_cube(t)):
        if r.get("enabled", "").strip() != "1" or not r.get("output", "").strip().strip(
            '"'
        ).endswith(",crf"):
            continue
        inp = r.get("input 1", "").strip().strip('"')
        parts = inp.split(",")
        if code is not None:
            if r.get("version", "").strip() == "200" and code in CIRCLETS:
                continue
            probe = {
                "code": code,
                "quality": 4,
                "sockets": 0,
                "ethereal": bool(ethereal),
                "runeword": False,
            }
            head_ok = _input_matches(
                t,
                ",".join([parts[0]] + [p for p in parts[1:] if p in ("eth", "noe")]),
                probe,
            )
            if not head_ok:
                continue
        sig = craft_key(r)
        eth = sig[1]
        if sig in seen:
            continue
        seen.add(sig)
        out.append(
            {
                "id": i,
                "label": r.get("description", "").strip(),
                "takes": parts[0],
                "ethereal": eth,
                "max_ilvl": craft_max_ilvl(r),
            }
        )
    return out


def craft_max_ilvl(r: dict) -> int:
    """Item level of a cube output (cube-output-item-level, D691.4): the CubeMain lvl column when it is not 0,
    else plvl% of the character level + ilvl% of the input's item level (each truncated), held to 1-99;
    highest with a level-99 character and a level-99 input. lvl does not add to the other two (D2Game
    6FC92289)."""
    return cube_output_ilvl(r)


def cube_output_ilvl(
    r: dict, input_ilvl: int = MAX_LEVEL, char_level: int = MAX_LEVEL
) -> int:
    """D2Game 6FC92289-6FC923F3 (cube-output-item-level): lvl when it is not 0; else plvl% of the character's
    level + ilvl% of the cube item's level, each truncated (C division of non-negative values); held to 1-99."""
    lvl = _i(r.get("lvl"))
    if lvl:
        return max(1, min(MAX_LEVEL, lvl))
    return max(
        1,
        min(
            MAX_LEVEL,
            _i(r.get("plvl")) * char_level // 100
            + _i(r.get("ilvl")) * input_ilvl // 100,
        ),
    )


# ---------------------------------------------------------------------------------- planning


def _name_of(t: Tables, key: str) -> str:
    return tooltip.clean(t.strings.get(key, key))


def runeword_label(t: Tables, r: dict) -> str:
    n = r.get("Name", "").strip()
    return tooltip.clean(t.strings.get(n) or r.get("Rune Name", "").strip() or n)


def _usable_runeword(t: Tables, r: dict) -> str | None:
    if r.get("complete", "").strip() != "1":
        return "not enabled in this build"
    if t.runeword_save_id(r) is None:
        return "its Name key is in none of the installed string tables, so its save id is not known"
    return None


def runes_of(r: dict) -> list[str]:
    return [
        r.get(f"Rune{i}", "").strip()
        for i in range(1, 7)
        if r.get(f"Rune{i}", "").strip()
    ]


def runeword_bases_ok(t: Tables, r: dict, code: str) -> bool:
    return _types_ok(t, code, r, "itype", "etype", 6, 3)


def runeword_row_of_runes(t: Tables, runes: list[str], code: str) -> dict | None:
    """The Runes.txt row the game reads for an item with socketed `runes` (codes, in socket order) in
    base `code`: the first complete row with the same runes whose types take the item (D2MOO D2Common
    Items.cpp ITEMS_GetRunesTxtRecordFromItem). The game names the item and reads its rolls by this
    row, not by the saved id. None when no complete row has these runes for this base. Kept per
    Tables."""
    memo = t._extra.setdefault("_runeword_row_of_runes", {})
    key = (tuple(runes), code.strip())
    if key not in memo:
        memo[key] = None
        for r in t.runes:  # the game compares the row's runes with the socketed items, as many as the sockets
            rr = runes_of(r)  # (D2Common 6FD76CA9, D691.6)
            if (
                r.get("complete", "").strip() == "1"
                and rr
                and rr == list(runes)
                and runeword_bases_ok(t, r, code)
            ):
                memo[key] = r
                break
    return memo[key]


def game_runeword_id(t: Tables, row: dict, code: str) -> int | None:
    """The runeword id the game saves for `row`'s runes in base `code`: the game does not keep the row,
    it looks for the first complete Runes.txt row with the same runes whose types take the item and
    saves that row's string id (D2MOO D2Common Items.cpp ITEMS_GetRunesTxtRecordFromItem, written by
    the item serializer as wStringId in 16 bits). So Phoenix made from the "Phoenix Staff" row in a
    staff saves as the earlier Runeword103 row when that one takes staves too."""
    found = runeword_row_of_runes(t, runes_of(row), code)
    return t.runeword_save_id(found if found is not None else row)


class Plan:
    def __init__(self):
        self.rolls: list[dict] = []
        self.notes: list[str] = []


def _ilvl(spec: dict, default: int, lo: int, hi: int) -> int:
    v = spec.get("ilvl")
    v = default if v is None else _int_arg(v, "item level")
    if not lo <= v <= hi:
        raise ForgeError(f"item level must be {lo}-{hi} for this item")
    return v


def _rolls_from(props: list[Prop], given: dict, used: set) -> dict:
    vals = {}
    for p in props:
        if p.key in given:
            used.add(p.key)
            if not p.rolls():
                raise ForgeError(
                    f"{p.source} {p.code} has a fixed value; it cannot be rolled"
                )
            v = _int_arg(given[p.key], f"roll {p.key}")
            if not p.lo <= v <= p.hi:
                raise ForgeError(
                    f"{p.source} {p.code}: {v} is outside its range {p.lo}-{p.hi}"
                )
            vals[p.key] = v
    return vals


def roll_label(
    t: Tables, p: Prop, stats: dict, value: int | None, level: int | None
) -> str:
    """The line that names the roll of `p` (tooltip.roll_line): `stats` = {(id, param): v} it gives at `value`.
    A socket roll (func 14) sets the item's sockets, not a stat, so it is named by the socket stat."""
    if not stats and value is not None and any(f == 14 for f, _, _ in p.funcs):
        stats = {(t.stat("item_numsockets").id, None): value}
    shown = [
        {
            "id": k[0],
            "stat": t.stat(k[0]).name,
            "value": v,
            "param": k[1] if t.stat(k[0]).param_bits else None,
        }
        for k, v in stats.items()
    ]
    return tooltip.roll_line(t, shown, level, p.code)


def _apply(
    t: Tables,
    props: list[Prop],
    vals: dict,
    bdef,
    is_weapon: bool,
    ilvl: int,
    state: dict,
    plan: Plan,
    level: int | None = None,
) -> dict:
    out: dict = {}
    for p in props:
        one: dict = {}
        p.stats(t, bdef, is_weapon, vals.get(p.key), ilvl, one, state)
        for k, v in one.items():
            out[k] = out.get(k, 0) + v
        if p.rolls():
            value = vals.get(p.key, p.perfect)
            plan.rolls.append(
                {
                    "key": p.key,
                    "source": p.source,
                    "property": p.code,
                    "min": p.lo,
                    "max": p.hi,
                    "value": value,
                    "perfect": value == p.perfect,
                    "line": roll_label(t, p, one, value, level),
                }
            )
    return out


def _stat_dict_merge(a: dict, b: dict) -> dict:
    out = dict(a)
    for k, v in b.items():
        out[k] = out.get(k, 0) + v
    return {k: v for k, v in out.items() if v}


def plan(t: Tables, spec: dict, depth: int = 0) -> dict:
    """Check a spec and work out the item. Returns {"item": Item, "spec": normalised spec, "rolls",
    "corruptions", "notes", "options"}; raises ForgeError when anything is not legal."""
    if not isinstance(spec, dict):
        raise ForgeError("the item spec must be an object")
    known = {
        "quality",
        "id",
        "base",
        "ilvl",
        "ethereal",
        "sockets",
        "fillers",
        "prefixes",
        "suffixes",
        "rare_name",
        "corruption",
        "desecration",
        "rolls",
        "gfx",
        "automagic",
        "superior",
        "class",
    }
    extra = set(spec) - known
    if extra:
        raise ForgeError(f"unknown spec field(s): {', '.join(sorted(extra))}")
    qname = str(spec.get("quality") or "").lower()
    if qname not in QUALITY_IDS:
        raise ForgeError(f"quality must be one of {', '.join(QUALITIES)}")
    q = QUALITY_IDS[qname]
    given = spec.get("rolls") or {}
    if not isinstance(given, dict):
        raise ForgeError("rolls must be an object {roll key: value}")
    used: set = set()
    pl = Plan()
    props: list[Prop] = []
    bonus_props: list[list[Prop]] = []
    rw_props: list[Prop] = []
    upgrade_props: list[Prop] = []
    upgraded = False
    up_steps: list = []
    norm: dict = {"quality": qname}
    fields: dict = {
        "quality": q,
        "unique_id": None,
        "set_id": None,
        "rw_id": None,
        "prefixes": [],
        "suffixes": [],
        "names": None,
        "superior": None,
        "automagic": 0,
    }
    if spec.get("superior") is not None and qname != "runeword":
        raise ForgeError(
            "superior is a runeword's base bonus; a superior item is quality superior with its id"
        )
    eth = bool(spec.get("ethereal"))
    if not isinstance(spec.get("ethereal", False), bool):
        raise ForgeError("ethereal must be true or false")

    rid = spec.get("id")
    if qname in ("unique", "set"):
        rows = t.uniques if qname == "unique" else t.sets
        if rid is None:
            raise ForgeError(f"give the {qname} row id (see forge_options)")
        rid = _int_arg(rid, "id")
        if not 0 <= rid < len(rows):
            raise ForgeError(f"no {qname} row {rid}")
        row = rows[rid]
        own = row.get("code" if qname == "unique" else "item", "").strip()
        name = _name_of(t, row.get("index", "").strip())
        if not own or t.item(own) is None:
            raise ForgeError(
                f"{name or qname + ' row ' + str(rid)} has no item in this build"
            )
        if qname == "unique" and row.get("enabled", "").strip() != "1":
            raise ForgeError(f"{name} is not enabled in this build")
        od = t.item(own)
        tiers = list(od.tiers) or [own]
        allowed = tiers[tiers.index(own) :] if own in tiers else [own]
        code = str(spec.get("base") or own).strip()
        if code not in allowed:
            raise ForgeError(
                f"{name} exists on {', '.join(allowed)} (its own base and its upgrades)"
            )
        # a row's lvl gates random drops; rows above 99 (Annihilus) only come from scripted drops
        ilvl = _ilvl(
            spec, MAX_LEVEL, min(max(1, _i(row.get("lvl"))), MAX_LEVEL), MAX_LEVEL
        )
        if qname == "unique":
            fields["unique_id"] = rid
            props = _row_props(t, row, ("prop", "par", "min", "max"), 12, "u", name)
        else:
            # set items may be ethereal: PD2 removes the stock quality-5 skip of the ethereal roll (D494.1)
            fields["set_id"] = rid
            props = _row_props(t, row, ("prop", "par", "min", "max"), 9, "s", name)
            for n in range(1, 6):
                lst = []
                for ab in ("a", "b"):
                    pc = row.get(f"aprop{n}{ab}", "").strip()
                    if pc:
                        lst.append(
                            Prop(
                                t,
                                pc,
                                row.get(f"apar{n}{ab}", ""),
                                row.get(f"amin{n}{ab}"),
                                row.get(f"amax{n}{ab}"),
                                f"b{n}{ab}",
                                f"{name} (set bonus {n})",
                            )
                        )
                bonus_props.append(lst)
        norm.update(id=rid, base=code)
        if (
            code != own
        ):  # only the cube's upgrade recipes put the row on a higher tier (D308.1)
            probe = {
                "code": own,
                "quality": q,
                "ilvl": ilvl,
                "sockets": 0,
                "ethereal": eth,
                "runeword": False,
                "unique_id": rid if q == 7 else None,
                "set_id": rid if q == 5 else None,
            }
            upgraded = True
            own_props = props
            up_steps = upgrade_steps(t, probe, code)
            for st in up_steps:
                upgrade_props += st["props"]
                pl.notes.append(
                    f"upgraded {st['from']} -> {st['to']} by cube recipe {st['row']}"
                )
            props = props + upgrade_props
    elif qname == "runeword":
        if rid is None:
            raise ForgeError("give the runeword's Runes.txt row id (see forge_options)")
        rid = _int_arg(rid, "id")
        if not 0 <= rid < len(t.runes):
            raise ForgeError(f"no runeword row {rid}")
        row = t.runes[rid]
        name = runeword_label(t, row)
        why = _usable_runeword(t, row)
        if why:
            raise ForgeError(f"{name}: {why}")
        code = str(spec.get("base") or "").strip()
        if not code:
            raise ForgeError(f"give the base for {name}")
        if not normal_allowed(t, code) or not runeword_bases_ok(t, row, code):
            raise ForgeError(
                f"{name} cannot be made in {tooltip.clean(t.item_name(code)) or code}"
            )
        ilvl = _ilvl(spec, MAX_LEVEL, 1, MAX_LEVEL)
        fields["rw_id"] = game_runeword_id(t, row, code)
        rw_props = _row_props(
            t, row, ("T1Code", "T1Param", "T1Min", "T1Max"), 7, "r", name
        )
        norm.update(id=rid, base=code)
        if spec.get("superior") is not None:  # a runeword made in a superior base
            sid = _int_arg(spec["superior"], "superior")
            why = superior_ok(t, sid, code)
            if why:
                raise ForgeError(f"superior {superior_label(t, sid)}: {why}")
            fields["quality"], fields["superior"] = 3, sid
            props = superior_props(t, t.quality_item(sid))
            norm["superior"] = sid
    elif qname == "superior":
        code = str(spec.get("base") or "").strip()
        if not code:
            raise ForgeError("give the base item code")
        if not forgeable_base(t, code) or not normal_allowed(t, code):
            raise ForgeError(f"{code!r} is not a base the game makes superior")
        rows = superior_rows(t, code)
        if not rows:
            raise ForgeError(
                f"no QualityItems.txt row fits a {tooltip.clean(t.item_name(code))}"
            )
        rid = rows[0] if rid is None else _int_arg(rid, "id")
        why = superior_ok(t, rid, code)
        if why:
            raise ForgeError(f"superior {superior_label(t, rid)}: {why}")
        ilvl = _ilvl(spec, MAX_LEVEL, 1, MAX_LEVEL)
        fields["superior"] = rid
        props = superior_props(t, t.quality_item(rid))
        norm.update(id=rid, base=code)
    else:
        code = str(spec.get("base") or "").strip()
        if not code:
            raise ForgeError("give the base item code")
        if not forgeable_base(t, code):
            raise ForgeError(
                f"{code!r} is not a base the forge makes {qname} items from"
            )
        name = tooltip.clean(t.item_name(code))
        norm["base"] = code
        if qname in ("rare", "crafted") and not can_be_rare(t, code):
            raise ForgeError(f"{name} cannot be {qname}")
        recipe = None
        if qname == "crafted":
            if rid is None:
                raise ForgeError(
                    "give the crafting recipe (its CubeMain row id, see forge_options)"
                )
            rid = _int_arg(rid, "id")
            ok = {r["id"]: r for r in craft_recipes(t, code, eth)}
            if rid not in ok:
                raise ForgeError(
                    f"recipe {rid} does not craft a {'ethereal ' if eth else ''}{name}"
                )
            recipe = _cube(t)[rid]
            ilvl = _ilvl(spec, craft_max_ilvl(recipe), 1, craft_max_ilvl(recipe))
            props = [
                p
                for p in _cube_props(t, recipe, "c", f"recipe {ok[rid]['label']}")
                if not any(f == 23 for f, _, _ in p.funcs)
            ]  # the ethereal mod keeps an eth input eth
            norm["id"] = rid
        else:
            ilvl = _ilvl(spec, MAX_LEVEL, 1, MAX_LEVEL)
        pres = [_int_arg(x, "prefix id") for x in (spec.get("prefixes") or [])]
        sufs = [_int_arg(x, "suffix id") for x in (spec.get("suffixes") or [])]
        mx_each = 1 if qname == "magic" else 3
        if len(pres) > mx_each or len(sufs) > mx_each:
            raise ForgeError(
                f"a {qname} item has at most {mx_each} prefix{'es' if mx_each > 1 else ''} and "
                f"{mx_each} suffix{'es' if mx_each > 1 else ''}"
            )
        n = len(pres) + len(sufs)
        if qname == "magic":
            lo_n, hi_n = 1, 2
        elif qname == "rare":
            lo_n, hi_n = rare_affix_range(t, code, ilvl)
        else:
            lo_n, hi_n = crafted_affix_range(ilvl)
        if not lo_n <= n <= hi_n:
            count = lo_n if lo_n == hi_n else f"{lo_n}-{hi_n}"
            raise ForgeError(
                f"a {qname} {name} at item level {ilvl} has {count} affixes (asked: {n})"
            )
        groups = set()
        for suffix, ids in ((False, pres), (True, sufs)):
            for idx in ids:
                why = affix_ok(t, suffix, idx, code, ilvl, q)
                label = tooltip.clean(t.magic_affix_name(suffix, idx)) or f"#{idx}"
                if why:
                    raise ForgeError(
                        f"{'suffix' if suffix else 'prefix'} {label}: {why}"
                    )
                g = _i(t.magic_affix(suffix, idx).get("group"))
                if g and g in groups:
                    raise ForgeError(
                        f"{label}: two affixes of the same group ({g}) cannot roll together"
                    )
                groups.add(g)
                slot = ("s" if suffix else "p") + str(
                    (sufs if suffix else pres).index(idx)
                )
                props += _affix_props(
                    t,
                    t.magic_affix(suffix, idx),
                    slot + ":",
                    f"{'suffix' if suffix else 'prefix'} {label}",
                )
        if qname == "magic" and n == 1:
            forced = magic_forced_level(t, code)
            if forced is not None and ilvl >= forced:
                suffix = bool(sufs)
                idx = (sufs or pres)[0]
                other = _forced_other_affix(
                    t,
                    code,
                    ilvl,
                    q,
                    suffix,
                    _i(t.magic_affix(suffix, idx).get("group")),
                )
                if other:
                    when = "always" if forced == 0 else f"from item level {forced}"
                    raise ForgeError(
                        f"a magic {name} gets both a prefix and a suffix {when} whenever one fits "
                        f"(item level {ilvl}; add a {'prefix' if suffix else 'suffix'}, e.g. "
                        f"{other}, or lower the item level)"
                    )
        fields["prefixes"], fields["suffixes"] = pres, sufs
        norm.update(prefixes=pres, suffixes=sufs)
        if qname in ("rare", "crafted"):
            pre_ok, suf_ok = rare_names(t, code)
            names = spec.get("rare_name")
            if names is None:
                if not pre_ok or not suf_ok:
                    raise ForgeError(
                        f"the installed tables have no rare name for a {name}"
                    )
                names = [pre_ok[0], suf_ok[0]]
            if not isinstance(names, list) or len(names) != 2:
                raise ForgeError("rare_name is [prefix name id, suffix name id]")
            n1, n2 = (_int_arg(x, "rare name id") for x in names)
            if n1 not in pre_ok or n2 not in suf_ok:
                raise ForgeError("that rare name cannot be on this item")
            fields["names"] = (n1, n2)
            norm["rare_name"] = [n1, n2]
    # automagic: the base's "auto prefix" group (every quality but unique and set)
    am = spec.get("automagic")
    base_def = t.item(code)
    if (
        base_def is not None
        and base_def.auto_prefix
        and fields["quality"] not in (5, 7)
    ):
        groups = {
            _i(t.magic_affix(sfx, i).get("group"))
            for sfx, key in ((False, "prefixes"), (True, "suffixes"))
            for i in fields[key]
        }
        legal = automagic_ids(t, code, ilvl, fields["quality"], groups)
        if am is None:
            aid = best_automagic(t, legal)
        else:
            aid = _int_arg(am, "automagic")
            if aid:
                why = automagic_ok(t, aid, code, ilvl, fields["quality"], groups)
                if why:
                    raise ForgeError(
                        f"automagic {tooltip.clean(t.automagic_name(aid)) or '#' + str(aid)}: {why}"
                    )
        if aid:
            props = props + automagic_props(t, t.automagic_row(aid))
        fields["automagic"] = aid
        norm["automagic"] = aid
    elif am:
        raise ForgeError(
            "unique and set items have no automagic affix"
            if fields["quality"] in (5, 7)
            else "this base has no automagic affix"
        )
    bdef = t.item(code)
    is_weapon = t.is_type(code, "weap")
    if eth and not can_be_ethereal_at_quality(
        t,
        code,
        fields["quality"],
        fields.get("unique_id", -1),
        fields.get("set_id", -1),
        runeword=fields.get("rw_id") is not None,
    ):
        raise ForgeError(f"{tooltip.clean(t.item_name(code))} cannot be ethereal")
    norm["ilvl"] = ilvl

    state: dict = {}
    vals = _rolls_from(
        props + [p for lst in bonus_props for p in lst] + rw_props, given, used
    )
    cls = spec.get("class")
    if (
        cls is not None
    ):  # the class a random-class-skills roll (func 36, Hellfire Torch) picks, unless rolled
        cls = _int_arg(cls, "class")
        for p in props + [p for lst in bonus_props for p in lst] + rw_props:
            if (
                p.key not in vals
                and p.rolls()
                and any(f == 36 for f, _, _ in p.funcs)
                and p.lo <= cls <= p.hi
            ):
                vals[p.key] = cls
                norm["class"] = cls
    stats = _apply(t, props, vals, bdef, is_weapon, ilvl, state, pl)
    bonus = [
        _apply(t, lst, vals, bdef, is_weapon, ilvl, state, pl) for lst in bonus_props
    ]
    rw_stats = _apply(t, rw_props, vals, bdef, is_weapon, ilvl, state, pl)
    if state.get("ethereal"):
        if not can_be_ethereal_at_quality(
            t,
            code,
            fields["quality"],
            fields.get("unique_id", -1),
            fields.get("set_id", -1),
            runeword=fields.get("rw_id") is not None,
        ):
            raise ForgeError(
                "this item's own ethereal property needs a base with durability"
            )
        if spec.get("ethereal") is False and "ethereal" in spec:
            pl.notes.append("this item is always ethereal")
        eth = True
    norm["ethereal"] = eth
    mxs = max_sockets(t, code, ilvl)
    want_after = (
        None  # sockets asked above the uncorrupted limit, to come from the corruption
    )

    # sockets before corruption
    prop_sockets = state.pop("sockets", None)
    if qname == "runeword":
        n_runes = len(runes_of(row))
        if mxs < n_runes:
            raise ForgeError(
                f"a {tooltip.clean(t.item_name(code))} at item level {ilvl} has at most {mxs} "
                f"sockets; {name} needs {n_runes}"
            )
        sockets = n_runes
    elif prop_sockets is not None:
        sockets = min(max(prop_sockets, 1), mxs) if mxs else 0
        if spec.get("sockets") not in (None, sockets):
            raise ForgeError(f"this item's own socket roll gives it {sockets} sockets")
    else:
        it0 = {
            "code": code,
            "quality": fields["quality"],
            "ilvl": ilvl,
            "sockets": 0,
            "ethereal": eth,
            "runeword": False,
            "unique_id": fields["unique_id"],
            "set_id": fields["set_id"],
        }
        legal = socket_counts(t, it0)
        sockets = _int_arg(spec.get("sockets") or 0, "sockets")
        if sockets not in legal:
            if spec.get("corruption") is not None:
                # more sockets than the item can have uncorrupted: only a socket corruption gives them,
                # so the count asked is the count after corruption (checked below)
                want_after, sockets = sockets, 0
            else:
                raise ForgeError(_socket_refusal(t, it0, legal, sockets, depth))
    norm["sockets"] = sockets

    # corruption
    pre_item = {
        "code": code,
        "quality": fields["quality"],
        "ilvl": ilvl,
        "sockets": 0 if qname == "runeword" else sockets,
        "ethereal": eth,
        "runeword": False,
        "unique_id": fields["unique_id"],
        "set_id": fields["set_id"],
    }
    save_cols = column_set(ITEM_VERSION)

    def added(hit: dict, props: list, state: dict, what: str) -> dict:
        """The stats a picked outcome adds at the rolls asked, else the best its save holds."""
        asked = _rolls_from(props, given, used)
        vals.update(asked)
        auto, notes = fit_rolls(t, hit, props, asked, what, code, ilvl)
        pl.notes.extend(notes)
        n = len(pl.rolls)
        got = _apply(t, props, {**asked, **auto}, bdef, is_weapon, ilvl, state, pl)
        fit = {r["key"]: r for r in hit.get("rolls") or []}
        for x in pl.rolls[n:]:  # the rolls list offers what the outcome does
            r = fit.get(x["key"])
            if r:
                x.update(
                    min=r["min"],
                    max=r["max"],
                    perfect=x["value"] == r["perfect_value"],
                )
        return got

    outcomes = [
        fit_outcome(t, o, stats, code, ilvl, save_cols)
        for o in (corruption_outcomes(t, pre_item) if depth == 0 else [])
    ]
    cid = spec.get("corruption")
    corrupt_stats: dict = {}
    cprops: list = []
    if cid is not None:
        cid = _int_arg(cid, "corruption")
        hit = next((o for o in outcomes if o["id"] == cid), None)
        if hit is None:
            raise ForgeError("that corruption outcome is not one this item can get")
        if not hit["forgeable"]:
            if hit.get("blocked"):
                raise ForgeError(f"that corruption cannot be added: {hit['result']}")
            raise ForgeError(
                f"that corruption outcome cannot be forged: {hit.get('result')}"
            )
        # `corruptnum` sets `corruptor` (the cube's roll marker, 1001). The game drops it once the cube is
        # done: none of the 55 corrupted items in four PD2 armory characters carries it (they have only
        # `corrupted`), and an item that does made the game refuse the character with "bad inventory
        # data" (Itankforbeer, 2026-11-21). So the forge never writes it.
        cprops = [
            p
            for p in _cube_props(t, _cube(t)[cid], "x", "corruption")
            if p.code != "corruptnum"
        ]
        cstate: dict = {}
        corrupt_stats = added(hit, cprops, cstate, "corruption")
        if "sockets" in cstate:
            got = min(max(cstate["sockets"], 1), mxs) if mxs else 0
            if qname == "runeword":
                if got != sockets:
                    raise ForgeError(
                        f"{name} needs exactly {sockets} sockets; this corruption gives {got}"
                    )
            else:
                sockets = got
        if cstate.get("ethereal"):
            raise ForgeError("a corruption that makes the item ethereal is not forged")
        if want_after is not None and sockets != want_after:
            gives = (
                f"gives {sockets} sockets"
                if "sockets" in cstate
                else "does not add sockets"
            )
            raise ForgeError(
                f"this item can have {', '.join(map(str, socket_counts(t, pre_item)))} sockets "
                f"before corruption, and that corruption {gives} (asked: {want_after})"
            )
        norm["corruption"] = cid
    stats = _stat_dict_merge(stats, corrupt_stats)

    # desecration (D288.1): a corrupted amulet's second outcome, from the top amulet corruption tier
    # (`stats` has the corruption's by now, at the rolls picked)
    desecrations = [
        fit_outcome(t, o, stats, code, ilvl, save_cols)
        for o in (desecration_outcomes(t, pre_item) if depth == 0 else [])
    ]
    did = spec.get("desecration")
    dprops: list = []
    if did is not None:
        did = _int_arg(did, "desecration")
        why = desecration_why(t, dict(pre_item, corrupted=cid is not None))
        if why:
            raise ForgeError(why)
        dprops = desecration_props(t, did)
        hit = next((o for o in desecrations if o["id"] == did), {})
        if hit.get("blocked"):
            raise ForgeError(f"that desecration cannot be added: {hit['result']}")
        stats = _stat_dict_merge(stats, added(hit, dprops, {}, "desecration"))
        norm["desecration"] = did
    if vals:
        norm["rolls"] = {k: v for k, v in vals.items()}

    # defense: rolled from the base's range, unless an enhanced-defense property sets it (defense_bumps).
    # An upgrade applies no property again: the defense the item had on its row's own base (maxac + bumps
    # with enhanced defense, else its roll, perfect here) keeps its place in the new base's range (PD2's
    # cube, D524.1); `def` sets it in the new base's range, as the item editor does; only a later
    # corruption raises it.
    defense = None
    up_default = None
    if upgraded and t.is_type(code, "armo"):
        own_code = up_steps[0]["from"]
        ob = defense_bumps(t, own_code, own_props)
        own_def = t.item(own_code).maxac + ob
        # ethereal: the game reads the saved defense / 1.25, not the base before ethereal (D633.1)
        up_default = upgrade_defense(
            t, up_steps, ethereal_defense(own_def) if eth else own_def, eth
        )
    bumps = defense_bumps(
        t, code, ([] if upgraded else props) + (cprops if cid is not None else [])
    )
    if t.is_type(code, "armo") and bumps:
        # each bump sets it to max(defense + 1, maxac + 1): an upgraded armour's mapped defense can be
        # above the maxac already (D595.1)
        v = max(bdef.maxac, up_default or 0) + bumps
        if "def" in given:
            raise ForgeError(
                f"this item's enhanced defense sets its base defense to {v}; it is not a roll"
            )
        defense = ethereal_defense(v) if eth else v
        pl.notes.append(
            f"base defense {v}: the base's maximum + {bumps}, as the game sets it for enhanced "
            "defense"
        )
    elif t.is_type(code, "armo"):
        dp = _DefenseProp(bdef)
        if "def" in given:
            v = _int_arg(given["def"], "defense")
            if not dp.lo <= v <= dp.hi:
                raise ForgeError(f"defense must be {dp.lo}-{dp.hi} for this base")
            used.add("def")
            norm.setdefault("rolls", {})["def"] = v
        else:
            v = dp.hi if up_default is None else up_default
        defense = ethereal_defense(v) if eth else v
        if (
            v > dp.hi
        ):  # an upgraded enhanced-defense armour: above the new base's range, not a roll (D595.1)
            pl.notes.append(
                f"base defense {v}: its old defense's place in the new base's range, above its "
                f"maximum {dp.hi}, as the game's cube maps an enhanced-defense armour"
            )
        elif dp.lo != dp.hi:
            pl.rolls.append(
                {
                    "key": "def",
                    "source": "base",
                    "property": "defense",
                    "min": dp.lo,
                    "max": dp.hi,
                    "value": v,
                    "perfect": v == dp.hi,
                    "line": f"Defense {defense}" + (" (ethereal x5/4)" if eth else ""),
                }
            )
    # an upgraded item's durability: the cube's roll on the new base, its top unless `dur` sets it (D762.1)
    up_dur = None
    dr = upgrade_durability(base_max_durability(bdef, eth)) if upgraded else None
    if dr:
        up_dur = dr[1]
        if "dur" in given:
            up_dur = _int_arg(given["dur"], "durability")
            if not dr[0] <= up_dur <= dr[1]:
                raise ForgeError(
                    f"durability must be {dr[0]}-{dr[1]} for an item the cube upgraded to this base"
                )
            used.add("dur")
            norm.setdefault("rolls", {})["dur"] = up_dur
        if dr[0] != dr[1]:
            pl.rolls.append(
                {
                    "key": "dur",
                    "source": "base",
                    "property": "durability",
                    "min": dr[0],
                    "max": dr[1],
                    "value": up_dur,
                    "perfect": up_dur == dr[1],
                    "line": f"Durability {up_dur} of {base_max_durability(bdef, eth)} (the cube's roll)",
                }
            )
    left = set(given) - used
    if left:
        raise ForgeError(
            f"unknown roll key(s): {', '.join(sorted(left))} (see the rolls list)"
        )

    # fillers
    fillers = spec.get("fillers") or []
    if qname == "runeword":
        if fillers and [f if isinstance(f, str) else None for f in fillers] != runes_of(
            row
        ):
            raise ForgeError(
                f"{name} is made of {', '.join(runes_of(row))} in that order"
            )
        fillers = runes_of(row)
    if not isinstance(fillers, list):
        raise ForgeError("fillers must be a list")
    if len(fillers) > sockets:
        raise ForgeError(f"{len(fillers)} socket fillers for {sockets} sockets")
    children: list[Item] = []
    norm_fill: list = []
    for i, f in enumerate(fillers):
        if isinstance(f, str):
            fc = f.strip()
            if fc not in t.gems or t.item(fc) is None:
                raise ForgeError(
                    f"socket filler {fc!r} is not a gem or rune of this build"
                )
            children.append(("plain", fc))
            norm_fill.append(fc)
        elif isinstance(f, dict):
            if depth >= MAX_FILLER_DEPTH:
                raise ForgeError("a socketed item cannot have socketed items")
            sub = plan(t, f, depth + 1)
            if not t.is_type(sub["spec"]["base"], "jewl"):
                raise ForgeError("only gems, runes and jewels go in sockets")
            if sub["spec"].get("sockets"):
                raise ForgeError("a jewel in a socket has no sockets")
            children.append(("built", sub))
            norm_fill.append(sub["spec"])
            pl.notes += [f"socket {i + 1}: {n}" for n in sub["notes"]]
        else:
            raise ForgeError("a socket filler is a gem/rune code or a jewel spec")
    if norm_fill:
        norm["fillers"] = norm_fill
    if qname == "runeword":
        norm.pop("fillers", None)

    gfx = spec.get("gfx")
    nvar = _i(_type_row(t, code).get("VarInvGfx"))
    if gfx is not None:
        gfx = _int_arg(gfx, "gfx")
        if not nvar or not 0 <= gfx < min(nvar, 8):
            raise ForgeError(
                "this base has no picture choice"
                if not nvar
                else f"picture id must be 0-{min(nvar, 8) - 1}"
            )
        norm["gfx"] = gfx

    # durability: full, or the cube's roll on an upgraded item (D762.1); a durability-percent property
    # (func 13) sets it to the new maximum, on an upgraded item only the recipe's mods and a corruption,
    # which are applied after the upgrade (the item's own properties are not applied again)
    mx = base_max_durability(bdef, eth)
    dur = mx if up_dur is None else up_dur
    if mx and any(
        f == 13
        for p in (upgrade_props if upgraded else props) + rw_props + cprops
        for f, _, _ in p.funcs
    ):
        bits = _widths(t, STAT_DURABILITY, column_set(ITEM_VERSION))[0]
        dur = min(
            effective_maxdur(t, mx, _stat_dict_merge(stats, rw_stats)), (1 << bits) - 1
        )
    fields.update(
        code=code,
        ilvl=ilvl,
        ethereal=eth,
        sockets=sockets,
        stats=stats,
        bonus=bonus,
        rw_stats=rw_stats,
        defense=defense,
        gfx=gfx,
        nvar=nvar,
        children=children,
        maxdur=mx,
        dur=dur,
        quantity=(
            upgrade_quantity(t, code) if upgraded else min(max(bdef.maxstack, 1), 511)
        )
        if bdef.stackable
        else None,
    )
    return {
        "fields": fields,
        "spec": norm,
        "rolls": pl.rolls,
        "notes": pl.notes,
        "corruptions": outcomes,
        "desecrations": desecrations,
        "max_sockets": mxs,
    }


class _DefenseProp:
    def __init__(self, bdef):
        self.lo, self.hi = min(bdef.minac, bdef.maxac), max(bdef.minac, bdef.maxac)


# ---------------------------------------------------------------------------------- encoding


def build(t: Tables, spec: dict, rnd: random.Random | None = None) -> tuple[Item, dict]:
    """(Item, plan) for a spec. The item is in the current format and reads back to its own bytes."""
    rnd = rnd or random.Random(
        random.getrandbits(64)
    )  # from the module's generator: a seeded run repeats
    p = plan(t, spec)
    return _encode(t, p["fields"], rnd), p


def _encode(t: Tables, f: dict, rnd: random.Random) -> Item:
    code, q = f["code"], f["quality"]
    bdef = t.item(code)
    kids: list[Item] = []
    for i, (kind, what) in enumerate(f["children"]):
        c = (
            build_item(t, what, guid=rnd.getrandbits(32))
            if kind == "plain"
            else _encode(t, what["fields"], rnd)
        )
        c.set_position(MODE_SOCKET, 0, i, 0, 0)
        kids.append(c)
    flags = _template_flags(False, socketed=f["sockets"] > 0)
    if f["ethereal"]:
        flags |= 1 << FLAG_ETHEREAL
    if f["rw_id"] is not None:
        flags |= 1 << FLAG_RUNEWORD
    cols = column_set(ITEM_VERSION)
    w = BitWriter()
    w.write_bytes(ITEM_HEADER)
    w.write(flags, 32)
    w.write(ITEM_VERSION, 10)
    w.write(0, 3)
    w.write(0, 4)
    w.write(0, 4)
    w.write(0, 4)
    w.write(PAGE_INVENTORY, 3)
    w.write_bytes(code.ljust(4).encode("latin-1")[:4])
    w.write(len(kids), 3)
    w.write(rnd.getrandbits(32), 32)
    w.write(f["ilvl"], 7)
    w.write(q, 4)
    if (
        f["gfx"] is not None or f["nvar"] > 0
    ):  # the game always writes a picture id for these types
        w.write(1, 1)
        w.write(f["gfx"] or 0, 3)
    else:
        w.write(0, 1)
    if f.get("automagic"):
        w.write(1, 1)
        w.write(f["automagic"], 11)
    else:
        w.write(0, 1)
    if q == 3:
        w.write(f["superior"], 3)
    elif q == 2:
        if t.is_type(code, "body") and not t.is_type(code, "play"):
            w.write(0, 10)
    elif q == 4:
        w.write(f["prefixes"][0] if f["prefixes"] else 0, 11)
        w.write(f["suffixes"][0] if f["suffixes"] else 0, 11)
    elif q in (6, 8):
        w.write(f["names"][0], 8)
        w.write(f["names"][1], 8)
        for i in range(3):
            for ids in (f["prefixes"], f["suffixes"]):
                if i < len(ids):
                    w.write(1, 1)
                    w.write(ids[i], 11)
                else:
                    w.write(0, 1)
    elif q == 5:
        w.write(f["set_id"], 12)
    elif q == 7:
        w.write(f["unique_id"], 12)
    if f["rw_id"] is not None:
        w.write(f["rw_id"], 16)
    w.write(0, 1)  # no realm data
    if t.is_type(code, "armo") or t.is_type(code, "weap"):
        if t.is_type(code, "armo"):
            bits, add, _ = _widths(t, STAT_ARMORCLASS, cols)
            if not 0 <= f["defense"] + add < (1 << bits):
                raise ForgeError(f"defense {f['defense']} does not fit the save")
            w.write(f["defense"] + add, bits)
        mx = f["maxdur"]
        bits, add, _ = _widths(t, STAT_MAXDURABILITY, cols)
        w.write(mx + add, bits)
        if mx:
            bits, add, _ = _widths(t, STAT_DURABILITY, cols)
            w.write(f["dur"] + add, bits)
    if bdef.stackable:  # a full stack, or what the cube gives an upgraded item (D762.2)
        w.write(f["quantity"], 9)
    if f["sockets"]:
        w.write(f["sockets"], _widths(t, STAT_NUMSOCKETS, cols)[0])
    try:
        if q == 5:
            mask = sum(1 << i for i, lst in enumerate(f["bonus"]) if lst)
            w.write(mask, 5)
        _write_stats(w, t, f["stats"])
        if q == 5:
            for lst in f["bonus"]:
                if lst:
                    _write_stats(w, t, lst)
        if f["rw_id"] is not None:
            _write_stats(w, t, f["rw_stats"])
    except Gap as e:
        raise ForgeError(str(e)) from None
    w.align()
    data = w.getvalue() + b"".join(c.to_bytes() for c in kids)
    try:
        it, end = parse_item(data, 0, t)
    except (ItemParseError, EOFError) as e:
        raise ForgeError(f"the forged item does not read back ({e})") from None
    if end != len(data) or it.to_bytes() != data:
        raise ForgeError("the forged item does not read back to its own bytes")
    return it


# ---------------------------------------------------------------------------------- catalog


def _match(q: str, *texts: str) -> bool:
    words = [w for w in re.split(r"\s+", (q or "").lower().strip()) if w]
    if not words:
        return True
    hay = " ".join(tooltip.clean(x or "").lower() for x in texts)
    toks = re.findall(r"[a-z0-9']+", hay)
    return all(any(tk.startswith(w) for tk in toks) or w in hay for w in words)


def _base_entry(t: Tables, code: str) -> dict:
    d = t.item(code)
    return {
        "code": code,
        "name": tooltip.clean(t.item_name(code)),
        "kind": d.kind,
        "type": d.type.strip(),
        "qlvl": d.qlvl,
        "levelreq": d.levelreq,
        "gemsockets": d.gemsockets,
        "ethereal_ok": can_be_ethereal(t, code),
    }


def options(
    t: Tables,
    kind: str,
    query: str = "",
    base: str | None = None,
    ilvl: int | None = None,
    quality: str | None = None,
    id: int | None = None,
    limit: int = 50,
) -> dict:
    """What the forge can make, for forms and the chat. kind: unique | set | runeword | base | affix |
    superior (QualityItems rows a base can have) | automagic (AutoMagic ids a base can have at this item
    level and quality) | rare_name | recipe | filler."""
    limit = max(1, min(int(limit), 500))
    out: list[dict] = []
    total = 0
    if kind in ("unique", "set"):
        rows = t.uniques if kind == "unique" else t.sets
        for i, r in enumerate(rows):
            code = r.get("code" if kind == "unique" else "item", "").strip()
            if (
                not code
                or t.item(code) is None
                or (kind == "unique" and r.get("enabled", "").strip() != "1")
            ):
                continue
            name = _name_of(t, r.get("index", "").strip())
            if base and code != base and base not in (t.item(code).tiers or ()):
                continue
            extra = _name_of(t, r.get("set", "").strip()) if kind == "set" else ""
            if not _match(query, name, t.item_name(code), code, extra):
                continue
            total += 1
            if len(out) < limit:
                e = {
                    "id": i,
                    "name": name,
                    "base": code,
                    "base_name": tooltip.clean(t.item_name(code)),
                    "lvl": _i(r.get("lvl")),
                    "lvlreq": _i(r.get("lvl req")),
                }
                d = t.item(code)
                if d.tiers and code in d.tiers:
                    e["upgrades"] = list(d.tiers[d.tiers.index(code) + 1 :])
                if kind == "set":
                    e["set"] = extra
                out.append(e)
    elif kind == "runeword":
        for i, r in enumerate(t.runes):
            name = runeword_label(t, r)
            runes = runes_of(r)
            if not runes or not _match(
                query, name, " ".join(tooltip.clean(t.item_name(x)) for x in runes)
            ):
                continue
            if base and not (normal_allowed(t, base) and runeword_bases_ok(t, r, base)):
                continue
            total += 1
            if len(out) < limit:
                e = {
                    "id": i,
                    "name": name,
                    "runes": runes,
                    "rune_names": [tooltip.clean(t.item_name(x)) for x in runes],
                    "types": [
                        r.get(f"itype{n}", "").strip()
                        for n in range(1, 7)
                        if r.get(f"itype{n}", "").strip()
                    ],
                    "excluded": [
                        r.get(f"etype{n}", "").strip()
                        for n in range(1, 4)
                        if r.get(f"etype{n}", "").strip()
                    ],
                }
                why = _usable_runeword(t, r)
                if why:
                    e["unavailable"] = why
                out.append(e)
    elif kind == "base":
        qn = (quality or "magic").lower()
        rw = (
            t.runes[id]
            if qn == "runeword" and id is not None and 0 <= id < len(t.runes)
            else None
        )
        hits: list[str] = []
        for code in sorted(
            t.items, key=lambda c: (t.items[c].kind, tooltip.clean(t.item_name(c)))
        ):
            if not forgeable_base(t, code):
                continue
            if qn == "runeword":
                if not normal_allowed(t, code) or (
                    rw is not None
                    and not (
                        runeword_bases_ok(t, rw, code)
                        and t.item(code).gemsockets >= len(runes_of(rw))
                    )
                ):
                    continue
            if qn in ("rare", "crafted") and not can_be_rare(t, code):
                continue
            if qn == "crafted" and not (
                craft_recipes(t, code, False) or craft_recipes(t, code, True)
            ):
                continue
            if qn == "superior" and not superior_rows(t, code):
                continue
            if not _match(query, t.item_name(code), code):
                continue
            hits.append(code)
        # An exact name or code match first, the rest in the order above (D506.1).
        q = " ".join((query or "").lower().split())
        hits.sort(
            key=lambda c: (
                q
                not in (
                    c.lower(),
                    " ".join(tooltip.clean(t.item_name(c)).lower().split()),
                )
            )
        )
        total = len(hits)
        out = [_base_entry(t, c) for c in hits[:limit]]
    elif kind == "affix":
        if not base or t.item(base) is None:
            raise ForgeError("affix options need a base")
        qid = QUALITY_IDS.get((quality or "magic").lower(), 4)
        lv = MAX_LEVEL if ilvl is None else int(ilvl)
        for suffix in (False, True):
            rows = t.magic_suffixes if suffix else t.magic_prefixes
            for i in range(1, len(rows)):
                if affix_ok(t, suffix, i, base, lv, qid):
                    continue
                r = t.magic_affix(suffix, i)
                name = tooltip.clean(t.magic_affix_name(suffix, i))
                try:
                    props = _affix_props(t, r, "m", name)
                    tmp_plan, state = Plan(), {}
                    st = _apply(
                        t,
                        props,
                        {},
                        t.item(base),
                        t.is_type(base, "weap"),
                        lv,
                        state,
                        tmp_plan,
                    )
                    lines = _socket_lines(t, state, base, lv) + tooltip.stat_lines(
                        t,
                        [
                            {
                                "id": k[0],
                                "stat": t.stat(k[0]).name,
                                "value": v,
                                "param": k[1] if t.stat(k[0]).param_bits else None,
                            }
                            for k, v in st.items()
                        ],
                    )
                    ranges = [f"{p.code} {p.lo}-{p.hi}" for p in props if p.rolls()]
                except ForgeError:
                    continue
                if not _match(query, name, " ".join(lines)):
                    continue
                total += 1
                if len(out) < limit:
                    out.append(
                        {
                            "id": i,
                            "suffix": suffix,
                            "name": name,
                            "level": _i(r.get("level")),
                            "levelreq": _i(r.get("levelreq")),
                            "group": _i(r.get("group")),
                            "perfect_lines": lines,
                            "ranges": ranges,
                        }
                    )
    elif kind in ("superior", "automagic"):
        if not base or t.item(base) is None:
            raise ForgeError(f"{kind} options need a base")
        if kind == "superior":
            pairs = [(i, t.quality_item(i)) for i in superior_rows(t, base)]
            props_of = superior_props
        else:
            qid = QUALITY_IDS.get((quality or "magic").lower(), 4)
            lv = MAX_LEVEL if ilvl is None else int(ilvl)
            pairs = [(i, t.automagic_row(i)) for i in automagic_ids(t, base, lv, qid)]
            props_of = automagic_props
        for i, r in pairs:
            label = (
                superior_label(t, i)
                if kind == "superior"
                else tooltip.clean(t.automagic_name(i))
            )
            try:
                props = props_of(t, r)
                st = _apply(
                    t,
                    props,
                    {},
                    t.item(base),
                    t.is_type(base, "weap"),
                    ilvl or MAX_LEVEL,
                    {},
                    Plan(),
                )
            except ForgeError:
                continue
            lines = tooltip.stat_lines(
                t,
                [
                    {
                        "id": k[0],
                        "stat": t.stat(k[0]).name,
                        "value": v,
                        "param": k[1] if t.stat(k[0]).param_bits else None,
                    }
                    for k, v in st.items()
                ],
            )
            if not _match(query, label, " ".join(lines)):
                continue
            total += 1
            if len(out) < limit:
                e = {
                    "id": i,
                    "name": label,
                    "perfect_lines": lines,
                    "ranges": [f"{p.code} {p.lo}-{p.hi}" for p in props if p.rolls()],
                }
                if kind == "automagic":
                    e.update(
                        level=_i(r.get("level")),
                        levelreq=_i(r.get("levelreq")),
                        group=_i(r.get("group")),
                    )
                out.append(e)
    elif kind == "rare_name":
        if not base or t.item(base) is None:
            raise ForgeError("rare names need a base")
        pre, suf = rare_names(t, base)
        for prefix, ids in ((True, pre), (False, suf)):
            for i in ids:
                name = tooltip.clean(t.rare_name(i))
                if _match(query, name):
                    total += 1
                    if len(out) < limit:
                        out.append({"id": i, "prefix": prefix, "name": name})
    elif kind == "recipe":
        for r in craft_recipes(t, base, None) if base else craft_recipes(t):
            if _match(query, r["label"], r["takes"]):
                total += 1
                if len(out) < limit:
                    out.append(r)
    elif kind == "filler":
        for code in sorted(t.gems, key=lambda c: tooltip.clean(t.item_name(c))):
            if t.item(code) is None:
                continue
            if _match(query, t.item_name(code), code):
                total += 1
                if len(out) < limit:
                    out.append(
                        {
                            "code": code,
                            "name": tooltip.clean(t.item_name(code)),
                            "kind": "rune" if t.is_type(code, "rune") else "gem",
                        }
                    )
    else:
        raise ForgeError(
            "kind must be unique, set, runeword, base, affix, superior, automagic, rare_name, "
            "recipe or filler"
        )
    return {"kind": kind, "results": out, "total": total}
