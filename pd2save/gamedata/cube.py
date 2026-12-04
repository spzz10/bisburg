"""Horadric Cube recipes from the installed build's CubeMain.txt, decoded into words.

How a row is read follows the game code (ThePhrozenKeep/D2MOO):
- inputs and outputs: `D2Common/src/DataTbls/HoradricCube.cpp` (DATATBLS_CubeMainInputParser /
  DATATBLS_CubeMainOutputParser): what a base name resolves to and what each qualifier means;
- the recipe gate and the op conditions: `D2Game/src/PLAYER/PlrTrade.cpp` (the transmute loop and
  PLRTRADE_CheckCubeInput); the output item level: PLRTRADE_CreateCubeOutputs.
Rows with no inputs are the file's section headers ("MAPS", "Tier 1"), not recipes.
"""

from __future__ import annotations

import json
import re

from ..tables import Tables
from ..tooltip import clean, property_stats, stat_lines
from .common import DIFFICULTIES, best_matches, num, text

MAX_LIMIT = 25
BUDGET = 5500   # characters of JSON for the recipe list; the chat cuts tool results at 12,000
INPUTS = tuple(f"input {i}" for i in range(1, 8))
OUTPUTS = (("output", ""), ("output b", "b "), ("output c", "c "))

# Input qualifiers, as DATATBLS_CubeMainInputParser reads them (qty is handled apart).
# Quality words set the item quality the input must have; the others are flag checks in
# PLRTRADE_CheckCubeInput.
IN_WORDS = {
    "low": "low quality", "nor": "normal quality", "hiq": "superior", "mag": "magic",
    "set": "set", "rar": "rare", "uni": "unique", "crf": "crafted", "tmp": "tempered",
    "nos": "no sockets", "sock": "socketed", "noe": "not ethereal", "eth": "ethereal",
    "upg": "this base or its exceptional/elite version", "bas": "normal-tier base",
    "exc": "exceptional base", "eli": "elite base", "nru": "not a runeword",
}
# Output qualifiers, as DATATBLS_CubeMainOutputParser reads them (qty, pre, suf, sock carry a
# number). What mod/uns/rem/reg do is in PLRTRADE_CreateCubeOutputs.
OUT_WORDS = {
    "low": "low quality", "nor": "normal quality", "hiq": "superior", "mag": "magic",
    "set": "set", "rar": "rare", "uni": "unique", "crf": "crafted", "tmp": "tempered",
    "eth": "ethereal", "mod": "keeps the input's mods", "uns": "sockets emptied",
    "rem": "socketed items removed",
    "reg": "same quality, unique/set and item level as the input",
    "exc": "exceptional version", "eli": "elite version", "rep": "repaired", "rch": "recharged",
}
# Special outputs (CUBEOP_* in D2Common/include/DataTbls/HoradricCube.h).
OUT_SPECIAL = {
    "cow portal": "opens the Cow Level portal",
    "pandemonium portal": "opens a Pandemonium (uber) portal",
    "pandemonium finale portal": "opens the Pandemonium Finale (Uber Tristram) portal",
    "usetype": "a new item of the first input's base",
    "useitem": "the first input item itself, kept (with the changes below)",
}
CMP = (">=", "<=", "!=", "==")

NOTES = [
    "ladder: the row's ladder column; the original game allows a nonzero value only in ladder "
    "games (D2MOO PlrTrade.cpp); PD2 uses values 1-4 and its tables do not say what each means.",
    "version >= 100: expansion games only (D2MOO PlrTrade.cpp).",
]


def _split(cell: str) -> list[str]:
    return [p.strip() for p in (cell or "").strip().strip('"').split(",")]


def _unique_row(t: Tables, name: str) -> dict | None:
    n = name.strip().lower()
    for r in t.uniques:
        if r.get("index", "").strip().lower() == n:
            return r
    return None


def _set_row(t: Tables, name: str) -> dict | None:
    n = name.strip().lower()
    for r in t.sets:
        if r.get("index", "").strip().lower() == n:
            return r
    return None


def _ref(t: Tables, base: str, output: bool) -> tuple[str, str]:
    """(kind, words) for a base name. The input parser tries an ItemTypes code before an item
    code; the output parser the other way round; both then try a unique and a set item name."""
    b = base.strip()
    if not output and b.lower() == "any":
        return "any", "any item"
    as_type = len(b) <= 4 and b in t.type_row
    as_item = len(b) <= 4 and t.item(b) is not None
    order = ("item", "type") if output else ("type", "item")
    for kind in order:
        if kind == "type" and as_type:
            name = t.type_row[b].get("ItemType", "").strip() or b
            # PD2 gives some orbs a type code equal to their item code ("upma" Angelic Orb).
            also = f": {clean(t.item_name(b))}" if as_item else ""
            return "type", f"any {name} (type {b}{also})"
        if kind == "item" and as_item:
            return "item", f"{clean(t.item_name(b))} ({b})"
    if _unique_row(t, b):
        return "unique", f"{text(t, b)} (unique)"
    if _set_row(t, b):
        return "set", f"{text(t, b)} (set item)"
    return "unknown", f"{b} (not an item, type, unique or set name in these tables)"


