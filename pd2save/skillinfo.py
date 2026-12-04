"""Skill details as the game's skill-tree panel shows them (Forge card #216).

Everything comes from the installed build's tables: Skills.txt (calc columns, params, damage
and mana columns), SkillDesc.txt (the description lines), Missiles.txt (missile damage, length
and life, Forge card #223), MonStats.txt (a summon's life) and the string tables. The values
are those of the character's hard points only: items' +skills, oskills and auras are not part
of this calculation (`points` is all it knows; character attributes and the character level
are not known here, so a line that needs them is left out and counted).

Sources (cited at each piece below):
  * D2MOO (github.com/ThePhrozenKeep/D2MOO), D2Common/src/D2Skills.cpp:
    SKILLS_GetSpecialParamValue (what every calc code returns), SKILLS_GetMin/MaxElemDamage,
    SKILLS_CalculateDamageBonusByLevel (the level brackets), SKILLS_GetMin/MaxPhysDamage,
    SKILLS_GetElementalLength, SKILLS_GetManaCosts, SKILLS_CalculateMasteryBonus,
    the missile codes 26-37 and 43-48,
    D2Common_11032 (the weapon-mastery codes), D2Common_11033 (the "dm" codes), the calc
    function table (min, max, rand, skill, miss, stat, sklvl) and sub_6FDAF6C0/sub_6FDAF7A0
    (skill(...) and sklvl(...)); D2Common/src/DataTbls/SkillsTbls.cpp (keywords, and codes
    linked by their first four characters); Fog/src/Calc.cpp (integer operators, division by
    zero gives 0, operator precedence); D2Common/src/Units/Missile.cpp:
    MISSILE_GetMin/MaxElemDamage, MISSILE_GetMin/MaxDamage, MISSILE_GetElementalLength,
    MISSILE_GetSpecialParamValue (the MissCalc codes) and MISSILE_EvaluateMissileFormula.
  * MissCalc.txt row order = the missile code numbers, as blizzhackers/d2data
    json/base/misscalc.json (lineNumber) lists them.
  * Blizzard's D2R data guide (SkillDesc.txt, as corrected in github.com/locbones/D2R_DataGuide):
    descline 13 is the life of the skill's `summon` monster with desccalca as a life percent and
    desccalcb added.
  * SkillCalc.txt row order = the code numbers above, as listed by blizzhackers/d2data
    json/base/skillcalc.json (lineNumber), which matches the D2MOO switch for codes 0-72.
  * The Phrozen Keep, "SkillDesc.txt File Guide (v. 2)" (d2mods.info/forum/kb/viewarticle?a=370)
    and its Appendix B descline table (S1/S2 = desctexta/b, C1/C2 = desccalca/b): the output
    format of each descline function.
  * hiimpd2.com's Season 14 planner (data/s14/planner/skills.<class>.json, a second reference
    as in DECISIONS 14): the line order on screen (desc lines are drawn bottom-up, so descline1
    is the bottom line; dsc2 and dsc3 lines top-down) and the words of the hard-coded lines.

D2 strings with several lines are stored bottom line first (the build's own strings show it:
"or bolts with fire\\nmagically enhances your arrows"); they are returned top line first.
"""

from __future__ import annotations

import re

from .tables import CLASS_CODES, CLASSES, Tables, _int
from .tooltip import clean


def _clean_part(text: str) -> str:
    """`clean` without trimming: the parts of a line are joined as they are (" percent",
    " skeleton mage"), so their own leading and trailing spaces must stay."""
    lead = len(text) - len(text.lstrip(" "))
    trail = len(text) - len(text.rstrip(" "))
    body = clean(text)
    return (" " if lead and body else "") + body + (" " if trail and body else "")


def _tidy(line: str) -> str:
    return re.sub(r" {2,}", " ", line).strip()


class Unevaluable(Exception):
    """A line needs something this calculation does not have (unknown function or code,
    a character attribute, a value the references disagree on): it is left out, never guessed."""


# SkillCalc.txt codes by number (blizzhackers/d2data skillcalc.json lineNumber 0-72; D2MOO
# SKILLS_GetSpecialParamValue handles exactly these numbers).
CALC_CODES = [
    "ln12", "dm12", "ln34", "dm34", "ln56", "dm56", "ln78", "dm78",
    "par1", "par2", "par3", "par4", "par5", "par6", "par7", "par8",
    "lvl", "edmn", "edmx", "edln", "toht", "mana", "mps", "math", "madm", "macr",
    "m1en", "m1ex", "m1el", "m2en", "m2ex", "m2el", "m3en", "m3ex", "m3el", "m1rn", "m2rn", "m3rn",
    "edns", "edxs", "ulvl", "blvl", "usmc", "m1eo", "m1ey", "m2eo", "m2ey", "me3o", "me3y",
    "enma", "exma", "edma", "enms", "exms", "len", "clc1", "clc2", "clc3", "clc4", "rng",
    "ast1", "ast2", "ast3", "ast4", "ast5", "ast6", "pst1", "pst2", "pst3", "pst4", "pst5",
    "pets", "skpt",
]
CODE_ID = {c: i for i, c in enumerate(CALC_CODES)}

# MissCalc.txt codes by number (blizzhackers/d2data misscalc.json lineNumber 0-46): the codes of
# Missiles.txt formulas and of a skill formula's miss('name'.code). D2MOO
# MISSILE_GetSpecialParamValue handles 0-42; 43-46 (ccl1 scl1 rad fnum) fall to its default.
MISS_CODES = [
    "par1", "par2", "par3", "par4", "par5", "cpa1", "cpa2", "cpa3", "cpa4", "cpa5",
    "hpa1", "hpa2", "hpa3", "chp1", "chp2", "chp3", "dpa1", "dpa2", "lvl", "edmn", "edmx",
    "edln", "edns", "edxs", "damn", "damx", "dmns", "dmxs", "rang", "sl12", "sd12", "sl34",
    "sd34", "cl12", "cd12", "cl34", "cd34", "shl1", "shd1", "chl1", "chd1", "dl12", "dd12",
    "ccl1", "scl1", "rad", "fnum",
]
MISS_CODE_ID = {c: i for i, c in enumerate(MISS_CODES)}
# The Missiles.txt columns codes 0-17 read, and the (base, per level) pairs of 29-42.
_MISS_PARAM_COLS = ([f"Param{i}" for i in range(1, 6)] + [f"CltParam{i}" for i in range(1, 6)]
                    + [f"sHitPar{i}" for i in range(1, 4)] + [f"cHitPar{i}" for i in range(1, 4)]
                    + ["dParam1", "dParam2"])
