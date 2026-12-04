"""Summoned monsters' own hits and how often they attack (Forge card #318, D318.1).

Pure and read-only, like damage.py, which calls it for a skill whose `summon` is a MonStats.txt monster
that fights for itself. Every rule is the game's code (D2MOO, ThePhrozenKeep/D2MOO master, read
2026-11-21) run on the installed tables:

* The pet's level (D2Game SkillNec.cpp D2GAME_SKILLS_SetSummonBaseStats, SkillDruid.cpp
  SKILLS_SrvDo114_Raven / SrvDo115_Vines / SrvDo119_DruidSummon): by the summoning skill's srvdofunc,
  either skill level + 3/4 of the character level (at most the character level: Raise Skeleton,
  the golems, Valkyrie) or the skill's Skills.txt calc2 (the druid's: `ulvl`, Raven `ulvl + par1 + lvl`).
  It sets the MonLvl.txt attack rating row; the damage of these monsters does not scale with it
  (MonStats noRatio, below).
* The monster's base damage (D2Game MonsterMode.cpp MONSTERMODE_UpdateModeAttackStats and D2Common
  DATATBLS_CalculateMonsterStatsByLevel): MonStats.txt A1MinD/A1MaxD of the difficulty, as they are
  when noRatio is set (every player summon here), else x MonLvl.txt DM / 100 at the pet's level; plus
  the summoning skill's own physical damage when MonStats `SkillDamage` names it (D2Game Skills.cpp
  SKILLS_FillMinionSkillDamage: SKILLS_GetMin/MaxPhysDamage on the character, at its level of that
  skill: MinDam + level brackets + DmgSymPerCalc synergies).
* What the summoning skill gives the pet (D2GAME_SetSummonPassiveStats): every passivestat1-5 and
  aurastat1-6 of its Skills.txt row, its formula evaluated on the character (skill level with
  bonuses, skill('X'.lvl) with bonuses, blvl hard points, stat('x'.accr) the character's totals,
  ulvl the character level).
* The hit (D2Game SUnitDmg.cpp SUNITDMG_ApplyDamageBonuses with no weapon, then
  SUNITDMG_FillDamageValues): physical = (max(min, 1) .. max(max, 2) + item_normaldamage) x (100 +
  damagepercent + strength, at least -90, + item_min/maxdamage_percent) %; each element the pet has
  (firemindam ... from its stats) + its own mastery stat %. Critical hits: MonStats `Crit` % of its
  hits do every part x2 (D2GAME_MONSTER_ApplyCriticalDamage, run at the end of every monster hit);
  the character's critical/deadly strike never count.
* Attack rating (SetSummonBaseStats + UpdateModeAttackStats): MonLvl.txt TH of the pet's level and
  difficulty (the L-TH column the online game reads; it equals TH in this build) + MonStats A1TH +
  the SkillDamage skill's to-hit (SKILLS_GetToHitFactor) + the pet's tohit stats, x (100 +
  item_tohit_percent) %.
* How often it attacks: its attack animation (AnimData.d2 record MonStats `Code` + A1 + MonStats2
  `BaseW`, frames as gamedata.breakpoints counts them) and its AI (MonStats `AI`, D2Game AiThink.cpp):
  after an attack the next AI turn comes MonStats aidel frames later (MONSTERMODE_StartNeutral) unless
  the AI asked for a longer wait. NecroPet (skeletons, golems, AITHINK_MeleePet): attacks on 80% of its
  turns, else waits 10 frames. DruidWolf / DruidBear: attacks, then waits aip1 frames (its "stall").
  Raven: attacks only when more than 10 x aip3 frames have passed since its last one (at most one every
  10 x aip3 + 1 frames, D774.1), and dies after Param5 + (level - 1) x Param6 of them.
  This is the pace while a target stands in reach: walking, the AI's own target picks and chances
  (Raven attacks on aip4% of its turns; the Grizzly's Bear Smite on some of them counts as a plain
  attack) are not counted.

A summon that attacks with a missile skill of its own (Forge card #344, D344.1; MonStats `Skill1`,
which its AI uses in place of the plain attack): Skeletal Mage (NecromageMissile), Skeleton Archer
(Skeleton Archer Bow) and Plague Poppy (Vine Attack).

* The skill's level on the pet (D2GAME_SetSummonPassiveStats): the summoning skill's sumsk1-5calc of
  the matching sumskill, evaluated on the character; not above 0, the pet keeps the level the monster
  set-up gave it, MonStats Sk1lvl + DifficultyLevels MonsterSkillBonus of the difficulty, and has no such
  skill at Sk1lvl 0 (D2Game 6FCD01B0, 6FCCF840; D775.1).
* Its missile (the skill's srvdofunc / srvstfunc): SKILLS_SrvDo149_NecromageMissile fires
  srvmissilea + the mage's element, one of four rolled when it is raised (D2GAME_SetUnitComponent:
  random & 3), so each mage has one of necromage1-4 for good; SKILLS_SrvSt04_Arrow_Bolt fires
  srvmissile; SKILLS_SrvDo130_VineAttack fires calc1 srvmissilea, each dropping its SubMissile1 trail.
* The missile's damage (D2Common Missile.cpp MISSILE_CalculateDamageData, owner the pet, level the
  skill's): with no Missiles.txt `Skill`, its own MinDamage/EMin columns + level brackets << HitShift,
  and the pet's mastery stat of the element when ApplyMastery is set; with a `Skill` (the archer's
  arrow: Raise Skeleton Archer, the creeper's trail: Plague Poppy), that skill's MinDam/EMin + level
  brackets at the missile's level (SKILLS_GetMin/MaxPhysDamage, GetMin/MaxElemDamage with the pet's
  mastery) and its ELen; the skill's synergy formula is evaluated on the pet, which has none of the
  character's skills (PD2 gives the synergies as passivestats instead). With SrcDam, + SrcDam/128 of
  the pet's own A1 damage, and the hit x (100 + the pet's damagepercent + item_maxdamage_percent) %
  (MissMode.cpp MISSMODE_GetDamageValue). item_normaldamage is not read for a missile.
* Poison: the rate per frame x its length; a poison shorter than the time between two attacks is
  counted as one hit, a longer one as damage over time.
* Critical hits: MonStats `Crit` doubles every part of a missile's hit too (MissMode.cpp calls
  D2GAME_MONSTER_ApplyCriticalDamage with the missile's owner). A missile without Missiles.txt `ToHit`
  always lands; with it (the arrow) the pet's attack rating rolls against the target's defense.
* Pace: NecroPet with a skill (AITHINK_Fn067_NecroPet) uses it on 80% of its turns, as the melee pets
  attack (its other turns: 10-frame waits, and 1 in 20 a walk straight toward the target, at most 3 steps past a wall, whose length
  depends on where the two stand, counted as a 10-frame wait, D756.3, D1033.1); Vines (AITHINK_Fn110_Vines) uses its skill when aip1 frames have passed since the last one,
  else idles aip3 frames.

Auras on the pet and the Fire Golem's Holy Fire (Forge card #346, D346.1; D2MOO read 2026-11-21):

* An aura that reaches allies (Skills.txt aurafilter with FINDALLY: D2Game SkillPal.cpp
  SKILLS_SrvDo065_BasicAura -> SKILLS_AuraCallback_BasicAura) writes its aurastat1-6 into a stat list
  on every ally in range, monsters included, so a pet reads them like its own stats: damagepercent
  and item_tohit_percent (Heart of Wolverine, Might, Concentration, Fanaticism, Blessed Aim),
  item_deadlystrike (Spirit of Barbs, Blessed Aim) and attackrate (Fanaticism). Counted: the druid's
  own spirits (the totem's sumskill1 aura at sumsk1calc, its formulas on the character), the living
  mercenary's and the party's auras as the sheet has them, and the character's own running or item
  aura with its party values. The same aura twice: the higher level.
* Attack rate (D2Common Units.cpp UNITS_UpdateAttackAnimRateAndVelocity; monster modes A1/A2 use it):
  the animation's speed x the pet's attackrate %, which starts at 100 (D2Game Monster.cpp) and is kept
  within 15-175.
* Deadly strike (SUNITDMG_FillDamageValues rolls item_deadlystrike for any attacker; PD2 wiki, Spirit of
  Barbs S14: "Now properly grants deadly strike to summons"): on the physical part, with PD2's cap and
  multiplier as damage.py has them for a character (75% + item_maxdeadlystrike, x1.5), apart from the
  pet's own MonStats Crit roll. Confirmed in ProjectDiablo.dll (Forge #376, D376.1): PD2's one
  critical/deadly strike function (10304800, hooked at D2Game 6FCFD52C) runs for any attacker and
  reads the attacker's own stats; the monster critical hit (D2Game 6FC970E0) is stock and rolls after
  it. A pet's missile rolls the same function when it hits if its skill has Skills.txt SrcDam
  (103045B0: the Skeleton Archer's bow).
* A damage aura of the pet's own (a sumskill that is an aura with srvdofunc 66 or 81: the Fire Golem's
  "Holy Fire Fire Golem", SkillPal.cpp SKILLS_SrvDo066): every max(5, perdelay) frames
  (SKILL_ComputePeriodicRate) each enemy within aurarangecalc takes EMin-EMax of the aura at its level
  (SKILLS_GetMin/MaxElemDamage with the mastery flag: level brackets, the synergies, then the pet's own
  mastery %). It always lands, never crits (D2GAME_MONSTER_ApplyCriticalDamage runs on attacks only)
  and meets the target's resistance with the pet's own pierce. Kept apart from the hit, as `pulse`.

Summons that wear items (Forge card #345, D345.1: Valkyrie, Shadow Warrior, Shadow Master; MonStats
`inventory`, MonEquip.txt): equipped_hit below. The game (D2Game SkillAss.cpp
SKILLS_EquipMonsterFromTable, called by SkillNec.cpp D2GAME_SetSummonPassiveStats for the Valkyrie
and by SKILLS_SrvDo049_ShadowWarrior_Master) walks the monster's MonEquip.txt rows from the first
whose `level` is not above the skill level, and for each row puts one of its item1-3 (picked at
random) into that row's body location when it is still empty, at quality `mod` (4 magic, 6 rare)
and an item level. Only the base item is worked out here: the random magic and rare affixes are
never counted, and the hit says so.

* Its weapon hit (SUNITDMG_ApplyDamageBonuses with a weapon): the base's damage (its two-hand
  damage for a two-handed one, D2Common INVENTORY_GetWieldType; a one-handed one adds to the
  monster's own MonStats attack damage, the same stat) x (100 + damagepercent + Weapons.txt
  StrBonus x strength / 100 + DexBonus x dexterity / 100) %, strength and dexterity being the
  summoning skill's aurastats.
* The skills the summoning skill gives it (Skills.txt sumskill1-5 at sumsk1-5calc, on the
  character): a passive one's passivestats count as the pet's own (the Valkyrie's Critical Strike:
  its own critical strike chance, physical part x2), and the first MonStats `Skill` among them is
  its attack (Valk Power Strike: the weapon hit + the skill's lightning, whose synergy reads the
  pet's own level of Lightning Bolt; its to-hit, flat before item_tohit_percent as in every monster roll, D904.1).
* Its animation is a player class's (States.txt gfxtype 2 of the state it wears: the Amazon's for
  the Valkyrie, the Assassin's for the Shadows; D2Common D2COMMON_11013_ConvertMode), so its
  attack frames are that class's with that weapon (gamedata.breakpoints), + MonStats aidel.
* The Shadows (SrvDo049): their level is the character's, and MonLvl.txt adds no attack rating.
  The number is their weapon hit with the claws MonEquip gives; which of the three bases each
  hand gets is random, so the range covers all of them. Their skills are not in that number: the
  Warrior copies the two skills on the character's buttons, the Master picks among every Assassin
  skill, and each such skill is worked out apart with the Shadow as the attacker (Forge card #372,
  D372.1 to D372.4: pd2save/shadows.py; the entry's `skill_hits`). What a Shadow lays (rows of kind
  "trap": the character's own trap at the Shadow's level) and its own Venom and Burst of Speed, in its
  hits and its pace (`own_buffs`, `attack_rate.without`): Forge #415, D415.1 to D415.4, the same module.

PD2's own AI for the three (Forge card #374, D374.1 to D374.4: ProjectDiablo.dll sha256
e7eec256...e903b with the stock 1.13c D2Game.dll and D2Common.dll, read 2026-11-21; the addresses
are in docs/decisions/374-valkyrie-shadow-ai.md):

* The skills the pet holds. PD2's init for the MonStats `AI` ShadowMaster (the Valkyrie and the
  Shadow Master; 10360B60 in D2Game's AI table slot 106) gives the pet every skill of the
  character's class at clamp(the character's hard points / 2 + the summoning skill's level / 2,
  1, 24), then the summoning skill's sumskill1-5 at their own formulas. PD2's init for
  ShadowWarrior (10360A80, slot 105) gives it every class skill the character has, at
  max(1, the character's level of it with bonuses / 2 + the summoning skill's level / 3).
* A passive it holds works on it as on a character (D2Common SKILLS_RefreshSkill 6FDA2480 makes
  the passive's stat list for any unit): the Valkyrie's own Javelin and Spear Mastery and the
  Shadows' own Claw Mastery add their damage % to the weapon hit (D2Game 6FCFC6A0 ->
  PD2 103065E0, any attacker) and their critical strike chance and multiplier to PD2's critical
  strike (10304720 / 10304800: passive_critical_strike + mastery, at most 75%, x (200 +
  item_crit_multiplier)%); the Valkyrie's own Penetrate adds its attack rating %. A mastery's
  attack rating % is read for players only (D2Game 6FCFDE90). Valk Power Strike's synergy reads
  her own Lightning Strike too.
* What they attack with. ShadowMaster (stock think 6FCCB580 with PD2's patches): PD2 takes out
  the plain Attack roll (6FCCB99D) and the plain Attack fallback (6FCCC337), and its init gives no
  Attack skill to a pet that already has skills, so the Valkyrie and the Shadow Master never make
  a plain Attack. Each turn the best-scored skill is used on 3 turns in 4 (6FCCC2EA), else the
  next one down; with nothing left the pet waits 15 frames. The Valkyrie has one such skill
  (Valk Power Strike), so 1 turn in 4 is a 15 frame wait. ShadowWarrior (PD2's own think
  103602B0): one of the two skills on the character's buttons, picked at random; it is used when
  it may be (a melee skill only in reach, 18 frames + a third of its delay after the last action)
  and a 75% roll passes (10360230), else the other one the same way, else a plain Attack.

Left out, like a totem: a pet that deals no damage (`deals_no_damage`, Forge #371, D371.1): its AI's
only act is a Skills.txt TargetCorpse skill and nothing on it carries damage (Carrion Vine's
CorpseCycler and Solar Creeper's VineCycler eat corpses for life and mana). Listed as not worked
out, with the reason: any other summon with a skill of its own this module does not read. Iron
Golem's own item is said so in its note.
"""

