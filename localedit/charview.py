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

import json
import re

from pd2save import forge, itemedit, merc as mercmod, sheet as sheetmod, tooltip
from pd2save.d2s import QUEST_NAMES, Character
from pd2save.gamedata import items as gitems
from pd2save.gamedata.common import num
from pd2save.items import (
    EQUIP_SLOTS,
    MODE_BELT,
    MODE_EQUIPPED,
    MODE_STORED,
    PAGE_INVENTORY,
)
from pd2save.ops import (
    HC_SHARED,
    HC_STASH_FILE,
    MINMAX_MAX_STEPS,
    STASH_FILE,
    Refused,
    SaveManager,
    attr_pools,
    stash_counter_of,
    stash_owner,
)
from pd2save.tables import CLASSES, Tables

MAX_STEPS = 40
# operation -> {argument: (types, required)}; anything else in a step is refused before pd2save sees it
ALLOWED: dict[str, dict[str, tuple]] = {
    "item_move": {
        "owner": (str, True),
        "key": (str, True),
        "where": (str, True),
        "to_owner": (str, False),
        "x": (int, False),
        "y": (int, False),
    },
    "item_remove": {"owner": (str, True), "key": (str, True)},
    # every item of one grid moved, or deleted, in one change (one write, one backup on Do it)
    "items_move_all": {
        "owner": (str, True),
        "from_where": (str, True),
        "where": (str, True),
        "to_owner": (str, False),
    },
    "items_remove_all": {"owner": (str, True), "where": (str, True)},
    "equip_item": {
        "name": (str, True),
        "owner": (str, True),
        "key": (str, True),
        "slot": (str, False),
        "weapon_set": (int, False),
    },
    "merc_equip": {"name": (str, True), "owner": (str, True), "key": (str, True)},
    "merc_unequip": {
        "name": (str, True),
        "slot": (str, True),
        "where": (str, True),
        "x": (int, False),
        "y": (int, False),
    },
    "set_level": {
        "name": (str, True),
        "level": (int, True),
        "grant_points": (bool, False),
    },
    "set_stats": {
        "name": (str, True),
        "strength": (int, False),
        "dexterity": (int, False),
        "vitality": (int, False),
        "energy": (int, False),
        "statpts": (int, False),
        "newskills": (int, False),
    },
    "set_skills": {"name": (str, True), "skills": (dict, True)},
    # the game's respec: every skill or stat point back to spend, or some attributes lowered ({stat: by how much})
    "respec": {
        "name": (str, True),
        "skills": (bool, False),
        "stats": (bool, False),
        "lower": (dict, False),
    },
    "revive_character": {"name": (str, True)},
    "corpse_take": {
        "name": (str, True)
    },  # what a character wore when it died, taken back from its corpse
    "set_hardcore": {
        "name": (str, True),
        "hardcore": (bool, True),
    },  # softcore <-> hardcore, nothing else
    "set_gold": {"name": (str, True), "gold": (int, False), "stash_gold": (int, False)},
    # an item changed in place (pd2save's item editor checks every part against the game's tables)
    "item_edit": {
        "owner": (str, True),
        "key": (str, True),
        "changes": (dict, True),
        "merc": (bool, False),
    },
    # Perfect rolls / Min-max gear (one press, no model): item_edit changes on the worn items, charms and the
    # mercenary's items in one write; each step is {key, changes} (merc: true for the mercenary's), checked below
    "minmax_apply": {"name": (str, True), "steps": (list, True)},
    "item_copy": {
        "owner": (str, True),
        "key": (str, True),
        "where": (str, True),
        "to_owner": (str, False),
        "x": (int, False),
        "y": (int, False),
    },
    # a new item: the spec comes from the app (make), the forge checks it
    "forge_item": {"owner": (str, True), "spec": (dict, True), "where": (str, True)},
    "item_add": {
        "owner": (str, True),
        "code": (str, True),
        "where": (str, True),
        "count": (int, False),
        "fill": (bool, False),
        "quantity": (int, False),
    },
    "set_mercenary": {
        "name": (str, True),
        "type": (int, False),
        "level": (int, False),
        "revive": (bool, False),
    },
    # one act (acts) or chosen quests ([{"act", "quest"}]) instead of the whole difficulty
    "set_quests": {
        "name": (str, True),
        "difficulty": (str, True),
        "done": (bool, True),
        "acts": (list, False),
        "quests": (list, False),
    },
    "set_waypoints": {
        "name": (str, True),
        "difficulty": (str, True),
        "on": (bool, True),
        "waypoints": (list, False),
    },
    "set_progress": {"name": (str, True), "difficulty": (str, True)},
    # a shared-stash counter (runes, gems, keys...) set to a number; pd2save refuses a code with no counter
    "stash_currency": {
        "code": (str, True),
        "count": (int, True),
        "hardcore": (bool, False),
    },
    # several shared-stash counters set at once: one write, one backup
    "stash_counters": {"counts": (dict, True), "hardcore": (bool, False)},
    # one item off a shared-stash counter into the open grid (a character's, or a tab of that shared stash)
    "stash_take": {
        "owner": (str, True),
        "code": (str, True),
        "where": (str, True),
        "hardcore": (bool, False),
    },
    # plain counted items onto their shared-stash counters: one item (key) or every such item of a grid
    "stash_put": {
        "owner": (str, True),
        "key": (str, False),
        "from_where": (str, False),
        "hardcore": (bool, False),
    },
}
DIFFS = ("normal", "nightmare", "hell")
_CHANGE_KEYS = {
    "rolls",
    "perfect",
    "sockets",
    "ethereal",
    "corrupt",
    "fillers",
    "clear_runeword",
    "unsocket_to",
    "repair",
    "quantity",
    "upgrade",
    "desecrate",
    "rare_name",
    "recharge",
    "identify",
    "personalize",
}
_SPEC_KEYS = {
    "quality",
    "id",
    "base",
    "ilvl",
    "ethereal",
    "sockets",
    "fillers",
    "corruption",
    "rolls",
    "superior",
    "automagic",
    "gfx",
    "prefixes",
    "suffixes",
    "rare_name",
    "desecration",
    "class",
}
_PLACES = re.compile(r"(inventory|stash|cube|shared:[1-9])$")
_CHAR_PLACES = frozenset(("inventory", "stash", "cube"))
_SHARED_PLACES = frozenset(f"shared:{i}" for i in range(1, 10))
_STAT_WORDS = {
    "strength": "strength",
    "dexterity": "dexterity",
    "vitality": "vitality",
    "energy": "energy",
    "statpts": "stat points to spend",
    "newskills": "skill points to spend",
}
_ATTR_BASE = {
    "strength": "str",
    "dexterity": "dex",
    "vitality": "vit",
    "energy": "int",
}  # CharStats columns
_MERC_KEYS = (
    "present",
    "dead",
    "act",
    "hireling",
    "variant",
    "difficulty",
    "level",
    "name",
    "items",
    "panel",
    "note",
    "types",
    "max_level",
    "type",
)


def check(raw) -> list[tuple[str, dict]] | str:
    """The page's steps as (operation, arguments), or what is wrong with them."""
    if not isinstance(raw, list) or len(raw) > MAX_STEPS:
        return f"at most {MAX_STEPS} changes at a time: save these first"
    out = []
    for s in raw:
        if (
            not isinstance(s, dict)
            or s.get("op") not in ALLOWED
            or not isinstance(s.get("args"), dict)
        ):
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
            if (
                not sk
                or len(sk) > 60
                or not all(
                    isinstance(k, str)
                    and k.isdigit()
                    and len(k) <= 4
                    and isinstance(v, int)
                    and not isinstance(v, bool)
                    and 0 <= v <= 99
                    for k, v in sk.items()
                )
            ):
                return "set_skills: skill ids with 0-99 points"
        if op == "respec":
            lo = args.get("lower", {})
            if (
                not (args.get("skills") or args.get("stats") or lo)
                or len(lo) > 4
                or not all(
                    k in _ATTR_BASE and _int(v) and 0 < v <= 1023 for k, v in lo.items()
                )
            ):
                return "respec: skills, stats, or attributes to lower by a whole number above 0"
        if op in ("set_stats", "set_gold", "set_mercenary") and len(args) < 2:
            return f"{op}: nothing to set"
        if op == "minmax_apply":
            sts = args["steps"]
            if not 1 <= len(sts) <= MINMAX_MAX_STEPS or not all(
                isinstance(st, dict)
                and {"key", "changes"} <= set(st) <= {"key", "changes", "merc"}
                and isinstance(st["key"], str)
                and 0 < len(st["key"]) <= 40
                and isinstance(st.get("merc", False), bool)
                and isinstance(st["changes"], dict)
                and _changes_bad(st["changes"]) is None
                for st in sts
            ):
                return f"{op}: 1-{MINMAX_MAX_STEPS} items, each with its changes"
        bad = (
            _changes_bad(args["changes"])
            if op == "item_edit"
            else _spec_bad(args["spec"])
            if op == "forge_item"
            else None
        )
        if bad:
            return f"{op}: {bad}"
        if op in ("set_quests", "set_waypoints") and args["difficulty"] not in DIFFS:
            return f"{op}: which difficulty?"
        if "acts" in args and not (
            0 < len(args["acts"]) <= 5
            and all(_int(x) and 1 <= x <= 5 for x in args["acts"])
        ):
            return f"{op}: acts are 1-5"
        if "quests" in args and not (
            0 < len(args["quests"]) <= 27
            and all(
                isinstance(q, dict)
                and set(q) == {"act", "quest"}
                and _int(q["act"])
                and _int(q["quest"])
                and 1 <= q["act"] <= 5
                and 1 <= q["quest"] <= len(QUEST_NAMES[q["act"] - 1])
                for q in args["quests"]
            )
        ):
            return f"{op}: quests are act 1-5, quest 1-6"
        if "waypoints" in args and not (
            0 < len(args["waypoints"]) <= 64
            and all(_int(x) and 0 <= x < 64 for x in args["waypoints"])
        ):
            return f"{op}: which waypoints?"
        if op == "set_progress" and args["difficulty"] not in (
            "nightmare",
            "hell",
            "done",
        ):
            return f"{op}: which difficulty?"
        if op == "stash_currency" and not (
            0 <= args["count"] <= 65535 and len(args["code"]) <= 4
        ):
            return f"{op}: a count of 0 or more"
        if op == "stash_counters" and not (
            0 < len(args["counts"]) <= 200
            and all(
                isinstance(k, str) and 1 <= len(k) <= 4 and _int(v) and 0 <= v <= 65535
                for k, v in args["counts"].items()
            )
        ):
            return f"{op}: counts are counter codes with a number of 0 or more"
        if op == "stash_take" and not (
            len(args["code"]) <= 4 and _PLACES.fullmatch(args["where"])
        ):
            return f"{op}: which counter, and where?"
        if op == "stash_put" and (
            ("key" in args) == ("from_where" in args)
            or ("from_where" in args and not _PLACES.fullmatch(args["from_where"]))
        ):
            return f"{op}: one item or one grid"
        if op == "forge_item" and not _PLACES.fullmatch(args["where"]):
            return f"{op}: where?"
        if op == "item_add":
            if args["where"] != "belt" and not _PLACES.fullmatch(args["where"]):
                return f"{op}: where?"
            if "fill" in args and (args["fill"] is not True or "count" in args):
                return "item_add: fill is true without count"
            if (
                "quantity" in args and not 1 <= args["quantity"] <= 511
            ):  # pd2save checks the base's own limit
                return "item_add: a quantity of 1 or more"
        if op == "items_move_all" and not all(
            _PLACES.fullmatch(args[k]) for k in ("from_where", "where") if k in args
        ):
            return f"{op}: where?"
        if (
            op == "items_remove_all"
            and args["where"] != "belt"
            and not _PLACES.fullmatch(args["where"])
        ):
            return f"{op}: where?"
        out.append((op, dict(args)))
    return out


