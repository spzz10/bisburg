"""Skill pages (Forge card #933, D933.1): one page per class skill on a skill tree, and the Skills index.

Everything a page says is the game's own skill panel, worked out by pd2save.skillinfo from the installed build's
tables (Skills.txt, SkillDesc.txt, Missiles.txt, MonStats.txt and the string tables) with the formulas the game
evaluates them by (D2Common's calc functions, cited in skillinfo):

- the description and the lines the panel shows, at every level in LEVELS (1-20 by hard points, and the levels
  +skills reach above that). The panel's lines are the same at every level but for their numbers (checked for the
  S14 set: only plurals differ), so each line is one column of the table; a line the same at every level is said
  once instead (D933.2).
- the synergies: the panel's own "Receives Bonuses From" lines, which give the bonus per point (hard points only,
  as the game's calcs read them, skills.py).
- the items that give the skill, by how (pd2save.gamedata.skillitems, D1155.1), on the page without synergy points.
- the speed breakpoint table that applies, by the rules the breakpoints tool and its reference pages use
  (sheet.attack_skill, breakpoints.own_skill_timing, reference._class_reference's cast sequences, D933.3, D943.1).

A line the tables cannot work out is left out by skillinfo and counted (`skipped`); a page says so and never
guesses it. Read-only and pure: works on a loaded `Tables` and never opens a save file.
"""

from __future__ import annotations

import re

from .. import reference as ref
from ..sheet import attack_skill
from ..skillinfo import skill_info
from ..tables import CLASS_CODES, CLASSES, Tables
from . import breakpoints as bp
from . import skillitems as SI
from .dropfinder import slug as _slug

SLUG_MAX = 60
HARD_MAX = 20                                   # Skills.txt maxlvl of every tree skill on S14; read per skill below
EXTRA_LEVELS = (25, 30, 35, 40, 45, 50)         # levels only +skills reach (D933.2)
LEVEL_MIN, LEVEL_MAX = 1, 60                    # the visitor's own skill level the page may add (D1400.1)
_NUM = re.compile(r"(?<![\w.])[+-]?\d+(?:\.\d+)?")


def _int(v, default: int = 0) -> int:
    try:
        return int(str(v).strip())
    except (TypeError, ValueError):
        return default


def _tree_skills(t: Tables, cid: int) -> list[tuple[int, dict]]:
    """The class's skills on its skill tree with their place (page, row, column), in the game's order."""
    tree = t.skill_tree(cid)
    out = [(sid, s) for sid, s in tree["skills"].items() if s["page"]]
    out.sort(key=lambda x: (x[1]["page"], x[1]["row"], x[1]["col"], x[0]))
    return out


def slugs(t: Tables) -> dict[int, str]:
    """Skill id -> page address. The shown name's slug; a name two classes share gets its class added (none on
    S14). Kept per Tables."""
    key = "_skillpage_slugs"
    if key not in t._extra:
        names = {}
        for cid in range(len(CLASSES)):
            for sid, _s in _tree_skills(t, cid):
                names[sid] = (_slug(t.skill_name(sid))[:SLUG_MAX].strip("-") or f"skill-{sid}", cid)
        seen: dict[str, int] = {}
        for s, _c in names.values():
            seen[s] = seen.get(s, 0) + 1
        out = {}
        for sid, (s, cid) in names.items():
            out[sid] = s if seen[s] == 1 else f"{s}-{_slug(CLASSES[cid])}"
        t._extra[key] = out
    return dict(t._extra[key])


def _class_of(t: Tables, sid: int) -> int:
    code = (t.skills.get(sid) or {}).get("charclass", "").strip()
    return CLASS_CODES.index(code)


def _kind(row: dict) -> str:
    if row.get("passive", "").strip() == "1":
        return "passive"
    if row.get("aura", "").strip() == "1":
        return "aura"
    return ""


