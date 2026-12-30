"""Damage per hit for the effective sheet (Forge card #258, DECISIONS 64; target monster #267, D267.1).

Pure and read-only, like sheet.py: it works on the sheet's own stat totals (sheet.Ctx) and the
installed build's tables, and lists where every part comes from. The rules and where they come
from (sources the repo already uses: D2MOO for game code, the installed tables, PD2's own wiki,
hiimpd2's Season 14 planner as a second reference):

* A weapon hit (the plain attack and every attack skill whose panel shows "Damage: +N%") is
  D2MOO D2Game/src/UNIT/SUnitDmg.cpp SUNITDMG_ApplyDamageBonuses, in 256ths: the weapon's base
  (Weapons.txt min/max, the two-handed pair when held in two hands) raised by its own enhanced
  damage (op 13 on the item, D2StatList.cpp), plus every +min/+max damage and +damage; then
  x (100 + %) / 100 where % = the skill's damage % + damagepercent (auras, skills) + the weapon
  type's strength and dexterity bonus (Weapons.txt StrBonus/DexBonus x attribute / 100; unarmed
  = strength) + the weapon mastery (the best passive_mastery_melee_dmg for its item type,
  D2Skills.cpp SKILLS_GetWeaponMasteryBonus), at least -90, plus the enhanced damage of items
  other than the weapon (item_min/maxdamage_percent, min and max apart). Last x SrcDam / 128.
  PD2's own strength/dexterity rules (wiki "Item Bases" > Damage: 75%/75% swords, polearms,
  spears, claws, daggers; 110% staves, two-handed axes and swords; 50% dexterity bows) are the
  StrBonus/DexBonus columns of its Weapons.txt, so nothing about them is typed in here.
* Elemental damage on a weapon hit: each element's +min/+max from items x (100 + that element's
  mastery) / 100 (SUnitDmg.cpp: the masteries scale added damage; PD2 S14 patch notes "Fixed
  mastery bonuses not correctly scaling added flat elemental damage on ranged attacks"); poison
  is a rate per frame x the length, the lengths of several poison items averaged (poison_count).
* Critical damage, PD2's rules (wiki "Game Mechanics" > Critical Damage, S13 patch notes "All
  sources of critical strike now have a 2x damage multiplier" and one roll): critical strike is
  checked first, then deadly strike; each is at most 75% (deadly strike's maximum raised by
  item_maxdeadlystrike, at most 100 as the planner caps it); critical strike x (200 + item
  critical damage) %, deadly strike x (150 + item deadly strike damage) %, on the physical part
  only. Critical strike chances of all sources add up (items, Critical Strike, weapon masteries).
  Average multiplier = CC x CM + (1 - CC) x DC x DM + the rest at x1 (the wiki's formula).
* Spells (no weapon: no SrcDam, an element and EMin/EMax): D2Common D2Skills.cpp
  SKILLS_GetMin/MaxElemDamage with the mastery flag: EMin/EMax + the level brackets, << HitShift,
  + the synergy % (EDmgSymPerCalc, on hard points), then + the element's mastery %. Poison spells
  give the total over their length (ELen, ELevLen, ELenSymPerCalc).
* Throws (Forge #266: Throw, Double Throw, the javelin skills): D2Common Missile.cpp
  MISSILE_SetDamageStats and D2Game MissMode.cpp MISSMODE_FillDamageParams; see Damage.throw_hit
  and Damage.throw_skill.
* Dual wielding: the other weapon's local affixes (wiki "Game Mechanics" > Local and Global
  Affixes: enhanced damage, +damage, elemental damage, critical/deadly strike) do not count.

* Physical spells, kicks, conversions, the blade skills and summons (Forge #282, D282.1; D2MOO
  and PD2's wiki and patch notes, cited at each method): Damage.phys_spell, kick_hit/kick_skill,
  weapon_skill (the skill's own physical and elemental damage on a weapon hit, PD2's
  "Converts N% Physical Damage" lines, Vengeance), pulse_skill (Blade Shield), summon_skill.

* Smite (Forge #319, D319.1; ProjectDiablo.dll read, S14 build 2026-11-13): Damage.shield_skill.
  Blade Dance is the game's Whirlwind code (srvdofunc 76) and comes out as a weapon skill.

* PD2's skill server do-functions Forge #500 read (Forge #570, D570.1-D570.4; brain entries named at the
  constants): Multiple Shot's calc4 is the damage % of each of its calc1 arrows (srvdofunc 8); Corpse
  Explosion's own physical and elemental damage come on top of the corpse part, calc1-calc2 % of the
  corpse's life, which is given as its shares (srvdofunc 55); Sacrifice costs the caster calc2 % of its
  maximum life a hit (srvdofunc 64, `self_damage`); after Teleport the fire, cold, lightning and poison
  masteries are lowered for auralencalc frames (srvdofunc 155, a spell's `after_teleport`).

Summoned monsters' own hits (Forge #318, D318.1): pd2save/summons.py, called by summon_skill; the
Valkyrie and the Shadows with their MonEquip.txt base items, random affixes left out (Forge #345, D345.1);
the Shadows' skills with the Shadow as the attacker (Forge #372, D372.1: pd2save/shadows.py, which runs
this module's Damage for the Shadow).

The auras on them and the Fire Golem's Holy Fire pulse (Forge #346, D346.1): the same module.

Not computed, and said so per skill (never a guess): auras' periodic damage, the summoned monsters
summons.py lists (none on Season 14; Carrion Vine and Solar Creeper deal no damage and are left
out, D371.1), the extra missiles a skill fires
(Bash's spikes, Lightning Fury's bolts), charge-ups (the simulator works them out per charge, Royal
Strike's included), and per-monster bonuses by monster type other than undead and demons. An
ethereal weapon's base is raised x5/4
as sheet.weapon_damage does (DECISIONS 51).

Target monster (Forge #267, D267.1): with no target, damage is against 0% resistance. With
one (a MonStats.txt row, one difficulty), each damage type is cut by that monster's MonStats
resistance for the difficulty (ResDm/ResMa/ResFi/ResLi/ResCo/ResPo, (N)/(H)) after the
character's -% to enemy resistance (pierce), by PD2's rules (wiki "Game Mechanics" > Reducing
Resistances): pierce never breaks an immunity (resistance 100 or more: that type does 0); below
0 the part the character took negative counts half, rounded toward 0; never below -100. A weapon
hit against an undead (MonStats lUndead/hUndead) or a demon (demon) adds +% damage to
undead/demons to its damage % (D2MOO SUNITDMG_ApplyDamageBonuses; local to the weapon).

Champion/unique modifiers and curses on the target (Forge #285, D285.1): the modifiers that
change resistances (MonUMod.txt rows; what each adds is game code, D2MOO MonsterUnique.cpp
MONSTERUNIQUE_UMod8_Resistant and UMod36_Ghostly, UMOD_RESISTS below) raise the monster's own
resistance first. Conviction and Lower Resist then lower it by their Skills.txt aurastatcalc at
the level given. PD2 wiki (Game Mechanics > Reducing Resistances): these "reduce" and can break an
immunity, at half effect against a resistance of 100 or more (each halved and rounded down on its
own); pierce counts only once the immunity is broken; the part taken below 0 by all of them counts
half; at least -100.
"""

from __future__ import annotations

import copy
import re

from .items import weapon_base
from .sheet import _ratio, main_weapon

# The damage record's hit flag that stops AllocCombat filling it again (6FCFDE0F; brain
# blade-shield-area-hit-pd2-callback, D709.1, D723.1)
HIT_FLAG_FILLED = 2
ROGUEHIRE = 271  # MonStats roguehire, the one merc hireable mod 19 skips (D2Game 6FC41B55 cmp 0x10F, D791.1)

ELEMENTS = (
    ("fire", "firemindam", "firemaxdam", "passive_fire_mastery"),
    ("lightning", "lightmindam", "lightmaxdam", "passive_ltng_mastery"),
    ("cold", "coldmindam", "coldmaxdam", "passive_cold_mastery"),
    ("magic", "magicmindam", "magicmaxdam", "passive_mag_mastery"),
)
POISON = ("poison", "poisonmindam", "poisonmaxdam", "passive_pois_mastery")
# PD2's srvdofuncs that make no missile, whatever the row's srvmissile columns name: 153 Leap Attack (ProjectDiablo.dll
# 103B1370, one area strike on landing) and 158 Bash (103B1C80); brain skill-releases-that-deal-nothing, D897.6
NO_MISSILE_DOFUNCS = frozenset((153, 158))
# Skills.txt EType -> (name, mastery stat); D2Skills.cpp SKILLS_CalculateMasteryBonus (cold and
# freeze share one; magic has none there, PD2's passive_mag_mastery is the item stat
# "+% to Magic Skill Damage", ModitemdamMagisk)
SPELL_ELEMENTS = {
    "fire": ("fire", "passive_fire_mastery"),
    "ltng": ("lightning", "passive_ltng_mastery"),
    "cold": ("cold", "passive_cold_mastery"),
    "frz": ("cold", "passive_cold_mastery"),
    "pois": ("poison", "passive_pois_mastery"),
    "mag": ("magic", "passive_mag_mastery"),
}
# The affixes that count only for the weapon they are on when dual wielding (wiki, above)
# srvdofuncs of range-rng skills that hit through the melee combat, not a missile: PD2's 178, Dragon Flight's
# kick (missile-hit-from-a-missile-weapon-or-ranged-skill, D687.3)
MELEE_RNG_SRVDOFUNCS = (178,)


def missile_hit(t, weapon, r: dict) -> bool:
    """A missile hit: a bow or crossbow (item type miss); a skill whose Skills.txt range is rng, but not one
    whose srvdofunc hits in melee (Dragon Flight's kick, missile-hit-from-a-missile-weapon-or-ranged-skill,
    D687.3); or a skill with no do-function whose srvmissile is its own (Missiles.txt Skill), since the
    dispatcher then makes no melee hit and fires that missile (stock-srvdofunc-0-fires-srvmissile-once-a-cast:
    PD2's Stun, whose hit is its stunsplash, D707.1). `weapon` is the Worn weapon or None; `r` the skill's
    Skills.txt row ({} for the plain attack)."""
    if weapon is not None and t.is_type(weapon.item.code, "miss"):
        return True
    if (
        r.get("range", "").strip() == "rng"
        and _int(r.get("srvdofunc")) not in MELEE_RNG_SRVDOFUNCS
    ):
        return True
    m = r.get("srvmissile", "").strip()
    return bool(
        m
        and r.get("skill")
        and not _int(r.get("srvdofunc"))
        and (t.missile(m) or {}).get("Skill", "").strip().lower()
        == r["skill"].strip().lower()
    )


# A skill whose itypea1 is one of these and that has no itypeb1 is usable with no weapon (D2Common 6FDA063A, D707.7)
UNARMED_ITYPES = ("weap", "mele", "h2h")

LOCAL = (
    "item_maxdamage_percent",
    "item_mindamage_percent",
    "mindamage",
    "maxdamage",
    "secondary_mindamage",
    "secondary_maxdamage",
    "item_normaldamage",
    "firemindam",
    "firemaxdam",
    "lightmindam",
    "lightmaxdam",
    "coldmindam",
    "coldmaxdam",
    "magicmindam",
    "magicmaxdam",
    "poisonmindam",
    "poisonmaxdam",
    "poisonlength",
    "item_deadlystrike",
    "item_crit_chance",
    "item_crit_multiplier",
    "item_ds_multiplier",
    "item_maxdeadlystrike",
    "item_demondamage_percent",
    "item_undeaddamage_percent",
    "passive_phys_pierce",
)


# damagerelated, but kept whole in Damage.tot: the attack speed tools take the item IAS whole and each
# weapon's own apart (breakpoints faster_weapon, brain dual-wield-attack-rate-uses-faster-weapon)
DUAL_KEPT = ("item_fasterattackrate",)


def damage_related(t) -> frozenset:
    """The ItemStatCost stats marked damagerelated (with LOCAL's, which all are in S14): with two weapons the
    other weapon's count only for its own hits (D707.12); DUAL_KEPT apart."""
    key = "_damage_related"
    if key not in t._extra:
        t._extra[key] = (
            frozenset(
                r.get("Stat", "").strip()
                for r in t.extra("ItemStatCost.txt")
                if r.get("damagerelated", "").strip() == "1"
            )
            | frozenset(LOCAL)
        ) - frozenset(DUAL_KEPT)
    return t._extra[key]


# Damage type -> (MonStats resistance column, the character's -% to enemy resistance stat)
RESISTANCES = (
    ("physical", "ResDm", "passive_phys_pierce"),
    ("magic", "ResMa", "passive_mag_pierce"),
    ("fire", "ResFi", "passive_fire_pierce"),
    ("lightning", "ResLi", "passive_ltng_pierce"),
    ("cold", "ResCo", "passive_cold_pierce"),
    ("poison", "ResPo", "passive_pois_pierce"),
)
IMMUNE, RES_FLOOR = 100, -100
# Dragon Flight (PD2's srvdofunc 178) calls the stock kick D2Game 6FCB2360, not PD2's own (D417.1, D653.4)
STOCK_KICK_DOFUNCS = (178,)
DOUBLE_THROW_DOFUNC = 154  # PD2's Double Throw (stock 74)
# MonUMod.txt id -> what the modifier does to the monster's resistances, from the game code:
# D2MOO D2Game/src/MONSTER/MonsterUnique.cpp MONSTERUNIQUE_UMod8_Resistant (run for 8, 27, 28 and
# called by UMod9/17/18/23/25 FireEnchanted, LightningEnchanted, ColdEnchanted, PoisonEnchanted,
# ManaSteal). Each (type, added, only when below): nothing is added once the monster has 2
# immunities; Magic Resistant / Spectral Hit go cold, fire, lightning, counting a new immunity as
# they go. MonUMod.txt itself has no resistance columns.
UMOD_RESISTS = {
    8: (("cold", 40, IMMUNE), ("fire", 40, IMMUNE), ("lightning", 40, IMMUNE)),
    9: (("fire", 75, None),),
    17: (("lightning", 75, None),),
    18: (("cold", 75, None),),
    23: (("poison", 75, None),),
    25: (("magic", 20, None),),
    27: (("cold", 20, 75), ("fire", 20, 75), ("lightning", 20, 75)),
    28: (("physical", 50, None),),
}
UMOD_SET = {
    36: ("physical", 80)
}  # MONSTERUNIQUE_UMod36_Ghostly: STAT_DAMAGERESIST set to 80
UMOD_LABELS = {
    8: "Magic Resistant",
    9: "Fire Enchanted",
    17: "Lightning Enchanted",
    18: "Cold Enchanted",
    23: "Poison Enchanted",
    25: "Mana Burn",
    27: "Spectral Hit",
    28: "Stone Skin",
    36: "Ghostly",
}
UMOD_CHAMPION = {36}  # a champion type (MonUMod cpick), the rest are unique modifiers
MAX_MODS = 3  # Hell's difficulty + 1 (D2Game 6FC43D83, D707.6)
# Option name -> Skills.txt `skill`: the skills that lower a target's resistances counted here
CURSES = (("conviction", "Conviction"), ("lower_resist", "LowRes"))
RES_STATS = {
    "damageresist": "physical",
    "magicresist": "magic",
    "fireresist": "fire",
    "lightresist": "lightning",
    "coldresist": "cold",
    "poisonresist": "poison",
}
TARGET_DIFFICULTY = "hell"
MAX_TARGETS = 20
CS_CAP, DS_CAP, DS_HARD_CAP = 75, 75, 100
CS_MULT, DS_MULT = 200, 150
SKILL_DAMAGE_TEXT = ("StrSkill4", "StrSkill23")
# Panel lines (SkillDesc descfunc) that show a skill's own damage: 10 elemental (48 Blessed
# Hammer's magic), 14 poison over its length; 9 physical (PK SkillDesc guide, Appendix B; the
# same functions skillinfo.Describer draws)
PANEL_ELEM_DAMAGE = {10, 14, 48}
PANEL_PHYS_DAMAGE = {
    9
}  # the panel's physical damage line ("Damage: +N%" is descfunc 2, D785.6)
MAX_SKILLS = 24
# PD2's conversion strings (SkillDesc descfunc 66, Convphy2<x>); the "alt" ones name the skill's
# own element (Skills.txt EType)
CONVERT_TO = {
    "convphy2fire": "fire",
    "convphy2cold": "cold",
    "convphy2ltng": "lightning",
    "convphy2light": "lightning",
    "convphy2mag": "magic",
    "convphy2magic": "magic",
    "convphy2pois": "poison",
}
# PD2 S14 patch notes (wiki Patch_Notes, Bug Fixes and Druid, read 2026-11-21): the physical spells
# that keep critical and deadly strike (Skills.txt `skill`); every other one has none
CRIT_PHYS_SPELLS = ("Twister", "Tornado", "Shock Wave")
# The shield hit (D319.1): Skills.txt srvdofunc 150 is D2MOO SKILLS_SrvDo150_Smite. PD2 puts its own
# function in that slot (ProjectDiablo.dll 103B10A0, written into D2Game's srvdofunc table at
# 6FD274A8 by 1036BCAE); it is the vanilla one plus life and mana steal (stats 60 and 62) and the
# same always-successful hit. HOLY_SHIELD_STATE: the state whose skill adds its physical damage
# (STATE_HOLYSHIELD there; the skill is the one whose Skills.txt aurastate it is).
SHIELD_HIT_DOFUNC = 150
HOLY_SHIELD_STATE = "holyshield"
# Rules Forge #500 read from PD2's skill server do-functions (brain entries named at each; Forge #570,
# D570.1). Skills.txt srvdofunc 8, the fan of missiles (multishot-missile-fan-calc4-damage): calc1
# missiles, calc4 added to each one's damagepercent (stat 25), so it is a damage % on every arrow.
MISSILE_FAN_DOFUNC = 8
# srvdofunc 55, Corpse Explosion (corpse-explosion-adds-the-skill-damage): calc1-calc2 % of the corpse's
# life, calc3 % of it the skill's EType, the rest physical; then the skill's own damage on top.
CORPSE_EXPLOSION_DOFUNC = 55
# srvdofunc 64, Sacrifice (sacrifice-costs-a-share-of-max-life): the caster takes calc2 % of its own
# maximum life (stat 7, maxhp, truncated), physical, on each hit.
SACRIFICE_DOFUNC = 64
# srvdofunc 155, Teleport (teleport-pd2-level-rules-and-teleport-debuff): its aurastate on the caster
# for auralencalc frames, each of these masteries lowered by X + X x mastery / 100, X = Param2 - calc1.
TELEPORT_DOFUNC = 155
TELEPORT_DEBUFF_MASTERIES = (
    "passive_fire_mastery",
    "passive_cold_mastery",
    "passive_ltng_mastery",
    "passive_pois_mastery",
)
# A summon's panel line for the skill's own elemental damage: 10 (traps), 24 (Hydra)
SUMMON_ELEM_DAMAGE = {10, 24}
# Skills.txt pettype of summons that deal no damage of their own (totems, Revive's corpses as the
# monster they were, Desecrate's ground, Bone Wall/Prison)
NO_DAMAGE_PETS = {"none", "totem", "revive", "desecrate"}
# PD2's srvdofunc 174, Vengeance (brain pd2-srvdofunc-174-vengeance-strike-and-chain, D642.1): a weapon
# strike, then on a hit a burst of fire, cold and lightning around the target. Per element: its
# (min stat, max stat, the calc column that raises it, the caster's States.txt ids whose stats it leaves out)
VENGEANCE_DOFUNC = 174
VENGEANCE_ELEMENTS = (
    ("fire", "firemindam", "firemaxdam", "calc1", (35, 16)),
    ("cold", "coldmindam", "coldmaxdam", "calc2", (43, 188)),
    ("lightning", "lightmindam", "lightmaxdam", "calc3", (46,)),
)
SPELL_ELEMENTS_BY_NAME = {
    "fire": "passive_fire_mastery",
    "lightning": "passive_ltng_mastery",
    "cold": "passive_cold_mastery",
    "poison": "passive_pois_mastery",
    "magic": "passive_mag_mastery",
}


