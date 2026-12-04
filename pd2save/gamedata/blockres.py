"""The block chance and resistance calculator (Forge #1118, D1118.1-D1118.4): `/calculators` on the web page.

No formula is written here: the block chance is `sheet.block_rate` and each resistance `sheet.resistance`, the Sheet's
own functions, so the calculator gives the Sheet's numbers for the same inputs (pd2save/tests/test_blockres.py).
This module only gathers the inputs from the tables:

- a class's CharStats BlockFactor;
- a shield: a base (Items of ItemTypes `shld`, Any Shield, the type the block rate tests for, brain
  melee-block-roll-pd2-function) with its Armor.txt `block`, which the game gives the worn shield as toblock (brain
  armour-base-block-and-speed-on-load), or a unique on such a base, whose UniqueItems properties that give toblock
  add their roll (a range: both ends, D1118.2);
- each difficulty's DifficultyLevels.txt ResistPenalty, the caps of brain resist-pass-pd2-resistance-caps-and-rathma-
  clones (sheet.BASE_MAX_RES, sheet.HARD_MAX_RES) and Anya's scroll (sheet.SCROLL_RES per difficulty read, brain
  prison-of-ice-resistance-set-in-base-stats).

The dexterity a target block chance needs is the least dexterity for which sheet.block_rate reaches it (a search over
that function, not a second formula).
"""

from __future__ import annotations

from .. import forge, sheet
from ..tables import CLASS_CODES, CLASSES, Tables, _int
from ..tooltip import clean, property_stats
from . import basepages as BP
from . import dropfinder as DF

SHIELD_TYPE = "shld"   # ItemTypes Any Shield: D2Common #10854's test for a worn shield (melee-block-roll-pd2-function)
ELEMENTS = tuple(name for name, _stat, _max in sheet.RESISTS)   # fire, cold, lightning, poison
SCROLLS_MAX = len(sheet.DIFFICULTIES)   # one scroll per difficulty
# The query's ranges (webui/calcpages.py reads the same from the index): a value outside is refused.
DEX_RANGE = (0, 2000)
EXTRA_RANGE = (-200, 300)
RES_RANGE = (-1000, 1000)
MAX_BONUS_RANGE = (-100, 100)
DEFAULTS = {"level": 80, "dex": 150, "extra": 0, "target": sheet.BLOCK_CAP, "scrolls": 0}
# The brain entries the page's numbers rest on (D1118.3), linked where the Game rules page shows them.
ENTRIES = {
    "block": "melee-block-roll-pd2-function",
    "shield_block": "armour-base-block-and-speed-on-load",
    "resist": "resist-pass-pd2-resistance-caps-and-rathma-clones",
    "scroll": "prison-of-ice-resistance-set-in-base-stats",
}


class BlockResError(ValueError):
    """An input out of range or unknown."""


def _class_slugs() -> list[str]:
    return [clean(n).lower().replace(" ", "-") for n in CLASSES]


def _unique_block(t: Tables, row: dict) -> tuple[int, int] | None:
    """(lowest, highest) toblock a unique's properties give, None when none gives it."""
    lo = hi = 0
    found = False
    for i in range(1, 13):
        code = (row.get(f"prop{i}") or "").strip()
        if not code:
            continue
        par, vmin, vmax = _int(row.get(f"par{i}", "")), _int(row.get(f"min{i}", "")), _int(row.get(f"max{i}", ""))
        a = sum(s["value"] for s in property_stats(t, code, par, vmin, vmin) if s.get("stat") == "toblock")
        b = sum(s["value"] for s in property_stats(t, code, par, vmax, vmax) if s.get("stat") == "toblock")
        if a or b:
            found = True
            lo, hi = lo + min(a, b), hi + max(a, b)
    return (lo, hi) if found else None


def _wear_class(t: Tables, code: str) -> str:
    c = forge.wear_class(t, code)
    return CLASSES[CLASS_CODES.index(c)] if c in CLASS_CODES else ""


