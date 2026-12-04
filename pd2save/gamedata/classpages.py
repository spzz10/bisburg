"""The class pages (Forge #1086, D1086.1-D1086.4): one page per class gathering what the other reference pages already
have for it, as lists and links read from the tables, with no ranking of its own.

- its skills by tree, each with its skill page (pd2save.gamedata.skillpages' index);
- its faster cast rate, hit recovery and block rate tables (the breakpoints reference, D859.2) with a link to its
  breakpoints page for the rest (attack speed is by weapon and skill there);
- every unique, set item, set bonus and runeword that gives +skills to the class, to one of its trees or to one of
  its skills, from the stat search's rows (D992.1). Which stat is which is the stat's ItemStatCost descfunc, the one
  the tooltip words it by (pd2save.tooltip): 13 "+# to <Class> Skill Levels" (param: the class), 14 "+# to <tree>"
  (param: class << 3 | tab), 27 "+# to <skill> (<Class> Only)" and 28 "+# to <skill>" (param: the skill, whose
  Skills.txt charclass is the class). Each list is the stat search's own, sorted as it sorts (D992.4), and links
  to the stat search for that stat;
- its class-only bases (the first type's own ItemTypes.txt `Class`, forge.wear_class, D1096.6) by type, each with the uniques and set items on it;
- the mercenary hire types that use at least one of its skills (Hireling.txt Skill1-6, the mercenary pages').

Pure: works on a loaded Tables and opens nothing else.
"""

from __future__ import annotations

from .. import forge
from .. import reference as ref
from ..tables import CLASS_CODES, CLASSES, Tables
from . import basepages as BP
from . import items as I
from . import mercpages as MP
from . import skillpages as SP
from . import statsearch as SS

CLASS_FUNC, TREE_FUNC, ONLY_FUNC, SKILL_FUNC = 13, 14, 27, 28   # ItemStatCost descfunc (pd2save.tooltip)
ALL_SKILLS = "item_allskills"    # ItemStatCost Stat: "+# to All Skills", every class's (linked, not listed)
BP_KINDS = ("fcr", "fhr", "fbr")


def slugs(t: Tables) -> dict[int, str]:
    """class id -> its address part, the skill pages' own (`/skills#sk-<slug>`) and the breakpoints page's."""
    return {cid: c["slug"] for cid, c in enumerate(SP.index(t)["classes"])}


def _class_id(t: Tables, slug: str) -> int:
    for cid, s in slugs(t).items():
        if s == slug:
            return cid
    raise ValueError(f"no class page {str(slug)[:30]!r}")


def index(t: Tables) -> dict:
    """The classes with their addresses and tree names."""
    return {"classes": [{"slug": c["slug"], "name": c["name"], "trees": [tr["name"] for tr in c["trees"]]}
                        for c in SP.index(t)["classes"]]}


def _stat_index(t: Tables) -> dict:
    return SS.cached(t)


def _rows(data: dict, key: str) -> list[dict]:
    """The stat search's rows that give `key`, sorted as the stat search sorts them (D992.4): the highest roll first,
    then the higher lowest roll, the lower level needed and the name. A runeword made in several kinds of base
    (one row each in the stat search) is one row here when the number is the same in each."""
    out = SS.merged_rows(data, lambda r: [v] if (v := (r.get("s") or {}).get(key)) else [])
    out.sort(key=lambda r: (-r["v"][1], -r["v"][0], r["l"], r["n"].lower(), r.get("b", "")))
    return out


def stat_scope(t: Tables, sd, param: int) -> tuple[int, str] | None:
    """(class id, "class" | "tree" | "skill") of a stat that gives +skills to one class, its tree or its skill, by
    its ItemStatCost descfunc (see the module doc); None for any other stat. The class pages' lists and the Patch
    changes page's class filter (D1200.2) read it."""
    if sd.descfunc == CLASS_FUNC and 0 <= param < len(CLASS_CODES):
        return param, "class"
    if sd.descfunc == TREE_FUNC and 0 <= param >> 3 < len(CLASS_CODES) and (param & 7) < len(t.skill_tree(param >> 3)["tabs"]):
        return param >> 3, "tree"
    if sd.descfunc in (ONLY_FUNC, SKILL_FUNC):
        code = (t.skills.get(param) or {}).get("charclass", "").strip()
        if code in CLASS_CODES:
            return CLASS_CODES.index(code), "skill"
    return None


