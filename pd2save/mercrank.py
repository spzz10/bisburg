"""Every item a mercenary can wear in one slot, ranked (Forge card #874, D874.1-D874.4).

The candidates are every unique and set item the build has (on the row's own base) and every runeword (on one
base each: the highest-quality-level base of that slot that the mercenary meets the requirements of), all as the
item forge makes them (perfect rolls, not ethereal, no sockets but a runeword's). Each one is measured the way
`merc_whatif` measures one item (the caller's `measure`), and ranked by the planner's order for mercenary items
(`minmax.score`, D307.2). Stdlib only, like the rest of pd2save.
"""

from __future__ import annotations

import random
import re
import time
from types import SimpleNamespace

from . import forge as fg
from . import merc as mercmod
from . import minmax
from .sheet import BASE_MAX_RES
from .tables import Tables

# The slot words the chat may use, to Inventory.txt body locations (merc.SLOT_NAMES).
SLOTS = {
    "head": 1,
    "helm": 1,
    "helmet": 1,
    "torso": 3,
    "armor": 3,
    "armour": 3,
    "body": 3,
    "body armor": 3,
    "chest": 3,
    "weapon": 4,
    "right hand": 4,
    "left hand": 5,
    "shield": 5,
    "off-hand": 5,
    "offhand": 5,
    "quiver": 5,
    "belt": 8,
    "feet": 9,
    "boots": 9,
    "gloves": 10,
}
TOP = 5  # entries given by default
MAX_TOP = 15
EXAMPLES = 5  # names given per reason something was left out
BUDGET = 20.0  # CPU seconds the measuring may use; the chat's save-host request times out at 30 s
KINDS = ("unique", "set", "runeword")
RANKED_BY = (
    f"the planner's order for mercenary items (D307.2), for mapping and farming (each Hell resistance "
    f"counted up to {BASE_MAX_RES}): first what the item does for the character through the mercenary's "
    f"auras (attack or cast frames, resistances, skill level, damage, hit recovery, life), then the "
    f"mercenary's own attack frames, Hell resistances, damage per hit, hit recovery and life, each against "
    f"what it wears now. Not weighed: auras and curses that work on the monsters, life or mana leech, "
    f"crushing blow, open wounds, magic find, defense, block, mana, run speed, prices and whether it can be "
    f"found or traded"
)
MADE_AS = (
    "each item as the item forge makes it: perfect rolls, not ethereal, no sockets; uniques and set items on "
    "their own base; a runeword on the highest-level base of the slot the mercenary can wear"
)


_NEEDS = re.compile(
    r"needs (level|strength|dexterity) (\d+); the mercenary has (\d+)$"
)  # merc.worn_problems's words over sheet.place_on_merc


class RankError(ValueError):
    """A question the ranking cannot answer (shown to the asker)."""


def slot_loc(word: str) -> int:
    w = " ".join(str(word or "").strip().lower().replace("_", " ").split())
    if w in SLOTS:
        return SLOTS[w]
    raise RankError(f"slot must be one of: {', '.join(sorted(set(SLOTS)))}")


def _fits(t: Tables, act: int, code: str, loc: int) -> bool:
    """The base goes to `loc` on a mercenary of `act` (merc.slot_for and its class rule); a probe with only
    the code is enough, as both read nothing else of the item."""
    d = t.item(code)
    if d is None or d.quest:
        return False
    probe = SimpleNamespace(code=code)
    try:
        if mercmod.slot_for(t, act, probe) != loc:
            return False
    except mercmod.MercError:
        return False
    cls = mercmod._type_class(t, probe)
    return not cls or cls in mercmod.GEAR_RULES[act]["classes"]


def _name(it, t: Tables) -> str:
    return it.describe(t, rolls=False)["name"]


