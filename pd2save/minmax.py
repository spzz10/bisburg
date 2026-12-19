"""Build-aware min-maxing (Forge card #288, D288.4-D288.6; mercenary, charms and jewels: #307, D307.1-D307.5;
the mercenary's damage per hit: #326, D326.2; owned jewels and socket swaps: #327, D327.1-D327.4).

For one character, what each worn item and inventory charm (and each item its mercenary wears) could
still become and what that does to the character's own sheet (sheet.compute, the same numbers as
`sheet` / `whatif`) and to the mercenary's (sheet.compute_merc, as `merc_sheet`):

  base       a unique or set item upgraded in place to each higher base the cube's upgrade recipes reach,
             its rolls kept (item_edit upgrade=<code>, D308.3); first, so corruptions and sockets after it
             are those of the new base
  perfect    every variable roll at its best end (item_edit perfect=true)
  corrupt    each forgeable corruption outcome of an uncorrupted item, corrupted in place with its
             rolls kept (item_edit corrupt=<row>; socket outcomes come with the best gem/rune filler)
  desecrate  each desecration outcome of a corrupted amulet (item_edit desecrate=<row>)
  fillers    the best gem, rune or jewel in each empty socket (item_edit fillers; a jewel is a forge spec,
             made new like a gem, D307.3, or one the character owns in its inventory or stash, which moves
             into the socket, D327.1), and a better one for each socket whose gem, rune or jewel ranks
             lower (D327.2); what comes out goes to the character's stash, never away (D327.3)

What "best" means for the build (D288.5): first the main skill's speed (its attack frames when it is an
attack skill the breakpoints know, else the cast frames), then the Hell resistances (counted up to
each one's maximum), then the main skill's level, then its DPS (the damage simulator, #244; its damage
per hit when the simulator cannot work the skill out), then
the hit-recovery frames, then life. An option that does none of these is not chosen. Two options
where each is better at one of the first four are a trade-off: the plan picks by that order and
reports it, so the chat can ask the owner. A chosen option that itself loses at one of the first four
(resistances capped for less DPS) and has no such other option is reported the same way, against
leaving the item as it is, with what it costs (D410.1). Against a target fight (`Ctx.fight`, D458.1) only
the Hell resistances of the elements it deals count, then their maximums (`resist_max`), and only their
maximums are kept (D456.1); without one all four count, as before.

The mercenary's items (D307.2) are ranked first by what they do to the character (its auras reach it:
the same order as above), then by the mercenary's own attack frames, Hell resistances, damage per hit
(its average attack on the merc sheet: its normal attack and skill hits weighted by how often it uses
each, every item's damage stats counted, D326.2, D333.2), hit-recovery frames
and life.

`plan` is greedy: items in slot order, each kind over all items before the next kind (upgraded bases,
perfect rolls, then corruptions, then desecration, then fillers), every choice measured on top of the ones
before it; the mercenary's items after the character's.
Speed (#357, D357.1-D357.4): what only the tables decide is kept per Tables by the code that works it
out (forge, itemedit, breakpoints, skillinfo); nothing is pruned and nothing runs in parallel, so the
answers are the ones pinned in tests/fixtures/minmax_plans_357.json.
Nothing here writes: `SaveManager.op_minmax_apply` writes the plan's `item_edit` changes through
`_commit`, one backup for all of them.
"""

from __future__ import annotations

import random
import time
from dataclasses import dataclass, field

from . import damage
from . import forge as fg
from . import itemedit as ie
from . import sheet as sheetmod
from .items import FLAG_RUNEWORD, MODE_EQUIPPED, MODE_STORED, PAGE_INVENTORY, Item
from .tables import Tables

KINDS = ("base", "perfect", "corrupt", "desecrate", "fillers")
PLAN_KINDS = KINDS
RESISTS = ("fire", "cold", "lightning", "poison")
MAX_PER_KIND = 6  # options shown per item and kind (best first)
# "resist_max" is only there against a target (D458.1): the sum of the counted maximums, after their values
CRITERIA = ("frames", "resist", "resist_max", "level", "damage", "fhr", "life")
TRADE_CRITERIA = ("frames", "resist", "level", "damage")
# the mercenary's own numbers, after the character's (D307.2); keys "merc_<name>" in an option's gains
MERC_CRITERIA = ("frames", "resist", "damage", "fhr", "life")
MERC_TRADE_CRITERIA = ("merc_frames", "merc_resist", "merc_damage")
LEAVE = "leave the item as it is"  # a trade-off's other side when the chosen option itself costs (D410.1)
JEWEL = "jew"  # the jewel base (Misc.txt); its affixes and unique rows are read from the tables


class MinMaxError(ValueError):
    pass


# ---------------------------------------------------------------- what the build cares about


def main_skill(sheet: dict, skill: str | None = None) -> dict:
    """The build's main skill: `skill` when given (a skill the character has). Else, of the skills with
    the most hard points among those the damage model gives numbers for, the one that does the most
    damage per second on the damage simulator (D424.1); a skill's level decides as before when the
    simulator cannot work out the one that level would pick, or none of them (D424.2). With no damage
    skill at all: the most hard points."""
    skills = sheet.get("skills") or []
    flat = damage.flat(sheet.get("damage_per_hit") or {})
    chosen = "given"
    if skill:
        hit = next(
            (s for s in skills if s["skill"].lower() == str(skill).strip().lower()),
            None,
        )
        if hit is None:
            raise MinMaxError(f"{sheet.get('name')} has no skill {skill!r}")
    else:
        # a damage skill: the sheet gives its damage per hit, or the simulator its damage per second
        # (Blades of Ice has no per-hit row of its own on the sheet)
        dps = _dps_of(sheet, [s["skill"] for s in skills if s.get("hard")])
        dmg = [
            s
            for s in skills
            if s.get("hard")
            and (f"{s['skill']} damage (max)" in flat or s["skill"] in dps)
        ]
        pool = dmg or [s for s in skills if s.get("hard")] or skills
        if not pool:
            raise MinMaxError(
                "the character has no skills to build around; give the main skill"
            )
        hit = max(pool, key=lambda s: (s.get("hard", 0), s.get("level", 0)))
        chosen = "most hard points"
        if hit["skill"] in dps:
            # max() keeps the first of equals: the level's pick stays ahead of a skill that only draws with it
            tied = [hit] + [
                s
                for s in dmg
                if s is not hit and s.get("hard", 0) == hit.get("hard", 0)
            ]
            if len(tied) > 1:
                hit = max(tied, key=lambda s: dps.get(s["skill"], 0.0))
                chosen = "most damage of the skills with the most hard points"
    atk = next(
        (
            x
            for x in (sheet.get("speed") or {}).get("skills") or []
            if x["skill"] == hit["skill"]
            and x.get("breakpoint", {}).get("frames") is not None
        ),
        None,
    )
    return {
        "skill": hit["skill"],
        "speed": "attack" if atk else "cast",
        "chosen": chosen,
    }


def focus_for(t: Tables, skill: str) -> frozenset | None:
    """The skills the plan's sheets work out the damage of (sheet.Options.focus, D890.1): the main skill alone, for
    each skill's numbers are worked out on their own; every skill for a charge-up (Skills.txt progressive), whose
    damage per second the simulator works out with the build's finishers and other charge-ups (simulate D354.1)."""
    for sid, r in t.skills.items():
        if t.skill_name(sid) == skill and r.get("progressive", "").strip() == "1":
            return None
    return frozenset({skill})


