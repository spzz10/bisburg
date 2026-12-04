"""The Character tab's server side (issue #8): what the page draws, and the changes its controls ask for.

The view is pd2save's own (`show`, `stash`): worn items, belt, inventory, personal stash, cube, the shared
stash's tabs, the mercenary and the skill tree, laid out from the game's tables. Pictures are read from the
player's install by pd2save.images and cached in the data folder: no game art is in this repository or in the
installer.

A control on the page never writes. It sends the whole list of changes made so far (`steps`: a fixed set of
pd2save operations with checked arguments); they are tried in order on a copy of the Save folder
(rehearse.rehearse_steps), the page draws the copy and the from-to details, and "Do it" writes them through
the same path as a chat request (backup, re-parse, refused while the game runs, Undo).
"""

from __future__ import annotations

from pd2save import tooltip
from pd2save.ops import HC_SHARED, Refused, SaveManager

MAX_STEPS = 40
# operation -> {argument: (types, required)}; anything else in a step is refused before pd2save sees it
ALLOWED: dict[str, dict[str, tuple]] = {
    "item_move": {"owner": (str, True), "key": (str, True), "where": (str, True), "to_owner": (str, False),
                  "x": (int, False), "y": (int, False)},
    "item_remove": {"owner": (str, True), "key": (str, True)},
    "equip_item": {"name": (str, True), "owner": (str, True), "key": (str, True), "slot": (str, False),
                   "weapon_set": (int, False)},
    "merc_equip": {"name": (str, True), "owner": (str, True), "key": (str, True)},
    "merc_unequip": {"name": (str, True), "slot": (str, True), "where": (str, True), "x": (int, False),
                     "y": (int, False)},
    "set_level": {"name": (str, True), "level": (int, True), "grant_points": (bool, False)},
    "set_stats": {"name": (str, True), "strength": (int, False), "dexterity": (int, False),
                  "vitality": (int, False), "energy": (int, False), "statpts": (int, False),
                  "newskills": (int, False)},
    "set_skills": {"name": (str, True), "skills": (dict, True)},
    "set_gold": {"name": (str, True), "gold": (int, False), "stash_gold": (int, False)},
}
_STAT_WORDS = {"strength": "strength", "dexterity": "dexterity", "vitality": "vitality", "energy": "energy",
               "statpts": "stat points to spend", "newskills": "skill points to spend"}
_MERC_KEYS = ("present", "dead", "act", "hireling", "variant", "difficulty", "level", "name", "items", "panel",
              "note")


def check(raw) -> list[tuple[str, dict]] | str:
    """The page's steps as (operation, arguments), or what is wrong with them."""
    if not isinstance(raw, list) or len(raw) > MAX_STEPS:
        return f"at most {MAX_STEPS} changes at a time: save these first"
    out = []
    for s in raw:
        if not isinstance(s, dict) or s.get("op") not in ALLOWED or not isinstance(s.get("args"), dict):
            return "unknown change"
        op, args, spec = s["op"], s["args"], ALLOWED[s["op"]]
        for k, v in args.items():
            if k not in spec:
                return f"{op}: unknown field {k}"
            t = spec[k][0]
            if isinstance(v, bool) != (t is bool) or not isinstance(v, t):
                return f"{op}: {k} has the wrong type"
            if isinstance(v, str) and not 0 < len(v) <= 60:
                return f"{op}: {k} is empty or too long"
        if any(req and k not in args for k, (_, req) in spec.items()):
            return f"{op}: a field is missing"
        if op == "set_skills":
            sk = args["skills"]
            if not sk or len(sk) > 60 or not all(
                    isinstance(k, str) and k.isdigit() and len(k) <= 4 and isinstance(v, int)
                    and not isinstance(v, bool) and 0 <= v <= 99 for k, v in sk.items()):
                return "set_skills: skill ids with 0-99 points"
        if op in ("set_stats", "set_gold") and len(args) < 2:
            return f"{op}: nothing to set"
        out.append((op, dict(args)))
    return out


def _name(d: dict) -> str:
    return tooltip.clean(d.get("name") or d.get("code") or "item")


def _item(mgr: SaveManager, owner: str, key: str) -> dict:
    for d in mgr.run("items", {"owner": owner})["items"]:
        if d.get("key") == key:
            return d
    raise Refused("that item is not there any more")


def _of(owner: str) -> str:
    o = " ".join(owner.split()).lower()
    return "the shared stash" if o == "shared" else "the hardcore shared stash" if o == HC_SHARED else owner


def _to(where: str, x, y) -> str:
    w = where.strip().lower()
    place = f"shared stash tab {w.split(':', 1)[1].strip()}" if w.startswith("shared:") else w
    return place + (f" ({x},{y})" if x is not None and y is not None else "")


