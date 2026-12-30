"""Item tooltip text: property lines, requirements and clean names, for display only.

Everything comes from the game's tables: which stats are shown, their order
(ItemStatCost `descpriority`, highest first), the line format (`descfunc` /
`descval`) and the text (`descstrpos` / `descstrneg` / `descstr2` keys into the
.tbl string tables). Formats follow the game's item description code as
reconstructed in ThePhrozenKeep/D2MOO (D2Client item stat descriptions). When a
string key is not in the loaded string tables, a readable line is built from the
stat's name instead, so a missing string never stops a tooltip.

Nothing here touches item bytes.
"""

from __future__ import annotations

import functools
import re

from .tables import CLASSES, CLASS_CODES, ItemDef, StatDef, Tables, _int

_COLOUR = re.compile("(?:Ã¿|ÿ)c.?")
_COLOUR_CODE = re.compile("(?:Ã¿|ÿ)c(.)")
_MOJIBAKE = re.compile("[Â-ô][\u0080-¿]")


def clean(text: str) -> str:
    """Text without D2 colour codes (ÿc + one char, also its UTF-8-read-as-latin-1 form Ã¿c)."""
    if not text:
        return ""
    return _clean(text)


@functools.lru_cache(
    maxsize=1 << 16
)  # a pure function of the text, asked again for every sheet (D894.3)
def _clean(text: str) -> str:
    if _MOJIBAKE.search(text):
        try:  # .tbl strings are UTF-8 but read as latin-1: undo that where it applies
            text = text.encode("latin-1").decode("utf-8")
        except (UnicodeDecodeError, UnicodeEncodeError):
            pass
    text = _COLOUR.sub("", text)
    return re.sub(r"[ \t]+", " ", text).strip()


def _readable(sd: StatDef) -> str:
    n = sd.name
    if n.startswith("item_"):
        n = n[5:]
    return n.replace("_", " ").strip()


def _s(t: Tables, key: str) -> str | None:
    """A .tbl string, or None when the key is empty or not loaded."""
    if not key:
        return None
    v = t.strings.get(key)
    return None if v is None else v.rstrip("\n")


def _fill(fmt: str, *args) -> str:
    try:
        return fmt % args
    except (TypeError, ValueError):
        return fmt + " " + " ".join(str(a) for a in args)


def _signed(v) -> str:
    return f"+{v}" if v >= 0 else f"{v}"


def _num(v) -> str:
    if isinstance(v, float):
        return f"{v:.3f}".rstrip("0").rstrip(".")
    return str(v)


def _skill(t: Tables, sid: int) -> str:
    return clean(t.item_skill_name(sid))


def _class_of_skill(t: Tables, sid: int) -> int | None:
    code = (t.skills.get(sid) or {}).get("charclass", "").strip()
    return CLASS_CODES.index(code) if code in CLASS_CODES else None


def _charstat_str(t: Tables, class_id: int, col: str) -> str | None:
    if not 0 <= class_id < len(CLASSES):
        return None
    try:
        return _s(t, t.charstat(class_id).get(col, "").strip())
    except KeyError:
        return None


def _class_only(t: Tables, class_id: int | None) -> str:
    if class_id is None or not 0 <= class_id < len(CLASSES):
        return ""
    s = _charstat_str(t, class_id, "StrClassOnly")
    return s if s else f"({CLASSES[class_id]} Only)"


def _per_level(sd: StatDef, value: int):
    """(value per unit, unit text) for stats the game scales by another stat (op 2-5)."""
    if 2 <= sd.op <= 5 and sd.op_base:
        per = value / (1 << sd.op_param) if sd.op_param else value
        if isinstance(per, float) and per.is_integer():
            per = int(per)
        unit = (
            "character level" if sd.op_base == "level" else sd.op_base.replace("_", " ")
        )
        return per, unit
    return None


def _op_line(
    t: Tables,
    sd: StatDef,
    func: int,
    value: int,
    level: int | None,
    armory: bool = False,
) -> str:
    """A stat the game scales by another stat (ItemStatCost op 2-5: statvalue * base >> op
    param). The game's description recomputes it with the owner's current base value, so with
    the character's level known a per-level stat reads as in game ("+148 to Life (Based on
    Character Level)"). Without it (shared stash, mercenary, or a base other than level, which
    changes during play) the line gives the rate: "+1.5 to Life per character level".
    `armory`: the PD2 armory's wording, never the value at a level: op 2 stats as the rate
    ("+1.5 to Life (Based on Character Level)", stored 12 >> op param 3), op 4/5 stats with the
    stored number as it is ("+32% Enhanced Maximum Damage (Based on Character Level)" on Pride,
    stored 32), which is how bug-free-eureka reads each of them back."""
    if armory and sd.op_base == "level":
        n = value if sd.op in (4, 5) else _per_level(sd, value)[0]
        line = _basic(t, sd, func, sd.descval, n, sd.descstrpos, sd.descstrneg, "")
        return f"{line} (Based on Character Level)"
    if sd.op_base == "level" and level:
        v = (value * level) >> sd.op_param
        return _basic(
            t, sd, func, sd.descval, v, sd.descstrpos, sd.descstrneg, sd.descstr2
        )
    n, unit = _per_level(sd, value)
    line = f"{_basic(t, sd, func, sd.descval, n, sd.descstrpos, sd.descstrneg, '')} per {unit}"
    extra = (_s(t, sd.descstr2) or "").split("\n")[1:]  # first line is "(Based on ...)"
    return "\n".join([line] + extra)


