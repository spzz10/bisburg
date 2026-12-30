"""Effective character sheet: the numbers the game uses, each with where it comes from.

Read-only and pure: works on a parsed Character and the installed build's tables, never writes.
Everything is the game's own arithmetic, ported from D2MOO (master, 2026-11-20) and cited where
used; values come from the tables, never typed in:

* Stat lists. A player's stat is its base list (the save's attributes) plus every list attached
  to it (worn items, inventory charms, socketed items, set bonuses, skill and aura lists), then
  the ops other stats apply to it (D2Common/src/D2StatList.cpp sub_6FDB5830). `ItemStatCost.txt`
  says which stat applies which op to which: op 1/11 add a percentage of the summed value
  (+% life/mana), op 2/3 per character level, op 4/5 per another stat, op 8 energy -> mana,
  op 9 vitality -> life and stamina (CharStats ManaPerMagic / LifePerVitality /
  StaminaPerVitality << 6), op 13 only on the item itself (enhanced defense/damage). Op 6/7 (by
  time of day) is left out: the time is not in a save.
* Item values are saved in display units; the game keeps a stat << ValShift (maxhp, maxmana,
  maxstamina, hp/mana per level), as the save's own base attributes are kept.
* Which items count: worn items of the active weapon set and charms in the bottom four inventory
  rows, a unique charm only while no other copy of it is there, never a PVP Charm (PD2's test,
  D495.1), unless broken or their level/strength/dexterity requirement is not met by the character as worn
  (D2Common Items.cpp ITEMS_CheckRequirements: such an item gives nothing). A set item's own
  bonus lists by D2Common Items.cpp sub_6FDA4380 (add func 2: number of set items worn; add
  func 1: which other items of the set are worn; no add func: always on, D2MOO ItemMods.cpp
  PROPMODE_SET), the set's partial and full bonuses by
  ItemMods.cpp ITEMMODS_UpdateFullSetBoni (Sets.txt).
* Skill levels: hard points + D2Skills.cpp SKILLS_GetBonusSkillLevel (all skills, class skills,
  the skill's tab, an item's +skill capped at 3 on a class skill, element skills, single skill).
  A class skill needs a hard point (or an item's +skill) to exist; an aura an item grants has
  the item's level only (the skill has an owner, so no bonus, SKILLS_GetSkillLevel).
* Passive skill stats: Skills.txt passivestat/passivecalc of every skill with a passivestate
  (D2Skills.cpp SKILLS_RefreshSkill), at the skill's level with bonuses. PD2 also gives its aura
  skills passive parts (Resist Fire's maximum fire resistance, Prayer's replenish life); PD2's
  wiki lists those as always on, so they count while the aura runs too (vanilla removed them).
* Auras and buffs are counted only when asked for (they are not saved). A basic aura's part for
  the caster (srvdofunc 65, BASIC_AURA_DOFUNC, D1511.1): its aurastats, then its passivestats set
  over them, a passivestat replacing the aurastat of the same name (Fanaticism: the party's attack
  speed and attack rating, and the passive damage, not the party's half; Might: the passive damage
  only; Resist Fire: its aurastats, its passive part counted as a passive skill; Cleansing: its
  passive poison length, not the aurastat's). Another aura with no passivestate gives its
  passivestats, one with a passivestate its aurastats. A buff (no aura filter: Battle
  Orders, Shout, Fade...) gives its aurastats. Auras that only reach enemies (AURAFILTER_IGNALLY,
  D2Skills.h) are refused. The living mercenary's own and item auras are the exception: they always
  run, with the party values compute_merc gives (merc_party, DECISIONS 66); the same aura does not
  stack, the higher level one counts. A druid's spirit (Heart of Wolverine, Spirit of Barbs) is a
  summoned monster whose aura reaches the druid like any ally: the one that is up (summons.py's
  rule and values, D346.1) gives the character's hits its damage %, attack rating % and deadly
  strike; a spirit's name in `auras` picks it, "no spirit" stands none (D375.1).
  Enchant and Cold Enchant (PD2's srvdofunc 25, D570.3) reach allies too: another player's, given in
  `party`, counts at half on the character and whole on its summons; the character's own running one
  reaches its summons whole and its mercenary at half (a revived monster would get a tenth:
  ENCHANT_SHARE). The mercenary sheet takes the character's own running and item auras when given
  them (compute's to_mercenary, compute_merc's party, D636.1): an ally aura at its party values,
  Enchant at half; the character's buffs are not passed on.
* Derived numbers: defense (D2Common Units.cpp UNITS_GetDefense), attack rating
  (UNITS_GetAttackRate), block (UNITS_GetBlockRate), resistances per difficulty
  (DifficultyLevels.txt ResistPenalty, clamped to -100 .. min(75 + maximum, 90) as
  PD2's resist step, D653.1), breakpoints from pd2save.gamedata.breakpoints.
* A weapon's own damage (weapon_damage): Weapons.txt min/max (one-hand, two-hand, throw), raised
  for an ethereal item (D2MOO ITEMS_DecodeItemBitstreamComplete: x3/2 in vanilla; PD2 x5/4, its
  wiki's General Changes "Ethereal bonus reduced from 50% to 25%", and the armory's damage of
  every recorded ethereal weapon), then x (100 + the item's enhanced damage) / 100 + its flat
  damage, as the item's tooltip and the PD2 armory show it.
* Shapeshift forms (Werewolf, Werebear) count when given as running, like a buff: their stats
  (Werewolf's attack rate) plus the form's animations for the breakpoints. Each attack skill's
  own IAS frames are asked of the breakpoints module with the skill (and form); a skill it does
  not work out is shown as such, never with the plain attack's frames.
"""

from __future__ import annotations

import contextlib
import contextvars
import copy
from dataclasses import dataclass, field

from .gamedata import breakpoints as bp
from .gamedata.brain_values import VALUES as _BRAIN
from .items import (
    EQUIP_SLOTS,
    FLAG_BROKEN,
    FLAG_ETHEREAL,
    FLAG_IDENTIFIED,
    MODE_EQUIPPED,
    MODE_STORED,
    PAGE_INVENTORY,
    Item,
    weapon_base,
)
from .skillinfo import SkillCalc, Unevaluable
from .tables import CLASS_CODES, CLASSES, Tables, _int, copied
from .tooltip import clean, property_stats

DIFFICULTIES = ("normal", "nightmare", "hell")
RESISTS = (
    ("fire", "fireresist", "maxfireresist"),
    ("cold", "coldresist", "maxcoldresist"),
    ("lightning", "lightresist", "maxlightresist"),
    ("poison", "poisonresist", "maxpoisonresist"),
)


def _brain(entry: str, name: str):
    """Value `name` of PD2 brain entry `entry`, from brain_values.py as the fight cards read it (D658.1, D738.1)."""
    return _BRAIN[entry][name]


# PD2's resist step: 75 + the max-resist stat, never above 90 (stock 95), never below -100 (brain
# resist-pass-pd2-resistance-caps-and-rathma-clones, D576.2; D653.1). The two caps are the entry's values (D738.1).
_RESIST_PASS = "resist-pass-pd2-resistance-caps-and-rathma-clones"
BASE_MAX_RES = _brain(_RESIST_PASS, "player_base_max_resist")  # 75
HARD_MAX_RES = _brain(_RESIST_PASS, "player_hard_max_resist")  # 90
MIN_RES = -100
# The player's block rate (D2Common #10212, brain melee-block-roll-pd2-function): at most BLOCK_CAP; block_rate.
BLOCK_CAP = 75
BLOCK_DEX_FLOOR = 15  # the dexterity the rate's term starts from (dexterity - 15)
BLOCK_FORMULA = "(BlockFactor + block%) x (dexterity - 15) / (2 x level), at most 75"
SCROLL_RES = 10  # Prison of Ice scroll: +10 to each resistance per difficulty read (A5Q3.cpp; brain: prison-of-ice-resistance-set-in-base-stats)
# D2Skills.h D2C_AuraFilters
AURAFILTER_IGNALLY, AURAFILTER_FINDALLY = 0x8000, 0x10000
# Enchant and Cold Enchant (Skills.txt srvdofunc 25; brain enchant-area-and-shares-on-allies, Forge #570,
# D570.3): the caster gets the aurastats whole, every ally within aurarangecalc too, but each value is
# divided (truncated) by 2 on a player other than the caster and on a mercenary, and by 10 on a revived
# monster (state 96); other monsters (summons) get them whole.
ENCHANT_DOFUNC = 25
# A basic aura (srvdofunc 65, D2Game 6FCBA8D0; brain basic-aura-caster-gets-aurastats-then-passivestats, D1511.1)
# puts its aurastats on the caster's own aurastate list (callback 6FCBAA52) and then sets its passivestats on
# that same list (6FCBAAE1, D2Common #10188, a set, not an add): the caster gets both, a passivestat replacing
# an aurastat of the same name (Fanaticism: the party's attack rate and attack rating, the passive damage).
BASIC_AURA_DOFUNC = 65
ENCHANT_SHARE = {"caster": 1, "player": 2, "mercenary": 2, "revived": 10, "monster": 1}


def is_enchant(t: Tables, sid: int) -> bool:
    """A cast state PD2's srvdofunc 25 lays on the caster and its allies around it (ENCHANT_DOFUNC)."""
    r = t.skills.get(sid) or {}
    return (
        _int(r.get("srvdofunc", "")) == ENCHANT_DOFUNC and aura_kind(t, sid) == "ally"
    )