_MISS_PAIRS = {29: ("Param1", "Param2"), 31: ("Param3", "Param4"), 33: ("CltParam1", "CltParam2"),
               35: ("CltParam3", "CltParam4"), 37: ("sHitPar1", "sHitPar2"),
               39: ("cHitPar1", "cHitPar2"), 41: ("dParam1", "dParam2")}

# Skills.txt column a code evaluates (D2MOO cases 54-72).
_CALC_COLUMN = {54: "auralencalc", 55: "calc1", 56: "calc2", 57: "calc3", 58: "calc4",
                59: "aurarangecalc", 71: "petmax", 72: "skpoints"}
_CALC_COLUMN.update({60 + i: f"aurastatcalc{i + 1}" for i in range(6)})
_CALC_COLUMN.update({66 + i: f"passivecalc{i + 1}" for i in range(5)})

# D2MOO SKILLS_CalculateMasteryBonus: the element's mastery stat (cold and freeze share one).
_MASTERY_STAT = {"fire": "passive_fire_mastery", "ltng": "passive_ltng_mastery",
                 "cold": "passive_cold_mastery", "frze": "passive_cold_mastery",
                 "pois": "passive_pois_mastery"}
# D2MOO D2Common_11032: codes 23-25 read the passivecalc whose passivestat is one of these.
_WEAPON_MASTERY = {23: ("passive_mastery_melee_th", "passive_mastery_throw_th"),
                   24: ("passive_mastery_melee_dmg", "passive_mastery_throw_dmg"),
                   25: ("passive_mastery_melee_crit", "passive_mastery_throw_crit")}

# The string each element's damage line starts with. D2Client is not in D2MOO, so the keys are
# the ones this build's own SkillDesc rows pair with each element: Holy Fire StrSkill5 + enms
# (fire), Holy Freeze StrSkill6 (cold), Lightning Mastery StrSkill7 (lightning), Raise
# Skeletal Mage StrSkill8 + its poison missile (poison), Magic Arrow StrSkill39 (magic). The
# planner shows these lines as "Fire Damage: 3-6", "Cold Damage: ...".
_ELEM_DAMAGE_STR = {"fire": "StrSkill5", "cold": "StrSkill6", "frze": "StrSkill6",
                    "ltng": "StrSkill7", "pois": "StrSkill8", "mag": "StrSkill39"}
# The length line of a cold / freezing skill (Cold Arrow pairs StrSkill13 with edln; Ice
# Blast StrSkill62 "Freezes for " with edln).
_ELEM_LENGTH_STR = {"cold": "StrSkill13", "frze": "StrSkill62"}

FRAMES_PER_SECOND = 25  # Skills.txt lengths are frames, 25 a second (PK SkillDesc guide)


# ------------------------------------------------------------------ integer arithmetic (C)
def _cdiv(a: int, b: int) -> int:
    """C integer division (truncates toward zero); the game's calc gives 0 for x/0."""
    if b == 0:
        return 0
    q = abs(a) // abs(b)
    return q if (a < 0) == (b < 0) else -q


def _ratio(value: int, pct: int, base: int = 100) -> int:
    """DATATBLS_ApplyRatio as D2MOO uses it: value * pct / base in 64 bits, 0 if base is 0."""
    return _cdiv(value * pct, base)


def _dim(level: int, low: int, high: int) -> int:
    """The "dm" codes (diminishing returns): ((110*lvl) * (high-low)) / (100 * (lvl+6)) + low,
    as SkillCalc.txt's own description gives it, capped at high as D2MOO D2Common_11033 does.
    D2MOO's reconstruction divides 110*lvl/(lvl+6) first, which gives Critical Strike (5, 75)
    15% at level 1; the description's order gives 16%, as hiimpd2's Season 14 planner shows."""
    v = _cdiv(110 * level * (high - low), 100 * (level + 6)) + low
    return high if v > high else v


def _bracket(level: int, per: list[int]) -> int:
    """D2MOO SKILLS_CalculateDamageBonusByLevel: what the level brackets 2-8, 9-16, 17-22,
    23-28 and 29+ add (MinLevDam1-5 / EMinLev1-5...)."""
    if level <= 1:
        return 0
    if level > 28:
        return 7 * per[0] + 8 * per[1] + 6 * (per[2] + per[3]) + per[4] * (level - 28)
    if level > 22:
        return 7 * per[0] + 8 * per[1] + 6 * per[2] + per[3] * (level - 22)
    if level > 16:
        return 7 * per[0] + 8 * per[1] + per[2] * (level - 16)
    if level > 8:
        return 7 * per[0] + per[1] * (level - 8)
    return per[0] * (level - 1)


# ------------------------------------------------------------------ calc expressions
_TOKEN = re.compile(r"\s*(?:(\d+)|('[^']*')|([A-Za-z_][A-Za-z0-9_]*)|(<=|>=|==|!=|[-+*/^?:(),.<>]))")


def _tokens(text: str) -> list[tuple[str, object]]:
    # The txt cells keep Excel's quotes around parts of some formulas (-"min(9+lvl, 40)");
    # they are not part of the formula.
    s = text.replace('"', "").strip()
    out, pos = [], 0
    while pos < len(s):
        m = _TOKEN.match(s, pos)
        if not m or m.end() == pos:
            if s[pos:].strip() == "":
                break
            raise Unevaluable(f"cannot read formula {text!r}")
        pos = m.end()
        num, quoted, ident, op = m.groups()
        if num is not None:
            out.append(("num", int(num)))
        elif quoted is not None:
            out.append(("str", quoted[1:-1]))
        elif ident is not None:
            out.append(("id", ident))
        else:
            out.append(("op", op))
    return out