def summary(sheet: dict, main: dict) -> dict:
    """The numbers the choice is made on."""
    sp = sheet.get("speed") or {}
    if main["speed"] == "attack":
        e = next((x for x in sp.get("skills") or [] if x["skill"] == main["skill"]), {})
        bp = e.get("breakpoint") or {}
        speed = {
            "kind": f"{main['skill']} attack",
            "value": (sp.get("ias") or {}).get("value"),
            "frames": bp.get("frames"),
            "next": bp.get("next"),
        }
    else:
        bp = (sp.get("fcr") or {}).get("breakpoint") or {}
        speed = {
            "kind": "cast",
            "value": (sp.get("fcr") or {}).get("value"),
            "frames": bp.get("frames"),
            "next": bp.get("next"),
        }
    fhr = (sp.get("fhr") or {}).get("breakpoint") or {}
    res = {}
    for r in RESISTS:
        v = (sheet.get("resistances") or {}).get(r) or {}
        hell = (v.get("by_difficulty") or {}).get("hell") or {}
        res[r] = {"value": hell.get("value"), "max": v.get("max")}
    lvl = next(
        (s["level"] for s in sheet.get("skills") or [] if s["skill"] == main["skill"]),
        0,
    )
    flat = damage.flat(sheet.get("damage_per_hit") or {})
    lo, hi = (
        flat.get(f"{main['skill']} damage (min)"),
        flat.get(f"{main['skill']} damage (max)"),
    )
    life = ((sheet.get("vitals") or {}).get("life") or {}).get("value")
    return {
        "speed": speed,
        "fhr_frames": fhr.get("frames"),
        "hell_resistances": res,
        "skill_level": lvl,
        "damage": None if lo is None or hi is None else round((lo + hi) / 2, 1),
        "dps": _dps(sheet, main),
        "life": life,
    }


def _dps_of(sheet: dict, names: list[str]) -> dict[str, float]:
    """Each named skill's damage per second from the damage simulator (#244, no target), from the
    internals the sheet kept (`_keep`): only the skills it works out, none when the sheet kept nothing."""
    keep = sheet.get("_keep")
    if not keep or "ctx" not in keep:
        return {}
    from . import simulate as sim

    out: dict[str, float] = {}
    try:
        b = sim.Build(keep["ctx"].t, sheet, keep, "minmax")
    except Exception:  # noqa: BLE001 - as below
        return out
    for name in names:
        try:
            sid = next((s for s in sim.skill_ids(b, [name]) if s is not None), None)
            v = (
                None
                if sid is None
                else sim.evaluate(b, sid, None, tip=False).get("dps")
            )
        except Exception:  # noqa: BLE001 - a skill the simulator cannot work out: per-hit damage decides
            continue
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            out[name] = round(float(v), 1)
    return out


def _dps(sheet: dict, main: dict) -> float | None:
    """The main skill's damage per second (`_dps_of`); None when the sheet kept no internals or the
    skill is not worked out."""
    return _dps_of(sheet, [main["skill"]]).get(main["skill"])


def _num(v) -> float:
    return float(v) if isinstance(v, (int, float)) else 0.0


# ---------------------------------------------------------------- what a fight needs (D458.1)
FIGHT = "fight_resists"  # a summary's key: the elements a target deals, the only ones counted
MAX_ALSO = 7  # other monsters of the same fight (the uber bosses: 6)


UP_TO = "resists_up_to"  # a summary's key: the mapping goal counts each resistance up to this (D861.1)
MAPPING = "mapping"  # the goal "mapping and farming" (D848.1, D861.1)


def counted(s: dict) -> tuple:
    """The Hell resistances a summary is judged by: the target's elements (its FIGHT key), else all four."""
    return tuple(s[FIGHT]) if FIGHT in s else RESISTS


def _res(s: dict, r: str) -> float:
    """Resistance `r` of summary `s` as its goal counts it: for mapping at most UP_TO (D861.1), else as it is."""
    v = _num(s["hell_resistances"][r]["value"])
    return min(v, s[UP_TO]) if s.get(UP_TO) is not None else v


def set_goal(ctx: "Ctx", goal) -> None:
    """The goal rule (owner on card #848, D848.1; D861.1), the one every plan and every upgrade list is judged
    by: `goal` a fight (fight_needs' answer) counts only the Hell resistances it deals, a higher maximum of
    them next, and keeps their maximums (D458.1); MAPPING counts each resistance only up to the base maximum
    (BASE_MAX_RES, PD2's resist pass), so a raised maximum, the defence one boss's big hits need, never pays
    for lost damage or speed; None counts all four in full, as before the goal rule."""
    ctx.fight, ctx.up_to = None, None
    if goal == MAPPING:
        ctx.up_to = sheetmod.BASE_MAX_RES
    elif isinstance(goal, dict):
        ctx.fight = tuple(goal["resistances"])
    elif goal is not None:
        raise MinMaxError("goal must be mapping or a fight")


def goal_lowers(before: dict, after: dict, who: str = "") -> list[str]:
    """Lines for what a change takes from a resistance the goal counts (D861.2): a counted value that falls
    (for mapping: below UP_TO), or against a fight a maximum of an element it deals that falls."""
    out = []
    for r in counted(before):
        x, y = before["hell_resistances"][r], after["hell_resistances"][r]
        if x["value"] is None or y["value"] is None:
            continue
        lower_max = (
            FIGHT in before
            and x["max"] is not None
            and y["max"] is not None
            and _num(y["max"]) < _num(x["max"])
        )
        if _res(after, r) < _res(before, r) or lower_max:
            out.append(
                f"{who}{r} resistance in Hell {x['value']} -> {y['value']} (max {x['max']} -> {y['max']})"
            )
    return out


def fight_needs(t: Tables, target: dict) -> dict:
    """What a fight needs of the character's resistances: the damage types monster_info gives each
    monster of it (`damage.with_summons` when its summons add a type, else `damage.types`; D457.1),
    for `target` = {monster, difficulty, also: [other monsters of the same fight]} as compare_builds
    takes it. {"monsters", "difficulty", "deals", "resistances"}: the elements among RESISTS it deals,
    in RESISTS' order. MinMaxError for a name no monster matches."""
    from . import simulate as sim

    if not isinstance(target, dict):
        raise MinMaxError("target must be {monster, difficulty, also}")
    names = [target.get("monster")] + list(target.get("also") or [])
    if not isinstance(target.get("also") or [], list) or len(names) > 1 + MAX_ALSO:
        raise MinMaxError(f"also must be a list of at most {MAX_ALSO} monster names")
    if not all(isinstance(q, str) and q.strip() and len(q) <= 60 for q in names):
        raise MinMaxError("target needs a monster or boss name (also: names too)")
    diff = target.get("difficulty") or "hell"
    found, deals, seen = [], set(), set()
    for q in names:
        try:
            m = sim._looked_up(t, q, diff)
        except sim.SimError as e:
            raise MinMaxError(str(e)) from e
        dm = m.get("damage") or {}
        if (
            m.get("id") or m["name"]
        ) in seen:  # one boss named twice ("Uber Baal" and uberbaal, D468.4)
            continue
        seen.add(m.get("id") or m["name"])
        found.append(m["name"])
        deals.update(dm.get("with_summons") or dm.get("types") or [])
    from .gamedata.monsters import DAMAGE_TYPES

    return {
        "monsters": found,
        "difficulty": diff,
        "deals": [x for x in DAMAGE_TYPES if x in deals]
        + sorted(deals - set(DAMAGE_TYPES)),
        "resistances": [r for r in RESISTS if r in deals],
    }


def gains(before: dict, after: dict) -> dict:
    """Each criterion's gain (positive = better) from `before` to `after` summaries."""

    def frames(a, b):
        return (_num(a) - _num(b)) if a is not None and b is not None else 0.0

    res = 0.0
    for r in counted(before):  # against a target only the elements it deals (D458.1)
        res += _res(after, r) - _res(
            before, r
        )  # sheet values are capped at each maximum; mapping's at UP_TO
    dmg = 0.0  # the main skill's DPS (#244) when the simulator works it out, else its damage per hit
    if before.get("dps") and after.get("dps") is not None:
        dmg = round(100 * (after["dps"] - before["dps"]) / before["dps"], 1)
    elif before["damage"] and after["damage"] is not None:
        dmg = round(100 * (after["damage"] - before["damage"]) / before["damage"], 1)
    out = {
        "frames": frames(before["speed"]["frames"], after["speed"]["frames"]),
        "resist": res,
        "level": _num(after["skill_level"]) - _num(before["skill_level"]),
        "damage": dmg,
        "fhr": frames(before["fhr_frames"], after["fhr_frames"]),
        "life": _num(after["life"]) - _num(before["life"]),
    }
    if FIGHT in before:  # a higher maximum of what the fight deals counts next (D458.1)
        out["resist_max"] = sum(
            _num(after["hell_resistances"][r]["max"])
            - _num(before["hell_resistances"][r]["max"])
            for r in counted(before)
        )
    return out


