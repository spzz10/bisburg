"""Fight cards: what each endgame fight needs, worked out from the tables (Forge card #468, D468.1).

One card per endgame fight: Diablo Clone, Uber Tristram, the three Pandemonium bosses, Rathma, the Uber
Ancients, Lucion (the uber fights drops.DEATH_SCRIPTS knows), and every map and dungeon boss of
drops.MAP_BOSSES. A card gives, per monster of the fight and per difficulty (Hell by default):
  * each attack mode's damage (MonStats A1/A2/S1 *MinD/MaxD and El1-3 by their El*Mode) at the monster's
    level, and each skill's damage (Skill1-8 at Sk*lvl + DifficultyLevels MonsterSkillBonus) from its
    Skills.txt row and the missiles it fires,
  * the damage types it deals (monster_info's own `damage`, D457.1, so the card and the #458 review judge
    by the same list), which resistances and maximum resistances count, and the curses it casts,
  * with a character's sheet: what that character takes per hit of each of them,
  * what the tables do not show (`not_covered`): PD2's own code is named there, never guessed.

The rules (ThePhrozenKeep/D2MOO; fetched 2026-11-22 for this card):
  * monster skill level: D2Game/src/MONSTER/Monster.cpp, the monster init: a Skill1-8 with Sk*lvl > 0 is
    given at Sk*lvl + DifficultyLevels.txt MonsterSkillBonus (MONSTER_GetPlayerCountBonus reads
    dwMonsterSkillBonus); a Sk*lvl of 0 gives the monster no such skill.
  * attack damage: D2Common/src/DataTbls/MonsterTbls.cpp DATATBLS_CalculateMonsterStatsByLevel: A1/A2/S1
    *MinD/MaxD and El1-3 MinD/MaxD x MonLvl L-DM at the monster's level / 100; noRatio monsters keep the
    MonStats physical values (monsters._scaled does the same) and deal no El damage, and a frze element sets
    nothing (D2Common 6FDA4A00, D2Game 6FC97240 read by card #663, entry
    monster-attack-mode-damage-from-monstats-and-monlvl; D655.6).
  * skill and missile damage: D2Common/src/D2Skills.cpp SKILLS_GetMin/MaxElemDamage, GetMin/MaxPhysDamage,
    D2Common/src/Units/Missile.cpp MISSILE_GetMin/MaxElemDamage, GetMin/MaxDamage: base + level brackets,
    the SymPerCalc percent, << HitShift (skillinfo.SkillCalc, D216). Monster skill damage gets no MonLvl
    ratio. Poison is per frame over its length: shown as the total over that length, (256ths x frames) >> 8
    as skillinfo's poison lines (PK: EMin x ELen / 256).
  * one number per hit (Forge card #492, D492.1; D2MOO fetched 2026-11-22): a missile's hit is
    D2Common/src/Units/Missile.cpp MISSILE_CalculateDamageData: the row of the skill its Skill column
    names (MissileSkill: the casting skill's) with that skill's SrcDam, else the missile's own damage with
    its SrcDamage; never both. SrcDam adds src x the attack mode's damage / 128 (MonsterMode.cpp
    MONSTERMODE_UpdateModeAttackStats: the A1, A2 or S1 damage and that mode's El* as stats) and scales
    every element by src / 128. The srvdofuncs this card adds up are MISSILE_FUNCS, ROW_FUNCS and
    MELEE_FUNCS below, and (Forge card #510, D510.1) STRIKE_FUNCS and STATE_FUNCS, whose missiles that deal
    different damage are followed one by one through their own code (Forge card #561, D561.1: each hit its
    number, the others under "also"); any other keeps its sources apart (`not_added`). MonStats El poison is 10 x MinD a
    frame for 2 x Dur frames (_EL_POISON). The sum over the types is the hit's `total`.
  * what the player takes: D2Game/src/UNIT/SUnitDmg.cpp: physical minus "damage reduced by" (flat), then
    damageresist % capped at 50; fire, lightning, cold and magic minus "magic damage reduced by" (flat),
    then the resistance clamped to -100 .. min(75 + its maximum bonus, 90) (PD2's resist pass caps a player
    at 90, stock 95: brain entry resist-pass-pd2-resistance-caps-and-rathma-clones, Forge card #655, D655.1),
    the difficulty's ResistPenalty added to fire, lightning, cold and poison but not to magic; poison takes
    no flat reduction. Absorb is
    taken after that and is not counted here. A missile that touches you with a Missiles.txt DamageRate scales
    both flat reductions by DamageRate / 1024 (Forge card #604, D604.1; PD2 keeps the stock rule); a blast
    does not, and the sources listed apart keep the full reduction.
"""

from __future__ import annotations

from ..skillinfo import FRAMES_PER_SECOND, SkillCalc, Unevaluable
from ..tables import Tables
from . import drops
from . import monsters as mo
from .brain_values import VALUES as _BRAIN
from .common import DIFF_SUFFIX, DIFFICULTIES, difficulty_index, norm, num


def _brain(entry: str, name: str):
    """Value `name` of PD2 brain entry `entry` (Forge card #658, D658.1): the entries' `values`, which
    `python3 -m brain.values` writes into brain_values.py, since the save host and bisburg.com get no brain/."""
    return _BRAIN[entry][name]


def _brain_all(name: str) -> frozenset:
    """Value `name` (a list) of every entry that has it, joined (D658.3): the slots the brain says are of one kind."""
    return frozenset(x for v in _BRAIN.values() for x in v.get(name, ()))


_RESIST_PASS = "resist-pass-pd2-resistance-caps-and-rathma-clones"
ELEMENTS = ("fire", "cold", "lightning", "poison")    # the resistances the penalty applies to (minmax.RESISTS order)
PHYS_DR_CAP = _brain(_RESIST_PASS, "player_damage_resist_cap")    # damageresist on a player, at most 50
BASE_MAX_RES = _brain(_RESIST_PASS, "player_base_max_resist")     # PD2's resist pass: min(75 + max bonus, 90)
HARD_MAX_RES = _brain(_RESIST_PASS, "player_hard_max_resist")
RESIST_STATS = ("fireresist", "lightresist", "coldresist", "poisonresist")   # ItemStatCost (a curse's aurastat)
MAX_SOURCES = 6                                        # damage sources listed per skill
# MonStats El poison as MONSTERMODE_UpdateModeAttackStats sets it: poisonmindam/maxdam 10 x El*MinD/MaxD
# (256ths of a point a frame), poisonlength 2 x El*Dur frames; SUnitDmg.cpp SUNITDMG_ApplyPoisonDamage
# takes that much life a frame for that long, so one hit's poison is 10 x MinD x 2 x Dur >> 8 in all.
_ATTACK_MODE = "monster-attack-mode-damage-from-monstats-and-monlvl"
_EL_POISON = (_brain(_ATTACK_MODE, "el_poison_rate_x"), _brain(_ATTACK_MODE, "el_poison_length_x"))

# How a skill's srvdofunc (D2Game/src/SKILLS, gpSkillSrvDoFnTable; stock 1-152, 153 and up are nullptr
# there, so PD2's own) brings its damage to the target, as far as this card adds it up (D492.1). D658.3: each set
# is the slots the brain's entries give that kind in their values (`_brain_all`), so an entry decides it.
MISSILE_FUNCS = _brain_all("missile_srvdofuncs")
#   0, 8, 10, 17, 22, 24, 26, 28, 29, 41, 43, 73, 88, 95, 99, 101, 118, 123, 139, 143, 152 in S14's build.
#   118 and 143 are PD2's own in the game (D562.1, PD2_MISSILE_FUNCS below, which is looked up first); PD2's
#   139 fires the progressive missile, srvmissilea for a skill without charges, as stock's does.
#   each hit is one missile's: MISSILE_CalculateDamageData (D2Common Missile.cpp). 0: only the generic
#   srvmissile, one missile a cast (Skills.cpp, after the srvdofunc). 22: a ring of 64 (SKILLS_CreateMissileRing).
ROW_FUNCS = {**{n: False for n in _brain_all("row_srvdofuncs")},
             **{n: True for n in _brain_all("row_and_physical_srvdofuncs")}}    # 51 and 103 True; 66, 81, 100
#   the skill's own row on the target, no attack in it: D2GAME_RollElementalDamage (and, True, the
#   physical too, D2GAME_RollPhysicalDamage); 66/81 are auras, a hit a pulse.
_CHARGE = "stock-srvdofuncs-67-76-attack-with-calc1-percent-and-the-row"
MELEE_FUNCS = _brain_all("melee_srvdofuncs")      # 67, 76
#   the row's elemental damage and the attack x (100 + calc1, at least -90) %: SUNITDMG_AllocCombat with SrcDam
#   (0 is 128), and SUNITDMG_FillDamageValues scales the sum by SrcDam/128 (D2Game 6FCB9D20, 6FC48BE0; brain
#   stock-srvdofuncs-67-76-attack-with-calc1-percent-and-the-row, D655.8).
CHARGE_FUNC = _brain(_CHARGE, "charge_srvdofunc")                                 # 67
CHARGE_MODES = {int(k): v for k, v in _brain(_CHARGE, "charge_modes").items()}      # 73 S1, 211 and 436 A2
#   67 sets the attack stats of a mode again before its hit (6FC97240): A1, these classes the mode given.
LIGHTNING_STRIKE_FUNC = _brain("stock-srvdofunc-14-lightning-strike-lands-its-strike-then-a-bolt", "srvdofunc")
LIGHTNING_STRIKE_STARTS = {_brain("power-and-lightning-strike-start-pd2", "srvstfunc")}    # 10
#   14 first lands the combat its srvstfunc made, then one srvmissilea from the struck unit to the next unit
#   (D2Game 6FC6CE10, brain stock-srvdofunc-14-lightning-strike-lands-its-strike-then-a-bolt). PD2's srvstfunc
#   10 (103B5E40, brain power-and-lightning-strike-start-pd2) makes it: the attack at SrcDam (0 is 128) and a
#   roll of the row's elemental damage, no calc1 %, no conversion (D655.8).
NO_DAMAGE_FUNCS = _brain_all("no_damage_srvdofuncs")   # 18, SKILLS_SrvDo018_DefensiveBuff: a buff on the caster
STOCK_FUNCS = _brain("stock-srvdofunc-table-ends-at-152", "last_stock_srvdofunc")   # the stock table's last, 152
# Forge card #821 (D821.1, from D809.1): PD2's srvdofunc 173 (PoisonEggSpawn, ProjectDiablo 103B3590) runs the stock
# nova, then the stock Maggot Egg spawn; its ring's damage is the missile's Skill column row (Poison Nova), never
# PoisonEggSpawn's own (102FE740). The card adds it up as the stock function it runs (brain
# pd2-srvdofunc-173-poison-egg-nova-and-maggot-egg; the Maggot Egg spawn after it deals nothing).
STOCK_AS = {v["srvdofunc"]: v["runs_stock_srvdofunc"] for v in _BRAIN.values() if "runs_stock_srvdofunc" in v}   # 173: 22
PER_CAST = {0: "one missile a cast",
            22: f"{_brain('stock-srvdofunc-22-nova-ring-of-64', 'ring_missiles')} missiles in a ring"}
# How many hits a cast can land (Forge card #695, D695.1-D695.4), from the read stock entries:
_NOVA = "stock-srvdofunc-22-nova-ring-of-64"
_MANY = "stock-srvdofunc-41-43-99-many-missiles-a-cast"
_LAYS = "stock-srvdofunc-24-28-123-a-missile-that-lays-the-hits"
_STREAM = "stock-srvdofunc-95-152-missile-stream-while-the-state-lasts"
_BOLTS = "stock-srvdofuncs-10-17-26-88-101-bolts-at-the-target"
RING_MISSILES = _brain(_NOVA, "ring_missiles")                 # 64
SLOW_RING_VEL = _brain(_NOVA, "slow_ring_vel_max")             # 12: a ring this slow may hit twice (D749.3)
RING_VEL_LEV_DIV = _brain(_NOVA, "vel_lev_divisor")             # 8: Vel + VelLev x level / 8 (D2Common #11169)
RING_SPEED_CALC = _brain(_NOVA, "ring_speed_calc")              # "calc3": PD2's site (nova-ring-speed-adds-calc3)
# Forge card #766 (D766.1-D766.3), from card #749's reads (D749.1-D749.4):
_EVERY = "missile-without-nexthit-or-lastcollide-hits-every-frame"
_SLOW = "nexthit-block-ends-after-nextdelay-frames-slow-ring-can-hit-twice"
_POISON = "monster-poison-one-per-target-equal-or-higher-rate-restarts-it"
EVERY_FRAME_DOS = frozenset(_brain(_EVERY, "every_frame_dos"))    # 1, 5: no NextHit or LastCollide, a hit a frame
SLOW_RING_HITS = _brain(_SLOW, "slow_ring_max_hits")             # 2: a slow ring hits a 3-deep unit at most twice
SLOW_RING_DELAY = _brain(_SLOW, "slow_ring_next_delay")          # 4: the NextDelay D749.3 worked the edge out for
MONSTER_POISON_ADDS_UP = _brain(_POISON, "monster_poison_adds_up")   # False: a new hit restarts the poison
# Forge card #786 (D786.1), from D781.3 and D787.2: a moving every-frame missile hits a size-2 player on each frame it
# ends in a new subtile of his shape; {Size: {"vel", "hits": [lo, hi]}}, worked out on a straight line at that Vel
MOVING_HITS = _brain("moving-missile-tests-units-only-on-entering-a-subtile", "player_hits_a_missile")
STREAM_FUNCS = frozenset(_brain(_STREAM, "missile_srvdofuncs"))   # 95 Inferno, 152 Diablo's lightning
PRIME_DIRS = _brain(_MANY, "prime_nova_directions")            # 16 (6FCD52A0)
PRIME_FIRST_STEP = _brain(_MANY, "prime_nova_first_step")      # 2: the first ring takes every other direction
SHARD_PARAM_DO = _brain(_LAYS, "shard_param_do")               # 8: radius and interval from the center's Params
SHARD_CALC_DOS = frozenset(_brain(_LAYS, "shard_calc_dos"))    # 10, 25: from the skill's calc1 and calc2
SHARD_MIN_EVERY = _brain(_LAYS, "shard_min_every")             # 3
SHARD_MIN_LEVEL_RADIUS = _brain(_LAYS, "shard_min_level_radius")   # 2
WALL_MAKERS = _brain(_LAYS, "wall_makers")                     # 2
CHAIN_FUNC = _brain(_BOLTS, "chain_srvdofunc")                 # 26
# Forge card #510, D510.1 (D2MOO 2d432281; PD2 build d966904eb5022c2e for slots 23, 150 and srvstfunc 37, 68):
_STRIKES = _brain_all("strike_srvdofuncs")        # stock 2, 109, 121, 150; PD2's 158, 162
STRIKE_FUNCS = frozenset(n for n in _STRIKES if n <= STOCK_FUNCS)
#   a melee strike whose damage is SUNITDMG_AllocCombat's (src 128): 2 lands the combat its srvstfunc made
#   (BASH_STARTS), 109 SKILLS_RollMonFrenzyDamage, 121 SKILLS_SrvDo121_Rabies' bite, 150 Smite's monster branch.
BASH_STARTS = _brain_all("bash_srvstfuncs")   # 32 SKILLS_SrvSt32_..._Bash; PD2's 68 (103B6700) runs stock slot 32
STATE_FUNCS = _brain_all("state_srvdofuncs")  # 23, 124: a state on the caster whose missiles or pulses do the hitting
PULSE_FUNCS = {int(k): v for k, v in              # States.txt srvactivefunc that 124's timed event runs: 145 row,
               _brain("armageddon-and-hurricane-pulses", "pulse_srvactivefuncs").items()}   # 146 missile