def _basic(
    t: Tables,
    sd: StatDef,
    func: int,
    dval: int,
    value,
    strpos: str,
    strneg: str,
    str2: str,
) -> str | None:
    """descfunc 1-12 and 19/20/21: value + string (+ string2)."""
    key = (
        strneg if (isinstance(value, (int, float)) and value < 0 and strneg) else strpos
    )
    text = _s(t, key)
    if text is None:  # string not loaded: "+<value> <stat name>" (flags: just the name)
        text = _readable(sd)
        if dval:
            dval = 1
    if func == 19:
        return _fill(text, value) if "%" in text else f"{text} {value}"
    if func in (5, 10):
        value = value * 100 // 128
    if func in (1, 6, 12):
        v = (
            _signed(value)
            if not isinstance(value, float)
            else ("+" + _num(value) if value >= 0 else _num(value))
        )
    elif func in (2, 7, 5, 10):
        v = f"{_num(value)}%"
    elif func in (4, 8):
        v = ("+" if value >= 0 else "") + f"{_num(value)}%"
    elif func == 20:
        v = f"{_num(-value)}%"
    elif func == 21:
        v = _num(-value)
    else:  # 3, 9, 11 and anything else value-like
        v = _num(value)
    if func == 12 and value <= 1:
        dval = 0  # "Hit Blinds Target" without a number for 1
    if "%d" in text or "%s" in text:
        line = _fill(text, value)
    elif dval == 0:
        line = text
    elif dval == 2:
        line = f"{text} {v}"
    else:
        line = f"{v} {text}"
    if func in (6, 7, 8, 9, 10) and str2:
        s2 = _s(t, str2)
        line = f"{line} {s2 if s2 is not None else _readable(sd)}"
    return line


# Aura-when-equipped skills bug-free-eureka 504521b has no wording for (its s13 Skills.txt has no
# such skill; its one SelfAura rule names Blade Shield): the export leaves the line out so the
# character still converts (owner, Forge #264; DECISIONS 38). Spectral Plate's Phasing aura.
_ARMORY_NO_AURA = frozenset({"Phasing SelfAura"})


def _repair_line(t: Tables, value: int) -> str:
    """The descfunc 11 line (item_replenish_durability, 252) as the client's ParseStats writes it
    (D2Client 6FB051A5, build d966904eb5022c2e, D1176.1): not the row's own strings but two fixed
    ones. A value of 1 or more is 2500 / value frames (25 a second) per point: 30 frames or fewer
    (value 81 and up) is ModStre9t with 1, "Repairs 1 durability per second"; more is ModStre9u
    with 1 and (frames + 12) / 25 seconds, "Repairs 1 durability in 100 seconds" for value 1. A
    value below 1 is ModStre9t with 25. The English texts stand in where the set has no string."""
    per_second = _s(t, "ModStre9t") or "Repairs %d durability per second"
    if value <= 0:
        return _fill(per_second, 25)
    frames = 2500 // value
    if frames <= 30:
        return _fill(per_second, 1)
    return _fill(
        _s(t, "ModStre9u") or "Repairs %d durability in %d seconds",
        1,
        (frames + 12) // 25,
    )


# PD2's own item lines (build d966904eb5022c2e; D1185.2, D1191.1): its 102EE7B0 writes Phasing on equip
# and the descfunc 30 line, its 102EE8D0 the numbers of the life steal cap and the missing-life radius.
_AURA_LINE = "item-property-line-equip-aura-text-and-anniversary-edition"
_VALUE_LINE = "item-property-line-value-life-steal-cap-and-missing-life-radius"


@functools.lru_cache(maxsize=None)
def _pd2_lines() -> tuple[dict, dict]:
    from .gamedata.brain_values import VALUES

    return VALUES[_AURA_LINE], VALUES[_VALUE_LINE]