def score(g: dict) -> tuple:
    """The order an option is ranked by: the character's criteria, then the mercenary's (0 for an
    option on the character's own items)."""
    return tuple(g.get(c, 0.0) for c in CRITERIA) + tuple(
        g.get("merc_" + c, 0.0) for c in MERC_CRITERIA
    )


def helps(g: dict) -> bool:
    """The option does something for the build (better than nothing in the ranking order)."""
    sc = score(g)
    return sc > tuple(0 for _ in sc)


def effects(before: dict, after: dict, g: dict, lost: bool = False) -> list[str]:
    """Plain lines for what an option changes on the build. `lost`: with the gains cut to the losses
    (`costs`), only the resistances that fell."""
    out = []
    b, a = before["speed"], after["speed"]
    if g["frames"]:
        out.append(
            f"{a['kind']}: {b['frames']} -> {a['frames']} frames "
            f"({'breakpoint reached' if g['frames'] > 0 else 'breakpoint lost'})"
        )
    for r in RESISTS:
        x, y = before["hell_resistances"][r], after["hell_resistances"][r]
        if lost and not (
            g["resist"] < 0
            and _num(y["value"]) < _num(x["value"])
            and r in counted(before)
        ):
            continue
        if x["value"] != y["value"] or x["max"] != y["max"]:
            out.append(
                f"{r} resistance in Hell {x['value']} -> {y['value']} (max {y['max']})"
            )
    if g["level"]:
        out.append(
            f"{after.get('skill') or 'main skill'} level {before['skill_level']} -> {after['skill_level']}"
        )
    if g["damage"]:
        out.append(
            f"main skill {'DPS' if after.get('dps') is not None else 'damage'} {g['damage']:+g}%"
        )
    if g["fhr"]:
        out.append(
            f"hit recovery {before['fhr_frames']} -> {after['fhr_frames']} frames"
        )
    if g["life"]:
        out.append(f"life {g['life']:+g}")
    return out


def trade_off(best: dict, other: dict) -> bool:
    """Each of the two is better at one of the first four criteria."""
    a, b = best["gains"], other["gains"]
    cs = TRADE_CRITERIA + MERC_TRADE_CRITERIA
    return any(b.get(c, 0) > a.get(c, 0) for c in cs) and any(
        a.get(c, 0) > b.get(c, 0) for c in cs
    )


def costs(o: dict, base: dict, merc: bool = False) -> list[str]:
    """What option `o` itself loses among the first four criteria (the mercenary's first three too), as
    the lines `effects` gives for them; empty when it loses none (D410.1). `base`: what it was measured on."""
    cs = TRADE_CRITERIA + MERC_TRADE_CRITERIA
    neg = {c: (v if c in cs and v < 0 else 0.0) for c, v in o["gains"].items()}
    if not any(neg.values()):
        return []
    if not merc:
        return effects(base, o["after"], neg, lost=True)
    return effects(base["char"], o["after"]["char"], neg, lost=True) + merc_effects(
        base["merc"], o["after"]["merc"], neg, lost=True
    )


def lowered(before: dict, after: dict, who: str = "") -> list[str]:
    """Lines for each Hell resistance whose maximum falls from `before` to `after`, or that falls from
    its cap (D456.1): what the plan does not give up unless asked (`lower_max`); against a target only
    the elements it deals (D458.1). `who`: "mercenary "."""
    out = []
    for r in counted(before):
        x, y = before["hell_resistances"][r], after["hell_resistances"][r]
        if x["max"] is None or y["max"] is None:
            continue
        capped = x["value"] is not None and _num(x["value"]) >= _num(x["max"])
        if _num(y["max"]) < _num(x["max"]) or (
            capped and _num(y["value"]) < _num(x["value"])
        ):
            out.append(
                f"{who}{r} resistance in Hell {x['value']} -> {y['value']} "
                f"(max {x['max']} -> {y['max']})"
            )
    return out


def max_costs(o: dict, base: dict, merc: bool = False) -> list[str]:
    """`lowered` for option `o` against what it was measured on (the character's and, for the
    mercenary's items, the mercenary's resistances)."""
    if not merc:
        return lowered(base, o["after"])
    return lowered(base["char"], o["after"]["char"]) + lowered(
        base["merc"], o["after"]["merc"], "mercenary "
    )


# ---------------------------------------------------------------- the mercenary's own numbers (D307.2)


def merc_summary(ms: dict) -> dict:
    """The mercenary sheet's numbers its items are ranked on: attack frames (its IAS breakpoint), Hell
    resistances (capped, as the sheet gives them), its damage per hit (the middle of a hit's average with
    critical and deadly strikes, else of its range, D326.2; of its skills' and normal attack's hits weighted
    by how often it picks each, the block's per_attack, D333.2; the normal attack alone when that is
    missing), hit-recovery frames, life."""
    sp = ms.get("speed") or {}
    res = {}
    for r in RESISTS:
        v = (ms.get("resistances") or {}).get(r) or {}
        res[r] = {
            "value": ((v.get("by_difficulty") or {}).get("hell") or {}).get("value"),
            "max": v.get("max"),
        }
    dph = ms.get("damage_per_hit") or {}
    per = (dph.get("per_attack") or {}).get("value")
    return {
        "attack_frames": ((sp.get("ias") or {}).get("breakpoint") or {}).get("frames"),
        "fhr_frames": ((sp.get("fhr") or {}).get("breakpoint") or {}).get("frames"),
        "hell_resistances": res,
        "damage_per_hit": per
        if per is not None
        else damage.hit_mid(dph.get("attack") or {}),
        "life": ((ms.get("vitals") or {}).get("life") or {}).get("value"),
    }


def merc_gains(before: dict, after: dict) -> dict:
    def frames(a, b):
        return (_num(a) - _num(b)) if a is not None and b is not None else 0.0

    res = sum(_res(after, r) - _res(before, r) for r in counted(before))
    dmg = 0.0
    if before["damage_per_hit"] and after["damage_per_hit"] is not None:
        dmg = round(
            100
            * (after["damage_per_hit"] - before["damage_per_hit"])
            / before["damage_per_hit"],
            1,
        )
    return {
        "merc_frames": frames(before["attack_frames"], after["attack_frames"]),
        "merc_resist": res,
        "merc_damage": dmg,
        "merc_fhr": frames(before["fhr_frames"], after["fhr_frames"]),
        "merc_life": _num(after["life"]) - _num(before["life"]),
    }


def merc_effects(before: dict, after: dict, g: dict, lost: bool = False) -> list[str]:
    out = []
    if g["merc_frames"]:
        out.append(
            f"mercenary attack: {before['attack_frames']} -> {after['attack_frames']} frames"
        )
    for r in RESISTS:
        x, y = before["hell_resistances"][r], after["hell_resistances"][r]
        if lost and not (
            g["merc_resist"] < 0
            and _num(y["value"]) < _num(x["value"])
            and r in counted(before)
        ):
            continue
        if x["value"] != y["value"] or x["max"] != y["max"]:
            out.append(
                f"mercenary {r} resistance in Hell {x['value']} -> {y['value']} (max {y['max']})"
            )
    if g["merc_damage"]:
        out.append(
            f"mercenary damage per hit (its average attack) {before['damage_per_hit']:g} -> "
            f"{after['damage_per_hit']:g} "
            f"({g['merc_damage']:+g}%)"
        )
    if g["merc_fhr"]:
        out.append(
            f"mercenary hit recovery {before['fhr_frames']} -> {after['fhr_frames']} frames"
        )
    if g["merc_life"]:
        out.append(f"mercenary life {g['merc_life']:+g}")
    return out


# ---------------------------------------------------------------- evaluation


class _Items:
    """One owner's item list as it is, the changes chosen so far and the edited items."""

    def item_list(self, extra: dict | None = None) -> list:
        out = list(self.items)
        for i, it in {**self.built, **(extra or {})}.items():
            out[i] = it
        return out


