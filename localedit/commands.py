"""The commands the small model may write, and nothing else (D-owner-2026-12-04-localedit.2).

The model's reply is forced into `SCHEMA` by llama.cpp's grammar (response_format json_schema), so it is always
one JSON object of known commands with fields in range. Names stay the player's words: `item`, `base`, `skill`
and `character` are matched by code (`catalog.py`), never by the model. `ask` is the model's way out when a
request is unclear or is not an edit it can make.
"""

from __future__ import annotations

DIFFS = ["normal", "nightmare", "hell"]
UNLOCK = ["nightmare", "hell", "all"]   # "all" = every difficulty finished (pd2save's "done")
WHERE = ["inventory", "stash", "cube", "shared stash"]
SLOTS = ["head", "neck", "torso", "right hand", "left hand", "right ring", "left ring", "belt", "feet", "gloves",
         "weapon swap"]   # weapon swap = weapon set II (the switch key), either hand
CLASSES = ["Amazon", "Sorceress", "Necromancer", "Paladin", "Barbarian", "Druid", "Assassin"]

_CHAR = {"type": "string", "maxLength": 40}
_STAT = {"type": "integer", "minimum": 0, "maximum": 1023}
_NAME = {"type": "string", "minLength": 1, "maxLength": 60}
_WORDS = {"type": "string", "minLength": 1, "maxLength": 60}   # a stat or a corruption in the player's words
ROLLS = ["perfect", "random", "low"]
# "max sockets": as many as the item can have. Set by the app's own reading of the request (ground.py), never by
# the model: its grammar knows sockets only as a number, and how many an item can have is the tables' to say.
MAX_SOCKETS = "max"
# "max gold": as much as the game lets a character carry, or its stash hold. Set by the app's own reading too;
# the resolver knows the limits.
MAX_GOLD = "max"
# A give's count: up to 9999, the most one shared-stash counter holds (runes, gems, keys go there); an item
# without a counter is made as items, at most HAND_MAX at a time.
GIVE_MAX = 9999
HAND_MAX = 40
REST_POINTS = "rest"   # an attribute's value written by the app: every stat point still to spend goes into it


def _cmd(do: str, props: dict, required: tuple = ()) -> dict:
    return {"type": "object", "properties": {"do": {"const": do}, "character": _CHAR, **props},
            "required": ["do", *required], "additionalProperties": False}


# stats with a number each: an edit's changes, or the rolls chosen for a new item
_SET = {"type": "array", "maxItems": 8, "items": {
    "type": "object", "properties": {"stat": _WORDS, "value": {"type": "integer", "minimum": -999, "maximum": 99999}},
    "required": ["stat", "value"], "additionalProperties": False}}