def _int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _changes_bad(ch: dict) -> str | None:
    """An item edit's changes: only the kinds the tab makes, in their shapes. What is legal for the item itself
    (a roll's range, the base's sockets, a corruption it can get) is pd2save's to refuse."""
    if not ch or set(ch) - _CHANGE_KEYS:
        return "unknown change"
    r = ch.get("rolls", {})
    if (
        not isinstance(r, dict)
        or len(r) > 40
        or not all(isinstance(k, str) and len(k) <= 8 and _int(v) for k, v in r.items())
    ):
        return "rolls are numbers by roll"
    if any(
        k in ch and ch[k] is not True
        for k in ("perfect", "repair", "recharge", "identify", "clear_runeword")
    ):
        return (
            "perfect, repair, recharge, identify and clear_runeword are yes or left out"
        )
    if "rare_name" in ch and not (
        isinstance(ch["rare_name"], list)
        and len(ch["rare_name"]) == 2
        and all(_int(x) and 0 <= x <= 255 for x in ch["rare_name"])
    ):
        return "a rare name is two name words"  # which words this base can have is pd2save's to check
    if "sockets" in ch and not (_int(ch["sockets"]) and 0 <= ch["sockets"] <= 6):
        return "0 to 6 sockets"
    if "ethereal" in ch and not isinstance(ch["ethereal"], bool):
        return "ethereal is yes or no"
    if "corrupt" in ch and not _int(ch["corrupt"]):
        return "which corruption?"
    if "desecrate" in ch and not _int(ch["desecrate"]):
        return "which desecration?"
    if "personalize" in ch and not (
        ch["personalize"] is None
        or (isinstance(ch["personalize"], str) and 2 <= len(ch["personalize"]) <= 15)
    ):
        return "personalize is a name of 2 to 15 letters, or null to remove it"  # the exact rules are pd2save's
    f = ch.get("fillers", [])
    if (
        not isinstance(f, list)
        or len(f) > 6
        or not all(
            (isinstance(x, str) and 0 < len(x) <= 4)
            or (
                isinstance(x, dict)
                and len(x) == 1
                and (
                    _int(x.get("from"))
                    or (isinstance(x.get("key"), str) and len(x["key"]) <= 40)
                )
            )
            or (isinstance(x, dict) and "quality" in x and _spec_bad(x) is None)
            for x in f
        )
    ):  # a jewel made new
        return "what goes in the sockets?"
    if "quantity" in ch and not (_int(ch["quantity"]) and 1 <= ch["quantity"] <= 511):
        return "a quantity of 1 or more"
    if "upgrade" in ch and not (
        isinstance(ch["upgrade"], str) and 1 <= len(ch["upgrade"].strip()) <= 4
    ):
        return "which base to upgrade to?"
    if "unsocket_to" in ch:
        u = ch["unsocket_to"]
        parts = [p.strip() for p in u.split(",")] if isinstance(u, str) else []
        if not (1 <= len(parts) <= 9) or not (
            all(p in _CHAR_PLACES for p in parts)
            or all(p in _SHARED_PLACES for p in parts)
        ):
            return "where do the gems go?"
    return None


def _spec_bad(spec: dict) -> str | None:
    if (
        not spec
        or set(spec) - _SPEC_KEYS
        or not isinstance(spec.get("quality"), str)
        or len(json.dumps(spec)) > 3000
    ):
        return "not an item the forge makes"
    return None


def _name(d: dict) -> str:
    return tooltip.clean(d.get("name") or d.get("code") or "item")


def _item(mgr: SaveManager, owner: str, key: str) -> dict:
    for d in mgr.run("items", {"owner": owner})["items"]:
        if d.get("key") == key:
            return d
    raise Refused("that item is not there any more")


def _of(owner: str) -> str:
    o = " ".join(owner.split()).lower()
    return (
        "the shared stash"
        if o == "shared"
        else "the hardcore shared stash"
        if o == HC_SHARED
        else owner
    )


def _of_char(owner: str) -> str:
    """ " of <character>" for a character's item; nothing for a shared stash (its where already says shared)."""
    o = " ".join(owner.split()).lower()
    return "" if o in ("shared", HC_SHARED) else f" of {owner}"


def _same_owner(a: str, b: str) -> bool:
    """One owner however it is spelled (case, extra spaces), as _of and stash_owner read it."""
    return " ".join(a.split()).lower() == " ".join(b.split()).lower()


def _items_n(n: int) -> str:
    return "1 item" if n == 1 else f"{n} items"


def _to(where: str, x, y) -> str:
    w = where.strip().lower()
    place = (
        f"shared stash tab {w.split(':', 1)[1].strip()}"
        if w.startswith("shared:")
        else w
    )
    return place + (f" ({x},{y})" if x is not None and y is not None else "")


