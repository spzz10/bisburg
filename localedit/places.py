"""The words of a chat request for where an item is and where it goes, and for moving it: the one grammar
`ground` and `resolve` read them with. Pure text. It reads a lower-cased request and a `catalog.fold`ed one (no
apostrophes or punctuation) alike.
"""

from __future__ import annotations

import re
from collections.abc import Callable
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
# one more item of the move before it: "move my amulet to my stash and my boots to the cube" (a folded request has no
# comma), unless a verb starts another clause in it
_MOVE_ON = re.compile(rf"(?:{_NEXT}|\s+){_DET}\s+(?P<x>\S.*?)\s+")
_NEXT_CLAUSE = re.compile(rf"{_NEXT}{_CLAUSE}")
# "stash my torch and anni": to the stash. A clause of its own, up to the next one
_STASH_IT = re.compile(
    rf"(?:^|[.;!?]\s+|{_NEXT})(?:(?:please|pls)\s+)?stash\s+{OWNER}\s+(?P<x>\S.*?)"
    rf"(?=$|[.;!?](?:\s|$)|\s+then\b|{_NEXT}{_CLAUSE})"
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

# a part or a property taken from an item, which itself stays: "remove the runes from my lore", "unsocket my lore"
_PART_VERB = (
    r"(?:remov(?:e|ing)|delet(?:e|ing)|destroy(?:ing)?|clear(?:ing)?|empty(?:ing)?|strip(?:ping)?|trash|erase"
    r"|tak(?:e|ing)|pull(?:ing)?|get(?:ting)?\s+rid\s+of)"
)
_PART_START = re.compile(rf"\b{_PART_VERB}\s+(?:(?:out|off|away)\s+)?")
_PART_FROM = re.compile(
    r"\s+(?P<p>from|off(?:\s+of)?|out(?:\s+of)?|of|inside|in|on)\s+"
)
_PART_DET = re.compile(
    rf"(?:(?:{_DET}|its|this|that|these|those|any|all|both|every|each|an?|one|two|three|four|five|six|\d+|of)\s+)+"
)
# between a thing and where it is: "the runes that are in", "the ber i put in"
_RELATIVE = re.compile(
    r"(?:\s+(?:that|thats|that's|which|are|is|were|was|i|i've|ive|have|had|got|put|socketed|currently|now|still))+$"
)
# where the clause ends: another change, or words after the item
_PART_END = re.compile(
    rf"[.;!?](?:\s|$)|{_NEXT}(?={_CLAUSE}|{_PART_VERB}\b|un-?(?:socket|corrupt)|put\b)"
    rf"|\s+(?={_PART_VERB}\s|un-?(?:socket|corrupt))"
    r"|\s+(?:but|please|pls|thanks|so|because|without|instead|then|for\s+me)\b"
)
_ETHEREAL = re.compile(r"(?:eth|ethereal|ethereality|ethereal\s+(?:state|property))")
_CORRUPTION = re.compile(r"corrupt(?:ions?|ed)(?:\s+(?:stats?|mods?|bonus|outcome))?")
_NAME = re.compile(
    r"(?:(?:personali[sz]ed|custom|character|player)\s+)?name|personali[sz]ation"
)
_SOCKETS = re.compile(r"(?:(?:open|empty|extra)\s+)?sockets?")
_FILLERS = re.compile(
    r"(?:[\w'-]+\s+){0,2}(?:runes?|gems?|jewels?|fillers?)(?:\s+of\s+\w+)?"
)
_LISTED = re.compile(r"\s*(?:,|&|\+|\band\b)\s*")
_UNSOCKET = re.compile(r"\bun-?(?P<v>socket|corrupt)(?:ing)?\s+")
_NOT_ETHEREAL = re.compile(
    rf"\b(?:make|making|turn)\s+(?:{_DET}\s+)?(?P<x>(?!(?:me|an?|{_DET})\b)(?:(?!\b(?:make|and|then)\b).)+?)\s+"
    r"(?:not\s+(?:be\s+)?|no\s+longer\s+(?:be\s+)?|non(?:\s+|-)?|un-?)(?P<p>eth(?:ereal)?|corrupted)\b"
)
# a place or a character the things lie with, not an item they are part of: "the ber in my cube", "off my sorc"
_HOLDER = re.compile(
    rf"(?:personal\s+|private\s+)?(?:{_PLACE}|tab|page|storage|account|save|game|ground|floor)\b"
    r"|(?:me|him|her|myself|himself|herself)$"
    rf"|(?:.*\s)?(?:{_PLACE}|char|character|merc|mercenary|hireling|mule|tab|page)(?:\s+\d+)?$"
)
_LIES = re.compile(rf"\s+(?:in|inside|on|from)\s+(?:{_DET}\s+)?(?={_HOLDER.pattern})")

# a clause that deletes items, not one that moves them: "delete the grim tread", "get rid of my boots and gloves"
# where it ends: another clause, also one of the verbs below or of a take-out that _CLAUSE does not list
_DELETE_END = (
    rf"(?=$|[.;!?](?:\s|$)|\s+then\b|{_NEXT}(?:{_CLAUSE}"
    r"|(?:pull|grab|eras(?:e|ing)|nuk(?:e|ing)|deleting|destroying|trashing|getting|throwing)\b))"
)
_DELETE_VERB = (
    r"(?:delet(?:e|ing)|destroy(?:ing)?|trash(?:ing)?|eras(?:e|ing)|nuk(?:e|ing)|get(?:ting)?\s+rid\s+of"
    r"|(?:throw(?:ing)?|toss(?:ing)?|tak(?:e|ing))\s+away)"
)
# "throw it away", "take my boots away"
_DELETE_AWAY = (
    r"(?:throw(?:ing)?|toss(?:ing)?|tak(?:e|ing))\s+"
    rf"(?P<x2>(?:(?!\b(?:and|then|take|taking|throw|throwing|toss|tossing|away)\b|[,.;!?]).)+?)\s+away\b{_DELETE_END}"
)
_DELETE = re.compile(
    rf"\b(?:{_DELETE_VERB}\s+(?P<x>\S.*?){_DELETE_END}|{_DELETE_AWAY})"
)
# the item of the clause before: "take off my lore and destroy it"
_PRONOUN = re.compile(
    r"^(?:it|them|em|'em|those|these|that|this|both|all|(?:both|all)\s+of\s+them|them\s+(?:both|all))$"
)
# "the lore i took off", "the boots that are in my stash": the item alone
_RELATIVE_TAIL = re.compile(r"\s+(?:that|thats|that's|which|i|i've|ive|we|you)\s.*$")


# The clauses that may delete an item (delete_licence): those of _DELETE, and the verbs of _PART_VERB that can mean it
_LICENCE = re.compile(
    rf"\b(?:(?:{_DELETE_VERB}|remov(?:e|ing)|clear(?:ing)?|strip(?:ping)?|(?:throw|toss)(?:ing)?\s+out)"
    rf"\s+(?P<x>\S.*?){_DELETE_END}|{_DELETE_AWAY})"
)
_SENTENCE_END = re.compile(r"[.;!?]+(?=\s|$)")
_NEGATION = re.compile(
    r"\b(?:not|never|without|no|cannot|avoid|stop|undo|cancel|instead\s+of|rather\s+than"
    r"|\w+n't|(?:do|ca|wo|did|does|is|should|would|could)nt)\b"
)
# "never, ever": an order not to do it holds for the whole sentence
_FORBIDS = re.compile(
    r"(?:^|,|\band\b)\s*(?:(?:please|pls|and|but|also|just)\s+)*(?:do\s+not|don't|dont|never)\b"
    r"(?!\s+(?:need|use|like|have|want(?!\s+(?:to|you|u)\b))\b)"
)
# a new clause right before the verb: "i don't use my torch, delete it"
_POLITE = r"(?:\s*\b(?:please|pls|just|now|so|go\s+ahead\s+and)\b)*\s*$"
_ANEW = re.compile(
    rf"(?:,|\b(?:so|but)\b){_POLITE}|\b(?:and|so|but)\s+(?:i\s+)?(?:want|wanna|need)(?:\s+to)?{_POLITE}"
)
_BUT_ANEW = re.compile(rf"\b(?:so|but)\b{_POLITE}")
# before the verb: a question about deleting, not a request for it
_ASKS = re.compile(
    r"\b(?:should|can|could|may|might|do|did|would|will|must|shall|am|are)\s+(?:i|we)\b|\b(?:do|did)\s+(?:you|u)\b|\b(?:is|was)\s+(?:it|that|this|there)\b"
    r"|^(?:is|are|does|did|was|will|would)\b(?!\s+(?:you|u)\b)|\b(?:what|how|why|who|where|which|thinking)\b"
)
_IF = re.compile(r"\b(?:if|unless|whether|when)\b")
# the clause taken back right after it: "actually don't", "or maybe not", "never mind"
_TAKEN_BACK = re.compile(
    r"[\s,.;:!?-]*(?:(?:or|but|and|actually|wait|oh|maybe|please|no)\b[\s,.]*)*"
    r"\b(?:no|nope|nah|not|never\s*mind|nvm|jk|just\s+kidding|(?:don't|dont|do\s+not)(?:\s+do\s+(?:it|that))?)"
    r"\s*(?:$|[,.;!?])"
)
# where the words for the items end, and the words after one item that say nothing about it
_OBJECT_END = re.compile(
    r"\s+(?:but|except|excluding|besides|so|because|cause|since|without|instead|then)\b.*$"
)
_IDLE_TAIL = re.compile(
    r"(?:[\s.,;!?]+(?:please|pls|plz|thanks|thx|ty|now|asap|too|as\s+well|for\s+me|right\s+(?:now|away)|forever"
    r"|permanently|for\s+good|completely|immediately|already|ok|okay|lol)\b)*[\s.,;!?]*$"
)
# "the helm i'm wearing", "my torch its garbage"; not "my torch of its stats"
_ASIDE = re.compile(
    r"\s+(?:(?:i'm|im)\s.*|(?<!\bof )(?<!\bfrom )it'?s\s+(?:(?:just|so|a|total|pure)\s+)*"
    r"(?:garbage|trash|junk|crap|shit|shitty|bad|useless|worthless|old))$"
)
# one more item of the clause; "enigma +2 skills" is no list
_ALSO = re.compile(
    r"\s*(?:,|&|\+(?!\s*\d)|\b(?:and|plus|(?:along|together)\s+with)\b)\s*"
)
# words that keep an item, and what they keep: "all my charms except my torch", "but not my anni"
_SPARES = re.compile(
    rf"\b(?:(?P<all>except(?:\s+for)?|excluding|besides|without|keep|leave|but(?!\s+{_CLAUSE}))|not)"
    r"\s+(?=(?P<x>[^.;!?]+))"
)
_REST = re.compile(r"(?:rest|others?|everything\s+else)\b")
_STAYS = re.compile(r"\bstays?\b")
_EVERY = re.compile(r"^(?:all|every|everything|each|both)\b")
_NUMBERS = {
    **{"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6},
    **{"seven": 7, "eight": 8, "nine": 9, "ten": 10},
}
# "4 socket monarch" is no count
_COUNT = re.compile(
    rf"(?P<n>\d+|{'|'.join(_NUMBERS)})x?\s+(?!(?:os|soc|sock|socket|sockets|socketed)\b)(?:of\s+)?"
)
_COUNT_DET = re.compile(rf"(?:{_DET}|this|that|these|those|all|any|every|each|both|of)\s+")
_CUT = re.compile(r"\s+(?:from|off(?:\s+of)?|out\s+of|of|on|inside|in)\s+")
_POSSESSIVE = re.compile(r"(?P<who>.+?)(?:'s?|s)\s+(?P<x>.+)")


class PartOff(NamedTuple):
    part: str  # as written, without "the", "my", "all"
    item: str  # the item it is taken from; "" when the request names none ("unsocket the ber")
    kind: str  # "ethereal", "corruption", "name", "sockets" or "fillers"


class Move(NamedTuple):
    item: str  # without the words for its source
    source: str | None  # where the request says the item is
    dest: str
    said: str  # the item with the words for its source, as written
    at: int  # where the words for the destination start
    sure: bool  # the words alone say it is a move of an item the character has
    more: bool = False  # the request goes on after it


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
    too. The verb of a sure one carries over: "move my amulet to my stash and my boots to the cube" is two."""
    out = []
    end = None  # of the last clause, when it is a sure one
    for m in _TO_PLACE.finditer(text):
        if _ONWARD.match(text, m.end()):
            continue
        mv = None if end is None else _move_on(text, end, m)
        mv = mv or read_move(text[: m.end()])
        if mv and mv.at == m.start() and not _MORE.search(mv.item):
            out.append(mv._replace(more=m.end() < len(text)))
            end = m.end() if mv.sure else None
    return sorted(out + read_take_outs(text), key=lambda mv: mv.at)


def _move_on(text: str, start: int, to: re.Match) -> Move | None:
    """The move text[start:] goes on with after a sure one, up to its destination `to`: "and my boots to the
    cube"."""
    m = _MOVE_ON.fullmatch(text, start, to.start())
    if not m or _NEXT_CLAUSE.search(m.group("x")):
        return None
    said = m.group("x")
    x, src = split_source(said)
    if not names_items(x) or _MORE.search(x):
        return None
    return Move(x, src, place_named(to.group("p")), said, to.start(), True)


def read_own_moves(text: str) -> list[TakeOff]:
    """The moves of `read_moves` that are surely about an item the character has (not "put the shako in my stash"),
    but for those of a pronoun ("... and put it in the cube")."""
    return [
        TakeOff(mv.item, mv.dest, mv.more)
        for mv in read_moves(text)
        if (mv.sure or mv.source is not None) and not _PRONOUN.match(mv.item)
    ]


def read_stashes(text: str) -> list[TakeOff]:
    """Every clause "stash my torch" of `text`, in order; not one that names another place ("stash my torch in the
    cube" is a move of read_moves). `more`: the request has another clause, before or after it."""
    return [
        TakeOff(m.group("x"), "stash", m.start() > 0 or m.end() < len(text))
        for m in _STASH_IT.finditer(text)
        if not _TO_PLACE.search(m.group("x"))
    ]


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


def read_delete_beside_move(text: str) -> tuple[list[TakeOff], list[str]]:
    """The two kinds of clause of a request that deletes something: (every clause that takes an item off, takes it
    out of a place or moves it, with the place it goes to; every item a delete clause names). "take my lore off and
    delete the grim tread" is ([lore -> inventory], ["grim tread"]). No clause of the first kind when a delete
    clause names its item by a pronoun ("take off my lore and destroy it"): that item is deleted."""
    gone: list[str] = []
    for m in _DELETE.finditer(text):
        x = (m.group("x") or m.group("x2")).strip()
        if _PRONOUN.match(_RELATIVE_TAIL.sub("", x)):
            return [], []
        for w in _LISTED.split(x):
            p = _RELATIVE_TAIL.sub("", re.sub(f"^{_PART_DET.pattern}", "", w))
            if _PRONOUN.match(p):
                return [], []
            if p:
                gone.append(p)
    if not gone:  # a delete clause not read: every item of it stays deleted
        return [], []
    kept = [*read_take_offs(text), *read_own_moves(text)]
    return [t for t in kept if not _PRONOUN.match(t.item)], gone


def _part_kind(piece: str, is_filler: Callable[[str], bool]) -> str | None:
    for kind, rx in (
        ("ethereal", _ETHEREAL),
        ("corruption", _CORRUPTION),
        ("name", _NAME),
        ("sockets", _SOCKETS),
        ("fillers", _FILLERS),
    ):
        if rx.fullmatch(piece):
            return kind
    words = piece.split()
    if words and (is_filler(piece) or all(map(is_filler, words))):
        return "fillers"
    return None


def _undetermined(text: str) -> str:
    m = _PART_DET.match(text)
    return (text[m.end() :] if m else text).strip(" ,")


def _part_names(text: str) -> list[str]:
    """The things of "the runes and gems that are" (what stands before "in my lore")."""
    names = [_undetermined(x) for x in _LISTED.split(_RELATIVE.sub("", text))]
    return [x for x in names if x]


def _part_items(text: str, is_part: Callable[[str], bool]) -> tuple[list[str], str]:
    """The items of "my lore and my boots", none when the first is a place or a character, and the rest of `text`
    from the first later entry that says where it is itself: "jah from my shako" of "my lore, jah from my shako"."""
    at = [0, *(m.end() for m in _LISTED.finditer(text))]
    entries = [_LISTED.sub("", text[a:b]) for a, b in zip(at, [*at[1:], len(text)])]

    def own_source(x: str) -> bool:
        return _LIES.search(x) is not None or any(
            f["p"].startswith(("from", "off", "out")) or is_part(x[: f.start()])
            for f in _PART_FROM.finditer(x)
        )

    n = next((k for k, x in enumerate(entries) if k and own_source(x)), len(entries))
    if n < len(entries):  # "..., jah and ith from my shako": the jah too
        while n > 1 and is_part(entries[n - 1]):
            n -= 1
    names = []
    for x in entries[:n]:
        lies = _LIES.search(x)
        names.append(_undetermined(_RELATIVE.sub("", x[: lies.start()] if lies else x)))
    items = [x for x in names if x and not _HOLDER.match(x)]
    rest = text[at[n] :] if n < len(entries) else ""
    return ([] if _HOLDER.match(names[0]) else items), rest


def read_part_removals(text: str, is_filler: Callable[[str], bool]) -> list[PartOff]:
    """Every part or property `text` takes from an item, in order: "remove the runes from my lore", "unsocket my
    lore", "make my lore not ethereal". `is_filler` says whether a name is a rune, gem or jewel. "delete the ber in
    my cube" is not one (a place), nor "delete the ethereal lore" (a word about the item)."""
    found = []

    def kinds(said: str) -> list[tuple[str, str | None]]:
        return [(x, _part_kind(x, is_filler)) for x in _part_names(said)]

    def is_part(said: str) -> bool:
        got = kinds(said)
        return bool(got) and all(k for _, k in got)

    def add(at: int, parts: list[tuple[str, str]], text: str, none=()) -> None:
        items, rest = _part_items(text, is_part)
        found.extend(
            (at, PartOff(p, x, kind)) for p, kind in parts for x in items or none
        )
        if rest:
            taken(at, rest)

    def taken(at: int, said: str) -> None:
        for f in _PART_FROM.finditer(said):
            if not is_part(said[: f.start()]):
                continue
            parts = kinds(said[: f.start()])
            rest = said[f.end() :]
            if (
                f["p"] == "of"
                and parts[-1][1] == "fillers"
                and not re.match(rf"{OWNER}\s", rest)
            ):
                continue  # "the jewel of fervor": its name
            if f["p"].startswith("out"):  # "the eth out of my stealth": the rune
                parts = [(x, "fillers" if x == "eth" else k) for x, k in parts]
            add(at, parts, rest)
            return

    def clause(start: int) -> str:
        end = _PART_END.search(text, start)
        return text[start : end.start() if end else len(text)].strip()

    for m in _PART_START.finditer(text):
        taken(m.start(), clause(m.end()))
    for m in _UNSOCKET.finditer(text):
        said = clause(m.end())
        if m["v"] == "corrupt":
            add(m.start(), [("corruption", "corruption")], said)
            continue
        f = _PART_FROM.search(said)
        parts = kinds(said[: f.start()] if f else said)
        if parts and all(k == "fillers" for _, k in parts):
            add(m.start(), parts, said[f.end() :] if f else "", ("",))
            continue
        if f and said[: f.start()] in ("everything", "all"):
            said = said[f.end() :]
        add(m.start(), [("runes, gems or jewels", "fillers")], said)
    for m in _NOT_ETHEREAL.finditer(text):
        kind = "ethereal" if m["p"].startswith("eth") else "corruption"
        add(m.start(), [(kind, kind)], m["x"])
    return [p for _, p in sorted(found, key=lambda f: f[0])]


def _counted(text: str) -> tuple[str, int | None]:
    """An object without the words before the name, and how many it asks for: "my 2 ber runes" is ("ber runes", 2)."""
    n = None
    while True:
        if m := _COUNT_DET.match(text):
            text = text[m.end() :]
        elif n is None and (m := _COUNT.match(text)):
            n = _NUMBERS.get(m["n"]) or int(m["n"])
            text = text[m.end() :]
        else:
            return text, n


def _is_object(
    said: str,
    names: Callable[[str], bool],
    is_person: Callable[[str], bool],
    before: Callable[[str], bool],
) -> bool:
    """Are these words the item itself, alone or with where it lies ("the shako in my stash")? Not a part or a stat
    of it ("the level requirement from my enigma"): what follows the preposition is then no place."""

    def item(x: str) -> bool:
        if _PRONOUN.match(x):
            return before(x)
        m = _POSSESSIVE.fullmatch(x)
        return names(x) or bool(m and is_person(m["who"]) and names(m["x"]))

    x = _counted(said)[0]
    if _PRONOUN.match(said) or item(x):
        return item(said if _PRONOUN.match(said) else x)
    for m in _CUT.finditer(x):
        at = _counted(x[m.end() :])[0]
        if item(x[: m.start()]) and (
            _HOLDER.match(at) or _WEARER.search(at) or is_person(at)
        ):
            return True
    return False


def delete_licence(
    text: str,
    names: Callable[[str], bool],
    is_held: Callable[[str], bool],
    is_person: Callable[[str], bool],
    before: Callable[[str, str], bool],
    count: int | None,
) -> str | None:
    """Why `text` does not ask to delete an item, or None when it does: a delete clause that is not negated and not a
    question has the item itself as its object. `names` says whether words are that item, `is_held` whether they are any item there, `is_person` whether they are
    a character, `before(earlier text, pronoun)` whether a pronoun after that text is the item. `count`: how many the
    plan deletes, None when that is still to be asked."""
    why, one = "There is no word for deleting an item in it", 0
    keeps = "It also names something to keep"
    text = " ".join(text.split())
    for m in _LICENCE.finditer(text):
        start = max((e.end() for e in _SENTENCE_END.finditer(text, 0, m.start())), default=0)
        end = _SENTENCE_END.search(text, m.start())
        sentence = text[start : end.end() if end else len(text)].strip()
        lead = text[start : m.start()].strip()
        said = (m["x"] or m["x2"]).strip()
        x = _OBJECT_END.sub("", said).strip()
        parts = [x, *_ALSO.split(x)] if _ALSO.search(x) else [x]
        entries = [
            _IDLE_TAIL.sub("", _ASIDE.sub("", _RELATIVE_TAIL.sub("", e))) for e in parts
        ]

        def earlier(pronoun: str, text=text[: m.start()]) -> bool:
            return before(text, pronoun)

        mine = [e for e in entries if _is_object(e, names, is_person, earlier)]
        if not mine:
            why = f'What it asks to take away is "{x[:60]}"'
            continue
        fresh = (_BUT_ANEW if _FORBIDS.search(lead) else _ANEW).search(lead)
        if _NEGATION.search(lead) and not fresh:
            return "It says not to"
        if sentence.endswith("?") or _ASKS.search(lead) or _IF.search(sentence):
            return "It reads as a question, or as something to do only in some case"
        # what follows the item's own words: "keep" in "Bastion Keep Map" keeps nothing
        after = max(text.find(e, m.start()) + len(e) for e in mine)
        if _TAKEN_BACK.match(text, after):
            return "It takes that back"
        every = _EVERY.match(x)
        if every and (re.search(r"\bother\b", x) or _STAYS.search(sentence)):
            return keeps
        for k in _SPARES.finditer(text, after):
            spared = [_counted(e)[0] for e in _LISTED.split(k["x"])]
            if any(map(names, spared)):
                return keeps
            # "all my charms but one": which one is not known; "and keep my runes" is about others
            unread = not (is_held(spared[0]) or _REST.match(spared[0]))
            if every and k["all"] and unread and (not end or k.start() < end.start()):
                return keeps
        if count is None:
            return None
        for e in mine:
            n = _counted(e)[1]
            if re.match(r"both (?!of them$)", e) and len(entries) == 1:
                n = 2
            if n is None and not (_EVERY.match(e) or e.endswith("s") or _PRONOUN.match(e)):
                one += 1  # "my ber rune": one for each time it is named
                n = min(count, one)
            if n in (None, count):
                return None
            why = f"It asks for {n}, and I found {count} to delete"
    return why
