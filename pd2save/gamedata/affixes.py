"""The affix lookup (Forge #905, D905.1-D905.6): which prefixes and suffixes can roll on a base at an item level, as
a magic, rare or crafted item, each with its stats, affix level, level requirement, group, weight and chance; and
the reverse: which item types can roll an affix or a stat, from which item level, and on which base it is likeliest.

Every rule is a tool's or a brain entry's, read from the installed build's code:
- which affix may roll: forge.affix_ok (the filters of PD2's affix roll, magic-affix-roll-pd2-weights-and-filters,
  and the affix level, affix-level-from-item-level);
- its weight: 10 x frequency, times the affix's level on a base with a magic lvl, plus PD2's map bonus for a tiered
  affix (version 101-104) rolled in a map area (magic-affix-roll-pd2-weights-and-filters, `weight` below);
- how many affixes and of which kind: forge.magic_forced_level (magic-items-get-both-affixes-at-high-item-level),
  forge.rare_affix_range (rare-affix-count-by-item-level), forge.crafted_affix_range (rare-and-crafted-affix-counts),
  and the rare and crafted slot loops (affix-slots-of-rare-and-crafted-items, D905.3);
- the lines: pd2save.gamedata.items (the tooltip's words at the lowest and highest roll).

Pure: works on a loaded Tables and opens nothing else.
"""

from __future__ import annotations

import bisect
from fractions import Fraction
import re

from .. import forge
from ..tables import Tables
from ..tooltip import clean
from . import items as I
from .drops import MAP_AREAS
from .dropfinder import slug

QUALITIES = {"magic": 4, "rare": 6, "crafted": 8}
DEFAULT_ILVL = 85          # D905.2: the base page opens at this item level
SEARCH_MAX = 60            # reverse search: affix rows answered at most
AFFIX_COLS = [(f"mod{k}code", f"mod{k}param", f"mod{k}min", f"mod{k}max") for k in (1, 2, 3)]
CUBE_COLS = [(f"mod {k}", f"mod {k} param", f"mod {k} min", f"mod {k} max") for k in range(1, 6)]
MAP_TIERS = (0, 1, 2, 3, 4)   # ProjectDiablo 1038D4A0: Levels MonLvl3Ex - 86, held to 0-4
MAP_TIER_BASE = 86
TIER_VERSIONS = (101, 104)    # an affix of version 100 + t, t 1-4, gets the map bonus (10389448)
SLUG_MAX = 80


def _i(v) -> int:
    return forge._i(v)


def _pct(x: Fraction | None) -> float | None:
    """A chance as a percentage, four significant places; None stays None (not settled)."""
    if x is None:
        return None
    return float(f"{float(x) * 100:.4g}")


# ---------------------------------------------------------------------------------- the bases

def _bases(t: Tables) -> list[str]:
    """Every base that can be magic (the forge's bases: weapons, armour, quivers, rings, amulets, charms, jewels)."""
    key = "_affix_bases"
    if key not in t._extra:
        # D905.2: only bases a drop can make (Items spawnable, as the drop tool's treasure classes,
        # gamedata.drops) on which some affix can roll
        codes = [c for c in t.items if forge.forgeable_base(t, c) and not t.item(c).quest
                 and _i(I._raw_base(t, c).get("spawnable")) > 0]
        some: dict[tuple, bool] = {}
        for c in codes:
            k = _signature(t, c)
            if k not in some:
                some[k] = any(_ok_but_level(t, sfx, idx, c, q) for q in (4, 6) for sfx in (False, True)
                              for idx in range(1, len(t.magic_suffixes if sfx else t.magic_prefixes)))
        codes = [c for c in codes if some[_signature(t, c)]]
        codes.sort(key=lambda c: (t.item(c).kind, I._type_name(t, t.item(c).type), t.item(c).qlvl, clean(t.item_name(c))))
        t._extra[key] = codes
    return list(t._extra[key])


def base_slugs(t: Tables) -> dict[str, str]:
    """code -> the base's address part: its name's slug; a later base with the same name adds -2, -3 (the order of
    _bases)."""
    key = "_affix_base_slugs"
    if key not in t._extra:
        seen: dict[str, int] = {}
        out = {}
        for c in _bases(t):
            s = slug(t.item_name(c))[:SLUG_MAX].strip("-") or slug(c) or "base"
            if s in seen:
                seen[s] += 1
                s = f"{s[:SLUG_MAX - 4].strip('-')}-{seen[s]}"
            seen.setdefault(s, 1)
            out[c] = s
        t._extra[key] = out
    return dict(t._extra[key])


def _craft_heads(t: Tables) -> list[tuple[str, bool]]:
    """The first input and version-200 (no-circlet) flag of every crafting recipe, as forge._craft_recipes_raw tests a base against it."""
    key = "_affix_craft_heads"
    if key not in t._extra:
        heads = []
        for r in forge._cube(t):
            if r.get("enabled", "").strip() != "1" or not r.get("output", "").strip().strip('"').endswith(",crf"):
                continue
            parts = r.get("input 1", "").strip().strip('"').split(",")
            entry = (
                ",".join([parts[0]] + [x for x in parts[1:] if x in ("eth", "noe")]),
                r.get("version", "").strip() == "200",
            )
            if entry not in heads:
                heads.append(entry)
        t._extra[key] = heads
    return t._extra[key]