BLAZE_STATE = _brain("missile-blaze-ignite-burst-and-ground-fire", "trail_state")
#   MONSTERMODE_UpdateWalk lays srvmissilea a step only under state 13 (blaze)
NO_ATTACK_HITFLAG = _brain("hit-flag-2-adds-no-attack", "no_attack_hitflag")
#   DAMAGEHITFLAG_2: SUNITDMG_AllocCombat skips SUNITDMG_FillDamageValues (no attack)
# Forge card #561, D561.1: a state skill whose missiles deal different damage is followed missile by missile
# through each one's own server functions (D2MOO MissMode.cpp; PD2 build d966904eb5022c2e fills none of these
# slots and only wraps the damage fill of 9 and 56, keeping its values: brain missile-armageddon-control-blast,
# missile-blaze-ignite-burst-and-ground-fire, missile-hit-5-ring-of-hit-missiles). Any other function: the
# walk of D492.1.
# D658.3: FOLLOWED_DOS, FOLLOWED_HITS and TOUCH_HITS name the functions _follow has code for, so they stay here.
FOLLOWED_DOS = {1, 5, 6}   # pSrvDoFunc: 1 basic, 5 fire on the ground, 6 lays SubMissile1 a step it moves
FOLLOWED_HITS = {0, 5, 9, 56, 61}   # pSrvHitFunc: 0 none, 5 ring, 9 burst + fire disk, 56 blast, 61 PD2's state
BLAST_HITS = _brain_all("blast_hit_funcs")   # 9, 56: their own damage is a blast through the area callback 6FCC1210: no DamageRate (D604.1)
TOUCH_HITS = {0, 61}       # the hit functions whose touch of a unit was read: the damage step runs (result 2)
RING_DIRS = _brain("missile-hit-5-ring-of-hit-missiles", "ring_directions")   # 64; MISSMODE_SrvHit05_CreateRadialSubmissiles: one missile every max(sHitPar1, 1) of 64
# Forge card #511, D511.1: PD2's own srvdofuncs read in ProjectDiablo.dll (build d966904eb5022c2e, brain
# entries pd2-srvdofunc-*). The missiles each fires (Skills.cpp fires srvmissile after any srvdofunc too),
# walked as D492.1 says, and how many come a cast: (columns, the calc that counts them, the line's words).
_P161 = "pd2-srvdofunc-161-desecrate-summons-and-ring"


def _fires(entry: str, words: str) -> tuple[int, tuple]:
    """(slot, (columns, the calc that counts them, words)) of a PD2 srvdofunc that fires missiles: the slot,
    columns and calc are the entry's values (D658.3), the words the card's."""
    v = _BRAIN[entry]
    return v["srvdofunc"], (tuple(v["missile_columns"]), v.get("count_calc"), words)


PD2_MISSILE_FUNCS = dict((
    _fires("pd2-srvdofunc-159-ring-of-calc2-missiles", "a ring of {n} missiles around it, one hits you"),  # 103B1D70
    _fires(_P161, f"{_brain(_P161, 'ring_missiles')} missiles in a ring from the target's spot; it also summons "
           "{n} monsters of the level as corpses, each hidden 400 frames later if still unused"),
    # 103B2010; the hiding: 1036C740 (D1035.5)
    _fires("pd2-srvdofunc-166-diablo-walls-all-wavy",
           "{n} missiles toward the target, each on its own wavy path"),                          # 103B2A40
    _fires("pd2-srvdofunc-184-lucion-nova-ring-with-gaps", "a ring of 64 with up to 5 gaps of 6; srvmissileb "
           "instead in its AI's phase 8"),                                                        # 103B5180
    _fires("pd2-srvdofunc-185-lucion-dash", "srvmissilec each step of the dash, a ring of calc2 srvmissileb "
           "where it lands"),                                                                     # 103B5320
    _fires("pd2-srvdofunc-186-lucion-punish-circle", "{n} missiles on a circle around the target's spot"),  # 103B5740
    _fires("pd2-srvdofunc-188-one-missile-at-offset", "one missile a cast"),                      # 103B5A30
    _fires("teleport-pd2-level-rules-and-teleport-debuff", "{n} missiles around the spot it teleports from"),
    # Forge card #562, D562.1: PD2's own functions in two stock slots; each missile's damage is stock.
    _fires("twister-tornado-shorten-gust-cooldown", "{n} missiles in a spread"),                  # 103B0AC0
    _fires("pd2-srvdofunc-143-ring-from-the-caster", "a ring of {n} missiles curving out from around the caster "
           "(Lucion's control unit, MonStats row 1113: a random spot of his arena)"),             # 103B0E60
))
# calc1 is the step through the 64 directions of the stock ring (6FCB3D60), not a count: 143
RING_STEP_FUNCS = {v["srvdofunc"] for v in _BRAIN.values() if v.get("count_is_ring_step")}
PD2_NOVA_SUMMONS = {_brain(_P161, "srvdofunc"): _brain(_P161, "summon_count_calc")}   # Desecrate's: calc1 (103B20DF)
PD2_STRIKE_FUNCS = frozenset(n for n in _STRIKES if n > STOCK_FUNCS)   # 158 Bash (103B1C80), 162 Joust (103B2250)
# PD2's own srvdofuncs read whose hit this card does not add up, and why (D511.1).
PD2_APART = {
    164: "a strike, then a ring of clouds that carry the strike's poison as stats (1036E570): not worked out",
    170: "a charge-up attack: each charge casts another srvdofunc (brain charge-up-builds-a-shared-stage)",
    178: "a kick (brain dragon-flight-stock-kick-formula), not worked out on the card",
}
# Forge card #585, D585.1: PD2's Double Throw (154, 103B1600; brain double-throw-missile-by-weapon-missile-type,
# double-throw-axe-hit-9-touch-blast-and-ground). A monster throws the MonStats Miss column of the mode its first
# skill slot that holds the skill casts it in (10371CF0); the missile gets calc1 as damagepercent (stat 25) and
# calc2 in its data +0x28, which only hit function 30 (the player's doublethrow missiles) reads.
DOUBLE_THROW_FUNC = _brain("double-throw-missile-by-weapon-missile-type", "srvdofunc")   # 154
THROW_MISS_COLS = {"A1": "MissA1", "A2": "MissA2", "SC": "MissC", "S1": "MissS1", "S2": "MissS2",
                   "S3": "MissS3", "S4": "MissS4", "SQ": "MissSQ"}
# MISSMODE_GetDamageValue (D2Game 6FC5A280): the one element of the missile's EType (none: physical, with its
# damagepercent when there is a defender, at least -90), switched on D2Common #10557.
VALUE_ETYPES = {"": "physical", "fire": "fire", "ltng": "lightning", "mag": "magic", "cold": "cold",
                "pois": "poison"}
MIN_DAMAGE_PCT = _brain("strike-damage-percent-at-least-minus-90", "min_damage_pct")   # -90
# 155, PD2's Teleport (brain teleport-pd2-level-rules-and-teleport-debuff, D511.3): a move, and calc2 srvmissilea
# around the spot it left when srvmissilea is set; without it the skill deals no damage and leaves the card.
TELEPORT_FUNC = _brain("teleport-pd2-level-rules-and-teleport-debuff", "srvdofunc")                # 155
CRIT_CAP = _brain("pd2-srvdofunc-162-joust-strike-and-crit", "crit_cap")
#   162: passive_critical_strike + calc2, at most 100, for the strike (103B230E)
# Missiles.txt pSrvDmgFunc that change a hit's damage (D2Game's table 6FD2DB68, MISSMODE_SrvDmg01-14: 1
# physical reduction, 5 and 13 Blessed Hammer, 11 Rabies' poison, 12 Lightning Javelin); above 14 is PD2's
# own (its start-up fills 15-19). The others (2-4, 6-10) leave the numbers alone, and so does 14, which only
# rolls a knockback (D743.1): its missiles' hits are added up like any other's (owner 2026-11-23, D743.6).
_DMG_FUNCS = "missile-damage-functions-that-change-a-hit"
DMG_FUNCS_CHANGE = frozenset(_brain(_DMG_FUNCS, "changing_dmg_funcs"))   # 1, 5, 11, 12, 13
STOCK_DMG_FUNCS = _brain(_DMG_FUNCS, "last_stock_dmg_func")              # 14
# PD2's srvdofunc 8, the fan of missiles (103AE9A0): calc4 is added to each missile's damagepercent (D743.6)
_FAN = "multishot-missile-fan-calc4-damage"
FAN_FUNC, = _brain(_FAN, "missile_srvdofuncs")                          # 8
FAN_PCT_CALC = _brain(_FAN, "damage_pct_calc")                           # calc4

# The uber fights, by drops.DEATH_SCRIPTS class id (the MonStats rows whose death scripts PD2's code runs;
# D302.1). The groups are the fights as their death scripts tie them: _TRIST's three bosses, the four
# Rathma rows (the two clones 935 and 936 share each hit, brain resist-pass-pd2-resistance-caps-and-rathma-
# clones; D655.2), the three Uber Ancients.
UBER_FIGHTS = (
    ("dclone", "Diablo Clone", "the Diablo Clone event", (789,)),
    ("uber-tristram", "Uber Tristram", "the Pandemonium Finale (cube.py: its portal)", (704, 705, 709)),
    ("lilith", "Lilith", "a Pandemonium key fight", (707,)),
    ("uber-duriel", "Uber Duriel", "a Pandemonium key fight", (708,)),
    ("uber-izual", "Uber Izual", "a Pandemonium key fight", (706,)),
    ("rathma", "Rathma", "Rathma's fight (drops.py: Necropolis Jungle)", (933, 934, 935, 936)),
    ("uber-ancients", "Uber Ancients", "the Uber Ancients' arena (UberAncients keys)", (989, 990, 991)),
    ("lucion", "Lucion", "Lucion's fight (drops.py: Lucion Arena)", (1112,)),
)
# The five act bosses (Forge card #1452, D1452.1), act I to V: (fight key, MonStats Id). Their cards are
# monster_card's like any other monster's; the super uniques are left out (their unique bonuses are not read).
ACT_BOSSES = (("andariel", "andariel"), ("duriel", "duriel"), ("mephisto", "mephisto"), ("diablo", "diablo"),
              ("baal", "baalcrab"))
ACT_WHERE = "act boss"
ACT_PLACES = ("the act I boss", "the act II boss", "the act III boss", "the act IV boss", "the act V boss")
MAP_TIERS = {"a": "tier 1 map boss", "b": "tier 2 map boss", "c": "tier 3 map boss",
             "d": "dungeon final boss", "e": "dungeon first boss", "f": "unique map boss"}

# uber_difficulty (Forge card #493, D493.1; ProjectDiablo.dll of build d966904eb5022c2e, brain entry
# uber-difficulty-scales-uber-monsters). 1038335A copies the uber_difficulty stat (ItemStatCost 185) of the
# item that opened UberDiabloLvl, Necropolis Jungle or Lucion Arena into pGame+0x2629, and 1038334E the
# number of players its portal took in together (1038A6F0) into pGame+0x2628. The spawn wrapper 10371CA0
# calls 10371AE0 for every monster: in a map area (1037C580), not yet in state 241 (uberscaling), with its
# class in UBER_SCALED, 103811D0 then sets its maximum life (stat 7; the stock stat callback keeps life full,
# D2MOO ItemMode.cpp) and adds a stat list: item_allskills 4u (D2MOO D2Skills.cpp
# SKILLS_GetBonusSkillLevel adds it to every skill of any unit), and for UBER_BOSSES the absorbs and the
# rest of UBER_BOSS_STATS. u = uber_difficulty, p = the other players its portal took in.
# The numbers are the entry's `values` (D658.1).
_UBER = "uber-difficulty-scales-uber-monsters"
UBER_SCALED = frozenset(_brain(_UBER, "scaled_classes"))   # class ids (MonStats rows, D1257.1): Diablo Clone, his
#   skeletons and souls, Rathma's fight, Lucion's fight (the set at 105DEF0C, filled at 101AA480)
UBER_BOSSES = frozenset(_brain(_UBER, "boss_classes"))     # the set at 105DEEC4 (filled at 101AA540)
UBER_SKILLS = _brain(_UBER, "all_skills_per_u")            # item_allskills 4u (stat 127)
UBER_LIFE_U0 = tuple(_brain(_UBER, "life_at_u0"))          # u 0: life x 3 / 2 (_alldiv, 64 bits)
UBER_LIFE_X = (_brain(_UBER, "life_multiplier_boss"),      # u 1 or more: x 4 (UBER_BOSSES), x 3 (the others)
               _brain(_UBER, "life_multiplier_other"))
