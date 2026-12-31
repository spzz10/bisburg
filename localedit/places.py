"""The words of a chat request for where an item is and where it goes, and for moving it: the one grammar
`ground` and `resolve` read them with. Pure text. It reads a lower-cased request and a `catalog.fold`ed one (no
apostrophes or punctuation) alike.
"""

from __future__ import annotations

import re
from typing import NamedTuple

# a place as the player says it: its canonical name
PLACES = {
    "shared stash": "shared stash",
    "stash": "stash",
    "inventory": "inventory",
    "inv": "inventory",
    "bag": "inventory",
    "bags": "inventory",
    "backpack": "inventory",
    "cube": "cube",
}
_PLACE = "(?:" + "|".join(p.replace(" ", r"\s+") for p in PLACES) + ")"
_OWNERS = ("my", "his", "her", "their")
OWNER = f"(?:{'|'.join(_OWNERS)})"  # "my shako" is one the character has, "the shako" may not be
_DET = f"(?:the|{'|'.join(_OWNERS)})"
_SOURCE = r"(?:in|from|out\s+of|inside)"
_DEST = r"(?:in|into|to|inside)"

# "move lore to my stash": moving is never making, with or without a "my"; "put a shako in my stash" makes one
_MOVE_ONLY = ("move", "transfer", "relocate", "shift")
_PUT = (
    *("put", "store", "stash", "place", "send", "keep", "stick", "throw", "toss"),
    *("drop", "dump"),
)
VERB = f"(?:{'|'.join((*_MOVE_ONLY, *_PUT))})"

# an item named by where it is: "the shako in my stash", "the insight from the shared stash"
OWNED_PLACE = re.compile(rf"\b{_SOURCE}\s+{_DET}\s+(?P<p>{_PLACE})\b")
# where a move puts the item: "to my stash", "in the cube", "into shared stash"
DEST_PLACE = rf"{_DEST}\s+(?:{_DET}\s+)?(?P<p>{_PLACE})"

# an item of the character's, moved: "move my amulet to my stash", "move lore to my stash"
_OWNED_MOVES = (
    re.compile(
        rf"\b(?:move|transfer|{'|'.join(_PUT)})\s+{OWNER}\s+(?P<x>.+?)\s+(?P<to>{DEST_PLACE})$"
    ),
    re.compile(
        rf"\b(?:{'|'.join(_MOVE_ONLY)})\s+(?:{_DET}\s+)?(?P<x>.+?)\s+(?P<to>{DEST_PLACE})$"
    ),
)
# any item put anywhere, by the last such verb of the text; after one of these words "stash" is the place
_NOT_VERB = "".join(
    rf"(?<!\b{w}\s)"
    for w in ("the", "shared", *_OWNERS, "a", "of", "in", "into", "inside", "from")
)
_ANY_MOVE = re.compile(
    rf"^(?:.*\s)?{_NOT_VERB}(?P<v>{VERB})\s+(?:(?:{_DET}|an?)\s+)?(?P<x>.+?)\s+(?P<to>{DEST_PLACE})$"
)
# "put the shako in my stash in the cube": one the character has too, as only such an item is somewhere already
_THE_MOVE = re.compile(
    rf"^(?:.*\s)?{_NOT_VERB}(?:{'|'.join(_PUT)})\s+the\s+(?P<x>.+?)\s+(?P<to>{DEST_PLACE})$"
)
# "put my shako", "move the shako", "put it": surely an item the character has, going somewhere. "drop the shako in
# the shared stash" may be about the one lying there
_SURE = re.compile(rf"(?:{'|'.join(_MOVE_ONLY)})\s|{VERB}\s+(?:{OWNER}|it|them)\s")
_FROM = re.compile(
    rf"^(?P<x>.+?)\s+{_SOURCE}\s+(?:{_DET}\s+)?(?P<p>{_PLACE})$"
)  # "shako in my stash"
# not one item or a list of them: it goes in or on something else ("ber in the shako"), or another clause starts
# ("torch and make the shako"; a folded request has no comma to tell)
_MORE = re.compile(
    r"\b(?:in|into|inside|to|on|onto|from|then|also|but"
    r"|make|give|get|add|edit|corrupt|copy|duplicate|dupe|clone|delete|remove|destroy|equip|unequip|wear|take"
    r"|reroll|upgrade|change|turn|insert|replace|swap|create|spawn|use|fix|repair)\b"
    r"|(?<!\band)(?<!\bof)(?<!\ball)(?<!\bboth)\s(?:the|an?)\s"
)
_TO_PLACE = re.compile(rf"\b{DEST_PLACE}\b")