def has_recipe(t: Tables, code: str) -> bool:
    """bool(forge.craft_recipes(t, code)), without listing them (including the version-200 no-circlet gate; a test checks they agree)."""
    probe = {"code": code, "quality": 4, "sockets": 0, "ethereal": False, "runeword": False}
    return any(not (no_circ and code in forge.CIRCLETS) and forge._input_matches(t, h, probe) for h, no_circ in _craft_heads(t))


def _qualities(t: Tables, code: str) -> list[str]:
    out = ["magic"]
    if forge.can_be_rare(t, code):
        out.append("rare")
        if has_recipe(t, code):
            out.append("crafted")
    return out


def _tier(t: Tables, code: str) -> str:
    d = t.item(code)
    if d and d.tiers and code in d.tiers:
        return ("normal", "exceptional", "elite")[min(d.tiers.index(code), 2)]
    return ""


def index(t: Tables) -> dict:
    """Every base with its address, item type and qualities, and the item types in the order of the list."""
    slugs = base_slugs(t)
    bases, types = [], {}
    for c in _bases(t):
        d = t.item(c)
        ty = d.type.strip()
        e = {"code": c, "slug": slugs[c], "name": clean(t.item_name(c)), "type": ty, "kind": d.kind,
             "qlvl": d.qlvl, "qualities": _qualities(t, c)}
        tr = _tier(t, c)
        if tr:
            e["tier"] = tr
        if d.magiclvl:
            e["magiclvl"] = d.magiclvl
        bases.append(e)
        if ty not in types:
            types[ty] = {"code": ty, "name": I._type_name(t, ty), "kind": d.kind, "bases": 0}
        types[ty]["bases"] += 1
    return {"bases": bases, "types": list(types.values()), "default_ilvl": DEFAULT_ILVL, "max_ilvl": forge.MAX_LEVEL}


def find_base(t: Tables, key: str) -> str | None:
    """A base's code from its slug or its code."""
    slugs = base_slugs(t)
    if key in slugs:
        return key
    return next((c for c, s in slugs.items() if s == key), None)


# ---------------------------------------------------------------------------------- one affix

def weight(t: Tables, row: dict, code: str, map_tier: int | None = None) -> int:
    """An affix's weight in PD2's roll (ProjectDiablo 10389448-1038947D, magic-affix-roll-pd2-weights-and-filters):
    10 x its frequency; an affix of version 101-104 (tier v - 100) rolled in a map area of tier m gets
    + 10 x (min(tier, m) + 1) % of that (map_tier None: not in a map area); then, when the base has an Items magic
    lvl, times the affix's level (as stock)."""
    w = 10 * max(0, _i(row.get("frequency")))
    v = _i(row.get("version"))
    if map_tier is not None and TIER_VERSIONS[0] <= v <= TIER_VERSIONS[1]:
        w += w * (10 * (min(v - 100, map_tier) + 1)) // 100   # 1037C530: a x b / c, truncated
    d = t.item(code)
    if d and d.magiclvl:
        w *= _i(row.get("level"))
    return w


def _lines(t: Tables, row: dict, code: str | None, ilvl: int | None, cols=AFFIX_COLS) -> list[str]:
    c = I._Ctx(t, t.item(code) if code else None, ilvl)
    blk, _r = I._block(t, c, I._props(row, cols))
    return blk["lines"] or ["(no property the game shows)"]


def _rare_words(rare: int) -> str:
    """The rare column as forge._rare_column_ok reads it."""
    return {0: "magic items only", 2: "magic and rare, not crafted", 3: "rare items only"}.get(rare, "")


def _affix_entry(t: Tables, suffix: bool, idx: int, row: dict, code: str | None, ilvl: int | None) -> dict:
    e = {"id": idx, "kind": "suffix" if suffix else "prefix", "name": clean(t.magic_affix_name(suffix, idx)),
         "lines": _lines(t, row, code, ilvl), "level": _i(row.get("level")), "maxlevel": _i(row.get("maxlevel")),
         "levelreq": _i(row.get("levelreq")), "group": _i(row.get("group")), "frequency": _i(row.get("frequency"))}
    cls = row.get("classspecific", "").strip()
    if cls:
        e["class"] = cls
        e["classlevelreq"] = _i(row.get("classlevelreq"))
    v = _i(row.get("version"))
    if TIER_VERSIONS[0] <= v <= TIER_VERSIONS[1]:
        e["map_tier"] = v - 100
    rw = _rare_words(_i(row.get("rare")))
    if rw:
        e["only"] = rw
    return e


# ---------------------------------------------------------------------------------- the pools

