"""Mercenary pages (Forge card #993, D993.1): one page per act and hire type, and the Mercenaries index.

Everything a page says comes from the installed build's tables, worked out by the rules the save tool's
mercenary sheet already follows, each settled from the game's code in a verified PD2 brain entry:

- the Hireling.txt row of a level: the last row of the type's Id whose Level is not above it
  (merc.row_for_level, brain merc-hireling-row-for-its-level);
- its base stats at that level, before items and auras (merc.base_stats, brain merc-base-stats-from-the-hireling-row
  and mercenary-base-stats-from-hireling-txt) and its own damage (merc.base_damage, brain
  merc-one-handed-weapon-counts-twice-hireable-mod-19);
- its skills and their levels (merc.skills, brain merc-skills-from-the-hireling-row), and each skill's panel lines at
  those levels (pd2save.skillinfo, as the skill pages, D1193.3);
- its hire cost at each level (merc.hire_cost, brain merc-hire-cost-from-the-hireling-row, D1193.2);
- what it may wear (merc.GEAR_RULES, brain merc-item-types-pd2-rules, read from ProjectDiablo.dll and the same as the
  rules table; class items: class-items-mercenaries-may-use);
- its speed breakpoints (breakpoints.merc_breakpoints, the frames the game's AnimData.d2 gives the merc's animation).
  Where those frames come from PD2's wiki instead (breakpoints.MERC_WIKI: an animation that is not in AnimData.d2),
  they are left out here and the page says so (D993.3).

A type is one act and one hire option (Hireling.txt Act and HireDesc, shown by the game's MercDesc string):
its three difficulties are three Hireling.txt Ids, each with rows of its own, so a page has one table per
difficulty (D993.2). Read-only and pure: works on a loaded `Tables` and never opens a save file.
"""

from __future__ import annotations

from .. import merc
from .. import reference as ref
from ..skillinfo import skill_info
from ..tables import CLASS_CODES, CLASSES, Tables
from . import breakpoints as bp
from .dropfinder import slug as _slug

SLUG_MAX = 60
# Hireling.txt Difficulty: 1 Normal, 2 Nightmare, 3 Hell (the game's three difficulties, in its order).
DIFFICULTIES = {1: "Normal", 2: "Nightmare", 3: "Hell"}
STAT_COLUMNS = (("life", "Life"), ("defense", "Defense"), ("strength", "Strength"), ("dexterity", "Dexterity"),
                ("attack_rating", "Attack rating"), ("resist", "Resistances"))
BP_KINDS = ("fcr", "fhr", "ias")
ARMOR_ORDER = ("helm", "tors", "glov", "belt", "boot")


def _int(v, default: int = 0) -> int:
    try:
        return int(str(v).strip())
    except (TypeError, ValueError):
        return default


def _groups(t: Tables) -> dict[tuple[int, str], list[dict]]:
    """(act, variant) -> its merc types (one per difficulty, in difficulty order). Kept per Tables."""
    key = "_mercpage_groups"
    if key not in t._extra:
        out: dict[tuple[int, str], list[dict]] = {}
        for mid, info in sorted(merc.types(t).items()):
            out.setdefault((info["act"], info["variant"]), []).append(info)
        for g in out.values():
            g.sort(key=lambda i: (i["difficulty"], i["id"]))
        t._extra[key] = out
    return t._extra[key]


def slugs(t: Tables) -> dict[tuple[int, str], str]:
    """(act, variant) -> page address: "act-<act>-<variant>" ("act-2-combat-thorns"); a second type of the same
    words gets its first Id added (none on S14)."""
    out: dict[tuple[int, str], str] = {}
    seen: set[str] = set()
    for (act, variant), g in sorted(_groups(t).items(), key=lambda kv: (kv[0][0], kv[1][0]["id"])):
        s = f"act-{act}-{_slug(variant)}"[:SLUG_MAX].strip("-")
        if s in seen:
            s = f"{s}-{g[0]['id']}"
        seen.add(s)
        out[(act, variant)] = s
    return out


