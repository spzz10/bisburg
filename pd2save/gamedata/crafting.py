"""The crafting calculator (Forge #1108, D1108.1-D1108.4): what a crafting recipe makes of a base for a character level
and an input item level: the crafted item's item level and affix level, the recipe's fixed mods, every prefix and
suffix that can roll with its range and chance, how many random affixes it gets, its required level, and the
affixes the chosen levels do not reach yet with the level that brings each.

No rule is written here again; every one is the forge's or the affix lookup's, read from the installed build's code:
- the recipes: forge.craft_recipes (CubeMain rows whose output is crafted, the rows a base can go into);
- the output's item level: forge.cube_output_ilvl (brain entry cube-output-item-level, D2Game 6FC92289);
- the affix level and the pool, the count and the chances: pd2save.gamedata.affixes.lookup as a crafted item
  (affix-level-from-item-level, rare-and-crafted-affix-counts, affix-slots-of-rare-and-crafted-items);
- the item level an affix first rolls at: affixes.first_ilvl;
- the required level: the highest levelreq of the affixes on the item, at least the base's own, with no crafted
  bonus (crafted-item-level-requirement-no-bonus, D2Common 6FD76473; pd2save.affixmatch.level_requirement).

Pure: works on a loaded Tables and opens nothing else.
"""

from __future__ import annotations

from .. import forge
from ..tables import Tables
from ..tooltip import clean
from . import affixes as A
from . import items as I

DEFAULT_CLVL = 80
DEFAULT_ILVL = 80
KEEP = ("id", "kind", "name", "lines", "level", "maxlevel", "levelreq", "group", "chance", "class", "classlevelreq",
        "only")


class CraftError(ValueError):
    pass


def _family(label: str) -> str:
    """The recipe's family as its CubeMain description names it: the first word after "->" ("blood gloves" -> Blood)."""
    out = label.split("->")[-1].strip() if "->" in label else ""
    w = out.split()[0] if out else ""
    return w[:1].upper() + w[1:] if w else "Other"


def _recipes(t: Tables) -> list[dict]:
    """Every crafting recipe once (forge.craft_recipes, no base: identical rows listed once), in file order."""
    return forge.craft_recipes(t)


def _bases_of(t: Tables) -> dict[int, list[str]]:
    """recipe id -> the bases it takes (the affix lookup's bases that can be crafted), kept per Tables."""
    key = "_craft_bases_of"
    if key not in t._extra:
        out: dict[int, list[str]] = {}
        for c in A._bases(t):
            if "crafted" not in A._qualities(t, c):
                continue
            for eth in (False, True):
                for r in forge.craft_recipes(t, c, eth):
                    if r["ethereal"] == eth:
                        out.setdefault(r["id"], []).append(c)
        t._extra[key] = out
    return t._extra[key]


def takes_key(r: dict) -> str:
    """The key of a recipe's bases in the index: its first input's type, and ",eth" for an ethereal one."""
    return r["takes"] + (",eth" if r["ethereal"] else "")


def index(t: Tables) -> dict:
    """The recipes by family, each with its output item level columns and the key of its bases in
    `takes` (the recipes of one first input take the same bases), and the bases' names."""
    bases_of = _bases_of(t)
    slugs = A.base_slugs(t)
    recipes, families, bases, groups = [], {}, {}, {}
    for r in _recipes(t):
        takes = bases_of.get(r["id"]) or []
        if not takes:
            continue
        row = forge._cube(t)[r["id"]]
        fam = _family(r["label"])
        recipes.append({"id": r["id"], "label": r["label"], "family": fam, "takes": r["takes"],
                        "type_name": I._type_name(t, r["takes"]), "ethereal": r["ethereal"],
                        "max_ilvl": r["max_ilvl"],
                        "lvl": forge._i(row.get("lvl")), "plvl": forge._i(row.get("plvl")),
                        "ilvl": forge._i(row.get("ilvl")), "bases": takes_key(r)})
        groups.setdefault(takes_key(r), takes)
        families.setdefault(fam, []).append(r["id"])
        for c in takes:
            if c not in bases:
                d = t.item(c)
                bases[c] = {"code": c, "slug": slugs[c], "name": clean(t.item_name(c)), "qlvl": d.qlvl,
                            "levelreq": d.levelreq, "tier": A._tier(t, c)}
    return {"recipes": recipes, "families": [{"name": k, "recipes": v} for k, v in families.items()],
            "takes": groups, "bases": bases, "default_clvl": DEFAULT_CLVL, "default_ilvl": DEFAULT_ILVL, "max_level": forge.MAX_LEVEL}