def _facts(t: Tables, suffix: bool) -> list[tuple]:
    """Per affix id of a kind, what forge._affix_row_ok looks at, read once per Tables: (id, row, level, maxlevel,
    rare, class, a socket affix, its itypes, its etypes); rows that never roll (not spawnable, version 0, frequency
    0) are left out."""
    key = ("_affix_facts", suffix)
    if key not in t._extra:
        rows = t.magic_suffixes if suffix else t.magic_prefixes
        out = []
        for idx in range(1, len(rows)):
            row = t.magic_affix(suffix, idx)
            if row is None or _i(row.get("spawnable")) != 1 or _i(row.get("version")) == 0 or _i(row.get("frequency")) <= 0:
                continue
            first = t.properties.get(row.get("mod1code", "").strip().lower(), {})
            out.append((idx, row, _i(row.get("level")), _i(row.get("maxlevel")), _i(row.get("rare")),
                        row.get("classspecific", "").strip(), first.get("stat1", "").strip() == "item_numsockets",
                        frozenset(row.get(f"itype{k}", "").strip() for k in range(1, 8)) - {""},
                        frozenset(row.get(f"etype{k}", "").strip() for k in range(1, 6)) - {""}))
        t._extra[key] = out
    return t._extra[key]


def _types(t: Tables, code: str) -> frozenset:
    key = ("_affix_types", code)
    if key not in t._extra:
        t._extra[key] = frozenset(forge._types_of(t, code))
    return t._extra[key]


def _legal(t: Tables, suffix: bool, code: str, ilvl: int | None, quality: int) -> list[tuple]:
    """The facts of every affix of this kind that forge.affix_ok lets roll on the base at this item level and
    quality; ilvl None: every filter but the level ones. The same tests, with the type test as a set test (a base
    is of a type when the type is one of its types and their Equiv1/Equiv2, forge._types_of); a test checks it
    against forge.affix_ok."""
    types, cls = _types(t, code), forge.wear_class(t, code)
    alvl = forge.affix_level(t, code, ilvl) if ilvl is not None else None
    sockets = None
    out = []
    for f in _facts(t, suffix):
        _idx, _row, lvl, mx, rare, rcls, sock, inc, exc = f
        if alvl is not None and (lvl > alvl or (mx and alvl > mx)):
            continue
        if forge._rare_column_ok(rare, quality):
            continue
        if rcls and cls not in ("", rcls):
            continue
        if sock:
            if sockets is None:
                sockets = forge.max_sockets(t, code, ilvl if ilvl is not None else forge.MAX_LEVEL)
            if sockets <= 0:
                continue
        if exc & types or not inc & types:
            continue
        out.append(f)
    return out


def pool(t: Tables, code: str, ilvl: int, quality: int, suffix: bool, map_tier: int | None = None) -> list[tuple[int, dict, int]]:
    """(id, row, weight) of every affix of this kind that can roll on the base at this item level and quality,
    with a weight above 0, in the table's order."""
    out = []
    for f in _legal(t, suffix, code, ilvl, quality):
        w = weight(t, f[1], code, map_tier)
        if w > 0:
            out.append((f[0], f[1], w))
    return out


def _group_weights(p: list[tuple[int, dict, int]]) -> dict[int, int]:
    out: dict[int, int] = {}
    for _idx, row, w in p:
        g = _i(row.get("group"))
        out[g] = out.get(g, 0) + w
    return out


# ---------------------------------------------------------------------------------- the lookup

class AffixError(ValueError):
    pass


def _alvl_words(t: Tables, code: str, ilvl: int) -> str:
    """How the affix level comes out, in words (affix-level-from-item-level)."""
    d = t.item(code)
    lvl = max(ilvl, d.qlvl)
    a = forge.affix_level(t, code, ilvl)
    held = lambda v: f", held to {a}" if a != v else ""
    head = f"item level {ilvl}" if ilvl >= d.qlvl else f"the base's quality level {d.qlvl}, which is above item level {ilvl}"
    if d.magiclvl:
        return f"{head}, plus the base's magic level {d.magiclvl}: {lvl + d.magiclvl}{held(lvl + d.magiclvl)}"
    half = d.qlvl // 2
    if lvl >= forge.MAX_LEVEL - half:
        v = 2 * lvl - forge.MAX_LEVEL
        return f"{head}; from {forge.MAX_LEVEL - half} up it is 2 x {lvl} - {forge.MAX_LEVEL} = {v}{held(v)}"
    v = lvl - half
    return f"{head}, minus half the base's quality level ({half}): {v}{held(v)}"


def _recipe(t: Tables, code: str, recipe: int | None) -> tuple[dict | None, list[dict]]:
    """(the chosen recipe with its own lines, the recipes that take this base)."""
    rs = forge.craft_recipes(t, code)
    if not rs:
        raise AffixError("no crafting recipe takes this base")
    pick = next((r for r in rs if r["id"] == recipe), None) if recipe is not None else rs[0]
    if pick is None:   # D1108.2: a recipe that takes this base only as an ethereal item (the crafting calculator)
        pick = next((r for r in forge.craft_recipes(t, code, True) if r["id"] == recipe and r["ethereal"]), None)
    if pick is None:
        raise AffixError("that recipe does not take this base")
    row = forge._cube(t)[pick["id"]]
    out = {**pick, "lines": _lines(t, row, code, None, CUBE_COLS), "output_ilvl": _output_ilvl_words(row)}
    return out, [{"id": r["id"], "label": r["label"], "max_ilvl": r["max_ilvl"]} for r in rs]


def _output_ilvl_words(row: dict) -> str:
    """CubeMain's output item level (cube-output-item-level), in words."""
    lvl, plvl, il = _i(row.get("lvl")), _i(row.get("plvl")), _i(row.get("ilvl"))
    if lvl:
        return f"always item level {max(1, min(forge.MAX_LEVEL, lvl))}"
    parts = [f"{plvl}% of the character's level" if plvl else "", f"{il}% of the base's item level" if il else ""]
    return " + ".join(p for p in parts if p) + f", held to 1-{forge.MAX_LEVEL}" if any(parts) else "item level 1"


