"""Roll ranges and roll quality, for display (DECISIONS 49).

Each variable roll of an item is read as the item editor reads it (`itemedit.read_rolls`: the item's
own UniqueItems / SetItems / Runes / affix / recipe / corruption rows of the installed build, value by
value). For display, every tooltip line a roll changes gets the line's legal range: the line is drawn
again with the roll at its smallest and at its largest value, and the numbers that move give the
range ("+17% Faster Cast Rate" with "10-20"). A line with more than one number gives each of them in
order, a range for each number a roll moves and the number itself for the others ("Adds 1-185
Lightning Damage" with "1, 150-250"; a fire-min and a fire-max roll on one line give "10-20, 30-40");
two rolls adding to one number add their ranges. A negative range reads "-4 to -3".

A roll's position in its range is 0 at its worst end and 1 at its best (`forge.Prop.perfect`: the
larger end, or the smaller one where the installed tables roll the property with the other sign, as
requirements). The position is not shown; it sorts and filters (find anywhere). A line is marked
"perfect" when every roll on it is at its best end and "worst" when every one is at its worst end.

Not variable, so no range and not counted: fixed properties (min = max, or a func whose min/max are
not a roll), and rolls that pick a skill or a class. A roll saved outside its installed range (an
older season's roll) shows the range, is marked "outside" and counts at the end it is nearest.

Nothing here touches item bytes.
"""

from __future__ import annotations

import re

from . import itemedit as ie
from . import tooltip
from .items import ethereal_defense

_NUM = re.compile(r"(?<![\d])-?\d+")  # "-5%" keeps its sign, "1-185" is 1 and 185
DASH = "–"


def best_worst(lo: int, hi: int, best: int) -> tuple[int, int]:
    """(best, worst) ends of a range lo..hi whose best end is `best`."""
    lo, hi = min(lo, hi), max(lo, hi)
    b = min(hi, max(lo, best))
    return (b, lo if b == hi else hi)


def position(value: int, lo: int, hi: int, best: int) -> float | None:
    """Where `value` sits in lo..hi: 0.0 at the worst end, 1.0 at the best; None when the range is a
    single value (not a roll). A value outside the range counts as the end it passed."""
    lo, hi = min(lo, hi), max(lo, hi)
    if lo == hi:
        return None
    b, w = best_worst(lo, hi, best)
    p = (value - w) / (b - w)
    return min(1.0, max(0.0, p))


def check(value: int, lo: int, hi: int, best: int) -> dict:
    """A value someone typed for a roll lo..hi whose best end is `best` (the roll checker, D1189.1): whether the
    roll can be it at all (`possible`: lo <= value <= hi), and when it can, its `position` (0.0 worst .. 1.0 best,
    as `position`) and whether it is at the best or the worst end. An impossible value has no position: it is not
    clipped to the end it passed, as a saved roll's is, because no item can have it."""
    lo, hi = min(lo, hi), max(lo, hi)
    if not lo <= value <= hi:
        return {"possible": False, "side": "below" if value < lo else "above"}
    p = position(value, lo, hi, best)
    b, w = best_worst(lo, hi, best)
    return {"possible": True, "position": p, "perfect": value == b, "worst": value == w}


def roll_range(prop) -> tuple[int, int, int] | None:
    """(min, max, best) of a property's legal roll, from its row in the installed tables; None when it
    is not a variable roll (fixed, a single value, or a pick of a skill or class)."""
    if hasattr(prop, "rolls") and not prop.rolls():
        return None
    if any(f in (12, 25, 36) for f, _, _ in getattr(prop, "funcs", ())):
        return None
    if prop.lo == prop.hi:
        return None
    return prop.lo, prop.hi, prop.perfect


def _variable(r) -> bool:
    return (r.value is not None or r.outside) and not r.choice and r.lo != r.hi


def _pos(r) -> float:
    if (
        r.value is None
    ):  # outside its range with no single value: nearest end unknown, count worst
        return 0.0
    return position(r.value, r.lo, r.hi, getattr(r, "perfect", r.prop.perfect))


def _stat_entries(t, contrib: dict, sign: int = 1) -> list[dict]:
    out = []
    for (sid, param), v in contrib.items():
        sd = t.stat(sid)
        if sd is None or not v:
            continue
        e = {"id": sid, "stat": sd.name, "value": sign * v}
        if sd.param_bits:
            e["param"] = param
        out.append(e)
    return out


def _shape(line: str) -> str:
    return _NUM.sub("#", line)


def _nums(line: str) -> list[int]:
    return [int(x) for x in _NUM.findall(line)]


def _match(now: list[str], alt: list[str]) -> list[list[int] | None]:
    """For each line of `now`, the numbers of the line of `alt` with the same text around them."""
    pool: dict[str, list[list[int]]] = {}
    for ln in alt:
        pool.setdefault(_shape(ln), []).append(_nums(ln))
    return [pool[_shape(ln)].pop(0) if pool.get(_shape(ln)) else None for ln in now]


