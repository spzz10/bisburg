"""The weak spots of a character, read from what the sheet, the damage simulator and the min-max
plan already worked out (Forge card #388, D388.1). Nothing is computed here and no game fact lives
here: every number is one of theirs, and each line says which.

A weak spot is something the player can act on:
  * a Hell resistance below its maximum (for mapping below the base maximum it counts up to, D888.2), or one
    the plan lowers (the plan's before / after, the
    mercenary's too; D456.1),
  * a worn item the sheet does not count (its requirements are not met, it is broken); the
    other weapon set is not one,
  * stat or skill points not spent,
  * against a target, a hit chance of the main skill below the best any attack rating reaches.
Against a target, only the resistances of the elements it deals are weak spots (D458.1): the others do
not matter for that fight, whatever their numbers.
Speed breakpoints are left to the plan, which takes the main skill's breakpoint first.
"""

from __future__ import annotations

from .sheet import OTHER_SET


def skill_row(damage: dict, skill: str) -> dict | None:
    """The simulator's row of `skill` for the one build of a review, or None when it has none."""
    for b in damage.get("builds") or []:
        for s in b.get("skills") or []:
            if str(s.get("skill", "")).lower() == str(skill).lower():
                return s
    return None


def _resists(before: dict, after: dict, who: str, only: list | None = None, up_to: int | None = None) -> list[dict]:
    out = []
    for el, r in (before.get("hell_resistances") or {}).items():
        if only is not None and el not in only:
            continue
        a = ((after.get("hell_resistances") or {}).get(el) or {})
        v, mx = a.get("value", r["value"]), a.get("max", r["max"])
        lowers = v < r["value"] or (mx is not None and mx < r["max"])
        if r["value"] >= (r["max"] if up_to is None else min(r["max"], up_to)) and not lowers:
            continue
        if lowers:   # the plan gives some of it up (the owner took that side, D456.1): it says so
            does = f"; the plan lowers it to {v}" + (f" (max {r['max']} -> {mx})" if mx != r["max"] else "")
        elif v > r["value"]:
            does = f"; the plan brings it to {v}"
        else:
            does = "; the plan does not raise it"
        out.append({"kind": "resistance", "who": who, "element": el, "value": r["value"], "max": r["max"],
                    "after_plan": a.get("value"), "after_plan_max": a.get("max"),
                    "text": f"{who}: {el} resistance in Hell {r['value']} of {r['max']}{does}"})
    return out


def weak_spots(sheet: dict, plan: dict, row: dict | None, best_hit_chance: int | None,
               unspent: dict, resists: list | None = None, up_to: int | None = None) -> list[dict]:
    """`resists`: the elements a target deals (the plan's `target.resistances`), None for all. `up_to` (the mapping
    goal, D888.2): a resistance at or above it is no weak spot, whatever its maximum."""
    out = _resists(plan.get("before") or {}, plan.get("after") or {}, "character", resists, up_to)
    if plan.get("merc_before"):
        out += _resists(plan["merc_before"], plan.get("merc_after") or {}, "mercenary", resists, up_to)
    for it in sheet.get("items") or []:
        if not it.get("counted") and it.get("reason") != OTHER_SET:
            out.append({"kind": "item not counted", "item": it.get("name"), "slot": it.get("slot"),
                        "text": f"{it.get('name')} ({it.get('slot')}) is not counted"
                                + (f": {it['reason']}" if it.get("reason") else "")})
    for what, n in unspent.items():
        if n:
            out.append({"kind": "unspent points", "points": n, "text": f"{n} {what} point(s) not spent"})
    hc = (row or {}).get("hit_chance") or {}
    if best_hit_chance is not None and isinstance(hc.get("value"), (int, float)) and hc["value"] < best_hit_chance:
        out.append({"kind": "hit chance", "value": hc["value"], "best": best_hit_chance,
                    "text": f"{row.get('skill')} hits the target {hc['value']}% of the time "
                            f"(at most {best_hit_chance}%): {hc.get('from')}"})
    return out