def describe(mgr: SaveManager, op: str, a: dict) -> str:
    """The step in words, read from the files as they are just before it runs (so a later step names what an
    earlier one made). Refused when what it points at is gone."""
    if op == "item_move":
        it = _item(mgr, a["owner"], a["key"])
        to = a.get("to_owner") or a["owner"]
        dest = _to(a["where"], a.get("x"), a.get("y"))
        if a["where"].strip().lower().startswith("shared") or _same_owner(
            to, a["owner"]
        ):
            return f"Move {_name(it)}: {it.get('where', '?')}{_of_char(a['owner'])} -> {dest}"
        return f"Move {_name(it)}: {it.get('where', '?')} of {_of(a['owner'])} -> {_of(to)}'s {dest}"
    if op == "items_move_all":
        there = mgr.stored_items(a["owner"], a["from_where"])
        src, dest = _to(a["from_where"], None, None), _to(a["where"], None, None)
        if not there:
            raise Refused(f"nothing to move: the {src} is empty")
        to = a.get("to_owner") or a["owner"]
        # a character keeps one Horadric Cube: moved to another character who has one, it stays
        has_cube = (
            not _same_owner(to, a["owner"])
            and stash_owner(to) is None
            and any(o.code.strip() == "box" for o in mgr._owner(to)[2])
        )
        # the Horadric Cube does not go inside the cube: it stays, as the operation leaves it
        n = sum(
            1
            for it in there
            if not ((dest == "cube" or has_cube) and it.code.strip() == "box")
        )
        if not n:
            if has_cube:
                raise Refused(
                    f"nothing to move: only the Horadric Cube is there, and {to} already has one"
                )
            raise Refused(
                "nothing to move: only the Horadric Cube is there, and it does not go inside the cube"
            )
        what = _items_n(n) + (" (the Horadric Cube stays)" if n < len(there) else "")
        if a["where"].strip().lower().startswith("shared") or _same_owner(
            to, a["owner"]
        ):
            return f"Move all {what}: {src}{_of_char(a['owner'])} -> {dest}"
        return f"Move all {what}: {src} of {_of(a['owner'])} -> {_of(to)}'s {dest}"
    if op == "items_remove_all":
        there = mgr.stored_items(a["owner"], a["where"])
        n = sum(1 for it in there if not mgr.bulk_keeps(it))
        place = _to(a["where"], None, None)
        if not there:
            raise Refused(f"nothing to delete: the {place} is empty")
        if not n:
            raise Refused(
                "nothing to delete: only the Horadric Cube and quest items are there, and Delete all "
                "keeps them"
            )
        return f"Delete all {_items_n(n)} in {_of(a['owner'])}'s {place}" + (
            " (the Horadric Cube and quest items stay)" if n < len(there) else ""
        )
    if op == "item_remove":
        it = _item(mgr, a["owner"], a["key"])
        return f"Delete {_name(it)} ({it.get('where', '?')}) from {_of(a['owner'])}"
    if op == "equip_item":
        it = _item(mgr, a["owner"], a["key"])
        hand = (
            f" (weapon set {'II' if a.get('weapon_set') == 2 else 'I'})"
            if a.get("weapon_set")
            else ""
        )
        return f"{a['name']}: put on {_name(it)}" + (
            f" in the {a['slot']}{hand}" if a.get("slot") else hand
        )
    if op == "merc_equip":
        return (
            f"{a['name']}'s mercenary: put on {_name(_item(mgr, a['owner'], a['key']))}"
        )
    if op == "merc_unequip":
        merc = (
            mgr.run("show", {"name": a["name"], "section": "mercenary"}).get(
                "mercenary"
            )
            or {}
        )
        it = next(
            (
                i
                for i in merc.get("items", [])
                if i.get("where") == f"equipped {a['slot']}"
            ),
            None,
        )
        if it is None:
            raise Refused(f"the mercenary wears nothing in the {a['slot']}")
        to = _to(a["where"], a.get("x"), a.get("y"))
        if (
            to.startswith("shared ") and mgr.load_char(a["name"])[1].hardcore
        ):  # it goes where the game opens it
            to = "hardcore " + to
        return f"{a['name']}'s mercenary: take off {_name(it)} into {to}"
    if op == "item_copy":
        it = _item(mgr, a["owner"], a["key"])
        to = a.get("to_owner") or a["owner"]
        return (
            f"Copy {_name(it)} ({it.get('where', '?')}{_of_char(a['owner'])}) into "
            + ("" if _same_owner(to, a["owner"]) else f"{_of(to)}'s ")
            + _to(a["where"], a.get("x"), a.get("y"))
        )
    if op == "item_edit":
        return _edit_words(mgr, a)
    if op == "minmax_apply":
        mgr._minmax_apply(
            a["name"], a["steps"], write=False
        )  # every key and change, on the files as they are now
        n, merc = len(a["steps"]), any(st.get("merc") for st in a["steps"])
        also = ", mercenary included" if merc else ""
        if all(set(st["changes"]) <= {"rolls", "perfect"} for st in a["steps"]):
            return f"{a['name']}: perfect rolls on {_items_n(n)}{also}"
        return f"{a['name']}: min-max {_items_n(n)} (perfect rolls, best corruptions and sockets{also})"
    if op == "forge_item":
        name = _name(mgr.run("forge_preview", {"spec": a["spec"]})["item"])
        return f"Make {name} in {_of(a['owner'])}'s {_to(a['where'], None, None)}"
    if op == "item_add":
        item_name = tooltip.clean(mgr.tables.item_name(a["code"]) or a["code"])
        if a.get("fill") is True:
            if a["where"] == "belt" and stash_owner(a["owner"]) is None:
                items = mgr._owner(a["owner"])[2]
                belt_loc = EQUIP_SLOTS.index("belt")
                worn = next(
                    (
                        o
                        for o in items
                        if o.mode == MODE_EQUIPPED and o.location == belt_loc
                    ),
                    None,
                )
                boxes = mgr.tables.belt_boxes(worn.code if worn else None)
                have = sum(1 for o in items if o.mode == MODE_BELT)
                if boxes is not None and have >= boxes:
                    raise Refused(f"no room in the belt (all {boxes} slots full)")
                if boxes is not None:
                    return f"Fill {_of(a['owner'])}'s belt with {boxes - have} x {item_name}"
            return f"Fill {_of(a['owner'])}'s {_to(a['where'], None, None)} with {item_name}"
        n = a.get("count", 1)
        q = a.get("quantity")
        if isinstance(q, int) and not isinstance(q, bool) and q > 1:
            item_name += f" (stack{'s' if n > 1 else ''} of {q})"
        return (
            f"Add {n} x {item_name} to "
            f"{_of(a['owner'])}'s {_to(a['where'], None, None)}"
        )
    if op == "stash_currency":
        hc = bool(a.get("hardcore"))
        old = mgr.load_stash(hc)[1].currency().get(a["code"], 0)
        return (
            f"{'Hardcore shared' if hc else 'Shared'} stash: {_counter_name(mgr.tables, a['code'])} "
            f"{old:,} -> {a['count']:,}"
        )
    if op == "stash_counters":
        hc = bool(a.get("hardcore"))
        cur = mgr.load_stash(hc)[1].currency()
        new = a["counts"]
        said = [
            f"{_counter_name(mgr.tables, c)} {n:,} -> {new[c]:,}"
            for c, n in cur.items()
            if c in new and new[c] != n
        ]
        if not said:
            raise Refused("nothing to change: the counters already hold those numbers")
        return f"{'Hardcore shared' if hc else 'Shared'} stash: " + ", ".join(said)
    if op == "stash_take":
        hc = bool(a.get("hardcore"))
        st = mgr.load_stash(hc)[1]
        name = _counter_name(mgr.tables, a["code"])
        if not st.has_counter(a["code"]):
            raise Refused(
                f"{name} has no counter in {_of(HC_SHARED if hc else 'shared')}"
            )
        old = st.currency().get(a["code"], 0)
        if old < 1:
            raise Refused(f"the {name} counter is 0: nothing to take")
        dest = _to(a["where"], None, None)
        return (
            f"Take 1 {name} from {_of(HC_SHARED if hc else 'shared')}'s counter ({old:,} -> {old - 1:,}) into "
            + (
                dest
                if stash_owner(a["owner"]) is not None
                else f"{a['owner']}'s {dest}"
            )
        )
    if op == "stash_put":
        hc = bool(a.get("hardcore"))
        _, _, items, _, st = mgr.stash_put_files(a["owner"], hc)
        matched, there, totals = mgr.stash_put_plan(
            st, items, a["owner"], a.get("key"), a.get("from_where")
        )
        stash, cur = _of(HC_SHARED if hc else "shared"), st.currency()
        if "key" in a:
            _, code, qty = matched[0]
            d, old = _item(mgr, a["owner"], a["key"]), cur.get(code, 0)
            return (
                f"Put {_name(d)}"
                + (f" (x{qty:,})" if qty > 1 else "")
                + f" ({d.get('where', '?')}{_of_char(a['owner'])}) onto {stash}'s "
                f"{_counter_name(mgr.tables, code)} counter ({old:,} -> {old + qty:,})"
            )
        src = _to(a["from_where"], None, None)
        kept = len(there) - len(matched)
        said = [
            f"{_counter_name(mgr.tables, c)} {cur.get(c, 0):,} -> {cur.get(c, 0) + n:,}"
            for c, n in totals.items()
        ]
        return (
            f"Put {_items_n(len(matched))} from "
            + (src if stash_owner(a["owner"]) is not None else f"{a['owner']}'s {src}")
            + f" onto {stash}'s counters ("
            + ", ".join(said[:6])
            + (f", {len(said) - 6} more" if len(said) > 6 else "")
            + ")"
            + (
                f" ({kept} other item{'s' if kept != 1 else ''} left in place)"
                if kept
                else ""
            )
        )
    if op == "set_mercenary":
        merc = (
            mgr.run("show", {"name": a["name"], "section": "mercenary"}).get(
                "mercenary"
            )
            or {}
        )
        said = []
        if "type" in a:
            ty = next(
                (t for t in merc.get("types") or [] if t.get("id") == a["type"]), None
            )
            if ty is None:
                raise Refused("that mercenary is not in the game's tables")
            said.append(
                f"hire a {ty['hireling']}, {ty['variant']} ({ty['difficulty']})"
            )
        if "level" in a:
            said.append(f"level {merc.get('level', '-')} -> {a['level']}")
        if a.get("revive"):
            said.append("revived")
        off_note = ""
        if merc.get("present") and merc.get("items") and ("type" in a or "level" in a):
            _, ch = mgr.load_char(a["name"])
            types = mgr._merc_types()
            st = mgr._merc_state(ch, types)
            if st is not None:
                type_changed = a.get("type") is not None and a["type"] != st["id"]
                level_changed = a.get("level") is not None and a["level"] != st["level"]
                info = types[a["type"]] if type_changed else st["info"]
                max_lvl = mercmod.max_merc_level(mgr.tables)
                new_level = a["level"] if level_changed else st["level"]
                level_ok = (
                    1 <= new_level <= min(ch.level, max_lvl)
                    if level_changed
                    else 1 <= new_level <= max_lvl
                )
                items = list(ch.merc_items.items) if ch.merc_items else []
                if (type_changed or level_changed) and level_ok and items:
                    _, moved = mgr._merc_gear_eviction(
                        ch,
                        info["act"],
                        new_level,
                        mercmod.base_stats(info, new_level),
                        items,
                    )
                    if moved:
                        places = " and ".join(sorted({lbl for _, lbl in moved}))
                        if len(moved) == 1:
                            off_note = f" ({mgr._item_name(moved[0][0])} moved to the {places})"
                        else:
                            off_note = f" ({len(moved)} items that do not fit moved to the {places})"
        return f"{a['name']}'s mercenary: " + ", ".join(said) + off_note
    if op == "set_quests":
        state = "done" if a["done"] else "not done"
        if a.get("quests"):
            names = ", ".join(
                QUEST_NAMES[q["act"] - 1][q["quest"] - 1] for q in a["quests"]
            )
            return f"{a['name']}: {names} ({a['difficulty']}) {state}" + _reward_words(
                mgr, op, a, short=True
            )
        if a.get("acts"):
            acts = ", ".join(f"Act {_ROMAN[x - 1]}" for x in sorted(a["acts"]))
            return (
                f"{a['name']}: every {a['difficulty']} {acts} quest {state}"
                + _reward_words(mgr, op, a)
            )
        return f"{a['name']}: every {a['difficulty']} quest {state}" + _reward_words(
            mgr, op, a
        )
    if op == "set_waypoints":
        if a.get("waypoints"):
            wps = (
                mgr.run("show", {"name": a["name"], "section": "waypoints"})[
                    "waypoints"
                ]
                or {}
            ).get(a["difficulty"]) or []
            names = {w["no"]: w["name"] for w in wps}
            if any(n not in names for n in a["waypoints"]):
                raise Refused("that waypoint is not in the game's tables")
            said = ", ".join(names[n] for n in a["waypoints"])
            return (
                f"{a['name']}: {said} waypoint{'s' if len(a['waypoints']) > 1 else ''} ({a['difficulty']}) "
                + ("on" if a["on"] else "off")
            )
        return f"{a['name']}: every {a['difficulty']} waypoint {'on' if a['on'] else 'off'}"
    if op == "set_progress":
        return (
            f"{a['name']}: every difficulty finished"
            if a["difficulty"] == "done"
            else f"{a['name']}: {a['difficulty']} unlocked"
        ) + _reward_words(mgr, op, a)
    if op == "revive_character":
        sm = mgr.run("show", {"name": a["name"], "section": "summary"})["summary"]
        if not sm.get("hardcore"):
            raise Refused(
                f"{a['name']} is softcore: only a hardcore character stays dead"
            )
        if not sm.get("died"):
            raise Refused(f"{a['name']} is not dead")
        return f"{a['name']}: revived (a dead hardcore character, playable again)"
    if op == "set_hardcore":
        mgr.hardcore_plan(
            a["name"], a["hardcore"]
        )  # the operation's own refusals, on the file as it is now
        if a["hardcore"]:
            return f"{a['name']}: made hardcore (uses the hardcore shared stash from now on)"
        return (
            f"{a['name']}: made softcore (uses the softcore shared stash from now on)"
        )
    if op == "corpse_take":
        # the operation's own numbers: what fits now, and where each goes
        _, ch, worn, stored, left = mgr.corpse_plan(a["name"])
        to = " and ".join(sorted({place for _, place in stored}))
        if worn and stored:
            said = f": {len(worn)} worn again, {len(stored)} into the {to}"
        elif worn:
            said = f", worn again on the slot{' it was' if len(worn) == 1 else 's they were'} on"
        else:  # nothing went on a slot: it wears other items now, or none was saved as worn
            wears = any(o.mode == MODE_EQUIPPED for o in ch.items.items)
            said = f", into the {to}" + (
                " because it wears other items now" if wears else ""
            )
        return (
            f"{a['name']}: {_items_n(len(worn) + len(stored))} taken back from its corpse{said}"
            + (f" ({len(left)} without room left on the corpse)" if left else "")
        )
    if op == "respec":
        said, got = respec_words(mgr, a["name"], a)
        if not got["skill_points"] and not got["stat_points"]:
            raise Refused(f"{a['name']} has no points spent there to give back")
        return f"{a['name']}: " + "; ".join(said)
    s = mgr.run(
        "show",
        {"name": a["name"], "section": "skills" if op == "set_skills" else "stats"},
    )
    if op == "set_level":
        cur = s["summary"].get("level")
        stay = (
            " (the stat and skill points, life and mana the higher levels gave stay: Reset stats and "
            "Reset skills give spent points back)"
        )
        return f"{a['name']}: level {cur} -> {a['level']}" + (
            stay
            if isinstance(cur, int) and a["level"] < cur
            else ""
            if a.get("grant_points", True)
            else " (no stat or skill points added)"
        )
    if op == "set_stats":
        st = s["stats"]
        return f"{a['name']}: " + ", ".join(
            [
                f"{_STAT_WORDS[k]} {st.get(k, 0)} -> {v}"
                for k, v in a.items()
                if k in _STAT_WORDS
            ]
            + stat_gain_words(mgr, a["name"], a)
        )
    if op == "set_skills":
        have = {str(k["id"]): k for k in s["skills"]}
        said = [
            f"{have[k]['name']} {have[k]['points']} -> {v}"
            for k, v in a["skills"].items()
            if k in have
        ]
        if len(said) != len(a["skills"]):
            raise Refused("a skill of another class")
        return f"{a['name']}: " + ", ".join(said)
    sm = s["summary"]
    said = ([f"gold {sm.get('gold', 0):,} -> {a['gold']:,}"] if "gold" in a else []) + (
        [f"stash gold {sm.get('stash_gold') or 0:,} -> {a['stash_gold']:,}"]
        if "stash_gold" in a
        else []
    )
    return f"{a['name']}: " + ", ".join(said)