def _shown_value(sd: StatDef, value: int, missing_life: int | None) -> int:
    """The number PD2's 102EE8D0 shows for a stat: lifedrain_percentcap (488) as 100 - value, and
    inc_splash_radius_permissinghp (489) as value x the item owner's missing life % (missing_hp), at
    most 40 (no floor). `missing_life`: that %, or None for an item with no owner, which shows the
    bare value (the item's unit has no inventory owner, 102EE92A)."""
    v = _pd2_lines()[1]
    if sd.id == v["cap_stat"]:
        return v["cap_from"] - value
    if sd.id == v["radius_stat"] and missing_life is not None:
        return min(v["radius_most"], value * missing_life)
    return value


def _pd2_line(
    t: Tables, sd: StatDef, value: int, param: int | None, row: int | None
) -> str | None:
    """PD2's 102EE7B0 line for the stats it writes itself, "" for no line, None for the stock line.
    item_skillonequip (191) of layer 605 at value 1 is StrPhasingStatDesc ("Phasing When Equipped",
    no number). A descfunc 30 stat makes no line, but item_shiny_appearance (270) on an item whose
    unique (or set) row `row` is one of PD2's five shows StrAnniversaryEdition with 5, in orange."""
    a = _pd2_lines()[0]
    if (
        sd.id == a["equip_text_stat"]
        and param == a["equip_text_skill"]
        and value == a["equip_text_level"]
    ):
        return _s(t, a["equip_text_string"]) or "Phasing When Equipped"
    if sd.descfunc == 30:
        if sd.id == a["anniversary_stat"] and row in a["anniversary_rows"]:
            return _fill(
                _s(t, a["anniversary_string"]) or "ÿc8%dth Anniversary Edition",
                a["anniversary_number"],
            )
        return ""
    return None


def stat_line(
    t: Tables,
    sd: StatDef,
    value: int,
    param: int | None,
    level: int | None = None,
    armory: bool = False,
    row: int | None = None,
    missing_life: int | None = None,
) -> str | None:
    """One stat as the game describes it, or None if the game does not show it. `level` is
    the owning character's level, for stats given per level (see _op_line). `armory`: word
    it as the PD2 armory labels it instead (stat_lines). `row`: the item's unique (or set) row
    and `missing_life` its owner's missing life %, for PD2's own lines (_pd2_line, _shown_value)."""
    func = sd.descfunc
    if func == 0:
        return None
    if not armory:
        own = _pd2_line(t, sd, value, param, row)
        if own is not None:
            return own or None
        value = _shown_value(sd, value, missing_life)
    p = param or 0
    if func in (13,):
        cls = p if 0 <= p < len(CLASSES) else None
        s = _charstat_str(t, p, "StrAllSkills") if cls is not None else None
        name = CLASSES[cls] if cls is not None else f"class #{p}"
        if armory and cls is not None:
            return f"{_signed(value)} to {name} Skills"
        if s:
            return _fill(s, value) if "%" in s else f"{_signed(value)} {s}"
        return f"{_signed(value)} to {name} Skill Levels"
    if func == 14:
        tab, cls = p & 7, p >> 3
        s = _charstat_str(t, cls, f"StrSkillTab{tab + 1}") if tab < 3 else None
        only = _class_only(t, cls)
        if s:
            line = _fill(s, value) if "%" in s else f"{_signed(value)} {s}"
        else:
            name = CLASSES[cls] if 0 <= cls < len(CLASSES) else f"class #{cls}"
            line = f"{_signed(value)} to {name} Skill Tab {tab + 1}"
        return f"{line} {only}".strip()
    if func == 15:
        lvl, sid = p & 0x3F, p >> 6
        s = _s(t, sd.descstrpos)
        if s and s.count("%") >= 3:
            return _fill(s, value, lvl, _skill(t, sid))
        if (
            s and "%" not in s
        ):  # PD2 uses some of these as plain flags with their own text
            return s
        return f"{value}% Chance to cast level {lvl} {_skill(t, sid)} ({_readable(sd)})"
    if func == 16:
        if (
            armory
            and (t.skills.get(p) or {}).get("skill", "").strip() in _ARMORY_NO_AURA
        ):
            return None
        s = _s(t, sd.descstrpos)
        if s and "%" in s:
            return _fill(s, value, _skill(t, p))
        return f"Level {value} {_skill(t, p)} ({_readable(sd)})"
    if func == 24:
        lvl, sid = p & 0x3F, p >> 6
        cur, mx = value & 0xFF, value >> 8
        s = _s(t, sd.descstrpos)
        if s and s.count("%") >= 4:
            return _fill(s, lvl, _skill(t, sid), cur, mx)
        return f"Level {lvl} {_skill(t, sid)} ({cur}/{mx} Charges)"
    if func == 27:
        only = _class_only(t, _class_of_skill(t, p))
        return f"{_signed(value)} to {_skill(t, p)} {only}".strip()
    if func == 28:
        return f"{_signed(value)} to {_skill(t, p)}"
    if func == 22:  # "[value]% [string1] [montype]", param = MonType.txt row
        text = _s(t, sd.descstrpos) or _readable(sd)
        return f"{value}% {text} {clean(t.monster_type_name(p))}"
    if (
        func == 23
    ):  # "[value]% [string1] [monster]", param = MonStats.txt class id (Tables.monster_name)
        text = _s(t, sd.descstrpos) or _readable(sd)
        return f"{value}% {text} {clean(t.monster_name(p))}"
    if func in (17, 18):  # changes with the time of day: shown with the stored value
        line = _basic(
            t, sd, 1 if func == 17 else 4, 1, value, sd.descstrpos, sd.descstrneg, ""
        )
        return f"{line} (varies with time of day)"
    if func == 11:
        return _repair_line(t, value)
    if _per_level(sd, value) is not None:
        return _op_line(t, sd, func, value, level, armory)
    if (
        armory and func == 12
    ):  # the armory always gives the number: "Hit Blinds Target +1"
        return f"{_basic(t, sd, func, 0, value, sd.descstrpos, sd.descstrneg, '')} {_signed(value)}"
    if func <= 12 or func in (19, 20, 21):
        return _basic(
            t, sd, func, sd.descval, value, sd.descstrpos, sd.descstrneg, sd.descstr2
        )
    return f"{_signed(value)} {_readable(sd)}"


