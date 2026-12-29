"""The roll checker (Forge #1189, D1189.1-D1189.3): a unique, set item or runeword and the values someone typed for
its variable rolls, checked against the installed build.

Nothing here reads a roll a second way. The item is made as the item forge makes it (`forge.build`, its default
rolls), and its rolls are read back as the item editor reads a saved item (`itemedit.read_rolls`: the item's own
UniqueItems / SetItems / Runes rows, value by value), so the rolls, their keys and their ranges are the ones the
items view, the editor and the tooltip ranges (DECISIONS 49) show. A roll counts when `rollquality` counts it
(`_variable`: not fixed, not a pick of a skill or class). Each typed value is checked by `rollquality.check`: possible
or not, and where a possible one sits in its range (0 at the worst end, 1 at the best, `forge.Prop.perfect`).

A runeword's base defense is the base's roll, not the runeword's, and depends on the base it is made in: it is left
out (D1189.2). A unique's or set item's base defense is checked when the item editor reads it as a roll (an armour
whose enhanced defense sets it has none).

- `index(t)`: every unique, set item and runeword version with at least one property that rolls, each with its ref
  (`unique:<drop finder slug>`, `set:<slug>`, `runeword:<runeword page slug>`, `runeword:<slug>:<n>` for a second
  or later version) and the slug of its own page.
- `refs(t)`: the refs `index` lists, for the pages that link the checker with an item chosen (D1323.1).
- `check(t, ref, values)`: the item's rolls, each with its line, range, best end and the typed value's verdict, and
  how many of the typed values are perfect; `refused` (and no rolls) for an item the forge cannot make.

Writes nothing; touches no save file.
"""

from __future__ import annotations

import re

from .. import forge as fg
from .. import itemedit as ie
from .. import rollquality as rq
from ..items import ITEM_VERSION, column_set
from ..tables import Tables
from ..tooltip import clean
from . import dropfinder as DF
from . import items as I
from . import runewords as RW

REF_RE = re.compile(r"^(unique|set|runeword):([a-z0-9][a-z0-9-]{0,119})(?::([2-9]))?$")
KEY_RE = re.compile(
    r"^(?:[a-z]{1,2}\d{1,2}[ab]?|def)$"
)  # itemedit's roll keys: u3, s1, b2a, r4, def
VALUE_RE = re.compile(r"^[+-]?\d{1,6}$")
MAX_VALUES = 40
GROUPS = {
    "main": "Item",
    "rw": "Runeword",
    "defense": "Base defense",
}  # bonus<k>: "Set bonus"


def _set_bonus_lists(t: Tables, row: dict) -> list[list]:
    """Each non-empty set-bonus stat list (aprop{n}a / aprop{n}b, n=1..5) in order."""
    out = []
    for n in range(1, 6):
        lst = []
        for ab in ("a", "b"):
            pc = row.get(f"aprop{n}{ab}", "").strip()
            if pc:
                lst.append(
                    fg.Prop(
                        t,
                        pc,
                        row.get(f"apar{n}{ab}", ""),
                        row.get(f"amin{n}{ab}"),
                        row.get(f"amax{n}{ab}"),
                        f"b{n}{ab}",
                        "set bonus",
                    )
                )
        if lst:
            out.append(lst)
    return out