def index(t: Tables) -> dict:
    """Every class, its three trees and their skills, each with its address and required level."""
    sl = slugs(t)
    classes = []
    for cid, cls in enumerate(CLASSES):
        tabs = t.skill_tree(cid)["tabs"]
        trees = [{"page": tb["page"], "name": tb["name"], "skills": []} for tb in tabs]
        for sid, s in _tree_skills(t, cid):
            r = t.skills[sid]
            trees[s["page"] - 1]["skills"].append({
                "slug": sl[sid], "name": t.skill_name(sid), "id": sid, "reqlevel": s["reqlevel"],
                "row": s["row"], "col": s["col"], "kind": _kind(r)})
        classes.append({"name": cls, "slug": _slug(cls), "trees": trees})
    return {"classes": classes, "count": len(sl), "levels": list(levels(HARD_MAX))}


def levels(maxlvl: int, level: int | None = None) -> tuple:
    """The table's levels; `level` (the visitor's own, D1400.1) is added in its place when it is not one of them."""
    hard = max(1, min(maxlvl or HARD_MAX, 99))
    out = tuple(range(1, hard + 1)) + tuple(x for x in EXTRA_LEVELS if x > hard)
    if level is None or level in out:
        return out
    return tuple(sorted(out + (level,)))


def _level(level) -> int | None:
    """The visitor's skill level: None, or a whole number LEVEL_MIN to LEVEL_MAX (D1400.1)."""
    if level is None:
        return None
    if isinstance(level, bool) or not isinstance(level, int) or not LEVEL_MIN <= level <= LEVEL_MAX:
        raise ValueError(f"the skill level must be a whole number from {LEVEL_MIN} to {LEVEL_MAX}")
    return level


def _columns(per_level: list[list[str]]) -> tuple[list[str], list[dict]]:
    """(the lines the same at every level, the table's columns). A column: its header and one cell per level.
    A line "Label: value" is headed by its label and holds the value; any other line holds its whole text and is
    headed by its words without the numbers ("3 charged bolts" -> "Charged bolts")."""
    n = max((len(x) for x in per_level), default=0)
    if any(len(x) != n for x in per_level):   # the panel changed its lines with the level: one column of lines
        return [], [{"head": "Panel", "cells": ["; ".join(x) for x in per_level]}]
    same, cols = [], []
    for i in range(n):
        texts = [x[i] for x in per_level]
        if len(set(texts)) == 1:
            same.append(texts[0])
            continue
        if all(": " in x for x in texts) and len({x.split(": ", 1)[0] for x in texts}) == 1:
            cols.append({"head": texts[0].split(": ", 1)[0], "cells": [x.split(": ", 1)[1] for x in texts]})
            continue
        words = " ".join(re.sub(r"[#%]+", " ", _NUM.sub("#", texts[-1])).split()).strip(" +-:")
        cols.append({"head": (words[:1].upper() + words[1:]) or "Value", "cells": texts})
    return same, cols