# Stats the game's tooltip code shows as one line when both ends are there
# (min stat, max stat, length stat or "", range string, same-value string).
# How the game pairs them: _game_damage_lines (D1039.4).
_DAMAGE_PAIRS = (
    ("mindamage", "maxdamage", "", "strModMinDamageRange", "strModMinDamage"),
    ("firemindam", "firemaxdam", "", "strModFireDamageRange", "strModFireDamage"),
    (
        "lightmindam",
        "lightmaxdam",
        "",
        "strModLightningDamageRange",
        "strModLightningDamage",
    ),
    ("magicmindam", "magicmaxdam", "", "strModMagicDamageRange", "strModMagicDamage"),
    (
        "coldmindam",
        "coldmaxdam",
        "coldlength",
        "strModColdDamageRange",
        "strModColdDamage",
    ),
    (
        "poisonmindam",
        "poisonmaxdam",
        "poisonlength",
        "strModPoisonDamageRange",
        "strModPoisonDamage",
    ),
)
_ENHANCED = ("item_maxdamage_percent", "item_mindamage_percent", "strModEnhancedDamage")


def stat_lines(
    t: Tables, stats: list[dict], level: int | None = None, armory: bool = False, **item
) -> list[str]:
    """Property lines for a stat list, ordered as the game orders them (stat_line_info, its texts)."""
    return [x[0] for x in stat_line_info(t, stats, level, armory, **item)]


# Names for a roll of a stat the tables give no description (descfunc 0): roll_line.
_ROLL_NAMES = {
    "coldlength": "Cold Length {} frames",
    "poisonlength": "Poison Length {} frames",
    "maxdurability": "{:+d} to Maximum Durability",
    "item_extrablood": "Extra Blood {}",
    "item_numsockets": "Sockets {}",
}


def roll_line(t: Tables, stats: list[dict], level: int | None, code: str) -> str:
    """The label of one roll: the tooltip lines of its `stats`, joined. A roll of one stat that the game's
    tooltip never shows on its own (a maximum fire damage, a cold length) is named by the stat's own
    description, else by _ROLL_NAMES, with the stored value as its only number; else by its property `code`.
    For naming a roll only: an item's tooltip is stat_lines, which hides these stats as the game does."""
    lines = stat_lines(t, stats, level)
    if lines:
        return "; ".join(lines)
    if len(stats) == 1:
        s = stats[0]
        sd = t.stat(s["id"])
        if sd.descfunc and sd.descstrpos:
            line = clean(stat_line(t, sd, s["value"], s.get("param"), level) or "")
            if line:
                return line
        if sd.name in _ROLL_NAMES:
            return _ROLL_NAMES[sd.name].format(s["value"])
    return code


def _line_colour(raw: str) -> int | None:
    """The game colour a line's own string gives the whole line: a leading colour code (ÿc + the colour's
    character, '0' + index: 0 white, 1 red, 4 gold, ...) and no other but one at its very end (the string
    "ÿc1Corrupted" of stat 360, "ÿc4Desecrated" of stat 206). None when it has none or mixes colours."""
    codes = list(_COLOUR_CODE.finditer(raw))
    if not codes or codes[0].start() != 0 or not raw[codes[0].end() :].strip():
        return None
    if any(m.end() != len(raw.rstrip()) for m in codes[1:]):
        return None
    n = ord(codes[0].group(1)) - ord("0")
    if (
        n < 0
    ):  # below '0': D2Win hands the negative colour on to the renderer, not read (D1037.5)
        return None
    return (
        n if n < 13 else 0
    )  # D2CMP's 13 text colours; D2Win draws 13 and up white (brain game-text-colour-table)