def shields(t: Tables) -> list[dict]:
    """Every shield base the base pages list, then every unique on one, each with the block % it gives."""
    key = "_blockres_shields"
    if key in t._extra:
        return list(t._extra[key])
    out = []
    base_slugs = BP.slugs(t)
    for code, slug in base_slugs.items():
        if not t.is_type(code, SHIELD_TYPE):
            continue
        block = _int(sheet._armor_row(t, code).get("block", ""))
        out.append({"key": f"base.{slug}", "kind": "base", "name": clean(t.item_name(code)), "code": code,
                    "slug": slug, "base_block": block, "unique_block": [0, 0], "block": [block, block],
                    "class": _wear_class(t, code), "req_level": t.item(code).levelreq})
    for e in DF._index(t).items:
        if e["kind"] != "unique" or not t.is_type(e["code"], SHIELD_TYPE):
            continue
        block = _int(sheet._armor_row(t, e["code"]).get("block", ""))
        ub = _unique_block(t, t.uniques[e["row"]]) or (0, 0)
        out.append({"key": f"unique.{e['slug']}", "kind": "unique", "name": clean(e["name"]), "code": e["code"],
                    "slug": e["slug"], "base": clean(e.get("base") or t.item_name(e["code"])),
                    "base_slug": base_slugs.get(e["code"], ""), "base_block": block, "unique_block": list(ub),
                    "block": [block + ub[0], block + ub[1]], "class": _wear_class(t, e["code"]),
                    "req_level": int(e.get("req") or 0)})
    t._extra[key] = out
    return list(out)


def index(t: Tables) -> dict:
    """The calculator's choices and constants: the classes with their BlockFactor, the shields, the difficulties'
    resistance penalties, the caps, the scroll and the input ranges."""
    slugs = _class_slugs()
    return {
        "classes": [{"slug": slugs[c], "name": CLASSES[c], "block_factor": _int(t.charstat(c).get("BlockFactor", ""))}
                    for c in range(len(CLASSES))],
        "shields": shields(t),
        "difficulties": [{"name": d, "penalty": sheet.resist_penalty(t, d)} for d in sheet.DIFFICULTIES],
        "elements": list(ELEMENTS),
        "base_max": sheet.BASE_MAX_RES, "hard_max": sheet.HARD_MAX_RES, "min_res": sheet.MIN_RES,
        "scroll_res": sheet.SCROLL_RES, "scrolls_max": SCROLLS_MAX,
        "block_cap": sheet.BLOCK_CAP, "block_dex_floor": sheet.BLOCK_DEX_FLOOR, "formula": sheet.BLOCK_FORMULA,
        "ranges": {"level": [1, t.max_level()], "dex": list(DEX_RANGE), "extra": list(EXTRA_RANGE),
                   "target": [1, sheet.BLOCK_CAP], "res": list(RES_RANGE), "max_bonus": list(MAX_BONUS_RANGE),
                   "scrolls": [0, SCROLLS_MAX]},
        "defaults": dict(DEFAULTS), "entries": dict(ENTRIES),
    }


def dex_needed(block_factor: int, toblock: int, level: int, target: int) -> int | None:
    """The least dexterity at which sheet.block_rate reaches `target`; None when no dexterity does (the target is
    above the cap, or the block factor and block % add to 0 or less)."""
    rate = lambda dex: sheet.block_rate(block_factor, toblock, dex, level)   # noqa: E731
    if target > sheet.BLOCK_CAP or block_factor + toblock <= 0:
        return None
    lo, hi = 0, sheet.BLOCK_DEX_FLOOR + 1
    while rate(hi) < target:
        lo, hi = hi, hi * 2
        if hi > 10 ** 7:
            return None
    while hi - lo > 1:   # rate(lo) < target <= rate(hi), or lo is 0
        mid = (lo + hi) // 2
        if rate(mid) >= target:
            hi = mid
        else:
            lo = mid
    return lo if lo and rate(lo) >= target else hi