def _annotate(
    t, stats: list[dict], rolls: list, bdef, weapon: bool, ilvl: int, level, **item
) -> list:
    """Per line of tooltip.stat_lines(stats): None or {"range": "10-20", "mark": ...}. `item`: the
    item's line context (Item.line_context)."""
    now = tooltip.stat_lines(t, stats, level, **item)
    acc: list[dict] = [
        {} for _ in now
    ]  # line -> {number position: [delta to lo, delta to hi]}
    on: list[list] = [[] for _ in now]  # line -> rolls that move it
    for r in rolls:
        old = r.old
        ends = []
        for v in (r.lo, r.hi):
            c = ie._contrib(t, r.prop, bdef, weapon, v, ilvl)
            ends.append(
                tooltip.stat_lines(
                    t,
                    stats + _stat_entries(t, old, -1) + _stat_entries(t, c),
                    level,
                    **item,
                )
            )
        lo_m, hi_m = _match(now, ends[0]), _match(now, ends[1])
        for i, ln in enumerate(now):
            n = _nums(ln)
            a, b = lo_m[i], hi_m[i]
            if a is None or b is None or len(a) != len(n) or len(b) != len(n):
                continue
            moved = False
            for p, (x, y, z) in enumerate(zip(n, a, b)):
                if y != x or z != x:
                    d = acc[i].setdefault(p, [0, 0])
                    d[0] += y - x
                    d[1] += z - x
                    moved = True
            if moved:
                on[i].append(r)
    out: list = []
    for i, ln in enumerate(now):
        if not acc[i]:
            out.append(None)
            continue
        n = _nums(ln)
        parts = []
        for p, x in enumerate(n):
            if p not in acc[i]:
                parts.append(
                    str(x)
                )  # a number of the line that no roll moves, as shown
                continue
            a, b = sorted((x + acc[i][p][0], x + acc[i][p][1]))
            parts.append(f"{a} to {b}" if a < 0 or b < 0 else f"{a}{DASH}{b}")
        out.append({"range": ", ".join(parts), **_mark(on[i])})
    return out


def _mark(rolls: list) -> dict:
    if any(r.outside for r in rolls):
        return {"mark": "outside"}
    ps = [_pos(r) for r in rolls]
    if ps and all(p == 1.0 for p in ps):
        return {"mark": "perfect"}
    if ps and all(p == 0.0 for p in ps):
        return {"mark": "worst"}
    return {}


def item_rolls(
    t,
    it,
    own: list[dict],
    set_lists: list[list[dict]],
    level: int | None = None,
    **item,
) -> dict | None:
    """Roll ranges for an item described with property lines tooltip.stat_lines(own) and set lines
    tooltip.stat_lines(set_lists[k]), as `Item.describe` draws them. None when the item has no
    variable roll this can read. Keys:
      line_rolls      one entry per line: None, or {"range": "10-20", "mark": "perfect"|"worst"|"outside"}
                      (no "mark" when the roll is in between)
      set_line_rolls  the same per set-bonus list (only when the item has set lines)
      defense_roll    {"range", "mark"} for a base defense rolled between the base's minac and maxac
                      (each end x5/4 for an ethereal item, items.ETHEREAL_DEFENSE)
      roll_quality    mean position of every variable roll, 0 worst .. 1 perfect (not for display)
      rolls_variable  how many variable rolls the item has
      rolls_perfect / rolls_worst  how many are at their best / worst end"""
    try:
        dec = ie.decode(it, t)
    except ie.EditError:
        return None
    reading = ie.read_rolls(t, dec)
    rolls = [r for r in reading.rolls if _variable(r)]
    if not rolls:
        return None
    bdef = t.item(dec.code)
    weapon = t.is_type(dec.code, "weap")
    ps = [_pos(r) for r in rolls]
    out: dict = {
        "roll_quality": round(sum(ps) / len(ps), 4),
        "rolls_variable": len(rolls),
        "rolls_perfect": sum(1 for p in ps if p == 1.0),
        "rolls_worst": sum(1 for p in ps if p == 0.0),
    }
    own_rolls = [r for r in rolls if r.list in ("main", "rw")]
    lines = (
        _annotate(t, own, own_rolls, bdef, weapon, dec.ilvl, level, **item)
        if own_rolls
        else []
    )
    if any(lines):
        out["line_rolls"] = lines
    if set_lists:
        per = []
        for k, lst in enumerate(set_lists):
            mine = [r for r in rolls if r.list == f"bonus{k}"]
            per.append(
                _annotate(t, lst, mine, bdef, weapon, dec.ilvl, level, **item)
                if mine
                else [None] * len(tooltip.stat_lines(t, lst, level, **item))
            )
        if any(any(x) for x in per):
            out["set_line_rolls"] = per
    d = next((r for r in rolls if r.list == "defense"), None)
    if d is not None:
        eth = bool(dec.flags >> ie.FLAG_ETHEREAL & 1)
        lo, hi = (
            (ethereal_defense(d.lo), ethereal_defense(d.hi)) if eth else (d.lo, d.hi)
        )
        out["defense_roll"] = {"range": f"{lo}{DASH}{hi}", **_mark([d])}
    return out