UBER_LIFE_STEP = _brain(_UBER, "life_step_pct")    # then + u x (that, as a signed 32-bit number) x 20.0 / 100
INT_MAX = _brain(_UBER, "life_clamp")              # the sum is clamped to 0x7FFFFFFF (103812E9-1038132F)
# UBER_BOSSES only: {stat: (per u, per other player)}; ItemStatCost names (stat id at 1038134C-103813C6).
UBER_BOSS_STATS = {k: tuple(v) for k, v in _brain(_UBER, "boss_stats").items()}
ABSORB_NAMES = {"item_absorbfire_percent": "fire", "item_absorblight_percent": "lightning",
                "item_absorbcold_percent": "cold", "item_absorbmagic_percent": "magic"}
UBER_LEVELS = "UberDiabloLvl, Necropolis Jungle and Lucion Arena"
UBER_NOT_COVERED = (
    "uber_difficulty's life, skill levels and absorbs are counted (D493.1); not counted: what it does to the "
    "fight's own AI (shorter waits between actions, Diablo Clone's skill choice, the trapped souls' aim, "
    f"Lucion's phases coming at more life left) and the absorbs' cap ({_brain(_RESIST_PASS, 'absorb_cap_pct')}% "
    "in PD2's code as in the stock game's SUnitDmg.cpp; D743.7). Lucion's fight does not raise uber_difficulty as it goes; a map event's Invader "
    "Portal does (to at most 3, after its waves 1, 3 and 5; D555.1).")

NOT_COVERED = (
    "PD2's own code beyond the tables is not in these numbers: a map's mods (ProjectDiablo.dll, D304.1: "
    "map_mon_*mindam adds an element to every hit, map_mon_phys_as_extra_* turns physical into an element, "
    "skirmish mode +40/+20 masteries) and boss mods.",
    "Per hit is as the stock game's code adds it up (D2MOO, D492.1): a missile hits with the row of the "
    "skill it names or with its own, never both, plus its SrcDam share of the attack; a nova's 64 missiles "
    "hit you once. A skill whose srvdofunc is PD2's own or was not read keeps its sources listed apart "
    "(`not_added`). No PD2 change of a monster skill's damage was traced (D457.1).",
    "Not counted for the character: block, avoid, absorb, life and mana leech, curses on him, the "
    "mercenary and party auras unless the sheet already has them.",
)


# ---- the list of fights --------------------------------------------------------

def _row(t: Tables, mid: str) -> dict | None:
    return mo._monstats(t).get((mid or "").strip().lower())


def fights(t: Tables) -> list[dict]:
    """Every fight a card is made for: {key, name, where, ids}, the uber fights first."""
    out = []
    for key, name, where, cids in UBER_FIGHTS:
        ids = [drops.DEATH_SCRIPTS[c]["id"] for c in cids if c in drops.DEATH_SCRIPTS]
        ids = [i for i in ids if _row(t, i) is not None]
        if ids:
            out.append({"key": key, "name": name, "where": where, "ids": ids})
    for (key, mid), where in zip(ACT_BOSSES, ACT_PLACES):
        r = _row(t, mid)
        if r is not None:
            out.append({"key": key, "name": mo._mon_name(t, r), "where": where, "ids": [mid], "act": True})
    for tier, rows in drops.MAP_BOSSES.items():
        for _cid, mid in rows:
            r = _row(t, mid)
            if r is None:
                continue
            out.append({"key": mid.lower(), "name": mo._mon_name(t, r), "where": MAP_TIERS[tier], "ids": [mid]})
    return out


def find_fight(t: Tables, query: str) -> dict | None:
    """The fight whose key, name or one of whose monsters (its MonStats Id or table name) is `query`."""
    q = norm(query)
    if not q:
        return None
    fs = fights(t)
    for f in fs:   # a key first: "baal" is act V's Baal, not Uber Tristram's (its Uber Baal is named Baal too)
        if q in {norm(f["key"]), norm(f["key"].replace("-", " "))}:
            return f
    for f in fs:
        names = {norm(f["key"]), norm(f["name"]), norm(f["key"].replace("-", " "))}
        for mid in f["ids"]:
            names |= {norm(mid), norm(mo._mon_name(t, _row(t, mid)))}
        if q in names or q.replace(" ", "") in {n.replace(" ", "") for n in names}:
            return f
    return None


# ---- damage of one monster --------------------------------------------------------

def _ratio_row(t: Tables, r: dict, d: int, level: int):
    """MonLvl L-DM(H) at `level` as a function on a table value (noRatio: the value as it is)."""
    if mo._flag(r, "noRatio"):
        return lambda v: v
    lv = mo._monlvl(t)
    top = max(lv) if lv else 0
    row = lv.get(min(max(level, 0), top), {})
    pct = num(row.get(f"L-DM{DIFF_SUFFIX[d]}", ""))
    return lambda v: mo._ratio(v, pct)


def _level(r: dict, d: int) -> int:
    return num(r.get(f"Level{DIFF_SUFFIX[d]}", ""))


def _attacks(t: Tables, r: dict, d: int) -> dict[str, dict]:
    """{mode: {"damage": {type: [lo, hi]}, "effects": [...], "chance": {type: pct}, "frames": {type: n}}}."""
    s = DIFF_SUFFIX[d]
    sc = _ratio_row(t, r, d, _level(r, d))
    out: dict[str, dict] = {}
    for mode in mo.ATTACK_MODES:
        lo, hi = num(r.get(f"{mode}MinD{s}", "")), num(r.get(f"{mode}MaxD{s}", ""))
        if lo or hi:
            out.setdefault(mode, {"damage": {}})["damage"]["physical"] = [sc(lo), sc(hi)]
    for k in (1, 2, 3):
        et = r.get(f"El{k}Type", "").strip().lower()
        mode = r.get(f"El{k}Mode", "").strip().upper()
        if not et or not mode or et in NO_STAT_ELEMENTS:
            continue
        lo, hi = _el_damage(r, k, s)
        pct, dur = num(r.get(f"El{k}Pct{s}", "")), num(r.get(f"El{k}Dur{s}", ""))
        if not (lo or hi or pct or dur):
            continue
        a = out.setdefault(mode, {"damage": {}})
        if et in mo.EFFECT:
            a.setdefault("effects", []).append(mo.EFFECT[et])
        el = mo.ETYPE.get(et)
        if el and (lo or hi):
            if el == "poison":     # one hit's poison, the total over its length (_EL_POISON)
                a["damage"][el] = [(sc(v) * _EL_POISON[0] * dur * _EL_POISON[1]) >> 8 for v in (lo, hi)]
                a.setdefault("frames", {})[el] = dur * _EL_POISON[1]
            else:
                a["damage"][el] = [sc(lo), sc(hi)]
                if dur:
                    a.setdefault("frames", {})[el] = dur
            if pct and pct < 100:
                a.setdefault("chance", {})[el] = pct
    return out


# El*Type values the stock mode code (D2Game 6FC97240) sets no stat for: its jump table 6FC97754 ends at type 11,
# so frze (12) deals nothing and freezes nothing (card #663's read, D655.6).
NO_STAT_ELEMENTS = frozenset({"frze"})


def _el_damage(r: dict, k: int, s: str) -> tuple[int, int]:
    """El`k`MinD/MaxD of the difficulty suffix `s`, before the ratio: 0 for a noRatio monster, whose El fields the
    stock D2Common 6FDA4A00 leaves empty (card #663's read, D655.6)."""
    if mo._flag(r, "noRatio"):
        return 0, 0
    return num(r.get(f"El{k}MinD{s}", "")), num(r.get(f"El{k}MaxD{s}", ""))


def _phys_mode(mode: str) -> str:
    """The attack mode whose damage a monster mode hits with (D2Game 6FC97240, stock
    MONSTERMODE_UpdateModeAttackStats, read by card #663: A2 its own; cast and S1 the S1 damage; any other,
    block included, A1; D655.6)."""
    mode = (mode or "").strip().upper()
    return "A2" if mode == "A2" else "S1" if mode in ("S1", "SC") else "A1"


def _mode_stats(t: Tables, r: dict, d: int, mode: str) -> dict:
    """What the monster holds as stats while in `mode` (MONSTERMODE_UpdateModeAttackStats), for a skill
    that takes SrcDam of it: {"dmg": {type: [lo, hi] in 256ths; poison a frame}, "plen": poison frames}.
    One player (no player-count bonus); an El* with a chance under 100 is taken as if it rolled."""
    s = DIFF_SUFFIX[d]
    sc = _ratio_row(t, r, d, _level(r, d))
    pm = _phys_mode(mode)
    dmg = {"physical": [sc(num(r.get(f"{pm}MinD{s}", ""))) << 8, sc(num(r.get(f"{pm}MaxD{s}", ""))) << 8]}
    plen = 0
    for k in (1, 2, 3):
        et = r.get(f"El{k}Type", "").strip().lower()
        el = None if et in NO_STAT_ELEMENTS else mo.ETYPE.get(et)
        if not el or r.get(f"El{k}Mode", "").strip().upper() != (mode or "").strip().upper():
            continue
        lo, hi = (sc(v) for v in _el_damage(r, k, s))
        if el == "poison":
            dmg[el] = [lo * _EL_POISON[0], hi * _EL_POISON[0]]
            plen += num(r.get(f"El{k}Dur{s}", "")) * _EL_POISON[1]
        else:
            dmg[el] = [lo << 8, hi << 8]
    return {"dmg": dmg, "plen": plen}


def _add(dmg: dict, el: str, lo: int, hi: int) -> None:
    if lo or hi:
        dmg[el] = [lo, hi]


def _own(c: SkillCalc, row: dict, level: int, missile: bool) -> tuple[dict, int]:
    """The damage of one Skills.txt (missile=False) or Missiles.txt row at `level`, in whole points, and
    the poison's length in frames (0 without poison)."""
    dmg: dict = {}
    if missile:
        phys = [c.miss_damage(row, level, w, False) >> 8 for w in ("min", "max")]
        elem256 = [c.miss_damage(row, level, w, True) for w in ("min", "max")]
        length = c.miss_len(row, level)
    else:
        sid = c.skill_id(row.get("skill", ""))
        phys = [c.phys(sid, level, w) >> 8 for w in ("min", "max")]
        elem256 = [c.elem_min(sid, level), c.elem_max(sid, level)]
        length = c.elem_len(sid, level)
    _add(dmg, "physical", *phys)
    el = mo.ETYPE.get(row.get("EType", "").strip().lower())
    if el == "poison":
        _add(dmg, el, *[(v * length) >> 8 for v in elem256])
    elif el:
        _add(dmg, el, *[v >> 8 for v in elem256])
    return dmg, (length if "poison" in dmg else 0)


def _put(out: list, where: str, fn) -> None:
    try:
        dmg, frames = fn()
    except Unevaluable as e:
        out.append({"from": where, "not_worked_out": str(e)})
        return
    if dmg:
        out.append({"from": where, "damage": dmg, **({"poison_frames": frames} if frames else {})})