def _check(name: str, v, rng) -> int:
    if not isinstance(v, int) or isinstance(v, bool) or not rng[0] <= v <= rng[1]:
        raise BlockResError(f"{name} must be {rng[0]} to {rng[1]}")
    return v


def _block(t: Tables, cls: str, level: int, dex: int, shield: str, extra: int, target: int) -> dict:
    slugs = _class_slugs()
    if cls not in slugs:
        raise BlockResError(f"no class {str(cls)[:30]!r}")
    cid = slugs.index(cls)
    sh = next((s for s in shields(t) if s["key"] == shield), None)
    if sh is None:
        raise BlockResError(f"no shield {str(shield)[:60]!r}")
    bf = _int(t.charstat(cid).get("BlockFactor", ""))
    lo_b, hi_b = sh["block"]
    out = {"class": CLASSES[cid], "class_slug": cls, "block_factor": bf, "level": level, "dex": dex,
           "shield": sh, "extra": extra, "target": target, "cap": sheet.BLOCK_CAP, "formula": sheet.BLOCK_FORMULA,
           "wearable": not sh["class"] or sh["class"] == CLASSES[cid]}
    for end, sb in (("high", hi_b), ("low", lo_b)):
        tob = sb + extra
        raw = sheet.block_rate(bf, tob, dex, level, cap=None)
        out[end] = {"shield_block": sb, "toblock": tob, "uncapped": raw,
                    "value": sheet.block_rate(bf, tob, dex, level), "capped": raw > sheet.BLOCK_CAP,
                    "dex_for_target": dex_needed(bf, tob, level, target),
                    "dex_for_cap": dex_needed(bf, tob, level, sheet.BLOCK_CAP)}
    out["ranged"] = lo_b != hi_b
    return out


def _resist(t: Tables, res: dict, maxres: dict, scrolls: int) -> dict:
    rows = []
    for el in ELEMENTS:
        gear, bonus = res[el], maxres[el]
        tot = gear + scrolls * sheet.SCROLL_RES
        mx, by = sheet.resistance(t, tot, bonus)
        for d in by.values():
            d["to_cap"] = max(0, mx - d["uncapped"])
            d["over_cap"] = max(0, d["uncapped"] - mx)
        rows.append({"element": el, "gear": gear, "scroll": scrolls * sheet.SCROLL_RES, "total": tot,
                     "max_bonus": bonus, "max": mx, "max_wasted": max(0, sheet.BASE_MAX_RES + bonus - mx),
                     "by_difficulty": by})
    return {"scrolls": scrolls, "scroll_res": sheet.SCROLL_RES, "rows": rows,
            "difficulties": list(sheet.DIFFICULTIES)}


def calc(t: Tables, cls: str, level: int, dex: int, shield: str, extra: int = 0, target: int = sheet.BLOCK_CAP,
         res: dict | None = None, maxres: dict | None = None, scrolls: int = 0) -> dict:
    """The block chance of a class, level, dexterity, shield and extra block %, with the dexterity a target and the
    cap need; and each resistance per difficulty of gear totals, max-resist bonuses and Anya's scrolls read."""
    ix = index(t)["ranges"]
    _check("level", level, ix["level"])
    _check("dexterity", dex, ix["dex"])
    _check("extra block", extra, ix["extra"])
    _check("target block", target, ix["target"])
    _check("scrolls", scrolls, ix["scrolls"])
    res, maxres = dict(res or {}), dict(maxres or {})
    if set(res) - set(ELEMENTS) or set(maxres) - set(ELEMENTS):
        raise BlockResError(f"resistances are {', '.join(ELEMENTS)}")
    for el in ELEMENTS:
        res[el] = _check(f"{el} resistance", res.get(el, 0), ix["res"])
        maxres[el] = _check(f"maximum {el} resistance", maxres.get(el, 0), ix["max_bonus"])
    return {"block": _block(t, cls, level, dex, shield, extra, target), "resist": _resist(t, res, maxres, scrolls),
            "entries": dict(ENTRIES)}