class _NotThrowable(Exception):
    """A throwing skill with a weapon that cannot be thrown: listed under not_computed."""


class _NotWorkedOut(Exception):
    """A skill whose hit the tables and sources do not explain: listed under not_computed."""


def _r(a: int, b: int, c: int) -> int:
    """MONSTERUNIQUE_CalculatePercentage / DATATBLS_ApplyRatio: a * b / c, truncated, with the
    game's divide-first shortcuts for big values (sheet._ratio, D653.10)."""
    return _ratio(a, b, c)


def average_multiplier(cs: float, cm: float, ds: float, dm: float) -> float:
    """PD2 wiki, Critical Damage: CC x CM + DC x (1 - CC) x DM + (1 - CC - DC x (1 - CC)), with
    chances and multipliers in percent."""
    c, d = cs / 100, ds / 100
    return round(c * cm / 100 + d * (1 - c) * dm / 100 + (1 - c - d * (1 - c)), 4)


def effective_resistance(
    base: int, pierce: int, lowered=(), element: str | None = None, player: bool = True
) -> tuple[int, bool]:
    """(resistance the hit meets, immune) for a monster resistance `base`, the attacker's pierce
    and `lowered`: each curse/aura's reduction (Conviction, Lower Resist). PD2 wiki, Game Mechanics
    > Reducing Resistances: against 100 or more each reduction counts half, rounded down, and the
    monster stays immune unless they take it below 100. PD2's resist step (brain
    resist-pass-pd2-resistance-caps-and-rathma-clones, physical-and-magic-pierce-stats-set-at-start-up,
    D708.1, D722.1): pierce never breaks an immunity and counts in full once it is broken, for every
    type (physical reads passive_phys_pierce, magic passive_mag_pierce); then a result below 0 is
    halved, toward 0, the monster's own negative resistance too (-47 -> -23, -20 -> -10), when a
    player stands behind the attack (`player`: a player, its mercenary or summon; every hit the
    tool works out is one); at least -100. `element` is kept for the callers' sake: no type differs."""
    low = [int(x) for x in lowered if int(x) > 0]
    if base >= IMMUNE:
        r = base - sum(x // 2 for x in low)
        if r >= IMMUNE:
            return r, True
    else:
        r = base - sum(low)
    r -= max(pierce, 0)
    if r < 0 and player:
        r = -(-r // 2)
    return max(r, RES_FLOOR), False


def after_resistance(v: int, res: int, immune: bool) -> int:
    """Damage `v` against resistance `res`: v x (100 - res) / 100, truncated; 0 when immune."""
    return 0 if immune else max(_r(v, 100 - res, 100), 0)


def modifiers(t) -> list[dict]:
    """The champion/unique modifiers that change a monster's resistances, as this build's
    MonUMod.txt has them (enabled rows of UMOD_RESISTS / UMOD_SET): key (its uniquemod), label, kind."""
    out = []
    for r in t.extra("MonUMod.txt"):
        i = _int(r.get("id"))
        if (i in UMOD_RESISTS or i in UMOD_SET) and r.get("enabled", "").strip() == "1":
            out.append(
                {
                    "key": r.get("uniquemod", "").strip(),
                    "label": UMOD_LABELS.get(i, r.get("uniquemod", "")),
                    "kind": "champion" if i in UMOD_CHAMPION else "unique",
                    "_id": i,
                    "_row": r,
                }
            )
    return out


def _apply_mods(t, res: dict, keys, d: int) -> list[dict]:
    """Raise `res` (type -> resistance, changed in place) by the modifiers `keys` in the order
    given, as UMOD_RESISTS says; [{key, label, added: {type: n}}]. ValueError for a modifier this
    build does not have, one that does not roll in difficulty `d` (MonUMod.txt upick/cpick (N)/(H)
    empty), a champion type with unique modifiers, or more than the difficulty + 1 a unique rolls
    (MAX_MODS in Hell)."""
    from .gamedata.common import DIFFICULTIES

    known = {m["key"].lower(): m for m in modifiers(t)}
    keys = [str(k).strip().lower() for k in (keys or []) if str(k).strip()]
    if len(set(keys)) != len(keys):
        raise ValueError("a modifier is given twice")
    picked = []
    for k in keys:
        m = known.get(k)
        if m is None:
            raise ValueError(
                f"no monster modifier {k[:30]!r} that changes resistances "
                f"(one of {', '.join(sorted(known))})"
            )
        col = ("cpick" if m["kind"] == "champion" else "upick") + ("", " (N)", " (H)")[
            d
        ]
        if not m["_row"].get(col, "").strip():
            raise ValueError(
                f"{m['label']} does not roll in {DIFFICULTIES[d].capitalize()} (MonUMod.txt {col})"
            )
        picked.append(m)
    champ = [m for m in picked if m["kind"] == "champion"]
    if champ and len(picked) > 1:
        raise ValueError(
            f"{champ[0]['label']} is a champion type: champions get no unique modifiers"
        )
    if len(picked) > MAX_MODS:
        raise ValueError(f"at most {MAX_MODS} unique modifiers")
    if (
        len(picked) > d + 1
    ):  # D2Game 6FC43D83: difficulty + 1 random ones (brain unique-monster-mod-roll-..., D707.6)
        raise ValueError(
            f"a unique monster rolls {d + 1} modifier{'s' if d else ''} in {DIFFICULTIES[d].capitalize()}"
            f", not {len(picked)}"
        )
    return _raise_res(res, picked)


def apply_mod_ids(t, res: dict, ids) -> list[dict]:
    """Raise `res` in place by MonUMod ids as a superunique has them (SuperUniques.txt Mod1-Mod3,
    in that order; D2MOO D2GAME_SpawnSuperUnique copies them without a roll, so no upick check):
    the ones with a resistance effect (UMOD_RESISTS / UMOD_SET) count, others change nothing here."""
    known = {m["_id"]: m for m in modifiers(t)}
    return _raise_res(res, [known[i] for i in ids if i in known])


def _raise_res(res: dict, picked: list[dict]) -> list[dict]:
    out = []
    for m in picked:
        added: dict[str, int] = {}
        if m["_id"] in UMOD_SET:
            kind, v = UMOD_SET[m["_id"]]
            added[kind] = v - res[kind]
            res[kind] = v
        else:
            immunities = sum(1 for v in res.values() if v >= IMMUNE)
            for kind, v, below in UMOD_RESISTS[m["_id"]]:
                if immunities >= 2:
                    break
                if below is not None and res[kind] >= below:
                    continue
                res[kind] += v
                added[kind] = v
                if res[kind] >= IMMUNE and res[kind] - v < IMMUNE:
                    immunities += 1
        out.append({"key": m["key"], "label": m["label"], "added": added})
    return out


def target(t, ident: str, difficulty: str | None = None, mods=None) -> dict:
    """The target monster: a MonStats.txt row by Id (case ignored) at one difficulty (default
    Hell), with its resistances (after the champion/unique modifiers `mods`, MonUMod uniquemod
    keys), immunities and undead/demon flags. ValueError if unknown."""
    from .gamedata import monsters as gm
    from .gamedata.common import DIFFICULTIES, difficulty_index

    d = difficulty_index(
        difficulty if difficulty not in (None, "") else TARGET_DIFFICULTY
    )
    r = gm._monstats(t).get(str(ident or "").strip().lower())
    if r is None or not gm._flag(r, "enabled"):
        raise ValueError(f"no monster {str(ident)[:40]!r} in this build's MonStats.txt")
    res, immune = gm._resists(r, d)
    out = {
        "id": r.get("Id", "").strip(),
        "name": gm._mon_name(t, r),
        "difficulty": DIFFICULTIES[d],
        "undead": gm._flag(r, "lUndead") or gm._flag(r, "hUndead"),
        "demon": gm._flag(r, "demon"),
        "resistances": res,
        "immune": immune,
    }
    if mods:
        out["table_resistances"] = dict(res)
        res = dict(res)
        out["mods"] = _apply_mods(t, res, mods, d)
        out["resistances"] = res
        out["immune"] = [k for k, v in res.items() if v >= IMMUNE]
    return out


def corpse(t, ident: str, level, difficulty: str | None = None) -> dict:
    """The corpse a Corpse Explosion blows up (D637.1): a MonStats.txt row by Id at `level` and one
    difficulty (default Hell), with its life at that level, MonStats minHP-maxHP x MonLvl.txt L-HP
    (gamedata.monsters._scaled). PD2's srvdofunc 55 takes a monster corpse's life as (min + max) x 128
    in 256ths, the middle of the two (brain corpse-explosion-adds-the-skill-damage). ValueError if
    the monster or the level is not one."""
    from .gamedata import monsters as gm
    from .gamedata.common import DIFFICULTIES, difficulty_index

    if isinstance(level, bool) or not isinstance(level, int) or not 1 <= level <= 120:
        raise ValueError("the corpse's level must be a whole number from 1 to 120")
    d = difficulty_index(
        difficulty if difficulty not in (None, "") else TARGET_DIFFICULTY
    )
    r = gm._monstats(t).get(str(ident or "").strip().lower())
    if r is None or not gm._flag(r, "enabled"):
        raise ValueError(f"no monster {str(ident)[:40]!r} in this build's MonStats.txt")
    lo, hi = gm._scaled(t, r, d, level)["life"]
    return {
        "id": r.get("Id", "").strip(),
        "name": gm._mon_name(t, r),
        "difficulty": DIFFICULTIES[d],
        "level": level,
        "life": [lo, hi],
        "life_256": (lo + hi) * 128,
    }


def curse_reductions(
    t, curses: dict | None, hard: dict
) -> tuple[dict[str, list[dict]], list[str]]:
    """What Conviction / Lower Resist at the levels in `curses` ({"conviction": 20, ...}) take off
    each resistance: type -> [{from, value}], from their Skills.txt aurastat/aurastatcalc columns.
    Synergies in the formula (Lower Resist's Curse Mastery) use the character's own hard points
    `hard`. Also the notes for formulas that cannot be worked out."""
    from .skillinfo import SkillCalc, Unevaluable

    out: dict[str, list[dict]] = {}
    left: list[str] = []
    if not curses:
        return out, left
    calc = SkillCalc(t, hard)
    for key, skill in CURSES:
        lvl = int(curses.get(key) or 0)
        if lvl <= 0:
            continue
        sid = next(
            (i for i, r in t.skills.items() if r.get("skill", "").strip() == skill),
            None,
        )
        if sid is None:
            left.append(f"{skill}: not in this build's Skills.txt")
            continue
        r = t.skills[sid]
        label = f"{t.skill_name(sid)} (level {lvl})"
        for i in range(1, 7):
            kind = RES_STATS.get(r.get(f"aurastat{i}", "").strip())
            if not kind:
                continue
            try:
                v = calc.formula(sid, f"aurastatcalc{i}", lvl)
            except (Unevaluable, ZeroDivisionError) as e:
                left.append(f"{label} {kind}: {e}")
                continue
            if v < 0:
                out.setdefault(kind, []).append({"from": label, "value": -v})
    return out, left


def targets(t, query: str, limit: int = MAX_TARGETS) -> dict:
    """Monsters to pick as the damage target: MonStats rows (enabled, with a name, killable)
    whose name or Id matches `query`, best first, with their Hell resistances."""
    from .gamedata import monsters as gm
    from .gamedata.common import score

    q = str(query or "").strip()[:60]
    limit = max(1, min(int(limit or MAX_TARGETS), MAX_TARGETS))
    found = []
    if q:
        spawns = gm._spawns(t)
        for i, r in enumerate(gm._monstats(t).values()):
            if not (
                gm._flag(r, "enabled")
                and gm._flag(r, "killable")
                and r.get("NameStr", "").strip()
            ):
                continue
            s = score(q, gm._mon_name(t, r), r.get("Id", ""))
            if s:
                group = (
                    0
                    if (
                        r.get("Id", "").strip().lower() in spawns or gm._flag(r, "boss")
                    )
                    else 1
                )
                found.append((-s, group, i, r))
    found.sort(key=lambda c: c[:3])
    out = []
    for *_k, r in found[:limit]:
        res, immune = gm._resists(r, 2)
        out.append(
            {
                "id": r.get("Id", "").strip(),
                "name": gm._mon_name(t, r),
                "undead": gm._flag(r, "lUndead") or gm._flag(r, "hUndead"),
                "demon": gm._flag(r, "demon"),
                "hell": res,
                **({"immune": immune} if immune else {}),
            }
        )
    return {"query": q, "total": len(found), "monsters": out}


# the classes D2Common 10747 lets dual-wield (CharStats rows Barbarian, Assassin; a Shadow is the monster side)
DUAL_WIELD_CLASS_IDS = (4, 6)


class _Local:
    """One weapon's local stats: its own lists, sockets, and active partial-set bonuses, with its
    per-level stats (ItemStatCost op 2/4 on the character level) turned into the stat they raise."""

    def __init__(self, t, sh, w, level: int, worn=()):
        self.v: dict[str, int] = {}
        if w is None:
            return
        ops = _level_ops(t)
        for st in [st for _label, _kind, st in sh._own_lists(t, w)] + sh.item_set_lists(
            t, w, worn
        ):
            for x in st:
                if x.get("param"):
                    continue
                name, val = x["stat"], int(x["value"])
                self.v[name] = self.v.get(name, 0) + val
                for tgt, shift in ops.get(name, ()):
                    self.v[tgt] = self.v.get(tgt, 0) + ((level * val) >> shift)

    def __getitem__(self, stat: str) -> int:
        return self.v.get(stat, 0)


def _level_ops(t) -> dict[str, list[tuple[str, int]]]:
    key = "_damage_level_ops"
    if key not in t._extra:
        out: dict[str, list] = {}
        for r in t.extra("ItemStatCost.txt"):
            op = r.get("op", "").strip()
            if op in ("2", "4") and r.get("op base", "").strip() == "level":
                for i in (1, 2, 3):
                    tgt = r.get(f"op stat{i}", "").strip()
                    if tgt:
                        out.setdefault(r.get("Stat", "").strip(), []).append(
                            (tgt, int(r.get("op param") or 0))
                        )
        t._extra[key] = out
    return t._extra[key]


def _weapons_row(t, code: str) -> dict:
    key = "_damage_weapons"
    if key not in t._extra:
        t._extra[key] = {r.get("code", "").strip(): r for r in t.extra("Weapons.txt")}
    return t._extra[key].get(code.strip(), {})


def _int(v) -> int:
    try:
        return int(str(v).strip() or 0)
    except ValueError:
        return 0


def layer_counts(t, weapon, other_hand, dual: bool, layer: str) -> bool:
    """Damage._layer_counts for a `weapon` (a Worn), `other_hand` a callable giving the other hand's item or None
    and `dual` whether the unit can dual-wield (D2Common 10747). BH.dll's 10079F80 makes the same test for the
    advanced page's critical chance (D889.1)."""
    if layer not in ("2han", "1han"):
        return t.is_type(weapon.item.code, layer)
    two, one = t.is_type(weapon.item.code, "2han"), t.is_type(weapon.item.code, "1han")
    if layer == "2han":
        return two and other_hand() is None
    if one and not two:
        return True
    return two and (one or dual) and other_hand() is not None


class Damage:
    only: frozenset | None = (
        None  # see __init__; subclasses that make their own (shadows, summons) work out all
    )

    def __init__(
        self,
        t,
        ctx,
        sh,
        worn,
        levels: dict,
        hard: dict,
        class_id: int,
        tgt: dict | None = None,
        corpse: dict | None = None,
        only: frozenset | None = None,
    ):
        self.t, self.ctx, self.sh, self.target = t, ctx, sh, tgt
        # skills() works out only these skills (by name) when given: the min-max planner reads its main
        # skill's numbers alone, and each skill is worked out on its own (D890.1)
        self.only = only
        self.corpse = (
            corpse  # from corpse(): the corpse Corpse Explosion blows up (D637.1)
        )
        self.levels, self.hard, self.class_id = levels, hard, class_id
        hands = [w for w in worn if w.active and w.slot in ("right hand", "left hand")]
        self.weapon, self.other = main_weapon(
            t, worn
        )  # save order, not the right hand (D885.1)
        self.offhand_item = next((w for w in hands if w is not self.weapon), None)
        self.worn_all = list(worn)
        self.loc = _Local(t, sh, self.weapon, ctx.level, self.worn_all)
        self.oloc = _Local(t, sh, self.other, ctx.level, self.worn_all)
        self.notes: list[str] = []
        self.merc = False  # a mercenary's hits (merc_compute): its skills need no weapon type (D333.1)
        self.merc_class = (
            None  # its Hireling.txt Class (MonStats row), for hireable mod 19 (D791.1)
        )
        self._calc = None
        if self.other:
            self.notes.append(
                f"Dual wielding: hits are worked out with {self.weapon.name}; the damage-related "
                f"stats of {self.other.name} (enhanced damage, +damage, elemental damage, critical/"
                "deadly strike, to-hit, leech...) count only for its own hits (D2Game)"
            )

    @property
    def calc(self):
        """The one CharCalc of this character (D380.1): every hit of every hand, the simulator and
        the summons read skill('X'.lvl) / .blvl through it, so two hands of one skill cannot take
        a synergy's level from two sources (D350.1 was that: the main hand on hard points)."""
        if self._calc is None:
            from .skillinfo import CharCalc

            self._calc = CharCalc(self.t, self.hard, self.levels, self.ctx, self.sh)
        return self._calc

    # -- the character's totals, without the other weapon's damage-related stats
    def tot(self, stat: str, param: int = 0) -> int:
        """The character's total of `stat` for a hit of this weapon: SUNITDMG_FillDamageValues first puts the
        weapon of the skill on and the other one off (D2Game 6FCFD486), which takes off every stat of the
        other weapon that ItemStatCost marks damagerelated (brain dual-wield-other-weapons-damage-stats-off,
        D707.12), LOCAL's and the rest (damagepercent, to-hit, leech, crushing blow, open wounds...)."""
        v = self.sh.total(self.ctx, stat, param)
        if not param and stat in damage_related(self.t):
            v -= self.oloc[stat]
        return v

    def _type_param_matches(self, stat: str) -> tuple[int, str]:
        """PD2's mastery function (ProjectDiablo.dll 103065E0 -> 10381790, brain
        weapon-mastery-damage-any-attacker, D653.5): the sum of every layer of a layered stat whose
        item type the weapon is (its parent types count; layer 0 never), not the largest; the 2han
        and 1han layers (Two and One Hand Mastery) count by what the other hand holds (D795.1)."""
        if not self.weapon:
            return 0, ""
        codes = list(self.t.type_row)
        tot, src = 0, []
        for (s, p), _raw in self.ctx.sums.items():
            if s != stat or not p or p >= len(codes):
                continue
            v = self.sh.total(self.ctx, s, p)
            if v and self._layer_counts(codes[p]):
                tot += v
                src += [
                    x.source.split(", with ")[0]
                    for x in self.ctx.parts
                    if x.stat == s and x.param == p
                ][:1]
        return tot, " + ".join(x for x in src if x)

    def _layer_counts(self, layer: str) -> bool:
        """Whether a mastery layer (an item type code) counts for the weapon that hits: PD2's
        10381790 (brain weapon-mastery-damage-any-attacker, D795.1). Any layer: the weapon is of that
        type, except two. 2han (Two Hand Mastery): a 2han weapon with nothing in the other hand
        (body location 5 for a weapon in 4, else 4). 1han (One Hand Mastery): a 1han weapon that is
        not 2han always; a 2han weapon only beside another item, and then also when it is not 1han
        if the attacker can dual-wield (D2Common 10747: a Barbarian or Assassin player). The game's
        "the other hand holds the same item" case counts as an empty hand here: a saved item has one
        body location, and for a 2han weapon both readings give the same answer."""
        dual = not self.merc and self.class_id in DUAL_WIELD_CLASS_IDS
        return layer_counts(self.t, self.weapon, self._other_hand, dual, layer)

    def _other_hand(self):
        """The item in the other hand of the weapon that hits (active set only)."""
        slot = "left hand" if self.weapon.slot == "right hand" else "right hand"
        return next(
            (
                x
                for x in getattr(self, "worn_all", ())
                if x.active and x.slot == slot and x is not self.weapon
            ),
            None,
        )

    # -- critical damage (PD2)
    def crit(self, mastery: tuple[int, str] | None = None) -> dict:
        """Critical and deadly strike; `mastery` replaces the melee weapon mastery's critical
        strike (a throw uses passive_mastery_throw_crit, D2Common_11024)."""
        cs_items = self.tot("item_crit_chance")
        cs_skill = self.tot("passive_critical_strike")
        cs_mast, cs_src = (
            mastery
            if mastery is not None
            else self._type_param_matches("passive_mastery_melee_crit")
        )
        cs_raw = cs_items + cs_skill + cs_mast
        cs = max(0, min(cs_raw, CS_CAP))
        ds_cap = min(DS_CAP + self.tot("item_maxdeadlystrike"), DS_HARD_CAP)
        ds_raw = self.tot("item_deadlystrike")
        ds = max(0, min(ds_raw, ds_cap))
        # 10304800: 200 / 150 + the stat at layer 0 + its layers that are item types of the weapon
        # (the mastery sum, 10381790; brain melee-critical-deadly-strike, D653.6)
        cm = (
            CS_MULT
            + self.tot("item_crit_multiplier")
            + self._type_param_matches("item_crit_multiplier")[0]
        )
        dm = (
            DS_MULT
            + self.tot("item_ds_multiplier")
            + self._type_param_matches("item_ds_multiplier")[0]
        )
        avg = average_multiplier(cs, cm, ds, dm)
        src = []
        if cs_items:
            src.append(
                {
                    "from": "critical strike from items",
                    "kind": "item",
                    "value": cs_items,
                }
            )
        if cs_skill:
            src.append(
                {"from": "Critical Strike (skill)", "kind": "skill", "value": cs_skill}
            )
        if cs_mast:
            src.append(
                {"from": f"weapon mastery: {cs_src}", "kind": "skill", "value": cs_mast}
            )
        return {
            "critical_strike": {
                "chance": cs,
                "uncapped": cs_raw,
                "cap": CS_CAP,
                "multiplier": cm,
                "sources": src + self.sh._sources(self.ctx, "item_crit_multiplier"),
            },
            "deadly_strike": {
                "chance": ds,
                "uncapped": ds_raw,
                "cap": ds_cap,
                "multiplier": dm,
                "sources": self.sh._sources(self.ctx, "item_deadlystrike")
                + self.sh._sources(self.ctx, "item_ds_multiplier"),
            },
            "average_multiplier": avg,
            "formula": "critical strike first, then deadly strike, physical damage only; average = "
            "CC x CM + (1 - CC) x DC x DM + the rest x1 (PD2 wiki, Critical Damage)",
        }

    def rogue_attack_own(self) -> tuple[int, int]:
        """The Act 1 Rogue's plain attack's own physical damage in whole points: MonStats.txt class 271's
        Skill1 (RogueMissile, Skills.txt 336) fires its srvmissilea (Missiles.txt rogue1), whose
        MinDamage-MaxDamage at HitShift go into her arrow's damage record before her stats 23-24 do
        (ProjectDiablo.dll 102FE855, 102FED5A; D805.1). (0, 0) when the tables do not name it."""
        mon = self.t.monster_by_class(ROGUEHIRE) or {}
        name = mon.get("Skill1", "").strip()
        r = next(
            (
                r
                for r in self.t.skills.values()
                if name and r.get("skill", "").strip() == name
            ),
            None,
        )
        m = self.t.missile((r or {}).get("srvmissilea", ""))
        if not m:
            return 0, 0
        sh = _int(m.get("HitShift"))
        return (_int(m.get("MinDamage")) << sh) >> 8, (
            _int(m.get("MaxDamage")) << sh
        ) >> 8

    def _hireable(
        self, lo: int, hi: int, parts: list, own: tuple[int, int] = (0, 0)
    ) -> tuple[int, int]:
        """A mercenary's stats 21-22 (`lo`-`hi`: its one-handed weapon's damage and its +min/+max damage)
        as a hit reads them, after the stock hireable unique mod 19 that every merc is made with
        (D2Game 6FC691A6; PD2 keeps it; brain merc-one-handed-weapon-counts-twice-hireable-mod-19, D785.2,
        D791.1). Its mode-start callback 6FC41B30 writes total 21 + total 23 - 1 (and 22 + 24 - 1), at
        least 0, into the mode list when the max is above 0 and the merc is not the Act 1 Rogue
        (6FC41B55, MonStats 271): the hit then reads 2 x 21 + 23 - 1.
        The Act 1 Rogue's arrow (D805.1): `lo`-`hi` is then her total stats 23-24, T (her bow's pair with
        its enhanced damage, her other gear's 23-24 and her Hireling.txt damage). The arrow is made with
        T + `own` as its stats 21-22 (`own`: the missile's own damage, rogue_attack_own for her plain
        attack, 0 for a skill arrow such as Fire Arrow or Exploding Arrow; ProjectDiablo.dll 102FE740),
        and her event-5 callback adds T - 1 again (D2Game 6FC43670, 6FC436EC), the sum at least 0
        (6FC43704): 2 x T + own - 1 on each end."""
        if self.merc_class == ROGUEHIRE and self.weapon is not None:
            out_lo, out_hi = max(lo + own[0] + lo - 1, 0), max(hi + own[1] + hi - 1, 0)
            if own[0] or own[1]:
                parts.append(
                    {
                        "from": "her arrow's own damage (Missiles.txt, ProjectDiablo.dll 102FE740)",
                        "kind": "base",
                        "value": f"{own[0]}-{own[1]}",
                    }
                )
            parts.append(
                {
                    "from": "her stats 23-24 again - 1, added to her arrows "
                    "(hireable mod 19, D2Game 6FC43670)",
                    "kind": "base",
                    "value": f"{out_lo - lo - own[0]}-{out_hi - hi - own[1]}",
                }
            )
            return out_lo, out_hi
        if hi <= 0:
            return lo, hi
        smin, smax = self.tot("secondary_mindamage"), self.tot("secondary_maxdamage")
        add_lo, add_hi = max(lo + smin - 1, 0), max(hi + smax - 1, 0)
        if (
            self.merc_class == ROGUEHIRE
        ):  # no bow in hand: her stats 23-24 - 1 once (6FC436EC)
            parts.append(
                {
                    "from": "its stats 23-24 (Hireling.txt damage) - 1, added to her arrows "
                    "(hireable mod 19, D2Game 6FC43670)",
                    "kind": "base",
                    "value": f"{add_lo - lo}-{add_hi - hi}",
                }
            )
            return add_lo, add_hi
        parts.append(
            {
                "from": "one-handed damage counted twice, + stats 23-24 (Hireling.txt damage) - 1 "
                "(hireable mod 19, D2Game 6FC41B30)",
                "kind": "base",
                "value": f"{add_lo}-{add_hi}",
            }
        )
        return lo + add_lo, hi + add_hi

    # -- one weapon hit
    def weapon_hit(
        self,
        skill_pct: int,
        src_dam: int,
        label: str,
        own: tuple[int, int] | None = None,
        pct_from: str | None = None,
        missile: bool = False,
        fills: int = 1,
        skill_weapon: bool = True,
        merc_own: tuple[int, int] = (0, 0),
    ) -> dict:
        """`merc_own`: the Act 1 Rogue's arrow's own damage in whole points, which joins her stats 23-24
        before her hireable mod 19 adds them again (Damage._hireable, D805.1): rogue_attack_own for her
        plain attack, 0 for a skill arrow.
        `skill_weapon` False: the used skill strikes with no weapon (Skills.txt weapsel 4, a kick) while
        the fill runs, as for Cobra Strike's stage combat a kick finisher lands (D714.1, D740.2). The
        weapon for the used skill (D2Game 6FC572C0) is then none: FillDamageValues still puts the main
        weapon's stats on (6FC57540), so the damage stats hold its damage, but the bonus step takes the
        path without a weapon (6FCFC5A2: at least 1-2, the unarmed strength %, no StrBonus/DexBonus,
        mastery or blunt bonus; brain weapon-damage-bonuses-flat-floors-and-percent) and no critical or
        deadly strike is rolled (melee-critical-deadly-strike). The weapon's one-hand pair is read.
        `pct_from`: where skill_pct comes from, when not the skill panel's "Damage: +N%" line.
        `own`: the skill's own physical damage in 256ths (SKILLS_GetMin/MaxPhysDamage). On a melee hit
        it is already in the damage record when the weapon bonuses run, so it is added after the %
        step, not raised by it, and the whole sum is x SrcDam / 128 (D2Game SUNITDMG_ApplyDamageBonuses
        6FCFC530, brain weapon-skill-srcdam-share-and-own-physical, D707.1). On a missile hit
        (`missile`, Damage.is_missile_hit) it is added to the weapon's SrcDam share and raised by the
        same % (D2Common MISSILE_CalculateDamageData: skill + SrcDam x weapon / 128, then x (100 + %)
        in D2Game MISSMODE_FillDamageParams; PD2's wiki words every such skill so: "N% Weapon Damage
        added to Skill Damage", D282.1).
        `fills`: how many times SUNITDMG_FillDamageValues (6FCFD450) runs on the one damage record
        (Blade Shield's strike: 2, pulse_skill, brain blade-shield-area-hit-pd2-callback, D723.1). Each
        run hands the record's current value into the roll and scales the sum by SrcDam / 128 (6FCFBED0,
        6FCFC6E2; elements 6FCFCDEA): v = (v + roll) x SrcDam / 128, so a run's share is scaled again by
        every later run. The +% to demons/undead joins the record's damage % in each run (6FCFD4D3,
        6FCFA8F8), so run k rolls with it k times. Critical strike is rolled in each run on the whole
        physical (`fill_parts` keeps the runs apart for it). The skill's own physical (melee) is in the
        record before the first run only."""
        t, sh = self.t, self.sh
        parts: list[dict] = []
        w = self.weapon
        armed = w is not None and skill_weapon
        if w is not None:
            d = t.item(w.item.code)
            two = bool(d and d.twohanded) or bool(
                d and not d.maxdam and d.twohandmaxdam
            )
            if not skill_weapon:
                two = False  # the path without a weapon reads mindamage/maxdamage (6FCFC5A2)
            if (
                two
                and self.class_id == 4
                and _int(_weapons_row(t, w.item.code).get("1or2handed"))
                and self.offhand_item is not None
            ):
                two = False  # a barbarian holds a 1-or-2-handed sword in one hand beside another item
            if two and not d.twohandmaxdam:
                two = False  # bows and crossbows: two-handed, with only the one pair (Weapons.txt)
            lo, hi = (d.twohandmindam, d.twohandmaxdam) if two else (d.mindam, d.maxdam)
            eth = bool(w.item.flag(sh.FLAG_ETHEREAL))
            low = w.item.quality == 1
            # low quality x3/4, ethereal x5/4 (sheet.ETHEREAL_DAMAGE, DECISIONS 51)
            lo, hi = weapon_base(lo, hi, ethereal=eth, inferior=low)
            fmin, fmax = (
                ("secondary_mindamage", "secondary_maxdamage")
                if two
                else ("mindamage", "maxdamage")
            )
            edmin, edmax = (
                self.loc["item_mindamage_percent"],
                self.loc["item_maxdamage_percent"],
            )
            bmin = lo + _r(lo, edmin, 100)
            bmax = hi + _r(hi, edmax, 100)
            parts.append(
                {
                    "from": f"{w.name}: base {lo}-{hi}"
                    + (" (low quality)" if low else "")
                    + (" (ethereal)" if eth else "")
                    + (f", +{edmax}% enhanced damage" if edmax else ""),
                    "kind": "item",
                    "value": f"{bmin}-{bmax}",
                }
            )
            amin, amax = bmin + self.tot(fmin), bmax + self.tot(fmax)
            fl_min, fl_max = self.tot(fmin), self.tot(fmax)
            if self.merc and two:  # its Hireling.txt damage is in stats 23-24 (D791.1)
                hmin, hmax = (
                    self.ctx.base.get(("secondary_mindamage", 0), 0),
                    self.ctx.base.get(("secondary_maxdamage", 0), 0),
                )
                fl_min, fl_max = fl_min - hmin, fl_max - hmax
                parts.append(
                    {
                        "from": "its Hireling.txt damage (stats 23-24, read by a two-handed hit)",
                        "kind": "base",
                        "value": f"{hmin}-{hmax}",
                    }
                )
            if fl_min or fl_max:
                parts.append(
                    {
                        "from": "+min/+max damage (items)",
                        "kind": "item",
                        "value": f"{fl_min}-{fl_max}",
                    }
                )
            if self.merc and (not two or self.merc_class == ROGUEHIRE):
                amin, amax = self._hireable(amin, amax, parts, merc_own)
            if not skill_weapon:
                amin, amax = max(amin, 1), max(amax, 2)
            nmin, nmax = amin << 8, amax << 8
        else:
            two = False
            amin, amax = self.tot("mindamage"), self.tot("maxdamage")
            if self.merc:
                amin, amax = self._hireable(amin, amax, parts)
            amin, amax = max(amin, 1), max(amax, 2)
            parts.append(
                {
                    "from": "unarmed (+min/+max damage, at least 1-2)",
                    "kind": "base",
                    "value": f"{amin}-{amax}",
                }
            )
            nmin, nmax = amin << 8, amax << 8
        normal = self.tot("item_normaldamage")
        if normal:
            parts.append({"from": "+damage (items)", "kind": "item", "value": normal})
        tmin, tmax = (normal << 8) + nmin, (normal << 8) + nmax
        if tmin < 1:
            tmin = 256
        if tmax <= tmin:
            tmax = tmin + 256

        pct_parts = []
        if skill_pct:
            pct_parts.append(
                {
                    "from": pct_from or f"{label} (skill panel, Damage +%)",
                    "kind": "skill",
                    "value": skill_pct,
                }
            )
        dp = self.tot("damagepercent")
        if dp:
            pct_parts.append(
                {
                    "from": "enhanced damage from skills and auras",
                    "kind": "skill",
                    "value": dp,
                    "parts": self.sh._sources(self.ctx, "damagepercent"),
                }
            )
        strength, dex = self.tot("strength"), self.tot("dexterity")
        if armed:
            row = _weapons_row(t, w.item.code)
            sb, db = _int(row.get("StrBonus")), _int(row.get("DexBonus"))
            if sb:
                pct_parts.append(
                    {
                        "from": f"strength {strength} x {sb}% (Weapons.txt StrBonus)",
                        "kind": "op",
                        "value": sb * strength // 100,
                    }
                )
            if db:
                pct_parts.append(
                    {
                        "from": f"dexterity {dex} x {db}% (Weapons.txt DexBonus)",
                        "kind": "op",
                        "value": db * dex // 100,
                    }
                )
            mast, msrc = self._type_param_matches("passive_mastery_melee_dmg")
            if mast:
                pct_parts.append(
                    {"from": f"weapon mastery: {msrc}", "kind": "skill", "value": mast}
                )
        else:
            pct_parts.append(
                {
                    "from": f"strength {strength} ("
                    + ("unarmed" if w is None else "no weapon for the skill")
                    + ")",
                    "kind": "op",
                    "value": strength,
                }
            )
        tg = self.target
        per_fill = 0  # the part of the % the record holds (+0xC), added again by each fill (D723.1)
        if (
            tg and tg["demon"]
        ):  # SUNITDMG_FillDamageValues: joins the hit's damage % when above 0
            v = self.tot("item_demondamage_percent")
            if v > 0:
                pct_parts.append(
                    {
                        "from": f"+{v}% damage to demons ({tg['name']} is one)",
                        "kind": "item",
                        "value": v,
                        "parts": self.sh._sources(self.ctx, "item_demondamage_percent"),
                    }
                )
                per_fill += v
        if tg and tg["undead"]:
            # stock D2Game 6FCFA8C0: 50 for a blunt weapon (ItemTypes blun) + item_undeaddamage_percent, and
            # the sum joins the % when above 0 (brain weapon-hit-demon-undead-and-blunt-bonus, D653.12, D707.2)
            blunt = 50 if armed and t.is_type(w.item.code, "blun") else 0
            v = self.tot("item_undeaddamage_percent")
            if blunt + v > 0:
                per_fill += blunt + v
                if blunt:
                    pct_parts.append(
                        {
                            "from": f"+50% damage to undead with a blunt weapon ({tg['name']} is one)",
                            "kind": "op",
                            "value": blunt,
                        }
                    )
                if v:
                    pct_parts.append(
                        {
                            "from": f"+{v}% damage to undead ({tg['name']} is one)",
                            "kind": "item",
                            "value": v,
                            "parts": self.sh._sources(
                                self.ctx, "item_undeaddamage_percent"
                            ),
                        }
                    )
        rest = sum(p["value"] for p in pct_parts) - per_fill
        pct = max(rest + per_fill, -90)
        off_min = (
            self.tot("item_mindamage_percent") - self.loc["item_mindamage_percent"]
        )
        off_max = (
            self.tot("item_maxdamage_percent") - self.loc["item_maxdamage_percent"]
        )
        if off_max or off_min:
            pct_parts.append(
                {
                    "from": "enhanced damage on items other than the weapon",
                    "kind": "item",
                    "value": off_max,
                    **({"min_end": off_min} if off_min != off_max else {}),
                }
            )
        src = src_dam or 128
        if own:
            parts.append(
                {
                    "from": f"{label}: its own physical damage"
                    + (
                        ""
                        if missile
                        else " (added after the % step, then x SrcDam / 128 with the rest)"
                    ),
                    "kind": "skill",
                    "value": f"{own[0] >> 8}-{own[1] >> 8}",
                }
            )
        pmin = pmax = 0
        runs = []  # each fill's physical share as it ends up, first fill first (fills > 1)
        for k in range(1, fills + 1):
            pk = max(rest + k * per_fill, -90)
            new = [
                tmin + _r(tmin, pk + off_min, 100),
                tmax + _r(tmax, pk + off_max, 100),
            ]
            pmin, pmax = pmin + new[0], pmax + new[1]
            if (
                own and not missile and k == 1
            ):  # the melee path: in the record before the bonuses (D707.1)
                pmin, pmax = max(pmin + own[0], 0), max(pmax + own[1], 0)
                new = [pmin, pmax]
            if src != 128:
                pmin, pmax = _r(pmin, src, 128), _r(pmax, src, 128)
                new = [_r(new[0], src, 128), _r(new[1], src, 128)]
            runs = [[_r(x, src, 128) if src != 128 else x for x in r] for r in runs] + [
                new
            ]
        if own and missile:
            pmin += own[0] + _r(own[0], pct + off_min, 100)
            pmax += own[1] + _r(own[1], pct + off_max, 100)
        phys = [max(pmin, 0) >> 8, max(pmax, 0) >> 8]

        elements = {}
        for name, smin, smax, mstat in ELEMENTS:
            lo_, hi_ = self.tot(smin), self.tot(smax)
            if hi_ <= 0:
                continue
            m = self.tot(mstat)
            emin, emax = lo_ << 8, hi_ << 8
            emin += _r(emin, m, 100)
            emax += _r(emax, m, 100)
            vmin = vmax = 0
            for _ in range(fills):
                vmin, vmax = vmin + emin, vmax + emax
                if src != 128:
                    vmin, vmax = _r(vmin, src, 128), _r(vmax, src, 128)
            elements[name] = {
                "min": vmin >> 8,
                "max": vmax >> 8,
                "items": [lo_, hi_],
                **({"mastery": m} if m else {}),
            }
        pois = self._item_poison(src, fills)
        if pois:
            elements["poison"] = pois
        instant = [
            phys[0] + sum(e["min"] for k, e in elements.items() if k != "poison"),
            phys[1] + sum(e["max"] for k, e in elements.items() if k != "poison"),
        ]
        out = {
            "physical": phys,
            "elements": elements,
            "total": instant,
            "percent": {"value": pct + off_max, "sources": pct_parts},
            "base": parts,
            "two_handed": two,
            "weapon_damage_share": src,
            **({} if skill_weapon else {"no_crits": True}),
        }
        if (
            fills > 1
        ):  # each run's physical share as it ends up (256ths), first run first
            out["fill_parts"] = runs
        return out

    def _item_poison(
        self, src: int, fills: int = 1, no_weapon: bool = False
    ) -> dict | None:
        """The items' poison x SrcDam / 128. `fills` (weapon_hit): each run of FillDamageValues hands
        the record's poison into the roll (6FCFD84C) and adds to the record's length: the override
        (6FCFD872), or poisonlength and then a division by poison_count (6FCFD88E, 6FCFD8A1).
        `no_weapon`: a kick's by a class that cannot dual-wield, with neither weapon's stats on (kick_hit, D899.1); a running Venom's state is in
        the totals and is read on any attack (6FCFD80D, brain venom-poison-on-any-attacker, D897.5)."""
        pmin, pmax = self.tot("poisonmindam"), self.tot("poisonmaxdam")
        if no_weapon:
            pmin, pmax = (
                pmin - self.loc["poisonmindam"],
                pmax - self.loc["poisonmaxdam"],
            )
        if pmax <= 0:
            return None
        m = self.tot("passive_pois_mastery")
        pmin += _r(pmin, m, 100)
        pmax += _r(pmax, m, 100)
        # SUNITDMG_FillDamageValues (6FCFD864, brain item-poison-rate-and-length-on-a-hit, D707.3): the length
        # is skill_poison_override_length when above 0 (Venom's state gives it); else poisonlength divided by
        # poison_count when that is above 1. poison_count is not saved: the item loader sets it to 1 in each
        # stat list it reads a poison block into, so it is the number of poison sources counted here.
        # Each fill adds to the record's length and divides only the poisonlength branch (D723.1).
        override = self.tot("skill_poison_override_length")
        each = self.tot("poisonlength") - (self.loc["poisonlength"] if no_weapon else 0)
        count = (
            self.tot("poison_count")
            or sum(1 for p in self.ctx.parts if p.stat == "poisonmaxdam" and p.raw > 0)
            or 1
        )
        rmin = rmax = length = 0
        for _ in range(fills):
            rmin, rmax = _r(rmin + pmin, src, 128), _r(rmax + pmax, src, 128)
            if override > 0:
                length += override
                continue
            length += each
            if count > 1:
                length //= count
        return {
            "min": rmin * length >> 8,
            "max": rmax * length >> 8,
            "seconds": round(length / 25, 2),
            "over_time": True,
            **({"mastery": m} if m else {}),
        }

    # -- throws (Forge #266)
    def throwable(self, w) -> bool:
        """ITEMS_CheckIfThrowable: the ItemTypes Throwable column of the item's first type."""
        d = self.t.item(w.item.code) if w is not None else None
        return bool(d and _int(self.t.type_row.get(d.type, {}).get("Throwable")))

    def _type_is(self, ty: str, target: str) -> bool:
        todo, seen = [ty], set()
        while todo:
            x = todo.pop()
            if not x or x in seen:
                continue
            if x == target:
                return True
            seen.add(x)
            todo.extend(self.t.type_equiv.get(x, ()))
        return False

    def is_throw(self, r: dict) -> bool:
        """A throwing skill as D2Common_11024 tells one: ranged, and its first itypea is a thrown
        weapon type (thro: Throw, the javelin skills, Double Throw's comb)."""
        a = r.get("itypea1", "").strip()
        return (
            r.get("range", "").strip() == "rng" and bool(a) and self._type_is(a, "thro")
        )

    def hand(self, w) -> "Damage":
        """This view with `w` as the weapon that hits and the other weapon's local affixes left
        out (dual wield, as for melee hits)."""
        if w is self.weapon:
            return self
        v = copy.copy(self)
        v.weapon, v.other = w, self.weapon
        v.loc, v.oloc = self.oloc, self.loc
        return v

    def _mastery(self, kind: str) -> tuple[int, str]:
        """A throw's mastery: passive_mastery_throw_<kind> (345-347) for the weapon's type, and
        never the melee one: PD2's 103065E0 reads only the throw stats once the weapon and the
        skill's itypea1 are throwable, a sum of 0 gives 0 (D653.5)."""
        return self._type_param_matches(f"passive_mastery_throw_{kind}")

    def throw_hit(
        self,
        skill_pct: int,
        src_dam: int,
        label: str,
        own_phys: tuple[int, int] | None = None,
    ) -> dict:
        """One thrown missile (D2Common Missile.cpp MISSILE_SetDamageStats, D2Game MissMode.cpp
        MISSMODE_FillDamageParams): base = the character's item_throw_min/maxdamage, i.e. the
        weapon's Weapons.txt minmisdam/maxmisdam with its own enhanced damage and flat damage
        (sheet.weapon_damage "throw", checked against the armory's missile damage) + the +min/+max
        damage of items other than weapons (ItemMods.cpp gives those to item_throw_* too); x SrcDam
        / 128; then x (100 + %) / 100 with % = the skill's + damagepercent + StrBonus/DexBonus x
        attribute / 100 + the throw (else melee) mastery + the larger of the other items' min and
        max enhanced damage, at least -90. Elemental damage from items as on a weapon hit. PD2's own set-up
        (ProjectDiablo.dll 102FE740, brain missile-damage-from-the-owner-and-srcdam, D707.11) adds no
        +damage (item_normaldamage) and floors neither end; `own_phys`, the skill's own physical damage in
        256ths, joins after the SrcDam share and is raised by the % with it."""
        t, sh, w = self.t, self.sh, self.weapon
        own = sh.weapon_damage(t, w, self.worn_all)
        if not own or "throw" not in own:
            raise _NotThrowable(
                f"needs a throwing weapon ({w.name} has no throwing damage)"
            )
        lo, hi = own["throw"]
        blo, bhi = own["base"]["throw"]
        ed = own.get("enhanced_damage", 0)
        parts = [
            {
                "from": f"{w.name}: throwing damage {blo}-{bhi} (Weapons.txt minmisdam/maxmisdam"
                + (", ethereal" if own.get("ethereal") else "")
                + ")"
                + (f", +{ed}% enhanced damage" if ed else ""),
                "kind": "item",
                "value": f"{lo}-{hi}",
            }
        ]
        fl_min = self.tot("mindamage") - self.loc["mindamage"]
        fl_max = self.tot("maxdamage") - self.loc["maxdamage"]
        if fl_min or fl_max:
            parts.append(
                {
                    "from": "+min/+max damage (other items)",
                    "kind": "item",
                    "value": f"{fl_min}-{fl_max}",
                }
            )
        nmin, nmax = (lo + fl_min) << 8, (hi + fl_max) << 8
        src = src_dam or 128
        nmin, nmax = _r(nmin, src, 128), _r(nmax, src, 128)
        if own_phys and (own_phys[0] or own_phys[1]):
            parts.append(
                {
                    "from": f"{label}: its own physical damage",
                    "kind": "skill",
                    "value": f"{own_phys[0] >> 8}-{own_phys[1] >> 8}",
                }
            )
            nmin, nmax = nmin + own_phys[0], nmax + own_phys[1]

        pct_parts = []
        if skill_pct:
            pct_parts.append(
                {
                    "from": f"{label} (skill panel, Damage +%)",
                    "kind": "skill",
                    "value": skill_pct,
                }
            )
        dp = self.tot("damagepercent")
        if dp:
            pct_parts.append(
                {
                    "from": "enhanced damage from skills and auras",
                    "kind": "skill",
                    "value": dp,
                    "parts": sh._sources(self.ctx, "damagepercent"),
                }
            )
        row = _weapons_row(t, w.item.code)
        strength, dex = self.tot("strength"), self.tot("dexterity")
        sb, db = _int(row.get("StrBonus")), _int(row.get("DexBonus"))
        if sb:
            pct_parts.append(
                {
                    "from": f"strength {strength} x {sb}% (Weapons.txt StrBonus)",
                    "kind": "op",
                    "value": sb * strength // 100,
                }
            )
        if db:
            pct_parts.append(
                {
                    "from": f"dexterity {dex} x {db}% (Weapons.txt DexBonus)",
                    "kind": "op",
                    "value": db * dex // 100,
                }
            )
        mast, msrc = self._mastery("dmg")
        if mast:
            pct_parts.append(
                {"from": f"weapon mastery: {msrc}", "kind": "skill", "value": mast}
            )
        off = max(
            self.tot("item_mindamage_percent") - self.loc["item_mindamage_percent"],
            self.tot("item_maxdamage_percent") - self.loc["item_maxdamage_percent"],
        )
        if off:
            pct_parts.append(
                {
                    "from": "enhanced damage on items other than the weapon",
                    "kind": "item",
                    "value": off,
                }
            )
        pct = max(sum(p["value"] for p in pct_parts), -90)
        phys = [
            max(nmin + _r(nmin, pct, 100), 0) >> 8,
            max(nmax + _r(nmax, pct, 100), 0) >> 8,
        ]

        elements = {}
        for name, smin, smax, mstat in ELEMENTS:
            lo_, hi_ = self.tot(smin), self.tot(smax)
            if hi_ <= 0:
                continue
            m = self.tot(mstat)
            emin, emax = lo_ << 8, hi_ << 8
            emin, emax = emin + _r(emin, m, 100), emax + _r(emax, m, 100)
            emin, emax = _r(emin, src, 128), _r(emax, src, 128)
            elements[name] = {
                "min": emin >> 8,
                "max": emax >> 8,
                "items": [lo_, hi_],
                **({"mastery": m} if m else {}),
            }
        pois = self._item_poison(src)
        if pois:
            elements["poison"] = pois
        instant = [
            phys[0] + sum(e["min"] for k, e in elements.items() if k != "poison"),
            phys[1] + sum(e["max"] for k, e in elements.items() if k != "poison"),
        ]
        cm, csrc = self._mastery("crit")
        return {
            "physical": phys,
            "elements": elements,
            "total": instant,
            "percent": {"value": pct, "sources": pct_parts},
            "base": parts,
            "two_handed": False,
            "weapon_damage_share": src,
            "thrown": w.name,
            "_crit_mastery": (cm, csrc),
        }

    def _missile_row(self, r: dict) -> dict:
        """The missile a throwing skill throws: Skills.txt srvmissilea, else srvmissile. PD2's Double
        Throw (srvdofunc 154) picks it by the weapon's Weapons.txt missiletype: throwknife (36)
        srvmissileb; javelin (1), glaive (37), pilum (371) srvmissilec; any other srvmissilea (brain
        double-throw-missile-by-weapon-missile-type, D653.8)."""
        col = "srvmissilea"
        if _int(r.get("srvdofunc")) == DOUBLE_THROW_DOFUNC and self.weapon is not None:
            mt = _int(_weapons_row(self.t, self.weapon.item.code).get("missiletype"))
            col = (
                "srvmissileb"
                if mt == 36
                else "srvmissilec"
                if mt in (1, 37, 371)
                else "srvmissilea"
            )
        return (
            self.t.missile(r.get(col, "").strip() or r.get("srvmissile", "").strip())
            or {}
        )

    def throw_skill(self, calc, sid: int, level: int, r: dict, pct: int) -> list[dict]:
        """A throwing skill's entries: its thrown hit with the skill's own elemental damage added
        (MISSILE_SetDamageStats: SKILLS_GetMin/MaxElemDamage with masteries). A missile with
        damage function 12 (MISSMODE_SrvDmg12_LightningJavelin: Lightning Bolt) becomes its element alone:
        its own + dParam1 % of the physical, the other fields 0 (D707.10). Double Throw (weapsel 3) throws both weapons: one entry per hand."""
        name = self.t.skill_name(sid)
        miss = self._missile_row(r)
        dmg_func = _int(miss.get("pSrvDmgFunc"))
        hands = [self.weapon]
        if _int(r.get("weapsel")) == 3 and self.other is not None:
            hands.append(self.other)
        out = []
        for i, w in enumerate(hands):
            v = self.hand(w)
            if not v.throwable(w):
                raise _NotThrowable(f"needs a throwing weapon ({w.name} is not one)")
            e = {
                "skill": name if i == 0 else f"{name}, second throw",
                "level": level,
                "kind": "throw",
                **v.throw_hit(
                    pct,
                    _int(r.get("SrcDam")),
                    name,
                    (calc.phys(sid, level, "min"), calc.phys(sid, level, "max"))
                    if _int(r.get("MinDam")) or _int(r.get("MaxDam"))
                    else None,
                ),
            }
            notes = (
                [f"{'first' if i == 0 else 'second'} throw: {w.name}"]
                if len(hands) > 1
                else []
            )
            clouds = False
            et = r.get("EType", "").strip()
            if et in SPELL_ELEMENTS and self.panel_funcs(sid) & PANEL_ELEM_DAMAGE:
                sp = self.spell(calc, sid, level, r)
                el = sp["element"]
                cur = dict(e["elements"].get(el) or {"min": 0, "max": 0})
                if sp.get("over_time"):
                    cur = {
                        "min": sp["min"],
                        "max": sp["max"],
                        "seconds": sp["seconds"],
                        "over_time": True,
                    }
                    clouds = True
                else:
                    cur["min"] += sp["min"]
                    cur["max"] += sp["max"]
                e["sources"] = sp["sources"]
                e["elements"] = {**e["elements"], el: cur}
            if dmg_func == 12:
                # D2Game 6FC5A850 (brain missile-damage-function-12-whole-hit-to-its-element, D707.10): the
                # hit becomes the missile's element alone, its own roll + the % (at most 100) of the
                # physical; every other field (the rest of the physical, other elements) is set to 0
                conv = min(_int(miss.get("dParam1")), 100)
                if conv > 0:
                    el = SPELL_ELEMENTS.get(
                        miss.get("EType", "").strip(), ("lightning",)
                    )[0]
                    lo, hi = e["physical"]
                    c_lo, c_hi = lo * conv // 100, hi * conv // 100
                    cur = dict(e["elements"].get(el) or {"min": 0, "max": 0})
                    cur["min"] += c_lo
                    cur["max"] += c_hi
                    cur["converted_physical"] = [c_lo, c_hi]
                    dropped = sorted(k for k in e["elements"] if k != el)
                    e["elements"] = {el: cur}
                    e["physical"] = [0, 0]
                    notes.append(
                        f"the whole hit becomes {el}: its own {el} + {conv}% of its physical damage "
                        f"({lo}-{hi}); a critical hit doubles that part first"
                        + (
                            f"; the rest ({', '.join(dropped)}) is dropped"
                            if dropped
                            else ""
                        )
                        + " (missile damage function 12)"
                    )
            elif dmg_func > 14:
                notes.append(
                    f"its missile also runs a damage function PD2 added (pSrvDmgFunc {dmg_func}, not in "
                    "the game code reference); what it changes, if anything, is not counted"
                )
            e["total"] = [
                e["physical"][0]
                + sum(
                    x["min"] for x in e["elements"].values() if not x.get("over_time")
                ),
                e["physical"][1]
                + sum(
                    x["max"] for x in e["elements"].values() if not x.get("over_time")
                ),
            ]
            subs = sorted(
                {
                    miss.get(k, "").strip()
                    for k in (
                        "SubMissile1",
                        "SubMissile2",
                        "SubMissile3",
                        "HitSubMissile1",
                        "HitSubMissile2",
                        "HitSubMissile3",
                        "HitSubMissile4",
                    )
                    if miss.get(k, "").strip()
                }
            )
            if subs and clouds:
                notes.append(
                    "physical: the javelin; poison: the skill's own over its length (its panel), "
                    "dealt by its clouds (" + ", ".join(subs) + "), counted once"
                )
            elif subs:
                notes.append(
                    "the missiles it releases (" + ", ".join(subs) + ") are not counted"
                )
            if notes:
                e["note"] = "; ".join(notes)
            out.append(e)
        return out

    # -- the skills
    def skill_pct(self, calc, sid: int, level: int) -> int | None:
        """The panel's "Damage: +N%" (SkillDesc descfunc 2 with StrSkill4 / StrSkill23), None if
        the skill has no such line."""
        d = self.t.skill_desc(sid)
        for prefix, n in (("desc", 6), ("dsc2", 5)):
            for i in range(1, n + 1):
                if _int(d.get(f"{prefix}line{i}")) != 2:
                    continue
                if (
                    d.get(f"{prefix}texta{i}", "").strip(),
                    d.get(f"{prefix}textb{i}", "").strip(),
                ) != SKILL_DAMAGE_TEXT:
                    continue
                return calc.eval_text(d.get(f"{prefix}calca{i}", ""), sid, level)
        return None

    @staticmethod
    def is_cast(r: dict) -> bool:
        """A spell: cast animation (anim or its sequence's seqtrans SC), or a special animation
        (Assassin traps, S1-S4) that is not a melee hit and needs no weapon type."""
        anim, seq = r.get("anim", "").strip(), r.get("seqtrans", "").strip()
        if "SC" in (anim, seq):
            return True
        return (
            anim[:1] == "S"
            and anim != "SQ"
            and r.get("range", "").strip() != "h2h"
            and not r.get("itypea1", "").strip()
        )

    @staticmethod
    def _phys_max(calc, sid: int, level: int) -> int:
        from .skillinfo import Unevaluable

        try:
            return calc.phys(sid, level, "max")
        except Unevaluable:
            return 1  # kicks: physical, from strength and dexterity

    def panel_funcs(self, sid: int) -> set[int]:
        d = self.t.skill_desc(sid)
        return {
            _int(d.get(f"{p}line{i}"))
            for p, n in (("desc", 6), ("dsc2", 5))
            for i in range(1, n + 1)
        }

    def why_not(self, sid: int, r: dict, throw: bool = False) -> str:
        """Why a weapon skill's hit is not worked out ('' if it is): a shield skill other than the
        game's shield hit (Damage.shield_skill) has no formula here."""
        if (
            any(r.get(f"itypea{i}", "").strip() == "shld" for i in (1, 2, 3))
            and _int(r.get("srvdofunc")) != SHIELD_HIT_DOFUNC
        ):
            return "uses the shield's damage in its own code, which is not worked out"
        return ""

    def shield_skill(self, calc, sid: int, level: int, r: dict) -> dict:
        """Smite (D319.1): D2MOO SKILLS_SrvDo150_Smite, which PD2 keeps (ProjectDiablo.dll 103B10A0)
        and the PD2 wiki confirms ("Smite has not mechanically changed in Project Diablo 2";
        S14 "now benefits from life steal and mana steal", the one addition in the dll):
        * base = the shield's Armor.txt mindam/maxdam (ItemsTxt nMinDam/nMaxDam, read raw: no
          ethereal bonus, no enhanced damage on the base) + Holy Shield's physical damage while
          its state is on (SKILLS_GetMin/MaxPhysDamage at Holy Shield's level, synergies on hard
          points);
        * SUNITDMG_ApplyDamageBonuses(unit, 0, shield, base, Damage +% (calc1), 0, 128): + "+damage",
          x (100 + calc1 + damage % from skills and auras + the shield's StrBonus x strength / 100
          + DexBonus x dexterity / 100 + a mastery for the shield's type, at least -90) %, with the
          enhanced damage of items other than the weapon added min and max apart;
        * the hit is sent with hit flag 2, so SUNITDMG_AllocCombat skips SUNITDMG_FillDamageValues:
          no critical/deadly strike, no elemental damage from items, no +% to demons/undead; it
          always lands (the dll sets the successful-hit result itself).
        Its crushing blow bonus (calc3 chance, calc4 efficiency, both at hard points) is PD2's
        crushing blow code (ProjectDiablo.dll 10346A3A); the simulator counts it (cb_bonus)."""
        t, name = self.t, self.t.skill_name(sid)
        shield = next(
            (
                w
                for w in self.worn_all
                if w.active
                and w.slot in ("left hand", "right hand")
                and t.is_type(w.item.code, "shld")
            ),
            None,
        )
        d = t.item(shield.item.code) if shield is not None else None
        if d is None:
            raise _NotWorkedOut("needs a shield")
        parts = [
            {
                "from": f"{shield.name}: shield damage {d.armor_mindam}-{d.armor_maxdam} (Armor.txt mindam/"
                "maxdam)",
                "kind": "item",
                "value": f"{d.armor_mindam}-{d.armor_maxdam}",
            }
        ]
        lo, hi = d.armor_mindam << 8, d.armor_maxdam << 8
        notes = []
        hs = next(
            (
                s
                for s, x in t.skills.items()
                if x.get("aurastate", "").strip() == HOLY_SHIELD_STATE
            ),
            None,
        )
        hs_level = (self.levels.get(hs) or {}).get("level", 0) if hs is not None else 0
        if hs_level > 0:
            h_lo, h_hi = calc.phys(hs, hs_level, "min"), calc.phys(hs, hs_level, "max")
            lo, hi = lo + h_lo, hi + h_hi
            parts.append(
                {
                    "from": f"{t.skill_name(hs)} level {hs_level}: its physical damage, while it is on",
                    "kind": "skill",
                    "value": f"{h_lo >> 8}-{h_hi >> 8}",
                }
            )
            notes.append(f"with {t.skill_name(hs)} on")
        normal = self.tot("item_normaldamage")
        if normal:
            parts.append({"from": "+damage (items)", "kind": "item", "value": normal})
        lo, hi = lo + (normal << 8), hi + (normal << 8)
        if lo < 1:
            lo = 256
        if hi <= lo:
            hi = lo + 256
        pct_parts = []
        skill_pct = self.skill_pct(calc, sid, level) or 0
        if skill_pct:
            pct_parts.append(
                {
                    "from": f"{name} (skill panel, Damage +%)",
                    "kind": "skill",
                    "value": skill_pct,
                }
            )
        dp = self.tot("damagepercent")
        if dp:
            pct_parts.append(
                {
                    "from": "enhanced damage from skills and auras",
                    "kind": "skill",
                    "value": dp,
                    "parts": self.sh._sources(self.ctx, "damagepercent"),
                }
            )
        strength, dex = self.tot("strength"), self.tot("dexterity")
        if d.armor_strbonus:
            pct_parts.append(
                {
                    "from": f"strength {strength} x {d.armor_strbonus}% (the shield's Armor.txt StrBonus)",
                    "kind": "op",
                    "value": d.armor_strbonus * strength // 100,
                }
            )
        if d.armor_dexbonus:
            pct_parts.append(
                {
                    "from": f"dexterity {dex} x {d.armor_dexbonus}% (the shield's Armor.txt DexBonus)",
                    "kind": "op",
                    "value": d.armor_dexbonus * dex // 100,
                }
            )
        on_shield = copy.copy(self)
        on_shield.weapon = shield
        mast, msrc = on_shield._type_param_matches("passive_mastery_melee_dmg")
        if mast:
            pct_parts.append(
                {"from": f"weapon mastery: {msrc}", "kind": "skill", "value": mast}
            )
        pct = max(sum(p["value"] for p in pct_parts), -90)
        off_min = (
            self.tot("item_mindamage_percent") - self.loc["item_mindamage_percent"]
        )
        off_max = (
            self.tot("item_maxdamage_percent") - self.loc["item_maxdamage_percent"]
        )
        if off_max or off_min:
            pct_parts.append(
                {
                    "from": "enhanced damage on items other than the weapon",
                    "kind": "item",
                    "value": off_max,
                    **({"min_end": off_min} if off_min != off_max else {}),
                }
            )
        pmin, pmax = lo + _r(lo, pct + off_min, 100), hi + _r(hi, pct + off_max, 100)
        phys = [max(pmin, 0) >> 8, max(pmax, 0) >> 8]
        hard = self.hard.get(sid, 0)
        cb = {
            "chance": calc.eval_text(r.get("calc3", ""), sid, hard)
            if r.get("calc3", "").strip()
            else 0,
            "efficiency": calc.eval_text(r.get("calc4", ""), sid, hard)
            if r.get("calc4", "").strip()
            else 0,
            "from": f"{name} at its {hard} hard points: Skills.txt calc3 (chance) and calc4 (efficiency), "
            "added in PD2's crushing blow code (ProjectDiablo.dll 10346A3A)",
        }
        notes += [
            "the shield's damage; no critical/deadly strike, no elemental damage from items and no +% "
            "to demons/undead (the game skips the weapon-hit step for it); always lands",
            f"crushing blow +{cb['chance']}% chance, +{cb['efficiency']}% efficiency (hard points)",
        ]
        e = {
            "skill": name,
            "level": level,
            "kind": "shield hit",
            "physical": phys,
            "elements": {},
            "total": list(phys),
            "percent": {"value": pct + off_max, "sources": pct_parts},
            "base": parts,
            "two_handed": False,
            "weapon_damage_share": 128,
            "no_crits": True,
            "always_hits": True,
            "cb_bonus": cb,
            "note": "; ".join(notes),
        }
        return e

    def uses_weapon(self, r: dict) -> str:
        """'' when the worn weapon (or none) fits the skill's itypea/etypea, else what it needs. D2Common
        6FDA0610 (D2MOO sub_6FDB1130; brain skill-weapon-item-types-itypea-etypea, D707.7) for the first set:
        an item none of whose types is an etypea1-2 and, when itypea1 is set, one of whose types is an
        itypea1-3; with no weapon, a skill with neither, or whose itypea1 is weap, mele or h2h and that has no
        itypeb1 (the other hand holds no weapon either: self.weapon is None)."""
        need = [x for x in (r.get(f"itypea{i}", "").strip() for i in (1, 2, 3)) if x]
        excl = [x for x in (r.get(f"etypea{i}", "").strip() for i in (1, 2)) if x]
        if not need and not excl:
            return ""
        if self.merc and self.weapon is not None:
            return (
                ""  # the hireling AI uses its skills with any weapon it holds (D333.1)
            )
        code = self.weapon.item.code if self.weapon else None
        if code is None:
            first = r.get("itypea1", "").strip()
            if (not first and not r.get("etypea1", "").strip()) or (
                first in UNARMED_ITYPES and not r.get("itypeb1", "").strip()
            ):
                return ""
            return f"needs a {self._type_word(need[0])}" if need else "needs a weapon"
        if any(self.t.is_type(code, x) for x in excl):
            return f"cannot be used with {self.weapon.name}"
        if not need or any(self.t.is_type(code, x) for x in need):
            return ""
        return f"needs a {self._type_word(need[0])}"

    def _type_word(self, code: str) -> str:
        return (
            (self.t.type_row.get(code, {}).get("ItemType", "") or code).strip().lower()
        )

    def spell(self, calc, sid: int, level: int, r: dict, src: int = 128) -> dict:
        """The skill's own element with its mastery, in 256ths until the end. src: a SrcDam share other
        than 128 scales each field (the min and max, a poison skill's rate a frame, not its length)
        x src / 128 in 256ths, truncated toward zero, as D2Common 6FDB9C60 does (D768.1)."""
        et = r.get("EType", "").strip()
        name, mstat = SPELL_ELEMENTS[et]
        lo, hi = calc.elem_min(sid, level), calc.elem_max(sid, level)
        m = self.tot(mstat)
        lo_m, hi_m = lo + _r(lo, m, 100), hi + _r(hi, m, 100)
        if src != 128:
            lo_m, hi_m = _r(lo_m, src, 128), _r(hi_m, src, 128)
        syn = r.get("EDmgSymPerCalc", "").strip()
        syn_pct = calc.formula(sid, "EDmgSymPerCalc", level) if syn else 0
        sources = [
            {
                "from": f"{self.t.skill_name(sid)} level {level} (EMin/EMax + level brackets"
                + (f", +{syn_pct}% synergies" if syn_pct else "")
                + ")",
                "kind": "skill",
                "value": f"{lo >> 8}-{hi >> 8}",
            }
        ]
        if m:
            sources.append(
                {
                    "from": f"+{m}% {name} skill damage",
                    "kind": "item",
                    "value": m,
                    "parts": self.sh._sources(self.ctx, mstat),
                }
            )
        out = {"element": name, "min": lo_m >> 8, "max": hi_m >> 8, "sources": sources}
        if name == "poison":
            frames = calc.elem_len(sid, level)
            out.update(
                {
                    "min": lo_m * frames >> 8,
                    "max": hi_m * frames >> 8,
                    "seconds": round(frames / 25, 2),
                    "over_time": True,
                }
            )
        return out

    # -- weapon skills with their own damage, conversions and kicks (Forge #282, D282.1)
    def _desc_lines(self, sid: int):
        d = self.t.skill_desc(sid)
        for prefix, n in (("desc", 6), ("dsc2", 5)):
            for i in range(1, n + 1):
                fn = _int(d.get(f"{prefix}line{i}"))
                if fn:
                    yield (
                        fn,
                        d.get(f"{prefix}texta{i}", "").strip(),
                        d.get(f"{prefix}textb{i}", "").strip(),
                        d.get(f"{prefix}calca{i}", ""),
                        d.get(f"{prefix}calcb{i}", ""),
                        f"{prefix}line{i}",
                    )

    def conversions(
        self, calc, sid: int, level: int, r: dict
    ) -> list[tuple[int, str, str]]:
        """PD2's "Converts N% Physical Damage to ..." panel lines (SkillDesc descfunc 66, string
        Convphy2<element>; ...elemalt/...magalt name the skill's own element, EType) and
        Concentrate's "Physical Damage Converted to Magic" (string StrConcMagConvert, its % on the
        Magic Damage +N% line): [(percent, element, where)]."""
        own = SPELL_ELEMENTS.get(r.get("EType", "").strip(), (None,))[0]
        out, lines = [], list(self._desc_lines(sid))
        for fn, ta, _tb, ca, _cb, where in lines:
            low = ta.lower()
            if fn == 66 and low.startswith("convphy2"):
                el = CONVERT_TO.get(low) or own
                pct = calc.eval_text(ca, sid, level) if ca.strip() else 0
                if el and pct > 0:
                    out.append((pct, el, f"SkillDesc {where} ({ta})"))
        if any(ta == "StrConcMagConvert" for _fn, ta, *_ in lines):
            for fn, ta, tb, ca, _cb, where in lines:
                if fn == 2 and ta == "StrSkill39" and ca.strip():
                    pct = calc.eval_text(ca, sid, level)
                    if pct > 0:
                        out.append(
                            (
                                pct,
                                "magic",
                                f"SkillDesc {where} (Physical Damage Converted to Magic)",
                            )
                        )
        return out

    def _elem_from_skill(
        self, calc, sid: int, level: int, r: dict, src: int
    ) -> dict | None:
        """The skill's own elemental damage on a weapon skill: SKILLS_GetMin/MaxElemDamage with
        synergies and mastery, x SrcDam / 128 as MISSILE_CalculateFinalDamage scales every element
        of a SrcDam missile (Magic Arrow's panel shows the same: its magic x 3/4), in 256ths before
        the whole points, a poison skill's rate rather than its total (D2Common 6FDB9C60, D768.1)."""
        et = r.get("EType", "").strip()
        if et not in SPELL_ELEMENTS or not (
            calc.elem_max(sid, level) or calc.elem_min(sid, level)
        ):
            return None
        sp = self.spell(calc, sid, level, r, src)
        if src != 128:
            sp["sources"][0]["from"] += f", x {src}/128 (SrcDam)"
        return sp

    def _weapon_share_line(self, sid: int) -> bool:
        """The panel says how much of the weapon's damage it uses ("75% Weapon Damage", "1/4
        Weapon Damage": descfunc 7 StrWeaponDmgPercent, descfunc 73 WeapDamsk)."""
        return any(
            (fn == 7 and ta == "StrWeaponDmgPercent")
            or (fn == 73 and ta == "WeapDamsk")
            for fn, ta, *_ in self._desc_lines(sid)
        )

    def _full_charge_pct(self, calc, sid: int, level: int) -> int | None:
        """Maul's "Damage: +a-b%" (descfunc 52, StrSkill4): b, at full charges."""
        for fn, ta, _tb, ca, cb, _w in self._desc_lines(sid):
            if fn == 52 and ta == "StrSkill4" and cb.strip():
                return calc.eval_text(cb, sid, level)
        return None

    def _missile_fan(self, calc, sid: int, level: int, r: dict) -> dict | None:
        """PD2's srvdofunc 8 (brain multishot-missile-fan-calc4-damage, D570.1): calc1 missiles, each
        with calc4 added to its damagepercent. None for another function or no calc4."""
        if (
            _int(r.get("srvdofunc")) != MISSILE_FAN_DOFUNC
            or not r.get("calc4", "").strip()
        ):
            return None
        pct = calc.formula(sid, "calc4", level)
        n = max(
            calc.formula(sid, "calc1", level) if r.get("calc1", "").strip() else 1, 1
        )
        return {
            "percent": pct,
            "missiles": n,
            "from": f"{self.t.skill_name(sid)} calc4: +{pct}% damage on each of its {n} arrows (PD2's srvdofunc 8)",
        }

    def _sacrifice_cost(self, calc, sid: int, level: int) -> dict:
        """PD2's srvdofunc 64 (brain sacrifice-costs-a-share-of-max-life, D570.1): calc2 % of the
        caster's own maximum life (stat 7, in 256ths, truncated), physical, on each hit."""
        pct = calc.formula(sid, "calc2", level)
        raw = self.sh.total(self.ctx, "maxhp") * pct // 100
        return {
            "life": raw >> 8,
            "percent": pct,
            "per": "hit",
            "from": f"{self.t.skill_name(sid)} calc2: {pct}% of your maximum life, physical, on each hit "
            "(PD2's srvdofunc 64; not a share of the damage dealt)",
        }

    def is_missile_hit(self, r: dict) -> bool:
        """missile_hit for this attacker's weapon."""
        return missile_hit(self.t, self.weapon, r)

    def weapon_skill(
        self,
        calc,
        sid: int,
        level: int,
        r: dict,
        extra_pct: int = 0,
        own_damage: bool = True,
        fills: int = 1,
    ) -> dict:
        """A weapon skill's hit: the weapon's SrcDam share + the skill's own physical damage
        (raised by the same %), + the skill's own element (x SrcDam / 128) and the items'
        elements; then PD2's conversions. Raises _NotWorkedOut when the panel does not say what
        the hit is. extra_pct: damage % that held charges add to a finishing move (D354.1), in
        the same sum as the skill's own %."""
        name = self.t.skill_name(sid)
        src = _int(r.get("SrcDam")) or 128
        pct = self.skill_pct(calc, sid, level)
        notes = []
        full = None
        fan = self._missile_fan(calc, sid, level, r)
        if fan:  # the game adds calc4 to every missile; the panel's Damage +% line, if any, shows the same
            pct = fan["percent"]
        if pct is None:
            full = self._full_charge_pct(calc, sid, level)
            if full is not None:
                pct = full
                notes.append(
                    f"at full charges (Damage +{full}%); its charges build up on hits"
                )
        own = None
        if own_damage and (_int(r.get("MinDam")) or _int(r.get("MaxDam"))):
            own = (calc.phys(sid, level, "min"), calc.phys(sid, level, "max"))
        sp = self._elem_from_skill(calc, sid, level, r, src)
        conv = self.conversions(calc, sid, level, r)
        veng = _int(r.get("srvdofunc")) == VENGEANCE_DOFUNC
        if pct is None and not (
            own or sp or conv or veng or self._weapon_share_line(sid)
        ):
            raise _NotWorkedOut(
                "its hit is worked out in the skill's own code (no Damage +% line on its panel)"
            )
        hit = self.weapon_hit(
            (pct or 0) + extra_pct,
            src,
            name,
            own=own,
            pct_from=fan and fan["from"],
            missile=self.is_missile_hit(r),
            fills=fills,
        )
        e = {
            "skill": name,
            "level": level,
            "kind": "weapon skill",
            **hit,
            "elements": {k: dict(v) for k, v in hit["elements"].items()},
        }
        if fan:
            e["missiles"] = fan["missiles"]
            notes.append(
                f"per arrow: {fan['missiles']} arrows, each with the damage % (PD2's srvdofunc 8)"
            )
        if _int(r.get("srvdofunc")) == SACRIFICE_DOFUNC:
            e["self_damage"] = self._sacrifice_cost(calc, sid, level)
        if veng:
            self._vengeance(calc, sid, level, r, e)
            notes.append(
                "the weapon strike, then on a hit a burst of fire, cold and lightning around the target "
                "(also on it): your own fire/cold/lightning damage without what Holy Fire, Holy Freeze, "
                "Holy Shock, Enchant and Cold Enchant give you, x (100 + its calc + mastery) %, plus its "
                "skill damage x mastery in each element; the burst never crits (PD2's srvdofunc 174)"
            )
        elif sp:
            el = sp["element"]
            cur = e["elements"].get(el)
            if sp.get("over_time"):
                e["elements"][el] = {
                    "min": sp["min"] + (cur or {}).get("min", 0),
                    "max": sp["max"] + (cur or {}).get("max", 0),
                    "seconds": sp["seconds"],
                    "over_time": True,
                }
            elif cur:
                cur["min"] += sp["min"]
                cur["max"] += sp["max"]
            else:
                e["elements"][el] = {"min": sp["min"], "max": sp["max"]}
            e["sources"] = sp["sources"]
        missile = self.is_missile_hit(r)
        for c_pct, el, where in conv:
            # a missile's damage function 1 moves DmgCalc1 %, at most 100; the melee step (FillDamageValues
            # 6FCFD99A) moves ConvPct % with no cap, the physical keeping the rest, at least 0 (D707.8)
            c_pct = min(c_pct, 100) if missile else c_pct
            lo, hi = e["physical"]
            c_lo, c_hi = lo * c_pct // 100, hi * c_pct // 100
            if el == "poison" and not missile:
                # 6FCFDA0C: an eighth of the part as the rate a frame, for at least 50 frames (2 s)
                cur = e["elements"].setdefault(
                    el, {"min": 0, "max": 0, "seconds": 2.0, "over_time": True}
                )
                frames = max(round(cur.get("seconds", 0) * 25), 50)
                cur.update({"seconds": round(frames / 25, 2), "over_time": True})
                cur["min"] += c_lo * frames // 8
                cur["max"] += (
                    c_hi * frames // 8
                )  # over time: not in the hit's critical base
            else:
                cur = e["elements"].setdefault(el, {"min": 0, "max": 0})
                cur["min"] += c_lo
                cur["max"] += c_hi
                cur["converted_physical"] = [c_lo, c_hi]
            e["physical"] = [max(lo - c_lo, 0), max(hi - c_hi, 0)]
            notes.append(
                f"{c_pct}% of its physical turns into {el} after the critical roll (D2Game), with no "
                "+% skill damage"
            )
        e["total"] = _instant(e)
        subs = [
            x
            for x in (
                r.get(k, "").strip()
                for k in ("srvmissile", "srvmissilea", "srvmissileb", "srvmissilec")
            )
            if x
            and (self.t.missile(x) or {}).get("Skill", "").strip().lower()
            != name.lower()
        ]
        if (
            subs and not veng
        ):  # (a missile whose Missiles.txt Skill is this skill is the hit itself)
            # D897.6 (brain skill-releases-that-deal-nothing): a name with no Missiles.txt row is never made, and
            # PD2's srvdofuncs 153 (Leap Attack) and 158 (Bash) make no missile at all
            none = sorted(
                {
                    x
                    for x in subs
                    if not self.t.missile(x)
                    or _int(r.get("srvdofunc")) in NO_MISSILE_DOFUNCS
                }
            )
            more = sorted(set(subs) - set(none))
            if none:
                notes.append(
                    "one hit; what its row names ("
                    + ", ".join(none)
                    + ") deals nothing: "
                    + (
                        "no Missiles.txt row"
                        if all(not self.t.missile(x) for x in none)
                        else "the game's code for the skill makes no missile"
                    )
                    + " (game code)"
                )
            if more:
                notes.append(
                    "one hit; what it releases ("
                    + ", ".join(more)
                    + ") is not counted (how much of it "
                    "reaches the target depends on where it stands)"
                )
        if notes:
            e["note"] = "; ".join(notes)
        return e

    def _aura_state_part(self, states: tuple[int, ...], stat: str) -> int:
        """What the caster's states `states` (States.txt ids) hold of `stat`: the parts of the running
        auras and buffs whose aurastate is one of them (own, party or mercenary: one state each)."""
        rows = self.t.extra("States.txt")
        names = {rows[i].get("state", "").strip() for i in states if i < len(rows)}
        skills = {
            self.t.skill_name(i)
            for i, r in self.t.skills.items()
            if r.get("aurastate", "").strip() in names
        }

        def skill_of(
            source: str,
        ) -> (
            str
        ):  # "Holy Fire (level 20, running)", "Holy Fire aura (level 8, from an item)"
            name = source.split(" (level")[0]
            return (
                name[: -len(" aura")]
                if name.endswith(" aura") and name not in skills
                else name
            )

        return sum(
            p.raw
            for p in self.ctx.parts
            if p.kind == "aura" and p.stat == stat and skill_of(p.source) in skills
        )

    def _vengeance(self, calc, sid: int, level: int, r: dict, e: dict) -> None:
        """PD2's srvdofunc 174 (brain pd2-srvdofunc-174-vengeance-strike-and-chain, D642.1). The strike
        is the weapon hit already in `e`; on a hit the burst around the target adds, per element, the
        caster's own min-max of it less its aura states', both raised by calcN + that mastery %
        (6FCFBED0), plus the skill's EMin-EMax with synergies rolled as physical (6FCBF210) and moved
        into each element with + it x mastery / 100 (1037C530); the burst has no physical part."""
        name = self.t.skill_name(sid)
        p_lo, p_hi = calc.elem_min(sid, level), calc.elem_max(sid, level)
        for el, smin, smax, col, states in VENGEANCE_ELEMENTS:
            pct = calc.formula(sid, col, level) if r.get(col, "").strip() else 0
            m = self.tot(SPELL_ELEMENTS_BY_NAME[el])
            vals = []
            for stat, p in ((smin, p_lo), (smax, p_hi)):
                own = (self.tot(stat) - self._aura_state_part(states, stat)) << 8
                vals.append(own + _r(own, pct + m, 100) + p + _r(p, m, 100))
            b_lo, b_hi = vals[0] >> 8, max(vals[1], vals[0]) >> 8
            cur = e["elements"].setdefault(el, {"min": 0, "max": 0})
            cur["min"] += b_lo
            cur["max"] += b_hi
            cur.update(
                {
                    "burst": [b_lo, b_hi],
                    "elemental_percent": pct,
                    **({"mastery": m} if m else {}),
                }
            )
        e["sources"] = [
            {
                "from": f"{name} level {level}: +{p_lo >> 8}-{p_hi >> 8} each element (EMin-EMax with "
                f"synergies, x mastery), your own fire/cold/lightning x (100 + calc1-3 + "
                f"mastery) %",
                "kind": "skill",
                "value": calc.formula(sid, "calc1", level),
            }
        ]
        chance = calc.formula(sid, "calc4", level) if r.get("calc4", "").strip() else 0
        if chance:
            e["chain"] = {
                "percent": chance,
                "frames_between": _int(r.get("Param5")),
                "distance": _int(r.get("Param6")),
                "from": f"{name} calc4: each unit the burst hits, other than your target and within "
                f"Param6 ({_int(r.get('Param6'))}) of you, sets off the same burst around it "
                f"{_int(r.get('Param5'))} frames later with a chance of {chance}%; each hop's "
                "radius is 1 smaller (at least 2) and its cold length 15 frames shorter; "
                "nothing else limits the hops (PD2's srvdofunc 174)",
            }

    def _kick_attribute(self, dex: int) -> tuple[int, int, str]:
        """The attribute part of a kick in 256ths (min, max, where from): a player's. PD2's kick
        (ProjectDiablo.dll 103022C0, brain kick-dexterity-formula-any-kicker) takes (dexterity << 8)
        / 4 and / 3, so a fraction of a point is kept; Dragon Flight's stock kick (D2Game 6FCB2360,
        brain dragon-flight-stock-kick-formula, D653.4) takes max(strength + dexterity - 20, 1) / 4
        and / 3, << 8. An attacker that is not a player has its own (shadows.ShadowDamage, D372.2)."""
        if getattr(self, "_kick_fn", None) in STOCK_KICK_DOFUNCS:
            n = max(self.tot("strength") + dex - 20, 1)
            return (
                (n // 4) << 8,
                (n // 3) << 8,
                (
                    f"strength + dexterity - 20 = {n}: /4 - /3 (the stock kick "
                    "Dragon Flight calls)"
                ),
            )
        return (
            (dex << 8) // 4,
            (dex << 8) // 3,
            f"dexterity {dex}: /4 - /3 (PD2's kick)",
        )

    def kick_hit(self, skill_pct: int, label: str) -> dict:
        """A kick, as the game's code works it out (D653.3, D653.4). E = the skill's kick damage %
        (with what held charges add). The boots part K (D2Common #10323 SKILLS_CalculateKickDamage):
        with boots 2 x item_kickdamage + the boots' Armor.txt mindam/maxdam (max at least min), and
        its % Kp = E + the enhanced damage of items other than weapons + max(the boots' StrBonus x
        strength / 100 + DexBonus x dexterity / 100 + damagepercent, -90); without boots K =
        item_kickdamage and Kp = E: #10323 puts both weapons' lists off while it reads these %s and the
        main one back on after (D2Common 6FDA1D46, 6FDA1D9B, 6FDA1EB2), so no weapon's stat counts there.
        The rest reads the kicker's totals with the main weapon's list on and the other's off (D899.1):
        the kick function takes off only the main weapon's own +min/+max (103023E0), and the fill (asked
        with flag 1) turns both off, then the main one back on for a class that can dual-wield (D2Game
        6FC57540: #10747, and the picker gives no weapon for weapsel 4), so its elements and poison count;
        for any other class the fill reads no weapon's.
        * PD2's kick (ProjectDiablo.dll 103022C0; Dragon Talon, Dragon Tail; brain
          kick-damage-function): the attribute part A (dexterity << 8 / 4 - / 3) + K + the +min/+max
          damage of items other than weapons + item_normaldamage (both << 8), all of it x (100 + Kp
          + the +% damage to demons/undead when the target is one) / 100, truncated, once; then
          its critical/deadly strike roll.
        * Dragon Flight (PD2's srvdofunc 178 calls the stock D2Game 6FCB2360; brain
          dragon-flight-stock-kick-formula): A (max(str + dex - 20, 1) / 4 - / 3, << 8) x (100 + E)
          / 100 + (K << 8) x (100 + Kp) / 100, nothing else, and no critical or deadly strike.
        Either rolls min + random % (max - min), so the top is max - 1 (in 256ths); no floor."""
        t = self.t
        stock = getattr(self, "_kick_fn", None) in STOCK_KICK_DOFUNCS
        # the fill's switch (6FC57540, flag 1): both weapons off, the main one on again for a dual-wielder (D899.1)
        main_on = not self.merc and self.class_id in DUAL_WIELD_CLASS_IDS
        parts = []
        boots = next(
            (w for w in self.worn_all if w.active and t.is_type(w.item.code, "boot")),
            None,
        )
        d = t.item(boots.item.code) if boots is not None else None
        dex, strength = self.tot("dexterity"), self.tot("strength")
        e_pct = skill_pct
        a_lo, a_hi, a_from = self._kick_attribute(dex)
        k = self.tot("item_kickdamage")
        fl_min = (
            self.tot("mindamage") - self.loc["mindamage"]
        )  # tot() already leaves the other weapon's out
        fl_max = self.tot("maxdamage") - self.loc["maxdamage"]
        normal = self.tot("item_normaldamage")
        pct_parts = []
        if e_pct:
            pct_parts.append(
                {
                    "from": f"{label} (skill panel, kick damage +%)",
                    "kind": "skill",
                    "value": e_pct,
                }
            )
        if d is not None:
            kmin = 2 * k + d.armor_mindam
            kmax = max(kmin, 2 * k + d.armor_maxdam)
            parts.append(
                {
                    "from": f"{boots.name}: kick damage {d.armor_mindam}-{d.armor_maxdam} (Armor.txt mindam/"
                    "maxdam)" + (f" + 2 x {k} kick damage" if k else ""),
                    "kind": "item",
                    "value": f"{kmin}-{kmax}",
                }
            )
            off = (
                self.tot("item_maxdamage_percent") - self.loc["item_maxdamage_percent"]
            )
            if off:
                pct_parts.append(
                    {
                        "from": "enhanced damage on items other than weapons",
                        "kind": "item",
                        "value": off,
                    }
                )
            # read with both weapons' lists off (6FDA1E68): a weapon's damagepercent is not in it (D899.1)
            attr = (
                d.armor_strbonus * strength // 100
                + d.armor_dexbonus * dex // 100
                + self.tot("damagepercent")
                - self.loc["damagepercent"]
            )
            pct_parts.append(
                {
                    "from": f"strength {strength} x {d.armor_strbonus}%"
                    + (
                        f", dexterity {dex} x {d.armor_dexbonus}%"
                        if d.armor_dexbonus
                        else ""
                    )
                    + " (the boots' Armor.txt StrBonus/DexBonus) + damage % from skills and auras",
                    "kind": "op",
                    "value": max(attr, -90),
                }
            )
        else:
            kmin = kmax = k
            parts.append(
                {
                    "from": "no boots: kick damage from items only",
                    "kind": "item",
                    "value": f"{k}-{k}",
                }
            )
        elements = {}
        for (
            name,
            smin,
            smax,
            mstat,
        ) in ELEMENTS:  # FillDamageValues at SrcDam 128, after its switch (D899.1)
            lo_, hi_ = self.tot(smin), self.tot(smax)
            if not main_on:
                lo_, hi_ = lo_ - self.loc[smin], hi_ - self.loc[smax]
            if hi_ > 0:
                m = self.tot(mstat)
                emin, emax = lo_ << 8, hi_ << 8
                emin, emax = emin + _r(emin, m, 100), emax + _r(emax, m, 100)
                elements[name] = {
                    "min": emin >> 8,
                    "max": emax >> 8,
                    "items": [lo_, hi_],
                    **({"mastery": m} if m else {}),
                }
        if stock:
            p = sum(x["value"] for x in pct_parts)
            blo, bhi = a_lo + _r(a_lo, e_pct, 100), a_hi + _r(a_hi, e_pct, 100)
            parts.insert(
                0,
                {
                    "from": a_from + (f", +{e_pct}% {label}" if e_pct else ""),
                    "kind": "op",
                    "value": f"{blo >> 8}-{bhi >> 8}",
                },
            )
            kmin, kmax = kmin << 8, kmax << 8
            lo = blo + kmin + _r(kmin, p, 100)
            hi = bhi + kmax + _r(kmax, p, 100)
        else:
            parts.insert(
                0, {"from": a_from, "kind": "op", "value": f"{a_lo >> 8}-{a_hi >> 8}"}
            )
            if fl_min or fl_max:
                parts.append(
                    {
                        "from": "+min/+max damage (items other than weapons)",
                        "kind": "item",
                        "value": f"{fl_min}-{fl_max}",
                    }
                )
            if normal:
                parts.append(
                    {"from": "+damage (items)", "kind": "item", "value": normal}
                )
            tg = self.target
            for flag, stat, word in (
                ("demon", "item_demondamage_percent", "demons"),
                ("undead", "item_undeaddamage_percent", "undead"),
            ):
                v = self.tot(stat) if tg and tg[flag] else 0
                if v:
                    pct_parts.append(
                        {
                            "from": f"+{v}% damage to {word} ({tg['name']} is one)",
                            "kind": "item",
                            "value": v,
                        }
                    )
            p = sum(x["value"] for x in pct_parts)
            lo = _r(a_lo + ((kmin + fl_min + normal) << 8), 100 + p, 100)
            hi = _r(a_hi + ((kmax + fl_max + normal) << 8), 100 + p, 100)
        phys = [lo >> 8, (max(hi, lo + 1) - 1) >> 8]
        total = [
            phys[0] + sum(x["min"] for x in elements.values()),
            phys[1] + sum(x["max"] for x in elements.values()),
        ]
        pois = self._item_poison(
            128, no_weapon=not main_on
        )  # the fill's poison part, SrcDam 128 (D897.5, D899.1)
        if pois:
            elements["poison"] = pois
        out = {
            "physical": phys,
            "elements": elements,
            "total": total,
            "percent": {"value": p, "sources": pct_parts},
            "base": parts,
            "two_handed": False,
            "weapon_damage_share": 128,
        }
        if stock:
            out["no_crits"] = (
                True  # the stock kick sets flag bit 0: past both critical rolls (6FCFD4F2, D653.4)
            )
        return out

    def _cast_state_reason(self, sid: int) -> str:
        """Why a cast state with damage on its panel is no row of its own. A buff whose stats are damage on
        the caster's hits (Venom, Fire Claws: sheet.hit_buffs) is in every weapon hit and kick while it runs
        (the damage fill reads it on any attack, brain venom-poison-on-any-attacker; D897.5)."""
        if sid in self.sh.hit_buffs(self.t, self.class_id):
            if sid in (getattr(self.ctx, "running", ()) or ()):
                return (
                    "a buff, no hit of its own: it is running, so its damage is counted in every weapon hit "
                    "and kick"
                )
            return (
                "a buff, no hit of its own: its damage is counted in every weapon hit and kick only while it "
                "runs (give it as running)"
            )
        return "a cast state: its damage comes while the state lasts (on hits or around the caster), not as one hit"

    def kick_skill(
        self, calc, sid: int, level: int, r: dict, extra_pct: int = 0
    ) -> dict:
        """Dragon Talon / Dragon Flight: the kick with their "kick damage +N%" (Eskillkickdamage;
        the game's Param1 + (lvl-1) x Param2, the panel adds the synergies). Dragon Tail: the kick
        with no skill % (SKILLS_SrvSt27_DragonTail), all of it fire (Convphy2fire 100, PD2 S6
        "converts its damage to fire before dealing the initial physical attack"), plus its
        explosion: the kick's damage x (100 + its "Fire Damage +N%" + fire mastery) % as fire
        (calc1 = that panel line; the 100 is PD2's: ProjectDiablo.dll 103AF7C4, D379.1. Stock
        SKILLS_SrvDo050_DragonTail has no 100). The explosion's kick (103AF781 -> 103022C0) rolls
        critical/deadly strike into its physical damage (10304800) before the x %, so the explosion
        keeps critical damage (D400.1). The first kick (srvstfunc 27, 103B5F40) lands as physical
        damage with its own critical/deadly roll, whatever its panel's "Converts 100% Physical Damage
        to Fire" says: no code on its path sets the damage record's conversion (D454.1), so the
        panel's conversion line is noted, not applied.
        extra_pct: damage % that held charges add to a finishing kick (D354.1), in the same sum as
        the kick damage %. Dragon Tail's explosion is worked out from the kick without it: the
        game releases the charges before it works the explosion out."""
        self._kick_fn = _int(
            r.get("srvdofunc")
        )  # which game function works the kick out (D417.1, D653.4)
        try:
            return self._kick_skill(calc, sid, level, r, extra_pct)
        finally:
            self._kick_fn = None

    def _kick_skill(self, calc, sid: int, level: int, r: dict, extra_pct: int) -> dict:
        name = self.t.skill_name(sid)
        pct, fire_pct = 0, None
        for fn, ta, _tb, ca, _cb, _w in self._desc_lines(sid):
            if fn == 2 and ta == "Eskillkickdamage" and ca.strip():
                pct = calc.eval_text(ca, sid, level)
            elif fn == 2 and ta == "StrFireDamage" and ca.strip():
                fire_pct = calc.eval_text(ca, sid, level)
        e = {
            "skill": name,
            "level": level,
            "kind": "kick",
            **self.kick_hit(pct + extra_pct, name),
        }
        e["elements"] = {k: dict(v) for k, v in e["elements"].items()}
        notes = []
        kick = (
            list(self.kick_hit(pct, name)["physical"])
            if extra_pct
            else list(e["physical"])
        )
        for c_pct, el, where in self.conversions(calc, sid, level, r):
            # D454.1: the kick's damage record is zeroed (103B5FE1) and nothing on its path writes its
            # ConvType/ConvPct, so SUNITDMG_FillDamageValues converts none of it
            notes.append(
                f"the kick lands as physical damage with its critical/deadly strike: its panel says "
                f"{c_pct}% turns into {el} ({where}), but the game's code converts none of it "
                "(ProjectDiablo.dll 103B5F40, D454.1)"
            )
        if fire_pct is not None:
            m = self.tot("passive_fire_mastery")
            x_pct = 100 + fire_pct + m  # D379.1
            x_lo, x_hi = kick[0] * x_pct // 100, kick[1] * x_pct // 100
            cur = e["elements"].setdefault("fire", {"min": 0, "max": 0})
            cur["min"] += x_lo
            cur["max"] += x_hi
            cur["explosion"] = [x_lo, x_hi]
            # the explosion's kick rolls its own critical/deadly strike before the x pct (D400.1), so the
            # whole explosion takes it, as a part converted after the roll does (crit_base)
            cur["converted_physical"] = [x_lo, x_hi]
            notes.append(
                f"its explosion: the kick x {x_pct}% (100 + Fire Damage +{fire_pct}%"
                + (f" + {m}% fire skill damage" if m else "")
                + ") as fire, counted once on the kicked "
                "monster (ProjectDiablo.dll 103AF7C4, D379.1); its kick rolls critical/deadly strike "
                "of its own first, so the explosion takes it (103AF781 -> 10304800, D400.1)"
            )
        e["total"] = _instant(e)
        n_kicks = None
        for fn, ta, _tb, ca, _cb, _w in self._desc_lines(sid):
            if fn == 36 and ca.strip():
                n_kicks = calc.eval_text(ca, sid, level)
        if n_kicks:
            notes.append(f"per kick; {n_kicks} kicks per use (its panel)")
        notes.append(
            "no weapon damage (the game takes the weapons' stats off for a kick)"
        )
        e["note"] = "; ".join(notes)
        return e

    def pulse_skill(self, calc, sid: int, level: int, r: dict) -> dict:
        """Blade Shield: a state on the character that strikes nearby monsters with the weapon's
        SrcDam share alone, once per period (Skills.txt perdelay): PD2's callback of srvdofunc 142
        starts from an empty damage record, so the skill's own MinDam/MaxDam is never in it (brain
        blade-shield-area-hit-pd2-callback, D653.7). The record is filled twice (D709.1): the callback
        fills it, and AllocCombat fills it again because Blade Shield's HitFlags lack 2; the second fill
        starts from the first's values (D723.1): each part is (first + second roll x SrcDam / 128) x
        SrcDam / 128, and critical strike is rolled in each fill on the whole physical."""
        # PD2's callback starts the record's hit flags as Skills.txt HitFlags and fills it once;
        # AllocCombat fills it again unless they hold HIT_FLAG_FILLED
        fills = 1 if _int(r.get("HitFlags")) & HIT_FLAG_FILLED else 2
        e = self.weapon_skill(calc, sid, level, r, own_damage=False, fills=fills)
        e["kind"] = "pulse"
        notes = [e.get("note")] if e.get("note") else []
        runs = e.pop("fill_parts", None)
        if runs:
            c = self.crit()
            e["crit_avg"] = _fill_crit(runs, c["average_multiplier"])
            e["crit_max"] = _fill_crit(
                runs, c["critical_strike"]["multiplier"] / 100, end=1
            )
        if fills > 1:
            share = _int(r.get("SrcDam")) or 128
            notes.append(
                f"each strike is filled twice (PD2's callback, then AllocCombat): (first fill + a new "
                f"roll) x {share}/128, so the first counts {share}/128 x {share}/128; critical strike "
                "is rolled in each fill, and +% to demons/undead counts twice in the second"
            )
        if r.get("perdelay", "").strip():
            # D2Game SKILL_ComputePeriodicRate: every max(5, perdelay) frames
            frames = max(5, calc.formula(sid, "perdelay", level))
            e["pulse_frames"] = frames
            notes.append(
                f"strikes once every {frames} frames ({round(frames / 25, 2)} s; Skills.txt perdelay, "
                "at least 5) while it lasts"
            )
        e["note"] = "; ".join(notes)
        return e

    def summon_skill(self, calc, sid: int, level: int, r: dict) -> dict | None:
        """A summon's hit, where the skill gives it (Forge #282, D282.1):
        * a summon whose panel shows the skill's own elemental damage (traps, Hydra: descfunc 10
          or 24): that damage, with the element's +% skill damage and without the character's
          pierce (PD2 wiki: Hydra "classified as a summoned creature, and thus does not benefit
          from Fire Resistance Pierce"; sentries "no longer benefit from resistance penetration
          (they still benefit from +% elemental damage)");
        * Blade Sentinel (SrcDam: "100% Weapon Damage added to Skill Damage", wiki): a weapon
          skill hit, with half the character's physical pierce (wiki) and no other pierce.
        A monster whose damage is its own (MonStats/MonLvl by difficulty, with the skill's
        bonuses) is listed as not worked out; summons that deal no damage are left out."""
        name = self.t.skill_name(sid)
        fns = self.panel_funcs(sid)
        pet = r.get("pettype", "").strip().lower()
        from . import summons

        if _int(r.get("SrcDam")) and not summons.attacks_with_skill(self.t, r):
            # (Raise Skeleton Archer's SrcDam is its arrow's share of the archer's own damage, D344.1)
            if not self._weapon_share_line(sid):
                return None  # Decoy: a copy of the character, not a hit of the skill's
            e = self.weapon_skill(calc, sid, level, r)
            e["kind"] = "summon"
            e["pierce_share"] = {"physical": 50}
            e["note"] = "; ".join(
                x
                for x in (
                    e.get("note"),
                    "a summon (PD2 wiki): half your physical pierce, no "
                    "other; how often it hits is not worked out",
                )
                if x
            )
            return e
        et = r.get("EType", "").strip()
        if fns & SUMMON_ELEM_DAMAGE and et in SPELL_ELEMENTS:
            sp = self.spell(calc, sid, level, r)
            e = {
                "skill": name,
                "level": level,
                "kind": "summon",
                "physical": [0, 0],
                "elements": {
                    sp["element"]: {
                        k: v for k, v in sp.items() if k not in ("element", "sources")
                    }
                },
                "sources": sp["sources"],
                "pierce_share": {},
            }
            if fns & PANEL_PHYS_DAMAGE:
                ps = self.phys_spell(calc, sid, level, r)
                e["physical"], e["sources"] = (
                    ps["physical"],
                    ps["sources"] + e["sources"],
                )
            e["total"] = _instant(e)
            e["note"] = (
                "per shot: the skill's damage with +% skill damage, without your pierce (PD2 wiki); "
                "how often it fires is not worked out"
            )
            return e
        if pet in NO_DAMAGE_PETS or not r.get("summon", "").strip():
            return None
        if summons.deals_no_damage(self.t, r):
            return None  # Carrion Vine, Solar Creeper: their corpse skills hurt nothing (D371.1)
        if pet != "assassintrap" and summons.fights_for_itself(self.t, r):
            # a summoned monster fighting for itself (Forge #318, D318.1)
            try:
                return summons.monster_hit(self, sid, level, r)
            except summons.NotWorkedOut as e:
                return {"skill": name, "level": level, "reason": str(e)}
        if et in SPELL_ELEMENTS and calc.elem_max(sid, level):
            line = sorted(fns - {0, 1, 12})
            return {
                "skill": name,
                "level": level,
                "reason": "a summon dealing the skill's own damage, but its panel line (SkillDesc descfunc "
                f"{', '.join(map(str, line)) or 'none'}) is not one this model reads as one hit",
            }
        return {
            "skill": name,
            "level": level,
            "reason": "a summoned monster: how it attacks is not worked out",
        }

    def _corpse_explosion(
        self, calc, sid: int, level: int, r: dict, entry: dict
    ) -> None:
        """PD2's srvdofunc 55 (brain corpse-explosion-adds-the-skill-damage, D570.2): the stock corpse
        damage, calc1-calc2 % of the corpse's life with calc3 % of it the skill's element, and the
        skill's own physical and elemental damage (entry's numbers) added on top. The corpse's life is
        not known here unless a corpse is given (D637.1): then its physical and elemental numbers too,
        in `total`; else only the shares, not in `total`."""
        lo, hi = calc.formula(sid, "calc1", level), calc.formula(sid, "calc2", level)
        share = min(max(calc.formula(sid, "calc3", level), 1), 100)
        el = SPELL_ELEMENTS[r.get("EType", "").strip()][0]
        entry["corpse"] = {
            "life_percent": [lo, hi],
            "element": el,
            "element_share": share,
            "from": f"{self.t.skill_name(sid)} calc1-calc2: {lo}-{hi}% of the corpse's life, "
            f"{share}% of it {el} (calc3) and the rest physical; lowered by your level / "
            "the corpse's level when the corpse is higher (PD2's srvdofunc 55)",
        }
        entry["note"] = (
            f"each explosion: {lo}-{hi}% of the corpse's life ({share}% {el}, the rest physical), "
            f"plus the skill's own physical and {el} damage shown here (PD2 adds it on top); items "
            "do not raise it (no SrcDam); no critical/deadly strike (PD2 S14)"
        )
        c = self.corpse
        if not c:
            return
        # D637.1: the corpse's life in 256ths x calc1 / calc2 %, x your level / its level when it is
        # higher; calc3 % of that is the element, the rest physical; shown in whole points
        cl, ml = self.ctx.level, c["level"]

        def roll(pct: int) -> int:
            v = c["life_256"] * pct // 100
            return v * cl // ml if cl < ml else v

        parts = [roll(lo), roll(hi)]
        elem = [v * share // 100 for v in parts]
        entry["corpse"].update(
            {
                "monster": {
                    k: c[k] for k in ("id", "name", "difficulty", "level", "life")
                },
                "physical": [(v - e) >> 8 for v, e in zip(parts, elem)],
                "elements": {el: [e >> 8 for e in elem]},
                **(
                    {"level_scaled": f"x {cl} / {ml} (your level / the corpse's)"}
                    if cl < ml
                    else {}
                ),
            }
        )
        entry["note"] = (
            f"each explosion on {c['name']} level {ml} ({c['difficulty'].capitalize()}, "
            f"life {c['life'][0]}-{c['life'][1]}, the middle counts): {lo}-{hi}% of it, "
            f"{share}% {el} and the rest physical, plus the skill's own physical and {el} damage "
            "(PD2 adds it on top); the total has both; items do not raise it (no SrcDam); no "
            "critical/deadly strike (PD2 S14)"
        )

    def _teleport_debuff(self, calc) -> dict | None:
        """PD2's srvdofunc 155 debuff (brain teleport-pd2-level-rules-and-teleport-debuff, D570.4): a
        Teleport the character has (a srvdofunc 155 skill with an aurastate) lays it on the caster for
        auralencalc frames; X = Param2 - calc1. None when it has none, or X or the length is 0."""
        if hasattr(self, "_tele"):
            return self._tele
        self._tele = None
        for sid, lv in sorted(self.levels.items(), key=lambda kv: -kv[1]["level"]):
            r = self.t.skills.get(sid) or {}
            if (
                lv["level"] <= 0
                or _int(r.get("srvdofunc")) != TELEPORT_DOFUNC
                or not r.get("aurastate", "").strip()
            ):
                continue
            x = calc.eval_text("par2", sid, lv["level"]) - calc.formula(
                sid, "calc1", lv["level"]
            )
            frames = calc.formula(sid, "auralencalc", lv["level"])
            if x > 0 and frames > 0:
                self._tele = {
                    "sid": sid,
                    "level": lv["level"],
                    "x": x,
                    "frames": frames,
                }
            break
        return self._tele

    def _after_teleport(
        self, calc, sid: int, level: int, r: dict, sp: dict
    ) -> dict | None:
        """The spell's elemental damage while Teleport's debuff is on the caster: its mastery lowered
        by X + X x mastery / 100 (truncated), so x (100 + mastery) x (100 - X) / 100 in all."""
        et = r.get("EType", "").strip()
        mstat = SPELL_ELEMENTS.get(et, ("", ""))[1]
        tele = (
            self._teleport_debuff(calc) if mstat in TELEPORT_DEBUFF_MASTERIES else None
        )
        if not tele:
            return None
        m = self.tot(mstat)
        cut = tele["x"] + _r(tele["x"], m, 100)
        lo, hi = calc.elem_min(sid, level), calc.elem_max(sid, level)
        lo_m, hi_m = lo + _r(lo, m - cut, 100), hi + _r(hi, m - cut, 100)
        out = {
            "min": lo_m >> 8,
            "max": hi_m >> 8,
            "mastery": m - cut,
            "mastery_lowered_by": cut,
            "frames": tele["frames"],
            "seconds": round(tele["frames"] / 25, 2),
            "from": f"{self.t.skill_name(tele['sid'])} level {tele['level']}: for {tele['frames']} frames after "
            f"each cast your {sp['element']} mastery is lowered by {tele['x']} + {tele['x']}% of it "
            f"(Param2 - calc1 = {tele['x']}; PD2's srvdofunc 155)",
        }
        if sp.get("over_time"):
            frames = calc.elem_len(sid, level)
            out.update({"min": lo_m * frames >> 8, "max": hi_m * frames >> 8})
        return out

    def phys_spell(self, calc, sid: int, level: int, r: dict) -> dict:
        """A spell's own physical damage (Forge #282, D282.1): D2Common SKILLS_GetMin/MaxPhysDamage
        (MinDam/MaxDam + the level brackets, + DmgSymPerCalc % on hard points, << HitShift). The
        missile carries nothing else: D2Common MISSILE_CalculateDamageData adds the weapon, the
        strength/dexterity bonus, the mastery and the items' enhanced damage only when the skill has
        SrcDam, and these have none, so items do not scale it (pd2.tools agrees: Mind Blast)."""
        lo, hi = calc.phys(sid, level, "min"), calc.phys(sid, level, "max")
        syn = (
            calc.formula(sid, "DmgSymPerCalc", level)
            if r.get("DmgSymPerCalc", "").strip()
            else 0
        )
        crits = r.get("skill", "").strip() in CRIT_PHYS_SPELLS
        return {
            "physical": [lo >> 8, hi >> 8],
            **({"crits": True} if crits else {}),
            "sources": [
                {
                    "from": f"{self.t.skill_name(sid)} level {level} (MinDam/MaxDam + level brackets"
                    + (f", +{syn}% synergies" if syn else "")
                    + ")",
                    "kind": "skill",
                    "value": f"{lo >> 8}-{hi >> 8}",
                }
            ],
            "note": "its own physical damage, per missile; items do not raise it (no SrcDam); "
            + (
                "critical/deadly strike apply (PD2 S14)"
                if crits
                else "no critical/deadly strike (PD2 S14)"
            ),
        }

    def skills(self) -> tuple[list[dict], list[dict]]:
        from .skillinfo import Unevaluable

        t = self.t
        # the levels with bonuses for skill('X'.lvl), as the game reads them (D350.1): Dragon Claw's
        # Claw Mastery synergy counts the mastery's +skills. The one calc of the character (D380.1)
        calc = self.calc
        done, skipped = [], []
        order = sorted(self.levels.items(), key=lambda kv: (-kv[1]["level"], kv[0]))
        for sid, lv in order:
            r = t.skills.get(sid) or {}
            level = lv["level"]
            if level <= 0 or _int(r.get("passive")) or r.get("aura", "").strip() == "1":
                continue
            name = t.skill_name(sid)
            if self.only is not None and name not in self.only:
                continue
            if r.get("summon", "").strip() or r.get("pettype", "").strip():
                try:
                    got = self.summon_skill(calc, sid, level, r)
                except (Unevaluable, ZeroDivisionError, KeyError, _NotWorkedOut) as e:
                    got = {"skill": name, "level": level, "reason": str(e)}
                if got is not None:
                    (skipped if "reason" in got else done).append(got)
                continue
            state = r.get("aurastate", "").strip()
            if (
                r.get("anim", "").strip() == "SC"
                and state
                and _int(r.get("SrcDam"))
                and self._weapon_share_line(sid)
            ):
                # Blade Shield: a cast state that strikes with a share of the weapon while it lasts
                try:
                    done.append(self.pulse_skill(calc, sid, level, r))
                except (Unevaluable, ZeroDivisionError, KeyError, _NotWorkedOut) as e:
                    skipped.append(
                        {
                            "skill": name,
                            "level": level,
                            "reason": f"cannot be worked out: {e}",
                        }
                    )
                continue
            if (
                r.get("anim", "").strip() == "SC"
                and state
                and not state.startswith("progressive")
            ):
                # a cast state (Venom, Enchant, shapeshift, Hurricane) changes other hits or hits
                # while it lasts; it is not one hit ("progressive" states are charge counters)
                if self.panel_funcs(sid) & (
                    PANEL_ELEM_DAMAGE | PANEL_PHYS_DAMAGE
                ) and not _int(r.get("SrcDam")):
                    skipped.append(
                        {
                            "skill": name,
                            "level": level,
                            "reason": self._cast_state_reason(sid),
                        }
                    )
                continue
            if (
                _int(r.get("srvdofunc")) == SHIELD_HIT_DOFUNC
                and not r.get("progressive", "").strip() == "1"
            ):
                try:
                    done.append(self.shield_skill(calc, sid, level, r))
                except (Unevaluable, ZeroDivisionError, KeyError, _NotWorkedOut) as e:
                    skipped.append({"skill": name, "level": level, "reason": str(e)})
                continue
            src_dam = _int(r.get("SrcDam"))
            fns = self.panel_funcs(sid)
            if fns & PANEL_PHYS_DAMAGE and not self._phys_max(calc, sid, level):
                fns = (
                    fns - PANEL_PHYS_DAMAGE
                )  # the panel draws that line only for physical damage > 0
            has_elem = bool(fns & PANEL_ELEM_DAMAGE)
            if (
                not src_dam
                and not has_elem
                and not fns & PANEL_PHYS_DAMAGE
                and not _int(r.get("Kick"))
            ):
                continue  # its panel shows no damage of its own: not a damage skill
            try:
                if src_dam and self.is_throw(r):
                    why = self.why_not(sid, r, throw=True)
                    need = why or self.uses_weapon(r)
                    if not need:
                        try:
                            done.extend(
                                self.throw_skill(
                                    calc,
                                    sid,
                                    level,
                                    r,
                                    self.skill_pct(calc, sid, level) or 0,
                                )
                            )
                        except _NotThrowable as e:
                            need = str(e)
                    if need:
                        skipped.append({"skill": name, "level": level, "reason": need})
                elif _int(r.get("Kick")):
                    done.append(self.kick_skill(calc, sid, level, r))
                elif src_dam or not self.is_cast(r):
                    if r.get("progressive", "").strip() == "1":
                        skipped.append(
                            {
                                "skill": name,
                                "level": level,
                                "reason": "a charge-up: the build simulator works out each charge",
                            }
                        )
                        continue
                    why = self.why_not(sid, r)
                    if why:
                        skipped.append({"skill": name, "level": level, "reason": why})
                        continue
                    need = self.uses_weapon(r)
                    if need:
                        skipped.append({"skill": name, "level": level, "reason": need})
                        continue
                    try:
                        done.append(self.weapon_skill(calc, sid, level, r))
                    except _NotWorkedOut as e:
                        skipped.append(
                            {"skill": name, "level": level, "reason": str(e)}
                        )
                elif has_elem and r.get("EType", "").strip() in SPELL_ELEMENTS:
                    sp = self.spell(calc, sid, level, r)
                    entry = {
                        "skill": name,
                        "level": level,
                        "kind": "spell",
                        "physical": [0, 0],
                        "elements": {
                            sp["element"]: {
                                k: v
                                for k, v in sp.items()
                                if k not in ("element", "sources")
                            }
                        },
                        "sources": sp["sources"],
                    }
                    if fns & PANEL_PHYS_DAMAGE:
                        ps = self.phys_spell(calc, sid, level, r)
                        entry["physical"] = ps["physical"]
                        entry["sources"] = ps["sources"] + entry["sources"]
                        entry["note"] = ps["note"]
                    if _int(r.get("srvdofunc")) == CORPSE_EXPLOSION_DOFUNC:
                        self._corpse_explosion(calc, sid, level, r, entry)
                    entry["total"] = _instant(entry)
                    after = self._after_teleport(calc, sid, level, r, sp)
                    if after:
                        entry["after_teleport"] = after
                    done.append(entry)
                else:
                    ps = self.phys_spell(calc, sid, level, r)
                    entry = {
                        "skill": name,
                        "level": level,
                        "kind": "spell",
                        "elements": {},
                        **ps,
                    }
                    entry["total"] = _instant(entry)
                    done.append(entry)
            except (Unevaluable, ZeroDivisionError, KeyError) as e:
                skipped.append(
                    {
                        "skill": name,
                        "level": level,
                        "reason": f"cannot be worked out: {e}",
                    }
                )
            if len(done) >= MAX_SKILLS:
                break
        return done, skipped


def crit_base(e: dict) -> list[int]:
    """The part of a hit that critical damage multiplies: its physical damage and the physical
    damage converted after the critical roll (`converted_physical`, D282.1; Dragon Tail's explosion,
    worked out from a kick that rolled its own critical strike, D400.1)."""
    conv = [
        x["converted_physical"]
        for x in (e.get("elements") or {}).values()
        if x.get("converted_physical")
    ]
    return [
        e["physical"][0] + sum(c[0] for c in conv),
        e["physical"][1] + sum(c[1] for c in conv),
    ]


def _fill_crit(runs: list[list[int]], mult: float, end: int | None = None) -> float:
    """The critical multiplier of a damage record filled more than once (Blade Shield, D723.1): each
    fill multiplies the whole physical at that point (PD2's 10303170 -> 10304800), so with each run's
    final share p_k (first run first) the physical is (..((p_1 x c) + p_2) x c ..). Returned as one
    multiplier on their sum: at both ends' mean, or at the one end `end` (0 min, 1 max)."""
    ends = (0, 1) if end is None else (end,)
    done = whole = 0.0
    for i in ends:
        v = 0.0
        for run in runs:
            v = (v + run[i]) * mult
        done += v
        whole += sum(run[i] for run in runs)
    return round(done / whole, 4) if whole else mult


def _instant(e: dict) -> list[int]:
    """A hit's total: physical + every element that lands at once (not poison over time, not a
    charge's per-second payload). A summon with one of several elements at random (the mages,
    D344.1): the mean of them."""
    if e.get("random_element"):
        from .summons import hit_total

        return hit_total(e)
    els = [
        x
        for x in (e.get("elements") or {}).values()
        if not x.get("over_time") and not x.get("per_second")
    ]
    out = [
        e["physical"][0] + sum(x["min"] for x in els),
        e["physical"][1] + sum(x["max"] for x in els),
    ]
    c = e.get("corpse")
    if (
        c and "physical" in c
    ):  # Corpse Explosion's corpse part, when the corpse is given (D637.1)
        for i in (0, 1):
            out[i] += c["physical"][i] + sum(v[i] for v in c["elements"].values())
    return out


def _against(
    dm: Damage,
    tg: dict,
    lowered: dict | None = None,
    share: dict | None = None,
    own: dict | None = None,
) -> dict:
    """The target block: each damage type's resistance as the character's hits meet it: the
    monster's (after its modifiers), what curses/auras take off, the character's pierce.
    `share` ({type: %}, missing = 0): a summon's share of the character's pierce; `own` ({type:
    value}): a summoned monster's own pierce, in place of the character's (D318.1)."""
    out = {}
    table = tg.get("table_resistances") or {}
    for name, _col, pstat in RESISTANCES:
        base = tg["resistances"][name]
        pierce = dm.tot(pstat)
        if share is not None:
            pierce = pierce * share.get(name, 0) // 100
        if own is not None:
            pierce = own.get(name, 0)
        low = (lowered or {}).get(name) or []
        eff, immune = effective_resistance(
            base, pierce, [x["value"] for x in low], name
        )
        x = {
            "monster": base,
            "pierce": pierce,
            "effective": eff,
            "immune": immune,
            **(
                {"pierce_sources": dm.sh._sources(dm.ctx, pstat)}
                if pierce and own is None
                else {}
            ),
        }
        if name in table and table[name] != base:
            x["table"] = table[name]
            x["mods"] = [
                {"from": m["label"], "value": m["added"][name]}
                for m in tg.get("mods") or []
                if name in m["added"]
            ]
        if low:
            x["lowered"] = low
            if base >= IMMUNE and not immune:
                x["immunity_broken"] = True
        out[name] = x
    return out


def _apply(e: dict, res: dict, laid=None) -> None:
    """Cut one hit's parts by the target's resistances (after the 0%-resistance numbers). `laid`:
    {share of the character's pierce} -> the resistances a trap a Shadow lays meets (D415.1)."""

    def cut(v: int, kind: str, r: dict | None = None) -> int:
        x = (r or res)[kind]
        return after_resistance(v, x["effective"], x["immune"])

    e["at_0_resistance"] = list(e["total"])
    e["physical"] = [cut(v, "physical") for v in e["physical"]]
    for k, x in (e.get("elements") or {}).items():
        x["min"], x["max"] = cut(x["min"], k), cut(x["max"], k)
        for part in ("converted_physical", "burst"):
            if x.get(part):
                x[part] = [cut(v, k) for v in x[part]]
    c = e.get("corpse")
    if c and "physical" in c:  # the corpse part meets the same resistances (D637.1)
        c["at_0_resistance"] = {
            "physical": list(c["physical"]),
            "elements": {k: list(v) for k, v in c["elements"].items()},
        }
        c["physical"] = [cut(v, "physical") for v in c["physical"]]
        c["elements"] = {k: [cut(v, k) for v in vs] for k, vs in c["elements"].items()}
    e["total"] = _instant(e)
    for s in e.get("skill_hits") or []:
        # a Shadow's skills (shadows.py, D372.1): the same resistances and the Shadow's own pierce;
        # what a trap it lays does: the character's trap, with that trap's share of the character's
        # pierce (none for a sentry; D415.1)
        r = (
            laid(s.get("pierce_share") or {})
            if laid and s.get("kind") == "trap"
            else None
        )
        for h in s["hits"]:
            h["at_0_resistance"] = list(h["total"])
            h["physical"] = [cut(v, "physical", r) for v in h["physical"]]
            for k, x in h["elements"].items():
                el = k.split(" ")[0]  # "poison (charge)", "fire (burning ground)"
                x["min"], x["max"] = cut(x["min"], el, r), cut(x["max"], el, r)
                for part in ("converted_physical", "from_physical", "explosion"):
                    if x.get(part):
                        x[part] = [cut(v, el, r) for v in x[part]]
            h["total"] = _instant(h)
    p = e.get("pulse")
    if p:  # a summoned monster's own damage aura (D346.1): the same resistances, apart from the hit
        p["at_0_resistance"] = [p["min"], p["max"]]
        p["min"], p["max"] = cut(p["min"], p["element"]), cut(p["max"], p["element"])


def compute(
    t,
    ctx,
    worn,
    levels: dict,
    hard: dict,
    class_id: int,
    tgt: dict | None = None,
    curses: dict | None = None,
    corpse: dict | None = None,
    only: frozenset | None = None,
    keep: dict | None = None,
) -> dict:
    """The sheet's `damage_per_hit` block; `tgt` (from target()) is the monster hit, else 0%
    resistance; `curses` ({"conviction": level, "lower_resist": level}) lower its resistances;
    `corpse` (from corpse()) the corpse Corpse Explosion blows up, else its corpse part is shares.
    `only`: the skills (by name) worked out besides Attack and Throw (Damage.only, D890.1).
    `keep` (the planner's lean sheet, D896.1): with no target and no corpse, the Damage and a copy of its
    critical strike and skill entries as skills() made them, before this changes them, go in its "damage",
    the very inputs the damage simulator's Build would work out again (simulate.Build)."""
    from . import sheet as sh

    dm = Damage(t, ctx, sh, worn, levels, hard, class_id, tgt, corpse, only)
    crit = dm.crit()
    attack = dm.weapon_hit(0, 128, "Attack")
    attack.update({"skill": "Attack", "level": 0, "kind": "attack"})
    skills, skipped = dm.skills()
    if keep is not None and tgt is None and corpse is None:
        keep["damage"] = (dm, copy.deepcopy((crit, skills, skipped)))
    # the character's own hits first, its summoned monsters' after them (D318.1)
    skills.sort(key=lambda e: bool(e.get("summoned")))
    if dm.weapon is not None and dm.throwable(dm.weapon):
        # Throw (Skills.txt row 2, itypea1 thro): every character's, with a throwing weapon in hand
        throw_row = next(
            (r for r in t.skills.values() if r.get("skill", "").strip() == "Throw"),
            None,
        )
        if throw_row is not None and dm.is_throw(throw_row):
            try:
                hit = dm.throw_hit(0, _int(throw_row.get("SrcDam")), "Throw")
                skills.insert(0, {"skill": "Throw", "level": 0, "kind": "throw", **hit})
            except _NotThrowable:
                pass
    block_target = None
    lowered: dict = {}
    if tgt:
        lowered, left = curse_reductions(t, curses, hard)
        dm.notes.extend(f"Not counted: {x}" for x in left)
        res = _against(dm, tgt, lowered)
        for e in [attack] + skills:
            if "pierce_own" in e:
                low = lowered
                if e.get(
                    "lowers"
                ):  # what the summon's own hit lowers on its target (D344.1)
                    low = {
                        k: lowered.get(k, []) + e["lowers"].get(k, [])
                        for k in set(lowered) | set(e["lowers"])
                    }
                _apply(
                    e,
                    _against(dm, tgt, low, own=e["pierce_own"]),
                    laid=lambda share: _against(dm, tgt, lowered, share),
                )
            else:
                _apply(
                    e,
                    res
                    if "pierce_share" not in e
                    else _against(dm, tgt, lowered, e["pierce_share"]),
                )
        block_target = {
            k: tgt[k] for k in ("id", "name", "difficulty", "undead", "demon")
        }
        if tgt.get("mods"):
            block_target["mods"] = [m["label"] for m in tgt["mods"]]
        lows = sorted({x["from"] for v in lowered.values() for x in v})
        if lows:
            block_target["lowered_by"] = lows
        block_target["resistances"] = res
    melee_mast = dm._type_param_matches("passive_mastery_melee_crit")
    for e in [attack] + skills:
        if e.get("summoned"):
            # a summoned monster's hit: only its own critical hits count, never the character's (D318.1)
            from .summons import with_crits

            with_crits(e)
            continue
        own = e.pop("_crit_mastery", None)
        c = crit
        if own is not None and own != melee_mast:
            c = dm.crit(own)
            e["critical_strike_chance"] = c["critical_strike"]["chance"]
        _with_crits(e, c)
    mods = [m["label"] for m in tgt.get("mods") or []] if tgt else []
    against = (
        [
            f"Per hit against {tgt['name']} ({tgt['difficulty'].capitalize()}"
            + (", " + ", ".join(mods) if mods else "")
            + "): its MonStats.txt resistances"
            + (
                " raised by its modifiers (game code, D2MOO MonsterUnique.cpp)"
                if mods
                else ""
            )
            + (
                ", lowered by "
                + ", ".join(sorted({x["from"] for v in lowered.values() for x in v}))
                + " (Skills.txt; half against an immunity, which they can break)"
                if lowered
                else ""
            )
            + ", then your -% to enemy resistance, which never breaks an immunity; below 0 the part "
            "you take negative counts half, at least -100 (PD2 wiki, Reducing Resistances). Other "
            "curses and resistance-lowering skills (Amplify Damage, Sanctuary, Static Field...) and "
            "a monster's curse resistance are not counted; no defense roll; attack speed, splash "
            "and on-hit effects are not in these numbers."
        ]
        if tgt
        else [
            "Per hit against a monster with 0% resistance and no defense roll; hits, attack speed, "
            "splash and on-hit effects are not in these numbers."
        ]
    )
    return {
        "weapon": dm.weapon.name if dm.weapon else None,
        "attack": attack,
        "skills": skills,
        "not_computed": skipped,
        "crit": crit,
        **({"target": block_target} if block_target else {}),
        "notes": dm.notes
        + against
        + [
            "Physical damage of weapon hits: D2MOO SUNITDMG_ApplyDamageBonuses with the installed "
            "Weapons.txt strength/dexterity bonuses; spells: the skill's damage with synergies and "
            "+% skill damage (mastery).",
        ],
    }


def _with_crits(e: dict, c: dict) -> None:
    """Add a hit's average with critical and deadly strikes (`c`, Damage.crit) when they change it."""
    avg = e.get(
        "crit_avg", c["average_multiplier"]
    )  # a record filled twice rolls twice (D723.1)
    cb = crit_base(e)
    if (
        (e["kind"] != "spell" or e.get("crits"))
        and not e.get("no_crits")
        and cb[1]
        and avg != 1
    ):
        cm = c["critical_strike"]["multiplier"]
        top = cb[1] * cm // 100 if "crit_max" not in e else int(cb[1] * e["crit_max"])
        e["with_crits"] = {
            "average": [
                round(cb[0] * avg + e["total"][0] - cb[0]),
                round(cb[1] * avg + e["total"][1] - cb[1]),
            ],
            "critical_max": top + e["total"][1] - cb[1],
        }


def _panel_weapon_share(t, sid: int | None) -> tuple[int, int] | None:
    """The "a/b Weapon Damage" a skill's panel shows (SkillDesc descfunc 73 WeapDamsk, calca/calcb as
    plain numbers), or None."""
    if sid is None:
        return None
    d = t.skill_desc(sid)
    for p, n in (("desc", 6), ("dsc2", 5)):
        for i in range(1, n + 1):
            if (
                _int(d.get(f"{p}line{i}")) == 73
                and d.get(f"{p}texta{i}", "").strip() == "WeapDamsk"
            ):
                a, b = _int(d.get(f"{p}calca{i}")), _int(d.get(f"{p}calcb{i}"))
                return (a, b) if a > 0 and b > 0 else None
    return None


def hit_mid(e: dict) -> float | None:
    """The one number a hit is ranked on (D326.2): the middle of its average with critical and deadly
    strikes when they change it, else of its range."""
    wd = (e.get("with_crits") or {}).get("average") or e.get("total")
    return (
        round((wd[0] + wd[1]) / 2, 1) if isinstance(wd, list) and len(wd) == 2 else None
    )


def merc_compute(
    t,
    ctx,
    worn,
    levels: dict | None = None,
    hard: dict | None = None,
    chances: dict | None = None,
    hire_class: int | None = None,
) -> dict:
    """The merc sheet's `damage_per_hit` block (Forge #326, D326.1; its skills Forge #333, D333.1): the
    mercenary's normal attack worked out as the character's Attack is (Damage.weapon_hit on the merc's own
    stat totals: its weapon's base and local enhanced damage, + damage and elemental damage from every item
    it wears, enhanced damage from its other items, its auras' damage %, Weapons.txt strength/dexterity
    bonus, then critical and deadly strike), against 0% resistance; and its skills' hits by the
    character's skill code (Damage.skills) at the merc's levels (`levels`, sheet.merc_skill_levels; `hard`
    its Hireling.txt levels, which synergies read). `chances` (merc.attack_chances) gives each hit how often
    the merc picks it and the block its `per_attack`: those hits' ranking numbers (hit_mid) weighted by
    their chances, what min-max ranks the merc's damage on (D333.2)."""
    from . import sheet as sh

    dm = Damage(t, ctx, sh, worn, levels or {}, hard or {}, -1)
    dm.merc = True
    dm.merc_class = hire_class
    crit = dm.crit()
    attack = dm.weapon_hit(
        0,
        128,
        "Attack",
        merc_own=dm.rogue_attack_own() if hire_class == ROGUEHIRE else (0, 0),
    )
    attack.update({"skill": "Attack", "level": 0, "kind": "attack"})
    skills, skipped = dm.skills() if levels else ([], [])
    melee_mast = dm._type_param_matches("passive_mastery_melee_crit")
    for e in [attack] + skills:
        own = e.pop("_crit_mastery", None)
        c = crit
        if own is not None and own != melee_mast:
            c = dm.crit(own)
            e["critical_strike_chance"] = c["critical_strike"]["chance"]
        _with_crits(e, c)
    sid_of = {t.skill_name(sid): sid for sid in (levels or {})}
    for e in skills:
        share = _panel_weapon_share(t, sid_of.get(e["skill"]))
        src = e.get("weapon_damage_share")
        if share and src and share[0] * 128 != src * share[1]:
            e["note"] = "; ".join(
                x
                for x in (
                    e.get("note"),
                    (
                        f"its tooltip says {share[0]}/{share[1]} Weapon Damage (SkillDesc), Skills.txt SrcDam {src}/128; "
                        "the game's damage code reads SrcDam (D2MOO MISSILE_CalculateDamageData), so that is what counts "
                        "here (D333.3)"
                    ),
                )
                if x
            )
    notes = list(dm.notes)
    per_attack = None
    if chances and chances.get("total"):
        tot = chances["total"]
        weighted = []
        attack["chance"] = round(100 * chances["attack"] / tot)
        if chances["attack"]:
            weighted.append((attack, chances["attack"]))
        for e in skills:
            c = chances["skills"].get(sid_of.get(e["skill"]), 0)
            e["chance"] = round(100 * c / tot)
            if c and hit_mid(e) is not None:
                weighted.append((e, c))
        counted = {sid_of.get(e["skill"]) for e, _c in weighted}
        left = [
            f"{t.skill_name(sid)} {round(100 * c / tot)}%"
            for sid, c in chances["skills"].items()
            if sid not in counted
        ]
        w = sum(c for _e, c in weighted)
        if w:
            per_attack = {
                "value": round(sum(hit_mid(e) * c for e, c in weighted) / w, 1),
                "hits": [
                    {
                        "skill": e["skill"],
                        "chance": round(100 * c / tot),
                        "mid": hit_mid(e),
                    }
                    for e, c in weighted
                ],
                **({"left_out": left} if left else {}),
            }
            notes.append(
                "Its average hit, "
                + f"{per_attack['value']:g}"
                + ": the middle of each hit (its "
                "average with critical and deadly strike) weighted by how often it picks that attack ("
                + ", ".join(f"{h['skill']} {h['chance']}%" for h in per_attack["hits"])
                + "; Hireling.txt chances, D2MOO AITHINK_SelectHirelingAction)"
                + (
                    ". Not in it: "
                    + ", ".join(left)
                    + " (no damage per hit worked out)"
                    if left
                    else ""
                )
                + ". Min-max ranks the mercenary's damage on this number."
            )
        if not chances["attack"]:
            notes.append(
                "It never uses its normal attack (Hireling.txt DefaultChance 0; PD2 wiki: Act 3 and "
                "Act 4 mercenaries do not attack with their weapon)."
            )
    sids = (
        set(levels or {}) | set(hard or {}) | set((chances or {}).get("skills") or {})
    )
    return _merc_labels(
        t,
        sids,
        {
            "weapon": dm.weapon.name if dm.weapon else None,
            "attack": attack,
            "skills": skills,
            "not_computed": skipped,
            "crit": crit,
            **({"per_attack": per_attack} if per_attack else {}),
            "notes": notes
            + [
                "Per hit against a monster with 0% resistance and no defense roll: its normal attack by the same "
                "arithmetic as the character's Attack (D2MOO SUNITDMG_ApplyDamageBonuses with Weapons.txt "
                "strength/dexterity bonuses) on its own stats, its skills as the character's skills at its skill "
                "levels (Hireling.txt levels + its items' +skills; synergies from its Hireling.txt levels, PD2 "
                "wiki Mercenary Skills). Attack speed, the number of hits per attack (Jab, Strafe), splash and "
                "on-hit effects are not in these numbers.",
            ],
        },
    )


def _merc_labels(t, sids, block: dict) -> dict:
    """The finished merc block with every mercenary copy's Skills.txt name ("A3 Merc Fire Ball", "Merc Fire
    Arrow", "A3 Mastery Fire", "MonWhirlwind") swapped for the name the rest of the merc sheet shows
    (merc.skill_label, D395.1-3), in each row's `skill`, the "from" lines, `not_computed`, `per_attack` and
    the notes (Forge #425, D425.1). Display only and done last: everything above looks skills up by their
    Skills.txt name. `weapon` is an item's name and is left as it is."""
    from . import merc as mercmod

    swap = {}
    for sid in sids:
        if sid in t.skills:
            name, label = t.skill_name(sid), mercmod.skill_label(t, sid)
            if name and label != name:
                swap[name] = label
    if not swap:
        return block
    # a whole name only, the longest first ("A3 Merc Fire Ball" before any shorter name inside it)
    pat = re.compile(
        r"(?<![\w])(?:"
        + "|".join(re.escape(n) for n in sorted(swap, key=len, reverse=True))
        + r")(?![\w])"
    )

    def walk(x):
        if isinstance(x, str):
            return pat.sub(lambda m: swap[m.group(0)], x)
        if isinstance(x, list):
            return [walk(v) for v in x]
        if isinstance(x, dict):
            return {k: v if k == "weapon" else walk(v) for k, v in x.items()}
        return x

    return walk(block)


def flat(block: dict) -> dict[str, float]:
    """Labelled numbers of a damage_per_hit block, for the what-if diff."""
    out: dict[str, float] = {}
    if not block:
        return out
    for e in [block.get("attack")] + list(block.get("skills") or []):
        if not e:
            continue
        n = e["skill"]
        out[f"{n} damage (min)"] = e["total"][0]
        out[f"{n} damage (max)"] = e["total"][1]
        if e.get("with_crits"):
            out[f"{n} average with crits (max)"] = e["with_crits"]["average"][1]
        for k, x in (e.get("elements") or {}).items():
            if x.get("over_time"):
                out[f"{n} {k} damage (total, max)"] = x["max"]
    c = block.get("crit") or {}
    if c:
        out["critical strike chance"] = c["critical_strike"]["chance"]
        out["deadly strike chance"] = c["deadly_strike"]["chance"]
        out["average crit multiplier"] = c["average_multiplier"]
    return out