def plus_skills(t: Tables, cid: int) -> list[dict]:
    """The +skills lists of the class: its whole class, each tree, each of its skills (tree order), one per stat key
    the stat search has rows for."""
    data = _stat_index(t)
    labels = {k: label for k, label, _n in data["stats"]}
    trees = t.skill_tree(cid)["tabs"]
    sl = SP.slugs(t)
    order = {sid: i for i, (sid, _s) in enumerate(SP._tree_skills(t, cid))}
    out: list[dict] = []
    for key, label in labels.items():
        if key.endswith("-") or ":" not in key:
            continue
        sid_s, _, param_s = key.partition(":")
        try:
            sd, param = t.stats_by_id.get(int(sid_s)), int(param_s)
        except ValueError:
            continue
        if sd is None:
            continue
        e: dict | None = None
        scope = stat_scope(t, sd, param)
        if scope is None or scope[0] != cid:
            continue
        if scope[1] == "class":
            e = {"scope": "class", "sort": (0, 0)}
        elif scope[1] == "tree":
            e = {"scope": "tree", "tree": trees[param & 7]["name"], "sort": (1, param & 7)}
        else:
            e = {"scope": "skill", "skill": {"name": t.skill_name(param), **({"slug": sl[param]} if param in sl else {})},
                 "only": sd.descfunc == ONLY_FUNC, "sort": (2, order.get(param, 999), param, sd.descfunc)}
        if e is None:
            continue
        rows = _rows(data, key)
        if rows:
            out.append({**e, "key": key, "label": label, "rows": rows})
    out.sort(key=lambda e: e.pop("sort"))
    return out


def all_skills(t: Tables) -> dict | None:
    """The stat search's "+# to All Skills" stat (every class's), linked from the page with its count of rows."""
    sd = t.stat(ALL_SKILLS)
    if sd is None:
        return None
    for key, label, n in _stat_index(t)["stats"]:
        if key == str(sd.id):
            return {"key": key, "label": label, "count": n}
    return None


def class_items(t: Tables, cid: int) -> list[dict]:
    """The class-only bases (ItemTypes.txt Class) by type in the item base index's order, each with the uniques and
    set items on it."""
    code, sl = CLASS_CODES[cid], BP.slugs(t)
    types: dict[str, list] = {}
    for c in BP._bases(t):
        if forge.wear_class(t, c) != code:   # D1096.6: no Equiv walk, so no dagger
            continue
        d = t.item(c)
        named = BP._named(t, c)
        types.setdefault(I._type_name(t, d.type), []).append({
            "slug": sl[c], "name": I._base(t, c)["name"], "code": c, "tier": I._tier(I._raw_base(t, c), c) or "",
            "req_level": d.levelreq, "unique": named["unique"], "set": named["set"]})
    return [{"type": n, "bases": bs} for n, bs in types.items()]


def mercs(t: Tables, cid: int) -> list[dict]:
    """The mercenary hire types with at least one of the class's skills (Skills.txt charclass), in the mercenary
    index's order, with those skills."""
    code, sl, top = CLASS_CODES[cid], SP.slugs(t), MP.merc.max_merc_level(t)
    groups, mslugs = MP._groups(t), MP.slugs(t)
    out = []
    for (act, variant), g in sorted(groups.items(), key=lambda kv: (kv[0][0], kv[1][0]["id"])):
        mine = [{"id": s["id"], "name": s["name"], **({"slug": sl[s["id"]]} if s["id"] in sl else {}), "kind": s["kind"]}
                for s in MP._skill_columns(t, g, top)
                if (t.skills.get(s["id"]) or {}).get("charclass", "").strip() == code]
        if mine:
            out.append({"slug": mslugs[(act, variant)], "act": act, "hireling": g[0]["hireling"], "variant": variant,
                        "skills": mine})
    return out


def breakpoints(t: Tables, slug: str) -> dict:
    """The class's faster cast rate, hit recovery and block rate tables, as its breakpoints page has them."""
    page = ref.breakpoint_reference(t, slug)["page"]
    return {"slug": slug, "tables": {k: (page.get("tables") or {}).get(k) or [] for k in BP_KINDS}}


def page(t: Tables, slug: str) -> dict:
    """One class's page. See the module doc."""
    cid = _class_id(t, slug)
    cls = SP.index(t)["classes"][cid]
    trees = [{"page": tr["page"], "name": tr["name"],
              "skills": [{k: s[k] for k in ("slug", "name", "reqlevel", "kind")} for s in tr["skills"]]}
             for tr in cls["trees"]]
    return {"slug": slug, "name": CLASSES[cid], "code": CLASS_CODES[cid], "trees": trees,
            "breakpoints": breakpoints(t, slug), "plus": plus_skills(t, cid), "all_skills": all_skills(t),
            "class_items": class_items(t, cid), "mercs": mercs(t, cid)}