def lookup(t: Tables, base: str, ilvl: int = DEFAULT_ILVL, quality: str = "magic", recipe: int | None = None,
           map_tier: int | None = None) -> dict:
    code = find_base(t, base)
    if code is None:
        raise AffixError("no such base in the affix lookup")
    if not 1 <= ilvl <= forge.MAX_LEVEL:
        raise AffixError(f"item level must be 1-{forge.MAX_LEVEL}")
    if quality not in QUALITIES:
        raise AffixError("quality must be magic, rare or crafted")
    if quality not in _qualities(t, code):
        raise AffixError(f"this base cannot be {quality}")
    if map_tier is not None and map_tier not in MAP_TIERS:
        raise AffixError("map_tier must be 0-4 or none")
    q = QUALITIES[quality]
    d = t.item(code)
    rec, recipes = _recipe(t, code, recipe) if quality == "crafted" else (None, [])
    pre = pool(t, code, ilvl, q, False, map_tier)
    suf = pool(t, code, ilvl, q, True, map_tier)
    odds = chances(t, code, ilvl, quality, pre, suf)
    out = {"base": {"code": code, "slug": base_slugs(t)[code], "name": clean(t.item_name(code)),
                    "type": d.type.strip(), "type_name": I._type_name(t, d.type), "qlvl": d.qlvl,
                    "magiclvl": d.magiclvl, "levelreq": d.levelreq, "qualities": _qualities(t, code)},
           "ilvl": ilvl, "quality": quality, "map_tier": map_tier,
           "affix_level": forge.affix_level(t, code, ilvl), "affix_level_words": _alvl_words(t, code, ilvl),
           "count": odds["count"], "notes": odds["notes"]}
    for key, p, suffix in (("prefixes", pre, False), ("suffixes", suf, True)):
        total = sum(w for _i2, _r, w in p)
        rows = []
        for idx, row, w in p[:CANDIDATES_MAX]:
            e = _affix_entry(t, suffix, idx, row, code, ilvl)
            e["weight"] = w
            e["per_pick"] = _pct(odds["per_pick"][(suffix, idx)])
            e["chance"] = _pct(odds["chance"][(suffix, idx)])
            rows.append(e)
        rows.sort(key=lambda e: (e["group"], e["level"], e["id"]))
        out[key] = rows
        out[f"{key}_weight"] = total
    if rec:
        out["recipe"], out["recipes"] = rec, recipes
    from .. import odds as odds_calc   # the odds calculator (D937.4): the tries each affix takes, what a try uses up
    odds_calc.affixes(t, out, odds["chance"], odds["combine"])
    # The automagic roll comes after the prefixes and suffixes, and the group test removes every candidate when one
    # of them has the base's auto prefix group (automagic-rolls-after-prefixes-and-suffixes, D911.1): the chance of
    # an automagic affix is the chance that no prefix or suffix of that group is on the item (D913.1).
    auto = _automagic(t, code, ilvl, q, map_tier, _no_group_chance(d.auto_prefix, pre, suf, odds["chance"]))
    if auto:
        out["automagic"] = auto
        if auto["chance_any"] is None:
            out["notes"].append("A prefix or suffix of this base has the automagic group's number, and the chance on "
                                "the item of such an affix is not worked out here, so the automagic chances are left "
                                "open.")
    return out


def _no_group_chance(group: int, pre: list, suf: list, chance: dict) -> Fraction | None:
    """P(no prefix or suffix of `group` is on the item). An item holds at most one affix of a group (the group
    test, 6FC331E0), so the chances of that group's affixes add up; None when one of them is left open."""
    some = Fraction(0)
    for suffix, p in ((False, pre), (True, suf)):
        for idx, r, _w in p[:CANDIDATES_MAX]:
            if group and _i(r.get("group")) == group:
                c = chance.get((suffix, idx))
                if c is None:
                    return None
                some += c
    return 1 - some


def _automagic(t: Tables, code: str, ilvl: int, q: int, map_tier: int | None, room: Fraction | None) -> dict | None:
    """The base's automagic affix (automagic-affix-from-the-base-group): one row of its Items autoprefix group,
    picked by the same weights, rolled after the prefixes and suffixes; `room` is the chance that none of them has
    its group (automagic-rolls-after-prefixes-and-suffixes), None when that is not worked out."""
    d = t.item(code)
    if not d.auto_prefix:
        return None
    ids = forge.automagic_ids(t, code, ilvl, q)
    rows = [(i, t.automagic_row(i)) for i in ids]
    ws = [(i, r, weight(t, r, code, map_tier)) for i, r in rows]
    ws = [x for x in ws if x[2] > 0]
    side = _Side(ws)
    out = []
    for i, r, w in ws:
        out.append({"id": i, "name": clean(t.automagic_name(i)), "lines": _lines(t, r, code, ilvl),
                    "level": _i(r.get("level")), "maxlevel": _i(r.get("maxlevel")), "levelreq": _i(r.get("levelreq")),
                    "weight": w, "chance": None if room is None else _pct(room * side.first_pick(i))})
    return {"group": d.auto_prefix, "rows": out, "settled": room is not None,
            "chance_any": None if room is None else _pct(room if out else Fraction(0))}