@dataclass
class Merc(_Items):
    """The living (or dead) mercenary: its items and how its sheet and auras are worked out (D307.2)."""

    compute: object  # merc items -> merc sheet (sheet.compute_merc)
    party: (
        object  # merc sheet -> its auras as sheet.compute takes them (sheet.merc_party)
    )
    items: list
    level: int
    edits: dict = field(default_factory=dict)
    built: dict = field(default_factory=dict)
    # (items before, items after, edited index) -> the first worn item the edit leaves unwearable, or None
    check: object = None


@dataclass
class Ctx(_Items):
    t: Tables
    ch: object
    compute: object  # (items, merc auras or None = the mercenary's as it is) -> sheet
    main: dict
    items: list  # the character's item list as it is
    level: int
    edits: dict = field(default_factory=dict)  # index in items -> changes so far
    built: dict = field(default_factory=dict)  # index -> the edited Item
    evaluated: int = 0
    notes: list = field(default_factory=list)
    merc: Merc | None = None
    party: list | None = (
        None  # the mercenary's auras after its chosen changes (None: as it is)
    )
    keep_max: bool = (
        False  # socket_option measures only fillers that lower no maximum (D456.1)
    )
    fight: tuple | None = (
        None  # the elements a target deals: the only resistances counted (D458.1)
    )
    up_to: int | None = (
        None  # the mapping goal: each resistance counts up to this (set_goal, D861.1)
    )
    phase: tuple = ()  # (merc, kind) being planned: the jewel screen is kept per phase
    jewel_screen: dict = field(default_factory=dict)
    screen_part: dict = field(
        default_factory=dict
    )  # a jewel screen begun before a Pause (D861.3)
    deadline: float | None = (
        None  # process time a call in parts pauses its jewel screen at (D861.3)
    )
    screened: int = 0  # jewels screened in this call
    owned: dict = field(
        default_factory=dict
    )  # key -> a jewel in the character's inventory or stash (D327.1)
    owned_used: set = field(
        default_factory=set
    )  # keys of owned jewels the plan already put in a socket
    readings: dict = field(
        default_factory=dict
    )  # (merc, index) -> itemedit.read_rolls of the item (D894.2)
    # the edits and options already measured, while one upgrade-finder call (upgrades.advise) runs: it chooses no
    # change, so the same edit or option gives the same answer again (D976.7); None: nothing kept
    measured: dict | None = None

    def side(self, merc: bool) -> _Items:
        return self.merc if merc else self

    def summary_of(self, extra: dict | None = None, party: list | None = None) -> dict:
        self.evaluated += 1
        s = summary(
            self.compute(
                self.item_list(extra), party if party is not None else self.party
            ),
            self.main,
        )
        s["skill"] = self.main["skill"]
        if self.fight is not None:
            s[FIGHT] = list(self.fight)
        if self.up_to is not None:
            s[UP_TO] = self.up_to
        return s

    def merc_base(self) -> dict:
        """What a mercenary option is measured against: the character's summary, the mercenary's and its
        auras, with every change chosen so far."""
        self.evaluated += 1
        ms = self.merc.compute(self.merc.item_list())
        m = merc_summary(ms)
        if self.fight is not None:
            m[FIGHT] = list(self.fight)
        if self.up_to is not None:
            m[UP_TO] = self.up_to
        return {"char": self.summary_of(), "merc": m, "party": self.merc.party(ms)}


def _edit(ctx: Ctx, i: int, changes: dict, merc: bool = False):
    """(changes as item_edit normalises them, the edited Item) for item i (of the mercenary's list when
    `merc`) with `changes` on top of the edits chosen so far, or (None, reason)."""
    if ctx.measured is None:
        return _edit_made(ctx, i, changes, merc)
    key = (
        "edit",
        merc,
        i,
        repr(changes),
    )  # kept within one advise call; read, never changed (D976.7)
    if key not in ctx.measured:
        ctx.measured[key] = _edit_made(ctx, i, changes, merc)
    return ctx.measured[key]


def _edit_made(ctx: Ctx, i: int, changes: dict, merc: bool = False):
    sd = ctx.side(merc)
    merged = dict(sd.edits.get(i, {}))
    for k, v in changes.items():
        if k == "rolls":
            merged["rolls"] = {**merged.get("rolls", {}), **v}
        else:
            merged[k] = v
    try:
        # a candidate's plan needs no option lists or roll views; the item as it is (no changes) does; every plan
        # of one item reads the same rolls (D894.2)
        key = (merc, i)
        if key not in ctx.readings:
            ctx.readings[key] = ie.read_rolls(ctx.t, ie.decode(sd.items[i], ctx.t))
        pl = ie.plan(
            ctx.t,
            sd.items[i],
            merged,
            sd.level,
            ctx.owned,
            random.Random(0),
            view=not changes,
            reading=ctx.readings[key],
        )
        new = ie.build(ctx.t, sd.items[i], pl)
    except (ie.EditError, fg.ForgeError) as e:
        return None, str(e)
    if (
        changes
    ):  # no edit leaves a worn item (either weapon set, or the mercenary's) unwearable
        it, problem = sd.items[i], None
        old_items, new_items = sd.item_list(), sd.item_list({i: new})
        if (
            not merc
            and ctx.ch is not None
            and (
                it.mode == MODE_EQUIPPED
                or (
                    it.mode == MODE_STORED
                    and it.page == PAGE_INVENTORY
                    and ctx.t.is_type(it.code, "char")
                )
            )
        ):
            problem = sheetmod.worn_edit_problem(ctx.ch, ctx.t, old_items, new_items, i)
        elif merc and sd.check is not None and it.mode == MODE_EQUIPPED:
            problem = sd.check(old_items, new_items, i)
        if problem:
            return None, problem
    return pl, new


def worn(
    ctx: Ctx, weapon_set: int, merc: bool = False
) -> list[tuple[int, sheetmod.Worn]]:
    """(index, Worn) of the items that count on the sheet: the equipped ones of the weapon set and the
    inventory charms (D307.1); for `merc`, the mercenary's equipped items (it has one weapon set)."""
    items = ctx.side(merc).items
    out = []
    for w in sheetmod.gather(ctx.t, items, 1 if merc else weapon_set):
        if not w.active or (
            w.item.mode != MODE_EQUIPPED and (merc or w.slot != "charm")
        ):
            continue
        out.append((next(i for i, x in enumerate(items) if x is w.item), w))
    return out


def _fillers(t: Tables, it: Item, level: int) -> list[str]:
    """Gem and rune codes worth trying in this item's sockets, of a level the wearer has. A low-quality,
    normal or superior item gets gems only: runes in it in a runeword's order would make the runeword in
    the game, which an edit does not. D2Common #10918 (6FD76BA0) forms a runeword in quality 1, 2 or 3
    (entry socket-insert-and-runeword-lookup, D733.1)."""
    codes = sorted(
        c for c in t.gems if t.item(c) is not None and t.item(c).levelreq <= level
    )
    if it.quality in (1, 2, 3):
        codes = [c for c in codes if not t.is_type(c, "rune")]
    return _undominated(t, it, codes)


def _undominated(t: Tables, it: Item, codes: list[str]) -> list[str]:
    """The codes left once every one whose socket stats in this item (Gems.txt, as the sheet reads them)
    another one gives too, each at least as much, is dropped: a chipped gem next to its perfect one
    (D307.5). Ties keep the first."""
    from .tooltip import gem_stats

    d = t.item(it.code)
    weapon = t.is_type(it.code, "weap")
    st = {
        c: {
            (s["id"], s.get("param", 0)): s["value"]
            for s in gem_stats(t, c, d.gemapplytype if d else 0, d, weapon)
        }
        for c in codes
    }

    def covers(b: dict, a: dict) -> bool:
        return all(k in b and (b[k] >= v if v > 0 else b[k] <= v) for k, v in a.items())

    out = []
    for n, c in enumerate(codes):
        if not st[c]:
            continue
        if any(
            covers(st[o], st[c]) and (st[o] != st[c] or m < n)
            for m, o in enumerate(codes)
            if o != c
        ):
            continue
        out.append(c)
    return out


# ---------------------------------------------------------------- jewels as fillers (D307.3)