def respec_words(mgr: SaveManager, who: str, how: dict) -> tuple[list[str], dict]:
    """What a respec gives back, in words, worked out on the character as it is now (the chat's plan line and the
    Character tab's preview say the same), and pd2save's refund."""
    how = {k: how[k] for k in ("skills", "stats", "lower") if k in how}
    got = mgr.run("respec_preview", {"name": who, **how})["refund"]
    said = []
    if how.get("skills"):
        if "skill_points_cap" in got:
            said.append(
                f"every skill to 0, {got['skill_points_added']} skill points back "
                f"(a save holds at most {got['skill_points_cap']} skill points to spend; "
                f"{got['skill_points']} came off skills)"
            )
        else:
            said.append(f"every skill to 0, {got['skill_points']} skill points back")
    if how.get("stats"):
        cls = mgr.run("show", {"name": who, "section": "stats"})["summary"]["class"]
        base = ", ".join(f"{k} {new}" for k, (_, new) in got["stats"].items())
        if "stat_points_cap" in got:
            said.append(
                f"stats back to the {cls} base"
                + (f" ({base})" if base else "")
                + f", {got['stat_points_added']} stat points back "
                + f"(stat points to spend stops at {got['stat_points_cap']:,}, the most a save holds; "
                + f"{got['stat_points']} came off stats)"
            )
        else:
            said.append(
                f"stats back to the {cls} base"
                + (f" ({base})" if base else "")
                + f", {got['stat_points']} stat points back"
            )
    last_lower = None
    for k, n in (how.get("lower") or {}).items():
        if k in got["stats"]:
            old, new = got["stats"][k]
            said.append(
                f"{k} {old} -> {new}"
                + (" (the class's base)" if old - new < n else "")
                + f", {old - new} stat points back"
            )
            last_lower = len(said) - 1
        else:
            said.append(f"{k} is already at the class's base, nothing to lower")
    if last_lower is not None and "stat_points_cap" in got and not how.get("stats"):
        said[last_lower] += (
            f" ({got['stat_points_added']} added; stat points to spend stops at "
            f"{got['stat_points_cap']:,}, the most a save holds)"
        )
    for k in ("life", "mana"):
        old, new = got.get(k) or (0, 0)
        if new != old:
            said.append(f"max {k} {old} -> {new}")
    return said, got


def stat_gain_words(mgr: SaveManager, who: str, changes: dict) -> list[str]:
    """The max life and max mana a set_stats call moves through vitality and energy, in words
    (['max life 420 -> 970']); worked out in memory on the loaded character, nothing is written."""
    if not any(k in changes for k in ("vitality", "energy")):
        return []
    ch = mgr.load_char(who)[1]
    was = {"life": ch.get_stat("maxhp"), "mana": ch.get_stat("maxmana")}
    try:
        for k in ("vitality", "energy"):
            if k in changes:
                attr_pools(ch, k, ch.get_stat(k), int(changes[k]), set(changes))
    except Refused:
        return []  # the op itself refuses it with the plain sentence
    now = {"life": ch.get_stat("maxhp"), "mana": ch.get_stat("maxmana")}
    return [
        f"max {k} {was[k]} -> {now[k]}" for k in ("life", "mana") if now[k] != was[k]
    ]


def class_base(mgr: SaveManager, name: str) -> dict:
    """The class's starting attributes (CharStats): the lowest a respec brings them to."""
    try:
        ch = mgr.load_char(name)[1]
        cs = ch.tables.charstat(ch.class_id)
        return {k: int(cs[col]) for k, col in _ATTR_BASE.items()}
    except (KeyError, ValueError, Refused, OSError):
        return {}


_REWARD_WORDS = (
    ("skill_points", "skill point"),
    ("stat_points", "stat point"),
    ("resistance", "% all resistances"),
    ("life", "life"),
)
_ROMAN = ("I", "II", "III", "IV", "V")


def _reward_words(mgr: SaveManager, op: str, a: dict, short: bool = False) -> str:
    """The quest rewards the step adds (or takes back), as the game would have given them. `short`: for a few
    named quests, " (+1 skill point)" without the "quest rewards:" in front."""
    got = mgr.run(
        "quest_reward_preview",
        {
            "name": a["name"],
            "op": op,
            "difficulty": a["difficulty"],
            "done": a.get("done", True),
            **{k: a[k] for k in ("acts", "quests") if a.get(k)},
        },
    )["rewards"]
    said = []
    for k, w in _REWARD_WORDS:
        n = got.get(k)
        if n:
            said.append(
                f"{n:+d}% all resistances"
                if k == "resistance"
                else f"{n:+d} {w}{'s' if abs(n) != 1 and k != 'life' else ''}"
            )
    if not said:
        return ""
    if short:
        return f" ({', '.join(said)})"
    gain = all(got[k] > 0 for k, _ in _REWARD_WORDS if got.get(k))
    return (
        (" (quest rewards: " if gain else " (quest rewards taken back: ")
        + ", ".join(said)
        + ")"
    )


def _rolled_outcome_lines(outcome: dict, pv_rolls: dict[str, dict]) -> list[str]:
    """A corruption or desecration outcome's own lines with the values the edit rolls. The outcome lists its
    lines at the perfect rolls; a line one of its rolls gives becomes that roll's line in the edit's preview
    (`pv_rolls`, by key: pd2save's line at the chosen value). A fixed line (Cannot Be Frozen) stays as it is;
    a roll that gives several lines ("a; b") swaps each of them."""
    swap: dict[str, str] = {}
    for r in outcome.get("rolls") or []:
        got = pv_rolls.get(r.get("key"))
        if not got or not r.get("line") or not got.get("line"):
            continue
        old, new = tooltip.clean(r["line"]), tooltip.clean(got["line"])
        swap.setdefault(old, new)
        olds, news = old.split("; "), new.split("; ")
        if len(olds) > 1 and len(olds) == len(news):
            for o, n in zip(olds, news):
                swap.setdefault(o, n)
    return [
        swap.get(x, x) for x in (tooltip.clean(y) for y in outcome.get("lines") or [])
    ]


def _edit_words(mgr: SaveManager, a: dict) -> str:
    """An item edit in words: the item as pd2save's editor would make it, against how it is."""
    merc = bool(a.get("merc"))
    pv = mgr.run(
        "item_edit_preview",
        {"owner": a["owner"], "key": a["key"], "changes": a["changes"], "merc": merc},
    )
    ch = pv.get("changes") or {}
    if not ch:
        raise Refused("nothing to change: the item already is like that")
    before, after = pv.get("before") or {}, pv.get("after") or {}
    said = []
    was = None
    if (
        ch.get("upgrade")
        or ch.get("corrupt") is not None
        or ch.get("desecrate") is not None
    ):  # the unchanged item's own choices, fetched once
        was = mgr.run(
            "item_edit_preview", {"owner": a["owner"], "key": a["key"], "merc": merc}
        )
    if ch.get("upgrade"):  # first: pd2save upgrades the base before it corrupts
        code = ch["upgrade"].strip()
        u = next(
            (
                u
                for u in (was.get("options") or {}).get("upgrades") or []
                if u.get("base") == code
            ),
            {},
        )
        nm = tooltip.clean(u.get("name") or mgr.tables.item_name(code) or code)
        add = [
            tooltip.clean(x) for s in u.get("steps") or [] for x in s.get("lines") or []
        ]
        said.append(
            f"upgraded to {nm}"
            + (f" (the cube recipe adds: {'; '.join(add)})" if add else "")
        )
    rolls = {r["key"]: r for r in pv.get("rolls") or []}
    # where an outcome is listed: this change's own preview first (already post-ethereal, post-rolls,
    # post-upgrade save-fitted), else the unchanged item
    srcs = [pv, was]
    pv_opts = pv.get("options") or {}
    if (
        ch.get("upgrade")
        and (ch.get("corrupt") is not None or ch.get("desecrate") is not None)
        and any(
            ch.get(kind) is not None
            and not any(x.get("id") == ch[kind] for x in pv_opts.get(list_key) or [])
            for kind, list_key in (
                ("corrupt", "corruptions"),
                ("desecrate", "desecrations"),
            )
        )
    ):  # fallback for minimal previews whose options omit or predate the upgraded base
        up_changes: dict = {"upgrade": ch["upgrade"]}
        if "ethereal" in ch:
            up_changes["ethereal"] = ch["ethereal"]
        base_rolls = {
            k: v
            for k, v in (ch.get("rolls") or {}).items()
            if rolls.get(k, {}).get("source") not in ("corruption", "desecration")
            and k not in ("def", "dur")
        }
        if base_rolls:
            up_changes["rolls"] = base_rolls
        try:
            upv = mgr.run(
                "item_edit_preview",
                {
                    "owner": a["owner"],
                    "key": a["key"],
                    "changes": up_changes,
                    "merc": merc,
                },
            )
        except Refused:
            pass
        else:
            srcs.insert(1, upv)
    for kind, list_key, word in (
        ("corrupt", "corruptions", "corrupted"),
        ("desecrate", "desecrations", "desecrated"),
    ):  # the outcome's own lines, as the item's choices list them, at the values this change rolls
        if ch.get(kind) is None:
            continue
        hit = next(
            (
                x
                for src in srcs
                for x in ((src or {}).get("options") or {}).get(list_key) or []
                if x.get("id") == ch[kind]
            ),
            {},
        )
        own = _rolled_outcome_lines(hit, rolls)
        said.append(word + (": " + "; ".join(own[:3]) if own else ""))
    named = [
        rolls[k]["line"]
        for k in ch.get("rolls") or {}
        if k in rolls
        and not (
            ch.get("corrupt") is not None and rolls[k].get("source") == "corruption"
        )
        and not (
            ch.get("desecrate") is not None and rolls[k].get("source") == "desecration"
        )
    ]
    if ch.get("perfect") is True and not named:
        said.append("every roll perfect")
    elif named:
        said.append(
            ", ".join(named[:4])
            + (f" and {len(named) - 4} more rolls" if len(named) > 4 else "")
        )
    if ch.get("clear_runeword"):
        said.append("runeword removed (sockets emptied, runes destroyed)")
    if "sockets" in ch:
        said.append(f"{ch['sockets']} socket{'' if ch['sockets'] == 1 else 's'}")
    if "ethereal" in ch:
        said.append("ethereal" if ch["ethereal"] else "not ethereal")
    if "fillers" in ch:
        put = [tooltip.clean(x) for x in after.get("socketed") or []]
        said.append("sockets: " + ", ".join(put) if put else "sockets emptied")
        for k, n in (
            pv.get("unstacked") or {}
        ).items():  # runes or gems taken one by one off a stack
            st = _item(mgr, a["owner"], k)
            q = st.get("quantity") or 0
            said.append(
                f"{n} taken off the stack of {q} {_stack_name(mgr.tables, st)} ({st.get('where') or '?'}), "
                f"{q - n} left" + (" (an empty stack is gone)" if q - n <= 0 else "")
            )
        if pv.get("removed") and ch.get("unsocket_to"):
            dests = list(
                dict.fromkeys(
                    _unsocket_place(lbl, a["owner"])
                    for lbl in pv.get("unsocketed_to") or ()
                )
            )
            to = ", ".join(dests) if dests else f"the {ch['unsocket_to']}"
            said.append(f"{', '.join(tooltip.clean(x) for x in pv['removed'])} to {to}")
    if not before.get("runeword") and after.get("runeword"):
        said.append(f"made into {_name(after)}")
    if "quantity" in ch:
        said.append(f"quantity {before.get('quantity', '?')} -> {ch['quantity']}")
    if "rare_name" in ch:
        title, tail = _name(after), f" ({after.get('base')})"
        said.append(
            f'named "{title[: -len(tail)] if after.get("base") and title.endswith(tail) else title}"'
        )
    if ch.get("identify"):
        said.append("identified")
    if ch.get("repair"):
        said.append("repaired")
    if ch.get("recharge"):
        said.append("recharged")
    if "personalize" in ch:
        said.append(
            f"personalized as {ch['personalize']}"
            if ch["personalize"]
            else "personalization removed"
        )
    where = (
        f"{a['owner']}'s mercenary"
        if merc and _of_char(a["owner"])
        else "the mercenary"
        if merc
        else ((before.get("where") or "?") + _of_char(a["owner"]))
    )
    return f"Change {_name(before)} ({where}): " + (", ".join(said) or "changed")


