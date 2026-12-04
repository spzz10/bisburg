"""Every rune and gem with what it does in a socket (Forge #1240, D1240.1-D1240.4): the rows of Gems.txt, each with
its name, the level it asks for (Misc.txt levelreq), its mods in a weapon, in a helm or body armor and in a shield
(the row's weaponMod, helmMod and shieldMod columns), the cube recipes that make it and, for a rune, the runewords
that take it.

Nothing new is ruled here. The mods are the tooltip's (tooltip.gem_stats: the Gems.txt row for the item's
gemapplytype, 0 weapon, 1 helm and armor, 2 shield; tooltip.stat_lines: the game's words); the recipes are read as
the rune finder reads its rune upgrades (gamedata.runewords.rune_upgrades, D1024.3), for gems too; the runewords are
the runeword reference's (enabled Runes.txt rows, gamedata.runewords.enabled and slug); a recipe's cube page is
reference.recipe_slugs'.

Pure: works on a loaded Tables and opens nothing else.
"""

from __future__ import annotations

from .. import forge
from ..tables import Tables
from ..tooltip import GEM_SLOTS, clean, gem_stats, stat_lines
from . import cube as C
from . import dropfinder as DF
from . import items as I
from . import runewords as RW
from .common import num

SLOT_NAMES = {"weapon": "Weapon", "helm": "Armor or helm", "shield": "Shield"}   # gamedata.items _SLOT_LABEL
GRADE_TYPES = ("gem0", "gem1", "gem2", "gem3", "gem4")   # ItemTypes' Chipped ... Perfect Gem: the grade words
NOTES = (
    "In a socket a rune or gem gives the mods of its Gems.txt row for the item's kind: a weapon's (weaponMod), "
    "a helm's or body armor's (helmMod) or a shield's (shieldMod). A range is the table's own: the game gives the "
    "whole range (5-30 fire damage), it is not rolled.",
    "Required level: the rune's or gem's own (Misc.txt levelreq). A socketed item asks for the highest of its "
    "own level and the levels of what is in its sockets.",
    "Made by: every recipe of CubeMain.txt that is switched on, makes this rune or gem alone, has no op and no class, "
    "and whose inputs are all item codes, as the rune finder reads its upgrades. The inputs are what the game "
    "reads; a recipe's description (written by the table's authors) can name more. The rows that also keep a key "
    "or another item (a second output) are left out; each such row is counted.",
)


def _grade_words(t: Tables) -> list[str]:
    out = []
    for code in GRADE_TYPES:
        name = str((t.type_row.get(code) or {}).get("ItemType") or code).strip()
        out.append(name[:-4] if name.lower().endswith(" gem") else name)
    return out


def _recipes(t: Tables, codes: set[str]) -> tuple[dict[str, list[dict]], dict[str, int]]:
    """code -> the recipes that make it ({"row", "inputs": [{code, name, qty}], "cube": slug, "ladder"?}), and
    code -> how many switched-on rows make it beside a second output (left out). The rune finder's rule
    (runewords.rune_upgrades) for every code, not only runes: a test checks that the runes' rows are its rows."""
    from .. import reference   # reference imports gamedata modules
    slugs = reference.recipe_slugs(t)
    out: dict[str, list[dict]] = {}
    extra: dict[str, int] = {}
    for i, r in enumerate(t.extra("CubeMain.txt")):
        if num(r.get("enabled", "")) == 0 or r.get("op", "").strip() or r.get("class", "").strip():
            continue
        o = C._split(r.get("output", ""))
        second = [C._split(r.get(c, ""))[0] for c in ("output b", "output c") if r.get(c, "").strip()]
        made = [x for x in [o[0] if len(o) == 1 else None, *second] if x in codes]
        if len(o) != 1 or o[0] not in codes or second:
            for x in made:
                extra[x] = extra.get(x, 0) + 1
            continue
        ins, ok = [], True
        for col in C.INPUTS:
            parts = C._split(r.get(col, ""))
            if not parts or not parts[0]:
                continue
            code, qty = parts[0], 1
            for q in parts[1:]:
                k, _, v = q.partition("=")
                if k.strip() == "qty":
                    qty = num(v, 1)
                elif k.strip():
                    ok = False
            if code in t.type_row or t.item(code) is None:
                ok = False
            ins.append({"code": code, "name": clean(t.item_name(code)) if t.item(code) else code, "qty": qty})
        if not ok or not ins:
            continue
        got = out.setdefault(o[0], [])
        if any(x["inputs"] == ins for x in got):   # a repeat of the same inputs: kept once, the first
            continue
        rec: dict = {"row": i + 1, "inputs": ins}
        if i + 1 in slugs:
            rec["cube"] = slugs[i + 1]
        if num(r.get("ladder", "")):
            rec["ladder"] = num(r.get("ladder", ""))
        got.append(rec)
    return out, extra