def jewel_affixes(t: Tables, level: int) -> list[dict]:
    """The magic affixes a jewel of item level 99 can roll (forge.affix_ok: spawnable, frequency, level,
    itype) whose level requirement the wearer meets, the strongest tier of each kind only: per affix
    group and property codes, the row with the highest level. {suffix, id, group, rare, name}.
    A pure answer of the tables: kept per Tables and level, each call gets its own copies (D894.3)."""
    key = ("_jewel_affixes", level)
    if key not in t._extra:
        t._extra[key] = _jewel_affixes(t, level)
    return [dict(a) for a in t._extra[key]]


def _jewel_affixes(t: Tables, level: int) -> list[dict]:
    best: dict = {}
    for suffix, rows in ((False, t.magic_prefixes), (True, t.magic_suffixes)):
        for idx in range(1, len(rows)):
            if fg.affix_ok(t, suffix, idx, JEWEL, fg.MAX_LEVEL, 4) is not None:
                continue
            row = t.magic_affix(suffix, idx)
            if fg._i(row.get("levelreq")) > level:
                continue
            kind = (
                suffix,
                row.get("group", "").strip(),
                tuple(row.get(f"mod{n}code", "").strip() for n in (1, 2, 3)),
            )
            lvl = fg._i(row.get("level"))
            if kind not in best or lvl > best[kind]["level"]:
                best[kind] = {
                    "suffix": suffix,
                    "id": idx,
                    "group": kind[1],
                    "level": lvl,
                    "rare": fg.affix_ok(t, suffix, idx, JEWEL, fg.MAX_LEVEL, 6) is None,
                    "name": row.get("Name", "").strip(),
                }
    return list(best.values())


def jewel_uniques(t: Tables, level: int) -> list[int]:
    """UniqueItems rows on the jewel base (PD2: the Rainbow Facets) that the wearer can use."""
    out = []
    for idx, row in enumerate(t.uniques):
        if (
            row.get("code", "").strip() == JEWEL
            and row.get("enabled", "").strip() == "1"
            and fg._i(row.get("lvl req")) <= level
        ):
            out.append(idx)
    return out


def _magic(t: Tables, a: dict) -> dict:
    """A magic jewel with affix `a` alone. PD2 gives a jewel of item level 85 or more both a prefix and a
    suffix (forge.magic_forced_level, D657.3), so this one is of the highest item level below that, when the
    affix rolls there too: the same stats, on a jewel the game can make."""
    spec = {
        "quality": "magic",
        "base": JEWEL,
        ("suffixes" if a["suffix"] else "prefixes"): [a["id"]],
    }
    forced = fg.magic_forced_level(t, JEWEL)
    if (
        forced
        and forced <= fg.MAX_LEVEL
        and fg.affix_ok(t, a["suffix"], a["id"], JEWEL, forced - 1, 4) is None
    ):
        spec["ilvl"] = forced - 1
    return spec


def _combined(quality: str, picks: list[dict]) -> dict:
    return {
        "quality": quality,
        "base": JEWEL,
        "prefixes": [a["id"] for a in picks if not a["suffix"]],
        "suffixes": [a["id"] for a in picks if a["suffix"]],
    }


def _top(ranked: list, suffix: bool, n: int, rare: bool) -> list[dict]:
    """The n best affixes of one side, each of its own group (one affix per group on an item)."""
    out, groups = [], set()
    for _sc, a in ranked:
        if a["suffix"] != suffix or (rare and not a["rare"]) or a["group"] in groups:
            continue
        out.append(a)
        groups.add(a["group"])
        if len(out) == n:
            break
    return out


def _rare_picks(t: Tables, ranked: list, affixes: list[dict]) -> list[dict] | None:
    """A rare jewel's affixes: the best two of each side the rare tables allow, filled up with any legal
    rare affix (each of its own group, at most two a side) to the count PD2 gives every rare jewel, 4
    (forge.rare_affix_range; brain entry rare-affix-count-by-item-level, D703.11, D732.1). None when the
    tables cannot fill it."""
    count = fg.rare_affix_range(t, JEWEL, fg.MAX_LEVEL)[0]
    rare = _top(ranked, False, 2, True) + _top(ranked, True, 2, True)
    for a in affixes:
        if len(rare) >= count:
            break
        if (
            a["rare"]
            and a not in rare
            and a["group"] not in {r["group"] for r in rare}
            and sum(1 for r in rare if r["suffix"] == a["suffix"]) < 2
        ):
            rare.append(a)
    return rare[:count] if len(rare) >= count else None


def jewel_candidates(
    ctx: Ctx,
    base: dict,
    i: int,
    changes: dict,
    sockets: int,
    merc: bool,
    have: list | None = None,
) -> list[tuple]:
    """Jewel specs worth trying in `sockets` empty sockets of item i. Screen: each affix kind alone (a
    magic jewel with it in every one of those sockets) and each unique jewel; the ones that help are kept
    for the whole phase (side, kind, number of sockets: a jewel gives the same stats in any socket, so
    only the plan's earlier choices could move it, D307.3). From the affixes that help: a magic jewel (the
    best prefix and suffix) and a rare one (the best two of each side the rare tables allow, filled up to
    the 4 affixes PD2 gives every rare jewel, _rare_picks). Returns (score, spec) of the ones
    that help on this item, best first. `have`: the fillers the other sockets keep (default: the item's own)."""
    sd = ctx.side(merc)
    if have is None:
        have = [{"from": n} for n in range(len(sd.items[i].children))]
    affixes = jewel_affixes(ctx.t, sd.level)

    def measure(spec: dict):
        o = _option(
            ctx,
            base,
            i,
            "fillers",
            {**changes, "fillers": have + [spec] * sockets},
            "",
            merc,
        )
        return None if o is None else score(o["gains"])

    key = (merc, sockets, ctx.phase)
    if key not in ctx.jewel_screen:
        # the screen goes affix by affix, then unique by unique; with a deadline (the upgrade advisor's parts,
        # D861.3) it may stop between two of them and go on from there in the next call (`screen_part`)
        part = ctx.screen_part.setdefault(
            key, {"at": 0, "ranked": [], "uat": 0, "uniques": []}
        )
        rows = jewel_uniques(ctx.t, sd.level)
        while part["at"] < len(affixes):
            _pause(ctx)
            sc = measure(_magic(ctx.t, affixes[part["at"]]))
            if sc is not None and helps_score(sc):
                part["ranked"].append((sc, part["at"]))
            part["at"] += 1
        while part["uat"] < len(rows):
            _pause(ctx)
            if helps_score(
                measure({"quality": "unique", "id": rows[part["uat"]]}) or (0,)
            ):
                part["uniques"].append(rows[part["uat"]])
            part["uat"] += 1
        ranked = sorted(part["ranked"], key=lambda x: x[0], reverse=True)
        ctx.jewel_screen[key] = (
            [affixes[n] for _sc, n in ranked],
            list(part["uniques"]),
        )
        del ctx.screen_part[key]
    good, uniques = ctx.jewel_screen[key]
    ranked = [(None, a) for a in good]
    specs = [_magic(ctx.t, good[0])] if good else []
    picks = _top(ranked, False, 1, False) + _top(ranked, True, 1, False)
    if len(picks) == 2:
        specs.append(_combined("magic", picks))
    rare = _rare_picks(ctx.t, ranked, affixes)
    if rare is not None and len(
        _top(ranked, False, 2, True) + _top(ranked, True, 2, True)
    ) > len(picks):
        specs.append(
            _combined("rare", rare)
        )  # more helpful affixes than a magic jewel holds
    specs += [{"quality": "unique", "id": row} for row in uniques]
    out = []
    for spec in specs:
        sc = measure(spec)
        if sc is not None and helps_score(sc):
            out.append((sc, spec))
    out.sort(key=lambda x: x[0], reverse=True)
    return out


class Pause(Exception):
    """The deadline of a call in parts passed inside a jewel screen (D861.3): what is screened is in screen_part."""


def _pause(ctx: Ctx) -> None:
    """Pause at the deadline, but only after this call screened something, so every call moves on."""
    if ctx.deadline is not None and ctx.screened and time.process_time() > ctx.deadline:
        raise Pause()
    ctx.screened += 1