def _unsocket_place(lbl: str, owner: str) -> str:
    if lbl.startswith("shared tab "):
        prefix = (
            "hardcore shared stash tab "
            if " ".join(owner.split()).lower() == HC_SHARED
            else "shared stash tab "
        )
        return prefix + lbl[len("shared tab ") :]
    return f"the {lbl}"


def _counter_name(t, code: str) -> str:
    try:
        return " ".join(tooltip.clean(t.item_name(code)).split()) or code
    except (KeyError, AttributeError):
        return code


def _counters(mgr: SaveManager, hc: bool) -> dict:
    """Every counter of the shared stash, zeros too, in the file's order (the tab lists and sets them)."""
    st = mgr.load_stash(hc)[1]
    return {
        "max": st.counter_max(),
        "list": [
            {"code": c, "name": _counter_name(mgr.tables, c), "count": n}
            for c, n in st.currency().items()
        ],
    }


def _runeword_fits_cols(
    t,
    row: dict,
    code: str,
    ilvl: int,
    cols: int,
    throw: bool = True,
) -> bool:
    """Whether `row` can be saved on base `code` under width column set `cols`."""
    try:
        props = forge._row_props(
            t,
            row,
            ("T1Code", "T1Param", "T1Min", "T1Max"),
            7,
            "r",
            forge.runeword_label(t, row),
        )
    except forge.ForgeError:
        return False
    bdef, weapon = t.item(code), t.is_type(code, "weap")
    rw_held: dict = {}
    for p in props:
        if not p.rolls():
            rw_held = forge._stat_dict_merge(
                rw_held, itemedit._contrib(t, p, bdef, weapon, None, ilvl, throw)
            )
    if not forge._adds_fit(t, {}, rw_held, cols):
        return False
    for p in props:
        if not p.rolls():
            continue
        if any(f in (12, 25, 36) for f, _, _ in p.funcs):
            fitting = [
                v
                for v in range(p.lo, p.hi + 1)
                if forge._adds_fit(
                    t,
                    rw_held,
                    itemedit._contrib(t, p, bdef, weapon, v, ilvl, throw),
                    cols,
                )
            ]
            if not fitting:
                return False
            v = (
                p.perfect
                if p.perfect in fitting
                else min(fitting, key=lambda x: abs(x - p.perfect))
            )
        else:
            bounds = itemedit._roll_bounds(t, p, rw_held, code, ilvl, cols, throw)
            if bounds is None:
                return False
            v = min(bounds[1], max(bounds[0], p.perfect))
        rw_held = forge._stat_dict_merge(
            rw_held, itemedit._contrib(t, p, bdef, weapon, v, ilvl, throw)
        )
    return forge._adds_fit(t, {}, rw_held, cols)


def _runewords(
    t,
    code: str,
    max_sockets: int = 6,
    *,
    cols: int | None = None,
    ilvl: int = forge.MAX_LEVEL,
    throw: bool = True,
) -> list[dict]:
    """The enabled, usable runewords whose types take base `code` and fit in `max_sockets`."""
    out, seen = [], set()
    for r in t.runes:
        rr = forge.runes_of(r)
        if (
            r.get("complete", "").strip() == "1"
            and rr
            and len(rr) <= max_sockets
            and tuple(rr) not in seen
            and forge.runeword_bases_ok(t, r, code)
            and forge._usable_runeword(t, r) is None
        ):
            seen.add(
                tuple(rr)
            )  # the game takes the first row with these runes (forge.game_runeword_id)
            if cols is not None and not _runeword_fits_cols(
                t, r, code, ilvl, cols, throw
            ):
                continue
            out.append({"name": forge.runeword_label(t, r), "runes": rr})
    return out


def _outcome_rolls_view(rolls) -> list[dict]:
    """A corruption or desecration outcome's rolls for the editor: range, the value its lines show
    (pd2save's perfect roll, the default) and the line it gives, so each input says which stat it sets."""
    return [
        {
            "key": r.get("key"),
            "min": r.get("min"),
            "max": r.get("max"),
            "perfect_value": r.get("perfect_value"),
            "line": tooltip.clean(r.get("line") or ""),
        }
        for r in rolls or []
    ]


def _corruptions_view(every) -> list[dict]:
    out = []
    for c in every or []:
        if not c.get("forgeable"):
            continue
        lines = c.get("lines") or []
        entry = {
            "id": c["id"],
            "chance": c.get("chance"),
            "lines": lines,
            "rolls": _outcome_rolls_view(c.get("rolls")),
        }
        if "sock" in (c.get("mods") or ()):
            for line in lines:
                m = re.match(r"^Sockets \((\d+)\)$", str(line))
                if m:
                    entry["sockets"] = int(m.group(1))
                    break
        out.append(entry)
    return out


def _desecration_views(every) -> list[dict]:
    return [
        {
            "id": d["id"],
            "chance": d.get("chance"),
            "lines": [tooltip.clean(x) for x in d.get("lines") or []],
            "rolls": _outcome_rolls_view(d.get("rolls")),
        }
        for d in every or []
        if d.get("forgeable")
    ]


def _choice_options(
    t,
    r: dict,
    *,
    dec=None,
    held: dict | None = None,
    prop=None,
    throw: bool = True,
) -> list[dict] | None:
    if not r.get("choice") or t is None:
        return None
    lo, hi = r.get("min"), r.get("max")
    if not (_int(lo) and _int(hi) and 0 <= lo <= hi and hi - lo <= 120):
        return None
    row = t.properties.get(str(r.get("property") or "").strip().lower()) or {}
    funcs = {(row.get(f"func{i}") or "").strip() for i in range(1, 8)}
    opts = None
    if "36" in funcs and hi < len(CLASSES):
        opts = [{"value": v, "label": CLASSES[v]} for v in range(lo, hi + 1)]
    elif "25" in funcs and hi < len(forge.SORC_RANDOM_SKILLS):
        # Ormus' Robes: the roll is an index into PD2's 20 random Sorceress skills
        opts = [
            {
                "value": v,
                "label": (tooltip.clean(t.skill_name(sid)) if sid in t.skills else "")
                or f"Skill {sid}",
            }
            for v in range(lo, hi + 1)
            for sid in (forge.SORC_RANDOM_SKILLS[v],)
        ]
    elif "12" in funcs:
        opts = [
            {
                "value": v,
                "label": (tooltip.clean(t.skill_name(v)) if v in t.skills else "")
                or f"Skill {v}",
            }
            for v in range(lo, hi + 1)
        ]
    if opts is None:
        return None
    if dec is not None and held is not None and prop is not None:
        bdef, weapon = t.item(dec.code), t.is_type(dec.code, "weap")
        opts = [
            opt
            for opt in opts
            if forge._adds_fit(
                t,
                held,
                itemedit._contrib(t, prop, bdef, weapon, opt["value"], dec.ilvl, throw),
                dec.cols,
            )
        ]
    return opts


def _def_roll_view(pv: dict) -> dict | None:
    dr = next(
        (
            r
            for r in pv.get("rolls") or []
            if r.get("key") == "def" and r.get("editable")
        ),
        None,
    )
    if not dr:
        return None
    return {
        k: dr.get(k)
        for k in ("key", "source", "min", "max", "value", "perfect_value", "line")
    }