def recipe_of_row(t: Tables, row: int) -> int | None:
    """The calculator's recipe id for CubeMain row `row` (0-based, forge._cube): the listed recipe of the same
    first input, ethereal input and mods (forge.craft_key; craft_recipes lists such rows once, under the first),
    when the index has it (a recipe no base can go into is not listed); None for any other row (D1126.3)."""
    key = "_craft_recipe_of_row"
    if key not in t._extra:
        cube = forge._cube(t)
        listed = {r["id"] for r in index(t)["recipes"]}
        t._extra[key] = {forge.craft_key(cube[r["id"]]): r["id"] for r in _recipes(t) if r["id"] in listed}
    cube = forge._cube(t)
    if not 0 <= row < len(cube):
        return None
    r = cube[row]
    if r.get("enabled", "").strip() != "1" or not r.get("output", "").strip().strip('"').endswith(",crf"):
        return None
    return t._extra[key].get(forge.craft_key(r))


def _recipe(t: Tables, recipe: int) -> dict:
    r = next((x for x in _recipes(t) if x["id"] == recipe), None)
    if r is None or not _bases_of(t).get(recipe):
        raise CraftError("no such crafting recipe")
    return r


def _level_needed(row: dict, want: int, fixed: int, char: bool) -> int | None:
    """The lowest character level (char) or input item level (not char), the other held at `fixed`, at which the
    recipe's output item level reaches `want`; None when no level up to 99 does."""
    for n in range(1, forge.MAX_LEVEL + 1):
        got = forge.cube_output_ilvl(row, fixed, n) if char else forge.cube_output_ilvl(row, n, fixed)
        if got >= want:
            return n
    return None


def _locked(t: Tables, code: str, alvl: int, row: dict, clvl: int, ilvl: int, max_out: int) -> list[dict]:
    """The affixes that roll on this crafted base at some item level but need a higher affix level than this one,
    each with the output item level that first reaches it and the character level (at this input item level) or the
    input item level (at this character level) that gives it."""
    out = []
    for suffix in (False, True):
        for f in A._legal(t, suffix, code, None, A.QUALITIES["crafted"]):
            idx, arow, lvl = f[0], f[1], f[2]
            if lvl <= alvl or A.weight(t, arow, code) <= 0:
                continue
            first = A.first_ilvl(t, code, arow)
            if first is None:
                continue
            e = {k: v for k, v in A._affix_entry(t, suffix, idx, arow, code, None).items() if k in KEEP}
            e["unlock_ilvl"] = first
            e["reachable"] = first <= max_out
            e["unlock_clvl"] = _level_needed(row, first, ilvl, True)
            e["unlock_input_ilvl"] = _level_needed(row, first, clvl, False)
            out.append(e)
    out.sort(key=lambda e: (e["level"], e["kind"], e["group"], e["id"]))
    return out


def _lowest_req(rows: dict, n: int) -> int:
    """The lowest requirement an item of n affixes can have: per kind the smallest levelreq of each group, the item
    taking k of the prefixes' and n - k of the suffixes' smallest (at most 3 a kind, one affix a group)."""
    best = None
    for k in range(0, min(3, n) + 1):
        if n - k > 3:
            continue
        p, s = rows["prefixes"], rows["suffixes"]
        if k > len(p) or n - k > len(s):
            continue
        v = max(p[:k] + s[:n - k] + [0])
        best = v if best is None else min(best, v)
    return best if best is not None else 0