def helps_score(sc: tuple) -> bool:
    return sc > tuple(0 for _ in sc)


def _jewel_name(t: Tables, spec: dict) -> str:
    try:
        it, _p = fg.build(t, spec, random.Random(0))
    except fg.ForgeError:
        return "jewel"
    d = it.describe(t, rolls=False)
    lines = d.get("lines") or []
    return f"{d['name']} ({'; '.join(lines)})" if lines else d["name"]


# ---------------------------------------------------------------- options of one item


def _measure(
    ctx: Ctx, base: dict, i: int, new: Item, merc: bool
) -> tuple[dict, list, dict]:
    """(gains, effects, after) of item i replaced by `new`; for the mercenary: its sheet with the item, the
    character's sheet with the auras that sheet gives (only worked out again when they change)."""
    if not merc:
        after = ctx.summary_of({i: new})
        g = gains(base, after)
        return g, effects(base, after, g), after
    ctx.evaluated += 1
    ms = ctx.merc.compute(ctx.merc.item_list({i: new}))
    m_after = merc_summary(ms)
    party = ctx.merc.party(ms)
    c_after = base["char"] if party == base["party"] else ctx.summary_of(party=party)
    cg, mg = gains(base["char"], c_after), merc_gains(base["merc"], m_after)
    return (
        {**cg, **mg},
        effects(base["char"], c_after, cg) + merc_effects(base["merc"], m_after, mg),
        {"char": c_after, "merc": m_after, "party": party},
    )


def _option(
    ctx: Ctx,
    base: dict,
    i: int,
    kind: str,
    changes: dict,
    label: str,
    merc: bool = False,
    **extra,
) -> dict | None:
    if ctx.measured is None:
        got = _option_made(ctx, base, i, changes, merc)
    else:
        # kept within one advise call, with the sheets it counted, which it counts again (D976.7)
        key = ("option", id(base), merc, i, repr(changes))
        hit = ctx.measured.get(key)
        if hit is None:
            n = ctx.evaluated
            got = _option_made(ctx, base, i, changes, merc)
            ctx.measured[key] = (base, got, ctx.evaluated - n)
        else:
            got = hit[1]
            ctx.evaluated += hit[2]
    if got is None:
        return None
    pl, new, g, eff, after = got
    return {
        "kind": kind,
        "label": label,
        "changes": changes,
        "normalised": pl.changes,
        "gains": g,
        "effects": eff,
        "after": after,
        "_item": new,
        **extra,
    }


def _option_made(
    ctx: Ctx, base: dict, i: int, changes: dict, merc: bool
) -> tuple | None:
    pl, new = _edit(ctx, i, changes, merc)
    if pl is None:
        return None
    g, eff, after = _measure(ctx, base, i, new, merc)
    return pl, new, g, eff, after


def _best_filler(
    ctx: Ctx,
    base: dict,
    i: int,
    changes: dict,
    sockets: int,
    merc: bool = False,
    have: list | None = None,
) -> tuple[object, dict | None]:
    """The gem, rune or jewel made new (a forge spec, D307.3) that, in every one of `sockets` empty
    sockets, helps the build most. `have`: the fillers the other sockets keep (default: the item's own)."""
    sd = ctx.side(merc)
    best, best_opt = None, None
    if have is None:
        have = [{"from": n} for n in range(len(sd.items[i].children))]
    tries = list(_fillers(ctx.t, sd.items[i], sd.level)) + [
        spec
        for _sc, spec in jewel_candidates(ctx, base, i, changes, sockets, merc, have)
    ]
    for code in tries:
        o = _option(
            ctx,
            base,
            i,
            "fillers",
            {**changes, "fillers": have + [code] * sockets},
            "",
            merc,
        )
        if o is None:
            continue
        if best_opt is None or score(o["gains"]) > score(best_opt["gains"]):
            best, best_opt = code, o
    return best, best_opt


def _filler_name(t: Tables, code) -> str:
    if isinstance(code, dict):
        return _jewel_name(t, code)
    from .tooltip import clean

    return clean(t.item_name(code)) or code


# ---------------------------------------------------------------- owned jewels and socket swaps (D327.1-D327.3)

UNSOCKET_TO = "stash"  # where a filler that comes out of a socket goes (D327.3); minmax_apply falls back


def _is_from(f) -> bool:
    return isinstance(f, dict) and set(f) == {"from"}


def _is_key(f) -> bool:
    return isinstance(f, dict) and set(f) == {"key"}


def _jewel_stats(t: Tables, it: Item) -> dict:
    return {k: v for k, v in ie.stat_dict(ie.decode(it, t).main).items() if v}


def owned_candidates(ctx: Ctx, level: int, exclude: set, sockets: int) -> list[str]:
    """Keys of the owned jewels (D327.1) worth trying in an item with `sockets` sockets: not used by the
    plan yet nor in `exclude`, of a level the wearer has (Item.requirements), and not one whose every
    stat `sockets` others give too, each at least as much (D307.5 does this for gems with one: a gem is
    made new as often as needed, an owned jewel is there once; of equal ones the first count)."""
    t = ctx.t
    keys = [
        k
        for k, j in ctx.owned.items()
        if k not in ctx.owned_used
        and k not in exclude
        and j.requirements(t).get("level", 0) <= level
    ]
    st = {k: _jewel_stats(t, ctx.owned[k]) for k in keys}

    def covers(b: dict, a: dict) -> bool:
        return all(k in b and (b[k] >= v if v > 0 else b[k] <= v) for k, v in a.items())

    out = []
    for n, k in enumerate(keys):
        if not st[k]:
            continue
        if (
            sum(
                1
                for m, o in enumerate(keys)
                if o != k and covers(st[o], st[k]) and (st[o] != st[k] or m < n)
            )
            >= sockets
        ):
            continue
        out.append(k)
    return out


def _owned_name(t: Tables, it: Item) -> str:
    from .items import PAGE_NAMES

    return f"{_described(t, it)} from the {PAGE_NAMES.get(it.page, 'inventory')}"


def _described(t: Tables, it: Item) -> str:
    d = it.describe(t, rolls=False)
    lines = d.get("lines") or []
    return (
        f"{d['name']} ({'; '.join(lines)})" if lines and it.quality != 7 else d["name"]
    )


def _socketed_name(t: Tables, it: Item, ch: Item) -> str:
    """A gem or rune in item `it`, with what Gems.txt gives this item (its gemapplytype), as the sheet
    counts it (Item.socket_stats). Not the socketed item's own saved stat list: a Vex Rune in
    HensenJuang's armour saves +21% to Maximum Fire Resist, Gems.txt gives an armour +5 (D456.2)."""
    from . import tooltip

    d = t.item(it.code)
    lines = (
        tooltip.stat_lines(
            t,
            tooltip.gem_stats(
                t, ch.code, d.gemapplytype, d, t.is_type(it.code, "weap")
            ),
        )
        if d is not None
        else []
    )
    name = tooltip.clean(t.item_name(ch.code)) or ch.code.strip()
    return f"{name} ({'; '.join(lines)})" if lines else name


def _fill_name(ctx: Ctx, it: Item, f) -> str:
    """What one fillers entry is, in words: the item's own filler, an owned jewel or one made new."""
    if f is None:
        return "empty"
    if _is_from(f):
        ch = it.children[f["from"]]
        if ch.code and ch.code.strip() in ctx.t.gems:
            return _socketed_name(ctx.t, it, ch)
        return _described(ctx.t, ch)
    if _is_key(f):
        return "your " + _owned_name(ctx.t, ctx.owned[f["key"]])
    return _filler_name(ctx.t, f)


