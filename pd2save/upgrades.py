"""The upgrade advisor (Forge card #861, D861.1-D861.4): for one goal, the changes to a character's worn items,
charms and mercenary's items that help it most, each measured alone against the character as it is, with the
numbers before and after. Nothing is worked out here that the min-max planner does not already work out
(minmax.options_for, the same options minmax_options gives): this module only judges them by the goal rule
(minmax.set_goal, the one rule card #848's goal makes) and keeps the best.

A call measures parts (one item and one kind of change) from `start` until it has used its CPU budget, and says
where the next call starts: a bisburg.com request runs in a fresh process
with 10 s of CPU (pd2save/workspace.py), so the page asks for the list in parts (D861.3).
"""

from __future__ import annotations

import time

from . import forge as fg
from . import itemedit as ie
from . import minmax
from . import sheet as sheetmod
from .items import FLAG_RUNEWORD

BUDGET = 4.0         # seconds of CPU a call measures for before it stops after the part it is on (D861.3, D890.2,
                     # D894.6)
FIRST_BUDGET = 1.0   # the first call's (start 0): a first list soon, the rest in bigger calls (D890.2)
# Kinds of change that never reach a jewel screen. Parts that cannot reach one are measured first; those that may keep
# their order (a jewel screen is kept per phase and side from the first item that needs it, D307.3), so the list is
# the one the item order made (may_screen, D890.2)
EARLY = ("base", "perfect", "desecrate")
MAX_SCREENS = 12000  # characters of a `screens` argument (webui caps the body at 16 KB)
PER_ITEM = 3         # changes kept per item (the best, of different kinds where they rank alike)
LEFT_OUT = 3         # left-out changes kept per item, with why


def _rows(before: dict, after: dict, merc: bool = False) -> list[dict]:
    """The numbers a change moves, each {what, kind, before, after} (and element / counted for a resistance)."""
    out = []
    if merc:
        pairs = (("attack_frames", "mercenary attack frames", "merc_frames"),
                 ("fhr_frames", "mercenary hit recovery frames", "merc_fhr"))
        for k, what, kind in pairs:
            if before.get(k) != after.get(k):
                out.append({"what": what, "kind": kind, "before": before.get(k), "after": after.get(k)})
    else:
        b, a = before["speed"], after["speed"]
        if b.get("frames") != a.get("frames"):
            out.append({"what": f"{a['kind']} frames", "kind": "cast" if a["kind"] == "cast" else "attack",
                        "before": b.get("frames"), "after": a.get("frames")})
    for r in minmax.RESISTS:
        x, y = before["hell_resistances"][r], after["hell_resistances"][r]
        if x["value"] != y["value"] or x["max"] != y["max"]:
            out.append({"what": f"{'mercenary ' if merc else ''}{r} resistance in Hell", "kind": "resist",
                        "element": r, "before": x["value"], "after": y["value"], "max_before": x["max"],
                        "max_after": y["max"], "counted": r in minmax.counted(before)})
    if merc:
        if before.get("damage_per_hit") != after.get("damage_per_hit"):
            out.append({"what": "mercenary damage per hit", "kind": "merc_damage",
                        "before": before.get("damage_per_hit"), "after": after.get("damage_per_hit")})
    else:
        if before.get("skill_level") != after.get("skill_level"):
            out.append({"what": f"{after.get('skill') or 'main skill'} level", "kind": "level",
                        "before": before.get("skill_level"), "after": after.get("skill_level")})
        dps = before.get("dps") is not None and after.get("dps") is not None
        k = "dps" if dps else "damage"
        if before.get(k) != after.get(k) and before.get(k) is not None:
            out.append({"what": f"{after.get('skill') or 'main skill'} {'damage per second' if dps else 'damage per hit'}",
                        "kind": k, "before": before.get(k), "after": after.get(k)})
        if before.get("fhr_frames") != after.get("fhr_frames"):
            out.append({"what": "hit recovery frames", "kind": "fhr", "before": before.get("fhr_frames"),
                        "after": after.get("fhr_frames")})
    if before.get("life") != after.get("life"):
        out.append({"what": f"{'mercenary ' if merc else ''}life", "kind": "merc_life" if merc else "life",
                    "before": before.get("life"), "after": after.get("life")})
    return out


def numbers(base: dict, o: dict, merc: bool) -> list[dict]:
    """Every number option `o` moves, the character's first, as measured against `base`."""
    if not merc:
        return _rows(base, o["after"])
    return _rows(base["char"], o["after"]["char"]) + _rows(base["merc"], o["after"]["merc"], merc=True)


def _lowers(base: dict, o: dict, merc: bool) -> list[str]:
    if not merc:
        return minmax.goal_lowers(base, o["after"])
    return (minmax.goal_lowers(base["char"], o["after"]["char"])
            + minmax.goal_lowers(base["merc"], o["after"]["merc"], "mercenary "))