def _runewords(t: Tables) -> dict[str, list[dict]]:
    """rune code -> the runewords that take it ({"slug", "name", "count"}: count = how many times one version
    takes it, the most of its versions), by name; a runeword's page is /runewords/<slug> (runewords.slug)."""
    out: dict[str, dict[str, dict]] = {}
    for r in t.runes:
        if not RW.enabled(r):
            continue
        name = I._rw_name(t, r)
        s = RW.slug(name)
        runes = forge.runes_of(r)
        for code in set(runes):
            e = out.setdefault(code, {}).setdefault(s, {"slug": s, "name": clean(name), "count": 0})
            e["count"] = max(e["count"], runes.count(code))
    return {c: sorted(v.values(), key=lambda e: e["name"].lower()) for c, v in out.items()}


def _drop_slugs(t: Tables) -> dict:
    """Rune code -> its drop finder page slug (`/drops/item/<slug>`, D1399.1); none when the build's tables have no
    treasure classes for the drop finder to read."""
    try:
        items = DF.index(t)["items"]
    except ValueError:
        return {}
    return {e["code"]: e["slug"] for e in items if e.get("kind") == "rune"}


def table(t: Tables) -> dict:
    """{"runes": [...], "gems": [...], "slots", "gem_types", "grades", "counts", "notes"}: every Gems.txt row, the
    runes in their table order (El first), the gems by type and grade, each with its required level, its lines per
    slot, the recipes that make it and a rune's runewords."""
    rows = list(t.gems.items())   # Gems.txt order, the rows with a code
    codes = {c for c, _ in rows}
    made, extra = _recipes(t, codes)
    rws = _runewords(t)
    grades = _grade_words(t)
    runes: list[dict] = []
    gems: list[dict] = []
    types: list[dict] = []
    rank: dict[str, int] = {}
    drops = _drop_slugs(t)
    for code, _row in rows:
        d = t.item(code)
        e: dict = {"code": code, "name": clean(t.item_name(code)) if d else code,
                   "level": int(d.levelreq) if d else 0,
                   "slots": {s: stat_lines(t, gem_stats(t, code, i)) for i, s in enumerate(GEM_SLOTS)},
                   "made_by": made.get(code, [])}
        if extra.get(code):
            e["left_out"] = extra[code]
        if d is not None and RW.is_rune(t, code):
            e["number"] = len(runes) + 1
            e["runewords"] = rws.get(code, [])
            if drops.get(code):
                e["drops"] = drops[code]            # its drop finder page, /drops/item/<slug> (D1399.1)
            runes.append(e)
            continue
        ty = d.type.strip() if d else ""
        if ty not in rank:
            rank[ty] = 0
            types.append({"code": ty, "name": str((t.type_row.get(ty) or {}).get("ItemType") or ty).strip()})
        rank[ty] += 1
        e["type"] = ty
        e["grade"] = rank[ty]
        gems.append(e)
    return {"runes": runes, "gems": gems,
            "slots": [{"key": s, "name": SLOT_NAMES[s]} for s in GEM_SLOTS],
            "gem_types": types,
            "grades": [{"grade": i + 1, "name": g} for i, g in enumerate(grades)],
            "counts": {"rows": len(rows), "runes": len(runes), "gems": len(gems),
                       "runewords": len({s for v in rws.values() for s in (e["slug"] for e in v)})},
            "notes": list(NOTES)}