# ---------------------------------------------------------------------------------- the reverse lookup

_NUM = re.compile(r"\d+")
_WORD = re.compile(r"[a-z]+")
_RANGE = re.compile(r"\((\d+)-(\d+)\)|(\d+)")


def _stem(w: str) -> str:
    return w[:-1] if len(w) > 3 and w.endswith("s") else w


def _query(q: str) -> tuple[list[str], list[int]]:
    q = clean(q or "").lower().replace("'", "")
    return [_stem(w) for w in _WORD.findall(q)], [int(n) for n in _NUM.findall(q)]


def _numbers_ok(nums: list[int], lines: list[str]) -> bool:
    """Every number of the query is a number of the lines or inside one of their (lo-hi) ranges."""
    spans = []
    for ln in lines:
        for m in _RANGE.finditer(ln):
            lo, hi = (int(m.group(1)), int(m.group(2))) if m.group(1) else (int(m.group(3)), int(m.group(3)))
            spans.append((min(lo, hi), max(lo, hi)))
    return all(any(lo <= n <= hi for lo, hi in spans) for n in nums)


def _words_ok(words: list[str], text: str) -> bool:
    toks = [_stem(w) for w in _WORD.findall(clean(text).lower().replace("'", ""))]
    return all(any(tk.startswith(w) for tk in toks) for w in words)


def _signatures(t: Tables) -> dict[tuple, list[str]]:
    """The bases grouped by what the affix filters look at besides the affix level (their item types, class,
    whether they can have sockets at item level 99, whether they have a magic lvl): at item level 99 every base
    of one group has the same affixes with the same weights."""
    key = "_affix_signatures"
    if key not in t._extra:
        out: dict[tuple, list[str]] = {}
        for c in _bases(t):
            out.setdefault(_signature(t, c), []).append(c)
        t._extra[key] = out
    return t._extra[key]


def _signature(t: Tables, c: str) -> tuple:
    return (tuple(sorted(forge._types_of(t, c))), forge.wear_class(t, c), forge.max_sockets(t, c, forge.MAX_LEVEL) > 0,
            bool(t.item(c).magiclvl))


def first_ilvl(t: Tables, code: str, row: dict) -> int | None:
    """The lowest item level at which the affix level of this base reaches the affix's level (and not past its
    maxlevel), None when no item level does."""
    lvl, mx = _i(row.get("level")), _i(row.get("maxlevel"))
    al = _alvls(t, code)
    k = bisect.bisect_left(al, lvl)   # the affix level never falls as the item level rises
    if k == len(al) or (mx and al[k] > mx):
        return None
    return k + 1


def _alvls(t: Tables, code: str) -> list[int]:
    """The base's affix level at item levels 1-99 (forge.affix_level), kept per Tables."""
    key = ("_affix_alvls", code)
    if key not in t._extra:
        t._extra[key] = [forge.affix_level(t, code, il) for il in range(1, forge.MAX_LEVEL + 1)]
    return t._extra[key]


def search(t: Tables, query: str) -> dict:
    words, nums = _query(query)
    if not words and not nums:
        raise AffixError("type an affix name or a stat, like \"faster cast rate\" or \"+2 to sorceress skills\"")
    hits = []
    phrase = " ".join(clean(query or "").lower().split())
    for suffix in (False, True):
        rows = t.magic_suffixes if suffix else t.magic_prefixes
        for idx in range(1, len(rows)):
            row = t.magic_affix(suffix, idx)
            if row is None or _i(row.get("spawnable")) != 1 or _i(row.get("version")) == 0 or _i(row.get("frequency")) <= 0:
                continue
            name = clean(t.magic_affix_name(suffix, idx))
            lines = _lines(t, row, None, None)
            if not _words_ok(words, name + " " + " ".join(lines)) or not _numbers_ok(nums, lines):
                continue
            if not any(_ok_but_level(t, suffix, idx, codes[0], 6 if _i(row.get("rare")) == 3 else 4)
                       for codes in _signatures(t).values()):
                continue   # rolls on no base of the lookup (a map's affix)
            hay = " ".join([name] + lines).lower()
            hits.append((phrase not in hay, _i(row.get("level")), suffix, idx, row))
    total = len(hits)
    hits = [(suffix, idx, row) for _p, _l, suffix, idx, row in sorted(hits, key=lambda h: h[:4])[:SEARCH_MAX]]
    sigs = _signatures(t)
    slugs = base_slugs(t)
    pools: dict[tuple, tuple[int, int]] = {}
    out = []
    for suffix, idx, row in hits:
        e = _affix_entry(t, suffix, idx, row, None, None)
        e["types"] = [I._type_name(t, row.get(f"itype{k}", "")) for k in range(1, 8) if row.get(f"itype{k}", "").strip()]
        e["not_types"] = [I._type_name(t, row.get(f"etype{k}", "")) for k in range(1, 6) if row.get(f"etype{k}", "").strip()]
        q = 6 if _i(row.get("rare")) == 3 else 4
        on = []
        for sig, codes in sigs.items():
            if not _ok_but_level(t, suffix, idx, codes[0], q):   # the same for every base of the group
                continue
            firsts = [(first_ilvl(t, c, row), c) for c in codes]
            firsts = [(il, c) for il, c in firsts if il is not None]
            if not firsts:
                continue
            legal = [c for _il, c in firsts]
            il, best = min(firsts, key=lambda x: (x[0], t.item(x[1]).qlvl, clean(t.item_name(x[1]))))
            pk = (sig, suffix, q)
            if pk not in pools:
                p = pool(t, codes[0], forge.MAX_LEVEL, q, suffix)
                pools[pk] = (sum(w for _a, _b, w in p), next((w for a, _b, w in p if a == idx), 0))
            tot, w = pools[pk]
            if not w:   # a maxlevel below 99: no weight at item level 99; share at its first item level
                p = pool(t, best, il, q, suffix)
                tot, w = sum(x[2] for x in p), next((x[2] for x in p if x[0] == idx), 0)
            types = sorted({t.item(c).type.strip() for c in legal})
            on.append({"types": [I._type_name(t, ty) for ty in types], "bases": len(legal), "from_ilvl": il,
                       "best": {"slug": slugs[best], "name": clean(t.item_name(best)), "from_ilvl": il},
                       "per_pick": _pct(Fraction(w, tot)) if tot else None,
                       "at_ilvl": forge.MAX_LEVEL if pools[pk][1] else il})
        on.sort(key=lambda x: (-(x["per_pick"] or 0), x["from_ilvl"], x["types"]))
        e["on"] = on
        if on:
            top = on[0]
            e["best"] = {**top["best"], "per_pick": top["per_pick"], "at_ilvl": top["at_ilvl"]}
        out.append(e)
    return {"query": query, "results": out, "total": total, "shown": len(out)}