def _input(t: Tables, cell: str) -> str | None:
    parts = _split(cell)
    if not parts or not parts[0]:
        return None
    _, words = _ref(t, parts[0], output=False)
    qty = 1
    flags = []
    for p in parts[1:]:
        key, _, val = p.partition("=")
        key = key.strip()
        if not key:
            continue
        if key == "qty":
            qty = num(val, 1)
        elif key in IN_WORDS:
            flags.append(IN_WORDS[key])
        else:
            flags.append(f"'{p}' (not a qualifier the game code knows)")
    s = (f"{qty} x " if qty > 1 else "") + words
    return s + (": " + ", ".join(flags) if flags else "")


def _mod_line(t: Tables, code: str, param: int, lo: int, hi: int) -> str:
    def line(v: int) -> str:
        try:
            return "; ".join(stat_lines(t, property_stats(t, code, param, v, v)))
        except Exception:  # an odd property must not break the whole answer
            return ""
    a = line(lo)
    b = line(hi) if hi != lo else a
    if a == b or not (a and b):
        return a or b
    # "+10% Chance to Pierce" / "+15% Chance to Pierce" -> "+10-15% Chance to Pierce"
    na, nb = re.findall(r"\d+", a), re.findall(r"\d+", b)
    if re.sub(r"\d+", "#", a) == re.sub(r"\d+", "#", b) and len(na) == len(nb):
        it = iter(x if x == y else f"{x}-{y}" for x, y in zip(na, nb))
        return re.sub(r"\d+", lambda m: next(it), a)
    return f"{a} to {b}"


def _mods(t: Tables, r: dict, prefix: str) -> list[str]:
    out = []
    for i in range(1, 6):
        code = r.get(f"{prefix}mod {i}", "").strip()
        if not code:
            continue
        param = num(r.get(f"{prefix}mod {i} param", ""))
        lo = num(r.get(f"{prefix}mod {i} min", ""))
        hi = num(r.get(f"{prefix}mod {i} max", ""))
        chance = num(r.get(f"{prefix}mod {i} chance", ""))
        raw = code + (f" param {param}" if param else "") + f" {lo}" + (f"-{hi}" if hi != lo else "")
        # PLRTRADE_CreateCubeOutputs: chance 0 or >= 100 always applies the mod.
        if 0 < chance < 100:
            raw += f", {chance}% chance"
        words = _mod_line(t, code, param, lo, hi)
        out.append(f"{words} [{raw}]" if words else f"[{raw}]")
    return out


def _level(r: dict, prefix: str) -> str | None:
    """PLRTRADE_CreateCubeOutputs: lvl if set, else plvl% of the character's level plus ilvl%
    of the first input's item level (at least 1)."""
    lvl, plvl, ilvl = (num(r.get(f"{prefix}{c}", "")) for c in ("lvl", "plvl", "ilvl"))
    if lvl:
        return f"item level {lvl}"
    parts = []
    if plvl:
        parts.append(f"{plvl}% of character level")
    if ilvl:
        parts.append(f"{ilvl}% of the first input's item level")
    return "item level = " + " + ".join(parts) if parts else None


def _output(t: Tables, r: dict, col: str, prefix: str) -> dict | None:
    parts = _split(r.get(col, ""))
    if not parts or not parts[0]:
        return None
    base = parts[0]
    # The portals are matched without regard to case, usetype/useitem exactly (as the parser does).
    special = OUT_SPECIAL.get(base if base in ("usetype", "useitem") else base.lower())
    words = special or _ref(t, base, output=True)[1]
    qty = 0
    flags = []
    for p in parts[1:]:
        key, _, val = p.partition("=")
        key = key.strip()
        if not key:
            continue
        if key == "qty":
            qty = num(val)
        elif key == "sock":
            flags.append(f"{num(val)} sockets" if val.strip() else "socketed")
        elif key in ("pre", "suf"):
            idx = num(val)
            name = t.magic_affix_name(key == "suf", idx)
            flags.append(f"{'prefix' if key == 'pre' else 'suffix'} {clean(name) or '#' + str(idx)}")
        elif key in OUT_WORDS:
            flags.append(OUT_WORDS[key])
        else:
            flags.append(f"'{p}' (not a qualifier the game code knows)")
    item = (f"{qty} x " if qty > 1 else "") + words + (": " + ", ".join(flags) if flags else "")
    out: dict = {"item": item}
    lv = _level(r, prefix)
    if lv:
        out["level"] = lv
    mods = _mods(t, r, prefix)
    if mods:
        out["mods"] = mods
    return out


