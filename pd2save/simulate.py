"""Build damage simulator: "which build does more damage on paper?" (Forge card #244, D244.1).

Pure and read-only, like sheet.py and damage.py, on which it is built: the effective sheet gives
each character's stat totals and skill levels (DECISIONS 47), damage.py the damage of one hit
(DECISIONS 64, card #258), gamedata.breakpoints the frames of each attack and cast (DECISIONS 57,
card #247), gamedata.monsters the target's level, life, defense and resistances (DECISIONS 40).
This module adds what turns a hit into damage per second against a target, and says where each
rule comes from:

* Skill tooltip at the character's real level: the skill panel (skillinfo, DECISIONS 35/59) drawn
  at hard points + bonus levels, with stat('x'.accr) reading the character's own totals (items
  included: the game reads the unit's stat) and skill('X'.lvl) the other skill's level with
  bonuses (skill('X'.blvl) stays the hard points, as synergies are).
* Charge-up skills (Skills.txt `progressive`): each charge's payload is SkillDesc.txt
  p<n>dmelem / p<n>dmmin / p<n>dmmax, the columns the game draws a charge-up skill's damage from,
  at the skill's level with bonuses; the element's +% skill damage is added when the formula does
  not already read it (enma/exma and stat('passive_*_mastery') do). A charge hit = the weapon hit
  (damage.py) + that payload. Tiger Strike's charges add their panel's "Damage +N%" lines instead,
  and on the finisher the three held charges add the third line (charges x Skills.txt calc1, once
  per hit, in the same sum as the finisher's own damage %; Forge #354, D354.1, ProjectDiablo.dll
  and D2Game.dll read).
* Charge cycle (D281.1; PD2 patch notes S2, S5, S8, see CYCLE_SOURCE): a charge-up attack casts the
  stage it is on (1, 2, 3) and builds a charge; the three charges are kept, and a finishing move
  (Skills.txt `finishing`: the plain attack, Dragon Claw ...) casts all three stages on each of its
  hits and consumes them. Damage per second is that cycle: three charge-up attacks and one
  finisher, with the build's best finisher; each charge's damage is still listed. With a weapon
  in each hand the plain attack as the finisher is the main hand's swing in one cycle and the off
  hand's Left Hand Swing in the next, timed by each hand's frames: Left Hand Swing casts the
  stages too (the game's one attack code for both, D404.1) but keeps the charges (PD2's hook
  1036EE20 uses them up only for the Skills.txt `finishing` skills; D448.1), so when it pays the
  cycle goes on with the main hand's Attack, which casts them again and uses them up: three
  charge-ups and both swings.
* What the game code fixes on a cycle (Forge #897): a charge-up attack that misses builds no charge and a
  finisher that misses keeps them, so each is made again until it lands, on average (Dragon Claw's claws cast the
  stages hit or miss and the second uses them up; Dragon Talon's first kick that lands carries them; D897.4).
  Held charges add their progressive_tohit (50 a charge, Phoenix Strike 25) to every melee roll, the later stages'
  too (D897.1); Fists of Fire's turn lvl x 3 % of a landed hit's physical into fire after the critical roll
  (D897.2); a stage's missiles hit the one target as often as the code fixes (D897.6). With a weapon in each hand
  the roll reads the list last switched on: the main weapon's in a cycle, the strike before's in a sequence (D897.3).
* Mixed charge-ups (D449.1; PD2's one charge-up attack, ProjectDiablo.dll 103B2CD0, D416.2): an attack
  lands as the most charges held by any charge-up skill + 1, so the n-th attack of a cycle is stage n
  whichever skill makes it, each skill holds the stage of its last attack and the finisher casts
  stages 1 to n of each one held. Every order of the build's charge-up skills with every finisher is
  tried; the best is a row of its own ("A + B", kind "charge-up combo") when it beats each of its
  skills' own cycle. Tiger Strike's held charges add their damage % to the other skill's hits too
  (D2Game 6FCB22A0 walks every progressive state, D449.2).
* Rates: attacks 25 / frames per action from the breakpoints module with the sheet's own inputs
  (IAS, weapon, off-hand, form, skill IAS); multi-hit attacks (rollback, sequences) give hits per
  action from its `per_hit`. A plain dual-wield attack alternates hands: two attacks per main-hand
  + off-hand frames (D360.1), each swing with its own weapon's hit (D403.1) and its own chance to
  hit (D435.1: that weapon's mastery, the other weapon's to-hit affixes off). Spells 25 / max(cast frames, Skills.txt `delay`), and so
  is any skill with a delay, a kick or weapon skill too, the delay a calc at the skill's level (PD2's cooldown,
  D760.1). The game runs at 25 frames per second.
* Hit chance (attacks only; spells always land): D2MOO SUNITDMG_IsHitSuccessful, integer at
  each step: to-hit = AR (+ flat AR against demons/undead) x (100 + item AR % + the skill's ToHit
  % + weapon mastery to-hit on melee hits) / 100; factor = 100 x to-hit / (to-hit + defense);
  2 x clvl x factor / (clvl + mlvl), 5-95 %. Defense: ignore target defense makes it 0 except on
  uniques, superuniques and bosses; -% target defense (at most 100) is halved on bosses and
  superuniques (Forge #244 third run, D244.2). PD2's wiki gives no change to any of it.
* The target (D244.2): its MonStats.txt row; champion/unique modifiers raise its resistances as
  the sheet's target does (damage.py, D285.1), a superunique taking its SuperUniques.txt Mod1-3
  without a roll plus the random ones given (one per difficulty step, D2MOO
  D2GAME_SpawnSuperUnique); champions, uniques and superuniques get the MonUMod.txt life bonus
  (MONSTERUNIQUE_UMod2_HealthBonus). Weapon hits get +% damage to undead/demons (D267.1).
* Resistances (PD2 wiki "Game Mechanics" > Reducing Resistances, revision 24080, 2026-10-16;
  damage.effective_resistance, the sheet's rule): effects that lower a resistance (curses and
  enemy auras: Lower Resist, Conviction, Amplify Damage, Decrepify ...) are halved, each rounded
  down, when the target has 100 or more; pierce (-% enemy resistance on items and passives)
  applies only once the target is under 100; the part that goes below 0 is then halved; never
  below -100. Physical resistance follows the same rule.
* Crushing blow (PD2's code, brain entry crushing-blow-pd2-divisors, D550.1): a fraction
  (1 + efficiency %) / ((divisor + 1.4 x (players - 1)) x 1.5 for ranged) of the target's current life,
  less its damage resist (curses and auras count, pierce does not; none at 100 or more); divisor
  8, for a prime evil (MonStats primeevil) 70 + 10 x missing life %, but 30 for a prime-evil map
  or dungeon boss (PD2's 46, drops.MAP_BOSSES); at most 100 % chance.
* Open wounds (PD2's code, brain entry open-wounds-damage-pd2-formula, D550.2): damage per
  second by character level (the wiki's table, which the code's base matches), plus 125/256 of
  "+X open wounds damage per second" (deep_wounds: 5 x it a frame in 256ths of life); each
  attacker has one list on the target that every proc renews for 5 s and that builds to 3 stacks,
  so procs less than 5 s apart keep 3 on (D654.2); damage resist less physical pierce
  (passive_phys_pierce) reduces it, none at 100.
* Monster life with players: +70 % of its life per player after the first (PD2 rewrites the stock
  table's 50, brain entry monster-life-bonus-70-percent-per-extra-player, D654.1). Time to kill is
  an expected-value run of the
  hits (crushing blow taking its share of what is left), so builds compare on one number.

Kicks, physical spells, conversions, the blade skills and summons (Forge #282, D282.1): their hits
come from damage.py like every other; Blade Shield strikes once per Skills.txt perdelay while it
lasts (its per second); a kick can be the finisher of a charge cycle (its first kick carries the
charges).

Summoned monsters (Forge #318, D318.1; pd2save/summons.py): skeletons, golems, wolves, the Grizzly
and ravens hit with their own MonStats/MonLvl damage and the summoning skill's stats, at the
target's difficulty (Hell with none); their per second is their own attack animation and AI
pace, their hit chance their own attack rating and level against the target's full defense; only
their own critical hits (MonStats Crit) and pierce count, never the character's, nor its open
wounds or crushing blow. dps is one summon's; dps_all all the skill keeps (petmax). Traps, Hydra
and Blade Sentinel still get no per second. The auras on them (Forge #346, D346.1): a spirit's, the
mercenary's, the party's and the character's own raise their hit, attack rating, pace (Fanaticism)
and give them deadly strike (Spirit of Barbs); the Fire Golem's Holy Fire is its `pulse`: its own
per second, always landing, added to the golem's dps. Skeletal Mages, Skeleton Archers and the
Plague Poppy (Forge #344, D344.1) attack with a missile skill of their own: a mage has one of four elements at
random, so its rows are one per element and its per second their mean; a missile without ToHit
always lands; the Poppy's poison is damage over time and its hit lowers the target's poison
resistance for that poison. The Valkyrie and the Shadows (Forge #345,
D345.1) hit with the base items MonEquip.txt gives them, never with those items' random affixes:
the Valkyrie's Valk Power Strike, the Shadows' weapon hit (their skills: further down). PD2's own AI
code for them (Forge #374, D374.1 to D374.4): the Valkyrie and the Shadow Master never make a plain
Attack; the Valkyrie waits 15 frames on 1 turn in 4, which is in her per second; each holds its own
level of its class's masteries (Javelin and Spear Mastery, Claw Mastery), which is in the hit; the
Shadow Warrior's per second is the pace of the plain Attack it makes when neither copied skill is used.
The Shadows' skills (Forge #372, D372.1 to D372.4; pd2save/shadows.py): each skill a Shadow copies or
picks is worked out with the Shadow as the attacker (its claws, its own skill levels and stats) and
listed in the row's `pet_skills` with a dps "as if every turn were this skill" (a Shadow Warrior's
with the plain Attacks it makes while that skill's wait runs, Forge #450, D450.1); the row's own dps
stays the weapon hit alone, since how often a Shadow Master uses each skill is not a set chance.
The Shadow Warrior's weighted per second (Forge #416, D416.1 to D416.3; `pet_weighted` on its row,
beside `pet_skills`): its turns are shared out by the two skills on the save's left and right buttons
(PD2's 75% rolls: 15 turns in 32 each, 1 in 16 the plain Attack; the wait a skill sets, 18 frames + a
third of its delay, leaves only the plain Attack while it runs), the charge a charge-up skill is on is
followed from turn to turn (a landed attack builds the next and casts that stage, a miss none, a
fourth starts again at 1), and a finishing move that lands, the plain Attack too, casts every stage
built and uses the charges up (ProjectDiablo.dll read: none of that code asks who the attacker is).
The buttons are those of the moment the save was written; an imported character has Attack on both.
What a Shadow lays and casts on itself (Forge #415, D415.1 to D415.4): a trap or Blade Sentinel it
lays is the character's in the game's eyes, so its shot is the character's own trap's at the
Shadow's level of the skill (a `pet_skills` row of kind "trap", no dps: a trap's pace is not worked
out); its own Venom is poison on its weapon hits and kicks and its own Burst of Speed is in its
pace, both in the row's own dps and in each skill's.

Smite, Phoenix Strike (Skills.txt "Royal Strike") and Blade Dance (Forge #319, D319.1; ProjectDiablo.dll
read): Smite's hit is
damage.py's shield hit, which always lands, never crits and adds its own crushing blow chance and
efficiency (PD2's crushing blow code, ProjectDiablo.dll 10346A3A); Royal Strike is a charge-up like
the others (PD2's charge-up attack, srvdofunc 170, shared by all seven), its payloads the game's
Phoenix Strike missiles (D2MOO SrvDo040/143/041), one missile each, how many it fires said in the
notes; the meteor's burning ground (Forge #347, D347.1) is damage over time on charge 1, the panel's
per-second line for Skills.txt Param3 frames, counted whole per meteor that lands, scaled from the
panel's three flames to the flames the target's size is in on the impact point (D770.1); Blade Dance is the Whirlwind code (srvdofunc 76): a hit every Skills.txt Param3 frames, both
weapons each time when both hands hold a melee weapon (D2MOO SKILLS_SrvDo076_Whirlwind).

Not modelled, and said so in every answer: splash, pierce and chains onto other monsters, the hits
on one target that depend on where it stands, the summons NOT_MODELLED names, damage that
depends on a corpse
or on the target's own attacks, modifier effects other than resistances and life (a champion's or
unique's extra levels and defense, auras, Extra Strong...), attack rating against a monster type,
curse/aura uptime (everything toggled is always on), mana and movement, and every skill damage.py
lists in `not_computed`.
"""

from __future__ import annotations

import math

from .skillinfo import CharCalc, Describer, SkillCalc, Unevaluable
from .tables import _int

FPS = 25
# PD2 wiki, Game Mechanics > Open Wounds (revision 24080): damage per second by character level 1-99
OPEN_WOUNDS_DPS = (
    3, 4, 5, 6, 7, 8, 9, 10, 10, 11, 12, 13, 14, 15, 16, 17, 19, 21, 23, 25, 26, 28, 30, 32, 33,
    35, 37, 39, 40, 42, 45, 47, 50, 53, 55, 58, 61, 63, 66, 68, 71, 74, 76, 79, 82, 85, 89, 92, 96, 99,
    103, 106, 110, 113, 117, 120, 124, 127, 131, 134, 139, 143, 148, 152, 156, 161, 165, 170, 174, 178,
    183, 187, 191, 196, 200, 205, 209, 213, 218, 222, 227, 231, 235, 240, 244, 249, 253, 257, 262, 266,
    271, 275, 279, 284, 288, 293, 297, 301, 306)
OW_SECONDS, OW_STACKS = 5, 3
# Crushing blow, PD2's unit event function 16 (ProjectDiablo.dll 103469B0, build d966904eb5022c2e;
# brain entry crushing-blow-pd2-divisors): divisor 8; a primeevil monster 70 + 10 x missing life %,
# 30 when it is one of PD2's map and dungeon bosses; + the HP bonus for the player count / 50; x 1.5 from a missile
CB_DIVISOR, CB_PRIME_EVIL, CB_PRIME_EVIL_PER_PCT, CB_MAP_BOSS, CB_RANGED = 8, 70, 10, 30, 1.5
CB_HP_BONUS_DIVISOR = 50
# The monster life bonus % for each player after the first: the table of the stock MONSTER_GetHpBonus
# (D2Game 6FD1B614, build d966904eb5022c2e), which PD2 rewrites from 50 to 70 a player (2 players 70 ...
# 8 players 490); brain entry monster-life-bonus-70-percent-per-extra-player, D654.1
HP_BONUS_PER_PLAYER = 70
# Open Wounds, PD2's unit event function 15 (ProjectDiablo.dll 10346400; brain entry
# open-wounds-damage-pd2-formula): deep_wounds adds 5 x its value a frame in 256ths of life
OW_DEEP_PER_SECOND = 5 * FPS / 256   # = 125/256
ELEMENTS = ("physical", "fire", "cold", "lightning", "poison", "magic")
# monster stat -> resistance (MonStats Res* columns, as gamedata.monsters names them)
RES_STATS = {"damageresist": "physical", "fireresist": "fire", "coldresist": "cold",
             "lightresist": "lightning", "poisonresist": "poison", "magicresist": "magic"}
PIERCE = {"physical": "passive_phys_pierce", "fire": "passive_fire_pierce", "cold": "passive_cold_pierce",
          "lightning": "passive_ltng_pierce", "poison": "passive_pois_pierce", "magic": "passive_mag_pierce"}
DM_ELEM = {"fire": "fire", "ltng": "lightning", "cold": "cold", "frz": "cold", "pois": "poison", "mag": "magic"}
MASTERY = {"fire": "passive_fire_mastery", "lightning": "passive_ltng_mastery", "cold": "passive_cold_mastery",
           "poison": "passive_pois_mastery", "magic": "passive_mag_mastery"}
MAX_SKILLS = 16
MAX_WEIGHTED_HITS = 8   # the hits listed under a Shadow Warrior's weighted per second (all are in it)
MAX_BUILDS = 4
# Attack sequences (Skills.txt seqnum, as gamedata.breakpoints.ATTACK_SEQUENCES) whose two attack
# events strike once with each weapon when dual wielding: 11 Double Swing / Frenzy / Berserk,
# 16 Dragon Claw (its "ht2" two-claw sequence). Double Throw (15) is a throw.
DUAL_SEQUENCES = {11, 16}
# A skill whose start (srvstfunc 32, D2Game 6FC473C0) holds a combat and whose srvdofunc 9 (6FC49600) lands any
# held combat at its first event before striking: one hit more per sequence (S14: Berserk; D687.1)
START_COMBAT_LANDED = (32, 9)


def start_combat_landed(r: dict) -> bool:
    """Berserk's case: its srvstfunc 32 combat lands at the sequence's first event (D687.1)."""
    return (_int(r.get("srvstfunc")), _int(r.get("srvdofunc"))) == START_COMBAT_LANDED
MAX_TTK_HITS = 200000
# Missiles.txt pSrvHitFunc of a meteor: area damage, then its HitSubMissile1 as fire on the ground
# (D2MOO MISSMODE_SrvHit14_MeteorCenter_CatapultMeteor_RoyalStrikeMeteor; D347.1). PD2 leaves it stock,
# read in ProjectDiablo.dll (D367.1): D2Game 6FC5DEF0 is still in slot 14 of the hit table and the flame
# code is unpatched. It walks two tables of 18 offsets (D2Game 6FD1C8D0 / 6FD1C918) in steps of sHitPar2
# and makes one flame per entry, each lasting Skills.txt Param3 + (level - 1) x Param4 frames (Royal
# Strike: 18 flames, 25 frames). The three flames on one target in the panel's x 75 line are the panel's
# convention, not a number in the code.
METEOR_HITFUNC = 14
METEOR_FLAME_OFFSETS = 18
# The 18 flames' cells against the impact point (D2Game 6FD1C8D0 the x, 6FD1C918 the y; D761.1) and the
# flame's Missiles.txt Size (royalstrikemeteorfire), with the panel's three flames (D347.1).
METEOR_FLAME_CELLS = ((-2, 2), (-2, -2), (2, 0), (5, 0), (3, -3), (3, 0), (3, 3), (2, -1), (1, 1), (-1, -1),
                      (-1, 2), (-2, -4), (-2, -3), (-3, -1), (-4, 0), (-3, 1), (-3, 3), (-2, 4))
PANEL_FLAMES = 3
METEOR_ASSUMES = ("Meteor burning ground: it lands on the target's cell and the target stays in it; the size "
                  "sets the flames on it (MonStats2 SizeX, a player 2: 1 none, 2 three, 3+ five; D770.1).")
PLAYER_SIZE = 2   # D2Common 6FD80F80: a player's size is 2


def footprint_hit(missile_size: int, unit_size: int, dx: int, dy: int) -> bool:
    """D2Common's footprint test 10389 (6FDCF6A0; D761.1): whether a missile of `missile_size` on a cell
    hits a unit of `unit_size` dx, dy away. Sizes outside 1 to 3 on the missile find nothing; a unit's
    size counts at most 3 (6FDCF770) and size 0 is never in any shape. The shape is the jump table
    6FDCF8E8, by the two sizes added up."""
    if not 1 <= missile_size <= 3 or unit_size < 1:
        return False
    ax, ay = abs(dx), abs(dy)
    unit_size = min(unit_size, 3)
    total = missile_size + unit_size
    if total == 2:
        return ax == 0 and ay == 0
    if total == 3:
        return ax + ay <= 1
    if total == 4:
        return ax + ay <= 2 if missile_size == 2 else ax <= 1 and ay <= 1
    if total == 5:
        return (ax <= 2 and ay <= 1) or (ax <= 1 and ay <= 2)
    return ax <= 2 and ay <= 2


def meteor_flames_on(size: int, flame_size: int) -> int:
    """How many of a meteor's flames a target of `size` standing on the impact point is in (D761.1)."""
    return sum(footprint_hit(flame_size, size, dx, dy) for dx, dy in METEOR_FLAME_CELLS)


def target_size(t, row: dict) -> int:
    """A monster's size as the unit size function reads it (D2Common 6FD80F80 through 6FD513B0): its
    MonStats2 SizeX; a row with no MonStats2 row counts as 0."""
    key = (row.get("MonStatsEx", "") or "").strip().lower()
    m2 = next((r for r in t.extra("MonStats2.txt") if (r.get("Id", "") or "").strip().lower() == key), None)
    return _int((m2 or {}).get("SizeX"))
NOT_MODELLED = [
    "splash, pierce and chaining onto other monsters",
    "hits on one target that depend on where it stands (one counted): spread or random missiles (Multiple Shot, "
    "Charged Bolt, Twister), Poison Strike's clouds and some charge payloads (Claws of Thunder's bolts, Blades of "
    "Ice's wave, Fists of Fire's flames and orb, Cobra Strike's bolts)",
    "summons: Valkyrie's and Shadows' random item affixes; how often a Shadow Master uses each skill, its "
    "Fade, Cloak of Shadows and Blade Shield; traps', Hydra's and Blade Sentinel's pace",
    "monster modifiers beyond resistances and life (levels, defense, auras, Extra Strong...); a "
    "superunique's random ones unless given; attack rating vs a monster type",
    "curse and aura uptime: every toggled curse and aura is always on; mana, movement and the "
    "time between pulls",
    "dual wield: a Dragon Claw cut off before its second claw (counted as a full one)",
]


# Skills.txt prgdam 4: the progressive elemental pass, EMin/EMax and calc1 % of the physical (D2Game 6FCB18D0, D897.2)
PRGDAM_ELEMENTAL = 4
# PD2's Dragon Claw (srvdofunc 46, ProjectDiablo.dll 103AF210) runs its release 10304C00 for each claw whenever a combat
# record exists, which the claw sets up on a miss too, and 10304C00 never asks for the hit: both claws cast the stages
# hit or miss and the second uses the charges up (D897.4). Every other finisher releases only on a landed hit.
RELEASE_ON_MISS_DOFUNCS = frozenset((46,))
# Skills.txt weapsel 3: D2Common #10641 (6FD81B90, at 6FD81C59) picks the weapon by the parity of the unit's sequence
# position, odd the other one. A full Dragon Claw leaves 1 and an attack-mode start does not reset it, so the next
# weapsel-3 charge-up's first roll reads the off claw's list (D901.2, D903.1).
WEAPSEL_BY_POSITION = 3