def describe(mgr: SaveManager, op: str, a: dict) -> str:
    """The step in words, read from the files as they are just before it runs (so a later step names what an
    earlier one made). Refused when what it points at is gone."""
    if op == "item_move":
        it = _item(mgr, a["owner"], a["key"])
        to = a.get("to_owner") or a["owner"]
        dest = _to(a["where"], a.get("x"), a.get("y"))
        if a["where"].strip().lower().startswith("shared") or to.lower() == a["owner"].lower():
            return f"Move {_name(it)}: {it.get('where', '?')} -> {dest}"
        return f"Move {_name(it)}: {it.get('where', '?')} of {_of(a['owner'])} -> {_of(to)}'s {dest}"
    if op == "item_remove":
        it = _item(mgr, a["owner"], a["key"])
        return f"Delete {_name(it)} ({it.get('where', '?')}) from {_of(a['owner'])}"
    if op == "equip_item":
        it = _item(mgr, a["owner"], a["key"])
        hand = f" (weapon set {'II' if a.get('weapon_set') == 2 else 'I'})" if a.get("weapon_set") else ""
        return f"{a['name']}: put on {_name(it)}" + (f" in the {a['slot']}{hand}" if a.get("slot") else "")
    if op == "merc_equip":
        return f"{a['name']}'s mercenary: put on {_name(_item(mgr, a['owner'], a['key']))}"
    if op == "merc_unequip":
        merc = mgr.run("show", {"name": a["name"], "section": "mercenary"}).get("mercenary") or {}
        it = next((i for i in merc.get("items", []) if i.get("where") == f"equipped {a['slot']}"), None)
        if it is None:
            raise Refused(f"the mercenary wears nothing in the {a['slot']}")
        return f"{a['name']}'s mercenary: take off {_name(it)} into {_to(a['where'], a.get('x'), a.get('y'))}"
    s = mgr.run("show", {"name": a["name"], "section": "skills" if op == "set_skills" else "stats"})
    if op == "set_level":
        return (f"{a['name']}: level {s['summary'].get('level')} -> {a['level']}"
                + ("" if a.get("grant_points", True) else " (no stat or skill points added)"))
    if op == "set_stats":
        st = s["stats"]
        return f"{a['name']}: " + ", ".join(f"{_STAT_WORDS[k]} {st.get(k, 0)} -> {v}"
                                            for k, v in a.items() if k in _STAT_WORDS)
    if op == "set_skills":
        have = {str(k["id"]): k for k in s["skills"]}
        said = [f"{have[k]['name']} {have[k]['points']} -> {v}" for k, v in a["skills"].items() if k in have]
        if len(said) != len(a["skills"]):
            raise Refused("a skill of another class")
        return f"{a['name']}: " + ", ".join(said)
    sm = s["summary"]
    said = ([f"gold {sm.get('gold', 0):,} -> {a['gold']:,}"] if "gold" in a else []) + (
        [f"stash gold {sm.get('stash_gold') or 0:,} -> {a['stash_gold']:,}"] if "stash_gold" in a else [])
    return f"{a['name']}: " + ", ".join(said)


_SHEET_KEYS = ("name", "level", "class", "resistances", "advanced", "attack_rating", "defense")


def sheet(mgr: SaveManager, name: str) -> dict:
    """What the game's advanced stats page (the 8 key) shows, worked out by pd2save's sheet from the save as it
    is: the character's, and the mercenary's (the game shows that one while the mercenary panel is open)."""
    out = {}
    for who, op in (("character", "sheet"), ("mercenary", "merc_sheet")):
        try:
            s = mgr.run(op, {"name": name})
            out[who] = {k: s[k] for k in _SHEET_KEYS if k in s}
        except Exception as e:   # the stat page must never take the tab down with it
            out[who] = {"note": str(e) or type(e).__name__}
    return out


def view(mgr: SaveManager, name: str, stats: bool = False) -> dict:
    """Everything the Character tab draws for one character, and the shared stash of its mode. `stats`: with the
    advanced stats page's numbers (asked for while that window is open)."""
    s = mgr.run("show", {"name": name, "section": "all"})
    sm = s["summary"]
    hc = bool(sm.get("hardcore"))
    try:
        st = mgr.run("stash", {"hardcore": hc})
        stash = {"owner": HC_SHARED if hc else "shared", "items": st["items"], "tabs": st.get("tabs"),
                 "grid": (st.get("grids") or {}).get("shared"), "gold": (st.get("summary") or {}).get("gold"),
                 "writable": (st.get("summary") or {}).get("writable", True)}
    except (Refused, OSError, ValueError) as e:
        stash = {"owner": HC_SHARED if hc else "shared", "items": [], "note": str(e)}
    merc = s.get("mercenary") or {}
    out = {"name": sm["name"], "summary": sm, "stats": s.get("stats") or {}, "skills": s.get("skills") or [],
           "tabs": (s.get("skill_tree") or {}).get("tabs") or [], "items": s.get("items") or [],
           "grids": s.get("grids") or {}, "equip_layout": s.get("equip_layout"),
           "mercenary": {k: merc[k] for k in _MERC_KEYS if k in merc}, "stash": stash}
    if stats:
        out["sheet"] = sheet(mgr, sm["name"])
    return out