def _list_fitting_rolls(
    t: Tables, code: str, props: list, ilvl: int = fg.MAX_LEVEL
) -> tuple[dict, bool] | None:
    """Fitting sample roll values and whether any non-choice roll varies across >1 value for one
    stat list (`main`, one set-bonus pair, or `rw`) under the current item format's save widths;
    None if the stat list cannot fit the save at any legal roll."""
    bdef = t.item(code)
    if bdef is None:
        return None
    cols = column_set(ITEM_VERSION)
    weapon = t.is_type(code, "weap")
    base_held: dict = {}
    rolling: list = []
    for p in props:
        if ie._state_only(p):
            continue
        if p.rolls():
            rolling.append(p)
        else:
            p.stats(t, bdef, weapon, None, ilvl, base_held, {})

    def _is_choice(p) -> bool:
        return any(f in (12, 25, 36) for f, _, _ in p.funcs)

    shared_keys: set[str] = set()
    if len(rolling) > 1:
        keys_by_prop: dict[str, set] = {}
        key_counts: dict = {}
        for p in rolling:
            ks = set(ie._contrib(t, p, bdef, weapon, p.lo, ilvl)) | set(
                ie._contrib(t, p, bdef, weapon, p.hi, ilvl)
            )
            keys_by_prop[p.key] = ks
            for k in ks:
                key_counts[k] = key_counts.get(k, 0) + 1
        shared_keys = {
            p.key
            for p in rolling
            if not _is_choice(p) and any(key_counts[k] > 1 for k in keys_by_prop[p.key])
        }

    def _fit_pass(prefer_worst: bool) -> tuple[dict, int] | None:
        held = dict(base_held)
        rolls: dict = {}
        varying = 0
        for p in rolling:
            if _is_choice(p):
                contrib = ie._contrib(t, p, bdef, weapon, p.perfect, ilvl)
                if not fg._adds_fit(t, held, contrib, cols):
                    found = None
                    for cand in range(p.lo, p.hi + 1):
                        c = ie._contrib(t, p, bdef, weapon, cand, ilvl)
                        if fg._adds_fit(t, held, c, cols):
                            found = (cand, c)
                            break
                    if found is None:
                        return None
                    rolls[p.key], contrib = found
                for k, val in contrib.items():
                    held[k] = held.get(k, 0) + val
                continue
            b = ie._roll_bounds(t, p, held, code, ilvl, cols)
            if b is None:
                return None
            target = (
                (p.lo if p.perfect == p.hi else p.hi)
                if prefer_worst and p.key in shared_keys
                else p.perfect
            )
            v = min(b[1], max(b[0], target))
            if v == 0 and b[0] != b[1]:
                v = b[1] if b[1] != 0 else b[0]
            rolls[p.key] = v
            if b[0] != b[1]:
                varying += 1
            for k, val in ie._contrib(t, p, bdef, weapon, v, ilvl).items():
                held[k] = held.get(k, 0) + val
        if not fg._adds_fit(t, {}, held, cols):
            return None
        return rolls, varying

    best: tuple[dict, int] | None = None
    for prefer_worst in (True, False) if shared_keys else (False,):
        got = _fit_pass(prefer_worst)
        if got is not None and (best is None or got[1] > best[1]):
            best = got
    if best is None:
        return None
    return best[0], best[1] > 0


def _fitting_rolls(t: Tables, spec: dict) -> dict | None:
    """Fitting sample roll values across all stat lists of a unique, set or runeword spec, or None."""
    kind, rid = spec["quality"], spec["id"]
    try:
        if kind == "unique":
            row = t.uniques[rid]
            code = row.get("code", "").strip()
            name = row.get("index", "").strip()
            lists = [
                fg._row_props(t, row, ("prop", "par", "min", "max"), 12, "u", name)
            ]
        elif kind == "set":
            row = t.sets[rid]
            code = row.get("item", "").strip()
            name = row.get("index", "").strip()
            main = fg._row_props(t, row, ("prop", "par", "min", "max"), 9, "s", name)
            lists = [main] + _set_bonus_lists(t, row)
        elif kind == "runeword":
            row = t.runes[rid]
            code = spec["base"]
            name = row.get("Name", "").strip()
            lists = [
                fg._row_props(
                    t, row, ("T1Code", "T1Param", "T1Min", "T1Max"), 7, "r", name
                )
            ]
        else:
            return None
    except fg.ForgeError:
        return None
    if not code or t.item(code) is None:
        return None
    fit_rolls: dict = {}
    for lst in lists:
        got = _list_fitting_rolls(t, code, lst)
        if got is None:
            return None
        fit_rolls.update(got[0])
    return fit_rolls


def _has_defense_roll(t: Tables, code: str, props: list) -> bool:
    """The base defense rolls (minac < maxac) and no enhanced defense of the item sets it (`forge.defense_bumps`, as
    `itemedit.read_rolls` decides)."""
    d = t.item(code)
    return bool(d and d.minac != d.maxac and not fg.defense_bumps(t, code, props))


def _rw_versions(t: Tables) -> dict:
    """{runeword page slug: [Runes.txt row, ...]} of the enabled rows the forge can make, in row order."""
    out: dict = {}
    for i, r in enumerate(t.runes):
        if not RW.enabled(r) or fg._usable_runeword(t, r):
            continue
        out.setdefault(RW.slug(I._rw_name(t, r)), []).append(i)
    return out