COMMANDS: dict[str, dict] = {
    "level": _cmd("level", {"level": {"type": "integer", "minimum": 1, "maximum": 99}}, ("level",)),
    "stats": _cmd("stats", {
        "strength": _STAT, "dexterity": _STAT, "vitality": _STAT, "energy": _STAT,
        "stat_points": _STAT, "skill_points": {"type": "integer", "minimum": 0, "maximum": 255},
        "add": {"type": "boolean"}, "lower": {"type": "boolean"}}),
    # the game's respec: spent points come back to spend again
    "respec": _cmd("respec", {"what": {"enum": ["skills", "stats", "both"]}}, ("what",)),
    "skills": _cmd("skills", {
        "skills": {"type": "array", "maxItems": 30, "items": {
            "type": "object", "properties": {"skill": _NAME, "points": {"type": "integer", "minimum": 0, "maximum": 99}},
            "required": ["skill", "points"], "additionalProperties": False}},
        "all_to": {"type": "integer", "minimum": 0, "maximum": 99},
        # one skill tree in the player's words ("cold", "lightning skills"): every skill on it gets the points
        "tree": {"type": "object", "properties": {"tree": _NAME, "points": {"type": "integer", "minimum": 0, "maximum": 99}},
                 "required": ["tree", "points"], "additionalProperties": False},
        # "+5 to blizzard": the points go on top of what the skills have; "take 3 out of blizzard": they come off
        "add": {"type": "boolean"}, "lower": {"type": "boolean"}}),
    "gold": _cmd("gold", {"gold": {"type": "integer", "minimum": 0, "maximum": 2_000_000_000},
                          "stash_gold": {"type": "integer", "minimum": 0, "maximum": 2_000_000_000},
                          # "1m more gold": on top of what is there; "remove 1m gold": off it
                          "add": {"type": "boolean"}, "lower": {"type": "boolean"}}),
    "unlock": _cmd("unlock", {"difficulty": {"enum": UNLOCK}}, ("difficulty",)),
    # one act's quests, or one quest by its name in the player's words ("den of evil", "radament")
    "quests": _cmd("quests", {"difficulty": {"enum": DIFFS + ["all"]}, "done": {"type": "boolean"},
                              "act": {"type": "integer", "minimum": 1, "maximum": 5}, "quest": _NAME},
                   ("difficulty", "done")),
    # one waypoint by its area's name in the player's words ("durance", "arcane sanctuary")
    "waypoints": _cmd("waypoints", {"difficulty": {"enum": DIFFS + ["all"]}, "on": {"type": "boolean"},
                                    "waypoint": _NAME}, ("difficulty", "on")),
    "give": _cmd("give", {"item": _NAME, "base": _NAME, "count": {"type": "integer", "minimum": 1, "maximum": GIVE_MAX},
                          "where": {"enum": WHERE}, "sockets": {"type": "integer", "minimum": 0, "maximum": 6},
                          "ethereal": {"type": "boolean"}, "rolls": {"enum": ROLLS}, "corrupt": _WORDS,
                          "class": {"enum": CLASSES}}, ("item",)),   # a Hellfire Torch's class ("a sorc torch")
    "equip": _cmd("equip", {"item": _NAME, "base": _NAME, "merc": {"type": "boolean"}, "slot": {"enum": SLOTS},
                            "sockets": {"type": "integer", "minimum": 0, "maximum": 6},
                            "ethereal": {"type": "boolean"}, "rolls": {"enum": ROLLS}, "corrupt": _WORDS,
                            "class": {"enum": CLASSES}}, ("item",)),
    "remove": _cmd("remove", {"item": _NAME}, ("item",)),
    # an item the character already has: corrupt it (a slam), or change what it rolled
    "corrupt": _cmd("corrupt", {"item": _NAME, "outcome": _WORDS}, ("item",)),
    "edit": _cmd("edit", {"item": _NAME, "set": _SET,
        "rolls": {"enum": ROLLS}, "sockets": {"type": "integer", "minimum": 0, "maximum": 6},
        "ethereal": {"type": "boolean"},
        # what goes in its empty sockets: gems, runes or jewels in the player's words, one name per socket
        "fill": {"type": "array", "minItems": 1, "maxItems": 6, "items": _NAME}}, ("item",)),
    # a magic or rare item with the affixes the player names ("rare amulet with +2 skills and 20 strength"): the
    # app's own code reads a request that is only that (affixes.spot); inside a longer one the model writes it.
    # Each affix stays in the player's words and is matched to the tables' lines by code (Resolver._c_forge).
    "forge": _cmd("forge", {"quality": {"enum": ["magic", "rare"]}, "base": _NAME,
                            "affixes": {"type": "array", "minItems": 1, "maxItems": 8, "items": _NAME},
                            "where": {"enum": WHERE}}, ("quality", "base", "affixes")),
    # a copy of an item the character already has ("duplicate my shako"), into its inventory or `where`
    "copy": _cmd("copy", {"item": _NAME, "count": {"type": "integer", "minimum": 1, "maximum": 10},
                          "where": {"enum": WHERE}}, ("item",)),
    "merc": _cmd("merc", {"level": {"type": "integer", "minimum": 1, "maximum": 98}, "revive": {"type": "boolean"}}),
    "minmax": _cmd("minmax", {"merc": {"type": "boolean"}}),
    "new_character": {"type": "object", "properties": {
        "do": {"const": "new_character"}, "name": {"type": "string", "minLength": 2, "maxLength": 15},
        "class": {"enum": CLASSES}, "level": {"type": "integer", "minimum": 1, "maximum": 99}},
        "required": ["do", "name", "class"], "additionalProperties": False},
    "ask": {"type": "object", "properties": {"do": {"const": "ask"}, "question": {"type": "string", "maxLength": 300}},
            "required": ["do", "question"], "additionalProperties": False},
}