def _kind(t: Tables, sid: int) -> str:
    row = t.skills.get(sid) or {}
    if row.get("aura", "").strip() == "1":
        return "aura"
    if row.get("passive", "").strip() == "1":
        return "passive"
    return "skill"


def _skill_columns(t: Tables, g: list[dict], top: int) -> list[dict]:
    """Every skill any difficulty's row gives at any level, in the rows' Skill1-6 order."""
    seen: dict[int, dict] = {}
    for info in g:
        for lvl in range(info["hire_level"], top + 1):
            for s in merc.skills(t, info, lvl):
                if s["id"] not in seen:
                    seen[s["id"]] = {"id": s["id"], "name": s["name"], "kind": _kind(t, s["id"])}
    order = merc._by_name(t)
    pos: dict[int, int] = {}
    for info in g:
        for r in info["rows"]:
            for n in range(1, 7):
                sid = order.get(r.get(f"Skill{n}", "").strip())
                if sid is not None and sid not in pos:
                    pos[sid] = len(pos)
    return sorted(seen.values(), key=lambda s: (pos.get(s["id"], 99), s["id"]))


def _aura(cols: list[dict]) -> dict | None:
    return next((c for c in cols if c["kind"] == "aura"), None)


def index(t: Tables) -> dict:
    """The acts, each with its hire types: address, the game's label, its aura and the level its rows start at in
    each difficulty."""
    sl = slugs(t)
    top = merc.max_merc_level(t)
    acts: dict[int, dict] = {}
    for (act, variant), g in sorted(_groups(t).items(), key=lambda kv: (kv[0][0], kv[1][0]["id"])):
        a = acts.setdefault(act, {"act": act, "hireling": g[0]["hireling"], "types": []})
        cols = _skill_columns(t, g, top)
        aura = _aura(cols)
        a["types"].append({
            "slug": sl[(act, variant)], "variant": variant, "aura": aura["name"] if aura else None,
            "skills": [c["name"] for c in cols if c["kind"] != "aura"],
            "start": [{"difficulty": DIFFICULTIES.get(i["difficulty"], str(i["difficulty"])), "level": i["hire_level"]}
                      for i in g]})
    out = [acts[k] for k in sorted(acts)]
    return {"acts": out, "count": sum(len(a["types"]) for a in out), "max_level": top}


def _type_names(t: Tables, codes) -> list[dict]:
    ix = t._index("ItemTypes.txt", "Code")
    out = []
    for c in codes:
        row = ix.get(c) or {}
        out.append({"code": c, "name": row.get("ItemType", "").strip() or c})
    return out


def gear(t: Tables, act: int) -> dict:
    """What a merc of `act` may wear (merc.GEAR_RULES): the armour every merc wears, its weapon and second-hand item
    types, whether two-handed weapons are allowed, and the classes whose class-only items it may use anyway."""
    r = merc.GEAR_RULES[act]
    return {"armor": _type_names(t, [c for c in ARMOR_ORDER if c in merc.ARMOR_SLOTS]),
            "weapon": _type_names(t, r["weapon"]), "left": _type_names(t, r["left"]),
            "two_handed": bool(r["two_handed"]),
            "class_items": [CLASSES[CLASS_CODES.index(c)] for c in sorted(r["classes"]) if c in CLASS_CODES]}


def _bp_slug(t: Tables, act: int, hireling: str) -> str | None:
    for e in ref.breakpoint_index(t):
        if e.get("kind") == "merc" and e.get("act") == act and e.get("name") == hireling:
            return e["slug"]
    return None