def _rw_base(
    t: Tables, idx: int, cands: list[str] | None = None, rows: dict | None = None
) -> str | None:
    """A base the game makes the runeword of row `idx` in (the first of the runeword page's candidates): its rolls
    do not depend on which one."""
    r = t.runes[idx]
    runes = fg.runes_of(r)
    if cands is None:
        cands = RW.candidate_bases(t)
    if rows is None:
        rows = RW.by_runes(t)
    for code in cands:
        if (
            fg.runeword_bases_ok(t, r, code)
            and RW.socket_level(t, code, len(runes)) is not None
            and RW.game_row(t, runes, code, rows) == idx
        ):
            return code
    return None


def index(t: Tables) -> dict:
    """The picker's items: uniques, set items and runeword versions with a property that rolls (see the module doc)."""
    items: list[dict] = []
    for e in DF._index(t).items:
        if e["kind"] not in ("unique", "set"):
            continue
        if not fg.forgeable_base(t, e["code"]):
            continue
        row = (t.uniques if e["kind"] == "unique" else t.sets)[e["row"]]
        try:
            main_props = fg._row_props(
                t,
                row,
                ("prop", "par", "min", "max"),
                12 if e["kind"] == "unique" else 9,
                e["kind"][0],
                e["name"],
            )
            bonus_lists = _set_bonus_lists(t, row) if e["kind"] == "set" else []
        except fg.ForgeError:
            continue
        fits = [
            _list_fitting_rolls(t, e["code"], lst) for lst in [main_props, *bonus_lists]
        ]
        if any(f is None for f in fits):
            continue
        if not (any(f[1] for f in fits) or _has_defense_roll(t, e["code"], main_props)):
            continue
        items.append(
            {
                "ref": f"{e['kind']}:{e['slug']}",
                "kind": e["kind"],
                "name": e["name"],
                "base": e.get("base") or "",
                "slug": e["slug"],
            }
        )
    rw_cands = RW.candidate_bases(t)
    rw_rows = RW.by_runes(t)
    for s, rows in _rw_versions(t).items():
        many = len(rows) > 1
        for n, idx in enumerate(rows, 1):
            code = _rw_base(t, idx, rw_cands, rw_rows)
            if code is None:
                continue
            r = t.runes[idx]
            try:
                rw_props = fg._row_props(
                    t, r, ("T1Code", "T1Param", "T1Min", "T1Max"), 7, "r", s
                )
            except fg.ForgeError:
                continue
            fit = _list_fitting_rolls(t, code, rw_props)
            if fit is None or not fit[1]:
                continue
            types = [
                I._type_name(t, r.get(f"itype{i}", "").strip())
                for i in range(1, 7)
                if r.get(f"itype{i}", "").strip()
            ]
            items.append(
                {
                    "ref": f"runeword:{s}" + (f":{n}" if n > 1 else ""),
                    "kind": "runeword",
                    "name": I._rw_name(t, r),
                    "base": ", ".join(types) if many else "",
                    "slug": s,
                }
            )
    order = {"unique": 0, "set": 1, "runeword": 2}
    items.sort(key=lambda x: (order[x["kind"]], x["name"].lower(), x["ref"]))
    return {"items": items, "count": len(items)}


def refs(t: Tables) -> frozenset:
    """The refs `index` lists, kept with the drop finder's index of the same tables (D1323.1): the item and runeword
    pages link the checker only for these."""
    ix = DF._index(t)
    got = ix.__dict__.get("_roll_refs")
    if got is None:
        got = ix.__dict__["_roll_refs"] = frozenset(x["ref"] for x in index(t)["items"])
    return got


def _find(t: Tables, ref: str) -> tuple[dict, dict]:
    """(the item's entry, the forge spec of its sample) of a ref; ValueError for one that names no item."""
    m = REF_RE.match(ref or "")
    if not m:
        raise ValueError("item must be unique:<slug>, set:<slug> or runeword:<slug>")
    kind, slug, ver = m.group(1), m.group(2), int(m.group(3) or 1)
    if kind in ("unique", "set"):
        e = DF._index(t).item_by_slug.get(slug)
        if e is None or e["kind"] != kind:
            raise ValueError(f"no {kind} item {slug!r} in the installed tables")
        return (
            {
                "kind": kind,
                "name": e["name"],
                "slug": slug,
                "base": e.get("base") or "",
            },
            {"quality": kind, "id": e["row"]},
        )
    rows = _rw_versions(t).get(slug) or []
    if not 1 <= ver <= len(rows):
        raise ValueError(
            f"no runeword {slug!r}"
            + (f" version {ver}" if ver > 1 else "")
            + " in the installed tables"
        )
    idx = rows[ver - 1]
    code = _rw_base(t, idx)
    if code is None:
        raise ValueError(f"no base makes the runeword {slug!r} in the installed tables")
    return (
        {
            "kind": "runeword",
            "name": I._rw_name(t, t.runes[idx]),
            "slug": slug,
            "version": ver,
            "versions": len(rows),
            "base": clean(t.item_name(code)),
        },
        {"quality": "runeword", "id": idx, "base": code, "automagic": 0},
    )