class _Parser:
    """Recursive descent over the game's calc grammar (Fog Calc.cpp aASTOperatorPrecedence):
    ?: binds tightest, to the operand right before it (a new operator pops a pending ternary,
    and nothing but another ternary pops before one), so "1 + (blvl>19)?1:0 + x" is
    1 + ((blvl>19)?1:0) + x and its branches are single operands; then unary minus, ^, * /,
    + -, the comparisons; binary operators left to right. Result: nested tuples evaluated by
    `SkillCalc.eval_node`."""

    def __init__(self, text: str):
        self.text = text
        self.toks = _tokens(text)
        self.i = 0

    def peek(self, kind: str | None = None, value=None):
        if self.i >= len(self.toks):
            return None
        tok = self.toks[self.i]
        if kind and tok[0] != kind:
            return None
        if value is not None and tok[1] != value:
            return None
        return tok

    def take(self, kind: str, value=None):
        tok = self.peek(kind, value)
        if tok is None:
            raise Unevaluable(f"cannot read formula {self.text!r}")
        self.i += 1
        return tok

    def parse(self):
        if not self.toks:
            raise Unevaluable("empty formula")
        node = self.expr()
        if self.i != len(self.toks):
            raise Unevaluable(f"cannot read formula {self.text!r}")
        return node

    def expr(self):
        return self.compare()

    def _binary(self, sub, ops):
        node = sub()
        while self.peek("op") and self.toks[self.i][1] in ops:
            op = self.toks[self.i][1]
            self.i += 1
            node = (op, node, sub())
        return node

    def compare(self):
        return self._binary(self.additive, ("<", ">", "<=", ">=", "==", "!="))

    def additive(self):
        return self._binary(self.term, ("+", "-"))

    def term(self):
        return self._binary(self.power, ("*", "/"))

    def power(self):
        return self._binary(self.unary, ("^",))

    def unary(self):
        if self.peek("op", "-"):
            self.i += 1
            return ("neg", self.unary())
        if self.peek("op", "+"):
            self.i += 1
            return self.unary()
        return self.postfix()

    def postfix(self):
        node = self.primary()
        while self.peek("op", "?"):
            self.i += 1
            yes = self.primary()
            self.take("op", ":")
            no = self.primary()
            node = ("?", node, yes, no)
        return node

    def primary(self):
        tok = self.peek()
        if tok is None:
            raise Unevaluable(f"cannot read formula {self.text!r}")
        if tok == ("op", "("):
            self.i += 1
            node = self.expr()
            if self.i < len(self.toks):  # the game closes what is still open at the end
                self.take("op", ")")      # (Raise Skeletal Mage's formulas lack one ")")
            return node
        if tok[0] == "num":
            self.i += 1
            return ("num", tok[1])
        if tok[0] == "id":
            self.i += 1
            name = tok[1]
            if self.peek("op", "("):
                self.i += 1
                return self.call(name.lower())
            return ("code", name)
        raise Unevaluable(f"cannot read formula {self.text!r}")

    def call(self, fn: str):
        if fn in ("min", "max", "rand"):
            a = self.expr()
            self.take("op", ",")
            b = self.expr()
            self.take("op", ")")
            return (fn, a, b)
        if fn in ("skill", "miss", "stat", "sklvl"):
            # skill('Name'.code), miss('name'.code), stat('name'.accr), sklvl('Name'.code.code)
            name = self.take("str")[1]
            self.take("op", ".")
            code = self.take("id")[1]
            code2 = None
            if fn == "sklvl":
                self.take("op", ".")
                code2 = self.take("id")[1]
            self.take("op", ")")
            return (fn, name, code, code2)
        raise Unevaluable(f"unknown function {fn}()")


def _code_id(name: str) -> int:
    """A code as the game links it: by its first four characters (D2MOO SkillsTbls.cpp
    sub_6FD49990 builds a four-character code), so "par34" is par3."""
    cid = CODE_ID.get(name[:4].lower())
    if cid is None:
        raise Unevaluable(f"unknown calc code {name!r}")
    return cid


def _miss_code_id(name: str) -> int:
    """A MissCalc code by its first four characters, as _code_id."""
    cid = MISS_CODE_ID.get(name[:4].lower())
    if cid is None:
        raise Unevaluable(f"unknown missile calc code {name!r}")
    return cid


