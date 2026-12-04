"""The items that give a skill, for its skill page (Forge #1155, D1155.1-D1155.4): every unique, set item, set bonus,
runeword and crafting recipe that gives the skill, grouped by how it gives it.

No property is decoded here: the rows are the stat search's (pd2save.gamedata.statsearch, D992.1, D1002.1), whose
stats and cast lines come from the item pages' own renderer (pd2save.gamedata.items) and are worded by the game's
tooltip (pd2save.tooltip). Which group a stat falls in is its ItemStatCost descfunc, the one the tooltip words it by:

- 27 "+# to <skill> (<Class> Only)" (item_singleskill: the class alone) and 28 "+# to <skill>" (item_nonclassskill,
  the property `oskill`: any class), param the skill;
- 16 "Level # <skill> Aura When Equipped" (item_aura, and PD2's item_skillonequip "SelfAura"), param the skill;
- the stat search's cast lines (`c`): "q" charges (descfunc 24) and "c" a chance to cast (descfunc 15, on striking,
  when struck and the rest, as the line says), each with its skill level.

Crafted items: the crafting calculator's recipes (pd2save.gamedata.crafting, D1108.1) whose CubeMain mods give the
skill, rendered by the same renderer and stat search, linked to the calculator with the recipe chosen. Magic and
rare affixes roll at random, so they are not listed; AutoMagic.txt gives no skill on S14 (D1155.2).

Within a group the rows are sorted by the amount: +skills and auras by the highest roll, then the lowest; charges
and chances to cast by the skill level, then the chance or the charges; then the lower level needed and the name.

Pure: works on a loaded Tables and opens nothing else.
"""

from __future__ import annotations

from ..tables import Tables
from . import affixes as A
from . import crafting as CR
from . import items as I
from . import statsearch as SS

ONLY_FUNC, OSKILL_FUNC, AURA_FUNC = 27, 28, 16   # ItemStatCost descfunc (pd2save.tooltip)
GROUPS = ("only", "oskill", "aura", "charges", "cast")   # the page's order
CAST_KIND = {"q": "charges", "c": "cast"}


def _req(r: dict) -> int:
    return int(r.get("rl", r.get("l")) or 0)


def _craft_rows(t: Tables, S: SS._Stats) -> list[dict]:
    """The crafting calculator's recipes as stat search rows (`s` and `c`), linked to the calculator. The level is
    left out: a crafted item's comes from its base and the affixes it rolls (D1108.3)."""
    out, seen = [], {}
    for r in CR.index(t)["recipes"]:
        row = CR.forge._cube(t)[r["id"]]
        _b, R = I._block(t, I._Ctx(t, None, None), I._props(row, A.CUBE_COLS))
        st, casts = S.of(R.lo, R.hi), SS._casts(t, R.hi)
        if not st and not casts:
            continue
        same = (r["family"], r["type_name"], repr(sorted(st.items())), repr(casts))
        if same in seen:   # the recipe's ethereal twin, with the same mods: one row (the first recipe's link)
            seen[same]["d"] = f"{r['type_name']}, plain or ethereal"
            continue
        what = r["type_name"] + (", ethereal" if r["ethereal"] else "")
        e = {"k": "craft", "n": f"{r['family']} craft", "d": what, "l": 0,
             "p": f"/crafting?recipe={r['id']}", "s": st}
        if casts:
            e["c"] = casts
        seen[same] = e
        out.append(e)
    return out


def _all(t: Tables) -> dict:
    """skill id -> {group: [entry]}, every skill's at once (kept per Tables)."""
    key = "_skill_items"
    if key in t._extra:
        return t._extra[key]
    data = SS.cached(t)
    labels = {k: label for k, label, _n in data["stats"]}
    S = SS._Stats(t)
    crafts = _craft_rows(t, S)
    for r in crafts:
        for k in r["s"]:
            labels.setdefault(k, S.labels.get(k, ""))
    rows = {"rows": data["rows"] + crafts}
    out: dict[int, dict[str, list]] = {}
    keys: dict[str, tuple] = {}
    for k in labels:
        sid_s, sep, param_s = k.partition(":")
        if not sep or k.endswith("-"):
            continue
        try:
            sd, param = t.stats_by_id.get(int(sid_s)), int(param_s)
        except ValueError:
            continue
        group = {ONLY_FUNC: "only", OSKILL_FUNC: "oskill", AURA_FUNC: "aura"}.get(getattr(sd, "descfunc", None))
        if group and param in t.skills:
            keys[k] = (param, group)
    for k, (sid, group) in keys.items():
        got = SS.merged_rows(rows, lambda r, k=k: [v] if (v := (r.get("s") or {}).get(k)) else [])
        if got:
            out.setdefault(sid, {}).setdefault(group, []).append({"key": k, "label": labels[k], "rows": got})
    casts = SS.merged_rows(rows, lambda r: [[c[0], c[2], c[1], c[3], c[4]] for c in r.get("c", ())])
    for e in casts:
        sid, kind, lvl, n, line = e.pop("v")
        e.update(lvl=lvl, amount=n, line=line)
        g = out.setdefault(sid, {}).setdefault(CAST_KIND[kind], [{"rows": []}])
        g[0]["rows"].append(e)
    for groups in out.values():
        for g, entries in groups.items():
            for en in entries:
                if g in CAST_KIND.values():
                    en["rows"].sort(key=lambda r: (-r["lvl"], -r["amount"], _req(r), r["n"].lower(), r["line"]))
                else:
                    en["rows"].sort(key=lambda r: (-r["v"][1], -r["v"][0], _req(r), r["n"].lower(), r.get("b", "")))
    t._extra[key] = out
    return out


def for_skill(t: Tables, sid: int) -> dict:
    """The skill page's "Items that give this skill": {"groups": [{"how", "entries": [{"key"?, "label"?, "rows"}]}]}
    in GROUPS order (only the groups with rows), and `count`, the items listed (an item in two groups once)."""
    mine = _all(t).get(sid) or {}
    groups = [{"how": g, "entries": mine[g]} for g in GROUPS if mine.get(g)]
    seen = {(r["k"], r["n"], r.get("b", ""), r["p"]) for g in groups for e in g["entries"] for r in e["rows"]}
    return {"groups": groups, "count": len(seen)}
