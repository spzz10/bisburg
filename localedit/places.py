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


def read_moves(text: str) -> list[Move]:
    """Every move clause of `text` about one item or a list of them, in order."""
    out = []
    for m in _TO_PLACE.finditer(text):
        mv = None if _ONWARD.match(text, m.end()) else read_move(text[: m.end()])
        if mv and mv.at == m.start() and not _MORE.search(mv.item):
            out.append(mv)
    return out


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