class SkillCalc:
    """Evaluates Skills.txt / SkillDesc.txt formulas for one class's hard points."""

    def __init__(self, tables: Tables, points: dict[int, int]):
        self.t = tables
        self.points = points
        # the name index and the parsed formulas are the tables' alone: kept per Tables (D357.1)
        if "_skillcalc" not in tables._extra:
            by_name: dict = {}
            for sid, r in tables.skills.items():
                by_name.setdefault(r.get("skill", "").strip().lower(), sid)
            tables._extra["_skillcalc"] = (by_name, {})
        self.by_name, self._parsed = tables._extra["_skillcalc"]
        self._stat_stack: set[str] = set()
        self._depth = 0

    # ---- helpers
    def row(self, sid: int) -> dict[str, str]:
        r = self.t.skills.get(sid)
        if r is None:
            raise Unevaluable(f"no Skills.txt row {sid}")
        return r

    def col(self, sid: int, name: str) -> int:
        return _int(self.row(sid).get(name, ""))

    def hard(self, sid: int) -> int:
        return self.points.get(sid, 0)

    def skill_id(self, name: str) -> int:
        sid = self.by_name.get(name.strip().lower())
        if sid is None:
            raise Unevaluable(f"unknown skill {name!r}")
        return sid

    def formula(self, sid: int, column: str, level: int) -> int:
        """A Skills.txt calc column; an empty one gives 0 as in the game (no compiled calc:
        SKILLS_EvaluateSkillFormula returns 0)."""
        text = self.row(sid).get(column, "").strip()
        if not text:
            return 0
        return self.eval_text(text, sid, level)

    def eval_text(self, text: str, sid: int, level: int) -> int:
        node = self._parsed.get(text)
        if node is None:
            node = _Parser(text).parse()
            self._parsed[text] = node
        self._depth += 1
        try:
            if self._depth > 40:
                raise Unevaluable("formula refers to itself")
            return self.eval_node(node, sid, level)
        finally:
            self._depth -= 1

    def eval_node(self, node, sid: int, level: int, miss: dict | None = None) -> int:
        """One parsed formula node. With `miss` (a Missiles.txt row) it is that missile's
        formula: its codes are MissCalc codes, and only min, max, rand and skill are functions
        (D2MOO Missile.cpp off_6FDE5A50)."""
        kind = node[0]
        if kind == "num":
            return node[1]
        if kind == "code":
            if miss is not None:
                return self.miss_param(_miss_code_id(node[1]), miss, level)
            return self.param(_code_id(node[1]), sid, level)
        if kind == "neg":
            return -self.eval_node(node[1], sid, level, miss)
        if kind == "?":
            pick = node[2] if self.eval_node(node[1], sid, level, miss) else node[3]
            return self.eval_node(pick, sid, level, miss)
        if kind in ("min", "max"):
            a, b = self.eval_node(node[1], sid, level, miss), self.eval_node(node[2], sid, level, miss)
            return min(a, b) if kind == "min" else max(a, b)
        if kind == "rand":
            raise Unevaluable("rand() has no fixed value")
        if kind == "skill":
            # sub_6FDAF6C0: the named skill's code at the unit's level of that skill (hard
            # points here).
            other = self.skill_id(node[1])
            return self.param(_code_id(node[2]), other, self.hard(other))
        if miss is not None and kind in ("sklvl", "stat", "miss"):
            raise Unevaluable(f"{kind}() is not a missile formula function")
        if kind == "sklvl":
            # sub_6FDAF7A0: the named skill's second code at a level = this skill's first code.
            other = self.skill_id(node[1])
            at = self.param(_code_id(node[2]), sid, level)
            return self.param(_code_id(node[3]), other, at)
        if kind == "stat":
            return self.stat(node[1])
        if kind == "miss":
            # sub_6FDAF780: MISSILE_GetSpecialParamValue of the named missile (a MissCalc code)
            # at this skill's level.
            return self.miss_param(_miss_code_id(node[2]), self.missile(node[1]), level)
        a, b = self.eval_node(node[1], sid, level, miss), self.eval_node(node[2], sid, level, miss)
        if kind == "+":
            return a + b
        if kind == "-":
            return a - b
        if kind == "*":
            return a * b
        if kind == "/":
            return _cdiv(a, b)
        if kind == "^":  # Fog Calc.cpp: exponent <= 0 gives 1
            if b <= 0:
                return 1
            return a ** b
        return int({"<": a < b, ">": a > b, "<=": a <= b, ">=": a >= b, "==": a == b, "!=": a != b}[kind])

    def stat(self, name: str) -> int:
        """stat('name'.accr): what the class's own passive skills give at their hard points
        (passivestat1-5 / passivecalc1-5 of skills with `passive`); items are not part of this
        calculation, so a stat only items give is 0. A character attribute (a stat the
        character save holds: CSvBits) is not known here."""
        sd = self.t.stat(name.strip())
        if sd is None:
            raise Unevaluable(f"unknown stat {name!r}")
        if sd.csv_bits > 0:
            raise Unevaluable(f"character stat {name!r} is not known here")
        if sd.name in self._stat_stack:
            raise Unevaluable(f"stat {name!r} refers to itself")
        self._stat_stack.add(sd.name)
        try:
            total = 0
            for sid, pts in self.points.items():
                if pts <= 0:
                    continue
                r = self.t.skills.get(sid) or {}
                if _int(r.get("passive", "")) != 1:
                    continue
                for i in range(1, 6):
                    if r.get(f"passivestat{i}", "").strip() == sd.name:
                        total += self.formula(sid, f"passivecalc{i}", pts)
            return total
        finally:
            self._stat_stack.discard(sd.name)

    # ---- missiles (D2MOO D2Common/src/Units/Missile.cpp)
    def missile(self, name: str) -> dict[str, str]:
        r = self.t.missile(name)
        if r is None:
            raise Unevaluable(f"no Missiles.txt row {name!r}")
        return r

    def desc_missile(self, sid: int, idx: int) -> dict[str, str]:
        """SkillDesc.txt descmissile<idx+1> of the skill. A blank one is left out: the game would
        read Missiles.txt row 0 (wDescMissile = 0), which says nothing about this skill."""
        name = self.t.skill_desc(sid).get(f"descmissile{idx + 1}", "").strip()
        if not name:
            raise Unevaluable(f"skill {sid} has no descmissile{idx + 1}")
        return self.missile(name)

    def miss_formula(self, m: dict[str, str], column: str, level: int) -> int:
        """MISSILE_EvaluateMissileFormula of a Missiles.txt calc column (blank: not evaluated)."""
        text = m.get(column, "").strip()
        if not text:
            return 0
        node = self._parsed.get(text)
        if node is None:
            node = _Parser(text).parse()
            self._parsed[text] = node
        self._depth += 1
        try:
            if self._depth > 40:
                raise Unevaluable("formula refers to itself")
            return self.eval_node(node, -1, level, miss=m)
        finally:
            self._depth -= 1

    def miss_damage(self, m: dict[str, str], level: int, which: str, elem: bool) -> int:
        """MISSILE_GetMin/MaxElemDamage (elem) or MISSILE_GetMin/MaxDamage, in 256ths: base +
        level brackets, the EDmgSymPerCalc / DmgSymPerCalc percent, then << HitShift."""
        if elem:
            base, lev, calc = ("EMin", "MinELev", "EDmgSymPerCalc") if which == "min" else ("Emax", "MaxELev", "EDmgSymPerCalc")
        else:
            base, lev, calc = ("MinDamage", "MinLevDam", "DmgSymPerCalc") if which == "min" else ("MaxDamage", "MaxLevDam", "DmgSymPerCalc")
        dmg = _int(m.get(base, "")) + _bracket(level, [_int(m.get(f"{lev}{i}", "")) for i in range(1, 6)])
        bonus = self.miss_formula(m, calc, level)
        if bonus:
            dmg += _ratio(dmg, bonus)
        return dmg << _int(m.get("HitShift", ""))

    @staticmethod
    def miss_len(m: dict[str, str], level: int) -> int:
        """MISSILE_GetElementalLength in frames (ELevLen1-3 for levels 2-8, 9-16, 17+)."""
        l1, l2, l3 = (_int(m.get(f"ELevLen{i}", "")) for i in (1, 2, 3))
        n = _int(m.get("ELen", ""))
        if level <= 0:
            return n
        if level > 16:
            return n + 7 * l1 + 8 * l2 + (level - 16) * l3
        if level > 8:
            return n + 7 * l1 + (level - 8) * l2
        return n + l1 * (level - 1)

    def miss_param(self, cid: int, m: dict[str, str], level: int) -> int:
        """MISSILE_GetSpecialParamValue: what MissCalc code `cid` gives for missile row m."""
        if cid < 18:
            return _int(m.get(_MISS_PARAM_COLS[cid], ""))
        if cid == 18:
            return level
        if cid in (19, 20, 22, 23):
            v = self.miss_damage(m, level, "min" if cid in (19, 22) else "max", True)
            return v >> 8 if cid < 22 else v
        if cid == 21:
            return self.miss_len(m, level)
        if cid in (24, 25, 26, 27):
            v = self.miss_damage(m, level, "min" if cid in (24, 26) else "max", False)
            return v >> 8 if cid < 26 else v
        if cid == 28:
            return _int(m.get("Range", "")) + level * _int(m.get("LevRange", ""))
        if 29 <= cid <= 42:
            a, b = _MISS_PAIRS[cid - (cid - 29) % 2]
            pa, pb = _int(m.get(a, "")), _int(m.get(b, ""))
            return pa + (level - 1) * pb if (cid - 29) % 2 == 0 else _dim(level, pa, pb)
        raise Unevaluable(f"missile calc code {cid} is not known")

    def mastery(self, sid: int) -> int:
        stat = _MASTERY_STAT.get(self.row(sid).get("EType", "").strip())
        return self.stat(stat) if stat else 0

    # ---- damage, length, mana (D2MOO D2Skills.cpp)
    def elem_min(self, sid: int, level: int, mastery: bool = False) -> int:
        """SKILLS_GetMinElemDamage in 256ths."""
        if level <= 0:
            return 0
        r = self.row(sid)
        lev = [self.col(sid, f"EMinLev{i}") for i in range(1, 6)]
        dmg = (self.col(sid, "EMin") + _bracket(level, lev)) << self.col(sid, "HitShift")
        if r.get("EDmgSymPerCalc", "").strip() and (dmg > 256 or lev[0]):
            bonus = self.formula(sid, "EDmgSymPerCalc", level)
            if bonus:
                dmg += _ratio(dmg, bonus)
        if mastery:
            dmg += _ratio(dmg, self.mastery(sid))
        return dmg

    def elem_max(self, sid: int, level: int, mastery: bool = False) -> int:
        """SKILLS_GetMaxElemDamage in 256ths (no "> 256" condition on the synergy here)."""
        if level <= 0:
            return 0
        r = self.row(sid)
        lev = [self.col(sid, f"EMaxLev{i}") for i in range(1, 6)]
        dmg = (self.col(sid, "EMax") + _bracket(level, lev)) << self.col(sid, "HitShift")
        if r.get("EDmgSymPerCalc", "").strip():
            bonus = self.formula(sid, "EDmgSymPerCalc", level)
            if bonus:
                dmg += _ratio(dmg, bonus)
        if mastery:
            dmg += _ratio(dmg, self.mastery(sid))
        return dmg

    def elem_len(self, sid: int, level: int) -> int:
        """SKILLS_GetElementalLength in frames (ELevLen1-3 for levels 2-8, 9-16, 17+)."""
        if level <= 0:
            return 0
        l1, l2, l3 = (self.col(sid, f"ELevLen{i}") for i in (1, 2, 3))
        if level <= 8:
            n = l1 * (level - 1)
        elif level <= 16:
            n = 7 * l1 + (level - 8) * l2
        else:
            n = 7 * l1 + 8 * l2 + (level - 16) * l3
        n += self.col(sid, "ELen")
        if self.row(sid).get("ELenSymPerCalc", "").strip():
            bonus = self.formula(sid, "ELenSymPerCalc", level)
            if bonus:
                n += _ratio(n, bonus)
        return n

    def phys(self, sid: int, level: int, which: str) -> int:
        """SKILLS_GetMin/MaxPhysDamage without the weapon (no unit): MinDam + brackets, the
        DmgSymPerCalc bonus, shifted by HitShift (256ths). Kick skills need the character's
        strength and dexterity."""
        if _int(self.row(sid).get("Kick", "")):
            raise Unevaluable("kick damage needs the character's strength and dexterity")
        base = "MinDam" if which == "min" else "MaxDam"
        lev = [self.col(sid, f"{base[:3]}LevDam{i}") for i in range(1, 6)]
        dmg = self.col(sid, base) + _bracket(level, lev)
        if self.row(sid).get("DmgSymPerCalc", "").strip():
            bonus = self.formula(sid, "DmgSymPerCalc", level)
            if bonus:
                dmg += _ratio(dmg, bonus)
        return dmg << self.col(sid, "HitShift")

    def mana256(self, sid: int, level: int) -> int:
        """SKILLS_GetManaCosts: (mana + (lvl-1)*lvlmana) << manashift, in 256ths."""
        return (self.col(sid, "mana") + (level - 1) * self.col(sid, "lvlmana")) << self.col(sid, "manashift")

    def tohit(self, sid: int, level: int) -> int:
        if level <= 0:
            return 0
        if self.row(sid).get("ToHitCalc", "").strip():
            return self.formula(sid, "ToHitCalc", level)
        return self.col(sid, "ToHit") + (level - 1) * self.col(sid, "LevToHit")

    # ---- the calc codes (D2MOO SKILLS_GetSpecialParamValue)
    def param(self, pid: int, sid: int, level: int) -> int:
        p = [self.col(sid, f"Param{i}") for i in range(1, 9)]
        if pid in (0, 2, 4, 6):  # ln12 ln34 ln56 ln78: par(a) + (lvl-1) * par(b)
            return p[pid] + (level - 1) * p[pid + 1] if level > 0 else 0
        if pid in (1, 3, 5):  # dm12 dm34 dm56
            return _dim(level, p[pid - 1], p[pid]) if level > 0 else 0
        if pid == 7:  # dm78 has no level check in the game
            return _dim(level, p[6], p[7])
        if 8 <= pid <= 15:
            return p[pid - 8]
        if pid == 16:
            return level
        if pid == 17:
            return self.elem_min(sid, level) >> 8
        if pid == 18:
            return self.elem_max(sid, level) >> 8
        if pid == 19:
            return self.elem_len(sid, level)
        if pid == 20:
            return self.tohit(sid, level)
        if pid == 21:
            return self.mana256(sid, level) >> 8 if level > 0 else 0
        if pid == 22:  # mps (Inferno, Arctic Blast): the game's skill panel shows no mana per second
            # (owner, in game, 2026-11-20), and D2MOO's formula (1) and the planner (3.1) disagree,
            # so the line is left out rather than guessed (DECISIONS 35).
            raise Unevaluable("mana per second is not shown by the game")
        if pid in _WEAPON_MASTERY:
            if level <= 0:
                return 0
            r = self.row(sid)
            for i in range(1, 6):
                if r.get(f"passivestat{i}", "").strip() in _WEAPON_MASTERY[pid]:
                    return self.formula(sid, f"passivecalc{i}", level)
            return 0
        if 26 <= pid <= 37 or 43 <= pid <= 48:
            # m1en..m3el, m1rn..m3rn, m1eo..me3y: the skill's descmissile1-3 at this level (0 at
            # level 0). 43-48 pick the missile by (code - 43) // 3 and (code - 44) // 3, so
            # m2eo/m2ey read descmissile1 as in the game (D2MOO keeps that, with a TODO).
            if level <= 0:
                return 0
            if pid <= 34:
                m = self.desc_missile(sid, (pid - 26) // 3)
                kind = (pid - 26) % 3
                if kind == 2:
                    return self.miss_len(m, level)
                return self.miss_damage(m, level, "min" if kind == 0 else "max", True) >> 8
            if pid <= 37:
                m = self.desc_missile(sid, pid - 35)
                return _int(m.get("Range", "")) + level * _int(m.get("LevRange", ""))
            low = pid in (43, 45, 47)
            m = self.desc_missile(sid, (pid - (43 if low else 44)) // 3)
            return self.miss_damage(m, level, "min" if low else "max", True)
        if pid == 38:
            return self.elem_min(sid, level)
        if pid == 39:
            return self.elem_max(sid, level)
        if pid == 40:
            raise Unevaluable("the character level is not known here")
        if pid == 41:
            return self.hard(sid)
        if pid == 42:
            return self.mana256(sid, level) if level > 0 else 0
        if pid == 49:
            return self.elem_min(sid, level, True) >> 8
        if pid == 50:
            return self.elem_max(sid, level, True) >> 8
        if pid == 51:
            return self.elem_len(sid, level)
        if pid == 52:
            return self.elem_min(sid, level, True)
        if pid == 53:
            return self.elem_max(sid, level, True)
        if pid in _CALC_COLUMN:
            return self.formula(sid, _CALC_COLUMN[pid], level)
        raise Unevaluable(f"calc code {pid} is not known")


# ------------------------------------------------------------------ text helpers
def _num(v: int) -> str:
    return str(v)


class CharCalc(SkillCalc):
    """SkillCalc for one character: the skill's level with bonuses, the other skills' levels with
    bonuses for skill('X'.lvl) (blvl stays hard points), stat() from the character's totals and
    the character level. The game reads the unit for all three (sub_6FDAF6C0: the unit's level of the
    named skill; D244.1), so damage.py and the simulator both work a character's skills out with
    this one (D350.1)."""

    def __init__(self, t, hard: dict, levels: dict, ctx, sh):
        super().__init__(t, hard)
        self.levels, self.ctx, self.sh = levels, ctx, sh

    def eff(self, sid: int) -> int:
        return (self.levels.get(sid) or {}).get("level", self.hard(sid))

    def eval_node(self, node, sid, level, miss=None):
        if node[0] == "skill" and miss is None:
            other = self.skill_id(node[1])
            return self.param(_code_id(node[2]), other, self.eff(other))
        return super().eval_node(node, sid, level, miss)

    def stat(self, name: str) -> int:
        sd = self.t.stat(name.strip())
        if sd is None:
            raise Unevaluable(f"unknown stat {name!r}")
        return self.sh.total(self.ctx, sd.name)

    def param(self, pid, sid, level):
        if pid == 40:
            return self.ctx.level
        return super().param(pid, sid, level)


def _signed(v: int) -> str:
    return f"+{v}" if v >= 0 else str(v)


def _decimal(value: int, scale: int) -> str:
    """value/scale written out exactly (frames/25 and 256ths always end), at most eight
    decimals, trailing zeros dropped: 2.25 mana, 0.8 seconds."""
    neg = value < 0
    units = _cdiv(abs(value) * 10 ** 8, scale)
    whole, frac = divmod(units, 10 ** 8)
    s = str(whole) if frac == 0 else f"{whole}.{frac:08d}".rstrip("0")
    return "-" + s if neg and units else s


def _miss_range(m: dict[str, str], level: int) -> int:
    """A missile's life in frames at a skill level: Range + (level - 1) * LevRange (Fire Wall's
    length is this, in yards, in both the PD2 wiki and the planner at every level)."""
    return _int(m.get("Range", "")) + max(level - 1, 0) * _int(m.get("LevRange", ""))


def _seconds(frames: int) -> str:
    return _decimal(frames, FRAMES_PER_SECOND)


def _yards(units: int) -> str:
    """Game length units * 2/3, shown with one decimal cut off (the planner shows Fire Ball's
    radius 4 as 2.6 yards, Blizzard's 8 as 5.3)."""
    tenths = _cdiv(units * 20, 3)
    whole, frac = divmod(abs(tenths), 10)
    s = str(whole) if frac == 0 else f"{whole}.{frac}"
    return "-" + s if tenths < 0 else s


def _printf(fmt: str, *values) -> str:
    """The %d / %s / %% of a D2 format string, as the game's swprintf fills them."""
    vals = list(values)

    def sub(m):
        spec = m.group(0)
        if spec == "%%":
            return "%"
        v = vals.pop(0) if vals else ""
        if spec == "%+d":
            return _signed(int(v)) if isinstance(v, int) else str(v)
        return str(v)
    return re.sub(r"%%|%\+d|%d|%s|%u|%i", sub, fmt)


class Describer:
    """Turns SkillDesc.txt lines into text. One per request: it counts the strings it could
    not find and the lines it had to leave out."""

    def __init__(self, tables: Tables, class_id: int, points: dict[int, int]):
        self.t = tables
        self.class_id = class_id
        self.calc = SkillCalc(tables, points)
        self.missing = 0
        self.skipped = 0
        self.name_keys = {}  # string key -> skill id, for the synergy lines
        code = CLASS_CODES[class_id]
        for sid, r in tables.skills.items():
            if r.get("charclass", "").strip() != code:
                continue
            key = tables.skill_desc(sid).get("str name", "").strip()
            if key and tables.skill_on_tree(sid):
                self.name_keys.setdefault(key, sid)
            self.name_keys.setdefault(f"skillname{sid}", sid)

    # ---- strings
    def text(self, key: str, blank: bool = False) -> str:
        """A string by key, colour codes stripped, lines top first. A key the tables do not
        have gives a readable stand-in (the skill's name for skillname<N>, else [key], or ""
        with `blank`) and is counted."""
        key = (key or "").strip()
        if not key:
            return ""
        raw = self.t.strings.get(key)
        if raw is None:
            self.missing += 1
            m = re.fullmatch(r"skillname(\d+)", key)
            if blank:
                return ""
            if m and int(m.group(1)) in self.t.skills:
                return self.t.skill_name(int(m.group(1)))
            return f"[{key}]"
        lines = [_clean_part(ln) for ln in raw.split("\n")]
        return "\n".join(reversed(lines)).strip("\n")

    # ---- one line
    def line(self, fn: int, ta: str, tb: str, ca: str, cb: str, sid: int, level: int) -> list[str]:
        """The text of one descline / dsc2line / dsc3line (PK SkillDesc guide, Appendix B).
        Returns [] when the game draws nothing; raises Unevaluable when it cannot be worked
        out here."""
        c = self.calc

        def A() -> int:
            return c.eval_text(ca, sid, level) if ca.strip() else 0

        def B() -> int:
            return c.eval_text(cb, sid, level) if cb.strip() else 0

        S1 = lambda: self.text(ta)  # noqa: E731
        S2 = lambda: self.text(tb)  # noqa: E731
        etype = c.row(sid).get("EType", "").strip()

        if fn == 1:  # mana cost, with the row's 'str mana' string, never below minmana
            # (Skills.txt minmana; hiimpd2 shows Prayer, mana 1 << 7 and minmana 2, as 2)
            label = self.t.skill_desc(sid).get("str mana", "").strip()
            cost = max(c.mana256(sid, level), c.col(sid, "minmana") << 8)
            if not label or cost <= 0:
                return []
            return [self.text(label) + _decimal(cost, 256)]
        if fn == 2:
            return [S1() + _signed(A()) + S2()]
        if fn == 3:
            return [S1() + _num(A()) + S2()]
        if fn == 4:
            return [S1() + _signed(A())]
        if fn == 5:
            return [S1() + _num(A())]
        if fn == 6:
            return [_signed(A()) + S1()]
        if fn == 7:
            return [_num(A()) + S1()]
        if fn == 8:  # attack rating bonus (toht), only when the skill has one
            v = c.tohit(sid, level)
            return [self.text("StrSkill10") + _signed(v) + self.text("StrSkill23")] if v else []
        if fn == 9:  # physical damage of the skill itself, only when it has some
            lo, hi = c.phys(sid, level, "min") >> 8, c.phys(sid, level, "max") >> 8
            return [self.text("StrSkill4") + f"{lo}-{hi}"] if hi > 0 else []
        if fn in (10, 48):  # elemental damage (48: Blessed Hammer's, magic)
            lo, hi = c.elem_min(sid, level) >> 8, c.elem_max(sid, level) >> 8
            if hi <= 0:
                return []
            key = _ELEM_DAMAGE_STR.get("mag" if fn == 48 else etype)
            if key is None:
                raise Unevaluable(f"no damage line for element {etype!r}")
            return [self.text(key) + f"{lo}-{hi}"]
        if fn == 11:  # elemental length, for the elements that show one
            frames = c.elem_len(sid, level)
            if frames <= 0 or etype in ("pois",):
                return []
            key = _ELEM_LENGTH_STR.get(etype)
            if key is None:
                raise Unevaluable(f"no length line for element {etype!r}")
            return [self.text(key) + _seconds(frames) + " seconds"]
        if fn == 12:
            return [S1() + _seconds(A()) + " seconds"]
        if fn == 14:  # poison: damage over the length, then the length (PK: X = EMin*ELen/256)
            frames = c.elem_len(sid, level)
            lo = (c.elem_min(sid, level) * frames) >> 8
            hi = (c.elem_max(sid, level) * frames) >> 8
            if hi <= 0:
                return []
            return [self.text("StrSkill8") + f"{lo}-{hi}", f"over {_seconds(frames)} seconds"]
        if fn == 15:
            return [S1() + ":" + S2()]
        if fn == 16:
            return [S1() + f"{_seconds(A())}-{_seconds(B())} seconds"]
        if fn == 17:
            return [S2() + S1() + f"{A()}-{B()} per second"]
        if fn == 18:
            return [S1()]
        if fn == 19:
            return [S2() + S1() + _yards(A()) + " yards"]
        if fn == 20:
            return [S1() + _signed(A()) + " percent" + S2()]
        if fn == 21:
            return [S1() + _num(A()) + " percent" + S2()]
        if fn == 25:
            return [S1() + S2()]
        if fn in (26, 27):  # average damage per second: 256ths per frame * 25 frames / 256;
            # Blaze / Fire Wall / Firestorm (27) burn three times as fast (hiimpd2's planner
            # uses 25 for descdam 8 and 75 for descdam 9; PK: dmg*25/16 and dmg*14/3 at HitShift 4)
            mult = 25 if fn == 26 else 75
            lo, hi = c.elem_min(sid, level) * mult >> 8, c.elem_max(sid, level) * mult >> 8
            if hi <= 0:
                return []
            key = _ELEM_DAMAGE_STR.get("fire" if fn == 27 else etype)
            if key is None:
                raise Unevaluable(f"no damage line for element {etype!r}")
            return ["Average " + self.text(key) + f"{lo}-{hi} per second"]
        if fn == 31:
            return [S1() + _seconds(A()) + " seconds"]
        if fn == 32:
            return [S1() + S2() + _signed(A()) + " percent"]
        if fn == 33:
            return [S1() + S2()]
        if fn == 35:
            return [S1() + f": {A()}-{B()}"]
        if fn == 36:
            v = A()
            return [_num(v) + (S1() if v == 1 else S2())]
        if fn == 37:
            return [S1() + _yards(A()) + " yards"]
        if fn == 38:
            return [S1() + f"{A()}-{B()}" + S2()]
        if fn == 40:  # synergy title: "%s Receives Bonuses From:" with S2 (C1 = colour)
            return [_printf(S1(), S2())]
        if fn == 41:
            return [self.text("StrSkill5") + f"{A()}-{B()}"]
        if fn == 42:
            return [S1() + f": +{A()}.{B()}" + S2()]
        if fn in (43, 44):
            return [S1() + f"{_cdiv(A(), 256)}-{_cdiv(B(), 256)}" + S2()]
        if fn == 46:
            return [S1()]
        if fn == 47:
            return [S1() + f"{A()}-{B()}"]
        if fn == 49:  # Holy Shield: S1 + the skill's own (smite) damage
            lo, hi = c.phys(sid, level, "min") >> 8, c.phys(sid, level, "max") >> 8
            return [S1() + f"{lo}-{hi}"]
        if fn == 51:
            return [_printf(S1(), A())]
        if fn == 52:
            return [S1() + f"{_signed(A())}-{B()}" + S2()]
        if fn == 57:
            return [S1() + _seconds(A()) + " seconds"]
        if fn == 58:
            return [S1() + S2() + f"{_signed(A())}-{B()}"]
        if fn == 59:
            return [S2() + S1() + f"{A()}-{B()}"]
        if fn == 60:
            return [S1() + "+" + _decimal(A(), 256) + S2()]
        if fn == 61:
            return [S1() + _decimal(A(), 256) + S2()]
        if fn == 62:
            return [S1() + S2() + f"{A()}-{B()}"]
        if fn == 63:
            return [S1() + f": {_signed(A())}% " + S2()]
        if fn == 64:
            return [S1() + f": {_signed(A())}/{B()} " + S2()]
        if fn == 65:
            return [S1() + ": " + S2()]
        if fn == 66:
            return [_printf(S1(), A())]
        if fn == 67:
            return [S1() + f": {_signed(A())} " + S2()]
        if fn == 68:
            return [_num(A()) + S1() + S2()]
        if fn == 69:
            return [S1() + ": " + S2() + " " + _num(A())]
        if fn == 70:
            return [S1() + S2() + _signed(A())]
        if fn == 71:
            return [S1() + ": " + _printf(S2(), A())]
        if fn == 72:
            return [f"{_signed(A())}/{B()} " + S1()]
        if fn == 73:
            return [f"{A()}/{B()} " + S1()]
        if fn == 13:  # the summoned monster's life (DECISIONS 59)
            return [self.summon_life(sid, A(), B())]
        if fn == 22:  # descmissile1's burning, per second, at the fn 27 rate (75/256)
            m = c.desc_missile(sid, 0)
            lo = c.miss_damage(m, level, "min", True) * 75 >> 8
            hi = c.miss_damage(m, level, "max", True) * 75 >> 8
            if hi <= 0:
                return []
            key = _ELEM_DAMAGE_STR.get(m.get("EType", "").strip())
            if key is None:
                raise Unevaluable(f"no damage line for missile element {m.get('EType')!r}")
            return ["Average " + self.text(key) + f"{lo}-{hi} per second"]
        if fn in (23, 30):  # how long descmissile1 (30: its SubMissile1, Fire Wall's flames) lasts
            m = c.desc_missile(sid, 0)
            if fn == 30:
                m = c.missile(m.get("SubMissile1", ""))
            frames = _miss_range(m, level)
            if frames < FRAMES_PER_SECOND:  # Blaze's blaze2ignite: 1 frame, shown by neither reference
                raise Unevaluable("a missile duration under one second is not confirmed")
            return [S1() + _seconds(frames) + " seconds"]
        if fn == 24:  # S2 S1 and the skill's own elemental damage (Hydra, Immolation Arrow, charge 1)
            text = S2() + S1()
            if "per second" in text:  # Fists of Fire: "fire damage per second"; the references
                # disagree on that number (wiki 1-2 per hit, planner 2-5), so it is left out
                raise Unevaluable("a per-second charge line is not confirmed")
            lo, hi = c.elem_min(sid, level) >> 8, c.elem_max(sid, level) >> 8
            return [text + f"{lo}-{hi}"] if hi > 0 else []
        if fn == 29:  # Fire Wall's length: descmissile1's range in yards, whole yards
            return [f"{_miss_range(c.desc_missile(sid, 0), level) * 2 // 3} yards"]
        # 34/39 (summoned monster's damage), 50 (missiles), 45, 53-56 (hard-coded item lines)
        # and anything unknown.
        raise Unevaluable(f"descline {fn} is not worked out here")

    def summon_life(self, sid: int, pct: int, add: int) -> str:
        """Skills.txt `summon`'s MonStats.txt life in each difficulty: the middle of minHP..maxHP
        (MinHP(N)/MaxHP(N), MinHP(H)/MaxHP(H)), times (100 + desccalca)% plus desccalcb (D2R data
        guide, descline 13). The game shows the difficulty being played; this panel has none,
        so it lists all three (one number when they are equal)."""
        mon = self.t.monster(self.calc.row(sid).get("summon", ""))
        if mon is None:
            raise Unevaluable("the summoned monster is not in MonStats.txt")
        values = []
        for lo, hi in (("minHP", "maxHP"), ("MinHP(N)", "MaxHP(N)"), ("MinHP(H)", "MaxHP(H)")):
            a, b = mon.get(lo, "").strip(), mon.get(hi, "").strip()
            if not a or not b:
                raise Unevaluable("the summoned monster has no life in MonStats.txt")
            values.append(_cdiv((_int(a) + _int(b)) // 2 * (100 + pct), 100) + add)
        if len(set(values)) == 1:
            return f"Life: {values[0]}"
        return "Life: " + " / ".join(f"{v} ({d})" for v, d in zip(values, ("Normal", "Nightmare", "Hell")))

    def lines(self, prefix: str, count: int, sid: int, level: int, top_down: bool) -> list[tuple[int, str, str, str, str, list[str]]]:
        """All filled lines of one block at `level`, in screen order. Each entry: (fn, texta,
        textb, calca, calcb, text lines); a line that cannot be worked out is counted and left
        out."""
        d = self.t.skill_desc(sid)
        out = []
        nums = range(1, count + 1) if top_down else range(count, 0, -1)
        for i in nums:
            col = "descline" if prefix == "desc" else f"{prefix}line"
            fn = _int(d.get(f"{col}{i}", ""))
            if fn <= 0:
                continue
            ta, tb = d.get(f"{prefix}texta{i}", ""), d.get(f"{prefix}textb{i}", "")
            ca, cb = d.get(f"{prefix}calca{i}", ""), d.get(f"{prefix}calcb{i}", "")
            try:
                text = self.line(fn, ta, tb, ca, cb, sid, level)
            except Unevaluable:
                self.skipped += 1
                continue
            parts = [_tidy(p) for t in text for p in t.split("\n")]
            out.append((fn, ta.strip(), tb.strip(), ca, cb, [p for p in parts if p]))
        return out


def skill_info(tables: Tables, class_id: int, sid: int, points: dict[int, int]) -> dict:
    """The skill-tree panel of skill `sid` for a character of class `class_id` with these hard
    points ({skill id: points}). See ops.op_skill_info for the shape."""
    from .tables import CLASSES

    level = points.get(sid, 0)
    desc = Describer(tables, class_id, points)
    row = tables.skills[sid]
    sd = tables.skill_desc(sid)
    by_name = {r.get("skill", "").strip(): i for i, r in tables.skills.items()}
    reqs = []
    for k in ("reqskill1", "reqskill2", "reqskill3"):
        name = row.get(k, "").strip()
        if name and name in by_name:
            reqs.append({"id": by_name[name], "name": tables.skill_name(by_name[name])})

    def block(prefix, count, lvl, top_down):
        return [p for entry in desc.lines(prefix, count, sid, lvl, top_down) for p in entry[5]]

    base = block("dsc2", 4, max(level, 1), True)
    current = block("desc", 6, level, False) if level > 0 else []
    nxt = block("desc", 6, level + 1, False) if level < 99 else []

    syn = {"title": "", "lines": []}
    for fn, ta, tb, _ca, _cb, text in desc.lines("dsc3", 7, sid, max(level, 1), True):
        if fn == 40 and not syn["title"]:
            syn["title"] = " ".join(text)
            continue
        for part in text:
            entry = {"text": part}
            other = desc.name_keys.get(ta)
            if other is None:  # a line naming a skill by its shown name ("Combustion")
                shown = desc.text(ta) if ta and ta in tables.strings else ""
                other = next((s for k, s in desc.name_keys.items()
                              if shown and tables.strings.get(k) and clean(tables.strings[k]) == shown), None)
            if other is not None:
                entry["skill"] = other
                entry["points"] = points.get(other, 0)
            syn["lines"].append(entry)

    return {
        "class": CLASSES[class_id], "id": sid, "name": tables.skill_name(sid),
        "short": _tidy(" ".join(desc.text(sd.get("str short", ""), blank=True).split("\n"))),
        "long": "\n".join(_tidy(x) for x in desc.text(sd.get("str long", ""), blank=True).split("\n")),
        "reqlevel": _int(row.get("reqlevel", ""), 1), "maxlvl": _int(row.get("maxlvl", ""), 0),
        "reqs": reqs, "level": level, "base": base, "current": current, "next": nxt,
        "synergies": syn, "skipped": desc.skipped, "missing_strings": desc.missing,
    }