def _sources(t: Tables, c: SkillCalc, key: str, level: int, seen: set, src: dict) -> list[dict]:
    """The damage sources of skill `key` at `level`: its own row, then every missile it fires and on
    (the same walk as monsters._skill_damage, D457.1). `src`: the attack it takes SrcDam of."""
    sk = mo._skills_by_key(t).get(key.strip().lower())
    if sk is None or ("s", key.lower()) in seen:
        return []
    seen.add(("s", key.lower()))
    out = []

    _put(out, f"skill {sk.get('skill', '').strip()} (Skills.txt)", lambda: _own(c, sk, level, False))
    pct = num(sk.get("SrcDam", ""))
    if pct and src:
        part = {el: [v * pct // 128 for v in lohi] for el, lohi in src.get("damage", {}).items()}
        if part:
            out.append({"from": f"{pct * 100 // 128}% of its attack (SrcDam {pct}/128)", "damage": part})
    for col in mo.SKILL_MISSILES:
        out += _missile_sources(t, c, sk.get(col, ""), level, seen, src)
    return out


def _missile_sources(t: Tables, c: SkillCalc, name: str, level: int, seen: set, src: dict) -> list[dict]:
    name = (name or "").strip().lower()
    m = mo._missiles(t).get(name)
    if m is None or ("m", name) in seen:
        return []
    seen.add(("m", name))
    out: list = []
    _put(out, f"missile {m.get('Missile', '').strip()}", lambda: _own(c, m, level, True))
    if m.get("Skill", "").strip():
        out += _sources(t, c, m["Skill"], level, seen, src)
    for col in mo.MISSILE_LINKS:
        out += _missile_sources(t, c, m.get(col, ""), level, seen, src)
    return out


# ---- one number per hit (D492.1) --------------------------------------------------------

def _raw_skill(c: SkillCalc, sk: dict, level: int, phys: bool = True) -> dict:
    """A Skills.txt row's damage in 256ths (poison: a frame), as SKILLS_GetMin/MaxPhysDamage and
    GetMin/MaxElemDamage give it."""
    sid = c.skill_id(sk.get("skill", ""))
    dmg = {"physical": [c.phys(sid, level, w) for w in ("min", "max")] if phys else [0, 0]}
    el = mo.ETYPE.get(sk.get("EType", "").strip().lower())
    if el:
        dmg[el] = [c.elem_min(sid, level), c.elem_max(sid, level)]
    return {"dmg": dmg, "plen": c.elem_len(sid, level) if el == "poison" else 0}


def _raw_missile(c: SkillCalc, m: dict, level: int) -> dict:
    """A Missiles.txt row's own damage in 256ths (MISSILE_GetMin/MaxDamage, GetMin/MaxElemDamage)."""
    dmg = {"physical": [c.miss_damage(m, level, w, False) for w in ("min", "max")]}
    el = mo.ETYPE.get(m.get("EType", "").strip().lower())
    if el:
        dmg[el] = [c.miss_damage(m, level, w, True) for w in ("min", "max")]
    return {"dmg": dmg, "plen": c.miss_len(m, level) if el == "poison" else 0}


def _with_attack(base: dict, atk: dict, src: int) -> dict:
    """`base` and `src`/128 of the attack the monster is in (MISSILE_CalculateDamageData: physical +
    src x the attack's / 128; MISSILE_AddStatsToDamage adds its elemental stats and poison length, and
    MISSILE_CalculateFinalDamage scales every element by src/128 when src is not 128; SUNITDMG_FillDamageValues
    does the same for a melee hit)."""
    if not src:
        return base
    dmg = {el: list(v) for el, v in base["dmg"].items()}
    ap = atk["dmg"].get("physical", [0, 0])
    phys = dmg.get("physical", [0, 0])
    dmg["physical"] = [phys[i] + src * ap[i] // 128 for i in (0, 1)]
    for el, v in atk["dmg"].items():
        if el != "physical":
            have = dmg.get(el, [0, 0])
            dmg[el] = [have[0] + v[0], have[1] + v[1]]
    if src != 128:
        dmg = {el: (v if el == "physical" else [src * x // 128 for x in v]) for el, v in dmg.items()}
    return {"dmg": dmg, "plen": base["plen"] + atk["plen"]}


def _points(raw: dict) -> tuple[dict, int]:
    """256ths as whole points: a hit's poison is its total over its length; types with no damage dropped."""
    out = {}
    plen = raw["plen"]
    for el, (lo, hi) in raw["dmg"].items():
        lo, hi = ((lo * plen) >> 8, (hi * plen) >> 8) if el == "poison" else (lo >> 8, hi >> 8)
        if lo or hi:
            out[el] = [lo, hi]
    return out, (plen if "poison" in out else 0)


def _scaled(raw: dict, n: int) -> dict:
    return {"dmg": {el: [v[0] * n, v[1] * n] for el, v in raw["dmg"].items()}, "plen": raw["plen"]}


def _missile_raw(t: Tables, c: SkillCalc, m: dict, level: int, cast: dict, atk: dict) -> dict:
    """One hit of missile `m` in 256ths, as _missile_row_hit works it out."""
    key = m.get("Skill", "").strip() or (cast.get("skill", "").strip() if num(m.get("MissileSkill", "")) else "")
    if key:
        sk = mo._skills_by_key(t).get(key.lower())
        if sk is None:
            raise Unevaluable(f"unknown skill {key!r}")
        src = 0 if num(m.get("SrcDamage", "")) in (-1, 255) else num(sk.get("SrcDam", ""))
        return _with_attack(_raw_skill(c, sk, level), atk, src)
    return _with_attack(_raw_missile(c, m, level), atk, num(m.get("SrcDamage", "")))


def _missile_hit(t: Tables, c: SkillCalc, m: dict, level: int, cast: dict, atk: dict) -> tuple[str, dict, int]:
    label, dmg, frames = _missile_row_hit(t, c, m, level, cast, atk)
    fn = num(m.get("pSrvDmgFunc", ""))
    if dmg and (fn in DMG_FUNCS_CHANGE or fn > STOCK_DMG_FUNCS):
        raise Unevaluable(f"its pSrvDmgFunc {fn} changes the hit" + (" (PD2's own)" if fn > STOCK_DMG_FUNCS else ""))
    return label, dmg, frames


def _missile_row_hit(t: Tables, c: SkillCalc, m: dict, level: int, cast: dict, atk: dict) -> tuple[str, dict, int]:
    """One hit of missile `m` (MISSILE_CalculateDamageData): the row of the skill its Skill column names
    (or, MissileSkill, of the skill that cast it) with that skill's SrcDam (none when SrcDamage is -1),
    instead of the missile's own damage with its own SrcDamage. Never both."""
    key = m.get("Skill", "").strip() or (cast.get("skill", "").strip() if num(m.get("MissileSkill", "")) else "")
    if not key and not num(m.get("SrcDamage", "")) and num(m.get("SrcMissDmg", "")):
        raise Unevaluable("it takes a share of the missile that made it (SrcMissDmg)")
    dmg, frames = _points(_missile_raw(t, c, m, level, cast, atk))
    return f"missile {m.get('Missile', '').strip()}" + (f" with {key}'s row" if key else ""), dmg, frames


def _missile_hits(t: Tables, c: SkillCalc, name: str, level: int, cast: dict, atk: dict, seen: set) -> list:
    """Every missile `name` makes and on (its explosion and sub-missiles, the walk of D457.1), each as
    (label, damage, frames, missile row) or (label, None, why it is not worked out, missile row)."""
    name = (name or "").strip().lower()
    m = mo._missiles(t).get(name)
    if m is None or name in seen:
        return []
    seen.add(name)
    try:
        out = [(*_missile_hit(t, c, m, level, cast, atk), m)]
    except Unevaluable as e:
        out = [(f"missile {m.get('Missile', '').strip()}", None, str(e), m)]
    for col in mo.MISSILE_LINKS:
        out += _missile_hits(t, c, m.get(col, ""), level, cast, atk, seen)
    return out


def _per_hit(t: Tables, c: SkillCalc, sk: dict, level: int, atk: dict, stats_of=None, thrown: str = "") -> dict:
    """{"damage", "poison_frames", "by", "per_cast"} of one hit of skill `sk`, or {"not_added": why}
    when its code does not settle it (D492.1). `thrown`: the missile a monster's Double Throw throws."""
    raw = sk.get("srvdofunc", "").strip()
    fn = STOCK_AS.get(num(raw), num(raw))      # D821.1
    if fn == DOUBLE_THROW_FUNC:
        return _double_throw(t, c, sk, level, atk, thrown)
    if fn in ROW_FUNCS:
        dmg, frames = _points(_raw_skill(c, sk, level, phys=ROW_FUNCS[fn]))
        return {"damage": dmg, "poison_frames": frames, "by": "the skill's own row"} if dmg else \
            {"not_added": "its row deals no damage"}
    if fn in MELEE_FUNCS:
        src = num(sk.get("SrcDam", "")) or 128
        pct = max(c.formula(c.skill_id(sk.get("skill", "")), "calc1", level), MIN_DAMAGE_PCT)   # D743.3
        a = {"dmg": dict(atk["dmg"]), "plen": atk["plen"]}
        a["dmg"]["physical"] = [v + v * pct // 100 for v in atk["dmg"].get("physical", [0, 0])]
        dmg, frames = _points(_with_attack(_raw_skill(c, sk, level, phys=False), a, src))
        return {"damage": dmg, "poison_frames": frames,
                "by": f"its row's elemental damage and {src * 100 // 128}% of its attack"
                      + (f" {pct:+d}% (calc1)" if pct else "")}
    if fn == LIGHTNING_STRIKE_FUNC:
        return _lightning_strike(t, c, sk, level, atk, raw)
    if fn in STRIKE_FUNCS:
        return _strike(t, c, sk, fn, level, atk, stats_of)
    if fn in STATE_FUNCS:
        cols, per_cast = _state_missiles(t, c, sk, fn, level)
        if cols is None:
            return per_cast
        out = _missiles_hit(t, c, sk, cols, level, atk, raw)
        if "damage" in out:
            out["per_cast"] = per_cast
        elif "different damage" in out.get("not_added", ""):
            try:                        # D561.1: which of them hit you, missile by missile
                return _followed(t, c, sk, fn, cols, level, atk)
            except Unevaluable as e:
                out["not_added"] += f"; followed: {e}"
        return out
    if fn in PD2_STRIKE_FUNCS:
        return _strike(t, c, sk, fn, level, atk, stats_of)
    if fn in PD2_APART:
        return {"not_added": PD2_APART[fn]}
    if fn in PD2_MISSILE_FUNCS:
        return _pd2_missiles(t, c, sk, fn, level, atk, raw)
    if fn not in MISSILE_FUNCS:
        return {"not_added": f"srvdofunc {fn} is PD2's own, not in the stock game" if fn > STOCK_FUNCS
                else f"how srvdofunc {fn} adds up was not read"}
    out = _missiles_hit(t, c, sk, ("srvmissile",) if fn == 0 else mo.SKILL_MISSILES, level, atk, raw)
    by = out.get("by")
    if "damage" in out and fn == FAN_FUNC:
        out = _fan_pct(t, c, sk, level, atk, out)
    if "damage" in out and fn in PER_CAST:
        out["per_cast"] = PER_CAST[fn]
    if "damage" in out:
        hits = _hits(t, c, sk, fn, level, by, poison=bool(out["damage"].get("poison")))
        if hits:
            out["hits"] = hits
    return out


def _fan_pct(t: Tables, c: SkillCalc, sk: dict, level: int, atk: dict, out: dict) -> dict:
    """PD2's srvdofunc 8, the fan (multishot-missile-fan-calc4-damage, D743.6): each missile it makes
    (srvmissilea) gets calc4, when not 0, added to its damagepercent (stat 25) once it is made (103AEB72); the
    hit handler's damage step puts stat 25 on the physical (103061E0; double-throw-axe-hit-9-touch-blast-and-
    ground), at least -90. `out` is the hit _missiles_hit gives; any other missile of the cast that deals
    damage carries no calc4, so a cast with one keeps the line apart."""
    pct = c.formula(c.skill_id(sk.get("skill", "")), FAN_PCT_CALC, level) if sk.get(FAN_PCT_CALC, "").strip() else 0
    if not pct:
        return out
    m = mo._missiles(t).get(sk.get("srvmissilea", "").strip().lower())
    dealt = [h for h in _missile_hits(t, c, sk.get("srvmissilea", ""), level, sk, atk, set()) if h[1]]
    other = sk.get("srvmissileb", "").strip().lower()      # its missile for a weapon class other than 1
    if (m is None or sk.get("srvmissile", "").strip() or (other and mo._missiles(t).get(other) is not m)
            or len(dealt) != 1 or dealt[0][3] is not m or num(m.get("pSrvHitFunc", "")) in BLAST_HITS):
        return {"not_added": f"its {FAN_PCT_CALC} ({pct}%) goes on the physical of the missiles it fans out "
                             "only, and another missile of the cast deals damage: not worked out"}
    raw = _missile_raw(t, c, m, level, sk, atk)
    p = max(pct, MIN_DAMAGE_PCT)
    whole = {"dmg": {el: ([v[0] + p * v[0] // 100, v[1] + p * v[1] // 100] if el == "physical" else v)
                     for el, v in raw["dmg"].items()}, "plen": raw["plen"]}
    dmg, frames = _points(whole)
    hit = {k: v for k, v in out.items() if k not in ("damage_rate", "damage_256ths")}
    hit.update(damage=dmg, poison_frames=frames, by=f"{out['by']}, its physical +{pct}% ({FAN_PCT_CALC})")
    return _rated(hit, m, whole)


# ---- how many hits a cast lands (Forge card #695, D695.1-D695.4) ------------------------------

def _repeat(m: dict) -> tuple:
    """(LastCollide, the NextHit block) of missile row `m` (D695.2, missile-next-hit-and-last-collide-pd2-timers):
    LastCollide, one missile hits you once; NextHit with NextDelay above 0 blocks the class's missiles from
    hitting you again for NextDelay frames (0: no block). Neither: how often one hits you is not read."""
    delay = num(m.get("NextDelay", "")) if mo._flag(m, "NextHit") else 0
    return mo._flag(m, "LastCollide"), max(delay, 0)


def _life(m: dict, level: int) -> int:
    """A missile's frames, Range + LevRange x level: what the stock maker gives one whose caller sets no frames of
    its own, as srvdofuncs 28 and 123 do (D750.1, stock-missile-maker-end-frame-and-countdown)."""
    return num(m.get("Range", "")) + num(m.get("LevRange", "")) * level


def _ring_speed(m: dict, level: int, add: int) -> int:
    """The speed srvdofunc 22 gives its ring (D1210.1, stock-srvdofunc-22-nova-ring-of-64): missile row `m`'s Vel +
    VelLev x level / 8, rounded toward zero (D2Common #11169), plus `add`, the skill's RING_SPEED_CALC at the level
    (PD2 reads calc3 where stock reads calc1, nova-ring-speed-adds-calc3)."""
    lev = num(m.get("VelLev", "")) * level
    return num(m.get("Vel", "")) + (lev // RING_VEL_LEV_DIV if lev >= 0 else -(-lev // RING_VEL_LEV_DIV)) + add


def _count(lo: int, hi, how: str, about: bool = False, unread: str = "", each: int = 0) -> dict:
    out = {"lo": lo, "hi": hi, "how": how}
    if about:
        out["about"] = True
    if each:
        out["each"] = each      # hits one missile can land (D766.1)
    if unread:
        out["unread"] = unread
    return out


def _every_frame(m: dict) -> bool:
    """Whether missile row `m` hits a unit it touches every frame of its life (D766.1, entry
    missile-without-nexthit-or-lastcollide-hits-every-frame): neither NextHit nor LastCollide, a do-function the
    entry read (EVERY_FRAME_DOS), no hit function and no CollideKill (one that ends on its hit goes on no more,
    D1059.2). Only a still one (Vel 0) hits every frame; a moving one, by the subtiles it enters (_moving_hits)."""
    once, delay = _repeat(m)
    return (not once and not delay and num(m.get("pSrvDoFunc", "")) in EVERY_FRAME_DOS
            and not num(m.get("pSrvHitFunc", "")) and not mo._flag(m, "CollideKill"))


def _moving_hits(m: dict) -> list | None:
    """[lo, hi] hits one moving missile row `m` lands on a player it flies through (D786.1, entry
    moving-missile-tests-units-only-on-entering-a-subtile), or None when its Size and Vel are not the ones the
    straight-line counts were worked out for."""
    got = MOVING_HITS.get(str(num(m.get("Size", ""))))
    return got["hits"] if got and got["vel"] == num(m.get("Vel", "")) else None


_NO_ADD = ", the poison restarts and does not add up"    # D766.2, D766.3 (monster-poison-one-per-target-...)


def _hits(t: Tables, c: SkillCalc, sk: dict, fn: int, level: int, by: str, poison: bool = False) -> dict | None:
    """{"lo", "hi", "how", "about"?, "unread"?, "each"?}: how many hits a cast of `sk` can land on you (D695.1),
    for the stock srvdofuncs whose entries read a count; None for the others, and when the hit the card gives
    (`by`) is not the missile the count is about. `poison`: the hit carries poison (D766.2, D766.3)."""
    restarts = poison and not MONSTER_POISON_ADDS_UP
    ms = mo._missiles(t)
    sid = c.skill_id(sk.get("skill", ""))

    def calc(col: str) -> int:
        return c.formula(sid, col, level) if sk.get(col, "").strip() else 0

    def row(name: str) -> dict:
        return ms.get((name or "").strip().lower()) or {}

    def hits_by(m: dict) -> bool:
        return bool(m) and by.lower().startswith(f"missile {m.get('Missile', '').strip().lower()}")

    a = row(sk.get("srvmissilea", ""))
    if fn == 22 and hits_by(a):                    # stock-srvdofunc-22-nova-ring-of-64
        how = f"a ring of {RING_MISSILES}"
        once, delay = _repeat(a)
        if not (once and delay):
            return _count(1, None, how, unread=f"how many of the {RING_MISSILES} hit you (no NextHit or LastCollide)")
        speed = _ring_speed(a, level, calc(RING_SPEED_CALC))   # D1210.1
        if speed <= SLOW_RING_VEL:                 # D766.2, nexthit-block-ends-after-nextdelay-frames-...
            if delay != SLOW_RING_DELAY:
                return _count(1, None, how, unread=f"a second hit from a ring this slow (speed {speed}, "
                                                   f"NextDelay {delay})")
            return _count(1, SLOW_RING_HITS, how + f", a second hit {delay + 1} frames later on a unit 3 subtiles deep"
                          + (", which only restarts the poison" if restarts else ""))
        return _count(1, 1, how + ", NextHit blocks the rest")
    if fn == CHAIN_FUNC and hits_by(a):            # 26: hit function 12 skips only the unit just hit
        jumps = calc("calc1")
        if jumps <= 0:
            return None
        return _count(1, 1 + jumps // 2, f"1 alone, about {1 + jumps // 2} with a merc or summon near you")
    if fn == 41 and hits_by(a):                    # wandering missiles at the target, each ends on its hit
        n = calc("prgcalc1") + (1 if sk.get("srvmissile", "").strip() else 0)
        return _count(0, n, f"{n} wandering missiles, each ends on its hit") if n > 0 else None
    if fn == 43:                                   # missiles that land around the target, each laying a field
        field = row(a.get("HitSubMissile1", ""))
        n, r = calc("prgcalc1"), calc("aurarangecalc")
        if n <= 0 or not hits_by(field):
            return None
        how = f"{n} land within {r} of you"
        if _repeat(field)[0]:
            return _count(0, n, how + ", each hits once")
        if _every_frame(field) and not num(field.get("Vel", "")):   # D766.1: Shock Field's ground fields (D1059.2)
            life = _life(field, level)
            return _count(0, n * life, how + f", a hit every frame you stand in one, up to {life} a field",
                          each=life)
        return _count(0, None, how, unread="how often one hits you")
    if fn == 99 and hits_by(a):                    # two rings of clouds from the caster (6FCD52A0)
        step = max(calc("calc2"), 1)
        n = PRIME_DIRS // PRIME_FIRST_STEP + (len(range(0, PRIME_DIRS - 1, step)) if step > 1 else 0)
        once = _repeat(a)[0]
        how = f"{n} clouds out from him" + (", each hits once" if once else "") + (_NO_ADD if restarts else "")
        return _count(0, n, how, unread="" if once else "how often one cloud hits you")
    if fn in STREAM_FUNCS and hits_by(a):          # a stream while the state lasts
        frames, every = max(calc("calc2"), 1), max(calc("calc3"), 1)
        n = frames // every
        once, delay = _repeat(a)
        how = f"a stream of about {n}, one every {every} frames"
        if _every_frame(a) and num(a.get("Vel", "")):   # D786.1: Arctic Blast, by the subtiles it enters
            each = _moving_hits(a)
            if not each:
                return _count(0, None, how, unread="how many subtiles of yours one enters")
            return _count(0, n * each[1], how + f", {each[0]}-{each[1]} hits from each one that flies through you"
                          ", worked out on a straight line", about=True, each=each[1],
                          unread="a player who moves while one passes")
        if _every_frame(a):                        # D766.1: a still missile, a hit every frame one touches you
            return _count(0, None, how + ", a hit every frame one touches you", unread="how many touch you")
        if not once and not delay:
            return _count(0, None, how, unread="how often one missile hits you")
        if delay > every:
            return _count(0, min(n, frames // delay), how + f", a hit at most every {delay}", about=True)
        return _count(0, n, how, about=True)
    if fn == 28:                                   # a center that lays the hitting shards
        do, sub = num(a.get("pSrvDoFunc", "")), row(a.get("SubMissile1", ""))
        if not hits_by(sub):
            return None
        if do == SHARD_PARAM_DO:
            p1, p2, p3 = (num(a.get(f"Param{k}", "")) for k in (1, 2, 3))
            if p3 <= 0:
                return None
            radius = p1 + max(level // p3, SHARD_MIN_LEVEL_RADIUS)
            every = max(p2 - level // p3, SHARD_MIN_EVERY)
        elif do in SHARD_CALC_DOS:
            radius, every = calc("calc1"), calc("calc2")
            if every <= 0:
                return None
        else:
            return None
        life = _life(a, level)
        n = max(life + every - 1, 0) // every     # laid at 0, every, 2 x every ... frames gone (D750.2)
        how = f"{n} within {radius} of the target, one every {every} of {life} frames"
        if _repeat(sub)[0]:
            return _count(0, n, how)
        return _count(0, None, how, unread="how often one hits you")
    if fn == 123 and hits_by(a):                   # a volcano that hits every NextDelay where it stands
        life = _life(a, level)
        once, delay = _repeat(a)
        if once:
            return _count(0, 1, "once while you stand on it")
        if delay:
            return _count(0, life // delay, f"one every {delay} of {life} frames while you stand on it",
                          about=True)
        return _count(0, None, f"a volcano for {life} frames", unread="how often it hits you")
    if fn == 24:                                   # two wall makers laying a flame each step, and one flame
        flame = row(a.get("SubMissile1", ""))
        if not hits_by(flame):
            return None
        how = f"flames from {WALL_MAKERS} wall makers, one each step"
        if _repeat(flame)[0]:
            return _count(0, None, how + ", each hits once", unread="how many flames you stand in")
        if _every_frame(flame) and not num(flame.get("Vel", "")):   # D766.1: Fire Wall's flames (D1059.2)
            life = _life(flame, level)
            return _count(0, None, how + f", a hit every frame you stand in one, up to {life} a flame",
                          unread="how many flames you stand in", each=life)
        return _count(0, None, how, unread="how often a flame hits you")
    return None


def hits_text(h: dict) -> str:
    """ "hits a cast: up to 21 (21 wandering missiles, each ends on its hit)" (D695.1)."""
    lo, hi, ab = h["lo"], h.get("hi"), "about " if h.get("about") else ""
    if hi is None:
        n = f"{lo} or more" if lo else "not counted"
    elif lo == hi:
        n = f"{ab}{hi}"
    elif lo == 0:
        n = f"up to {ab}{hi}"
    else:
        n = f"{lo}-{hi}"
    return f"hits a cast: {n} ({h['how']})" + (f", not read: {h['unread']}" if h.get("unread") else "")


def _lightning_strike(t: Tables, c: SkillCalc, sk: dict, level: int, atk: dict, raw: str) -> dict:
    """Srvdofunc 14 (D655.8): the strike its srvstfunc made is the hit, in melee range; the chain bolt it then
    fires from the struck unit is under "also" (it goes to the next unit near you, back at you when nobody
    else is near)."""
    st = num(sk.get("srvstfunc", ""))
    if st not in LIGHTNING_STRIKE_STARTS:
        return {"not_added": f"srvdofunc 14 lands what its srvstfunc {st or 'none'} made, not read"}
    src = num(sk.get("SrcDam", "")) or 128
    dmg, frames = _points(_with_attack(_raw_skill(c, sk, level, phys=False), atk, src))
    if not dmg:
        return {"not_added": "its strike deals no damage"}
    out = {"damage": dmg, "poison_frames": frames, "by": "its strike: its attack and its row's elemental damage"}
    bolt = _missiles_hit(t, c, sk, ("srvmissilea",), level, atk, raw)
    if "damage" in bolt:
        bolt["per_cast"] = "a chain bolt from you to the next unit near you"
        out["also"] = [bolt]
    else:
        out["per_cast"] = f"then a chain bolt from you, not added up: {bolt['not_added']}"
    return out


def _missiles_hit(t: Tables, c: SkillCalc, sk: dict, cols, level: int, atk: dict, raw: str) -> dict:
    """One hit of the missiles skill `sk` fires from columns `cols` and on (D492.1): when every one of them
    that deals damage deals the same, that; else {"not_added": why}."""
    seen: set = set()
    hits = []
    for col in cols:
        hits += _missile_hits(t, c, sk.get(col, ""), level, sk, atk, seen)
    bad = [h for h in hits if h[1] is None]
    if bad:
        return {"not_added": f"{bad[0][0]}: {bad[0][2]}"}
    dealt = [h for h in hits if h[1]]
    distinct = {(repr(h[1]), h[2]) for h in dealt}
    if not dealt:
        return {"not_added": "its missiles deal no damage of their own: the hit is its attack's"
                if not raw else "its missiles deal no damage"}
    if len(distinct) > 1:
        return {"not_added": "its missiles deal different damage ("
                + "; ".join(h[0] for h in dealt[:3]) + "): which of them hit you is each missile's own code"}
    out = {"damage": dealt[0][1], "poison_frames": dealt[0][2], "by": dealt[0][0]}
    # D604.1: the DamageRate of the missile that touches you, when every one that deals damage carries the
    # same; a blast (hit function 9 or 56: the area callback, no hit result step) keeps the full reduction
    rates = {num(h[3].get("DamageRate", "")) for h in dealt}
    if len(rates) == 1 and not any(num(h[3].get("pSrvHitFunc", "")) in BLAST_HITS for h in dealt):
        m = dealt[0][3]
        out = _rated(out, m, _missile_raw(t, c, m, level, sk, atk))
    return out


RING = _brain("pd2-srvdofunc-159-ring-of-calc2-missiles", "ring_directions")   # 64: the stock ring tables PD2's ring maker 1036D2C0 steps through (6FD1B870, 6FD1B770)


def _pd2_missiles(t: Tables, c: SkillCalc, sk: dict, fn: int, level: int, atk: dict, raw: str) -> dict:
    """One hit of a PD2 srvdofunc that fires missiles (D511.1), walked as D492.1 says, with how many come.
    159 (and 161's ring): PD2's ring maker 1036D2C0 takes n (0 or above 64 is 64) and fires one missile every
    64 // n of the 64 ring directions. 188 fires srvmissile, or srvmissilea when there is none, through
    SKILLS_CreateMissileAtOffset; every other one fires its columns and Skills.cpp then fires srvmissile."""
    cols, calc, text = PD2_MISSILE_FUNCS[fn]
    own = sk.get("srvmissile", "").strip()
    if fn == 188:
        cols, text = (("srvmissile",), "two missiles a cast, its own and Skills.cpp's srvmissile") if own \
            else (("srvmissilea",), text)
    elif own:
        cols = ("srvmissile",) + cols
    sid = c.skill_id(sk.get("skill", ""))
    col = calc or PD2_NOVA_SUMMONS.get(fn)
    n = c.formula(sid, col, level) if col else 0
    if fn == 159:
        step = RING // (n if 0 < n <= RING else RING)
        n = -(-RING // step)
    elif fn in RING_STEP_FUNCS:
        if n <= 0:
            return {"not_added": f"its {calc}, the ring's step, is {n} at this level: not worked out"}
        n = -(-RING // n)
    elif calc and n <= 0:
        return {"not_added": f"its {calc} is {n} at this level: it fires nothing"}
    out = _missiles_hit(t, c, sk, cols, level, atk, raw)
    if "damage" in out:
        text = text.replace("{n} missiles", "{n} missile") if n == 1 else text
        out["per_cast"] = text.format(n=n) + (" (x2 or x3 for Lucion while a game flag is 2 or 3)" if fn == 186 else "")
    return out


def _state(t: Tables, name: str) -> dict:
    name = (name or "").strip().lower()
    return next((r for r in t.extra("States.txt") if r.get("state", "").strip().lower() == name), {}) if name else {}


def _state_missiles(t: Tables, c: SkillCalc, sk: dict, fn: int, level: int):
    """(missile columns, how often they come) of a skill that puts a state on its caster (D510.1), or
    (None, the per-hit answer) when the hit is not a missile's.
    23 SKILLS_SrvDo023_Blaze_...: the aurastate only; MONSTERMODE_UpdateWalk, while state 13 (blaze) is on,
    lays one srvmissilea a step (SKILLS_CreateBlazeMissile). PD2's 23 (103AEC60) runs the stock one first and
    only changes collision (blaze-and-phasing-walk-through-units). 124 SKILLS_SrvDo124_Armageddon_Hurricane:
    the aurastate and an event every Param4 frames that runs the state's srvactivefunc (Skills.cpp
    SKILLS_EventCallback_ActiveState): 145 SKILLS_SrvDo145_PeriodicAreaDamage hits everything in range with
    the row (physical and elemental, no attack), 146 SKILLS_SrvDo146_PeriodicRandomMissile drops one missile
    (srvmissilea; SKILLS_GetProgressiveSkillMissileId) at a random spot in range. After any srvdofunc Skills.cpp
    fires srvmissile once a cast."""
    once = ("srvmissile",) if sk.get("srvmissile", "").strip() else ()
    aura = sk.get("aurastate", "").strip().lower()
    if fn == 23:
        trail = ("srvmissilea",) if aura == BLAZE_STATE and sk.get("srvmissilea", "").strip() else ()
        return once + trail, ("a missile a cast and " if once else "") + (
            "a missile a step it walks while its Blaze lasts" if trail else "")
    pulse = num(_state(t, aura).get("srvactivefunc", ""))
    every = num(sk.get("Param4", ""))
    kind = PULSE_FUNCS.get(pulse)
    if kind == "row":
        if once:
            return None, {"not_added": "it fires srvmissile as well as its pulses"}
        dmg, frames = _points(_raw_skill(c, sk, level))
        return None, ({"damage": dmg, "poison_frames": frames, "by": "the skill's own row, a pulse",
                       "per_cast": f"a hit a pulse, every {every} frames while it lasts"} if dmg else
                      {"not_added": "its row deals no damage"})
    if kind == "missile":
        cols = ("srvmissilea",) if not mo._flag(sk, "progressive") else ("srvmissilea", "srvmissileb", "srvmissilec")
        return once + cols, f"one missile a pulse, every {every} frames, at a random spot near it"
    return None, {"not_added": f"its state {aura or '(none)'} runs srvactivefunc {pulse or 'none'}, not read"}


def _followed(t: Tables, c: SkillCalc, sk: dict, fn: int, cols, level: int, atk: dict) -> dict:
    """One hit of a state skill (23, 124) whose missiles deal different damage, followed through each
    missile's own code (D561.1): the first hit that deals damage is the line's, every other one is in
    "also", each with its own number and how it comes. Unevaluable when a missile runs a function not read."""
    every = num(sk.get("Param4", ""))
    came = {"srvmissile": "once a cast",
            "srvmissilea": (f"one a pulse, every {every} frames, at a random spot near it" if fn == 124
                            else "one a step it walks while its Blaze lasts")}
    hits: list = []
    seen: set = set()
    for col in sorted(cols, key=lambda k: k == "srvmissile"):      # the trail or pulse first, then the once
        m = mo._missiles(t).get(sk.get(col, "").strip().lower())
        if m is not None:
            _follow(t, c, m, level, sk, atk, came.get(col, came["srvmissilea"]), "", hits, seen, 0)
    dealt = [h for h in hits if h["damage"]]
    if not dealt:
        return {"not_added": "its missiles deal no damage"}
    out = dict(dealt[0])
    if dealt[1:]:
        out["also"] = dealt[1:]
    return out


def _follow(t: Tables, c: SkillCalc, m: dict, level: int, cast: dict, atk: dict, came: str, where: str,
            out: list, seen: set, ring: int, lasts: int = 0) -> None:
    """Missile `m` and what it makes, as D2MOO MissMode.cpp runs them (D561.1): `came` is how the skill's
    own missile comes, `where` where `m` is made from it. A missile of 1 frame or
    less ends on its first update before its collision test (MISSMODE_HandleMissileCollision), so only a
    longer one with a CollideType touches you; one that ends runs its hit function with no unit. `lasts`: the
    frames its maker gave it instead of its Range (hit function 9's SHitCalc1, D585.1)."""
    name = m.get("Missile", "").strip()
    if name.lower() in seen:
        return
    seen.add(name.lower())
    do, hit = num(m.get("pSrvDoFunc", "")), num(m.get("pSrvHitFunc", ""))
    if do not in FOLLOWED_DOS or hit not in FOLLOWED_HITS:
        raise Unevaluable(f"missile {name} runs pSrvDoFunc {do} and pSrvHitFunc {hit}, not read")
    frames = lasts or num(m.get("Range", "")) + level * num(m.get("LevRange", ""))
    if num(m.get("CollideType", "")) and frames > 1:
        if hit not in TOUCH_HITS:
            raise Unevaluable(f"missile {name} hits a unit with pSrvHitFunc {hit}, not read")
        label, dmg, pf = _missile_hit(t, c, m, level, cast, atk)
        raw = _missile_raw(t, c, m, level, cast, atk)
        hit_ = _rated({"damage": dmg, "poison_frames": pf, "by": label,
                       "per_cast": _touch_text(t, m, frames, came, where, ring)}, m, raw)
        if dmg and not ring and not num(m.get("NextHit", "")) and "poison" not in dmg:
            # a hit every frame: life is kept in 256ths, so a second is 25 frames' 256ths, not 25 x the points
            hit_["per_second"] = _points(_scaled(raw, FRAMES_PER_SECOND))[0]
            hit_.setdefault("damage_256ths", {el: list(v) for el, v in raw["dmg"].items() if v[0] or v[1]})
        out.append(hit_)

    def sub(col: str, how: str, n: int = 0, lasts: int = 0) -> None:
        s = mo._missiles(t).get(m.get(col, "").strip().lower())
        if s is not None:
            _follow(t, c, s, level, cast, atk, came, how, out, seen, n, lasts)

    def par(i: int) -> int:
        v = num(m.get(f"sHitPar{i}", ""))
        if v <= 0:
            raise Unevaluable(f"missile {name}'s sHitPar{i} is {v}: the radius is its skill's formula, not worked out")
        return v

    if do == 6:                 # MISSMODE_SrvDo06_..._FireWallMaker: SubMissile1 at each new step
        sub("SubMissile1", f"laid along {name}'s path")
    if hit in (9, 56):          # SrvHit09: SKILLS_ApplyAreaDamage radius sHitPar2; SrvHit56: radius sHitPar1
        r = par(2 if hit == 9 else 1)
        label, dmg, pf = _missile_row_hit(t, c, m, level, cast, atk)
        if hit == 9:            # D585.1: SrvHit09's damage is MISSMODE_GetDamageValue's, one element
            dmg, pf = _points(_damage_value(_missile_raw(t, c, m, level, cast, atk), m, None))
        out.append({"damage": dmg, "poison_frames": pf, "by": f"{label}, a blast",
                    "per_cast": f"a blast of radius {r} where {name} ends"
                    + (f", {frames} frames after it is made" if frames > 1 else "") + f", {came}"})
        if hit == 9:            # MISSMODE_CreateImmolationArrowHitSubmissiles: a disk of radius sHitPar1
            sub("HitSubMissile1", f"in a disk of radius {par(1)} where {name} ends", 0, _hit_lasts(m))
        else:                   # D2GAME_CreateMissile_6FD115E0 at the spot
            sub("HitSubMissile1", f"made where {name} ends")
    if hit == 5:                # SrvHit05_CreateRadialSubmissiles: a ring from where it ends
        n = -(-RING_DIRS // max(num(m.get("sHitPar1", "")), 1))
        sub("HitSubMissile1", f"from where {name} ends", n)


def _damage_value(raw: dict, m: dict, pct) -> dict:
    """MISSMODE_GetDamageValue (D2Game 6FC5A280, D585.1), which hit function 9 fills its blast with: only the
    element of the missile's Missiles.txt EType, from the missile's stats (`raw`, 256ths); with no EType the
    physical, plus its damagepercent `pct` (stat 25, at least -90) when the hit has a defender (None: none,
    or no stat 25). PD2's wrapper 103021C0 keeps the values (brain missile-blaze-ignite-burst-and-ground-fire)."""
    key = m.get("EType", "").strip().lower()
    el = VALUE_ETYPES.get(key)
    if el is None:
        raise Unevaluable(f"its EType {key} has a damage value of its own, not read")
    lo, hi = raw["dmg"].get(el, [0, 0])
    if el == "physical" and pct:
        p = max(pct, MIN_DAMAGE_PCT)
        lo, hi = lo + p * lo // 100, hi + p * hi // 100
    return {"dmg": {el: [lo, hi]}, "plen": raw["plen"] if el == "poison" else 0}


def _hit_lasts(m: dict) -> int:
    """MISSMODE_CreateImmolationArrowHitSubmissiles (D2Game 6FC5D450, flags 0x8001): hit function 9's disk
    missiles live SHitCalc1 frames (its missile calc, max 0); 0 leaves them their own Range."""
    text = m.get("SHitCalc1", "").strip()
    if text and not text.lstrip("-").isdigit():
        raise Unevaluable(f"missile {m.get('Missile', '').strip()}'s SHitCalc1 is a formula, not worked out")
    return max(num(text), 0)


def _double_throw(t: Tables, c: SkillCalc, sk: dict, level: int, atk: dict, thrown: str) -> dict:
    """PD2's Double Throw (srvdofunc 154, 103B1600) for a monster (D585.1): one missile a throw, `thrown`,
    with calc1 as its damagepercent (stat 25). Worked out for a missile that runs pSrvDoFunc 1 and the stock
    pSrvHitFunc 9 and ends on what it touches (CollideKill); any other keeps the line apart. On a unit it
    touches (to-hit rolled: ToHit), hit function 9 returns 3: the damage step lands the missile's whole
    damage with stat 25 on the physical (MISSMODE_FillDamageParams) and its blast of radius sHitPar2 hits
    everything around, the unit too, with the damage value (one element; _damage_value). A missed roll with
    AlwaysExplode still blasts; a missile that ends touching nothing blasts without stat 25 (no defender).
    Then the disk of HitSubMissile1, each living SHitCalc1 frames, hits as _follow says."""
    m = mo._missiles(t).get(thrown.lower()) if thrown else None
    if m is None:
        return {"not_added": "it throws nothing: its mode's MonStats Miss column names no missile (10371CF0)"}
    name = m.get("Missile", "").strip()
    do, hit = num(m.get("pSrvDoFunc", "")), num(m.get("pSrvHitFunc", ""))
    if (do, hit) != (1, 9) or not num(m.get("CollideType", "")) or not num(m.get("CollideKill", "")):
        return {"not_added": f"it throws {name}, which runs pSrvDoFunc {do} and pSrvHitFunc {hit}"
                             + ("" if (do, hit) != (1, 9) else " without ending on a touch") + ", not read"}
    pct = max(c.formula(c.skill_id(sk.get("skill", "")), "calc1", level), MIN_DAMAGE_PCT)
    label, _dmg, _pf = _missile_hit(t, c, m, level, sk, atk)
    raw = _missile_raw(t, c, m, level, sk, atk)
    whole = {"dmg": {el: ([v[0] + pct * v[0] // 100, v[1] + pct * v[1] // 100] if el == "physical" else v)
                     for el, v in raw["dmg"].items()}, "plen": raw["plen"]}
    touch, tf = _points(whole)
    radius = num(m.get("sHitPar2", ""))
    if radius <= 0:
        raise Unevaluable(f"missile {name}'s sHitPar2 is {radius}: the radius is its skill's formula, not worked out")
    blast, bf = _points(_damage_value(raw, m, pct))
    by = f"{label}, its physical +{pct}% (calc1)"
    hits = [_rated({"damage": touch, "poison_frames": tf, "by": by,
                    "per_cast": f"when the {name} it throws touches you and its to-hit roll lands (it ends there)"},
                   m, whole),
            {"damage": blast, "poison_frames": bf, "by": f"{by}, a blast",
             "per_cast": f"a blast of radius {radius} where the {name} touches you"
             + (", a landed roll or not (AlwaysExplode)" if num(m.get("AlwaysExplode", "")) else ", when the roll lands")
             + ", on top of its hit (no calc1 % when it ends touching no one)"}]
    disk = num(m.get("sHitPar1", ""))
    if disk <= 0:
        raise Unevaluable(f"missile {name}'s sHitPar1 is {disk}: the disk is its skill's formula, not worked out")
    sub = mo._missiles(t).get(m.get("HitSubMissile1", "").strip().lower())
    if sub is not None:
        _follow(t, c, sub, level, sk, atk, "each throw", f"in a disk of radius {disk} where the {name} ends",
                hits, {name.lower()}, 0, _hit_lasts(m))
    dealt = [h for h in hits if h["damage"]]
    if not dealt:
        return {"not_added": "its missiles deal no damage"}
    out = dict(dealt[0])
    if dealt[1:]:
        out["also"] = dealt[1:]
    return out


def _touch_text(t: Tables, m: dict, frames: int, came: str, where: str, ring: int) -> str:
    """How often missile `m` hits a unit it touches: NextHit blocks the unit for NextDelay frames from every
    NextHit missile, by PD2's timer of event type 15 in place of stock's state justhit
    (missile-next-hit-and-last-collide-pd2-timers, D1162.5)."""
    name = m.get("Missile", "").strip()
    delay = num(m.get("NextDelay", "")) if num(m.get("NextHit", "")) else 0
    if ring:
        if not delay:
            raise Unevaluable(f"how many of {name}'s ring hit you is not settled (no NextHit)")
        text = f"one of a ring of {ring} {where} hits you (the rest pass you by for {delay} frames), {came}"
    elif num(m.get("Vel", "")) or num(m.get("LastCollide", "")):
        raise Unevaluable(f"how often {name} hits a unit it touches was not read (it moves or keeps its last target)")
    else:
        text = (f"a hit {'at most every ' + str(delay) + ' frames' if delay else 'every frame'} you stand in it, "
                f"for {frames} frames, " + (f"{where}, " if where else "") + came)
    if num(m.get("pSrvHitFunc", "")) == 61:     # PD2's 61 (missile-hit-61-timed-state-from-the-hit-params)
        states = t.extra("States.txt")
        isc = t.extra("ItemStatCost.txt")
        st, n = num(m.get("sHitPar1", "")), num(m.get("sHitPar2", ""))
        stats = [(num(m.get("sHitPar3", "")), m.get("cHitPar1", "").strip()),
                 (num(m.get("cHitPar2", "")), m.get("cHitPar3", "").strip())]
        name_of = {num(r.get("id", "")): r.get("state", "").strip() for r in states}
        stat_of = {num(r.get("ID", "")): r.get("Stat", "").strip() for r in isc}
        bits = [f"{stat_of[s]} {v}" for s, v in stats if s in stat_of and v]
        text += f", and state {name_of.get(st, st)} on you for {n} frames" + (f" ({', '.join(bits)})" if bits else "")
    return text


def _strike(t: Tables, c: SkillCalc, sk: dict, fn: int, level: int, atk: dict, stats_of) -> dict:
    """One melee strike (D510.1), as SUNITDMG_AllocCombat lands it with src 128: unless the skill's HitFlags
    carry DAMAGEHITFLAG_2, SUNITDMG_FillDamageValues adds the attack the monster holds (physical x (100 +
    the skill's damage %) / 100, SUNITDMG_ApplyDamageBonuses, and its elemental stats) to what the skill
    rolled itself (D2GAME_RollElementalDamage: the row's elemental damage).
    2: the combat its srvstfunc made; SrvSt32 (and PD2's 68, which runs it): % calc1, row elemental, SrcDam,
       then calc2 physical added (a conversion, EType with calc4, is not worked out). 109: % calc2 and the
       row elemental (a hit each strike of its sequence). 121: the bite, % calc1 and the row elemental,
       poison for at least 10 frames; a plain combat of the attack (SKILLS_AllocTransformSkillCombat) lands
       first. 150: a monster's Smite is its A2 attack alone (MONSTERMODE_UpdateModeAttackStats(A2), nothing
       of the row; PD2's 103B10A0 keeps that branch)."""
    sid = c.skill_id(sk.get("skill", ""))
    ed_col, flat_col, src, row, per_cast = None, None, 128, True, None
    if fn == 158:       # D511.1: PD2's Bash lands its srvstfunc's combat (6FCFED30), as 2 does
        el = [k for k, v in atk["dmg"].items() if k != "physical" and any(v)]
        if el:
            return {"not_added": "half its landed hits add a knockback blow of its attack's elemental damage "
                                 "alone (hit flag 1), not added to the first"}
        fn, per_cast = 2, "half the hits that land add a knockback blow that deals nothing (no elemental attack)"
    if fn == 162:       # D511.1: Joust's strike: dwEnDmgPct = calc1, no roll of its row, SrcDam
        ed_col, src, row = "calc1", num(sk.get("SrcDam", "")) or 128, False
        crit = min(max(c.formula(sid, "calc2", level), 0), CRIT_CAP)
        per_cast = f"a {crit}% chance of a critical strike, which doubles the physical part"
    elif fn == 2:
        st = num(sk.get("srvstfunc", ""))
        if st not in BASH_STARTS:
            return {"not_added": f"srvdofunc 2 lands what its srvstfunc {st or 'none'} made, not read"}
        if mo.ETYPE.get(sk.get("EType", "").strip().lower()) and c.formula(sid, "calc4", level) > 0:
            return {"not_added": "it converts part of its physical damage (calc4), not worked out"}
        ed_col, flat_col, src = "calc1", "calc2", num(sk.get("SrcDam", "")) or 128
    elif fn == 109:
        ed_col, per_cast = "calc2", "a hit each strike of its sequence"
    elif fn == 121:
        ed_col, per_cast = "calc1", "each bite after a hit of its attack alone (its mode's attack line)"
    else:
        if stats_of is None:
            raise Unevaluable("Smite hits with the A2 attack, which was not given")
        atk, row, per_cast = stats_of("A2"), False, "its A2 attack, whichever mode it swings in"
    base = _raw_skill(c, sk, level, phys=False) if row else {"dmg": {"physical": [0, 0]}, "plen": 0}
    if fn == 121 and base["plen"]:
        base = {**base, "plen": max(base["plen"], 10)}       # SKILLS_SrvDo121_Rabies: at least 10 frames
    if num(sk.get("HitFlags", "")) & NO_ATTACK_HITFLAG:
        raw, how = base, "its row alone (hit flag 2: no attack)"
    else:
        pct = max(c.formula(sid, ed_col, level) if ed_col else 0, MIN_DAMAGE_PCT)   # D743.3
        a = {"dmg": dict(atk["dmg"]), "plen": atk["plen"]}
        a["dmg"]["physical"] = [v + v * pct // 100 for v in atk["dmg"].get("physical", [0, 0])]
        raw = _with_attack(base, a, src)
        own = any(el != "physical" and any(v) for el, v in base["dmg"].items())
        how = (f"its attack +{pct}%" if pct else "its attack") + (" and its row's elemental damage" if own else "")
    if flat_col:
        add = c.formula(sid, flat_col, level) << 8
        raw = {**raw, "dmg": {**raw["dmg"], "physical": [v + add for v in raw["dmg"].get("physical", [0, 0])]}}
    dmg, frames = _points(raw)
    if not dmg:
        return {"not_added": "it deals no damage"}
    return {"damage": dmg, "poison_frames": frames, "by": how, **({"per_cast": per_cast} if per_cast else {})}


def _curse(t: Tables, c: SkillCalc, sk: dict, level: int) -> dict:
    stats = {}
    for i in range(1, 7):
        st = sk.get(f"aurastat{i}", "").strip()
        if not st:
            continue
        try:
            stats[st] = c.formula(c.skill_id(sk.get("skill", "")), f"aurastatcalc{i}", level)
        except Unevaluable:
            stats[st] = None
    return stats


# Words for the curse stats ItemStatCost gives no text (no descfunc, so no item ever shows them): wording only,
# every number is the curse's aurastatcalc (D1490.1). sheet.py counts skill_armor_percent with item_armor_percent
# (defense %), velocitypercent as walk/run speed and attackrate as the attack speed skills give.
CURSE_WORDS = {"skill_armor_percent": "{v:+d}% Defense", "velocitypercent": "{v:+d}% Movement Speed",
               "attackrate": "{v:+d}% Attack Speed"}
CURSE_NO_STAT = "the game's tables give this curse no stat"


def curse_words(t: Tables, stats: dict) -> list[str]:
    """A curse's stats as the item pages word them (tooltip.stat_lines, "All Resistances -75"), then the stats
    no item shows in CURSE_WORDS's plain words; [CURSE_NO_STAT] when its Skills.txt row names no aurastat
    (Baal's Blood Mana). Never a raw stat key (D1490.1)."""
    from ..tooltip import stat_line_info     # lazy: the fight cards load without the tooltip's string tables
    if not stats:
        return [CURSE_NO_STAT]
    known = [{"id": t.stat(k).id, "stat": k, "value": v} for k, v in stats.items()
             if v is not None and t.stat(k) is not None]
    info = stat_line_info(t, known) if known else []
    worded = set().union(*(ids for _l, ids, _c in info)) if info else set()
    lines = [x[0] for x in info]
    unread = 0
    for k, v in stats.items():
        sd = t.stat(k)
        if v is None:
            unread += 1
        elif sd is None or sd.id not in worded:
            if k in CURSE_WORDS:
                lines.append(CURSE_WORDS[k].format(v=v))
            else:
                unread += 1
    if unread:
        lines.append(f"{unread} more stat{'s' if unread > 1 else ''} the tool cannot word or work out")
    return lines


def _skills(t: Tables, r: dict, d: int, attacks: dict, extra: int = 0) -> list[dict]:
    """`extra`: skill levels on top of the difficulty's bonus (uber_difficulty's item_allskills, D493.1)."""
    bonus = num((t.extra("DifficultyLevels.txt")[d:d + 1] or [{}])[0].get("MonsterSkillBonus", "")) + extra
    c = SkillCalc(t, {})
    out = []
    for k in range(1, 9):
        key = r.get(f"Skill{k}", "").strip()
        base = num(r.get(f"Sk{k}lvl", ""))
        sk = mo._skills_by_key(t).get(key.lower()) if key else None
        if sk is None or base <= 0:     # Monster.cpp: a Sk*lvl of 0 is no skill
            continue
        level = base + bonus
        mode = r.get(f"Sk{k}mode", "").strip()
        entry: dict = {"skill": key, "mode": mode, "level": level}
        if num(sk.get("srvdofunc", "")) == mo.CURSE_FUNC:
            entry["curse"] = _curse(t, c, sk, level)
            entry["curse_lines"] = curse_words(t, entry["curse"])
            out.append(entry)
            continue
        summon = sk.get("summon", "").strip()
        if summon:
            base_row = _row(t, summon)
            entry["summons"] = summon
            if base_row is not None:
                entry["summon_deals"] = mo._damage(t, base_row, summons=False)["types"]
            out.append(entry)
            continue
        if num(sk.get("srvdofunc", "")) in NO_DAMAGE_FUNCS or (
                num(sk.get("srvdofunc", "")) == TELEPORT_FUNC and not sk.get("srvmissilea", "").strip()):
            continue
        src = attacks.get(mode.upper(), {})
        sources = _sources(t, c, key, level, set(), src)
        if not sources:
            continue                    # teleports and the like: nothing a resistance stops
        hit_mode = CHARGE_MODES.get(class_id(t, r), "A1") if num(sk.get("srvdofunc", "")) == CHARGE_FUNC else mode
        try:
            hit = _per_hit(t, c, sk, level, _mode_stats(t, r, d, hit_mode), lambda m: _mode_stats(t, r, d, m),
                           _thrown(r, key))
        except Unevaluable as e:
            hit = {"not_added": str(e)}
        if hit.get("damage"):
            entry["per_hit"] = hit
        else:                           # D492.1: its code does not settle the sum, so each source apart
            entry["not_added"] = hit.get("not_added") or "no damage per hit"
            entry["sources"] = sources[:MAX_SOURCES]
            if len(sources) > MAX_SOURCES:
                entry["sources_total"] = len(sources)
        out.append(entry)
    return out


def _thrown(r: dict, key: str) -> str:
    """The missile a monster's Double Throw throws (10371CF0, D585.1): the MonStats Miss column of the mode
    of its first skill slot that holds the skill; another mode, none."""
    k = next((k for k in range(1, 9) if r.get(f"Skill{k}", "").strip().lower() == key.lower()), 0)
    col = THROW_MISS_COLS.get(r.get(f"Sk{k}mode", "").strip().upper()) if k else None
    return r.get(col, "").strip() if col else ""


def class_id(t: Tables, r: dict) -> int:
    """The game's class id of a MonStats row: the row number without the "Expansion" divider, as drops counts
    it (Tables.monster_rows), not hcIdx, which leaves it from class 1198 on (D1253.2, D1257.1)."""
    return t.monster_class(r)


def uber_life(life: int, u: int, boss: bool) -> int:
    """Maximum life after 103811D0 (D493.1), from the stock life in points (Monster.cpp: kept as life << 8).
    The 20% steps are worked out from the low 32 bits of the multiplied life read as a signed number, so a
    life past INT_MAX / 256 after the multiplier (Lucion's 2,400,000 x 4) gets smaller with each u."""
    v = life << 8
    if u > 0:
        base = v * UBER_LIFE_X[0 if boss else 1]
    else:
        base = v * UBER_LIFE_U0[0] // UBER_LIFE_U0[1]
    low = base & 0xFFFFFFFF
    low = low - (1 << 32) if low > INT_MAX else low
    step = low * float(UBER_LIFE_STEP) / 100
    step = INT_MAX if step > INT_MAX else int(step)          # cvttsd2si: toward zero
    add = (step * u + (1 << 31)) % (1 << 32) - (1 << 31)     # imul: 32 bits
    total = base + add
    return (total if 0 <= total <= INT_MAX else INT_MAX) >> 8


def uber_scaling(t: Tables, r: dict, d: int, u: int) -> dict | None:
    """What uber_difficulty `u` gives monster row `r` (103811D0, D493.1), None for a monster it leaves
    alone. With no other player through the portal; `per_other_player` is what each one adds."""
    cid = class_id(t, r)
    if cid not in UBER_SCALED:
        return None
    boss = cid in UBER_BOSSES
    stock = mo._scaled(t, r, d, _level(r, d))["life"]
    out = {"uber_difficulty": u, "life": [uber_life(v, u, boss) for v in stock],
           "life_rule": (f"x {UBER_LIFE_X[0 if boss else 1]}, then + {UBER_LIFE_STEP}% of that per point" if u
                         else f"x {UBER_LIFE_U0[0]}/{UBER_LIFE_U0[1]}"),
           "skill_levels": UBER_SKILLS * u}
    mult = UBER_LIFE_X[0 if boss else 1]
    plain = [min(v * mult * (100 + UBER_LIFE_STEP * u) // 100, INT_MAX >> 8) for v in stock]
    if u and out["life"] != plain:
        out["life_rule"] += (f": the game adds the steps in 32 bits, which this life overflows, so it has "
                             f"{_span(*out['life'])}, not {_span(*plain)}")
    if boss:
        out["stats"] = {k: a * u for k, (a, _b) in UBER_BOSS_STATS.items()}
        out["per_other_player"] = {k: b for k, (_a, b) in UBER_BOSS_STATS.items()}
    return out


def monster_card(t: Tables, r: dict, d: int = 2, uber_difficulty: int | None = None) -> dict:
    """One monster's part of a card: its level, life, attacks, skills and the types it deals. With
    `uber_difficulty` (any u the game code takes; fight_card takes 0-2), a monster it scales (D493.1) gets `uber` and its skills the levels it adds."""
    dm = mo._damage(t, r)
    attacks = _attacks(t, r, d)
    uber = uber_scaling(t, r, d, uber_difficulty) if uber_difficulty is not None else None
    out = {"name": mo._mon_name(t, r), "id": r.get("Id", "").strip(), "level": _level(r, d),
           "life": mo._scaled(t, r, d, _level(r, d))["life"],
           "deals": dm.get("with_summons") or dm["types"], "attacks": attacks,
           "skills": _skills(t, r, d, attacks, uber["skill_levels"] if uber else 0)}
    if uber:
        out["uber"] = uber
    return out


# ---- what a character takes --------------------------------------------------------

def defenses(sheet: dict, difficulty: str = "hell") -> dict:
    """The defender's numbers the card uses, read from a character sheet (sheet.py)."""
    res = sheet.get("resistances") or {}
    other = sheet.get("other") or {}
    val = lambda k: int((other.get(k) or {}).get("value") or 0)   # noqa: E731
    out = {"resistances": {}, "damage_reduced_pct": min(val("damageresist"), PHYS_DR_CAP),
           "damage_reduced": val("normal_damage_reduction"), "magic_damage_reduced": val("magic_damage_reduction")}
    for el in ELEMENTS:
        r = res.get(el) or {}
        by = ((r.get("by_difficulty") or {}).get(difficulty) or {})
        # D655.1: the sheet's maximum (75 + the max bonus) is at most 90 in PD2's resist pass, not the stock 95
        mx = min(r["max"], HARD_MAX_RES) if isinstance(r.get("max"), int) else HARD_MAX_RES
        v = by.get("value", 0)
        out["resistances"][el] = {"value": min(v, mx), "max": mx, "uncapped": by.get("uncapped", v)}
    # D655.1: magic too is at most 75 + maxmagicresist (stat 38) and never above 90, with no difficulty penalty
    mx = min(BASE_MAX_RES + val("maxmagicresist"), HARD_MAX_RES)
    out["resistances"]["magic"] = {"value": max(-100, min(val("magicresist"), mx)), "max": mx}
    return out


def taken(dfn: dict, el: str, lo: int, hi: int) -> list[int]:
    """What a hit of `el` damage lo-hi leaves after the defender's reductions (SUnitDmg.cpp order)."""
    def one(v: int) -> int:
        if el == "physical":
            v = max(0, v - dfn["damage_reduced"])
            return v * (100 - dfn["damage_reduced_pct"]) // 100
        if el != "poison":
            v = max(0, v - dfn["magic_damage_reduced"])
        r = min((dfn["resistances"].get(el) or {}).get("value", 0), 100)
        return v * (100 - r) // 100
    return [one(lo), one(hi)]


# D2Game 6FCFC142: a flat reduction x the hit's DamageRate / 1024 (D604.1)
RATE_BASE = _brain("missile-damage-rate-scales-flat-reduction", "damage_rate_base")


def flat_256ths(red: int, rate: int = 0) -> int:
    """A flat reduction ("damage reduced by", "magic damage reduced by") in 256ths, as the stock resist pass
    D2Game 6FCFC0B0 fills it (D604.1): the stat << 8, and when that is above 0 and the hit carries a DamageRate
    (damage record +0x54, the missile's stat 327 damage_framerate) x rate / 1024 (6FC214D0, truncated)."""
    v = red << 8
    return v * rate // RATE_BASE if v > 0 and rate > 0 else v


def taken_256ths(dfn: dict, el: str, lo: int, hi: int, rate: int = 0) -> list[int]:
    """What a hit of `el` damage lo-hi in 256ths leaves after the defender's reductions, in 256ths: PD2's
    per-type step 10302CB0 (flat reduction at least 0, then the resistance), the flat part scaled by the
    hit's DamageRate (flat_256ths)."""
    def one(v: int) -> int:
        v = max(0, v)
        if el == "physical":
            v = max(0, v - flat_256ths(dfn["damage_reduced"], rate))
            return v * (100 - dfn["damage_reduced_pct"]) // 100
        if el != "poison":
            v = max(0, v - flat_256ths(dfn["magic_damage_reduced"], rate))
        r = min((dfn["resistances"].get(el) or {}).get("value", 0), 100)
        return v * (100 - r) // 100
    return [one(lo), one(hi)]


def _taken_all(dfn: dict, dmg: dict) -> dict:
    return {el: taken(dfn, el, *lohi) for el, lohi in dmg.items()}


def _taken_hit(dfn: dict, h: dict, n: int = 1) -> dict:
    """What `n` hits of per-hit entry `h` leave (n = 25: a second of a per-frame fire). An entry with its
    256ths (`damage_256ths`, D604.1) is worked in 256ths with its DamageRate, life being kept in 256ths;
    any other in whole points, as before."""
    raw = h.get("damage_256ths")
    if not raw or (n == 1 and not h.get("damage_rate")):
        return _taken_all(dfn, h["damage"])
    out = {}
    for el, lohi in h["damage"].items():
        if el in raw:
            lo, hi = taken_256ths(dfn, el, *raw[el], h.get("damage_rate", 0))
            lohi = [(lo * n) >> 8, (hi * n) >> 8]
        out[el] = lohi
    return out


def _rated(hit: dict, m: dict, raw: dict) -> dict:
    """Give a hit of missile `m` that touches you (the missile hit handler, PD2's 103061E0) the
    Missiles.txt DamageRate it carries (D604.1: stat 327 set at creation, 6FC8FEA0; copied into the damage
    record by PD2's hit result 10301FF0) and its 256ths, so the card scales the flat reductions by it."""
    rate = num(m.get("DamageRate", ""))
    if rate > 0 and hit.get("damage"):
        hit["damage_rate"] = rate
        hit["damage_256ths"] = {el: list(v) for el, v in raw["dmg"].items() if el != "poison" and (v[0] or v[1])}
    return hit


# ---- the card --------------------------------------------------------

def _fmt(dmg: dict, frames: int = 0) -> str:
    return ", ".join((f"{el} {lo}-{hi}" if lo != hi else f"{el} {lo}")
                     + (f" over {frames} frames" if el == "poison" and frames else "")
                     for el, (lo, hi) in dmg.items())


def total(dmg: dict) -> list[int]:
    """One hit's damage of every type summed (D492.1): what the hit costs in life, its poison included
    (spread over its frames)."""
    return [sum(v[0] for v in dmg.values()), sum(v[1] for v in dmg.values())]


def _span(lo: int, hi: int) -> str:
    return f"{lo}" if lo == hi else f"{lo}-{hi}"


def _hit_text(dmg: dict, frames: int, dfn: dict | None, hit: dict | None = None) -> str:
    """"fire 1500-1750, physical 35-45 = 1535-1795 a hit (you take ... = ...)"; one type: no sum. `hit`: a
    per-hit entry, whose DamageRate scales the flat reductions (D604.1)."""
    text = _fmt(dmg, frames) + ("" if len(dmg) < 2 else f" = {_span(*total(dmg))}") + " a hit"
    if dfn:
        took = _taken_hit(dfn, hit) if hit else _taken_all(dfn, dmg)
        text += f" (you take {_fmt(took)}" + ("" if len(took) < 2 else f" = {_span(*total(took))}")
        if hit and hit.get("damage_rate") and (dfn["damage_reduced"] > 0 or dfn["magic_damage_reduced"] > 0):
            text += f"; DamageRate {hit['damage_rate']}: your flat reductions count {hit['damage_rate']}/{RATE_BASE}"
        text += ")"
    return text


def _per_hit_text(x: dict, dfn: dict | None) -> str:
    """One hit of a per-hit entry, with a per-frame fire's second (and what a second leaves you, D604.1)."""
    text = _hit_text(x["damage"], x.get("poison_frames", 0), dfn, x)
    if x.get("per_second"):
        text += f" ({_fmt(x['per_second'])} a second"
        if dfn:
            took = _taken_hit(dfn, x, FRAMES_PER_SECOND)
            text += f", you take {_fmt(took)}"
        text += ")"
    text += f", {x['per_cast']}" if x.get("per_cast") else ""
    return text + (f"; {hits_text(x['hits'])}" if x.get("hits") else "")   # D695.1


def _lines(m: dict, dfn: dict | None) -> list[str]:
    """The monster's attacks and skills as short lines, one number a hit:
    "A1: physical 370-380, cold 100 = 470-480 a hit (you take ...)"."""
    lines = []
    for mode, a in m["attacks"].items():
        frames = (a.get("frames") or {}).get("poison", 0)
        head = f"{m['name']} {mode}: "
        if not a["damage"]:
            lines.append(head + ", ".join(a.get("effects") or []))
            continue
        lines.append(head + _hit_text(a["damage"], frames, dfn) + "".join(f", {e}" for e in a.get("effects") or []))
    for s in m["skills"]:
        head = f"{m['name']} {s['skill']} (level {s['level']})"
        if "curse" in s:
            lines.append(f"{head}: curse, " + ", ".join(s.get("curse_lines") or [CURSE_NO_STAT]))
        elif "summons" in s:
            lines.append(f"{head}: summons {s['summons']} ({', '.join(s.get('summon_deals') or []) or 'no damage'})")
        elif "per_hit" in s:
            h = s["per_hit"]
            lines.append(f"{head}: " + "; also ".join(        # D561.1: each hit of the skill, its own number
                _per_hit_text(x, dfn) for x in [h] + h.get("also", [])))
        else:
            parts = []
            for src in s["sources"]:
                if "damage" in src:
                    p = f"{src['from']}: {_fmt(src['damage'], src.get('poison_frames', 0))}"
                    if dfn:
                        p += f" (you take {_fmt(_taken_all(dfn, src['damage']))})"
                else:
                    p = f"{src['from']}: not worked out"
                parts.append(p)
            lines.append(f"{head}: not added up, {s['not_added']}: " + "; ".join(parts))
    if not lines:
        lines.append(f"{m['name']}: no attack or skill damage in the tables")
    return lines


def uber_fight(t: Tables, f: dict) -> bool:
    """Whether uber_difficulty scales a monster of fight `f` (D493.1): Diablo Clone, Rathma, Lucion."""
    return any(class_id(t, _row(t, mid)) in UBER_SCALED for mid in f["ids"] if _row(t, mid) is not None)


def _uber_line(m: dict) -> str:
    """One line: "Lucion: uber_difficulty 1: life 8164556 (stock 2400000; x 4, ...), skill levels +4, ..."."""
    u = m["uber"]
    text = (f"{m['name']}: uber_difficulty {u['uber_difficulty']}: life {_span(*u['life'])} "
            f"(stock {_span(*m['life'])}; {u['life_rule']})")
    if u["skill_levels"]:
        text += f", skill levels +{u['skill_levels']} (counted above)"
    st = u.get("stats") or {}
    if st:
        ab = {k: v for k, v in st.items() if "absorb" in k and v}
        if ab:
            text += ", absorbs " + ", ".join(f"{ABSORB_NAMES[k]} {v}%" for k, v in ab.items())
        if st.get("item_poisonlengthresist"):
            text += f", poison length reduced {st['item_poisonlengthresist']}%"
        per = u["per_other_player"]
        text += (f"; each other player its portal took in adds {per['item_absorbfire_percent']}% to each absorb, "
                 f"{per['damageresist']}% damage reduced, {per['item_poisonlengthresist']}% poison length reduced")
    return text


def fight_card(t: Tables, query: str | dict, difficulty: str | None = "hell", sheet: dict | None = None,
               uber_difficulty: int | None = None) -> dict:
    """The card of fight `query` (a fight key or name, or one of its monsters; or a fights() entry). With
    a character's `sheet`, what he takes per hit. `uber_difficulty` (0-2, D614.1: the stat of the item that opened
    Diablo Clone's, Rathma's or Lucion's fight; None = 0, said so on the card) scales those three fights'
    monsters (D493.1) and does nothing elsewhere. ValueError for a name no fight has, or a bad u."""
    f = query if isinstance(query, dict) else find_fight(t, query)
    if f is None:
        raise ValueError(f"no endgame fight matches {str(query)[:40]!r}; fights: "
                         + ", ".join(x["key"] for x in fights(t)[:len(UBER_FIGHTS)]) + " and the map bosses")
    if uber_difficulty is not None and (not isinstance(uber_difficulty, int) or isinstance(uber_difficulty, bool)
                                        or not 0 <= uber_difficulty <= drops.UBER_DIFFICULTY_MAX):
        raise ValueError(drops.UBER_DIFFICULTY_REFUSED)
    d = difficulty_index(difficulty)
    d = 2 if d is None else d
    diff = DIFFICULTIES[d]
    scaled = uber_fight(t, f)
    u = (uber_difficulty or 0) if scaled else None
    mons = [monster_card(t, _row(t, mid), d, u) for mid in f["ids"] if _row(t, mid) is not None]
    deals: set = set()
    curses: list = []
    lowers = False
    for m in mons:
        deals |= set(m["deals"])
        for s in m["skills"]:
            if "curse" in s:
                curses.append(f"{m['name']} {s['skill']}: curse, " + ", ".join(s.get("curse_lines") or [CURSE_NO_STAT]))
                lowers |= any(k in RESIST_STATS and (v or 0) < 0 for k, v in s["curse"].items())
    deals_l = mo._order(deals)
    res = [el for el in ELEMENTS if el in deals]
    pen = mo._resist_penalty(t).get(diff, 0)
    needs = []
    if "physical" in deals:
        needs.append(f"physical: damage reduced % (at most {PHYS_DR_CAP}) and damage reduced by")
    for el in res:
        needs.append(f"{el} resistance up to its maximum ({diff} penalty {pen}), and a higher maximum {el} "
                     "resistance")
    if "magic" in deals:
        needs.append("magic: magic resistance (no difficulty penalty) and magic damage reduced by")
    if lowers and res:
        needs.append("its curse lowers resistances: resistance above the maximum (the sheet's uncapped value) "
                     "is what is left under it")
    card = {"fight": f["name"], "key": f["key"], "where": f["where"], "difficulty": diff,
            "monsters": [m["name"] for m in mons], "deals": deals_l, "resistances": res,
            "max_resistances": res, "needs": needs, "not_counted": [el for el in ELEMENTS if el not in deals]}
    if curses:
        card["curses"] = curses
    dfn = defenses(sheet, diff) if sheet else None
    if dfn:
        card["character"] = {"name": sheet.get("name"), "resistances": {
            el: dfn["resistances"][el] for el in res + (["magic"] if "magic" in deals else [])},
            "damage_reduced_pct": dfn["damage_reduced_pct"], "damage_reduced": dfn["damage_reduced"],
            "magic_damage_reduced": dfn["magic_damage_reduced"]}
    card["lines"] = [ln for m in mons for ln in _lines(m, dfn)]
    apart = [f"{m['name']} {s['skill']}" for m in mons for s in m["skills"] if "not_added" in s]
    if apart:
        card["not_added"] = apart     # D492.1: listed source by source, not one number a hit
    if scaled:
        card["uber_difficulty"] = u
        card["uber"] = [_uber_line(m) for m in mons if "uber" in m]
        if uber_difficulty is None:
            card["uber"].append(f"uber_difficulty 0 assumed: the stat of the item that opened {UBER_LEVELS}")
    card["detail"] = mons
    card["not_covered"] = list(NOT_COVERED) + ([UBER_NOT_COVERED] if scaled else [])
    return card


def fight_mates(t: Tables, target: dict, limit: int) -> list:
    """`target`'s `also` with the other monsters of the endgame fight its monster is in (by MonStats Id,
    D468.4): Uber Tristram's three, Rathma's four, the three Ancients. What the chat named is kept first;
    a list that is not a list is given back as it is, for fight_needs to refuse; at most `limit` names."""
    also = target.get("also")
    if also is not None and not isinstance(also, list):
        return also
    out = list(also or [])
    f = find_fight(t, target.get("monster") or "") if isinstance(target.get("monster"), str) else None
    if f is None or len(f["ids"]) < 2:
        return out
    named = {norm(target.get("monster") or "")} | {norm(x) for x in out if isinstance(x, str)}
    for mid in f["ids"]:
        if len(out) >= limit:
            break
        if not ({norm(mid), norm(mo._mon_name(t, _row(t, mid)))} & named):
            out.append(mid)
            named.add(norm(mid))
    return out


def card_for_target(t: Tables, target: dict, sheet: dict | None = None) -> dict | None:
    """The card of the fight a review's target names (its monster, else one of `also`), None when no
    endgame fight has it."""
    for q in [target.get("monster")] + list(target.get("also") or []):
        if isinstance(q, str):
            f = find_fight(t, q)
            if f is None:   # a table name the chat typed ("Diablo Clone" is not a fight key on a bare build)
                try:
                    found = mo.monster_info(t, q, target.get("difficulty") or "hell")["monsters"]
                except ValueError:
                    found = []
                m = found[0] if found else {}
                f = find_fight(t, m.get("id") or "") or find_fight(t, m.get("name") or "")
            if f is not None:
                return fight_card(t, f, target.get("difficulty") or "hell", sheet, target.get("uber_difficulty"))
    return None