def item_options(mgr: SaveManager, owner: str, key: str, merc: bool = False) -> dict:
    """What the tab's item editor offers for one item: its rolls with their ranges, sockets, ethereal and the
    corruption outcomes it can get (only those that keep the item), all from pd2save's item editor."""
    pv = mgr.run("item_edit_preview", {"owner": owner, "key": key, "merc": bool(merc)})
    o = pv.get("options") or {}
    t = getattr(mgr, "tables", None)
    dec = None
    throw = True
    if t is not None and hasattr(mgr, "_owner") and hasattr(mgr, "_find"):
        try:
            _, obj, items, _ = mgr._owner(owner)
            pool = (obj.merc_items.items if obj.merc_items else []) if merc else items
            it = mgr._find(pool, key)
            dec = itemedit.decode(it, t)
            throw = itemedit._throw(dec, t)
        except (Refused, KeyError, AttributeError):
            dec = None
    outs = _corruptions_view(o.get("corruptions"))
    eo = o.get("ethereal") or {}
    can_flip_eth = bool(eo.get("can_set") or eo.get("can_clear"))
    upgrades = []
    upgrade_refused = None
    for u in o.get("upgrades") or []:
        try:
            upv = mgr.run(
                "item_edit_preview",
                {
                    "owner": owner,
                    "key": key,
                    "changes": {"upgrade": u["base"]},
                    "merc": bool(merc),
                },
            )
        except Refused as e:
            if not upgrade_refused:
                upgrade_refused = str(e).rstrip(".")
            continue
        uo = upv.get("options") or {}
        # the new base's defense roll: its range, the cube's place (D524.1) and its top; None when the new base's
        # defense is fixed or an enhanced-defense armour's mapped value is above that range (D595.1)
        entry = {
            "base": u["base"],
            "name": u["name"],
            "levelreq": u.get("levelreq"),
            "reqstr": u.get("reqstr"),
            "reqdex": u.get("reqdex"),
            "steps": [
                {
                    "label": s.get("label") or "",
                    "ingredients": [
                        {
                            "name": i.get("name") or i.get("code"),
                            "qty": i.get("qty") or 1,
                        }
                        for i in s.get("ingredients") or []
                    ],
                    "lines": [tooltip.clean(x) for x in s.get("lines") or []],
                }
                for s in u.get("steps") or []
            ],
            "sockets": uo.get("sockets"),
            "quantity": uo.get("quantity"),
            "has_durability": bool(uo.get("durability")),
            "defense_roll": _def_roll_view(upv),
        }
        if can_flip_eth:
            try:
                epv = mgr.run(
                    "item_edit_preview",
                    {
                        "owner": owner,
                        "key": key,
                        "changes": {
                            "upgrade": u["base"],
                            "ethereal": not bool(eo.get("current")),
                        },
                        "merc": bool(merc),
                    },
                )
            except Refused:
                entry["eth_defense_roll"] = None
            else:
                entry["eth_defense_roll"] = _def_roll_view(epv)
        if "corruptions" in o:
            entry["corruptions"] = _corruptions_view(uo.get("corruptions"))
            entry["corruption_left"] = _left_out(uo.get("corruptions"))
        upgrades.append(entry)
    des = {}
    if o.get(
        "desecration"
    ):  # amulets only: pd2save offers it for a corrupted amulet, or one corrupted in the same change
        can = bool(o["desecration"].get("can"))
        des = {
            "desecrations": _desecration_views(o.get("desecrations")),
            "desecration_can": can,
            "desecration_why": o["desecration"].get("why"),
            "desecration_after_corrupt": not can and "corruptions" in o,
            "desecration_odds": o.get("desecration_odds"),
        }
        if (
            not can
            and des["desecration_after_corrupt"]
            and outs
            and des["desecrations"]
            and dec is not None
            and t is not None
        ):
            stats_now = itemedit.stat_dict(dec.main)
            probe = itemedit.corruption_probe(t, dec)
            raw_des = forge.desecration_outcomes(t, probe)
            bdef, is_weap = t.item(dec.code), t.is_type(dec.code, "weap")
            for c in outs:
                roll_vals = {
                    r["key"]: (
                        r["perfect_value"]
                        if r.get("perfect_value") is not None
                        else r.get("max")
                    )
                    for r in c.get("rolls") or []
                    if r.get("key") is not None
                }
                cadd: dict = {}
                for p in forge._outcome_props(t, c["id"]):
                    p.stats(
                        t,
                        bdef,
                        is_weap,
                        roll_vals.get(p.key),
                        dec.ilvl,
                        cadd,
                        {},
                        throw,
                    )
                merged = forge._stat_dict_merge(stats_now, cadd)
                fitted_des = _desecration_views(
                    [
                        forge.fit_outcome(
                            t, dict(d), merged, dec.code, dec.ilvl, dec.cols, throw
                        )
                        for d in raw_des
                    ]
                )
                if fitted_des != des["desecrations"]:
                    c["desecrations"] = fitted_des
    rn = o.get("rare_name") or {}
    roll_by_key: dict = {}
    stat_lists: dict = {}
    if (
        dec is not None
        and t is not None
        and any(r.get("choice") and r.get("editable") for r in pv.get("rolls") or [])
    ):
        reading = itemedit.read_rolls(t, dec)
        roll_by_key = {x.key: x for x in reading.rolls}
        stat_lists = {
            "main": itemedit.stat_dict(dec.main),
            **{f"bonus{k}": itemedit.stat_dict(b) for k, b in enumerate(dec.bonus)},
            **({"rw": itemedit.stat_dict(dec.rw)} if dec.rw is not None else {}),
        }
    rolls = []
    for r in pv.get("rolls") or []:
        if not r.get("editable"):
            continue
        entry = {
            k: r.get(k)
            for k in (
                "key",
                "list",
                "source",
                "min",
                "max",
                "value",
                "perfect_value",
                "line",
            )
        }
        if not r.get("choice"):
            entry["below_best"] = bool(r.get("below_best"))
        if r.get("outside"):
            # saved outside its range: the editor leaves it as it is unless it is changed by hand
            entry["outside"] = True
            entry["note"] = r.get("note")
        roll_obj = roll_by_key.get(r.get("key"))
        if (
            roll_obj is not None
            and roll_obj.list in stat_lists
            and hasattr(roll_obj.prop, "stats")
        ):
            held = dict(stat_lists[roll_obj.list])
            for sk, sv in roll_obj.old.items():
                held[sk] = held.get(sk, 0) - sv
            opts = _choice_options(
                t, r, dec=dec, held=held, prop=roll_obj.prop, throw=throw
            )
        else:
            opts = _choice_options(t, r)
        if opts:
            entry["choice"] = True
            entry["choices"] = opts
        rolls.append(entry)
    recharge_after_clear = None
    if o.get("clear_runeword") and o.get("needs_recharge"):
        clr_pv = mgr.run(
            "item_edit_preview",
            {
                "owner": owner,
                "key": key,
                "changes": {"clear_runeword": True},
                "merc": bool(merc),
            },
        )
        recharge_after_clear = bool((clr_pv.get("options") or {}).get("needs_recharge"))
    return {
        "key": key,
        "owner": owner,
        "merc": bool(merc),
        "location": (pv.get("before") or {}).get("location"),
        **des,
        "rolls": rolls,
        "sockets": o.get("sockets"),
        "clear_runeword": bool(o.get("clear_runeword")),
        "ethereal": o.get("ethereal"),
        "fillers": len(o.get("fillers") or []),
        "upgrades": upgrades,
        "upgrade_why": o.get("upgrade_why")
        or (upgrade_refused if not upgrades else None),
        "repair": bool(o.get("needs_repair")),
        "quantity": o.get("quantity"),
        "corruptions": outs,
        "corruption_why": o.get("corruption_why"),
        **({"durability": o.get("durability")} if o.get("needs_repair") else {}),
        "recharge": bool(o.get("needs_recharge")),
        **(
            {"recharge_after_clear": recharge_after_clear}
            if recharge_after_clear is not None
            else {}
        ),
        "unidentified": bool(
            (pv.get("before") or {}).get("unidentified")
            or o.get("identify")
            or o.get("identify_why")
        ),
        "identify": bool(o.get("identify")),
        "personalize": bool(o.get("personalize")),
        **({"personalized": o["personalized"]} if o.get("personalized") else {}),
        **({"identify_why": o["identify_why"]} if o.get("identify_why") else {}),
        **(
            {"rare_name": o["rare_name"]}
            if rn.get("prefixes") and rn.get("suffixes")
            else {}
        ),
        "corruption_left": _left_out(o.get("corruptions")),
        **_socket_choices(mgr, owner, pv, dec=dec, throw=throw),
    }


def _left_out(every) -> str:
    """What the game's slam also does to this item and the editor does not make, in words; "" when nothing."""
    from .resolve import left_out

    gone, what = left_out(every)
    if not gone:
        return ""
    plain = all(c.get("mods") == ["sock"] for c in every or [] if c.get("forgeable"))
    return (
        "The game has no corruption stat for this item as it is. " if plain else ""
    ) + f"In the game {gone:g}% of slams {what} instead; that outcome is not made here."


def _socket_choices(
    mgr: SaveManager,
    owner: str,
    pv: dict,
    dec=None,
    throw: bool | None = None,
) -> dict:
    """What the editor offers for each socket: what is in it now, a new gem or rune of the game's tables, or a
    gem, rune or jewel the owner holds (inventory, stash, cube), and the runewords the base can spell."""
    so = (pv.get("options") or {}).get("sockets") or {}
    if not so.get("changeable"):
        return {}
    t, before = mgr.tables, pv.get("before") or {}
    gems = [
        {"code": c, "name": tooltip.clean(t.item_name(c))}
        for c in t.gems
        if t.item(c) is not None
    ]
    held = [
        i
        for i in mgr.run("items", {"owner": owner})["items"]
        if i.get("mode") == 0
        and not i.get("socketed")
        and not i.get("unidentified")
        and i.get("key")
        and i["key"] != pv.get("key")
    ]
    stacks = [s for s in (_stack(t, i) for i in held) if s]
    stacked = {s["key"] for s in stacks}
    own = [
        {
            "key": i["key"],
            "name": tooltip.clean(i.get("name") or i["code"]),
            "where": i.get("where") or "",
        }
        for i in held
        if i["key"] not in stacked
        and (i["code"].strip() in t.gems or t.is_type(i["code"], "jewl"))
    ]
    plain = before.get("quality") in (
        "inferior",
        "normal",
        "superior",
    ) and not before.get("runeword")
    max_s = so.get("max") or 0
    runewords = []
    if plain:
        rw_kwargs = (
            {
                "cols": dec.cols,
                "ilvl": dec.ilvl,
                "throw": itemedit._throw(dec, t) if throw is None else throw,
            }
            if dec is not None
            else {}
        )
        runewords = _runewords(t, before.get("code") or "", max_s, **rw_kwargs)
    return {
        "socketed": [tooltip.clean(x) for x in before.get("socketed") or []],
        "gems": gems,
        "owned": own,
        "stacks": stacks,
        "runewords": runewords,
    }


def _stack_name(t, i: dict) -> str:
    """The name of what a stack holds: an old stack item ("El Rune (old)", r01s) holds its code's first three
    letters' item, as PD2's own conversion maps it (pd2save itemedit.stack_of)."""
    c = i["code"].strip()
    one = c[:3] if len(c) == 4 and c.endswith("s") and c[:3] in t.gems else c
    return tooltip.clean(t.item_name(one) or i.get("name") or c)


def _stack(t, i: dict) -> dict | None:
    """A rune or gem stack the owner holds, as the socket pickers offer it: a rune or gem (Gems.txt, skulls too)
    holding 2 or more (all of them can go in sockets, the last one goes in whole and the item is gone), or an
    old stack item (ItemTypes runs: "El Rune (old)", r01s-r33s; gsm: "Perfect Amethyst (old)", gpvs) holding 2
    or more, which gives all but its last one (PD2's unstack leaves a stack of one as it is). pd2save's
    itemedit.stack_of is the rule the save follows; this is what the picker lists. kind = rune or gem."""
    c, q = i["code"].strip(), i.get("quantity") or 0
    if i.get("unidentified") or q < 2 or i.get("quality") not in (None, "normal"):
        return None
    if c in t.gems:
        one, most = c, q
    elif (
        (t.is_type(c, "runs") or t.is_type(c, "gsm"))
        and c.endswith("s")
        and c[:3] in t.gems
    ):
        one, most = c[:3], q - 1
    else:
        return None
    return {
        "key": i["key"],
        "code": one,
        "name": tooltip.clean(t.item_name(one)),
        "quantity": q,
        "most": most,
        "where": i.get("where") or "",
        "kind": "rune" if t.is_type(one, "rune") else "gem",
    }