# a worn item taken off: "unequip my helm", "take off my boots and put them in the cube", "take the lore off"
_OFF_DET = rf"(?:(?:{OWNER}|the|that|this|these|those|both|all)\s+)*"
_NEXT = r"(?:\s*,\s*(?:(?:and|then)\s+)*|\s+(?:and|then)\s+(?:then\s+)?)"
# "and boots" is one more item, "and give me a shako" another clause
_CLAUSE = (
    rf"(?:{VERB}|make|give|gimme|get|add|edit|corrupt|copy|duplicate|dupe|clone|delete|remove|destroy|trash|equip"
    r"|unequip|un-equip|wear|take|taking|reroll|upgrade|change|turn|insert|replace|swap|create|spawn|use|fix|repair"
    r"|level|lvl|set|max|minmax|respec|reset|unlock|complete|finish|leave|i|then)\b"
)
_OFF_TO = (
    rf"(?:{_NEXT}(?:(?:{VERB}|leave)\s+(?:it|them)\s+{DEST_PLACE}|(?P<s>stash)\s+(?:it|them))\b)?"
    r"(?:\s+for\s+me\b)?"
)
_OFF_FORMS = (
    re.compile(
        rf"\b(?:unequip|un-equip|tak(?:e|ing)\s+off|remove\s+and\s+keep)\s+{_OFF_DET}(?P<x>\S.*?)"
        rf"(?:\s+for\s+me)?{_OFF_TO}(?=$|[.;!?](?:\s|$)|\s+then\b|{_NEXT}{_CLAUSE})"
    ),
    re.compile(
        rf"\btak(?:e|ing)\s+{_OFF_DET}(?P<x>(?!\s)(?:(?!\b(?:take|taking|off)\b).)+?)\s+off"
        rf"(?:\s+for\s+me|\s+(?:of\s+)?(?:{OWNER}|the)\s+(?P<of>[\w']+(?:\s+(?!(?:and|then)\b)[\w']+)?))?"
        rf"{_OFF_TO}(?=$|[.;!?](?:\s|$)|\s+(?:and|then)\b|\s*,)"
    ),
)
# an item taken out of one of the character's places: "take the lore out of my stash and put it in the cube", "take
# my lore from my stash to my inventory". "get the lore from my stash" is not one.
_OUT_X = (
    r"(?:(?:the|that|this|" + "|".join(_OWNERS) + r")\s+)?"
    r"(?P<x>(?!\s)(?:(?!\b(?:take|taking|get|pull|grab|out\s+of|off)\b).)+?)"
)
_TAKE_OUT = re.compile(
    rf"\b(?:(?:take|taking|pull|grab)\s+{_OUT_X}\s+(?:out\s+of|from)"
    rf"|get\s+{_OUT_X.replace('<x>', '<gx>')}\s+out\s+of)"
    rf"\s+(?:{_DET}\s+)?(?P<src>{_PLACE})\b"
    rf"(?:\s+(?:to|into)\s+(?:{_DET}\s+)?(?P<to>{_PLACE})\b|{_OFF_TO})"
)
_NOT_TAKEN_OUT = re.compile(
    r"\d|^an?\s|^rid\s+of\b|\b(?:gold|points?|skills?|stats?|levels?|then)\b"
)
# where a worn item is: "off my head", "off my merc", not "the ethereal off my lore"
_WEARER = re.compile(
    r"\b(?:heads?|hands?|fingers?|neck|feet|foot|waist|body|chest|char|character|merc|mercenary|hireling)$"
)
_NOT_ITEMS = re.compile(r"\b(?:gold|points?|skills?|stats?|then)\b")
_NOT_WORN = re.compile(
    r"\d|\b(?:levels?|sockets?)\b|^(?:an?|some)\s|^(?:it|them|the|this|that|these|those|both|all)$"
)
# a request to take something off, also one read_take_offs finds no item in ("take off my 4os monarch")
_TAKES_OFF = re.compile(
    r"\b(?:unequip\w*|un-equip\w*|tak(?:e|ing)\s+off)\b|\btake\s+(?:my|his|her)\s+.+\s+off\b"
)
# what follows the place an item is in: "the shako in the shared stash to my inventory", "... on my merc", "... away"
_ONWARD = re.compile(
    r"\s+(?:(?:over|back)\s+)?(?:in|into|inside|to|on|onto|away|out)\b"
)


class Move(NamedTuple):
    item: str  # without the words for its source
    source: str | None  # where the request says the item is
    dest: str
    said: str  # the item with the words for its source, as written
    at: int  # where the words for the destination start
    sure: bool  # the words alone say it is a move of an item the character has
    more: bool = False  # a take-out only: the request goes on after it


class TakeOff(NamedTuple):
    item: str
    dest: str
    more: bool  # the request goes on after it, or names an item it comes off ("the jah off my lore")


def place_named(words: str) -> str:
    """The canonical name of a place the patterns here matched."""
    return PLACES[" ".join(words.split())]


