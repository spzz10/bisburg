"""Item lookups: uniques, set items, runewords and bases, and whole sets, with roll ranges.

Everything comes from the installed build's tables: UniqueItems.txt and SetItems.txt (row ids as
pd2save.tables numbers them, which is what saves use), Runes.txt, Sets.txt, Armor/Weapons/Misc.txt
and ItemTypes.txt. A property (code, param, min, max) becomes stats through its Properties.txt
funcs, as the game's D2MOO D2Common/src/Items/ItemMods.cpp (ITEMMODS_PropertyFuncNN) does, and
stats become lines through pd2save.tooltip (the game's line order and descfuncs). A range is shown
by rendering the property at its minimum and at its maximum roll and merging the numbers that
differ: "+(20-30)% Enhanced Damage". A property the funcs here cannot turn into stats still gives a
readable line and is counted in `unrendered`; stats the game shows no line for are named in
`not_shown`.

Pure: works on a loaded Tables (t.extra for Sets.txt and the raw base rows) and opens nothing else.
"""

from __future__ import annotations

import json
import re

from .. import forge
from ..sheet import _ratio
from ..tables import CLASSES, ItemDef, Tables
from ..tooltip import (
    _DAMAGE_PAIRS,
    GEM_SLOTS,
    clean,
    gem_stats,
    property_stats,
    stat_lines,
)
from .common import MAX_RESULTS, best_matches, norm, num, text

KINDS = ("unique", "set", "runeword", "base")
# Funcs tooltip.property_stats ports from D2MOO ItemMods.cpp; it is used here for the damage
# funcs, the rest go through _own_stats, which also gives func 21 its stat param from the
# Properties.txt val column (PropertyFunc21 passes nLayer = val: "sor" is val 1 = Sorceress).
_PS_FUNCS = {1, 2, 3, 5, 6, 7, 8, 15, 16, 17, 20}
_DMG_FUNCS = {5, 6, 7, 15, 16, 17}
# Funcs that roll min..max (ITEMMODS_PropertyFunc01/02/05/06/07/08/13/17/21/22/24/10); 15/16 use
# min and max as the two ends of a damage range instead (PropertyFunc15/16: nMin, nMax).
_FIXED_ENDS = {15, 16}
# Gems.txt mod sets by gemapplytype (tooltip.GEM_SLOTS: weapon, helm = helms and body armor, shield).
_SLOT_LABEL = {"weapon": "weapon", "helm": "armor or helm", "shield": "shield"}
_NUM = re.compile(r"\d+(?:\.\d+)?")
_SIZE_SOFT = 6000  # keep a typical answer well under the chat's 12,000-character cut


# ---- parameters and skills ---------------------------------------------------------------


def _skill_ids(t: Tables) -> dict[str, int]:
    return {
        r.get("skill", "").strip().lower(): sid
        for sid, r in t.skills.items()
        if r.get("skill", "").strip()
    }


def _param(t: Tables, raw: str, skills: dict[str, int]) -> int | None:
    """A par column as the game links it (D2MOO DataTbls/ItemsTbls.cpp DATATBLS_ItemParamLinker):
    a number (atoi), else a Skills.txt `skill` name, else a MonType.txt `type`, else a States.txt
    `state`; None when none matches. Names match without regard to case (UniqueItems' Bladebone has
    "teeth" for Skills.txt's "Teeth")."""
    s = (raw or "").strip()
    if not s:
        return 0
    if s[0] == "-" or s[0].isdigit():
        m = re.match(r"-?\d+", s)
        return int(m.group(0)) if m else 0
    low = s.lower()
    if low in skills:
        return skills[low]
    for i, r in enumerate(t.montypes):
        if r.get("type", "").strip().lower() == low:
            return i
    for i, r in enumerate(t.extra("States.txt")):
        if r.get("state", "").strip().lower() == low:
            return i
    return None


def _skill_name(t: Tables, sid: int) -> str:
    return clean(t.skill_name(sid))


def _skill_level_by_ilvl(t: Tables, sid: int, lvl_col: int, ilvl: int) -> int:
    """Skill level of an event/charged skill whose level column is 0 or negative: from the item
    level, as ITEMMODS_PropertyFunc11/19 (D2MOO ItemMods.cpp) compute it."""
    r = t.skills.get(sid) or {}
    req = num(r.get("reqlevel", ""))
    if lvl_col == 0:
        mx = num(r.get("maxlvl", "")) or 20
        return max(1, min(int((ilvl - req) / 4) + 1, mx))
    div = max(1, -int(max(99 - req, 1) / lvl_col))
    return max(1, int((ilvl - req) / div))


def _stuff(t: Tables) -> int:
    """Bits of a skill stat's param that hold the level (ItemStatCost.txt first row `stuff`; D2MOO
    DATATBLS_LoadItemStatCostTxt falls back to 6 outside 1-8)."""
    rows = t.extra("ItemStatCost.txt")
    v = num(rows[0].get("stuff", "")) if rows else 0
    return v if 1 <= v <= 8 else 6


# ---- property -> stats ---------------------------------------------------------------------


class _Ctx:
    """What a property needs besides its own columns."""

    def __init__(self, t: Tables, item: ItemDef | None = None, ilvl: int | None = None):
        self.t = t
        self.item = item
        self.is_weapon = bool(item) and t.is_type(item.code, "weap")
        self.ilvl = ilvl
        self.skills = _skill_ids(t)
        self.stuff = _stuff(t)