# ------------------------------------------------ a magic, rare or crafted item with chosen affixes (issue #10)
BUILD_QUALITIES = ("magic", "rare", "crafted")


def _recipe_label(r: dict) -> str:
    """'magic ring + jewel + rune 11 + perfect sapphire -> hitpower ring' -> 'Hitpower ring'."""
    out = r.get("label", "").rsplit("->", 1)[-1].strip() or f"recipe {r['id']}"
    return out[:1].upper() + out[1:] + (" (ethereal)" if r.get("ethereal") else "")


def _hidden_twins(t: Tables) -> frozenset[str]:
    """Weapon and armor bases that never drop (`spawnable` <= 0, blank counting as 0) and share their
    shown name or string key (`namestr`) with another weapon or armor base that does (`spawnable` > 0):
    in Season 14, the hidden two-handed Phase Blade (`7cr2`) and the special-unique Boneweave (`rar`)
    and Troll Belt (`rbe`). Wirt's Leg and quest weapons have no same-named dropped base, so they are
    not twins. A table set without a `spawnable` column yields none."""
    twins = t.__dict__.get("_charview_hidden_twins")
    if twins is not None:
        return twins
    spawned_names: set[str] = set()
    spawned_keys: set[str] = set()
    non_spawnable: list[tuple[str, str, str]] = []
    for code, d in t.items.items():
        if d.kind not in ("weapon", "armor"):
            continue
        row = gitems._raw_base(t, code)
        if "spawnable" not in row:
            continue
        name = tooltip.clean(t.item_name(code))
        key = d.namestr.strip()
        if num(row["spawnable"]) > 0:
            if name:
                spawned_names.add(name)
            if key:
                spawned_keys.add(key)
        else:
            non_spawnable.append((code, name, key))
    twins = t.__dict__["_charview_hidden_twins"] = frozenset(
        code
        for code, name, key in non_spawnable
        if (name and name in spawned_names) or (key and key in spawned_keys)
    )
    return twins


def hidden_twin(t: Tables, code: str) -> bool:
    """Whether `code` is a non-droppable weapon or armor base whose name (or string key) is already
    held by a droppable one."""
    c = (code or "").strip()
    return bool(c) and c in _hidden_twins(t)


def build_bases(mgr: SaveManager, query: str, quality: str) -> list[dict]:
    """The bases whose name has every word of `query` that the forge makes items of this quality from; for
    crafted, only bases some crafting recipe takes."""
    if quality not in BUILD_QUALITIES:
        raise Refused("magic, rare or crafted?")
    res = mgr.run(
        "forge_options",
        {"kind": "base", "query": query, "quality": quality, "limit": 80},
    )["results"]
    res = [b for b in res if not hidden_twin(mgr.tables, b["code"])]
    if quality == "crafted":
        res = [b for b in res if forge.craft_recipes(mgr.tables, b["code"])]
    return [{"code": b["code"], "name": b["name"]} for b in res[:14]]


def _lines(t, props, code: str, ilvl: int) -> list[str]:
    st = forge._apply(
        t, props, {}, t.item(code), t.is_type(code, "weap"), ilvl, {}, forge.Plan()
    )
    return tooltip.stat_lines(
        t,
        [
            {
                "id": k[0],
                "stat": t.stat(k[0]).name,
                "value": v,
                "param": k[1] if t.stat(k[0]).param_bits else None,
            }
            for k, v in st.items()
        ],
    )


def affix_count(t, quality: str, base: str, ilvl: int) -> tuple[int, int]:
    """How many affixes PD2 rolls on a magic, rare or crafted item of `base` at item level `ilvl`: (fewest, most)."""
    if quality == "magic":
        forced = forge.magic_forced_level(t, base)
        return (2 if forced is not None and ilvl >= forced else 1), 2
    return (
        forge.rare_affix_range(t, base, ilvl)
        if quality == "rare"
        else forge.crafted_affix_range(ilvl)
    )


def build_options(
    mgr: SaveManager, quality: str, base: str, recipe=None, ilvl=None
) -> dict:
    """What a magic, rare or crafted item of this base can have, as the game's tables and PD2's roll allow it:
    every prefix and suffix that can roll at the item level (with its perfect lines and group), how many
    affixes the item level allows and the highest item level that allows each count, the rare names, the
    automagic affixes of class bases, and for crafted the recipes that take the base with their fixed lines.
    The forge checks the finished choice again (forge_preview / forge_item)."""
    t = mgr.tables
    if quality not in BUILD_QUALITIES:
        raise Refused("magic, rare or crafted?")
    if (
        not isinstance(base, str)
        or t.item(base) is None
        or not forge.forgeable_base(t, base)
    ):
        raise Refused("which base?")
    if quality != "magic" and not forge.can_be_rare(t, base):
        raise Refused(f"{tooltip.clean(t.item_name(base))} cannot be {quality}")
    out: dict = {
        "quality": quality,
        "base": base,
        "base_name": tooltip.clean(t.item_name(base)),
    }
    top = forge.MAX_LEVEL
    if quality == "crafted":
        recs = forge.craft_recipes(t, base)
        if not recs:
            raise Refused(f"no crafting recipe takes a {out['base_name']}")
        rec = next((r for r in recs if r["id"] == recipe), recs[0])
        row = forge._cube(t)[rec["id"]]
        top = forge.craft_max_ilvl(row)
        props = [
            p
            for p in forge._cube_props(t, row, "c", rec["label"])
            if not any(f == 23 for f, _, _ in p.funcs)
        ]
        try:
            fixed = _lines(t, props, base, top)
        except forge.ForgeError:
            fixed = []
        out.update(
            recipe=rec["id"],
            recipes=[{"id": r["id"], "name": _recipe_label(r)} for r in recs],
            fixed=fixed,
        )
    lv = (
        top
        if isinstance(ilvl, bool) or not isinstance(ilvl, int)
        else max(1, min(top, ilvl))
    )
    out.update(ilvl=lv, ilvl_max=top)

    def count(at: int) -> tuple[int, int]:
        return affix_count(t, quality, base, at)

    out["count"] = list(count(lv))
    # the highest item level at which n affixes can roll (the page offers it when the choice needs another level)
    out["level_for"] = {
        n: next((L for L in range(top, 0, -1) if count(L)[0] <= n <= count(L)[1]), None)
        for n in range(1, 7 if quality != "magic" else 3)
    }
    out["each"] = 1 if quality == "magic" else 3
    aff = mgr.run(
        "forge_options",
        {"kind": "affix", "base": base, "quality": quality, "ilvl": lv, "limit": 500},
    )
    out["prefixes"], out["suffixes"] = [], []
    for a in aff["results"]:
        out["suffixes" if a["suffix"] else "prefixes"].append(
            {
                "id": a["id"],
                "name": a["name"],
                "group": a["group"],
                "lines": a["perfect_lines"],
                "level": a["level"],
            }
        )
    if quality != "magic":
        pre, suf = forge.rare_names(t, base)
        out["names"] = [
            [{"id": i, "name": tooltip.clean(t.rare_name(i))} for i in ids]
            for ids in (pre, suf)
        ]
    if t.item(base).auto_prefix:
        am = mgr.run(
            "forge_options",
            {
                "kind": "automagic",
                "base": base,
                "quality": quality,
                "ilvl": lv,
                "limit": 100,
            },
        )
        out["automagic"] = [
            {
                "id": a["id"],
                "name": a["name"],
                "group": a["group"],
                "lines": a["perfect_lines"],
            }
            for a in am["results"]
        ]
        if out["automagic"]:
            out["automagic_best"] = forge.best_automagic(
                t, [a["id"] for a in out["automagic"]]
            )
    return out


def _progress(s: dict) -> dict:
    """Quests done and waypoints on, per difficulty (the tab's Progress card), and each act's quests and
    waypoints for its per-quest and per-waypoint toggles."""
    out = {}
    for d in DIFFS:
        acts = (s.get("quests") or {}).get(d) or []
        q = [x for act in acts for x in act.get("quests") or []]
        w = (s.get("waypoints") or {}).get(d) or []
        out[d] = {
            "quests": sum(1 for x in q if x.get("done")),
            "quests_of": len(q),
            "waypoints": sum(1 for x in w if x.get("on")),
            "waypoints_of": len(w),
            "acts": [
                {
                    "act": a["act"],
                    "quests": [
                        {
                            "quest": x["quest"],
                            "name": x["name"],
                            "done": bool(x.get("done")),
                            "state": x.get("state"),
                            "waiting": x.get("pending_reward"),
                        }
                        for x in a.get("quests") or []
                    ],
                    "waypoints": [
                        {"no": x["no"], "name": x["name"], "on": bool(x.get("on"))}
                        for x in w
                        if x.get("act") == a["act"]
                    ],
                }
                for a in acts
            ],
        }
    return out


_SHEET_KEYS = (
    "name",
    "level",
    "class",
    "resistances",
    "advanced",
    "attack_rating",
    "defense",
)


def sheet(mgr: SaveManager, name: str) -> dict:
    """What the game's advanced stats page (the 8 key) shows, worked out by pd2save's sheet from the save as it
    is: the character's on weapon set I ("character") and on set II ("character_set2"), whichever the tab's I/II
    shows, and the mercenary's (the game shows that one while the mercenary panel is open)."""
    out = {}
    for who, op, args in (
        ("character", "sheet", {"weapon_set": 1}),
        ("character_set2", "sheet", {"weapon_set": 2}),
        ("mercenary", "merc_sheet", {}),
    ):
        try:
            s = mgr.run(op, {"name": name, **args})
            out[who] = {k: s[k] for k in _SHEET_KEYS if k in s}
        except Exception as e:  # the stat page must never take the tab down with it
            out[who] = {"note": str(e) or type(e).__name__}
    return out


def _counter_marks(
    mgr: SaveManager,
    hc: bool,
    name: str,
    char_items: list[dict],
    stash_items: list[dict],
    ch: Character | None = None,
) -> None:
    """Mark each item that goes onto a counter of the character's shared stash (counter: its code, counter_qty: how
    many it adds), the way pd2save's stash_put takes it: the page offers Shared counter / To counters for these.
    `ch`: the character already read, so its file is not parsed again."""
    try:
        st = mgr.load_stash(hc)[1]
        if ch is None:
            ch = mgr.load_char(name)[1]
    except (Refused, OSError):
        return
    for dicts, objs in ((char_items, ch.items.items), (stash_items, st.items.items)):
        for d in dicts:
            i = d.get("index")
            if isinstance(i, int) and 0 <= i < len(objs):
                code, qty = stash_counter_of(mgr.tables, st, objs[i])
                if code is not None:
                    d["counter"], d["counter_qty"] = code, qty