def _stat_words(t: Tables, param: str, value: int) -> tuple[str, int]:
    """The stat a param names (a number or an ItemStatCost row name, DATATBLS_CubeMainParamLinker)
    and the value the game compares with (value >> the stat's ValShift)."""
    p = (param or "").strip()
    sd = t.stat(int(p)) if p.lstrip("-").isdigit() else t.stat(p)
    if sd is None:
        return f"stat {p or 0}", value
    return f"{sd.name} (stat {sd.id})", value >> sd.val_shift if sd.val_shift else value


def _condition(t: Tables, r: dict) -> str | None:
    """The op/param/value columns in words (D2MOO PlrTrade.cpp)."""
    op = num(r.get("op", ""))
    if not op:
        return None
    param, value = r.get("param", ""), num(r.get("value", ""))
    if op == 1:
        return f"only on days {num(param)}-{value} of the month"
    if op == 2:
        return f"only on day {value} of the week (1 = Sunday)"
    if 3 <= op <= 14:
        kind = ("", "base ", "bonus ")[(op - 3) // 4]
        stat, v = _stat_words(t, param, value)
        return f"the character's {kind}{stat} {CMP[(op - 3) % 4]} {v}"
    if 15 <= op <= 26:
        kind = ("", "base ", "bonus ")[(op - 15) // 4]
        stat, v = _stat_words(t, param, value)
        return f"the first input's {kind}{stat} {CMP[(op - 15) % 4]} {v}"
    if op == 27:
        return f"the first input is not unique/set row {value}"
    if op == 28:
        return "quest items must be from this difficulty or a higher one"
    return (f"op {op} (param {param.strip() or 0}, value {value}): not an op of the original game; "
            "PD2's own, its tables do not say what it checks")


def _recipe(t: Tables, r: dict, row: int) -> dict:
    out: dict = {"description": r.get("description", "").strip().strip('"').strip(), "row": row}
    out["enabled"] = num(r.get("enabled", "")) != 0
    lad = num(r.get("ladder", ""))
    if lad:
        out["ladder"] = lad
    md = num(r.get("min diff", ""))
    if md:
        out["min_difficulty"] = DIFFICULTIES[min(md, 2)]
    out["version"] = num(r.get("version", ""))
    cls = r.get("class", "").strip()
    if cls:
        out["class"] = cls
    cond = _condition(t, r)
    if cond:
        out["condition"] = cond
    out["inputs"] = [s for s in (_input(t, r.get(c, "")) for c in INPUTS) if s]
    out["items_in_cube"] = num(r.get("numinputs", ""))
    out["outputs"] = [o for o in (_output(t, r, c, p) for c, p in OUTPUTS) if o]
    if not out["outputs"]:
        out["outputs_note"] = "no output columns: the result comes from the op (game code)"
    return out


def _all(t: Tables) -> list[tuple[int, dict]]:
    """(row number among the file's data rows, 1 = first, row) for every recipe. Rows without
    inputs are section headers ("MAPS", "Tier 1") and are skipped; the headers are not kept as
    sections because the file does not keep to them."""
    return [(i + 1, r) for i, r in enumerate(t.extra("CubeMain.txt"))
            if any(r.get(c, "").strip() for c in INPUTS)]


def _names(t: Tables, entry: tuple[int, dict]) -> tuple:
    _, r = entry
    names = [r.get("description", "")]
    for c in INPUTS + tuple(c for c, _ in OUTPUTS):
        base = _split(r.get(c, ""))[0]
        if not base:
            continue
        names.append(base)
        if len(base) <= 4:
            if t.item(base):
                names.append(clean(t.item_name(base)))
            if base in t.type_row:
                names.append(t.type_row[base].get("ItemType", ""))
        else:
            names.append(text(t, base))
    return tuple(names)


def cube_recipes(t: Tables, query: str, limit: int = 10) -> dict:
    """Cube recipes whose description, input or output names match `query`, enabled ones
    first. {"query", "total", "recipes": [...], "notes"}; `shown` when capped."""
    q = (query or "").strip()
    if not q:
        raise ValueError("give a recipe description or an input or output item to look for")
    try:
        limit = int(limit)
    except (TypeError, ValueError):
        raise ValueError("limit must be a number") from None
    if not 1 <= limit <= MAX_LIMIT:
        raise ValueError(f"limit must be 1-{MAX_LIMIT}")
    rows = _all(t)
    if not rows:
        raise ValueError("this build's tables have no CubeMain.txt")
    rows.sort(key=lambda e: num(e[1].get("enabled", "")) == 0)   # stable: enabled first
    found, total = best_matches(q, rows, lambda e: _names(t, e), limit)
    recipes, size = [], 0
    for row, r in found:
        rec = _recipe(t, r, row)
        size += len(json.dumps(rec))
        if recipes and size > BUDGET:
            break
        recipes.append(rec)
    out: dict = {"query": q[:80], "total": total}
    if total > len(recipes):
        out["shown"] = len(recipes)
    out["recipes"] = recipes
    out["notes"] = NOTES
    return out