def socket_option(ctx: Ctx, base: dict, i: int, merc: bool = False) -> dict | None:
    """The best fillers for every socket of item i (not a runeword), on top of what ctx already chose
    (D327.2). The empty sockets first get the best gem, rune or jewel made new (D307.3). Then socket by
    socket, the one whose filler counts least first: its filler is replaced by the made-new one or by an
    owned jewel (D327.1) when that ranks better; an owned jewel also takes the place of a made-new one
    that ranks the same (it is the character's own, nothing is made), and the item's own filler stays when
    nothing ranks better. A filler that comes out goes to the stash (D327.3). None when nothing changes."""
    sd = ctx.side(merc)
    it = sd.items[i]
    if it.flag(FLAG_RUNEWORD):
        return None
    cur_item = sd.built.get(i, it)
    start = list(
        sd.edits.get(i, {}).get("fillers")
        or [{"from": n} for n in range(len(it.children))]
    )
    fill: list = start + [None] * max(0, cur_item.sockets - len(start))
    if not fill:
        return None
    exclude = {f["key"] for f in fill if _is_key(f)}
    owned = owned_candidates(ctx, sd.level, exclude, len(fill))
    if not owned and None not in fill and not any(_is_from(f) for f in fill):
        return (
            None  # every socket already holds what this plan made: nothing to compare
        )

    def changes(f: list) -> dict:
        ch: dict = {"fillers": [x for x in f if x is not None]}
        kept = {x["from"] for x in ch["fillers"] if _is_from(x)}
        if any(n not in kept for n in range(len(it.children))):
            ch["unsocket_to"] = UNSOCKET_TO
        return ch

    def measure(f: list):
        o = _option(ctx, base, i, "fillers", changes(f), "", merc)
        if o is not None and ctx.keep_max and max_costs(o, base, merc):
            return None  # the plan keeps the higher maximum (D456.1)
        return o

    empties = [p for p, f in enumerate(fill) if f is None]
    new = None
    if empties:
        rest = [f for f in fill if f is not None]
        new, _o = _best_filler(ctx, base, i, {}, len(empties), merc, rest)
        if new is not None:
            fill = [new if f is None else f for f in fill]
    elif any(_is_from(f) for f in fill):
        # the best made-new filler for one socket, the others as they are but the first one kept out that can
        # come out without leaving a worn item unwearable (a +Strength gem another item needs stays in)
        froms = [p for p, f in enumerate(fill) if _is_from(f)]
        p0 = next(
            (
                p
                for p in froms
                if measure(fill[:p] + [None] + fill[p + 1 :]) is not None
            ),
            froms[0],
        )
        new, _o = _best_filler(ctx, base, i, {}, 1, merc, fill[:p0] + fill[p0 + 1 :])
    cur = measure(fill)
    if cur is None:
        return None
    if not owned and not any(_is_from(f) for f in fill):
        owned = (
            order
        ) = []  # only empty sockets, now made new: nothing else to compare them with
    else:
        order = _least_first(fill, measure)
    if (
        owned
    ):  # at most one owned jewel per socket: keep the ones that rank best in the first
        p = order[0]
        ranked = []
        for k in owned:
            o = measure(fill[:p] + [{"key": k}] + fill[p + 1 :])
            if o is not None:
                ranked.append((score(o["gains"]), k))
        ranked.sort(key=lambda x: x[0], reverse=True)
        owned = [k for _sc, k in ranked[: len(fill)]]
    for p in order:
        here = fill[p]
        alts = []
        if new is not None and (here is None or _is_from(here)):
            alts.append(new)
        alts += [
            {"key": k}
            for k in owned
            if not any(_is_key(f) and f["key"] == k for f in fill)
        ]
        best, best_sc = None, score(cur["gains"])
        made_new = here is not None and not _is_from(here) and not _is_key(here)
        for a in alts:
            f2 = fill[:p] + [a] + fill[p + 1 :]
            o = measure(f2)
            if o is None:
                continue
            sc = score(o["gains"])
            if sc > best_sc or (
                sc == best_sc and best is None and made_new and _is_key(a)
            ):
                best, best_sc = (a, f2, o), sc
        if best is not None:
            fill, cur = best[1], best[2]
    if [f for f in fill if f is not None] == start:
        return None
    cur["label"] = _socket_label(ctx, it, start, fill)
    cur["owned"] = [f["key"] for f in fill if _is_key(f) and f["key"] not in exclude]
    return cur


def _least_first(fill: list, measure) -> list[int]:
    """Socket positions, the one whose filler counts least first: the build loses least without it."""
    without = []
    for p, f in enumerate(fill):
        if f is None:
            without.append(((float("inf"),), p))
            continue
        o = measure(fill[:p] + [None] + fill[p + 1 :])
        without.append(((score(o["gains"]) if o else ()), p))
    return [p for _sc, p in sorted(without, key=lambda x: x[0], reverse=True)]


def _socket_label(ctx: Ctx, it: Item, start: list, fill: list) -> str:
    """What changes in the sockets, alike changes grouped: "2 empty sockets: X", "Y -> your Z from the
    stash", and where what comes out goes."""
    groups: dict = {}
    for p, f in enumerate(fill):
        was = start[p] if p < len(start) else None
        if f == was:
            continue
        g = (_fill_name(ctx, it, was), _fill_name(ctx, it, f))
        groups[g] = groups.get(g, 0) + 1
    parts = []
    for (was, now), n in groups.items():
        if was == "empty":
            parts.append(f"{n} empty socket{'s' if n > 1 else ''}: {now}")
        else:
            parts.append(f"{f'{n}x ' if n > 1 else ''}{was} -> {now}")
    out = "; ".join(parts)
    kept = {x["from"] for x in fill if _is_from(x)}
    if any(n not in kept for n in range(len(it.children))):
        out += f" (what comes out goes to the {UNSOCKET_TO})"
    return out


def options_for(
    ctx: Ctx, base: dict, i: int, w: sheetmod.Worn, kinds: tuple, merc: bool = False
) -> list[dict]:
    """Every option of one item (of the mercenary when `merc`), measured on top of what ctx already chose."""
    t, sd = ctx.t, ctx.side(merc)
    it = sd.items[i]
    cur, _ = _edit(ctx, i, {}, merc)  # the item with the edits chosen so far
    if cur is None:
        return []
    opts: list[dict] = []
    if "perfect" in kinds:
        # (a roll saved outside its range counts only on the worse side of its best: one above it, or one whose
        # value cannot be told, is never lowered or guessed by every roll perfect)
        if any(
            r.get("editable") and r.get("below_best", r.get("perfect") is False)
            for r in cur.rolls
        ):
            o = _option(
                ctx, base, i, "perfect", {"perfect": True}, "every roll perfect", merc
            )
            if o:
                opts.append(o)
    corr = cur.options.get("corruptions") or []
    if "corrupt" in kinds and "corrupt" not in sd.edits.get(i, {}):
        filler_for: dict = {}
        for c in corr:
            if not c.get("forgeable"):
                continue
            label = "corruption: " + ("; ".join(c.get("lines") or []) or "no change")
            ch = {"corrupt": c["id"]}
            socks = next(
                (
                    int(x[9:-1])
                    for x in c.get("lines") or []
                    if x.startswith("Sockets (")
                ),
                0,
            )
            if socks:
                if "code" not in filler_for:
                    filler_for["code"], _ = _best_filler(ctx, base, i, ch, socks, merc)
                if filler_for["code"]:
                    ch = {
                        **ch,
                        "fillers": [{"from": n} for n in range(len(it.children))]
                        + [filler_for["code"]] * socks,
                    }
                    label += f", filled with {_filler_name(t, filler_for['code'])}"
            o = _option(
                ctx,
                base,
                i,
                "corrupt",
                ch,
                label,
                merc,
                chance=c["chance"],
                outcome=c["id"],
            )
            if o:
                opts.append(o)
    if "desecrate" in kinds and "desecrate" not in sd.edits.get(i, {}):
        if (cur.options.get("desecration") or {}).get("can"):
            for d in cur.options.get("desecrations") or []:
                if d.get("forgeable"):
                    o = _option(
                        ctx,
                        base,
                        i,
                        "desecrate",
                        {"desecrate": d["id"]},
                        "desecration: " + "; ".join(d.get("lines") or []),
                        merc,
                        chance=None,
                        outcome=d["id"],
                    )
                    if o:
                        opts.append(o)
    if "fillers" in kinds:
        o = socket_option(ctx, base, i, merc)
        if o:
            opts.append(o)
    if "base" in kinds and "upgrade" not in sd.edits.get(i, {}):
        for u in cur.options.get("upgrades") or []:
            how = "; ".join(
                ", ".join(g["name"] for g in st["ingredients"]) for st in u["steps"]
            )
            adds = [x for st in u["steps"] for x in st["lines"]]
            o = _option(
                ctx,
                base,
                i,
                "base",
                {"upgrade": u["base"]},
                f"upgraded base: {u['name']} (cube: {how})"
                + (f", adds {'; '.join(adds)}" if adds else ""),
                merc,
                base_code=u["base"],
            )
            if o:
                opts.append(o)
    return opts