def _ok_but_level(t: Tables, suffix: bool, idx: int, code: str, q: int) -> bool:
    """The affix passes every filter but the level ones on this base (sockets as at item level 99)."""
    key = ("_affix_ok_but_level", suffix, code, q)
    if key not in t._extra:
        t._extra[key] = frozenset(f[0] for f in _legal(t, suffix, code, None, q))
    return idx in t._extra[key]


# ---------------------------------------------------------------------------------- the odds
#
# PD2's affix roll (ProjectDiablo 103890F0, affix-pick-by-weight-and-group, D905.3): the candidates are the affixes
# of one kind that pass the filters and whose group is not the group of any prefix or suffix already on the item
# (D2Game 6FC331E0, both kinds, groups only), at most 511 in table order; r is uniform over 0..total weight
# (D2Game 6FC21480 with total + 1) and the list is walked subtracting weights, so a candidate has
# weight / (total + 1) and the last one in table order (weight + 1) / (total + 1).

CANDIDATES_MAX = 511   # 1038942B


class _Side:
    """One kind's candidates for the odds: per group its affixes in table order and their weights."""

    def __init__(self, p: list[tuple[int, dict, int]]):
        p = p[:CANDIDATES_MAX]
        self.ids = [idx for idx, _r, _w in p]
        self.w = {idx: w for idx, _r, w in p}
        self.group = {idx: _i(r.get("group")) for idx, r, _w in p}
        self.gw: dict[int, int] = {}
        self.last_of: dict[int, int] = {}       # group -> its last affix in table order
        for idx in self.ids:
            g = self.group[idx]
            self.gw[g] = self.gw.get(g, 0) + self.w[idx]
            self.last_of[g] = idx
        self.total = sum(self.gw.values())
        # groups in the order their last affix stands, from the end: the last candidate of what is left
        self.by_last = sorted(self.gw, key=lambda g: -self.ids.index(self.last_of[g]))

    def groups(self) -> list[int]:
        return list(self.gw)

    def bonus_group(self, gone: tuple) -> int | None:
        return next((g for g in self.by_last if g not in gone), None)

    def draws(self, depth: int, gone0: frozenset = frozenset()) -> list[dict[tuple[int, bool], Fraction]]:
        """For k = 1..depth: P(group g is among the first k picks, taken while it held the last candidate (True) or
        not), picking from this side alone with the groups `gone0` already taken."""
        acc: list[dict[tuple[int, bool], Fraction]] = [dict() for _ in range(depth)]

        def walk(gone: tuple, total: int, prob: Fraction, d: int) -> None:
            if d == depth:
                return
            b = self.bonus_group(gone + tuple(gone0))
            if b is None:
                return
            denom = total + 1
            for g, w in self.gw.items():
                if g in gone or g in gone0:
                    continue
                bonus = g == b
                p = prob * Fraction(w + bonus, denom)
                for k in range(d, depth):
                    acc[k][(g, bonus)] = acc[k].get((g, bonus), Fraction(0)) + p
                walk(gone + (g,), total - w, p, d + 1)

        walk((), self.total - sum(self.gw.get(g, 0) for g in gone0), Fraction(1), 0)
        return acc

    def affix_chance(self, idx: int, drawn: dict[tuple[int, bool], Fraction]) -> Fraction:
        """P(this affix is on the item) from its group's draw chances."""
        g, w = self.group[idx], self.w[idx]
        plain = drawn.get((g, False), Fraction(0)) * Fraction(w, self.gw[g])
        last = self.last_of[g] == idx
        bonus = drawn.get((g, True), Fraction(0)) * Fraction(w + last, self.gw[g] + 1)
        return plain + bonus

    def first_pick(self, idx: int) -> Fraction:
        """The chance of this affix on a pick from an empty item."""
        last = self.ids[-1] == idx
        return Fraction(self.w[idx] + last, self.total + 1)