def _boss_only(base: dict, o: dict, merc: bool) -> bool:
    """For mapping: the option raises a resistance past what mapping counts (a maximum, or a value above UP_TO)."""
    pairs = [(base, o["after"])] if not merc else [(base["char"], o["after"]["char"]), (base["merc"], o["after"]["merc"])]
    for b, a in pairs:
        if b.get(minmax.UP_TO) is None:
            return False
        for r in minmax.RESISTS:
            x, y = b["hell_resistances"][r], a["hell_resistances"][r]
            if minmax._num(y["max"]) > minmax._num(x["max"]) or (
                    minmax._num(y["value"]) > minmax._num(x["value"]) and minmax._num(y["value"]) > b[minmax.UP_TO]):
                return True
    return False


def judge(base: dict, o: dict, merc: bool) -> tuple[str, str]:
    """(verdict, why): the goal rule on one option (D861.2). "kept": it helps by the goal's ranking and takes
    nothing from a resistance the goal counts. "lowers": it takes some. "boss_only" (mapping): what it raises is a
    resistance past 75 or a maximum, which only a boss fight needs, and it gives up damage or speed for it.
    "nothing": it does nothing the goal counts."""
    low = _lowers(base, o, merc)
    if low:
        return "lowers", "lowers what this goal needs: " + "; ".join(low)
    if minmax.helps(o["gains"]):
        return "kept", ""
    if _boss_only(base, o, merc) and minmax.costs(o, base, merc):
        return "boss_only", ("raises a resistance past what mapping counts (a maximum is for a boss's big hits), "
                             "and gives up " + "; ".join(minmax.costs(o, base, merc)) + " for it")
    return "nothing", "does nothing this goal counts"


def _entry(base: dict, o: dict, merc: bool, w, key: str, part: int) -> dict:
    e = {"key": key, "item": w.name, "slot": w.slot, "kind": o["kind"], "label": o["label"], "part": part,
         "changes": o["changes"], "score": list(minmax.score(o["gains"])), "numbers": numbers(base, o, merc),
         "effects": o["effects"], "gives_up": minmax.costs(o, base, merc)}
    if o.get("chance"):
        e["chance"] = o["chance"]
    if merc:
        e["merc"] = True
    return e


def may_screen(ctx: minmax.Ctx, merc: bool, i: int, kind: str) -> bool:
    """Whether the part (item i of the side, one kind of change) may reach a jewel screen (minmax.jewel_candidates):
    a corruption with an outcome that adds sockets, or the sockets of a socketed item that is not a runeword. True
    when it cannot tell: those parts keep their order, the others are measured first (D890.2)."""
    if kind in EARLY:
        return False
    try:
        it = ctx.side(merc).items[i]
        if kind == "fillers":
            return not it.flag(FLAG_RUNEWORD) and bool(it.children or it.sockets)
        if kind != "corrupt":
            return True
        dec = ie.decode(it, ctx.t)
        if ie._has(ctx.t, ie.stat_dict(dec.main), "corrupted"):
            return False         # corrupted once: options_for has no corruption to try (itemedit.plan)
        return any(c.get("forgeable") and any(str(x).startswith("Sockets (") for x in c.get("lines") or [])
                   for c in fg.kept_corruption_outcomes(ctx.t, ie.corruption_probe(ctx.t, dec)))   # read only (D976.7)
    except Exception:   # noqa: BLE001 - an item the editor cannot read: keep the part in its place
        return True


class BadScreens(ValueError):
    """A `screens` argument that is not what an earlier call gave back."""


def _phase(merc: bool) -> tuple:
    return (merc, minmax.KINDS)


def screens_in(ctx: minmax.Ctx, screens) -> None:
    """Put the jewel screens an earlier call gave back (`screens_out`) into ctx, checked: each index must be one of
    the side's jewel affixes or unique rows, so a made-up one can only make the visitor's own list worse."""
    if screens is None:
        return
    if not isinstance(screens, dict) or set(screens) - {"done", "part"} or len(str(screens)) > MAX_SCREENS:
        raise BadScreens("screens must be what the last call gave back")
    for kind, box in screens.items():
        if not isinstance(box, dict) or len(box) > 8:
            raise BadScreens("screens must be what the last call gave back")
        for k, v in box.items():
            m, _, n = str(k).partition(":")
            if m not in ("0", "1") or not n.isdigit() or not 0 < int(n) <= 6 or not isinstance(v, dict):
                raise BadScreens("screens must be what the last call gave back")
            merc = m == "1"
            if merc and ctx.merc is None:
                raise BadScreens("screens must be what the last call gave back")
            level = ctx.side(merc).level
            affixes, rows = minmax.jewel_affixes(ctx.t, level), minmax.jewel_uniques(ctx.t, level)

            def idx(x, size):
                if not isinstance(x, int) or isinstance(x, bool) or not 0 <= x < size:
                    raise BadScreens("screens must be what the last call gave back")
                return x
            key = (merc, int(n), _phase(merc))
            try:
                if kind == "done":
                    ctx.jewel_screen[key] = ([affixes[idx(a, len(affixes))] for a in v["a"]],
                                             [idx(u, 10 ** 6) for u in v["u"] if u in rows])
                else:
                    ranked = [(tuple(float(x) for x in sc), idx(a, len(affixes))) for sc, a in v["r"]]
                    if any(len(sc) != len(minmax.CRITERIA) + len(minmax.MERC_CRITERIA) for sc, _ in ranked):
                        raise BadScreens("screens must be what the last call gave back")
                    ctx.screen_part[key] = {"at": idx(v["at"], len(affixes) + 1), "ranked": ranked,
                                            "uat": idx(v["uat"], len(rows) + 1),
                                            "uniques": [u for u in v["u"] if u in rows]}
            except (KeyError, TypeError, ValueError) as e:
                raise BadScreens("screens must be what the last call gave back") from e