def _add(t: Tables, out: list[dict], stat: str, value: int, param: int = 0) -> None:
    sd = t.stat(stat)
    if sd is None or not value:  # ITEMMODS_AddPropertyToItemStatList skips a value of 0
        return
    e = {"id": sd.id, "stat": sd.name, "value": value}
    if sd.param_bits > 0:
        e["param"] = param
    out.append(e)


def _funcs(row: dict) -> list[tuple[int, str, int]]:
    return [
        (
            num(row.get(f"func{i}", "")),
            row.get(f"stat{i}", "").strip(),
            num(row.get(f"val{i}", "")),
        )
        for i in range(1, 8)
        if num(row.get(f"func{i}", ""))
    ]


def _own_stats(
    c: _Ctx, funcs, par: int, v: int, mn: int, mx: int, notes: list[str]
) -> list[dict] | None:
    """Stats of a property whose funcs tooltip.property_stats does not cover, at roll `v`; None when
    one of its funcs is not ported here."""
    t, out, prev = c.t, [], 0
    mask = (1 << c.stuff) - 1
    for func, stat, val in funcs:
        if func in (1, 2, 8, 13):  # PropertyFunc01/02/08/13: the rolled value, param 0
            _add(t, out, stat, v)
            prev = v
        elif func == 21:  # PropertyFunc21: the rolled value, param = val column
            _add(t, out, stat, v, val)
            prev = v
        elif func == 3:  # the previous func's value again
            _add(t, out, stat, prev or v)
        elif func in (22, 24):  # PropertyFunc22/24: rolled value, param = par
            _add(t, out, stat, v, par)
            prev = v
        elif func == 10:  # PropertyFunc10: skill tab; stat param = tab | class << 3
            # (D2MOO writes nLayer % 3 + 8 * nLayer / 3; tooltip descfunc 14 reads tab = p & 7,
            # class = p >> 3, so the class part is par // 3)
            _add(t, out, stat, v, par % 3 + 8 * (par // 3))
            prev = v
        elif func in (11, 19):  # skill on event / charged skill (PropertyFunc11/19)
            if par not in t.skills:
                return None
            lvl = mx
            if mx <= 0:
                if c.ilvl is None:
                    return None
                lvl = _skill_level_by_ilvl(t, par, mx, c.ilvl)
                notes.append(
                    f"{_skill_name(t, par)}: skill level grows with item level "
                    f"(shown at {c.ilvl}, the lowest)"
                )
            p = (lvl & mask) + (par << c.stuff)
            if func == 11:
                _add(t, out, stat, mn if mn > 0 else 5, p)
            else:
                ch = mn
                if ch < 0:
                    ch = lvl * -ch // 8 - ch
                ch = 5 if mn == 0 else max(1, min(ch, 255))
                _add(t, out, stat, (ch << 8) + ch, p)  # full charges
            prev = v
        elif func == 14:  # PropertyFunc14: sockets, capped by the base
            n = v if v > 0 else par
            cap = _max_sockets(t, c.item, c.ilvl) if c.item else None
            n = max(1, n if cap is None else min(n, cap))
            _add(t, out, "item_numsockets", n)
            prev = n
        elif func == 20:
            _add(t, out, "item_indesctructible", 1)
        else:
            return None
    return out


def _generic(
    t: Tables, code: str, row: dict | None, par_raw: str, mn: int, mx: int
) -> str:
    """A readable line for a property no func here turns into stats."""
    stat = ""
    if row:
        for _f, s, _v in _funcs(row):
            if s:
                stat = s
                break
    sd = t.stat(stat) if stat else None
    what = (
        (text(t, sd.descstrpos) if sd and sd.descstrpos else "")
        or stat.replace("_", " ")
        or code
    )
    rng = f"{mn}" if mn == mx else f"{min(mn, mx)}-{max(mn, mx)}"
    par = f" [{par_raw.strip()}]" if (par_raw or "").strip() else ""
    return clean(f"{what}{par} {rng} ({code})")


# Length stats the tooltip shows inside a cold/poison damage line (tooltip._DAMAGE_PAIRS).
_LENGTHS = {p[2] for p in _DAMAGE_PAIRS if p[2]}


def _shows(t: Tables, stat: str) -> bool:
    sd = t.stat(stat) if stat else None
    return bool(sd and sd.descfunc)


class _Rendered:
    def __init__(self):
        self.lo: list[dict] = []
        self.hi: list[dict] = []
        self.groups: list[
            tuple[list[dict], list[dict]]
        ] = []  # per property, for the fallback
        self.text: list[str] = []
        self.unrendered: list[str] = []
        self.not_shown: list[str] = []
        self.notes: list[str] = []


def _random_skill_line(t: Tables, par: int, mn: int, mx: int) -> str:
    """PropertyFunc12: one skill rolled from Skills.txt ids min..max, at level par."""
    lo, hi = sorted((mn, mx))
    names = [_skill_name(t, s) for s in range(lo, hi + 1) if s in t.skills]
    shown = ", ".join(names[:6]) + (
        f" (+{len(names) - 6} more)" if len(names) > 6 else ""
    )
    return f"+{par} to one random skill of: {shown}"


def _random_class_line(val: int, mn: int, mx: int) -> str:
    """PropertyFunc36: stat param = a class rolled min..max, value = the func's val column."""
    lo, hi = sorted((mn, mx))
    names = [CLASSES[i] for i in range(lo, hi + 1) if 0 <= i < len(CLASSES)]
    return f"+{val} to the skills of one random class: {', '.join(names) or f'class #{lo}-{hi}'}"


def _sorc_random_skill_line(t: Tables, par: int, mn: int, mx: int) -> str:
    """PD2's func 25 (Ormus' Robes): +par to one of 20 Sorceress skills (forge.SORC_RANDOM_SKILLS) and a
    chance to cast it when casting, at the chance (min) and level (max) the skill sets
    (forge.sorc_random_skill_ctc: 67% of the chance with a cooldown, a lower level the later it is learnt)."""
    head = (
        f"+{par} to one random Sorceress skill" if par else "One random Sorceress skill"
    )
    each = []
    for sid in forge.SORC_RANDOM_SKILLS:
        chance, lvl = forge.sorc_random_skill_ctc(t, sid, mn, mx)
        name = (_skill_name(t, sid) if sid in t.skills else "") or f"Skill {sid}"
        each.append(f"{name} ({chance}% level {lvl})" if chance else name)
    return f"{head}, with a chance to cast it when casting a skill: {', '.join(each)}"


def _render_props(c: _Ctx, props: list[tuple[str, str, int, int]]) -> _Rendered:
    t, R = c.t, _Rendered()
    for code, par_raw, mn, mx in props:
        row = t.properties.get(code.lower())
        par = _param(t, par_raw, c.skills)
        funcs = _funcs(row) if row else []
        fset = {f for f, _s, _v in funcs}
        if (
            not row
        ):  # the game links props by name; one Properties.txt lacks gives nothing
            R.not_shown.append(code)
            continue
        if not funcs or (par is None and not any(_shows(t, s) for _f, s, _v in funcs)):
            R.not_shown.append(code)  # no func, or only stats without a tooltip line
            continue
        if par is None:
            R.text.append(_generic(t, code, row, par_raw, mn, mx))
            R.unrendered.append(code)
            continue
        lo, hi = min(mn, mx), max(mn, mx)
        if fset == {12}:
            R.text.append(_random_skill_line(t, par, mn, mx))
            continue
        if fset == {36}:
            R.text.append(_random_class_line(funcs[0][2], mn, mx))
            continue
        if fset == {25}:
            R.text.append(_sorc_random_skill_line(t, par, mn, mx))
            continue
        if fset == {23}:  # PropertyFunc23: makes the item ethereal
            R.text.append("Ethereal")
            continue
        if fset <= _PS_FUNCS and fset & _DMG_FUNCS:
            if fset & _FIXED_ENDS:
                a = property_stats(t, code, par, mn, mx, c.item, c.is_weapon)
                b = a
            else:
                a = property_stats(t, code, par, lo, lo, c.item, c.is_weapon)
                b = property_stats(t, code, par, hi, hi, c.item, c.is_weapon)
        else:
            a = _own_stats(c, funcs, par, lo, mn, mx, R.notes)
            b = (
                _own_stats(c, funcs, par, hi, mn, mx, R.notes)
                if a is not None
                else None
            )
        if a is None or b is None:
            R.text.append(_generic(t, code, row, par_raw, mn, mx))
            R.unrendered.append(code)
            continue
        if fset == {14}:  # item_numsockets has no tooltip line of its own (descfunc 0)
            n = sorted({s["value"] for s in a + b if s["stat"] == "item_numsockets"})
            R.text.append(
                f"Socketed ({n[0] if len(n) == 1 else f'{n[0]}-{n[-1]}'})"
                if n
                else "Socketed"
            )
            continue
        if not any(
            _shows(t, s["stat"])
            or s["stat"] in _LENGTHS
            or s["stat"] == "maxdurability"
            for s in a + b
        ):  # (durability is in base_stats)
            R.not_shown.append(code)
        R.lo += a
        R.hi += b
        R.groups.append((a, b))
    R.notes = list(dict.fromkeys(R.notes))
    return R


# ---- ranges ---------------------------------------------------------------------------------


def _merge_one(a: str, b: str) -> str | None:
    """Two renderings of one line at the low and high roll as one line with (lo-hi) where the
    numbers differ; None when their words differ."""
    if a == b:
        return a
    pa, pb = _NUM.split(a), _NUM.split(b)
    if pa != pb:
        return None
    out = [pa[0]]
    for i, (x, y) in enumerate(zip(_NUM.findall(a), _NUM.findall(b))):
        if x == y:
            out.append(x)
        else:
            lo, hi = sorted((x, y), key=float)
            out.append(f"({lo}-{hi})")
        out.append(pa[i + 1])
    return "".join(out)


def _merge(lo: list[str], hi: list[str]) -> list[str] | None:
    if len(lo) != len(hi):
        return None
    out = []
    for a, b in zip(lo, hi):
        m = _merge_one(a, b)
        if m is None:
            return None
        out.append(m)
    return out


def _range_lines(t: Tables, R: _Rendered) -> list[str]:
    """All of an item's stats rendered together (the game sums and pairs stats across properties:
    "Adds 3-5 damage", "All Resistances +10"); when the low and high renderings do not line up,
    each property is rendered on its own, in the game's priority order."""
    # keep_zero: a range's low end of 0 is drawn as "(0-5)", not left out (D1191.2)
    lines = _merge(
        stat_lines(t, R.lo, keep_zero=True), stat_lines(t, R.hi, keep_zero=True)
    )
    if lines is None:
        parts = []
        for k, (a, b) in enumerate(R.groups):
            la, lb = stat_lines(t, a, keep_zero=True), stat_lines(t, b, keep_zero=True)
            m = _merge(la, lb)
            if m is None:
                m = [f"{x} (rolls from 0)" for x in lb] if not la else lb
            pri = max(
                (t.stat(s["id"]).descpriority for s in a + b if t.stat(s["id"])),
                default=0,
            )
            parts += [(-pri, k, x) for x in m]
        lines = [x for _p, _k, x in sorted(parts)]
    return lines + R.text


def _props(
    row: dict, cols: list[tuple[str, str, str, str]]
) -> list[tuple[str, str, int, int]]:
    out = []
    for c, p, a, b in cols:
        code = row.get(c, "").strip()
        if code:
            out.append((code, row.get(p, ""), num(row.get(a, "")), num(row.get(b, ""))))
    return out


def _block(t: Tables, c: _Ctx, props) -> tuple[dict, _Rendered]:
    R = _render_props(c, props)
    d: dict = {"lines": _range_lines(t, R)}
    if R.unrendered:
        d["unrendered"] = len(R.unrendered)
    if R.not_shown:
        d["not_shown"] = R.not_shown
    if R.notes:
        d["notes"] = R.notes
    return d, R


# ---- bases ----------------------------------------------------------------------------------


def _raw_base(t: Tables, code: str) -> dict:
    """The base's own row in Armor/Weapons/Misc.txt (the first one with the code, as load_tables)."""
    d = t.item(code)
    if d is None:
        return {}
    fname = {"armor": "Armor.txt", "weapon": "Weapons.txt", "misc": "Misc.txt"}[d.kind]
    for r in t.extra(fname):
        if r.get("code", "").strip() == code:
            return r
    return {}


def _type_name(t: Tables, ty: str) -> str:
    r = t.type_row.get((ty or "").strip())
    return (r.get("ItemType", "").strip() if r else "") or (ty or "").strip()


def _tier(raw: dict, code: str) -> str | None:
    for col, name in (
        ("normcode", "normal"),
        ("ubercode", "exceptional"),
        ("ultracode", "elite"),
    ):
        if raw.get(col, "").strip() == code:
            return name
    return None


def _max_sockets(t: Tables, d: ItemDef | None, ilvl: int | None) -> int | None:
    """D2MOO D2Common Items.cpp ITEMS_GetMaxSockets: the base's first type's MaxSock1 (item level
    up to 25), MaxSock25 (26-40) or MaxSock40 (41 and up), never more than the base's gemsockets;
    PropertyFunc14 also caps it at the base's width x height."""
    if d is None:
        return None
    r = t.type_row.get(d.type.strip())
    if not r:
        return None
    lvl = max(1, ilvl or 1)
    col = "MaxSock1" if lvl <= 25 else ("MaxSock25" if lvl <= 40 else "MaxSock40")
    return min(num(r.get(col, "")), d.gemsockets, d.width * d.height)


def _base_ref(t: Tables, code: str) -> dict:
    d = t.item(code)
    raw = _raw_base(t, code)
    out = {"name": clean(t.item_name(code)), "code": code}
    if d:
        out["type"] = _type_name(t, d.type)
        tier = _tier(raw, code)
        if tier:
            out["tier"] = tier
    return out


def _damage(d: ItemDef) -> dict:
    dmg = {}
    if d.maxdam:
        dmg["one_hand"] = [d.mindam, d.maxdam]
    if d.twohandmaxdam:
        dmg["two_hand"] = [d.twohandmindam, d.twohandmaxdam]
    if d.maxmisdam:
        dmg["throw"] = [d.minmisdam, d.maxmisdam]
    return dmg


def _base(t: Tables, code: str) -> dict:
    d = t.item(code)
    raw = _raw_base(t, code)
    out: dict = {
        "kind": "base",
        "name": clean(t.item_name(code)),
        "code": code,
        "item_kind": d.kind,
        "type": _type_name(t, d.type),
    }
    if d.type2.strip():
        out["type2"] = _type_name(t, d.type2)
    tier = _tier(raw, code) if d.kind != "misc" else None
    if tier:
        out["tier"] = tier
    out["qlvl"] = num(raw.get("level", ""))
    out["req_level"] = d.levelreq
    if d.reqstr:
        out["req_str"] = d.reqstr
    if d.reqdex:
        out["req_dex"] = d.reqdex
    if d.maxac:
        out["defense"] = [d.minac, d.maxac]
    if num(raw.get("block", "")):
        out["block"] = num(raw.get("block", ""))
    dmg = _damage(d) if d.kind == "weapon" else {}
    if dmg:
        out["damage"] = dmg
    if d.kind == "weapon":
        out["speed"] = num(raw.get("speed", ""))
        if num(raw.get("2handed", "")):
            out["two_handed"] = True
        if num(raw.get("1or2handed", "")):
            out["one_or_two_handed"] = True
        for col, key in (("StrBonus", "str_bonus"), ("DexBonus", "dex_bonus")):
            if num(raw.get(col, "")):
                out[key] = num(raw.get(col, ""))
    elif num(raw.get("speed", "")):
        out["speed"] = num(raw.get("speed", ""))
    if d.kind != "misc" and d.nodurability:
        out["durability"] = None
    elif d.durability:
        out["durability"] = d.durability
    if d.kind != "misc" or d.gemsockets:
        out["sockets"] = {
            "max": _max_sockets(t, d, 99) or 0,
            "gemsockets": d.gemsockets,
            "by_ilvl": {
                "1-25": _max_sockets(t, d, 1),
                "26-40": _max_sockets(t, d, 26),
                "41+": _max_sockets(t, d, 41),
            },
        }
    fam = {}
    for col, tier_name in (
        ("normcode", "normal"),
        ("ubercode", "exceptional"),
        ("ultracode", "elite"),
    ):
        c2 = raw.get(col, "").strip()
        if c2 and t.item(c2):
            fam[tier_name] = f"{clean(t.item_name(c2))} ({c2})"
    if len(fam) > 1:
        out["family"] = fam
    if raw.get("spawnable", "").strip() == "0":
        out["spawnable"] = False
    if (
        code in t.gems
    ):  # a gem or rune: what it gives in a socket (Gems.txt, DECISIONS 33)
        gl = {
            _SLOT_LABEL[s]: stat_lines(t, gem_stats(t, code, i))
            for i, s in enumerate(GEM_SLOTS)
        }
        out["socketed_gives"] = {k: v for k, v in gl.items() if v}
    return out


def _op13(t: Tables) -> dict[str, list[str]]:
    """Percent stats of ItemStatCost op 13 and the stats they raise ("op stat1-3"): the game adds
    base value * percent / 100 to each (item_armor_percent -> armorclass)."""
    out: dict[str, list[str]] = {}
    for r in t.extra("ItemStatCost.txt"):
        if num(r.get("op", "")) == 13:
            out[r.get("Stat", "").strip()] = [
                r.get(f"op stat{i}", "").strip()
                for i in (1, 2, 3)
                if r.get(f"op stat{i}", "").strip()
            ]
    return out


def _final_stats(t: Tables, d: ItemDef | None, R: _Rendered) -> dict:
    """Defense, damage, durability and strength/dexterity requirements of a unique or set item at
    its low and high rolls.

    A stat's total is its base value + the flat stats + base * percent / 100 (truncated toward zero,
    DATATBLS_ApplyRatio) for every ItemStatCost
    op-13 percent stat that names it. Defense: an armor whose properties add defense or +% defense
    gets the base's maxac + 1 as its base defense (D2MOO ItemMods.cpp sub_6FD92CF0, run by
    PropertyFunc01/02); otherwise it rolls minac-maxac. Requirements: base + base * req% / 100 (as
    pd2save.items requirements, D2Common 6FD76DB0). Per-level stats and ethereal are
    left out."""
    if d is None:
        return {}
    op13 = _op13(t)

    def total(stats, name, base=0):
        v = base + sum(s["value"] for s in stats if s["stat"] == name)
        pct = sum(s["value"] for s in stats if name in op13.get(s["stat"], ()))
        return v + _ratio(base, pct, 100)

    def touched(stats, name):
        return any(s["stat"] == name or name in op13.get(s["stat"], ()) for s in stats)

    def ends(vals):
        return vals[0] if vals[0] == vals[1] else sorted(vals)

    out: dict = {}
    if d.maxac:
        if touched(R.lo + R.hi, "armorclass"):
            out["defense"] = ends(
                [total(st, "armorclass", d.maxac + 1) for st in (R.lo, R.hi)]
            )
        else:
            out["defense"] = [d.minac, d.maxac]
            out["defense_note"] = "base defense rolls in this range"
    if d.kind == "weapon":
        dmg = {}
        for key, lo_s, hi_s, a, b in (
            ("one_hand", "mindamage", "maxdamage", d.mindam, d.maxdam),
            (
                "two_hand",
                "secondary_mindamage",
                "secondary_maxdamage",
                d.twohandmindam,
                d.twohandmaxdam,
            ),
        ):
            if b:
                rolls = []
                for st in (R.lo, R.hi):
                    mn = total(st, lo_s, a)
                    rolls.append([mn, max(total(st, hi_s, b), mn)])
                dmg[key] = (
                    rolls[0]
                    if rolls[0] == rolls[1]
                    else {"low_roll": rolls[0], "high_roll": rolls[1]}
                )
        if dmg:
            out["damage"] = dmg
        out["speed"] = num(_raw_base(t, d.code).get("speed", ""))
    req = {}
    for key, base in (("str", d.reqstr), ("dex", d.reqdex)):
        if base:
            req[key] = ends(
                [
                    base
                    + _ratio(
                        base,
                        sum(s["value"] for s in st if s["stat"] == "item_req_percent"),
                        100,
                    )
                    for st in (R.lo, R.hi)
                ]
            )
    if req:
        out["req"] = req
    if d.nodurability:
        out["durability"] = None
    elif d.durability:
        out["durability"] = ends(
            [total(st, "maxdurability", d.durability) for st in (R.lo, R.hi)]
        )
    return out


# ---- uniques, set items, runewords ----------------------------------------------------------

_U_COLS = [(f"prop{i}", f"par{i}", f"min{i}", f"max{i}") for i in range(1, 13)]
_S_COLS = [(f"prop{i}", f"par{i}", f"min{i}", f"max{i}") for i in range(1, 10)]
RW_COLS = [
    (f"T1Code{i}", f"T1Param{i}", f"T1Min{i}", f"T1Max{i}") for i in range(1, 8)
]  # Runes.txt


def set_partial_cols(n: int) -> list[tuple[str, str, str, str]]:
    """Sets.txt's partial bonus pair that comes on with `n` items worn (PCode2a..PCode5b)."""
    return [
        (f"PCode{n}{x}", f"PParam{n}{x}", f"PMin{n}{x}", f"PMax{n}{x}") for x in "ab"
    ]


SET_FULL_COLS = [
    (f"FCode{i}", f"FParam{i}", f"FMin{i}", f"FMax{i}") for i in range(1, 9)
]  # Sets.txt, every item


# ---- the level the game checks (D1096.3, D1099.1) -------------------------------------------

SKILL_REQ_STATS = ("item_nonclassskill", "item_singleskill")  # ItemStatCost 97 and 107


def skill_req_level(t: Tables, stats: list[dict]) -> tuple[int, int | None]:
    """The highest Skills.txt reqlevel of the skills `stats` (rendered stat dicts) give one point or more of by their
    item_nonclassskill (97) and item_singleskill (107) stats, and that skill's id: D2Common's item level requirement
    counts them after the quality case (6FD76190, from 6FD764E2; brain crafted-item-level-requirement-no-bonus)."""
    ids = {sd.id for sd in (t.stat(n) for n in SKILL_REQ_STATS) if sd is not None}
    best, skill = 0, None
    for s in stats:
        p = s.get("param")
        if (
            s.get("id") in ids
            and isinstance(p, int)
            and s.get("value", 0) > 0
            and p in t.skills
        ):
            lv = num(t.skills[p].get("reqlevel", ""))
            if lv > best:
                best, skill = lv, p
    return best, skill


def _req_level(
    t: Tables, table_level: int, d: ItemDef | None, lvl: int | None, props: list
) -> dict:
    """{"req_level": the level the game checks} for an item of `table_level` (the table's level with the base's,
    or the runes'), raised by the skills its `props` give (skill_req_level); a raised one keeps the table's level
    in "table_req_level" and names the skill in "req_level_skill" (D1099.1). Only the properties that set a skill
    stat are rendered, so the drop finder's index can ask it of every item cheaply."""
    out: dict = {"req_level": table_level}
    names = set(SKILL_REQ_STATS)
    mine = [
        p
        for p in props
        if any(
            st in names for _f, st, _v in _funcs(t.properties.get(p[0].lower()) or {})
        )
    ]
    if mine:
        lv, skill = skill_req_level(t, _render_props(_Ctx(t, d, lvl), mine).hi)
        if lv > table_level:
            out.update(
                req_level=lv,
                table_req_level=table_level,
                req_level_skill=_skill_name(t, skill),
            )
    return out


def req_level(t: Tables, kind: str, idx: int) -> dict:
    """The level the game checks of UniqueItems (`kind` "unique"), SetItems ("set") or Runes.txt ("runeword") row
    `idx`, as _req_level gives it; a runeword's is its runes' and skills' (its base's levelreq is the base's own)."""
    if kind == "runeword":
        r = t.runes[idx]
        runes = [x for x in (r.get(f"Rune{i}", "").strip() for i in range(1, 7)) if x]
        return _req_level(
            t,
            max((t.item(x).levelreq for x in runes if t.item(x)), default=0),
            None,
            None,
            _props(r, RW_COLS),
        )
    r = t.uniques[idx] if kind == "unique" else t.sets[idx]
    code = r.get("code" if kind == "unique" else "item", "").strip()
    d = t.item(code)
    props = _props(r, _U_COLS) if kind == "unique" else _set_own_props(r)
    return _req_level(
        t,
        max(num(r.get("lvl req", "")), d.levelreq if d else 0),
        d,
        num(r.get("lvl", "")),
        props,
    )


def _set_own_props(r: dict) -> list:
    """A set item's own properties and the partial bonuses its add func 0 adds like them (_set_item)."""
    out = _props(r, _S_COLS)
    if num(r.get("add func", "")) == 0:
        for n in range(1, 6):
            out += _props(
                r,
                [
                    (f"aprop{n}{x}", f"apar{n}{x}", f"amin{n}{x}", f"amax{n}{x}")
                    for x in "ab"
                ],
            )
    return out


def _unique(t: Tables, idx: int, keep: dict | None = None) -> dict:
    """`keep`: given, gets the rendered properties ("own": the _Rendered, for the stat search, D992.1)."""
    r = t.uniques[idx]
    code = r.get("code", "").strip()
    d = t.item(code)
    lvl = num(r.get("lvl", ""))
    c = _Ctx(t, d, lvl)
    out: dict = {
        "kind": "unique",
        "name": text(t, r.get("index", "")),
        "id": idx,
        "base": _base_ref(t, code),
        "item_level": lvl,
        **req_level(t, "unique", idx),
        "enabled": num(r.get("enabled", "")) == 1,
    }
    if num(r.get("ladder", "")):
        out["ladder_only"] = True
    if num(r.get("carry1", "")):
        out["carry_one"] = True
    blk, R = _block(t, c, _props(r, _U_COLS))
    out.update(blk)
    out["base_stats"] = _final_stats(t, d, R)
    if keep is not None:
        keep["own"] = R
    return out


def _sets_rows(t: Tables) -> list[dict]:
    return [
        r
        for r in t.extra("Sets.txt")
        if r.get("index", "").strip() and r.get("index") != "Expansion"
    ]


def _set_members(t: Tables, key: str) -> list[int]:
    """SetItems rows of a set in file order; the game links at most 6 (D2MOO ItemsTbls.cpp
    DATATBLS_LoadSets_SetItemsTxt), and their order is each item's place in the set."""
    return [
        i
        for i, r in enumerate(t.sets)
        if r.get("set", "").strip() == key and r.get("item", "").strip()
    ][:6]


def _set_name(t: Tables, key: str) -> str:
    for r in _sets_rows(t):
        if r.get("index", "").strip() == key:
            return text(t, r.get("name", "")) or key
    return key


def _set_item(t: Tables, idx: int, keep: dict | None = None) -> dict:
    """`keep`: given, gets the rendered properties ("own") and each partial bonus with its own ("bonuses": [(bonus,
    _Rendered)]), for the stat search (D992.1)."""
    r = t.sets[idx]
    code = r.get("item", "").strip()
    d = t.item(code)
    lvl = num(r.get("lvl", ""))
    c = _Ctx(t, d, lvl)
    key = r.get("set", "").strip()
    out: dict = {
        "kind": "set",
        "name": text(t, r.get("index", "")),
        "id": idx,
        "set": _set_name(t, key),
        "base": _base_ref(t, code),
        "item_level": lvl,
        **req_level(t, "set", idx),
    }
    blk, R = _block(t, c, _props(r, _S_COLS))
    out.update(blk)
    out["base_stats"] = _final_stats(t, d, R)
    # Partial bonuses aprop1a/b..aprop5a/b (D2MOO ItemMods.cpp PROPMODE_SET and Items.cpp
    # sub_6FDA4380): add func 2 turns pair n on with n + 1 items of the set worn; add func 1
    # with one particular other item (pair n = the n-th other item in set order); add func 0
    # adds them like the item's own properties.
    func = num(r.get("add func", ""))
    others = [i for i in _set_members(t, key) if i != idx]
    bonuses, kept = [], []
    for n in range(1, 6):
        props = _props(
            r,
            [
                (f"aprop{n}{x}", f"apar{n}{x}", f"amin{n}{x}", f"amax{n}{x}")
                for x in "ab"
            ],
        )
        if not props:
            continue
        b, bR = _block(t, c, props)
        if func == 2:
            b = {"items_worn": n + 1, **b}
        elif func == 1:
            b = {
                "with": text(t, t.sets[others[n - 1]].get("index", ""))
                if n - 1 < len(others)
                else f"set item #{n}",
                **b,
            }
        else:
            b = {"always": True, **b}
        bonuses.append(b)
        kept.append((b, bR))
    if bonuses:
        out["set_bonuses"] = bonuses
    if keep is not None:
        keep["own"], keep["bonuses"] = R, kept
    return out


def _rw_name(t: Tables, r: dict) -> str:
    return (
        text(t, r.get("Name", ""))
        if r.get("Name", "").strip() in t.strings
        else clean(r.get("Rune Name", "").strip() or r.get("Name", ""))
    )


def _rw_slots(t: Tables, allowed: list[str], excluded: list[str]) -> list[int]:
    """The gemapplytypes of the socketable bases the runeword can be made in."""
    seen = set()
    for code, d in t.items.items():
        if (
            d.gemsockets
            and any(t.is_type(code, a) for a in allowed)
            and not any(t.is_type(code, e) for e in excluded)
        ):
            seen.add(d.gemapplytype)
    return sorted(s for s in seen if 0 <= s < len(GEM_SLOTS))


def _runeword(t: Tables, idx: int) -> dict:
    r = t.runes[idx]
    runes = [r.get(f"Rune{i}", "").strip() for i in range(1, 7)]
    runes = [x for x in runes if x]
    allowed = [r.get(f"itype{i}", "").strip() for i in range(1, 7)]
    allowed = [x for x in allowed if x]
    excluded = [r.get(f"etype{i}", "").strip() for i in range(1, 4)]
    excluded = [x for x in excluded if x]
    c = _Ctx(t, None, None)
    out: dict = {
        "kind": "runeword",
        "name": _rw_name(t, r),
        "key": r.get("Name", "").strip(),
        "runes": [clean(t.item_name(x)) for x in runes],
        "rune_codes": runes,
        "sockets": len(runes),
        "allowed": [_type_name(t, x) for x in allowed],
    }
    if excluded:
        out["excluded"] = [_type_name(t, x) for x in excluded]
    out.update(req_level(t, "runeword", idx))
    out["complete"] = num(r.get("complete", "")) == 1
    blk, _R = _block(t, c, _props(r, RW_COLS))
    out.update(blk)
    gives = {}
    for slot in _rw_slots(t, allowed, excluded):
        stats = [s for x in runes for s in gem_stats(t, x, slot)]
        gives[_SLOT_LABEL[GEM_SLOTS[slot]]] = stat_lines(t, stats)
    if gives:
        out["rune_bonuses"] = gives
        out["rune_bonuses_note"] = (
            "the socketed runes also add these (Gems.txt), by the base's kind"
        )
    return out


# ---- search ---------------------------------------------------------------------------------


def _candidates(t: Tables, kind: str | None) -> list[tuple[str, int | str, tuple]]:
    out: list[tuple[str, int | str, tuple]] = []
    if kind in (None, "unique"):
        for i, r in enumerate(t.uniques):
            if r.get("code", "").strip():
                out.append(
                    ("unique", i, (text(t, r.get("index", "")), r.get("index", "")))
                )
    if kind in (None, "set"):
        for i, r in enumerate(t.sets):
            if r.get("item", "").strip():
                out.append(
                    ("set", i, (text(t, r.get("index", "")), r.get("index", "")))
                )
    if kind in (None, "runeword"):
        for i, r in enumerate(t.runes):
            out.append(("runeword", i, (_rw_name(t, r), r.get("Rune Name", ""))))
    if kind in (None, "base"):
        for code, d in t.items.items():
            out.append(("base", code, (clean(t.item_name(code)), d.name, code)))
    return out


def _check_query(query) -> str:
    q = str(query or "").strip()
    if not norm(q):
        raise ValueError("give an item name to look up")
    if len(q) > 80:
        raise ValueError("item name too long (80 characters at most)")
    return q


def _brief(res: dict) -> dict:
    keep = (
        "kind",
        "name",
        "id",
        "key",
        "code",
        "set",
        "base",
        "req_level",
        "table_req_level",
        "runes",
        "allowed",
    )
    return {**{k: res[k] for k in keep if k in res}, "brief": True}


def item_lookup(t: Tables, query: str, kind: str | None = None, limit: int = 5) -> dict:
    """Uniques, set items, runewords and bases whose name matches `query`, best first.

    kind: None (any), "unique", "set", "runeword" or "base". Bases also match by item code.
    Each result carries every property line with its roll range; see the module doc."""
    q = _check_query(query)
    k = (kind or "").strip().lower() or None
    if k in ("any", "all"):
        k = None
    if k is not None and k not in KINDS:
        raise ValueError("kind must be unique, set, runeword or base")
    try:
        limit = max(1, min(int(limit), MAX_RESULTS))
    except (TypeError, ValueError):
        raise ValueError("limit must be a number") from None
    found, total = best_matches(q, _candidates(t, k), lambda c: c[2], limit)
    results = []
    for knd, ref, _names in found:
        if knd == "unique":
            results.append(_unique(t, ref))
        elif knd == "set":
            results.append(_set_item(t, ref))
        elif knd == "runeword":
            results.append(_runeword(t, ref))
        else:
            results.append(_base(t, ref))
    # the first result whole; later ones shortened when the answer grows too long
    for i in range(len(results) - 1, 0, -1):
        if len(json.dumps(results, separators=(",", ":"))) <= _SIZE_SOFT:
            break
        results[i] = _brief(results[i])
    out: dict = {"query": q, "kind": k or "any", "total": total, "results": results}
    if total > len(results):
        out["more"] = total - len(results)
    if any(r.get("brief") for r in results):
        out["note"] = "brief results: look them up by their exact name for every line"
    return out


def set_lookup(t: Tables, query: str) -> dict:
    """A whole set (Sets.txt) by its name or one of its items' names: level, items, partial
    bonuses by the number of items worn (PCode2a..PCode5b) and the full set bonuses (FCode1-8)."""
    q = _check_query(query)
    rows = _sets_rows(t)
    if not rows:
        raise ValueError("the installed tables have no Sets.txt")

    def names(r):
        key = r.get("index", "").strip()
        return (text(t, r.get("name", "")), key) + tuple(
            n
            for i in _set_members(t, key)
            for n in (text(t, t.sets[i].get("index", "")), t.sets[i].get("index", ""))
        )

    found, total = best_matches(q, rows, names, MAX_RESULTS)
    if not found:
        raise ValueError(f"no set matches {q[:40]!r}")
    r = found[0]
    key = r.get("index", "").strip()
    members = _set_members(t, key)
    c = _Ctx(t, None, num(r.get("level", "")) or None)
    items = []
    for i in members:
        s = t.sets[i]
        code = s.get("item", "").strip()
        items.append(
            {
                "name": text(t, s.get("index", "")),
                "id": i,
                "base": clean(t.item_name(code)),
                "code": code,
                **req_level(t, "set", i),
            }
        )
    out: dict = {
        "name": text(t, r.get("name", "")) or key,
        "key": key,
        "level": num(r.get("level", "")),
        "items": items,
    }
    # Partial bonuses: with n items worn the pairs for 2..n apply, cumulatively (D2MOO ItemMods.cpp
    # ITEMMODS_UpdateFullSetBoni: the first 2 * (n - 1) entries of PCode2a..PCode5b); with every
    # item worn the FCode bonuses apply too.
    partial = []
    for n in range(2, 6):
        props = _props(r, set_partial_cols(n))
        if props:
            b, _R = _block(t, c, props)
            partial.append({"items_worn": n, **b})
    if partial:
        out["partial"] = partial
    full = _props(r, SET_FULL_COLS)
    if full:
        b, _R = _block(t, c, full)
        out["full"] = {"items_worn": len(members), **b}
    others = [text(t, x.get("name", "")) or x.get("index", "") for x in found[1:4]]
    if others:
        out["other_matches"] = others
    return out