def _public(o: dict) -> dict:
    return {
        k: v
        for k, v in o.items()
        if not k.startswith("_") and k not in ("after", "normalised")
    }


def _rank(opts: list[dict]) -> list[dict]:
    return sorted(opts, key=lambda o: score(o["gains"]), reverse=True)


# ---------------------------------------------------------------- the two answers


def _sides(ctx: Ctx) -> tuple:
    return (False, True) if ctx.merc is not None else (False,)


def options(ctx: Ctx, weapon_set: int, kinds: tuple = KINDS) -> dict:
    """Every option of every worn item and charm (and the mercenary's items), each measured alone against
    the sheets as they are."""
    now = ctx.summary_of()
    out = []
    for merc in _sides(ctx):
        base = ctx.merc_base() if merc else now
        ctx.phase = (merc, kinds)
        for i, w in worn(ctx, weapon_set, merc):
            opts = options_for(ctx, base, i, w, kinds, merc)
            by_kind: dict = {}
            for o in _rank(opts):
                by_kind.setdefault(o["kind"], [])
                if len(by_kind[o["kind"]]) < MAX_PER_KIND:
                    by_kind[o["kind"]].append(_public(o))
            if by_kind:
                out.append(
                    {
                        "index": i,
                        "name": w.name,
                        "slot": w.slot,
                        "options": by_kind,
                        **({"merc": True} if merc else {}),
                    }
                )
    res = {
        "main_skill": ctx.main,
        "now": now,
        "items": out,
        "sheets_computed": ctx.evaluated,
    }
    if ctx.merc is not None:
        res["merc_now"] = ctx.merc_base()["merc"]
    return res


def plan(
    ctx: Ctx,
    weapon_set: int,
    kinds: tuple = PLAN_KINDS,
    skip: set | None = None,
    merc_skip: set | None = None,
    lower: set | None = None,
    merc_lower: set | None = None,
) -> dict:
    """The greedy plan: per kind, per worn item and charm, the best option that helps, on top of the
    earlier ones; then the same over the mercenary's items (D307.2). An option that lowers a maximum
    resistance, or a resistance at its cap, is not taken: the best one that does not is, or the item is
    left as it is, and the other side is a trade-off (D456.1); `lower` / `merc_lower` (indices) are the
    items where the owner took that side."""
    start = ctx.summary_of()
    merc_start = ctx.merc_base()["merc"] if ctx.merc is not None else None
    chosen: dict = {}  # (merc, index) -> [labels]
    names: dict = {}
    trade_offs: list = []
    for merc in _sides(ctx):
        sd = ctx.side(merc)
        items = [
            (i, w)
            for i, w in worn(ctx, weapon_set, merc)
            if i not in ((merc_skip if merc else skip) or set())
        ]
        for kind in PLAN_KINDS:
            if kind not in kinds:
                continue
            ctx.phase = (merc, kind)
            for i, w in items:
                base = ctx.merc_base() if merc else ctx.summary_of()
                opts = options_for(ctx, base, i, w, (kind,), merc)
                if not opts:
                    continue
                ranked = _rank(opts)
                best = ranked[0]
                if (
                    kind != "perfect"
                    and not helps(best["gains"])
                    and not _owned_for_new(best)
                ):
                    continue  # nothing in it helps this build
                lost_max = (
                    []
                    if i in ((merc_lower if merc else lower) or set())
                    else max_costs(best, base, merc)
                )
                if lost_max:
                    keep = _keeping_max(ctx, base, i, w, kind, merc, ranked)
                    trade_offs.append(
                        {
                            "item": w.name,
                            "slot": w.slot,
                            "kind": kind,
                            "chosen": keep["label"] if keep else LEAVE,
                            "chosen_does": keep["effects"]
                            if keep
                            else ["nothing changes"],
                            "instead": best["label"],
                            "instead_does": best["effects"],
                            "instead_costs": lost_max,
                            "lowers_max": True,
                            "index": i,
                            **({"merc": True} if merc else {}),
                        }
                    )
                    if keep is None:
                        continue
                    best = keep
                for other in [] if lost_max else ranked[1:]:
                    if trade_off(best, other):
                        trade_offs.append(
                            {
                                "item": w.name,
                                "slot": w.slot,
                                "kind": kind,
                                "chosen": best["label"],
                                "chosen_does": best["effects"],
                                "instead": other["label"],
                                "instead_does": other["effects"],
                                **({"merc": True} if merc else {}),
                            }
                        )
                        break
                else:
                    # no other option to set it against (a socket swap is one option per item), but the
                    # chosen one itself costs one of those criteria for a higher one: listed too (D410.1)
                    lost = (
                        [] if lost_max else costs(best, base, merc)
                    )  # D456.1's entry is made
                    if lost:
                        trade_offs.append(
                            {
                                "item": w.name,
                                "slot": w.slot,
                                "kind": kind,
                                "chosen": best["label"],
                                "chosen_does": best["effects"],
                                "costs": lost,
                                "instead": LEAVE,
                                "instead_does": ["nothing changes"],
                                **({"merc": True} if merc else {}),
                            }
                        )
                sd.edits[i] = _merge(sd.edits.get(i, {}), best["changes"])
                sd.built[i] = best["_item"]
                ctx.owned_used.update(best.get("owned") or ())
                if merc:
                    ctx.party = best["after"]["party"]
                names[(merc, i)] = w
                chosen.setdefault((merc, i), []).append(
                    best["label"]
                    + (
                        f" ({best['chance']:g}% in the game)"
                        if best.get("chance")
                        else ""
                    )
                )
    end = ctx.summary_of()
    steps = []
    for (merc, i), labels in chosen.items():
        pl, _ = _edit(ctx, i, {}, merc)
        w = names[(merc, i)]
        steps.append(
            {
                "index": i,
                "name": w.name,
                "slot": w.slot,
                "changes": pl.changes,
                "does": labels,
                **({"merc": True} if merc else {}),
            }
        )
    g = gains(start, end)
    res = {
        "main_skill": ctx.main,
        "steps": steps,
        "trade_offs": trade_offs,
        "before": start,
        "after": end,
        "effects": effects(start, end, g),
        "sheets_computed": ctx.evaluated,
    }
    if ctx.merc is not None:
        merc_end = ctx.merc_base()["merc"]
        res.update(merc_before=merc_start, merc_after=merc_end)
        res["effects"] += merc_effects(
            merc_start, merc_end, merc_gains(merc_start, merc_end)
        )
    return res


def _keeping_max(
    ctx: Ctx, base: dict, i: int, w: sheetmod.Worn, kind: str, merc: bool, ranked: list
) -> dict | None:
    """The best option of this item and kind that helps and lowers no maximum (D456.1): another of the
    ranked ones, or for fillers (one option per item) the sockets worked out again with only fillers
    that keep every maximum. None: the item is left as it is."""
    alts = ranked[1:]
    if kind == "fillers":
        ctx.keep_max = True
        try:
            alts = _rank(options_for(ctx, base, i, w, (kind,), merc))
        finally:
            ctx.keep_max = False
    for o in alts:
        if not max_costs(o, base, merc) and (
            kind == "perfect" or helps(o["gains"]) or _owned_for_new(o)
        ):
            return o
    return None


def _owned_for_new(o: dict) -> bool:
    """A fillers option that only puts owned jewels where the plan made new ones, ranking the same
    (D327.2): taken, so nothing is made that the character already has."""
    return (
        o["kind"] == "fillers"
        and bool(o.get("owned"))
        and not any(v < 0 for v in score(o["gains"]))
    )


def _merge(a: dict, b: dict) -> dict:
    out = dict(a)
    for k, v in b.items():
        out[k] = {**out.get(k, {}), **v} if k == "rolls" else v
    return out