def breakpoints(t: Tables, hire_class: int, act: int) -> dict:
    """FCR, FHR and IAS frames of the merc (merc_breakpoints, IAS with a weapon of speed 0). Frames that come from
    PD2's wiki rather than the game's AnimData.d2 (MERC_WIKI) are left out, with the reason (D993.3)."""
    out: dict = {"tables": [], "left_out": []}
    if act in bp.MERC_WIKI:
        out["left_out"].append("This mercenary's animations are not in the game's AnimData.d2, so its cast, hit "
                               "recovery and attack frames cannot be read from the tables (the breakpoints tool "
                               "takes them from PD2's wiki). They are left out here.")
        return out
    for k in BP_KINDS:
        try:
            r = bp.merc_breakpoints(t, hire_class, act, k)
        except ValueError as e:
            out["left_out"].append(f"{bp.STAT[k]}: {e}")
            continue
        e = {"kind": k, "stat": bp.STAT[k], "notes": list(r.get("notes") or [])}
        if r.get("none"):
            e["none"] = r["none"]
        else:
            e["breakpoints"] = [{"from": int(x["from"]), "frames": int(x["frames"])} for x in r.get("breakpoints") or []]
        out["tables"].append(e)
    return out


def _class_of(t: Tables, sid: int) -> int:
    code = (t.skills.get(sid) or {}).get("charclass", "").strip()
    return CLASS_CODES.index(code) if code in CLASS_CODES else 0


def skill_lines(t: Tables, cols: list[dict], tables: list[dict]) -> list[dict]:
    """Per skill column, its skill panel's lines (pd2save.skillinfo, as the skill pages draw them) at each skill level
    some row of the page gives it: {level (text): [line, ...]} (D1193.3). A merc copy is read from its own
    Skills.txt row; hard points in that skill only, so no synergy counts; a line the tables cannot work out without
    the caster's own stats is left out by skillinfo, never guessed."""
    out = []
    for i, c in enumerate(cols):
        lv = sorted({r["skills"][i] for d in tables for r in d["rows"] if r["skills"][i] > 0})
        cid = _class_of(t, c["id"])
        lines = {}
        for L in lv:
            info = skill_info(t, cid, c["id"], {c["id"]: L})
            lines[str(L)] = list(info["base"]) + list(info["current"])
        out.append(lines)
    return out


def _find(t: Tables, slug: str) -> tuple[tuple[int, str], list[dict]]:
    for key, s in slugs(t).items():
        if s == slug:
            return key, _groups(t)[key]
    raise ValueError(f"no mercenary page {str(slug)[:40]!r}")


def page(t: Tables, slug: str) -> dict:
    """One mercenary type's page: its skills (aura first), a table per difficulty with its base stats, damage and
    skill levels at every level from its first row's to the highest a merc reaches, what it may wear and its speed
    breakpoints."""
    (act, variant), g = _find(t, slug)
    top = merc.max_merc_level(t)
    cols = _skill_columns(t, g, top)
    tables = []
    for info in g:
        rows = []
        for lvl in range(info["hire_level"], top + 1):
            st = merc.base_stats(info, lvl)
            have = {s["id"]: s["level"] for s in merc.skills(t, info, lvl)}
            rows.append({"level": lvl, **{k: st[k] for k, _w in STAT_COLUMNS}, "hire_cost": merc.hire_cost(info, lvl),
                         "damage": list(merc.base_damage(info, lvl)),
                         "skills": [have.get(c["id"], 0) for c in cols]})
        tables.append({"difficulty": DIFFICULTIES.get(info["difficulty"], str(info["difficulty"])), "id": info["id"],
                       "start": info["hire_level"], "rows": rows})
    aura = _aura(cols)
    hireling = g[0]["hireling"]
    return {"slug": slug, "act": act, "hireling": hireling, "variant": variant, "hire_class": g[0]["class"],
            "aura": aura["name"] if aura else None, "skills": cols, "stats": [list(x) for x in STAT_COLUMNS],
            "max_level": top, "difficulties": tables, "skill_lines": skill_lines(t, cols, tables), "gear": gear(t, act),
            "breakpoints": breakpoints(t, g[0]["class"], act), "breakpoint_page": _bp_slug(t, act, hireling)}