def _convert(h: dict, pct: int, el: str) -> dict:
    """The hit with pct % of its physical moved to `el` after the critical roll (D897.2: the pass runs after
    the critical/deadly roll; the moved part keeps it, as D282.1's conversions)."""
    lo, hi = h["physical"]
    c_lo, c_hi = lo * pct // 100, hi * pct // 100
    els = {k: dict(v) for k, v in (h.get("elements") or {}).items()}
    cur = els.setdefault(el, {"min": 0, "max": 0})
    cur.update({"min": cur["min"] + c_lo, "max": cur["max"] + c_hi})
    was = cur.get("converted_physical") or [0, 0]
    cur["converted_physical"] = [was[0] + c_lo, was[1] + c_hi]
    out = {**h, "physical": [lo - c_lo, hi - c_hi], "elements": els}
    if "total" in h:
        out["total"] = list(h["total"])
    return out


# How many of a charge stage's missiles hit the one target (D897.6; brain charge-payload-hits-on-one-target), by the
# stage's missile (Skills.txt srvmissilea/b/c for stages 1/2/3): (on a size-1 target, on size 2 or more). They all
# start on the target's cell, and a moving missile tests only the cells it enters (D781.2), so a size-1 target (its own
# cell only, D2Common 10389) is missed by the novas and the chaos ice; one hit blocks the rest of the cast for NextHit
# frames (PD2's timer per player and missile, ProjectDiablo.dll 10306261). Phoenix Strike's chain lightning has no hit
# function ("*12" compiles to 64948; PD2's handler 103061E0 calls only 1 to 70) and no CollideKill: its 7 curving bolts
# fly on, one hits on frame 1, and only a bolt whose second turn roll is the largest (D2Game 6FCB1040) comes back
# through the target, on frames 37 to 42. A bolt moves 2 frames a straight path step and 3 a diagonal one (D2Common
# 6FD5CEB0, 6FD5D0A0) and the NextHit block is 4 frames, so a size-1 target, in the bolt's way 3 frames at most, takes
# one return hit (1.935 a cast), and a size 2 or more, in its way frames 37 to 42, room for two (2.354 a cast). Both
# are D901.1's per-frame replay of that code (brain phoenix-chain-lightning-third-hit-on-a-large-target, D902.1).
CHAIN_HITS_SIZE_1 = 1.935
CHAIN_HITS_LARGE = 2.354
PAYLOAD_HITS = {"royalstrikechainlightning": (CHAIN_HITS_SIZE_1, CHAIN_HITS_LARGE), "royalstrikechaosice": (0, 1),
                "boichaosice": (1, 1), "clawsofthundernova": (0, 1), "fistsoffirenova": (0, 1),
                "cobrastrikepoisoncloud": (1, 1)}
STAGE_MISSILE = {1: "srvmissilea", 2: "srvmissileb", 3: "srvmissilec"}


def payload_hits(t, sid: int, n: int, size: int) -> tuple[float | None, str]:
    """(hits on a target of `size`, the stage's missile) of stage n's missiles; None where the code does not fix
    it (D897.6)."""
    m = ((t.skills.get(sid) or {}).get(STAGE_MISSILE.get(n, ""), "") or "").strip().lower()
    if m not in PAYLOAD_HITS:
        return None, m
    one, more = PAYLOAD_HITS[m]
    return (one if size <= 1 else more), m


class SimError(ValueError):
    pass


def _avg(r) -> float:
    return (r[0] + r[1]) / 2 if r else 0.0


def tooltip(t, class_id: int, calc: CharCalc, sid: int, level: int) -> list[str]:
    """The skill panel's current-level lines at `level`, as the game draws them for this
    character (skillinfo.Describer with the character's calc)."""
    d = Describer(t, class_id, calc.points)
    d.calc = calc
    try:
        return [p for e in d.lines("desc", 6, sid, level, False) for p in e[5]]
    except Unevaluable:
        return []