def candidates(t: Tables, act: int, loc: int, check) -> tuple[list[dict], dict]:
    """(candidates, left out): each candidate {kind, id, spec, item, name, base}; `check(item)` checks
    the candidate for this mercenary via merc.worn_problems over sheet.place_on_merc (None or the rule
    it breaks). Left out = {reason: [names]}."""
    out: list[dict] = []
    left: dict[str, list[str]] = {}

    def keep(kind: str, rid: int, spec: dict, it) -> None:
        why = check(it)
        nm = _name(it, t)
        if why:
            m = _NEEDS.match(
                why
            )  # one line per requirement, each item with what it needs
            if m:
                why, nm = (
                    f"needs more {m[1]} than the mercenary's {m[3]}",
                    f"{nm}: {m[1]} {m[2]}",
                )
            left.setdefault(why, []).append(nm)
            return
        out.append(
            {
                "kind": kind,
                "id": rid,
                "spec": spec,
                "item": it,
                "name": nm,
                "base": fg.tooltip.clean(t.item_name(it.code)) or it.code.strip(),
            }
        )

    for kind, rows, col in (("unique", t.uniques, "code"), ("set", t.sets, "item")):
        for rid, row in enumerate(rows):
            code = (row.get(col) or "").strip()
            if not code or not _fits(t, act, code, loc):
                continue
            if kind == "unique" and (row.get("enabled") or "").strip() != "1":
                continue
            spec = {"quality": kind, "id": rid}
            try:
                it, _p = fg.build(t, spec, random.Random(0))
            except fg.ForgeError:
                continue
            keep(kind, rid, spec, it)

    bases = sorted(
        (c for c in t.items if _fits(t, act, c, loc) and fg.normal_allowed(t, c)),
        key=lambda c: (-t.item(c).qlvl, c),
    )
    for rid, row in enumerate(t.runes):
        if fg._usable_runeword(t, row):
            continue
        n = len(fg.runes_of(row))
        fit = [
            c
            for c in bases
            if fg.runeword_bases_ok(t, row, c)
            and fg.max_sockets(t, c, fg.MAX_LEVEL) >= n
        ]
        if not fit:
            continue
        first = None
        for code in fit:  # the highest quality level the mercenary can wear (D874.2)
            spec = {"quality": "runeword", "id": rid, "base": code}
            try:
                it, _p = fg.build(t, spec, random.Random(0))
            except fg.ForgeError:
                continue
            if first is None:
                first = (spec, it)
            if check(it) is None:
                first = (spec, it)
                break
        if first is not None:
            keep("runeword", rid, *first)
    return out, left


def rank(cands: list[dict], measure, top: int = TOP, budget: float = BUDGET) -> dict:
    """Measure every candidate (`measure(item)` -> (gains, effects)) and order them by minmax.score, best
    first (ties by name). Stops measuring after `budget` CPU seconds and says how many were not measured."""
    start = time.process_time()
    done: list[dict] = []
    for i, c in enumerate(cands):
        if time.process_time() - start > budget:
            return _result(done, top, len(cands) - i)
        g, eff = measure(c["item"])
        done.append({**c, "gains": g, "effects": eff, "score": minmax.score(g)})
    return _result(done, top, 0)


def _result(done: list[dict], top: int, unmeasured: int) -> dict:
    done.sort(key=lambda c: (tuple(-x for x in c["score"]), c["name"]))
    ranked = []
    for i, c in enumerate(done[:top], 1):
        ranked.append(
            {
                "rank": i,
                "name": c["name"],
                "kind": c["kind"],
                "base": c["base"],
                "better_than_now": minmax.helps(c["gains"]),
                "changes": c["effects"] or ["nothing the ranking counts"],
                "whatif": {"forge": c["spec"]},
            }
        )
    return {
        "ranked": ranked,
        "measured": len(done),
        "better_than_now": sum(minmax.helps(c["gains"]) for c in done),
        "unmeasured": unmeasured,
        "by_kind": {k: sum(c["kind"] == k for c in done) for k in KINDS},
    }
