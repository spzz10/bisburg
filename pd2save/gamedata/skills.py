"""Skill values at any skill level, with synergies, by name (wraps pd2save.skillinfo).

skillinfo works on skill ids and hard points (the web skill tree). The chat asks in words:
"Blizzard at level 30 with 20 in Ice Bolt and Glacial Spike". This resolves the class, the
skill and the synergy skills by name and returns what the game's skill panel shows at that
level. The skill's own level counts every +skill; synergy skills count hard points only, as
the game's synergy calcs read them (Skills.txt `skpoint` / D2MOO SKILLS_GetSkillLevel with
bBonus false).
"""

from __future__ import annotations

from ..skillinfo import skill_info
from ..tables import CLASSES, Tables
from .common import best_matches, norm

MAX_LEVEL = 99   # skillinfo evaluates levels 0-99 (the save's per-skill byte also caps there)


def _class_id(name: str) -> int:
    n = norm(name)
    for i, c in enumerate(CLASSES):
        if norm(c) == n or (len(n) >= 3 and norm(c).startswith(n)):
            return i
    aliases = {"sorc": 1, "necro": 2, "pally": 3, "pal": 3, "barb": 4, "sin": 6, "zon": 0, "ama": 0}
    if n in aliases:
        return aliases[n]
    raise ValueError(f"unknown class {str(name)[:30]!r} (one of {', '.join(CLASSES)})")


def _names(t: Tables, sid: int) -> tuple:
    return (t.skill_name(sid), t.skills[sid].get("skill", ""))


def find_skill(t: Tables, query: str, class_id: int | None = None) -> tuple[int, int]:
    """(class id, skill id) for a skill name, the shown name or the internal one. With no class
    every class's skills are searched; a name two classes share needs the class."""
    if not isinstance(query, str) or not query.strip():
        raise ValueError("skill must be a skill name")
    # kept per Tables: the damage simulator finds the planner's main skill again for every candidate (D890.1)
    memo = t._extra.setdefault("_find_skill", {})
    key = (query, class_id)
    if key not in memo:
        try:
            memo[key] = (True, _find_skill(t, query, class_id))
        except ValueError as e:
            memo[key] = (False, str(e))
        if len(memo) > 4096:
            memo.clear()
            return find_skill(t, query, class_id)
    ok, got = memo[key]
    if not ok:
        raise ValueError(got)
    return got


def _find_skill(t: Tables, query: str, class_id: int | None) -> tuple[int, int]:
    classes = [class_id] if class_id is not None else range(len(CLASSES))
    pool = [(cid, sid) for cid in classes for sid, _ in t.class_skills(cid)]
    hits, _total = best_matches(query, pool, lambda p: _names(t, p[1]), limit=5)
    if not hits:
        where = CLASSES[class_id] + " " if class_id is not None else ""
        raise ValueError(f"no {where}skill matches {query[:40]!r}")
    best = hits[0]
    exact = [h for h in hits if norm(t.skill_name(h[1])) == norm(query)
             or norm(t.skills[h[1]].get("skill", "")) == norm(query)]
    if len({h[0] for h in exact}) > 1:
        raise ValueError(f"{query[:40]!r} is a skill of several classes: give the class")
    return exact[0] if exact else best


def skill_values(t: Tables, skill: str, level: int, char_class: str | None = None,
                 synergies: dict | None = None) -> dict:
    """The skill panel at skill level `level` (all +skills included) with these synergy hard
    points ({skill name: points}). Lines are the game's own formulas (skillinfo); lines the
    tables here cannot work out are left out and counted in `skipped`."""
    cid = _class_id(char_class) if char_class else None
    cid, sid = find_skill(t, skill, cid)
    if isinstance(level, bool) or not isinstance(level, int) or not 1 <= level <= MAX_LEVEL:
        raise ValueError(f"level must be 1-{MAX_LEVEL}")
    points = {sid: level}
    used = []
    for name, pts in (synergies or {}).items():
        if isinstance(pts, bool) or not isinstance(pts, int) or not 0 <= pts <= MAX_LEVEL:
            raise ValueError(f"points for {str(name)[:30]!r} must be 0-{MAX_LEVEL}")
        _c, other = find_skill(t, str(name), cid)
        if other == sid:
            continue  # the skill itself is `level`
        points[other] = pts
        used.append({"skill": t.skill_name(other), "points": pts})
    info = skill_info(t, cid, sid, points)
    return {
        "class": info["class"], "skill": info["name"], "level": level,
        "synergy_points": used, "reqlevel": info["reqlevel"], "maxlvl": info["maxlvl"],
        "prerequisites": [r["name"] for r in info["reqs"]],
        "short": info["short"], "base": info["base"], "at_level": info["current"],
        "next_level": info["next"],
        "synergies": [s["text"] for s in info["synergies"]["lines"]],
        "skipped_lines": info["skipped"],
        "note": "Skill level includes every +skill; synergies count hard points only.",
    }