def stat_line_info(
    t: Tables,
    stats: list[dict],
    level: int | None = None,
    armory: bool = False,
    row: int | None = None,
    missing_life: int | None = None,
    keep_zero: bool = False,
) -> list[tuple[str, frozenset, int | None]]:
    """Property lines for a stat list, ordered as the game orders them, each with the stat ids it was
    built from and the game colour its own string gives it (_line_colour). `level`: the owning
    character's level, for per-level stats.

    `armory`: word the lines as the PD2 armory labels them, which is what bug-free-eureka's
    property parser reads (export.py; DECISIONS 38): "+2 to Amazon Skills" (game: "Skill
    Levels"), per-level stats as the rate "+0.5 to Vitality (Based on Character Level)" (op 4/5:
    the stored number; game: the value at the owner's level), "Hit Blinds Target +1" (game: no number for 1), and plain
    +min/+max damage as two lines "+15 to Minimum Damage" / "+25 to Maximum Damage" (game: "Adds
    15-25 damage", which the tool cannot read without a damage type). Same stats, same order,
    except an aura the tool has no skill for (_ARMORY_NO_AURA: Phasing), which is left out.

    `row` (the item's unique or set row) and `missing_life` (its owner's missing life %): PD2's own
    lines (stat_line). A stat whose sum is 0 makes no line, as the game's merge adds nothing for it
    (item-property-line-stat-lists-merged-like-stock, D1191.2); `keep_zero` keeps it, for the low end
    of a range drawn as "(0-5)"."""
    merged: dict[tuple[int, int | None], int] = {}
    for s in stats:  # the game shows the sum of a stat over all of an item's lists
        k = (s["id"], s.get("param"))
        merged[k] = merged.get(k, 0) + s["value"]
    if not keep_zero:
        merged = {k: v for k, v in merged.items() if v}
    by_name = {
        t.stat(sid).name: v
        for (sid, p), v in merged.items()
        if p is None and t.stat(sid)
    }
    out: list[
        tuple[int, int, str, frozenset, int | None]
    ] = []  # (priority, order, text, stat ids, colour)
    done: set[tuple[int, int | None]] = set()

    def take(name: str) -> StatDef:
        sd = t.stat(name)
        done.add((sd.id, None))
        return sd

    def emit(pri: int, text: str | None, *sds: StatDef) -> None:
        if text:
            ids = frozenset(sd.id for sd in sds)
            for raw in text.split("\n"):
                part = clean(raw)
                if part:
                    out.append((pri, len(out), part, ids, _line_colour(raw)))

    # all-resistances / all-attributes style groups: every member present with one value
    groups: dict[int, list[StatDef]] = {}
    for sd in t.stats_by_id.values():
        if sd.dgrp:
            groups.setdefault(sd.dgrp, []).append(sd)
    for g, members in groups.items():
        vals = [by_name.get(m.name) for m in members]
        lead = members[0]
        if (
            len(members) > 1
            and vals[0] is not None
            and all(v == vals[0] for v in vals)
            and _s(
                t,
                lead.dgrpstrneg if vals[0] < 0 and lead.dgrpstrneg else lead.dgrpstrpos,
            )
        ):
            for m in members:
                take(m.name)
            emit(
                max(m.descpriority for m in members),
                _basic(
                    t,
                    lead,
                    lead.dgrpfunc,
                    lead.dgrpval,
                    vals[0],
                    lead.dgrpstrpos,
                    lead.dgrpstrneg,
                    lead.dgrpstr2,
                ),
                *members,
            )

    if not armory:
        _game_damage_lines(t, merged, done, take, emit)
    else:
        _armory_damage_lines(t, by_name, done, take, emit)

    for (sid, param), value in merged.items():
        if (sid, param) in done:
            continue
        sd = t.stat(sid)
        if sd is None:
            continue
        try:
            text = stat_line(t, sd, value, param, level, armory, row, missing_life)
        except Exception:  # a table oddity must never stop a tooltip
            text = f"{_signed(value)} {_readable(sd)}"
        emit(sd.descpriority, text, sd)
    out.sort(key=lambda x: (-x[0], x[1]))
    return [(x[2], x[3], x[4]) for x in out]