_STAT_MAX = 1023  # the most the page's attribute boxes take
_GEAR_PASSES = 16


def _worn_states(t, objs: list, worn: list) -> dict[int, str]:
    """{index in `objs`: why it gives nothing, "" when it counts} for one weapon set's worn
    items and inventory charms. The other set's hands (a choice, not a fault) and a PVP
    Charm (which counts only in the PVP areas, where a save never is) are left out."""
    at = {id(o): i for i, o in enumerate(objs)}
    out: dict[int, str] = {}
    for w in worn:
        if w.reason == sheetmod.OTHER_SET or t.is_type(w.item.code, "chap"):
            continue
        i = at.get(id(w.item))
        if i is not None:
            out[i] = "" if w.active else w.reason
    return out


def _mark_inactive(t, objs: list, evals: dict, char_items: list[dict]) -> None:
    """Mark each worn item and inventory charm the game does not count (`inactive`: why),
    as pd2save's sheet works it out. Set II's hands carry Set II's answer; a body item or
    charm whose state differs with Set II in the hands also carries `inactive_set2`, so the
    page's I / II tabs each show their own (body armour held up only by Set I's +Strength
    weapon, say)."""
    s1 = _worn_states(t, objs, evals[1][1])
    s2 = _worn_states(t, objs, evals[2][1])
    for d in char_items:
        i = d.get("index")
        if not isinstance(i, int) or not 0 <= i < len(objs):
            continue
        obj = objs[i]
        worn = obj.mode == MODE_EQUIPPED
        if worn and obj.location in sheetmod.HANDS[2]:
            if s2.get(i):
                d["inactive"] = s2[i]
            continue
        if i not in s1:
            continue
        r1 = s1[i]
        if r1:
            d["inactive"] = r1
        if not worn or obj.location in sheetmod.BODY:
            r2 = s2.get(i, r1)
            if r2 != r1:
                d["inactive_set2"] = r2 or ""


def _merc_inactive(t, merc: dict, objs: list) -> dict[int, str]:
    """{index in `objs`: why} for the mercenary's worn items it cannot use, as its sheet finds
    them (mercmod.worn_problems: the gear rules, then the game's refresh of the worn items,
    sheet.check_requirements). An item whose +Strength or +Dexterity carries its own
    requirement stays on; one taken off holds up no other. A quiver with no bow of its type in
    the other hand is off too (sheet._quiver_ok); the other hand's item counts whatever its
    own state."""
    return mercmod.worn_problems(
        t,
        merc["act"],
        merc["level"],
        merc["stats"],
        objs,
        equipped_only=True,
        bowless_quiver=True,
    )


def _str_dex_gap(t, level: int, evals: list) -> tuple[int, int, int] | None:
    """The smallest (Strength + Dexterity, Strength, Dexterity) short of one worn item that
    only those keep off (identified, not broken, level and class met, its bow beside a quiver), over
    the weapon sets' `evals` [(ctx, worn)]; None when no item is kept off by them."""
    best = None
    for ctx, worn in evals:
        for w in worn:
            if w.active or w.slot == "charm" or w.reason == sheetmod.OTHER_SET:
                continue
            it = w.item
            if sheetmod._unidentified(it) or sheetmod._broken(it):
                continue
            req = it.requirements(t, ctx.class_id)
            if req.get("level", 0) > level:
                continue
            if sheetmod._class_ok(t, ctx, it) or sheetmod._quiver_ok(t, w, worn):
                continue
            ds = max(0, req.get("str", 0) - sheetmod.total(ctx, "strength"))
            dd = max(0, req.get("dex", 0) - sheetmod.total(ctx, "dexterity"))
            if ds + dd and (best is None or (ds + dd, ds, dd) < best):
                best = (ds + dd, ds, dd)
    return best


def _least(ok, hi: int) -> int:
    """The smallest n in 0..hi with ok(n), given ok(hi); only a tried n is given back."""
    lo = 0
    while lo < hi:
        mid = (lo + hi) // 2
        if ok(mid):
            hi = mid
        else:
            lo = mid + 1
    return hi


def _gear_stats(t, ch: Character, evals: dict) -> dict | None:
    """The fewest stat points in Strength and Dexterity that put on every worn item those
    keep off, or None (no points to spend, nothing to put on, an attribute past 1023,
    still short after every pass, or more than the points there are). The item that needs
    least goes first, so its own +Strength or +Dexterity counts for the next: worked out
    on a copy of the character, pass after pass, with the sheet's own requirement check;
    then each of the two is brought down while every item still goes on (a later item's
    +Strength can cover an earlier Strength step), and only that total is held against
    the points to spend. `evals`: {weapon set: (ctx, worn)} as the character is."""
    statpts = int(ch.get_stat("statpts"))
    if statpts <= 0:
        return None
    sets = [1]
    set2 = sheetmod.HANDS[2]
    if any(o.mode == MODE_EQUIPPED and o.location in set2 for o in ch.items.items):
        sets.append(2)
    gap = _str_dex_gap(t, ch.level, [evals[ws] for ws in sets])
    if gap is None:
        return None
    base_str, base_dex = int(ch.get_stat("strength")), int(ch.get_stat("dexterity"))
    probe = Character.parse(ch.to_bytes(), t)

    def short(s: int, d: int) -> tuple[int, int, int] | None:
        probe.set_stat("strength", base_str + s)
        probe.set_stat("dexterity", base_dex + d)
        objs = probe.items.items
        ev = [sheetmod._eval_worn_reqs(probe, t, objs, ws) for ws in sets]
        return _str_dex_gap(t, probe.level, ev)

    add_str = add_dex = 0
    for _ in range(_GEAR_PASSES):
        add_str += gap[1]
        add_dex += gap[2]
        if base_str + add_str > _STAT_MAX or base_dex + add_dex > _STAT_MAX:
            return None
        gap = short(add_str, add_dex)
        if gap is None:
            break
    else:
        return None  # still short after every pass
    add_str = _least(lambda n: short(n, add_dex) is None, add_str)
    add_dex = _least(lambda n: short(add_str, n) is None, add_dex)
    if add_str + add_dex > statpts:
        return None
    return {
        "spend_str": add_str,
        "spend_dex": add_dex,
        "strength": base_str + add_str,
        "dexterity": base_dex + add_dex,
        "statpts": statpts - add_str - add_dex,
    }


def _gear_marks(mgr: SaveManager, ch: Character, merc: dict, out: dict) -> None:
    """The worn items, inventory charms and mercenary gear the game does not count, marked
    on the page's items, and the stat points that would put the character's on
    (`gear_stats`). Worked out from the save as it is; never takes the tab down."""
    t = mgr.tables
    objs = ch.items.items
    try:
        with sheetmod.items_kept():  # the copy's passes change no item, only Str/Dex
            evals = {ws: sheetmod._eval_worn_reqs(ch, t, objs, ws) for ws in (1, 2)}
            _mark_inactive(t, objs, evals, out["items"])
            gs = _gear_stats(t, ch, evals)
        if gs:
            out["gear_stats"] = gs
    except Exception:  # a help only: a sheet that cannot be worked out shows none
        pass
    m_objs = ch.merc_items.items if ch.merc_items else []
    if not (merc.get("present") and m_objs and merc.get("stats")):
        return
    try:
        off = _merc_inactive(t, merc, m_objs)
    except Exception:  # as above
        return
    for d in out["mercenary"].get("items") or []:
        i = d.get("index")
        if isinstance(i, int) and i in off:
            d["inactive"] = off[i]


def view(mgr: SaveManager, name: str, stats: bool = False) -> dict:
    """Everything the Character tab draws for one character, and the shared stash of its mode. `stats`: with the
    advanced stats page's numbers (asked for while that window is open)."""
    s = mgr.run("show", {"name": name, "section": "all"})
    sm = s["summary"]
    hc = bool(sm.get("hardcore"))
    try:
        st = mgr.run("stash", {"hardcore": hc})
        stash = {
            "owner": HC_SHARED if hc else "shared",
            "items": st["items"],
            "tabs": st.get("tabs"),
            "grid": (st.get("grids") or {}).get("shared"),
            "gold": (st.get("summary") or {}).get("gold"),
            "writable": (st.get("summary") or {}).get("writable", True),
        }
        stash["counters"] = _counters(
            mgr, hc
        )  # empty when the stash's format is not mapped
    except (Refused, OSError, ValueError) as e:
        sf = HC_STASH_FILE if hc else STASH_FILE
        stash = {
            "owner": HC_SHARED if hc else "shared",
            "items": [],
            "note": str(e),
            "present": (mgr.save_dir / sf).is_file(),
        }
        if not stash[
            "present"
        ]:  # gone from the Save folder: its Backups can put a copy back
            stash["backed_up"] = mgr.has_backups(sf)
            if stash["backed_up"]:
                kind = "hardcore shared stash" if hc else "shared stash"
                stash["note"] = (
                    f"No {kind} file in the Save folder. BISburg kept copies of it: Backups, then "
                    f"{kind.capitalize()}, puts one back."
                )
    merc = s.get("mercenary") or {}
    out = {
        "name": sm["name"],
        "summary": sm,
        "stats": s.get("stats") or {},
        "skills": s.get("skills") or [],
        "tabs": (s.get("skill_tree") or {}).get("tabs") or [],
        "items": s.get("items") or [],
        "grids": s.get("grids") or {},
        "equip_layout": s.get("equip_layout"),
        "belt_boxes": s.get("belt_boxes"),
        "mercenary": {k: merc[k] for k in _MERC_KEYS if k in merc},
        "stash": stash,
        "progress": _progress(s),
        "base": class_base(mgr, sm["name"]),
    }
    # the inventory's charms: with the worn items and the mercenary's, what Perfect rolls and Min-max gear change
    out["charms"] = sum(
        1
        for i in out["items"]
        if i.get("mode") == MODE_STORED
        and i.get("page") == PAGE_INVENTORY
        and mgr.tables.is_type(str(i.get("code") or ""), "char")
    )
    try:
        ch = mgr.load_char(sm["name"])[1]
    except (Refused, OSError):
        ch = None
    # the weapon set in use when it was saved: the tab's I/II opens on it
    out["weapon_set"] = 2 if ch is not None and sheetmod._active_set(ch) == 1 else 1
    if ch is not None:
        _gear_marks(mgr, ch, merc, out)
    if stash.get("writable") and stash.get("counters"):
        _counter_marks(mgr, hc, sm["name"], out["items"], stash["items"], ch)
    if s.get("corpse"):  # what it wore when it died, still lying on its corpse
        lying = s["corpse"]["items"]
        out["corpse"] = {"count": len(lying), "names": [_name(i) for i in lying[:12]]}
    if stats:
        out["sheet"] = sheet(mgr, sm["name"])
    return out