from __future__ import annotations

DIFFICULTIES = ("normal", "nightmare", "hell")
SUFFIX = {"normal": "", "nightmare": "(N)", "hell": "(H)"}
FPS = 25
# Skills.txt srvdofunc -> how D2MOO sets the pet's level (see the module docstring)
PET_LEVEL_BASE = {16, 31, 56, 57}        # Valkyrie, Raise Skeleton, golems, Iron Golem
PET_LEVEL_CALC2 = {114, 115, 119}        # Raven, vines, the druid's summons
# The stats a pet's hit reads (D2MOO SUNITDMG_ApplyDamageBonuses / FillDamageValues)
ELEMENT_STATS = (("fire", "firemindam", "firemaxdam", "passive_fire_mastery"),
                 ("lightning", "lightmindam", "lightmaxdam", "passive_ltng_mastery"),
                 ("cold", "coldmindam", "coldmaxdam", "passive_cold_mastery"),
                 ("magic", "magicmindam", "magicmaxdam", "passive_mag_mastery"))
PIERCE_STATS = {"physical": "passive_phys_pierce", "fire": "passive_fire_pierce", "cold": "passive_cold_pierce",
                "lightning": "passive_ltng_pierce", "poison": "passive_pois_pierce", "magic": "passive_mag_pierce"}
# What an aura or the summoning skill puts on a pet that its hit reads, and what its pace and deadly
# strike read; an aura giving none of these changes nothing here (D346.1)
HIT_STATS = frozenset(("damagepercent", "strength", "item_normaldamage", "item_mindamage_percent",
                       "item_maxdamage_percent", "mindamage", "maxdamage", "tohit", "item_tohit_percent")
                      + tuple(x for e in ELEMENT_STATS for x in e[1:]) + tuple(PIERCE_STATS.values()))
AURA_READS = HIT_STATS | {"item_deadlystrike", "item_maxdeadlystrike", "attackrate"}
AURAFILTER_FINDALLY = 0x10000            # D2Common D2Skills.h
DAMAGE_AURAS = {66, 81}                  # srvdofunc: SKILLS_SrvDo066 (Holy Fire...), SrvDo081 (Holy Freeze)
ATTACK_RATE = (15, 175)                  # UNITS_UpdateAttackAnimRateAndVelocity's limits, base 100
YARDS = 2 / 3                            # an aura range unit in yards
# AITHINK_MeleePet: an attack on 80% of its turns in combat, else 10 frames idle
MELEE_PET_ATTACK_PCT, MELEE_PET_IDLE = 80, 10
NO_AIDEL = 15   # MONSTERMODE_StartNeutral: aidel 0 counts as 15
# The MonStats `AI`s whose plain A1 attack is the hit (AiThink.cpp, read for each)
AIS = ("NecroPet", "DruidWolf", "DruidBear", "Raven")
# Missiles.txt EType -> the damage type, its mastery stat and whether it is dealt over its length
MISSILE_ELEMENTS = {"fire": ("fire", "passive_fire_mastery"), "ltng": ("lightning", "passive_ltng_mastery"),
                    "cold": ("cold", "passive_cold_mastery"), "frz": ("cold", "passive_cold_mastery"),
                    "pois": ("poison", "passive_pois_mastery"), "mag": ("magic", "passive_mag_mastery")}
MISSILE_MASTERIES = frozenset(v[1] for v in MISSILE_ELEMENTS.values())
NECROMAGE_ELEMENTS = 4   # D2GAME_SetUnitComponent: ITEMS_RollRandomNumber & 3 picks the mage's missile
# Skills.txt aurastat on the skill's auratargetstate: a resistance the pet's hit lowers on its target
RAISE_DOFUNC, RAISED_SKELETON = 31, 363   # SKILLS_SrvDo031; the one class it sets up as a skeleton, not a mage
MISSILE_HIT_TARGET_STATE = 50   # Missiles.txt pSrvHitFunc: PD2's 103A8170 puts the skill's target state on
TARGET_RES_STATS = {"damageresist": "physical", "magicresist": "magic", "fireresist": "fire",
                    "lightresist": "lightning", "coldresist": "cold", "poisonresist": "poison"}
# ---- summons that wear MonEquip.txt items (Forge card #345, D345.1)
PET_LEVEL_OWNER = {49}                   # the Shadows: the character's level (SrvDo049)
# The summoning functions that dress the pet from MonEquip.txt: SrvDo016 (Valkyrie) and SrvDo049 (the
# Shadows). Without the table these are listed; another pet with an inventory (the Iron Golem, whose
# item is the one it was made from) has no MonEquip rows and is worked out as before
EQUIP_FNS = {16, 49}
# SrvDo049 never calls D2GAME_SKILLS_SetSummonBaseStats, so MonLvl.txt adds no attack rating
NO_MONLVL_TOHIT = {49}
# The state SKILLS_SrvDo016_Valkyrie puts on the pet (STATE_VALKYRIE); the others wear the
# summoning skill's `aurastate`
STATE_BY_FN = {16: "valkyrie"}
# MonEquip.txt `mod` = the item's quality (D2MOO D2C_ItemQualities: 4 magic, 6 rare)
QUALITY = {1: "low quality", 2: "normal", 3: "superior", 4: "magic", 5: "set", 6: "rare", 7: "unique"}
RANDOM_AFFIXES = {4, 6}
WEAPON_LOCS = ("rarm", "larm")
AFFIXES_NOT_COUNTED = "the random magic and rare affixes of its items are not counted"
# A pet with items and no attack skill of its own whose AI is not one of the Shadows': what its
# number leaves out. The Shadows' line is shadows.note (D372.1: their skills are listed apart)
OTHER_SKILLS = "its plain Attack: a skill of its own is not in this number"
# ---- PD2's own AI for the three (Forge card #374, D374.1 to D374.4)
# AITHINK_Fn106 (stock, 6FCCC2EA): a scored skill is used unless random & 3 is 0, else the next one down;
# PD2 6FCCC337: with none left the pet waits (AITACTICS_IdleInNeutralMode, 15 frames)
AI_SKILL_USE = (3, 4)
AI_SKILL_IDLE = 15
# The skills a pet holds, by MonStats `AI`: PD2's init 10360B60 (class skills, stock 6FCC3D00's level)
# and 10360A80 (the character's own skills, stock 6FCC3AE0's level)
HELD_CLASS_SKILLS, HELD_OWNER_SKILLS = "ShadowMaster", "ShadowWarrior"
HELD_LEVELS = (1, 24)
# The typed passive stats of a held mastery that a pet's weapon hit reads (PD2 103065E0, 10304800)
MASTERY_DMG, MASTERY_CRIT, MASTERY_TOHIT, CRIT_MULT = ("passive_mastery_melee_dmg", "passive_mastery_melee_crit",
                                                        "passive_mastery_melee_th", "item_crit_multiplier")


class NotWorkedOut(Exception):
    """A summoned monster whose hit the tables do not give: listed with the reason."""


def _int(v) -> int:
    try:
        return int(str(v).strip() or 0)
    except ValueError:
        return 0


def _pct(v: int, p: int) -> int:
    """MONSTERUNIQUE_CalculatePercentage(v, p, 100): v x p / 100, truncated as C does, with the
    game's divide-first shortcuts for big values (sheet._ratio, D653.10)."""
    from .sheet import _ratio
    return _ratio(v, p, 100)


def _kept_index(t, key: str, build):
    """A table index kept per Tables (t._extra, D357.1): a pet's hit is worked out for every candidate change the
    min-max planner measures, and these were built anew each time (D890.1)."""
    k = ("_summons", key)
    if k not in t._extra:
        t._extra[k] = build()
    return t._extra[k]


def _monlvl(t, level: int) -> dict:
    rows = t.extra("MonLvl.txt")
    if not rows:
        raise NotWorkedOut("MonLvl.txt is not in this table folder")
    by = _kept_index(t, "monlvl", lambda: {_int(r.get("Level")): r for r in rows
                                           if str(r.get("Level", "")).strip().isdigit()})
    return by.get(min(level, max(by))) or {}


def _skill_row_named(t, name: str) -> dict | None:
    """The first Skills.txt row whose `skill` column is `name` (any case)."""
    def build():
        out: dict = {}
        for x in t.skills.values():
            out.setdefault(x.get("skill", "").strip().lower(), x)
        return out
    return _kept_index(t, "skill_by_name", build).get(name.lower())


def _mon_name(t, r: dict) -> str:
    from .gamedata.common import text
    return text(t, r.get("NameStr", "")) or r.get("Id", "").strip()