def _value(v) -> tuple[int | None, str]:
    """(the whole number typed, "") or (None, what is wrong with it)."""
    if isinstance(v, bool):
        return None, "not a whole number"
    if isinstance(v, int):
        return v, ""
    s = str(v).strip()
    if not s:
        return None, ""
    if not VALUE_RE.match(s):
        return None, "not a whole number"
    return int(s), ""


def check(t: Tables, ref: str, values: dict | None = None) -> dict:
    """The item's rolls and the verdict on each typed value (see the module doc). ValueError for an unknown item or a
    malformed value list; an item the forge cannot make has no rolls and `refused`, why."""
    values = values or {}
    if not isinstance(values, dict) or len(values) > MAX_VALUES:
        raise ValueError(f"values must be an object of at most {MAX_VALUES} roll keys")
    if any(not isinstance(k, str) or not KEY_RE.match(k) for k in values):
        raise ValueError("a roll key is malformed")
    entry, spec = _find(t, ref)
    try:
        it, _plan = fg.build(t, spec)
    except (
        fg.ForgeError
    ) as e:  # retry with save-fitted sample rolls before refusing the item
        fit_rolls = _fitting_rolls(t, spec)
        if not fit_rolls:
            return {
                **entry,
                "ref": ref,
                "rolls": [],
                "typed": 0,
                "perfect": 0,
                "worst": 0,
                "share_perfect": None,
                "refused": str(e),
            }
        try:
            it, _plan = fg.build(t, {**spec, "rolls": fit_rolls})
        except fg.ForgeError as e2:
            return {
                **entry,
                "ref": ref,
                "rolls": [],
                "typed": 0,
                "perfect": 0,
                "worst": 0,
                "share_perfect": None,
                "refused": str(e2),
            }
    dec = ie.decode(it, t)
    reading = ie.read_rolls(t, dec)
    if (
        entry["kind"] == "runeword"
    ):  # its Runes row's rolls only: the base's own (defense, automagic) are not its
        rolls = [r for r in reading.rolls if rq._variable(r) and r.list == "rw"]
    else:
        rolls = [
            r
            for r in reading.rolls
            if rq._variable(r) and (r.list in GROUPS or r.list.startswith("bonus"))
        ]
    out_rolls: list[dict] = []
    typed = perfect = worst = 0
    for r in rolls:
        lo, hi, best = r.lo, r.hi, getattr(r, "perfect", r.prop.perfect)
        bst, wst = rq.best_worst(lo, hi, best)
        v, bad = _value(values.get(r.key, ""))
        e: dict = {
            "key": r.key,
            "group": GROUPS.get(r.list, "Set bonus"),
            "min": lo,
            "max": hi,
            "best_value": bst,
            "worst_value": wst,
        }
        if r.shares:
            e["shares"] = list(r.shares)
        if bad:
            e.update(given=str(values.get(r.key))[:12], possible=False, why=bad)
            typed += 1
        elif v is not None:
            e["value"] = v
            e.update(rq.check(v, lo, hi, best))
            if e.get("position") is not None:
                e["position"] = round(e["position"], 4)
            typed += 1
            perfect += bool(e.get("perfect"))
            worst += bool(e.get("worst"))
        out_rolls.append(e)
    # each roll's line as the tooltip draws it (itemedit.roll_view): at its worst end, its best end and the typed value
    # (the best end when none or an impossible one is typed); a roll per character level shows another number
    for at in ("line_worst", "line_best", "line"):
        for r, e in zip(rolls, out_rolls):
            r.value = (
                e["worst_value"]
                if at == "line_worst"
                else e["best_value"]
                if at == "line_best" or not e.get("possible")
                else e["value"]
            )
        for e, line in zip(out_rolls, ie.roll_view(t, rolls, dec, None)):
            e[at] = line.get("line") or ""
    return {
        **entry,
        "ref": ref,
        "rolls": out_rolls,
        "typed": typed,
        "perfect": perfect,
        "worst": worst,
        "share_perfect": round(perfect / typed, 4) if typed else None,
    }