# Built only by the app's own code (the import box, and the chat's own reading of "import <name or link>"), never
# by the model: a character name or a link is not for it to spell. Not in SCHEMA, so the grammar cannot write it.
# "move": an item the character has, taken off or put in another of its places ("unequip my helm", "move my
# amulet to the stash"). The model knows only "remove", which deletes: the app's own reading of the request
# writes this one.
PAGE_COMMANDS: dict[str, dict] = {
    "move": {"type": "object", "properties": {
        "do": {"const": "move"}, "character": _CHAR, "item": _NAME, "where": {"enum": WHERE},
        "to": _CHAR},   # another character it goes to ("give my torch to my barb"), into that one's `where`
        "required": ["do", "item", "where"], "additionalProperties": False},
    "import": {"type": "object", "properties": {
        "do": {"const": "import"}, "from": {"type": "string", "minLength": 2, "maxLength": 300},
        "name": {"type": "string", "minLength": 2, "maxLength": 15},
        "difficulty": {"enum": ["normal", "nightmare", "hell", "done"]}},
        "required": ["do", "from"], "additionalProperties": False},
}

# Fields only the app's own "Which one?" buttons put in a command, never the model (not in SCHEMA): a new unique,
# set item or runeword's rolls the request chose ("a hellfire with 20 all res"), read from the player's words
# when the question was raised, as the click does not send those words again.
PICK_FIELDS: dict[str, dict] = {"give": {"set": _SET}, "equip": {"set": _SET},
                               "new_character": {"hardcore": {"type": "boolean"}}}

SCHEMA: dict = {
    "type": "object",
    "properties": {"commands": {"type": "array", "minItems": 1, "maxItems": 12,
                                "items": {"anyOf": list(COMMANDS.values())}}},
    "required": ["commands"],
    "additionalProperties": False,
}


def check(cmd: dict) -> str | None:
    """None if `cmd` fits its command's schema (what the grammar already forces; this catches a server that
    ignored it, and the eval's hand-written expectations); else what is wrong."""
    if not isinstance(cmd, dict) or (cmd.get("do") not in COMMANDS and cmd.get("do") not in PAGE_COMMANDS):
        return f"unknown command {cmd.get('do') if isinstance(cmd, dict) else cmd!r}"
    sch = COMMANDS.get(cmd["do"]) or PAGE_COMMANDS[cmd["do"]]
    props = {**sch["properties"], **PICK_FIELDS.get(cmd["do"], {})}
    for k in sch["required"]:
        if k not in cmd:
            return f"{cmd['do']}: {k} missing"
    for k, v in cmd.items():
        if k not in props:
            return f"{cmd['do']}: unknown field {k}"
        p = props[k]
        if "enum" in p and v not in p["enum"]:
            return f"{cmd['do']}: {k} must be one of {', '.join(map(str, p['enum']))}"
        t = p.get("type")
        if (k == "sockets" and v == MAX_SOCKETS) or (k in ("gold", "stash_gold") and v == MAX_GOLD) \
                or (k in ("strength", "dexterity", "vitality", "energy") and v == REST_POINTS):
            continue
        if t == "integer" and (isinstance(v, bool) or not isinstance(v, int)
                               or not p.get("minimum", v) <= v <= p.get("maximum", v)):
            return f"{cmd['do']}: {k} out of range"
        if t == "boolean" and not isinstance(v, bool):
            return f"{cmd['do']}: {k} must be true or false"
        if t == "string" and not isinstance(v, str):
            return f"{cmd['do']}: {k} must be text"
        if k == "fill" and (not isinstance(v, list) or not 1 <= len(v) <= p["maxItems"]
                            or not all(isinstance(x, str) and x.strip() for x in v)):
            return f"{cmd['do']}: fill must be a list of 1 to {p['maxItems']} names"
        if k == "affixes" and (not isinstance(v, list) or not 1 <= len(v) <= p["maxItems"]
                               or not all(isinstance(x, str) and x.strip() and len(x) <= 60 for x in v)):
            return f"{cmd['do']}: affixes must be a list of 1 to {p['maxItems']} affixes"
        if k == "set" and (not isinstance(v, list) or len(v) > p["maxItems"] or not all(
                isinstance(x, dict) and set(x) == {"stat", "value"} and isinstance(x["stat"], str) and x["stat"].strip()
                and isinstance(x["value"], int) and not isinstance(x["value"], bool) for x in v)):
            return f"{cmd['do']}: set must be a list of up to {p['maxItems']} stats with a number each"
    return None