def enchant_share(raw: int, on: str) -> int:
    """An Enchant value as it lands on `on` (an ENCHANT_SHARE key): divided by 2 or 10, toward 0."""
    d = ENCHANT_SHARE[on]
    return -((-raw) // d) if raw < 0 else raw // d


# D2C_ElemTypes: item_elemskill's param per Skills.txt EType
ELEM_TYPES = {"fire": 1, "ltng": 2, "mag": 3, "cold": 4, "pois": 5}
# slots of each weapon set (items.EQUIP_SLOTS index); set 2's hands are the swap slots
HANDS = {1: (4, 5), 2: (11, 12)}
BODY = (1, 2, 3, 6, 7, 8, 9, 10)
SHIFTED = ("maxhp", "maxmana", "maxstamina")
# what a druid's spirit gives the character besides the stats a hit reads (summons.AURA_READS): the
# maximum life, mana or stamina its aura adds (Oak Sage's maxhp, D402.1)
SPIRIT_VITALS = frozenset(SHIFTED)
# skill-on-event / charges: the skill and level packed in the param. Encode 2's value is a % chance
# the game adds up by stat and param (one event per stat and param, D2Game 6FCF9470; D773.1), so it
# is summed like any stat; Encode 3's packs charges and max charges and is used item by item, so it is
# left out of the sums and listed per item (casts).
CAST = 2
CHARGES = 3
ENCODED = (CHARGES,)
# Ethereal base damage x num/den (vanilla 3/2 in D2MOO ITEMS_DecodeItemBitstreamComplete; PD2 5/4:
# wiki.projectdiablo2.com/wiki/General_Changes, and the PD2 armory's damage of all four recorded
# ethereal weapons, tests/test_sheet.py).
ETHEREAL_DAMAGE = (5, 4)
# PlrMode.txt codes of the attack modes a skill's Skills.txt `anim` can name (Units.cpp
# PLRMODE_ATTACK1/2, KICK, THROW, SPECIAL1-4); SQ counts when its seqtrans is not the cast mode.
ATTACK_ANIMS = ("A1", "A2", "KK", "TH", "S1", "S2", "S3", "S4")
ALWAYS_ATTACK_ANIMS = (
    "A1",
    "A2",
    "KK",
    "TH",
)  # the others of ATTACK_ANIMS need UseAttackRate (D707.13)
MAX_SKILL_SPEEDS = 12

SPEEDS = (
    ("fcr", "item_fastercastrate"),
    ("fhr", "item_fastergethitrate"),
    ("fbr", "item_fasterblockrate"),
    ("ias", "item_fasterattackrate"),
)
FIND = (("magic_find", "item_magicbonus"), ("gold_find", "item_goldbonus"))
DAMAGE_STATS = (
    "damagepercent",
    "item_maxdamage_percent",
    "item_mindamage_percent",
    "mindamage",
    "maxdamage",
    "secondary_mindamage",
    "secondary_maxdamage",
    "firemindam",
    "firemaxdam",
    "lightmindam",
    "lightmaxdam",
    "coldmindam",
    "coldmaxdam",
    "poisonmindam",
    "poisonmaxdam",
    "magicmindam",
    "magicmaxdam",
    "tohit",
    "item_tohit_percent",
    "item_crushingblow",
    "item_deadlystrike",
    "item_openwounds",
    "deep_wounds",
    "lifedrainmindam",
    "manadrainmindam",
    "passive_fire_mastery",
    "passive_ltng_mastery",
    "passive_cold_mastery",
    "passive_pois_mastery",
    "passive_fire_pierce",
    "passive_ltng_pierce",
    "passive_cold_pierce",
    "passive_pois_pierce",
    "passive_phys_pierce",
    "item_pierce",
    "attackrate",
    "item_crit_chance",
    "item_crit_multiplier",
    "item_ds_multiplier",
    "passive_critical_strike",
    "item_ignoretargetac",
    "item_fractionaltargetac",
)
# Words for the stats the sheet lists by name: the game's own string (ItemStatCost descstrpos) when
# the installed tables have it, else these (wording only; every number comes from the tables).
LABELS = {
    "damagepercent": "Enhanced damage % (skills)",
    "item_maxdamage_percent": "Enhanced max damage %",
    "item_mindamage_percent": "Enhanced min damage %",
    "mindamage": "Min damage",
    "maxdamage": "Max damage",
    "secondary_mindamage": "Min damage (two-handed)",
    "secondary_maxdamage": "Max damage (two-handed)",
    "firemindam": "Fire damage (min)",
    "firemaxdam": "Fire damage (max)",
    "lightmindam": "Lightning damage (min)",
    "lightmaxdam": "Lightning damage (max)",
    "coldmindam": "Cold damage (min)",
    "coldmaxdam": "Cold damage (max)",
    "poisonmindam": "Poison damage (min)",
    "poisonmaxdam": "Poison damage (max)",
    "magicmindam": "Magic damage (min)",
    "magicmaxdam": "Magic damage (max)",
    "tohit": "Attack rating (flat)",
    "item_tohit_percent": "Attack rating %",
    "item_crushingblow": "Crushing blow %",
    "item_deadlystrike": "Deadly strike %",
    "item_openwounds": "Open wounds %",
    "deep_wounds": "Open wounds damage",
    "lifedrainmindam": "Life stolen per hit %",
    "manadrainmindam": "Mana stolen per hit %",
    "passive_fire_mastery": "Fire skill damage %",
    "passive_ltng_mastery": "Lightning skill damage %",
    "passive_cold_mastery": "Cold skill damage %",
    "passive_pois_mastery": "Poison skill damage %",
    "passive_fire_pierce": "Enemy fire resistance -%",
    "passive_ltng_pierce": "Enemy lightning resistance -%",
    "passive_cold_pierce": "Enemy cold resistance -%",
    "passive_pois_pierce": "Enemy poison resistance -%",
    "passive_phys_pierce": "Enemy physical resistance -%",
    "item_pierce": "Pierce %",
    "attackrate": "Attack speed (skills)",
    "item_crit_chance": "Critical strike %",
    "item_crit_multiplier": "Critical damage %",
    "item_ds_multiplier": "Deadly strike damage %",
    "passive_critical_strike": "Critical strike % (skill)",
    "item_ignoretargetac": "Ignores target defense",
    "item_fractionaltargetac": "Target defense -%",
    "damageresist": "Physical damage reduced %",
    "normal_damage_reduction": "Physical damage reduced by",
    "magic_damage_reduction": "Magic damage reduced by",
    "magicresist": "Magic resistance %",
    "curse_resistance": "Curse resistance %",
    "item_absorbfire": "Fire absorb",
    "item_absorbcold": "Cold absorb",
    "item_absorblight": "Lightning absorb",
    "item_absorbmagic": "Magic absorb",
    "toblock": "Block % (items)",
    "item_poisonlengthresist": "Poison length reduced %",
    "hpregen": "Replenish life",
    "manarecoverybonus": "Mana regeneration %",
    "item_attackertakesdamage": "Attacker takes damage",
    "item_maxhp_percent": "max life",
    "item_maxmana_percent": "max mana",
    "skill_passive_staminapercent": "max stamina (skill)",
    "skill_staminapercent": "max stamina (aura)",
}


def label(t: Tables, stat: str) -> str:
    sd = t.stat(stat)
    text = clean(t.strings.get(sd.descstrpos, "")) if sd and sd.descstrpos else ""
    words = [
        w
        for w in text.replace("%d", "").replace("%%", "%").split()
        if w not in ("+", "-")
    ]
    if words and words[0].lower() == "to":
        words = words[1:]
    text = " ".join(words)
    if text and sd.descfunc in (2, 4, 5, 7, 8, 10, 20) and "%" not in text:
        text += " %"  # a percent line (tooltip.py); PD2 gives damageresist and the flat reduction one string
    if text:
        return text[:1].upper() + text[1:]
    if stat in LABELS:
        return LABELS[stat]
    return (
        stat.replace("item_", "").replace("_perlevel", " per level").replace("_", " ")
    )


DEFENSE_STATS = (
    "damageresist",
    "normal_damage_reduction",
    "magic_damage_reduction",
    "magicresist",
    "curse_resistance",
    "item_absorbfire",
    "item_absorbcold",
    "item_absorblight",
    "item_absorbmagic",
    "toblock",
    "item_poisonlengthresist",
    "hpregen",
    "manarecoverybonus",
    "item_attackertakesdamage",
)


class SheetError(ValueError):
    pass


@dataclass
class Part:
    source: str  # "base", item/skill/set name...
    kind: str  # base | item | charm | socket | set | skill | aura | quest | op
    stat: str
    param: int
    raw: int  # in the game's units (<< ValShift)
    origin: int = 0  # the one item (or socketed item) it came from, 0 for anything else: tells two items of one name apart


@dataclass
class Worn:
    item: Item
    slot: str  # "head", "right hand", "charm"...
    name: str
    active: bool = True
    reason: str = ""


@dataclass
class Ctx:
    t: Tables
    level: int
    class_id: int
    base: dict = field(default_factory=dict)  # (stat, 0) -> raw, the save's attributes
    parts: list = field(default_factory=list)  # every Part from attached lists
    sums: dict = field(default_factory=dict)  # (stat, param) -> raw summed over parts
    ops: dict = field(
        default_factory=dict
    )  # target stat -> [(source stat, op, param, base)]
    memo: dict = field(default_factory=dict)
    op_parts: dict = field(default_factory=dict)  # target stat -> [(label, raw)]
    left_out: list = field(default_factory=list)
    player: bool = True  # ops 8/9 are player-only (D2StatList.cpp)
    # the auras on the character's summoned monsters (D346.1, summons.pet_auras): the mercenary's, the
    # party's and the character's own, [{id, skill, level, who, parts}]; the spirits asked for by name
    summon_auras: list = field(default_factory=list)
    spirits: list = field(default_factory=list)
    no_spirits: bool = False  # the `auras` option said "no spirit" (D375.1)
    # the Skills.txt ids on the save's left and right buttons for the weapon set worked out, None
    # when there is no save header to read (shadows.skill_hits: the Shadow Warrior's copies, D372.3)
    buttons: tuple | None = None
    # the Skills.txt ids of the character's own auras and buffs counted as running (Options.auras):
    # the Shadow Warrior casts the buffs its owner has running (shadows.own_buffs, D415.3)
    running: tuple = ()
    base_label: str = "base (the save)"
    # a mercenary's MonStats class id (Hireling.txt Class, D1257.1), for the class part of its requirement test (D782.1)
    mon_class: int = -1
    lean: bool = False  # Options.lean: entries without their sources (D894.1)
    charstat: tuple | None = (
        None  # (class_id, its CharStats.txt row), kept for total(): one look-up a sheet (D976.7)
    )


# ---------------------------------------------------------------- the stat list arithmetic
def _op_table(t: Tables) -> dict:
    """target stat -> [(source stat, op, op param, op base)] from ItemStatCost.txt, in file order."""
    key = "_sheet_ops"
    if key in t._extra:
        return t._extra[key]
    out: dict[str, list] = {}
    for r in t.extra("ItemStatCost.txt"):
        op = _int(r.get("op", ""))
        if not op:
            continue
        for i in (1, 2, 3):
            tgt = r.get(f"op stat{i}", "").strip()
            if tgt:
                out.setdefault(tgt, []).append(
                    (
                        r.get("Stat", "").strip(),
                        op,
                        _int(r.get("op param", "")),
                        r.get("op base", "").strip(),
                    )
                )
    t._extra[key] = out
    return out


def _shift(t: Tables, stat: str) -> int:
    sd = t.stat(stat)
    return sd.val_shift if sd else 0


def _div(a: int, c: int) -> int:
    """a / c truncated toward zero, as C does."""
    q = abs(a) // abs(c)
    return q if (a >= 0) == (c > 0) else -q


def _ratio(a: int, b: int, c: int) -> int:
    """DATATBLS_ApplyRatio (D2Common 6FD511E0) and the percent helpers that inline it (brain
    ratio-and-percentage-shortcuts-for-big-values, D653.10): a x b / c, truncated toward zero, 0
    when c is 0; but a value a above 1048576 with c at most a / 16 is divided first, (a / c) x b,
    and a multiplier b above 65536 (a at most 1048576) with c at most b / 16 gives a x (b / c)."""
    if not c:
        return 0
    if a > 1048576:
        if c <= a // 16:
            return _div(a, c) * b
    elif b > 65536 and c <= b // 16:
        return a * _div(b, c)
    return _div(a * b, c)


def _sum(ctx: Ctx, stat: str, param: int = 0) -> int:
    return ctx.base.get((stat, param), 0) + ctx.sums.get((stat, param), 0)


def _op_base(ctx: Ctx, op: int, op_base: str) -> int:
    """The base value b of ops 2-5 (b x source >> op param): the unit's level for ops 2/3 on "level",
    else the op base stat's total, shifted down by its ValShift."""
    if op in (2, 3) and op_base == "level":
        return ctx.level
    sh = _shift(ctx.t, op_base)
    raw_b = total(ctx, op_base)
    # a mercenary's or shadow's list here holds no level stat (merc_base: the keys
    # MONSTERAI_UpdateMercStatsAndSkills sets): its own level is the unit's level stat
    if not raw_b and op_base == "level":
        raw_b = ctx.level << sh
    return raw_b >> sh


def total(ctx: Ctx, stat: str, param: int = 0) -> int:
    """sub_6FDB5830 for a player: base list + attached lists, then the ops onto this stat."""
    k = (stat, param)
    if k in ctx.memo:
        return ctx.memo[k]
    ctx.memo[k] = 0  # a loop of ops reads 0, as an unfinished value
    acc = _sum(ctx, stat, param)
    if param:
        ctx.memo[k] = acc
        return acc
    prev = acc
    parts = []
    kept = ctx.charstat
    if kept is None or kept[0] != ctx.class_id:
        kept = ctx.charstat = (ctx.class_id, ctx.t.charstat(ctx.class_id))
    cs = kept[1]
    for src, op, op_param, op_base in ctx.ops.get(stat, ()):
        add = 0
        if op in (1, 11):
            if prev:
                add = _ratio(prev, total(ctx, src), 100)
        elif op in (2, 3, 4, 5):
            b = _op_base(ctx, op, op_base)
            if b > 0:
                v = (b * total(ctx, src)) >> op_param
                add = v if op in (2, 4) else _ratio(prev, v, 100)
        elif op in (6, 7):
            if total(ctx, src):
                ctx.left_out.append(
                    f"{stat} from {src}: by time of day (not in a save)"
                )
        elif op in (8, 9) and not ctx.player:
            pass  # D2StatList.cpp sub_6FDB5830: energy/vitality give mana/life to players only
        elif op == 8:
            bonus = total(ctx, src) - ctx.base.get((src, 0), 0)
            add = bonus * _int(cs.get("ManaPerMagic", "")) << 6
        elif op == 9:
            bonus = total(ctx, src) - ctx.base.get((src, 0), 0)
            col = "StaminaPerVitality" if stat == "maxstamina" else "LifePerVitality"
            add = bonus * _int(cs.get(col, "")) << 6
        if add:
            acc += add
            parts.append((src, op, add))
    ctx.op_parts[stat] = parts
    ctx.memo[k] = acc
    return acc


def display(ctx: Ctx, stat: str, raw: int) -> int | float:
    s = _shift(ctx.t, stat)
    if not s:
        return raw
    v = raw / (1 << s)
    return int(v) if v == int(v) else round(v, 2)


# ---------------------------------------------------------------- what counts
def _slot_name(it: Item) -> str:
    loc = it.location
    return EQUIP_SLOTS[loc] if 0 <= loc < len(EQUIP_SLOTS) else f"slot {loc}"


def main_weapon(t: Tables, worn) -> tuple[Worn | None, Worn | None]:
    """The main weapon (D2Common 10061) and the other hand's weapon after a load (D885.1, D883.1): the save's
    first-listed working weapon (weap) in body location 4 or 5, a throwing potion (tpot) only when no other
    weapon is there (10138 lets a later weapon take a tpot's place). `worn` keeps the save's item order (gather).
    "Working" is `active`: a broken weapon (11006, flag 0x100) is left out, and so is one the Sheet finds failing
    its requirements (flag 0x4000). Not settled (D883.1): whether 0x4000 is kept in the .d2s or sent to the
    client, so the client may keep a first weapon that fails only through the other hand's stats; the Sheet
    follows the server here."""
    weapons = [
        w
        for w in worn
        if w.active
        and w.slot in ("right hand", "left hand")
        and t.is_type(w.item.code, "weap")
    ]
    main = next(
        (w for w in weapons if not t.is_type(w.item.code, "tpot")),
        weapons[0] if weapons else None,
    )
    return main, next((w for w in weapons if w is not main), None)


# What the sheet works out of one item alone (its name, requirements and stat parts; the character's scroll), kept
# by the object while an upgrade-finder call measures its options (upgrades.advise), which changes none (D976.7)
_KEPT: contextvars.ContextVar = contextvars.ContextVar(
    "pd2save_sheet_kept", default=None
)


@contextlib.contextmanager
def items_kept():
    """Within: what the sheet works out of one item alone is kept by the item (D976.7), for a caller that
    changes no item while inside."""
    tok = _KEPT.set({})
    try:
        yield
    finally:
        _KEPT.reset(tok)


def _kept(what: str, t: Tables, it, extra, make):
    """make(), or what it gave for this item before inside items_kept (the entry holds t and it, so their ids
    stay theirs); the answer is read, never changed, by the callers."""
    memo = _KEPT.get()
    if memo is None:
        return make()
    key = (what, id(t), id(it), extra)
    hit = memo.get(key)
    if hit is None:
        hit = memo[key] = (t, it, make())
    return hit[2]


def _item_name(t: Tables, it: Item) -> str:
    return _kept("name", t, it, None, lambda: it.name(t))


def _unidentified(it: Item) -> bool:
    """Unidentified non-compact item: gives no stats and cannot be used until identified."""
    return not it.compact and not it.flag(FLAG_IDENTIFIED)


def _broken(it: Item) -> bool:
    """Broken as the game takes it (D2Common #11006): the saved broken flag, or no durability left of a max above 0."""
    return bool(
        it.flag(FLAG_BROKEN)
        or (it.durability and it.durability[1] > 0 and it.durability[0] <= 0)
    )


OTHER_SET = "other weapon set"  # why a swap weapon is not counted: by choice, not a fault (review.py)


def gather(t: Tables, items: list[Item], weapon_set: int) -> list[Worn]:
    """Worn items of the weapon set and inventory charms (requirements are checked later)."""
    hands = HANDS[weapon_set]
    other = HANDS[2 if weapon_set == 1 else 1]
    out = []
    for it in items:
        if it.mode == MODE_EQUIPPED:
            loc = it.location
            if loc in BODY or loc in hands:
                slot = _slot_name(it)
                if weapon_set == 2 and loc in hands:
                    slot = "right hand" if loc == 11 else "left hand"
                w = Worn(it, slot, _item_name(t, it))
            elif loc in other:
                w = Worn(
                    it,
                    _slot_name(it)
                    if weapon_set == 1
                    else ("right hand (set I)" if loc == 4 else "left hand (set I)"),
                    _item_name(t, it),
                    False,
                    OTHER_SET,
                )
            else:
                continue
        elif (
            it.mode == MODE_STORED
            and it.page == PAGE_INVENTORY
            and t.is_type(it.code, "char")
        ):
            w = Worn(it, "charm", _item_name(t, it))
            why = _charm_inactive(t, it, items)
            if why:
                w.active, w.reason = False, why
        else:
            continue
        if w.active and _unidentified(it):
            w.active, w.reason = False, "not identified"
        if w.active and _broken(it):
            w.active, w.reason = False, "broken"
        out.append(w)
    return out


# PD2's charm-active test (ProjectDiablo 103819E0, build d966904eb5022c2e; brain entry
# charms-work-only-in-lower-inventory-rows, D495.1): a charm on the inventory page counts only
# when its grid row (the saved y, 0 = top) is above 3, i.e. the bottom four of the 8 rows.
CHARM_FIRST_ROW = 4
UNIQUE = 7  # item quality "unique", as the save keeps it (D2Common's ITEMQUAL_UNIQUE)


def _in_charm_rows(it: Item) -> bool:
    return (
        it.mode == MODE_STORED and it.page == PAGE_INVENTORY and it.y >= CHARM_FIRST_ROW
    )


def _charm_inactive(t: Tables, it: Item, items: list[Item]) -> str:
    """Why an inventory charm gives nothing (PD2's test, D495.1), or "" when it counts."""
    if t.is_type(it.code, "chap"):
        # a PVP Charm is tested instead for its owner being in a PVP area (1037C820): a save
        # holds no area, so the sheet is never in one
        return "a PVP Charm counts only in the PVP areas"
    if not _in_charm_rows(it):
        return "not in the bottom four inventory rows"
    if (
        it.quality == UNIQUE
        and it.unique_id >= 0
        and any(
            o is not it
            and o.quality == UNIQUE
            and o.unique_id == it.unique_id
            and _in_charm_rows(o)
            for o in items
        )
    ):
        # every copy sees the other, so none of them counts
        return "another copy of this unique charm is in the bottom inventory rows"
    return ""


def _own_lists(t: Tables, w: Worn) -> list[tuple[str, str, list[dict]]]:
    """(label, kind, stats) of one counted item: its own lists and what its sockets add."""
    it = w.item
    bonus_ids = {id(s) for lst in it.set_bonus_stats for s in lst}
    own = [s for s in it.stats if id(s) not in bonus_ids]
    kind = "charm" if w.slot == "charm" else "item"
    out = [(w.name, kind, own)]
    if it.children:
        d = t.item(it.code)
        weapon = t.is_type(it.code, "weap")
        for ch in it.children:
            if ch.code and ch.code.strip() in t.gems:
                st = _gem_stats(t, ch.code, d.gemapplytype if d else 0, d, weapon)
            else:
                st = ch.stats
            out.append((f"{_item_name(t, ch)} socketed in {w.name}", "socket", st))
    return out


def _gem_stats(t: Tables, code: str, apply_type: int, d, weapon: bool) -> list[dict]:
    """tooltip.gem_stats, kept per Tables (a pure answer of the tables, asked for every socket of every sheet,
    D894.3); a copy goes out."""
    from .tooltip import gem_stats

    memo = t._extra.setdefault("_sheet_gem_stats", {})
    key = (code.strip(), apply_type, d.code if d else None, weapon)
    if key not in memo:
        memo[key] = gem_stats(t, code, apply_type, d, weapon)
    return copied(memo[key])


def item_defense(
    t: Tables, w: Worn, worn: list[Worn] | tuple[Worn, ...] = ()
) -> dict | None:
    """One worn item's defense as its tooltip shows it: the saved base defense, plus its enhanced
    defense applied to that base (op 13 on the item, D2StatList.cpp), plus its flat defense (own
    lists, sockets, and active partial-set bonus lists when `worn` is given). None for an item with neither."""
    lists = [st for _l, _k, st in _own_lists(t, w)] + item_set_lists(t, w, worn)
    ed = sum(
        x["value"] for st in lists for x in st if x["stat"] == "item_armor_percent"
    )
    flat = sum(x["value"] for st in lists for x in st if x["stat"] == "armorclass")
    if w.item.defense is None and not flat:
        return None
    base = w.item.defense or 0
    up = _ratio(base, ed, 100)
    return {
        "base": base,
        "enhanced": ed,
        "from_enhanced": up,
        "flat": flat,
        "total": base + up + flat,
    }


def weapon_damage(
    t: Tables, w: Worn, worn: list[Worn] | tuple[Worn, ...] = ()
) -> dict | None:
    """One weapon's own damage per way of using it: one_handed / two_handed / throw, each [min, max] =
    base (reduced when low quality, raised when ethereal: items.weapon_base) + base x enhanced
    damage / 100 (truncated) + the item's flat damage (own lists, sockets, and
    active partial-set bonus lists when `worn` is given). As op 13 gives it (brain
    stat-total-itemstatcost-ops-1-to-13, D707.4) the max end takes item_maxdamage_percent and the min
    end item_mindamage_percent; the tooltip shows one "Enhanced Damage" (item_maxdamage_percent), so a
    min that differs is reported. Per-level damage is a character stat (op 4), not on the tooltip range.
    None for an item that is not a weapon."""
    d = t.item(w.item.code)
    if d is None or not t.is_type(w.item.code, "weap"):
        return None
    agg: dict[str, int] = {}
    for st in [st for _l, _k, st in _own_lists(t, w)] + item_set_lists(t, w, worn):
        for x in st:
            if not x.get("param"):
                agg[x["stat"]] = agg.get(x["stat"], 0) + x["value"]
    eth = bool(w.item.flag(FLAG_ETHEREAL))
    ed = agg.get("item_maxdamage_percent", 0)
    ed_min = agg.get("item_mindamage_percent", 0)
    out: dict = {"ethereal": eth, "enhanced_damage": ed}
    if ed_min != ed:
        out["min_enhanced_damage"] = ed_min
    base, ranges = {}, {}
    for key, lo, hi, flo, fhi in (
        ("one_handed", d.mindam, d.maxdam, "mindamage", "maxdamage"),
        (
            "two_handed",
            d.twohandmindam,
            d.twohandmaxdam,
            "secondary_mindamage",
            "secondary_maxdamage",
        ),
        (
            "throw",
            d.minmisdam,
            d.maxmisdam,
            "item_throw_mindamage",
            "item_throw_maxdamage",
        ),
    ):
        if not hi:
            continue
        blo, bhi = weapon_base(lo, hi, ethereal=eth, inferior=w.item.quality == 1)
        base[key] = [blo, bhi]
        ranges[key] = [
            blo + _ratio(blo, ed_min, 100) + agg.get(flo, 0),
            bhi + _ratio(bhi, ed, 100) + agg.get(fhi, 0),
        ]
    if not ranges:
        return None
    out["base"] = base
    out.update(ranges)
    return out


def _set_rows(t: Tables) -> dict:
    """SetItems row -> (set key, position of the item in its set) and set key -> item count;
    the position counts the set's rows in file order (DATATBLS: nSetItems)."""
    key = "_sheet_sets"
    if key in t._extra:
        return t._extra[key]
    pos, counts = {}, {}
    for i, r in enumerate(t.sets):
        s = r.get("set", "").strip()
        if not s:
            continue
        pos[i] = (s, counts.get(s, 0))
        counts[s] = counts.get(s, 0) + 1
    t._extra[key] = (pos, counts)
    return pos, counts


def item_set_lists(
    t: Tables, w: Worn | None, worn: list[Worn] | tuple[Worn, ...] = ()
) -> list[list[dict]]:
    """Active partial-set bonus lists of one worn set item `w` given all `worn` items, using the
    SetItems.txt `add func` rules (D2Common Items.cpp sub_6FDA4380)."""
    if (
        w is None
        or not worn
        or not w.active
        or w.slot == "charm"
        or w.item.quality != 5
        or not w.item.set_bonus_stats
    ):
        return []
    pos, _counts = _set_rows(t)
    if w.item.set_id not in pos:
        return []
    skey, mine = pos[w.item.set_id]
    mask = 0
    for o in worn:
        if (
            o.active
            and o.slot != "charm"
            and o.item.quality == 5
            and o.item.set_id in pos
        ):
            oskey, opos = pos[o.item.set_id]
            if oskey == skey:
                mask |= 1 << opos
    row = t.sets[w.item.set_id]
    func = _int(row.get("add func", ""))
    on: set[int] = set()
    if func == 2:
        n = bin(mask).count("1")
        on = set(range(n - 1))
    elif func == 1:
        for i in range(6):
            if i != mine and mask & (1 << i):
                on.add(i - 1 if i > mine else i)
    elif (
        func == 0
    ):  # no add func: every saved list is always on (D2MOO ItemMods.cpp PROPMODE_SET)
        on = set(w.item.set_bonus_slots)
    return [
        lst
        for slot, lst in zip(w.item.set_bonus_slots, w.item.set_bonus_stats)
        if slot in on
    ]


def _set_entries(t: Tables, worn: list[Worn]) -> list[tuple[str, str, list[dict], int]]:
    """Like set_lists, with each entry's `origin` (`id(w.item)` for a set item's own partial-set
    bonus lists, 0 for Sets.txt partial/full bonuses and notes)."""
    pos, counts = _set_rows(t)
    active = [
        w
        for w in worn
        if w.active
        and w.slot != "charm"
        and w.item.quality == 5
        and w.item.set_id in pos
    ]
    by_set: dict[str, list[Worn]] = {}
    for w in active:
        by_set.setdefault(pos[w.item.set_id][0], []).append(w)
    out = []
    for skey, members in by_set.items():
        mask = 0
        for w in members:
            mask |= 1 << pos[w.item.set_id][1]
        n = bin(mask).count("1")
        for w in members:
            for lst in item_set_lists(t, w, worn):
                out.append((f"{w.name}: set bonus", "set", lst, id(w.item)))
        srow = next(
            (r for r in t.extra("Sets.txt") if r.get("index", "").strip() == skey), None
        )
        if not srow:
            continue
        name = clean(t.strings.get(skey, skey))
        size = counts.get(skey, 0)
        stats: list[dict] = []
        ranged = False
        k = min(n, size - 1)
        for i in range(2 * max(k - 1, 0)):
            num, ab = 2 + i // 2, "ab"[i % 2]
            stats += _prop(
                t,
                srow,
                f"PCode{num}{ab}",
                f"PParam{num}{ab}",
                f"PMin{num}{ab}",
                f"PMax{num}{ab}",
            )
            ranged |= _ranged(srow, f"PMin{num}{ab}", f"PMax{num}{ab}")
        if stats:
            out.append((f"{name} ({n} items)", "set", stats, 0))
        if n >= size > 0:
            full: list[dict] = []
            for i in range(1, 9):
                full += _prop(
                    t, srow, f"FCode{i}", f"FParam{i}", f"FMin{i}", f"FMax{i}"
                )
                ranged |= _ranged(srow, f"FMin{i}", f"FMax{i}")
            if full:
                out.append((f"{name} (full set)", "set", full, 0))
        if ranged:
            out.append(
                (f"{name}: a ranged set bonus counts at its minimum", "note", [], 0)
            )
    return out


def set_lists(t: Tables, worn: list[Worn]) -> list[tuple[str, str, list[dict]]]:
    """The set bonus lists that are on: each set item's own lists, then each set's partial and
    full bonuses (Sets.txt), once per set."""
    return [(label, kind, st) for label, kind, st, _origin in _set_entries(t, worn)]


def _prop(t: Tables, row: dict, code: str, par: str, lo: str, hi: str) -> list[dict]:
    c = row.get(code, "").strip()
    if not c:
        return []
    p = row.get(par, "").strip()
    param = _int(p) if p.lstrip("-").isdigit() else _skill_param(t, p)
    return property_stats(t, c, param, _int(row.get(lo, "")), _int(row.get(hi, "")))


def _skill_param(t: Tables, name: str) -> int:
    n = name.strip().lower()
    for sid, r in t.skills.items():
        if r.get("skill", "").strip().lower() == n:
            return sid
    return 0


def _ranged(row: dict, lo: str, hi: str) -> bool:
    return row.get(lo, "").strip() != row.get(hi, "").strip() and bool(
        row.get(hi, "").strip()
    )


# ---------------------------------------------------------------- skills
def _skill_tab(t: Tables, sid: int) -> int:
    return _int(t.skill_desc(sid).get("SkillPage", ""))


def skill_levels(
    t: Tables, ctx: Ctx, class_id: int, hard: dict[int, int]
) -> dict[int, dict]:
    """sid -> {hard, bonus, level, parts} for every skill the character has (class skills with a
    hard point or an item's +skill, other skills an item's +skill gives)."""
    code = CLASS_CODES[class_id]
    allsk = total(ctx, "item_allskills")
    cls = total(ctx, "item_addclassskills", class_id)
    out = {}
    oskills = {
        p for (s, p) in ctx.sums if s == "item_nonclassskill" and ctx.sums[(s, p)] > 0
    }
    for sid in set(hard) | oskills:
        r = t.skills.get(sid)
        if r is None:
            continue
        h = hard.get(sid, 0)
        osk = total(ctx, "item_nonclassskill", sid)
        if h <= 0 and osk <= 0:
            continue
        parts = []
        if allsk:
            parts.append(("all skills", allsk))
        own_class = r.get("charclass", "").strip() == code
        if own_class:
            if cls:
                parts.append((f"{CLASSES[class_id]} skills", cls))
            page = _skill_tab(t, sid)
            if page:
                tab = total(ctx, "item_addskill_tab", page + 8 * class_id - 1)
                if tab:
                    parts.append(("skill tab", tab))
            if osk:
                parts.append(("+skill (at most 3 on a class skill)", min(osk, 3)))
        elif osk:
            parts.append(("+skill from items", osk))
        et = ELEM_TYPES.get(r.get("EType", "").strip())
        if et:
            el = total(ctx, "item_elemskill", et)
            if el:
                parts.append((f"{r.get('EType', '').strip()} skills", el))
        single = total(ctx, "item_singleskill", sid)
        if single:
            parts.append(("+to this skill", single))
        bonus = sum(v for _, v in parts)
        level = max(0, min(h + bonus, t.max_level()))
        out[sid] = {"hard": h, "bonus": bonus, "level": level, "parts": parts}
    return out


def _calc(
    calc: SkillCalc, sid: int, col: str, level: int, ctx: Ctx, label: str
) -> int | None:
    try:
        return calc.formula(sid, col, level)
    except (Unevaluable, ZeroDivisionError) as e:
        ctx.left_out.append(f"{label}: {e}")
        return None


def passive_parts(t: Tables, ctx: Ctx, levels: dict, hard: dict) -> list[Part]:
    calc = SkillCalc(t, hard)
    out = []
    for sid, lv in sorted(levels.items()):
        r = t.skills[sid]
        if not r.get("passivestate", "").strip() or lv["level"] <= 0:
            continue
        itype = r.get("passiveitype", "").strip()
        name = t.skill_name(sid)
        for i in range(1, 6):
            stat = r.get(f"passivestat{i}", "").strip()
            if not stat:
                break
            v = _calc(calc, sid, f"passivecalc{i}", lv["level"], ctx, f"{name} {stat}")
            if v:
                label = f"{name} (level {lv['level']}, passive)" + (
                    f", with {_itype_name(t, itype)}" if itype else ""
                )
                out.append(
                    Part(
                        label, "skill", stat, _itype_param(t, itype) if itype else 0, v
                    )
                )
    return out


def _armor_row(t: Tables, code: str) -> dict:
    key = "_sheet_armor"
    if key not in t._extra:
        t._extra[key] = {r.get("code", "").strip(): r for r in t.extra("Armor.txt")}
    return t._extra[key].get(code.strip(), {})


def _itype_param(t: Tables, code: str) -> int:
    for i, (c, _r) in enumerate(t.type_row.items()):
        if c == code:
            return i
    return -1


def _itype_name(t: Tables, code: str) -> str:
    r = t.type_row.get(code, {})
    return (r.get("ItemType", "") or code).strip().lower() + "s"


def aura_kind(t: Tables, sid: int) -> str:
    """'ally' (an aura or cast state that reaches the caster), 'enemy', 'buff' (a cast state with
    no aura filter: Battle Orders, Shout, Fade) or '' (not an aura or buff, or no stats)."""
    r = t.skills.get(sid) or {}
    is_aura = r.get("aura", "").strip() == "1"
    if not is_aura and not r.get("aurastate", "").strip():
        return ""
    if r.get("summon", "").strip() or r.get("pettype", "").strip():
        return ""  # its state goes on the summoned monster, not the caster
    has = any(r.get(f"aurastat{i}", "").strip() for i in range(1, 7)) or (
        is_aura and any(r.get(f"passivestat{i}", "").strip() for i in range(1, 6))
    )
    if not has:
        return ""
    f = _int(r.get("aurafilter", ""))
    if f & AURAFILTER_IGNALLY:
        return "enemy"
    if r.get("aura", "").strip() == "1":
        return "ally" if f & AURAFILTER_FINDALLY else "enemy"
    return "buff" if not f else ("ally" if f & AURAFILTER_FINDALLY else "enemy")


# the stats of a buff that put damage on the caster's own hits (the damage fill reads them on any attacker:
# brain venom-poison-on-any-attacker)
HIT_DAMAGE_STATS = frozenset(
    (
        "poisonmindam",
        "poisonmaxdam",
        "firemindam",
        "firemaxdam",
        "lightmindam",
        "lightmaxdam",
        "coldmindam",
        "coldmaxdam",
        "magicmindam",
        "magicmaxdam",
    )
)


def hit_buffs(t: Tables, class_id: int) -> list[int]:
    """The class's buffs (aura_kind "buff": a cast state on the caster alone) whose aurastats are damage
    on its hits: in S14 Venom and Fire Claws (D897.5). Options.hit_buffs counts them as running."""
    code = CLASS_CODES[class_id] if 0 <= class_id < len(CLASS_CODES) else None
    return [
        sid
        for sid, r in sorted(t.skills.items())
        if (r.get("charclass") or "").strip() == code
        and aura_kind(t, sid) == "buff"
        and HIT_DAMAGE_STATS
        & {(r.get(f"aurastat{i}") or "").strip() for i in range(1, 7)}
    ]


def aura_parts(
    t: Tables, ctx: Ctx, sid: int, level: int, hard: dict, label: str
) -> list[Part]:
    """What a running aura or buff gives the caster (module docstring)."""
    r = t.skills[sid]
    calc = SkillCalc(t, hard)
    is_aura = r.get("aura", "").strip() == "1"
    cols = [(f"aurastat{i}", f"aurastatcalc{i}") for i in range(1, 7)]
    passive = [
        (f"passivestat{i}", f"passivecalc{i}")
        for i in range(1, 6)
        if r.get(f"passivestat{i}", "").strip()
    ]
    has_state = bool(r.get("passivestate", "").strip())
    if is_aura and _int(r.get("srvdofunc", "")) == BASIC_AURA_DOFUNC:
        # the caster's own copy: its aurastats, then its passivestats set on the same list, so a passivestat
        # replaces an aurastat of the same name (BASIC_AURA_DOFUNC); with a passivestate those are passive_parts'
        mine = {r[sc].strip() for sc, _cc in passive}
        cols = [c for c in cols if r.get(c[0], "").strip() not in mine] + (
            [] if has_state else passive
        )
    elif is_aura and not has_state and passive:
        cols = passive
    out = []
    for sc, cc in cols:
        stat = r.get(sc, "").strip()
        if not stat:
            continue
        if stat in ("hitpoints", "mana", "stamina", "bonearmor", "bonearmormax"):
            continue  # current values and absorb pools, not a stat the sheet shows
        v = _calc(calc, sid, cc, level, ctx, f"{label} {stat}")
        if v:
            out.append(Part(label, "aura", stat, 0, v))
    return out


# ---------------------------------------------------------------- the sheet
def _add_list(
    t: Tables, ctx: Ctx, label: str, kind: str, stats: list[dict], origin: int = 0
) -> None:
    ctx.parts.extend(_list_parts(t, label, kind, stats, origin))


def _list_parts(
    t: Tables, label: str, kind: str, stats: list[dict], origin: int = 0
) -> list[Part]:
    out = []
    for s in stats:
        sd = t.stat(s.get("stat", ""))
        if sd is None or sd.encode in ENCODED:
            continue
        p = int(s.get("param") or 0)
        out.append(
            Part(label, kind, sd.name, p, int(s["value"]) << sd.val_shift, origin)
        )
    return out


def _own_parts(t: Tables, w: Worn) -> list[Part]:
    """The Parts of one counted item's own lists and sockets (_own_lists), kept by the item (D976.7)."""

    def make() -> list[Part]:
        owners = [
            w.item,
            *w.item.children,
        ]  # _own_lists: the item's own list, then one per socket, in that order
        out = []
        for n, (label, kind, st) in enumerate(_own_lists(t, w)):
            origin = id(owners[n]) if n < len(owners) else 0
            out.extend(_list_parts(t, label, kind, st, origin))
        return out

    return _kept("parts", t, w.item, (w.name, w.slot == "charm"), make)


def casts(t: Tables, ctx: Ctx, worn: list[Worn]) -> tuple[list[dict], list[dict]]:
    """The chances to cast a skill on an event, one per stat and param with the chance summed over
    the counted items (the game's one event per stat and param, D2Game 6FCF9470, with the chance read
    as the unit's stat at that param, 6FCCDDC0; D773.1), and the charged skills, one per item."""
    from .tooltip import stat_line

    cast = []
    seen: dict[tuple[str, int], dict] = {}
    for p in ctx.parts:
        sd = t.stat(p.stat)
        if sd is None or sd.encode != CAST:
            continue
        e = seen.get((p.stat, p.param))
        if e is None:
            e = seen[(p.stat, p.param)] = {
                "stat": p.stat,
                "param": p.param,
                "skill": t.skill_name(p.param >> 6),
                "level": p.param & 0x3F,
                "from": {},
            }
            cast.append(e)
        e["from"][p.source] = e["from"].get(p.source, 0) + p.raw
    for e in cast:
        e["value"] = total(ctx, e["stat"], e["param"])
        e["text"] = clean(stat_line(t, t.stat(e["stat"]), e["value"], e["param"]) or "")
        e["from"] = [{"from": a, "value": b} for a, b in e["from"].items()]
    charges = []
    lists = [x for w in worn if w.active for x in _own_lists(t, w)] + set_lists(t, worn)
    for label, kind, st in lists:
        if kind == "note":
            continue
        for s in st:
            sd = t.stat(s.get("stat", ""))
            if sd is None or sd.encode != CHARGES:
                continue
            p, v = int(s.get("param") or 0), int(s["value"])
            charges.append(
                {
                    "from": label,
                    "skill": t.skill_name(p >> 6),
                    "level": p & 0x3F,
                    "charges": v & 0xFF,
                    "max_charges": v >> 8,
                    "text": clean(stat_line(t, sd, v, p) or ""),
                }
            )
    return [e for e in cast if e["value"]], charges


def _rebuild(ctx: Ctx) -> None:
    ctx.sums = {}
    for p in ctx.parts:
        k = (p.stat, p.param)
        ctx.sums[k] = ctx.sums.get(k, 0) + p.raw
    ctx.memo = {}
    ctx.op_parts = {}


# PD2's class test in the requirement check (ProjectDiablo 1036E890, brain class-items-mercenaries-may-use):
# {mercenary MonStats class id: the classes whose items it may use}; a player only its own class's items.
_MERC_CLASS_ITEMS = {
    int(k): tuple(v)
    for k, v in _brain("class-items-mercenaries-may-use", "merc_class_items").items()
}


def _a(word: str) -> str:
    return f"{'an' if word and word[0].lower() in 'aeiou' else 'a'} {word}"


def _class_ok(t: Tables, ctx: Ctx, it: Item) -> str:
    """The class part of the requirement check (D2Common 6FD76DB0, from 6FD77028): an item of no class
    (D2Common 6FD74280: its first type's ItemTypes Class) fits everyone; else PD2's test 1036E890."""
    cl = class_of_item(t, it)
    if not cl or cl not in CLASS_CODES:
        return ""
    idx = CLASS_CODES.index(cl)
    if ctx.player:
        return "" if idx == ctx.class_id else f"{_a(CLASSES[idx])} item"
    if idx in _MERC_CLASS_ITEMS.get(ctx.mon_class, ()):
        return ""
    return f"{_a(CLASSES[idx])} item, which this mercenary cannot use"


# the end of the reason a quiver with no bow of its type beside it gives: the game lets it be held so (the hands
# pair test, brain hands-pair-rule), only its stats do not count (op equip_item puts it on with a note, D782.3)
NO_BOW_BESIDE = "in the other hand"


def _quiver_ok(t: Tables, w: Worn, worn: list[Worn]) -> str:
    """The quiver half of D2Game 6FCF1830: an item whose type has an ItemTypes Quiver (D2Common #11144,
    the first type's own column; a quiver) passes only when the item in the other hand is of that type
    (D2Common #10744, Equiv1/2 of its type and type2). The other hand is body location 4, or 5 when the
    quiver is in 4 (#11139); the active set is always in 4 and 5 (D772.1). It is the item in the hand
    whatever its own state: one taken off for its requirements still counts."""
    need = _own_type_col(t, w.item, "Quiver")
    if not need:
        return ""
    hands = {x.slot: x for x in worn if x.slot in ("right hand", "left hand")}
    other = hands.get("right hand")
    if other is w:
        other = hands.get("left hand")
    if other is not None and t.is_type(other.item.code, need):
        return ""
    name = (t.type_row.get(need, {}).get("ItemType", "") or need).strip()
    return f"no {name.lower()} {NO_BOW_BESIDE}"


def _reqs_ok(t: Tables, ctx: Ctx, w: Worn, worn: list[Worn]) -> str:
    """D2Game 6FCF1830, the test both passes of the refresh use: the requirement check (D2Common
    6FD76DB0: level, strength, dexterity and class), then for a quiver its bow beside it. '' = passes."""
    it = w.item
    cls = ctx.class_id if ctx.player else None
    req = _kept("requirements", t, it, cls, lambda: it.requirements(t, cls))
    have = {
        "level": ctx.level,
        "str": total(ctx, "strength"),
        "dex": total(ctx, "dexterity"),
    }
    for k, label in (("level", "level"), ("str", "strength"), ("dex", "dexterity")):
        if req.get(k, 0) > have[k]:
            return f"needs {label} {req[k]} (has {have[k]})"
    return _class_ok(t, ctx, it) or _quiver_ok(t, w, worn)


def _body_loc(w: Worn) -> int:
    """The body location the game's refresh finds `w` in: the active weapon set is always in 4 and 5
    (the swap moves the sets between 4/5 and 11/12, D2Game 6FCF8EA0); a charm has none (0)."""
    if w.slot == "charm":
        return 0
    loc = w.item.location
    return {11: 4, 12: 5}.get(loc, loc)


def check_requirements(t: Tables, ctx: Ctx, worn: list[Worn], rebuild) -> None:
    """Take off the counted items whose requirements are not met, as the game's refresh of the worn
    items does (D2Game 6FCF51A0, brain item-requirements-unmet-gives-nothing, D772.1), from every
    item on: the charms first, in item order (6FCF51F6); then one pass over body locations 1-10
    (6FCF5261), each item tested against the stats as they are at that point and its stats taken off
    at once (6FCF52C4); then, again and again until a pass puts none back (6FCF543E), a pass over 1-10
    that puts back each item taken off that now passes (6FCF5310), its stats on at once (6FCF5419).
    `rebuild()` recounts ctx from the active items. Nothing put back is tested again here."""
    charms = [w for w in worn if w.slot == "charm"]
    body = sorted((w for w in worn if w.slot != "charm"), key=_body_loc)
    off: list[Worn] = []
    for group in (charms, body):
        for w in group:
            if w.active:
                why = _reqs_ok(t, ctx, w, worn)
                if why:
                    w.active, w.reason = False, why
                    if group is body:
                        off.append(w)
                    rebuild()
    changed = True
    while changed and off:
        changed = False
        for w in list(off):
            if not _reqs_ok(t, ctx, w, worn):
                w.active, w.reason = True, ""
                off.remove(w)
                changed = True
                rebuild()


def _build_parts(
    t: Tables,
    ctx: Ctx,
    worn: list[Worn],
    scroll: int,
    skill_parts: list[Part] | tuple[Part, ...] = (),
    notes: list[str] | None = None,
) -> None:
    """Populate `ctx.parts` from active worn items/charms, set bonuses, armour base block/speed,
    Prison of Ice scroll resistances, and `skill_parts`, then `_rebuild(ctx)`."""
    ctx.parts = []
    for w in worn:
        if w.active:
            ctx.parts.extend(_own_parts(t, w))
    for label, kind, st, origin in _set_entries(t, worn):
        if kind == "note":
            if notes is not None and label not in notes:
                notes.append(label)
            continue
        _add_list(t, ctx, label, kind, st, origin)
    for w in worn:
        if w.active and t.is_type(w.item.code, "armo"):
            # D2Common Items.cpp ITEMS_ReadStats: every armour gets Armor.txt block as toblock
            # and -speed as velocitypercent in its own base list (not saved)
            row = _armor_row(t, w.item.code)
            for stat, v in (
                ("toblock", _int(row.get("block", ""))),
                ("velocitypercent", -_int(row.get("speed", ""))),
            ):
                if v:
                    ctx.parts.append(Part(f"{w.name} (base)", "item", stat, 0, v))
    if scroll:
        for _n, stat, _m in RESISTS:
            ctx.parts.append(
                Part(
                    f"Prison of Ice scroll ({scroll // SCROLL_RES} difficulties)",
                    "quest",
                    stat,
                    0,
                    scroll,
                )
            )
    if skill_parts:
        ctx.parts.extend(skill_parts)
    _rebuild(ctx)


def _eval_worn_reqs(
    ch, t: Tables, items: list[Item], ws: int
) -> tuple[Ctx, list[Worn]]:
    """Step 1 of compute: gather worn items/charms, build item/set/scroll stats, and run check_requirements."""
    ctx = Ctx(t=t, level=ch.level, class_id=ch.class_id, ops=_op_table(t), lean=True)
    for sid, raw in ch.attrs:
        sd = t.stat(sid)
        if sd and sd.name not in (
            "hitpoints",
            "mana",
            "stamina",
            "experience",
            "gold",
            "goldbank",
            "statpts",
            "newskills",
        ):
            ctx.base[(sd.name, 0)] = raw
    worn = gather(t, items, ws)
    scroll = _kept("scroll", t, ch, None, lambda: _scroll_res(ch))
    _build_parts(t, ctx, worn, scroll)
    check_requirements(t, ctx, worn, lambda: _build_parts(t, ctx, worn, scroll))
    return ctx, worn


def worn_edit_problem(
    ch, t: Tables, before_items: list[Item], after_items: list[Item], edited_index: int
) -> str | None:
    """First worn-item requirement failure caused by editing `before_items[edited_index]` to
    `after_items[edited_index]`, or None when every worn item still passes."""
    sets = [1]
    if any(it.mode == MODE_EQUIPPED and it.location in HANDS[2] for it in after_items):
        sets.append(2)
    req_before = (
        before_items[edited_index].requirements(t, ch.class_id)
        if 0 <= edited_index < len(before_items)
        else None
    )
    req_after = (
        after_items[edited_index].requirements(t, ch.class_id)
        if 0 <= edited_index < len(after_items)
        else None
    )
    for ws in sets:
        _, wb_list = _eval_worn_reqs(ch, t, before_items, ws)
        ctx_a, wa_list = _eval_worn_reqs(ch, t, after_items, ws)
        before_by_id = {id(w.item): w for w in wb_list}
        after_by_id = {id(w.item): w for w in wa_list}
        have = {
            "level": ctx_a.level,
            "str": total(ctx_a, "strength"),
            "dex": total(ctx_a, "dexterity"),
        }
        for j, it_a in enumerate(after_items):
            if it_a.mode != MODE_EQUIPPED:
                continue
            wa = after_by_id.get(id(it_a))
            if (
                wa is None
                or wa.active
                or wa.reason == OTHER_SET
                or wa.reason.endswith(NO_BOW_BESIDE)
            ):
                continue
            wb = (
                before_by_id.get(id(before_items[j])) if j < len(before_items) else None
            )
            if wb is not None and wb.active:
                return f"{wa.name}: {wa.reason}"
            if j == edited_index and req_before is not None and req_after is not None:
                if any(
                    req_after.get(k, 0) > req_before.get(k, 0)
                    and req_after.get(k, 0) > have[k]
                    for k in ("level", "str", "dex")
                ):
                    return f"{wa.name}: {wa.reason}"
    return None


NO_SPIRIT = "no spirit"  # in Options.auras: no druid spirit stands (D375.1)


@dataclass
class Options:
    weapon_set: int | None = None
    auras: list = field(
        default_factory=list
    )  # own aura/buff skill names to count as running
    # also count as running the character's own buffs whose stats are damage on its hits (Venom, Fire Claws:
    # `hit_buffs`), where it has a level in them; the damage simulator's "always on" (D897.5)
    hit_buffs: bool = False
    difficulty: str | None = None
    target: str | None = (
        None  # MonStats Id of the monster damage per hit is against (D267.1)
    )
    target_difficulty: str | None = None  # its difficulty, default Hell
    target_mods: list = field(
        default_factory=list
    )  # its champion/unique modifiers, MonUMod keys (D285.1)
    curses: dict = field(
        default_factory=dict
    )  # {"conviction": level, "lower_resist": level} on it
    corpse: str | None = (
        None  # MonStats Id of the corpse Corpse Explosion blows up (D637.1)
    )
    corpse_level: int | None = (
        None  # its monster level; at target_difficulty (default Hell)
    )
    # auras from someone else (a mercenary, a party member) at a level: [(skill name, level)]; they
    # give their aurastats (what an aura gives the others it reaches), as party_parts lists them
    # (Forge #244, D244.1); another player's Enchant or Cold Enchant at half (D570.3)
    party: list = field(default_factory=list)
    keep: dict | None = (
        None  # filled with the internals the damage simulator needs (simulate.py)
    )
    # the only skills (by name) whose damage the sheet and its simulator work out, besides Attack and Throw:
    # the min-max planner's main skill, the one it reads (D890.1); None: every skill
    focus: frozenset | None = None
    # only what the min-max planner reads of a sheet (minmax.summary, merc_summary, merc_party and the simulator's
    # `keep`): no sources, tooltips, screen, advanced page, defense, find, casts or charges (D894.1)
    lean: bool = False
    # the logged-in character's class (D2Launch BnData +0x1EA): BH's mercenary page takes its ToHitFactor for
    # the mercenary's Base AR line (D1069.2); None: that line's dex part is not known
    player_class: int | None = None


def compute(
    ch,
    t: Tables,
    items: list[Item] | None = None,
    options: Options | None = None,
    watch: Item | None = None,
    party: list | None = None,
) -> dict:
    """The effective sheet of `ch` (a parsed Character). `items` replaces the character's item
    list (what-if); `watch`: an item of that list whose counted/reason is reported as "watched".
    `party`: the mercenary's auras as merc_party gives them (DECISIONS 66); each counts on the
    character with the values compute_merc worked out, unless the character runs the same aura
    at a level at least as high (the same aura does not stack: the higher level one counts)."""
    o = options or Options()
    party = [p for p in (party or []) if p.get("parts")]
    items = ch.items.items if items is None else items
    ws = o.weapon_set or (2 if _active_set(ch) == 1 else 1)
    if ws not in (1, 2):
        raise SheetError("weapon_set must be 1 or 2")
    ctx = Ctx(t=t, level=ch.level, class_id=ch.class_id, ops=_op_table(t), lean=o.lean)
    ctx.buttons = _buttons(ch, ws)
    for sid, raw in ch.attrs:
        sd = t.stat(sid)
        if sd and sd.name not in (
            "hitpoints",
            "mana",
            "stamina",
            "experience",
            "gold",
            "goldbank",
            "statpts",
            "newskills",
        ):
            ctx.base[(sd.name, 0)] = raw
    party = _join_party(t, ctx, party, o.party)
    party_lvl = {p["id"]: p["level"] for p in party}
    hard = {
        sid: p
        for sid, p in zip((s for s, _ in t.class_skills(ch.class_id)), ch.skills)
        if p > 0
    }
    worn = gather(t, items, ws)
    notes: list[str] = []

    # quest: Prison of Ice scroll
    scroll = _kept(
        "scroll", t, ch, None, lambda: _scroll_res(ch)
    )  # kept by the character (D976.7)

    def build(active_worn: list[Worn], skill_parts: list[Part]) -> None:
        _build_parts(t, ctx, active_worn, scroll, skill_parts, notes)

    # 1. items, taking off those whose requirements are not met as the game's refresh does (D772.1)
    build(worn, [])
    check_requirements(t, ctx, worn, lambda: build(worn, []))

    # 2. skills: levels from items, passives, auras; twice so a skill bonus from a buff counts
    asked = o.auras
    if isinstance(asked, list) and any(
        isinstance(n, str) and n.strip().lower() == NO_SPIRIT for n in asked
    ):
        ctx.no_spirits = True
        asked = [
            n
            for n in asked
            if not (isinstance(n, str) and n.strip().lower() == NO_SPIRIT)
        ]
    running = _resolve_auras(t, ch, asked)
    # a druid's spirits (D346.1, D375.1): named here they are the ones that stand; their auras are
    # the spirit's, not a skill the character runs
    ctx.spirits = [s for s in running if _is_spirit(t, s)]
    running = [s for s in running if s not in ctx.spirits]
    if ctx.no_spirits and ctx.spirits:
        raise SheetError('"no spirit" and a spirit\'s name cannot both be given')
    spirits: dict = {}
    skill_parts: list[Part] = []
    levels: dict = {}
    item_auras: list[tuple[int, int, str]] = []
    for _ in range(2):
        ctx.left_out = []
        levels = skill_levels(t, ctx, ch.class_id, hard)
        skill_parts = passive_parts(t, ctx, levels, hard)
        item_auras = [
            (p, total(ctx, "item_aura", p), name)
            for (s, p), _v in list(ctx.sums.items())
            if s == "item_aura" and total(ctx, "item_aura", p) > 0
            for name in [t.skill_name(p)]
        ]
        mine: dict[int, int] = {}  # the character's own counted auras: sid -> level
        for sid, lvl, name in item_auras:
            if aura_kind(t, sid) in ("ally", "buff") and party_lvl.get(sid, 0) <= lvl:
                skill_parts += aura_parts(
                    t, ctx, sid, lvl, hard, f"{name} aura (level {lvl}, from an item)"
                )
                mine[sid] = max(mine.get(sid, 0), lvl)
        if (
            o.hit_buffs
        ):  # D897.5: those the character has a level in, unless already asked for
            running += [
                sid
                for sid in hit_buffs(t, ch.class_id)
                if sid not in running and levels.get(sid, {}).get("level", 0) > 0
            ]
        for sid in running:
            lv = levels.get(sid, {}).get("level", 0)
            if lv <= 0:
                notes.append(
                    f"{t.skill_name(sid)}: the character has no level in it; not counted"
                )
                continue
            if party_lvl.get(sid, 0) > lv:
                continue  # the mercenary's higher-level one counts instead
            skill_parts += aura_parts(
                t, ctx, sid, lv, hard, f"{t.skill_name(sid)} (level {lv}, running)"
            )
            mine[sid] = max(mine.get(sid, 0), lv)
        counted_party = [p for p in party if mine.get(p["id"], 0) < p["level"]]
        for p in counted_party:
            lbl = f"{p['skill']} (level {p['level']}, {_party_who(p)}" + (
                f", {p['share']})" if p.get("share") else ")"
            )
            for stat, raw in p["parts"]:
                skill_parts.append(Part(lbl, "aura", stat, 0, raw))
        spirits = _spirits(t, ctx, levels, hard)
        skill_parts += spirits["parts"]
        build(worn, skill_parts)

    for p in party:
        lv = mine.get(p["id"], 0)
        if p not in counted_party:
            notes.append(
                f"{_party_who(p, True)} {p['skill']} {p['level']} does not count: the character's own "
                f"{p['skill']} {lv} is at least as high (the same aura does not stack)."
            )
        elif p["id"] in running or any(sid == p["id"] for sid, _l, _n in item_auras):
            notes.append(
                f"The character's own {p['skill']} does not count: {_party_who(p, False)} {p['skill']} "
                f"{p['level']} is higher (the same aura does not stack)."
            )
    ctx.summon_auras = _summon_auras(t, ctx, party, mine, hard)
    to_merc = merc_reach(t, ctx, mine, hard)
    ctx.running = tuple(s for s in running if levels.get(s, {}).get("level", 0) > 0)
    notes += spirits["notes"]
    out = _assemble(
        ch, t, ctx, worn, levels, hard, running, item_auras, ws, scroll, notes, o
    )
    out["auras"] += [
        {"skill": a["skill"], "level": a["level"], "from": "your spirit"}
        for a in spirits["counted"]
    ]
    if spirits["available"]:
        out["available_auras"] += [
            n for n in spirits["available"] if n not in out["available_auras"]
        ]
        out["spirits"] = {k: spirits[k] for k in ("available", "up", "room")}
    out["auras"] += [
        {
            "skill": p["skill"],
            "level": p["level"],
            "from": p.get("who") or "mercenary",
            **({"item": True} if p["from"] == "item" else {}),
        }
        for p in counted_party
    ]
    out["to_mercenary"] = to_merc
    if any("who" not in p for p in party):
        out["notes"].insert(
            -1,
            "The mercenary's auras count as running on the character (it is alive and "
            "near it, as in play); their values come from the mercenary sheet.",
        )
    if o.keep is not None:
        o.keep.update(
            ctx=ctx,
            worn=worn,
            levels=levels,
            hard=hard,
            class_id=ch.class_id,
            focus=o.focus,
        )
    if watch is not None:
        w = next((x for x in worn if x.item is watch), None)
        out["watched"] = {
            "counted": bool(w and w.active),
            "reason": w.reason if w else "not worn",
        }
    return out


_RADIUS_LINE = "item-property-line-value-life-steal-cap-and-missing-life-radius"


def missing_life(ch, t: Tables, items: list[Item] | None = None) -> int | None:
    """The character's missing life %, PD2's missing_hp (184) from its stat getter (stat-getter-hooks, branch
    102FA75E): (1 - life / max life) x 100, truncated, 0 with no max life (D1195.1). Life is the saved hitpoints,
    max life the sheet's maxhp with the gear (active weapon set), both in the game's shifted units. Only an item
    list that carries inc_splash_radius_permissinghp (the radius line's stat, brain values) needs it, so any
    other list gets None and no sheet is worked out; life above the sheet's max (a gap of the sheet) is 0."""
    items = ch.items.items if items is None else items
    sid = _BRAIN[_RADIUS_LINE]["radius_stat"]
    if not any(
        s.get("id") == sid
        for it in items
        for s in it.stats + [x for c in it.children for x in c.stats]
    ):
        return None
    keep: dict = {}
    compute(ch, t, items, Options(lean=True, keep=keep))
    most = total(keep["ctx"], "maxhp")
    if most <= 0:
        return 0
    life = next(
        (v for s, v in ch.attrs if (t.stat(s) and t.stat(s).name) == "hitpoints"), 0
    )
    return max(0, (most - life) * 100 // most)


def _scroll_res(ch) -> int:
    """The resistance the Prison of Ice scroll gives: SCROLL_RES per difficulty it was read in."""
    scroll = 0
    try:
        for d in ch.quests_view().values():
            if d[4]["quests"][2]["extras"]["scroll"]["value"] == "read":
                scroll += SCROLL_RES
    except (KeyError, IndexError):
        pass
    return scroll


def _buttons(ch, ws: int) -> tuple | None:
    """The skills on the left and right buttons of weapon set `ws`, as the save header holds them
    (d2s.OFF_LEFT / OFF_RIGHT for set I, OFF_LEFT_SWAP / OFF_RIGHT_SWAP for set II: 4-byte Skills.txt
    ids)."""
    import struct
    from .d2s import OFF_LEFT, OFF_LEFT_SWAP, OFF_RIGHT, OFF_RIGHT_SWAP

    prefix = getattr(ch, "prefix", None)
    if prefix is None or len(prefix) < OFF_RIGHT_SWAP + 4:
        return None
    offs = (OFF_LEFT, OFF_RIGHT) if ws == 1 else (OFF_LEFT_SWAP, OFF_RIGHT_SWAP)
    return tuple(struct.unpack_from("<I", prefix, o)[0] for o in offs)


def _active_set(ch) -> int:
    """Header field 16 = the weapon set in use when saved (0 = I, 1 = II), as D2SLib/PD2Smithy read it."""
    try:
        return int.from_bytes(bytes(ch.prefix[16:20]), "little")
    except Exception:
        return 0


def _resolve_auras(t: Tables, ch, names) -> list[int]:
    if not names:
        return []
    if not isinstance(names, list) or len(names) > 8:
        raise SheetError("auras must be a list of at most 8 skill names")
    from .gamedata.skills import find_skill

    out = []
    for n in names:
        if not isinstance(n, str):
            raise SheetError("aura names must be text")
        try:
            _cid, sid = find_skill(t, n)
        except ValueError as e:
            try:  # PD2's internal and shown name of Werebear is "Wearbear"
                _cid, sid = find_skill(
                    t, n.replace("Were", "Wear").replace("were", "wear")
                )
            except ValueError:
                raise SheetError(str(e)) from e
        kind = aura_kind(t, sid)
        if not kind and _is_spirit(t, sid):
            # a druid spirit (D346.1, D375.1): naming it picks which spirit is up, for the summons
            # and for the character's own hits (compute takes it out of the running list)
            if sid not in out:
                out.append(sid)
            continue
        if kind == "enemy":
            raise SheetError(f"{t.skill_name(sid)} only affects enemies")
        if not kind:
            raise SheetError(f"{t.skill_name(sid)} gives the caster no stats")
        if sid not in out:
            out.append(sid)
    own_auras = [s for s in out if t.skills[s].get("aura", "").strip() == "1"]
    if len(own_auras) > 1:
        raise SheetError("only one aura of the character's own can run at a time")
    if sum(1 for s in out if shapeshift_form(t, s)) > 1:
        raise SheetError("only one shapeshift form at a time")
    return out


def _is_spirit(t: Tables, sid: int) -> bool:
    from . import summons

    return summons.spirit_aura(t, SkillCalc(t, {}), t.skills.get(sid) or {}) is not None


def _spirits(t: Tables, ctx: Ctx, levels: dict, hard: dict) -> dict:
    """The druid's spirits that are up (summons.spirit_auras: the same rule and the same values as
    on its summons, D346.1) and what their auras give the character itself: the stats a hit reads
    (D375.1, summons.AURA_READS: Heart of Wolverine's damage and attack rating %, Spirit of Barbs'
    deadly strike and its maximum) and the maximum life (D402.1, SPIRIT_VITALS: Oak Sage's maxhp,
    the aura's own value, already << ValShift). {parts, counted, up, available, room, notes}."""
    import sys
    from types import SimpleNamespace

    from . import summons
    from .simulate import CharCalc

    calc = CharCalc(t, hard, levels, ctx, sys.modules[__name__])
    have = [
        sid for sid in sorted(levels) if levels[sid]["level"] > 0 and _is_spirit(t, sid)
    ]
    out = {
        "parts": [],
        "counted": [],
        "up": [],
        "available": [t.skill_name(s) for s in have],
        "room": 1,
        "notes": [],
    }
    if not have:
        return out
    try:
        up, notes = summons.spirit_auras(
            SimpleNamespace(t=t, levels=levels, ctx=ctx), calc
        )
        out["room"] = max(
            [1]
            + [
                calc.formula(s, "petmax", levels[s]["level"])
                for s in have
                if t.skills[s].get("petmax", "").strip()
            ]
        )
    except Unevaluable as e:
        out["notes"].append(f"The spirits' auras are not counted: {e}")
        return out
    for sid in ctx.spirits:
        if sid not in have:
            out["notes"].append(
                f"{t.skill_name(sid)}: the character has no level in it; not counted"
            )
    for a in up:
        out["up"].append(a["skill"])
        lbl = f"{a['skill']} (level {a['level']}, your spirit)"
        got = [
            Part(lbl, "aura", stat, 0, v)
            for stat, v in a["parts"]
            if (stat in summons.AURA_READS or stat in SPIRIT_VITALS) and v
        ]
        if got:
            out["parts"] += got
            out["counted"].append(a)
        else:
            out["notes"].append(
                f"{a['skill']} {a['level']} is the spirit that is up: its aura gives the "
                "character's hits and life nothing, and what else it gives is not counted here."
            )
    if up or notes:
        out["notes"] += [f"Spirits: {n}." for n in notes]
        if up:
            out["notes"].append(
                "A spirit is not saved: "
                + ", ".join(out["up"])
                + " counted as up (the highest "
                'level unless the auras option names another, or "no spirit").'
            )
    return out


def _summon_auras(
    t: Tables, ctx: Ctx, party: list, mine: dict, hard: dict | None = None
) -> list[dict]:
    """The auras that reach the character's summoned monsters besides its spirits' (D346.1): the
    mercenary's and the party's as they are counted here, and the character's own running or item
    aura with the values it gives others (party_parts). Of the same aura the higher level."""
    out = {
        p["id"]: {
            "id": p["id"],
            "skill": p["skill"],
            "level": p["level"],
            "who": _party_who(p),
            "parts": list(p.get("pet_parts") or p["parts"]),
        }
        for p in party
    }
    for sid, lv in mine.items():
        enchant = is_enchant(t, sid)
        if not enchant and (
            t.skills[sid].get("aura", "").strip() != "1" or aura_kind(t, sid) != "ally"
        ):
            continue
        if out.get(sid, {}).get("level", 0) >= lv:
            continue
        # the character's own Enchant reaches its summons whole, with the caster's synergies (D570.3)
        parts = [
            (x["stat"], x["raw"])
            for x in party_parts(t, ctx, sid, lv, hard if enchant else None)
        ]
        if parts:
            out[sid] = {
                "id": sid,
                "skill": t.skill_name(sid),
                "level": lv,
                "who": "your aura",
                "parts": parts,
            }
    return list(out.values())


def merc_reach(t: Tables, ctx: Ctx, mine: dict, hard: dict | None = None) -> list[dict]:
    """What the character's own running or item auras give its mercenary (Forge #636, D636.1): an
    ally aura its party values (party_parts, as on its summons), Enchant and Cold Enchant at half,
    truncated (ENCHANT_SHARE "mercenary", brain enchant-area-and-shares-on-allies), with the
    caster's synergies. Buffs (no aura filter: Battle Orders, Shout...) are not passed on.
    [{id, skill, level, parts: [(stat, raw)], share?}] for compute_merc's `party`."""
    out = []
    for sid, lv in sorted(mine.items()):
        enchant = is_enchant(t, sid)
        if not enchant and (
            t.skills[sid].get("aura", "").strip() != "1" or aura_kind(t, sid) != "ally"
        ):
            continue
        parts = [
            (x["stat"], x["raw"])
            for x in party_parts(t, ctx, sid, lv, hard if enchant else None)
        ]
        if enchant:
            parts = [
                (st, v)
                for st, v in ((st, enchant_share(v, "mercenary")) for st, v in parts)
                if v
            ]
        if parts:
            out.append(
                {
                    "id": sid,
                    "skill": t.skill_name(sid),
                    "level": lv,
                    "parts": parts,
                    **({"share": "half (Enchant on a mercenary)"} if enchant else {}),
                }
            )
    return out


def _resolve_party(t: Tables, entries) -> list[tuple[int, int, str]]:
    """Options.party: [(name, level)] or [{"skill", "level", "from"}] -> [(sid, level, who)]."""
    if not entries:
        return []
    if not isinstance(entries, list) or len(entries) > 6:
        raise SheetError("party auras must be a list of at most 6 (skill, level)")
    from .gamedata.skills import find_skill

    out: list[tuple[int, int, str]] = []
    for e in entries:
        if isinstance(e, dict):
            name, lv, who = e.get("skill"), e.get("level"), e.get("from") or "party"
        elif isinstance(e, (list, tuple)) and len(e) in (2, 3):
            name, lv, who = e[0], e[1], (e[2] if len(e) == 3 else "party")
        else:
            raise SheetError("a party aura is (skill, level)")
        if (
            not isinstance(name, str)
            or isinstance(lv, bool)
            or not isinstance(lv, int)
            or not 1 <= lv <= 99
        ):
            raise SheetError("a party aura needs a skill name and a level 1-99")
        try:
            _cid, sid = find_skill(t, name)
        except ValueError as ex:
            raise SheetError(str(ex)) from ex
        if not is_enchant(t, sid) and (
            t.skills[sid].get("aura", "").strip() != "1" or aura_kind(t, sid) != "ally"
        ):
            raise SheetError(
                f"{t.skill_name(sid)} is not an aura that reaches the party"
            )
        if any(s == sid for s, _l, _w in out):
            raise SheetError(
                f"{t.skill_name(sid)} is given twice: the same aura does not stack"
            )
        out.append((sid, lv, str(who)[:30]))
    return out


def _join_party(t: Tables, ctx: Ctx, merc: list, extra) -> list[dict]:
    """The mercenary's auras (merc_party) plus Options.party, in merc_party's form; an Options.party
    entry carries "who" (merc, party...) and its aurastats at its level, as party_parts lists them (no
    synergies: the caster's hard points are not known). Of the same aura twice, the higher level counts."""
    out = list(merc)
    for sid, lv, who in _resolve_party(t, extra):
        parts = [(x["stat"], x["raw"]) for x in party_parts(t, ctx, sid, lv)]
        if parts and is_enchant(t, sid):
            # another player's Enchant: half on the character, whole on its summons (D570.3)
            out.append(
                {
                    "id": sid,
                    "skill": t.skill_name(sid),
                    "level": lv,
                    "from": "party",
                    "who": who,
                    "parts": [(st, enchant_share(v, "player")) for st, v in parts],
                    "pet_parts": parts,
                    "share": "half (Enchant on a player other than its caster)",
                }
            )
        elif parts:
            out.append(
                {
                    "id": sid,
                    "skill": t.skill_name(sid),
                    "level": lv,
                    "from": "party",
                    "who": who,
                    "parts": parts,
                }
            )
    best: dict[int, dict] = {}
    for p in out:
        if p["id"] not in best or p["level"] > best[p["id"]]["level"]:
            best[p["id"]] = p
    return [p for p in out if best[p["id"]] is p]


def _party_who(p: dict, cap: bool | None = None) -> str:
    """Whose aura it is: "the mercenary's (item) aura" for merc_party's, else Options.party's "who";
    with cap, the possessive for a sentence ("The mercenary's", "The party's")."""
    if cap is None:
        return (
            p["who"]
            if p.get("who")
            else f"the mercenary's{' item' if p['from'] == 'item' else ''} aura"
        )
    w = "mercenary" if p.get("who") in (None, "merc", "mercenary") else p["who"]
    return f"{'The' if cap else 'the'} {w}'s"


# ---------------------------------------------------------------- output
def _merged(parts, stat: str, param: int = 0) -> list[tuple[str, str, int]]:
    """(label, kind, raw) of the parts of one stat, one row per label. Two items of one name (seven magic Small
    Charms, the two Ber Runes of a runeword) are one row that says how many: "7 x Small Charm"."""
    merged: dict[tuple[str, str], int] = {}
    items: dict[tuple[str, str], set] = {}
    for p in parts:
        if p.stat == stat and p.param == param:
            k = (p.source, p.kind)
            merged[k] = merged.get(k, 0) + p.raw
            if p.origin:
                items.setdefault(k, set()).add(p.origin)
    return [
        (f"{len(items[k])} x {k[0]}" if len(items.get(k, ())) > 1 else k[0], k[1], raw)
        for k, raw in merged.items()
    ]


def _sources(ctx: Ctx, stat: str, param: int = 0) -> list[dict]:
    out = []
    b = ctx.base.get((stat, param), 0)
    if b:
        out.append(
            {"from": ctx.base_label, "kind": "base", "value": display(ctx, stat, b)}
        )
    for src, kind, raw in _merged(ctx.parts, stat, param):
        out.append({"from": src, "kind": kind, "value": display(ctx, stat, raw)})
    if not param:
        total(ctx, stat)
        for src, op, raw in ctx.op_parts.get(stat, ()):
            out.append(
                {
                    "from": _op_what(ctx, src, op),
                    "kind": "op",
                    "value": display(ctx, stat, raw),
                }
            )
    return out


def _op_what(ctx: Ctx, src: str, op: int) -> str:
    """The source line of what stat `src` adds to another stat through ItemStatCost.txt `op`."""
    t = ctx.t
    sv = total(ctx, src)
    names = sorted({p.source for p in ctx.parts if p.stat == src})
    by = f": {', '.join(names[:3])}{' ...' if len(names) > 3 else ''}" if names else ""
    # a percent stat's label ends in " %" where the tables have its string ("Increase Maximum
    # Mana %"): the line already says "+90%" (D434.2)
    name = label(t, src)
    pct = f"+{display(ctx, src, sv)}% {name[:-2] if name.endswith(' %') else name}{by}"
    return {
        1: pct,
        11: pct,
        8: f"+{display(ctx, src, sv - ctx.base.get((src, 0), 0))} energy from items/skills",
        9: f"+{display(ctx, src, sv - ctx.base.get((src, 0), 0))} vitality from items/skills",
    }.get(
        op,
        f"{label(t, src)} (per {'character level' if op in (2, 3) else op_base_word(t, src)}){by}",
    )


def op_base_word(t: Tables, stat: str) -> str:
    r = next((x for x in _op_table(t).values() for y in x if y[0] == stat), None)
    base = next((y[3] for y in r if y[0] == stat), "") if r else ""
    return label(t, base) if base else "stat"


def _entry(ctx: Ctx, stat: str, param: int = 0) -> dict:
    raw = total(ctx, stat, param)
    v = raw >> _shift(ctx.t, stat)
    return {
        "value": v,
        "label": label(ctx.t, stat),
        "sources": [] if ctx.lean else _sources(ctx, stat, param),
    }


_BP_CACHE: dict = {}
_BP_CACHE_SIZE = 4096


def _bp(
    t: Tables,
    cls: str,
    kind: str,
    value: int,
    weapon: str | None,
    shield: bool,
    skill_ias: int = 0,
    form: str | None = None,
    skill: str | None = None,
    weapon_ias: int = 0,
    offhand: str | None = None,
    offhand_ias: int = 0,
    level: int | None = None,
) -> dict:
    """One breakpoint answer. A pure function of the tables and its arguments, so answers are kept
    (the min-max options compute a sheet per candidate change; D288.6)."""
    key = (
        id(t),
        cls,
        kind,
        value,
        weapon,
        shield,
        skill_ias,
        form,
        skill,
        weapon_ias,
        offhand,
        offhand_ias,
        level,
    )
    hit = _BP_CACHE.get(key)
    if (
        hit is None or hit[0] is not t or hit[1] is not bp.breakpoints
    ):  # (a test may replace it)
        if len(_BP_CACHE) >= _BP_CACHE_SIZE:
            _BP_CACHE.clear()
        hit = (
            t,
            bp.breakpoints,
            _bp_uncached(
                t,
                cls,
                kind,
                value,
                weapon,
                shield,
                skill_ias,
                form,
                skill,
                weapon_ias,
                offhand,
                offhand_ias,
                level,
            ),
        )
        _BP_CACHE[key] = hit
    return copied(hit[2])


def _bp_uncached(
    t: Tables,
    cls: str,
    kind: str,
    value: int,
    weapon: str | None,
    shield: bool,
    skill_ias: int = 0,
    form: str | None = None,
    skill: str | None = None,
    weapon_ias: int = 0,
    offhand: str | None = None,
    offhand_ias: int = 0,
    level: int | None = None,
) -> dict:
    value = max(0, min(value, 10000))
    weapon_ias = max(0, min(weapon_ias, value))
    offhand_ias = max(0, min(offhand_ias, value - weapon_ias))
    try:
        r = bp.breakpoints(
            t,
            cls,
            kind,
            weapon=weapon,
            value=value,
            shield=shield,
            skill_ias=skill_ias,
            form=form,
            skill=skill,
            weapon_ias=weapon_ias if kind == "ias" else 0,
            offhand=offhand if kind == "ias" else None,
            offhand_ias=offhand_ias if kind == "ias" and offhand else 0,
            level=level if skill else None,
        )  # a rewinding skill's hits at its level (D726.1)
    except (ValueError, KeyError) as e:
        return {"error": str(e)}
    if skill and not r.get("skill"):
        # the module answered without the skill (it covers that kind only for plain attacks):
        # its frames are the plain attack's, not this skill's
        return {
            "error": "this skill's own frames are not worked out by the breakpoints tool yet"
        }
    cur = r.get("current", {})
    out = {"frames": cur.get("frames"), "weapon_class": r.get("weapon_class")}
    dual = bool(
        r.get("offhand_swing")
    )  # a plain dual-wield attack: per_hit = [main hand, off hand]
    if dual and cur.get("per_hit"):
        out["hands"] = cur["per_hit"]
    if r.get("form"):
        out["form"] = r["form"]
    if r.get(
        "frames_of"
    ):  # what the frames are when not a whole attack: Charge's swing, Blade Fury's blades (D359.3)
        out["frames_of"] = r["frames_of"]
    # dual wield: the tables are by the item IAS that counts; the sheet's value has both weapons'
    left_out = (r.get("dual_wield") or {}).get("ias_left_out", 0)
    if r.get("dual_wield"):
        out["dual_wield"] = r["dual_wield"]
    if (
        r.get("breakpoints") and not dual
    ):  # the whole table, for the advanced stats page's Breakpoints lines (D853.3)
        out["table"] = [
            {"at": b["from"] + left_out, "frames": b["frames"]}
            for b in r["breakpoints"]
            if isinstance(b, dict) and "from" in b
        ]
    if cur.get("next"):
        out["next"] = {
            "at": cur["next"]["from"] + left_out,
            "frames": cur["next"]["frames"],
        }
        if dual and cur["next"].get("per_hit"):
            out["next"]["hands"] = cur["next"]["per_hit"]
    if r.get("notes"):
        out["notes"] = r["notes"]
    return out


def weapon_own_ias(
    t: Tables, w: Worn | None, worn: list[Worn] | tuple[Worn, ...] = ()
) -> int:
    """IAS on the weapon itself, its sockets and active partial-set bonuses included: a shapeshifted
    attack is timed by it (D2Common_11043 through ITEMS_GetWeaponAttackSpeed reads the weapon's own
    stat list)."""
    if w is None:
        return 0
    lists = [st for _n, _k, st in _own_lists(t, w)] + item_set_lists(t, w, worn)
    return sum(
        x["value"] for st in lists for x in st if x["stat"] == "item_fasterattackrate"
    )


def shapeshift_form(t: Tables, sid: int) -> bool:
    """A shapeshift skill: its aurastate is a States.txt state drawn as a monster (gfxtype 1,
    D2Skills.cpp:2964-3010), as the breakpoints module finds forms."""
    st = (t.skills.get(sid) or {}).get("aurastate", "").strip()
    if not st:
        return False
    key = "_sheet_form_states"
    if key not in t._extra:
        t._extra[key] = {
            r.get("state", "").strip()
            for r in t.extra("States.txt")
            if _int(r.get("gfxtype", "")) == 1
        }
    return st in t._extra[key]


def attack_skill(t: Tables, sid: int) -> bool:
    """A skill timed by the attack rate (IAS): D2Common 6FD80BD0's player table (brain
    player-modes-timed-by-attack-rate, D707.13) times A1, A2, TH and KK always, and S1-S4 and SQ only for a
    skill with Skills.txt UseAttackRate; a sequence that turns into the cast mode SC is timed by the cast
    rate."""
    r = t.skills.get(sid) or {}
    anim = r.get("anim", "").strip().upper()
    if anim in ALWAYS_ATTACK_ANIMS:
        return True
    if anim == "SQ" and r.get("seqtrans", "").strip().upper() in ("", "SC"):
        return False
    return anim in ATTACK_ANIMS + ("SQ",) and r.get("UseAttackRate", "").strip() == "1"


def _resistances(t: Tables, ctx: Ctx) -> dict:
    """Each resistance per difficulty: total + DifficultyLevels.txt ResistPenalty, clamped to
    -100 .. min(75 + maximum, 90) (PD2's resist step, D653.1; stock 95). SUnitDmg.cpp applies this to every defender that is not a
    monster, and a hireling is not one there (bDefenderIsMonster is 0 when MONSTERS_GetHirelingTypeId)."""
    res = {}
    for name, stat, mstat in RESISTS:
        tot = total(ctx, stat)
        bonus = total(ctx, mstat)
        mx, by = resistance(t, tot, bonus)
        # max_bonus: the maximum resistance from items and skills, as the block and resistance calculator takes it
        res[name] = {
            "total": tot,
            "max": mx,
            "max_bonus": bonus,
            "max_sources": [] if ctx.lean else _sources(ctx, mstat),
            "by_difficulty": by,
            "sources": [] if ctx.lean else _sources(ctx, stat),
        }
    return res


def resist_penalty(t: Tables, difficulty: str) -> int:
    """DifficultyLevels.txt ResistPenalty of a difficulty ("normal", "nightmare", "hell")."""
    row = next(
        (
            r
            for r in t.extra("DifficultyLevels.txt")
            if r.get("Name", "").strip().lower() == difficulty
        ),
        {},
    )
    return _int(row.get("ResistPenalty", ""))


def resistance(t: Tables, tot: int, max_bonus: int) -> tuple[int, dict]:
    """One resistance of a total and a max-resist bonus (PD2's resist step, D653.1; brain
    resist-pass-pd2-resistance-caps-and-rathma-clones): (its maximum, min(75 + bonus, 90), and per difficulty
    {value, penalty, uncapped}: total + ResistPenalty, clamped to -100 .. maximum). The Sheet's and the block and
    resistance calculator's (D1118.1)."""
    mx = min(BASE_MAX_RES + max_bonus, HARD_MAX_RES)
    by = {}
    for d in DIFFICULTIES:
        pen = resist_penalty(t, d)
        raw_v = tot + pen
        by[d] = {
            "value": max(MIN_RES, min(raw_v, mx)),
            "penalty": pen,
            "uncapped": raw_v,
        }
    return mx, by


def block_rate(
    block_factor: int, toblock: int, dex: int, level: int, cap: int | None = BLOCK_CAP
) -> int:
    """A player's block chance with a shield (D2Common #10212, brain melee-block-roll-pd2-function):
    (CharStats BlockFactor + toblock) x (dexterity - 15) / (2 x level, at least 1), at most BLOCK_CAP, no floor
    (`cap` None: before the cap, for a page to show the sum). The Sheet's and the block and resistance calculator's
    (D1118.1)."""
    v = (block_factor + toblock) * (dex - BLOCK_DEX_FLOOR) // (2 * max(level, 1))
    return v if cap is None else min(v, cap)


def _defense(
    t: Tables, ctx: Ctx, worn: list[Worn], holy: tuple[int, str] | None = None
) -> dict:
    """UNITS_GetDefense (players and monsters alike, D2Common #10672, brain unit-defense-formula): (dexterity
    / 4 + defense) x (100 + defense % from skills) / 100, with each item's own enhanced defense on its base;
    `holy`: Holy Shield's calc1 % and its label, counted in the same % while its state is on with a shield
    worn (holy_shield_percent); then + the ratio of the total and armor_override_percent over 100 (D707.5)."""
    dex = total(ctx, "dexterity")
    item_def = 0
    item_flat = 0
    def_parts = []
    for w in worn:
        if not w.active or w.slot == "charm":
            continue
        d = item_defense(t, w, worn)
        if d is None:
            continue
        item_def += d["base"] + d["from_enhanced"]
        item_flat += d["flat"]
        def_parts.append(
            {
                "from": w.name,
                "kind": "item",
                "value": d["total"],
                "base": d["base"],
                "enhanced": d["enhanced"],
                "flat": d["flat"],
            }
        )
    flat = total(ctx, "armorclass")
    own = ctx.base.get(("armorclass", 0), 0)
    pct_parts = [
        p
        for p in ctx.parts
        if p.stat in ("item_armor_percent", "skill_armor_percent")
        and p.kind in ("skill", "aura")
    ]
    skill_pct = sum(p.raw for p in pct_parts)
    base_def = dex // 4 + item_def + flat
    rest = flat - item_flat - own

    def share(pct: int) -> int:
        return (
            _ratio(base_def, pct, 100) if base_def > 0 else -_ratio(base_def, pct, 100)
        )

    holy_pct = holy[0] if holy else 0
    pct_add = share(skill_pct + holy_pct)
    # each skill or aura % by name (a mercenary's Defiance included, DECISIONS 66); rounding apart
    pct_src = [
        {"from": f"+{p.raw}% {p.source}", "kind": p.kind, "value": share(p.raw)}
        for p in pct_parts
        if p.raw
    ]
    if holy_pct:
        pct_src.append(
            {
                "from": f"+{holy_pct}% {holy[1]}",
                "kind": "skill",
                "value": share(holy_pct),
            }
        )
    if pct_src and sum(x["value"] for x in pct_src) != pct_add:
        pct_src.append(
            {
                "from": "rounding",
                "kind": "op",
                "value": pct_add - sum(x["value"] for x in pct_src),
            }
        )
    value = base_def + pct_add
    override = total(ctx, "armor_override_percent")
    if (
        override
    ):  # 6FD82B49: after the %, the ratio of the total and it over 100 (Berserk's -100)
        o = _ratio(value, override, 100)
        pct_src.append(
            {
                "from": f"{override:+}% defense after the rest (armor_override_percent)",
                "kind": "skill",
                "value": o,
                "parts": _sources(ctx, "armor_override_percent"),
            }
        )
        value += o
    return {
        "value": value,
        "sources": (
            [{"from": ctx.base_label, "kind": "base", "value": own}] if own else []
        )
        + def_parts
        + [{"from": "dexterity / 4", "kind": "op", "value": dex // 4}]
        + (
            [
                {
                    "from": "defense from charms, set bonuses and skills",
                    "kind": "other",
                    "value": rest,
                }
            ]
            if rest
            else []
        )
        + pct_src,
        "formula": "(dexterity / 4 + defense) x (100 + defense % from skills) / 100 (UNITS_GetDefense)",
        "equip": item_def
        + flat,  # the unit's armorclass (stat 31) as the game holds it: BH's "Base Def: equip" (D853.3)
    }


HOLY_SHIELD_STATE = (
    "holyshield"  # States.txt state 101, which UNITS_GetDefense tests (6FD82988)
)


def holy_shield_percent(
    t: Tables, ctx: Ctx, worn: list[Worn], levels: dict, hard: dict
) -> tuple[int, str] | None:
    """Holy Shield's defense % in UNITS_GetDefense (brain unit-defense-formula, D707.5): its calc1 at the
    level on its state (the level it is cast at, levels), when it is counted as running and a shield is
    worn; None otherwise. The skill is the one whose Skills.txt aurastate is holyshield."""
    hs = next(
        (
            s
            for s, r in t.skills.items()
            if r.get("aurastate", "").strip() == HOLY_SHIELD_STATE and s in ctx.running
        ),
        None,
    )
    if hs is None or not any(
        w.active
        and w.slot in ("right hand", "left hand")
        and t.is_type(w.item.code, "shie")
        for w in worn
    ):
        return None
    lv = (levels.get(hs) or {}).get("level", 0)
    r = t.skills[hs]
    if lv <= 0 or not r.get("calc1", "").strip():
        return None
    pct = SkillCalc(t, hard).formula(hs, "calc1", lv)
    return (
        (pct, f"{t.skill_name(hs)} (level {lv}, running, calc1 with a shield)")
        if pct
        else None
    )


def _weapon(
    t: Tables,
    weapon_w: Worn | None,
    notes: list[str],
    worn: list[Worn] | tuple[Worn, ...] = (),
) -> dict | None:
    """The worn weapon's own damage (weapon_damage, Forge #260), for the character and the merc."""
    if not weapon_w:
        return None
    weapon_code = weapon_w.item.code.strip()
    wd = weapon_damage(t, weapon_w, worn) or {}
    d = t.item(weapon_code)
    two = bool(d and d.twohanded) or bool(d and not d.maxdam and d.twohandmaxdam)
    use = "two_handed" if two and "two_handed" in wd else "one_handed"
    rng = wd.get(use) or wd.get("two_handed") or wd.get("one_handed") or [0, 0]
    weapon = {
        "name": weapon_w.name,
        "code": weapon_code,
        "base_damage": (wd.get("base") or {}).get(use, [0, 0]),
        "ethereal": wd.get("ethereal", False),
        "enhanced_damage": wd.get("enhanced_damage", 0),
        "two_handed": bool(two),
        "damage": rng,
        **{
            k: wd[k]
            for k in ("one_handed", "two_handed", "throw", "min_enhanced_damage")
            if k in wd
        },
        "note": "the weapon's own damage: base (x5/4 when ethereal, PD2) x (100 + its enhanced "
        "damage) / 100 + its flat damage",
    }
    if "min_enhanced_damage" in wd:
        notes.append(
            f"{weapon_w.name}: its saved minimum-damage bonus is {wd['min_enhanced_damage']}%, "
            f"not {wd['enhanced_damage']}%; the low end of its damage uses {wd['min_enhanced_damage']}%, "
            f"as the game's op 13 does, while its tooltip shows {wd['enhanced_damage']}% Enhanced Damage"
        )
    return weapon


def _damage(ctx: Ctx) -> dict:
    dmg = {}
    for s in DAMAGE_STATS:
        if any(k[0] == s for k in ctx.sums) or total(ctx, s):
            dmg[s] = _entry(ctx, s)
    layered = []
    for (s, p), raw in ctx.sums.items():
        if p and s.startswith("passive_mastery") and raw:
            layered.append({"stat": s, "value": raw, "sources": _sources(ctx, s, p)})
    if layered:
        dmg["weapon_masteries"] = layered
    return dmg


def _assemble(
    ch,
    t: Tables,
    ctx: Ctx,
    worn,
    levels,
    hard,
    running,
    item_auras,
    ws,
    scroll,
    notes,
    o,
) -> dict:
    cls = CLASSES[ch.class_id]
    right = next((w for w in worn if w.active and w.slot == "right hand"), None)
    left = next((w for w in worn if w.active and w.slot == "left hand"), None)
    weapon_w = main_weapon(t, worn)[0]
    shield = bool(left and t.is_type(left.item.code, "shld")) or bool(
        right and t.is_type(right.item.code, "shld")
    )
    weapon_code = weapon_w.item.code.strip() if weapon_w else None

    attrs = {
        n: _entry(ctx, s)
        for n, s in (
            ("strength", "strength"),
            ("dexterity", "dexterity"),
            ("vitality", "vitality"),
            ("energy", "energy"),
        )
    }
    vitals = {
        n: _entry(ctx, s)
        for n, s in (("life", "maxhp"), ("mana", "maxmana"), ("stamina", "maxstamina"))
    }

    res = _resistances(t, ctx)

    form_sid = next(
        (
            s
            for s in running
            if shapeshift_form(t, s) and levels.get(s, {}).get("level", 0) > 0
        ),
        None,
    )
    form = t.skill_name(form_sid) if form_sid is not None else None
    w_ias = weapon_own_ias(t, weapon_w, worn)
    other = left if weapon_w is right else right  # the other hand's item, weapon or not
    offhand_code = (
        other.item.code.strip()
        if other and t.is_type(other.item.code, "weap")
        else None
    )
    off_ias = weapon_own_ias(t, other, worn) if offhand_code else 0
    if (
        o.keep is not None
    ):  # the same breakpoint inputs, for the damage simulator's rates
        o.keep["speed_args"] = {
            "cls": cls,
            "weapon": weapon_code,
            "shield": shield,
            "form": form,
            "weapon_ias": w_ias,
            "offhand": offhand_code,
            "offhand_ias": off_ias,
            "skill_ias": total(ctx, "attackrate"),
        }
    speed = {}
    for kind, stat in SPEEDS:
        e = _entry(ctx, stat)
        if kind == "fbr" and not shield:
            e["breakpoint"] = {"error": "no shield: no block"}
        else:
            e["breakpoint"] = _bp(
                t,
                cls,
                kind,
                e["value"],
                weapon_code,
                shield,
                total(ctx, "attackrate") if kind == "ias" else 0,
                form,
                weapon_ias=w_ias,
                offhand=offhand_code,
                offhand_ias=off_ias,
            )
        speed[kind] = e
    speed["frw"] = _entry(ctx, "item_fastermovevelocity")
    speed["frw"]["skill_velocity"] = _entry(ctx, "velocitypercent")
    if total(ctx, "attackrate"):
        speed["ias"]["skill_ias"] = _entry(ctx, "attackrate")
    if form:
        speed["form"] = form
    # each attack skill the character has: its own IAS frames (with the form when one runs); a skill IAS
    # does not time (D707.13) only when the breakpoints time it by a rule of its own (Whirlwind's Param3)
    ias_v, skill_ias = speed["ias"]["value"], total(ctx, "attackrate")
    timed = [
        (sid, lv)
        for sid, lv in sorted(levels.items(), key=lambda kv: (-kv[1]["level"], kv[0]))
        if lv["level"] > 0
        and (
            attack_skill(t, sid)
            or _int(t.skills[sid].get("srvdofunc", "")) == bp.WHIRLWIND_DOFUNC
        )
    ][:MAX_SKILL_SPEEDS]
    if (
        o.lean and o.focus is not None
    ):  # the planner reads its main skill's frames alone (D894.1)
        timed = [(sid, lv) for sid, lv in timed if t.skill_name(sid) in o.focus]
    speed["skills"] = [
        {
            "skill": t.skill_name(sid),
            "level": lv["level"],
            "anim": t.skills[sid].get("anim", "").strip().upper(),
            "breakpoint": _bp(
                t,
                cls,
                "ias",
                ias_v,
                weapon_code,
                shield,
                skill_ias,
                form,
                t.skill_name(sid),
                w_ias,
                offhand_code,
                off_ias,
                lv["level"],
            ),
        }
        for sid, lv in timed
    ]

    if o.lean:
        return _lean(
            ch,
            t,
            ctx,
            worn,
            levels,
            hard,
            running,
            item_auras,
            ws,
            notes,
            o,
            vitals,
            res,
            speed,
        )
    find = {n: _entry(ctx, s) for n, s in FIND}

    # +skills
    bonuses = {
        "all_skills": _entry(ctx, "item_allskills"),
        "class_skills": _entry(ctx, "item_addclassskills", ch.class_id),
    }
    tabs = t.skill_tree(ch.class_id)["tabs"]
    bonuses["tabs"] = [
        {
            "tab": tb["name"],
            **_entry(ctx, "item_addskill_tab", tb["page"] + 8 * ch.class_id - 1),
        }
        for tb in tabs
    ]
    bonuses["tabs"] = [x for x in bonuses["tabs"] if x["value"]]
    skills = _skill_rows(t, levels, hard)

    # damage and defense
    dmg = _damage(ctx)
    weapon = _weapon(t, weapon_w, notes, worn)
    dex = total(ctx, "dexterity")
    defense = _defense(t, ctx, worn, holy_shield_percent(t, ctx, worn, levels, hard))
    cs = t.charstat(ch.class_id)
    ar = total(ctx, "tohit") + 5 * (dex - 7) + _int(cs.get("ToHitFactor", ""))
    attack = {
        "value": ar,
        "percent": total(ctx, "item_tohit_percent"),
        "sources": [
            {"from": "5 x (dexterity - 7)", "kind": "op", "value": 5 * (dex - 7)},
            {
                "from": f"{cls} (CharStats ToHitFactor)",
                "kind": "base",
                "value": _int(cs.get("ToHitFactor", "")),
            },
        ]
        + _sources(ctx, "tohit"),
    }
    block = None
    if shield:
        block = {
            "value": block_rate(
                _int(cs.get("BlockFactor", "")), total(ctx, "toblock"), dex, ch.level
            ),
            "sources": [
                {
                    "from": f"{cls} (CharStats BlockFactor)",
                    "kind": "base",
                    "value": _int(cs.get("BlockFactor", "")),
                }
            ]
            + _sources(ctx, "toblock"),
            "formula": BLOCK_FORMULA,
            "toblock": total(ctx, "toblock"),
        }
        sw = next(
            (w for w in (left, right) if w and t.is_type(w.item.code, "shld")), None
        )
        if (
            sw is not None
        ):  # the worn shield as the block and resistance calculator takes it (D1126.5)
            from .gamedata import basepages as BP

            code = sw.item.code.strip()
            slug = BP.slugs(t).get(code)
            if slug:
                block["shield"] = {
                    "base": slug,
                    "block": _int(_armor_row(t, code).get("block", "")),
                }
    other = {s: _entry(ctx, s) for s in DEFENSE_STATS if total(ctx, s)}
    cast, charges = casts(t, ctx, worn)

    out = {
        "name": ch.name,
        "class": cls,
        "level": ch.level,
        "weapon_set": ws,
        "attributes": attrs,
        "vitals": vitals,
        "resistances": res,
        "speed": speed,
        "find": find,
        "skill_bonuses": bonuses,
        "skills": skills,
        "damage": dmg,
        "weapon": weapon,
        "defense": defense,
        "attack_rating": attack,
        "block": block,
        "other": other,
        "chance_to_cast": cast,
        "charges": charges,
        "items": [
            {
                "name": w.name,
                "slot": w.slot,
                "counted": w.active,
                **({"reason": w.reason} if w.reason else {}),
            }
            for w in worn
        ],
        "auras": [
            {
                "skill": t.skill_name(s),
                "level": levels.get(s, {}).get("level", 0),
                "from": "running",
            }
            for s in running
        ]
        + [
            {
                "skill": n,
                "level": lv,
                "from": "item",
                "kind": aura_kind(t, sid) or "none",
            }
            for sid, lv, n in item_auras
        ],
        "available_auras": [
            t.skill_name(s)
            for s in sorted(levels)
            if aura_kind(t, s) in ("ally", "buff") and levels[s]["level"] > 0
        ],
        "notes": notes
        + [
            "Base attributes, levels, quests and items come from the save; auras and buffs count only "
            "when they are given as running.",
            "Rules inside ProjectDiablo.dll that the tables do not show are not known here.",
        ],
        "left_out": sorted(set(ctx.left_out)),
    }
    from . import damage  # per-hit damage (Forge #258, DECISIONS 64)

    tgt, cor = _target_corpse(t, o)
    out["damage_per_hit"] = damage.compute(
        t, ctx, worn, levels, hard, ch.class_id, tgt, o.curses, cor, o.focus
    )
    out["screen"] = _screen(
        ch, t, ctx, worn, levels, hard, ws, attack, out["damage_per_hit"]
    )
    out["advanced"] = _advanced(ctx, t, ch)
    out["advanced"]["bh_base_ar"] = bh_base_ar(
        t,
        ch.class_id,
        dex,
        total(ctx, "tohit"),  # D1069.2
        _sources(ctx, "tohit"),
    )
    out["advanced"]["base_damage"] = _unit_damage(t, ctx, weapon_w, worn)
    btn = _buttons(ch, ws)
    out["advanced"]["ias_frames"] = _ias_frames(
        t,
        cls,
        btn[1] if btn else None,
        levels,
        worn,
        dict(
            value=speed["ias"]["value"],
            weapon=weapon_code,
            shield=shield,
            skill_ias=total(ctx, "attackrate"),
            form=form,
            weapon_ias=w_ias,
            offhand=offhand_code,
            offhand_ias=off_ias,
        ),
    )

    def other():
        return next(
            (
                x
                for x in worn
                if x.active
                and x.slot
                == ("left hand" if weapon_w.slot == "right hand" else "right hand")
                and x is not weapon_w
            ),
            None,
        )

    out["advanced"].update(
        bh_skill_crit(
            t,
            levels,
            hard,
            btn[1] if btn else None,
            weapon_w,
            other,
            cls in DUAL_WIELD_CLASSES,
            ctx,
        )
    )
    out["advanced"].update(
        bh_skill_stats(
            t,
            levels,
            hard,
            btn[1] if btn else None,
            weapon_w,
            other,
            cls in DUAL_WIELD_CLASSES,
            ctx.level,
            ctx,
        )
    )
    # BH's own Breakpoints lines for the player (D1066.7): the form's state, the right skill, the main weapon
    st = (
        (t.skills.get(form_sid) or {}).get("aurastate", "").strip()
        if form_sid is not None
        else ""
    )
    form_state = next(
        (
            _int(r.get("id", ""))
            for r in t.extra("States.txt")
            if st and r.get("state", "").strip() == st
        ),
        None,
    )
    out["advanced"]["bh_breakpoints"] = bh_player_breakpoints(
        t, ch.class_id, form_state, btn[1] if btn else None, weapon_code
    )
    return out


def _skill_rows(t: Tables, levels: dict, hard: dict) -> list[dict]:
    return [
        {
            "skill": t.skill_name(sid),
            "hard": lv["hard"],
            "bonus": lv["bonus"],
            "level": lv["level"],
            "from": [{"from": a, "value": b} for a, b in lv["parts"]],
            **({"item_skill": True} if sid not in hard else {}),
        }
        for sid, lv in sorted(levels.items(), key=lambda kv: (-kv[1]["level"], kv[0]))
    ]


def _lean(
    ch,
    t: Tables,
    ctx: Ctx,
    worn,
    levels,
    hard,
    running,
    item_auras,
    ws,
    notes,
    o,
    vitals,
    res,
    speed,
) -> dict:
    """The sheet as Options.lean gives it (D894.1): what the min-max planner reads (minmax.summary: speed, Hell
    resistances, skill levels, damage per hit, life; compute's auras and to_mercenary; the simulator's `keep`),
    each worked out as the full sheet does; the attributes, find, +skills, defense, attack rating, block, casts,
    charges, screen and advanced page are left out, and entries carry no sources."""
    from . import damage

    tgt, cor = _target_corpse(t, o)
    return {
        "name": ch.name,
        "class": CLASSES[ch.class_id],
        "level": ch.level,
        "weapon_set": ws,
        "lean": True,
        "vitals": vitals,
        "resistances": res,
        "speed": speed,
        "skills": _skill_rows(t, levels, hard),
        "auras": [
            {
                "skill": t.skill_name(s),
                "level": levels.get(s, {}).get("level", 0),
                "from": "running",
            }
            for s in running
        ]
        + [
            {
                "skill": n,
                "level": lv,
                "from": "item",
                "kind": aura_kind(t, sid) or "none",
            }
            for sid, lv, n in item_auras
        ],
        "available_auras": [
            t.skill_name(s)
            for s in sorted(levels)
            if aura_kind(t, s) in ("ally", "buff") and levels[s]["level"] > 0
        ],
        "notes": list(notes),
        "left_out": sorted(set(ctx.left_out)),
        "damage_per_hit": damage.compute(
            t,
            ctx,
            worn,
            levels,
            hard,
            ch.class_id,
            tgt,
            o.curses,
            cor,
            o.focus,
            keep=o.keep,
        ),  # the simulator's Build takes its copy (D896.1)
    }


def _target_corpse(t: Tables, o: Options) -> tuple:
    """(the monster damage per hit is against, the corpse Corpse Explosion blows up), from damage.target and
    damage.corpse, each None when not given."""
    from . import damage

    tgt = cor = None
    try:
        if o.target:
            tgt = damage.target(t, o.target, o.target_difficulty, o.target_mods)
        if o.corpse:
            cor = damage.corpse(t, o.corpse, o.corpse_level, o.target_difficulty)
    except ValueError as e:
        raise SheetError(str(e)) from e
    return tgt, cor


# ---------------------------------------------------------------- the advanced page's critical chance (D889.1)
# BH 1007DD80-1007DDC2 adds 10079F80(unit, stat 337, skill) for these Skills.txt ids, BH's own constants:
BH_CRIT_SKILLS = (252, 135, 128)  # Claw Mastery, Throwing Mastery, One Hand Mastery
# 10079F80's item-type numbers (ItemTypes rows without the Expansion divider), read through the table's order:
BH_WEAP, BH_MISS, BH_THRO, BH_H2H = 45, 47, 48, 67


def bh_skill_crit(
    t: Tables,
    levels: dict,
    hard: dict,
    right: int | None,
    weapon,
    other_hand,
    dual: bool,
    ctx: Ctx,
) -> dict:
    """What BH.dll's 10079F80 gives the advanced page's critical chance for each of BH_CRIT_SKILLS (brain
    bh-character-stats-page, D889.1): {"bh_crit_<id>": {value, label, sources}}. For a skill the unit has, with
    the skill on the right button (D2Common #10507) and the main weapon (#10061): 0 unless its first item type
    (itypea1, 0 when empty) lets the skill count (any skill when 0; One Hand Mastery: a weapon type that is not a
    missile or thrown weapon; Claw Mastery: a type hand-to-hand is of; Throwing Mastery: a thrown weapon type),
    and the weapon counts for the skill's passiveitype the way a mastery layer does (#10744, #11139, #10747);
    then the skill's passivecalc3 (Skills.txt +0xAC, #10786) at its level with every bonus (#10306, total)."""
    from . import damage

    codes = _type_numbers(t)

    def kind(i):
        return codes[i] if 0 <= i < len(codes) else ""

    def is_a(a, b):
        return _type_is(t, a, b)

    out = {}
    for sid in BH_CRIT_SKILLS:
        row = t.skills.get(sid)
        if row is None:
            continue
        name = t.skill_name(sid)
        e = {"value": 0, "label": f"{name} (BH)", "sources": []}
        out[f"bh_crit_{sid}"] = e
        lv = (levels.get(sid) or {}).get("level", 0)
        rrow = t.skills.get(right) if right is not None else None
        ptype = row.get("passiveitype", "").strip()
        if lv <= 0 or rrow is None or not ptype or weapon is None:
            continue
        it = rrow.get("itypea1", "").strip()
        if it:
            if sid == 128:
                ok = (
                    is_a(it, kind(BH_WEAP))
                    and not is_a(it, kind(BH_MISS))
                    and not is_a(it, kind(BH_THRO))
                )
            elif sid == 252:
                ok = is_a(kind(BH_H2H), it)
            elif sid == 135:
                ok = is_a(it, kind(BH_THRO))
            else:
                ok = False
            if not ok:
                continue
        if not damage.layer_counts(t, weapon, other_hand, dual, ptype):
            continue
        v = _calc(
            SkillCalc(t, hard), sid, "passivecalc3", lv, ctx, f"{name} passivecalc3"
        )
        if v:
            e["value"] = v
            e["sources"] = [
                {
                    "from": f"{name} (level {lv}), {t.skill_name(right)} on the right button, "
                    f"{weapon.item.name(t)}",
                    "kind": "skill",
                    "value": v,
                }
            ]
    return out


# ---------------------------------------------------------------- the advanced page's other skill-keyed numbers (D1063.1)
# 10079F80's cases 136, 268 and 256 (BH 1007A09A, 1007A0C7, 1007A162; byte table 1007A280): the stat, the one skill id
# each case takes, and the Skills.txt column it evaluates (+0xAC, +0xB0, +0xA8). The page asks them for these skills
# (1007DD0C, 1007DD5D, 1007DDFE).
BH_STAT_SKILL = (
    ("bh_crushingblow_134", 134, "passivecalc3"),  # Two Hand Mastery, stat 136
    (
        "bh_crushingblow_efficiency_134",
        134,
        "passivecalc4",
    ),  # Two Hand Mastery, stat 268
    ("bh_crit_multiplier_19", 19, "passivecalc2"),
)  # Javelin and Spear Mastery, stat 256
BH_SMITE = 97  # 1007DD38: the right skill's id compared with 0x61
BH_OW_STEPS = (
    9,
    18,
    27,
    36,
    45,
)  # 1007DCBE: BH's array (1012D140 and 45) for D2Game 6FCCC940


# The mercenary page's Breakpoints lines (D1063.5): BH's own maps keyed by the unit's class (MonStats row, unit +4),
# built at start-up: the header name (10014DE0 -> 1014F598), FCR (10014410 -> 1014F590) and FHR (10013C80 -> 1014F55C)
# thresholds. A class not in the header map throws (1007E86A) and draws none of them.
BH_MERC_BREAKPOINTS = {
    271: ("Fire/Cold/Magic Arrow", (0,), (6, 13, 20, 32, 52, 86, 174, 600)),
    338: ("Jab", (0,), (5, 9, 14, 20, 30, 42, 60, 86, 142, 280)),
    359: (
        "Fireball/Ice Blast/Lightning",
        (8, 15, 26, 39, 58, 86, 138),
        (5, 8, 13, 18, 24, 32, 46, 63, 86, 133, 232, 600),
    ),
    1056: ("Holy Nova/Bone Spear", (9, 18, 30, 48, 75, 125), (9, 20, 42, 86, 280)),
    561: ("Concentrate/Whirlwind", (0,), (7, 15, 27, 48, 86, 200)),
}


def bh_merc_breakpoints(mon_class: int) -> dict | None:
    """What BH's page draws under Breakpoints for a mercenary of MonStats row `mon_class` (1007D8D8-1007DC5A): its
    header name and the FCR (stat 105) and FHR (stat 99) thresholds, each drawn as on the player's page (1007E940:
    the last one at or below the stat in orange). None for a class BH has no name for (no lines)."""
    e = BH_MERC_BREAKPOINTS.get(mon_class)
    if e is None:
        return None
    return {
        "header": e[0],
        "fcr": [{"at": x} for x in e[1]],
        "fhr": [{"at": x} for x in e[2]],
    }


# The mercenary page's IAS (Frames) line (D1068.1): 1007EC50 on the mercenary unit finds no right skill and takes
# the first skill of the unit's list (its +0xA8 info, +4) that is in BH's set for its class (map 1014F580, built at
# 10014AD0), skipping a leading MonWhirlwind unless Battle Orders comes next (1007ED1E). Skills.txt ids are BH's own.
BH_MERC_IAS_SKILLS = {
    271: (385, 386, 545),  # Merc Fire Arrow, Merc Cold Arrow, Merc Magic Arrow
    338: (10,),  # Jab
    359: (),
    1056: (),
    561: (144, 425),  # Concentrate, MonWhirlwind
}
BH_MERC_SKIP_FIRST = (
    561,
    425,
    149,
)  # 1007ED1E-1007ED63: class 561, first skill MonWhirlwind, kept before Battle Orders
BH_MON_NO_FRAMES = (
    10,
    3,
)  # 1007F085 compares the skill's +8 mode with these (player SC, RN) on any unit
BH_MON_SEQUENCE = (
    14  # 1007F058: a monster's skill in mode 14 (SQ) takes its sequence's length
)


def bh_merc_ias_skill(mon_class: int, skill_ids: list[int]) -> int | None:
    """The skill BH's IAS (Frames) line works on for a mercenary of MonStats row `mon_class` whose skill list is
    `skill_ids`, head to tail (merc_skill_list): None for none (BH's "N/A")."""
    wanted = BH_MERC_IAS_SKILLS.get(mon_class, ())
    ids = list(skill_ids)
    cls, first, keep = BH_MERC_SKIP_FIRST
    if mon_class == cls and len(ids) > 1 and ids[0] == first and ids[1] != keep:
        ids = ids[1:]
    return next((s for s in ids if s in wanted), None)


def merc_skill_list(t: Tables, info: dict, level: int) -> list[tuple[int, int]]:
    """(skill id, mode) of a mercenary's skill list on the client, head to tail, as BH walks it (D1068.2). D2Client
    builds it from its own tables, no packet adds a skill: MonStats.txt Skill1-8 at the unit's creation with
    Sk<n>mode (6FAFD440-6FAFD499; a monster mode, else SQ), then the Hireling.txt row's Skill1-6 in column order with
    Mode<n> (6FAFEF50, from packet 0x81), up to the first empty column and without the server's required-level test.
    D2Common 10008 (6FDA2660) appends at the tail; a skill already there keeps its node and place, its mode set
    again."""
    from . import merc as mercmod

    modes = bp.MON_MODES
    ms = t.monster_by_class(int(info.get("class", -1))) or {}
    by_name = {r.get("skill", "").strip(): sid for sid, r in t.skills.items()}
    out: dict[int, int] = {}
    for n in range(1, 9):
        sid = by_name.get(ms.get(f"Skill{n}", "").strip())
        if sid is None:
            continue
        m = ms.get(f"Sk{n}mode", "").strip().upper()
        out[sid] = (
            modes.index(m) if m in modes and m != bp.SEQUENCE else BH_MON_SEQUENCE
        )
    row = mercmod.row_for_level(info, level)
    for n in range(1, 7):
        name = row.get(f"Skill{n}", "").strip()
        if not name:
            break
        sid = by_name.get(name)
        if sid is not None:
            out[sid] = _int(row.get(f"Mode{n}", ""))
    return list(out.items())


def bh_merc_ias_frames(
    t: Tables, info: dict, level: int, weapon: str | None, ias: int, attackrate: int
) -> dict:
    """What BH's IAS (Frames) line shows on the mercenary's page (1007EC50 on the mercenary unit, D1068.1), in
    _ias_frames' shape: `na`, `fixed` (MonWhirlwind's "0 (Param3)"; #10747 never lets a mercenary dual-wield), or
    `table` with `current`. `ias` is stat 93 (all item IAS), `attackrate` stat 68 less its base 100 and the
    weapon's speed (the skills' and auras' part). BH's own arithmetic: the base is stat 68 (100 - WSM + that), the
    unit's speed base + 120 x IAS / (120 + IAS) (D2Common 6FD823E0, row {1, 120, 93}) held at 15..175; for each
    speed s from the base to 175 the IAS ceil(120 d / (120 - d)), d = s - base, and the frames
    ceil(256 x frames / floor(s x rate / 100)) - 1 (a monster's start frame is 0, D2Common 6FD82220)."""
    skills = merc_skill_list(t, info, level)
    sid = bh_merc_ias_skill(int(info.get("class", -1)), [s for s, _m in skills])
    if sid is None or sid not in t.skills:
        return {"na": True}
    row, name = t.skills[sid], t.skill_name(sid)
    mode = dict(skills)[sid]
    if sid in BH_FIXED_FRAMES:
        return {"skill": name, "fixed": _int(row.get("Param3", ""))}
    if mode in BH_MON_NO_FRAMES:
        return {"skill": name, "na": True}
    if mode == BH_MON_SEQUENCE:
        seq = bp._mon_sequence(t, int(info["class"]), row.get("skill", "").strip())
        if seq is None:
            return {"skill": name, "unknown": True}
        frames, rate = seq[1], bp.DEFAULT_ANIM_SPEED
    else:
        ms = t.monster_by_class(int(info["class"])) or {}
        ex = (
            t._index("MonStats2.txt", "Id").get(
                ms.get("MonStatsEx", "").strip().lower()
            )
            or {}
        )
        wclass = (
            bp.MERC_WCLASS.get(info.get("act"))
            or ex.get("BaseW", "").strip().lower()
            or "hth"
        )
        rec = (
            bp.anim_records(t).get(
                ms.get("Code", "").strip().upper() + bp.MON_MODES[mode] + wclass.upper()
            )
            if 0 <= mode < len(bp.MON_MODES)
            else None
        )
        if rec is None:  # 1007F0DF: no animation record, "N/A"
            return {"skill": name, "na": True}
        frames, rate = rec[0], rec[1] or bp.DEFAULT_ANIM_SPEED
    w = bp._weapon(t, weapon) if weapon else None
    wsm = _int(w.get("speed", "")) if w else 0
    cap, low = bp.ATTACK_CAP, bp.ATTACK_MIN
    base = bp.ATTACK_BASE - wsm + attackrate
    cur = min(max(base + bp._eff(max(ias, 0)), low), cap)
    base = cap - 1 if base > cap else base  # 1007F39A

    def at(s: int) -> int:
        sp = s * rate // 100
        return -(-(frames << 8) // sp) - 1 if sp > 0 else 0

    table, last = [], None
    for s in range(base, cap + 1):
        n = at(s)
        if n != last:
            d = s - base
            table.append(
                {"at": -(-(bp.DIMINISH * d) // (bp.DIMINISH - d)), "frames": n}
            )
            last = n
    return {"skill": name, "table": table, "current": at(cur)}


# The player page's Breakpoints lines (D1066.7): BH's own FCR (1014F590) and FHR (1014F55C) maps, by a key that
# starts as the class (unit +4) and turns 139 or 140 in the wolf and bear states (1007D6B9-1007D6E9, 1007D86D-1007D8B5);
# FCR's turns 143 when the right skill is Chain Lightning or Frozen Orb, any class or form (1007D746); FHR's turns 142
# for a Paladin (3) whose weapon number is 313 or 315, 141 for a Druid (5) whose number is not 301, 307, 313, 314 or 315
# (1007DAF6-1007DB3D). The tables are BH's, with no 0: below the first threshold nothing is orange (1007E940).
BH_FCR = {
    0: (7, 14, 22, 32, 48, 68, 99, 152),
    1: (9, 20, 37, 63, 105, 200),
    2: (9, 18, 30, 48, 75, 125),
    3: (9, 18, 30, 48, 75, 125),
    4: (9, 20, 37, 63, 105, 200),
    5: (4, 10, 19, 30, 46, 68, 99, 163),
    6: (8, 16, 27, 42, 65, 102, 174),
    139: (6, 14, 26, 40, 60, 95, 157),
    140: (7, 15, 26, 40, 63, 99, 163),
    143: (7, 15, 23, 35, 52, 78, 117, 194),
}
BH_FHR = {
    0: (6, 13, 20, 32, 52, 86, 174, 600),
    1: (5, 9, 14, 20, 30, 42, 60, 86, 142, 280),
    2: (5, 10, 16, 26, 39, 56, 86, 152, 377),
    3: (7, 15, 27, 48, 86, 200),
    4: (7, 15, 27, 48, 86, 200),
    5: (5, 10, 16, 26, 39, 56, 86, 152, 377),
    6: (7, 15, 27, 48, 86, 200),
    139: (9, 20, 42, 86, 280),
    140: (5, 10, 16, 24, 37, 54, 86, 152, 360),
    141: (3, 7, 13, 19, 29, 42, 63, 99, 174, 456),
    142: (3, 7, 13, 20, 32, 48, 75, 129, 280),
}
BH_FCR_SKILLS = (53, 64)  # 1007D746: Chain Lightning, Frozen Orb -> key 143
BH_FHR_PALADIN = (313, 315)  # 1007DAFB: -> key 142
BH_FHR_DRUID_KEEPS = (
    301,
    307,
    313,
    314,
    315,
)  # 1007DB1A-1007DB3B: any other number -> key 141
BH_FORM_STATES = (139, 140)  # wolf, bear (States.txt ids)
# BH 100817D0: the main weapon's (D2Common #10061) item index to BH's weapon number, through the byte table at
# 100818E8: (first, last index, number). The index counts Weapons.txt's rows without the Expansion row; past 305
# (PD2's added weapons) the number is -1, and no weapon gives 300 (1007DAEB).
BH_WEAPON_NUMBERS = (
    (0, 4, 300),
    (5, 9, 301),
    (10, 13, 302),
    (14, 14, 303),
    (15, 17, 304),
    (18, 18, 303),
    (19, 21, 305),
    (22, 22, 306),
    (23, 24, 307),
    (25, 32, 308),
    (33, 38, 309),
    (39, 42, 310),
    (43, 46, 311),
    (47, 51, 312),
    (52, 56, 313),
    (57, 62, 314),
    (63, 67, 315),
    (68, 75, 316),
    (76, 79, 317),
    (80, 85, 318),
    (86, 87, 310),
    (88, 88, 303),
    (89, 90, 306),
    (91, 92, 315),
    (93, 97, 300),
    (98, 102, 301),
    (103, 106, 302),
    (107, 107, 303),
    (108, 110, 304),
    (111, 111, 303),
    (112, 114, 305),
    (115, 115, 306),
    (116, 117, 307),
    (118, 125, 308),
    (126, 131, 309),
    (132, 135, 310),
    (136, 139, 311),
    (140, 144, 312),
    (145, 149, 313),
    (150, 155, 314),
    (156, 160, 315),
    (161, 168, 316),
    (169, 172, 317),
    (173, 174, 305),
    (175, 184, 319),
    (185, 195, 320),
    (196, 200, 300),
    (201, 205, 301),
    (206, 209, 302),
    (210, 210, 303),
    (211, 213, 304),
    (214, 214, 303),
    (215, 217, 305),
    (218, 218, 306),
    (219, 220, 307),
    (221, 228, 308),
    (229, 234, 309),
    (235, 238, 310),
    (239, 242, 311),
    (243, 247, 312),
    (248, 252, 313),
    (253, 258, 314),
    (259, 263, 315),
    (264, 271, 316),
    (272, 275, 317),
    (276, 280, 321),
    (281, 282, 322),
    (283, 284, 323),
    (285, 285, 324),
    (286, 290, 321),
    (291, 292, 322),
    (293, 294, 323),
    (295, 295, 324),
    (296, 300, 321),
    (301, 302, 322),
    (303, 304, 323),
    (305, 305, 324),
)


def bh_weapon_number(t: Tables, code: str | None) -> int:
    """BH's weapon number of the main weapon `code` (100817D0): 300 with none, -1 for an index past 305."""
    if not code:
        return 300
    # Weapons.txt rows in file order with a code: the Expansion row has none, the game's item index skips it
    idx = next(
        (
            i
            for i, c in enumerate(c for c, d in t.items.items() if d.kind == "weapon")
            if c == code
        ),
        None,
    )
    if idx is None:
        return -1
    return next((n for a, b, n in BH_WEAPON_NUMBERS if a <= idx <= b), -1)


def bh_player_breakpoints(
    t: Tables,
    class_id: int,
    form_state: int | None,
    right: int | None,
    weapon_code: str | None,
) -> dict:
    """What BH's page draws under Breakpoints for the player (1007D509-1007DC5A, D1066.7): the right skill's name
    (its SkillDesc name, 1007D509) and the FCR (stat 105) and FHR (stat 99) thresholds of BH's own tables."""
    key = form_state if form_state in BH_FORM_STATES else class_id
    fcr = 143 if right in BH_FCR_SKILLS else key
    fhr, num = key, bh_weapon_number(t, weapon_code)
    if key == 3 and num in BH_FHR_PALADIN:
        fhr = 142
    elif key == 5 and num not in BH_FHR_DRUID_KEEPS:
        fhr = 141
    header = t.skill_name(right) if right is not None and right in t.skills else ""
    return {
        "header": header,
        "fcr": [{"at": x} for x in BH_FCR[fcr]],
        "fhr": [{"at": x} for x in BH_FHR[fhr]],
        "keys": {"fcr": fcr, "fhr": fhr, "weapon": num},
    }


def _bh_hands(t: Tables, weapon, other_hand, dual: bool, ptype: str) -> str | None:
    """10079F80's weapon test after the value (1007A18F-1007A23E): None when it returns 0 at once (no main weapon,
    or one not of `ptype` outside the dual-wield 2han-as-1han path), "fail" at 1007A23E (the other hand rules the
    weapon out), else "pass" (1007A1F8)."""
    if weapon is None:
        return None
    code = weapon.item.code
    two = t.is_type(code, "2han")
    if t.is_type(code, ptype):
        if ptype == "2han":
            return "pass" if other_hand() is None else "fail"
        if ptype != "1han":
            return "pass"
    elif not (dual and ptype == "1han" and two):
        return None
    if two:  # 1007A209: a 2han weapon counts for 1han only beside another item
        return "fail" if other_hand() is None else "pass"
    return "pass"  # 1007A236: not 2han; the weapon itself in the other hand cannot happen in a save (D795.1)


def bh_skill_stats(
    t: Tables,
    levels: dict,
    hard: dict,
    right: int | None,
    weapon,
    other_hand,
    dual: bool,
    unit_level: int,
    ctx: Ctx,
) -> dict:
    """What BH.dll's advanced page adds to the stats on the Crushing Blow, Open Wounds and Critical Strike lines
    (brain bh-character-stats-page, D1063.1-D1063.3), each {value, label, sources}:
    - bh_crushingblow_134, bh_crushingblow_efficiency_134, bh_crit_multiplier_19: 10079F80 for stats 136, 268 and
      256. Its gates are stat 337's (D889.1), but these cases return 0 where the weapon passes, and minus the
      skill's passivecalc where the other hand rules it out (1007A23E, 1007A25A): BH's getter reads layer 0, while
      the game keeps a mastery's stats at its item type's layer, so BH never shows the passive and subtracts it
      for a weapon of the type that the other hand rules out.
    - bh_smite: Smite's calc3 at the right skill's hard points (the skill's +0x28) when Smite is on the right
      button (1007DD38, D2Common #10786).
    - bh_openwounds_level: (D2Game 6FCCC940 of BH_OW_STEPS at the unit's level + 40) x 25 / 256, cut toward 0
      (1007DCE9-1007DD09), which the page adds to stat 501."""
    calc = SkillCalc(t, hard)
    out = {}
    rrow = t.skills.get(right) if right is not None else None
    for key, sid, col in BH_STAT_SKILL:
        row = t.skills.get(sid)
        name = t.skill_name(sid) if row is not None else str(sid)
        e = out[key] = {"value": 0, "label": f"{name} (BH)", "sources": []}
        lv = (levels.get(sid) or {}).get("level", 0)
        ptype = (row or {}).get("passiveitype", "").strip()
        if row is None or lv <= 0 or rrow is None or not ptype:
            continue
        if _bh_hands(t, weapon, other_hand, dual, ptype) != "fail":
            continue
        v = _calc(calc, sid, col, lv, ctx, f"{name} {col}")
        if v:
            e["value"] = -v
            e["sources"] = [
                {
                    "from": f"{name} (level {lv}) taken off: {weapon.item.name(t)} with an item in the "
                    "other hand",
                    "kind": "skill",
                    "value": -v,
                }
            ]
    e = out["bh_smite"] = {
        "value": 0,
        "label": f"{t.skill_name(BH_SMITE)} (BH)",
        "sources": [],
    }
    if right == BH_SMITE and rrow is not None:
        lv = hard.get(BH_SMITE, 0)
        v = _calc(calc, BH_SMITE, "calc3", lv, ctx, f"{t.skill_name(BH_SMITE)} calc3")
        if v:
            e["value"] = v
            e["sources"] = [
                {
                    "from": f"{t.skill_name(BH_SMITE)} on the right button (hard points {lv})",
                    "kind": "skill",
                    "value": v,
                }
            ]
    ow = (bh_level_formula(unit_level, BH_OW_STEPS) + 40) * 25
    ow = -((-ow) >> 8) if ow < 0 else ow >> 8
    out["bh_openwounds_level"] = {
        "value": ow,
        "label": "Open Wounds' level part (BH)",
        "sources": [{"from": f"level {unit_level}", "kind": "level", "value": ow}],
    }
    return out


def bh_tohit_factor(t: Tables, class_id: int) -> int | None:
    """The ToHitFactor BH's Base AR line adds for a class (D1069.2): BH builds a list at 1014F6DC from CharStats'
    ToHitFactor (record +0x3C), skipping rows where it is 0 (10095D85-10095DA3, so the Expansion row is left out),
    and indexes it by the logged-in character's class byte, D2Launch BnData +0x1EA (1007D2C5). None for a class
    beyond the list."""
    vals = [v for v in (_int(r.get("ToHitFactor", "")) for r in t.charstats) if v != 0]
    return vals[class_id] if 0 <= class_id < len(vals) else None


def bh_base_ar(
    t: Tables,
    class_id: int | None,
    dex: int,
    tohit: int,
    tohit_sources: list | None = None,
) -> dict | None:
    """BH's 'Base AR: dex: %d equip:% d total: %d' (10128600, 1007D2C5-1007D319): dex = 5 x (stat 2 - 7) + the
    ToHitFactor of `class_id` (bh_tohit_factor), equip = stat 19, total their sum. On the mercenary's page
    stats 2 and 19 are the mercenary's and the class is still the player's (D1069.2). None without the factor."""
    f = bh_tohit_factor(t, class_id) if class_id is not None else None
    if f is None:
        return None
    part = 5 * (dex - 7) + f
    return {
        "dex": part,
        "equip": tohit,
        "total": part + tohit,
        "sources": [
            {"from": "5 x (dexterity - 7)", "kind": "op", "value": 5 * (dex - 7)},
            {
                "from": f"{CLASSES[class_id] if class_id < len(CLASSES) else class_id} "
                "(CharStats ToHitFactor, BH's list)",
                "kind": "base",
                "value": f,
            },
            *(tohit_sources or []),
        ],
    }


def bh_level_formula(level: int, steps: tuple) -> int:
    """D2Game 6FCCC940 (edx the level, ecx five steps): 0 at level 1 or below; then steps[0] a level to 15,
    steps[1] to 30, steps[2] to 45, steps[3] to 60 and steps[4] above, each band on top of the full ones below
    (14 levels of the first band, 15 of each other)."""
    s = steps
    if level <= 1:
        return 0
    if level <= 15:
        return (level - 1) * s[0]
    if level <= 30:
        return (level - 15) * s[1] + 14 * s[0]
    if level <= 45:
        return (level - 30) * s[2] + 15 * s[1] + 14 * s[0]
    if level <= 60:
        return (level - 45) * s[3] + 15 * (s[1] + s[2]) + 14 * s[0]
    return (level - 60) * s[4] + 15 * (s[1] + s[2] + s[3]) + 14 * s[0]


def _type_numbers(t: Tables) -> list[str]:
    """ItemTypes codes by the number the game's compiled table gives them: every row in order, the codeless "None"
    rows too, the "Expansion" divider left out (so 45 = weap, 67 = h2h, 114 = 2han, 116 = 1han)."""
    key = "_type_numbers"
    if key not in t._extra:
        t._extra[key] = [
            r.get("Code", "").strip()
            for r in t.extra("ItemTypes.txt")
            if r.get("ItemType", "").strip() != "Expansion"
        ]
    return t._extra[key]


def _type_is(t: Tables, ty: str, target: str) -> bool:
    """Item type `ty` is of type `target` (itself or through Equiv1/Equiv2): D2Common #11034."""
    todo, seen = [ty], set()
    while todo:
        x = todo.pop()
        if not x or x in seen:
            continue
        if x == target:
            return True
        seen.add(x)
        todo.extend(t.type_equiv.get(x, ()))
    return False


# ---------------------------------------------------------------- the advanced page's IAS (Frames) line (D866.1)
# BH 1007EC50 (brain bh-advanced-ias-frames-line) draws it for the skill on the right mouse button (D2Common #10507).
# Skills.txt ids are BH's own constants, not a table's:
BH_FIXED_FRAMES = (
    151,
    380,
    425,
)  # 1007EE72: "0 (Param3)", + 1 holding something in each hand (Whirlwind,
# Blade Dance, MonWhirlwind)
BH_PER_HIT = (
    26,
    30,
    106,
    248,
    255,
)  # 10014D80's map: frames shown hit by hit, "a|b|c" (Strafe, Fend, Zeal, Fury,
# Dragon Talon)
BH_NO_FRAMES_MODES = ("SC", "RN")  # 1007F085: a skill in these modes is "N/A"


def _ias_frames(
    t: Tables, cls: str, sid: int | None, levels: dict, worn, args: dict
) -> dict:
    """What BH's "IAS (Frames)" line shows for the right-button skill `sid`: `na` (BH's "N/A"), `fixed` (Whirlwind's
    "0 (n)"), or `table`: [{at, frames[, per_hit]}], every item IAS where the frames change, with `current` (the
    frames, or the hits, of the character as it is: BH colours the entry with the same ones orange). `unknown` when
    the breakpoints tool does not work the skill out (BH would show a list there)."""
    if sid is None or sid not in t.skills:
        return {"na": True}
    row, name = t.skills[sid], t.skill_name(sid)
    if sid in BH_FIXED_FRAMES:
        hands = [w for w in worn if w.active and w.slot in ("right hand", "left hand")]
        weapon = any(t.is_type(w.item.code, "weap") for w in hands)
        both = (
            len(hands) == 2 and weapon and cls in DUAL_WIELD_CLASSES
        )  # 100811F5: #10747, #10061, #11139
        return {
            "skill": name,
            "fixed": _int(row.get("Param3", "")) + (1 if both else 0),
        }
    if (row.get("anim", "") or "").strip().upper() in BH_NO_FRAMES_MODES:
        return {"skill": name, "na": True}
    lv = (levels.get(sid) or {}).get("level", 0)
    try:
        r = bp.kept(
            t,
            cls,
            "ias",
            weapon=args["weapon"],
            value=args["value"],
            shield=args["shield"],
            skill_ias=args["skill_ias"],
            form=args["form"],
            skill=None if sid == 0 else name,
            weapon_ias=args["weapon_ias"],
            offhand=args["offhand"],
            offhand_ias=args["offhand_ias"] if args["offhand"] else 0,
            level=lv or None,
        )
    except (ValueError, KeyError):
        return {"skill": name, "unknown": True}
    if (sid and not r.get("skill")) or r.get("none") or r.get("hit_every_frames"):
        return {"skill": name, "unknown": True}
    hits = sid in BH_PER_HIT
    table = []
    for b in r.get("breakpoints") or []:
        if not (isinstance(b, dict) and "from" in b and b.get("frames") is not None):
            continue
        e = {"at": b["from"], "frames": b["frames"]}
        if hits and b.get("per_hit"):
            e["per_hit"] = list(b["per_hit"])
        table.append(e)
    cur = r.get("current") or {}
    if not table or cur.get("frames") is None:
        return {"skill": name, "unknown": True}
    out = {"skill": name, "table": table, "current": cur["frames"]}
    if hits and cur.get("per_hit"):
        out["current_hits"] = list(cur["per_hit"])
    return out


# ---------------------------------------------------------------- the character screen (Forge #853, D853.1)
# What PD2's sheet (ProjectDiablo 102AB860, brain character-screen-layout-and-attack-boxes) shows that the rest of
# the sheet does not: experience and the next level's, the unspent stat points, life, mana and stamina as last saved,
# the base values that colour a number blue or red, and the two attack boxes of the skills on the mouse buttons.
# The screen's labels as string.tbl words them (4057-4076; 4063 "%s\nAttack Rating" takes the skill's name).
SCREEN_WORDS = (
    "strchrlvl",
    "strchrexp",
    "strchrnxtlvl",
    "strchrstr",
    "strchrskm",
    "strchrdex",
    "strchratr",
    "strchrdef",
    "strchrvit",
    "strchrstm",
    "strchrlif",
    "strchreng",
    "strchrman",
    "strchrfir",
    "strchrcol",
    "strchrlit",
    "strchrpos",
    "strchrstat",
    "strchrrema",
)
SCREEN_BASES = (
    ("strength", "strength"),
    ("dexterity", "dexterity"),
    ("vitality", "vitality"),
    ("energy", "energy"),
    ("life", "maxhp"),
    ("mana", "maxmana"),
    ("stamina", "maxstamina"),
)
# A mouse skill's attack rating is its SkillDesc descatt callback's (D2Client table 6FBA52A0, called by the box
# 6FADFD30; brain character-screen-attack-rating-callbacks, D865.1): 1 6FADC4F0 with the weapon; 2 the same, but a
# character that can dual-wield (D2Common 10747: a Barbarian or Assassin) with a weapon in each hand gets two numbers
# through 6FADD500; 3 (Throw, Split Throw) 6FADC2D0, the weapon mastery only under state 78; 4 (Left Hand Throw) the
# other hand's number of 6FADD500 alone; 5 (the kicks) 6FADC3D0, the unit's attack rating with the weapon's stats off
# and no mastery. A box whose numbers are both 0 draws neither the label nor a number.
DUAL_WIELD_CLASSES = ("Barbarian", "Assassin")
BOX_ENTRY = "character-screen-attack-rating-callbacks"


def _screen(
    ch,
    t: Tables,
    ctx: Ctx,
    worn,
    levels: dict,
    hard: dict,
    ws: int,
    attack: dict,
    dph: dict,
) -> dict:
    lvl = max(int(ch.level), 1)
    try:
        nxt = t.exp_for_level(min(lvl + 1, t.max_level()))
    except ValueError:
        nxt = None
    out = {
        "experience": ch.get_stat("experience"),
        "next_level": nxt,
        "stat_points": ch.get_stat("statpts"),
        "current": {
            "life": ch.get_stat("hitpoints"),
            "mana": ch.get_stat("mana"),
            "stamina": ch.get_stat("stamina"),
        },
        "base": {k: ch.get_stat(s) for k, s in SCREEN_BASES},
    }
    out["base"]["level"] = lvl
    out["words"] = {k: t.strings[k] for k in SCREEN_WORDS if t.strings.get(k)}
    btn = _buttons(ch, ws)
    out["buttons"] = (
        [
            _attack_box(t, ctx, worn, levels, hard, ch.class_id, sid, attack, dph)
            for sid in btn
        ]
        if btn
        else []
    )
    return out


def _damagerelated(t: Tables) -> frozenset:
    """The stats whose ItemStatCost.txt row has damagerelated set: the only ones D2Common 10734 takes out of the
    unit's totals when it switches an item's list off (6FD8A0C5, D883.2, D886.1)."""
    key = "_sheet_damagerelated"
    if key not in t._extra:
        t._extra[key] = frozenset(
            r.get("Stat", "").strip()
            for r in t.extra("ItemStatCost.txt")
            if r.get("damagerelated", "").strip() == "1"
        )
    return t._extra[key]


def _lists_off(t: Tables, ctx: Ctx, worn, off: list) -> Ctx:
    """A copy of `ctx` with the stat lists of the worn items `off` switched off, as D2Common 10164 (unit, item, 0)
    does: the damagerelated stats (ItemStatCost.txt) of each item's own lists, its sockets' and its own set item
    bonus leave the unit's totals; the item's other stats (dexterity, strength, resists, defense: D883.2, D886.1)
    and the rest (other items, the full set bonuses, skills, auras) stay."""
    dr = _damagerelated(t)

    def related(st: list) -> list:
        return [s for s in st if s.get("stat", "") in dr]

    gone = Ctx(t=t, level=ctx.level, class_id=ctx.class_id)
    for w in off:
        if w is None or not w.active:
            continue
        owners = [w.item, *w.item.children]
        for n, (label, kind, st) in enumerate(_own_lists(t, w)):
            origin = id(owners[n]) if n < len(owners) else 0
            _add_list(t, gone, label, kind, related(st), origin)
        for st in item_set_lists(t, w, worn):
            _add_list(t, gone, f"{w.name}: set bonus", "set", related(st), id(w.item))
    left = list(ctx.parts)
    for part in gone.parts:
        if part in left:
            left.remove(part)
        elif part.origin:
            plain = copy.copy(part)
            plain.origin = 0
            if plain in left:
                left.remove(plain)
    out = copy.copy(ctx)
    out.parts = left
    _rebuild(out)
    return out


def _unit_tohit(t: Tables, ctx: Ctx, class_id: int) -> int:
    """D2Common 10621, the unit's attack rating, as the sheet's attack rating is worked out."""
    return (
        total(ctx, "tohit")
        + 5 * (total(ctx, "dexterity") - 7)
        + _int(t.charstat(class_id).get("ToHitFactor", ""))
    )


def _state_on(t: Tables, levels: dict, state: int) -> bool:
    """Whether the character has state `state` (States.txt row) from a passive skill: a skill whose passivestate it
    is, at a level above 0 (the passives the sheet counts)."""
    rows = t.extra("States.txt")
    name = rows[state].get("state", "").strip() if 0 <= state < len(rows) else ""
    return bool(name) and any(
        t.skills.get(s, {}).get("passivestate", "").strip() == name
        and lv.get("level", 0) > 0
        for s, lv in levels.items()
    )


def _attack_box(
    t: Tables,
    ctx: Ctx,
    worn,
    levels: dict,
    hard: dict,
    class_id: int,
    sid: int,
    attack: dict,
    dph: dict,
) -> dict:
    """One attack box of the character screen for skill `sid` on a mouse button: its attack rating as its SkillDesc
    descatt callback works it out (`attack_rating`, and `attack_rating_2` when the box shows a second number,
    D865.1) and its damage, the sheet's hit of that skill."""
    if sid not in t.skills:
        return {"skill": None}
    name = t.skill_name(sid)
    box: dict = {"skill": name}
    box.update(_box_attack_rating(t, ctx, worn, levels, hard, class_id, sid, attack))
    hits = [dph.get("attack")] + list(dph.get("skills") or [])
    hit = next(
        (h for h in hits if h and h.get("skill") == name and not h.get("summoned")),
        None,
    )
    if hit and hit.get("total"):
        box["damage"] = list(hit["total"][:2])
    return box


def _box_attack_rating(
    t: Tables,
    ctx: Ctx,
    worn,
    levels: dict,
    hard: dict,
    class_id: int,
    sid: int,
    attack: dict,
) -> dict:
    """The numbers of the descatt callback of skill `sid` (D865.1); {} when the box shows none."""
    att = t.skill_desc(sid).get("descatt", "").strip()
    if att not in ("1", "2", "3", "4", "5"):
        return {}
    from . import damage
    from . import sheet as sh

    row, name = t.skills[sid], t.skill_name(sid)
    lv = (levels.get(sid) or {}).get("level", 0)
    sk = 0  # D2Common 10653 gives 0 at level 0 or below (Attack, Throw)
    if lv > 0:
        sk = (
            SkillCalc(t, hard).formula(sid, "ToHitCalc", lv)
            if row.get("ToHitCalc", "").strip()
            else _int(row.get("ToHit", "")) + _int(row.get("LevToHit", "")) * (lv - 1)
        )
    dm = damage.Damage(t, ctx, sh, worn, levels, hard, class_id)
    # 6FADD500's two hands: a unit that can dual-wield, an item in each hand that works (D2Common 11006: the box
    # never sees a broken item, which the sheet does not count) and is not a throwing potion (tpot, 0x26); the other
    # hand's item must be a weapon (weap, 0x2D) for 6FADC230 and 6FADC190 to take it as the second weapon.
    two = (
        CLASSES[class_id] in DUAL_WIELD_CLASSES
        and dm.weapon is not None
        and dm.other is not None
        and not any(t.is_type(w.item.code, "tpot") for w in (dm.weapon, dm.other))
    )
    # The client keeps the other weapon's stat list off whenever no code is switching it (D875.1, D882.1): 6FB31FF0
    # switches off a weapon put on beside the main one (D2Common 10061) for a class that can dual-wield (10747), so
    # every box reads the unit's stats without it. The main weapon is the save's first-listed working one (D885.1).
    held = (
        [dm.other]
        if CLASSES[class_id] in DUAL_WIELD_CLASSES
        and dm.weapon is not None
        and dm.other is not None
        else []
    )
    held_off = _lists_off(t, ctx, worn, held) if held else ctx

    def rating(hand, ctx_ar: Ctx, ctx_pct: Ctx, mastery: bool, off) -> tuple[int, list]:
        """6FADC4F0 (6FADC2D0, 6FADC3D0): the unit's attack rating + that x (mastery + item_tohit_percent + the
        skill's to-hit) / 100, cut toward 0; 0 with a throwing potion as the weapon."""
        w = hand.weapon
        if w is not None and t.is_type(w.item.code, "tpot") and att != "5":
            return 0, []
        ar = attack["value"] if ctx_ar is ctx else _unit_tohit(t, ctx_ar, class_id)
        mast, mfrom = 0, ""
        if mastery:
            throw = w is not None and hand.throwable(w) and hand.is_throw(row)
            mast, mfrom = hand._type_param_matches(
                "passive_mastery_throw_th" if throw else "passive_mastery_melee_th"
            )
        itp = total(ctx_pct, "item_tohit_percent")
        pct = mast + itp + sk
        q = abs(ar * pct) // 100  # imul, then / 100 cut toward 0
        what = "attack rating" + (
            f" with {' and '.join(x.name for x in off)}'s stats off" if off else ""
        )
        return ar + (q if ar * pct >= 0 else -q), [
            {"from": what, "kind": "base", "value": ar},
            *(
                [
                    {
                        "from": f"weapon mastery to-hit ({mfrom})"
                        if mfrom
                        else "weapon mastery to-hit",
                        "kind": "skill",
                        "value": mast,
                    }
                ]
                if mast
                else []
            ),
            *(
                [
                    {
                        "from": "attack rating % (items, auras)",
                        "kind": "item",
                        "value": itp,
                    }
                ]
                if itp
                else []
            ),
            *(
                [
                    {
                        "from": f"{name}'s to-hit (Skills.txt)",
                        "kind": "skill",
                        "value": sk,
                    }
                ]
                if sk
                else []
            ),
        ]

    first = second = None
    if att == "1" or (att == "2" and not two):
        first = rating(dm, held_off, held_off, True, held)
    elif att in ("2", "4") and two:
        # 6FADC230 first: the other hand's weapon with the main weapon's stats off; then 6FADC190: the main weapon
        # with the other hand's stats off. Descatt 2 shows both, the main weapon's first; descatt 4 only the other's.
        main_off = _lists_off(t, ctx, worn, [dm.weapon])
        other = rating(dm.hand(dm.other), main_off, main_off, True, [dm.weapon])
        if att == "2":
            other_off = _lists_off(t, ctx, worn, [dm.other])
            first, second = rating(dm, other_off, other_off, True, [dm.other]), other
        else:
            first = other
    elif att == "3":
        first = rating(
            dm,
            held_off,
            held_off,
            _state_on(t, levels, _brain(BOX_ENTRY, "throw_mastery_state")),
            held,
        )
    elif att == "5":
        # the weapon's stats are off for the unit's attack rating only: they are back before item_tohit_percent is
        # read; the other weapon's stay off for both (D875.1)
        off = ([dm.weapon] if dm.weapon is not None else []) + held
        first = rating(
            dm, _lists_off(t, ctx, worn, off) if off else ctx, held_off, False, off
        )
    out: dict = {}
    if first is None or (not first[0] and not (second and second[0])):
        return out
    out["attack_rating"], out["attack_rating_parts"] = first
    if second and second[0]:
        out["attack_rating_2"], out["attack_rating_2_parts"] = second
        out["attack_rating_hands"] = [dm.weapon.name, dm.other.name]
    return out


# The advanced stats page (BH.dll's StatsDisplay, opened with the key of ProjectDiablo.cfg's "Character Stats", 8;
# BH 1007C940, brain bh-character-stats-page): the stats its lines read, each as the sheet's total with its sources.
ADVANCED_STATS = (
    "item_addexperience",
    "fireresist",
    "coldresist",
    "lightresist",
    "poisonresist",
    "maxfireresist",
    "maxcoldresist",
    "maxlightresist",
    "maxpoisonresist",
    "item_halffreezeduration",
    "item_cannotbefrozen",
    "item_poisonlengthresist",
    "curse_resistance",
    "curse_effectiveness",
    "item_absorbfire",
    "item_absorbfire_percent",
    "item_absorbcold",
    "item_absorbcold_percent",
    "item_absorblight",
    "item_absorblight_percent",
    "item_absorbmagic",
    "item_absorbmagic_percent",
    "normal_damage_reduction",
    "damageresist",
    "magic_damage_reduction",
    "magicresist",
    "item_attackertakesdamage",
    "item_attackertakeslightdamage",
    "passive_fire_mastery",
    "passive_cold_mastery",
    "passive_ltng_mastery",
    "passive_pois_mastery",
    "passive_mag_mastery",
    "passive_fire_pierce",
    "passive_cold_pierce",
    "passive_ltng_pierce",
    "passive_pois_pierce",
    "passive_mag_pierce",
    "passive_phys_pierce",
    "dexterity",
    "tohit",
    "armorclass",
    "mindamage",
    "maxdamage",
    "secondary_mindamage",
    "secondary_maxdamage",
    "item_fastercastrate",
    "item_fasterblockrate",
    "item_fastergethitrate",
    "item_fastermovevelocity",
    "attackrate",
    "item_fasterattackrate",
    "item_crushingblow",
    "item_crushingblow_efficiency",
    "item_openwounds",
    "deep_wounds",
    "item_deadlystrike",
    "item_maxdeadlystrike",
    "item_ds_multiplier",
    "passive_critical_strike",
    "item_crit_chance",
    "item_crit_multiplier",
    "lifedrainmindam",
    "manadrainmindam",
    "item_pierce",
    "skill_pierce",
    "item_healafterkill",
    "item_manaafterkill",
    "item_normaldamage",
    "firemindam",
    "firemaxdam",
    "coldmindam",
    "coldmaxdam",
    "lightmindam",
    "lightmaxdam",
    "magicmindam",
    "magicmaxdam",
    "poisonmindam",
    "poisonmaxdam",
    "poisonlength",
    "skill_poison_override_length",
    "item_magicbonus",
    "item_goldbonus",
)


def _unit_damage(
    t: Tables, ctx: Ctx, weapon_w, worn: list[Worn] | tuple[Worn, ...] = ()
) -> dict:
    """The unit's mindamage / maxdamage (21, 22) and secondary_mindamage / secondary_maxdamage (23, 24) as the game
    holds them, which BH's "Base Damage: 1h: 2h:" line reads: the worn weapon's own damage (weapon_damage: base,
    ethereal, its enhanced damage and its own flat damage) + the flat damage of every other item, charm and skill
    + the unit's base list (a mercenary's Hireling.txt damage on 23-24) + the ops onto these stats (per-level
    and per-energy damage, which weapon_damage leaves out)."""
    wd = (weapon_damage(t, weapon_w, worn) or {}) if weapon_w else {}
    own = weapon_w.name if weapon_w else None
    own_origins = (
        {id(weapon_w.item), *(id(c) for c in weapon_w.item.children)}
        if weapon_w
        else set()
    )
    own_sources = {own, f"{own}: set bonus"} if weapon_w else set()
    other_parts = [
        p
        for p in ctx.parts
        if not (p.origin in own_origins if p.origin else p.source in own_sources)
    ]

    def other(stat: str) -> int:
        return sum(
            p.raw for p in other_parts if p.stat == stat and not p.param
        ) >> _shift(t, stat)

    out, src = {}, []
    for key, mn, mx in (
        ("one_handed", "mindamage", "maxdamage"),
        ("two_handed", "secondary_mindamage", "secondary_maxdamage"),
    ):
        w = wd.get(key) or [0, 0]
        hand = "1h" if key == "one_handed" else "2h"
        if w[0] or w[1]:
            src.append(
                {
                    "from": f"{hand}: {own}, the weapon's own damage",
                    "kind": "item",
                    "value": f"{w[0]}-{w[1]}",
                }
            )
        ends = []
        for i, (stat, word) in enumerate(((mn, "minimum"), (mx, "maximum"))):
            sh = _shift(t, stat)
            total(ctx, stat)  # fills ctx.op_parts[stat]
            base = ctx.base.get((stat, 0), 0) >> sh
            pre = w[i] + other(stat) + base
            # (source stat, op, value): the ops as total() gives them, but a percent op (3, 5) takes its
            # share of this whole pre-op end, which holds the weapon's own damage that total()'s prev
            # leaves out; each one reads the same pre-op value, as in total()
            ops = [
                (s, op, raw >> sh)
                for s, op, raw in ctx.op_parts.get(stat, ())
                if op not in (3, 5)
            ]
            for s, op, op_param, op_base in ctx.ops.get(stat, ()):
                if op in (3, 5):
                    b = _op_base(ctx, op, op_base)
                    v = (b * total(ctx, s)) >> op_param if b > 0 else 0
                    ops.append((s, op, _ratio(pre << sh, v, 100) >> sh))
            ends.append(pre + sum(x for _s, _o, x in ops))
            if ctx.lean:
                continue
            if base:
                src.append(
                    {
                        "from": f"{hand} {word}: {ctx.base_label}",
                        "kind": "base",
                        "value": base,
                    }
                )
            for lbl, kind, raw in _merged(other_parts, stat, 0):
                if raw >> sh:
                    src.append(
                        {
                            "from": f"{hand} {word}: {lbl}",
                            "kind": kind,
                            "value": raw >> sh,
                        }
                    )
            for s, op, x in ops:
                if x:
                    src.append(
                        {
                            "from": f"{hand} {word}: {_op_what(ctx, s, op)}",
                            "kind": "op",
                            "value": x,
                        }
                    )
        out[key] = ends
    if not ctx.lean:
        out["sources"] = src
    return out


def _advanced(ctx: Ctx, t: Tables, ch) -> dict:
    out = {}
    for s in ADVANCED_STATS:
        try:
            out[s] = _entry(ctx, s)
        except (KeyError, ValueError):
            continue
    if ch is not None:
        out["goldbank"] = {"value": ch.get_stat("goldbank"), "sources": []}
    return out


# ---------------------------------------------------------------- the mercenary (DECISIONS 54)
MERC_BASE_STATS = (
    ("strength", "strength"),
    ("dexterity", "dexterity"),
    ("defense", "armorclass"),
    ("attack_rating", "tohit"),
)


def merc_base(t: Tables, info: dict, level: int) -> dict:
    """The merc's base stat list as MONSTERAI_UpdateMercStatsAndSkills sets it (merc.base_stats):
    strength, dexterity, max life, defense, attack rating, one resistance value for all four, and its
    Hireling.txt damage as stats 23-24 (merc.base_damage, D791.1)."""
    from . import merc as mercmod

    st = mercmod.base_stats(info, level)
    base = {(stat, 0): st[k] for k, stat in MERC_BASE_STATS}
    base[("maxhp", 0)] = st["life"] << _shift(t, "maxhp")
    for _n, stat, _m in RESISTS:
        base[(stat, 0)] = st["resist"]
    base[("secondary_mindamage", 0)], base[("secondary_maxdamage", 0)] = (
        mercmod.base_damage(info, level)
    )
    return base


def merc_skill_levels(t: Tables, ctx: Ctx, own: dict[int, int]) -> dict[int, dict]:
    """sid -> {hard, bonus, level, parts} for the merc's own skills (Hireling.txt levels as
    merc.skills gives them). SKILLS_GetBonusSkillLevel for a unit that is not a player: all
    skills, an item's +skill (at most 3, the skill has a level), element skills and +to the
    skill; class and tab skills count for players only."""
    allsk = total(ctx, "item_allskills")
    out = {}
    for sid, base in own.items():
        r = t.skills.get(sid) or {}
        parts = []
        if allsk:
            parts.append(("all skills", allsk))
        osk = total(ctx, "item_nonclassskill", sid)
        if osk:
            parts.append(("+skill (at most 3)", min(osk, 3)))
        et = ELEM_TYPES.get(r.get("EType", "").strip())
        if et:
            el = total(ctx, "item_elemskill", et)
            if el:
                parts.append((f"{r.get('EType', '').strip()} skills", el))
        single = total(ctx, "item_singleskill", sid)
        if single:
            parts.append(("+to this skill", single))
        bonus = sum(v for _, v in parts)
        out[sid] = {
            "hard": base,
            "bonus": bonus,
            "level": max(0, min(base + bonus, t.max_level())),
            "parts": parts,
        }
    return out


def party_parts(
    t: Tables, ctx: Ctx, sid: int, level: int, hard: dict | None = None
) -> list[dict]:
    """What an aura gives the others it reaches (the party): its aurastats at `level`, with the
    caster's synergies when its hard points `hard` are known."""
    r = t.skills[sid]
    calc = SkillCalc(t, hard or {})
    out = []
    for i in range(1, 7):
        stat = r.get(f"aurastat{i}", "").strip()
        if not stat or stat in (
            "hitpoints",
            "mana",
            "stamina",
            "bonearmor",
            "bonearmormax",
        ):
            continue
        v = _calc(
            calc, sid, f"aurastatcalc{i}", level, ctx, f"{t.skill_name(sid)} {stat}"
        )
        if v:
            out.append(
                {
                    "stat": stat,
                    "label": label(t, stat),
                    "value": display(ctx, stat, v),
                    "raw": v,
                }
            )
    return out


def merc_party(merc_sheet: dict) -> list[dict]:
    """The mercenary's auras that reach the character, from a compute_merc result: its own and
    item auras (always running), not its buffs (those count on the merc sheet only when asked).
    Each: {id, skill, level, from: own|item, parts: [(stat, raw)]} with compute_merc's values."""
    return [
        {
            "id": a["id"],
            "skill": a["skill"],
            "level": a["level"],
            "from": a["from"],
            "parts": [(x["stat"], x["raw"]) for x in a.get("party") or []],
        }
        for a in merc_sheet.get("auras") or []
        if a.get("kind") == "ally" and a.get("aura")
    ]


def compute_merc(
    t: Tables,
    info: dict,
    level: int,
    items: list[Item],
    options: Options | None = None,
    watch: Item | None = None,
    party: list | None = None,
) -> dict:
    """The effective sheet of a mercenary of type `info` (merc.types) at `level` wearing `items`.

    The same stat arithmetic as the character's, on the merc's own base list (Hireling.txt), with
    the rules the game has for a unit that is not a player: no life or mana from vitality or energy
    (ops 8/9), the non-player skill bonuses, attack rating = tohit + 5 x dexterity (SUnitDmg.cpp,
    non-player attacker). Its own auras always run; its buffs (Battle Orders...) only when given in
    options.auras. Resistances get the same difficulty penalty and cap as a player's.
    `party`: the character's auras that reach it, as merc_reach gives them (D636.1); of the same
    aura the higher level counts (a tie: the merc's own)."""
    from . import merc as mercmod

    o = options or Options()
    party = [p for p in (party or []) if p.get("parts")]
    ctx = Ctx(
        t=t,
        level=level,
        class_id=0,
        ops=_op_table(t),
        player=False,
        mon_class=int(info.get("class", -1)),
        base_label=f"base (Hireling.txt, level {level})",
        base=merc_base(t, info, level),
        lean=o.lean,
    )
    worn = gather(t, items, 1)
    notes: list[str] = []
    own = {s["id"]: s["level"] for s in mercmod.skills(t, info, level)}

    def build(skill_parts: list[Part]) -> None:
        ctx.parts = []
        for w in worn:
            if w.active:
                ctx.parts.extend(_own_parts(t, w))
        for lbl, kind, st, origin in _set_entries(t, worn):
            if kind == "note":
                if lbl not in notes:
                    notes.append(lbl)
                continue
            _add_list(t, ctx, lbl, kind, st, origin)
        for w in worn:
            if w.active and t.is_type(w.item.code, "armo"):
                row = _armor_row(t, w.item.code)
                for stat, v in (
                    ("toblock", _int(row.get("block", ""))),
                    ("velocitypercent", -_int(row.get("speed", ""))),
                ):
                    if v:
                        ctx.parts.append(Part(f"{w.name} (base)", "item", stat, 0, v))
        ctx.parts.extend(skill_parts)
        _rebuild(ctx)

    build([])
    check_requirements(
        t, ctx, worn, lambda: build([])
    )  # the same refresh for a mercenary (D772.1)

    wanted = _merc_buffs(t, own, o.auras)
    levels: dict = {}
    item_auras: list[tuple[int, int, str]] = []
    running: list[tuple[int, int, str]] = []
    beaten: dict = {}
    for _ in range(2):
        ctx.left_out = []
        levels = merc_skill_levels(t, ctx, own)
        skill_parts = passive_parts(t, ctx, levels, own)
        item_auras = [
            (p, total(ctx, "item_aura", p), t.skill_name(p))
            for (s, p), _v in list(ctx.sums.items())
            if s == "item_aura" and total(ctx, "item_aura", p) > 0
        ]
        running = [
            (sid, lv["level"], "own")
            for sid, lv in sorted(levels.items())
            if lv["level"] > 0
            and (t.skills[sid].get("aura", "").strip() == "1" or sid in wanted)
            and aura_kind(t, sid)
        ]
        # the merc's own aura and an item's copy of it are one state: the higher level counts, the own one
        # when it is at least as high (PD2 1036DD4F; merc-own-and-item-aura-one-state-higher-level-counts, D792.1)
        native = {sid: i for i, (sid, _l, _s) in enumerate(running)}
        beaten = {}  # own aura -> its level, where an item's copy is higher
        for sid, lvl, _n in item_auras:
            if sid not in native:
                running.append((sid, lvl, "item"))
            elif lvl > running[native[sid]][1]:
                beaten[sid] = running[native[sid]][1]
                running[native[sid]] = (sid, lvl, "item")
        theirs = {p["id"]: p["level"] for p in party}
        for sid, lvl, src in running:
            if aura_kind(t, sid) in ("ally", "buff") and theirs.get(sid, 0) <= lvl:
                what = "running" if src == "own" else "from an item"
                skill_parts += aura_parts(
                    t, ctx, sid, lvl, own, f"{t.skill_name(sid)} (level {lvl}, {what})"
                )
        mine = {}
        for sid, lvl, _src in running:
            mine[sid] = max(mine.get(sid, 0), lvl)
        counted_party = [p for p in party if mine.get(p["id"], 0) < p["level"]]
        for p in counted_party:
            lbl = f"{p['skill']} (level {p['level']}, the character's aura" + (
                f", {p['share']})" if p.get("share") else ")"
            )
            skill_parts += [Part(lbl, "aura", stat, 0, raw) for stat, raw in p["parts"]]
        build(skill_parts)
    for p in party:
        if p not in counted_party:
            notes.append(
                f"The character's {p['skill']} {p['level']} does not count on the mercenary: its own "
                f"{p['skill']} {mine[p['id']]} is at least as high (the same aura does not stack)."
            )
        elif p["id"] in mine:
            notes.append(
                f"The mercenary's own {p['skill']} does not count: the character's {p['skill']} "
                f"{p['level']} is higher (the same aura does not stack)."
            )

    right = next((w for w in worn if w.active and w.slot == "right hand"), None)
    left = next((w for w in worn if w.active and w.slot == "left hand"), None)
    weapon_w = right if right and t.is_type(right.item.code, "weap") else None
    act = info["act"]
    dex = total(ctx, "dexterity")
    speed = {k: _entry(ctx, stat) for k, stat in SPEEDS}
    for k in (
        ("fhr", "ias") if o.lean else ("fcr", "fhr", "ias")
    ):  # merc_summary reads these two (D894.1)
        speed[k]["breakpoint"] = _merc_bp(
            t,
            info,
            k,
            speed[k]["value"],
            weapon_w.item.code.strip() if weapon_w else None,
            total(ctx, "attackrate") if k == "ias" else 0,
        )
    # its attack skills' own IAS frames (Jab, Strafe, Bash, Whirlwind; D292.1). Whirlwind strikes
    # twice a time with a melee weapon in each hand (D2Game 6FC46A30: both hands' items of type mele; D351.1)
    dual = bool(
        right
        and left
        and t.is_type(right.item.code, "mele")
        and t.is_type(left.item.code, "mele")
    )
    speed["skills"] = (
        []
        if o.lean
        else [
            {
                "skill": mercmod.skill_label(t, sid),
                "level": lv["level"],
                "breakpoint": _merc_skill_bp(
                    t,
                    info,
                    sid,
                    lv["level"],
                    speed["ias"]["value"],
                    weapon_w.item.code.strip() if weapon_w else None,
                    total(ctx, "attackrate"),
                    dual,
                ),
            }
            for sid, lv in sorted(
                levels.items(), key=lambda kv: (-kv[1]["level"], kv[0])
            )
            if lv["level"] > 0
            and t.skills[sid].get("skill", "").strip() in bp.MERC_SKILL_SPEEDS
        ]
    )
    speed["frw"] = _entry(ctx, "item_fastermovevelocity")
    speed["frw"]["skill_velocity"] = _entry(ctx, "velocitypercent")
    skills = [
        {
            "skill": mercmod.skill_label(t, sid),
            "hard": lv["hard"],
            "bonus": lv["bonus"],
            "level": lv["level"],
            "from": [{"from": a, "value": b} for a, b in lv["parts"]],
        }
        for sid, lv in sorted(levels.items(), key=lambda kv: (-kv[1]["level"], kv[0]))
    ]
    auras = []
    for sid, lvl, src in running:
        kind = aura_kind(t, sid)
        auras.append(
            {
                "id": sid,
                "skill": t.skill_name(sid),
                "level": lvl,
                "from": src,
                "kind": kind,
                "aura": t.skills[sid].get("aura", "").strip() == "1",
                "party": party_parts(t, ctx, sid, lvl)
                if kind in ("ally", "buff")
                else [],
            }
        )
    if o.lean:
        return _merc_lean(t, info, level, ctx, worn, levels, own, speed, auras, notes)
    for sid, lvl, name in item_auras:
        own_r = next((r for r in running if r[0] == sid and r[2] == "own"), None)
        if own_r:
            notes.append(
                f"{name} {lvl} from an item does not count: the mercenary's own {name} {own_r[1]} "
                "is at least as high (one state, the higher level counts)."
            )
        elif sid in beaten:
            notes.append(
                f"The mercenary's own {name} {beaten[sid]} does not count: the {name} {lvl} from an "
                "item is higher (one state, the higher level counts)."
            )
    vit = [p.source for p in ctx.parts if p.stat in ("vitality", "energy") and p.raw]
    if vit:
        notes.append(
            "Vitality and energy on its gear do nothing: a mercenary has no life from vitality and no "
            "mana (D2StatList.cpp ops 8/9 are for players; PD2 wiki, Mercenaries)."
        )
    if act == 3 and left and t.is_type(left.item.code, "shld"):
        notes.append(
            "Iron Wolves cannot block even with a shield (PD2 wiki; UNITS_GetBlockRate gives the "
            "Act 3 hireling 0)."
        )
    if act == 5:
        notes.append(
            "Barbarian mercenaries have no hit recovery animation (PD2 wiki): FHR does nothing for them."
        )
    from . import damage as damage_mod  # hireable mod 19's Rogue class (D791.1)

    if weapon_w and info.get("class") != damage_mod.ROGUEHIRE:
        d = t.item(weapon_w.item.code)
        if d and not d.twohanded:
            notes.append(
                "A one-handed weapon's damage counts twice for this mercenary (the stock hireable "
                "mod 19, which PD2 keeps; every merc but Act 1's): the weapon damage below is the "
                "weapon's own, its damage per hit counts it twice (D791.1)."
            )
    weapon = _weapon(t, weapon_w, notes, worn)
    from . import damage  # the merc's damage per hit (Forge #326, D326.1)

    dph = damage.merc_compute(
        t,
        ctx,
        worn,
        levels,
        own,
        mercmod.attack_chances(t, info, level),
        hire_class=info.get("class"),
    )  # D333.1-2, D791.1
    attack = {
        "value": total(ctx, "tohit") + 5 * dex,
        "percent": total(ctx, "item_tohit_percent"),
        "sources": [{"from": "5 x dexterity", "kind": "op", "value": 5 * dex}]
        + _sources(ctx, "tohit"),
        "formula": "tohit + 5 x dexterity, then + attack rating % (SUnitDmg.cpp, an attacker that is not a "
        "player)",
    }
    out = {
        "act": act,
        "level": level,
        "attributes": {n: _entry(ctx, n) for n in ("strength", "dexterity")},
        "vitals": {"life": _entry(ctx, "maxhp")},
        "resistances": _resistances(t, ctx),
        "speed": speed,
        "find": {n: _entry(ctx, s) for n, s in FIND},
        "skill_bonuses": {"all_skills": _entry(ctx, "item_allskills")},
        "skills": skills,
        "damage": _damage(ctx),
        "weapon": weapon,
        "damage_per_hit": dph,
        "defense": _defense(t, ctx, worn),
        "attack_rating": attack,
        "block": None,
        "other": {s: _entry(ctx, s) for s in DEFENSE_STATS if total(ctx, s)},
        **dict(zip(("chance_to_cast", "charges"), casts(t, ctx, worn))),
        "items": [
            {
                "name": w.name,
                "slot": w.slot,
                "counted": w.active,
                **({"reason": w.reason} if w.reason else {}),
            }
            for w in worn
        ],
        "auras": auras,
        "from_character": [
            {
                "skill": p["skill"],
                "level": p["level"],
                "parts": [
                    {
                        "stat": st,
                        "label": label(t, st),
                        "value": display(ctx, st, v),
                        "raw": v,
                    }
                    for st, v in p["parts"]
                ],
                **({"share": p["share"]} if p.get("share") else {}),
            }
            for p in counted_party
        ],
        "available_auras": [
            t.skill_name(s)
            for s in sorted(levels)
            if aura_kind(t, s) == "buff"
            and t.skills[s].get("aura", "").strip() != "1"
            and levels[s]["level"] > 0
        ],
        "notes": notes
        + [
            "Base stats and skill levels come from Hireling.txt for its type and level; its own auras always run, "
            "its buffs count only when given as running.",
            "Speed breakpoints: PD2's one table per mercenary for every weapon (IAS by total attack speed, the "
            "weapon's speed counted), worked out from its animations; Act 4's from PD2's wiki.",
            "The character's magic and gold find add to the mercenary's when it kills (PD2 wiki).",
            "Rules inside ProjectDiablo.dll that the tables do not show are not known here.",
        ],
        "left_out": sorted(set(ctx.left_out)),
    }
    if watch is not None:
        w = next((x for x in worn if x.item is watch), None)
        out["watched"] = {
            "counted": bool(w and w.active),
            "reason": w.reason if w else "not worn",
        }
    out["advanced"] = _advanced(
        ctx, t, None
    )  # the advanced stats page with the merc panel open (D853.2)
    # the same sum on the mercenary (D884.2): no Hireling.txt skill list holds BH_CRIT_SKILLS, and the save holds no
    # mercenary right button, so these are 0 for it unless that changes (D889.2)
    out["advanced"].update(
        bh_skill_crit(t, levels, own, None, None, lambda: None, False, ctx)
    )
    # and the same for the Crushing Blow and critical damage parts and Smite (D1063.1); its own level for Open Wounds
    out["advanced"].update(
        bh_skill_stats(t, levels, own, None, None, lambda: None, False, ctx.level, ctx)
    )
    out["advanced"]["bh_breakpoints"] = bh_merc_breakpoints(ctx.mon_class)  # D1063.5
    # BH's "Base Damage: 1h: 2h:" for the mercenary: its weapon, its Hireling.txt damage on 23-24 and its ops
    out["advanced"]["base_damage"] = _unit_damage(t, ctx, weapon_w, worn)
    # Base AR with the player's ToHitFactor, not the mercenary's own attack rating (D1069.2)
    out["advanced"]["bh_base_ar"] = (
        bh_base_ar(t, o.player_class, dex, total(ctx, "tohit"), _sources(ctx, "tohit"))
        if o.player_class is not None
        else None
    )
    out["advanced"]["ias_frames"] = bh_merc_ias_frames(  # D1068.1
        t,
        info,
        level,
        weapon_w.item.code.strip() if weapon_w else None,
        speed["ias"]["value"],
        total(ctx, "attackrate"),
    )
    return out


def _merc_lean(
    t: Tables, info: dict, level: int, ctx: Ctx, worn, levels, own, speed, auras, notes
) -> dict:
    """The mercenary sheet as Options.lean gives it (D894.1): what minmax.merc_summary and merc_party read (its
    IAS and hit recovery frames, Hell resistances, damage per hit, life, its auras), each worked out as the full
    sheet does."""
    from . import damage
    from . import merc as mercmod

    return {
        "act": info["act"],
        "level": level,
        "lean": True,
        "vitals": {"life": _entry(ctx, "maxhp")},
        "resistances": _resistances(t, ctx),
        "speed": speed,
        "auras": auras,
        "notes": list(notes),
        "damage_per_hit": damage.merc_compute(
            t,
            ctx,
            worn,
            levels,
            own,
            mercmod.attack_chances(t, info, level),
            hire_class=info.get("class"),
        ),
        "left_out": sorted(set(ctx.left_out)),
    }


def _merc_bp(
    t: Tables, info: dict, kind: str, value: int, weapon: str | None, skill_ias: int
) -> dict:
    """The merc's frames for one speed stat in the sheet's breakpoint shape (as _bp)."""
    try:
        r = bp.merc_kept(
            t,
            info["class"],
            info["act"],
            kind,
            value=max(0, min(value, 10000)),
            weapon=weapon,
            skill_ias=skill_ias,
        )
    except (ValueError, KeyError) as e:
        return {"error": str(e)}
    if r.get("none"):
        return {"error": r["none"]}
    cur = r["current"]
    out = {"frames": cur["frames"], "source": r["source"]}
    if r.get("weapon_class"):
        out["weapon_class"] = r["weapon_class"]
    if cur.get("next"):
        out["next"] = {"at": cur["next"]["from"], "frames": cur["next"]["frames"]}
    if r.get("notes"):
        out["notes"] = r["notes"]
    return out


def _merc_skill_bp(
    t: Tables,
    info: dict,
    sid: int,
    level: int,
    value: int,
    weapon: str | None,
    skill_ias: int,
    dual: bool = False,
) -> dict:
    """One merc attack skill's IAS frames in the sheet's breakpoint shape (as _merc_bp), with
    per_hit for a skill of several hits and `checked` (the table it was checked against, or null)."""
    try:
        r = bp.merc_skill_breakpoints(
            t,
            info["class"],
            info["act"],
            t.skills[sid].get("skill", "").strip(),
            max(0, min(value, 10000)),
            weapon=weapon,
            skill_ias=skill_ias,
            level=level,
            dual=dual,
        )
    except (ValueError, KeyError) as e:
        return {"error": str(e)}
    checked = bp.MERC_SKILL_CHECKED.get(t.skills[sid].get("skill", "").strip())
    if r.get("none"):
        out = {"error": r["none"], "checked": checked, "notes": r.get("notes") or []}
        if r.get(
            "hit_every_frames"
        ):  # Whirlwind: how often it strikes, whatever the IAS (D351.1)
            out.update(
                hit_every_frames=r["hit_every_frames"],
                strikes=r["strikes"],
                source=r["source"],
            )
        return out
    cur = r["current"]
    out = {"frames": cur["frames"], "source": r["source"], "checked": checked}
    if cur.get("per_hit"):
        out["per_hit"] = cur["per_hit"]
    if r.get("frames_mean"):
        out["frames_mean"] = r["frames_mean"]
    if cur.get("next"):
        out["next"] = {"at": cur["next"]["from"], "frames": cur["next"]["frames"]}
    if r.get("notes"):
        out["notes"] = r["notes"]
    return out


def _merc_buffs(t: Tables, own: dict[int, int], names) -> set[int]:
    """The merc's own buffs (not auras: those always run) to count as running."""
    if not names:
        return set()
    if not isinstance(names, list) or len(names) > 8:
        raise SheetError("auras must be a list of at most 8 skill names")
    buffs = {
        t.skill_name(s).lower(): s
        for s in own
        if aura_kind(t, s) == "buff" and t.skills[s].get("aura", "").strip() != "1"
    }
    out = set()
    for n in names:
        if not isinstance(n, str):
            raise SheetError("aura names must be text")
        sid = buffs.get(n.strip().lower())
        if sid is None:
            raise SheetError(
                f"{n} is not a buff this mercenary casts"
                + (
                    f" (it has: {', '.join(t.skill_name(s) for s in buffs.values())})"
                    if buffs
                    else ""
                )
            )
        out.add(sid)
    return out


# ---------------------------------------------------------------- what-if
def flat_numbers(sheet: dict) -> dict[str, float]:
    """Labelled numbers of a sheet, for a diff."""
    out: dict[str, float] = {}
    for k, v in sheet["attributes"].items():
        out[k] = v["value"]
    for k, v in sheet["vitals"].items():
        out[k] = v["value"]
    for k, v in sheet["resistances"].items():
        for d, x in v["by_difficulty"].items():
            out[f"{k} resistance ({d})"] = x["value"]
        out[f"{k} resistance max"] = v["max"]
    for k, v in sheet["speed"].items():
        if not isinstance(v, dict):
            continue
        out[k.upper()] = v["value"]
        b = v.get("breakpoint") or {}
        if b.get("frames") is not None:
            out[f"{k.upper()} frames"] = b["frames"]
    for x in sheet["speed"].get("skills") or []:
        if x["breakpoint"].get("frames") is not None:
            out[f"{x['skill']} attack frames"] = x["breakpoint"]["frames"]
    w = sheet.get("weapon") or {}
    for key, word in (
        ("one_handed", "one-handed"),
        ("two_handed", "two-handed"),
        ("throw", "throw"),
    ):
        if w.get(key):
            out[f"weapon damage {word} (min)"], out[f"weapon damage {word} (max)"] = w[
                key
            ]
    for k, v in sheet["find"].items():
        out[k.replace("_", " ")] = v["value"]
    out["all skills"] = sheet["skill_bonuses"]["all_skills"]["value"]
    if "class_skills" in sheet["skill_bonuses"]:
        out["class skills"] = sheet["skill_bonuses"]["class_skills"]["value"]
    for s in sheet["skills"]:
        out[f"{s['skill']} level"] = s["level"]
    for k, v in sheet["damage"].items():
        if isinstance(v, dict):
            out[v.get("label") or k] = v["value"]
    out["defense"] = sheet["defense"]["value"]
    out["attack rating"] = sheet["attack_rating"]["value"]
    if sheet["block"]:
        out["block"] = sheet["block"]["value"]
    for k, v in sheet["other"].items():
        out[v.get("label") or k] = v["value"]
    from . import damage

    out.update(damage.flat(sheet.get("damage_per_hit") or {}))
    return out


MERC_FROM = (
    "the mercenary's"  # every source line of a mercenary's aura says so (_party_who)
)


def merc_sources(sheet: dict) -> dict[str, list[dict]]:
    """The source lines of the mercenary's auras, by flat_numbers' label (D289.1)."""
    pairs: list[tuple[str, dict, str]] = []
    pairs += [(k, v, "sources") for k, v in sheet["attributes"].items()]
    pairs += [(k, v, "sources") for k, v in sheet["vitals"].items()]
    for k, v in sheet["resistances"].items():
        pairs += [(f"{k} resistance ({d})", v, "sources") for d in v["by_difficulty"]]
        pairs.append((f"{k} resistance max", v, "max_sources"))
    pairs += [
        (k.upper(), v, "sources")
        for k, v in sheet["speed"].items()
        if isinstance(v, dict)
    ]
    pairs += [(k.replace("_", " "), v, "sources") for k, v in sheet["find"].items()]
    pairs.append(("all skills", sheet["skill_bonuses"]["all_skills"], "sources"))
    pairs += [
        (v.get("label") or k, v, "sources")
        for k, v in sheet["damage"].items()
        if isinstance(v, dict)
    ]
    pairs += [
        ("defense", sheet["defense"], "sources"),
        ("attack rating", sheet["attack_rating"], "sources"),
    ]
    if sheet["block"]:
        pairs.append(("block", sheet["block"], "sources"))
    pairs += [(v.get("label") or k, v, "sources") for k, v in sheet["other"].items()]
    out: dict[str, list[dict]] = {}
    for lbl, entry, key in pairs:
        got = [
            s
            for s in entry.get(key) or []
            if isinstance(s, dict) and MERC_FROM in str(s.get("from"))
        ]
        if got:
            out[lbl] = got
    return out


def diff(before: dict, after: dict) -> list[dict]:
    a, b = flat_numbers(before), flat_numbers(after)
    out = []
    for k in list(a) + [k for k in b if k not in a]:
        x, y = a.get(k, 0), b.get(k, 0)
        if x != y:
            out.append({"stat": k, "before": x, "after": y, "change": round(y - x, 2)})
    return out


def slot_choices(t: Tables, it: Item) -> list[str]:
    """Body slots an item can go to (ItemTypes BodyLoc1/BodyLoc2; BodyLocs order = EQUIP_SLOTS)."""
    d = t.item(it.code)
    if d is None:
        return []
    if t.is_type(it.code, "char"):
        return ["charm"]
    codes = {
        "head": "head",
        "neck": "neck",
        "tors": "torso",
        "rarm": "right hand",
        "larm": "left hand",
        "rrin": "right ring",
        "lrin": "left ring",
        "belt": "belt",
        "feet": "feet",
        "glov": "gloves",
    }
    seen = []
    ty = d.type
    stack = [ty, d.type2]
    visited = set()
    while stack:
        c = (stack.pop(0) or "").strip()
        if not c or c in visited:
            continue
        visited.add(c)
        row = t.type_row.get(c, {})
        for col in ("BodyLoc1", "BodyLoc2"):
            v = codes.get(row.get(col, "").strip())
            if v and v not in seen:
                seen.append(v)
        if seen:
            break
        stack += list(t.type_equiv.get(c, ()))
    return seen


def class_of_item(t: Tables, it: Item) -> str:
    """The class code an item is restricted to, or '': its first type's own ItemTypes Class, as the
    requirement check reads it (D2Common 6FD74280 reads byte +0x21 of the type's record, which the
    loader fills from the Class column alone, field list 6FDC294D; no Equiv walk, D782.2)."""
    return _own_type_col(t, it, "Class")


SLOT_LOC = {n: i for i, n in enumerate(EQUIP_SLOTS)}


def place_for_whatif(
    t: Tables, ch, items: list[Item], new: Item, slot: str | None, weapon_set: int
) -> tuple[list[Item], str, list[str]]:
    """A copy of the item list with `new` worn in `slot` (or carried as a charm): whatever was in
    the slot is taken off, and the other hand's item when the two cannot be held together
    (hands_misfit: a two-handed weapon, a quiver without its bow, two weapons). Returns (items,
    slot used, notes). `new` may already be in `items` (moved, not copied)."""
    notes = []
    choices = slot_choices(t, new)
    if not choices:
        raise SheetError(f"{_item_name(t, new)} cannot be worn")
    cl = class_of_item(t, new)
    if cl and cl != CLASS_CODES[ch.class_id]:
        if cl in CLASS_CODES:
            who = _a(CLASSES[CLASS_CODES.index(cl)])
            raise SheetError(
                f"{_item_name(t, new)} is {who} item: only {who} can wear it"
            )
        raise SheetError(f"{_item_name(t, new)} is a {cl} class item")
    if slot is None:
        # no slot given: weapons go to the right hand, shields and quivers to the left one (their
        # ItemTypes BodyLoc1 is rarm too, which would push the weapon off)
        slot = (
            "left hand"
            if (
                choices[0] == "right hand"
                and "left hand" in choices
                and not t.is_type(new.code, "weap")
            )
            else choices[0]
        )
    slot = slot.strip().lower()
    if slot != "charm" and slot not in choices:
        raise SheetError(
            f"{_item_name(t, new)} goes in {' or '.join(choices)}, not {slot}"
        )
    rest = [o for o in items if o is not new]
    clone = _clone(new)
    if slot == "charm":
        clone.set_position(MODE_STORED, 0, 0, 0, PAGE_INVENTORY)
        return rest + [clone], "charm", notes
    loc = SLOT_LOC[slot]
    if weapon_set == 2 and loc in (4, 5):
        loc += 7
    hands = HANDS[weapon_set]
    off = [o for o in rest if o.mode == MODE_EQUIPPED and o.location == loc]
    if loc in hands:
        other_loc = hands[1] if loc == hands[0] else hands[0]
        other = next(
            (o for o in rest if o.mode == MODE_EQUIPPED and o.location == other_loc),
            None,
        )
        why = hands_misfit(t, new, other, ch.class_id)
        if why:
            off.append(other)
            notes.append(f"{_item_name(t, other)} comes off: {why}")
    for o in off:
        notes.append(f"takes off {_item_name(t, o)} ({_slot_name(o)})")
    rest = [o for o in rest if o not in off]
    clone.set_position(MODE_EQUIPPED, loc, loc, 0, 0)
    return rest + [clone], slot, notes


def _two_handed(t: Tables, it: Item, class_id: int | None) -> bool:
    """ITEMS_CheckWeaponIfTwoHanded (Weapons.txt 2handed) and not ITEMS_Is1Or2Handed (a
    barbarian player with a 1or2handed weapon)."""
    d = t.item(it.code)
    return bool(d and d.twohanded) and not (class_id == 4 and _one_or_two(t, it))


def _own_type_col(t: Tables, it: Item, col: str) -> str:
    d = t.item(
        it.code
    )  # ITEMS_GetAmmoType / ITEMS_GetQuiverType read the item's first type only
    return (t.type_row.get(d.type, {}).get(col, "") or "").strip() if d else ""


def hands_misfit(t: Tables, a: Item, b: Item | None, class_id: int | None) -> str:
    """Why `a` and `b` cannot be held in the two hands together ('' = they can). The game's rule,
    D2MOO D2Inventory.cpp sub_6FD91E80 (D2Common.0x6FD91E80): a bow or crossbow and its own ammo
    (ItemTypes Shoots) always; any other pair with a quiver (ItemTypes Quiver) never; a two-handed
    weapon with nothing else; two weapons only for a barbarian, or an assassin with two claws (h2h);
    two that are not weapons (two shields) never. class_id None = a mercenary (a monster: never two
    weapons)."""
    if a is None or b is None:
        return ""
    for x, y in ((a, b), (b, a)):
        ammo = _own_type_col(t, x, "Shoots")
        if ammo and t.is_type(y.code, ammo):
            return ""
    for x, y in ((a, b), (b, a)):
        if _own_type_col(t, x, "Quiver"):
            return f"{_item_name(t, x)} goes only with its own kind of bow or crossbow"
    if _two_handed(t, a, class_id):
        return "a two-handed weapon takes both hands"
    if _two_handed(t, b, class_id):
        return "it takes both hands"
    wa, wb = t.is_type(a.code, "weap"), t.is_type(b.code, "weap")
    if wa and wb:
        if class_id == 4 or (
            class_id == 6 and t.is_type(a.code, "h2h") and t.is_type(b.code, "h2h")
        ):
            return ""
        return (
            "only a Barbarian holds two weapons (an Assassin two claws)"
            if class_id is not None
            else "a mercenary holds one weapon"
        )
    if not wa and not wb:
        return "two shields cannot be held together"
    return ""


def _clone(new: Item) -> Item:
    return new.copy()


def place_on_merc(
    items: list[Item], new: Item, loc: int, t: Tables | None = None
) -> tuple[list[Item], list[Item]]:
    """A copy of the merc's worn list with `new` in body location `loc` (merc.slot_for); returns
    (items, what comes off): the item in that slot, and with `t` the other hand's item when the
    two cannot be held together (hands_misfit: a Rogue's bow and the wrong quiver)."""
    off = [
        o
        for o in items
        if o.mode == MODE_EQUIPPED and o.location == loc and o is not new
    ]
    if t is not None and loc in HANDS[1]:
        other_loc = HANDS[1][1] if loc == HANDS[1][0] else HANDS[1][0]
        other = next(
            (
                o
                for o in items
                if o.mode == MODE_EQUIPPED and o.location == other_loc and o is not new
            ),
            None,
        )
        if hands_misfit(t, new, other, None):
            off.append(other)
    clone = _clone(new)
    clone.set_position(MODE_EQUIPPED, loc, loc, 0, 0)
    return [o for o in items if o not in off and o is not new] + [clone], off


def _one_or_two(t: Tables, it: Item) -> bool:
    for r in t.extra("Weapons.txt"):
        if r.get("code", "").strip() == it.code.strip():
            return _int(r.get("1or2handed", "")) == 1
    return False