def breakpoint_of(t: Tables, sid: int) -> dict:
    """Which speed breakpoint table times the skill, by the rules the breakpoints tool reads (D933.3)."""
    r = t.skills.get(sid) or {}
    anim = r.get("anim", "").strip().upper()
    seqtrans = r.get("seqtrans", "").strip().upper()
    kind = _kind(r)
    cls = CLASSES[_class_of(t, sid)]
    page = {"page": _slug(cls), "class": cls}
    ias = {**page, "pick": r.get("skill", "").strip()}   # D1504.1: the class page opens with this skill picked
    if kind == "passive":
        return {"kind": None, "words": "A passive skill: it is never used, so no speed breakpoint applies."}
    if kind == "aura":
        return {"kind": None, "words": "An aura: it runs while it is selected and is never cast, so no speed "
                                       "breakpoint applies."}
    own = bp.own_skill_timing(r)
    if own == "charge":
        return {**ias, "kind": "ias", "skill": True,
                "words": "The run is not changed by attack speed; the swing when it reaches the target is (IAS, and "
                         f"auras such as Fanaticism): the {cls} breakpoints page has this skill's own table."}
    if own == "fixed":
        return {**ias, "kind": "ias", "skill": True,
                "words": "Item attack speed does not change it, nor does the attack rate of auras such as Fanaticism or "
                         f"Frenzy, nor a slow: its sequence runs at a speed of its own. The {cls} breakpoints "
                         "page has this skill's own table."}
    if own == "breath":
        return {**ias, "kind": "ias", "skill": True,
                "words": "No speed stat changes it: neither faster cast rate nor attack speed nor an aura speeds its "
                         "sequence, and held it fires a line of missiles at a pace of its own. The "
                         f"{cls} breakpoints page has this skill's own table."}
    if attack_skill(t, sid) or own:
        return {**ias, "kind": "ias", "skill": True,
                "words": f"Timed by the attack rate (IAS): the {cls} breakpoints page has this skill's own table."}
    if anim == bp.SEQUENCE and seqtrans == bp.CAST:
        return {**page, "kind": "fcr", "skill": True,
                "words": f"A cast sequence: faster cast rate speeds up its own frames; the {cls} breakpoints page "
                         "has its own table."}
    if anim == bp.CAST:
        return {**page, "kind": "fcr", "skill": False,
                "words": f"A spell: timed by faster cast rate, the {cls}'s cast table."}
    return {"kind": None, "words": f"Its animation ({anim or 'none'}) is not a table of the breakpoints tool; its "
                                   "speed is left out here."}


def synergy_skills(t: Tables, sid: int) -> dict[int, int]:
    """The skills of the panel's "Receives Bonuses From" lines that have a page: skill id -> its Skills.txt maxlvl,
    the most hard points it takes (D944.1)."""
    cid = _class_of(t, sid)
    sl = slugs(t)
    out = {}
    for line in skill_info(t, cid, sid, {sid: 1})["synergies"]["lines"]:
        other = line.get("skill")
        if other in sl and other != sid:
            out[other] = _int(t.skills[other].get("maxlvl", ""), HARD_MAX)
    return out


def _synergy_points(t: Tables, sid: int, given) -> dict[int, int]:
    """The visitor's synergy hard points ({synergy slug: points}) as {skill id: points}; refuses a skill that is not
    one of this skill's synergies and points outside 0 to that skill's maxlvl. 0 is the same as not given."""
    if given is None:
        return {}
    if not isinstance(given, dict):
        raise ValueError("synergies must map synergy skill pages to hard points")
    sl = slugs(t)
    allowed = {sl[o]: (o, mx) for o, mx in synergy_skills(t, sid).items()}
    out = {}
    for k, v in given.items():
        if not isinstance(k, str) or k not in allowed:
            raise ValueError(f"{str(k)[:40]!r} is not a synergy of this skill")
        o, mx = allowed[k]
        if isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= mx:
            raise ValueError(f"points for {k[:40]!r} must be 0-{mx}")
        if v:
            out[o] = v
    return out


def _lines(info: dict) -> list[str]:
    return info["base"] + info["current"]


def _level_rows(maxlvl: int, lv: tuple, same: list[str], cols: list[dict], info_at: dict) -> dict:
    """Every level LEVEL_MIN to LEVEL_MAX that is not a row of the plain page, as page(..., level) would add it
    (D1488.1): {"<level>": row}. A row whose page keeps the plain page's lines and columns is only its cells
    ({"cells": [...]}, one per column, in its place); one that changes them (a line the same at the plain page's
    levels that is not at this one) is that page's whole {"same", "columns"}. Both carry its skipped and
    missing_strings counts."""
    out = {}
    for L in range(LEVEL_MIN, LEVEL_MAX + 1):
        if L in lv:
            continue
        sub = levels(maxlvl, L)
        s2, c2 = _columns([_lines(info_at[x]) for x in sub])
        i = sub.index(L)
        rest = [{"head": c["head"], "cells": c["cells"][:i] + c["cells"][i + 1:]} for c in c2]
        row = ({"cells": [c["cells"][i] for c in c2]} if s2 == same and rest == cols
               else {"same": s2, "columns": c2})
        out[str(L)] = {**row, "skipped": info_at[L]["skipped"], "missing_strings": info_at[L]["missing_strings"]}
    return out