def _magic(code_forced: bool, pre: _Side, suf: _Side) -> tuple[dict, dict]:
    """Magic item (D2Game 6FC303C0 through ProjectDiablo 103855D0, magic-items-get-both-affixes-at-high-item-level):
    a prefix roll on a coin (forced: always), then a suffix roll, on a coin if a prefix came and always if none did
    (forced: always). The coin is thrown before the candidates are looked at (103891D0)."""
    out: dict = {}
    p_try = Fraction(1) if code_forced else Fraction(1, 2)
    have_pre = bool(pre.ids)
    for idx in pre.ids:
        out[(False, idx)] = p_try * pre.first_pick(idx)
    p_none = 1 - p_try if have_pre else Fraction(1)
    s_after = Fraction(1) if code_forced else Fraction(1, 2)
    # a suffix of the prefix's group is not a candidate (6FC331E0 reads the prefix slot)
    by_group: dict[int, Fraction] = {}
    for idx in pre.ids:
        g = pre.group[idx]
        by_group[g] = by_group.get(g, Fraction(0)) + out[(False, idx)]
    for idx in suf.ids:
        c = p_none * suf.first_pick(idx)
        for g, pg in by_group.items():
            if g == suf.group[idx]:
                continue
            if g in suf.gw:
                gone = suf.draws(1, frozenset({g}))[0]
                c += pg * s_after * suf.affix_chance(idx, gone)
            else:
                c += pg * s_after * suf.first_pick(idx)
        out[(True, idx)] = c
    p_pre = p_try if have_pre else Fraction(0)
    p_suf = (p_none + p_pre * s_after) if suf.ids else Fraction(0)
    return out, {"prefix": p_pre, "suffix": p_suf, "p_try": p_try, "s_after": s_after}


def _rare_sides(n: int, gp: int, gs: int) -> dict[tuple[int, int], Fraction]:
    """The rare roll's prefix and suffix counts for n affixes (D2Game 6FC35240, rare-and-crafted-affix-counts): a coin
    while both kinds are open (low bit 1: a suffix), else the open kind; a kind closes at 3, or when its roll finds no
    candidate (after its gp or gs groups are taken); the loop counts affixes made and stops at n or with both closed."""
    out: dict[tuple[int, int], Fraction] = {}

    def go(p: int, s: int, op: bool, os_: bool, prob: Fraction) -> None:
        if p + s >= n or not (op or os_):
            out[(p, s)] = out.get((p, s), Fraction(0)) + prob
            return
        sides = [(True, Fraction(1, 2)), (False, Fraction(1, 2))] if op and os_ else [(not op, Fraction(1))]
        for is_suf, ch in sides:
            if is_suf:
                if s < gs:
                    go(p, s + 1, op, s + 1 < 3, prob * ch)
                else:
                    go(p, s, op, False, prob * ch)
            else:
                if p < gp:
                    go(p + 1, s, p + 1 < 3, os_, prob * ch)
                else:
                    go(p, s, False, os_, prob * ch)

    go(0, 0, True, True, Fraction(1))
    return out


def _crafted_sides(n: int) -> dict[tuple[int, int], Fraction]:
    """The crafted roll's prefix and suffix tries for n affixes (D2Game 6FC34BF0, rare-and-crafted-affix-counts): n
    passes; 3 prefixes force a suffix, 3 suffixes a prefix, else a coin (low bit set: a suffix). A try whose roll finds
    no candidate still counts for its kind and gives nothing (6FC34D88, 6FC34E53)."""
    out: dict[tuple[int, int], Fraction] = {}

    def go(p: int, s: int, left: int, prob: Fraction) -> None:
        if not left:
            out[(p, s)] = out.get((p, s), Fraction(0)) + prob
            return
        if p >= 3:
            go(p, s + 1, left - 1, prob)
        elif s >= 3:
            go(p + 1, s, left - 1, prob)
        else:
            go(p, s + 1, left - 1, prob / 2)
            go(p + 1, s, left - 1, prob / 2)

    go(0, 0, n, Fraction(1))
    return out


def _count_dist(t: Tables, code: str, ilvl: int, quality: str) -> dict[int, Fraction]:
    if quality == "rare":   # PD2's count, each value equally likely (rare-affix-count-by-item-level)
        lo, hi = forge.rare_affix_range(t, code, ilvl)
        return {k: Fraction(1, hi - lo + 1) for k in range(lo, hi + 1)}
    lo, hi = forge.crafted_affix_range(ilvl)   # seed % 5, held up to the item level's least (6FC34C62)
    out = {k: Fraction(1, 5) for k in range(lo + 1, hi + 1)}
    out[lo] = Fraction(lo + 1, 5)
    return out