def pet_level(t, calc, sid: int, level: int, r: dict, clvl: int) -> tuple[int, str]:
    """The summoned monster's level and where it comes from."""
    fn = _int(r.get("srvdofunc"))
    if fn in PET_LEVEL_OWNER:
        return max(1, clvl), "the character's level"
    if fn in PET_LEVEL_CALC2 and r.get("calc2", "").strip():
        n = max(1, calc.formula(sid, "calc2", level))
        return n, f"Skills.txt calc2 ({r['calc2'].strip()})"
    n = max(1, min(level + 3 * clvl // 4, clvl))
    return n, "skill level + 3/4 of the character level, at most the character level"


def pet_stats(calc, sid: int, level: int, r: dict) -> tuple[dict[str, int], list[dict]]:
    """What the summoning skill gives the pet: {stat: value} of its passivestat/aurastat columns."""
    out: dict[str, int] = {}
    src: list[dict] = []
    for col, ccol, n in (("passivestat", "passivecalc", 5), ("aurastat", "aurastatcalc", 6)):
        for i in range(1, n + 1):
            stat = r.get(f"{col}{i}", "").strip()
            if not stat or not r.get(f"{ccol}{i}", "").strip():
                continue
            v = calc.formula(sid, f"{ccol}{i}", level)
            if not v:
                continue
            out[stat] = out.get(stat, 0) + v
            src.append({"stat": stat, "value": v, "from": f"Skills.txt {col}{i} {r[f'{ccol}{i}'].strip()}"})
    return out, src


def _ai_rate(t, mon: dict, ex: dict, diff: str, r: dict, level: int, attackrate: int = 0, mode: str = "A1",
             skill: str = "") -> dict:
    """Attacks per second while a target stands in reach (see the module docstring); `attackrate`:
    what the pet's stats add to its attack rate of 100 (Fanaticism); `mode`: the monster mode of the
    attack (A1, or MonStats Sk1mode of the skill `skill` it attacks with)."""
    from .gamedata import breakpoints as bp
    token = mon.get("Code", "").strip().upper()
    wclass = (ex.get("BaseW", "").strip() or "hth").upper()
    name = token + mode + wclass
    rec = bp.anim_records(t).get(name)
    if rec is None or ex.get(f"m{mode}", "").strip() != "1":
        return {"error": f"no attack animation (AnimData.d2 {name}, MonStats2.txt m{mode})"}
    # the attack rate changes the attack modes' animation only (UNITS_UpdateAttackAnimRateAndVelocity)
    pct = max(ATTACK_RATE[0], min(ATTACK_RATE[1], 100 + attackrate)) if mode in ("A1", "A2") else 100
    frames = bp._frames(rec[0], rec[1] * pct // 100)
    suf = SUFFIX[diff]
    aidel = _int(mon.get(f"aidel{suf}")) or NO_AIDEL
    ai = mon.get("AI", "").strip()
    base = (f"attack {frames} frames (AnimData.d2 {name}: {rec[0]} frames at speed {rec[1]}"
            + (f" x {pct}% attack rate with its auras" if pct != 100 else "") + ")")
    out = {"anim": name, "attack_frames": frames, "aidel": aidel, "ai": ai, "kind": "summon"}
    if pct != 100:
        out["attack_rate_percent"] = pct
    if ai == "NecroPet":
        turn = MELEE_PET_ATTACK_PCT * (frames + aidel) + (100 - MELEE_PET_ATTACK_PCT) * MELEE_PET_IDLE
        out["per_second"] = round(FPS * MELEE_PET_ATTACK_PCT / turn, 4)
        out["frames"] = round(turn / MELEE_PET_ATTACK_PCT, 2)
        out["from"] = (f"{base} + {aidel} frames to its next turn (MonStats aidel); its AI (NecroPet) "
                       + (f"uses {skill}" if skill else "attacks")
                       + f" on {MELEE_PET_ATTACK_PCT}% of its turns, else waits {MELEE_PET_IDLE} frames")
    elif ai == "Vines":
        # AITHINK_Fn110_Vines: the skill when more than aip1 frames have passed since the last one,
        # else idle aip3 frames; its turns after a cast: frames + aidel, then every aip3
        delay, stall = _int(mon.get(f"aip1{suf}")), max(1, _int(mon.get(f"aip3{suf}")))
        cycle = frames + aidel
        while cycle <= delay:
            cycle += stall
        out.update(frames=cycle, per_second=round(FPS / cycle, 4))
        out["from"] = (f"one {skill or 'attack'} every {cycle} frames: its AI (Vines) waits more than {delay} "
                       f"frames between two (MonStats aip1), and its turns come {frames} + {aidel} frames (the "
                       f"cast, aidel) after one, then every {stall} (aip3)")
    elif ai in ("DruidWolf", "DruidBear"):
        stall = _int(mon.get(f"aip1{suf}"))
        cycle = stall if stall > frames else frames + aidel
        out.update(frames=cycle, per_second=round(FPS / cycle, 4))
        out["from"] = (f"{base}; its AI ({ai}) waits {stall} frames after each attack (MonStats aip1)"
                       + ("" if stall > frames else f", the attack outlasts it: + {aidel} frames (aidel)"))
        if ai == "DruidBear":
            out["from"] += "; Bear Smite, its Bash-like skill on some turns, is counted as a plain attack"
    elif ai == "Raven":
        # AITHINK_Fn107_Raven's test is strict: it attacks only when more than 10 x aip3 frames have
        # passed since its last attack (D774.1; brain
        # raven-attacks-every-ten-aip3-frames-and-dies-after-its-attacks)
        gap = 10 * _int(mon.get(f"aip3{suf}")) + 1
        cycle = max(frames + aidel, gap)
        out.update(frames=cycle, per_second=round(FPS / cycle, 4))
        # AITHINK_Fn107_Raven: Param5 + (level - 1) x Param6 attacks of the skill (MonStats Skill1)
        hits = _int(r.get("Param5")) + (level - 1) * _int(r.get("Param6"))
        out["from"] = (f"{base} + {aidel} frames (aidel), at most one attack every {gap} frames (more than 10 x "
                       f"MonStats aip3 after the last); it attacks on {_int(mon.get(f'aip4{suf}'))}% of its turns (MonStats aip4, "
                       "not counted; the PD2 wiki: ~2-3.5 s between attacks)")
        out["attacks_before_it_dies"] = hits
    else:
        cycle = frames + aidel
        out.update(frames=cycle, per_second=round(FPS / cycle, 4))
        out["from"] = f"{base} + {aidel} frames to its next turn (MonStats aidel); its AI ({ai}) is not read"
    return out


def _hit(t, mon: dict, diff: str, plevel: int, skill_dmg: tuple[int, int], st: dict[str, int]) -> dict:
    """One A1 hit of the pet in difficulty `diff`: physical [min, max], elements, sources."""
    suf = SUFFIX[diff]
    lo, hi = _int(mon.get(f"A1MinD{suf}")), _int(mon.get(f"A1MaxD{suf}"))
    scaled = ""
    if _int(mon.get("noRatio")) != 1:   # DATATBLS_CalculateMonsterStatsByLevel's MonLvl ratio
        dm = _int(_monlvl(t, plevel).get(f"L-DM{suf}"))
        lo, hi = lo * dm // 100, hi * dm // 100
        scaled = f" x MonLvl.txt L-DM{suf} {dm}% at level {plevel}"
    base = (lo + skill_dmg[0] + st.get("mindamage", 0), hi + skill_dmg[1] + st.get("maxdamage", 0))
    mn, mx = max(base[0], 1) << 8, max(base[1], 2) << 8
    nd = st.get("item_normaldamage", 0) << 8
    mn, mx = mn + nd, mx + nd
    if mn < 1:
        mn = 256
    if mx <= mn:
        mx = mn + 256
    pct = max(st.get("damagepercent", 0) + st.get("strength", 0), -90)
    mn += _pct(mn, pct + st.get("item_mindamage_percent", 0))
    mx += _pct(mx, pct + st.get("item_maxdamage_percent", 0))
    phys = [max(mn, 0) >> 8, max(mx, 0) >> 8]
    els: dict[str, dict] = {}
    for el, smin, smax, mast in ELEMENT_STATS:
        if (st.get(smax, 0) << 8) < 8:
            continue
        m = st.get(mast, 0)
        a, b = st.get(smin, 0) << 8, st.get(smax, 0) << 8
        a, b = a + _pct(a, m), b + _pct(b, m)
        els[el] = {"min": a >> 8, "max": max(a, b) >> 8, **({"mastery": m} if m else {})}
    return {"physical": phys, "elements": els, "base": list(base), "percent": pct, "flat": st.get("item_normaldamage", 0),
            "a1": [lo, hi], "scaled": scaled}


def _bracketed(row: dict, base: str, lev: str, level: int) -> int:
    from .skillinfo import _bracket
    return _int(row.get(base)) + _bracket(level, [_int(row.get(f"{lev}{i}")) for i in range(1, 6)])


def _elem_len(row: dict, level: int, t=None) -> int:
    """Frames. A Missiles.txt row: MISSILE_GetElementalLength (D2Common 6FDB9DC0), ELen at a level of 0 or
    less. A Skills.txt row (`t` given): SKILLS_GetElementalLength (6FD9E900), 0 at a level of 0 or less, then
    + its ELenSymPerCalc % evaluated on the pet, which has none of the synergy skills (brain
    skill-elemental-length-level-brackets, D707.9)."""
    if t is not None and level <= 0:
        return 0
    l1, l2, l3 = (_int(row.get(f"ELevLen{i}")) for i in (1, 2, 3))
    n = _int(row.get("ELen"))
    if level > 16:
        n += 7 * l1 + 8 * l2 + (level - 16) * l3
    elif level > 8:
        n += 7 * l1 + (level - 8) * l2
    else:
        n += l1 * max(level - 1, 0)
    if t is not None and row.get("ELenSymPerCalc", "").strip():
        from .skillinfo import SkillCalc, _ratio
        bonus = SkillCalc(t, {}).formula(_int(row.get("Id")), "ELenSymPerCalc", level)
        if bonus:
            n += _ratio(n, bonus)   # as SkillCalc.elem_len
    return n


def skill_attack(t, calc, sid: int, level: int, r: dict, mon: dict) -> dict | None:
    """The missile skill a pet attacks with (MonStats Skill1), or None when it has none:
    {skill, level, level_from, missiles: [Missiles.txt rows], random, mode}. NotWorkedOut for a
    skill whose function is not one of the three read (module docstring)."""
    sk1 = mon.get("Skill1", "").strip()
    if not sk1:
        return None
    row = _skill_row_named(t, sk1)
    why = NotWorkedOut(f"a summoned monster attacking with its own skill ({sk1}): not worked out")
    if row is None:
        raise why
    by_id = _kept_index(t, "missiles_by_id", lambda: {_int(m.get("Id")): m for m in t.extra("Missiles.txt")
                                                      if str(m.get("Id", "")).strip().isdigit()})
    random_of = 0
    if _int(row.get("srvdofunc")) == 149:      # SKILLS_SrvDo149_NecromageMissile
        first = t.missile(row.get("srvmissilea", "").strip())
        base = _int((first or {}).get("Id"))
        missiles = [by_id.get(base + i) for i in range(NECROMAGE_ELEMENTS)] if first else []
        random_of = NECROMAGE_ELEMENTS
    elif _int(row.get("srvdofunc")) == 130:    # SKILLS_SrvDo130_VineAttack: each missile drops its trail
        first = t.missile(row.get("srvmissilea", "").strip())
        missiles = [t.missile((first or {}).get("SubMissile1", "").strip())]
    elif _int(row.get("srvstfunc")) == 4 and row.get("srvmissile", "").strip():   # SKILLS_SrvSt04_Arrow_Bolt
        missiles = [t.missile(row.get("srvmissile", "").strip())]
    else:
        raise why
    if not missiles or any(m is None for m in missiles):
        raise NotWorkedOut(f"a summoned monster attacking with {sk1}: its missile is not in Missiles.txt")
    lv, lv_from = 0, ""
    for i in range(1, 6):
        if r.get(f"sumskill{i}", "").strip().lower() == sk1.lower() and r.get(f"sumsk{i}calc", "").strip():
            lv = calc.formula(sid, f"sumsk{i}calc", level)
            lv_from = f"Skills.txt sumsk{i}calc ({r[f'sumsk{i}calc'].strip()})"
    if lv > 0:
        levels = {d: lv for d in DIFFICULTIES}
    else:
        # SetSummonPassiveStats (6FC6FDB1) sets it only when above 0: the level of the monster set-up stays,
        # Sk1lvl + DifficultyLevels MonsterSkillBonus (6FCD01B0, 6FCCF840), and no skill at Sk1lvl 0 (D775.1)
        base = _int(mon.get("Sk1lvl"))
        if base <= 0:
            raise NotWorkedOut(f"a summoned monster whose {sk1} is at MonStats Sk1lvl 0 and no sumskill above 0: "
                               "the game gives it no such skill, and what its AI does then is not worked out")
        levels = {d: base + monster_skill_bonus(t, d) for d in DIFFICULTIES}
        lv_from = ((lv_from + ": not above 0, so " if lv_from else "")
                   + "MonStats Sk1lvl + DifficultyLevels.txt MonsterSkillBonus")
    return {"skill": sk1, "levels": levels, "level_from": lv_from, "missiles": missiles, "random": random_of,
            "mode": mon.get("Sk1mode", "").strip().upper() or "A1"}


def monster_skill_bonus(t, diff: str) -> int:
    """DifficultyLevels.txt MonsterSkillBonus of `diff` (D2Game 6FCCF840), 0 when the row is missing."""
    row = next((r for r in t.extra("DifficultyLevels.txt") if r.get("Name", "").strip().lower() == diff), {})
    return _int(row.get("MonsterSkillBonus"))


def _missile_hit(t, miss: dict, level: int, mon: dict, diff: str, st: dict[str, int]) -> dict:
    """One missile of the pet in difficulty `diff` (MISSILE_CalculateDamageData with the pet as the
    owner and no weapon, then MISSMODE_GetDamageValue): physical [min, max], elements, how."""
    suf = SUFFIX[diff]
    sk_name = miss.get("Skill", "").strip()
    if sk_name:
        row = next((x for x in t.skills.values() if x.get("skill", "").strip().lower() == sk_name.lower()), None)
        if row is None:
            raise NotWorkedOut(f"its missile's skill ({sk_name}) is not in Skills.txt")
        shift = _int(row.get("HitShift"))
        src = 0 if _int(miss.get("SrcDamage")) in (-1, 255) else _int(row.get("SrcDam"))
        pmin, pmax = _bracketed(row, "MinDam", "MinLevDam", level) << shift, _bracketed(row, "MaxDam", "MaxLevDam", level) << shift
        emin, emax = _bracketed(row, "EMin", "EMinLev", level) << shift, _bracketed(row, "EMax", "EMaxLev", level) << shift
        etype, mastered, length = row.get("EType", "").strip(), True, _elem_len(row, level, t)
        where = f"Skills.txt {sk_name} at level {level} (Missiles.txt {miss.get('Missile', '').strip()} Skill)"
    else:
        shift = _int(miss.get("HitShift"))
        src = _int(miss.get("SrcDamage"))
        pmin, pmax = _bracketed(miss, "MinDamage", "MinLevDam", level) << shift, _bracketed(miss, "MaxDamage", "MaxLevDam", level) << shift
        emin, emax = _bracketed(miss, "EMin", "MinELev", level) << shift, _bracketed(miss, "Emax", "MaxELev", level) << shift
        etype, length = miss.get("EType", "").strip(), _elem_len(miss, level)
        # ApplyMastery adds the pet's mastery through PD2's 103A3670, the stock D2Common 6FDBAB20: fire,
        # lightning, cold or freeze and poison, none for magic (brain pet-missile-damage-..., D1035.8)
        mastered = _int(miss.get("ApplyMastery")) == 1 and etype != "mag"
        where = f"Missiles.txt {miss.get('Missile', '').strip()} at level {level}"
    pct, own, skill_base = 0, None, [pmin >> 8, pmax >> 8]
    if src:
        # + SrcDam/128 of the pet's own damage (STAT_MIN/MAXDAMAGE: MonStats A1 of the difficulty)
        own = (_int(mon.get(f"A1MinD{suf}")) + st.get("mindamage", 0), _int(mon.get(f"A1MaxD{suf}")) + st.get("maxdamage", 0))
        pmin += src * (own[0] << 8) // 128
        pmax += src * (own[1] << 8) // 128
        pct = max(st.get("item_mindamage_percent", 0), st.get("item_maxdamage_percent", 0)) + st.get("damagepercent", 0)
    pct = max(pct, -90)
    phys = [0, 0]
    if pmin > 0 and pmax > 0:   # MISSMODE_RollDamageValue: nothing unless both are above 0
        lo, hi = min(pmin, pmax), max(pmin, pmax)
        phys = [(lo + _pct(lo, pct)) >> 8, (hi + _pct(hi, pct)) >> 8]
    els: dict[str, dict] = {}
    if etype in MISSILE_ELEMENTS and emin > 0 and emax > 0:
        el, mstat = MISSILE_ELEMENTS[etype]
        m = st.get(mstat, 0) if mastered else 0
        a, b = emin + _pct(emin, m), emax + _pct(emax, m)
        a, b = min(a, b), max(a, b)
        if el == "poison":   # a rate per frame over `length` frames
            els[el] = {"min": a * length >> 8, "max": b * length >> 8, "frames": length}
        else:
            els[el] = {"min": a >> 8, "max": b >> 8}
        if m:
            els[el]["mastery"] = m
    return {"physical": phys, "elements": els, "percent": pct, "own": own, "src": src, "where": where,
            "to_hit": _int(miss.get("ToHit")) == 1, "missile": miss.get("Missile", "").strip(),
            "skill_base": skill_base}


def hit_total(e: dict) -> list[int]:
    """A summoned monster's hit as one range. A pet with one of several elements at random (the
    mages): the mean of them; else physical + what lands at once."""
    els = e.get("elements") or {}
    if e.get("random_element") and els:
        return [round(sum(x["min"] for x in els.values()) / len(els)), round(sum(x["max"] for x in els.values()) / len(els))]
    now = [x for x in els.values() if not x.get("over_time")]
    return [e["physical"][0] + sum(x["min"] for x in now), e["physical"][1] + sum(x["max"] for x in now)]


def _aura_stats(calc, aura: int, level: int) -> list[tuple[str, int]]:
    """An aura's aurastat1-6 at `level`, its formulas on the character: [(stat, value)]."""
    r = calc.row(aura)
    out = []
    for i in range(1, 7):
        stat = r.get(f"aurastat{i}", "").strip()
        if stat and r.get(f"aurastatcalc{i}", "").strip():
            v = calc.formula(aura, f"aurastatcalc{i}", level)
            if v:
                out.append((stat, v))
    return out


def spirit_aura(t, calc, r: dict) -> int | None:
    """The aura a spirit carries (a summoned Totem-AI monster whose sumskill1 is an aura that reaches
    allies: Heart of Wolverine, Spirit of Barbs, Oak Sage), as its Skills.txt id; else None."""
    mon = t.monster(r.get("summon", "").strip())
    if mon is None or mon.get("AI", "").strip() != "Totem" or not r.get("sumskill1", "").strip():
        return None
    try:
        a = calc.skill_id(r["sumskill1"].strip())
    except Exception:   # noqa: BLE001 - a name Skills.txt does not have
        return None
    ar = calc.row(a)
    if ar.get("aura", "").strip() != "1" or not _int(ar.get("aurafilter")) & AURAFILTER_FINDALLY:
        return None
    return a


def spirit_auras(dm, calc) -> tuple[list[dict], list[str]]:
    """The druid's spirits that are up and what their auras give, with a note for each left out.
    Only petmax of them stand at once (1 + extra_spirits): the ones named in the sheet's `auras`
    option, else the highest levels (a tie: one that changes a hit first). The sheet counts the same
    ones on the character's own hits (D375.1). `dm`: anything with t, levels and ctx."""
    t = dm.t
    cands = []
    for sid, lv in dm.levels.items():
        level = (lv or {}).get("level", 0)
        r = t.skills.get(sid) or {}
        if level <= 0 or not r.get("summon", "").strip():
            continue
        a = spirit_aura(t, calc, r)
        if a is None:
            continue
        alv = calc.formula(sid, "sumsk1calc", level) if r.get("sumsk1calc", "").strip() else level
        parts = _aura_stats(calc, a, alv) if alv > 0 else []
        try:
            room = max(1, calc.formula(sid, "petmax", level)) if r.get("petmax", "").strip() else 1
        except Exception:   # noqa: BLE001 - a formula this calc cannot read: one spirit
            room = 1
        cands.append({"id": a, "sid": sid, "skill": t.skill_name(sid), "level": alv, "who": "your spirit",
                      "parts": parts, "room": room, "reads": any(s in AURA_READS for s, _v in parts)})
    if not cands:
        return [], []
    room = max(c["room"] for c in cands)
    named = set(getattr(dm.ctx, "spirits", None) or [])
    if getattr(dm.ctx, "no_spirits", False):
        # D375.1: the sheet's auras option said "no spirit"
        return [], ["no spirit up (asked for: no spirit), so " + ", ".join(f"{c['skill']} {c['level']}" for c in cands)
                    + " not counted"]
    # with spirits named only those stand (D375.1: so one can be switched off where two may stand)
    pool = [c for c in cands if c["sid"] in named] if named else cands
    pool.sort(key=lambda c: (-c["level"], not c["reads"], c["sid"]))
    up = pool[:room]
    out = [c for c in cands if c not in up]
    notes = []
    if out:
        notes.append(", ".join(f"{c['skill']} {c['level']}" for c in out) + " not up: "
                     + (f"{room} spirits" if room > 1 else "one spirit") + " at a time (Skills.txt petmax), "
                     + ("only the ones asked for" if named else "the highest level") + " counted ("
                     + (", ".join(f"{c['skill']} {c['level']}" for c in up) or "none") + ")")
    return up, notes


def pet_auras(dm, calc) -> tuple[list[dict], list[str]]:
    """The auras on the character's pets: its spirits', then the sheet's (the mercenary's, the
    party's, the character's own: ctx.summon_auras). Of the same aura twice the higher level counts.
    Each: {id, skill, level, who, parts: [(stat, value)]}."""
    spirits, notes = spirit_auras(dm, calc)
    best: dict[int, dict] = {}
    for a in spirits + list(getattr(dm.ctx, "summon_auras", None) or []):
        if a["id"] not in best or a["level"] > best[a["id"]]["level"]:
            best[a["id"]] = a
    return list(best.values()), notes


def _pulse(t, calc, sid: int, level: int, r: dict, st: dict[str, int]) -> dict | None:
    """The pet's own damage aura (module docstring): its pulse at 0% resistance, and its passivestats
    added to `st` (what the aura gives its owner; nothing for the Fire Golem's, whose par5 is 0)."""
    from .skillinfo import _MASTERY_STAT
    from .damage import SPELL_ELEMENTS
    for i in range(1, 6):
        nm = r.get(f"sumskill{i}", "").strip()
        if not nm or not r.get(f"sumsk{i}calc", "").strip():
            continue
        try:
            a = calc.skill_id(nm)
        except Exception:   # noqa: BLE001 - a name Skills.txt does not have
            continue
        ar = calc.row(a)
        et = ar.get("EType", "").strip()
        if ar.get("aura", "").strip() != "1" or _int(ar.get("srvdofunc")) not in DAMAGE_AURAS or et not in SPELL_ELEMENTS:
            continue
        alv = calc.formula(sid, f"sumsk{i}calc", level)
        if alv <= 0:
            continue
        for j in range(1, 6):
            stat = ar.get(f"passivestat{j}", "").strip()
            if stat and ar.get(f"passivecalc{j}", "").strip():
                v = calc.formula(a, f"passivecalc{j}", alv)
                if v:
                    st[stat] = st.get(stat, 0) + v
        lo, hi = calc.elem_min(a, alv), calc.elem_max(a, alv)
        m = st.get(_MASTERY_STAT.get(et, ""), 0)   # SKILLS_CalculateMasteryBonus on the pet
        lo, hi = lo + _pct(lo, m), hi + _pct(hi, m)
        frames = max(5, calc.formula(a, "perdelay", alv)) if ar.get("perdelay", "").strip() else 5
        reach = calc.formula(a, "aurarangecalc", alv) if ar.get("aurarangecalc", "").strip() else 0
        # shown by the name of the tree skill whose panel it shares (SkillDesc: "Holy Fire")
        name = next((t.skill_name(x) for x, o in t.skills.items() if x != a and t.skill_on_tree(x)
                     and o.get("skilldesc", "").strip() == ar.get("skilldesc", "").strip()), t.skill_name(a))
        return {"skill": name, "level": alv, "element": SPELL_ELEMENTS[et][0], "min": lo >> 8, "max": max(lo, hi) >> 8,
                "frames": frames, "per_second": round(FPS / frames, 4), "radius_yards": round(reach * YARDS, 2),
                **({"mastery": m} if m else {}),
                "from": (f"Skills.txt {ar.get('skill', '').strip()} level {alv} (sumskill{i}): EMin/EMax + level "
                         f"brackets + synergies" + (f" + {m}% mastery" if m else "") + f", every {frames} frames "
                         "(perdelay) to each enemy in its radius; it always lands and never crits")}
    return None


def fights_for_itself(t, r: dict) -> bool:
    """The skill summons a MonStats.txt monster that is not a trap, a totem or a Hydra (those are
    the skill's own hit, damage.Damage.summon_skill)."""
    mon = t.monster(r.get("summon", "").strip())
    return mon is not None and mon.get("AI", "").strip() not in ("", "Idle")


# The columns that hold damage, per table (D2Common SKILLS_GetMin/MaxPhysDamage, GetMin/MaxElemDamage,
# MISSILE_GetMin/MaxDamage, GetMin/MaxElemDamage; MonStats attack and element damage by difficulty)
SKILL_DAMAGE_COLS = ("MinDam", "MaxDam", "EMin", "EMax", "SrcDam")
MISSILE_DAMAGE_COLS = ("MinDamage", "MaxDamage", "EMin", "Emax", "SrcDamage")
MISSILE_SUBS = tuple(f"{k}{i}" for k, n in (("SubMissile", 3), ("HitSubMissile", 4)) for i in range(1, n + 1))


def _missile_carries_damage(t, name: str, seen: set) -> bool:
    """A Missiles.txt row, or one it drops or releases, has damage of its own or a `Skill` to
    take it from. A missile the table does not have counts as carrying it (never guessed away)."""
    key = (name or "").strip().lower()
    if not key or key in seen:
        return False
    seen.add(key)
    m = t.missile(key)
    if m is None:
        return True
    if m.get("Skill", "").strip() or any(_int(m.get(c)) for c in MISSILE_DAMAGE_COLS):
        return True
    return any(_missile_carries_damage(t, m.get(c, ""), seen) for c in MISSILE_SUBS)


def deals_no_damage(t, r: dict) -> bool:
    """The skill's monster never hurts anything (Forge #371, D371.1): it is left out of both
    lists, like a totem. All of these, on the installed tables:
    * its MonStats row has no attack of its own: every A1/A2/S1 and El1-3 damage column, on each
      difficulty, is 0 and it fires no missile (MissA1..MissSQ);
    * its only skill is MonStats Skill1 (Skill2-8 empty) and that Skills.txt row has TargetCorpse:
      D2MOO AITHINK_Fn111_CycleOfLife uses nSkill[0] on SKILLS_FindUseableCorpse's corpse and
      nothing else (AI `CycleOfLife`, the only AI read for this);
    * that skill carries no damage (MinDam, MaxDam, EMin, EMax, SrcDam all 0), and neither do its
      server missiles nor the ones they drop;
    * the summoning skill has no damage of its own either (the same columns).
    Carrion Vine (CorpseCycler: heals life) and Solar Creeper (VineCycler: mana) on Season 14."""
    mon = t.monster(r.get("summon", "").strip())
    if mon is None or mon.get("AI", "").strip() != "CycleOfLife":
        return False
    if any(_int(v) for k, v in mon.items() if k and ("MinD" in k or "MaxD" in k)):
        return False
    if any(str(v or "").strip() for k, v in mon.items() if k and k.startswith("Miss")):
        return False
    if any(mon.get(f"Skill{i}", "").strip() for i in range(2, 9)):
        return False
    sk1 = mon.get("Skill1", "").strip().lower()
    row = next((x for x in t.skills.values() if x.get("skill", "").strip().lower() == sk1), None) if sk1 else None
    if row is None or not _int(row.get("TargetCorpse")):
        return False
    if any(_int(x.get(c)) for x in (row, r) for c in SKILL_DAMAGE_COLS):
        return False
    seen: set = set()
    return not any(_missile_carries_damage(t, row.get(c, ""), seen)
                   for c in ("srvmissile", "srvmissilea", "srvmissileb", "srvmissilec"))


def attacks_with_skill(t, r: dict) -> bool:
    """The skill's monster is one whose AI attacks with its MonStats Skill1: monster_hit reads that skill's
    missile. A NecroPet does when its AI's first parameter is set (D2Game 6FC3E900), which srvdofunc 31's mage
    set-up does for every class it raises but the skeleton (MonStats 363): PD2 nops the stock 'only 364' test
    (6FC6EB65, brain raised-pets-other-than-skeletons-set-up-as-mages), so the Skeletal Mage and PD2's
    Skeleton Archer (D707.17). A Vines-AI pet (Plague Poppy) always does."""
    mon = t.monster(r.get("summon", "").strip()) or {}
    ai, sk1 = mon.get("AI", "").strip(), mon.get("Skill1", "").strip()
    if not sk1:
        return False
    if ai == "Vines":
        return True
    return ai == "NecroPet" and _int(r.get("srvdofunc")) == RAISE_DOFUNC and t.monster_class(mon) != RAISED_SKELETON


def monster_hit(dm, sid: int, level: int, r: dict) -> dict:
    """The `damage_per_hit` entry of a summoned monster (kind summon), or raise NotWorkedOut."""
    t = dm.t
    name = t.skill_name(sid)
    mon = t.monster(r.get("summon", "").strip())
    if mon is None:
        raise NotWorkedOut("its monster is not in MonStats.txt")
    mid = mon.get("Id", "").strip().lower()
    if _int(mon.get("inventory")) and _equip_rows(t, mid):
        return equipped_hit(dm, sid, level, r, mon)
    if _int(r.get("srvdofunc")) in EQUIP_FNS and _int(mon.get("inventory")) and not t.extra("MonEquip.txt"):
        raise NotWorkedOut("a summoned monster with items: MonEquip.txt is not in this table folder")
    ai = mon.get("AI", "").strip()
    calc = dm.calc   # the character's one calc (D380.1)
    sk1 = mon.get("Skill1", "").strip()
    atk = None
    if attacks_with_skill(t, r):
        # AITHINK_Fn067_NecroPet / Fn110_Vines: a pet with a skill attacks with it (D344.1)
        atk = skill_attack(t, calc, sid, level, r, mon)
    elif ai not in AIS:
        raise NotWorkedOut(f"a summoned monster attacking with its own skill ({sk1 or 'none'}): not worked out")
    clvl = dm.ctx.level
    plevel, plevel_from = pet_level(t, calc, sid, level, r, clvl)
    st, st_src = pet_stats(calc, sid, level, r)
    pulse = _pulse(t, calc, sid, level, r, st)
    auras, aura_notes = pet_auras(dm, calc)
    on_pet = []
    for a in auras:
        got = {s: v for s, v in a["parts"] if s in AURA_READS and v}
        if not got:
            continue
        for s, v in got.items():
            st[s] = st.get(s, 0) + v
            st_src.append({"stat": s, "value": v, "from": f"{a['skill']} level {a['level']} ({a['who']})"})
        on_pet.append({"skill": a["skill"], "level": a["level"], "from": a["who"], "gives": got})
    skill_dmg, sources = (0, 0), []
    sd_name = mon.get("SkillDamage", "").strip()
    th_skill = 0
    if sd_name:
        sd = calc.skill_id(sd_name)
        sd_lv = (dm.levels.get(sd) or {}).get("level", level if sd == sid else 0)
        skill_dmg = (calc.phys(sd, sd_lv, "min") >> 8, calc.phys(sd, sd_lv, "max") >> 8) if sd_lv > 0 else (0, 0)
        th_skill = calc.tohit(sd, sd_lv)
        sources.append({"from": f"{t.skill_name(sd)} level {sd_lv} (MonStats SkillDamage: MinDam/MaxDam + level "
                                "brackets + synergies)", "kind": "skill", "value": f"{skill_dmg[0]}-{skill_dmg[1]}"})
    ex = t._index("MonStats2.txt", "Id").get(mon.get("MonStatsEx", "").strip().lower()) or {}
    shown = (dm.target or {}).get("difficulty") or "hell"
    if atk:
        atk["level"] = atk["levels"][shown]
    by: dict[str, dict] = {}
    for d in DIFFICULTIES:
        if atk:
            ms = [_missile_hit(t, m, atk["levels"][d], mon, d, st) for m in atk["missiles"]]
            h = {**ms[0], "elements": {k: v for m in ms for k, v in m["elements"].items()}}
            if atk["random"]:
                h["random_element"] = True
        else:
            h = _hit(t, mon, d, plevel, skill_dmg, st)
        ar_base = _int(_monlvl(t, plevel).get(f"L-TH{SUFFIX[d]}")) + _int(mon.get(f"A1TH{SUFFIX[d]}")) \
            + th_skill + st.get("tohit", 0)
        ar = ar_base + _pct(ar_base, st.get("item_tohit_percent", 0))
        by[d] = {"hit": h, "total": hit_total(h), "attack_rating": ar}
    cur = by[shown]["hit"]
    if atk:
        if cur["own"]:
            sources.insert(0, {"from": f"{_mon_name(t, mon)} MonStats.txt A1MinD/A1MaxD{SUFFIX[shown]} x "
                                       f"{cur['src'] * 100 // 128}% (SrcDam)", "kind": "monster",
                               "value": f"{cur['own'][0]}-{cur['own'][1]}"})
        sources.insert(0, {"from": f"{atk['skill']} level {atk['level']} ({atk['level_from']}): {cur['where']}",
                           "kind": "skill", "value": (f"{cur['skill_base'][0]}-{cur['skill_base'][1]}"
                                                      if cur["skill_base"][1] else "its element")})
    else:
        sources.insert(0, {"from": f"{_mon_name(t, mon)} MonStats.txt A1MinD/A1MaxD{SUFFIX[shown]}{cur['scaled']}",
                           "kind": "monster", "value": f"{cur['a1'][0]}-{cur['a1'][1]}"})
    for s in st_src:
        if atk and s["stat"] in ("item_normaldamage", "strength"):
            continue   # read by a melee hit only (SUNITDMG_ApplyDamageBonuses), not by a missile
        if s["stat"] in AURA_READS or (atk and s["stat"] in MISSILE_MASTERIES):
            sources.append({"from": s["from"], "kind": "pet stat", "stat": s["stat"], "value": s["value"]})
    rate = _ai_rate(t, mon, ex, shown, r, level, st.get("attackrate", 0), atk["mode"] if atk else "A1",
                    atk["skill"] if atk else "")
    if atk:
        # poison outlasting the time to the next attack is damage over time, else part of the hit
        for d in DIFFICULTIES:
            for x in by[d]["hit"]["elements"].values():
                if "frames" in x:
                    x["seconds"] = round(x.pop("frames") / FPS, 2)
                    if rate.get("frames") and x["seconds"] * FPS >= rate["frames"]:
                        x["over_time"] = True
            by[d]["total"] = hit_total(by[d]["hit"])
    count = None
    if r.get("petmax", "").strip():
        try:
            count = calc.formula(sid, "petmax", level)
        except Exception:   # noqa: BLE001 - a formula this calc cannot read: the count is left out
            count = None
    notes = [f"per hit of one {_mon_name(t, mon)} in {shown.capitalize()} (level {plevel}: {plevel_from})"]
    lowers: dict[str, list[dict]] = {}
    if atk:
        notes[0] = (f"per missile of one {_mon_name(t, mon)}'s {atk['skill']} (level {atk['level']}) in "
                    f"{shown.capitalize()}")
        if atk["random"]:
            notes.append(f"each one raised has one of these {len(cur['elements'])} elements for good, picked at "
                         "random (D2MOO D2GAME_SetUnitComponent); the total is their mean")
        if cur["physical"][1]:
            notes.append(f"physical: ({cur['skill_base'][0]}-{cur['skill_base'][1]}"
                         + (f" + {cur['own'][0]}-{cur['own'][1]}" if cur["own"] else "")
                         + f") x {100 + cur['percent']}% (D2MOO MISSILE_CalculateDamageData)")
        if any(x.get("over_time") for x in cur["elements"].values()):
            notes.append("its poison lasts longer than the time to its next attack: damage over time, not "
                         "stacking on one target")
        elif "poison" in cur["elements"]:
            notes.append(f"its poison ({cur['elements']['poison']['seconds']} s) ends before its next attack: "
                         "counted in the hit")
        if not cur["to_hit"]:
            notes.append("the missile always lands (no Missiles.txt ToHit)")
        if st.get("item_normaldamage") and cur["physical"][1]:
            notes.append(f"the +{st['item_normaldamage']} damage the skill gives it (item_normaldamage) is read by "
                         "melee hits only in the game code: not added to its missile")
        if ai == "Vines":
            notes.append("PD2's own changes to this AI (it attacks poisoned and immune monsters since "
                         "Season 5) are not in the game code reference: the pace is the table's")
        # PD2's missile hit function 50 (brain missile-hit-50-puts-the-skill-target-state-on-the-unit, D707.16):
        # the missile puts its Missiles.txt Skill's auratargetstate on the unit it touches, aurastat1-6 =
        # aurastatcalc1-6 at the missile's level (the pet's attack skill's); a resistance it lowers
        from .skillinfo import SkillCalc, Unevaluable
        for miss in atk["missiles"]:
            if _int(miss.get("pSrvHitFunc")) != MISSILE_HIT_TARGET_STATE:
                continue
            mrow_id = next((k for k, x in t.skills.items()
                            if x.get("skill", "").strip().lower() == miss.get("Skill", "").strip().lower()), None)
            mrow = t.skills.get(mrow_id) or {}
            if not mrow.get("auratargetstate", "").strip():
                continue
            for i in range(1, 7):
                kind = TARGET_RES_STATS.get(mrow.get(f"aurastat{i}", "").strip())
                if not kind or not mrow.get(f"aurastatcalc{i}", "").strip():
                    continue
                try:
                    v = SkillCalc(t, {}).formula(mrow_id, f"aurastatcalc{i}", atk["level"])
                except (Unevaluable, ZeroDivisionError):   # a formula this calc cannot read: left out
                    continue
                if v < 0:
                    lowers.setdefault(kind, []).append({
                        "from": f"{t.skill_name(mrow_id)} (level {atk['level']}): Skills.txt aurastat{i} on its "
                                f"target ({mrow['auratargetstate'].strip()}, missile {miss.get('Missile', '').strip()})",
                        "value": -v})
                    notes.append(f"its hit lowers the target's {kind} resistance by {-v}% (counted against a target)")
    else:
        notes.append(f"physical: ({cur['base'][0]}-{cur['base'][1]}" + (f" + {cur['flat']}" if cur["flat"] else "")
                     + f") x {100 + cur['percent']}% (D2MOO SUNITDMG_ApplyDamageBonuses)")
    notes += ["the character's items, crits and pierce do not count (only what the skill gives it)"]
    if _int(mon.get("Crit")):
        notes.append("critical hits: MonStats Crit (every part x2)")
    notes.append(("auras on it: " + ", ".join(f"{a['skill']} {a['level']} ({a['from']})" for a in on_pet)) if on_pet
                 else "no aura on it (a spirit, the mercenary's, the party's or your own would count)")
    notes += aura_notes
    if mid == "irongolem":
        notes.append("the item it was made from is not counted")
    if pulse:
        notes.append(f"its {pulse['skill']} aura is apart from the hit: {pulse['min']}-{pulse['max']} "
                     f"{pulse['element']} every {round(pulse['frames'] / FPS, 2)} s to each enemy within "
                     f"{pulse['radius_yards']:g} yards")
    if count:
        notes.append(f"up to {count} at once (Skills.txt petmax)")
    e = {"skill": name, "level": level, "kind": "summon", "summoned": _mon_name(t, mon), "monster_id": mid,
         "difficulty": shown, "pet_level": plevel,
         "physical": list(cur["physical"]), "elements": {k: dict(v) for k, v in cur["elements"].items()},
         "total": list(by[shown]["total"]), "attack_rating": by[shown]["attack_rating"],
         "by_difficulty": {d: {"total": v["total"], "attack_rating": v["attack_rating"]} for d, v in by.items()},
         "attack_rate": rate, "sources": sources, "pierce_own": {k: st[s] for k, s in PIERCE_STATS.items() if st.get(s)},
         "note": "; ".join(notes)}
    if count:
        e["count"] = count
    if atk:
        e["attack_skill"] = {"skill": atk["skill"], "level": atk["level"], "from": atk["level_from"]}
        if cur.get("random_element"):
            e["random_element"] = True
        if not cur["to_hit"]:
            e["always_hits"] = True
            e["always_hits_from"] = "its missile always lands (no Missiles.txt ToHit)"
        if lowers:
            e["lowers"] = lowers
    if on_pet:
        e["auras"] = on_pet
    if pulse:
        e["pulse"] = pulse
    ds = st.get("item_deadlystrike", 0)
    if ds > 0:
        from .damage import DS_CAP, DS_HARD_CAP, DS_MULT
        cap = min(DS_CAP + st.get("item_maxdeadlystrike", 0), DS_HARD_CAP)
        e["deadly_strike"] = {"chance": min(ds, cap), "uncapped": ds, "cap": cap, "multiplier": DS_MULT,
                              "from": "item_deadlystrike from its auras: the physical part x1.5 (PD2's deadly "
                                      "strike, as for a character), apart from its own critical hits"}
    crit = _int(mon.get("Crit"))
    if crit:
        # D2GAME_MONSTER_ApplyCriticalDamage (end of SUNITDMG_FillDamageValues): MonStats Crit % of its
        # hits do every part x2
        e["crit"] = {"chance": crit, "multiplier": 200,
                     "from": "MonStats.txt Crit: every part of the hit x2 (D2MOO D2GAME_MONSTER_ApplyCriticalDamage)"}
    with_crits(e)
    return e


def crit_multipliers(e: dict) -> tuple[float, float]:
    """(the physical part's average multiplier from the pet's own Critical Strike and from deadly
    strike, every part's from the pet's own critical hits). SUNITDMG_FillDamageValues rolls the
    critical strike first and deadly strike only when that did not strike (as for a character,
    damage.average_multiplier); the pet's MonStats Crit is a roll of its own after them."""
    d = e.get("deadly_strike") or {}
    cs = e.get("critical_strike") or {}
    c = (e.get("crit") or {}).get("chance", 0)
    pm = 1 + d.get("chance", 0) / 100 * (d.get("multiplier", 100) - 100) / 100
    if cs.get("chance"):   # the Valkyrie's own Critical Strike (D345.1)
        k = cs["chance"] / 100
        pm = k * cs.get("multiplier", 100) / 100 + (1 - k) * pm
    return pm, 1 + c / 100


def with_crits(e: dict) -> None:
    """A summoned monster's average with its own critical hits (every part x2), its own Critical
    Strike and the deadly strike its auras give it (the physical part), on its current parts."""
    pm, am = crit_multipliers(e)
    if pm == 1 and am == 1:
        return
    from .damage import crit_base
    for s in e.get("skill_hits") or []:
        # a Shadow's skills (D372.1): the same rolls on each weapon hit and kick, never on a spell
        for h in s["hits"]:
            h.pop("with_crits", None)
            if s["kind"] != "spell" and not h.get("no_crits"):
                cb = crit_base(h)
                rest = [h["total"][0] - cb[0], h["total"][1] - cb[1]]
                avg = [round((cb[0] * pm + rest[0]) * am), round((cb[1] * pm + rest[1]) * am)]
                if avg != h["total"]:
                    h["with_crits"] = {"average": avg}
    ph = e["physical"]
    els = [x for x in (e.get("elements") or {}).values() if not x.get("over_time")]
    lo, hi = sum(x["min"] for x in els), sum(x["max"] for x in els)
    most = hi
    if e.get("random_element") and els:   # one of its elements, not all of them (D344.1): their mean
        lo, hi = hit_total(e)
        most = max(x["max"] for x in els)
    mult = max([x["multiplier"] for x in (e.get("deadly_strike"), e.get("critical_strike")) if x and x.get("chance")]
               or [100])
    top = ph[1] * mult // 100
    e["with_crits"] = {"average": [round((ph[0] * pm + lo) * am), round((ph[1] * pm + hi) * am)],
                       "critical_max": (top + most) * (2 if am > 1 else 1)}


# ---------------------------------------------------------------- summons that wear items (D345.1)
def _equip_rows(t, mid: str) -> list[dict]:
    """The monster's MonEquip.txt rows, in file order: the first run of rows naming it (MonStats
    points at its first row and the game reads on while the next row is the same monster)."""
    out: list[dict] = []
    for r in t.extra("MonEquip.txt"):
        if r.get("monster", "").strip().lower() == mid:
            out.append(r)
        elif out:
            break
    return out


def mon_equip(t, mid: str, level: int) -> dict[str, dict]:
    """What SKILLS_EquipMonsterFromTable puts on monster `mid` at skill level `level`:
    {body location: {"level": the row's, "items": [codes it picks one of], "quality": {code: mod}}}.
    The game skips the rows whose `level` is above the skill level, then takes every later row
    of the monster in file order: one of the row's entries (item1-3 while loc1-3 are set), picked
    at random, goes on in its own body location when that is still empty (D2Game 6FCB2F50, brain
    monequip-rows-from-the-skill-level-one-random-item-each, D707.15). In a row whose entries are in
    different places a place gets an item only when one of its entries is the pick: "chance" is that
    share (no S14 row does it)."""
    out: dict[str, dict] = {}
    rows = _equip_rows(t, mid)
    i = 0
    while i < len(rows) and _int(rows[i].get("level")) > level:
        i += 1
    for r in rows[i:]:
        picks = []
        for n in (1, 2, 3):
            loc = r.get(f"loc{n}", "").strip().lower()
            if not loc:
                break
            picks.append((loc, r.get(f"item{n}", "").strip(), _int(r.get(f"mod{n}"))))
        for loc in dict.fromkeys(p[0] for p in picks):
            if loc in out:
                continue
            mine = [p for p in picks if p[0] == loc and p[1]]
            if mine:
                out[loc] = {"level": _int(r.get("level")), "items": [p[1] for p in mine],
                            "quality": {p[1]: p[2] for p in mine}, "of": len(picks)}
                if len(mine) < len(picks):
                    out[loc]["chance"] = round(len(mine) / len(picks), 4)
    return out


def equip_item_level(calc, sid: int, level: int, r: dict, clvl: int) -> tuple[int, str]:
    """The item level its items are made at. Valkyrie (SrvDo016): the skill's calc2 with no upper
    bound (at least 1, D789.1), or when that
    is 0 three times the skill level, at most the character level (D2GAME_SetSummonPassiveStats).
    The Shadows (SrvDo049): Param5 + (level - 1) x Param6, from 1 to the highest level
    (DATATBLS_GetMaxLevel: Experience.txt). It only picks the random affixes, which are not counted;
    it is given so the reader sees what the items could roll."""
    top = calc.t.max_level()
    if _int(r.get("srvdofunc")) in PET_LEVEL_OWNER:
        return max(1, min(_int(r.get("Param5")) + (level - 1) * _int(r.get("Param6")), top)), \
            "Skills.txt Param5 + (level - 1) x Param6"
    n = calc.formula(sid, "calc2", level)
    if n:   # calc2 itself, at least 1: the item makers bound it only below (D784.1, D789.1); only the
        # copy written to a save or an item packet stops at 99 (the PD2 wiki's row shows that copy)
        return max(1, n), f"Skills.txt calc2 ({r.get('calc2', '').strip()})"
    return max(1, min(3 * level, clvl)), "3 x skill level, at most the character level"


def pet_skills(calc, sid: int, level: int, r: dict) -> dict[str, int]:
    """The skills the summoning skill gives the pet: {Skills.txt name: level} of sumskill1-5 whose
    sumsk1-5calc, evaluated on the character, is above 0 (D2GAME_SetSummonPassiveStats)."""
    out: dict[str, int] = {}
    for i in range(1, 6):
        name = r.get(f"sumskill{i}", "").strip()
        if not name or not r.get(f"sumsk{i}calc", "").strip():
            continue
        v = calc.formula(sid, f"sumsk{i}calc", level)
        if v > 0:
            out[name] = v
    return out


def held_skills(dm, sid: int, level: int, r: dict, mon: dict) -> tuple[dict[int, int], str]:
    """({Skills.txt id: level}, the rule in words) of the skills PD2's AI init gives the pet, before
    the summoning skill's own sumskills (which replace these levels). MonStats `AI` ShadowMaster
    (PD2 10360B60): every skill of the character's class but one that summons this monster or
    another pet of its type (stock AITHINK_ShadowMasterCheckTargetPetType, 6FCC3D60), at clamp(hard
    points / 2 + level / 2, 1, 24) (stock 6FCC3D00; `level` is the summoning skill's with
    bonuses). ShadowWarrior (PD2 10360A80): every class skill the character has, at max(1, its
    level with bonuses / 2 + level / 3) (stock 6FCC3AE0)."""
    from .tables import CLASS_CODES, CLASSES
    t = dm.t
    ai = mon.get("AI", "").strip()
    if ai not in (HELD_CLASS_SKILLS, HELD_OWNER_SKILLS) or not 0 <= dm.class_id < len(CLASS_CODES):
        return {}, ""
    code, mid = CLASS_CODES[dm.class_id], mon.get("Id", "").strip().lower()
    pettype = r.get("pettype", "").strip().lower()
    out: dict[int, int] = {}
    for s, row in t.skills.items():
        if row.get("charclass", "").strip() != code or s == sid:
            continue
        hard = dm.hard.get(s, 0)
        if ai == HELD_CLASS_SKILLS:
            summon = row.get("summon", "").strip().lower()
            if summon and (summon == mid or (pettype and row.get("pettype", "").strip().lower() == pettype)):
                continue
            out[s] = max(HELD_LEVELS[0], min(hard // 2 + level // 2, HELD_LEVELS[1]))
        elif hard > 0:
            out[s] = max(1, (dm.levels.get(s) or {}).get("level", hard) // 2 + level // 3)
    if ai == HELD_CLASS_SKILLS:
        return out, (f"every {CLASSES[dm.class_id]} skill at half your hard points + half its level, "
                     f"{HELD_LEVELS[0]} to {HELD_LEVELS[1]}")
    return out, "every skill you have at half your level of it + a third of its level"


def _item_name(t, code: str) -> str:
    d = t.item(code)
    return d.name if d is not None else code


def _weapon_range(w: dict, two_handed: bool, own: tuple[int, int], st: dict[str, int], mastery: int = 0) -> dict:
    """One hit with weapon row `w` (Weapons.txt), SUNITDMG_ApplyDamageBonuses with a weapon: `own`
    is the monster's own attack damage, in the same stat as a one-handed weapon's; `mastery`: the
    damage % of the masteries it holds for this weapon's type (the same sum, D374.3)."""
    if two_handed:
        lo, hi = _int(w.get("2handmindam")), _int(w.get("2handmaxdam"))
    else:
        lo, hi = _int(w.get("mindam")) + own[0], _int(w.get("maxdam")) + own[1]
    lo, hi = lo + st.get("mindamage", 0), hi + st.get("maxdamage", 0)
    nd = st.get("item_normaldamage", 0) << 8
    mn, mx = (lo << 8) + nd, (hi << 8) + nd
    if mn < 1:
        mn = 256
    if mx <= mn:
        mx = mn + 256
    sb, db = _int(w.get("StrBonus")), _int(w.get("DexBonus"))
    pct = max(st.get("damagepercent", 0) + sb * st.get("strength", 0) // 100 + db * st.get("dexterity", 0) // 100
              + mastery, -90)
    mn += _pct(mn, pct + st.get("item_mindamage_percent", 0))
    mx += _pct(mx, pct + st.get("item_maxdamage_percent", 0))
    return {"base": [lo, hi], "percent": pct, "physical": [max(mn, 0) >> 8, max(mx, 0) >> 8],
            "str_bonus": sb, "dex_bonus": db, "mastery": mastery}


def _player_class(t, r: dict) -> int | None:
    """The player class whose animations the pet plays: States.txt gfxtype 2 / gfxclass of the
    state it wears (D2Common D2COMMON_11013_ConvertMode), None when it wears no such state."""
    state = STATE_BY_FN.get(_int(r.get("srvdofunc"))) or r.get("aurastate", "").strip().lower()
    row = t._index("States.txt", "state").get(state) if state else None
    if row is None or _int(row.get("gfxtype")) != 2:
        return None
    return _int(row.get("gfxclass"))


def _equipped_rate(t, mon: dict, diff: str, cid: int | None, hands: dict[str, list[str]], attack: str,
                   attackrate: int = 0, one_skill: bool = False, rate_from: str = "its auras") -> dict:
    """_equipped_rate_, kept per table set: it reads nothing but its arguments, and a sheet with a
    Shadow asks for it twice (with and without its Burst of Speed, D415.4) on every min-max step."""
    import copy
    key = (mon.get("Id", "").strip().lower(), diff, cid, tuple((k, tuple(v)) for k, v in sorted(hands.items())),
           attack, attackrate, one_skill, rate_from)
    cache = t._extra.setdefault("_equipped_rate", {})
    if key not in cache:
        if len(cache) >= 256:
            cache.clear()
        cache[key] = _equipped_rate_(t, mon, diff, cid, hands, attack, attackrate, one_skill, rate_from)
    return copy.deepcopy(cache[key])


def _own_attack_mode(t, mon: dict) -> tuple | None:
    """The mode of the plain Attack when the pet holds it as one of its MonStats.txt Skill<n> (the
    Shadow Warrior's Skill7, Sk7mode A2; D417.2), else None: the pet holds no Attack of its own."""
    from .gamedata import breakpoints as bp
    if not any(mon.get(f"Skill{n}", "").strip() == (t.skills.get(0) or {}).get("skill", "").strip()
               for n in range(1, 9)):
        return None
    return bp.monster_skill_mode(t, mon, 0)


def plain_attack_frames(t, mon: dict, cid: int, hands: dict[str, list[str]], attackrate: int) -> list[int] | str:
    """The plain Attack's frames with each claw / weapon pair (right hand x left hand), or why not.
    A pet that holds Attack as one of its MonStats.txt skills plays it in that mode, drawn as the
    player class (breakpoints.disguised_frames, D417.2); any other plays the class's plain attack, its two
    weapons timed by their stock WSM average as for any unit not a player (monster_dual, D705.1)."""
    from .gamedata import breakpoints as bp
    from .tables import CLASSES
    own = _own_attack_mode(t, mon)
    frames: list[int] = []
    for rc in hands["rarm"]:
        for lc in hands.get("larm") or [None]:
            try:
                if own:
                    f = bp.disguised_frames(t, cid, own[0], own[1], t.skills.get(0) or {}, rc, lc,
                                            attackrate)["frames"]
                else:
                    f = bp.breakpoints(t, CLASSES[cid], "ias", weapon=rc, offhand=lc, value=0,
                                       skill_ias=attackrate, monster_dual=True).get("current", {}).get("frames")
            except ValueError as e:
                return f"its attack speed could not be worked out ({e})"
            if not f:
                return "its attack speed could not be worked out"
            frames.append(f)
    return frames


def _equipped_rate_(t, mon: dict, diff: str, cid: int | None, hands: dict[str, list[str]], attack: str,
                    attackrate: int = 0, one_skill: bool = False, rate_from: str = "its auras") -> dict:
    """Attacks per second while a target stands in reach: the player class's attack frames with
    its weapon and no attack speed from affixes, + MonStats aidel to its next AI turn. `attackrate`:
    what its auras add to its attack rate % (Fanaticism, D346.1). `one_skill`: its AI (ShadowMaster)
    has this one skill to use and no plain Attack: 3 turns in 4 it uses it, else it waits 15 frames
    (D374.1). `rate_from`: what gave it `attackrate` (its auras, its own Burst of Speed: D415.3)."""
    from .gamedata import breakpoints as bp
    from .tables import CLASSES
    aidel = _int(mon.get(f"aidel{SUFFIX[diff]}")) or NO_AIDEL
    ai = mon.get("AI", "").strip()
    if cid is None or not hands.get("rarm"):
        return {"error": "no player animation or no weapon to time its attack with"}
    frames = plain_attack_frames(t, mon, cid, hands, attackrate)
    if isinstance(frames, str):
        return {"error": frames}
    own_mode = _own_attack_mode(t, mon)
    mean = sum(frames) / len(frames)
    cycle = mean + aidel
    idle = 0.0
    if one_skill:   # (4 - 3) waits of 15 frames for every 3 attacks
        idle = (AI_SKILL_USE[1] - AI_SKILL_USE[0]) * AI_SKILL_IDLE / AI_SKILL_USE[0]
        cycle += idle
    out = {"attack_frames": min(frames) if min(frames) == max(frames) else [min(frames), max(frames)],
           "aidel": aidel, "ai": ai, "kind": "summon", "frames": round(cycle, 2),
           "per_second": round(FPS / cycle, 4)}
    span = f"{min(frames)} frames" if min(frames) == max(frames) else \
        f"{min(frames)}-{max(frames)} frames by the bases it holds"
    drawn = (f"its Attack's {own_mode[0]} ({own_mode[2]}), drawn as the {CLASSES[cid]}'s" if own_mode
             else f"the {CLASSES[cid]}'s attack")
    out["from"] = (f"{attack}: {span} ({drawn} with that weapon, no attack speed from "
                   f"affixes" + (f", {attackrate:+d}% attack rate from {rate_from}" if attackrate else "")
                   + f") + {aidel} to its next turn (MonStats aidel)")
    if one_skill:
        out["idle_frames"] = round(idle, 2)
        out["from"] += (f"; its AI uses the skill on {AI_SKILL_USE[0]} turns in {AI_SKILL_USE[1]} and waits "
                        f"{AI_SKILL_IDLE} frames on the other (game code): + {idle:g} frames per attack")
    out["from"] += "; walking is not counted"
    return out


def equipped_hit(dm, sid: int, level: int, r: dict, mon: dict) -> dict:
    """The `damage_per_hit` entry of a summon that wears MonEquip.txt items (D345.1): its attack
    with the base weapon(s), without the random affixes. See the module docstring."""
    import re
    from .damage import CS_CAP, CS_MULT
    from .skillinfo import SkillCalc
    t = dm.t
    name, mname = t.skill_name(sid), _mon_name(t, mon)
    mid = mon.get("Id", "").strip().lower()
    calc = dm.calc   # the character's one calc (D380.1)
    clvl = dm.ctx.level
    fn = _int(r.get("srvdofunc"))
    plevel, plevel_from = pet_level(t, calc, sid, level, r, clvl)
    st, st_src = pet_stats(calc, sid, level, r)
    # the auras on it (D346.1), as on every other summon
    auras, aura_notes = pet_auras(dm, calc)
    on_pet = []
    for au in auras:
        got = {x: v for x, v in au["parts"] if x in AURA_READS and v}
        if not got:
            continue
        for x, v in got.items():
            st[x] = st.get(x, 0) + v
            st_src.append({"stat": x, "value": v, "from": f"{au['skill']} level {au['level']} ({au['who']})"})
        on_pet.append({"skill": au["skill"], "level": au["level"], "from": au["who"], "gives": got})
    gear = mon_equip(t, mid, level)
    ilvl, ilvl_from = equip_item_level(calc, sid, level, r, clvl)
    weapons = t._index("Weapons.txt", "code")
    hands = {loc: [c for c in gear[loc]["items"] if c in weapons] for loc in WEAPON_LOCS if loc in gear}
    hands = {k: v for k, v in hands.items() if v}
    if not hands:
        raise NotWorkedOut("a summoned monster with items, but MonEquip.txt gives it no weapon at this level")
    # the skills it holds, at the pet's own levels (a passive's stats are its own; its attack skill):
    # what its AI's init gives it (D374.2), then the summoning skill's sumskills, which replace
    # those levels (a sumskill whose formula gives 0 is not held)
    held, held_rule = held_skills(dm, sid, level, r, mon)
    given = pet_skills(calc, sid, level, r)
    ids = dict(held)
    for i in range(1, 6):
        try:
            ids.pop(calc.skill_id(r.get(f"sumskill{i}", "").strip()), None)
        except Exception:   # noqa: BLE001 - no such sumskill in this table set
            continue
    from_sum: set[int] = set()
    for n, v in given.items():
        try:
            ids[calc.skill_id(n)] = v
            from_sum.add(calc.skill_id(n))
        except Exception:   # noqa: BLE001 - a sumskill this table set does not have: left out
            continue
    pcalc = SkillCalc(t, ids)
    sources: list[dict] = []
    # a passive's stat list (D2Common SKILLS_RefreshSkill): each passivestat at the pet's level of the
    # skill; with a passiveitype the stat counts for a weapon of that item type only (a mastery)
    typed: list[dict] = []
    for psid, lv in ids.items():
        row = t.skills.get(psid) or {}
        if lv <= 0 or not row.get("passivestate", "").strip():
            continue
        itype = row.get("passiveitype", "").strip()
        why = "Skills.txt sumskill" if psid in from_sum else "held by its AI"
        for i in range(1, 6):
            stat = row.get(f"passivestat{i}", "").strip()
            if stat and row.get(f"passivecalc{i}", "").strip():
                v = pcalc.formula(psid, f"passivecalc{i}", lv)
                if not v:
                    continue
                src = f"its own {t.skill_name(psid)} level {lv} ({why}; passivestat{i})"
                if itype:
                    typed.append({"stat": stat, "value": v, "type": itype, "skill": t.skill_name(psid), "level": lv,
                                  "from": src})
                else:
                    st[stat] = st.get(stat, 0) + v
                    st_src.append({"stat": stat, "value": v, "from": src, "held": psid not in from_sum})

    def of_type(code: str, stat: str) -> list[dict]:
        """The held masteries' `stat` for weapon `code` (PD2 10381790: the sum of the stat's
        entries whose item type the weapon is)."""
        return [x for x in typed if x["stat"] == stat and t.is_type(code, x["type"])]
    # its attack skill: the MonStats `Skill` the summoning skill itself gives it (a class skill its
    # AI's init hands it, like the Shadow Master's Fists of Fire, is one of many it picks from)
    attack_sid = next((s for i in range(1, 9) for s in ids if s in from_sum
                       and (t.skills.get(s) or {}).get("skill", "").strip() == mon.get(f"Skill{i}", "").strip()
                       and mon.get(f"Skill{i}", "").strip()), None)
    arow = t.skills.get(attack_sid) or {} if attack_sid is not None else {}
    alevel = ids.get(attack_sid, 0)
    ai = mon.get("AI", "").strip()
    is_shadow = attack_sid is None and ai in (HELD_OWNER_SKILLS, HELD_CLASS_SKILLS)
    # the buffs a Shadow casts on itself that its hits and its pace read: its Venom, its Burst of
    # Speed, at its own levels (Forge #415, D415.3)
    own_buffs: list[dict] = []
    aura_rate = st.get("attackrate", 0)
    if is_shadow:
        from . import shadows
        own_buffs = shadows.own_buffs(dm, mon, ids, st, plevel)
        for b in own_buffs:
            for x, v in b["gives"].items():
                st[x] = st.get(x, 0) + v
                st_src.append({"stat": x, "value": v, "from": f"its own {b['skill']} level {b['level']} (cast on "
                                                              "itself)"})
    # a ShadowMaster pet without an attack skill of its own (the Shadow Master) never makes a plain
    # Attack (D374.1): the number is the weapon hit its melee skills build on
    attack_name = f"{t.skill_name(attack_sid)} level {alevel}" if attack_sid is not None else \
        "weapon hit" if mon.get("AI", "").strip() == HELD_CLASS_SKILLS else "plain Attack"
    # its attack mode's own damage (MonStats; with noRatio as written): A1 unless its plain Attack
    # is listed with another mode (the Shadow Warrior's Skill7 Attack: A2)
    mode = "A1"
    if attack_sid is None:
        mode = next((mon.get(f"Sk{i}mode", "").strip().upper() for i in range(1, 9)
                     if mon.get(f"Skill{i}", "").strip().lower() == "attack"), "A1")
    elif arow.get("skill", "").strip() == mon.get("Skill1", "").strip():
        mode = mon.get("Sk1mode", "").strip().upper() or "A1"
    if mode not in ("A1", "A2"):
        mode = "A1"
    two_handed = len(hands) == 1 and all(_int(weapons[c].get("2handed")) == 1 for c in next(iter(hands.values())))
    shown = (dm.target or {}).get("difficulty") or "hell"
    th_flat = pcalc.tohit(attack_sid, alevel) if attack_sid is not None else 0
    by: dict[str, dict] = {}
    for d in DIFFICULTIES:
        suf = SUFFIX[d]
        own = (_int(mon.get(f"{mode}MinD{suf}")), _int(mon.get(f"{mode}MaxD{suf}")))
        if _int(mon.get("noRatio")) != 1:
            ratio = _int(_monlvl(t, plevel).get(f"L-DM{suf}"))
            own = (own[0] * ratio // 100, own[1] * ratio // 100)
        variants = []
        for loc, codes in hands.items():
            for c in codes:
                h = _weapon_range(weapons[c], two_handed, own, st, sum(x["value"] for x in of_type(c, MASTERY_DMG)))
                variants.append({"hand": loc, "code": c, "name": _item_name(t, c), **h})
        phys = [min(v["physical"][0] for v in variants), max(v["physical"][1] for v in variants)]
        els: dict[str, dict] = {}
        et = arow.get("EType", "").strip()
        el_name = {"ltng": "lightning", "fire": "fire", "cold": "cold", "mag": "magic"}.get(et)
        if attack_sid is not None and el_name and pcalc.elem_max(attack_sid, alevel):
            els[el_name] = {"min": pcalc.elem_min(attack_sid, alevel) >> 8, "max": pcalc.elem_max(attack_sid, alevel) >> 8}
        for el, smin, smax, mast in ELEMENT_STATS:
            if (st.get(smax, 0) << 8) < 8:
                continue
            cur = els.setdefault(el, {"min": 0, "max": 0})
            cur["min"], cur["max"] = cur["min"] + st.get(smin, 0), cur["max"] + max(st.get(smin, 0), st.get(smax, 0))
        for el, _smin, _smax, mast in ELEMENT_STATS:
            m = st.get(mast, 0)
            if m and el in els:
                els[el] = {"min": els[el]["min"] + _pct(els[el]["min"], m), "max": els[el]["max"] + _pct(els[el]["max"], m),
                           "mastery": m}
        if is_shadow:
            from . import shadows
            pois = shadows.poison(st)   # its own Venom on the weapon hit (D415.3)
            if pois:
                els["poison"] = pois
        # SUNITDMG_IsHitSuccessful, an attacker that is not a player: 5 x dexterity + its to-hit
        ar_base = _int(mon.get(f"{mode}TH{suf}")) + st.get("tohit", 0) + 5 * st.get("dexterity", 0)
        if fn not in NO_MONLVL_TOHIT:
            ar_base += _int(_monlvl(t, plevel).get(f"L-TH{suf}"))
        # its skill's to-hit is flat in a monster's roll, before item_tohit_percent (ProjectDiablo.dll 10305140):
        # a Shadow's (D900.2) and the Valkyrie's Valk Power Strike (D904.1)
        ar = ar_base + th_flat + _pct(ar_base + th_flat, st.get("item_tohit_percent", 0))
        now = [x for x in els.values() if not x.get("over_time")]   # poison is dealt over its length
        total = [phys[0] + sum(x["min"] for x in now), phys[1] + sum(x["max"] for x in now)]
        by[d] = {"physical": phys, "elements": els, "total": total, "attack_rating": ar, "variants": variants,
                 "own": own, "ar_base": ar_base}
    cur = by[shown]
    def qual(v: dict) -> str:
        q = gear[v["hand"]]["quality"].get(v["code"], 0)
        return QUALITY.get(q, str(q))
    quality = {qual(v) for v in cur["variants"]}
    rolled = any(q in RANDOM_AFFIXES for loc in gear for q in gear[loc]["quality"].values())
    tier = max(gear[loc]["level"] for loc in hands)
    for v in cur["variants"]:
        sources.append({"from": f"{v['name']} ({v['hand']}, Weapons.txt " + ("two-hand " if two_handed else "")
                                + f"damage; MonEquip.txt level {gear[v['hand']]['level']}+)",
                        "kind": "item", "value": f"{v['base'][0]}-{v['base'][1]}"})
    v0 = cur["variants"][0]
    for s in st_src:
        if s["stat"] in AURA_READS or s["stat"] in ("dexterity", "passive_critical_strike", "poisonmaxdam"):
            sources.append({"from": s["from"], "kind": "pet stat", "stat": s["stat"], "value": s["value"]})
    # the masteries it holds for the weapon in its hand (every base of a hand is of one type)
    codes = [v["code"] for v in cur["variants"]]
    mast = {k: of_type(codes[0], k) if all(of_type(c, k) == of_type(codes[0], k) for c in codes) else []
            for k in (MASTERY_DMG, MASTERY_CRIT, CRIT_MULT)}
    for k in (MASTERY_DMG, MASTERY_CRIT, CRIT_MULT):
        for x in mast[k]:
            sources.append({"from": x["from"], "kind": "pet stat", "stat": k, "value": x["value"]})
    # the held skills that change the number, for the note
    counted = {x["skill"]: x["level"] for k in mast for x in mast[k]}
    for s in st_src:
        if s.get("held") and s["stat"] in AURA_READS:
            m = re.match(r"its own (.+) level (\d+) ", s["from"])
            if m:
                counted[m.group(1)] = int(m.group(2))
    syn = []
    if attack_sid is not None:
        for n in dict.fromkeys(re.findall(r"skill\('([^']+)'", arow.get("EDmgSymPerCalc", ""))):
            try:
                x = calc.skill_id(n)
            except Exception:   # noqa: BLE001 - a synergy this table set does not have
                continue
            if x in ids and x not in from_sum and ids[x] > 0:
                counted[t.skill_name(x)] = ids[x]
                syn.append(t.skill_name(x))
    for el, x in cur["elements"].items():
        if x.get("over_time"):
            continue
        sources.append({"from": f"{attack_name}: its {el} damage (Skills.txt EMin/EMax + level brackets + synergies "
                                "at its own skill levels)", "kind": "skill", "value": f"{x['min']}-{x['max']}"})
    cid = _player_class(t, r)
    quick = [b for b in own_buffs if b["gives"].get("attackrate")]
    rate_from = " and ".join((["its auras"] if aura_rate else []) + [f"its own {b['skill']}" for b in quick]) \
        or "its auras"
    rate = _equipped_rate(t, mon, shown, cid, hands, attack_name, st.get("attackrate", 0),
                          one_skill=attack_sid is not None and ai == HELD_CLASS_SKILLS, rate_from=rate_from)
    if quick and "error" not in rate:
        # the pace when Fade (the same States.txt group) has replaced its Burst of Speed (D415.4)
        bare = _equipped_rate(t, mon, shown, cid, hands, attack_name, aura_rate)
        if "error" not in bare:
            rate["without"] = {"skill": quick[0]["skill"], "frames": bare["frames"], "per_second": bare["per_second"]}
    count = None
    if r.get("petmax", "").strip():
        try:
            count = calc.formula(sid, "petmax", level)
        except Exception:   # noqa: BLE001 - a formula this calc cannot read: the count is left out
            count = None
    random_pick = any(len(c) > 1 for c in hands.values())
    names = list(dict.fromkeys(v["name"] for v in cur["variants"]))
    held_w = f"{names[0]} {v0['base'][0]}-{v0['base'][1]}" if len(names) == 1 else "its claw"
    # the caveats first: the chat keeps only the start of a long note
    notes = [f"per {attack_name} of one {mname} in {shown.capitalize()}, "
             + (f"base items only: {AFFIXES_NOT_COUNTED}" if rolled
                else f"its items are {'/'.join(sorted(quality))}: no random affixes")]
    if attack_sid is None:
        notes.append(OTHER_SKILLS)
    else:
        notes.append(f"every attack is {t.skill_name(attack_sid)} (confirmed from game code: PD2 takes the plain "
                     "Attack out of its AI); the nova it releases is not counted")
    notes.append(f"physical: {held_w} x {100 + v0['percent']}% ({v0['str_bonus']}% of its strength "
                 f"{st.get('strength', 0)} + {v0['dex_bonus']}% of its dexterity {st.get('dexterity', 0)}, Weapons.txt "
                 "StrBonus/DexBonus"
                 + "".join(f", + {x['value']}% its own {x['skill']} level {x['level']}" for x in mast[MASTERY_DMG])
                 + ")")
    if held_rule:
        notes.append(f"it holds {held_rule} (game code)"
                     + ("; counted here: its own " + ", ".join(f"{n} {lv}" for n, lv in counted.items())
                        if counted else "; none of them changes this number")
                     + (f" ({' and '.join(syn)} as a synergy of its attack)" if syn else ""))
    if random_pick:
        notes.append(f"each hand gets one of its row's bases at random (MonEquip.txt): the range covers all "
                     f"{len(names)}")
    for loc in sorted(x for x in hands if gear[x].get("chance")):
        notes.append(f"its {loc} gets an item only when the roll picks one of that place's entries of its "
                     f"MonEquip.txt row ({round(100 * gear[loc]['chance'])}%, D707.15)")
    notes += [f"its level {plevel} ({plevel_from}); its items: {'/'.join(sorted(quality))}, item level {ilvl}",
              "the character's items, crits and pierce do not count",
              ("auras on it: " + ", ".join(f"{a['skill']} {a['level']} ({a['from']})" for a in on_pet)) if on_pet
              else "no aura on it (a spirit, the mercenary's, the party's or your own would count)"]
    notes += aura_notes
    if count:
        notes.append(f"up to {count} at once (Skills.txt petmax)")
    e = {"skill": name, "level": level, "kind": "summon", "summoned": mname, "monster_id": mid,
         "difficulty": shown, "pet_level": plevel,
         "physical": list(cur["physical"]), "elements": {k: dict(v) for k, v in cur["elements"].items()},
         "total": list(cur["total"]), "attack_rating": cur["attack_rating"],
         "by_difficulty": {d: {"total": v["total"], "attack_rating": v["attack_rating"]} for d, v in by.items()},
         "attack_rate": rate, "sources": sources,
         "pierce_own": {k: st[s] for k, s in PIERCE_STATS.items() if st.get(s)},
         "equipment": {"item_level": ilvl, "skill_level_tier": tier, "affixes_counted": False,
                       "weapons": [{"hand": v["hand"], "code": v["code"], "name": v["name"], "base": v["base"],
                                    "quality": qual(v),
                                    "physical": v["physical"]} for v in cur["variants"]],
                       "other": sorted(loc for loc in gear if loc not in hands)},
         "attack": attack_name}
    if given:
        e["pet_skills"] = dict(given)
    if counted:
        e["held_skills"] = dict(counted)
    if count:
        e["count"] = count
    if on_pet:
        e["auras"] = on_pet
    ds = st.get("item_deadlystrike", 0)
    if ds > 0:   # from its auras, as on every other summon (D346.1)
        from .damage import DS_CAP, DS_HARD_CAP, DS_MULT
        cap = min(DS_CAP + st.get("item_maxdeadlystrike", 0), DS_HARD_CAP)
        e["deadly_strike"] = {"chance": min(ds, cap), "uncapped": ds, "cap": cap, "multiplier": DS_MULT,
                              "from": "item_deadlystrike from its auras: the physical part x1.5 (PD2's deadly "
                                      "strike, as for a character), apart from its own critical hits"}
    # PD2's critical strike (10304720 / 10304800, any attacker; D374.3): passive_critical_strike + the
    # held mastery's critical strike, at most 75% of its hits, physical x (200 + item_crit_multiplier)%.
    # The 75: ProjectDiablo.dll cuts the chance of every source together at 1030477C, inside the roll
    # 10304720, before it is rolled against rand(100) (D376.1, pinned by D399.1); CS_CAP, as a character's
    cs_skill, cs_mast = st.get("passive_critical_strike", 0), sum(x["value"] for x in mast[MASTERY_CRIT])
    cs = min(cs_skill + cs_mast, CS_CAP)
    if cs > 0:
        cm = st.get(CRIT_MULT, 0) + sum(x["value"] for x in mast[CRIT_MULT])
        parts = (["its own Critical Strike"] if cs_skill > 0 else []) \
            + [f"its own {x['skill']} level {x['level']}" for x in mast[MASTERY_CRIT]]
        e["critical_strike"] = {"chance": cs, "multiplier": CS_MULT + cm,
                                "from": " + ".join(parts) + " (physical part only)"
                                        + (f"; x{(CS_MULT + cm) / 100:g} with its own "
                                           + ", ".join(x["skill"] for x in mast[CRIT_MULT]) if mast[CRIT_MULT] else "")}
    crit = _int(mon.get("Crit"))
    if crit:
        e["crit"] = {"chance": crit, "multiplier": 200,
                     "from": "MonStats.txt Crit: every part of the hit x2 (D2MOO D2GAME_MONSTER_ApplyCriticalDamage)"}
    if is_shadow:
        # the skills it copies or picks, with the Shadow as the attacker (Forge #372, D372.1); what it
        # lays and what it casts on itself (Forge #415, D415.1 to D415.4)
        from . import shadows
        from .tables import CLASSES
        sk = shadows.skill_hits(dm, mon, st=st, typed=typed, ids=ids, hands=hands, gear=gear, by=by, shown=shown,
                                plevel=plevel, cls=CLASSES[cid] if cid is not None else None, buffs=own_buffs)
        e["skill_hits"], e["skills_from"], e["skills_pace"] = sk["skills"], sk["which"], sk["pace"]
        # its plain Attack's to-hit before item_tohit_percent, for the held charges' flat to-hit (D900.1)
        e["to_hit"] = {"flat_by_difficulty": {d: v["ar_base"] + th_flat for d, v in by.items()},
                       "item_pct": st.get("item_tohit_percent", 0)}
        if sk["left_out"]:
            e["skills_left_out"] = sk["left_out"]
        if "buttons" in sk:
            e["buttons"] = sk["buttons"]
        if sk.get("use"):   # the Shadow Warrior's turns by those buttons (Forge #416, D416.1)
            e["button_use"] = sk["use"]
        if sk.get("laid"):
            e["skills_laid"] = sk["laid"]
        notes[1] = shadows.note(ai, sk)
        if own_buffs:
            e["own_buffs"] = [{**{k: b[k] for k in ("skill", "level", "gives", "seconds")},
                               **({"instead_of": b["instead_of"]} if b["instead_of"] else {})} for b in own_buffs]
            notes.insert(2, shadows.buffs_note(ai, own_buffs))
    e["note"] = "; ".join(notes)
    with_crits(e)
    return e