def page(t: Tables, slug: str, synergies: dict | None = None, level: int | None = None,
         all_levels: bool = False) -> dict:
    """One skill page: what it does, its panel at every level, synergies, prerequisites and its breakpoint table.
    `synergies` ({synergy slug: hard points}) puts the visitor's hard points in those skills; the panel at every
    level is then skill_info with them, the very call the Character view's skill tree makes (D944.1). `level` (1 to
    60) adds that skill level's row to the table, and names it as `level` (D1400.1); without it the page is D944.1's.
    `all_levels` (no synergy points, no level) adds `level_rows`, every level 1 to 60 the page would add
    (_level_rows): bisburg.com's prebuilt answer that its pages pick a visitor's level from (D1488.1)."""
    lvl = _level(level)
    if all_levels is not False and (all_levels is not True or synergies or lvl is not None):
        raise ValueError("all_levels is true or false, and takes no synergy points or level")
    sl = slugs(t)
    sid = next((s for s, v in sl.items() if v == slug), None)
    if sid is None:
        raise ValueError(f"no skill page {str(slug)[:40]!r}")
    cid = _class_of(t, sid)
    r = t.skills[sid]
    place = t.skill_tree(cid)
    tabs = {tb["page"]: tb["name"] for tb in place["tabs"]}
    me = place["skills"][sid]
    maxlvl = _int(r.get("maxlvl", ""), HARD_MAX)
    lv = levels(maxlvl, lvl)
    pts = _synergy_points(t, sid, synergies)
    mx = synergy_skills(t, sid)
    want = set(lv) | (set(range(LEVEL_MIN, LEVEL_MAX + 1)) if all_levels else set())
    info_at = {L: skill_info(t, cid, sid, {**pts, sid: L}) for L in sorted(want)}
    infos = [info_at[L] for L in lv]
    first = infos[0]
    same, cols = _columns([_lines(i) for i in infos])
    reqs = [{"name": q["name"], "slug": sl.get(q["id"])} for q in first["reqs"]]
    needed_by = [{"name": t.skill_name(s), "slug": sl[s]} for s, v in place["skills"].items()
                 if sid in v["reqs"] and s in sl]
    syn = []
    for line in first["synergies"]["lines"]:
        other = line.get("skill")
        syn.append({"text": line["text"], **({"slug": sl[other], "name": t.skill_name(other)}
                                             if other in sl else {}),
                    **({"max": mx[other], "points": pts.get(other, 0)} if other in mx else {})})
    return {
        "slug": slug, "id": sid, "name": first["name"], "class": CLASSES[cid], "class_slug": _slug(CLASSES[cid]),
        "tree": tabs.get(me["page"], ""), "kind": _kind(r), "short": first["short"], "long": first["long"],
        "reqlevel": first["reqlevel"], "maxlvl": maxlvl, "reqs": reqs, "needed_by": needed_by,
        "levels": list(lv), "hard_max": max(x for x in lv if x <= max(maxlvl, 1)),
        "same": same, "columns": cols,
        "synergy_title": first["synergies"]["title"], "synergies": syn,
        "points": {sl[o]: n for o, n in sorted(pts.items())},
        "breakpoint": breakpoint_of(t, sid),
        "skipped": max(i["skipped"] for i in infos), "missing_strings": max(i["missing_strings"] for i in infos),
        "words": [w for w in {t.skill_name(sid), r.get("skill", "").strip()} if w],
        # D1155.1: the items that give it; a page with synergy points is drawn with the plain page's (D944.2)
        **({} if pts else {"items": SI.for_skill(t, sid)}),
        **({} if lvl is None else {"level": lvl}),
        **({"level_rows": _level_rows(maxlvl, lv, same, cols, info_at)} if all_levels else {}),
    }
