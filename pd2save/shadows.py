"""The Shadow Warrior's and the Shadow Master's skill hits, with the Shadow as the attacker (Forge
card #372, D372.1 to D372.4).

summons.equipped_hit works out a Shadow's weapon hit (Forge #345, #374). This module runs the
character's own skill code (damage.Damage, simulate.Build) for the Shadow instead of the
character: its claws, its own levels of the skills it holds, its own stats. Nothing of the
character's is read but what the summoning skill and PD2's AI init hand over (D374.2).

Read from game data (the installed tables) and game code (D2MOO master 2d43228, read 2026-11-21;
PD2's AI for the two from ProjectDiablo.dll, D374.1 to D374.3):

* Which skills. The Shadow Warrior (PD2's think 103602B0) uses its copies of the two skills on the
  character's left and right buttons, when they are skills of the character's class that the
  character has. The Shadow Master (stock think 6FCCB580) scores every skill it holds that has a
  Skills.txt `aitype` each turn, so every such skill is listed: there is no set chance for any.
* Their levels: summons.held_skills (D374.2).
* A weapon skill's hit (D2Game SUNITDMG_ApplyDamageBonuses, any attacker with a weapon): the claw's
  base damage x (100 + the skill's damage % at the Shadow's level of it + Weapons.txt StrBonus /
  DexBonus x its strength / dexterity + its own Claw Mastery + the damage % of the auras on it) %,
  x SrcDam / 128, + the skill's own damage.
* Synergies and every skill('X'.lvl) / skill('X'.blvl) of a formula: the Shadow's own level of X
  (D2Common SKILLS_EvaluateSkillFormula reads the unit that uses the skill; D374.3 found the same
  for Valk Power Strike). stat('x'.accr) reads the Shadow's stats, ulvl its level.
* A kick (Forge #417, D417.1, read in ProjectDiablo.dll e7eec256...e903b): Dragon Talon and Dragon
  Tail go through PD2's own kick 103022C0, whose attribute part is the kicker's dexterity / 4 to / 3
  with no test of who kicks; Dragon Flight (PD2's srvdofunc 178, 103B41F0) calls the stock D2Game
  6FCB2360 instead, whose part for a monster is 3 x its level, / 4 to / 3 (D2Common 6FD9F930, via
  #10567 / #10297). Either is raised by the skill's kick damage %; plus its boots' Armor.txt damage
  with their StrBonus / DexBonus (stock D2Common #10323, any unit with an inventory). The boots are
  the one base MonEquip.txt gives its feet.
* Spells: the skill's own damage at the Shadow's level with its own synergies; no critical strike.
* Critical strike: the Shadow's own (Claw Mastery, D374.3) and the deadly strike of the auras on
  it (D346.1), on the physical part of weapon hits and kicks, as on its weapon hit.
* Attack rating: its own (MonStats A2TH + the summoning skill's to-hit + 5 per dexterity) x (100 +
  the skill's to-hit % at its level + the auras' %) %, as for Valk Power Strike (D345.1).
* #345's item rule: each hand holds one of three claw bases at random, so every hit is the range
  over all six; the random magic and rare affixes are never counted. #318's rule: the character's
  items, critical and deadly strike and pierce never count.

Pace (Forge #417, D417.2, read in the same DLLs; breakpoints.monster_skill_mode / disguised_frames):

* A skill plays the mode the game sets on it: MonStats.txt Sk<n>mode for one of the Shadow's own
  Skill<n> (Fists of Fire, Blade Fury, Blades of Ice, Claws of Thunder A2; Dragon Claw and Dragon
  Flight the MonSeq.txt sequences seq_swtigerfist and seq_swdragonflight; the Warrior's Attack A2),
  else Skills.txt monanim (SKILLS_AddSkill gives a monster's new skill monanim); both AIs pass that
  mode on. The Shadow is drawn as the Assassin (its state's gfxtype 2), so a mode is her animation of
  the same name, an A1 her KK kick (D2Common 6FDA02EC), at a player's rates for that mode; a
  sequence runs without a player's -30.

Assumed, and said in the output (D372.2, what D417 left):

* Pace: the claws' WSM counts as a player's (the faster of the two), no attack speed from affixes,
  + MonStats aidel to its next turn; the Shadow Warrior also waits 18 frames + a third of the
  skill's Skills.txt delay between two actions (D374.2), and in it makes a plain Attack (D416.3;
  in a skill's own row too since Forge #450, D450.1). The per second of a skill is "as if every
  turn were this skill" (when allowed): how often a Shadow picks a skill is not a set chance. Blade Fury throws
  its blades while its first cast's 21 frames of state last (D1034.6); Dragon Flight's sequence has two event rows
  and one kick is counted.
* A charge-up attack casts the stage it is on, as for the character (D281.1); each charge is
  listed. In a skill's own row a finisher is its own hit with no charges; which charge a Shadow
  Warrior is on and what its finishing moves release is followed in its weighted per second
  (below). The Shadow Master's are not followed.

The Shadow Warrior's turns and its one weighted per second (Forge card #416, D416.1 to D416.3;
`_button_use`, `weigh`, simulate._pet_weighted; read 2026-11-22 in the same three DLLs):

* A turn (PD2's think 103602B0, its check 10360230): one of the two button skills is picked 1 in 2
  and used when it is a class skill it holds, its aitype is one its rule 10360100 allows (4 and
  13 in reach, 5, 11 and 12 with a target; 1 and 2 by their states, 3 below the pet limit; any
  other, none included, never), the wait has run out and a random 0-99 is 25 or more; if not, the
  other the same way; if neither, the plain Attack. Two usable skills: 15 turns in 32 each, 1 in
  16 the plain Attack; one: 3 in 4 and 1 in 4.
* The wait is a frame of the game clock, set when an action is issued (103604CA): now + 18 + a
  third of that skill's Skills.txt delay. While it has not come (10360271) neither button skill
  is allowed, so the turn is a plain Attack, which sets its own 18. It is checked here against
  the pace below (the action's frames with the claw pair held + aidel).
* Charges are a Shadow's as they are a player's: PD2's charge-up attack (srvdofunc 170, 103B2CD0),
  its charge count (1036EEF0), its step (1036F050), its release for Dragon Claw (10304C00) and the
  stock release with PD2's hook (6FCB1B70, 1036EE20) never test the attacker's unit type. A
  charge-up attack first drops every charge when the most held of any charge-up is 3, rolls to
  hit, and on a hit sets its own charges to the most held + 1 and casts that one stage; a miss
  builds nothing. A finishing move that lands casts stages 1 to n of every charge-up held and
  drops them when the skill used is one of PD2's five (the set at 105DE9A8: Attack, Dragon Talon,
  Dragon Claw, Dragon Tail, Dragon Flight: the Skills.txt `finishing` skills an Assassin has).
  Tiger Strike's charges add n x its % to the hit that carries them (D354.1).

What a Shadow lays and casts on itself (Forge card #415, D415.1 to D415.4; read 2026-11-22 in
ProjectDiablo.dll e7eec256...e903b with the stock 1.13c D2Game.dll and D2Common.dll, D2MOO for the names):

* A trap or Blade Sentinel a Shadow lays is the character's in the game's eyes. The stock summon
  code (D2Game 6FCB5D50, D2MOO SKILLS_SummonSkillMonster; PD2 patches nothing in it) walks up from
  a caster that is a monster to its owner, and makes the trap that owner's pet with the level the
  caster used: the Shadow's own level of the skill. The skills and stats Skills.txt hands a trap
  (sumskill1-5, passivestat1-5) are evaluated on that owner: the shot fires at the Shadow's level,
  its synergies read the character's hard points and its +% damage is the character's +% skill
  damage of that element; no pierce (as for the character's own traps, D282.1). The Blade
  Sentinel's blade strikes with its owner's weapon (PD2's own think 1035FD80): the character's.
  So each row is damage.Damage.summon_skill of the character at the Shadow's level, kind "trap":
  it is not a hit of the Shadow's, so #345's claw range and the Shadow's critical strike are not in
  it, and it is the one place where the character's numbers count (the game puts them there).
* Its own Venom adds poison to every weapon hit and kick (SUNITDMG_FillDamageValues reads
  poisonmindam / poisonmaxdam and skill_poison_override_length on any attacker); its own Burst of
  Speed adds its attack rate to the pace of its attacks. Both at the Shadow's own level, `own_buffs`.
  The Shadow Master casts each buff it holds when no target is near (stock think 6FCCB705: 60 turns
  in 100, and only 4 in 100 while another state of the same States.txt group is on it); it holds
  Burst of Speed ahead of Fade in its skill list (PD2 init 10360B60 hands the class's skills over
  in table order), which share a group, so Burst of Speed is counted and Fade is named as what may
  have replaced it. The Shadow Warrior casts the buffs the character has running (D374.2).

Left out, each with its reason in `skills_left_out`: how often a trap fires (as for the
character's own), Inferno Sentry's stream, its other buffs (Fade, Cloak of Shadows, Blade Shield
change neither a hit nor its pace here), what a strike's released bolts and novas do beyond one
target, and a skill on a button that is not one of the character's own class skills.
"""