def _game_damage_lines(t: Tables, merged: dict, done: set, take, emit) -> None:
    """The damage lines as the game writes them with BH.dll loaded, which PD2's install ships (D1039.4; brain
    item-description-box-damage-lines): PD2's 102B4760 hands every stat to BH's damage builder first, in
    descpriority order, and writes a stat's own line only when the builder declines it.
    - Damage: the low end is secondary_mindamage (23) unless it is 0, then mindamage (21); the high end 24, else
      22 (PD2's 102B45B0; stock took 21 and 22 first). Both above 0 and low below high: one "Adds low-high damage"
      line for all four stats. Otherwise each its own line ("+15 to Minimum Damage" and "+15 to Maximum Damage"
      for 15-15: the game has no "+15 damage" line), but 23 not while 21 is there, 24 not while 22 is there or
      both ends are above 0 (BH keeps its both-ends flag where stock cleared it).
    - Fire, lightning, magic, cold and poison: min and max both above 0 give one line, the range when min is below
      max, else the same-value string with the max; poison's ends are (value x frames + 128) / 256, rounded, over
      frames / 25 seconds (poison_count, which divides the frames, has no save bits, so a client item has none).
      A max stat (and stat 17, poison length) gets no line of its own: BH drops them always.
    - Enhanced damage: stats 17 and 18 both above 0 give '+n% Enhanced Damage' with stat 18's value."""

    def val(name: str) -> int:
        sd = t.stat(name)
        return merged.get((sd.id, None), 0) if sd else 0

    def free(*names: str) -> bool:
        return all(t.stat(n) and (t.stat(n).id, None) not in done for n in names)

    mx, mn, key = _ENHANCED
    if free(mx, mn):
        v17, v18 = val(mx), val(mn)
        if v17 > 0 and v18 > 0:
            a, b = take(mx), take(mn)
            emit(
                max(a.descpriority, b.descpriority),
                f"+{v18}% {_s(t, key) or 'Enhanced Damage'}",
                a,
                b,
            )
        elif v17:
            take(mx)

    phys = ("mindamage", "maxdamage", "secondary_mindamage", "secondary_maxdamage")
    if free(*phys):
        v21, v22, v23, v24 = (val(n) for n in phys)
        lo, hi = v23 or v21, v24 or v22
        both = lo > 0 and hi > 0
        if both and lo < hi:
            sds = [take(n) for n, v in zip(phys, (v21, v22, v23, v24)) if v]
            s = _s(t, "strModMinDamageRange")
            emit(
                max(sd.descpriority for sd in sds),
                _fill(s, lo, hi) if s else f"Adds {lo}-{hi} damage",
                *sds,
            )
        else:
            if v23 and v21:
                take("secondary_mindamage")
            if v24 and (v22 or both):
                take("secondary_maxdamage")

    for lo_n, hi_n, length, rng, same in _DAMAGE_PAIRS[1:]:
        if not free(lo_n, hi_n):
            continue
        vmin, vmax = val(lo_n), val(hi_n)
        if vmin > 0 and vmax > 0:
            a, b = take(lo_n), take(hi_n)
            parts, args = [a, b], ()
            if length and t.stat(length):
                frames = val(length)
                if frames:
                    parts.append(take(length))
                if lo_n.startswith(
                    "poison"
                ):  # stored per frame in 256ths, shown in total
                    vmin, vmax = (vmin * frames + 128) >> 8, (vmax * frames + 128) >> 8
                    args = (frames // 25,)
            if vmin < vmax:
                s = _s(t, rng)
                text = (
                    _fill(s, vmin, vmax, *args)
                    if s
                    else f"Adds {vmin}-{vmax} {_readable(a)}"
                )
            else:
                s = _s(t, same)
                text = _fill(s, vmax, *args) if s else f"+{vmax} {_readable(a)}"
            emit(max(a.descpriority, b.descpriority), text, *parts)
        elif vmax:
            take(hi_n)
    if t.stat("poisonlength") and val("poisonlength") and free("poisonlength"):
        take("poisonlength")


def _armory_damage_lines(t: Tables, by_name: dict, done: set, take, emit) -> None:
    """The damage lines in the armory's wording, which bug-free-eureka's parser reads (DECISIONS 38): as before
    D1039.4, plain +min/+max damage as two lines, the elements paired when both ends are there and min <= max."""
    mx, mn, key = _ENHANCED
    if (
        mx in by_name
        and mn in by_name
        and by_name[mx] == by_name[mn]
        and t.stat(mx)
        and t.stat(mn)
    ):
        a, b = take(mx), take(mn)
        text = _s(t, key) or "Enhanced Damage"
        emit(max(a.descpriority, b.descpriority), f"+{by_name[mx]}% {text}", a, b)

    for lo, hi, length, rng, same in _DAMAGE_PAIRS[1:]:
        if lo not in by_name or hi not in by_name or not t.stat(lo) or not t.stat(hi):
            continue
        if (t.stat(lo).id, None) in done:
            continue
        vmin, vmax = by_name[lo], by_name[hi]
        if vmin > vmax:  # the game only joins them into a range when min <= max
            continue
        a, b = take(lo), take(hi)
        args: tuple = ()
        parts = [a, b]
        if length:
            frames = by_name.get(length, 0)
            if t.stat(length):
                parts.append(take(length))
            if lo.startswith(
                "poison"
            ):  # poison is stored per frame (256ths), shown in total
                vmin, vmax = vmin * frames // 256, vmax * frames // 256
                args = (frames // 25,)
        if vmin == vmax:
            s = _s(t, same)
            text = _fill(s, vmin, *args) if s else f"+{vmin} {_readable(a)}"
        else:
            s = _s(t, rng)
            text = (
                _fill(s, vmin, vmax, *args)
                if s
                else f"Adds {vmin}-{vmax} {_readable(a)}"
            )
        emit(max(a.descpriority, b.descpriority), text, *parts)

    # one-hand and two-hand copies of +min/+max damage are shown once when they agree
    for prim, sec in (
        ("mindamage", "secondary_mindamage"),
        ("maxdamage", "secondary_maxdamage"),
    ):
        if sec in by_name and by_name.get(prim) == by_name[sec] and t.stat(sec):
            take(sec)


# BH's star on the stat lines a corruption or desecration gave (brain
# item-description-box-bh-stat-ranges-and-corruption-stars, D843.1): for stat 206 (desecrated) and then 360
# (corrupted) with value v, row v - 2 of BH's table lists the stats it stars, gold (4) or red (1).
_STARS = "item-description-box-bh-stat-ranges-and-corruption-stars"


def line_marks(
    t: Tables, stats: list[dict], level: int | None = None, **item
) -> list[dict | None] | None:
    """Per line of stat_lines(stats): None, or the game's colours on it: `color`, the colour index the
    line's own string gives the whole line (1 red for "Corrupted", 4 gold for "Desecrated"; brain
    game-text-colour-table; not given for white 0 or blue 3, the lines' own colours), and `stars`, the
    colours of BH's '*'s after a line a desecration (4) and/or a corruption (1) gave, in BH's order. None when no line has a mark."""
    from .gamedata.brain_values import VALUES

    rows, colours = VALUES[_STARS]["star_stats_by_roll"], VALUES[_STARS]["star_colours"]
    info = stat_line_info(t, stats, level, **item)
    starred: list[tuple[set, int]] = []
    for marker in ("206", "360"):  # BH's order: the desecrated test first
        v = sum(
            s["value"] for s in stats if s["id"] == int(marker) and not s.get("param")
        )
        if str(v) in rows:
            starred.append((set(rows[str(v)]), colours[marker]))
    out: list[dict | None] = []
    for _, ids, colour in info:
        m: dict = {}
        if colour is not None and colour not in (
            0,
            3,
        ):  # white and blue are the lines' own colours
            m["color"] = colour
        stars = [c for want, c in starred if ids & want]
        if stars:
            m["stars"] = stars
        out.append(m or None)
    return out if any(out) else None


# ---- socketed gems and runes ------------------------------------------------------
#
# A gem or rune in a socket carries no stats in the save: the game gives the item the mods
# of its Gems.txt row for the item's `gemapplytype` (0 weapon, 1 helm/armor, 2 shield),
# each a Properties.txt code turned into stats by the property's func columns. The funcs
# below follow D2MOO D2Common/src/Items/ItemMods.cpp (ITEMMODS_PropertyFunc01-24).

GEM_SLOTS = ("weapon", "helm", "shield")


def _add(t: Tables, out: list[dict], stat: str, value: int, param: int = 0) -> None:
    sd = t.stat(stat)
    if sd is None or not value:  # ITEMMODS_AddPropertyToItemStatList skips a value of 0
        return
    e = {"id": sd.id, "stat": sd.name, "value": value}
    if sd.param_bits > 0:
        e["param"] = param
    out.append(e)


def _damage(
    t: Tables,
    out: list[dict],
    d: ItemDef | None,
    is_weapon: bool,
    value: int,
    one: str,
    two: str,
    throw: bool = True,
) -> None:
    """PropertyFunc05/06: +min or +max damage goes to the one-hand stat unless the item is a
    weapon with two-hand damage only, to the two-hand stat unless it is a weapon with
    one-hand damage only, and to the throw-damage stat on non-weapons and throwing weapons
    (omitted when `throw=False` for legacy items saved without it). A value that would
    take a base damage below 0 is that damage's minus (D2Common 6FD98630, D691.6)."""
    mind, twod = (d.mindam, d.twohandmindam) if d else (0, 0)
    if one == "maxdamage" and d:
        mind, twod = d.maxdam, d.twohandmaxdam

    def floor(base: int) -> int:
        return -base if base > 0 and base + value <= 0 else value

    if not is_weapon or mind or not twod:
        _add(t, out, one, floor(mind))
    if not is_weapon or twod or not mind:
        _add(t, out, two, floor(twod))
    if throw and (
        not is_weapon
        or (
            d is not None
            and _int(t.type_row.get(d.type.strip(), {}).get("Throwable", "")) == 1
        )
    ):
        misd = (
            (d.minmisdam if one == "mindamage" else d.maxmisdam) if d is not None else 0
        )
        _add(t, out, "item_throw_" + one, floor(misd))


def property_stats(
    t: Tables,
    code: str,
    param: int,
    vmin: int,
    vmax: int,
    item: ItemDef | None = None,
    is_weapon: bool = False,
) -> list[dict]:
    """The stats a Properties.txt code gives with these par/min/max values (a range gives
    its minimum: the game rolls it with the item's seed, which is not saved for gems).
    Codes the game matches without regard to case (Gems.txt "Deep-Wounds" = "deep-wounds")."""
    row = t.properties.get(code.strip().lower())
    out: list[dict] = []
    if not row:
        return out
    lo, hi = min(vmin, vmax), max(vmin, vmax)
    prev = 0
    for i in range(1, 8):
        func = _int(row.get(f"func{i}", ""))
        stat = row.get(f"stat{i}", "").strip()
        if not func:
            continue
        if func in (1, 2, 8, 13):  # param 0: D2Common does not pass par (D691.6)
            _add(t, out, stat, lo)
            prev = lo
        elif (
            func == 21
        ):  # class skills: the param is the property's val column (the class)
            _add(t, out, stat, lo, _int(row.get(f"val{i}", "")))
            prev = lo
        elif func == 10:  # skill tab: par = class * 3 + tab, saved as tab | class << 3
            _add(t, out, stat, lo, (param % 3) | ((param // 3) << 3))
            prev = lo
        elif func == 11:  # skill on event: par = skill, min = chance, max = skill level
            _add(t, out, stat, vmin, (param << 6) | (vmax & 0x3F))
            prev = vmin
        elif func == 19:  # charges: par = skill, min = charges, max = skill level
            _add(t, out, stat, (vmin << 8) | vmin, (param << 6) | (vmax & 0x3F))
            prev = vmin
        elif func == 22:  # +level to one skill (oskill): par = skill
            _add(t, out, stat, lo, param)
            prev = lo
        elif func == 24:  # reanimate / state: value prev or lo, param = par
            _add(t, out, stat, prev if i > 1 and prev else lo, param)
            prev = prev or lo
        elif (
            func == 3
        ):  # the previous func's value again (res-all: fire, then the others)
            _add(t, out, stat, prev or lo)
            prev = prev or lo
        elif func == 5:
            _damage(t, out, item, is_weapon, lo, "mindamage", "secondary_mindamage")
            prev = lo
        elif func == 6:
            _damage(t, out, item, is_weapon, hi, "maxdamage", "secondary_maxdamage")
            prev = hi
        elif func == 7:  # +% damage: both percent stats
            _add(t, out, "item_maxdamage_percent", lo)
            _add(t, out, "item_mindamage_percent", lo)
            prev = lo
        elif func == 15:
            if stat == "mindamage":
                _damage(t, out, item, is_weapon, lo, "mindamage", "secondary_mindamage")
            else:
                _add(t, out, stat, lo)
            prev = lo
        elif func == 16:
            if stat == "maxdamage":
                _damage(t, out, item, is_weapon, hi, "maxdamage", "secondary_maxdamage")
            else:
                _add(t, out, stat, hi)
            prev = hi
        elif func == 17:  # the length of an elemental damage: the par column
            _add(t, out, stat, param or lo)
            prev = param or lo
        elif func == 20:
            _add(t, out, "item_indesctructible", 1)
    return out


def gem_stats(
    t: Tables,
    gem_code: str,
    apply_type: int,
    item: ItemDef | None = None,
    is_weapon: bool = False,
) -> list[dict]:
    """Stats a socketed gem/rune `gem_code` gives an item whose gemapplytype is `apply_type`;
    [] when the code is not in Gems.txt (a jewel keeps its own saved stats)."""
    row = t.gems.get(gem_code.strip())
    if not row or not 0 <= apply_type < len(GEM_SLOTS):
        return []
    slot = GEM_SLOTS[apply_type]
    out: list[dict] = []
    for i in (1, 2, 3):
        code = row.get(f"{slot}Mod{i}Code", "").strip()
        if code:
            out += property_stats(
                t,
                code,
                _int(row.get(f"{slot}Mod{i}Param", "")),
                _int(row.get(f"{slot}Mod{i}Min", "")),
                _int(row.get(f"{slot}Mod{i}Max", "")),
                item,
                is_weapon,
            )
    return out