def _side_chances(side: _Side, dist: dict[int, Fraction], suffix: bool, into: dict) -> None:
    """P(each affix of the side) given the distribution of how many picks the side gets."""
    depth = max((k for k, p in dist.items() if p), default=0)
    if not depth or not side.ids:
        for idx in side.ids:
            into[(suffix, idx)] = Fraction(0)
        return
    by_k = side.draws(depth)
    for idx in side.ids:
        into[(suffix, idx)] = sum((p * side.affix_chance(idx, by_k[k - 1]) for k, p in dist.items() if k and p),
                                  Fraction(0))


def _pct_words(x: Fraction) -> str:
    v = float(x) * 100
    return f"{v:.4g}%"


def chances(t: Tables, code: str, ilvl: int, quality: str, pre_pool: list, suf_pool: list) -> dict:
    """{"chance": {(suffix, id): Fraction or None}, "per_pick": {...}, "count": {...}, "notes": [...], "combine"}:
    `combine` is what the odds calculator's chance of several affixes on one item needs besides the pools (D989.2):
    {"kind": "magic", "p_try", "s_after"} (the prefix roll's chance, and the suffix roll's after a prefix), {"kind":
    "slots", "pairs": {(prefixes, suffixes): chance}} for a rare or crafted item, or None when the chance on the item
    is left open."""
    pre, suf = _Side(pre_pool), _Side(suf_pool)
    notes: list[str] = []
    chance: dict = {}
    count: dict = {"lines": []}
    if len(pre_pool) > CANDIDATES_MAX or len(suf_pool) > CANDIDATES_MAX:
        notes.append(f"More than {CANDIDATES_MAX} affixes of one kind can roll here; the game looks only at the first "
                     f"{CANDIDATES_MAX} in table order, and so does this list.")
    if quality == "magic":
        forced_from = forge.magic_forced_level(t, code)
        forced = forced_from is not None and ilvl >= forced_from
        chance, kinds = _magic(forced, pre, suf)
        combine = {"kind": "magic", "p_try": kinds["p_try"], "s_after": kinds["s_after"]}
        count["prefix"], count["suffix"] = _pct(kinds["prefix"]), _pct(kinds["suffix"])
        if forced:
            count["lines"].append(f"From item level {forced_from} PD2 gives this base both a prefix and a suffix "
                                  "whenever one can roll.")
        else:
            count["lines"].append("A prefix on a coin toss; then a suffix on a coin toss if a prefix came, always if "
                                  "none did" + (f" (from item level {forced_from} both always)" if forced_from is not None else "")
                                  + f": a prefix {_pct_words(kinds['prefix'])}, a suffix {_pct_words(kinds['suffix'])} of the time.")
        if forced_from is None:
            notes.append("The item types PD2's magic roll names have moved in these tables, so its forced level is not "
                         "applied here.")
    else:
        dist = _count_dist(t, code, ilvl, quality)
        shared = set(pre.gw) & set(suf.gw)
        count["affixes"] = {str(k): _pct(p) for k, p in sorted(dist.items())}
        sides: dict[tuple[int, int], Fraction] = {}
        for n, pn in dist.items():
            part = _rare_sides(n, len(pre.gw), len(suf.gw)) if quality == "rare" else _crafted_sides(n)
            for k, p in part.items():
                sides[k] = sides.get(k, Fraction(0)) + pn * p
        kp: dict[int, Fraction] = {}
        ks: dict[int, Fraction] = {}
        for (p, s), pr in sides.items():
            kp[min(p, len(pre.gw))] = kp.get(min(p, len(pre.gw)), Fraction(0)) + pr
            ks[min(s, len(suf.gw))] = ks.get(min(s, len(suf.gw)), Fraction(0)) + pr
        count["prefixes"] = {str(k): _pct(p) for k, p in sorted(kp.items())}
        count["suffixes"] = {str(k): _pct(p) for k, p in sorted(ks.items())}
        lo, hi = min(dist), max(dist)
        what = "A rare" if quality == "rare" else "A crafted item"
        count["lines"].append(f"{what} of item level {ilvl} gets " + (f"{lo}" if lo == hi else f"{lo} to {hi}")
                              + " random affixes, at most 3 prefixes and 3 suffixes" +
                              (", each count equally likely." if quality == "rare" and lo != hi else
                               "." if lo == hi else f": {', '.join(f'{k} {_pct_words(p)}' for k, p in sorted(dist.items()))}."))
        unsettled = None
        if shared:
            unsettled = ("A prefix and a suffix group have the same number on this base, so they exclude each other; "
                         "the chance on the item is not worked out for that case. The chance of each pick is.")
        elif quality == "crafted" and len(pre.gw) < 3 and any(p > len(pre.gw) >= 1 for (p, _s), pr in sides.items() if pr):
            unsettled = ("A crafted item can try for more prefixes than this base has groups; what the game does then "
                         "was not read, so the chance on the item is not worked out. The chance of each pick is.")
        if unsettled:
            notes.append(unsettled)
            chance = {(sfx, idx): None for sfx, side in ((False, pre), (True, suf)) for idx in side.ids}
            combine = None
        else:
            combine = {"kind": "slots", "pairs": sides}
            _side_chances(pre, kp, False, chance)
            _side_chances(suf, ks, True, chance)
    per_pick = {(False, idx): pre.first_pick(idx) for idx in pre.ids}
    per_pick.update({(True, idx): suf.first_pick(idx) for idx in suf.ids})
    return {"chance": chance, "per_pick": per_pick, "count": count, "notes": notes, "combine": combine}