from __future__ import annotations

from types import SimpleNamespace

from . import damage as dmg
from . import simulate
from .gamedata.breakpoints import ROLLBACK
from .skillinfo import SkillCalc, Unevaluable
from .tables import _int

FPS = 25
# PD2's Shadow Warrior check (10360230, D374.2): a skill is allowed again 18 frames + a third of its
# Skills.txt delay after the last action
WARRIOR_GAP = 18
WARRIOR, MASTER = "ShadowWarrior", "ShadowMaster"
# the hit kinds worked out for a Shadow (damage.Damage / simulate.Build.hits)
KINDS = ("weapon skill", "kick", "spell", "charge-up")
TRAP = "trap"   # a row for what a trap or Blade Sentinel the Shadow lays does (D415.1)
TRAP_DOFUNCS = (44, 45)
# The kicks whose damage the stock D2Game 6FCB2360 works out (PD2's Dragon Flight, srvdofunc 178,
# calls it through 103A1C30); every other kick goes through PD2's own 103022C0 (D417.1)
STOCK_KICK_DOFUNCS = dmg.STOCK_KICK_DOFUNCS
MAX_LISTED = 24
CACHE_SIZE = 64
BUTTONS = ("left", "right")
# PD2's aitype rule for the Shadow Warrior (10360100): an aitype outside 1 to 13 is never allowed
NO_AITYPE = "never used: Skills.txt gives it no aitype, and the Shadow Warrior's check allows aitypes 1 to 13 only (game code)"
OWN_SUMMON = "a summon of the Shadow's own that is not a trap: not worked out"
OWN_BUFF = "a buff the Shadow casts on itself that changes neither a hit nor its pace here"
NOT_RUNNING = "a buff it casts only while you have it running (game code): not running here"
TRAP_PACE = "how often a trap fires is not worked out (as for your own)"
TRAP_NOTE = ("a trap it lays is yours in the game's eyes (game code): the shot at the Shadow's level of the skill, "
             "its synergies from your hard points, its +% damage your +% skill damage, no pierce")
BLADE_NOTE = ("the blade it sends is yours in the game's eyes (game code): your weapon and your numbers, at the "
              "Shadow's level of the skill")
# What a buff the Shadow casts on itself puts on it that a hit or its pace reads (D415.3): Venom's
# poison (D2Game SUNITDMG_FillDamageValues, any attacker), Burst of Speed's attack rate
POISON_STATS = ("poisonmindam", "poisonmaxdam", "skill_poison_override_length")
BUFF_READS = frozenset(POISON_STATS + ("attackrate",))
# the stock Shadow Master think (D2Game 6FCCB705): a buff it lacks is cast on 60 idle turns in 100,
# and only when a roll of 100 is under 4 while another state of the same States.txt group is on it
BUFF_CAST_PCT, BUFF_SWAP_PCT = 60, 4
NOT_A_HIT = "not one hit: its damage is not worked out for a character either"
# Skills.txt aitype of the skills a Shadow casts on itself or around it by their states (D374.2)
SELF_BUFFS = ("1", "2")
PACE = ("a skill's pace is the animation the game gives it on a Shadow (MonStats Sk<n>mode, else Skills.txt "
        "monanim), drawn as the Assassin's with those claws (game code); no attack speed from affixes is counted, "
        "+ MonStats aidel to its next turn; its per second is as if every turn were that skill")
# What a skill's own pace leaves out, where its animation does more than one hit can show (D417.2)
SKILL_PACE_NOTES = {
    "Blade Fury": ("its blades in one use (game code): PD2's Blade Fury rewinds a Shadow's A2 as it does a player's "
                   "while the inferno state of its cast lasts (21 frames), a blade at most every prgcalc1 frames; with "
                   "an animation too slow for that the rewind leaves the throw behind and a use is one blade"),
    "Dragon Flight": "its sequence has two event rows; one kick a use is counted, as for your own",
}


class ShadowCalc(SkillCalc):
    """Skills.txt formulas evaluated on the Shadow: skill('X'.lvl) and .blvl are its own level of
    X (the level its AI's init assigned; it has nothing of the character's), stat() its own
    stats, ulvl its own level."""

    def __init__(self, t, ids: dict[int, int], st: dict[str, int], plevel: int):
        super().__init__(t, ids)
        self.st, self.plevel = st, plevel

    def stat(self, name: str) -> int:
        sd = self.t.stat(name.strip())
        if sd is None:
            raise Unevaluable(f"unknown stat {name!r}")
        return self.st.get(sd.name, 0)

    def param(self, pid, sid, level):
        if pid == 40:
            return self.plevel
        return super().param(pid, sid, level)