# ---------------------------------------------------------------- one build's hits
class Build:
    def __init__(self, t, sheet_out: dict, keep: dict, label: str, target: dict | None = None):
        from . import damage, sheet as sh
        self.t, self.sh, self.label = t, sh, label
        # what damage.py needs of the target: +% damage to undead/demons on weapon hits (D267.1)
        self.tgt = target and {"name": target["name"], "undead": target["undead"], "demon": target["demon"],
                               "difficulty": target.get("difficulty"),   # a summoned monster's numbers (D318.1)
                               "size": target.get("size", PLAYER_SIZE)}   # a pet's meteor flames (D770.1)
        self.absorb = (target or {}).get("absorb") or {}   # uber_difficulty's absorbs, % by element (D534.3)
        # the target's size for the meteor's flames (D770.1); no target is a player's size
        self.size = (target or {}).get("size", PLAYER_SIZE)
        self.out = sheet_out
        self.ctx, self.worn, self.levels, self.hard = keep["ctx"], keep["worn"], keep["levels"], keep["hard"]
        self.class_id = keep["class_id"]
        self.focus = keep.get("focus")   # the sheet's Options.focus: only those skills are worked out (D890.1)
        self.speed_args = keep.get("speed_args") or {}
        self.dmg = damage
        # the lean sheet's own Damage and a copy of what it worked out (damage.compute, D896.1): the same
        # Damage this would make with no target, taken once, so a second Build of the sheet works it out again
        given = keep.pop("damage", None) if self.tgt is None else None
        self._setup(given)

    def _setup(self, given: tuple | None = None) -> None:
        t, sh = self.t, self.sh
        if given is not None:
            self.dm, (self.crit, done, skipped) = given
            self.calc = self.dm.calc
        else:
            self.dm = self.dmg.Damage(t, self.ctx, sh, self.worn, self.levels, self.hard, self.class_id,
                                      self.tgt, only=self.focus)
            self.calc = self.dm.calc   # one calc for both hands and every path (D380.1)
            self.crit = self.dm.crit()
            done, skipped = self.dm.skills()
        self.done = {e["skill"]: e for e in done}
        self.skipped = {e["skill"]: e for e in skipped}

    def relevel(self, overrides: dict[int, int]) -> None:
        """Work the skills out at other levels ({skill id: level}): only the skill's own level
        changes; its passives' stats and synergies (hard points) stay the sheet's."""
        lv = {k: dict(v) for k, v in self.levels.items()}
        for sid, level in overrides.items():
            lv.setdefault(sid, {"hard": self.hard.get(sid, 0), "bonus": 0, "parts": []})["level"] = level
        self.levels = lv
        self._setup()

    def tot(self, stat: str) -> int:
        return self.dm.tot(stat)

    # -- the hit of one skill: [(label, hit)] where hit = {physical, elements, crit, kind}
    def hits(self, sid: int | None, charge_pct: int = 0) -> tuple[str, list[dict], list[str]]:
        """(kind, hits, notes) for the plain attack (sid None) or a skill. kind: attack, weapon
        skill, spell, charge-up. Raises SimError with the reason when it is not worked out.
        charge_pct: the damage % held charges add to this hit (D354.1): a finishing move's, or another
        charge-up skill's own hits while Tiger Strike's charges are held (D449.2)."""
        t = self.t
        if sid is None:
            h = self.dm.weapon_hit(charge_pct, 128, "Attack")
            return "attack", [{"label": "Attack", **h}], []
        name = t.skill_name(sid)
        r = t.skills.get(sid) or {}
        level = (self.levels.get(sid) or {}).get("level", 0)
        if level <= 0:
            raise SimError(f"{name}: the character has no level in it")
        if r.get("progressive", "").strip() == "1" and _int(r.get("SrcDam")):
            return self._charges(sid, r, level, charge_pct)
        if name in self.done:
            e = self.done[name]
            if charge_pct and e["kind"] in ("weapon skill", "kick"):
                again = self.dm.kick_skill if e["kind"] == "kick" else self.dm.weapon_skill
                e = again(self.calc, sid, level, r, extra_pct=charge_pct)   # as Damage.skills does (D350.1)
            notes = [e["note"]] if e.get("note") else []
            one = {k: e[k] for k in ("physical", "elements", "total", "crits", "no_crits", "crit_avg") if k in e}
            if e.get("summoned"):
                # a summoned monster (D318.1): its own critical hits double every part; the
                # character's never count
                # the deadly strike its auras give it is on the physical part (D346.1), and so is
                # its own Critical Strike where the summoning skill gives it one (the Valkyrie's, D345.1)
                from .summons import crit_multipliers
                one["crit_avg"], one["crit_all"] = crit_multipliers(e)
                if e.get("random_element"):
                    # each summon has one of these elements for good (the mages, D344.1): one row
                    # per element, the per-second figure their mean
                    return e["kind"], [{**one, "label": f"{name}: {el}", "elements": {el: v}, "one_of": True,
                                        "total": [v["min"], v["max"]]} for el, v in e["elements"].items()], notes
            if self.dm.other is not None and e["kind"] == "weapon skill" \
                    and _int(r.get("seqnum")) in DUAL_SEQUENCES and r.get("anim", "").strip() == "SQ":
                return e["kind"], self._both_hands(sid, name, level, r, one, charge_pct), notes + [
                    "Dual wielding: its sequence strikes once with each weapon (the skill's own text, \"with "
                    "both weapons\"), so each hand's hit is worked out with that weapon's local affixes "
                    "and critical/deadly strike, and the per-second figure takes them in turn."]
            if e["kind"] == "weapon skill" and self.dual_whirlwind(r):
                return e["kind"], self._both_hands(sid, name, level, r, one), notes + [
                    "Dual wielding: each strike hits with both weapons, one after the other (D2MOO "
                    "SKILLS_SrvDo076_Whirlwind: two strikes when both hands hold a melee weapon, the hand "
                    "switching each strike), each with that weapon's local affixes."]
            return e["kind"], [{"label": name, **one}], notes
        if name in self.skipped:
            raise SimError(f"{name}: {self.skipped[name]['reason']}")
        raise SimError(f"{name}: not a damage skill this model works out")

    def attack_hands(self, charge_pct: int = 0) -> list[dict]:
        """The two swings of a plain dual-wield attack (D403.1): Attack with the main-hand weapon,
        then Left Hand Swing with the other. Both run the game's one attack code (Skills.txt
        srvdofunc 1, D2MOO SKILLS_SrvDo001_Attack_LeftHandSwing: no damage % of its own, SrcDam
        128 in the code for both, Left Hand Swing's empty SrcDam column is not read). The weapon is
        the skill's Skills.txt `weapsel` (Left Hand Swing 1 = the other hand's weapon; D2MOO
        Player.cpp PLAYER_GetWeaponForSkill), and SUNITDMG_FillDamageValues first switches that
        weapon's own stats on and the other weapon's off (PLAYER_ApplyWeaponStatsForSkill): the
        hand view of damage.py, as for a skill that strikes with both weapons. `charge_pct`: Tiger Strike's
        held charges on a cycle's finishing swing (D354.1), each hand's (D897.3)."""
        dm = self.dm
        oh = dm.hand(dm.other)
        main, off = dm.weapon_hit(charge_pct, 128, "Attack"), oh.weapon_hit(charge_pct, 128, "Attack")
        return [{"label": f"Attack ({dm.weapon.name})", "hand": 1, **main},
                {"label": f"Left Hand Swing ({dm.other.name})", "hand": 2,
                 "crit_avg": oh.crit()["average_multiplier"], **off}]

    def dual_whirlwind(self, r: dict) -> bool:
        """The Whirlwind code (srvdofunc 76: Whirlwind, Blade Dance) with a melee weapon in each hand."""
        from .gamedata.breakpoints import WHIRLWIND_DOFUNC
        return self.dm.other is not None and _int(r.get("srvdofunc")) == WHIRLWIND_DOFUNC \
            and all(self.t.is_type(w.item.code, "mele") for w in (self.dm.weapon, self.dm.other))

    def _both_hands(self, sid: int, name: str, level: int, r: dict, main: dict, charge_pct: int = 0) -> list[dict]:
        oh = self.dm.hand(self.dm.other)
        pct = (self.dm.skill_pct(self.calc, sid, level) or 0) + charge_pct
        off = oh.weapon_hit(pct, _int(r.get("SrcDam")) or 128, name)
        rows = [{"label": f"{name} ({self.dm.weapon.name})", "hand": 1, **main},
                {"label": f"{name} ({self.dm.other.name})", "hand": 2,
                 "crit_avg": oh.crit()["average_multiplier"],
                 **{k: off[k] for k in ("physical", "elements", "total")}}]
        if start_combat_landed(r):
            # the start's combat (D687.1) is the main hand's: the mode's animation start sets the sequence
            # position to 0 before srvstfunc 32 fills it, and weapsel 3 takes the right hand there (D720.1)
            rows.insert(0, {**rows[0], "label": f"{name}, its start ({self.dm.weapon.name})", "start": True})
        return rows

    def charge_damage_pct(self, sid: int, charges: int = 3) -> int:
        """The damage % a charge-up skill's held charges add to the finishing move's hit (D354.1):
        Skills.txt prgdam 1 (Tiger Strike) adds charges x calc1, at the skill's level with
        bonuses, once per hit (D2Game 6FCB22A0/6FCB1F10 = D2MOO
        SKILLS_ApplyProgressivePhysicalDamageBonus: dwEnDmgPct += the state's charge count x
        calc1). Three charges give the panel's third line, not the three lines added up."""
        r = self.t.skills.get(sid) or {}
        level = (self.levels.get(sid) or {}).get("level", 0)
        if _int(r.get("prgdam")) != 1 or level <= 0 or not r.get("calc1", "").strip():
            return 0
        return charges * self.calc.eval_text(r["calc1"], sid, level)

    def charge_tohit_pct(self, sid: int, charges: int = 1) -> int:
        """The to-hit % the skill's held charges add to every melee roll while they are held (D897.1): each
        raise of the charge adds the charge-up's progressive_tohit aurastatcalc to its state's stat
        (ProjectDiablo.dll 1036F050 through D2Common 10245), so `charges` x it; the roll reads the unit's
        total, every state held added up, in the same sum as the skill's own ToHit (D2Game 6FCC2D26,
        6FCB2ABF, 6FCB2BCB; PD2's 103B2E03, 103B5FC9, 103B425D; the % term of PD2's roll 10305140).
        Tiger Strike, Cobra Strike, Claws of Thunder, Blades of Ice and Fists of Fire 50, Phoenix Strike 25."""
        r = self.t.skills.get(sid) or {}
        level = (self.levels.get(sid) or {}).get("level", 0)
        if level <= 0 or charges <= 0:
            return 0
        for i in range(1, 7):
            if (r.get(f"aurastat{i}") or "").strip() == "progressive_tohit" and (r.get(f"aurastatcalc{i}") or "").strip():
                return charges * self.calc.eval_text(r[f"aurastatcalc{i}"], sid, level)
        return 0

    def charge_conversion(self, sid: int) -> tuple[int, str] | None:
        """(%, element) of a landed hit's physical damage the skill's held charges convert (D897.2): the stock
        progressive pass for prgdam 4 (D2Game 6FCB1E30 -> 6FCB18D0, PD2 leaves it alone) takes Skills.txt calc1
        at the skill's level with bonuses, at most 100, as that % of the whole physical, after the critical
        roll, into the skill's EType, with no mastery; one charge is enough. In S14 only Fists of Fire has a
        calc1 (lvl x 3); Claws of Thunder's and Blades of Ice's pass adds their EMin/EMax only."""
        r = self.t.skills.get(sid) or {}
        level = (self.levels.get(sid) or {}).get("level", 0)
        if _int(r.get("prgdam")) != PRGDAM_ELEMENTAL or level <= 0 or not (r.get("calc1") or "").strip():
            return None
        el = DM_ELEM.get((r.get("EType") or "").strip().lower())
        pct = min(100, self.calc.eval_text(r["calc1"], sid, level))
        return (pct, el) if el and pct > 0 else None

    def _charges(self, sid: int, r: dict, level: int, extra_pct: int = 0) -> tuple[str, list[dict], list[str]]:
        """Its stage 1, 2 and 3 hits. `extra_pct`: the damage % another charge-up's held charges add to
        each (Tiger Strike's, D2Game 6FCB22A0 walking every progressive state; D449.2)."""
        t, calc = self.t, self.calc
        name = t.skill_name(sid)
        need = self.dm.uses_weapon(r)
        if need:
            raise SimError(f"{name}: {need}")
        d = t.skill_desc(sid)
        src = _int(r.get("SrcDam")) or 128
        base_pct = self.dm.skill_pct(calc, sid, level) or 0
        # Tiger Strike style: one "Damage +N%" line per charge (descfunc 2, calc a multiple of a
        # code, top to bottom = highest charge first), the to-hit line excluded
        per_charge_pct = []
        for i in range(1, 7):
            if _int(d.get(f"descline{i}")) == 2 and d.get(f"desccalca{i}", "").strip() not in ("", "toht"):
                per_charge_pct.append(calc.eval_text(d[f"desccalca{i}"], sid, level))
        per_charge_pct = sorted(per_charge_pct)
        # the panel's own damage line for a charge (descfunc 62, texta Eskillpowerup<n>): its
        # formula reads the element's +% skill damage itself; it is what the tooltip shows
        panel = {}
        for i in range(1, 7):
            ta = d.get(f"desctexta{i}", "").strip().lower()
            if _int(d.get(f"descline{i}")) == 62 and ta.startswith("eskillpowerup") and ta[-1:].isdigit():
                panel[int(ta[-1])] = (d.get(f"desccalca{i}", ""), d.get(f"desccalcb{i}", ""))
        out, notes = [], []
        hits_on: dict = {}
        for n in (1, 2, 3):
            elem = d.get(f"p{n}dmelem", "").strip()
            pct = base_pct + extra_pct + (per_charge_pct[n - 1] if not elem and len(per_charge_pct) >= n else 0)
            hit = self.dm.weapon_hit(pct, src, f"{name} charge {n}")
            hit = {**hit, "elements": {k: dict(v) for k, v in hit["elements"].items()}}
            pay = None
            if elem and n in panel and DM_ELEM.get(elem.lower()) != "poison":
                pay = self._payload(sid, level, elem, *panel[n])
                if pay:
                    pay = pay + ("the skill panel's charge line",)
            elif elem:
                pay = self._payload(sid, level, elem, d.get(f"p{n}dmmin", ""), d.get(f"p{n}dmmax", ""))
                if pay:
                    pay = pay + (f"SkillDesc p{n}dmmin/p{n}dmmax",)
            if pay is None and not (per_charge_pct and len(per_charge_pct) >= n):
                continue
            if pay:
                el, lo, hi, over, where = pay
                k, miss = payload_hits(t, sid, n, self.size)
                if k is not None:   # how many of its missiles hit the one target (D897.6)
                    hits_on[n] = (k, miss)
                each = None
                if k is not None and k != 1:
                    each = [lo, hi]
                    lo, hi = round(lo * k), round(hi * k)
                    where += (f"; x {round(k, 2):g}: {miss} on a target of size {self.size} (game code, D897.6)")
                hit["payload_from"] = where
                cur = hit["elements"].get(el)
                hit["payload"] = {"element": el, "range": [lo, hi], **({"per_second": True} if over else {}),
                                  **({"each": each, "hits": round(k, 4)} if each else {})}
                if over:
                    hit["elements"][f"{el} (charge)"] = {"min": lo, "max": hi, "per_second": True}
                elif cur and not cur.get("over_time"):
                    cur.update({"min": cur["min"] + lo, "max": cur["max"] + hi})
                else:
                    hit["elements"][el] = {"min": lo, "max": hi}
                hit["total"] = [hit["physical"][0] + sum(v["min"] for v in hit["elements"].values()
                                                          if not v.get("over_time") and not v.get("per_second")),
                                hit["physical"][1] + sum(v["max"] for v in hit["elements"].values()
                                                          if not v.get("over_time") and not v.get("per_second"))]
            conv = self.charge_conversion(sid) if n == 1 else None
            if conv:   # its own charge 1 hit: the pass runs there with its state just built (103B2F88, D897.2)
                hit = _convert(hit, *conv)
                hit["converted"] = {"percent": conv[0], "to": conv[1], "level": level,
                                    "from": f"{name}'s charge (D897.2)"}
            ground = self._burning_ground(sid, r, d, level, n)
            if ground:
                hit["elements"][f"{ground['element']} (burning ground)"] = ground["part"]
                notes.append(ground["note"].replace("<charge>", f"Charge {n}"))
            out.append({"label": f"{name} charge {n}", "charge": n, **hit})
        if not out:
            raise SimError(f"{name}: a charge-up skill whose charges this model cannot read")
        notes.append("Each charge hit = the weapon hit plus that charge's payload: the skill panel's line for "
                     "that charge where it has one, else SkillDesc p<n>dm columns.")
        many = self._missile_counts(sid, r, level)
        fixed = [f"charge {n}: {round(k, 2):g} of its {m} hit the target (size {self.size})"
                 for n, (k, m) in sorted(hits_on.items())]
        open_ = [f"charge {n}" for n in (1, 2, 3) if f"charge {n}" in "; ".join(many)
                 and payload_hits(t, sid, n, self.size)[0] is None]
        if many or fixed:
            notes.append("Payload missiles: " + "; ".join(many + fixed) + ". How many reach the target is the game "
                         "code's count where it fixes one (D897.6)" + (f"; for {', '.join(open_)} it depends on where "
                         "the target stands, and one is counted" if open_ else "") + ".")
        return "charge-up", out, notes

    def _burning_ground(self, sid: int, r: dict, d: dict, level: int, n: int) -> dict | None:
        """The fire a charge's missile leaves on the ground (D347.1), when the skill panel has a
        line for it: the panel missile of charge n (SkillDesc descmissile<n>) explodes with
        Missiles.txt pSrvHitFunc 14 (D2MOO MISSMODE_SrvHit14_MeteorCenter_CatapultMeteor_
        RoyalStrikeMeteor), which leaves its HitSubMissile1 around the target for Skills.txt
        Param3 + (level - 1) x Param4 frames. The panel's line for that fire missile is its damage
        per second as the game counts it. Confirmed in ProjectDiablo.dll (D367.1): hit function 14
        is stock, 18 / sHitPar2 flames, that many frames each; the three flames on one target in
        the panel's line are the panel's convention, not a number in the code: how many flames reach the
        target is its size in D2Common's footprint test (D761.1), on the impact point (D770.1). Returns
        the over-time part, or None."""
        m = self.t.missile(d.get(f"descmissile{n}", "")) or {}
        fire = self.t.missile(m.get("HitSubMissile1", "")) or {}
        if _int(m.get("pSrvHitFunc")) != METEOR_HITFUNC or not fire:
            return None
        el = DM_ELEM.get(fire.get("EType", "").strip().lower())
        frames = _int(r.get("Param3")) + (level - 1) * _int(r.get("Param4"))
        ref = f"miss('{fire['Missile'].strip().lower()}'"
        line = next((i for i in range(1, 7) if _int(d.get(f"descline{i}")) != 62
                     and ref in d.get(f"desccalca{i}", "").lower()), None)
        if not el or frames <= 0 or line is None:
            return None
        try:
            lo = self.calc.eval_text(d[f"desccalca{line}"], sid, level)
            hi = self.calc.eval_text(d.get(f"desccalcb{line}") or d[f"desccalca{line}"], sid, level)
        except Unevaluable:
            return None
        if hi <= 0:
            return None
        secs = round(frames / FPS, 2)
        flames = -(-METEOR_FLAME_OFFSETS // max(1, _int(m.get("sHitPar2"))))
        size = self.size
        on = meteor_flames_on(size, _int(fire.get("Size")))
        part = {"min": lo * on * frames // (PANEL_FLAMES * FPS), "max": hi * on * frames // (PANEL_FLAMES * FPS),
                "seconds": secs, "over_time": True, "ground": True,
                "per_second": [lo * on // PANEL_FLAMES, hi * on // PANEL_FLAMES], "panel_per_second": [lo, hi],
                "flames": on, "target_size": size, "missile": fire["Missile"].strip()}
        who = "no target, a player's size 2" if self.size == PLAYER_SIZE and not self.tgt else f"target size {size}"
        count = (f"{on} of them reach the target on the impact point ({who}, D2Common's footprint test, "
                 f"D761.1; the panel's line is three), so it takes {part['per_second'][0]}-"
                 f"{part['per_second'][1]} per second")
        return {"element": el, "part": part,
                "note": f"<charge>'s {m['Missile'].strip()} leaves burning ground ({part['missile']}): {el} "
                        f"{lo}-{hi} per second for {secs:g} s (Skills.txt Param3 = {frames} frames), the skill "
                        f"panel's per-second line for three flames. The game drops {flames} flames around the point "
                        "for those frames (stock hit function 14, confirmed in ProjectDiablo.dll, D367.1); "
                        f"{count}. It is damage over time on top of the hit, never critical, counted whole for "
                        "every meteor that lands (the target stays in it)."}

    def _missile_counts(self, sid: int, r: dict, level: int) -> list[str]:
        """How many missiles a charge fires, for the game's two many-missile charge functions:
        srvprgfunc 143 (D2MOO SKILLS_SrvDo143 / SKILLS_CreateCurvingMissileRing: one missile every
        prgcalc steps of a 64-step ring) and 41 (SKILLS_SrvDo041: prgcalc missiles). PD2 keeps both
        for these skills (ProjectDiablo.dll 103B0E60 passes 143 on to the stock one; D319.1)."""
        out = []
        for n in (1, 2, 3):
            fn = _int(r.get(f"srvprgfunc{n}"))
            if fn not in (41, 143) or not r.get(f"prgcalc{n}", "").strip():
                continue
            try:
                v = self.calc.formula(sid, f"prgcalc{n}", level)
            except Unevaluable:
                continue
            if v <= 0:
                continue
            count = len(range(0, 64, v)) if fn == 143 else v
            out.append(f"charge {n} fires {count} ({'a ring, one every ' + str(v) + ' of 64 steps' if fn == 143 else 'prgcalc' + str(n)})")
        return out

    def _payload(self, sid, level, elem_code, fmin, fmax):
        el = DM_ELEM.get(elem_code.strip().lower())
        if not el or not fmin.strip():
            return None
        lo = self.calc.eval_text(fmin, sid, level)
        hi = self.calc.eval_text(fmax or fmin, sid, level)
        text = (fmin + fmax).lower()
        if "stat(" not in text and "enma" not in text and "exma" not in text:
            m = self.tot(MASTERY[el]) if el in MASTERY else 0
            lo, hi = lo + lo * m // 100, hi + hi * m // 100
        over = el == "poison"   # Cobra Strike's poison lines are per second (x 25 / 256 in the formula)
        return el, lo, hi, over

    # -- rate
    def _charge_rate(self, name: str, res: dict) -> dict:
        """Charge held on one target (D407.3): the client's swing, then the run back to the target the
        hit knocked back. `not_moved` is the same for a target the hit does not move; evaluate()
        takes it for a target whose MonStats2 row has no knockback."""
        from .gamedata import breakpoints as bp
        swing = (res.get("current") or {}).get("frames")
        vel = 100 + self.tot("velocitypercent")   # stat 67: 100 on a player, plus skills and armour
        try:
            held = bp.charge_held(self.t, self.speed_args.get("cls"), name, swing, vel)
        except (ValueError, KeyError) as e:
            return {"error": f"{name}: only the swing after the run is worked out ({swing} frames here); {e}, "
                             "so no hits per second"}
        kb, still = held["knocked_back"], held["not_moved"]
        common = (f"held on one target: the {swing}-frame swing (increased attack speed "
                  f"{self.tot('item_fasterattackrate')}), then the run back")
        out = {"frames": kb["frames"], "hits": 1, "kind": "attack", "per_second": kb["per_second"],
               "from": f"{common}: the hit knocks the target {held['knockback_subtiles']} subtiles away and the "
                       f"run covers {held['step']:g} a frame (velocity {vel}%; faster run/walk on items does not "
                       f"count), {kb['run_steps']:g} steps on average, the last on the next swing's first frame "
                       f"= {kb['frames']:g} frames a hit",
               "held": held,
               "assumes": ["Charge's hits per second assume the button is held on one target standing in the "
                         "open, the run in a straight line along the map's axes, and a steady connection: the "
                         "client starts each Charge again as soon as its own swing ends, and the server's hits "
                         "follow those restarts. A diagonal run, a wall behind the target, a target walking "
                         "back in, or lag change it; the first Charge's run depends on the distance and is "
                         "not counted (D407.3)."]}
        out["not_moved"] = {"frames": still["frames"], "hits": 1, "kind": "attack",
                            "per_second": still["per_second"],
                            "from": f"{common}: the target is not knocked back (no knockback in its MonStats2 "
                                    f"row), so it is in reach at once, {still['frames']:g} frames a hit"}
        return out

    def cooldown(self, sid: int | None, r: dict) -> int:
        """The frames PD2's cooldown holds the skill after a use: its Skills.txt delay, a calc evaluated at the
        skill's level, for every skill of the player's that has one, not only spells (brain
        execute-skill-cooldown-gate-and-cast-event: PD2's 10373170 sets the flag 1036FAC0 refuses the skill on;
        D760.1). A delay that does not evaluate counts as none."""
        text = (r.get("delay") or "").strip()
        if sid is None or not text:
            return 0
        level = (self.levels.get(sid) or {}).get("level", 0)
        try:
            return max(0, self.calc.eval_text(text, sid, level))
        except (Unevaluable, ZeroDivisionError):   # a code the calc does not know: no delay, as before
            return 0

    def rate(self, sid: int | None, kind: str, finisher: bool = False) -> dict:
        """finisher: a plain dual-wield attack as a charge cycle's finisher: one swing, the main
        hand's in one cycle and the off hand's in the next, so the mean of the two hands' frames
        (D404.1; D360.1 timed it as the main hand's every time)."""
        from .gamedata import breakpoints as bp
        a = self.speed_args
        t = self.t
        name = None if sid is None else t.skill_name(sid)
        r = t.skills.get(sid) or {} if sid is not None else {}
        spell = kind == "spell"
        if kind == "summon":
            own = (self.done.get(name) or {}).get("attack_rate")
            if own and not own.get("error"):
                return {**own, "hits": 1}   # summons.monster_hit: its animation and AI (D318.1)
            return {"error": (own or {}).get("error") or "how often this summon strikes is not worked out"}
        if kind == "pulse":
            frames = (self.done.get(name) or {}).get("pulse_frames")
            if not frames:
                return {"error": "how often it strikes is not worked out"}
            return {"frames": frames, "hits": 1, "kind": "pulse", "per_second": round(FPS / frames, 4),
                    "from": f"one strike every {frames} frames while it lasts (Skills.txt perdelay)"}
        try:
            if spell:
                res = bp.kept(t, a.get("cls"), "fcr", weapon=a.get("weapon"), shield=a.get("shield", False),
                                     value=min(self.tot("item_fastercastrate"), 10000), skill=name, form=a.get("form"))
            else:
                ias = self.tot("item_fasterattackrate")
                res = bp.kept(t, a.get("cls"), "ias", weapon=a.get("weapon"), shield=a.get("shield", False),
                                     value=min(ias, 10000), skill_ias=a.get("skill_ias", 0), form=a.get("form"),
                                     skill=name, weapon_ias=max(0, min(a.get("weapon_ias", 0), ias)),
                                     offhand=a.get("offhand"),
                                     offhand_ias=max(0, min(a.get("offhand_ias", 0),
                                                            ias - min(a.get("weapon_ias", 0), ias))))
                if name and not res.get("skill"):
                    return {"error": f"{name}'s own attack frames are not worked out by the breakpoints module"}
        except (ValueError, KeyError) as e:
            return {"error": str(e)}
        if res.get("swing_only"):
            return self._charge_rate(name, res)
        cur = res.get("current") or {}
        frames = cur.get("frames")
        if not frames:
            return {"error": "no frames for this weapon and skill"}
        # a plain dual-wield attack's per_hit is [main hand, off hand]: two attacks in turn, not two
        # hits of one action (D274.1). Timed by both: one swing of each hand, then again (D360.1)
        hands = cur.get("per_hit") if res.get("offhand_swing") else None
        per_hit = None if hands else cur.get("per_hit")
        if hands and len(hands) == 2 and finisher:
            cycle, hits = _whole(sum(hands) / 2), 1
        elif hands and len(hands) == 2:
            cycle, hits = sum(hands), 2
        elif per_hit:
            cycle, hits = sum(per_hit), len(per_hit)
        elif kind == "weapon skill" and self.dual_whirlwind(r):
            cycle, hits = frames, 2   # both weapons each strike (D2MOO SKILLS_SrvDo076_Whirlwind)
        else:
            cycle, hits = frames, 1
        start = per_hit is not None and kind == "weapon skill" and start_combat_landed(r)
        if start:
            hits += 1
        out = {"frames": cycle, "hits": hits, "kind": "cast" if spell else "attack",
               "from": ("faster cast rate" if spell else "increased attack speed")
               + f" {self.tot('item_fastercastrate' if spell else 'item_fasterattackrate')}"
               + f" -> {cycle} frames" + (f" for {hits} hits" if hits > 1 else "")}
        if hands and len(hands) == 2:
            out["hands"] = list(hands)   # [main hand, off hand] frames (D274.1)
            if finisher:
                out["from"] = (f"increased attack speed {self.tot('item_fasterattackrate')} -> main hand "
                               f"{hands[0]} frames in one cycle, off hand {hands[1]} in the next (Left Hand "
                               f"Swing releases the charges too, D404.1) = {cycle} frames a finisher on average")
            else:
                out["from"] = (f"increased attack speed {self.tot('item_fasterattackrate')} -> main hand "
                               f"{hands[0]} + off hand {hands[1]} frames, the hands in turn = {cycle} frames "
                               "for 2 attacks")
        if start:
            out["from"] += (" (the combat its start made lands at the first event, beside that event's own "
                            "strike: srvstfunc 32 and srvdofunc 9, D687.1)")
        delay = self.cooldown(sid, r)
        if delay > cycle:
            out["cast_delay"] = delay
            out["from"] += f"; cast delay {delay} frames (Skills.txt delay)"
            cycle = delay
        out["per_second"] = round(FPS * hits / cycle, 4)
        if res.get("notes"):
            out["notes"] = res["notes"][:3]
        return out


# ---------------------------------------------------------------- the target
def _looked_up(t, q: str, diff: str) -> dict:
    """monster_info's first match for `q` in `diff` (as typed, then without spaces: "uber baal")."""
    from .gamedata import monsters as mo
    info = None
    for query in (q, q.replace(" ", "").lower()):
        try:
            info = mo.monster_info(t, query, diff)
        except ValueError:
            continue
        if info.get("monsters"):
            break
    if not info or not info.get("monsters"):
        raise SimError(f"no monster matches {q[:40]!r}")
    return info["monsters"][0]


def resolve_target(t, target: dict | None) -> dict | None:
    """{monster, difficulty, players, curses: [{skill, level}], level, kind, mods} -> the target's
    numbers. kind: normal (default), champion or unique; mods: champion/unique modifiers (MonUMod
    uniquemod keys, as the sheet's target takes them, D285.1); a superunique is one by itself and
    takes its SuperUniques.txt modifiers, `mods` being the random ones it rolls on top."""
    if not target:
        return None
    from . import damage
    from .gamedata import monsters as mo
    from .gamedata.common import difficulty_index
    if not isinstance(target, dict):
        raise SimError("target must be {monster, difficulty, players, curses}")
    q = target.get("monster")
    if not isinstance(q, str) or not q.strip() or len(q) > 60:
        raise SimError("target needs a monster or boss name")
    diff = target.get("difficulty") or "hell"
    d = difficulty_index(diff)
    if d is None:
        raise SimError("difficulty must be normal, nightmare or hell")
    players = target.get("players", 1)
    if isinstance(players, bool) or not isinstance(players, int) or not 1 <= players <= 8:
        raise SimError("players must be 1-8")
    want = target.get("level")
    if want is not None and (isinstance(want, bool) or not isinstance(want, int) or not 1 <= want <= 120):
        raise SimError("level must be 1-120")
    kind = target.get("kind") or "normal"
    if kind not in TARGET_KINDS:
        raise SimError("kind must be " + ", ".join(TARGET_KINDS))
    keys = target.get("mods") or []
    if not isinstance(keys, list) or len(keys) > damage.MAX_MODS or not all(isinstance(k, str) for k in keys):
        raise SimError(f"mods must be a list of at most {damage.MAX_MODS} monster modifier names")
    m = _looked_up(t, q, diff)
    row, su = _monster_row(t, m)
    if row is None:
        raise SimError(f"{m['name']}: its MonStats.txt row is not in this build")
    boss = mo._flag(row, "boss")
    if su is not None:
        kind = "superunique"
    elif boss and (kind != "normal" or keys) and not _drawn_by_levels(t, row, d):
        # the spawn code never tests the boss flag: a boss is plain only because it is placed, not drawn
        # from a Levels.txt list (superunique-boss-and-champion-modifier-rules, D687.5)
        raise SimError(f"{m['name']} is a boss no area's monster list draws in {mo.DIFFICULTIES[d].capitalize()}: "
                       "placed bosses take no champion/unique modifiers")
    elif boss and kind == "normal" and not keys:
        kind = "boss"
    blk = (m.get("difficulties") or {}).get(mo.DIFFICULTIES[d]) or {}
    notes = []
    takes_area = d > 0 and not mo._flag(row, "noRatio") and not boss
    if want is not None and takes_area:
        blk = {**blk, **mo._scaled(t, row, d, want), "level": want}
    elif want is not None and int(blk.get("level") or 0) and int(blk["level"]) != want:
        notes.append(f"level {blk['level']}: {m['name']} keeps its own level in {mo.DIFFICULTIES[d]} "
                     f"(MonStats Level column), not {want}")
    elif "life" not in blk:
        # a regular monster in NM/Hell takes the area's level: the highest one unless one is given
        lv = blk.get("at_level") or {}
        keys_lv = sorted(lv, key=int)
        own = next((k for k in blk if k.startswith("at_table_level_")), None)
        if keys_lv:
            blk = {**blk, **lv[keys_lv[-1]], "level": int(keys_lv[-1])}
            notes.append(f"level {keys_lv[-1]}: the highest area level it spawns at ({blk.get('areas', ['?'])[0]} ...)")
        elif own:
            lvl = int(own.rsplit("_", 1)[1])
            blk = {**blk, **blk[own], "level": lvl}
            notes.append(f"level {lvl}: its MonStats level column (it takes the area's level; give a level "
                         "for another)")
        else:
            raise SimError(f"{m['name']}: give its level (it takes the area's level)")
    # resistances: MonStats.txt, then the modifiers (game code, D285.1)
    res, _imm = mo._resists(row, d)
    table = dict(res)
    mods = []
    if su is not None:
        mods += damage.apply_mod_ids(t, res, [mo.num(su.get(f"Mod{i}", "")) for i in (1, 2, 3)])
        # then `d` random picks of 6FC43980 (D2Game 6FC45353), each among the rows it does not hold yet,
        # its Mod1-Mod3 included (brain unique-monster-mod-roll-counts-and-picks, D776.1)
        own = {x["key"].lower() for x in mods}
        again = [k for k in keys if str(k).strip().lower() in own]
        if again:
            raise SimError(f"{m['name']} already has {again[0].strip()} from SuperUniques.txt: "
                           "its random modifiers are picked among the ones it does not have")
        if len(keys) > d:
            raise SimError(f"a superunique rolls {d} extra modifier{'s' if d != 1 else ''} in "
                           f"{mo.DIFFICULTIES[d].capitalize()} (D2MOO D2GAME_SpawnSuperUnique), not {len(keys)}")
    ctype, keys = _champion_type(t, keys, d)
    if ctype is not None and (su is not None or kind == "unique"):
        raise SimError(f"a {kind} takes no champion type")
    if ctype is not None and any(str(k).strip().lower() in CHAMPION_KEYS(t) for k in keys):
        raise SimError("a champion rolls one champion type")
    if ctype is not None and keys:
        raise SimError(f"{ctype['label']} is a champion type: champions get no unique modifiers")
    try:
        picked = damage._apply_mods(t, res, keys, d) if keys else []
    except ValueError as e:
        raise SimError(str(e)) from e
    if ctype is not None:
        picked = [ctype]
        kind = "champion"
    if su is not None and any(x["key"].lower() in CHAMPION_KEYS(t) for x in picked):
        raise SimError("a superunique takes no champion type")
    mods += picked
    if picked and kind == "normal":
        kind = "champion" if all(x["key"].lower() in CHAMPION_KEYS(t) for x in picked) else "unique"
    elif picked and kind == "champion" and not all(x["key"].lower() in CHAMPION_KEYS(t) for x in picked):
        raise SimError("a champion takes no unique modifiers")
    # life: MonUMod mod 2 hpmultiply (D2Game 6FC42FA0), MonUMod.txt row (difficulty + 4) constants % for a
    # champion, row (difficulty + 7) for a unique or superunique
    life = list(blk.get("life") or [0, 0])
    bonus = 0
    if kind == "champion":
        bonus = mo._umod_constant(t, d + 4)
    elif kind in ("unique", "superunique"):
        bonus = mo._umod_constant(t, d + 7)
    if bonus:
        life = [v + v * bonus // 100 for v in life]
        notes.append(f"life +{bonus}% as a {kind} (MonUMod.txt constants, MonUMod mod 2 hpmultiply)")
    uber = _uber_target(t, row, d, target.get("uber_difficulty"), players, m["name"], notes, life)
    level = int(blk.get("level") or 0)
    if kind in ("champion", "unique", "superunique") and not uber and level:
        # MonUMod mod 4 leveladd (D2Game 6FC41E80): +3 levels after the stats setup, the MonLvl stats kept;
        # a champion's MonUMod 16 then takes 1 off unless its type is berserk (D734.1)
        add = _level_bonus(kind, picked)
        level += add
        why = ("MonUMod mod 4 leveladd" if add == LEVELADD else
               f"MonUMod mod 4 leveladd +{LEVELADD}, then -{CHAMPION_LEVEL_OFF} from MonUMod 16 champion")
        notes.append(f"level {level}: +{add} as a {kind} ({why}; its life, defense and "
                     f"to-hit stay those of level {level - add})")
    if uber:
        life = uber.pop("life")
        if uber["damage_reduced"]:
            res["physical"] = res.get("physical", 0) + uber["damage_reduced"]
    flags = m.get("flags") or []
    prime_evil = "primeevil" in flags or mo._flag(row, "primeevil")
    curses, reduce = _curses(t, target.get("curses"), prime_evil)
    out = {"name": m["name"], "id": row.get("Id", "").strip(), "difficulty": mo.DIFFICULTIES[d], "players": players,
           "level": level, "life": round(_avg(life) * (100 + _hp_bonus(players)) / 100),
           "life_one_player": life, "defense": int(blk.get("defense") or 0), "resists": res,
           "prime_evil": prime_evil, "boss": boss,
           "map_boss": _map_boss(row),
           "superunique": su is not None, "kind": kind,
           "undead": mo._flag(row, "lUndead") or mo._flag(row, "hUndead"), "demon": mo._flag(row, "demon"),
           "knockback": _knocked_back(t, row), "size": target_size(t, row),
           "curses": curses, "reduce": reduce, "notes": notes}
    if uber:
        out["uber"] = uber
        out["absorb"] = uber["absorb"]
    if mods:
        out["mods"] = [{"key": x["key"], "label": x["label"], "added": x["added"]} for x in mods]
    if res != table:
        out["table_resists"] = table
    return out


TARGET_KINDS = ("normal", "champion", "unique")
# MonUMod mod 4 leveladd (D2Game 6FC41E80): every champion, unique and superunique gets +3 levels
# (monster-takes-the-area-level-in-nightmare-and-hell, D687.6); a champion then loses CHAMPION_LEVEL_OFF
LEVELADD = 3
# MonUMod 16 champion (D2Game 6FC42DA0, run with the boss setup's flag): the level - 1. Every champion runs it
# (its pack and a forced champion get mod 16; the types 36 ghostly, 37 fanatic and 38 possessed call it), except
# a berserker champion: 39 berserk (6FC42D00) never does (unique-and-champion-monster-level-bonus, D734.1)
CHAMPION_LEVEL_OFF = 1
UMOD_BERSERK = 39


def _level_bonus(kind: str, picked: list[dict]) -> int:
    """A champion's, unique's or superunique's level bonus (D734.1): +3 (leveladd), and a champion other
    than a berserker one then -1 (MonUMod 16). A champion named with no type is one of type champion, a
    pack member or a forced champion: all three get mod 16."""
    if kind != "champion":
        return LEVELADD
    berserk = any(x.get("_id") == UMOD_BERSERK for x in picked)
    return LEVELADD - (0 if berserk else CHAMPION_LEVEL_OFF)


def _champion_type(t, keys: list, d: int) -> tuple[dict | None, list]:
    """Split the champion type that changes no resistance (MonUMod rows with a cpick: champion, fanatic,
    possessed, berserk) off the target's modifier names: (that type as a picked modifier or None, the other
    names). Ghostly, which sets a resistance, stays with the others (damage.modifiers). A champion rolls one
    type (D2Game 6FC43AE0, D734.1); one that does not roll in difficulty `d` (cpick column empty) is refused."""
    from . import damage
    from .gamedata.common import DIFFICULTIES
    known = {m["key"].lower() for m in damage.modifiers(t)}
    types = {}
    for r in t.extra("MonUMod.txt"):
        key = (r.get("uniquemod") or "").strip().lower()
        if (r.get("enabled") or "").strip() != "1" or key in known:
            continue
        if any((r.get(c) or "").strip() for c in ("cpick", "cpick (N)", "cpick (H)")):
            types[key] = r
    own = [str(k).strip().lower() for k in keys if str(k).strip().lower() in types]
    if not own:
        return None, keys
    if len(own) > 1:
        raise SimError("a champion rolls one champion type, not " + ", ".join(own))
    r = types[own[0]]
    col = "cpick" + ("", " (N)", " (H)")[d]
    if not (r.get(col) or "").strip():
        raise SimError(f"{own[0].capitalize()} does not roll in {DIFFICULTIES[d].capitalize()} (MonUMod.txt {col})")
    rest = [k for k in keys if str(k).strip().lower() != own[0]]
    return {"key": r.get("uniquemod", "").strip(), "label": own[0].capitalize(), "added": {},
            "_id": _int(r.get("id"))}, rest


def _drawn_by_levels(t, row: dict, d: int) -> bool:
    """Whether a Levels.txt list the room population draws its champions and uniques from in difficulty
    `d` holds this MonStats row: UMon in Normal, NMon in Nightmare and Hell (D2Game 6FC67A20, D687.5)."""
    from .gamedata import monsters as mo
    want = "umon" if d == 0 else "nmon"
    return any(prefix == want for _r, prefix in mo._spawns(t).get(row.get("Id", "").strip().lower(), []))
# The highest absorb % uber_difficulty gives within the target's bounds (u 2, D614.1; 8 players: 7 through the
# portal): under the stock cap of 40 (D2MOO SUNITDMG_ApplyResistancesAndAbsorb), which PD2 was not traced
# to keep, so the simulator applies no cap (D534.4); test_simulate checks this stays at or under 40.
UBER_ABSORB_MOST = 14 + 2 * 7


def _uber_target(t, row: dict, d: int, u_in, players: int, name: str, notes: list, life: list) -> dict | None:
    """What uber_difficulty does to the target (D534.1): the fight card's own scaling (gamedata.fights,
    D493.1), with the other players taken as the ones the portal took in (D534.2). None for a monster it
    leaves alone. Returns `life` (one player's [min, max]) after the scaling under "life"."""
    from .gamedata import drops
    from .gamedata import fights as gf
    if u_in is not None and (isinstance(u_in, bool) or not isinstance(u_in, int)
                             or not 0 <= u_in <= drops.UBER_DIFFICULTY_MAX):
        raise SimError(drops.UBER_DIFFICULTY_REFUSED)
    u = u_in or 0
    sc = gf.uber_scaling(t, row, d, u)
    if sc is None:
        if u_in is not None:
            notes.append(f"uber_difficulty {u_in} does nothing to {name}: only the monsters of Diablo Clone's, "
                         f"Rathma's and Lucion's fights take it (D493.1)")
        return None
    p = players - 1
    stats, per = sc.get("stats") or {}, sc.get("per_other_player") or {}
    absorb = {el: stats.get(k, 0) + per.get(k, 0) * p for k, el in gf.ABSORB_NAMES.items()}
    boss = gf.class_id(t, row) in gf.UBER_BOSSES
    out = {"uber_difficulty": u, "assumed": u_in is None, "life": [gf.uber_life(v, u, boss) for v in life],
           "life_rule": sc["life_rule"],
           "skill_levels": sc["skill_levels"], "boss": boss, "other_players": p,
           "absorb": {el: v for el, v in absorb.items() if v},
           "damage_reduced": stats.get("damageresist", 0) + per.get("damageresist", 0) * p}
    line = f"uber_difficulty {u}: life {sc['life_rule']} (D493.1)"
    if out["absorb"]:
        line += ("; absorbs " + ", ".join(f"{el} {v}%" for el, v in out["absorb"].items())
                 + (f" (with the {p} other player{'s' if p != 1 else ''} counted as through its portal, D534.2)"
                    if p else "")
                 + ": each hit's part of that element after resistance is taken off and heals it (D534.3)")
    if out["damage_reduced"]:
        line += f"; physical resistance +{out['damage_reduced']} (damage reduced, D534.2)"
    notes.append(line)
    if out["boss"]:
        notes.append(gf.UBER_NOT_COVERED + f" The most absorb these give is {UBER_ABSORB_MOST}% (uber_difficulty "
                     f"{drops.UBER_DIFFICULTY_MAX}, 7 other players), under the stock cap, so no cap is applied "
                     "(D534.4). Not counted here "
                     "either: its poison length reduction, and that the heal from absorbs is lost while it is at "
                     "full life (D534.3).")
    else:
        notes.append(gf.UBER_NOT_COVERED)
    if u_in is None:
        notes.append(f"uber_difficulty 0 assumed: the stat of the item that opened {gf.UBER_LEVELS}; give "
                     "uber_difficulty for another")
    return out


def champion_types(t) -> list[dict]:
    """The champion types a target's `mods` may name besides damage.modifiers' ghostly (D747.1, D780.1):
    MonUMod.txt rows with a cpick in some difficulty that change no resistance (champion, fanatic,
    possessed, berserk), in row order, shaped like damage.modifiers' public fields."""
    from . import damage
    known = {m["key"].lower() for m in damage.modifiers(t)}
    out = []
    for r in t.extra("MonUMod.txt"):
        key = (r.get("uniquemod") or "").strip()
        if ((r.get("enabled") or "").strip() == "1" and key and key.lower() not in known
                and any((r.get(c) or "").strip() for c in ("cpick", "cpick (N)", "cpick (H)"))):
            out.append({"key": key, "label": key.capitalize(), "kind": "champion"})
    return out


def CHAMPION_KEYS(t) -> set[str]:   # noqa: N802 - the champion types: MonUMod rows with a cpick (D734.1)
    from . import damage
    return ({m["key"].lower() for m in damage.modifiers(t) if m["kind"] == "champion"}
            | {(r.get("uniquemod") or "").strip().lower() for r in t.extra("MonUMod.txt")
               if (r.get("enabled") or "").strip() == "1"
               and any((r.get(c) or "").strip() for c in ("cpick", "cpick (N)", "cpick (H)"))})


def _knocked_back(t, row: dict) -> bool:
    """Whether a knockback moves this monster: its MonStats2 row has both the get-hit and the knockback
    mode (D2Game 6FCFD012-31 turns a knockback into a get-hit without KB; 6FC95160 needs GH and KB)."""
    key = (row.get("MonStatsEx", "") or "").strip().lower()
    m2 = next((r for r in t.extra("MonStats2.txt") if (r.get("Id", "") or "").strip().lower() == key), None)
    return bool(m2) and _int(m2.get("mGH")) == 1 and _int(m2.get("mKB")) == 1


def _monster_row(t, m: dict) -> tuple[dict | None, dict | None]:
    """(MonStats.txt row, SuperUniques.txt row or None) of a monster_info entry."""
    from .gamedata import monsters as mo
    stats = mo._monstats(t)
    if m.get("kind") != "superunique":
        return stats.get(str(m.get("id") or "").strip().lower()), None
    for su in t.extra("SuperUniques.txt"):
        name = mo.text(t, su.get("Name", "")) or su.get("Superunique", "").strip()
        if name == m["name"]:
            return stats.get(su.get("Class", "").strip().lower()), su
    return None, None


# PD2's state apply (ProjectDiablo.dll 1036D840, build d966904eb5022c2e; brain entry
# decrepify-and-life-tap-refused-on-some-targets, D1150.5) refuses Decrepify's state on a MonStats.txt primeevil
# monster: a curse whose Skills.txt auratargetstate is this States.txt state lowers nothing on a prime evil.
PRIME_EVIL_REFUSED_STATE = "decrepify"


def _curses(t, entries, prime_evil: bool = False) -> tuple[list[dict], dict[str, list[tuple[int, str]]]]:
    """Curses and enemy auras [(skill, level)] -> what each lowers ({element: [(value, from)]}). On a prime evil
    (`prime_evil`) a curse of PRIME_EVIL_REFUSED_STATE is refused, so it lowers nothing."""
    if not entries:
        return [], {}
    from .gamedata.skills import find_skill
    if not isinstance(entries, list) or len(entries) > 6:
        raise SimError("curses must be a list of at most 6 {skill, level}")
    calc = SkillCalc(t, {})
    shown, reduce = [], {}
    for e in entries:
        if not isinstance(e, dict):
            raise SimError("a curse is {skill, level}")
        name, lv = e.get("skill"), e.get("level")
        if not isinstance(name, str) or isinstance(lv, bool) or not isinstance(lv, int) or not 1 <= lv <= 99:
            raise SimError("a curse needs a skill name and a level 1-99")
        try:
            _c, sid = find_skill(t, name)
        except ValueError as ex:
            raise SimError(str(ex)) from ex
        r = t.skills[sid]
        if prime_evil and r.get("auratargetstate", "").strip() == PRIME_EVIL_REFUSED_STATE:
            shown.append({"skill": t.skill_name(sid), "level": lv, "lowers": ["nothing: refused on a prime evil"],
                          "source": "PD2's state apply refuses it on a MonStats.txt primeevil monster"})
            continue
        lines = []
        for i in range(1, 7):
            stat = r.get(f"aurastat{i}", "").strip()
            if stat not in RES_STATS:
                continue
            try:
                v = calc.formula(sid, f"aurastatcalc{i}", lv)
            except (Unevaluable, ZeroDivisionError):
                continue
            if v < 0:
                el = RES_STATS[stat]
                reduce.setdefault(el, []).append((-v, f"{t.skill_name(sid)} {lv}"))
                lines.append(f"-{-v}% {el}")
        if not lines:
            raise SimError(f"{t.skill_name(sid)} lowers no resistance (as far as its Skills.txt aurastats say)")
        shown.append({"skill": t.skill_name(sid), "level": lv, "lowers": lines,
                      "source": "Skills.txt aurastat/aurastatcalc at that level, no synergies"})
    return shown, reduce


def final_resist(base: int, reductions: list[int], pierce: int, element: str | None = None) -> tuple[int, str]:
    """PD2 wiki, Reducing Resistances: the value is damage.effective_resistance (D267.1, D285.1),
    the one rule the sheet uses too; `how` says what happened. (resistance, how)."""
    from .damage import IMMUNE, effective_resistance
    r, immune = effective_resistance(base, pierce, reductions, element)
    low = [x for x in reductions if x > 0]
    if base >= IMMUNE:
        how = f"{base} immune: lowering effects at half" if low else f"{base} immune"
    else:
        how = f"{base}" + (f" - {sum(low)} (curses/auras)" if low else "")
    if pierce:
        how += " (pierce does nothing while immune)" if immune else f" - {pierce} pierce"
    if not immune and r < 0:
        how += "; below 0 halved"
    return r, how


def hit_chance(ar: int, defense: int, clvl: int, mlvl: int, pct: int = 0) -> int:
    """PD2's to-hit chance (ProjectDiablo.dll 10304E70, build d966904eb5022c2e; brain entry
    to-hit-chance-pd2-function, D622.1): to-hit = AR + AR x pct / 100; factor = 111 x to-hit /
    (to-hit + defense) (stock 100); chance = 2 x clvl x factor / (clvl + mlvl), at least 5; above
    95 only 90/111 of the part above 95 counts, and it is at most 100. All integer."""
    to_hit = ar + ar * pct // 100
    if defense < 0:
        to_hit, defense = to_hit - defense, 0
    if to_hit < 0:
        defense, to_hit = defense - to_hit, 0
    div = to_hit + max(defense, 0)
    factor = 111 * to_hit // div if div else 100
    if clvl + mlvl <= 0:
        return 5
    chance = 2 * clvl * factor // (max(mlvl, 0) + clvl)
    if chance > 95:
        chance = 95 + (chance - 95) * 90 // 111
    return max(5, min(100, chance))


def target_defense(b: "Build", target: dict, tot=None) -> tuple[int, list[str]]:
    """The defense a player's hit meets (D2MOO SUNITDMG_IsHitSuccessful): ignore target defense
    makes it 0 except on uniques, superuniques and bosses; -% target defense (at most 100) takes
    that share off, halved (rounded down) against bosses and superuniques. `tot` reads the
    attacker's stats (one hand's view of them, D435.1); the character's totals when not given."""
    tot = tot or b.tot
    d, how = target["defense"], []
    if tot("item_ignoretargetac") > 0:
        if target["kind"] in ("unique", "superunique", "boss") or target.get("boss"):
            how.append(f"ignore defense: not on a {'boss' if target.get('boss') else target['kind']}")
        else:
            d = 0
            how.append("ignore defense: 0")
    frac = tot("item_fractionaltargetac")
    if frac > 0 and d:
        halved = target["kind"] in ("superunique", "boss") or target.get("boss")
        if halved:
            frac //= 2
        frac = max(0, min(frac, 100))
        d -= d * frac // 100
        how.append(f"-{frac}% target defense" + (" (half on a " + ("boss" if target.get("boss") else target["kind"])
                                                 + ")" if halved else ""))
    return d, how


# ---------------------------------------------------------------- one skill against the target
def evaluate(b: Build, sid: int | None, target: dict | None, tip: bool = True) -> dict:
    """One skill's hits, rate and damage per second on `target`; `tip`: with the skill panel's lines
    (`tooltip`), which nothing else here reads (the min-max planner asks without them, D894.4)."""
    t = b.t
    name = "Attack" if sid is None else t.skill_name(sid)
    level = 0 if sid is None else (b.levels.get(sid) or {}).get("level", 0)
    kind, hits, notes = b.hits(sid)
    rate = b.rate(sid, kind)
    if target and rate.get("not_moved") and not target.get("knockback", True):
        rate = {**rate["not_moved"], "assumes": rate.get("assumes", [])}   # Charge on a target it does not move
    if "assumes" in rate:   # what Charge's per-second figure assumes goes with the skill's notes
        notes = notes + rate["assumes"]
        rate = {k: v for k, v in rate.items() if k != "assumes"}
    two_hands = sid is None and bool(rate.get("hands")) and rate.get("hits") == 2 and b.dm.other is not None
    if two_hands:
        # the hands in turn (D360.1), each swing with its own weapon's hit (D403.1)
        hits = b.attack_hands()
        notes = notes + [
            "Dual wielding: every other plain attack is the off-hand's Left Hand Swing, which hits with that "
            "weapon (Skills.txt weapsel; D2MOO SKILLS_SrvDo001_Attack_LeftHandSwing, PLAYER_GetWeaponForSkill), "
            "so each hand's hit is worked out with its own weapon's damage, local affixes and critical/deadly "
            "strike, and the per-second figure takes them in turn. Each swing also rolls its own chance to hit: "
            "the weapon mastery for that weapon's type, and the other weapon's attack rating and target-defense "
            "bonuses switched off while it swings (D2MOO SUNITDMG_IsHitSuccessful, "
            "UNITS_MergeDualWieldWeaponStatLists; D435.1)."]
    crit_avg = b.crit["average_multiplier"]
    res_final, res_how = {}, {}
    entry = (b.done.get(name) or {}) if sid is not None else {}
    share = entry.get("pierce_share")
    own_pierce = entry.get("pierce_own") if entry.get("summoned") else None
    if target:
        for el in ELEMENTS:
            base = int(target["resists"].get(el, 0))
            red = [v for v, _f in target["reduce"].get(el, [])]
            pierce = b.tot(PIERCE[el]) if share is None else b.tot(PIERCE[el]) * share.get(el, 0) // 100
            if own_pierce is not None:
                pierce = own_pierce.get(el, 0)   # a summoned monster's own pierce only (D318.1)
                red = red + [x["value"] for x in (entry.get("lowers") or {}).get(el, [])]   # (D344.1)
            r, how = final_resist(base, red, pierce, el)
            res_final[el], res_how[el] = r, how
    chance, hc_from = _chance(b, sid, level, kind, target)
    rows = []
    for h in hits:
        rows.append(_hit_row(b, h, kind, crit_avg, res_final))
    hand_chances = None
    if two_hands and target:
        # each swing rolls its own chance to hit (D435.1)
        views = (b.dm, b.dm.hand(b.dm.other))
        # D897.3: Attack's A1 start switches the main weapon on; Left Hand Swing's mode (S3, an assassin's S4)
        # switches nothing, so its roll reads what Attack's fill left on: the main weapon's list
        hand_chances = [_hit_chance(b, None, 0, target, hand=v, stats=b.dm) for v in views]
        for row, h, (c, how) in zip(rows, hits, hand_chances):
            row["hit_chance"] = {"value": c, "from": how}
        cs = [c for c, _how in hand_chances]
        chance = sum(cs) / 2
        hc_from = "; ".join(f"{h['label']} {c}%: {how}" for h, (c, how) in zip(hits, hand_chances)) \
            + ". Each swing rolls its own; the value is the mean of the two"
        chance = _whole(chance)
    elif target and b.dm.other is not None and kind == "weapon skill" and len(hits) > 1 \
            and all(h.get("hand") for h in hits):
        # a sequence that strikes with each weapon in turn (D897.3): each strike's roll reads the weapon of the
        # strike before it, with its own weapon's mastery
        hand_chances = [_hit_chance(b, sid, level, target, hand=v, stats=sv) for v, sv in roll_views(b, hits)]
        for row, (c, how) in zip(rows, hand_chances):
            row["hit_chance"] = {"value": c, "from": how}
        chance = _whole(round(sum(c for c, _h in hand_chances) / len(hand_chances), 1))
        hc_from = "; ".join(f"{h['label']} {c}%: {how}" for h, (c, how) in zip(hits, hand_chances)) \
            + (". Each strike rolls its own, before its fill switches the weapons: with the stats of the weapon "
               "the strike before it left on (D897.3); the value is the mean")
    if rows and all(h.get("hand") or h.get("one_of") for h in hits):   # both hands in turn: the mean of their hits
        pick = {"label": (f"{name}: the mean of its {len(rows)} elements (each summon has one at random)"
                          if hits[0].get("one_of") else f"{name}: both weapons in turn"),
                "average_after_resist": round(sum(x["average_after_resist"] for x in rows) / len(rows), 1),
                "poison_dps": round(sum(x["poison_dps"] for x in rows) / len(rows), 1)}
    else:
        pick = max(rows, key=lambda x: x["average_after_resist"]) if rows else None
    out = {"skill": name, "level": level, "kind": kind, "hits": rows, "rate": rate,
           "hit_chance": {"value": chance, "from": hc_from}, "notes": notes}
    if sid is not None and tip:
        lines = tooltip(t, b.class_id, b.calc, sid, level)
        if lines:
            out["tooltip"] = lines
    if target:
        out["resists"] = {el: {"value": res_final[el], "how": res_how[el]} for el in ELEMENTS
                          if res_final[el] or target["resists"].get(el)}
    if "error" in rate or pick is None:
        out["dps"] = None
        out["why_no_dps"] = rate.get("error") or "no hit"
        return out
    landed = rate["per_second"] * chance / 100
    per_hit, poison = _landed_damage(pick), pick["poison_dps"]
    if hand_chances and sum(c for c, _how in hand_chances):
        # what a landed hit does on average, when the hands land at different rates: each hand's
        # hit weighted by its chance (landed x per_hit = rate x the mean of chance x hit)
        per_hit = sum(c * _landed_damage(r) for (c, _how), r in zip(hand_chances, rows)) \
            / sum(c for c, _how in hand_chances)
    out["headline"] = pick["label"]
    cyc = _cycle(b, sid, kind, rows, rate, chance, target, res_final) if kind == "charge-up" else None
    if cyc:
        rows.append(cyc["row"])
        out["cycle"], out["rate"], out["headline"] = cyc["info"], cyc["rate"], cyc["row"]["label"]
        landed, per_hit, poison = cyc["landed"], cyc["per_landed_hit"], cyc["poison_dps"]
        out["notes"].insert(0, cyc["info"]["summary"])
    elif kind == "charge-up":
        out["notes"].append(f"No finishing move could be worked out, so per second as if every hit were "
                            f"{pick['label']} (the strongest charge).")
    if entry.get("own_buffs") or not cyc:
        # a timed poison shorter than the gap between landed hits: a Shadow's Venom (D415.3), the character's
        # own (D897.5) or an item's
        poison -= _poison_gap(pick, landed, res_final)
    dps = landed * per_hit + poison
    pulse = entry.get("pulse") if entry.get("summoned") else None
    if pulse:
        # a summoned monster's own damage aura (D346.1): every pulse lands, no crits, its own line
        r = res_final.get(pulse["element"], 0) if target else 0
        each = 0.0 if r >= 100 else _avg([pulse["min"], pulse["max"]]) * (100 - r) / 100
        out["pulse"] = {"skill": pulse["skill"], "level": pulse["level"], "element": pulse["element"],
                        "per_pulse": [pulse["min"], pulse["max"]], "average_after_resist": round(each, 1),
                        "per_second": pulse["per_second"], "dps": round(each * pulse["per_second"], 1)}
        out["hit_dps"] = round(dps, 1)
        poison += each * pulse["per_second"]   # runs between the hits, like damage over time
        dps += each * pulse["per_second"]
        out["notes"].append(f"dps = its hits ({out['hit_dps']}) + its {pulse['skill']} aura "
                            f"({out['pulse']['dps']}: a pulse every {round(1 / pulse['per_second'], 2)} s to "
                            f"each enemy within {pulse['radius_yards']:g} yards).")
    # the character's open wounds and crushing blow are on its own hits, not a summon's (D318.1)
    own_hit = kind not in ("spell", "summon")
    ow = _open_wounds(b, landed, target) if own_hit else None
    if ow:
        dps += ow["dps"]
        out["open_wounds"] = ow
    out["dps"] = round(dps, 1)
    if entry.get("skill_hits"):
        # a Shadow's skills, each with the Shadow as the attacker (Forge #372, D372.1)
        out["pet_skills"] = _pet_skills(b, entry, target, res_final, attack=(pick, chance, per_hit))
        out["notes"].append(f"pet_skills: each skill the {entry['summoned']} uses, with it as the attacker; a "
                            "skill's dps there is as if every turn were that skill (how often it picks one is "
                            "not a set chance). The row's own dps is its "
                            f"{entry.get('attack', 'weapon hit')} alone."
                            + (" A trap it lays (kind trap) is your trap at its level of the skill (game code): "
                               "its shot is listed, with no dps." if entry.get("skills_laid") else ""))
    if entry.get("button_use"):
        # the Shadow Warrior's per second by the two skills on the save's buttons (Forge #416, D416.1)
        out["pet_weighted"] = _pet_weighted(b, entry, target, res_final)
        out["notes"].append("pet_weighted: its per second with its turns shared out by the two skills on the "
                            "save's buttons (PD2's 75% rolls and its wait between two skills, game code), charge "
                            "stages and what a finishing move releases followed; `assumes` says what it rests on. "
                            "The row's own dps stays the plain Attack alone.")
    if entry.get("summoned") and entry.get("count"):
        out["count"] = entry["count"]
        out["dps_all"] = round(dps * entry["count"], 1)
        out["notes"].append(f"Per second of one {entry['summoned']}; dps_all = all {entry['count']} the skill "
                            "keeps (Skills.txt petmax), each on its own target.")
    if target:
        cb = _crushing_blow(b, sid, target) if own_hit else None
        if cb:
            out["crushing_blow"] = cb
        out["time_to_kill"] = _ttk(target, landed, per_hit, poison + (ow or {}).get("dps", 0), cb,
                                   (cb or {}).get("damage_resist", 0))
        out["effective_dps"] = round(target["life"] / out["time_to_kill"]["seconds"], 1) \
            if out["time_to_kill"].get("seconds") else 0.0
    return out


def _pet_skills(b: Build, entry: dict, target: dict | None, res: dict,
                attack: tuple | None = None) -> list[dict]:
    """A Shadow's skill hits (shadows.skill_hits on the sheet entry) against the target: per skill
    its hits after resistance (the Shadow's own pierce only), its hit chance from its own attack
    rating, and a dps "as if every turn were this skill" from the pace the entry gives (D372.2).
    A charge-up skill's dps is its strongest charge's. A trap it lays (kind "trap", D415.1) is the
    character's trap at the Shadow's level: it meets the resistances a trap of the character's
    meets, and has no dps (how often a trap fires is not worked out).

    `attack` (the row's own plain Attack: its hit row, % chance to hit and damage a landed hit):
    the Shadow Warrior's plain Attacks in the wait a skill sets (the rate's `attacks_per_second`,
    shadows._rate, D450.1) are in that skill's dps, with their poison as _pet_weighted takes it."""
    from .summons import crit_multipliers
    pm, am = crit_multipliers(entry)
    out = []
    for s in entry["skill_hits"]:
        kind = s["kind"]
        laid = kind == "trap"   # what a trap it lays does: the character's trap (D415.1), not its hit
        r = res
        if laid and target:
            # that trap's share of the character's pierce (none for a sentry), no critical strike
            share = s.get("pierce_share") or {}
            r = {el: final_resist(int(target["resists"].get(el, 0)), [v for v, _f in target["reduce"].get(el, [])],
                                  b.tot(PIERCE[el]) * share.get(el, 0) // 100, el)[0] for el in ELEMENTS}
        rows = [_hit_row(b, {**h, "crit_avg": pm, "crit_all": 1 if laid else am}, kind, pm, r) for h in s["hits"]]
        pick = max(rows, key=lambda x: x["average_after_resist"] + x["poison_dps"])
        if s.get("always_hits"):
            chance = 100
        elif not target:
            chance = 100
        else:
            ar = (s.get("attack_rating_by_difficulty") or {}).get(target["difficulty"], s["attack_rating"])
            chance = hit_chance(ar, target["defense"], entry["pet_level"], target["level"])
        rate = s.get("rate") or {"error": "how often it could use this skill is not worked out"}
        x = {"skill": s["skill"], "level": s["level"], "kind": kind, "hits": rows, "headline": pick["label"],
             "hit_chance": chance, "rate": rate}
        if s.get("button"):
            x["button"] = s["button"]
        if "error" in rate:
            x["dps"], x["why_no_dps"] = None, rate["error"]
        else:
            landed = rate["per_second"] * chance / 100
            per_a = rate.get("attacks_per_second") or 0
            if per_a and attack:   # the plain Attacks it makes while the skill's wait runs (D450.1)
                a_row, a_chance, a_hit = attack
                a_landed = per_a * a_chance / 100
                poison = _mixed_poison([(landed, pick), (a_landed, a_row)], r)
                x["dps"] = round(landed * _landed_damage(pick) + a_landed * a_hit + poison, 1)
                x["plain_attacks"] = {"per_second": per_a, "hit_chance": a_chance, "dps": round(a_landed * a_hit, 1)}
            else:
                x["dps"] = round(landed * _landed_damage(pick) + pick["poison_dps"] - _poison_gap(pick, landed, r), 1)
        out.append(x)
    return out


def _pet_weighted(b: Build, entry: dict, target: dict | None, res: dict) -> dict:
    """The Shadow Warrior's one weighted per second (Forge #416, D416.1 to D416.3): its turns shared
    out by the two skills on the save's buttons (shadows._button_use: PD2's 75% rolls, the wait
    between two skills), the charge a charge-up skill is on from turn to turn and what a finishing
    move releases when it lands (shadows.weigh), each landed hit after the target's resistances
    with the Shadow's own critical strike, at its own chance to hit.

    Poison: a hit's 1 second of the Shadow's Venom is on the target for the landed hits a second
    that carry it x its second, at most all of it (as _poison_gap); a charge's poison per second
    runs on, the largest of the hits in use (as a character's cycle, D281.1)."""
    from . import shadows
    from .summons import crit_multipliers
    use = entry["button_use"]
    both_attack = all(x["skill"] == "Attack" for x in use["buttons"])
    assumes = list(shadows.USE_ASSUMES) + ([shadows.IMPORT_ASSUMES] if both_attack else [])
    charge = [a for a in use.get("actions") or [] if a["role"] == "charge-up"]
    if charge:
        last = min(a.get("charges_last_s", 0) for a in charge)
        assumes.append("its charges never run out between two turns" + (f" (they last {last} s, Skills.txt)" if last else ""))
        if any(a.get("carries") == "every hit" for a in use["actions"]):
            assumes.append("Dragon Claw's two hits both carry the charges and the second uses them up (game code)")
    out = {"buttons": use["buttons"], "assumes": assumes}
    if use.get("error"):
        return {"dps": None, "why_no_dps": use["error"], **out}
    pm, am = crit_multipliers(entry)
    rows = {s["skill"]: s for s in entry["skill_hits"]}
    acts = {a["skill"]: a for a in use["actions"]}
    ups = [a["skill"] for a in use["actions"] if a["role"] == "charge-up"]

    tohit_a_charge = [acts[u].get("tohit_a_charge", 0) for u in ups]

    def chance(name: str, held: tuple = ()) -> float:
        """Its chance to hit with `held` charges of each charge-up (in `ups` order): their progressive_tohit
        is flat in a monster's roll, beside the skill's own to-hit, before item_tohit_percent (D900.1)."""
        s = entry if name == "Attack" else rows[name]
        if not target or s.get("always_hits"):
            return 1.0
        bonus = sum(a * c for a, c in zip(tohit_a_charge, held))
        parts = s.get("to_hit") or {}
        flat = (parts.get("flat_by_difficulty") or {}).get(target["difficulty"])
        if bonus and flat is not None:
            ar = shadows.monster_to_hit(flat, bonus, parts.get("item_pct", 0))
        else:
            by = s.get("by_difficulty") or {}
            ar = (by.get(target["difficulty"]) or {}).get("attack_rating") if name == "Attack" else \
                (s.get("attack_rating_by_difficulty") or {}).get(target["difficulty"])
            ar = ar or s["attack_rating"]
        return hit_chance(ar, target["defense"], entry["pet_level"], target["level"]) / 100

    def row(h: dict, kind: str) -> dict:
        return _hit_row(b, {**h, "crit_avg": pm, "crit_all": am}, kind, pm, res)

    def plain(name: str) -> dict:
        if name == "Attack":
            return acts[name]["hit"]
        return max(rows[name]["hits"], key=lambda h: _avg(h["total"]))

    def event(name: str, key: tuple) -> tuple[str, dict]:
        a = acts[name]
        if key[0] == "hit":
            h = plain(name)
            return h["label"], row(h, a["kind"])
        if key[0] == "stage":
            h = next(x for x in rows[name]["hits"] if x.get("charge") == key[1])
            if len(key) > 2:   # with Tiger Strike's charges held, their damage % on this hit (D449.2)
                wc = a["with_charges"]
                c = dict(key[2])[wc["skill"]]
                h = next(x for x in wc["hits"][str(c)] if x.get("charge") == key[1])
                h = {**h, "label": f"{h['label']} with {wc['skill']}'s {c} held"}
            return h["label"], row(h, a["kind"])
        held = {u: c for u, c in zip(ups, key[1]) if c}
        wc = a.get("with_charges") or {}
        h = wc["hits"][str(held[wc["skill"]])] if held.get(wc.get("skill")) else plain(name)
        els = {k: dict(v) for k, v in (h.get("elements") or {}).items()}
        cobra = use.get("cobra_combat") if a["kind"] == "kick" else None
        if cobra and (cobra["skill"] not in held or any(n in held for n in cobra["not_with"])):
            cobra = None
        if cobra:
            # D740.2: its kick's landing lands Cobra Strike's stage combat (D714.1); Dragon Tail's explosion
            # is its own kick (103AF781) and keeps the Shadow's critical strike (D400.1)
            x = (els.get("fire") or {}).get("explosion")
            els = {k: dict(v) for k, v in cobra["elements"].items()}
            if x:
                els["fire (explosion)"] = {"min": round(x[0] * pm), "max": round(x[1] * pm)}
            h = cobra
        for u, c in held.items():   # stages 1 to c of each charge-up held; per-second payloads run on already
            for st in rows[u]["hits"]:
                n = st.get("charge")
                if not n or n > c:
                    continue
                p = st.get("payload")
                if p and not p.get("per_second"):
                    els[f"{p['element']} ({u} charge {n})"] = {"min": p["range"][0], "max": p["range"][1]}
                for k, v in (st.get("elements") or {}).items():
                    if v.get("ground"):   # the released meteor burns the ground too (D347.1)
                        els[f"{k} ({u} charge {n})"] = {**v, "over_time": True}
        label = f"{name} releasing " + " and ".join(f"{u} {'1' if c == 1 else f'1-{c}'}" for u, c in held.items())
        if cobra:
            label += f" (lands {cobra['label']})"
        h = {**h, "elements": els, "label": label}
        for u in held:   # Fists of Fire held: calc1 % of the landed hit's physical to fire, after the crit (D900.3)
            conv = acts[u].get("converts")
            if conv:
                h = _convert(h, *conv)
                h["converted"] = {"percent": conv[0], "to": conv[1], "from": f"{u}'s charges (D897.2, D900.3)"}
        return label, row(h, a["kind"])

    w = shadows.weigh(use, {name: (lambda c, n=name: chance(n, c)) if ups else chance(name) for name in acts})
    hits, by_skill = [], {name: 0.0 for name in acts}
    landed_rows = []
    for (name, key), per_s in w["events"].items():
        label, r = event(name, key)
        each = _landed_damage(r)
        hits.append({"hit": label, "landed_per_second": round(per_s, 4), "average_after_resist": r["average_after_resist"],
                     **({"ground_damage": r["ground_damage"]} if r.get("ground_damage") else {})})
        by_skill[name] += per_s * each
        landed_rows.append((per_s, r))
    poison = _mixed_poison(landed_rows, res)
    dps = sum(by_skill.values()) + poison
    total = sum(w["uses"].values())
    hits.sort(key=lambda x: -x["landed_per_second"] * (x["average_after_resist"] + x.get("ground_damage", 0)))
    out.update({
        "dps": round(dps, 1),
        "turns": [{"skill": name, "of_turns_pct": round(100 * w["uses"][name] / total, 1),
                   "uses_per_second": round(w["uses"][name], 4), "hit_chance": round(100 * chance(name)),
                   "dps": round(by_skill[name], 1)} for name in acts if w["uses"][name] > 0],
        "frames_per_turn": round(w["frames"], 2),
        "hits": hits[:MAX_WEIGHTED_HITS],
        "from": ("each turn in reach: " + shadows.turns_text(use)
                 + (" (PD2's 75% rolls, game code)" if len(acts) > 1 else " (neither button holds a skill it uses)")
                 + (f"; on {round(100 * w['waiting'], 1)}% of its turns the wait a skill sets (18 frames + a third "
                    "of its delay) has not run out, and it makes a plain Attack instead (game code; a frame more "
                    "or less in its pace changes this share)" if w["waiting"] else "")
                 + ("; a charge-up attack that lands builds the next charge and casts that stage (after 3 it "
                    "starts again at 1), and a finishing move that lands, the plain Attack too, casts every "
                    "stage built and uses the charges up; the charges held add their to-hit to its rolls, flat as a "
                    "monster's" + (", and Fists of Fire's turn part of a finisher's physical into fire"
                                   if any(acts[u].get("converts") for u in ups) else "") + " (game code)"
                    if ups else ""))})
    if poison:
        out["poison_dps"] = round(poison, 1)
    never = [f"{x['skill']} ({x['button']}): {x['why']}" for x in use["buttons"] if not x["used"] and x["skill"] != "Attack"]
    if never:
        out["never_used"] = never
    if len(hits) > MAX_WEIGHTED_HITS:
        out["hits_not_listed"] = len(hits) - MAX_WEIGHTED_HITS
    return out


# The attacker's stats SUNITDMG_IsHitSuccessful reads that sit on a weapon (attack_vs_montype is
# NOT_MODELLED). Each counts for the swinging weapon only when ItemStatCost.txt marks it damagerelated.
TO_HIT_STATS = ("tohit", "item_tohit_percent", "item_demon_tohit", "item_undead_tohit",
                "item_ignoretargetac", "item_fractionaltargetac")


def _damage_related(t) -> set:
    key = "_sim_damage_related"
    if key not in t._extra:
        t._extra[key] = {r.get("Stat", "").strip() for r in t.extra("ItemStatCost.txt")
                         if r.get("damagerelated", "").strip() == "1"}
    return t._extra[key]


def _mixed_poison(landed_rows: list[tuple[float, dict]], res: dict) -> float:
    """The poison per second of several kinds of hit, [(landed a second, its row)] (D416.1, D416.4):
    a timed poison (a Shadow's Venom, 1 second a hit) is on the target for the landed hits a second
    that carry it x its seconds, at most all of it, at their mean per second; a poison per second
    that runs on (a charge's) is the largest of the rows."""
    timed_rate = timed_sum = timed_secs = untimed = 0.0
    for per_s, r in landed_rows:
        full = _poison_gap(r, 0.0, res)   # its timed poison's per second while it is on the target
        if full and per_s > 0:
            timed_rate += per_s
            timed_sum += per_s * full
            timed_secs = r["over_time"]["poison"]["seconds"]
        untimed = max(untimed, r["poison_dps"] - full)
    return untimed + (timed_sum / timed_rate * min(1.0, timed_rate * timed_secs) if timed_rate else 0.0)


def _poison_gap(row: dict, landed: float, res: dict) -> float:
    """What to take off a row's poison per second when its poison (a Shadow's Venom: 1 second a
    hit, D415.3) is shorter than the time between two landed hits: it is on the target for
    landed hits a second x its seconds of the time, at most all of it."""
    v = (row.get("over_time") or {}).get("poison")
    if not v or not v.get("seconds"):
        return 0.0
    r = res.get("poison", 0)
    full = 0.0 if r >= 100 else _avg([v["min"], v["max"]]) / v["seconds"] * (100 - r) / 100
    return full * (1 - min(1.0, landed * v["seconds"]))


def _hit_chance(b: Build, sid, level: int, target: dict, hand=None, missile: bool = False,
                extra: tuple[int, str] = (0, ""), stats=None, mastery: bool = True) -> tuple[int, str]:
    """A player's attack against the target (D2MOO SUNITDMG_IsHitSuccessful): attack rating + its
    flat bonus against demons/undead; % = weapon mastery to-hit (melee hits only: a missile's is
    not counted there) + the skill's to-hit + item attack rating %; defense after ignore/-% target
    defense.

    `hand` (a damage.py hand view; a plain dual-wield attack's swings, D435.1) works it out for the
    weapon that swings: the mastery is the one for that weapon's type
    (SKILLS_GetWeaponMasteryBonus on PLAYER_GetWeaponForSkill, the skill's `weapsel`), and the
    other weapon's `damagerelated` stats are off the character while it swings
    (UNITS_MergeDualWieldWeaponStatLists when the swing starts, D2Common_11275), so its attack
    rating, attack rating %, bonus against demons/undead and ignore/-% target defense do not count.
    Without `hand` both weapons' count, as before. `missile`: a spell's missile with ToHit (D654.3), a
    missile hit (no melee mastery). `extra`: (to-hit %, what) the held charges add, in the skill's own sum
    (D897.1).

    `stats` (D897.3): the hand view whose weapon's stat list is on at the roll, when it is not `hand`'s: the
    roll (PD2's 10305140) comes before the fill switches the lists, so it reads what an attack-mode start
    switched on (the skill's own weapon; the main one for a kick) or else what the previous strike's fill
    left on (`roll_views`). The mastery is `hand`'s (the picker at the roll); `mastery` False: none (a kick
    of a class that can dual wield: its picker gives no weapon, so PD2's 103065E0 is not asked)."""
    dm = hand or b.dm
    sv = stats if stats is not None else hand
    off = {}
    if sv is not None:
        rel = _damage_related(b.t)
        off = {st: sv.oloc[st] for st in TO_HIT_STATS if st in rel and sv.oloc[st]}

    def tot(stat: str) -> int:   # both weapons' (the sheet's total), less `hand`'s other weapon's
        return b.dm.sh.total(b.dm.ctx, stat) - off.get(stat, 0)
    ar0 = b.out["attack_rating"]["value"] - off.get("tohit", 0)
    ar, parts = ar0, []
    for flag, stat, word in (("demon", "item_demon_tohit", "demons"), ("undead", "item_undead_tohit", "undead")):
        v = tot(stat) if target[flag] else 0
        if v:
            ar += v
            parts.append(f"+{v} vs {word}")
    pct = b.out["attack_rating"].get("percent", 0) - off.get("item_tohit_percent", 0) \
        + (b.calc.tohit(sid, level) if sid is not None else 0) + extra[0]
    mast = 0
    if mastery and not missile and not _ranged(b, sid):
        mast, _src = dm._type_param_matches("passive_mastery_melee_th")
        pct += mast
    d, how = target_defense(b, target, tot)
    chance = hit_chance(ar, d, b.out["level"], target["level"], pct)
    return chance, (f"attack rating {ar0}" + "".join(f" {p}" for p in parts) + f" x {100 + pct}%"
                    + (f" (weapon mastery +{mast}%)" if mast else "")
                    + (f" ({extra[1]} +{extra[0]}%)" if extra[0] else "")
                    + f" vs defense {d}" + (f" ({', '.join(how)})" if how else "")
                    + f", level {b.out['level']} vs {target['level']}"
                    + ("" if mastery or missile else " (no weapon mastery: a kick has no weapon)")
                    + (f"; {sv.other.name}'s own to-hit bonuses left out" if off else ""))


def _ranged(b: Build, sid) -> bool:
    """A missile hit (Damage.is_missile_hit): a bow or crossbow, or a skill whose Skills.txt range is rng,
    but not one whose srvdofunc hits in melee (Dragon Flight)."""
    from .damage import missile_hit
    return missile_hit(b.t, b.dm.weapon, (b.t.skills.get(sid) or {}) if sid is not None else {})


SRV_MISSILES = ("srvmissile", "srvmissilea", "srvmissileb", "srvmissilec")


def tohit_missiles(t, sid) -> list[str]:
    """The skill's server missiles whose Missiles.txt ToHit is set: PD2's missile hit handler rolls to hit
    for those (missile-unit-hit-pd2-handler, D654.3). In S14 the only spell with one is Blaze."""
    if sid is None:
        return []
    r = t.skills.get(sid) or {}
    names = [r.get(k, "").strip() for k in SRV_MISSILES]
    return [n for n in names if n and (t.missile(n) or {}).get("ToHit", "").strip() == "1"]


def _chance(b: Build, sid, level: int, kind: str, target: dict | None,
            extra: tuple[int, str] = (0, "")) -> tuple[int, str]:
    if kind == "spell":
        rolls = tohit_missiles(b.t, sid) if target else []
        if not rolls:
            return 100, "spells always land"
        chance, how = _hit_chance(b, sid, level, target, missile=True)
        return chance, f"its missile ({', '.join(rolls)}) rolls to hit: " + how
    if sid is not None and (b.done.get(b.t.skill_name(sid)) or {}).get("always_hits"):
        return 100, (b.done[b.t.skill_name(sid)].get("always_hits_from") or
                     "always lands (the game sets the hit as successful; D2MOO SKILLS_SrvDo150_Smite, kept by PD2)")
    if not target:
        return 100, "no target: every hit lands"
    e = (b.done.get(b.t.skill_name(sid)) or {}) if sid is not None else {}
    if kind == "summon":
        if not e.get("summoned"):
            return 100, "a summon's own hit: counted as landing"
        # the summoned monster's own attack rating and level (D318.1), the target's full defense
        ar = (e.get("by_difficulty", {}).get(target["difficulty"]) or {}).get("attack_rating", e["attack_rating"])
        chance = hit_chance(ar, target["defense"], e["pet_level"], target["level"])
        return chance, (f"{e['summoned']}'s attack rating {ar} vs defense {target['defense']}, level "
                        f"{e['pet_level']} vs {target['level']}")
    return _hit_chance(b, sid, level, target, extra=extra, **_roll_state(b, kind))


def _roll_state(b: Build, kind: str) -> dict:
    """What is on at the roll of one of the character's own attacks that the fill does not switch first (D897.3):
    with a weapon in each hand the main weapon's list and not the other's (an attack-mode start switches on the
    skill's weapon, the main one for these, D2Common 10819 -> 10932 by 10641; a fill whose weapon is the main
    one leaves it so); a kick of a class that can dual wield has no mastery (its weapon picker gives none)."""
    from .sheet import DUAL_WIELD_CLASSES
    from .tables import CLASSES
    out = {}
    if b.dm.other is not None and kind in OWN_ROLL_KINDS:
        out["stats"] = b.dm
    if kind == "kick" and 0 <= b.class_id < len(CLASSES) and CLASSES[b.class_id] in DUAL_WIELD_CLASSES:
        out["mastery"] = False
    return out


OWN_ROLL_KINDS = ("attack", "weapon skill", "charge-up", "kick")


def roll_views(b: Build, hits: list[dict]) -> list[tuple]:
    """[(hand view, stats view)] for each strike of a sequence that swings both weapons in turn (D897.3): a
    sequence mode's start switches no list, so each strike's roll reads the weapon of the strike before it (the
    first's, the last of the sequence before), and its mastery is its own weapon's (the picker at the roll)."""
    views = [b.dm if h.get("hand") != 2 else b.dm.hand(b.dm.other) for h in hits]
    return [(v, views[i - 1]) for i, v in enumerate(views)]


def _whole(x: float):
    """A frame count as an int when it is whole (a mean of two hands' frames can end in .5)."""
    return int(x) if float(x).is_integer() else x


def finishers(t) -> list[int | None]:
    """Skills.txt `finishing` = 1: the plain attack (None here) and the finishing moves."""
    out = []
    for sid, r in sorted(t.skills.items()):
        if (r.get("finishing") or "").strip() == "1":
            out.append(None if t.skill_name(sid) == "Attack" else sid)
    return out


def uses_up_charges(t, sid: int) -> bool:
    """Whether a landed hit of this skill that releases the charges also uses them up (D448.1, D416.2):
    the stock release ends each charge-up state through PD2's hook 1036EE20 (ProjectDiablo.dll, patch at
    D2Game 6FCB1DE4), which removes it only when the skill in use is in the set at 105DE9A8 (0, 255,
    260, 270, 275), the Skills.txt `finishing` skills an Assassin has. Left Hand Swing (srvdofunc 1, as
    Attack) releases them but has no `finishing`: it casts the stages and keeps the charges."""
    return (t.skills.get(sid, {}).get("finishing") or "").strip() == "1"


def _skill_key(t, key: str) -> int | None:
    """A Skills.txt row's id by its `skill` column (the table key, not a shown name)."""
    return next((i for i, r in t.skills.items() if (r.get("skill") or "").strip() == key), None)


CHARGE_PCT_SOURCE = ("D2Game.dll 6FCB22A0/6FCB1F10 (D2MOO SKILLS_ApplyProgressivePhysicalDamageBonus), which every "
                     "finishing move's damage code calls once per hit, PD2's own kick and Dragon Claw code "
                     "included (ProjectDiablo.dll 103022C0, 103AF210): damage % += held charges x Skills.txt "
                     "calc1 (D354.1).")
CHARGE_TOHIT_SOURCE = ("Each charge raised adds the charge-up's Skills.txt progressive_tohit aurastatcalc to its state "
                       "(ProjectDiablo.dll 1036F050); every melee roll while charges are held adds the unit's total to "
                       "the skill's own to-hit: Attack and Left Hand Swing, each Dragon Claw claw, each kick and the "
                       "charge-up attacks themselves (D2Game 6FCC2D26, 6FCB2ABF, 6FCB2BCB; ProjectDiablo.dll 103B2E03, "
                       "103B5FC9, 103B425D; D897.1).")
CONVERSION_SOURCE = ("D2Game.dll 6FCB18D0, the stock progressive pass for Skills.txt prgdam 4, on each landed hit while the "
                     "charges are held: calc1 at the skill's level with bonuses, at most 100, as that % of the whole "
                     "physical, after the critical roll, to the skill's element, no mastery (D897.2).")
CYCLE_SOURCE = ("PD2 patch notes (wiki Patch_Notes, read 2026-11-21): Season 2 \"cast the stage of the skill "
                "you are on ... if you use [a finisher] you will cast every stage of every charge you have "
                "generated\"; Season 5 \"maintain their third charge and allow you to use a finisher to cast "
                "all three stages at once\"; Season 8 Dragon Claw \"procs all built up charges on both weapon "
                "attacks before consuming them\". Finishers: Skills.txt `finishing`.")


def _add_charge_attack(stage: dict, frames, hits: int, chance, row: dict) -> None:
    """One charge-up attack of a cycle that has to land (D897.4): PD2's charge-up attack builds its charge only
    when it hits (ProjectDiablo.dll 103B2E4C, D354.1), so the attack is made again until it lands: on average
    100 / chance attacks for the one that casts the stage. Adds its damage, frames, landed and tried hits."""
    tries = 100 / chance
    stage["dmg"] += hits * _landed_damage(row)
    stage["frames"] += frames * tries
    stage["landed"] += hits
    stage["tries"] += hits * tries


def _off_first(b: Build, sid: int, level: int, kind: str, target: dict | None, main: float,
               frames, hits: int) -> dict | None:
    """The first attempt of a cycle's first charge-up after a two-claw Dragon Claw (D901.2, D903.1): the claw
    leaves the sequence position at 1, so a weapsel-3 charge-up (Tiger Strike, Fists of Fire, Claws of Thunder,
    Blades of Ice) rolls that one attempt with the off claw's to-hit stats and mastery; its retries roll with the
    main claw's (its event writes 0). `main`: the main claw's chance, which _add_charge_attack counted for every
    attempt. Returns what the off claw's first roll changes, {"frames", "tries"} (added to the cycle when its
    finisher is Dragon Claw), with the chance and how it is worked out; None when nothing changes."""
    if b.dm.other is None or not target or kind not in OWN_ROLL_KINDS or main <= 0 or sid is None:
        return None
    if _int((b.t.skills.get(sid) or {}).get("weapsel")) != WEAPSEL_BY_POSITION:
        return None
    if (b.done.get(b.t.skill_name(sid)) or {}).get("always_hits"):
        return None
    off = b.dm.hand(b.dm.other)
    chance, how = _hit_chance(b, sid, level, target, hand=off, stats=off)
    if chance <= 0:
        return None
    pm, po = main / 100, chance / 100
    # attempts until it lands: 1 + (1 - po) / pm with the first at the off claw's, 1 / pm counted
    d = 1 - po / pm
    return {"frames": frames * d, "tries": hits * d, "chance": chance,
            "from": f"the first attempt after Dragon Claw, with {b.dm.other.name}'s to-hit: " + how}


def _until_released(p_first: float, p_after: float, n: int, loaded: float, plain: float) -> tuple[float, float, float]:
    """Dragon Talon's n kicks over held charges (D354.1, D897.4): the first kick that lands carries them (its
    hit `loaded`, at `p_first`, the charges' attack rating on it) and the later ones are plain (`plain`, at
    `p_after`). Returns (damage, landed hits, chance the charges were released) of one use."""
    dmg = land = 0.0
    miss = 1.0
    for i in range(1, n + 1):
        hit = miss * p_first
        dmg += hit * (loaded + (n - i) * p_after * plain)
        land += hit * (1 + (n - i) * p_after)
        miss *= 1 - p_first
    return dmg, land, 1 - miss


def _held_ids(t, held) -> dict:
    """{shown name: Skills.txt id} of the charge-up skills in `held`."""
    names = {u for u, _s, _c in held}
    return {t.skill_name(sid): sid for sid in t.skills if t.skill_name(sid) in names}


def _finisher_evals(b: Build, held: list, bonus: int, bonus_from: str, label: str, target: dict | None,
                    res: dict, cache: dict | None = None) -> tuple[list[dict], list[dict]]:
    """Each finishing move the build has, as the end of a charge cycle (D281.1, D354.1, D448.1, D449.1):
    its hit casting stages 1 to n of every charge-up held (`held`: [(skill, {stage: hit row}, n)]) with
    `bonus`, Tiger Strike's held charges' damage %, in its own. Returns ([finisher], [not worked out]).

    A finisher is used until the hit that uses the charges up lands (D897.4: the release runs only on a
    landed hit, D354.1): `fframes`, `fdmg`, `fland` and `ftries` are its frames, damage, landed and tried hits
    until then, on average. Each hand's swing is its own weapon's hit at its own chance to hit (D897.3);
    with a weapon in each hand the plain attack's two swings in a row are `both` (the off hand's Left Hand
    Swing keeps the charges, D448.1). Dragon Talon: the first kick that lands carries the charges. `cache`
    keeps the hits and rates that do not depend on what is held."""
    t = b.t
    cache = {} if cache is None else cache
    crit_avg = b.crit["average_multiplier"]
    out, tried = [], []
    ids = _held_ids(t, held)
    # the held charges' to-hit on every finisher roll (D897.1) and the prgdam 4 conversions (D897.2)
    tohit = sum(b.charge_tohit_pct(ids[u], c) for u, _s, c in held if u in ids)
    ar = (tohit, f"{_held_text([(u, c) for u, _s, c in held])} held, their to-hit") if tohit else (0, "")
    convs = [(b.charge_conversion(ids[u]), u) for u, _s, c in held if u in ids and c > 0]
    convs = [(x, u) for x, u in convs if x]
    # the stages that are missiles (a srvprgfunc), cast by a release on a miss too (Dragon Claw, D897.4)
    missile_stage = {(u, n) for u, _s, c in held if u in ids for n in range(1, c + 1)
                     if _int((t.skills.get(ids[u]) or {}).get(f"srvprgfunc{n}"))}
    for fsid in finishers(t):
        fname = "Attack" if fsid is None else t.skill_name(fsid)
        flevel = 0 if fsid is None else (b.levels.get(fsid) or {}).get("level", 0)
        if fsid is not None and flevel <= 0:
            continue
        try:
            if ("hits", fsid, bonus) not in cache:
                cache[("hits", fsid, bonus)] = b.hits(fsid, bonus)
            fkind, fhits, _n = cache[("hits", fsid, bonus)]
        except SimError as e:
            tried.append({"finisher": fname, "why": str(e)})
            continue
        if ("rate", fsid) not in cache:
            cache[("rate", fsid)] = b.rate(fsid, fkind, finisher=True)   # one swing, by the hand that swings (D404.1)
        frate = cache[("rate", fsid)]
        if "error" in frate or not fhits:
            tried.append({"finisher": fname, "why": frate.get("error", "no hit")})
            continue
        dual_attack = fsid is None and bool(frate.get("hands")) and b.dm.other is not None
        if dual_attack:   # each swing is its own hand's hit (D403.1 on the cycle: D897.3)
            if ("hands", bonus) not in cache:
                cache[("hands", bonus)] = b.attack_hands(bonus)
            fhits = cache[("hands", bonus)]
        per_hand = bool(fhits[0].get("hand"))
        chances = _finisher_chances(b, fsid, flevel, fkind, target, per_hand, cache, ar)
        on_miss = fsid is not None and _int((t.skills.get(fsid) or {}).get("srvdofunc")) in RELEASE_ON_MISS_DOFUNCS
        frows, mrows = [], []
        cobra = _cobra_combat(b, held, cache) if fkind == "kick" else None
        for fh in (fhits if per_hand else fhits[:1]):   # dual wield: each weapon's hit (D244.2)
            for (pct, el), _u in convs:   # Fists of Fire's charges: physical to fire on the landed hit (D897.2)
                fh = _convert(fh, pct, el)
            els = {k: dict(v) for k, v in (fh.get("elements") or {}).items()}
            mels = {}
            if cobra is not None:
                # D740.2: the kick's landing lands Cobra Strike's stage combat, the kick's is removed unlanded
                # (D714.1); Dragon Tail's explosion is its own kick, worked out after (103AF781), so it stays
                x = (els.get("fire") or {}).get("explosion")
                els = {k: dict(v) for k, v in cobra["elements"].items()}
                if x:
                    c = fh.get("crit_avg", crit_avg)   # its own critical roll (D400.1)
                    els["fire (explosion)"] = {"min": round(x[0] * c), "max": round(x[1] * c)}
                fh = {**cobra, "elements": els}
            for u, stages, c in held:   # stages 1 to c of each held; per-second payloads run on already
                tag = "charge" if len(held) == 1 else f"{u} charge"
                for n in range(1, c + 1):
                    p = stages[n].get("payload")
                    if p and not p.get("per_second"):
                        els[f"{p['element']} ({tag} {n})"] = {"min": p["range"][0], "max": p["range"][1]}
                        if (u, n) in missile_stage:
                            mels[f"{p['element']} ({tag} {n})"] = els[f"{p['element']} ({tag} {n})"]
                    for k, v in (stages[n].get("over_time") or {}).items():
                        if v.get("ground"):   # the released meteor burns the ground too (D347.1)
                            els[f"{k} ({tag} {n})"] = {**v, "over_time": True}
                            if (u, n) in missile_stage:
                                mels[f"{k} ({tag} {n})"] = els[f"{k} ({tag} {n})"]
            frows.append(_hit_row(b, {**fh, "elements": els, "label": f"{fname} releasing {label}"},
                                  fkind, crit_avg, res))
            if on_miss:   # what a missed claw still casts: the stages that are missiles (D897.4)
                mrows.append(_hit_row(b, {"physical": [0, 0], "elements": mels, "no_crits": True,
                                          "label": f"{fname} missing, releasing {label}"}, fkind, crit_avg, res))
        if len(chances) < len(frows):   # one chance for both hands (no target: every hit lands)
            chances = chances * len(frows)
        frow = frows[0]
        if len(frows) > 1:   # both weapons in turn: the mean of their hits
            frow = {**frow, "both_weapons": True,
                    "average": round(sum(x["average"] for x in frows) / len(frows), 1),
                    "average_after_resist": round(sum(x["average_after_resist"] for x in frows) / len(frows), 1),
                    "poison_dps": round(sum(x["poison_dps"] for x in frows) / len(frows), 1),
                    "hands": [x["per_hit"] for x in frows]}
            frow.pop("hand", None)
            for x, (c, how) in zip(frows, chances):
                x["hit_chance"] = {"value": c, "from": how}
            frow["hit_chances"] = [c for c, _how in chances]
        frow.update({"charge": "finisher", "finisher": fname,
                     "releases": (list(range(1, held[0][2] + 1)) if len(held) == 1
                                  else {u: list(range(1, c + 1)) for u, _s, c in held})})
        if bonus:
            frow["charge_damage_pct"] = {"value": bonus, "from": bonus_from, "source": CHARGE_PCT_SOURCE}
        if tohit:
            frow["charge_tohit_pct"] = {"value": tohit, "from": ar[1], "source": CHARGE_TOHIT_SOURCE}
        if convs:
            frow["converted"] = [{"percent": pct, "to": el, "from": f"{u}'s charges", "source": CONVERSION_SOURCE}
                                 for (pct, el), u in convs]
        ff, hf = frate["frames"], frate["hits"]
        if cobra is not None:
            frow["lands"] = {"hit": cobra["label"], "source": COBRA_COMBAT_SOURCE}
        ps = [c / 100 for c, _how in chances]
        dmgs = [_landed_damage(x) for x in frows]
        both = None
        if fkind == "kick" and hf > 1:
            # Dragon Talon's kicks (D282.1, D354.1): the game releases the charges at the first kick that
            # lands (stock srvdofunc 42, D2Game 6FCB5FE0: the release runs before the next kick's damage is
            # worked out, and only after a landed kick), so that kick carries the payloads and the charges'
            # damage %, and the others are plain kicks; a use whose kicks all miss keeps the charges (D897.4)
            if ("plain", fsid) not in cache:
                cache[("plain", fsid)] = _hit_row(b, (b.hits(fsid)[1] if bonus else fhits)[0], fkind, crit_avg,
                                                  res)["average_after_resist"]
            pp = _finisher_chances(b, fsid, flevel, fkind, target, False, cache)[0][0] / 100   # no charges held
            e_dmg, e_land, release = _until_released(ps[0], pp, hf, dmgs[0], cache[("plain", fsid)])
            frow["payload_on"] = "the first kick that lands (the others are plain kicks)"
        elif on_miss:
            # Dragon Claw: each claw casts the stages hit or miss (a miss only its missiles: the hit's own
            # damage and the stages added to it need the landing) and the second uses them up (D897.4)
            ps_hits = ps if per_hand else ps[:1] * hf
            ds_hits = dmgs if per_hand else dmgs[:1] * hf
            ms_hits = [_landed_damage(x) for x in mrows] if per_hand else [_landed_damage(mrows[0])] * hf
            e_dmg = sum(p * d + (1 - p) * m for p, d, m in zip(ps_hits, ds_hits, ms_hits))
            e_land, release = sum(ps_hits), 1.0
        elif dual_attack:
            # the hands in turn, one swing a cycle: the cycle ends on the swing that lands (D897.4)
            release = sum(ps) / len(ps)
            e_dmg, e_land = sum(p * d for p, d in zip(ps, dmgs)) / len(ps), release
        else:
            # every hit casts the stages it lands with; the charges go with the last one's landing (Dragon
            # Claw's second claw, PD2's release 10304C00, D354.1), so a use whose last hit misses keeps them
            ps_hits = ps if per_hand else ps[:1] * hf
            ds_hits = dmgs if per_hand else dmgs[:1] * hf
            e_dmg = sum(p * d for p, d in zip(ps_hits, ds_hits))
            e_land, release = sum(ps_hits), ps_hits[-1]
        if release <= 0:
            tried.append({"finisher": fname, "why": "it cannot land"})
            continue
        lhs = _skill_key(t, "Left Hand Swing")
        # D448.1: the off hand's Left Hand Swing (id 5) casts the stages but keeps the charges (PD2's
        # 1036EE20 uses them up only for Skills.txt `finishing` skills, which it is not), and the hand
        # is the main one again: the next plain attack casts them all once more and uses them up
        keeps = dual_attack and lhs is not None and not uses_up_charges(t, lhs)
        if keeps and len(ps) == 2:
            # both swings in a row until the main hand's lands: each pair the off hand's then the main hand's
            (pm, po), (dm_, do) = ps, dmgs
            both = {"frames": sum(frate["hands"]) / pm, "dmg": (po * do + pm * dm_) / pm, "land": (po + pm) / pm,
                    "tries": 2 / pm}
        fchance = _whole(round(sum(c for c, _h in chances) / len(chances), 1))
        hows = list(dict.fromkeys(how for _c, how in chances))
        out.append({"row": frow, "fname": fname, "ff": ff, "hf": hf, "frate": frate, "fchance": fchance,
                    "fhc_from": "; ".join(hows) + (". Each hand rolls its own; the value is the mean"
                                                   if len(hows) > 1 else ""),
                    "fframes": ff / release, "fdmg": e_dmg / release, "fland": e_land / release,
                    "ftries": hf / release, "uses": 1 / release, "both": both,
                    "fpoison": frow["poison_dps"], "lhs_name": t.skill_name(lhs) if keeps else None,
                    # Dragon Claw with two claws ends at sequence position 1 (D901.2)
                    "leaves_off": on_miss and b.dm.other is not None})
    return out, tried


def _finisher_chances(b: Build, fsid, flevel: int, fkind: str, target: dict | None, per_hand: bool,
                      cache: dict, extra: tuple[int, str] = (0, "")) -> list[tuple[int, str]]:
    """The finisher's chance to hit, [(value, how)]: one per hand when each hand's hit is its own (the weapon
    that swings: its mastery, the other weapon's to-hit stats off; D435.1, D897.3), else one. `extra`: the
    held charges' to-hit (D897.1)."""
    key = ("chance", fsid, per_hand, extra[0])
    if key not in cache:
        if per_hand and target and b.dm.other is not None:
            # D897.3: the charge-up before it filled with the main weapon, and each strike's fill after it is
            # after its own roll, so in a cycle every roll reads the main weapon's list; each its own mastery
            cache[key] = [_hit_chance(b, fsid, flevel, target, hand=v, extra=extra, stats=b.dm,
                                      **{k: v2 for k, v2 in _roll_state(b, fkind).items() if k != "stats"})
                          for v in (b.dm, b.dm.hand(b.dm.other))]
        else:
            cache[key] = [_chance(b, fsid, flevel, fkind, target, extra)]
    return cache[key]


# PD2's srvdofuncs 171 and 172 make a combat for skill 265 only (ProjectDiablo.dll 103B3206: cmp 0x109)
COBRA_STAGE_SKILL = 265
# Fists of Fire's first stage (PD2's srvdofunc 39, 103AEE70) runs stock 38 first, which lands the kick's
# combat inside the release (6FCB33AC, D714.1); with it held too the order of the two decides (D739.1)
FOF_STAGE_LANDS = 39
COBRA_COMBAT_SOURCE = (
    "ProjectDiablo.dll 103B3244/103B34DB (D714.1, D740.2): Cobra Strike's stage 1 (and 3) makes a combat on the "
    "kicked target from an empty damage record, so no skill damage % (Cobra's nor the kick's), at Cobra Strike's "
    "SrcDam; the kick's landing lands that one and removes the kick's unlanded. The kick has no weapon "
    "(Skills.txt weapsel 4), so the fill takes the path without one: no critical or deadly strike, the unarmed "
    "strength % and no mastery (D2Game 6FCFC5A2, 6FC572C0)")


def fists_stage_skills(t) -> list[int]:
    """The skills whose stage 1 lands the kick's combat inside the release (Skills.txt srvprgfunc1 39)."""
    return [sid for sid, r in t.skills.items() if _int(r.get("srvprgfunc1")) == FOF_STAGE_LANDS]


def _cobra_held(t, names) -> bool:
    """Cobra Strike's charges held without Fists of Fire's (see _cobra_combat)."""
    names = set(names)
    return t.skill_name(COBRA_STAGE_SKILL) in names and not any(t.skill_name(s) in names
                                                                 for s in fists_stage_skills(t))


def _cobra_combat(b: Build, held: list, cache: dict) -> dict | None:
    """The hit a kick finisher lands over Cobra Strike's charges (D714.1, D740.2): Cobra's stage combat, a
    fill of the attack with no damage % at Cobra Strike's SrcDam while the kick (weapsel 4) is the used skill.
    None when Cobra Strike is not held, or when Fists of Fire is held too (its stage 1 lands a combat inside
    the release; that case is not modelled here)."""
    t = b.t
    if not _cobra_held(t, (u for u, _s, c in held if c)):
        return None
    if ("cobra",) not in cache:
        r = t.skills.get(COBRA_STAGE_SKILL) or {}
        label = f"{t.skill_name(COBRA_STAGE_SKILL)}'s stage attack"
        cache[("cobra",)] = {"label": label, **b.dm.weapon_hit(0, _int(r.get("SrcDam")) or 128, label,
                                                                   skill_weapon=False)}
    return cache[("cobra",)]


def _cycle_cands(stage: dict, fins: list[dict]) -> list[dict]:
    """The cycles a set of charge-up attacks (`stage`: their damage, frames, landed and tried hits, each attack
    until it lands, and the largest per-second poison) makes with each finisher (until its hit that uses the
    charges up lands, D897.4); with a weapon in each hand also the cycle of both swings (D448.1), the better of
    the two kept."""
    cands = []
    for f in fins:
        # a two-claw Dragon Claw leaves the off claw on for the next cycle's first weapsel-3 attempt (D903.1)
        of = stage.get("off_first") if f.get("leaves_off") else None
        frames = stage["frames"] + f["fframes"] + (of["frames"] if of else 0)
        secs = frames / FPS
        dmg = stage["dmg"] + f["fdmg"]
        poison = max(stage["poison"], f["fpoison"])
        c = {**f, "dps": dmg / secs + poison, "frames": _whole(round(frames, 1)), "secs": secs, "dmg": dmg,
             "landed_hits": stage["landed"] + f["fland"],
             "tries": stage["tries"] + f["ftries"] + (of["tries"] if of else 0), "poison": poison,
             "swings": 1, "off_first": of}
        if f.get("both"):
            # 3 charge-ups + both swings; the alternating one of D404.1 (the next charge-up drops the
            # kept charges) stays when it is the better of the two
            fb = f["both"]
            both = stage["frames"] + fb["frames"]
            bdmg = stage["dmg"] + fb["dmg"]
            bc = {**c, "dps": bdmg / (both / FPS) + poison, "frames": _whole(round(both, 1)), "secs": both / FPS,
                  "dmg": bdmg, "landed_hits": stage["landed"] + fb["land"], "tries": stage["tries"] + fb["tries"],
                  "swings": 2, "alternating_dps": c["dps"]}
            c = bc if bc["dps"] > c["dps"] else {**c, "both_swings_dps": bc["dps"]}
        cands.append(c)
    return cands


def _cycle(b: Build, sid: int, kind: str, rows: list[dict], rate: dict, chance: int,
           target: dict | None, res: dict) -> dict | None:
    """A charge-up skill's cycle (D281.1): its stage 1, 2 and 3 hits, each building a charge, then
    the finishing move that casts all three stages on each of its hits and consumes the charges.
    The finisher the build has that gives the most damage per second is the one used."""
    stages = {r["charge"]: r for r in rows if r.get("charge") in (1, 2, 3)}
    if set(stages) != {1, 2, 3} or "error" in rate:
        return None
    t = b.t
    name = t.skill_name(sid)
    fc, hc = rate["frames"], rate["hits"]
    if chance <= 0:
        return None
    stage = {"dmg": 0.0, "frames": 0.0, "landed": 0.0, "tries": 0.0,
             "poison": max(stages[n]["poison_dps"] for n in (1, 2, 3))}
    level = (b.levels.get(sid) or {}).get("level", 0)
    chances = {}
    for n in (1, 2, 3):   # the n-th attack rolls with the n - 1 charges already held (D897.1)
        x = b.charge_tohit_pct(sid, n - 1)
        chances[n] = _chance(b, sid, level, kind, target, (x, f"{n - 1} charge{'s' if n > 2 else ''} held"))[0] \
            if x and target else chance
        _add_charge_attack(stage, fc, hc, chances[n], stages[n])
    stage["off_first"] = _off_first(b, sid, level, kind, target, chances[1], fc, hc)
    bonus = b.charge_damage_pct(sid)   # Tiger Strike: its three charges' damage % on the finisher (D354.1)
    fins, tried = _finisher_evals(b, [(name, stages, 3)], bonus,
                                  f"{name}: 3 charges x its per-charge damage % (Skills.txt calc1), added to the "
                                  "finisher's own", f"{name} charges 1-3", target, res)
    cands = _cycle_cands(stage, fins)
    if not cands:
        return None
    best = max(cands, key=lambda c: c["dps"])
    hits_n = _whole(round(best["tries"], 2))   # tried hits a cycle, the misses made again included (D897.4)
    each = f"{best['hf']} hits, each" if best["hf"] > 1 else "its hit"
    info = {"finisher": best["fname"],
            "sequence": [stages[n]["label"] for n in (1, 2, 3)] + [best["row"]["label"]],
            "frames": best["frames"], "seconds": round(best["secs"], 3),
            "damage_per_cycle": round(best["dmg"], 1), "finisher_hit_chance": {"value": best["fchance"],
                                                                                "from": best["fhc_from"]},
            "alternatives": [{"finisher": c["fname"], "dps": round(c["dps"], 1)}
                             for c in sorted(cands, key=lambda c: -c["dps"])],
            "source": CYCLE_SOURCE,
            "summary": f"Per second as a cycle: {name} charges 1, 2 and 3, then {best['fname']} casting all "
                       f"three stages ({each} carrying the three payloads) and consuming the charges; "
                       f"{best['frames']} frames per cycle."}
    if best["off_first"]:
        info["first_attempt_after_finisher"] = _off_first_info(best["off_first"], name, chances[1])
        info["summary"] += f" {info['first_attempt_after_finisher']['text']}"
    if best["frate"].get("hands") and best["fname"] == "Attack":
        main, off = best["frate"]["hands"]
        alt, both = _whole(round(stage["frames"] + main, 1)), _whole(round(stage["frames"] + off, 1))
        if best["swings"] == 2:
            info["sequence"] = info["sequence"][:3] + [best["row"]["label"].replace(best["fname"], best["lhs_name"], 1),
                                                       best["row"]["label"]]
            info["finisher_hands"] = {
                "frames": [main, off], "swings": 2,
                "alternating_dps": round(best["alternating_dps"], 1),
                "from": "the off hand's Left Hand Swing casts all three stages but keeps the charges (PD2's "
                        "hook 1036EE20 uses them up only for the Skills.txt finishing skills: Attack, Dragon "
                        "Talon, Dragon Claw, Dragon Tail, Dragon Flight; D448.1), and the plain attack changes "
                        "hands every time it is used, so the main hand's Attack that follows casts them again "
                        f"and uses them up: {main} + {off} frames for the two swings, a {best['frames']}-frame "
                        "cycle. Ending each cycle on one swing instead (the next charge-up drops the kept "
                        f"charges) would be {round(best['alternating_dps'], 1)} a second. The damage of both "
                        "swings is still the main-hand weapon's hit."}
            info["summary"] = (f"Per second as a cycle: {name} charges 1, 2 and 3, then the off hand's Left Hand "
                               "Swing casting all three stages and keeping the charges, then the main hand's "
                               f"Attack casting them again and consuming them; {best['frames']} frames per cycle.")
        else:
            keeps = "both_swings_dps" in best   # Left Hand Swing keeps the charges (D448.1)
            info["finisher_hands"] = {
                "frames": [main, off], "swings": 1,
                "from": "the plain attack changes hands every time it is used: the main hand's Attack uses the "
                        "charges up, " + (
                            "the off hand's Left Hand Swing casts all three stages but keeps them (PD2's hook "
                            "1036EE20 uses them up only for the Skills.txt finishing skills; D448.1) and the "
                            "next charge-up drops them. " if keeps else
                            "and so does the off hand's Left Hand Swing (its Skills.txt finishing). ")
                        + f"The finisher takes {main} frames in one cycle and {off} in the next, so a cycle is "
                        f"{alt} then {both} frames; the figures here are the mean of the two. "
                        + (f"Following the off hand's swing with the main hand's Attack, which casts the kept "
                           f"charges again, would be {round(best['both_swings_dps'], 1)} a second. " if keeps else "")
                        + "Its damage is still the main-hand weapon's hit in both."}
            if keeps:
                info["finisher_hands"]["both_swings_dps"] = round(best["both_swings_dps"], 1)
            info["summary"] += (f" The finisher's hand changes each cycle (main {main}, off {off} frames"
                                + ("; the off hand's swing keeps the charges and the next charge-up drops them"
                                   if keeps else "") + "): the mean of the two cycles.")
    if tried:
        info["finishers_not_worked_out"] = tried
    return {"row": best["row"], "info": info, "poison_dps": best["poison"],
            "landed": best["landed_hits"] / best["secs"],
            "per_landed_hit": best["dmg"] / best["landed_hits"] if best["landed_hits"] else 0.0,
            "rate": {"frames": best["frames"], "hits": hits_n, "kind": "cycle",
                     "per_second": round(FPS * hits_n / best["frames"], 4),
                     "from": f"cycle: 3 x {name} ({fc} frames" + (f" for {hc} hits" if hc > 1 else "") + " each"
                             + (f", made {round(stage['tries'] / (3 * hc), 2):g} times on average for the one that "
                                "lands" if stage["tries"] > 3 * hc + 1e-9 else "") + ") + "
                             + (f"{best['lhs_name']} ({best['frate']['hands'][1]}) + {best['fname']} ({best['frate']['hands'][0]} frames"
                                if best["swings"] == 2 else
                                f"{best['fname']} ({best['ff']} frames" + (f" for {best['hf']} hits" if best["hf"] > 1 else ""))
                             + (f", until the hit that uses the charges up lands: {round(best['uses'], 2):g} uses"
                                if best["uses"] > 1.0001 else "")
                             + f") = {best['frames']} frames for {hits_n} hits",
                     "charge_up": rate, "finisher": best["frate"]}}


OFF_FIRST_SOURCE = ("D2Common #10641 (6FD81B90) at weapsel 3 picks the weapon by the parity of the sequence position, "
                    "which an attack-mode start does not reset; a full Dragon Claw leaves it at 1, the off claw "
                    "(D901.2, D903.1)")


def _off_first_info(of: dict, name: str, main) -> dict:
    """What the cycle shows of the first charge-up attempt after a two-claw Dragon Claw (D903.1)."""
    return {"value": of["chance"], "main_claw": main, "from": of["from"], "source": OFF_FIRST_SOURCE,
            "text": f"After Dragon Claw the first {name} attempt rolls with the off claw's to-hit "
                    f"({of['chance']}%, main claw {main}%); its retries with the main claw's."}


COMBO_SOURCE = ("PD2's one charge-up attack (Skills.txt srvdofunc 170, ProjectDiablo.dll 103B2CD0): a hit sets its "
                "own skill's charges to the most held by any charge-up skill + 1 and casts that stage, and with 3 "
                "held it first drops every charge; a finishing move casts stages 1 to n of each charge-up held "
                "(D416.2). Tiger Strike's held charges add their damage % to every hit of the other charge-up skill "
                "and of the finisher (D2Game 6FCB22A0, D354.1, D449.2).")
MAX_COMBO_ORDERS = 3   # the other orders listed beside the best one


def _own_resists(b: Build, target: dict | None) -> dict:
    """The target's resistances against the character's own hits (as evaluate works them out)."""
    if not target:
        return {}
    return {el: final_resist(int(target["resists"].get(el, 0)), [v for v, _f in target["reduce"].get(el, [])],
                             b.tot(PIERCE[el]), el)[0] for el in ELEMENTS}


def _held_text(held) -> str:
    return " and ".join(f"{u} {'1' if c == 1 else f'1-{c}'}" for u, c in held)


def _combo(b: Build, ups: list[tuple[int, dict]], target: dict | None) -> dict | None:
    """A cycle that mixes the character's charge-up skills (Forge #449, D449.1): three charge-up attacks,
    each of any of them, then a finishing move. PD2's charge-up attack lands as the stage "most charges
    held by any charge-up + 1" (D416.2), so the k-th attack of a cycle is stage k whichever skill makes it,
    each skill holds the stage of its last attack, and the finisher casts stages 1 to n of each one held.
    Tiger Strike's held charges add their damage % to the other skill's later hits and to the finisher's
    (D449.2). Every order of every skill (`ups`: the evaluated rows whose own cycle is worked out) with
    every finisher is tried; the best is a row of its own when it beats each of its skills' own cycle."""
    from itertools import product
    ups = [(sid, r) for sid, r in ups if r.get("cycle") and r.get("dps") is not None]
    if len(ups) < 2:
        return None
    t = b.t
    crit_avg = b.crit["average_multiplier"]
    res = _own_resists(b, target)
    sk = {}
    for sid, row in ups:
        cu = row["rate"]["charge_up"]
        sk[sid] = {"name": row["skill"], "kind": row["kind"], "fc": cu["frames"], "hc": cu["hits"], "level": row["level"],
                   "chance": row["hit_chance"]["value"], "pct": b.charge_damage_pct(sid, 1), "alone": row["dps"],
                   "stages": {h["charge"]: h for h in row["hits"] if h.get("charge") in (1, 2, 3)}}
    hits_with: dict = {}
    rows_with: dict = {}

    def stage_row(sid: int, n: int, by: tuple) -> dict:
        """Stage n of `sid` with `by` ((skill, charges) of Tiger Strike held) adding its damage %."""
        extra = sum(c * sk[u]["pct"] for u, c in by)
        if not extra:
            return sk[sid]["stages"][n]
        if (sid, n, by) not in rows_with:
            if (sid, extra) not in hits_with:
                hits_with[(sid, extra)] = {h["charge"]: h for h in b.hits(sid, extra)[1] if h.get("charge")}
            h = hits_with[(sid, extra)][n]
            label = f"{h['label']} with " + " and ".join(f"{sk[u]['name']}'s {c} held" for u, c in by)
            rows_with[(sid, n, by)] = {**_hit_row(b, {**h, "label": label}, sk[sid]["kind"], crit_avg, res),
                                       "charge": n, "charge_pct": extra}
        return rows_with[(sid, n, by)]

    fcache: dict = {}
    fins_by: dict = {}
    tried_all: list = []
    cands = []
    for seq in product(list(sk), repeat=3):
        if len(set(seq)) == 1:
            continue   # one skill alone: its own row's cycle
        last: dict = {}
        if any(sk[x]["chance"] <= 0 for x in seq):
            continue
        stage = {"dmg": 0.0, "frames": 0.0, "landed": 0.0, "tries": 0.0, "poison": 0.0}
        srows, nhits = [], 0
        for n, sid in enumerate(seq, 1):   # the n-th attack lands as stage n: the most held + 1
            s = sk[sid]
            r = stage_row(sid, n, tuple((u, c) for u, c in last.items() if u != sid and sk[u]["pct"]))
            x = sum(b.charge_tohit_pct(u, c) for u, c in last.items())   # every state held, its to-hit (D897.1)
            if x and target:
                if ("stage chance", sid, x) not in fcache:
                    fcache[("stage chance", sid, x)] = _chance(b, sid, s["level"], s["kind"], target, (x, "held"))[0]
                ch = fcache[("stage chance", sid, x)]
            else:
                ch = s["chance"]
            _add_charge_attack(stage, s["fc"], s["hc"], ch, r)
            if n == 1:
                if ("off first", sid) not in fcache:
                    fcache[("off first", sid)] = _off_first(b, sid, s["level"], s["kind"], target, ch, s["fc"], s["hc"])
                stage["off_first"] = fcache[("off first", sid)]
            stage["poison"] = max(stage["poison"], r["poison_dps"])
            srows.append(r)
            nhits += s["hc"]
            last[sid] = n
        held = tuple(sorted(last.items(), key=lambda x: x[1]))
        if held not in fins_by:
            bonus = sum(c * sk[u]["pct"] for u, c in held)
            names = [(sk[u]["name"], c) for u, c in held]
            fins_by[held] = _finisher_evals(
                b, [(sk[u]["name"], sk[u]["stages"], c) for u, c in held], bonus,
                "; ".join(f"{sk[u]['name']}: {c} charge{'s' if c > 1 else ''} x its per-charge damage % (Skills.txt "
                          "calc1)" for u, c in held if sk[u]["pct"]) + ", added to the finisher's own",
                _held_text(names), target, res, fcache)
            tried_all += [x for x in fins_by[held][1] if x not in tried_all]
        for c in _cycle_cands(stage, fins_by[held][0]):
            cands.append({**c, "seq": seq, "srows": srows, "nhits": nhits, "held": held})
    if not cands:
        return None
    cands.sort(key=lambda c: -c["dps"])
    best = cands[0]
    seq, held = best["seq"], best["held"]
    names = list(dict.fromkeys(sk[s]["name"] for s in seq))
    hits_n = _whole(round(best["tries"], 2))   # tried hits, the misses made again included (D897.4)
    ow = _open_wounds(b, best["landed_hits"] / best["secs"], target)
    dps = best["dps"] + (ow["dps"] if ow else 0)
    if dps <= max(sk[s]["alone"] for s in set(seq)):
        return None   # mixing them does not beat either alone
    fin = best["row"]
    if best["swings"] == 2:
        fin = {**fin, "label": fin["label"] + f" (after the off hand's {best['lhs_name']}, which keeps them)"}
    order = ", ".join(sk[s]["name"] for s in seq)
    lifts = [f"{r['charge_pct']}% to {r['label'].split(' with ')[0]}" for r in best["srows"] if r.get("charge_pct")]
    if fin.get("charge_damage_pct"):
        lifts.append(f"{fin['charge_damage_pct']['value']}% to the finisher")
    pct_from = next((sk[u]["name"] for u, _c in held if sk[u]["pct"]), None)
    summary = (f"Mixed cycle: {order}, then {best['fname']} casting "
               f"{_held_text([(sk[u]['name'], c) for u, c in held])}"
               + (" twice (the off hand's swing keeps the charges)" if best["swings"] == 2 else "")
               + f"; {best['frames']} frames. Each attack lands as the next stage of the charges held.")
    first = _off_first_info(best["off_first"], sk[seq[0]]["name"], sk[seq[0]]["chance"]) if best["off_first"] else None
    if first:
        summary += f" {first['text']}"
    more = ((f"{pct_from}'s held charges add " + " and ".join(lifts) + ". " if lifts else "")
            + "Alone: " + ", ".join(f"{sk[s]['name']} {sk[s]['alone']}" for s in dict.fromkeys(seq)) + ".")
    others, seen = [], {(seq, best["fname"])}
    for c in cands[1:]:
        if len(others) >= MAX_COMBO_ORDERS:
            break
        if (c["seq"], c["fname"]) in seen:
            continue
        seen.add((c["seq"], c["fname"]))
        others.append({"order": ", ".join(sk[s]["name"] for s in c["seq"]), "finisher": c["fname"],
                       "dps": round(c["dps"], 1)})
    parts = " + ".join(f"{sk[s]['name']} ({sk[s]['fc']})" for s in seq)
    out = {"skill": " + ".join(names), "level": None, "kind": "charge-up combo",
           "hits": best["srows"] + [fin],
           "rate": {"frames": best["frames"], "hits": hits_n, "kind": "cycle",
                    "per_second": round(FPS * hits_n / best["frames"], 4),
                    "from": f"cycle: {parts} + "
                            + (f"{best['lhs_name']} ({best['frate']['hands'][1]}) + Attack ({best['frate']['hands'][0]}"
                               if best["swings"] == 2 else f"{best['fname']} ({best['ff']}")
                            + f" frames) = {best['frames']} frames for {hits_n} hits"},
           "hit_chance": {"value": round(100 * best["landed_hits"] / hits_n) if hits_n else 0,
                          "from": "of its hits, each at its own: "
                                  + ", ".join(f"{sk[s]['name']} {sk[s]['chance']}%" for s in dict.fromkeys(seq))
                                  + f", {best['fname']} {best['fchance']}%"},
           "notes": [summary, more],
           "headline": fin["label"],
           "cycle": {"skills": names, "order": [sk[s]["name"] for s in seq], "finisher": best["fname"],
                     "swings": best["swings"],
                     "sequence": [r["label"] for r in best["srows"]] + [fin["label"]],
                     "frames": best["frames"], "seconds": round(best["secs"], 3),
                     "damage_per_cycle": round(best["dmg"], 1),
                     "finisher_hit_chance": {"value": best["fchance"], "from": best["fhc_from"]},
                     "alone": {sk[s]["name"]: sk[s]["alone"] for s in dict.fromkeys(seq)},
                     "other_orders": others, "source": COMBO_SOURCE, "summary": summary}}
    if first:
        out["cycle"]["first_attempt_after_finisher"] = first
    if tried_all:
        out["cycle"]["finishers_not_worked_out"] = tried_all
    if ow:
        out["open_wounds"] = ow
    out["dps"] = round(dps, 1)
    if target:
        landed, per_hit = best["landed_hits"] / best["secs"], best["dmg"] / best["landed_hits"]
        cb = _crushing_blow(b, seq[-1], target)
        if cb:
            out["crushing_blow"] = cb
        out["time_to_kill"] = _ttk(target, landed, per_hit, best["poison"] + (ow or {}).get("dps", 0), cb,
                                   (cb or {}).get("damage_resist", 0))
        out["effective_dps"] = round(target["life"] / out["time_to_kill"]["seconds"], 1) \
            if out["time_to_kill"].get("seconds") else 0.0
    return out


def _landed_damage(row: dict) -> float:
    """What one landed hit of this row does: the hit and the whole burn of the ground it sets on fire."""
    return row["average_after_resist"] + row.get("ground_damage", 0)


def _hit_row(b: Build, h: dict, kind: str, crit_avg: float, res: dict) -> dict:
    # uber_difficulty's absorbs (D534.3, D2MOO SUNITDMG_ApplyResistancesAndAbsorb): after resistance,
    # the absorbed part is taken off the hit and heals the target (SUNITDMG_ExecuteEvents' absorbed
    # life; PD2's 10306CB0 keeps it, D496.4), so a hit takes v x (1 - 2 x absorb %) off its life
    absorb = getattr(b, "absorb", None) or {}
    keep = {el: 1 - 2 * a / 100 for el, a in absorb.items()}
    phys = h["physical"]
    crit = h.get("crit_avg", crit_avg) if (kind != "spell" or h.get("crits")) and not h.get("no_crits") else 1.0
    parts = {"physical": [round(phys[0] * crit), round(phys[1] * crit)]} if phys[1] else {}
    poison_dps = ground = 0.0
    over = {}
    for k, v in (h.get("elements") or {}).items():
        el = k.split(" ")[0]
        if v.get("ground"):   # burning ground (D347.1): its whole burn per landed hit, not a rate
            over[k] = {x: v[x] for x in ("min", "max", "seconds", "ground", "per_second", "panel_per_second", "flames",
                                         "target_size", "missile") if x in v}
            ground += _avg([v["min"], v["max"]]) * max(0, 100 - res.get(el, 0)) / 100 * keep.get(el, 1)
            continue
        if v.get("over_time"):
            sec = v.get("seconds") or 0
            over[k] = {"min": v["min"], "max": v["max"], "seconds": sec}
            if sec:
                poison_dps += _avg([v["min"], v["max"]]) / sec * (100 - res.get(el, 0)) / 100 \
                    if res.get(el, 0) < 100 else 0
            continue
        if v.get("per_second"):
            over[k] = {"min": v["min"], "max": v["max"], "per_second": True}
            poison_dps += _avg([v["min"], v["max"]]) * max(0, 100 - res.get(el, 0)) / 100 * keep.get(el, 1)
            continue
        cur = parts.setdefault(el, [0, 0])
        conv = v.get("converted_physical") or [0, 0]   # converted after the critical roll (D282.1)
        parts[el] = [cur[0] + v["min"] + round(conv[0] * (crit - 1)), cur[1] + v["max"] + round(conv[1] * (crit - 1))]
    allc = h.get("crit_all")
    if allc and allc != 1:   # a summoned monster's critical hits: every part x2 (D318.1)
        parts = {el: [round(v[0] * allc), round(v[1] * allc)] for el, v in parts.items()}
    after = absorbed = 0.0
    for el, rng in parts.items():
        r = res.get(el, 0)
        v = 0 if r >= 100 else _avg(rng) * (100 - r) / 100
        a = v * absorb.get(el, 0) / 100
        after += v - 2 * a
        absorbed += a
    row = {"label": h.get("label"), "per_hit": {k: v for k, v in parts.items()},
           "average": round(sum(_avg(v) for v in parts.values()), 1),
           "average_after_resist": round(after, 1), "poison_dps": round(poison_dps, 1)}
    if absorbed:
        row["absorbed"] = round(absorbed, 1)   # taken off the hit and healed: average_after_resist is net (D534.3)
    if over:
        row["over_time"] = over
    if ground:
        row["ground_damage"] = round(ground, 1)
    if crit != 1 and (phys[1] or any(v.get("converted_physical") for v in (h.get("elements") or {}).values())):
        row["crit_multiplier"] = crit
    if h.get("charge"):
        row["charge"] = h["charge"]
    if h.get("hand"):
        row["hand"] = h["hand"]
    if h.get("payload"):
        row["payload"] = {**h["payload"], "from": h.get("payload_from")}
    if h.get("converted"):
        row["converted"] = h["converted"]
    return row


def _map_boss(row: dict) -> bool:
    """Whether a MonStats row is one of PD2's 46 map and dungeon bosses (drops.MAP_BOSSES, the six lists
    ProjectDiablo.dll 103712F0 tests; crushing blow's divisor 30 for a prime evil, D550.1)."""
    from .gamedata.drops import MAP_BOSSES
    mid = row.get("Id", "").strip()
    return any(mid == m for rows in MAP_BOSSES.values() for _c, m in rows)


def _damage_resist(target: dict | None, pierce: int = 0) -> int:
    """The target's damage resist as PD2's crushing blow and Open Wounds read it: its physical
    resistance with curses and auras (the resistance rule), then `pierce` off it when under 100,
    below 0 halved as PD2's Open Wounds code does (open-wounds-damage-pd2-formula, D550.2) and as its
    resist step does too (D708.1, D722.1). 0 with no target."""
    if not target:
        return 0
    red = [v for v, _f in target["reduce"].get("physical", [])]
    return final_resist(int(target["resists"].get("physical", 0)), red, pierce)[0]


def ow_stacks(procs: float) -> float:
    """The mean Open Wounds stacks on the target for `procs` a second at random times (D654.2): the
    attacker's one list lasts OW_SECONDS after its last proc, and each proc while it is on adds a stack
    up to OW_STACKS (open-wounds-damage-pd2-formula). With p the chance that the next proc comes
    within OW_SECONDS, the list is on p of the time, and a list that is on holds a run of procs each
    within OW_SECONDS of the one before (one more with chance p): p x (1 + p + p^2) at 3 stacks."""
    if procs <= 0:
        return 0.0
    p = 1 - math.exp(-procs * OW_SECONDS)
    return p * sum(p ** k for k in range(OW_STACKS))


def _open_wounds(b: Build, landed: float, target: dict | None) -> dict | None:
    chance = min(b.tot("item_openwounds"), 100)
    if chance <= 0 or landed <= 0:
        return None
    lvl = max(1, min(b.out["level"], 99))
    deep = b.tot("deep_wounds")
    per = OPEN_WOUNDS_DPS[lvl - 1] + deep * OW_DEEP_PER_SECOND
    stacks = ow_stacks(landed * chance / 100)
    pierce = b.tot("passive_phys_pierce") if target else 0
    dr = _damage_resist(target, pierce)
    dps = stacks * per * (100 - dr) / 100 if dr < 100 else 0
    return {"chance": chance, "per_stack_per_second": round(per, 1), "stacks": round(stacks, 2), "dps": round(dps, 1),
            "damage_resist": dr,
            "from": f"PD2's Open Wounds code: {OPEN_WOUNDS_DPS[lvl - 1]}/s at level {lvl}"
                    + (f" + 125/256 of {deep} open wounds damage" if deep else "")
                    + f", one list that each proc renews for {OW_SECONDS} s, up to {OW_STACKS} stacks, x (100 - damage resist"
                    + (f" less {pierce} physical pierce" if pierce else "") + ") %"}


def _crushing_blow(b: Build, sid, target: dict) -> dict | None:
    chance = b.tot("item_crushingblow")   # Damage.tot: the other weapon's is off (damagerelated, D707.12)
    eff = b.tot("item_crushingblow_efficiency")
    # PD2's crushing blow code adds the layers of both stats that are item types of the weapon that
    # hits (10381790 at 10346A95 and 10346C79, brain smite-crushing-blow-bonus, D1035.4): Two Hand
    # Mastery's on a 2han weapon with the other hand empty. A layered event alone rolls with them alone.
    typed = (b.dm._type_param_matches("item_crushingblow"), b.dm._type_param_matches("item_crushingblow_efficiency"))
    chance, eff = chance + typed[0][0], eff + typed[1][0]
    bonus = (b.done.get(b.t.skill_name(sid)) or {}).get("cb_bonus") if sid is not None else None
    if bonus:   # Smite's own chance and efficiency (PD2's crushing blow code, D319.1)
        chance, eff = chance + bonus["chance"], eff + bonus["efficiency"]
    chance = min(chance, 100)
    if chance <= 0:
        return None
    ranged = _ranged(b, sid)
    cb = {"chance": chance, "efficiency": eff, "ranged": ranged, "prime_evil": target["prime_evil"],
          "map_boss": bool(target.get("map_boss")), "damage_resist": _damage_resist(target),
          **({"skill_bonus": bonus} if bonus else {}),
          **({"mastery": {"chance": typed[0][0], "efficiency": typed[1][0], "from": typed[0][1] or typed[1][1]}}
             if typed[0][0] or typed[1][0] else {})}
    cb["share_at_full_life"] = round(_cb_share(cb, target["players"], 0, cb["damage_resist"]), 5)
    cb["from"] = ("PD2's crushing blow code: (1 + efficiency) / ((divisor + 1.4 x (players - 1)) x 1.5 if ranged), divisor 8, "
                  "prime evils 70 + 10 x missing life %, prime-evil map and dungeon bosses 30; "
                  "x (100 - damage resist) %, none at 100 or more (pierce does not count)")
    return cb


def _cb_divisor(cb: dict, missing_pct: float) -> float:
    if not cb["prime_evil"]:
        return CB_DIVISOR
    if cb.get("map_boss"):
        return CB_MAP_BOSS
    return CB_PRIME_EVIL + CB_PRIME_EVIL_PER_PCT * missing_pct


def _cb_share(cb: dict, players: int, missing_pct: float, damage_resist: int) -> float:
    if damage_resist >= 100:
        return 0.0
    return (1 + cb["efficiency"] / 100) / ((_cb_divisor(cb, missing_pct) + _cb_players(players))
                                           * (CB_RANGED if cb["ranged"] else 1)) * (100 - damage_resist) / 100


def _hp_bonus(players: int) -> int:
    """The monster life bonus % for the player count (D2Game 6FCCF5F0 and its table, as PD2 rewrites it):
    70 for each player after the first, up to 8 players."""
    return HP_BONUS_PER_PLAYER * max(0, min(players, 8) - 1)


def _cb_players(players: int) -> float:
    """What the player count adds to crushing blow's divisor: the HP bonus / 50 (crushing-blow-pd2-divisors),
    so 1.4 per player after the first."""
    return _hp_bonus(players) / CB_HP_BONUS_DIVISOR


def _ttk(target: dict, landed: float, per_hit: float, dot_dps: float, cb: dict | None, damage_resist: int) -> dict:
    """Expected-value run: each landed hit takes its average, then crushing blow its share of
    what is left; damage over time runs between hits."""
    life = float(target["life"])
    if life <= 0:
        return {"seconds": None, "why": "the target's life is not known"}
    if landed <= 0 or (per_hit <= 0 and dot_dps <= 0 and not cb):
        return {"seconds": None, "why": "no damage against this target"}
    gap = 1 / landed
    if not cb:   # no crushing blow: every hit takes the same
        n = math.ceil(life / (per_hit + dot_dps * gap))
        if n > MAX_TTK_HITS:
            return {"seconds": None, "why": f"not dead after {MAX_TTK_HITS} hits"}
        return {"seconds": round(n * gap, 2), "hits": n}
    hp, n = life, 0
    cb_total = 0.0
    while hp > 0 and n < MAX_TTK_HITS:
        n += 1
        hp -= per_hit + dot_dps * gap
        if cb and hp > 0:
            share = _cb_share(cb, target["players"], (1 - hp / life) * 100, damage_resist) * cb["chance"] / 100
            cb_total += hp * share
            hp -= hp * share
    if hp > 0:
        return {"seconds": None, "why": f"not dead after {MAX_TTK_HITS} hits"}
    sec = n * gap
    out = {"seconds": round(sec, 2), "hits": n}
    if cb:
        out["crushing_blow_share"] = round(cb_total / life, 3)
    return out


# ---------------------------------------------------------------- whole builds
def skill_ids(b: Build, wanted) -> list[int | None]:
    """The skills to work out: the ones asked for (names), else the plain attack and every
    damage skill the character has, highest level first."""
    t = b.t
    if wanted:
        from .gamedata.skills import find_skill
        out = []
        for w in wanted[:MAX_SKILLS]:
            if not isinstance(w, str) or len(w) > 60:
                raise SimError("skill names must be text")
            if w.strip().lower() in ("attack", "normal attack", "basic attack"):
                out.append(None)
                continue
            try:
                _c, sid = find_skill(t, w, b.class_id)
            except ValueError as e:
                raise SimError(str(e)) from e
            out.append(sid)
        return out
    names = set(b.done) | {s for s, e in b.skipped.items()}
    ids = [sid for sid in sorted(b.levels, key=lambda s: (-b.levels[s]["level"], s))
           if t.skill_name(sid) in names or ((t.skills.get(sid) or {}).get("progressive", "").strip() == "1"
                                             and _int((t.skills.get(sid) or {}).get("SrcDam")))]
    return [None] + ids[:MAX_SKILLS - 1]


def simulate_one(t, ch, items, opts, label: str, target: dict | None, wanted=None,
                 levels: dict | None = None, merc: list | None = None) -> dict:
    """One build. `levels`: {skill name: level} to work those skills out at another level.
    `merc`: the living mercenary's auras (sheet.merc_party), counted as the sheet counts them."""
    from . import sheet as sh
    keep: dict = {}
    # the character's own Venom and Fire Claws count as running, as every toggled aura does (D897.5)
    o = sh.Options(weapon_set=opts.weapon_set, auras=list(opts.auras), party=list(opts.party), keep=keep,
                   hit_buffs=True)
    s = sh.compute(ch, t, items=items, options=o, party=merc)
    b = Build(t, s, keep, label, target)
    if levels:
        from .gamedata.skills import find_skill
        if not isinstance(levels, dict) or len(levels) > MAX_SKILLS:
            raise SimError("levels must be {skill name: level}")
        over = {}
        for k, v in levels.items():
            if not isinstance(k, str) or isinstance(v, bool) or not isinstance(v, int) or not 1 <= v <= 99:
                raise SimError("levels must be {skill name: level 1-99}")
            try:
                _c, sid = find_skill(t, k, b.class_id)
            except ValueError as e:
                raise SimError(str(e)) from e
            over[sid] = v
        b.relevel(over)
    tgt = target
    if target:
        # the character's own items' enemy auras (Conviction from Infinity...) count as on
        extra = []
        for a in s.get("auras") or []:
            if a.get("from") == "item" and a.get("kind") == "enemy":
                extra.append({"skill": a["skill"], "level": a["level"]})
        if extra:
            have = {c["skill"] for c in target["curses"]}
            add = [e for e in extra if e["skill"] not in have]
            more, red = [], {}
            for e in add:   # only those that lower a resistance (Holy Fire's item aura does not)
                try:
                    m1, r1 = _curses(t, [e], bool(target.get("prime_evil")))
                except SimError:
                    continue
                more += m1
                for k, v in r1.items():
                    red.setdefault(k, []).extend(v)
            if more:
                tgt = {**target, "curses": target["curses"] + [dict(c, source="from this character's item")
                                                               for c in more],
                       "reduce": {k: target["reduce"].get(k, []) + red.get(k, [])
                                  for k in set(target["reduce"]) | set(red)}}
    rows, skipped, ups = [], [], []
    for sid in skill_ids(b, wanted):
        try:
            rows.append(evaluate(b, sid, tgt))
            if rows[-1]["kind"] == "charge-up":
                ups.append((sid, rows[-1]))
        except SimError as e:
            nm = "Attack" if sid is None else t.skill_name(sid)
            why = str(e)
            skipped.append({"skill": nm, "reason": why[len(nm) + 2:] if why.startswith(f"{nm}: ") else why})
        except (Unevaluable, ZeroDivisionError, KeyError) as e:
            skipped.append({"skill": "Attack" if sid is None else t.skill_name(sid),
                            "reason": f"cannot be worked out: {e}"})
    try:   # the character's charge-up skills mixed in one cycle (D449.1)
        combo = _combo(b, ups, tgt)
    except (SimError, Unevaluable, ZeroDivisionError, KeyError) as e:
        combo = None
        skipped.append({"skill": "charge-up combo", "reason": f"cannot be worked out: {e}"})
    if combo:
        rows.append(combo)
    key = "effective_dps" if target else "dps"
    best = max((r for r in rows if r.get(key) is not None), key=lambda r: r[key], default=None)
    c = b.crit
    out = {"label": label, "name": s["name"], "class": s["class"], "level": s["level"],
           "weapon": (b.dm.weapon.name if b.dm.weapon else None), "weapon_set": s["weapon_set"],
           "auras": s.get("auras") or [],
           "crit": {"critical_strike": c["critical_strike"]["chance"], "deadly_strike": c["deadly_strike"]["chance"],
                    "average_multiplier": c["average_multiplier"]},
           "speed": {"ias": b.tot("item_fasterattackrate"), "fcr": b.tot("item_fastercastrate")},
           "skills": rows, "not_computed": skipped, "best": best and {"skill": best["skill"], key: best[key]}}
    if s.get("spirits"):   # a druid's spirits and which are up (D375.1): the web Compare view's toggles
        out["spirits"] = s["spirits"]
        # and its life, so switching Oak Sage on and off shows there (D402.1)
        out["life"] = ((s.get("vitals") or {}).get("life") or {}).get("value")
    if tgt and tgt is not target:
        out["target_curses"] = tgt["curses"]
    if b.dm.notes:
        out["notes"] = b.dm.notes
    return out


def compare(results: list[dict], target: dict | None) -> list[dict]:
    """Ranking of the builds by their best skill (effective DPS against the target, else DPS)."""
    key = "effective_dps" if target else "dps"
    rows = []
    for r in results:
        best = r.get("best") or {}
        rows.append({"label": r["label"], "skill": best.get("skill"), key: best.get(key)})
    rows.sort(key=lambda x: -(x[key] or 0))
    top = rows[0][key] if rows and rows[0][key] else 0
    for x in rows:
        x["vs_best"] = f"{round(100 * (x[key] or 0) / top)}%" if top else None
    return rows


def assumptions(target: dict | None) -> list[str]:
    a = ["Hit damage: damage.py (DECISIONS 64) with the installed tables; crits on the physical part only (PD2 wiki).",
         "Rates: frames from the breakpoints module (DECISIONS 57) with the sheet's IAS/FCR and weapon; 25 frames a second.",
         "Charge-up skills: each charge listed; per second is charges 1, 2, 3 then the best finishing move casting "
         "all three stages (D281.1). A missed charge-up builds no charge and a missed finisher keeps them (Dragon "
         "Claw casts them hit or miss): both are made again until they land. Held charges add their to-hit to every "
         "roll, Fists of Fire's turn a landed hit's physical into fire, Tiger Strike's add its third charge's % to "
         "the finisher; mixed charge-ups share the stage. All game code (D354.1, D449.1, D897.1, D897.2, D897.4).",
         "Payloads: as many of a stage's missiles as the code lands on one target (D897.6). Own Venom and Fire "
         "Claws count as running, on every weapon hit and kick (D897.5).",
         "Auras: the living mercenary's own and item auras count, as on the sheet (DECISIONS 66); party auras "
         "given count at their level; of the same aura twice, the higher level counts. A druid's spirit that "
         "is up (the highest level unless named) counts on its own hits and its summons (D375.1)."]
    if target:
        a += ["Target: MonStats/MonLvl at the difficulty; life +70% per extra player; champion/unique life and "
              "modifier resistances from the game code (D244.2, D285.1); a superunique's own modifiers always, random "
              "ones only when given; +% damage/AR vs undead/demons on weapon hits.",
              "Resistances: PD2 wiki Reducing Resistances (curses halved against immunes, pierce only below 100, "
              "below 0 halved, floor -100).",
              "Hit chance: PD2's to-hit roll (mastery to-hit on melee hits, ignore target defense not "
              "on uniques/bosses, -% target defense halved on bosses), 5-100%; with two weapons one weapon's "
              "to-hit stats (D897.3).",
              "Crushing blow and open wounds: PD2's code.",
              "Effective DPS = target life / time to kill, so crushing blow counts.", METEOR_ASSUMES]
    else:
        a += ["No target: against 0% resistance and every hit lands.", METEOR_ASSUMES]
    return a + ["Not modelled: " + "; ".join(NOT_MODELLED) + "."]


def round_floats(x):
    if isinstance(x, float):
        return round(x, 2) if math.isfinite(x) else None
    if isinstance(x, dict):
        return {k: round_floats(v) for k, v in x.items()}
    if isinstance(x, list):
        return [round_floats(v) for v in x]
    return x