def split_source(text: str) -> tuple[str, str | None]:
    """An item's text without the words for where it lies, and that place: "shako in my stash" is ("shako",
    "stash"). (text, None) when it does not end in such words, or when more than one item's name is left ("ber in
    the shako in my stash")."""
    m = _FROM.match(text.lower())
    if not m or _MORE.search(m.group("x")):
        return text, None
    return text[: m.end("x")], place_named(m.group("p"))


def read_move(text: str, owned: bool = False) -> Move | None:
    """The move clause `text` ends with: "put my shako in my stash". With `owned`, only one that is surely about
    an item the character has: "put my ..." or "move ...", not "put a ...", and "put the ..." only when it names
    the item's place too."""
    for rx in (*_OWNED_MOVES, _THE_MOVE) if owned else (_ANY_MOVE,):
        m = rx.search(text)
        if m:
            said = m.group("x").strip()
            src = _FROM.match(said)
            if rx is _THE_MOVE and not (src and not _MORE.search(src.group("x"))):
                continue
            return Move(
                src.group("x") if src else said,
                place_named(src.group("p")) if src else None,
                place_named(m.group("p")),
                said,
                m.start("to"),
                owned
                or _SURE.match(text, m.start("v")) is not None
                or re.match(r"(?:into|to)\b", m.group("to")) is not None,
            )
    return None


def read_take_outs(text: str) -> list[Move]:
    """Every clause of `text` that takes an item out of a place, in order: "take the lore out of my stash". It goes
    to the inventory when the clause names no other place. `at` is where the words for its source end."""
    out = []
    for m in _TAKE_OUT.finditer(text):
        g = "x" if m.group("x") else "gx"
        x = m.group(g)
        if len(x.split()) > 5 or _NOT_TAKEN_OUT.search(x) or _MORE.search(x):
            continue
        to = "stash" if m.group("s") else m.group("to") or m.group("p") or "inventory"
        at = m.end("src")
        out.append(
            Move(
                x,
                place_named(m.group("src")),
                place_named(to),
                text[m.start(g) : at],
                at,
                True,
                m.end() < len(text),
            )
        )
    return out


def read_moves(text: str) -> list[Move]:
    """Every move clause of `text` about one item or a list of them, in order, those that take it out of a place
    too."""
    out = []
    for m in _TO_PLACE.finditer(text):
        mv = None if _ONWARD.match(text, m.end()) else read_move(text[: m.end()])
        if mv and mv.at == m.start() and not _MORE.search(mv.item):
            out.append(mv)
    return sorted(out + read_take_outs(text), key=lambda mv: mv.at)


def is_destination(text: str, start: int, end: int, moving: bool = False) -> bool:
    """Is the place phrase text[start:end] where a move puts its item ("put my shako in the shared stash"), and
    not where the item is ("put a ber in the shako in the shared stash", "move the shako in the shared stash to
    my inventory"). Not said of a move that names its source too ("put the shako in my stash in the shared
    stash"): the copy there is found by that source (read_moves), and another one must not go in its place.
    "drop the shako in the shared stash" can mean either: a destination only with `moving`, for a command that is
    a move."""
    mv = read_move(text[:end])
    return (
        mv is not None
        and mv.at == start
        and mv.source is None
        and (mv.sure or moving)
        and not _MORE.search(mv.item)
        and not _ONWARD.match(text, end)
    )


def names_items(x: str) -> bool:
    """Can the text a move clause has for its item be one, or a list of them?"""
    return (
        bool(x)
        and len(x.split()) <= (9 if re.search(r",|\band\b", x) else 5)
        and not _NOT_ITEMS.search(x)
    )


def read_take_offs(text: str) -> list[TakeOff]:
    """Every clause of `text` that takes a worn item off, in order: "take the lore off", "unequip my helm and put
    it in my stash". An item goes to the inventory when the clause names no place."""
    found = []
    for rx in _OFF_FORMS:
        for m in rx.finditer(text):
            x = m.group("x").strip()
            if not names_items(x) or _NOT_WORN.search(x):
                continue
            dest = "stash" if m.group("s") else place_named(m.group("p") or "inventory")
            of = m.groupdict().get("of")
            more = m.end() < len(text) or bool(of and not _WEARER.search(of))
            found.append((m.start(), TakeOff(x, dest, more)))
    return [t for _, t in sorted(found)]


def read_take_off(text: str) -> tuple[str, str] | None:
    """(the item, the place it goes to) of the first clause that takes a worn item off."""
    offs = read_take_offs(text)
    return (offs[0].item, offs[0].dest) if offs else None


def takes_off(text: str) -> bool:
    """Does `text` ask to take something off, whether or not its item can be read?"""
    return _TAKES_OFF.search(text) is not None