def poison(st: dict[str, int], src: int = 128) -> dict | None:
    """The poison a hit of the Shadow's carries from its own stats (its Venom): D2Game
    SUNITDMG_FillDamageValues, any attacker: a rate between poisonmindam and poisonmaxdam (256ths a
    frame) raised by its poison mastery, x SrcDam / 128, for skill_poison_override_length frames
    when that is set (else poisonlength)."""
    lo, hi = st.get("poisonmindam", 0), st.get("poisonmaxdam", 0)
    if hi <= 0:
        return None
    m = st.get("passive_pois_mastery", 0)
    lo, hi = (lo + lo * m // 100) * src // 128, (hi + hi * m // 100) * src // 128
    frames = st.get("skill_poison_override_length", 0) or st.get("poisonlength", 0)
    if frames <= 0:
        return None
    return {"min": lo * frames >> 8, "max": max(lo, hi) * frames >> 8, "seconds": round(frames / FPS, 2),
            "over_time": True}


def _worn(t, code: str, slot: str):
    """A base item as the damage code reads a worn one: no stat list of its own, not ethereal."""
    d = t.item(code)
    return SimpleNamespace(item=SimpleNamespace(code=code, flag=lambda _bit: 0), slot=slot,
                           name=d.name if d is not None else code, active=True, reason="")


class ShadowDamage(dmg.Damage):
    """damage.Damage with a Shadow as the attacker: one base claw, its boots, its own stats (`st`:
    what the summoning skill, its untyped passives and the auras on it give), its own masteries
    (`typed`, summons.equipped_hit) and its own skill levels (`ids`)."""

    def __init__(self, t, sh, class_id: int, plevel: int, st: dict[str, int], typed: list[dict],
                 ids: dict[int, int], claw: str, boots: str | None, own: tuple[int, int], tgt: dict | None):
        self.t, self.sh, self.target = t, sh, tgt
        self.ctx = sh.Ctx(t=t, level=plevel, class_id=class_id, ops=sh._op_table(t), player=False)
        held = {s: v for s, v in ids.items() if v > 0}
        self.levels = {s: {"level": v, "hard": v, "bonus": 0, "parts": []} for s, v in held.items()}
        self.hard, self.class_id = held, class_id
        self.weapon = _worn(t, claw, "right hand")
        self.other = self.offhand_item = None
        self.worn_all = [self.weapon] + ([_worn(t, boots, "feet")] if boots else [])
        self.loc = self.oloc = dmg._Local(t, sh, None, plevel)
        self.notes: list[str] = []
        self.merc = False
        self.st, self.typed, self.plevel, self.own = st, typed, plevel, own
        self._calc = ShadowCalc(t, held, st, plevel)

    def tot(self, stat: str, param: int = 0) -> int:
        if param:
            return 0
        v = self.st.get(stat, 0)
        if stat in ("mindamage", "maxdamage"):   # the monster's own attack damage: the same stat (D345.1)
            v += self.own[stat == "maxdamage"]
        return v

    def _type_param_matches(self, stat: str) -> tuple[int, str]:
        """Its own masteries for the claw in its hand (PD2 10381790: the sum of the stat's entries
        whose item type the weapon is, D374.3). A mastery's attack rating is a player's only."""
        from .summons import MASTERY_TOHIT
        if stat == MASTERY_TOHIT:
            return 0, ""
        got = [x for x in self.typed if x["stat"] == stat and self.t.is_type(self.weapon.item.code, x["type"])]
        return sum(x["value"] for x in got), ", ".join(f"its own {x['skill']} level {x['level']}" for x in got)

    def _item_poison(self, src: int, fills: int = 1, no_weapon: bool = False) -> dict | None:
        # its own Venom (D415.3): nothing of the character's items. `fills` is 2 only for Blade
        # Shield's strike (D723.1), which a Shadow's hits leave out (OWN_BUFF). A kick goes through
        # SUNITDMG_FillDamageValues as a weapon hit does, at SrcDam 128 (damage.kick_hit asks with
        # no_weapon, D897.5): the poison on the kicker's stats lands with it
        return poison(self.st, src)

    def kick_skill(self, calc, sid: int, level: int, r: dict, extra_pct: int = 0) -> dict:
        self._kick_fn = _int(r.get("srvdofunc"))   # which game function works the kick out (D417.1)
        try:
            return super().kick_skill(calc, sid, level, r, extra_pct)
        finally:
            self._kick_fn = None

    def _kick_attribute(self, dex: int) -> tuple[int, int, str]:
        """In 256ths. D417.1: PD2's own kick 103022C0 (Dragon Talon, Dragon Tail) takes (dexterity << 8)
        / 4 - / 3 from any kicker; Dragon Flight (PD2's srvdofunc 178) calls the stock D2Game 6FCB2360,
        whose attribute part for a monster is 3 x its level (D2Common 6FD9F930), / 4 - / 3, << 8."""
        if getattr(self, "_kick_fn", None) not in STOCK_KICK_DOFUNCS:
            lo, hi, _ = dmg.Damage._kick_attribute(self, dex)
            return lo, hi, (f"its dexterity {dex}: /4 - /3 (PD2's kick, for a monster too: "
                            "ProjectDiablo.dll 103022C0)")
        n = max(3 * self.plevel, 1)
        return (n // 4) << 8, (n // 3) << 8, (f"3 x its level {self.plevel}: /4 - /3 (a monster's kick in the "
                                              "stock code Dragon Flight calls: D2Game 6FCB2360, D2Common 6FD9F930)")

    def summon_skill(self, calc, sid: int, level: int, r: dict) -> dict | None:
        return {"skill": self.t.skill_name(sid), "level": level, "reason": OWN_SUMMON}


class ShadowBuild(simulate.Build):
    """simulate.Build over a ShadowDamage: Build.hits gives each skill's hit, charge-ups included."""

    def __init__(self, t, sd: ShadowDamage):   # not the character's sheet: nothing to set up from one
        self.t, self.sh, self.label, self.tgt = t, sd.sh, "shadow", sd.target
        self.size = (sd.target or {}).get("size", simulate.PLAYER_SIZE)   # the meteor's flames on it (D770.1)
        self.out: dict = {}
        self.ctx, self.worn, self.levels, self.hard = sd.ctx, sd.worn_all, sd.levels, sd.hard
        self.class_id, self.speed_args, self.dmg = sd.class_id, {}, dmg
        self.dm, self.calc, self.crit = sd, sd.calc, None
        done, skipped = sd.skills()
        self.done = {e["skill"]: e for e in done}
        self.skipped = {e["skill"]: e for e in skipped}


def monster_to_hit(flat: int, bonus: int, item_pct: int) -> int:
    """A monster attacker's to-hit in PD2's roll (ProjectDiablo.dll 10305140, the branch at 10305290 for a unit
    that is not a player): (tohit + 5 x dexterity + the caller's bonus) + that x item_tohit_percent / 100
    (1037C530, truncated). `flat`: its base (MonStats, MonLvl, tohit, dexterity) + the skill's own to-hit; `bonus`:
    the held charges' progressive_tohit (D897.1), flat for a Shadow as the skill's to-hit is (D900.1, D900.2)."""
    from .summons import _pct
    v = flat + bonus
    return v + _pct(v, item_pct)


def _merge(hits: list[list[dict]]) -> list[dict]:
    """One skill's hits over every claw the Shadow may hold: each part's lowest minimum to its
    highest maximum (#345's rule). `hits`: per claw, the hits Build.hits gave."""
    out = []
    for group in zip(*hits):
        first = group[0]
        h = {"label": first["label"],
             "physical": [min(x["physical"][0] for x in group), max(x["physical"][1] for x in group)],
             "total": [min(x["total"][0] for x in group), max(x["total"][1] for x in group)]}
        els: dict[str, dict] = {}
        for k, v in (first.get("elements") or {}).items():
            same = [x["elements"][k] for x in group if k in (x.get("elements") or {})]
            e = {"min": min(x["min"] for x in same), "max": max(x["max"] for x in same)}
            for flag in ("over_time", "seconds", "per_second", "ground", "missile", "panel_per_second", "flames",
                         "target_size"):
                if flag in v:
                    e[flag] = v[flag]
            for rng in ("converted_physical", "from_physical", "explosion"):
                if v.get(rng):
                    e[rng] = [min(x[rng][0] for x in same if x.get(rng)), max(x[rng][1] for x in same if x.get(rng))]
            els[k] = e
        h["elements"] = els
        for k in ("charge", "crits", "no_crits", "payload", "converted"):   # payload: what a finisher releases (D416.2)
            if first.get(k):
                h[k] = first[k]
        out.append(h)
    return out


def _is_trap(row: dict) -> bool:
    """A skill that lays a trap or a Blade Sentinel: Skills.txt `summon` with srvdofunc 44
    (SKILLS_SrvDo044_BladeSentinel) or 45 (SKILLS_SrvDo045_Sentry), the two that go through
    SKILLS_SummonSkillMonster."""
    return bool(row.get("summon", "").strip()) and _int(row.get("srvdofunc")) in TRAP_DOFUNCS


def _delay(calc, sid: int, r: dict, level: int) -> int:
    text = r.get("delay", "").strip()
    if not text:
        return 0
    try:
        return max(0, calc.eval_text(text, sid, level))
    except Unevaluable:
        return 0


def _rate(t, cls: str, hands: dict[str, list[str]], name: str, kind: str, aidel: int, attackrate: int,
          gap: int, most_hits: int = 0, mon: dict | None = None, sid: int | None = None,
          attack: list | None = None) -> dict:
    """How often the Shadow could use the skill were it all it did (module docstring, Pace).
    The animation is the one the game gives the skill on the Shadow (`mon`: its MonStats.txt
    row; D417.2, breakpoints.monster_skill_mode), drawn as the Assassin's and timed by a player's
    rates for that mode (breakpoints.disguised_frames). `most_hits`: the hits a rewinding skill
    makes at the Shadow's level of it (Dragon Talon's kicks, Skills.txt calc1), where that is
    fewer than the most the frames are counted for.

    `gap`, `attack` (the Shadow Warrior: the wait an action sets and its plain Attack's frames with
    each claw pair, in this order; Forge #450, D450.1): with a claw pair whose turn is shorter than
    the wait, the next turn is a plain Attack (PD2 10360271, D416.3), whose own 18 frames have to run
    out before the skill comes again; one whose plain Attack is shorter than 18 makes plain Attacks
    only. Per pair the share of turns, the mean over the pairs as `weigh` takes it (uses a turn /
    frames a turn): `per_second` is the skill's hits, `attacks_per_second` the plain Attacks made
    in the waits. Without `attack` the wait is idle time (#372's reading)."""
    from .gamedata import breakpoints as bp
    if sid is None:
        sid = next((i for i, r in t.skills.items() if r.get("skill", "").strip() == name
                    or t.skill_name(i) == name), None)
    srow = t.skills.get(sid) or {}
    try:
        cid = bp._class(t, cls)
    except ValueError as e:
        return {"error": str(e)}
    mode, seq, src = bp.monster_skill_mode(t, mon or {}, sid)
    cycles, hits, got, each_hits = [], 1, {}, []
    for rc in hands.get("rarm") or []:
        for lc in hands.get("larm") or [None]:
            try:
                got = bp.disguised_frames(t, cid, mode, seq, srow, rc, lc, attackrate, most_hits)
            except (ValueError, KeyError) as e:
                return {"error": f"its animation ({mode or 'none'}, {src}) is not worked out: {e}"}
            cycles.append(got["frames"])
            if got.get("per_hit"):
                hits = len(got["per_hit"])
            elif mode == bp.SEQUENCE:   # each event row of the sequence is a hit; a kick is one kick a use
                hits = 1 if kind == "kick" else max(1, got["events"])
            each_hits.append(hits)
    if not cycles:
        return {"error": "no weapon to time it with"}
    mean = sum(cycles) / len(cycles)
    # Blade Fury's blades can differ between claw pairs (D1034.6): `hits` is the fewest, per second takes the mean
    hits, mean_hits = min(each_hits), sum(each_hits) / len(each_hits)
    use, attacks, waited, never = max(mean + aidel, gap), 0.0, 0, 0
    if attack and len(attack) == len(cycles) and gap > 0:
        # a turn by turn, per claw pair: (skill uses, plain Attacks, frames) a turn (D450.1, as `weigh`)
        uses = att = frames = 0.0
        for f, a in zip(cycles, attack):
            f, a = f + aidel, a + aidel
            if f >= gap:
                uses, frames = uses + 1, frames + f
            elif a >= WARRIOR_GAP:
                uses, att, frames, waited = uses + 0.5, att + 0.5, frames + (f + a) / 2, waited + 1
            else:
                att, frames, never = att + 1, frames + a, never + 1
        use = frames / uses if uses else None
        attacks = FPS * att / frames
    lo, hi = min(cycles), max(cycles)
    if mode == bp.SEQUENCE:
        anim = {"mode": mode, "from": src, "sequence": seq, "rows": got["rows"]}
        shown = f"its sequence {seq} ({src}, MonSeq.txt: {got['rows']} rows)"
    else:
        pm = got["player_mode"]
        anim = {"mode": mode, "from": src, "drawn_as": pm, "anim": got["anim"]}
        shown = f"its {mode} ({src})" + (f", drawn as the Assassin's {pm}" if pm != mode else ", the Assassin's")
    note = SKILL_PACE_NOTES.get(srow.get("skill", "").strip())
    pairs = len(cycles)
    if attack is None:
        wait = f", at least {gap} between two actions" if gap > mean + aidel else ""
    else:
        wait = (f"; the wait it sets ({gap} frames: 18 + a third of its delay) outlasts its turn with "
                f"{waited + never} of the {pairs} claw pairs, and the turn after it is a plain Attack (game code)"
                + (f"; with {never} of them the plain Attack is shorter than its own 18 frames and every turn "
                   "after the first is a plain Attack" if never else "")) if waited + never else ""
    return {"skill_frames": lo if lo == hi else [lo, hi], "aidel": aidel,
            "frames": round(use, 2) if use else None, "hits": hits,
            "each": cycles,   # per claw pair, for the Shadow Warrior's turns (_button_use takes it out)
            "kind": "summon", "per_second": round(FPS * mean_hits / use, 4) if use else 0.0, "animation": anim,
            **({"attacks_per_second": round(attacks, 4)} if attacks else {}),
            **({"note": note} if note else {}),
            "from": (f"{lo}" if lo == hi else f"{lo}-{hi}") + " frames" + (f" for {hits} hits" if hits > 1 and hits == max(each_hits)
                                    else f" for {hits}-{max(each_hits)} hits" if hits < max(each_hits) else "")
                    + f": {shown}" + f" + {aidel} (aidel)" + wait}


def own_buffs(dm, mon: dict, ids: dict[int, int], st: dict[str, int], plevel: int) -> list[dict]:
    """The buffs the Shadow has cast on itself that change a hit or its pace (D415.3): [{"skill",
    "level", "gives": {stat: value}, "seconds", "instead_of": [...]}], each at the Shadow's own level
    of the skill and of its synergies. A buff here is a skill it holds with Skills.txt aitype 1 (cast
    on itself by its state) whose aurastats include one of BUFF_READS: Venom, Burst of Speed.

    The Shadow Master casts every one it holds; the Shadow Warrior those the character has running
    (PD2's think 103602B0, D374.2; the sheet's `auras`). Of the buffs whose states share a
    States.txt group only one can be on it: the first in its skill list, which is the class's
    table order (PD2 init 10360B60); the others are named in `instead_of`."""
    t = dm.t
    ai = mon.get("AI", "").strip()
    held = {s: v for s, v in ids.items() if v > 0}
    running = set(getattr(dm.ctx, "running", None) or ())
    states = t._index("States.txt", "state")
    calc = ShadowCalc(t, held, st, plevel)
    mine = []   # every buff it could have up, in its skill list's order
    for s in sorted(held):
        row = t.skills.get(s) or {}
        state = row.get("aurastate", "").strip().lower()
        if row.get("aitype", "").strip() not in SELF_BUFFS or not state or row.get("aura", "").strip() == "1":
            continue
        if ai == WARRIOR and s not in running:
            continue
        mine.append((s, row, _int((states.get(state) or {}).get("group"))))
    out, taken = [], {}
    for s, row, group in mine:
        if group and group in taken:
            if taken[group] is not None:
                taken[group]["instead_of"].append(t.skill_name(s))
            continue
        gives = {}
        for i in range(1, 7):
            stat = row.get(f"aurastat{i}", "").strip()
            if stat in BUFF_READS and row.get(f"aurastatcalc{i}", "").strip():
                try:
                    v = calc.formula(s, f"aurastatcalc{i}", held[s])
                except Unevaluable:
                    v = 0
                if v:
                    gives[stat] = v
        b = None
        if gives:
            try:
                frames = calc.formula(s, "auralencalc", held[s]) if row.get("auralencalc", "").strip() else 0
            except Unevaluable:
                frames = 0
            b = {"skill": t.skill_name(s), "level": held[s], "gives": gives, "seconds": frames // FPS,
                 "instead_of": []}
            out.append(b)
        if group:
            taken[group] = b
    return out


def buffs_note(ai: str, buffs: list[dict]) -> str:
    """One line on the buffs counted on the Shadow, with when it has them (own_buffs)."""
    if not buffs:
        return ""
    parts = []
    for b in buffs:
        g = b["gives"]
        what = (f"+{g['attackrate']}% attack rate" if g.get("attackrate") else
                "poison on every weapon hit and kick" if g.get("poisonmaxdam") else "")
        parts.append(f"{b['skill']} {b['level']} ({what}, {b['seconds']} s)"
                     + (f"; {' or '.join(b['instead_of'])} may have replaced it (they do not stack: it swaps on "
                        f"about {BUFF_SWAP_PCT * BUFF_CAST_PCT / 100:g} idle turns in 100)"
                        if b["instead_of"] and ai == MASTER else ""))
    when = ("it casts them on itself whenever no target is near (game code), so they are taken as up"
            if ai == MASTER else "it casts the ones you have running (game code)")
    return "counted on it, its own: " + "; ".join(parts) + "; " + when


def _button_ids(dm) -> dict[int, str] | None:
    """{Skills.txt id: "left" / "right" / "left and right"} of the skills on the character's
    buttons (sheet.compute reads them from the save), None when they are not known."""
    b = getattr(dm.ctx, "buttons", None)
    if not b:
        return None
    out: dict[int, str] = {}
    for side, sid in zip(BUTTONS, b):
        if sid is None:
            continue
        out[sid] = f"{out[sid]} and {side}" if sid in out else side
    return out


def skill_hits(dm, mon: dict, *, st: dict[str, int], typed: list[dict], ids: dict[int, int], hands: dict,
               gear: dict, by: dict, shown: str, plevel: int, cls: str | None, buffs: list | None = None) -> dict:
    """_skill_hits, kept per table set for the same Shadow: nothing in it depends on the character
    but what the key holds, and min-max works one character's sheet out many times (D357.1). What
    the Shadow lays (`_laid`) reads the character and is worked out each time. `buffs`: own_buffs,
    already in `st`."""
    import copy
    tg = dm.target or {}
    key = (mon.get("Id", "").strip().lower(), shown, plevel, dm.class_id, cls, tuple(sorted(st.items())),
           tuple(sorted(ids.items())), tuple((x["stat"], x["value"], x["type"]) for x in typed),
           tuple((k, tuple(v)) for k, v in sorted(hands.items())), tuple((gear.get("feet") or {}).get("items") or ()),
           tuple((d, by[d]["ar_base"], tuple(by[d]["own"])) for d in sorted(by)), getattr(dm.ctx, "buttons", None),
           bool(tg.get("undead")), bool(tg.get("demon")), tg.get("name"))
    cache = dm.t._extra.setdefault("_shadow_skill_hits", {})
    if key not in cache:
        if len(cache) >= CACHE_SIZE:
            cache.clear()
        cache[key] = _skill_hits(dm, mon, st=st, typed=typed, ids=ids, hands=hands, gear=gear, by=by, shown=shown,
                                 plevel=plevel, cls=cls, counted={b["skill"] for b in buffs or []})
    sk = copy.deepcopy(cache[key])
    _laid(dm, sk)
    return sk


def _laid(dm, sk: dict) -> None:
    """Turn `sk["traps"]` (the trap skills and Blade Sentinel the Shadow holds, with its level of
    each) into rows of `sk["skills"]`: what the trap does, worked out as the character's own trap
    at that level (module docstring; D415.1). `dm` is the character's damage.Damage: its hard
    points are the synergies, its +% skill damage the trap's."""
    t = dm.t
    rows = []
    for x in sk.pop("traps", []):
        s, lv = x["sid"], x["level"]
        row = t.skills.get(s) or {}
        name = t.skill_name(s)
        tag = {"button": x["button"]} if x.get("button") else {}
        try:
            got = dm.summon_skill(dm.calc, s, lv, row)
        except (Unevaluable, ZeroDivisionError, KeyError, dmg._NotWorkedOut) as e:
            got = {"reason": f"cannot be worked out: {e}"}
        if got is None or "reason" in got:
            why = (got or {}).get("reason")
            sk["left_out"].append({"skill": name, "level": lv, **tag,
                                   "reason": f"as for your own trap: {why}" if why else OWN_SUMMON})
            continue
        blade = bool(got.get("weapon_damage_share"))
        hit = {"label": f"{name} {'blade' if blade else 'shot'}", "physical": list(got["physical"]),
               "elements": {k: dict(v) for k, v in (got.get("elements") or {}).items()},
               "total": list(got["total"]), "no_crits": True}
        rows.append({"skill": name, "level": lv, "kind": TRAP, **tag, "hits": [hit], "always_hits": True,
                     "pierce_share": dict(got.get("pierce_share") or {}),
                     "rate": {"error": TRAP_PACE}, "note": BLADE_NOTE if blade else TRAP_NOTE})
    if rows:
        both = sk["skills"] + rows
        # the Shadow Warrior's button skills stay first (D372.3)
        sk["skills"] = [r for r in both if r.get("button")] + [r for r in both if not r.get("button")]
        sk["laid"] = TRAP_NOTE


def _skill_hits(dm, mon: dict, *, st: dict[str, int], typed: list[dict], ids: dict[int, int], hands: dict,
                gear: dict, by: dict, shown: str, plevel: int, cls: str | None, counted=frozenset()) -> dict:
    """{"skills": [...], "left_out": [...], "which": the rule in words, "buttons": ...} for the
    Shadow `mon` (summons.equipped_hit's own numbers: `st`, `typed`, `ids`, `hands`, `gear`, `by`
    difficulty); "traps": the trap skills it holds, for `_laid`. `counted`: the names of the buffs
    already counted on it (own_buffs). Each hit's average with the Shadow's own critical and deadly strike is added by
    summons.with_crits, on the parts as they stand (after a target's resistances)."""
    from . import sheet as sh
    from .summons import DIFFICULTIES, SUFFIX, NO_AIDEL, _pct
    t = dm.t
    ai = mon.get("AI", "").strip()
    buttons = _button_ids(dm) if ai == WARRIOR else None
    left_out: list[dict] = []
    held = {s: v for s, v in ids.items() if v > 0}
    if ai == WARRIOR:
        # every skill it holds is listed, the ones on the buttons first: the save's buttons are the
        # ones of the moment it was saved (D372.3)
        from .tables import CLASS_CODES
        code = CLASS_CODES[dm.class_id] if 0 <= dm.class_id < len(CLASS_CODES) else ""
        first = []
        for s, side in (buttons or {}).items():
            row = t.skills.get(s) or {}
            if s in held:
                first.append(s)
            elif row.get("skill", "").strip().lower() == "attack":
                continue   # the plain Attack: its weapon hit
            elif row.get("charclass", "").strip() != code:
                left_out.append({"skill": t.skill_name(s), "button": side,
                                 "reason": "not copied: not a skill of your class (game code)"})
            elif row.get("summon", "").strip() and not _is_trap(row):
                left_out.append({"skill": t.skill_name(s), "button": side, "reason": OWN_SUMMON})
            else:
                left_out.append({"skill": t.skill_name(s), "button": side,
                                 "reason": "not copied: you have no hard point in it (a skill from an item "
                                           "alone is not followed)"})
        wanted = first + [s for s in sorted(held, key=lambda s: (-held[s], s)) if s not in first]
        which = ("every skill it holds; it uses the two that are on your left and right buttons (game code)"
                 + ("" if buttons is not None else ", which this character's data does not give"))
    else:
        wanted = sorted(held, key=lambda s: (-held[s], s))
        which = ("every skill its AI scores (those with a Skills.txt aitype): it uses the best-scored one on 3 "
                 "turns in 4, else the next one down, with no set chance for any (game code)")
    boots = (gear.get("feet") or {}).get("items") or [None]
    own = by[shown]["own"]
    variants = [(loc, c, b) for loc, codes in hands.items() for c in codes for b in boots]
    builds = [ShadowBuild(t, ShadowDamage(t, sh, dm.class_id, plevel, st, typed, held, c, b, own, dm.target))
              for _loc, c, b in variants]
    calc = builds[0].calc
    aidel = _int(mon.get(f"aidel{SUFFIX[shown]}")) or NO_AIDEL
    out: list[dict] = []
    buffs: list[str] = []
    waiting: list[str] = []   # a Shadow Warrior's Venom or Burst of Speed while its owner runs none
    traps: list[dict] = []
    each: dict[int, list] = {}   # skill id -> its frames with each claw pair (_rate)
    # the Warrior's plain Attack with each claw pair: its turns in a skill's wait (D450.1)
    attack = _attack_cycles(t, cls, hands, st.get("attackrate", 0), mon) if ai == WARRIOR and cls else None
    for s in wanted:
        row = t.skills.get(s) or {}
        name, lv = t.skill_name(s), held[s]
        side = (buttons or {}).get(s)
        tag = {"button": side} if side else {}
        if _int(row.get("passive")) or row.get("aura", "").strip() == "1":
            if side:
                left_out.append({"skill": name, **tag, "reason": "a passive: nothing to use"})
            continue
        if row.get("summon", "").strip() or row.get("pettype", "").strip():
            if _is_trap(row):   # what it lays is the character's: _laid (D415.1)
                traps.append({"sid": s, "level": lv, **tag})
            else:
                left_out.append({"skill": name, "level": lv, **tag, "reason": OWN_SUMMON})
            continue
        if not row.get("aitype", "").strip():
            # the Master never scores it; on a Warrior's button it is not known what happens
            if ai == WARRIOR and side:
                left_out.append({"skill": name, "level": lv, **tag, "reason": NO_AITYPE})
            continue
        if row.get("aitype", "").strip() in SELF_BUFFS:
            if name in counted:   # its Venom, its Burst of Speed: in its hits and its pace (D415.3)
                continue
            idle = ai == WARRIOR and any(row.get(f"aurastat{i}", "").strip() in BUFF_READS for i in range(1, 7))
            (waiting if idle else buffs).append(name)
            if side:
                left_out.append({"skill": name, "level": lv, **tag, "reason": NOT_RUNNING if idle else OWN_BUFF})
            continue
        got, why = [], ""
        for b in builds:
            try:
                got.append(b.hits(s))
            except simulate.SimError as e:
                why = str(e)
                why = why[len(name) + 2:] if why.startswith(f"{name}: ") else why
                break
            except (Unevaluable, ZeroDivisionError, KeyError) as e:
                why = f"cannot be worked out: {e}"
                break
        if not why and got[0][0] not in KINDS:
            why = f"a {got[0][0]}: not worked out for a Shadow"
        if why:
            left_out.append({"skill": name, "level": lv, **tag,
                             "reason": NOT_A_HIT if "not a damage skill" in why else why})
            continue
        kind = got[0][0]
        hits = _merge([g[1] for g in got])
        e = {"skill": name, "level": lv, "kind": kind, **tag, "hits": hits}
        if kind == "spell":
            e["always_hits"] = True
        else:
            # a monster's roll takes the skill's to-hit flat, before its item_tohit_percent (PD2's roll
            # ProjectDiablo.dll 10305140 at 103052B9; the skill's to-hit is D2Common 10653's, D900.2)
            th = calc.tohit(s, lv)
            flat = {d: by[d]["ar_base"] + th for d in DIFFICULTIES}
            ars = {d: monster_to_hit(flat[d], 0, st.get("item_tohit_percent", 0)) for d in DIFFICULTIES}
            e["attack_rating"], e["attack_rating_by_difficulty"] = ars[shown], ars
            e["to_hit"] = {"flat_by_difficulty": flat, "item_pct": st.get("item_tohit_percent", 0)}
        gap = WARRIOR_GAP + _delay(calc, s, row, lv) // 3 if ai == WARRIOR else 0
        most = 0
        if _int(row.get("srvdofunc")) in ROLLBACK and row.get("calc1", "").strip():
            try:
                most = max(1, calc.formula(s, "calc1", lv))
            except Unevaluable:
                most = 0
        e["rate"] = _rate(t, cls, hands, name, kind, aidel, st.get("attackrate", 0), gap, most, mon, s,
                          attack) if cls else \
            {"error": "no player animation to time it with"}
        each[s] = e["rate"].pop("each", None)
        notes = [n for n in got[0][2] if n]
        if kind == "charge-up":
            notes = ["each charge is the weapon hit + that charge's payload; a Shadow's finishers and held "
                     "charges are not followed" if ai != WARRIOR else
                     "each charge is the weapon hit + that charge's payload; which charge it is on and what a "
                     "finisher releases is followed in its weighted per second only"]
        if notes:
            e["note"] = "; ".join(notes)
        out.append(e)
        if len(out) >= MAX_LISTED:
            break
    listed = {x["skill"] for x in left_out}
    for names, why in ((waiting, NOT_RUNNING), (buffs, OWN_BUFF)):
        names = [n for n in names if n not in listed]
        if names:
            left_out.append({"skill": ", ".join(names), "reason": why})
    use = None
    if ai == WARRIOR and buttons is not None:   # its turns by the two buttons (Forge #416, D416.1)
        use = _button_use(dm, builds, out, each, held, hands=hands, cls=cls, aidel=aidel,
                          attackrate=st.get("attackrate", 0), traps={x["sid"] for x in traps}, mon=mon)
    return {"skills": out, "left_out": left_out, "which": which, "pace": PACE, "traps": traps,
            **({"use": use} if use else {}),
            **({"buttons": {side: t.skill_name(s) for s, side in buttons.items()}} if buttons is not None else {})}


# ---------------------------------------------------------------- the Shadow Warrior's turns (Forge #416)
# PD2's think for the Shadow Warrior (ProjectDiablo.dll 103602B0, its check 10360230; D374.2, read again
# for D416.1): each turn one of the two button skills is picked (1 in 2) and used when it is allowed and
# a random 0-99 is 25 or more; if not, the other the same way; if neither, the plain Attack.
USE_ROLL = (3, 4)
# The aitypes its rule 10360100 lets it use on a target in reach (D374.2): 4 and 13 melee, 5, 11 and
# 12 with a target. 1 and 2 are cast by their states and 3 only below the pet limit: once up or at
# the limit they are not used, which is the state the figure takes. Anything else: never.
USE_AITYPES = ("4", "5", "11", "12", "13")
ONCE_AITYPES = {"1": "a buff: cast once, then it is up and not used", "2": "a buff: cast once, then it is up and not used",
                "3": "laid only while you have fewer than your limit out: taken as at the limit"}
# What a finishing move does with the held charges, by its Skills.txt srvdofunc (D354.1): Dragon
# Talon's first kick that lands carries and releases them (42); each of Dragon Claw's two hits carries
# them and the second releases them (46); every other one is one hit.
FIRST_LANDED, EVERY_HIT = 42, 46
MAX_CHARGES = 3
USE_ASSUMES = (
    "the buttons are those of the moment this save was written",
    "a target stands in reach the whole time, and walking is not counted",
    "an action takes its animation (the game's mode for it, drawn as the Assassin's) + aidel to the next turn, "
    "and the wait is checked against that",
    "the claw pair it holds is one of the nine at random: the figure is the mean over them",
    "random affixes of its claws and boots are not counted",
)
IMPORT_ASSUMES = "an imported character is taken as Attack on both buttons: its real ones are not in its data"


def _usable(t, sid, held: dict[int, int], code: str) -> str:
    """Why the Shadow Warrior never uses the skill on a button in the state the figure takes ("" when
    it does): PD2's check 10360230 (one of the character's class skills, its copy held) and its
    aitype rule 10360100."""
    if sid is None:
        return "no skill read"
    row = t.skills.get(sid) or {}
    if row.get("skill", "").strip().lower() == "attack":
        return "the plain Attack itself"
    if row.get("charclass", "").strip() != code:
        return "not a skill of your class (game code)"
    if sid not in held:
        return "not copied: no hard point in it"
    ait = row.get("aitype", "").strip()
    if ait in USE_AITYPES:
        return ""
    return ONCE_AITYPES.get(ait) or ("a passive: nothing to use" if _int(row.get("passive")) else NO_AITYPE)


def _attack_cycles(t, cls: str, hands: dict, attackrate: int, mon: dict | None = None) -> list | None:
    """The plain Attack's frames with each claw pair, in _rate's order (summons._equipped_rate's numbers:
    the Shadow Warrior's Attack is its MonStats Skill7 in Sk7mode A2, D417.2)."""
    from .gamedata import breakpoints as bp
    from .summons import plain_attack_frames
    try:
        cid = bp._class(t, cls)
    except ValueError:
        return None
    if not hands.get("rarm"):
        return None
    out = plain_attack_frames(t, mon or {}, cid, hands, attackrate)
    return None if isinstance(out, str) else (out or None)


def _button_use(dm, builds: list, rows: list[dict], each: dict, held: dict[int, int], *, hands: dict,
                cls: str | None, aidel: int, attackrate: int, traps: set, mon: dict | None = None) -> dict:
    """What the Shadow Warrior does with its turns, from the two skills on the save's buttons
    (D416.1): {"buttons": [...], "turns": [{"skill", "share": [n, of]}], "actions": [...]} or
    {"buttons": [...], "error": why no weighted figure can be given}. `weigh` turns it into uses and
    landed hits per second; simulate._pet_weighted into damage.

    An action: its frames to the next turn with each claw pair (`frames`: the skill's + aidel), the
    wait it sets (`gap`: 18 frames + a third of its Skills.txt delay, PD2 103604CA), its hits a
    use, its `role` (charge-up: builds a charge; finisher: releases them; hit: neither) and, for a
    finisher beside a charge-up with a damage % a charge (Tiger Strike), its hit with 1, 2 and 3 of
    those charges held (`with_charges`), and for the other charge-up beside it its stage hits with 1 or
    2 of them held (D449.2)."""
    from .tables import CLASS_CODES
    t = dm.t
    code = CLASS_CODES[dm.class_id] if 0 <= dm.class_id < len(CLASS_CODES) else ""
    by_name = {r["skill"]: r for r in rows}
    sides, usable = [], []
    for side, sid in zip(BUTTONS, dm.ctx.buttons):
        name = t.skill_name(sid) if sid is not None else "?"
        why = _usable(t, sid, held, code)
        sides.append({"button": side, "skill": name, "used": not why, **({"why": why} if why else {})})
        if not why:
            usable.append(sid)
    out: dict = {"buttons": sides}
    attack = _attack_cycles(t, cls, hands, attackrate, mon) if cls else None
    if not attack:
        return {**out, "error": "its plain Attack's frames are not worked out"}
    for sid in usable:   # each needs a hit and frames worked out
        name = t.skill_name(sid)
        r = by_name.get(name)
        if sid in traps:
            return {**out, "error": f"{name} is on a button, and how often its blade strikes is not worked out"}
        if r is None or "error" in r["rate"] or not each.get(sid):
            return {**out, "error": f"{name} is on a button, and "
                                    + ((r or {}).get("rate", {}).get("error") or "its hit is not worked out")}
    distinct = list(dict.fromkeys(usable))
    acts = [{"skill": "Attack", "role": "finisher", "kind": "attack", "frames": [f + aidel for f in attack],
             "gap": WARRIOR_GAP, "hits": 1, "hit": _merge([b.hits(None)[1] for b in builds])[0]}]
    ups = []
    for sid in distinct:
        row = t.skills.get(sid) or {}
        r = by_name[t.skill_name(sid)]
        a = {"skill": r["skill"], "kind": r["kind"], "frames": [f + aidel for f in each[sid]],
             "gap": WARRIOR_GAP + _delay(builds[0].calc, sid, row, held[sid]) // 3, "hits": r["rate"]["hits"],
             "role": "charge-up" if r["kind"] == "charge-up" else
                     "finisher" if row.get("finishing", "").strip() == "1" else "hit"}
        fn = _int(row.get("srvdofunc"))
        if a["role"] == "finisher" and fn in (FIRST_LANDED, EVERY_HIT):
            a["carries"] = "first landed" if fn == FIRST_LANDED else "every hit"
        if a["role"] == "charge-up":
            ups.append((sid, a))
            if row.get("auralencalc", "").strip():   # how long a charge is held (Skills.txt auralencalc, frames)
                try:
                    a["charges_last_s"] = builds[0].calc.formula(sid, "auralencalc", held[sid]) // FPS
                except Unevaluable:
                    pass
            pct = builds[0].charge_damage_pct(sid, 1)   # Tiger Strike: Skills.txt prgdam 1, calc1 a charge (D354.1)
            if pct:
                a["charge_pct"] = pct
            # its progressive_tohit a charge on every roll while held, flat for a Shadow (D897.1, D900.1), and the
            # share of a landed hit's physical its charges turn into an element (Fists of Fire, D897.2, D900.3),
            # at the Shadow's level of the skill
            th = builds[0].charge_tohit_pct(sid, 1)
            if th:
                a["tohit_a_charge"] = th
            conv = builds[0].charge_conversion(sid)
            if conv:
                a["converts"] = list(conv)
        acts.append(a)
    for sid, up in ups:   # a finisher's hit with that many damage % charges held (D354.1)
        if not up.get("charge_pct"):
            continue
        for a, fsid in zip(acts, [None] + distinct):
            if a["role"] == "finisher":
                a["with_charges"] = {"skill": up["skill"], "hits": {
                    str(n): _merge([b.hits(fsid, n * up["charge_pct"])[1] for b in builds])[0]
                    for n in range(1, MAX_CHARGES + 1)}}
            elif a["role"] == "charge-up" and fsid != sid:
                # the other charge-up's stages with 1 or 2 of them held (a third drops them first, D416.2;
                # D2Game 6FCB22A0 adds them to its hit too, D449.2): {charges: [its stage hits]}
                a["with_charges"] = {"skill": up["skill"], "hits": {
                    str(n): [x for x in _merge([b.hits(fsid, n * up["charge_pct"])[1] for b in builds])
                             if x.get("charge")]
                    for n in range(1, MAX_CHARGES)}}
    if any(sid == simulate.COBRA_STAGE_SKILL for sid, _a in ups) and any(
            a["role"] == "finisher" and a["kind"] == "kick" for a in acts):
        # a kick finisher over Cobra Strike's charges lands Cobra's stage combat (D714.1, D740.2): an empty
        # record at Cobra's SrcDam, filled with no weapon for the kick (D2Common #10747 counts the Shadow
        # Warrior and Master as dual wielders, so the weapsel 4 kick has none, D2Game 6FC572C0)
        src = _int((t.skills.get(simulate.COBRA_STAGE_SKILL) or {}).get("SrcDam")) or 128
        label = f"{t.skill_name(simulate.COBRA_STAGE_SKILL)}'s stage attack"
        out["cobra_combat"] = {**_merge([[{"label": label, **b.dm.weapon_hit(0, src, label, skill_weapon=False)}]
                                         for b in builds])[0],
                               "skill": t.skill_name(simulate.COBRA_STAGE_SKILL),
                               "not_with": [t.skill_name(s) for s in simulate.fists_stage_skills(t)]}
    # the rolls of a turn on which the wait has run out (USE_ROLL on each, the first picked 1 in 2)
    n, d = USE_ROLL
    if len(usable) == 2:
        both = n * d + (d - n) * n   # the one picked first, or the other after it failed its roll
        share = {sid: [both * (2 if usable[0] == usable[1] else 1), 2 * d * d] for sid in distinct}
    else:
        share = {sid: [n, d] for sid in distinct}
    from math import gcd
    of = next(iter(share.values()))[1] if share else 1
    turns = [(t.skill_name(sid), share[sid][0]) for sid in distinct]
    turns.append(("Attack", of - sum(v for _n, v in turns)))
    out["turns"] = [{"skill": name, "share": [v // gcd(v, of), of // gcd(v, of)]} for name, v in turns]
    out["actions"] = acts
    return out


def _solve(P: list[list[float]]) -> list[float]:
    """The long-run share of turns in each state of a chain with one closed class (pi = pi P, sum
    1): Gaussian elimination, the last equation replaced by the sum."""
    n = len(P)
    A = [[P[j][i] - (1.0 if i == j else 0.0) for j in range(n)] + [0.0] for i in range(n)]
    A[-1] = [1.0] * n + [1.0]
    for c in range(n):
        piv = max(range(c, n), key=lambda r: abs(A[r][c]))
        A[c], A[piv] = A[piv], A[c]
        if abs(A[c][c]) < 1e-12:
            continue
        for r in range(n):
            if r != c and A[r][c]:
                f = A[r][c] / A[c][c]
                A[r] = [x - f * y for x, y in zip(A[r], A[c])]
    return [A[i][n] / A[i][i] if abs(A[i][i]) > 1e-12 else 0.0 for i in range(n)]


def weigh(use: dict, chance: dict) -> dict:
    """The Shadow Warrior's turns in the long run (D416.1, D416.2), from `_button_use` and each
    action's chance to hit (0 to 1; or a function of the charges held, a tuple in the charge-ups'
    `actions` order, as the held charges' to-hit is on every roll, D900.1): {"uses": {skill: uses a second}, "events": {(skill, key):
    landed hits a second}, "frames": the mean turn, "waiting": the share of turns the wait leaves
    only the plain Attack}. An event key: ("hit",) a plain hit; ("stage", n) a charge-up attack
    landing as stage n, ("stage", n, ((skill, charges), ...)) one while another charge-up with a
    damage % a charge (Tiger Strike) holds those charges (D449.2); ("release", (charges held of each charge-up action, in `actions` order)) a
    finishing move's hit that carries them.

    One turn (ProjectDiablo.dll, D416.1): while the wait set by the last action has not run out
    (its frames to this turn are fewer than its `gap`) neither button skill is allowed and it makes
    a plain Attack; else the shares of `turns`. The charges (D416.2): a charge-up attack first
    drops every charge when the most held of any is 3, then, when it lands, sets its own to the
    most held + 1 and casts that stage; a finishing move that lands casts stages 1 to n of each
    charge-up held and drops them all. The chain over (charges, waiting) is solved for each claw
    pair; the result is the mean turn over the pairs (events a turn / frames a turn)."""
    acts = use["actions"]
    idx = {a["skill"]: i for i, a in enumerate(acts)}
    ups = [i for i, a in enumerate(acts) if a["role"] == "charge-up"]
    free = [(idx[x["skill"]], x["share"][0] / x["share"][1]) for x in use["turns"] if x["share"][0]]
    zero = (0,) * len(ups)

    def hit(i: int, c: tuple) -> float:
        x = chance[acts[i]["skill"]]
        return x(c) if callable(x) else x

    def outcomes(c: tuple, i: int) -> list:
        """[(chance, charges after, [(key, landed hits)])] of action i with charges c held."""
        a, m = acts[i], acts[i]["hits"]
        if a["role"] == "charge-up":
            if max(c) >= MAX_CHARGES:   # dropped before its roll (ProjectDiablo.dll 103B2D19)
                c = zero
            h = {i: hit(i, c)}   # its roll with what is held before its raise (D897.1)
            c2 = tuple(max(c) + 1 if ups[j] == i else v for j, v in enumerate(c))
            # Tiger Strike's charges held add to this hit (D2Game 6FCB22A0 walks every state, D449.2)
            by = tuple((acts[ups[j]]["skill"], v) for j, v in enumerate(c)
                       if v and ups[j] != i and acts[ups[j]].get("charge_pct"))
            return [(h[i], c2, [(("stage", max(c) + 1) + ((by,) if by else ()), 1.0)]), (1 - h[i], c, [])]
        h = {i: hit(i, c)}
        if a["role"] != "finisher" or not any(c):
            return [(1.0, c, [(("hit",), m * h[i])])]
        rel = ("release", c)
        if a.get("carries") == "every hit":   # the last hit drops them (D354.1: Dragon Claw's second)
            return [(h[i], zero, [(rel, 1 + (m - 1) * h[i])]), (1 - h[i], c, [(rel, (m - 1) * h[i])])]
        # one hit, or the first kick that lands; the kicks after it are plain, and roll after the release with
        # none of the charges' to-hit (D2Game 6FCB615C after 6FCB6053, D897.1)
        p = 1 - (1 - h[i]) ** m
        if not p:
            return [(1.0, c, [])]
        h0 = hit(i, zero)
        after = sum((1 - h[i]) ** (j - 1) * h[i] * (m - j) * h0 for j in range(1, m + 1)) / p
        return [(p, zero, [(rel, 1.0), (("hit",), after)]), (1 - p, c, [])]

    pairs = len(acts[0]["frames"])
    frames = waiting = 0.0
    uses = {a["skill"]: 0.0 for a in acts}
    events: dict = {}
    for k in range(pairs):
        waits = [a["frames"][k] < a["gap"] for a in acts]   # the wait it sets outlasts its own turn
        start = (zero, False)
        states, todo, trans = {start: 0}, [start], {}
        while todo:
            s = todo.pop()
            c, held_back = s
            trans[s] = []
            for i, q in ([(0, 1.0)] if held_back else free):
                for p, c2, evs in outcomes(c, i):
                    if not p:
                        continue
                    nxt = (c2, waits[i])
                    if nxt not in states:
                        states[nxt] = len(states)
                        todo.append(nxt)
                    trans[s].append((q * p, nxt, i, q, evs))
        P = [[0.0] * len(states) for _ in states]
        for s, outs in trans.items():
            for qp, nxt, _i, _q, _e in outs:
                P[states[s]][states[nxt]] += qp
        pi = _solve(P)
        for s, outs in trans.items():
            w = pi[states[s]]
            if w <= 0:
                continue
            waiting += w * s[1]
            for i, q in ([(0, 1.0)] if s[1] else free):
                frames += w * q * acts[i]["frames"][k]
                uses[acts[i]["skill"]] += w * q
            for qp, _nxt, i, _q, evs in outs:
                for key, n in evs:
                    events[(acts[i]["skill"], key)] = events.get((acts[i]["skill"], key), 0.0) + w * qp * n
    per = FPS / frames
    return {"uses": {k: v * per for k, v in uses.items()}, "events": {k: v * per for k, v in events.items() if v > 0},
            "frames": frames / pairs, "waiting": waiting / pairs}


def turns_text(use: dict) -> str:
    """"Tiger Strike 15 in 32, Dragon Talon 15 in 32, plain Attack 1 in 16": the turns each gets while the
    wait has run out."""
    turns = [x for x in use.get("turns") or [] if x["share"][0]]
    if len(turns) == 1 and turns[0]["skill"] == "Attack":
        return "the plain Attack on every turn"
    return ", ".join(f"{'plain Attack' if x['skill'] == 'Attack' else x['skill']} {x['share'][0]} in {x['share'][1]}"
                     for x in turns)


def note(ai: str, sk: dict) -> str:
    """The line of a Shadow's note that says what its number is and where its skills are."""
    names = ", ".join(f"{e['skill']} {e['level']}" for e in sk["skills"] if e["kind"] != TRAP)
    laid = ", ".join(f"{e['skill']} {e['level']}" for e in sk["skills"] if e["kind"] == TRAP)
    left = sorted({x["reason"].split(":")[0] for x in sk["left_out"]})
    tail = ("; listed apart, each with the Shadow as the attacker: " + names if names
            else "; it holds no skill with a hit worked out")
    if laid:
        tail += "; what it lays, listed apart as yours at its level (game code): " + laid
    if left:
        tail += "; left out: " + "; ".join(left)
    if ai == WARRIOR:
        b = sk.get("buttons")
        on = ("; your buttons in this save: " + ", ".join(f"{side} {name}" for side, name in b.items())
              + (" (an imported character's are not its real ones)" if set(b.values()) == {"Attack"} else "")
              if b else "; which two are on your buttons is not in this character's data")
        turns = turns_text(sk.get("use") or {})
        if turns and set(b.values()) != {"Attack"}:   # Forge #416: what those buttons make of its turns
            on += f", so its turns in reach are {turns} (the simulator weighs its per second by them)"
        return ("this number is its plain Attack alone, made only when neither copied skill is used: each turn "
                "the two skills on your left and right buttons get a 75% roll each (game code), at your level "
                "of the skill / 2 + its level / 3" + on + tail)
    return ("this number is the weapon hit alone, what its melee skills build on: it never makes a plain Attack "
            "(game code); it holds every Assassin skill at half your hard points + half its level (1 to 24) and "
            "scores them each turn, no set chances" + tail)