def screens_out(ctx: minmax.Ctx) -> dict:
    out: dict = {"done": {}, "part": {}}
    for (merc, n, _ph), (good, uniques) in ctx.jewel_screen.items():
        affixes = minmax.jewel_affixes(ctx.t, ctx.side(merc).level)
        out["done"][f"{int(merc)}:{n}"] = {"a": [affixes.index(a) for a in good], "u": list(uniques)}
    for (merc, n, _ph), part in ctx.screen_part.items():
        out["part"][f"{int(merc)}:{n}"] = {"at": part["at"], "uat": part["uat"], "u": list(part["uniques"]),
                                           "r": [[list(sc), a] for sc, a in part["ranked"]]}
    return out


def advise(ctx: minmax.Ctx, weapon_set: int, keys: list, mkeys: list, start: int = 0, screens=None,
           budget: float | None = None) -> dict:
    """From part `start` (one item and one kind of change: the character's worn items and charms, then the
    mercenary's, each kind in minmax.KINDS order; measured cheapest first, may_screen, D890.2), each part's options
    judged by ctx's goal, until about `budget` seconds of CPU are spent (FIRST_BUDGET on the first call, else
    BUDGET); `screens`: the jewel screens the last call gave back (D861.3). {"changes": the kept ones (at most
    PER_ITEM a part, best first, each with its `part` in the item order), "left_out": the best of the rest with why,
    "parts": how many parts there are, "next": where the next call starts, or None, "screens": for the next call,
    "now": the summary}."""
    # what one call measures is kept for that call only, as it chooses no change and changes no item (D976.7)
    ctx.measured = {}
    try:
        with sheetmod.items_kept():
            return _advise(ctx, weapon_set, keys, mkeys, start, screens, budget)
    finally:
        ctx.measured = None


def _advise(ctx: minmax.Ctx, weapon_set: int, keys: list, mkeys: list, start: int, screens, budget) -> dict:
    order = [(False, i, w) for i, w in minmax.worn(ctx, weapon_set, False)]
    if ctx.merc is not None:
        order += [(True, i, w) for i, w in minmax.worn(ctx, weapon_set, True)]
    units = [(merc, i, w, kind) for merc, i, w in order for kind in minmax.KINDS]
    # the order parts are measured in: first those that reach no jewel screen, then the others in their own order;
    # an entry's `part` is its place in `units`, the item order (D890.2)
    late = [may_screen(ctx, merc, i, kind) for merc, i, _w, kind in units]
    seq = [n for n in range(len(units)) if not late[n]] + [n for n in range(len(units)) if late[n]]
    if not 0 <= start <= len(units):
        raise BadScreens("start is past the last part")
    screens_in(ctx, screens)
    now = ctx.summary_of()
    mbase = ctx.merc_base() if ctx.merc is not None else None
    t0 = time.process_time()
    if budget is None:
        budget = FIRST_BUDGET if start == 0 else BUDGET
    ctx.deadline, ctx.screened = t0 + budget, 0
    kept, left, n = [], [], start
    while n < len(units):
        if n > start and time.process_time() > ctx.deadline:
            break
        part = seq[n]
        merc, i, w, kind = units[part]
        base = mbase if merc else now
        ctx.phase = _phase(merc)
        key = (mkeys if merc else keys)[i]
        try:
            opts = minmax.options_for(ctx, base, i, w, (kind,), merc)
        except minmax.Pause:
            break            # the same part again next time, its jewel screen further on
        n += 1
        mine, out = [], []
        for o in sorted(opts, key=lambda o: minmax.score(o["gains"]), reverse=True):
            verdict, why = judge(base, o, merc)
            if verdict == "kept":
                if len(mine) < PER_ITEM:
                    mine.append(_entry(base, o, merc, w, key, part))
            elif verdict != "nothing" and len(out) < LEFT_OUT:
                out.append({**_entry(base, o, merc, w, key, part), "verdict": verdict, "why": why})
        kept += mine
        left += out
    return {"changes": kept, "left_out": left, "parts": len(units), "start": start,
            "next": n if n < len(units) else None, "screens": screens_out(ctx), "now": now,
            **({"merc_now": mbase["merc"]} if mbase is not None else {}), "sheets_computed": ctx.evaluated}