def _group_mins(entries: list[dict]) -> list[int]:
    g: dict[int, int] = {}
    for e in entries:
        k = int(e.get("group") or 0)
        g[k] = min(g.get(k, 10 ** 6), int(e.get("levelreq") or 0))
    return sorted(g.values())


def _parts(row: dict, clvl: int, ilvl: int) -> dict:
    """The terms forge.cube_output_ilvl adds, for the page to show the sum (the total is the forge's)."""
    lvl, plvl, il = forge._i(row.get("lvl")), forge._i(row.get("plvl")), forge._i(row.get("ilvl"))
    if lvl:
        return {"lvl": lvl}
    return {"plvl": plvl, "from_clvl": plvl * clvl // 100, "ilvl": il, "from_input": il * ilvl // 100}


def calc(t: Tables, recipe: int, base: str, clvl: int = DEFAULT_CLVL, ilvl: int = DEFAULT_ILVL) -> dict:
    if not 1 <= clvl <= forge.MAX_LEVEL:
        raise CraftError(f"character level must be 1-{forge.MAX_LEVEL}")
    if not 1 <= ilvl <= forge.MAX_LEVEL:
        raise CraftError(f"input item level must be 1-{forge.MAX_LEVEL}")
    r = _recipe(t, recipe)
    code = A.find_base(t, base)
    if code is None or code not in _bases_of(t)[recipe]:
        raise CraftError("that recipe does not take this base")
    row = forge._cube(t)[recipe]
    out_ilvl = forge.cube_output_ilvl(row, ilvl, clvl)
    try:
        look = A.lookup(t, code, out_ilvl, "crafted", recipe)
    except A.AffixError as e:
        raise CraftError(str(e))
    alvl = look["affix_level"]
    pre = [{k: v for k, v in e.items() if k in KEEP} for e in look["prefixes"]]
    suf = [{k: v for k, v in e.items() if k in KEEP} for e in look["suffixes"]]
    lo_n, hi_n = forge.crafted_affix_range(out_ilvl)
    d = t.item(code)
    every = pre + suf
    top = max([int(e.get("levelreq") or 0) for e in every] + [0])
    low = _lowest_req({"prefixes": _group_mins(pre), "suffixes": _group_mins(suf)}, lo_n) if every else 0
    rec = look.get("recipe") or {}
    return {"recipe": {"id": recipe, "label": r["label"], "family": _family(r["label"]), "takes": r["takes"],
                       "type_name": I._type_name(t, r["takes"]),
                       "ethereal": r["ethereal"], "lines": rec.get("lines") or [], "uses": rec.get("uses") or [],
                       "output_ilvl": rec.get("output_ilvl") or A._output_ilvl_words(row), "max_ilvl": r["max_ilvl"]},
            "base": {"code": code, "slug": look["base"]["slug"], "name": look["base"]["name"],
                     "type_name": look["base"]["type_name"], "qlvl": d.qlvl, "magiclvl": d.magiclvl,
                     "levelreq": d.levelreq},
            "clvl": clvl, "input_ilvl": ilvl, "ilvl": out_ilvl, "ilvl_parts": _parts(row, clvl, ilvl),
            "affix_level": alvl,
            "affix_level_words": look["affix_level_words"],
            "affixes": {"min": lo_n, "max": hi_n, "lines": (look.get("count") or {}).get("lines") or []},
            "required_level": {"min": max(d.levelreq, low), "max": max(d.levelreq, top), "base": d.levelreq},
            "prefixes": pre, "suffixes": suf,
            "locked": _locked(t, code, alvl, row, clvl, ilvl, r["max_ilvl"]),
            "notes": look.get("notes") or []}
