"""Commands -> pd2save ops the player confirms (D-owner-2026-12-04-localedit.4).

`resolve` turns the model's commands into `Step`s: one pd2save write op with its arguments and a line saying
what it will do, or an `Ask` when a name matches nothing or several things. Nothing is written here; the app
shows the lines and runs the steps only after the player says yes, each through `SaveManager.run` (backup,
re-parse, gamecheck, refused while the game runs).

Read ops are used to work things out (the character's class and stats for "add 20 strength", the best base
for a runeword, the item a "remove" names, a min-max plan), all on the same Save folder.
"""

from __future__ import annotations

import bisect
import json
import random
import re
from dataclasses import dataclass, field, replace

from pd2save import forge, newchar, tooltip
from pd2save import merc as mercmod
from pd2save import sheet as sheetmod
from pd2save.gamedata import baserank
from pd2save.d2s import QUEST_NAMES
from pd2save.items import build_item, ethereal_defense
from pd2save.ops import _POOLS_BY_STAT, HC_SHARED, SHARED_TABS, Refused, SaveManager
from pd2save.tables import CLASSES as TABLE_CLASSES

from . import affixes, armory, catalog, charview, itemwords
from .commands import (
    CLASSES,
    GIVE_MAX,
    HAND_MAX,
    MAX_GOLD,
    MAX_SOCKETS,
    REST_POINTS,
    check,
)
from .ground import (
    _SOCK,
    DIFF_WORDS,
    FILL_RE,
    MAX_SOCK,
    QUEST_WORDS,
    SLOT_WORDS,
    SOCK_COUNT,
    WAYPOINT_WORDS,
    quests_named,
)
from .places import (
    OWNED_PLACE,
    PartOff,
    delete_licence,
    is_destination,
    place_named,
    read_moves,
    read_part_removals,
)

# The most gold PD2 lets a character carry and its stash hold: constants in PD2's own code, the same at every
# level (the stock game's are the level x 10,000 and 2,500,000; brain inventory-gold-limit-5-million and
# stash-gold-limit-25-million). Used for "max gold" only: an amount the player names is written as named.
GOLD_LIMIT = {"gold": 5_000_000, "stash_gold": 25_000_000}
SKILL_MOST = 99  # hard points one skill takes (the skills command's own limit)
# "the runes for enigma", "runes to make infinity": the runeword's own runes, from the tables
_RUNES_FOR = re.compile(
    r"\brunes?\s+(?:for|of|to\s+make|to\s+build|needed\s+for|i\s+need\s+for)\s+(?:an?\s+|the\s+|my\s+)?"
    r"([a-z' ]+)"
)
_NOT_BEFORE = (
    "a",
    "an",
    "the",
    "my",
    "me",
    "of",
    "and",
    "or",
    "eth",
    "ethereal",
    "with",
    "in",
    "on",
    "for",
    "to",
    "new",
    "another",
    "some",
    "his",
    "her",
    "him",
    "give",
    "gimme",
    "make",
    "want",
    "need",
    "get",
    "x",
)

# "shared stash": its tabs in order, the item going to the first with room (the trial pins the tab, rehearse._pin_tab)
_PLACE = {
    "inventory": "inventory",
    "stash": "stash",
    "cube": "cube",
    "shared stash": ",".join(f"shared:{i}" for i in range(1, SHARED_TABS + 1)),
}
# A line whose number grows with the character's level, as a character shows it and as the shared stash does.
_PER_LEVEL = re.compile(r"based on character level|per (?:character )?level", re.I)


def _container(m: re.Match) -> str:
    """The container an OWNED_PLACE match names, as the item listings write it."""
    p = place_named(m.group("p"))
    return "shared" if p == "shared stash" else p


# after an item's name, these start another item: "my shako with a ber from my stash" is the Ber's place
_NEXT_ITEM = re.compile(r" (?:with|using|and|an?|my)\b|(?<! of) the\b")
# a new clause; "my soj and the shako" is a list inside one
_CLAUSE = re.compile(r"\b(?:and|then|also|but)\b(?! (?:the|my|his|her|an?)\b)")
# an equip that names its item only by a pronoun: "take the shako out of my stash and wear it"
_WEAR_IT = re.compile(
    r"\b(?:wear|equip|use|put on|give) (?:it|them)\b"
    r"|\b(?:put|stick|throw|slap|pop) (?:it|them) (?:back )?on\b"
)
_COPY_ASKED = re.compile(r"(?<!\bthe )\b(?:cop(?:y|ies)|duplicate|dupe|clone)\b")
_NEW_ASKED = re.compile(r"\b(?:(?:give|get|make) me|gimme|create|spawn)\b")
_PREPOSITIONS = ("in", "to", "of", "on", "into", "inside", "from", "with", "for", "and")
# words between "my" and an item's name that keep it the player's: "my spare soj", "my other shako"
_SPARE_WORDS = ("spare", "extra", "other", "own", "old", "second", "2nd", "backup")
_FILLER = {"the", "a", "an", "of", "my"}
# levels on top of the ones the character has: "5 more levels", "level up once", "gain 3 levels", "give me 5 levels",
# "get me 5 lvls", "level up 5" (read from the folded request, where "+" is gone)
_LVL = r"(?:levels?|lvls?)"
_LEVELS_UP = re.compile(
    r"\b(?P<a>\d{1,2}|a|an|one|two|three|four|five|six|seven|eight|nine|ten|another|couple)\s+(?:more|extra|additional)"
    rf"\s+{_LVL}\b|\banother\s+(?P<b>\d{{1,2}}\s+)?{_LVL}\b"
    rf"|\b{_LVL}\s+up\s+(?:(?P<c>once|twice)|(?P<d>\d{{1,2}})(?:\s+times?)?|by\s+(?P<e>\d{{1,2}}))\b"
    rf"|\b(?:gain|add|up|raise)\s+(?P<f>\d{{1,2}})\s+{_LVL}\b|\b(?P<g>\d{{1,2}})\s+{_LVL}\s+(?:higher|up|more)\b"
    rf"|\b(?:give|get|grant)\s+(?:me|him|her|them|us|it|my\s+\w+)?\s*(?P<h>\d{{1,2}})\s+{_LVL}\b"
)
# "+5 levels", "+3 lvls": read from the request as typed
_PLUS_LEVELS = re.compile(r"(?<![\w+])\+\s*(?P<i>\d{1,2})\s*(?:levels?|lvls?)\b")
_FEW = {
    "a": 1,
    "an": 1,
    "one": 1,
    "another": 1,
    "once": 1,
    "two": 2,
    "twice": 2,
    "couple": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
}
# words that may stand between a runeword's name and its base ("insight in an eth 4os thresher")
_BESIDE_SKIP = (
    "in",
    "into",
    "inside",
    "a",
    "an",
    "the",
    "my",
    "eth",
    "ethereal",
    "made",
    "socket",
    "sockets",
    "socketed",
    "os",
    "sox",
    "soc",
    "superior",
    "sup",
)
_STAT_KEYS = {
    "strength": "strength",
    "dexterity": "dexterity",
    "vitality": "vitality",
    "energy": "energy",
    "stat_points": "statpts",
    "skill_points": "newskills",
}
_ATTRS = ("strength", "dexterity", "vitality", "energy")
_UNLOCK = {"nightmare": "nightmare", "hell": "hell", "all": "done"}


@dataclass
class Step:
    op: str
    args: dict
    line: str
    seed: str | None = (
        None  # the Character tab: what the random ids of a new item come from, so the item
    )
    #                           has the same key in every trial and when it is written (later steps name it)
    page: int | None = (
        None  # the index of the Character-tab step it came from; chat plans leave it None
    )

    def key(self) -> tuple:
        """What two steps must share to be the same change (the eval's comparison)."""
        import json

        return self.op, json.dumps(self.args, sort_keys=True)


# a player's word for the word a variant's tooltip line has ("light die facet", "lvl up facet")
_VARIANT_WORDS = {
    "light": "lightning",
    "lite": "lightning",
    "ltng": "lightning",
    "lightn": "lightning",
    "psn": "poison",
    "pois": "poison",
    "death": "die",
    "dies": "die",
    "dying": "die",
    "dead": "die",
    "lvl": "up",
    "level": "up",
    "levelup": "up",
    "lvlup": "up",
    "leveling": "up",
    "levelling": "up",
    "warrior": "warriors",
    "archer": "archers",
    "melee": "warriors",
    "strike": "striking",
    "hit": "striking",
    "attack": "striking",
    "cast": "casting",
}


_ACT_N = r"acts?\s*(?:[1-5]|iv|v|i{1,3})\b"
_ACT_WPS = re.compile(
    rf"\b{_ACT_N}[^,.;]*?\b(?:waypoints?|wps?)\b"
    rf"|\b(?:waypoints?|wps?)\b[^,.;]*?\b(?:in|of|for|from)\s+{_ACT_N}"
)


def _one_name(es: list) -> bool:
    """Rows of one kind under one name with one base: the game's variants of an item."""
    return (
        len({(e.kind, catalog.fold(e.name), e.code) for e in es}) == 1
        and es[0].kind != "item"
    )


@dataclass
class Ask:
    question: str
    choices: list[str] = field(default_factory=list)
    # for a choice the app can act on without reading the request again: {"label", "commands"}, the command
    # that raised the question with the chosen name in it
    picks: list[dict] = field(default_factory=list)


@dataclass
class Result:
    steps: list[Step] = field(default_factory=list)
    asks: list[Ask] = field(default_factory=list)
    info: list[dict] = field(
        default_factory=list
    )  # an import's report: {"head", "lines", ["bad"]} sections


def _worn_in(h: dict, slot: str) -> bool:
    """Is item `h` (an items listing row) worn in `slot`; "weapon swap" is either hand of weapon set II."""
    where = str(h.get("where") or "")
    return (
        where in ("equipped swap right", "equipped swap left")
        if slot == "weapon swap"
        else where == f"equipped {slot}"
    )


# a choice's pin on an item the player has: the start of its key, so the click takes that copy and no other
_PIN = re.compile(r" @([0-9a-f]{10}(?:-\d+)?)$")
# words with an item's name that tell which copy is meant, or what the player thinks of it (_names_row)
_WHICH = frozenset(
    "my his her their old spare extra other useless worn equipped left right eth ethereal corrupted magic rare crafted "
    "unique set socketed unsocketed plain normal superior perfect bad crappy stupid current whole entire item items "
    "single last first unidentified unid personalized upgraded desecrated shitty damn fucking garbage trash stash "
    "stashed inventory".split()
)
_SOCKETS_SAID = re.compile(r"\b\d+\s*(?:os|soc(?:k|kets?|keted)?)\b")
# the words of SLOT_WORDS that are no name for what is worn there
_NOT_A_SLOT = {"right", "left", "main", "off", "swap", "switch", "set", "second"}
_ROLL_PIN = re.compile(
    r" @(\d+)$"
)  # a stat's pin: which of the item's changeable rolls


# Rolls the player chooses for a new unique, set item or runeword: the "with ..." clause after the item's name
# ("a torch with 20 all res, 50 vitality", "cta with +6 bo"). It ends where another item starts ("and a shako"),
# at a sentence's end, or where the request says who or where the item is for ("for my sorc", "on my merc").
_WITH = re.compile(r"\bwith\b")
_ITEM_CUT = re.compile(
    r"[;.!?]|,?\s*\b(?:and|plus|also)\s+(?:a|an|the|some|another|one|my)\b"
)
_CLAUSE_END = re.compile(
    r"[;.!?]|,?\s*\b(?:and|plus|also)\s+(?:a|an|the|some|another|one)\b"
    r"|\b(?:for|on|onto|in|into|to|from)\s+(?:(?:my|me|the|his|her|their)\b"
    r"|(?:[\w-]+'s\b|[\w-]*s'(?!\w))(?!\s+(?:\w+\s+)?skills?\b))"  # not "+3 to sorceress' skills": a roll
    r"|\b(?:please|pls|plz|thanks|thx|ty)\b|\b(?:corrupted|slammed|eth|ethereal)\b"
)
# A quality of an item no command can carry: a new item asked for with one is asked back (_quality_ask), by the
# word the question says. "Perfect", "ethereal" and "corrupted" are not here: those are made.
_QUALITY = {
    "upgraded": "upgraded",
    "upped": "upgraded",
    "superior": "superior",
    "low quality": "low quality",
    "inferior": "inferior",
    "crude": "crude",
    "cracked": "cracked",
    "unidentified": "unidentified",
    "unid": "unidentified",
    "desecrated": "desecrated",
    "personalized": "personalized",
    "personalised": "personalized",
}
_QUALITY_RE = re.compile(
    r"\b(?:" + "|".join(q.replace(" ", r"[\s-]+") for q in _QUALITY) + r")\b", re.I
)
# what may stand between such a word and the item's name ("a superior eth 4 socket monarch")
_QUALITY_GAP = re.compile(rf"a|an|the|eth|ethereal|perfect|[0-6]|[0-6]?{_SOCK}")
# where the words of another item start: also a comma and an article ("a vipermagi upgraded, a shako")
_QUALITY_CUT = re.compile(
    _ITEM_CUT.pattern + r"|,\s*(?:a|an|the|some|another|one|my)\b"
)
# The changes of an item the player has that no chat command makes, by the word _QUALITY has for their result: an
# edit asked for together with one is asked back (_undone_ask).
_UNDONE = {
    "upgraded": "upgrade",
    "desecrated": "desecrate",
    "personalized": "personalize",
}
_UNDONE_VERBS = {**{v: q for q, v in _UNDONE.items()}, "personalise": "personalized"}
_UNDONE_WORDS = {w: q for w, q in _QUALITY.items() if q in _UNDONE}
_UNDONE_RE = re.compile(rf"\b(?:{'|'.join([*_UNDONE_VERBS, *_UNDONE_WORDS])})\b")
_PART_CUT = re.compile(r"[;.!?,&]|\b(?:and|n|then|also|plus|but|while)\b")
_NOT = {"not", "dont", "never", "without", "no", "non", "cant", "cannot"}
_ONE = {"it", "its", "itself"}
_MANY = {"them", "both", "those", "these"}
_MAKES = {"make", "get", "want"}  # "make my X perfect and upgraded": the result follows
_EDITS = {"perfect", "max", "maximize", "reroll", "roll", "corrupt", "slam"}
_OWNER = {"my", "the", "his", "her", "their", "a", "an", "this", "that"}
_BEFORE_NAME = _OWNER | {"left", "right", "old", "current", "merc", "mercs", "both"}
_PHRASE_END = set(
    "to into with on in from for like as than so using at by if when because please pls plz "
    "too now first again i that which".split()
)
# The mercenary in a folded request (Resolver._on_merc): "my merc", and "my mercs weapon" for "my merc's weapon".
_MERC = {"merc", "mercenary", "hireling"}
_MERCS = {"mercs", "mercenarys", "mercenaries", "hirelings"}
_MERC_ADJ = {"old", "current", "new", "worn", "equipped", "left", "right", "eth"}
_MERC_HAS = set(
    "has have had wears wearing uses using holds holding carries got".split()
)
_MERC_AT = {"on", "off", "from", "of", "by", "in", "out"}
_PUTS = {"put", "place", "equip", "wear", "throw", "stick", "slap"}
_HIS = {"his", "her", "their", "its"}
_MERC_VERBS = set(
    "delete remove destroy trash drop sell toss make give get move copy duplicate dupe clone corrupt slam "
    "unequip take put equip wear revive resurrect edit change set reroll upgrade swap".split()
)
# words that end what is said of the mercenary's item: another owner, another verb, something that is no item
_MERC_STOP = _MERC_VERBS | set(
    "my his her their to into with for like as than so if when because but then while is are "
    "level lvl levels name type aura please pls plz thanks now too".split()
)
# "keep my weapon", "my weapon stays": not the item a command is about
_KEEPS = {"keep", "leave", "skip", "except"}
_STAYS = {"stays", "stay", "alone", "fine", "ok", "okay"}
_TIER = {
    "elite",
    "exceptional",
    "highest",
    "next",
    "top",
    "tier",
    "base",
    "max",
    "best",
}
# what may follow the item in "upgrade my vipermagi ...": not a stat or its rolls, which an edit does change
_UPGRADE_ON = (_PHRASE_END - {"to", "into", "with", "by"}) | _MAKES | _EDITS
_SAME = " already is like that."  # an edit that changes nothing
# what `resolve` keeps of the request it reads
_READING = ("_said", "_raw", "_slams", "_info", "_pin", "_cmd")
# What goes in a new item's sockets, in its "with ..." clause: "a shako with a perfect topaz in it", "socketed with 2
# bers", "filled with perfect diamonds". `how` tells the last one, which fills every socket.
_FILL_WITH = re.compile(r"\b(?:(?P<how>socketed|filled)\s+)?with\b")
_FILL_SEP = re.compile(
    r"\s*(?:,|/|&|\+|\b(?:and|plus)\b|\b(?:(?P<how>socketed|filled)\s+)?with\b)\s*"
)
_IN_IT = re.compile(
    r"\b(?:in|into|inside)\s+(?:(?:it|that|there|them|both)\b|(?P<all>(?:each|every)\s+(?:socket|hole)\b)"
    r"|(?P<each>each|every)\b|(?:its|the|their)\s+(?:sockets?|holes?)\b)|\binside\b(?!\s+(?:my|the|his|her)\b)"
)
_FILL_END = re.compile(
    r"[;.!?]|\b(?:for|on|onto|to|from|in|into)\s+(?:my|me|the|his|her|their|[\w-]+'s)\b"
    r"|\b(?:please|pls|plz|thanks|thx|ty|then)\b"
)
# a piece of the clause that starts another item or another command, not one more thing in the sockets
_FILL_OTHER = re.compile(
    r"(?:a|an|the|another|some|one|give|gimme|get|make|add|put|equip|wear|set|i)\s"
)

# the words that end a game stat line after "on" or "for" ("chance to cast ... on striking", "on attack", "when
# struck"): a character with one of these names does not end the clause, the stat does
_STAT_TAILS = frozenset(
    (
        "striking",
        "attack",
        "attacking",
        "kill",
        "kills",
        "hit",
        "block",
        "blocking",
        "struck",
        "death",
        "level",
        "levelup",
        "each",
        "every",
        "melee",
        "casting",
        "cast",
    )
)
_NOT_A_ROLL = (
    "socket",
    "ethereal",
    "eth",
    "perfect",
    "random",
    "low",
    "lowest",
)
_ATTR_WORDS = {"all", "attribute"}
_ATTR_LINE = re.compile(r"\b(?:strength|dexterity|vitality|energy)\b", re.I)


def _is_int(t: str) -> bool:
    return bool(re.fullmatch(r"-?\d+", t))


def _coerce_roll_sign(r: dict, val: int) -> int:
    """Map a negative player value onto a positive stored roll whose tooltip renders with a leading minus sign
    (e.g. "-20% to Enemy Lightning Resistance" stored as 15..20: -18 -> 18, -25 -> 25)."""
    lo, hi = sorted((r["min"], r["max"]))
    if lo <= val <= hi:
        return val
    if lo >= 0 and val < 0:
        shown = r.get("value")
        if shown is None:
            shown = r.get("perfect_value")
        if shown is None:
            shown = hi
        if shown is not None and -abs(shown) in itemwords.numbers(r.get("line") or ""):
            return -val
    return val


def _stat_name(line: str) -> str:
    """A roll's line without its number: "+60 to Vitality" -> "Vitality", "Defense 141" -> "Defense"."""
    s = re.sub(r"\s*[(]ethereal x5/4[)]", "", line)
    s = " ".join(re.sub(r"[+-]?\d+(?:\.\d+)?%?", " ", s).split())
    s = re.sub(r"^to\s+", "", s)
    return re.sub(r"\s+by$", "", s) or line


def _shown(t, r: dict, v: int, ethereal: bool, level: int | None) -> int:
    """The number an item shows for the stored value `v` of its roll `r`: an ethereal armour's defense after
    x5/4, a per-level stat at its wearer's `level` (Fortitude's life 12 is +135 at level 90), else `v`."""
    if r["key"] == "def":
        return ethereal_defense(v) if ethereal else v
    row = t.properties.get(str(r.get("property") or "").strip().lower()) or {}
    sd = t.stat(str(row.get("stat1") or "").strip())
    if level and sd and 2 <= sd.op <= 5 and sd.op_base == "level":
        return (v * level) >> sd.op_param
    return v


def _stored(r: dict, to: dict[int, int], n: int) -> tuple[int | None, int | None]:
    """(stored value, None) of the roll `r` for the shown number `n`, `to` = {stored value: shown number}; the
    best one when several show it. (None, the nearest number it can show) for a number inside the shown range
    that no value shows, and (None, None) for one outside it."""
    shown = to.values()
    if n in shown:
        best = r.get("perfect_value", r["max"])
        same = [v for v, x in to.items() if x == n]
        return min(same, key=lambda v: abs(v - best)), None
    if min(shown) == max(shown) and n in to:
        # so low a level that every value shows one number: the stored value is the only way to say it
        return n, None
    if not min(shown) <= n <= max(shown):
        return None, None
    best = to[r["max"] if r.get("perfect_value") == r["max"] else r["min"]]
    return None, min(shown, key=lambda x: (abs(x - n), abs(x - best)))


def _span(lo: int, hi: int) -> str:
    return f"{lo} to {hi}" if lo != hi else f"{lo}"


def _ranged(r: dict) -> str:
    """A roll's line with its range: "All Resistances +10-20", "Defense 98-141"."""
    lo, hi = sorted((r["min"], r["max"]))
    line = r.get("line") or ""
    m = re.search(rf"(?<!\d){r.get('value')}(?!\d)", line)
    return (
        f"{line[: m.start()]}{lo if lo == hi else f'{lo}-{hi}'}{line[m.end() :]}"
        if m
        else f"{line} ({_span(lo, hi)})"
    )


def _pin_of(key: str | None) -> str | None:
    """The pin for an item key ("<sha1>" or "<sha1>-2" for a second identical one)."""
    if not key:
        return None
    base, _, n = str(key).partition("-")
    return base[:10] + (f"-{n}" if n else "")


def _pinned(name: str, key: str | None) -> str | None:
    """An item name with the pin of one copy, or None when it does not fit the command's name field."""
    pin = _pin_of(key)
    name = re.sub(
        r" [(][^)]*[)]$", "", catalog.clean(name or "")
    )  # "Shako (ethereal)": the name the search knows
    return f"{name} @{pin}" if pin and len(name) + len(pin) + 2 <= 60 else None


def _click_item(it: dict) -> str | None:
    """The item name a choice's command carries, which is read without the request: the pin of the character's
    copy, or "merc Insight" (the search gives no key for the mercenary's, see Resolver._on_merc)."""
    if not it.get("merc"):
        return _pinned(it["name"], it["key"])
    name = re.sub(r" [(][^)]*[)]$", "", catalog.clean(it["name"] or ""))
    return f"merc {name}"[:60].strip()


def on_swap(c: dict) -> bool:
    """A command that puts an item on the character's weapon set II."""
    return (
        c.get("do") == "equip" and c.get("slot") == "weapon swap" and not c.get("merc")
    )


class Resolver:
    def __init__(self, mgr: SaveManager, cat: catalog.Catalog | None = None):
        self.mgr = mgr
        self.t = mgr.tables
        self.cat = cat or catalog.Catalog(self.t)
        self.fetch = armory.both  # (armory answer, pd2.tools' copy) for a name or link: the import's only fetch
        self._info: list[dict] = []
        self._pin: str | None = None
        self._cmd: dict | None = None  # the command being resolved, as it is in _cmds
        self._raw = ""
        # the hand of weapon set II that this request's earlier set II item left free (rehearse sets it): "a cta
        # and a spirit shield on my swap" is one weapon and one shield, side by side
        self._swap_hand: str | None = None
        # another equip command in the same request puts a shield on this character's main hands (rehearse sets it):
        # a runeword weapon without a named base or kind picks its best one-handed base so both end up held
        self._beside_shield: bool = False
        # the item type a runeword weapon's base must be to be held beside another weapon of the same request
        # ("weap" one-handed for a Barbarian, "h2h" claws for an Assassin; "" = no such pair; rehearse sets it)
        self._beside_weapon: str = ""
        # per-request memo for _is_shield_cmd keyed by id(cmd), reset by rehearse when it sets _cmds
        self._shield_cache: dict[int, bool] = {}
        self._forge_class: str | None = (
            None  # the class of the character a forge request is for
        )
        # every command of the request (rehearse sets it while it resolves them one at a time)
        self._cmds: list[dict] = []
        # the item a request just made, for the edit that fills its sockets (rehearse sets it): that one and no other
        self._new_item: dict | None = None
        # the items this request's earlier commands moved (rehearse sets it): {"owner", "key", "name", "places"}, as
        # they are now and the places they were taken from
        self._moved: list[dict] = []
        # the player's own items this request's earlier commands put on, alike: {"name", "places"}
        self._put_on: list[dict] = []
        # the last resolve asked as the place the request names has no copy of the item to wear (_spare)
        self._none_there = False
        # what _with_fillers read, by name: the fillers of new items and the items asked back
        self._filled: set[str] = set()
        # the quality words expand took out of the names the model wrote, by the folded name without them
        self._worded: dict[str, list[str]] = {}

    def _ask(self, question: str, opts: list, more: str = "") -> Ask:
        """A question whose choices are (label, command with the choice in it). Each choice's button then sends
        its command as it is, so the request is not typed or read again. A command that does not fit the schema
        (or a choice with none) leaves every choice a bare label. Past 8 choices the question says how many were
        left out, and `more` how to reach one of those."""
        if len(opts) > 8:
            question += f" The first 8 are below, and {len(opts) - 8} more are not" + (
                f": {more}." if more else "."
            )
        opts = opts[:8]
        picks = [
            {"label": lab, "commands": [c]} for lab, c in opts if c and not check(c)
        ]
        return Ask(
            question, [lab for lab, _ in opts], picks if len(picks) == len(opts) else []
        )

    def _to_range(
        self, what: str, out: list, cmd: dict, item: str | None = None
    ) -> Ask:
        """Rolls asked outside their range ("torch with 30 all res"), `out` = [(roll line, lo, hi, the "set"
        entry)]: each range, and one choice that sends the same command with each such roll at the top of its
        range (the bottom, for a number under it), the other rolls as they were asked. An entry with a fifth
        value is a number inside the range that the roll cannot show, and that value the nearest it can.
        `item`: the pinned name of the copy an edit changes."""
        to: dict = {}
        said, lab = [], []
        for line, lo, hi, s, *near in out:
            n, name = s["value"], _stat_name(line)
            to[id(s)] = v = near[0] if near else hi if n > hi else lo
            said.append(
                f"{name} on {what} cannot be exactly {n}: the nearest it can be is {v}"
                if near
                else f"{name} on {what} can be {_span(lo, hi)}, not {n}"
            )
            lab.append(f"{name} {v}")
        c = dict(
            cmd,
            set=[dict(x, value=to[id(x)]) if id(x) in to else x for x in cmd["set"]],
        )
        if item:
            c["item"] = item
        word = (
            "the most it can roll"
            if all(s["value"] > hi for _, _, hi, s, *_ in out)
            else "the least it can roll"
            if all(s["value"] < lo for _, lo, _, s, *_ in out)
            else "the nearest it can roll"
        )
        return self._ask(
            ". ".join(said) + f". Make it with {word}?",
            [("Yes, with " + ", ".join(lab), c)],
        )

    def _to_sockets(
        self, what: str, mx: int, cmd: dict, item: str | None = None
    ) -> Ask:
        """More sockets asked than an item can have: the most, and one choice that sends the same command with
        that many."""
        if not mx:
            return Ask(f"{what} cannot have sockets.")
        c = dict(cmd, sockets=mx)
        if item:
            c["item"] = item
        return self._ask(
            f"{what} can have at most {mx} sockets, not {cmd['sockets']}. Make it with {mx}?",
            [(f"Yes, with {_socks(mx)}", c)],
        )

    def _keep_rolls(self, pick: dict, cmd: dict, entry) -> dict:
        """A choice's command for a new item, with the rolls the request chose for it (in "set"): the click sends
        the command alone, not the player's words, so "a hellfire with 20 all res" keeps its 20 after "Hellfire
        Torch" is clicked. They are checked against the chosen item's rolls when the click is planned."""
        if pick.get("do") not in ("give", "equip") or pick.get("set") or self._pin:
            return pick
        chosen = self._asked_stats(cmd, entry)
        return dict(pick, set=chosen) if chosen else pick

    def _only_pinned(self, hs: list[dict]) -> list[dict]:
        """The copy a clicked choice pinned, when there is a pin."""
        return (
            [h for h in hs if _pin_of(h.get("key")) == self._pin] if self._pin else hs
        )

    # ------------------------------------------------------------ helpers
    def characters(self) -> list[dict]:
        return self.mgr.run("list")["characters"]

    def _who(
        self,
        cmd: dict,
        selected: str | None,
        field: str = "character",
        whole: dict | None = None,
    ) -> str | Ask:
        """The character `cmd[field]` names, else the selected one. A question's choices carry `whole` (the
        command, `cmd` itself by default) with the chosen name in `field`."""
        listed = self.characters()
        chars = [c["name"] for c in listed]
        whole = cmd if whole is None else whole

        def ask(q: str, names: list[str]) -> Ask:
            full = self.cat.find(whole["item"]) if whole.get("item") else None
            entry = full.entry if full and full.ok else None
            return self._ask(
                q,
                [
                    (
                        n,
                        self._keep_rolls(dict(whole, **{field: n}), whole, entry)
                        if whole.get("do")
                        else None,
                    )
                    for n in names
                ],
            )

        said = cmd.get(field)
        if said:
            hit = catalog.character(said, listed)
            if isinstance(hit, str):
                return hit
            if isinstance(hit, list):
                return ask(f'Which character did you mean by "{said}"?', hit)
            if selected and catalog.fold(said) in (
                "me",
                "my character",
                "this character",
                "him",
                "her",
            ):
                return selected
            return ask(f'There is no character called "{said}".', chars)
        if selected and selected in chars:
            return selected
        if len(chars) == 1:
            return chars[0]
        return ask("Which character?", chars)

    def _summary(self, name: str) -> dict:
        return self.mgr.run("show", {"name": name, "section": "stats"})

    def _shared(self, who: str) -> str:
        """The shared stash a character opens in the game: the hardcore one for a hardcore character, as on
        the Character tab."""
        return HC_SHARED if self._summary(who)["summary"].get("hardcore") else "shared"

    def _class_id(self, name: str) -> int:
        return CLASSES_IDX[self._summary(name)["summary"]["class"]]

    def _spelled(self, choices: list) -> list:
        """The choices whose whole name is in the player's words."""
        said = f" {getattr(self, '_said', '')} "
        return [
            c
            for c in choices
            if f" {catalog.fold(c.name)} " in said
            or (
                catalog.fold(c.name).startswith("the ")
                and f" {catalog.fold(c.name)[4:]} " in said
            )
        ]

    def _in_request(self, text: str, kinds: tuple) -> list:
        """Entries whose name starts with the words of `text` and is written out in full in the request."""
        q = catalog.fold(text)
        if not q:
            return []
        es = [
            e
            for e in self.cat.entries
            if e.kind in kinds and catalog.fold(e.name).startswith(q)
        ]
        return self._spelled(es)

    def _offer(
        self,
        question: str,
        entries: list,
        cmd: dict | None = None,
        key: str = "item",
        make=None,
    ) -> Ask:
        """A question with the names to choose from. With `cmd`, each choice is that command with the name in
        it: the page sends it back as it is, so the choice is not read by the model a second time. `make`
        (name -> command) builds each choice's command instead, for a name that sits elsewhere in it (a
        socket filler in "fill")."""

        def named(e: catalog.Entry) -> str:
            """The bare name, or "Name #row" when an item of another kind has it too (Crescent Moon, a unique
            and a runeword): the bare name would only ask the same question again."""
            twins = self.cat.by_name.get(catalog.fold(e.name), [])
            if (
                e.kind != "item"
                and e.id is not None
                and any(o.kind not in ("item", e.kind) for o in twins)
            ):
                return f"{e.name} #{e.id}"
            return e.name

        es = entries[:8]
        if make:
            return self._ask(question, [(e.label(), make(named(e))) for e in es])
        picks = (
            [
                {
                    "label": e.label(),
                    "commands": [
                        self._keep_rolls(dict(cmd, **{key: named(e)}), cmd, e)
                    ],
                }
                for e in es
            ]
            if cmd
            else []
        )
        return Ask(question, [e.label() for e in es], picks)

    def _variant_lines(self, es: list) -> dict[int, list[str]]:
        """For the rows the game keeps under one name (Rainbow Facet's eight, Arm of King Leoric's two): the
        tooltip lines of each that the others do not all have, read off an item the save tool builds."""
        lines: dict[int, list[str]] = {}
        for e in es:
            try:
                # its own generator: a label never draws from the one the plans and copies seed
                it, _ = forge.build(
                    self.t, {"quality": e.kind, "id": e.id}, random.Random(e.id)
                )
                lines[e.id] = [
                    str(x) for x in it.describe(self.t, rolls=False).get("lines") or []
                ]
            except Exception:  # noqa: BLE001 - a row that cannot be built has nothing to tell it by
                lines[e.id] = []
        shared = set.intersection(*(set(v) for v in lines.values())) if lines else set()
        return {i: [x for x in v if x not in shared] for i, v in lines.items()}

    def _variant(
        self, text: str, es: list, cmd: dict | None, make=None
    ) -> catalog.Entry | Ask:
        """One of the rows of one name: the one the request's words beside the name tell ("cold die facet",
        "leoric with archers"), else a question whose choices say what each row has."""
        own = self._variant_lines(es)
        words = {i: set(catalog.fold(" ".join(v)).split()) for i, v in own.items()}
        common = set.intersection(*words.values()) if words else set()
        words = {i: w - common for i, w in words.items()}
        name = set(catalog.fold(es[0].name).split()) | {"facet", "facets"}
        said = self._said.split()
        near = set(catalog.fold(text).split())
        for k, w in enumerate(said):
            if (
                w in name
            ):  # up to three words before the name and two after it, not past an "and"
                near |= set(said[max(0, k - 3) : k])
                for x in said[k + 1 : k + 3]:
                    if x in ("and", "plus", "then", "also"):
                        break
                    near.add(x)
        left = list(es)
        for w in sorted(near - name):
            if w.isdigit():  # a count ("put 2 rainbow facets"), not a row's number ("over 2 seconds")
                continue
            w = _VARIANT_WORDS.get(w, w)
            fits = [
                e
                for e in left
                if any(x == w or (len(w) >= 4 and x.startswith(w)) for x in words[e.id])
            ]
            if fits and len(fits) < len(left):
                left = fits
        if len(left) == 1:
            return left[0]
        labels = [f"{e.name}: {(own[e.id] or [e.note])[0]}" for e in left]
        q = f"Which {es[0].name}? The game has {len(es)} of that name" + (
            "." if len(left) == len(es) else f"; these {len(left)} fit what you said."
        )
        if make:
            return self._ask(
                q, [(lab, make(f"{e.name} #{e.id}")) for e, lab in zip(left, labels)]
            )
        picks = (
            [
                {
                    "label": lab,
                    "commands": [
                        self._keep_rolls(dict(cmd, item=f"{e.name} #{e.id}"), cmd, e)
                    ],
                }
                for e, lab in zip(left, labels)
            ]
            if cmd
            else []
        )
        return Ask(q, labels, picks)

    def _item(
        self, text: str, cmd: dict | None = None, make=None
    ) -> catalog.Entry | Ask:
        """The entry `text` names, or a question whose choices carry `cmd` (or `make`'s command, see _offer)."""
        m = self.cat.find(text)
        if m.ok:
            return m.entry
        if (
            not m.choices
        ):  # "cold facet": a name with several rows, and a word that tells them apart
            ws = catalog.fold(text).split()
            for n in range(len(ws) - 1, 0, -1):
                for i in range(len(ws) - n + 1):
                    m2 = self.cat.find(" ".join(ws[i : i + n]))
                    if (
                        m2.choices
                        and m2.how in ("exact", "alias")
                        and _one_name(m2.choices)
                    ):
                        return self._variant(text, m2.choices, cmd, make)
        if len(m.choices) > 1 and _one_name(m.choices):
            return self._variant(text, m.choices, cmd, make)
        hit = self._spelled(m.choices) or self._in_request(
            text, ("unique", "set", "runeword", "item")
        )
        if len({e.name for e in hit}) == 1:
            m2 = self.cat.find(hit[0].name)
            if m2.ok:
                return m2.entry
        if m.choices:
            return self._offer(
                f'"{text}" could be several items. Which one?',
                m.choices,
                cmd,
                make=make,
            )
        if m.near:
            return self._offer(
                f'I don\'t know an item called "{text}". Did you mean one of these?',
                m.near,
                cmd,
                make=make,
            )
        return Ask(
            f'I don\'t know an item called "{text}". Try its full name, or a part of it.'
        )

    def swap_order(self, cmds: list[dict]) -> list[dict]:
        """The request's weapon set II items in the order they are put on: a runeword that can be a weapon or a
        shield (a bare "spirit") after the others, so it takes the hand they leave free."""
        at = [i for i, c in enumerate(cmds) if on_swap(c)]
        if len(at) < 2:
            return cmds

        def flex(c: dict) -> bool:
            if c.get("base"):
                return False
            m = self.cat.find(str(c.get("item") or ""))
            if not (m.ok and m.entry.kind == "runeword"):
                return False
            own = set(catalog.fold(m.entry.name).split())
            if self.cat.kinds_in(
                " ".join(w for w in catalog.fold(c["item"]).split() if w not in own)
            ):
                return False  # "spirit shield", "spirit sword": the player chose
            r = baserank.rank_bases(self.t, m.entry.name, None, "auto", None, None, 10)
            codes = [
                b["code"] for g in r.get("groups", []) for b in g.get("ranked", [])
            ]
            return any(self.t.is_type(x, "shld") for x in codes) and any(
                self.t.is_type(x, "weap") for x in codes
            )

        swap = sorted((cmds[i] for i in at), key=flex)
        out = list(cmds)
        for i, c in zip(at, swap):
            out[i] = c
        return out

    def _is_shield_cmd(self, c: dict) -> bool:
        """Whether an equip command's item is a shield on the character's main hands; never raises or asks."""
        item = str(c.get("item") or "").strip()
        if not item:
            return False
        m = self.cat.find(item)
        if not (m.ok and m.entry):
            return False
        e = m.entry
        if e.kind in ("unique", "set", "item"):
            return bool(e.code and self.t.is_type(e.code, "shld"))
        if e.kind == "runeword":
            prev = self._beside_shield
            self._beside_shield = False
            try:
                base_text = c.get("base")
                if base_text:
                    bm = self.cat.base(str(base_text))
                    if not (
                        bm.ok
                        and bm.entry
                        and bm.entry.code
                        and self.t.is_type(bm.entry.code, "shld")
                    ):
                        return False
                    r = self._runeword_spec(
                        e,
                        None,
                        None,
                        c.get("slot"),
                        None,
                        None,
                        None,
                        None,
                        c,
                        base_code=bm.entry.code,
                    )
                else:
                    r = self._runeword_spec(
                        e, None, None, c.get("slot"), None, None, None, None, c
                    )
            except Exception:
                return False
            finally:
                self._beside_shield = prev
            return isinstance(r, tuple) and self.t.is_type(r[0]["base"], "shld")
        return False

    def beside_shield(
        self, cmd: dict, cmds: list[dict], selected: str | None = None
    ) -> bool:
        """Whether `cmd` is a main-hand bare runeword equip on a character that another equip in `cmds` gives a
        shield to."""
        if (
            not isinstance(cmd, dict)
            or cmd.get("do") != "equip"
            or cmd.get("merc")
            or cmd.get("slot") in ("weapon swap", "left hand")
            or cmd.get("base")
        ):
            return False
        item = str(cmd.get("item") or "").strip()
        if not item:
            return False
        m = self.cat.find(item)
        if not (m.ok and m.entry and m.entry.kind == "runeword"):
            return False
        own = set(catalog.fold(m.entry.name).split())
        if self.cat.kinds_in(
            " ".join(w for w in catalog.fold(item).split() if w not in own)
        ):
            return False
        who = catalog.fold(str(cmd.get("character") or selected or ""))
        for other in cmds:
            if (
                other is cmd
                or not isinstance(other, dict)
                or other.get("do") != "equip"
                or other.get("merc")
                or other.get("slot") == "weapon swap"
            ):
                continue
            if catalog.fold(str(other.get("character") or selected or "")) != who:
                continue
            oid = id(other)
            if oid not in self._shield_cache:
                try:
                    self._shield_cache[oid] = self._is_shield_cmd(other)
                except Exception:
                    self._shield_cache[oid] = False
            if self._shield_cache[oid]:
                return True
        return False

    def _is_weapon_cmd(self, c: dict) -> bool:
        """Whether an equip command's item is a weapon; a bare runeword also made in armour is the armour."""
        m = self.cat.find(str(c.get("item") or ""))
        if not (m.ok and m.entry):
            return False
        code = m.entry.code
        if m.entry.kind == "runeword":
            if not c.get("base"):
                r = baserank.rank_bases(
                    self.t, m.entry.name, None, "auto", None, None, None
                )
                kinds = {g["kind"] for g in r.get("groups", []) if g.get("ranked")}
                return kinds == {"weapons"} or (
                    "weapons" in kinds and c.get("slot") == "right hand"
                )
            bm = self.cat.base(str(c["base"]))
            code = bm.entry.code if bm.ok and bm.entry else None
        return bool(code and self.t.is_type(code, "weap"))

    def beside_weapon(
        self, cmd: dict, cmds: list[dict], selected: str | None = None
    ) -> str:
        """The item type `cmd`'s weapon must be to be held beside a weapon another equip in `cmds` puts on the same
        character's main hands (see _beside_weapon), or "" when there is none or the class holds only one."""

        def main(c: dict) -> bool:
            return (
                c.get("do") == "equip"
                and not c.get("merc")
                and c.get("slot") != "weapon swap"
                and catalog.fold(str(c.get("character") or selected or "")) == name
            )

        name = catalog.fold(str(cmd.get("character") or selected or ""))
        others = [c for c in cmds if c is not cmd and main(c)]
        if not main(cmd) or cmd.get("base") or not others:
            return ""
        who = self._who(cmd, selected)
        if isinstance(who, Ask):
            return ""
        kind = {4: "weap", 6: "h2h"}.get(self._class_id(who), "")
        return kind if kind and any(self._is_weapon_cmd(c) for c in others) else ""

    def _equip_strength(self, who: str, cmd: dict, mi: dict | None):
        """Effective strength for equipping a runeword on `who` (or its mercenary when `mi` is set).

        Returns `(cur_str, reach, str_for, can_wear)` where `str_for(code)` is the effective strength on the target
        weapon set after removing any worn items displaced by placing `code` in the target slot, and
        `can_wear(code, needs)` whether the stat points to spend cover the strength and dexterity `code` lacks
        there (None for the mercenary).
        """
        _, ch = self.mgr.load_char(who)
        if mi is None:
            ws = (
                2
                if cmd.get("slot") == "weapon swap"
                else sheetmod.compute(ch, self.t)["weapon_set"]
            )
            slot_arg = (
                self._swap_hand if cmd.get("slot") == "weapon swap" else cmd.get("slot")
            )
            pts = 0
            for sid, raw in ch.attrs:
                sd = self.t.stat(sid)
                if sd and sd.name == "statpts":
                    pts = int(raw)
                    break
            items = ch.items.items
            ctx0, _ = sheetmod._eval_worn_reqs(ch, self.t, items, ws)
            cur_str = sheetmod.total(ctx0, "strength")
            cur = (cur_str, sheetmod.total(ctx0, "dexterity"))
            cache: dict[tuple, tuple[int, int]] = {}

            def stats_for(code: str) -> tuple[int, int]:
                try:
                    after, _, _ = sheetmod.place_for_whatif(
                        self.t, ch, items, build_item(self.t, code), slot_arg, ws
                    )
                except (sheetmod.SheetError, ValueError):
                    return cur
                d = self.t.item(code)
                key = (
                    tuple(
                        id(o) for o in after[:-1] if o.mode == sheetmod.MODE_EQUIPPED
                    ),
                    after[-1].location,
                    (d.type, d.type2) if d else (),
                )
                if key not in cache:
                    ctx, _ = sheetmod._eval_worn_reqs(ch, self.t, after, ws)
                    cache[key] = (
                        sheetmod.total(ctx, "strength"),
                        sheetmod.total(ctx, "dexterity"),
                    )
                return cache[key]

            def can_wear(code: str, needs: dict) -> bool:
                have = stats_for(code)
                short = [
                    max(0, needs.get(k, 0) - n) for k, n in zip(("str", "dex"), have)
                ]
                return sum(short) <= pts

            return cur_str, cur_str + pts, lambda code: stats_for(code)[0], can_wear

        act = mi["act"]
        lvl = mi["level"]
        mstats = mi["stats"]
        worn = list(ch.merc_items.items) if ch.merc_items else []
        _, base_have = mercmod._worn_eval(
            self.t, act, lvl, mstats, worn, equipped_only=True, bowless_quiver=False
        )
        base_str = base_have["str"]
        mcache: dict[tuple, int] = {}

        def merc_str_for(code: str) -> int:
            try:
                probe = build_item(self.t, code)
                loc = mercmod.slot_for(self.t, act, probe)
            except (mercmod.MercError, ValueError):
                return base_str
            after, _off = sheetmod.place_on_merc(worn, probe, loc, self.t)
            d = self.t.item(code)
            key = (
                tuple(id(o) for o in after[:-1] if o.mode == sheetmod.MODE_EQUIPPED),
                after[-1].location,
                (d.type, d.type2) if d else (),
            )
            if key not in mcache:
                _, have = mercmod._worn_eval(
                    self.t,
                    act,
                    lvl,
                    mstats,
                    after,
                    equipped_only=True,
                    bowless_quiver=False,
                )
                mcache[key] = have["str"]
            return mcache[key]

        return base_str, None, merc_str_for, None

    def _runeword_spec(
        self,
        e: catalog.Entry,
        base_text: str | None,
        char_class: str | None,
        slot: str | None,
        ethereal: bool | None,
        max_str: int | None,
        merc_act: int | None = None,
        reach: int | None = None,
        cmd: dict | None = None,
        base_code: str | None = None,
        *,
        str_for=None,
        can_wear=None,
    ) -> tuple[dict, str] | Ask:
        """The forge spec of a runeword: the base the player named, else the best base for the class (the
        base ranking the Upgrades page uses, D872.1) that the wearer can use, on the runeword row made for
        that kind of base."""
        eth_mode = "always" if ethereal else "never"
        if base_code:
            code = base_code
        elif base_text:
            bm = self.cat.base(base_text)
            if not bm.ok:
                hit = self._spelled(bm.choices) or self._in_request(
                    base_text, ("item",)
                )
                if len({e.name for e in hit}) == 1:
                    bm = self.cat.base(hit[0].name)
            if not bm.ok:
                return self._offer(
                    f'I don\'t know a base called "{base_text}" for {e.name}.'
                    + (" Did you mean one of these?" if bm.choices or bm.near else ""),
                    bm.choices or bm.near,
                    cmd,
                    "base",
                )
            code = bm.entry.code
        else:
            ranked_cache: dict[tuple[str | None, int | None], dict] = {}

            def get_ranked(cls_arg: str | None, cap_arg: int | None) -> dict:
                key = (cls_arg, cap_arg)
                if key not in ranked_cache:
                    ranked_cache[key] = baserank.rank_bases(
                        self.t, e.name, None, eth_mode, cls_arg, cap_arg, None
                    )
                return ranked_cache[key]

            if ethereal:
                all_r = get_ranked(None, None)
                all_codes = [
                    b["code"]
                    for g in all_r.get("groups", [])
                    for b in g.get("ranked", [])
                ]
                if not any(forge.can_be_ethereal(self.t, c) for c in all_codes):
                    return Ask(
                        f"{e.name} cannot be made ethereal: none of its bases has durability."
                    )

            # "spirit shield", "infinity polearm": the kind of base the player said beside the runeword's name
            own = set(catalog.fold(e.name).split())
            said = self.cat.kinds_in(
                " ".join(
                    w
                    for w in catalog.fold((cmd or {}).get("item", "")).split()
                    if w not in own
                )
            )

            def usable_codes(r: dict) -> list[str]:
                return [
                    b["code"]
                    for g in r.get("groups", [])
                    for b in g.get("ranked", [])
                    if (not ethereal or forge.can_be_ethereal(self.t, b["code"]))
                    and (merc_act is None or merc_can_use(self.t, merc_act, b["code"]))
                ]

            usable_cache: dict[str | None, list[str]] = {}

            def get_usable(cls_arg: str | None) -> list[str]:
                if cls_arg not in usable_cache:
                    usable_cache[cls_arg] = usable_codes(get_ranked(cls_arg, None))
                return usable_cache[cls_arg]

            has_said = bool(said) and (
                any(self.cat.is_kind(c, said) for c in get_usable(char_class))
                or (
                    bool(char_class)
                    and any(self.cat.is_kind(c, said) for c in get_usable(None))
                )
            )
            pts_add = (
                reach - max_str
                if reach is not None and max_str is not None and reach > max_str
                else 0
            )

            def pick_tier(cls_arg: str | None, str_mode: str | None) -> list[str]:
                usable = get_usable(cls_arg)
                if not usable:
                    return []
                has_non_weap = any(not self.t.is_type(c, "weap") for c in usable)
                has_shld = any(self.t.is_type(c, "shld") for c in usable)
                has_1h = any(
                    self.t.is_type(c, "weap")
                    and not getattr(self.t.item(c), "twohanded", True)
                    for c in usable
                )
                prefer_non_weap = (
                    has_non_weap
                    and not has_said
                    and slot not in ("right hand", "weapon swap")
                    and not (self._beside_shield and has_shld)
                )
                if str_for is None:
                    cap_arg = (
                        max_str
                        if str_mode == "now"
                        else reach
                        if str_mode == "reach"
                        else None
                    )
                    r = get_ranked(cls_arg, cap_arg)
                else:
                    r = get_ranked(cls_arg, None)
                groups = [g for g in r.get("groups", []) if g.get("ranked")]
                if (
                    slot == "left hand" and has_non_weap and not has_said
                ) or prefer_non_weap:
                    groups = [g for g in groups if g["kind"] != "weapons"]
                elif slot != "right hand":
                    # a runeword made in weapons and in armour ("fortitude", "phoenix"): the bare name is the armour,
                    # the one players mean; "fortitude weapon" or a weapon's name still chooses the weapon below
                    groups = sorted(groups, key=lambda g: g["kind"] == "weapons")
                bonus = pts_add if str_mode == "reach" else 0
                codes = [
                    b["code"]
                    for g in groups
                    for b in g["ranked"]
                    if (not ethereal or forge.can_be_ethereal(self.t, b["code"]))
                    and (merc_act is None or merc_can_use(self.t, merc_act, b["code"]))
                    and (
                        str_for is None
                        or str_mode is None
                        or b["needs"].get("str", 0) <= str_for(b["code"]) + bonus
                    )
                ]

                needs = {b["code"]: b["needs"] for g in groups for b in g["ranked"]}

                def held(kind: str) -> list[str] | None:
                    """The one-handed weapons of type `kind` in `codes` the character can wear; None when the
                    runeword has none for them, whatever the tier."""

                    def fits(c: str) -> bool:
                        return (
                            self.t.is_type(c, "weap")
                            and self.t.is_type(c, kind)
                            and not getattr(self.t.item(c), "twohanded", True)
                            and (not has_said or self.cat.is_kind(c, said))
                            and (can_wear is None or can_wear(c, needs[c]))
                        )

                    if not any(fits(c) for c in usable if c in needs):
                        return None
                    return [c for c in codes if fits(c)]

                def one_handed() -> list[str]:
                    return [
                        c
                        for c in codes
                        if self.t.is_type(c, "weap")
                        and not getattr(self.t.item(c), "twohanded", True)
                    ]

                if has_said:
                    codes = [c for c in codes if self.cat.is_kind(c, said)]
                elif slot == "weapon swap":
                    # weapon set II (a CTA, a Spirit for the switch): a one-handed weapon, so a shield fits beside it;
                    # a shield when this request already put a weapon there ("a cta and a spirit on my swap")
                    if self._swap_hand == "left hand" and has_shld:
                        codes = [c for c in codes if self.t.is_type(c, "shld")]
                    elif has_1h:
                        fit = held("weap")
                        codes = one_handed() if fit is None else fit
                elif (
                    self._beside_shield
                    and merc_act is None
                    and slot != "left hand"
                    and has_1h
                    and codes
                    and (
                        self.t.is_type(codes[0], "weap")
                        or self.t.is_type(codes[0], "shld")
                    )
                ):
                    # paired with a shield on the main hands ("hoto and spirit"): a one-handed weapon so both end up held
                    fit = held("weap")
                    codes = codes if fit is None else fit
                if (
                    self._beside_weapon
                    and merc_act is None
                    and slot != "weapon swap"
                    and codes
                    and self.t.is_type(codes[0], "weap")
                ):
                    # beside another weapon ("a grief and a beast" on a Barbarian): a base both can be held with
                    fit = held(self._beside_weapon)
                    codes = codes if fit is None else fit
                return codes

            tiers: list[tuple[str | None, str | None]] = []
            if max_str is not None or str_for is not None:
                tiers.append((char_class, "now"))
            if pts_add > 0:
                tiers.append((char_class, "reach"))
            tiers.append((char_class, None))
            if char_class:
                tiers.append((None, None))

            codes: list[str] = []
            for cls_arg, str_mode in tiers:
                codes = pick_tier(cls_arg, str_mode)
                if codes:
                    break
            if not codes:
                return Ask(f"Which base should {e.name} be made in?")
            code = codes[0]
        rows = [
            x["id"]
            for x in forge.options(self.t, "runeword", "", base=code, limit=500)[
                "results"
            ]
        ]
        rid = next((i for i in e.ids if i in rows), None)
        if rid is None:
            # the bases its rows take, best first (the ranking above), each choice the request with that base
            r = baserank.rank_bases(
                self.t, e.name, None, eth_mode, char_class, None, None
            )
            groups = sorted(
                (g for g in r.get("groups", []) if g.get("ranked")),
                key=lambda g: g["kind"] == "weapons",
            )
            alts: list[str] = []
            for b in (b for g in groups for b in g["ranked"]):
                n = catalog.clean(self.t.item_name(b["code"]))
                if (
                    b["code"] != code
                    and n not in alts
                    and (not ethereal or forge.can_be_ethereal(self.t, b["code"]))
                    and (merc_act is None or merc_can_use(self.t, merc_act, b["code"]))
                ):
                    alts.append(n)
            q = f"{e.name} cannot be made in a {catalog.clean(self.t.item_name(code))}. Which base?"
            return self._ask(
                q,
                [
                    (n, dict(cmd, base=n) if cmd and cmd.get("do") else None)
                    for n in alts
                ],
            )
        if ethereal and not forge.can_be_ethereal(self.t, code):
            return Ask(f"A {catalog.clean(self.t.item_name(code))} cannot be ethereal.")
        spec = {"quality": "runeword", "id": rid, "base": code}
        if ethereal:
            spec["ethereal"] = True
        return (
            spec,
            f"{e.name} ({catalog.clean(self.t.item_name(code))}{', ethereal' if ethereal else ''})",
        )

    def _spec(
        self,
        e: catalog.Entry,
        cmd: dict,
        char_class: str | None,
        max_str: int | None = None,
        merc_act: int | None = None,
        reach: int | None = None,
        base_code: str | None = None,
        *,
        str_for=None,
        can_wear=None,
    ) -> tuple[str, object, str] | Ask:
        """("forge", spec, label) for a unique, set item or runeword; ("code", code, label) for a plain item."""
        eth = cmd.get("ethereal")
        if e.kind == "runeword":
            r = self._runeword_spec(
                e,
                cmd.get("base"),
                char_class,
                cmd.get("slot"),
                eth,
                max_str,
                merc_act,
                reach,
                cmd,
                base_code=base_code,
                str_for=str_for,
                can_wear=can_wear,
            )
            return r if isinstance(r, Ask) else ("forge", r[0], r[1])
        if e.kind in ("unique", "set"):
            spec = {"quality": e.kind, "id": e.id}
            if eth:
                spec["ethereal"] = True
            rows = [
                x
                for x in self.cat.by_name.get(catalog.fold(e.name), [])
                if (x.kind, x.code) == (e.kind, e.code)
            ]
            tell = (
                (self._variant_lines(rows).get(e.id) or [""])[0]
                if len(rows) > 1
                else ""
            )  # which of its rows
            return (
                "forge",
                spec,
                f"{e.name}{' [' + tell + ']' if tell else ''}{' (ethereal)' if eth else ''}",
            )
        return "code", e.code, e.name

    # ------------------------------------------------------------ commands
    def resolve(
        self, commands: list[dict], selected: str | None = None, request: str = ""
    ) -> Result:
        """`request`: the player's words, to choose among several names the one the request spells out in
        full ("colossus" written for "a botd in a colossus voulge")."""
        self._none_there = False
        self._said = catalog.fold(request)
        self._raw = catalog.normalize_apostrophes(request or "").lower()
        self._slams = sum(
            1
            for c in commands
            if isinstance(c, dict) and (c.get("do") == "corrupt" or "corrupt" in c)
        )
        out = Result()
        self._info = out.info
        for cmd in commands:
            bad = check(cmd)
            if bad:
                out.asks.append(Ask(f"I could not read that request ({bad})."))
                continue
            self._pin, self._cmd = None, cmd
            m = _PIN.search(str(cmd.get("item") or ""))
            if m:  # a choice the player clicked: that copy of the item and no other
                self._pin = m.group(1)
                cmd = dict(cmd, item=cmd["item"][: m.start()])
            try:
                r = getattr(self, "_c_" + cmd["do"])(cmd, selected)
            except Refused as e:
                r = Ask(str(e))
            for x in r if isinstance(r, list) else [r]:
                (out.asks if isinstance(x, Ask) else out.steps).append(x)
        return out

    def expand(self, commands: list[dict], request: str = "") -> list[dict]:
        """The commands, one for each thing asked for: a set's name asked for whole ("the full tal rasha set",
        "3 of each key") is one command per piece, "the runes for enigma" one per rune, and an item with a base
        that is an item of its own is two items. Each is then resolved and tried in its turn."""
        self._said = catalog.fold(request)
        self._raw = catalog.normalize_apostrophes(request or "").lower()
        self._raised: set = set()
        self._filled = set()
        self._worded = {}
        out: list[dict] = []
        cmds = [c for c in commands if isinstance(c, dict)]
        if any(_PIN.search(str(c.get("item") or "")) for c in cmds):
            return cmds  # a choice the player clicked: that item, as it is
        cmds = [self._unworded(c) for c in cmds]
        # "skullders ire" written by the model as "skulldirs": the item the request names in full, not the
        # nearest guess at the model's spelling (a Skull)
        makes = [c for c in cmds if c.get("do") in ("give", "equip") and c.get("item")]
        found = {id(c): self.cat.find(str(c["item"])) for c in makes}
        weak = [c for c in makes if found[id(c)].how not in ("exact", "alias")]
        if request and len(weak) == 1:
            claimed = {
                f.entry.name
                for f in found.values()
                if f.ok and f.how in ("exact", "alias")
            }
            names = [
                n
                for n in self.named_items(request)
                if self.cat.find(n).entry.name not in claimed
            ]
            starts = {
                w[:3] for w in catalog.fold(str(weak[0]["item"])).split() if len(w) >= 3
            }
            said_n, wrote_n = (
                len(names[0].split()) if names else 0,
                len(catalog.fold(str(weak[0]["item"])).split()),
            )
            # never a shorter name than the model wrote ("stone of jordon" is not the runeword Stone)
            if (
                len(names) == 1
                and starts & {w[:3] for w in names[0].split()}
                and said_n >= wrote_n
                and (said_n >= 2 or not found[id(weak[0])].ok)
            ):
                cmds = [dict(c, item=names[0]) if c is weak[0] else c for c in cmds]
        # "act 1 and act 5 waypoints in hell": a waypoints command has no act of its own, so one command for each
        # waypoint of the acts the request names
        low = request.lower()
        if _ACT_WPS.search(low) and not any(c.get("do") == "quests" for c in cmds):
            from .ground import acts_said

            acts = acts_said(low)
            names = [raw for _, act, raw in self.t.waypoints if act + 1 in acts]
            wide: list[dict] = []
            for c in cmds:
                own = (
                    acts_said(str(c.get("waypoint", "")))
                    if c.get("do") == "waypoints"
                    else set()
                )
                if own:  # the model's "waypoint: act 1" is that act's
                    c = {k: v for k, v in c.items() if k != "waypoint"}
                mine = (
                    [raw for _, act, raw in self.t.waypoints if act + 1 in own]
                    if own
                    else names
                )
                for x in (
                    [dict(c, waypoint=n) for n in mine]
                    if c.get("do") == "waypoints" and "waypoint" not in c and mine
                    else [c]
                ):
                    if x.get("do") != "waypoints" or x not in wide:
                        wide.append(x)
            cmds = wide
        # "20 pgems: 10 rubies and 10 skulls": the gems of a request about perfect gems are perfect
        if re.search(r"\bp\s?gems?\b|\bperfect\s+gems?\b", low):
            for i, c in enumerate(cmds):
                f = (
                    self.cat.find(str(c["item"]))
                    if c.get("do") == "give" and c.get("item")
                    else None
                )
                if (
                    f
                    and f.ok
                    and f.entry.kind == "item"
                    and f.entry.code in self.t.gems
                    and len(f.entry.name.split()) == 1
                    and self.cat.find("Perfect " + f.entry.name).ok
                ):
                    cmds[i] = dict(c, item="Perfect " + f.entry.name)
        m = _RUNES_FOR.search(request.lower())
        rw = None
        if m:
            ws = m.group(1).split()
            for n in range(min(len(ws), 4), 0, -1):
                hit = self.cat.find(" ".join(ws[:n]), ("runeword",))
                if hit.ok and hit.how in ("exact", "alias"):
                    rw = hit.entry
                    break
        if rw and self.cat.runes_of(rw):
            first = next((c for c in cmds if c.get("do") == "give"), {})
            keep = {k: first[k] for k in ("character", "where") if k in first}
            runes: dict[str, int] = {}
            for r in self.cat.runes_of(rw):
                runes[r] = runes.get(r, 0) + 1
            gives = [
                {"do": "give", "item": r, **({"count": n} if n > 1 else {}), **keep}
                for r, n in runes.items()
            ]
            at = next(
                (i for i, c in enumerate(cmds) if c.get("do") in ("give", "ask")),
                len(cmds),
            )
            cmds = [c for c in cmds if c.get("do") not in ("give", "ask")]
            cmds[at:at] = gives
        # "300 vit, 2 sojs" written as 2 points in a skill called soj: a name no class has as a skill and the
        # tables have as an item is that item
        fixed: list[dict] = []
        for c in cmds:
            gives = []
            if c.get("do") == "skills" and c.get("skills"):
                for s in c["skills"]:
                    name, n = str(s.get("skill", "")), s.get("points")
                    if any(self.cat.skill(name, k) for k in range(7)):
                        continue
                    m2 = self.cat.find(name)
                    if m2.ok and m2.how in ("exact", "alias"):
                        gives.append(
                            (
                                s,
                                {
                                    "do": "give",
                                    "item": name,
                                    **(
                                        {"count": n}
                                        if isinstance(n, int) and 2 <= n <= GIVE_MAX
                                        else {}
                                    ),
                                    **(
                                        {"character": c["character"]}
                                        if "character" in c
                                        else {}
                                    ),
                                },
                            )
                        )
            if gives:
                rest = [s for s in c["skills"] if not any(s is g[0] for g in gives)]
                if rest or "all_to" in c:
                    fixed.append(
                        {
                            k: v
                            for k, v in dict(c, skills=rest).items()
                            if k != "skills" or rest
                        }
                    )
                fixed += [g[1] for g in gives]
            else:
                fixed.append(c)
        cmds = fixed
        # "a monarch with 4 sockets and a spirit in it": the runeword made in that base, not the bare base
        inside = re.search(r"\b(?:in|inside|into)\s+(?:it|that|there)\b", self._said)
        bases = [
            c
            for c in cmds
            if c.get("do") in ("give", "equip")
            and "item" in c
            and not c.get("base")
            and self.cat.base(c["item"]).ok
            and getattr(self.cat.find(c["item"]).entry, "kind", "") == "item"
        ]
        if inside and len(bases) == 1:
            before = self._said[: inside.start()].split()[-4:]
            for n in range(len(before), 0, -1):
                hit = self.cat.find(" ".join(before[-n:]), ("runeword",))
                if hit.ok and hit.how in ("exact", "alias"):
                    i = next(k for k, c in enumerate(cmds) if c is bases[0])
                    cmds[i] = {
                        k: v
                        for k, v in dict(
                            bases[0], item=" ".join(before[-n:]), base=bases[0]["item"]
                        ).items()
                        if k not in ("sockets", "count")
                    }
                    break
        # "call to arms in a crystal sword" written as the bare sword, "infinity eth thresher" as Infinity with
        # no base: the runeword and the base the request writes side by side are one item
        for i, c in enumerate(cmds):
            if c.get("do") not in ("give", "equip") or "item" not in c or c.get("base"):
                continue
            others = {
                catalog.fold(o.get(k, ""))
                for o in cmds
                if o is not c
                for k in ("item", "base")
            }
            m = self.cat.find(c["item"])
            if not m.ok or (m.how == "close" and m.entry.kind != "runeword"):
                continue
            e = m.entry
            if e.kind == "item" and self.t.items[e.code].kind in ("weapon", "armor"):
                rw = self._beside(
                    c["item"], lambda t, e=e: self._is_runeword(t, e.code)
                )
                if rw and "count" not in c:
                    cmds[i] = {
                        k: v
                        for k, v in dict(c, item=rw, base=c["item"]).items()
                        if k != "sockets"
                    }
            elif e.kind == "runeword":
                base = self._beside(
                    c["item"],
                    lambda t, e=e: (
                        self._is_base_for(t, e) and catalog.fold(t) not in others
                    ),
                )
                if base:
                    cmds[i] = dict(c, base=base)
        for c in cmds:
            if c.get("do") == "stats":
                into = [k for k in _ATTRS if c.get(k) == REST_POINTS]
                if into and any(k in _STAT_KEYS and c[k] != REST_POINTS for k in c):
                    out.append({k: v for k, v in c.items() if k not in into})
                    out.append(
                        {
                            "do": "stats",
                            into[0]: REST_POINTS,
                            **(
                                {"character": c["character"]}
                                if "character" in c
                                else {}
                            ),
                        }
                    )
                    continue
            if (
                c.get("do") in ("give", "equip")
                and c.get("base")
                and not self.cat.base(c["base"]).ok
                and self._whole(c["base"])
                and self.cat.pieces(c["base"])
            ):
                c = {
                    k: v for k, v in dict(c, item=c["base"]).items() if k != "base"
                }  # item "griswold", base "griswold set"
            if (
                c.get("do") in ("give", "equip")
                and "item" in c
                and not c.get("base")
                and self._whole(c["item"])
                and self.cat.pieces(c["item"])
                and self._qualities(c, "item", None)
            ):  # "an unid tal rasha set": one question for the set, not one a piece
                out.append(c)
                continue
            if (
                c.get("do") in ("give", "equip")
                and "item" in c
                and not c.get("base")
                and not self._single(c["item"], c.get("count", 1))
                and (self._whole(c["item"]) or self._group_only(c["item"]))
            ):
                es = self.cat.pieces(c["item"])
                if es:
                    one = {
                        k: v
                        for k, v in c.items()
                        if k not in ("slot",) and (k != "count" or es[0].kind == "item")
                    }
                    out += [dict(one, item=e.name) for e in es]
                    continue
            two = (
                self._two_items(c)
                if c.get("do") in ("give", "equip") and "item" in c
                else None
            )
            out += two or [c]

        # "a cta in a crystal sword and a spirit shield" written as two Call to Arms: an item the request names
        # once is made once (the one with a base)
        def once(c):
            name = catalog.fold(c.get("item", ""))
            return (
                c.get("do") in ("give", "equip")
                and name
                and "base" not in c
                and "count" not in c
                and f" {self._said} ".count(f" {name} ") == 1
                and any(
                    o is not c
                    and o.get("do") == c["do"]
                    and catalog.fold(o.get("item", "")) == name
                    and "base" in o
                    for o in out
                )
            )

        return self._with_fillers([c for c in out if not once(c)])

    # ------------------------------------------------------------ gems, runes and jewels in a new item
    def _is_filler(self, name: str) -> bool:
        """`name` is a gem, skull, rune or jewel that goes in a socket (also one of several of a name: a facet)."""
        q = catalog.fold(name)
        if q in ("eth", "ethereal"):
            return False  # a word about the item, not the Eth Rune
        if q.split()[-1:] in (["facet"], ["facets"]):
            return True  # "fire facet": which one is asked when it goes in
        m = self.cat.find(name)
        es = [m.entry] if m.ok else m.choices if m.how in ("exact", "alias") else []
        return bool(es) and all(
            (e.kind == "item" and e.code in self.t.gems and m.how != "close")
            or (
                e.kind in ("item", "unique")
                and m.how in ("exact", "alias")
                and self.t.is_type(e.code, "jewl")
            )
            for e in es
        )

    def _filler_piece(self, text: str) -> list[tuple[str, int | None]]:
        """ "2 ber runes" -> [("ber runes", 2)], "tal thul" -> [("tal", 1), ("thul", 1)], a plural without a number
        -> None as its count; [] when the piece is not only things that go in a socket."""
        ws, n = _IN_IT.sub(" ", text).split(), None
        while ws and (ws[0].isdigit() or ws[0] in _FEW or ws[0] in _FILLER):
            w = ws.pop(0)
            n = int(w) if w.isdigit() else _FEW.get(w, n)
        name = " ".join(ws)
        if not name or n == 0:
            return []
        if n is None and ws[1:] and all(w == "eth" or self._is_filler(w) for w in ws):
            return [(w, 1) for w in ws]  # "ber ber ber", "tal eth": a rune a word
        if self._is_filler(name):
            return [(name, n or (None if name.endswith("s") else 1))]
        names = self.listed(name) if n is None else []
        return [(x, 1) for x in names] if all(map(self._is_filler, names)) else []

    def _fillers_said(self, cmd: dict, entry) -> dict | None:
        """What the "with ..." clause of this new item puts in its sockets: {"names": [(name, count or None)],
        "all": they fill every socket, "each": they go in each of several items, "rest": the request without
        them}. Stats and socket counts beside them are left to their own reading; another item ends them."""
        raw = self._raw
        for m in _FILL_WITH.finditer(raw):
            before = raw[: m.start()]
            cuts = list(_ITEM_CUT.finditer(before))
            ws = catalog.fold(before[cuts[-1].end() :] if cuts else before).split()
            if not any(
                self._says_item(ws[i:], cmd["item"], entry) for i in range(len(ws))
            ):
                continue
            after = raw[m.end() :]
            stop, into = _FILL_END.search(after), _IN_IT.search(after)
            end = min(
                stop.start() if stop else len(after),
                len(after) if (at := self._names_end(after)) is None else at,
            )
            if into and into.start() <= end:
                end = into.start()
            else:
                into = None
            names, last, pos, how = [], 0, 0, m["how"]
            for sep in [*_FILL_SEP.finditer(after, 0, end), None]:
                piece = after[pos : sep.start() if sep else end].strip()
                got = self._filler_piece(piece)
                if got:
                    names += got
                    last = sep.start() if sep else into.end() if into else end
                elif not re.search(rf"\b\d*{_SOCK}\b", piece) and (
                    _FILL_OTHER.match(piece + " ")
                    or self.cat.find(piece).how in ("exact", "alias")
                ):
                    break
                if sep:
                    pos, how = sep.end(), sep["how"] or how
            if names:
                return {
                    "names": names,
                    "all": how == "filled" or bool(into and into["all"]),
                    "each": bool(into and into["each"]),
                    "rest": before + " , " + after[last:],
                }
        return None

    def _same_new(self, a: dict, b: dict) -> bool:
        """Two commands name the same item."""
        if catalog.fold(a["item"]) == catalog.fold(b["item"]):
            return True
        x, y = (self.cat.find(self._mend(dict(c))["item"]) for c in (a, b))
        return x.ok and y.ok and x.entry == y.entry

    def _with_fillers(self, cmds: list[dict]) -> list[dict]:
        """The commands, with an edit that fills the sockets after each new item whose clause names fillers, and
        the item made with the sockets they need. A question stands for an item they do not fit in."""
        out = list(cmds)
        for c in cmds:
            if (
                not any(x is c for x in out)
                or c.get("do") not in ("give", "equip")
                or not c.get("item")
                or "base" in (made := self._mend(dict(c)))
            ):
                continue
            m = self.cat.find(made["item"])
            es = [m.entry] if m.ok else m.choices
            if not es or any(
                e.kind == "runeword"
                or (
                    e.kind == "item"
                    and self.t.items[e.code].kind not in ("weapon", "armor")
                )
                for e in es
            ):
                continue
            entry = m.entry if m.ok else None
            edit = next((e for x, e in self.new_fills(out) if x is c), None)
            said = self._fillers_said(c, entry)
            if not said:
                if edit and "sockets" not in c:  # "a shako and put a ber in it"
                    at = next(i for i, x in enumerate(out) if x is c)
                    out[at] = dict(c, sockets=len(edit["fill"]))
                continue
            twins = [
                x
                for x in out
                if x is not c
                and x.get("do") in ("give", "equip")
                and x.get("item")
                and self._same_new(x, c)
            ]
            got = (
                "I can fill the sockets of one new item at a time. Ask for one "
                f"{entry.name if entry else c['item']} with what goes in it, then for the next."
                if c.get("count", 1) > 1 or twins or said["each"]
                else self._fill_plan(c, entry, said)
            )
            names = {
                f.entry.name for n, _ in said["names"] if (f := self.cat.find(n)).ok
            }
            loose = {  # "... and a perfect topaz": one more, beside the one in the socket
                f.entry.name
                for p in re.split(r",|&|\+|\band\b|\bplus\b", said["rest"])
                for n, _ in self._filler_piece(p.strip())
                if (f := self.cat.find(n)).ok
            }
            self._filled |= names - loose
            if isinstance(got, str) and entry:
                self._filled.add(entry.name)  # asked back, not left out
            drop = [*twins, *([edit] if edit else [])]
            extra: dict[str, list] = {}
            for x in out:
                if x.get("do") in ("give", "equip") and x.get("item"):
                    f = self.cat.find(x["item"])
                    if f.ok and f.entry.name in names:
                        extra.setdefault(f.entry.name, []).append(x)
            for name, xs in extra.items():
                drop += xs[:-1] if name in loose else xs
            new = [{"do": "ask", "question": got}] if isinstance(got, str) else got
            out = [
                y
                for x in out
                if not any(x is d for d in drop)
                for y in (new if x is c else [x])
            ]
        return out

    def _fill_plan(self, c: dict, entry, said: dict) -> list[dict] | str:
        """The new item with the sockets its fillers need and the edit that fills them, or why that cannot be."""
        label = entry.name if entry else c["item"]
        # a count only when the player gave one, not the model's own guess
        asked = c.get("sockets")
        if not SOCK_COUNT.search(self._raw) and not MAX_SOCK.search(self._raw):
            asked = None
        kind = what = None
        if entry:
            kind, what, _ = self._spec(entry, c, None)

        def have(n) -> int:
            """The sockets a new one gets when `n` (or "max") are asked for, 0 when it cannot have them."""
            r = self._sockets(kind, what, dict(c, sockets=n), label)
            if isinstance(r, Ask) or "sockets" not in r[2]:
                return 0
            return int(re.match(r"\d+", r[1]).group())

        most = have(MAX_SOCKETS) if entry else 6
        if not most:
            return f"{label} cannot have sockets, so nothing can go in it."
        need = sum(n or 0 for _, n in said["names"])
        rest = [name for name, n in said["names"] if n is None]
        total = most if asked == MAX_SOCKETS else asked
        if rest:
            if total is None and said["all"] and entry:
                total = most
                if kind == "forge":  # as many as it has without a corruption
                    pv = self.mgr.run("forge_preview", {"spec": what})
                    total = pv["spec"].get("sockets") or max(
                        self._plain_sockets(what, pv.get("max_sockets") or 0), default=0
                    )
            if len(rest) > 1 or not total:
                return f"How many {' and how many '.join(rest)} go in {label}? Say a number for each."
            need = max(total, need + 1)
        total = need if total is None else total
        if need > total or (total != most and entry and not have(total)):
            return (
                f"{need} do not fit in {label} with {_socks(total)}."
                if need > total
                else f"{label} cannot have {_socks(total)}."
            ) + f" The most it can have is {most}."
        left = need - sum(n or 0 for _, n in said["names"])
        fill = [x for x, n in said["names"] for _ in range(left if n is None else n)]
        new = dict(c, sockets=asked or total)
        stats = self._asked_stats(c, entry) if entry else []
        if stats:  # a question's button sends the command without the request
            new["set"] = stats
        who = {"character": c["character"]} if "character" in c else {}
        return [new, {"do": "edit", "item": c["item"], "fill": fill, **who}]

    def new_fills(self, cmds: list[dict]) -> list[tuple[dict, dict]]:
        """(the give or equip of one new item, the later edit that fills its sockets): the edit is of the item just
        made, whatever else of that name the character has. Not when the request says whose item it fills ("give me
        a shako and put a ber in my shako")."""
        m = FILL_RE.search(self._raw)
        own = ""
        if m and m["own"] not in ("the", "its"):
            own = catalog.fold(m["y"])
        out = []
        for i, e in enumerate(cmds):
            if e.get("do") != "edit" or not e.get("fill") or not e.get("item"):
                continue
            makes = [
                c
                for c in cmds[:i]
                if c.get("do") in ("give", "equip")
                and c.get("item")
                and not c.get("base")
                and self._same_new(c, e)
            ]
            f = self.cat.find(e["item"])
            if (
                len(makes) == 1
                and makes[0].get("count", 1) == 1
                and not (f.ok and f.entry.kind == "runeword")
                and not (own and self._says_item(own.split(), e["item"], f.entry))
            ):
                out.append((makes[0], e))
        return out

    def _makes(self, rw: catalog.Entry, code: str) -> bool:
        """The runeword has a row for that base."""
        rows = {
            x["id"]
            for x in forge.options(self.t, "runeword", "", base=code, limit=500)[
                "results"
            ]
        }
        return any(i in rows for i in rw.ids)

    def _is_runeword(self, text: str, base_code: str) -> bool:
        m = self.cat.find(text, ("runeword",))
        return m.ok and m.how in ("exact", "alias") and self._makes(m.entry, base_code)

    def _is_base_for(self, text: str, rw: catalog.Entry) -> bool:
        """`text` is a base by its own or a short name (not a unique's short name: "shako"), and `rw` is made in it."""
        m = self.cat.find(text)
        return (
            m.ok
            and m.how in ("exact", "alias")
            and m.entry.kind == "item"
            and self.t.items[m.entry.code].kind in ("weapon", "armor")
            and self._makes(rw, m.entry.code)
        )

    def _beside(self, text: str, test) -> str | None:
        """The words written directly before or after `text` in the request (small words between them skipped)
        that `test` accepts, the longest first. `text` is found by its words, a letter or two off allowed."""
        ws, rs = catalog.fold(text).split(), self._said.split()

        def same(a, b):
            return (
                a == b
                or catalog._singular(a) == b
                or (min(len(a), len(b)) >= 5 and catalog._alike(a, b))
            )

        def skip(w):
            return (
                w in _BESIDE_SKIP
                or re.fullmatch(r"[0-6](?:os|soc|sox)?", w) is not None
            )

        for i in range(len(rs) - len(ws) + 1):
            if not all(same(a, b) for a, b in zip(rs[i : i + len(ws)], ws)):
                continue
            j = i
            while j > 0 and skip(rs[j - 1]):
                j -= 1
            for n in range(min(4, j), 0, -1):
                if test(" ".join(rs[j - n : j])):
                    return " ".join(rs[j - n : j])
            k = i + len(ws)
            while k < len(rs) and skip(rs[k]):
                k += 1
            for n in range(min(4, len(rs) - k), 0, -1):
                if test(" ".join(rs[k : k + n])):
                    return " ".join(rs[k : k + n])
        return None

    def unclaimed(self, request: str, commands: list[dict]) -> list[dict]:
        """Items a request of several parts names in a part of their own that no command covers ("whirly: 99,
        500 str, grief pb" read without the Grief): a give for each. A part counts only when it is nothing but an
        item's own or short name (with a count, "eth", a runeword's base)."""
        from . import ground

        self._said = catalog.fold(request)
        parts = [
            p.strip()
            for p in re.split(
                r"[,;]|\band\b|\bplus\b|\bthen\b|\balso\b|&|\+", request.lower()
            )
            if p.strip()
        ]
        if any(
            c.get("do") == "new_character" for c in commands
        ):  # "a new amazon called Javvy with a titans"
            parts = [
                q.strip() for p in parts for q in re.split(r"\bwith\b", p) if q.strip()
            ]
        if (
            len(parts) < 2
            or ground.fill_request(request)
            or _RUNES_FOR.search(request.lower())
        ):
            return []

        def entry(cmd):
            c = self._mend(dict(cmd))
            m = self.cat.find(c["item"])
            if not m.ok:
                return None
            # its own or a short name; a rune or gem also by its first word ("2 ber")
            first = (
                m.how == "words"
                and m.entry.kind == "item"
                and m.entry.code in self.t.gems
                and catalog.fold(m.entry.name).split()[0]
                == catalog._singular(catalog.fold(c["item"]))
            )
            return m.entry.name if m.how in ("exact", "alias") or first else None

        def any_way(
            cmd,
        ):  # what a command's item is, however it was found (a misspelt name too)
            m = self.cat.find(self._mend(dict(cmd))["item"])
            return m.entry.name if m.ok else None

        have = {
            f(c)
            for c in commands
            if c.get("do") in ("give", "equip", "edit", "remove", "corrupt", "move")
            and "item" in c
            for f in (entry, any_way)
        } | {catalog.fold(c.get("base", "")) for c in commands}
        have |= self._filled  # "with 25 all res and 2 ber runes": in its sockets
        out = []
        for p in parts:
            p = re.sub(r"^.*:\s*", "", p)
            alts = ground.plain_requests(p, self.cat)
            if (
                not alts
                or alts[0][0].get("do") != "give"
                or re.search(r"\d{3,}|\b(?:my|his|her|level|lvl)\b", p)
            ):
                continue
            cmd = alts[0][0]
            ws = catalog._singular(catalog.fold(cmd["item"])).split()
            if (
                len(ws) > 4
                or any(w in fw for w in ws for fw in ground._FIELD_WORDS.values())
                or all(
                    w in catalog.KIND_WORDS
                    or w in ("gold", "rune", "gem", "charm", "jewel")
                    for w in ws
                )
            ):
                continue  # "500 str" is an attribute; "amulet and belt" names kinds of one owner's items
            if any(c.get("do") == "skills" for c in commands) and any(
                self.cat.skill(cmd["item"], k) for k in range(7)
            ):
                continue  # "bone spear" beside other skills is the skill, not Bone made in a Spear
            name = entry(cmd)
            if (
                name
                and "Perfect " + name in have
                and re.search(r"\bp\s?gems?\b|\bperfect\s+gems?\b", request.lower())
            ):
                continue  # "20 pgems: 10 rubies": the rubies are the perfect ones already made
            if name and name not in have and catalog.fold(cmd["item"]) not in have:
                have.add(name)
                out.append(cmd)
        return out

    def known(self, text: str, request: str) -> bool:
        """`text` names something the tables have, by more than a spelling that looks alike: an item, a runeword
        with its base ("grief pb"), a set or group asked for whole."""
        from . import ground

        self._said = catalog.fold(request)
        if all(
            any(w in ws for ws in ground.CLASS_WORDS.values())
            for w in catalog.fold(text).split()
        ):
            return False  # "another sorc" is about a character, not the item with that word in its name
        cmd = self._mend({"do": "give", "item": text})
        m = self.cat.find(cmd["item"])
        return (
            (m.ok and m.how != "close")
            or bool(m.choices)
            or (self._whole(text) and bool(self.cat.pieces(text)))
            or self._group_only(text)
        )

    def named_items(self, request: str) -> list[str]:
        """The uniques, set items and runewords a longer sentence names by their own or a short name ("my buddy
        has a griffons and i want one too"), as the player wrote them; not one the player calls theirs."""
        rs = catalog.fold(request).split()
        out, i = [], 0
        while i < len(rs):
            for n in range(min(4, len(rs) - i), 0, -1):
                text = " ".join(rs[i : i + n])
                m = self.cat.find(text)
                if (
                    m.ok
                    and m.how in ("exact", "alias")
                    and m.entry.kind in ("unique", "set", "runeword")
                    and (
                        i == 0 or rs[i - 1] not in ("my", "his", "her", "your", "their")
                    )
                ):
                    out.append(text)
                    i += n - 1
                    break
            i += 1
        return out

    def close(self, text: str) -> bool:
        """`text` is one short name a letter or two off an item's ("enimga", "arachnid mash")."""
        m = self.cat.find(text)
        return m.ok and m.how == "close" and len(text.split()) <= 3

    def skills_named(self, selected: str | None, request: str) -> bool:
        """The request names a skill of the selected character with points for it."""
        self._said = catalog.fold(request)
        who = self._who({}, selected)
        return not isinstance(who, Ask) and bool(self._skills_said(who))

    def listed(self, text: str) -> list[str]:
        """ "shako arach soj", "enigma, hoto and a spirit": the names in a request that is nothing but names,
        each one the tables know by its own or a short name. Empty unless every word belongs to one."""
        from . import ground

        ws = [
            w
            for w in re.split(
                r"[\s,;/+&]+", catalog.normalize_apostrophes(text).lower()
            )
            if w and w not in ("and", "a", "an", "the", "plus")
        ]
        if any(w in ("eth", "ethereal") for w in ws):
            return []  # a word about an item, not the Eth Rune in a list
        whole = self.cat.find(" ".join(ws))
        if whole.ok and whole.how != "close":
            return []  # "arachnid mesh belt", "harlequin crest shako": one item said with more words
        out, kinds, i = [], [], 0
        while i < len(ws):
            # the tables know "sorc" by a Corrupted Sorceress's Ear: a class word is no item of its own, only
            # the class of the torch it stands before ("anni sorc torch", "paladin hellfire torch")
            cls = re.sub(r"'s$|(?<=s)'$", "", ws[i])
            if any(cls in words for words in ground.CLASS_WORDS.values()):
                end = i + (2 if ws[i + 1 : i + 2] == ["hellfire"] else 1)
                if ws[end : end + 1] != ["torch"]:
                    return []  # not a plain list of item names
                # "sorc's torch": the grounding pass reads whose it is from the request, the item is the torch
                out.append(" ".join(ws[i + (cls != ws[i]) : end + 1]))
                kinds.append("")
                i = end + 1
                continue
            for n in range(min(4, len(ws) - i), 0, -1):
                m = self.cat.find(" ".join(ws[i : i + n]))
                if m.ok and (
                    m.how in ("exact", "alias", "kind")
                    or (m.how == "words" and m.entry.kind == "item")
                ):
                    out.append(" ".join(ws[i : i + n]))
                    kinds.append(
                        "runeword"
                        if m.entry.kind == "runeword"
                        else "base"
                        if m.entry.kind == "item"
                        and self.t.items[m.entry.code].kind in ("weapon", "armor")
                        else ""
                    )
                    i += n
                    break
            else:
                return []
        if any({a, b} == {"runeword", "base"} for a, b in zip(kinds, kinds[1:])):
            return []  # "grief pb", "spirit monarch": a runeword in its base is one item, the model's to read
        return out if len(out) > 1 else []

    def _group_only(self, text: str) -> bool:
        """`text` is a group's name in the plural and no item's ("uber keys", "organs", "essences"): all of it."""
        q = catalog.fold(text)
        return (
            catalog._singular(q) != q
            and bool(self.cat.group(q))
            and not self.cat.find(q).ok
        )

    def _single(self, text: str, count: int = 1) -> bool:
        """`text` is one plain item by its name ("ber", "jah rune") and no group's: "3 each of ber jah and lo"
        asks for runes, not for the set whose name starts with ber."""
        m = self.cat.find(text)
        if (
            not (
                m.ok and m.how in ("exact", "alias", "words") and m.entry.kind == "item"
            )
            or self.cat.group(text) is not None
        ):
            return False
        ws = set(
            catalog.fold(text).split()
        )  # "each tal piece": a word of a set's own name is the set
        return count > 1 or not any(
            e.kind == "set"
            and ws <= set(catalog.fold(f"{e.group or ''} {e.name}").split())
            for e in self.cat.entries
        )

    def _whole(self, text: str) -> bool:
        """The player asks for all of what `text` names: the words stand in the request beside "full", "whole",
        "each", "every", "all", "set" ("sigons full set", "3 of each key"), or have such a word in them."""
        ws, rs = catalog.fold(text).split(), self._said.split()
        if any(w in catalog.WHOLE_WORDS for w in ws):
            return True
        for i in range(len(rs) - len(ws) + 1):
            if (
                rs[i : i + len(ws)] == ws
                or [catalog._singular(w) for w in rs[i : i + len(ws)]] == ws
            ):
                near = rs[max(0, i - 2) : i] + rs[i + len(ws) : i + len(ws) + 2]
                if any(w in catalog.WHOLE_WORDS for w in near):
                    return True
        return False

    def _c_ask(self, cmd, selected):
        return Ask(cmd["question"])

    def _c_level(self, cmd, selected):
        who = self._who(cmd, selected)
        if isinstance(who, Ask):
            return who
        level = cmd["level"]
        up = _LEVELS_UP.search(self._said) or _PLUS_LEVELS.search(
            getattr(self, "_raw", "") or ""
        )
        if up:  # "5 more levels": on top of the level the character has, once
            if who in getattr(self, "_raised", set()):
                return []
            getattr(self, "_raised", set()).add(who)
            word = next((v.strip() for v in up.groupdict().values() if v), "1")
            cur = int(self._summary(who)["summary"]["level"])
            if cur >= 99:
                return Ask(f"{who} is level 99 already, the highest there is.")
            n = int(word) if word.isdigit() else _FEW.get(word, 1)
            level = min(cur + n, 99)
            cut = f" (not {cur + n}: 99 is the highest level)" if cur + n > 99 else ""
            return Step(
                "set_level",
                {"name": who, "level": level, "grant_points": True},
                f"{who}: level {cur} + {n} = {level}{cut}, with the stat and skill points of the new levels",
            )
        cur = int(self._summary(who)["summary"]["level"])
        if level == cur:
            made = any(
                isinstance(c, dict)
                and c.get("do") == "new_character"
                and catalog.fold(str(c.get("name", ""))) == catalog.fold(who)
                for c in getattr(self, "_cmds", None) or ()
            )
            # "make a level 90 paladin" read as two commands: the new character has the level, nothing to ask
            return [] if made else Ask(f"{who} is level {cur} already.")
        if level < cur:
            return Step(
                "set_level",
                {"name": who, "level": level, "grant_points": True},
                f"{who}: level {cur} -> {level} (the stat and skill points, life and mana the higher "
                "levels gave stay: 'respec my stats' and 'reset my skills' give spent points back)",
            )
        return Step(
            "set_level",
            {"name": who, "level": level, "grant_points": True},
            f"{who}: level {level} (with the stat and skill points of the new levels)",
        )

    def _c_stats(self, cmd, selected):
        who = self._who(cmd, selected)
        if isinstance(who, Ask):
            return who
        want = {_STAT_KEYS[k]: v for k, v in cmd.items() if k in _STAT_KEYS}
        into = [k for k, v in want.items() if v == REST_POINTS]
        if into:  # "put everything into vitality": the stat points the character has to spend now, all of them
            now = self._summary(who)["stats"]
            pts = int(now.get("statpts") or 0)
            if pts <= 0:
                return Ask(f"{who} has no stat points left to spend.")
            attr = into[0]
            cur = int(now.get(attr, 0))
            top = (1 << self.t.stat(attr).csv_bits) - 1
            pools = _POOLS_BY_STAT.get(attr, ())
            if pools:
                ch = self.mgr.load_char(who)[1]
                cs = ch.tables.charstat(ch.class_id)
                for mx, _cur_col, col, _word in pools:
                    per = int(cs.get(col, "0") or 0) << 6
                    if per > 0:
                        top = min(
                            top,
                            cur
                            + max(
                                0,
                                ((1 << self.t.stat(mx).csv_bits) - 1 - ch._raw(mx))
                                // per,
                            ),
                        )
            if cur >= top:
                return Ask(
                    f"{who}'s {attr} is already at {cur:,}, the most a save can hold."
                )
            spend = min(pts, top - cur)
            new = cur + spend
            left = pts - spend
            gains = "".join(
                ", " + w for w in charview.stat_gain_words(self.mgr, who, {attr: new})
            )
            line = (
                f"{who}: {attr} {new} (all {pts} stat points still to spend){gains}"
                if left == 0
                else f"{who}: {attr} {new} ({spend} of the {pts} stat points to spend, "
                f"{left} left: {new:,} is the most a save holds){gains}"
            )
            return [
                Step(
                    "set_stats",
                    {"name": who, attr: new, "statpts": left},
                    line,
                )
            ]
        if not want:
            read = self._skills_said(
                who
            )  # "20 in whirlwind" read as an attribute: a skill's name is a skill
            if read:
                return self._c_skills(
                    {"do": "skills", "skills": read, "character": who}, selected
                )
            return Ask("Which stats, and to what?")
        have = self._summary(who)["stats"]
        if cmd.get("add"):
            want = {k: have.get(k, 0) + v for k, v in want.items()}
        elif cmd.get("lower"):
            want = {
                k: (have.get(k, 0) - v) if k in _ATTRS else max(have.get(k, 0) - v, 0)
                for k, v in want.items()
            }
        # an attribute brought down is a respec of that attribute: the points come back (never below the base)
        down = {
            k: have.get(k, 0) - v
            for k, v in want.items()
            if k in _ATTRS and v < have.get(k, 0)
        }
        want = {
            k: v
            for k, v in want.items()
            if k not in down and not (k in _ATTRS and v == have.get(k, 0))
        }
        respec_out = self._respec_step(who, {"lower": down}) if down else None
        from .ground import rest_into

        later = ()
        for i, o in enumerate(self._cmds):
            if o is cmd:
                later = self._cmds[i + 1 :]
                break
        has_rest = bool(rest_into(self._said)) or any(
            isinstance(o, dict)
            and o.get("do") == "stats"
            and any(o.get(k) == REST_POINTS for k in _ATTRS)
            and self._who(o, selected) == who
            for o in later
        )
        if has_rest and "statpts" not in want:
            # "156 str and the rest into vitality": beside "the rest", a raise is paid from the points to spend
            up = sum(
                v - have.get(k, 0)
                for k, v in want.items()
                if k in _ATTRS and v > have.get(k, 0)
            )
            if up > 0:
                refund = 0
                if down and isinstance(respec_out, Step):
                    _, got = charview.respec_words(self.mgr, who, {"lower": down})
                    refund = int(got.get("stat_points_added", got["stat_points"]))
                avail_pts = int(have.get("statpts") or 0) + refund
                new_pts = max(avail_pts - up, 0)
                if new_pts != avail_pts:
                    want["statpts"] = new_pts
        out = []
        if respec_out is not None:
            out.append(respec_out)
        words = {v: k.replace("_", " ") for k, v in _STAT_KEYS.items()}
        if want:
            out.append(
                Step(
                    "set_stats",
                    {"name": who, **want},
                    f"{who}: "
                    + ", ".join(
                        [f"{words[k]} {v}" for k, v in want.items()]
                        + charview.stat_gain_words(self.mgr, who, want)
                    ),
                )
            )
        return out or Ask(f"{who}'s stats are already that.")

    def _c_respec(self, cmd, selected):
        who = self._who(cmd, selected)
        if isinstance(who, Ask):
            return who
        what = cmd["what"]
        return self._respec_step(
            who,
            {"skills": what in ("skills", "both"), "stats": what in ("stats", "both")},
        )

    def _respec_step(self, who: str, how: dict):
        """A respec step whose line says what comes back, worked out on the character as it is now."""
        said, got = charview.respec_words(self.mgr, who, how)
        if not got["skill_points"] and not got["stat_points"]:
            return Ask(
                f"{who} has no points spent there to give back."
                + (
                    ""
                    if not how.get("lower")
                    else " " + "; ".join(said).capitalize() + "."
                )
            )
        return Step("respec", {"name": who, **how}, f"{who}: " + "; ".join(said))

    _TREE_FILLER = {
        "skill",
        "skills",
        "spell",
        "spells",
        "tree",
        "trees",
        "tab",
        "tabs",
        "page",
        "all",
        "every",
        "each",
        "my",
        "the",
        "of",
        "and",
        "her",
        "his",
        "their",
        "whole",
        "entire",
        "full",
        "everything",
        "in",
        "on",
        "to",
        "max",
    }

    @staticmethod
    def _tree_word(a: str, b: str) -> bool:
        """One word of a tree's name in the player's spelling: "light" for Lightning, "trap" for Traps, "warcry"."""
        if a == b:
            return True
        if min(len(a), len(b)) >= 4 and (a.startswith(b) or b.startswith(a)):
            return True
        n = 0
        while n < min(len(a), len(b)) and a[n] == b[n]:
            n += 1
        return n >= 5

    def _trees_named(
        self, words: str, cid: int
    ) -> tuple[list[tuple[int, str]], list[tuple[int, str]]]:
        """The skill trees (tabs, Tables.skill_tree) whose name a word of `words` says: the class's own as
        (page, tab name), and other classes' as (class id, tab name)."""
        ws = [w for w in catalog.fold(words).split() if w not in self._TREE_FILLER]
        own, other = [], []
        for c in range(len(TABLE_CLASSES)):
            for tab in self.t.skill_tree(c)["tabs"]:
                tws = [
                    w
                    for w in catalog.fold(tab["name"]).split()
                    if w not in self._TREE_FILLER
                ]
                n = sum(any(self._tree_word(w, t) for w in ws) for t in tws)
                if n:
                    (own if c == cid else other).append(
                        (
                            n,
                            (tab["page"], tab["name"])
                            if c == cid
                            else (c, tab["name"]),
                        )
                    )
        # "offensive auras" is the one of the two aura trees whose every word it says; "auras" alone is either
        best = max((n for n, _ in own), default=0)
        return [x for n, x in own if n == best], [x for _, x in other]

    def _tree_only(self, words: str, cid: int) -> bool:
        """Every word of `words` is a word of the one tree of the class it names ("cold", "fire" for Fire
        Skills; not "meteor fireball")."""
        own, _ = self._trees_named(words, cid)
        if len(own) != 1:
            return False
        tws = [w for w in catalog.fold(own[0][1]).split() if w not in self._TREE_FILLER]
        ws = [w for w in catalog.fold(words).split() if w not in self._TREE_FILLER]
        return bool(ws) and all(any(self._tree_word(w, t) for t in tws) for w in ws)

    def _tree_said(self, cid: int) -> str | None:
        """A tree the request names beside "skills", "spells" or "tree" ("all my lightning skills", "my cold
        tree", "combat skills"), of any class: read when the model wrote every skill of the class instead."""
        rs = self._said.split()
        for i, w in enumerate(rs):
            if w in self._TREE_FILLER or not any(
                x in ("skill", "skills", "spell", "spells", "tree", "trees", "tab")
                for x in rs[i + 1 : i + 4]
            ):
                continue
            own, other = self._trees_named(w, cid)
            if own or other:
                return w
        return None

    def _tree(
        self, words: str, points: int, who: str, cid: int, cmd: dict
    ) -> tuple[int, str] | Ask:
        """The one tree of `who`'s class that `words` names, as (page, tab name); else a question that names
        the class's trees, each a choice that sets that tree to `points`."""
        own, other = self._trees_named(words, cid)
        tabs = [t["name"] for t in self.t.skill_tree(cid)["tabs"]]
        base = {k: v for k, v in cmd.items() if k not in ("skills", "all_to", "tree")}
        choices = [(n, dict(base, tree={"tree": n, "points": points})) for n in tabs]
        if len(own) == 1:
            return own[0]
        cls = TABLE_CLASSES[cid]
        cls = ("an " if cls[0] in "AEIOU" else "a ") + cls
        if own:
            return self._ask(
                f'"{words}" could be several of {who}\'s skill trees. Which one?',
                [c for c in choices if c[0] in [n for _, n in own]],
            )
        if other:
            names = sorted({TABLE_CLASSES[c] for c, _ in other})
            return self._ask(
                f'"{words}" is a {" or ".join(names)} skill tree. {who} is {cls}; {who}\'s trees are '
                f"{', '.join(tabs[:-1])} and {tabs[-1]}. Which one?",
                choices,
            )
        return self._ask(
            f'{who} is {cls} and has no skill tree called "{words}". {who}\'s trees are '
            f"{', '.join(tabs[:-1])} and {tabs[-1]}. Which one?",
            choices,
        )

    def _skills_elsewhere(self, cmd: dict, who: str, cid: int, selected) -> set:
        """The ids of the skills another skills command of the request names for the same character: "max
        blizzard, 1 point in teleport" is a total and an add, and neither takes the other's skill again."""
        out: set = set()
        for c in self._cmds:
            if (
                c is cmd
                or not isinstance(c, dict)
                or c.get("do") != "skills"
                or not c.get("skills")
                or self._who(c, selected) != who
            ):
                continue
            for s in c["skills"]:
                hit = self.cat.skill(str(s.get("skill", "")), cid)
                if isinstance(hit, tuple):
                    out.add(str(hit[0]))
        return out

    def _c_skills(self, cmd, selected):
        who = self._who(cmd, selected)
        if isinstance(who, Ask):
            return who
        cid = self._class_id(who)
        elsewhere = self._skills_elsewhere(
            cmd, who, cid, selected
        )  # before `cmd` is a copy of itself below
        skills, said = {}, []
        tree = cmd.get("tree")
        if not isinstance(tree, dict) and not cmd.get("skills"):
            # "max all my lightning skills" written as every skill of the class (or as nothing): the tree the
            # request names, with the points written, else 20 for "max"
            w = self._tree_said(cid)
            pts = cmd.get("all_to", 20 if "max" in self._said.split() else None)
            if w and pts is not None:
                tree = {"tree": w, "points": pts}
                cmd = dict({k: v for k, v in cmd.items() if k != "all_to"}, tree=tree)
        if not isinstance(tree, dict):
            # "max my cold tree" written as a skill called "cold tree": the tree, when no skill has that name
            # "max cold" (a tree's bare name, which ground writes as a skill when no tree word is beside it): the
            # class's one tree of that name, when it is no skill of any class
            for s in cmd.get("skills", []):
                if self.cat.skill(s["skill"], cid) is None and (
                    any(
                        x in s["skill"].lower().split()
                        for x in ("tree", "trees", "skills", "spells", "tab")
                    )
                    and any(self._trees_named(s["skill"], cid))
                    or not self.cat.skill_elsewhere(s["skill"], cid)
                    and self._tree_only(s["skill"], cid)
                ):
                    tree = {"tree": s["skill"], "points": s["points"]}
                    cmd = dict(
                        cmd, skills=[x for x in cmd["skills"] if x is not s], tree=tree
                    )
                    break
        if isinstance(tree, dict):
            got = self._tree(str(tree["tree"]), tree["points"], who, cid, cmd)
            if isinstance(got, Ask):
                return got
            page, tab = got
            on = [
                sid
                for sid, p in self.t.skill_tree(cid)["skills"].items()
                if p["page"] == page
            ]
            for sid in on:
                skills[str(sid)] = tree["points"]
            said.append(f"{tab} (all {len(on)} skills) {tree['points']}")
        for s in cmd.get("skills", []):
            hit = self.cat.skill(s["skill"], cid)
            if hit is None:
                cls = TABLE_CLASSES[cid]
                cls = ("an " if cls[0] in "AEIOU" else "a ") + cls
                other = self.cat.skill_elsewhere(s["skill"], cid)
                if other:
                    o = TABLE_CLASSES[other[0]]
                    return Ask(
                        f'"{s["skill"]}" is {other[1]}, {"an" if o[0] in "AEIOU" else "a"} {o} skill. '
                        f"{who} is {cls} and has no such skill."
                    )
                return Ask(f'{who} is {cls} and has no skill called "{s["skill"]}".')
            if isinstance(hit, list):

                def with_skill(i: int, n: str) -> dict | None:
                    if not isinstance(self.cat.skill(n, cid), tuple):
                        return None  # the name alone would be asked again
                    return dict(
                        cmd,
                        skills=[
                            dict(x, skill=n) if x is s else x for x in cmd["skills"]
                        ],
                    )

                return self._ask(
                    f'"{s["skill"]}" could be several skills. Which one?',
                    [(n, with_skill(i, n)) for i, n in hit],
                )
            skills[str(hit[0])] = s["points"]
            said.append(f"{hit[1]} {s['points']}")
        if (
            skills
            and not any(
                w in self._said.split()
                for w in ("not", "except", "without", "but", "dont")
            )
            and not (isinstance(tree, dict) and not cmd.get("skills"))
        ):
            # "max ww bo and shout" written without the bo: a skill the request names with its points (not one
            # another skills command of the request names)
            for s in self._skills_said(who):
                hit = self.cat.skill(s["skill"], cid)
                if (
                    isinstance(hit, tuple)
                    and str(hit[0]) not in skills
                    and str(hit[0]) not in elsewhere
                ):
                    skills[str(hit[0])] = s["points"]
                    said.append(f"{hit[1]} {s['points']}")
            # "20 blizzard, 1 cold mastery" written as 20 for both: the number written beside a skill is its own
            for s in self._skills_said(who, digits=True):
                hit = self.cat.skill(s["skill"], cid)
                if (
                    isinstance(hit, tuple)
                    and str(hit[0]) not in elsewhere
                    and skills.get(str(hit[0])) not in (None, s["points"])
                ):
                    said = [
                        f"{hit[1]} {s['points']}"
                        if x == f"{hit[1]} {skills[str(hit[0])]}"
                        else x
                        for x in said
                    ]
                    skills[str(hit[0])] = s["points"]
        if cmd.get("lower") and (skills or "all_to" in cmd):
            # "take 3 out of blizzard": the points come off what the character has, down to 0
            view = self.mgr.run("show", {"name": who, "section": "skills"})["skills"]
            have = {str(s["id"]): int(s["points"] or 0) for s in view}
            names = {str(s["id"]): s["name"] for s in view}
            minus = {sid: cmd["all_to"] for sid in have} if "all_to" in cmd else {}
            minus.update(skills)
            new, said = {}, []
            for sid, n in minus.items():
                old = have.get(sid, 0)
                to = max(old - int(n), 0)
                name = names.get(sid, sid)
                if to == old:
                    if "all_to" not in cmd or sid in skills:
                        said.append(
                            f"{name} {old} (nothing to take off)"
                            if n
                            else f"{name} {old}"
                        )
                    continue
                new[sid] = to
                said.append(
                    f"{name} {old} - {n} = {to}"
                    + (
                        f" (not {old - int(n)}: 0 is the fewest a skill has)"
                        if to > old - int(n)
                        else ""
                    )
                )
            if not new:
                return Ask(f"{who}'s skills are already that: " + ", ".join(said) + ".")
            return Step(
                "set_skills", {"name": who, "skills": new}, f"{who}: " + ", ".join(said)
            )
        if cmd.get("add") and (skills or "all_to" in cmd):
            # "+5 to blizzard": the points go on top of what the character has, up to 99 a skill
            view = self.mgr.run("show", {"name": who, "section": "skills"})["skills"]
            have = {str(s["id"]): int(s["points"] or 0) for s in view}
            names = {str(s["id"]): s["name"] for s in view}
            on = {str(sid) for sid, _ in self.t.tree_skills(cid)}
            plus = (
                {sid: cmd["all_to"] for sid in have if sid in on}
                if "all_to" in cmd
                else {}
            )
            plus.update(skills)
            new, said = {}, []
            for sid, n in plus.items():
                old = have.get(sid, 0)
                to = min(old + int(n), SKILL_MOST)
                name = names.get(sid, sid)
                if to == old:
                    said.append(
                        f"{name} {old} (already the most a skill takes)"
                        if n
                        else f"{name} {old}"
                    )
                    continue
                new[sid] = to
                said.append(
                    f"{name} {old} + {n} = {to}"
                    + (
                        f" (not {old + int(n)}: {SKILL_MOST} is the most a skill takes)"
                        if to < old + int(n)
                        else ""
                    )
                )
            if not new:
                return Ask(f"{who}'s skills are already that: " + ", ".join(said) + ".")
            return Step(
                "set_skills", {"name": who, "skills": new}, f"{who}: " + ", ".join(said)
            )
        args = {"name": who}
        if "all_to" in cmd:
            args["all_to"] = cmd["all_to"]
            said.insert(0, f"every skill {cmd['all_to']}")
        if skills:
            args["skills"] = skills
        if len(args) == 1:
            read = self._skills_said(who) if not cmd.get("skills") else None
            if read:
                return self._c_skills(dict(cmd, skills=read), selected)
            return Ask("Which skills, and how many points?")
        return Step("set_skills", args, f"{who}: " + ", ".join(said))

    def _skills_said(self, who: str, digits: bool = False) -> list[dict]:
        """The skills of `who`'s class the request names, by name or short name, each with the points the
        request gives it: a number beside it ("battle orders to 20", "10 in amplify damage"), "max" before it
        (20), else what the skill named before or after it gets ("max bo and ww"). Read only when the model's
        command names no skill of its own."""
        cid = self._class_id(who)
        rs = self._said.split()
        names: dict[tuple, str] = {}
        for _, n in self.t.tree_skills(cid):
            names[tuple(catalog.fold(n).split())] = catalog.clean(n)
        for ws, n in list(
            names.items()
        ):  # "fireball", "frozenorb": a name's words written as one
            if len(ws) > 1:
                names.setdefault(("".join(ws),), n)
        for k, v in catalog.SKILL_ALIASES.get(catalog.CLASS_CODES[cid], {}).items():
            names.setdefault(tuple(k.split()), v)
        hits, used = [], set()
        for ws in sorted(names, key=len, reverse=True):
            for i in range(len(rs) - len(ws) + 1):
                span = set(range(i, i + len(ws)))
                if tuple(rs[i : i + len(ws)]) == ws and not used & span:
                    hits.append([i, i + len(ws), names[ws], None])
                    used |= span
        hits.sort()
        maxw = ("max", "maxed", "maxing", "maxes")

        def beside(h):
            """(where the number written before the skill stands, where the one after it stands), None for none."""
            j = h[1]
            while j < len(rs) and rs[j] in ("to", "at", "up", "be", "is"):
                j += 1
            k = h[0] - 1
            while k >= 0 and rs[k] in (
                "in",
                "into",
                "to",
                "on",
                "points",
                "point",
                "pts",
                "of",
                "my",
                "the",
                "for",
                "hard",
            ):
                k -= 1

            def ok(i):
                return 0 <= i < len(rs) and rs[i].isdigit() and int(rs[i]) <= 99

            return (k if ok(k) else None), (j if ok(j) else None)

        # "20 blizzard, 20 glacial spike, 1 cold mastery": numbers stand before their skills when the first one
        # does; "bo 20 shout 20 bc 1": after them. A number is one skill's only.
        first = beside(hits[0]) if hits else (None, None)
        before = bool(hits) and (
            first[0] is not None or (hits[0][0] > 0 and rs[hits[0][0] - 1] in maxw)
        )
        taken: set = set()
        sure: set = set()
        for n, h in enumerate(hits):
            b, a = beside(h)
            b, a = (None if b in taken else b), (None if a in taken else a)
            if (
                before
                and a is not None
                and n + 1 < len(hits)
                and beside(hits[n + 1])[0] == a
            ):
                a = None  # "max bo and shout, 1 bc": the 1 is the next skill's
            if h[0] > 0 and rs[h[0] - 1] in maxw:
                h[3] = 20
            elif b is not None and (before or a is None):
                h[3] = int(rs[b])
                taken.add(b)
                sure.add(n)
            elif a is not None:
                h[3] = int(rs[a])
                taken.add(a)
                sure.add(n)
            elif b is not None:
                h[3] = int(rs[b])
                taken.add(b)
                sure.add(n)
            elif any(w in maxw for w in rs[: h[0]]):
                h[3] = 20
        if digits:
            return [
                {"skill": h[2], "points": h[3]} for n, h in enumerate(hits) if n in sure
            ]

        def joined(a, b, words):
            return all(w in words for w in rs[a[1] : b[0]])

        for a, b in zip(
            hits, hits[1:]
        ):  # "max bo and ww": the points of the skill named before it
            if b[3] is None and joined(
                a, b, ("and", "plus", "then", "also", "my", "the", "max", "maxed")
            ):
                b[3] = a[3]
        for a, b in zip(
            hits[-2::-1], hits[:0:-1]
        ):  # "blizzard and cold mastery to 20": or of the one after it
            if a[3] is None and joined(a, b, ("and", "plus")):
                a[3] = b[3]
        return [{"skill": h[2], "points": h[3]} for h in hits if h[3] is not None]

    def _c_gold(self, cmd, selected):
        who = self._who(cmd, selected)
        if isinstance(who, Ask):
            return who
        most = {k: cmd.get(k) == MAX_GOLD for k in ("gold", "stash_gold")}
        cmd = {
            k: GOLD_LIMIT[k] if v == MAX_GOLD and k in GOLD_LIMIT else v
            for k, v in cmd.items()
        }
        args = {"name": who, **{k: cmd[k] for k in ("gold", "stash_gold") if k in cmd}}
        if len(args) == 1:
            return Ask("How much gold?")
        if cmd.get("lower"):
            # "remove 1m gold": off what the character (or the shared stash) has, down to 0
            have = self._summary(who)["summary"]
            said = []
            for k, label in (("gold", "gold"), ("stash_gold", "stash gold")):
                if k not in args:
                    continue
                old = int(have.get(k) or 0)
                n = old if most[k] else int(args[k])
                to = max(old - n, 0)
                args[k] = to
                line = f"{label} {old:,} - {n:,} = {to:,}"
                if to > old - n:
                    line += f" (not {old - n:,}: 0 is the least gold there can be)"
                if k == "stash_gold":
                    line += " (shared by every character)"
                said.append(line)
            return Step("set_gold", args, f"{who}: " + ", ".join(said))
        if cmd.get("add"):
            # "1m more gold": on top of what the character (or the shared stash) has, up to the game's limit
            have = self._summary(who)["summary"]
            said = []
            for k, label in (("gold", "gold"), ("stash_gold", "stash gold")):
                if k not in args:
                    continue
                old = int(have.get(k) or 0)
                n = GOLD_LIMIT[k] if most[k] else int(args[k])
                to = max(min(old + n, GOLD_LIMIT[k]), old)
                args[k] = to
                line = (
                    f"{label} {old:,} -> {to:,}"
                    if most[k]
                    else f"{label} {old:,} + {n:,} = {to:,}"
                )
                if to < old + n:
                    line += (
                        f" (not {old + n:,}: {GOLD_LIMIT[k]:,} is the most the game allows)"
                        if not most[k]
                        else " (the most the game allows)"
                    )
                if k == "stash_gold":
                    line += " (shared by every character)"
                said.append(line)
            return Step("set_gold", args, f"{who}: " + ", ".join(said))
        said = (
            [
                f"gold {cmd['gold']:,}"
                + (" (the most the game allows)" if most["gold"] else "")
            ]
            if "gold" in cmd
            else []
        )
        if "stash_gold" in cmd:
            said.append(
                f"stash gold {cmd['stash_gold']:,} ("
                + ("the most the game allows; " if most["stash_gold"] else "")
                + "shared by every character)"
            )
        return Step("set_gold", args, f"{who}: " + ", ".join(said))

    def _c_unlock(self, cmd, selected):
        who = self._who(cmd, selected)
        if isinstance(who, Ask):
            return who
        d = _UNLOCK[cmd["difficulty"]]
        what = "every difficulty finished" if d == "done" else f"{d} unlocked"
        return Step("set_progress", {"name": who, "difficulty": d}, f"{who}: {what}")

    def _c_quests(self, cmd, selected):
        who = self._who(cmd, selected)
        if isinstance(who, Ask):
            return who
        some = {}
        if cmd.get("quest"):
            hit = self._quest(cmd["quest"], cmd.get("act"), cmd)
            if isinstance(hit, Ask):
                return hit
            some["quests"] = [{"act": hit[0], "quest": hit[1]}]
        elif cmd.get("act"):
            some["acts"] = [cmd["act"]]
        return self._steps(
            who, cmd, "set_quests", {"done": cmd["done"], **some}, bool(some)
        )

    def _c_waypoints(self, cmd, selected):
        who = self._who(cmd, selected)
        if isinstance(who, Ask):
            return who
        some = {}
        if cmd.get("waypoint"):
            hit = self._waypoint(cmd["waypoint"], cmd)
            if isinstance(hit, Ask):
                return hit
            some["waypoints"] = [hit]
        return self._steps(
            who, cmd, "set_waypoints", {"on": cmd["on"], **some}, bool(some)
        )

    def _steps(self, who: str, cmd: dict, op: str, args: dict, one: bool) -> list:
        """One step per difficulty, each line worded as the Character tab words it (with the quest rewards).
        One quest, act or waypoint in a request that names no difficulty is the character's own: the highest
        difficulty it has opened ("give me the durance waypoint" on a character playing Hell)."""
        if one and self._said and not any(w in self._said.split() for w in DIFF_WORDS):
            p = self._summary(who)["summary"].get("difficulty_unlocked") or "normal"
            diffs = [p if p in ("normal", "nightmare", "hell") else "hell"]
        else:
            diffs = (
                ["normal", "nightmare", "hell"]
                if cmd["difficulty"] == "all"
                else [cmd["difficulty"]]
            )
        out = []
        for d in diffs:
            a = {"name": who, "difficulty": d, **args}
            out.append(Step(op, a, charview.describe(self.mgr, op, a)))
        return out

    def _quest(
        self, text: str, act: int | None, cmd: dict | None = None
    ) -> tuple[int, int] | Ask:
        """(act, quest) 1-based for a quest in the player's words: its name, a nickname ("radament", "anya"), or
        the start of its name's words ("search cain"); `act` narrows it."""
        hits = quests_named(text, as_quest=True)
        if not hits:
            ws = [
                w
                for w in catalog.fold(text).split()
                if w not in ("the", "of", "quest", "quests", "q", "act")
            ]
            hits = [
                k
                for k, names in QUEST_WORDS.items()
                if ws
                and all(any(n.startswith(w) for n in names[0].split()) for w in ws)
            ]
        if act:
            hits = [k for k in hits if k[0] == act]
        names = [QUEST_NAMES[a - 1][q - 1] for a, q in hits]
        if len(hits) == 1:
            return hits[0]
        if hits:  # each choice: the command with the quest's full name, which finds that quest alone
            return self._ask(
                f'"{text}" could be several quests. Which one?',
                [
                    (
                        n,
                        dict(cmd, quest=n)
                        if cmd and self._quest(n, act) == k
                        else None,
                    )
                    for k, n in zip(hits, names)
                ],
            )
        return Ask(
            f'I don\'t know a quest called "{text}".'
            + (
                f" Act {act} has: " + ", ".join(QUEST_NAMES[act - 1]) + "."
                if act
                else ""
            )
        )

    def _waypoint(self, text: str, cmd: dict | None = None) -> int | Ask:
        """A waypoint number for an area in the player's words, by the name the game shows (string.tbl) or the
        one in Levels.txt: the whole name, or the start of its words ("durance", "worldstone", "arcane")."""
        ws = [
            w
            for w in catalog.fold(text).split()
            if w not in ("the", "of", "a", *WAYPOINT_WORDS)
        ]
        if not ws:
            return Ask("Which waypoint?")
        hits = []
        for no, _, raw in self.t.waypoints:
            names = {catalog.fold(raw), catalog.fold(self.t.strings.get(raw) or raw)}
            if any(
                all(any(n.startswith(w) for n in nm.split()) for w in ws)
                for nm in names
            ):
                hits.append((no, self.t.strings.get(raw) or raw))
        if (
            len(hits) > 1
        ):  # "lower kurast" is not Kurast Bazaar too: a name the words spell out whole wins
            whole = [
                h
                for h in hits
                if catalog.fold(h[1]).removeprefix("the ") == " ".join(ws)
            ]
            hits = whole or hits
        if len(hits) == 1:
            return hits[0][0]
        if hits:
            return self._ask(
                f'"{text}" could be several waypoints. Which one?',
                [
                    (
                        n,
                        dict(cmd, waypoint=n)
                        if cmd and self._waypoint(n) == no
                        else None,
                    )
                    for no, n in hits
                ],
            )
        return Ask(f'I don\'t know a waypoint called "{text}".')

    def _kind_after(self, text: str) -> str | None:
        """The word for a kind of item that follows `text` in the request ("armor" after "trang" in "give me a
        trang armor"), when the model left it out of the name."""
        ws, said = catalog.fold(text).split(), self._said.split()
        for i in range(len(said) - len(ws)):
            nxt = said[i + len(ws)]
            if said[i : i + len(ws)] == ws and (
                nxt in catalog.KIND_WORDS
                or catalog._singular(nxt) in catalog.KIND_WORDS
            ):
                return nxt
        return None

    def _word_before(self, text: str) -> str | None:
        """The word written before `text` in the request, when it may be part of a name."""
        ws, said = catalog.fold(text).split(), self._said.split()
        for i in range(1, len(said) - len(ws) + 1):
            if said[i : i + len(ws)] == ws:
                w = said[i - 1]
                return (
                    None
                    if w in _NOT_BEFORE or w.isdigit() or re.fullmatch(r"\d+\w{0,3}", w)
                    else w
                )
        return None

    def _mend(self, cmd: dict) -> dict:
        """Names the model split or joined wrongly: item "colossus" + base "voulge" is the Colossus Voulge;
        item "grief phase blade" is Grief in a Phase Blade. Only when the name as written matches nothing.
        And the kind of item the model dropped from a name: "trang" written for "trang armor"."""
        kind = None if cmd.get("base") else self._kind_after(cmd["item"])
        if kind:
            m = self.cat.find(f"{cmd['item']} {kind}")
            if (
                m.ok and m.how != "close"
            ) or m.choices:  # the one it names, or fewer to choose among
                cmd = dict(cmd, item=f"{cmd['item']} {kind}")
        before = self._word_before(cmd["item"])
        if before:  # "perfect skulls" written as "skulls", "giant thresher" as "thresher": the name's first word
            m = self.cat.find(f"{before} {cmd['item']}")
            if m.ok and m.how in ("exact", "alias", "words", "kind"):
                cmd = dict(cmd, item=f"{before} {cmd['item']}")
        item = cmd["item"]
        if self.cat.find(item).how not in ("none", "close"):
            return cmd
        first, _, rest = item.partition(
            " "
        )  # "perfect shako", "bis griffons": a word about it, not of its name
        if rest and catalog.fold(first) in (
            "perfect",
            "max",
            "maxed",
            "best",
            "bis",
            "godly",
            "gg",
            "new",
        ):
            m = self.cat.find(rest)
            if m.ok and m.how != "close":
                return dict(cmd, item=rest)
        if cmd.get("base"):
            joined = f"{item} {cmd['base']}"
            m = self.cat.find(joined)
            if m.ok and m.how in ("exact", "alias"):
                return {k: v for k, v in dict(cmd, item=joined).items() if k != "base"}
        words = item.split()
        for i in range(len(words) - 1, 0, -1):
            head, tail = " ".join(words[:i]), " ".join(words[i:])
            m = self.cat.find(head, ("runeword",))
            if (
                m.ok
                and m.how in ("exact", "alias")
                and self.cat.base(tail).ok
                and not cmd.get("base")
            ):
                return dict(cmd, item=head, base=tail)
            m = self.cat.find(tail, ("runeword",))  # "cv insight": the base first
            if (
                m.ok
                and m.how in ("exact", "alias")
                and self.cat.base(head).ok
                and not cmd.get("base")
            ):
                return dict(cmd, item=tail, base=head)
        return cmd

    def _two_items(self, cmd: dict):
        """ "wear a griffons and a tal ammy" written as item "griffons", base "tal ammy": when the base is no
        base but an item of its own, they are two items."""
        b = cmd.get("base")
        if not b or self.cat.base(b).ok:
            return None
        m = self.cat.find(b)
        if not (m.ok and m.entry.kind in ("unique", "set", "runeword")):
            return None
        if (
            m.entry.kind == "runeword"
            and m.how in ("exact", "alias")
            and self.cat.base(cmd["item"]).ok
        ):
            # "insight in a cryptic axe" written as item "cryptic axe", base "insight": one runeword in its base
            return [dict(cmd, item=b, base=cmd["item"])]
        first = {k: v for k, v in cmd.items() if k != "base"}
        return [first, dict(first, item=b)]

    def _plain_sockets(self, spec: dict, top: int) -> list[int]:
        """The socket counts a unique or set item can have without a corruption (the forge's own check)."""
        ok = []
        for n in range(1, top + 1):
            try:
                self.mgr.run("forge_preview", {"spec": dict(spec, sockets=n)})
                ok.append(n)
            except Refused:
                pass
        return ok

    @staticmethod
    def _own_sockets(pv: dict) -> tuple[str | None, dict[int, int]]:
        """An item's own socket roll in its forge preview (Tomb Reaver's 3 to 5): its key and {sockets: the roll
        that gives them}, at most what the base takes. (None, {}) when the item has no such roll."""
        top = pv.get("max_sockets") or 0
        for r in pv.get("rolls") or []:
            if (
                r.get("property") == "sock"
                and r.get("source") != "corruption"
                and r["min"] != r["max"]
            ):
                gives: dict[int, int] = {}
                for v in range(r["min"], r["max"] + 1):
                    gives.setdefault(min(max(v, 1), top), v)
                return r["key"], gives
        return None, {}

    def _sockets(self, kind: str, what, cmd: dict, label: str):
        """The sockets the player asked for on a new item, a count or "max": (what, words for the plan's line,
        the command as it now stands) or an Ask. A plain base gets them up to its table maximum (ItemTypes
        MaxSock, gemsockets). A runeword has the sockets of its runes. A unique or set item gets a count its own
        socket roll can have (that roll is then set to it), else one the game's socket recipes give it; a count
        only a socket corruption gives is made with that corruption (the item is then corrupted, and the line
        says so), unless the player named another corruption. Sockets that cannot be had are left off, and the
        line says so."""
        n = cmd.get("sockets")
        if not n:
            return what, "", cmd
        most = n == MAX_SOCKETS
        none = {k: v for k, v in cmd.items() if k != "sockets"}
        if kind == "code":
            mx = forge.max_sockets(self.t, what, forge.MAX_LEVEL)
            if most:
                if not mx:
                    return what, "no sockets: it cannot have any", none
                return (
                    what,
                    f"{_socks(mx)} (the most it can have)",
                    dict(cmd, sockets=mx),
                )
            if n > mx:
                return self._to_sockets(label, mx, cmd)
            return what, _socks(n), cmd
        if what.get("quality") == "runeword":
            got = self.mgr.run("forge_preview", {"spec": what})["spec"].get("sockets")
            if most or got == n:
                return (
                    what,
                    _socks(got) + (" (those of its runes)" if most else ""),
                    cmd,
                )
            return what, f"its runes give it {got} sockets, not {n}", cmd
        named = cmd.get("corrupt") is not None and catalog.fold(
            str(cmd["corrupt"])
        ) not in ("random", "any", "")
        pv = self.mgr.run("forge_preview", {"spec": what})
        own, gives = self._own_sockets(pv)
        if (
            named and not most and not own
        ):  # the count after the slam: the forge checks it with the corruption
            return dict(what, sockets=n), _socks(n), cmd
        plain = (
            sorted(gives)
            if own
            else self._plain_sockets(what, pv.get("max_sockets") or 0)
        )
        # sockets -> the corruption outcome that gives them. The game's socket corruptions take only an item
        # without sockets, so one that rolls its own gets none of them, named or not.
        slam: dict[int, int] = {}
        for c in [] if named else pv.get("corruptions") or []:
            for line in c.get("lines") or []:
                m = re.fullmatch(r"Sockets \((\d+)\)", line)
                if m and c.get("forgeable"):
                    slam.setdefault(int(m.group(1)), c["id"])
        if most:
            n = max([0, *plain, *slam])
            if not n:
                return what, "no sockets: it cannot have any", none
        best = ", the most it can have" if most else ""
        if n in plain:
            spec = dict(what, sockets=n)
            # perfect rolls that give this count anyway need no roll set
            if own and (
                cmd.get("rolls") not in (None, "perfect") or pv["spec"]["sockets"] != n
            ):
                spec["rolls"] = {**(what.get("rolls") or {}), own: gives[n]}
            return (
                spec,
                _socks(n)
                + best
                + (" beside that corruption" if most and named else ""),
                cmd,
            )
        if n in slam:
            # the socket corruption is the item's one corruption ("a slammed shako with max sockets")
            without = (
                f"{max(plain)} without a corruption"
                if plain
                else "none without a corruption"
            )
            return (
                dict(what, corruption=slam[n]),
                f"{_socks(n)} from a socket corruption{best}; {without}",
                {k: v for k, v in cmd.items() if k != "corrupt"},
            )
        can = [str(c) for c in sorted({*plain, *slam})]
        return (
            what,
            (
                f"{_socks(n)} not added: it can have {', '.join(can[:-1]) + ' or ' if can[1:] else ''}{can[-1]}"
                if can
                else f"{_socks(n)} not added: it cannot have sockets"
            ),
            none,
        )

    def _c_give(self, cmd, selected):
        two = self._two_items(cmd)
        if two:
            return [x for c in two for x in _flat(self._c_give(c, selected))]
        cmd = self._mend(cmd)
        who = self._who(cmd, selected)
        if isinstance(who, Ask):
            return who
        e = self._item(cmd["item"], cmd)
        quality = self._quality_ask(cmd, e)
        if isinstance(e, Ask):
            if quality:
                return quality
            pts = cmd.get("count") or (20 if "max" in self._said.split() else None)
            if (
                pts
                and pts <= 99
                and isinstance(self.cat.skill(cmd["item"], self._class_id(who)), tuple)
            ):
                # "20 frozen orb" read as an item: a skill's name with a number is points in that skill
                return self._c_skills(
                    {
                        "do": "skills",
                        "skills": [{"skill": cmd["item"], "points": pts}],
                        "character": who,
                    },
                    selected,
                )
            return e
        if (
            e.kind == "item"
            and e.code
            and (
                self.t.is_type(e.code, "char")
                or any(
                    self.t.type_row.get(ty, {}).get("Magic", "").strip() == "1"
                    for ty in (self.t.items[e.code].type, self.t.items[e.code].type2)
                )
            )
        ):
            return Ask(
                f"A plain {e.name} does not exist in the game: it is always a magic item with stats of its "
                f'own. Name them and I make it: "magic {e.name.lower()} with ..." or "rare '
                f'{e.name.lower()} with ...", then the affixes ("+2 skills, 20 strength").'
            )
        if quality:
            return quality
        where = cmd.get("where", "inventory")
        owner = self._shared(who) if where == "shared stash" else who
        sm = self._summary(who)["summary"]
        cls = sm["class"]
        # a shared stash shows per-level stats as the rate, a character's own places at its level
        level = sm.get("level") if owner == who else None
        s = self._spec(e, cmd, cls)
        if isinstance(s, Ask):
            return s
        kind, what, label = s
        cmd = self._with_stats(cmd, e, kind, label)
        if isinstance(cmd, Ask):
            return cmd
        sk = self._sockets(kind, what, cmd, label)
        if isinstance(sk, Ask):
            return sk
        what, sock, cmd = sk
        n = cmd.get("count", 1)
        if (
            kind == "code"
            and (n > HAND_MAX or where == "shared stash")
            and not cmd.get("sockets")
            and not cmd.get("ethereal")
            and not cmd.get("corrupt")
            and cmd.get("rolls") in (None, "perfect")
        ):
            counted = self._counter(who, what, label, n)
            if counted is not None:
                return counted
        if n > HAND_MAX:
            return Ask(
                f"I can make at most {HAND_MAX} {label} at a time. Runes, gems, skulls, keys and essences "
                f"go to the shared stash's counter, up to {GIVE_MAX:,}; {label} has no counter there."
            )
        place = charview._of(owner) if owner != who else f"{who}'s {where}"
        if kind == "forge":
            out = []
            for i in range(n):  # each its own rolls when they are random
                d = self._dress(what, cmd, label, cls, level)
                if isinstance(d, Ask):
                    return d
                words = d[1] + (f"; {sock}" if sock else "")
                out.append(
                    Step(
                        "forge_item",
                        {"owner": owner, "spec": d[0], "where": _PLACE[where]},
                        f"Make {label} ({words}) in {place}"
                        + (f" ({i + 1} of {n})" if n > 1 else ""),
                    )
                )
            return out if n > 1 else out[0]
        if cmd.get("corrupt") or cmd.get("rolls") in ("random", "low"):
            return Ask(
                f"{label} is a plain item: it has no rolls, and I can only corrupt uniques, set items and "
                "runewords here."
            )
        args = {"owner": owner, "code": what, "where": _PLACE[where], "count": n}
        if cmd.get("sockets"):
            args["sockets"] = cmd["sockets"]
        if cmd.get("ethereal"):
            args["ethereal"] = True
        extra = (f", {sock}" if sock else "") + (
            ", ethereal" if cmd.get("ethereal") else ""
        )
        return Step("item_add", args, f"Add {n} x {label}{extra} to {place}")

    def _counter(self, who: str, code: str, label: str, n: int):
        """`n` of an item the shared stash keeps as a number (runes, gems, skulls, keys, essences): one step that
        adds them to the counter of the stash `who` opens in the game, stopping at the most the game keeps. None
        when the item has no counter there or the stash cannot take it and `n` fits as items."""
        hc = self._shared(who) == HC_SHARED
        stash = charview._of(HC_SHARED if hc else "shared")
        try:
            _, st = self.mgr.load_stash(hc)
        except Refused as e:
            return (
                None
                if n <= HAND_MAX
                else Ask(f"{n} {label} go to {stash}'s counter, but {e}.")
            )
        if not st.has_counter(code):
            return None
        old, top = st.currency().get(code, 0), st.counter_max()
        new = min(old + n, top)
        if new == old:
            return Ask(
                f"{stash[0].upper() + stash[1:]} already holds {old:,} {label}, the most one counter keeps."
            )
        line = f"Add {n:,} x {label} to {stash}'s counter: {old:,} -> {new:,}"
        if old + n > new:
            line += f" (a counter stops at {top:,}, so {old + n - new:,} are left out)"
        return Step(
            "stash_currency",
            {"code": code, "count": n, "add": True, "hardcore": hc},
            line,
        )

    def _c_equip(self, cmd, selected):
        two = self._two_items(cmd)
        if two:
            return [x for c in two for x in _flat(self._c_equip(c, selected))]
        cmd = self._mend(cmd)
        who = self._who(cmd, selected)
        if isinstance(who, Ask):
            return who
        merc = bool(cmd.get("merc"))
        spare = self._spare(cmd, who, merc)
        if spare is not None:
            return spare
        e = self._item(cmd["item"], cmd)
        quality = self._quality_ask(cmd, e)
        if quality:
            return quality
        if isinstance(e, Ask):
            return e
        # A mercenary's runeword base is ranked for no class (that is the character's).
        sm = self._summary(who)
        cls = None if merc else sm["summary"]["class"]
        act = None
        mi = None
        if merc:
            mi = self.mgr.run("show", {"name": who, "section": "mercenary"})[
                "mercenary"
            ]
            if not mi.get("present"):
                return Ask(f"{who} has no mercenary.")
            act = mi.get("act")
        if e.kind == "runeword":
            eff_str, reach, str_for, can_wear = self._equip_strength(
                who, cmd, mi if merc else None
            )
        else:
            eff_str, reach, str_for, can_wear = None, None, None, None
        s = self._spec(
            e,
            cmd,
            cls,
            eff_str,
            act,
            reach,
            str_for=str_for,
            can_wear=can_wear,
        )
        if isinstance(s, Ask):
            return s
        kind, what, label = s
        cmd = self._with_stats(cmd, e, kind, label)
        if isinstance(cmd, Ask):
            return cmd
        sk = self._sockets(kind, what, cmd, label)
        if isinstance(sk, Ask):
            return sk
        what, sock, cmd = sk
        made = f" (new, {sock})" if sock else " (new)"
        if kind == "forge":
            level = None if merc else sm["summary"].get("level")
            d = self._dress(what, cmd, label, cls, level)
            if isinstance(d, Ask):
                return d
            what, made = d[0], f" (new, {d[1]}" + (f"; {sock})" if sock else ")")
        args = {"name": who, ("forge" if kind == "forge" else "code"): what}
        if kind == "code" and cmd.get("sockets"):
            args["sockets"] = cmd["sockets"]
        if kind == "code" and cmd.get("ethereal"):
            args["ethereal"] = True
        where = ""
        if cmd.get("slot") == "weapon swap" and not merc:
            args["weapon_set"] = 2
            if (
                self._swap_hand
            ):  # the hand an earlier set II item of this request left free
                args["slot"] = (
                    self._swap_hand
                )  # weapon set II: the item's own hand (a weapon the right, a shield the left)
            where = " (weapon set II)"
        elif cmd.get("slot") and not merc:
            args["slot"] = cmd["slot"]
            where = f" ({cmd['slot']})"
        whom = f"{who}'s mercenary" if merc else who
        return Step(
            "merc_equip" if merc else "equip_item",
            args,
            f"Put {label}{made} on {whom}{where}"
            + "; what was there goes to the inventory",
        )

    # ------------------------------------------------------------ rolls and corruptions
    def _outcome(
        self,
        text: str | None,
        item_text: str,
        outs: list[dict],
        name: str,
        every: list | None = None,
        own: bool = True,
    ):
        """(outcome, its roll values) for a corruption: the one the player named (`text`, or the request's own
        words when it has one corruption). None named: asked back, never rolled. The game's slam can also replace
        the item with a random rare, which is not made here, so a roll from the outcomes that keep the item would
        not be the game's, and the owner (2026-12-04) wants no slam that is not. Roll values: a number the player
        gave when it is in the roll's range, else perfect. `every`: all the outcomes the game has for the item,
        with the ones that replace it: the question says what they do. `own`: an item the character has, so each
        outcome can be offered as a request of its own."""
        t = (text or "").strip()
        named = bool(itemwords.words(t)) and catalog.fold(t) not in ("random", "any")
        if named:
            src = t
        else:
            src = (
                itemwords.without(self._raw or self._said, item_text)
                if self._slams == 1
                else ""
            )
        cands = [(c["id"], c.get("lines") or []) for c in outs]
        ids = itemwords.pick(src, cands, strict=named)
        by = {c["id"]: c for c in outs}
        short = item_text.strip()

        def _can_lines() -> list[str]:
            can: list[str] = []
            for o in sorted(outs, key=lambda o: -float(o.get("chance") or 0)):
                line = "; ".join(o.get("lines") or [])
                if line and line not in can:
                    can.append(line)
            return can

        if not ids and itemwords.words(src):
            blocked = [o for o in (every or []) if o.get("blocked") and o.get("lines")]
            b_ids = itemwords.pick(
                src, [(o["id"], o["lines"]) for o in blocked], strict=named
            )
            if len(b_ids) == 1:
                b = next(o for o in blocked if o["id"] == b_ids[0])
                can = _can_lines()
                return Ask(
                    f"{name} cannot get {'; '.join(b['lines'])}: "
                    f"{b.get('result') or 'its save cannot hold it'}. "
                    f"It can get: {', '.join(can[:14])}"
                    + (f" and {len(can) - 14} more." if len(can) > 14 else "."),
                    [f"corrupt my {short} with {line}" for line in can[:8]]
                    if own
                    else [],
                )
        if named and not ids:
            can = _can_lines()
            return Ask(
                f'{name} cannot get a corruption like "{t}". It can get: {", ".join(can[:14])}'
                + (f" and {len(can) - 14} more." if len(can) > 14 else ".")
            )
        if len(ids) > 1:
            return Ask(
                f"Which corruption for {name}?",
                [
                    f"corrupt my {short} with {'; '.join(by[i].get('lines') or [])}"
                    for i in ids[:8]
                ],
            )
        if not ids:
            can = _can_lines()
            gone, what = left_out(every)
            why = "I do not roll a slam" + (
                f": in the game {gone:g}% of them {what}, which I cannot make, so my roll would not be the game's. "
                if gone
                else ". "
            )
            if own:
                return Ask(
                    why + f"Pick the corruption for {name}:",
                    [f"corrupt my {short} with {line}" for line in can[:8]],
                )
            return Ask(
                why
                + f"Name the corruption you want. {name} can get: {', '.join(can[:14])}"
                + (f" and {len(can) - 14} more." if len(can) > 14 else ".")
            )
        c = by[ids[0]]
        c_rolls = list(c.get("rolls") or [])
        r_parts = {
            r["key"]: [p for p in tooltip.clean(r.get("line") or "").split("; ") if p]
            or [tooltip.clean(r.get("line") or "")]
            for r in c_rolls
        }
        roll_lines = {p for parts in r_parts.values() for p in parts}
        fixed_lines = [
            ln for ln in (c.get("lines") or []) if tooltip.clean(ln) not in roll_lines
        ]
        phrase = src
        # are the phrase's numbers the corruption's own? In a whole request they may be a level or a count: there
        # only the words after "with", when all of them are about this corruption
        clear = named
        if not named:
            raw_said = self._raw or self._said
            if self._slams == 1 and raw_said:
                for m in reversed(list(re.finditer(r"\bwith\b", raw_said))):
                    tail = raw_said[m.end() :].strip()
                    if itemwords.pick(
                        tail, [(c["id"], c.get("lines") or [])], strict=False
                    ):
                        phrase = tail
                        clear = bool(
                            itemwords.pick(
                                itemwords.without(tail, item_text),
                                [(c["id"], c.get("lines") or [])],
                                strict=True,
                            )
                        )
                        break
        rolls = {}
        for cl in re.split(r";|,|\band\b", phrase, flags=re.I):
            cl_nums = itemwords.numbers(cl)
            if not cl_nums:
                continue
            if fixed_lines:
                if any(
                    itemwords.words(cl) == itemwords.words(fl)
                    and cl_nums == itemwords.numbers(fl)
                    for fl in fixed_lines
                ):
                    continue
                both_cands = [(("f", i), [fl]) for i, fl in enumerate(fixed_lines)] + [
                    (("r", r["key"]), [p]) for r in c_rolls for p in r_parts[r["key"]]
                ]
                best_both = itemwords.pick(cl, both_cands, strict=False)
                if not best_both and named:  # few of a long line's words: "9 cast"
                    best_both = itemwords.pick(cl, both_cands, strict=True)
                if best_both and all(kind == "f" for kind, _ in best_both):
                    if clear:
                        lines = [fixed_lines[i] for _, i in best_both]
                        own_cl = cl if named else itemwords.without(cl, item_text)
                        ask = _fixed_ask(own_cl, lines, c, outs, name, short, own)
                        if ask and (named or itemwords.pick(own_cl, [(0, lines)])):
                            return ask
                    continue
            r_ids = list(
                dict.fromkeys(
                    itemwords.pick(
                        cl,
                        [(r["key"], [p]) for r in c_rolls for p in r_parts[r["key"]]],
                        strict=False,
                    )
                )
            )
            if not r_ids and named and len(c_rolls) == 1 and not fixed_lines:
                r_ids = [c_rolls[0]["key"]]
            if len(r_ids) != 1:
                continue
            r = next(r for r in c_rolls if r["key"] == r_ids[0])
            sub_hits = itemwords.pick(
                cl, [(p, [p]) for p in r_parts[r["key"]]], strict=False
            )
            r_line = sub_hits[0] if sub_hits else r_parts[r["key"]][0]
            cand_nums = list(cl_nums)
            line_nums = itemwords.numbers(r_line)
            if len(line_nums) > 1:
                shown = r.get("value")
                if shown is None:
                    shown = r.get("perfect_value")
                if shown is None:
                    shown = max(r["min"], r["max"])
                fixed_nums = list(line_nums)
                if shown in fixed_nums:
                    fixed_nums.remove(shown)
                elif -shown in fixed_nums:
                    fixed_nums.remove(-shown)
                for fn in fixed_nums:
                    if fn in cand_nums:
                        cand_nums.remove(fn)
            if not cand_nums:
                continue
            lo, hi = sorted((r["min"], r["max"]))
            normed = []
            for v in cand_nums:
                nv = _coerce_roll_sign(r, v)
                if hi < 0 < nv:
                    nv = -nv
                normed.append((v, nv))
            hit = [nv for _, nv in normed if lo <= nv <= hi]
            if hit:
                rolls[r["key"]] = hit[0]
            elif named or itemwords.pick(
                cl, [(r["key"], [p]) for p in r_parts[r["key"]]], strict=True
            ):
                v, nv = normed[0]
                run = f"{lo}" if lo == hi else f"{lo} to {hi}"
                end = lo if nv < lo else hi
                sname = _stat_name(r_line)
                return Ask(
                    f"{sname} on {name}'s corruption can be {run}, not {v}.",
                    [f"corrupt my {short} with {end} {sname.lower()}"] if own else [],
                )
        return c, rolls

    def _at_level(self, r: dict, level: int | None) -> dict:
        """A forge preview's roll with its per-level line as the item shows it on a character of `level`: "+135
        to Life (Based on Character Level)" for "+1.5 to Life per character level". The forge lists its rolls
        for no character."""
        row = self.t.properties.get(str(r.get("property") or "").strip().lower()) or {}
        sd = self.t.stat(str(row.get("stat1") or "").strip())
        if not (level and sd and sd.op_base == "level") or r.get("value") is None:
            return r
        stat = {"id": sd.id, "stat": sd.name, "value": r["value"], "param": None}
        if "; ".join(tooltip.stat_lines(self.t, [stat])) != r.get("line"):
            return r  # the line says more than this one stat
        return dict(r, line="; ".join(tooltip.stat_lines(self.t, [stat], level)))

    def _dress(
        self,
        spec: dict,
        cmd: dict,
        label: str,
        cls: str | None = None,
        level: int | None = None,
    ):
        """A new item's rolls and corruption as the player asked: (spec, words for the plan's line). Left to
        itself the forge makes perfect rolls and no corruption. `cls`: the class a random-class-skills roll
        (Hellfire Torch) picks: the one the request names ("a sorc torch"), else the receiving character's;
        None (a mercenary's) leaves that roll as the forge makes it. `level`: the character's the item goes to,
        None for a mercenary or the shared stash; the numbers chosen are the ones the item shows there. Rolls
        already in `spec` (the sockets asked for) stay."""
        mode, want, chosen = cmd.get("rolls"), cmd.get("corrupt"), cmd.get("set") or []
        cls = cmd.get("class") or cls
        named = ""
        if cls in CLASSES:
            pv = self.mgr.run(
                "forge_preview", {"spec": dict(spec, **{"class": CLASSES.index(cls)})}
            )
            if (pv.get("spec") or {}).get(
                "class"
            ) is not None:  # the item has such a roll
                spec = dict(spec, **{"class": CLASSES.index(cls)})
                named = f"{cls} skills, "
        if want is None and mode in (None, "perfect") and not chosen:
            return spec, named + "perfect rolls"
        spec = dict(spec)
        keep = self._class_keys(spec) if named else set()
        pv = self.mgr.run("forge_preview", {"spec": spec})
        said = {"random": "random rolls", "low": "lowest rolls"}.get(
            mode, "perfect rolls"
        )
        fixed: dict = dict(spec.get("rolls") or {})
        if chosen:
            eth = bool((pv.get("spec") or {}).get("ethereal"))
            rolls = [self._at_level(r, level) for r in pv.get("rolls") or []]
            c = self._chosen_rolls(chosen, rolls, label, cmd, eth, level)
            if isinstance(c, Ask):
                return c
            fixed.update(c)
            pv = self.mgr.run("forge_preview", {"spec": dict(spec, rolls=fixed)})
            lines = [
                self._at_level(r, level)["line"]
                for r in pv.get("rolls") or []
                if r["key"] in c
            ]
            rest = len(pv.get("rolls") or []) > len(fixed)
            said = ", ".join(lines) + (
                f"; other rolls {said.split()[0]}" if rest else ""
            )
        corr = None
        if want is not None:
            outs = [c for c in pv.get("corruptions") or [] if c.get("forgeable")]
            if not outs:
                return Ask(f"{label} cannot be corrupted.")
            o = self._outcome(
                want, cmd["item"], outs, label, pv.get("corruptions"), own=False
            )
            if isinstance(o, Ask):
                return o
            corr, corr_rolls = o
            fixed = {**fixed, **corr_rolls}
            spec["corruption"] = corr["id"]
            pv = self.mgr.run("forge_preview", {"spec": dict(spec, rolls=fixed)})
        rolls = dict(fixed)
        for r in pv.get("rolls") or []:
            if (
                r["key"] in rolls or r["key"] in keep
            ):  # the class asked for, not a random or low one
                continue
            lo, hi = sorted((r["min"], r["max"]))
            if mode == "random":
                rolls[r["key"]] = random.randint(lo, hi)
            elif mode == "low" and not self._choice(
                r
            ):  # a skill or class picked stays as it is
                rolls[r["key"]] = lo if r.get("value") == hi else hi
        if corr is not None:
            if rolls != fixed:
                pv = self.mgr.run("forge_preview", {"spec": dict(spec, rolls=rolls)})
            said += ", corrupted: " + _outcome_lines(corr, rolls, pv.get("rolls"))
        if rolls:
            spec["rolls"] = rolls
        return spec, named + said

    def _choice(self, r: dict) -> bool:
        """A roll that picks a skill or a class (funcs 12, 25, 36: Spiritkeeper, Ormus' Robes, Hellfire Torch):
        no end of it is the lowest. The edit preview marks it; a forge preview's roll is known by its property."""
        if r.get("choice"):
            return True
        row = self.t.properties.get(str(r.get("property", "")).strip().lower()) or {}
        return any(
            str(row.get(f"func{i}", "")).strip() in ("12", "25", "36")
            for i in range(1, 8)
        )

    def _class_keys(self, spec: dict) -> set:
        """The roll keys of `spec`'s random-class-skills properties (func 36): the roll that picks the class."""
        pv = self.mgr.run("forge_preview", {"spec": spec})
        out = set()
        for r in pv.get("rolls") or []:
            row = (
                self.t.properties.get(str(r.get("property", "")).strip().lower()) or {}
            )
            if any(str(row.get(f"func{i}", "")).strip() == "36" for i in range(1, 8)):
                out.add(r["key"])
        return out

    def _with_stats(self, cmd: dict, e, kind: str, label: str):
        """The command with the rolls its request chooses (in "set"), or an Ask for a plain item asked for
        with stats: it has none to choose."""
        chosen = self._asked_stats(cmd, e)
        if not chosen:
            return cmd
        if kind != "forge":
            return Ask(
                f"{label} is a plain item with no stats to choose, and I can't make items with stats you "
                'choose. I can make uniques, set items and runewords with the rolls you want ("a torch '
                'with 20 all res"), and plain items.'
            )
        return dict(cmd, set=chosen)

    def _asked_stats(self, cmd: dict, entry) -> list[dict]:
        """The rolls the request chooses for this new item, read from the player's words and not the model's:
        the numbers of the "with ..." clause written after the item's name ("a torch with 20 all res and 50
        vitality" -> [{"stat": "all res", "value": 20}, {"stat": "vitality", "value": 50}]). An edit's own
        stats when it brings them (a new item asked for as an edit). Sockets, "perfect rolls", "max rolls" and a
        corruption are not rolls chosen here; "35 max mana" is (_stat_piece)."""
        if cmd.get("set"):
            return list(cmd["set"])
        if cmd.get("corrupt"):
            return []
        raw, out = self._raw, []
        for m in _WITH.finditer(raw):
            before = raw[: m.start()]
            cuts = list(_ITEM_CUT.finditer(before))
            ws = catalog.fold(before[cuts[-1].end() :] if cuts else before).split()
            if not any(
                self._says_item(ws[i:], cmd["item"], entry) for i in range(len(ws))
            ):
                continue
            after = raw[m.end() :]
            end = _CLAUSE_END.search(after)
            named = self._names_end(after)
            if named is not None and (end is None or named < end.start()):
                end = None
                after = after[:named]
            clause = after[: end.start()] if end else after
            clause = _IN_IT.split(clause, maxsplit=1)[0]
            for piece in re.split(r",|/|&|\band\b|\bplus\b", clause):
                if re.match(r"\s*(?:put|insert|stick)\b", piece):
                    break  # "with 3 sockets and put 3 topazes in it": what goes in, not a stat
                group: list[str] = []
                if entry and entry.kind != "runeword" and self._filler_piece(piece):
                    continue  # it goes in a socket (_with_fillers)
                clean_piece = (
                    catalog.normalize_apostrophes(tooltip.clean(piece))
                    .lower()
                    .replace("'", "")
                    .replace("\u2212", "-")
                )
                for t in re.findall(
                    r"(?<![a-z0-9-])-\d+|\d+|[a-z]+", clean_piece
                ):  # "20 res 50 vit": one stat a number
                    if (
                        _is_int(t)
                        and any(_is_int(x) for x in group)
                        and any(not _is_int(x) for x in group)
                    ):
                        out += self._stat_piece(self._without_base(group, cmd))
                        group = []
                    group.append(t)
                out += self._stat_piece(self._without_base(group, cmd))
        return out

    def _without_base(self, group: list[str], cmd: dict) -> list[str]:
        """One stat's words of a "with ..." clause without the base the item is made in: "30 fcr in a monarch" is
        "30 fcr" when the command's base is a Monarch. Only words after in/on that name that same base to the end
        are cut, so a stat's own "on striking" stays."""
        if not cmd.get("base"):
            return group
        for i, w in enumerate(group):
            if w not in ("in", "on", "into", "onto"):
                continue
            j = i + 2 if group[i + 1 : i + 2] in (["a"], ["an"], ["the"]) else i + 1
            said = self._base_code(" ".join(group[j:]))
            if said and said == self._base_code(str(cmd["base"])):
                return group[:i]
        return group

    def _base_code(self, text: str) -> str | None:
        """The code of the one base `text` names, also with its kind said again ("monarch shield"); else None."""
        m = self.cat.base(text)
        if m.ok:
            return m.entry.code
        name, _, kind = text.strip().rpartition(" ")
        said = self.cat.kinds_in(kind)
        m = self.cat.base(name)
        return (
            m.entry.code
            if said and m.ok and self.cat.is_kind(m.entry.code, said)
            else None
        )

    def _names_end(self, after: str) -> int | None:
        """Where "on/for/onto <character>" starts in a "with ..." clause ("with 15 all res on pal"), so a name
        without "my" ends the rolls like "on my sorc" does. The word must be a character of the Save folder: its
        whole name, the start of it (3 letters or more), or a class word ("pal", "sorc") of a class it has. Not
        a close spelling or a part inside a name, and not a word a stat line itself ends with ("on striking")."""
        try:
            chars = self.characters()
        except Exception:
            return None
        names = [catalog.fold(str(c.get("name") or "")) for c in chars]
        classes = {c.get("class") for c in chars}
        words = {
            w for cls, ws in catalog.CLASS_WORDS.items() if cls in classes for w in ws
        }
        for m in re.finditer(
            r"\b(?:for|on|onto)\s+((?:[a-z][\w-]*)(?:\s+[a-z]+)?)", after
        ):
            two = m.group(1)
            for q in (two, two.split()[0]):
                if q in _STAT_TAILS:
                    continue
                if q in words or any(
                    n == q or (len(q) >= 3 and n.startswith(q)) for n in names if n
                ):
                    return m.start()
        return None

    @staticmethod
    def _stat_piece(group: list[str]) -> list[dict]:
        """The roll one piece of a "with ..." clause chooses, [] for none: exactly one number and a stat. "max" is
        part of the stat when another stat word stands beside it ("35 max mana", "max 20 all res"); alone, or
        without a number ("max rolls", "max mf"), it chooses no roll. Nor do sockets or ethereal, with "max" or
        without ("4 max sockets")."""
        nums = [int(t) for t in group if _is_int(t)]
        stat = " ".join(t for t in group if not _is_int(t))
        said = [w for w in itemwords.words(stat) if w != "maximum"]
        if len(nums) != 1 or not said or any(w in _NOT_A_ROLL for w in said):
            return []
        return [{"stat": stat, "value": nums[0]}]

    @staticmethod
    def _pick_roll(stat: str, cands: list[tuple[object, list[str]]]) -> list:
        """itemwords.pick for the stat as the player said it; only when nothing fits, again without the words that
        may be grammar or emphasis: "increase(d)", then "max(imum)", then both."""
        grammar, emphasis = "increase increased", "max maximum"
        for drop in ("", grammar, emphasis, f"{grammar} {emphasis}"):
            ids = itemwords.pick(itemwords.without(stat, drop), cands)
            if ids:
                return ids
        return []

    def _chosen_rolls(
        self,
        chosen: list[dict],
        rolls: list[dict],
        label: str,
        cmd: dict,
        ethereal: bool = False,
        level: int | None = None,
    ):
        """{roll key: value} for the stats the player chose on a new item, each matched to the item's own rolls
        as the edit command matches them (itemwords.pick), and if none fits, without "increased" or "max"
        (_pick_roll: "max 141 defense" is Defense 141). A stat the item does not roll, a tie, or a number out of
        the roll's range is an Ask naming what it can be, with one choice: the same request at the range's end
        (_to_range); nothing is clamped without that click. A roll that picks a skill or a class (the Hellfire
        Torch's class, Ormus' Robes' Sorceress skill) is not a number a player chooses: "with 15 fire" on Ormus'
        Robes is its Fire Skill Damage, not a rolled Fire Bolt. A number is the one the item will show (`ethereal`,
        on a character of `level`), and so are the ranges in a question; the values returned are the stored
        ones."""
        rolls = [r for r in rolls if not self._choice(r)]
        shows: dict = {}  # roll key -> {stored value: shown number}, where the two differ
        seen: dict = {}  # roll key -> the roll with its shown range and value
        for r in rolls:
            seen[r["key"]] = r
            to = self._shown_values(r, ethereal, ethereal, level)
            if to:
                shows[r["key"]] = to
                seen[r["key"]] = dict(
                    r,
                    min=min(to.values()),
                    max=max(to.values()),
                    value=_shown(self.t, r, r["value"], ethereal, level),
                )
        fixed: dict = {}
        out: list = []
        for s in chosen:
            stat, n = str(s["stat"]), s["value"]
            ids = self._pick_roll(
                stat, [(r["key"], [r.get("line") or ""]) for r in rolls]
            )
            if not ids:
                if not rolls:
                    return Ask(
                        f"{label} has no rolls to choose: its stats are always the same. I can make it as it "
                        "is, with perfect rolls."
                    )
                attrs = [
                    r for r in seen.values() if _ATTR_LINE.search(r.get("line") or "")
                ]
                if set(itemwords.words(stat)) <= _ATTR_WORDS and attrs:
                    return Ask(
                        f"{label} has no roll for all attributes: it rolls "
                        + " and ".join(_ranged(r) for r in attrs)
                        + f'. Say which, like "{label} with {max(attrs[0]["min"], attrs[0]["max"])} '
                        + f'{_stat_name(attrs[0]["line"]).lower()}".'
                    )
                return Ask(
                    f'{label} has no roll like "{n} {stat}", and I can\'t add stats an item does not have. '
                    "It rolls: " + "; ".join(_ranged(r) for r in seen.values()) + "."
                )
            if len(ids) > 1:
                return Ask(
                    f'Which roll of {label} is "{stat}": '
                    + " or ".join(_ranged(r) for k, r in seen.items() if k in ids)
                    + "? Say it with that roll's name."
                )
            r, to = seen[ids[0]], shows.get(ids[0])
            lo, hi = sorted((r["min"], r["max"]))
            n = _coerce_roll_sign(r, n)
            if n != s["value"]:
                s["value"] = n
            stored, near = n, None
            if to:
                whole = next(x for x in rolls if x["key"] == ids[0])
                # the preview's own value is the best one: no roll was chosen for it
                stored, near = _stored(dict(whole, perfect_value=whole["value"]), to, n)
            if near is not None:
                out.append((r["line"], lo, hi, s, near))
            elif stored is None or not (to or lo <= n <= hi):
                out.append((r["line"], lo, hi, s))
            fixed[r["key"]] = stored
        return self._to_range(label, out, cmd) if out else fixed

    def _mine(
        self, who: str, q: str, stash: bool = False, moving: bool = False
    ) -> list[dict]:
        """The items of `who` (the mercenary's too) whose name matches `q`; with `stash` the items of the shared
        stash the character opens in the game too (the hardcore one for a hardcore character): only the ones
        there when the request says "in/from the shared stash" (`moving`: see _says_shared), else only when the
        character has none."""
        hits = self.mgr.run(
            "find",
            {
                "query": catalog.fold(q)[:60],
                "limit": 50,
                "owners": [who, self._shared(who)] if stash else [who],
            },
        )["results"]
        own_all = self._only_pinned(
            [h for h in hits if h.get("owner") == who and not h.get("socketed_in")]
        )
        own = [h for h in own_all if h.get("container") not in ("corpse", "golem")]
        tail = [h for h in own_all if h.get("container") in ("corpse", "golem")]
        if not stash:
            return own or tail
        shared = self._only_pinned(
            [
                h
                for h in hits
                if h.get("owner") == self._shared(who)
                and not h.get("socketed_in")
                and h.get("key")
            ]
        )
        if self._pin:
            return own + shared
        if self._says_shared(moving):
            return shared
        return own or shared or tail

    @staticmethod
    def _tail_ask(who: str, h: dict) -> Ask | None:
        c = h.get("container")
        if c == "corpse":
            return Ask(
                f"{h['name']} is lying on {who}'s corpse. Open the Character tab and press Take them back "
                "(or Take it back) first."
            )
        if c == "golem":
            return Ask(
                f"{h['name']} is {who}'s Iron Golem and cannot be edited, moved, copied, or deleted as an item."
            )
        return None

    def _from(self, who: str, h: dict) -> str:
        """Where an item `_mine` found is, in words: "Bob's stash", "the hardcore shared stash (tab 2)"."""
        if h.get("owner") and h["owner"] != who:
            return charview._of(h["owner"]) + (
                f" (tab {h['tab']})" if h.get("tab") else ""
            )
        return f"{who}'s {h.get('container')}"

    def _mentions(self, item: str) -> list[tuple[int, int]]:
        """Where the request names the item, as (first word, word after it): a name of several words, or two names
        in a row ("harlequin crest shako"), is one mention."""
        full = self.cat.find(item)
        entry = full.entry if full.ok and full.how in ("exact", "alias") else None
        rolls = {"perfect", "low", "random", "eth", "ethereal"}
        own = set(catalog.fold(item).split()) - _FILLER - rolls - set(_QUALITY)
        ws = self._said.split()
        out: list[tuple[int, int]] = []
        i = 0
        while i < len(ws):
            for n in range(0 if ws[i] in _FILLER else min(4, len(ws) - i), 0, -1):
                es = self.cat._named(" ".join(ws[i : i + n]), list)
                if (n == 1 and ws[i] in own) or (
                    entry is not None and any(e.name == entry.name for e in es)
                ):
                    if out and set(ws[out[-1][1] : i]) <= {"of", "the"}:
                        out[-1] = (out[-1][0], i + n)
                    else:
                        out.append((i, i + n))
                    i += n
                    break
            else:
                i += 1
        return out

    def _asks_new(self, before: str) -> bool:
        """Is the item named after the words `before` a new one, or one to copy, and not one to change: "give me a
        shako", "make a copy of my shako"."""
        clause = _CLAUSE.split(before)[-1]
        if _COPY_ASKED.search(clause):
            return True
        said = ""  # "a" of "a low roll shako", "the" of "the shako"
        for w in reversed(clause.split()):
            if w in _PREPOSITIONS:
                break
            if w in ("a", "an", "another", "the", "my", "his", "her", "this", "that"):
                said = w
                break
        if said and said not in ("a", "an", "another"):
            return False
        made = any(c.get("do") in ("give", "equip") for c in self._cmds)
        return bool(_NEW_ASKED.search(clause) or (said and made))

    def _named_places(self, item: str) -> set[str]:
        """The character's own place the request names right after the item's name: "the shako in my stash". None
        when the place is where a new item, a copy or the item itself goes, or when the item is also named without
        that place ("... and my worn shako perfect"): which of the two a command is about is not known here."""
        ws = self._said.split()
        out = set()
        for i, j in self._mentions(item):
            before = " ".join(ws[:i])
            if self._asks_new(before):
                continue
            rest = " ".join(ws[j:])
            m = OWNED_PLACE.search(rest)
            gap = rest[: m.start()] if m else ""
            near = m and j - i + len(gap.split()) <= 4
            at = len(" ".join(ws[:j])) + 1  # where `rest` starts
            goes = near and is_destination(self._said, at + m.start(), at + m.end())
            if near and not goes and not _NEXT_ITEM.search(" " + gap):
                out.add(_container(m))
            else:
                out.add("")
        return out if len(out) == 1 and not out & {"", "shared"} else set()

    def _move_source(self, item: str) -> str | None:
        """The character's own place a move request says the item is in: "stash" for "move the shako in my stash to
        my inventory". None when it names none, or when the item is also named without that place: which of the
        two a command is about is not known here."""
        spans = []  # each move's item, as (first word, word after it), and its source
        for mv in read_moves(self._said):
            i = len(self._said[: mv.at].split()) - len(mv.said.split())
            spans.append((i, i + len(mv.item.split()), mv.source))
        out = {
            next((src for a, b, src in spans if a <= i and j <= b), None)
            for i, j in self._mentions(item)
        } or {src for _, _, src in spans}  # a misspelt name is no mention
        src = out.pop() if len(out) == 1 else None
        return None if src == "shared stash" else src  # that one: see _says_shared

    def _on_merc(self, item: str) -> bool:
        """Does the request call this command's item the mercenary's: "my merc's weapon", "the helm on my merc",
        "the weapon my merc has"? A mercenary in another clause does not count ("delete my weapon and revive my
        merc"). A clicked choice says itself which item it is."""
        ws = self._said.split()
        named = catalog.fold(item).split()
        if not self._pin and len(named) > 1 and (_MERC | _MERCS) & set(named):
            return (
                True  # also a clicked choice's "merc insight", read without the request
            )
        if self._pin or not (_MERC | _MERCS) & set(ws):
            return False
        while len(named) > 1 and named[0] in _OWNER | _HIS:  # "his weapon"
            named.pop(0)
        item = " ".join(named)
        # the words that follow a comma, and those that follow the end of a sentence
        cuts, stops, n = set(), set(), 0
        for part in re.split(r"([;.!?,])", self._raw):
            if part in (";", ".", "!", "?", ","):
                cuts.add(n)
                if part != ",":
                    stops.add(n)
            else:
                n += len(catalog.fold(part).split())

        def someone(between: list[str]) -> bool:
            """Do these words name a character or a class, whose "his weapon" may then be?"""
            text = f" {' '.join(between)} "
            names = {catalog.fold(c["name"]) for c in self.characters()}
            names.update(w for v in catalog.CLASS_WORDS.values() for w in v)
            return any(f" {n} " in text or f" {n}s " in text for n in names if n)

        def tied(i: int, j: int, loose: bool = False) -> bool:
            """Is the item named by the words i to j the mercenary's? `loose`: these words may be no item."""
            d = i - 1
            while d >= 0 and ws[d] in _MERC_ADJ:
                d -= 1
            det = ws[d] if d >= 0 else ""
            before = [k for k in range(i) if ws[k] in _MERC | _MERCS]
            if det in _HIS and before and not someone(ws[before[-1] + 1 : i]):
                return True  # "revive my merc and delete his weapon"
            for k in range(i - 1, max(-1, i - 10), -1):  # "my mercs helm and boots"
                if k + 1 in stops or ws[k] in _MERC_STOP:
                    break
                if ws[k] in _MERCS:
                    return True
                if ws[k] in _MERC:  # "my merc weapon", not "revive my merc"
                    e = k + 1
                    while e < i and ws[e] in _MERC_ADJ:
                        e += 1
                    slot = any(ws[e] in v for v in SLOT_WORDS.values())
                    if k + 1 not in cuts and not loose and (e == i or slot):
                        return True
                    break
            if det != "my" and before and ws[0] in ("on", "from", "off"):
                if before[0] <= 2:  # "from my merc, remove the helm"
                    return True
            for k in range(j, min(len(ws), j + 8)):  # "the helm and boots on my merc"
                if k in stops:
                    break
                e = k
                while e < len(ws) and ws[e] in _MERC_AT:
                    e += 1
                if e > k:
                    while e < len(ws) and e < k + 6 and ws[e] not in _MERC | _MERCS:
                        if ws[e] not in _OWNER | _MERC_ADJ | {"act", "dead"} and not (
                            ws[e].isdigit()
                        ):
                            break
                        e += 1
                    on = e < len(ws) and ws[e] in _MERC | _MERCS
                    if ws[k] == "of" and k > j and not on:
                        continue  # "the fortitude and crown of ages on my merc"
                    # "put my helm on my merc", not "put the helm on my merc in my stash"
                    v = i - 1
                    while v >= 0 and ws[v] in _OWNER | _MERC_ADJ:
                        v -= 1
                    puts = (
                        ws[k] in ("on", "in")
                        and v >= 0
                        and ws[v] in _PUTS
                        and not {"away", "in", "into", "to", "inside"}
                        & set(ws[e + 1 : e + 2])
                    )
                    return on and not puts and k not in cuts
                # "the weapon (that) my merc has", not "my helm, my merc has a better one"
                e += ws[e] in ("that", "which")
                e += e < len(ws) and ws[e] in ("my", "the")
                if e + 1 < len(ws) and ws[e] in _MERC | _MERCS and k not in cuts:
                    e += 1
                    e += ws[e] == "is" and e + 1 < len(ws)
                    after = ws[e + 1] if e + 1 < len(ws) else ""
                    return ws[e] in _MERC_HAS and after not in ("a", "an", "no")
                if ws[k] in _MERC_STOP or (ws[k] == "the" and det == "my"):
                    break
            return False

        def kept(i: int, j: int) -> bool:
            """Is the item of the words i to j one the request leaves as it is: "keep my weapon", "my weapon
            stays"?"""
            for k in range(i - 1, -1, -1):
                if k + 1 in cuts or ws[k] in ("then", "but"):
                    break
                if ws[k] in _NOT | _KEEPS:
                    return True
                if ws[k] in _MERC_VERBS:  # "dont delete my weapon"
                    if _NOT & set(ws[max(0, k - 2) : k]):
                        return True
                    break
                plain = _OWNER | _MERC_ADJ | _MERC | _MERCS
                if ws[k] == "and" and not set(ws[k + 1 : i]) <= plain:
                    break
            skip = _MERC_AT | _OWNER | _MERC | _MERCS | _MERC_HAS
            skip |= {"can", "should", "must", "is"}
            while j < len(ws) and j not in cuts and ws[j] in skip:
                j += 1
            return j < len(ws) and j not in cuts and ws[j] in _STAYS

        def bare(name: str) -> str:
            words = catalog.fold(name or "").split()
            return " ".join(w for w in words if w not in _MERC | _MERCS | _OWNER)

        at = self._mentions(item)
        if not at:  # "helmet" where the command says "helm"
            same = {w for v in SLOT_WORDS.values() if set(named) & set(v) for w in v}
            at = [(i, i + 1) for i, w in enumerate(ws) if w in same - _MERC_ADJ]
        if not at:  # a misspelt name: what is said of the mercenary and is no other command's item
            others = {
                k
                for c in self._cmds
                if c.get("item") and bare(c["item"]) != bare(item)
                for i, j in self._mentions(c["item"])
                for k in range(i, j)
            }
            skip = others | {
                k
                for k, w in enumerate(ws)
                if w in _MERC_STOP | _MERC | _MERCS | _MERC_AT | _OWNER | {"and"}
            }
            return any(tied(k, k + 1, True) for k in range(len(ws)) if k not in skip)
        same = [c for c in self._cmds if bare(c.get("item")) == bare(item)]
        if len(same) != len(at):
            at = [m for m in at if not kept(*m)] or at
        said = [tied(i, j) for i, j in at]
        n = next((k for k, c in enumerate(same) if c is self._cmd), 0)
        # "make my merc's weapon ethereal and delete my weapon": each command its own mention
        return said[n if len(same) == len(said) else 0]

    def _merc_item(self, cmd: dict, who: str):
        """The item of `who`'s mercenary the command names, as _own_item gives it: what it wears in the slot
        named, else the one with that name. An Ask when it has none; never the character's own item."""
        ws = [w for w in catalog.fold(cmd["item"]).split() if w not in _MERC | _MERCS]
        while ws and ws[0] in _OWNER | _HIS:  # "his weapon", "my merc's weapon"
            ws.pop(0)
        while ws and ws[-1] in _OWNER | _MERC_AT:  # "the helm on my merc"
            ws.pop()
        text = " ".join(ws)
        mi = self.mgr.run("show", {"name": who, "section": "mercenary"}).get(
            "mercenary"
        )
        mi = mi or {}
        items = [
            i for i in mi.get("items") or [] if i.get("key") and not mi.get("dead")
        ]
        slots = [f"equipped {sl}" for sl, v in SLOT_WORDS.items() if text in v]
        got = [i for i in items if i.get("where") in slots]
        if slots == ["equipped left hand"]:  # not a second weapon or a quiver
            got = [i for i in got if i.get("kind") == "armor"]
        if slots == ["equipped right hand"] and not got:  # a bow is in either hand
            got = [i for i in items if i.get("kind") == "weapon"][:1]
        ws = [] if slots else text.split()
        for n in range(len(ws), 0, -1):
            q = " ".join(ws[:n])
            m = self.cat.find(q)
            full = m.ok and m.how in ("exact", "alias")
            if n < len(ws) and not full:
                continue  # "insight polearm" is an Insight; "grim tread" is not a Grim Fist
            names = [q, m.entry.name] if full else [q]
            for name in names:
                worn = {
                    f"equipped {h.get('slot')}"
                    for h in self._mine(who, name)
                    if h.get("container") == "mercenary"
                }
                got = got or [i for i in items if i.get("where") in worn]
            if got or full:
                break  # "deaths fathom" is Death's Fathom, not a Death Suit
        if not got:
            return Ask(
                f'{who}\'s mercenary has no item matching "{text or cmd["item"]}".'
            )
        if len(got) > 1:
            return Ask(
                f'{who}\'s mercenary has {len(got)} items matching "{text}". Which one?',
                sorted({i["name"] for i in got}),
            )
        return {
            "key": got[0]["key"],
            "merc": True,
            "name": got[0]["name"],
            "place": "the mercenary",
            "owner": who,
            "from": f"{who}'s mercenary",
        }

    def _own_item(
        self,
        cmd: dict,
        who: str,
        stash: bool = False,
        placed: bool = False,
        source: str | None = None,
    ):
        """The item of `who` the command names (worn first, then carried, stashed, the mercenary's; with `stash`
        the shared stash's too, see _mine): its key, its owner (the character or a shared stash), whether the
        mercenary wears it, and words for it. The tables' name is tried too ("hoto"). With `placed`, only the
        copies in the place the request names for it, and with `source` only those in that place of the
        character's, when there are any."""

        if self._new_item:
            return dict(self._new_item)
        if self._on_merc(cmd["item"]):
            return self._merc_item(cmd, who)

        moving = cmd.get("do") == "move"

        def mine(q: str) -> list[dict]:
            there = [
                h for h in self._mine(who, q) if source and h.get("container") == source
            ]
            return there or self._mine(who, q, stash, moving)

        sides = [w for w in ("left", "right") if w in self._said.split()]
        ws = [
            w for w in cmd["item"].split() if w.lower() not in ("left", "right")
        ] or cmd["item"].split()
        cmd = dict(cmd, item=" ".join(ws))
        places = self._named_places(cmd["item"]) if placed and not self._pin else set()
        if source:
            places = {source}
        got = []
        slot1 = [
            sl for sl, words in SLOT_WORDS.items() if catalog.fold(cmd["item"]) in words
        ]
        if len(slot1) == 1:
            # "my helm", "my boots": what the character wears there, whatever else has that word in its name
            got = self._only_pinned(
                [
                    h
                    for h in self.mgr.run("items", {"owner": who})["items"]
                    if _worn_in(h, slot1[0]) and h.get("key")
                ]
            )
            for h in got:
                h.update(container="equipped", slot=slot1[0])
            if got and not (
                places and any(h.get("container") in places for h in mine(cmd["item"]))
            ):
                ws = []
        full = self.cat.find(cmd["item"])
        named = full.ok and full.how in ("exact", "alias") and full.entry.kind != "item"
        for n in range(
            len(ws), 0, -1
        ):  # "gore riders crushing blow": the longest start of it the character has
            if named and n < len(ws):
                break  # "deaths fathom" is Death's Fathom: not having one is not having a Death Suit
            text = " ".join(ws[:n])
            got = mine(text)
            if not got:
                m = self.cat.find(text)
                if m.ok and m.how in ("exact", "alias"):
                    got = mine(m.entry.name)
            if got:
                break
        got = [h for h in got if h.get("container") in places] or got
        # "my boots" are the character's (the mercenary's: _merc_item)
        got = [h for h in got if h.get("container") != "mercenary"] or got
        if not got and stash and self._says_shared(moving):
            return Ask(
                f'{charview._of(self._shared(who)).capitalize()} has no item matching "{cmd["item"]}".'
            )
        if not got:  # "my helm", "my armor": the item worn in that slot
            slots = [
                sl
                for sl, words in SLOT_WORDS.items()
                if catalog.fold(cmd["item"]) in words
            ]
            if catalog.fold(cmd["item"]) in SLOT_WORDS:
                slots = [catalog.fold(cmd["item"])]
            if len(slots) == 1:
                got = self._only_pinned(
                    [
                        h
                        for h in self.mgr.run("items", {"owner": who})["items"]
                        if _worn_in(h, slots[0]) and h.get("key")
                    ]
                )
                for h in got:
                    h.update(container="equipped", slot=slots[0])
        if not got:
            return Ask(f'{who} has no item matching "{cmd["item"]}".')
        if all(h.get("container") in ("corpse", "golem") for h in got):
            return self._tail_ask(who, got[0])
        if len({h["name"] for h in got}) > 1:
            worn = [h for h in got if h.get("container") in ("equipped", "mercenary")]
            if len({h["name"] for h in worn}) == 1:
                got = worn
            else:
                return self._which_copy(
                    f'{who} has {len(got)} items matching "{cmd["item"]}". Which one?',
                    got,
                    cmd,
                    who,
                    sorted({h["name"] for h in got})[:8],
                )
        got.sort(key=lambda h: h.get("container") not in ("equipped", "mercenary"))
        if len(sides) == 1:  # "my left soj": the one on that side
            got.sort(key=lambda h: sides[0] not in str(h.get("slot") or ""))
        h = got[0]
        merc = h.get("container") == "mercenary"
        key = h.get("key")
        if merc:
            mi = self.mgr.run("show", {"name": who, "section": "mercenary"})[
                "mercenary"
            ]
            key = next(
                (
                    i["key"]
                    for i in mi.get("items", [])
                    if i.get("where") == f"equipped {h.get('slot')}"
                ),
                None,
            )
        if not key:
            return self._tail_ask(who, h) or Ask(
                f"I could not find {h['name']} on {who} again."
            )
        place = "the mercenary" if merc else h.get("container") or "?"
        if h.get("slot") and not merc and len(got) > 1:
            place += f", {h['slot']}"
        return {
            "key": key,
            "merc": merc,
            "name": h["name"],
            "place": place,
            "owner": h.get("owner") or who,
            "from": f"{who}'s mercenary"
            if merc
            else self._from(who, dict(h, container=place)),
        }

    def _pin_cmd(self, cmd: dict, h: dict) -> dict | None:
        """`cmd` for exactly the item `h` (an items listing row): its name with the pin of its key."""
        item = _pinned(h.get("name") or "", h.get("key"))
        return dict(cmd, item=item) if item and cmd.get("do") else None

    def _which_copy(
        self,
        question: str,
        got: list[dict],
        cmd: dict,
        who: str,
        labels: list | None = None,
    ) -> Ask:
        """Which of the player's items: one choice per copy, saying where it lies ("Harlequin Crest (stash 3,1)",
        "(the shared stash, tab 2 at 0,4)", "(equipped, head)") and, among copies of one name, how it differs from
        the others: defense, the first two lines not on every copy, sockets, ethereal ("141 def, eth"). Each
        choice is the command for that copy. Past 8 copies the question says how many were left out and that a
        click in the Character tab reaches them (a roll typed in the chat would make a new item). A copy without
        a key (the mercenary's, from the search) leaves every choice a bare label (`labels`, else the same words)."""

        def where(h: dict) -> str:
            at = (
                f" {h['x']},{h['y']}"
                if h.get("x") is not None
                and h.get("y") is not None
                and h.get("container") not in ("equipped", "belt", "mercenary")
                else ""
            )
            if h.get("owner") and h["owner"] != who:
                if h.get("container") == "shared":
                    return (
                        charview._of(h["owner"])
                        + (f", tab {h['tab']}" if h.get("tab") else "")
                        + (" at" + at if at else "")
                    )
                return self._from(who, h) + at
            c = h.get("container") or h.get("where") or "?"
            return f"{c}, {h['slot']}" if h.get("slot") else f"{c}{at}"

        diff = self._differences(got)
        opts = [
            (
                f"{catalog.clean(h.get('name') or '')} ({where(h)})"
                + (f": {d}" if d else ""),
                self._pin_cmd(cmd, h),
            )
            for h, d in zip(got, diff)
        ]
        ask = self._ask(
            question, opts, "to pick one of those, click it in the Character tab"
        )
        if not ask.picks and labels is not None:
            return Ask(ask.question, labels)
        return ask

    def _differences(self, got: list[dict]) -> list[str]:
        """For each copy, what sets it apart from the other copies of its name, in a few words: its defense when
        theirs differs, the first two of its lines that not every copy has (one after a defense), its sockets and
        "eth" when those differ (a copy with none, or not ethereal, says nothing of it). Empty for a copy alone of its name, or when the listing cannot be read."""
        rows: dict[str, dict] = {}
        for owner in {h.get("owner") for h in got if h.get("owner")}:
            try:
                for r in self.mgr.run("items", {"owner": owner})["items"]:
                    if r.get("key"):
                        rows[f"{owner}\0{r['key']}"] = r
            except Exception:  # an owner the listing cannot read: its copies are told apart by place only
                continue
        row = [rows.get(f"{h.get('owner')}\0{h.get('key')}") for h in got]

        def norm(
            ln: str,
        ) -> (
            str
        ):  # a per-level line reads differently on a character and in the shared stash
            return "per level" if _PER_LEVEL.search(ln) else ln

        def short(ln: str) -> str:
            ln = catalog.clean(ln)
            return ln if len(ln) <= 40 else ln[:39].rstrip() + "\u2026"

        out = []
        for i, h in enumerate(got):
            r = row[i]
            peers = [
                row[j]
                for j, g in enumerate(got)
                if g.get("name") == h.get("name") and row[j] is not None
            ]
            if r is None or len(peers) < 2:
                out.append("")
                continue
            parts = []
            if (
                len({p.get("defense") for p in peers}) > 1
                and r.get("defense") is not None
            ):
                parts.append(f"{r['defense']} def")
            common = set.intersection(
                *(set(map(norm, p.get("lines") or [])) for p in peers)
            )
            parts += [
                short(ln) for ln in r.get("lines") or [] if norm(ln) not in common
            ][: 1 if parts else 2]
            if len({p.get("sockets") or 0 for p in peers}) > 1:
                n = r.get("sockets") or 0
                if n:  # a copy without sockets says nothing of them, as one not ethereal says nothing of that
                    parts.append(f"{n} socket{'' if n == 1 else 's'}")
            elif len({tuple(p.get("socketed") or []) for p in peers}) > 1 and r.get(
                "socketed"
            ):
                parts.append(
                    "with " + ", ".join(catalog.clean(x) for x in r["socketed"][:2])
                )
            if len({bool(p.get("ethereal")) for p in peers}) > 1 and r.get("ethereal"):
                parts.append("eth")
            out.append(", ".join(parts))
        return out

    def _says_item(self, ws: list[str], item: str, entry) -> bool:
        """Do the words `ws` start with the item's name: one of its own words, or a name the tables give the
        same item ("soj" for The Stone of Jordan)."""
        own = set(catalog.fold(item).split()) - _FILLER
        if ws and ws[0] in own:
            return True
        for n in (3, 2, 1):
            if len(ws) >= n:
                m = self.cat.find(" ".join(ws[:n]))
                if (
                    m.ok
                    and m.how in ("exact", "alias")
                    and entry is not None
                    and m.entry.name == entry.name
                ):
                    return True
        return False

    # ------------------------------------------------------------ qualities a new item cannot be given here
    def _unworded(self, cmd: dict) -> dict:
        """A give or equip without the quality word the model left in a name ("superior archon plate"), which
        _worded keeps for the question. Only when the name is known without the word and not with it."""
        if cmd.get("do") not in ("give", "equip"):
            return cmd
        for k, find in (("base", self.cat.base), ("item", self.cat.find)):
            text = str(cmd.get(k) or "")
            words = [_QUALITY[catalog.fold(w)] for w in _QUALITY_RE.findall(text)]
            rest = " ".join(_QUALITY_RE.sub(" ", text).split())
            if not words or not rest or (m := find(text)).ok or m.choices:
                continue
            m = find(rest)
            if k == "item" and not (m.ok or m.choices):
                m = find(self._mend({**cmd, "item": rest})["item"])
            if m.ok or m.choices or (k == "item" and self.cat.pieces(rest)):
                cmd = {**cmd, k: rest}
                self._worded[catalog.fold(rest)] = words
        return cmd

    def _quality_mentions(self, item: str, entry) -> list[tuple[bool, list[str]]]:
        """Each place the request names the item: (it is the player's own, "my ...", the quality words just
        before the name, with only an article, "eth", "perfect" or a socket count between)."""
        out, raw = [], self._raw
        cuts = [0, *(m.start() for m in _QUALITY_CUT.finditer(raw)), len(raw)]
        for a, b in zip(cuts, cuts[1:]):
            ws = catalog.fold(raw[a:b]).replace("low quality", "low_quality").split()
            ws = [w.replace("_", " ") for w in ws]
            i = 0
            while i < len(ws):
                n = 0
                if ws[i] not in _QUALITY and not _QUALITY_GAP.fullmatch(ws[i]):
                    n = self._name_length(ws[i:], item, entry)
                if not n:
                    i += 1
                    continue
                j, words = i, []
                while j and (
                    ws[j - 1] in _QUALITY or _QUALITY_GAP.fullmatch(ws[j - 1])
                ):
                    j -= 1
                    if ws[j] in _QUALITY:
                        # "superior monarch" as a table's own name is that item
                        m = self.cat.find(" ".join(ws[j : i + n]))
                        if not (m.ok and m.how in ("exact", "alias")):
                            words.insert(0, _QUALITY[ws[j]])
                own = j > 0 and ws[j - 1] in ("my", "his", "her", "their")
                if j and ws[j - 1] in ("not", "non", "no", "without"):
                    words = []  # "a non upgraded shako"
                out.append((own, list(dict.fromkeys(words))))
                i += n
        return out

    def _name_length(self, ws: list[str], item: str, entry) -> int:
        """How many of the words `ws` start with name the item; 0 when they name another ("plate mail" is not
        the Archon Plate) or none."""
        end = next((k for k, w in enumerate(ws[:4]) if w in _QUALITY), 4)
        for n in range(min(end, len(ws)), 0, -1):
            m = self.cat.find(" ".join(ws[:n]))
            if m.ok and entry is not None and m.entry.name == entry.name:
                return n
            if m.ok and m.how != "close" and n > 1:
                return 0
        if not self._says_item(ws, item, entry):
            return 0
        own, n = set(catalog.fold(item).split()) | {"of", "the"}, 1
        while n < len(ws) and ws[n] in own:
            n += 1
        return n

    def _qualities(self, cmd: dict, key: str, entry) -> list[str]:
        """The quality words the player gives the item (`key` "item") or the runeword base ("base") that this
        give or equip makes, read from the request, else from the name the model wrote."""
        text = str(cmd.get(key) or "")
        if not text:
            return []
        got = []
        if _QUALITY_RE.search(self._raw):
            got = self._quality_mentions(text, entry)
        if not any(words for _, words in got):
            return self._worded.get(catalog.fold(text), [])
        # "a superior monarch and a monarch": as many commands for it as mentions, each has its own
        same = [
            c
            for c in self._cmds
            if c.get(key) and catalog.fold(c[key]) == catalog.fold(text)
        ]
        at = next((i for i, c in enumerate(same) if c is self._cmd), None)
        if at is not None and len(same) == len(got):
            return got[at][1]
        new = [words for own, words in got if not own]
        return next((w for w in new or [words for _, words in got] if w), [])

    def _quality_ask(self, cmd: dict, e) -> Ask | None:
        """The question for a new item asked for with a quality it cannot be given here, with one choice that
        makes it without; None when the request has no such word for it. `e`: what _item gave for its name."""
        entry = None if isinstance(e, Ask) else e
        if entry is None and not e.choices and not self.cat.pieces(cmd["item"]):
            return None  # not a name the tables know: that is the question
        base = self.cat.base(cmd["base"]) if cmd.get("base") else None
        name = entry.name if entry else cmd["item"]
        of_item = self._qualities(cmd, "item", entry)
        of_base = self._qualities(cmd, "base", base.entry) if base else []
        if not of_item and not of_base:
            return None
        if of_item:
            what = f"a new {name.removeprefix('The ')} {' and '.join(of_item)}"
        else:
            on = base.entry.name if base.ok else cmd["base"]
            what = f"the {on} of a new {name} {' and '.join(of_base)}"
        pick = dict(cmd)
        if entry and (
            (m := self.cat.find(cmd["item"])).entry != entry or not m.ok
        ):  # the request told which one ("cold die facet"): the click has no request
            named = entry.kind != "item" and entry.id is not None
            pick["item"] = f"{entry.name} #{entry.id}" if named else entry.name
        return self._ask(
            f"I cannot make {what} from the chat. Make it without that?",
            [("Yes, make it without that", self._keep_rolls(pick, cmd, entry))],
        )

    # ------------------------------------------------------------ changes of an item no command makes
    def _undone(self, cmd: dict, it: dict, code: str) -> list[str]:
        """The changes no command makes ("upgraded", "desecrated", "personalized") that the request asks for on the
        item `it` of an edit, in its words' order: the verb with the item or "it" as its object, or the result
        after "make my X". A word that describes the item ("my upgraded vipermagi") or is about another is none."""
        if not _UNDONE_RE.search(self._raw):
            return []
        mine, own = set(), set()  # its names in the tables, and the words of its name
        for n in (cmd["item"], re.sub(r" [(][^)]*[)]$", "", catalog.clean(it["name"]))):
            ws = catalog.fold(_QUALITY_RE.sub(" ", n)).split()
            ws = [w for w in ws if w not in ("left", "right")]
            if ws:
                m = self.cat.find(" ".join(ws))
                mine |= {m.entry.name} if m.ok else set()
                own |= set(ws) - _FILLER

        def named(ws: list[str]) -> tuple[bool, int] | None:
            """(it is this item, how many words) when `ws` start with an item's name. Whole and short names only:
            the catalog's search for a near one is too slow for every word of a request."""
            if not ws or ws[0] in _QUALITY or ws[0] in _BEFORE_NAME:
                return None
            for n in range(min(4, len(ws)), 0, -1):
                text = " ".join(ws[:n])
                es = self.cat._named(text, list)
                ours = any(e.name in mine for e in es) or (
                    n == 1
                    and (
                        text in own
                        or not es
                        and any(len(w) > 4 and catalog._alike(text, w) for w in own)
                    )
                )
                if ours:
                    while n < len(ws) and ws[n] in own | {"of", "the"}:
                        n += 1
                    return True, n
                if es and not self._is_filler(text):
                    return False, n
            return None

        last: bool | None = None  # is "it" this item; None before any item is named
        seen = False

        def thing(ws: list[str], i: int) -> tuple[bool | None, int] | None:
            """(is it this item, where the words after it start) of the object at `i`; None when there is none."""
            if i >= len(ws) or ws[i] in _PHRASE_END:
                return None
            if ws[i] in _ONE:
                return last, i + 1
            if ws[i] in _MANY:
                return seen or last, i + 1
            if ws[i] in _OWNER and ws[i + 1 : i + 2] in (["item"], ["piece"], ["base"]):
                return last, i + 2
            other = None
            for j in range(i, min(i + 6, len(ws))):
                if ws[j] in _PHRASE_END or ws[j] in _UNDONE_VERBS:
                    break
                hit = named(ws[j:])
                if hit and hit[0]:
                    return True, j + hit[1]
                other = other or (hit and (False, j + hit[1]))
            return other or (False, i + 1)

        def upgrades(ws: list[str]) -> bool:
            """Is "upgrade my X" + `ws` about its base ("to elite"), not its rolls or another item to wear."""
            while ws and (
                ws[0] == "base" or any(ws[0] in v for v in SLOT_WORDS.values())
            ):
                ws = ws[1:]
            if not ws or ws[0] not in ("to", "into"):
                return not ws or ws[0] in _UPGRADE_ON
            to = [w for w in ws[1:] if w not in _OWNER and w not in _ONE]
            if not to or to[0] in _TIER:
                return bool(to) and not {"roll", "rolls", "stats", "sockets"} & set(to)
            tiers = {c.strip() for c in self.t.item(code).tiers or ()}
            return any(
                (m := self.cat.base(" ".join(to[:n]))).ok and m.entry.code in tiers
                for n in range(min(3, len(to)), 0, -1)
            )

        def results(ws: list[str]) -> list[str]:
            """The result words in what follows "make my X"; not "like my upgraded shako"."""
            return [
                _UNDONE_WORDS[w]
                for k, w in enumerate(ws)
                if w in _UNDONE_WORDS
                and not (set(ws[:k]) & (_NOT | _OWNER | {"like", "as"}))
                and not named(ws[k + 1 :])
                and (ws[k + 1 : k + 2] != ["to"] or upgrades(ws[k + 1 :]))
            ]

        got: list[str] = []
        raw = re.sub(r"\([^)]*\)", " ", self._raw)
        parts = [ws for p in _PART_CUT.split(raw) if (ws := catalog.fold(p).split())]
        verb = None  # the change the last part asks for, for "upgrade my arach and my vipermagi"
        making: bool | None = False  # is what "make" is about this item
        chain = False  # the last verb is "make"
        bare = False  # "make my X" with nothing after it yet
        for at, ws in enumerate(parts):
            i, before, mute = 0, last, False
            events = {*_UNDONE_VERBS, *_MAKES}
            lead = next((k for k, w in enumerate(ws) if w not in _BEFORE_NAME), len(ws))
            if ws[0] in _UNDONE_WORDS:
                if making is not False:
                    got += results(ws)
            elif hit := named(ws[lead:]):  # one more item of the same verb
                rest = ws[lead + hit[1] :]
                if verb and hit[0] and (not rest or rest[0] in _PHRASE_END):
                    got.append(verb)
                if chain:
                    making = hit[0] or (bare and making)
                    bare = bare and not rest
                    got += results(rest) if making else []
            while i < len(ws):
                w = ws[i]
                if w in events and not (i and ws[i - 1] in _OWNER | {"any"}):
                    obj, mute = thing(ws, i + 1), False
                    if w in _MAKES:
                        verb, chain = None, True
                        making = obj[0] if obj else False
                        rest = ws[obj[1] :] if obj else []
                        bare = bool(obj) and not rest
                        if making is not False:
                            got += results(rest)
                    else:
                        verb, making, chain = _UNDONE_VERBS[w], False, False
                        rest = ws[obj[1] :] if obj else ws[i + 1 :]
                        if set(ws[:i]) & _NOT or (
                            verb == "upgraded" and not upgrades(rest)
                        ):
                            verb = None
                        about = obj[0] if obj else last
                        if not obj or about is None:  # "upgrade and perfect my X"
                            for nxt in parts[at + 1 :]:
                                if last is not None and nxt[0] not in (
                                    _EDITS | _UNDONE_VERBS.keys()
                                ):
                                    break
                                o = thing(nxt, 1)
                                if o:
                                    about = o[0]
                                    break
                        if verb and about is not False:
                            got.append(verb)
                    if obj and any(named(ws[k:]) for k in range(i + 1, obj[1])):
                        last = obj[0]
                        seen = seen or bool(last)
                    i = obj[1] if obj else i + 1
                    continue
                if w in ("with", "like", "as", "than", "to", "into"):
                    mute = True  # "with a perfect topaz": not what "it" is after
                if w in _ONE:
                    last = before
                elif not mute and (hit := named(ws[i:])):
                    last, seen = hit[0], seen or hit[0]
                    i += hit[1]
                    continue
                i += 1
        return list(dict.fromkeys(got))

    def _undone_ask(
        self, cmd, selected, it: dict, opt: dict, parts: list
    ) -> Ask | list:
        """The question for an edit asked for together with changes no command makes: why each is not made or
        where it can be, and one choice that makes the rest, when the rest changes something."""

        def listed(ws: list[str]) -> str:
            return ", ".join(ws[:-1]) + (" and " if ws[1:] else "") + ws[-1]

        # "make it perfect and eth" written as two edits of the item is one question, with both in its choice
        same = [
            c
            for c in self._cmds
            if c.get("do") == "edit"
            and catalog.fold(c["item"]) == catalog.fold(cmd["item"])
            and c.get("character") == cmd.get("character")
        ]
        rest = dict(cmd)
        if any(c is self._cmd for c in same):
            fields = [
                k for c in same for k in c if k not in ("do", "item", "character")
            ]
            if len(fields) == len(set(fields)):
                if same[0] is not self._cmd:
                    return []
                rest = {k: v for c in same for k, v in c.items()}
        name = catalog.clean(it["name"])
        rest["item"] = _click_item(it) or re.sub(r" [(][^)]*[)]$", "", name)
        why = {
            "upgraded": opt.get("upgrade_why"),
            "desecrated": (opt.get("desecration") or {}).get("why"),
        }
        can = {
            "upgraded": opt.get("upgrades"),
            "desecrated": (opt.get("desecration") or {}).get("can"),
            "personalized": opt.get("personalize"),
        }
        offered = [_UNDONE[q] for q in parts if can[q]]
        q = f"I cannot {listed([_UNDONE[q] for q in parts])} {name} from the chat."
        if offered:
            q += " Edit item on the Character tab can" + (
                "." if len(offered) == len(parts) else f" {listed(offered)} it."
            )
        for p in parts:
            if not can[p] and why.get(p):
                q += f" It cannot be {p}: {why[p]}."
        if not rest.keys() - {"do", "item", "character"}:
            return Ask(q)
        # the rest as the click will read it, without the request
        kept = {k: getattr(self, k) for k in _READING}
        try:
            r = self.resolve([rest], selected)
        finally:
            for k, v in kept.items():
                setattr(self, k, v)
        if any(s.args.get("key") != it["key"] for s in r.steps):  # another copy
            return Ask(f"{q} Ask for the other change alone.")
        if not r.steps and not r.asks[0].picks:
            if r.asks[0].question.endswith(_SAME):
                return Ask(f"{q} The rest is already as you asked.")
            return Ask(f"{q} {r.asks[0].question}")
        return self._ask(
            f"{q} Make only the other change?",
            [("Yes, make only the other change", rest)],
        )

    def _spare(self, cmd: dict, who: str, merc: bool):
        """An item the player already has, to be put on as it is: only when the request says it is theirs ("my
        shako", "my spare soj", "the shako in my stash", "the insight from the shared stash"). A Step when one
        item in the character's inventory, stash or cube or the shared stash matches, an Ask when several do or
        when the place the request names has none, None (a new item is made) otherwise or when the request changes
        the item (sockets, rolls, a corruption). An item an earlier command of the request moved out of the place,
        or that "wear it" stands for, is that very item."""
        if any(cmd.get(k) for k in ("sockets", "corrupt", "rolls", "ethereal", "base")):
            return None
        if self._moved and catalog.fold(cmd["item"]) in ("it", "them"):
            cmd = dict(cmd, item=self._moved[-1]["name"])
        said = self._said.split()
        full = self.cat.find(cmd["item"])
        entry = full.entry if full.ok and full.how in ("exact", "alias") else None
        place = None
        owned = False
        for i, w in enumerate(said):
            if (
                w in ("my", "spare")
            ):  # "my shako", "my spare soj", "the spare shako"; not "my merc an insight"
                j = i + 1
                while j < len(said) and (
                    said[j] in _SPARE_WORDS or said[j] in _QUALITY
                ):
                    j += 1
                if self._says_item(said[j : j + 3], cmd["item"], entry):
                    owned = True
        for m in OWNED_PLACE.finditer(
            self._said
        ):  # "the shako in my stash": the item's name just before it
            before = self._said[: m.start()].split()[-4:]
            if any(
                self._says_item(before[k:], cmd["item"], entry)
                for k in range(len(before))
            ):
                owned = True
                place = _container(m)
        if self._pin:  # a copy the player clicked: theirs, wherever it is
            owned, place = True, None
        here = bool(place) and self._lies_in(cmd["item"], place)
        it = [] if self._pin or not self.wears_it(cmd["item"]) else self._moved
        if here:  # not one a move took from another place than the request names
            it = [x for x in it if place in x["places"]]
        if not owned and not it:
            return None
        owners = (
            who,
            self._shared(who),
        )  # the shared stash the character opens: the hardcore one for hardcore

        def mine(q: str, place: str | None) -> list[dict]:
            hits = self.mgr.run(
                "find",
                {"query": catalog.fold(q)[:60], "limit": 50, "owners": list(owners)},
            )["results"]
            if not hits and q.strip().lower() != catalog.fold(
                q
            ):  # the search reads "Trang-Oul's" as its own words
                hits = self.mgr.run(
                    "find",
                    {
                        "query": " ".join(q.lower().split())[:60],
                        "limit": 50,
                        "owners": list(owners),
                    },
                )["results"]
            return self._only_pinned(
                [
                    h
                    for h in hits
                    if h.get("owner") in owners
                    and not h.get("socketed_in")
                    and h.get("key")
                    and h.get("container") in ("inventory", "stash", "cube", "shared")
                    and (place is None or h.get("container") == place)
                ]
            )

        ws = catalog.fold(cmd["item"]).split()
        named = entry is not None and entry.kind != "item"

        def look(place: str | None) -> list[dict]:
            for n in range(
                len(ws), 0, -1
            ):  # the longest start of the name the character has
                if named and n < len(ws):
                    break
                text = " ".join(ws[:n])
                got = mine(text, place)
                if not got:
                    m = self.cat.find(text)
                    if m.ok and m.how in ("exact", "alias"):
                        got = mine(m.entry.name, place)
                if got:
                    return got
            # "the grifons in my stash": the item a new one would be made of
            return mine(full.entry.name, place) if here and full.ok else []

        def moved(rows: list[dict]) -> list[dict]:
            keys = {(x["owner"], x["key"]) for x in rows}
            return [h for h in look(None) if (h["owner"], h["key"]) in keys] if keys else []

        got = moved(it)
        if not got and not owned:
            return None
        got = got or look(place)
        away = ""  # the place the request names, when no copy is there and none was taken from it
        if not got and place:
            if self._says_new(cmd["item"]):
                return None
            got = moved([x for x in self._moved if place in x["places"]])
            if not got:
                names = (catalog.fold(cmd["item"]), catalog.fold(full.entry.name) if full.ok else "")
                if not here or any(
                    place in x["places"] and catalog.fold(x["name"]) in names
                    for x in self._put_on
                ):  # the copy from there is on already: this is one more ("... and give my merc a griffons")
                    return None
                away = (
                    charview._of(self._shared(who))
                    if place == "shared"
                    else f"{who}'s {place}"
                )
                name = full.entry.name if full.ok else cmd["item"]
                self._none_there = True
                got = look(None)
                if not got:
                    return Ask(
                        f'No {name} is in {away}. Say "a new {name}" to have one made.'
                    )
        if not got:
            return (
                Ask(
                    f"I can't find that {cmd['item']} in {who}'s inventory, stash or cube or the shared stash, so "
                    "nothing is put on."
                )
                if self._pin
                else None
            )
        whom = f"{who}'s mercenary" if merc else who

        def at(h: dict) -> str:
            stash = charview._of(
                h["owner"]
            )  # "the shared stash", "the hardcore shared stash"
            return (
                f"{stash} (tab {h['tab']})"
                if h.get("container") == "shared" and h.get("tab")
                else (
                    stash
                    if h.get("container") == "shared"
                    else f"the {h.get('container')}"
                )
            )

        if (
            not away
            and len(got) > 1
            and len({h["name"] for h in got}) == 1
            and self._alike(got)
        ):
            got = got[
                :1
            ]  # copies the same in everything but where they lie (two SoJs): any one goes on
        if len(got) > 1 or away:
            q = (
                f"No {name} is in {away}. Put on "
                + ("this one?" if len(got) == 1 else "one of these?")
                if away
                else f"{who} has {len(got)} of {got[0]['name']}, and they differ (rolls, sockets or ethereal). Which one?"
                if len({h["name"] for h in got}) == 1
                else f'{who} has {len(got)} items matching "{cmd["item"]}". Which one?'
            )
            ask = self._which_copy(q, got, cmd, who)
            if ask.picks:  # each choice takes that copy, wherever it lies
                return ask
            verb = "give my merc" if merc else "wear"
            places = {}
            for h in got:
                places.setdefault((h["name"], h.get("container")), []).append(h)
            choices = [
                f"{verb} the {re.sub(r' [(][^)]*[)]$', '', n)} from "
                + ("the shared stash" if c == "shared" else f"my {c}")
                for (n, c), hs in places.items()
                if len(hs) == 1
            ]
            return Ask(
                f'{who} has {len(got)} items matching "{cmd["item"]}": '
                + "; ".join(f"{h['name']} in {at(h)}" for h in got[:8])
                + (f", and {len(got) - 8} more" if len(got) > 8 else "")
                + ". Which one?"
                + (
                    " Where two are in the same place, click the one you want in the Character tab and use "
                    + ("Give to mercenary." if merc else f"Put on {who}.")
                    if len(choices) < len(places) or len(places) < len(got)
                    else ""
                ),
                choices[:8],
            )
        h = got[0]
        args = {"name": who, "owner": h["owner"], "key": h["key"]}
        where = ""
        if cmd.get("slot") == "weapon swap" and not merc:
            args["weapon_set"] = 2
            if (
                self._swap_hand
            ):  # the hand an earlier set II item of this request left free
                args["slot"] = self._swap_hand
            where = " (weapon set II)"
        elif cmd.get("slot") and not merc:
            args["slot"] = cmd["slot"]
            where = f" ({cmd['slot']})"
        return Step(
            "merc_equip" if merc else "equip_item",
            args,
            f"Put {h['name']} from {at(h)} on {whom}{where}; what was there goes to {at(h)}",
        )

    def wears_it(self, item: str) -> bool:
        """Does the request put the item on as "it", after naming it once ("take the shako out ... and wear it")?"""
        m = _WEAR_IT.search(self._said)
        at = self._mentions(item) if m else []
        return len(at) == 1 and at[0][1] <= len(self._said[: m.start()].split())

    def _says_new(self, item: str) -> bool:
        """Does the request name a new one to wear ("take my shako out of my stash and wear a new shako")? Not one
        after "wear it": "take the soj out of my stash and put it on and a new soj on my right ring"."""
        named = self._mentions(item)
        m = _WEAR_IT.search(self._said)
        it = len(self._said[: m.start()].split()) if m else len(self._said)
        return any(
            self._article(i) in ("new", "another") and not named[0][0] < it < i
            for i, _ in named
        )

    def _article(self, i: int) -> str:
        """The word before the name at word `i` of the request, past "perfect", "eth" and the like."""
        ws = self._said.split()[:i]
        words = {"perfect", "eth", "ethereal", "max", "low", "roll", "rolled"}
        while ws and ws[-1] in words:
            ws.pop()
        return ws[-1] if ws else ""

    def _lies_in(self, item: str, place: str) -> bool:
        """Does the request say the item is in `place` ("the shako in my cube", "a soj from my stash")? Not where a
        new item or the item itself goes ("make me a shako in my cube"), nor the place of an item named after it.
        "In" says so only of an item named once and without "a": "put a shako in my stash and equip a shako"."""
        ws = self._said.split()
        named = self._mentions(item)
        for i, j in named:
            rest = " ".join(ws[j:])
            m = OWNED_PLACE.search(rest)
            if not m or _container(m) != place or len(rest[: m.start()].split()) > 4:
                continue
            clause = _CLAUSE.split(" ".join(ws[:i]))[-1]
            new = _COPY_ASKED.search(clause) or (
                m.group().startswith("in")
                and (
                    len(named) > 1
                    or self._article(i) in ("a", "an", "another", "some", "one", "new")
                    or _NEW_ASKED.search(clause)
                    or re.search(r"\bmake\b", clause)
                )
            )
            at = len(" ".join(ws[:j])) + 1  # where `rest` starts
            if (
                not new
                and not _NEXT_ITEM.search(" " + rest[: m.start()])
                and not is_destination(self._said, at + m.start(), at + m.end(), True)
            ):
                return True
        return False

    def replaces(
        self, cmd: dict, res: Result, selected, deleted: list[dict]
    ) -> Ask | None:
        """The question to ask instead of an equip that came to `res`, when it would make a new one of an item this
        request deletes ("remove the shako from my stash and wear it"). `deleted`: {"who", "owner", "key", "name",
        "place"} of each item the earlier commands delete."""
        who = self._who(cmd, selected)
        if catalog.fold(cmd["item"]) in ("it", "them"):
            cmd = dict(cmd, item=deleted[-1]["name"])
        m = self.cat.find(self._mend(cmd)["item"])
        names = {catalog.fold(cmd["item"]), catalog.fold(m.entry.name) if m.ok else ""}
        gone = [
            d for d in deleted if d["who"] == who and catalog.fold(d["name"]) in names
        ]
        own = any(s.args.get("key") for s in res.steps) or any(
            _PIN.search(str(c.get("item") or ""))
            for a in res.asks
            for p in a.picks
            for c in p["commands"]
        )  # another copy goes on, or is asked about
        if not gone or (own and not self.wears_it(cmd["item"])):
            return None
        return self.wear_or_delete(cmd, who, gone[0])

    def wear_or_delete(self, cmd: dict, who: str, d: dict) -> Ask:
        """The question for a request that both puts on (`cmd`) and deletes the item `d` ({"key", "name", "place"})."""
        name, place = d["name"], d["place"]
        pin = _pinned(name, d["key"])
        kept = {k: cmd[k] for k in ("do", "character", "slot", "merc") if k in cmd}
        drop = {"do": "remove", "character": who, "item": pin}
        others = "" if len(self._cmds) == 2 else " or changed"
        q = f"Nothing is deleted{others}. "
        if place not in (*_PLACE, "shared"):  # worn
            return self._ask(
                q + f"{who} already wears the {name}. Do you want to delete it?",
                [(f"delete the {name} {who} wears", drop if pin else None)],
            )
        at = "the shared stash" if place == "shared" else f"my {place}"
        verb = "give my merc" if cmd.get("merc") else "wear"
        return self._ask(
            q + f"Do you want to {verb.replace('my', 'your')} the {name} from {at.replace('my', 'your')} (it stays "
            "yours), or delete it and get a new one?",
            [
                (f"{verb} the {name} in {at}", dict(kept, item=pin) if pin else None),
                (f"delete the {name} in {at}", drop if pin else None),
            ],
        )

    def _says_shared(self, moving: bool = False) -> bool:
        """Does the request name the shared stash as where the item is ("the shako in the shared stash"), and not
        only as where it goes ("put my shako in the shared stash")? `moving` for a move command: only then is it
        where "the shako" of "drop the shako in the shared stash" goes, never for a delete or an edit."""
        return any(
            _container(m) == "shared"
            and not is_destination(self._said, *m.span(), moving)
            for m in OWNED_PLACE.finditer(self._said)
        )

    def _edit_item(self, cmd: dict, who: str):
        """The item an edit or a corruption is about: the character's, or the shared stash's (the hardcore one
        for a hardcore character) when the request says it is there or a choice for it was clicked."""
        stash = self._says_shared() or bool(self._pin)
        return self._own_item(cmd, who, stash=stash, placed=True)

    @staticmethod
    def _at(who: str, it: dict) -> str:
        """Where an edited item is, for a plan line: "Bob, stash" or "the shared stash (tab 2)"."""
        return it["from"] if it["owner"] != who else f"{who}, {it['place']}"

    def _edit_step(self, who: str, it: dict, changes: dict, line: str) -> Step:
        args = {"owner": it.get("owner") or who, "key": it["key"], "changes": changes}
        if it["merc"]:
            args["merc"] = True
        return Step("item_edit", args, line)

    def _c_corrupt(self, cmd, selected):
        who = self._who(cmd, selected)
        if isinstance(who, Ask):
            return who
        it = self._edit_item(cmd, who)
        if isinstance(it, Ask):
            return it
        pv = self.mgr.run(
            "item_edit_preview",
            {"owner": it["owner"], "key": it["key"], "merc": it["merc"]},
        )
        outs = [c for c in pv["options"].get("corruptions") or [] if c.get("forgeable")]
        if not outs:
            why = (
                pv["options"].get("corruption_why")
                or "nothing in the game's tables corrupts it"
            )
            if "already corrupted" in why:
                return Ask(
                    f"{it['name']} is already corrupted, and an item is corrupted only once. I can change the "
                    f'value its corruption rolled ("set the ... on my {cmd["item"]} to N"), or make a new '
                    f'one: "give me a {cmd["item"]} corrupted with ...".'
                )
            return Ask(f"{it['name']} cannot be corrupted: {why}.")
        o = self._outcome(
            cmd.get("outcome"),
            cmd["item"],
            outs,
            it["name"],
            pv["options"].get("corruptions"),
        )
        if isinstance(o, Ask):
            return o
        c, rolls = o
        changes = {"corrupt": c["id"], **({"rolls": rolls} if rolls else {})}
        p2 = self.mgr.run(
            "item_edit_preview",
            {
                "owner": it["owner"],
                "key": it["key"],
                "changes": changes,
                "merc": it["merc"],
            },
        )
        return self._edit_step(
            who,
            it,
            p2["changes"],
            f"Corrupt {it['name']} ({self._at(who, it)}): "
            + _outcome_lines(c, rolls, p2.get("rolls")),
        )

    def _level_shown(self, who: str, it: dict) -> int | None:
        """The level an item's per-level lines are shown at: its character's, or the mercenary's own. None in a
        shared stash, whose lines give the rate."""
        if it["merc"]:
            mi = self.mgr.run("show", {"name": who, "section": "mercenary"})
            return (mi.get("mercenary") or {}).get("level")
        if it["owner"] in ("shared", HC_SHARED):
            return None
        return self._summary(it["owner"])["summary"].get("level")

    def _shown_values(
        self, r: dict, eth_now: bool, eth_after: bool, level: int | None
    ) -> dict[int, int] | None:
        """{stored value: the number the item shows for it after the edit} over a roll's range, or None when
        the two are the same or the roll's line does not show its current value that way."""
        if r.get("value") is None:
            return None
        now = _shown(self.t, r, r["value"], eth_now, level)
        if not {now, -now} & set(itemwords.numbers(r.get("line") or "")):
            return None
        lo, hi = sorted((r["min"], r["max"]))
        to = {v: _shown(self.t, r, v, eth_after, level) for v in range(lo, hi + 1)}
        return to if any(v != n for v, n in to.items()) else None

    def _c_edit(self, cmd, selected):
        who = self._who(cmd, selected)
        if isinstance(who, Ask):
            return who
        # "set fist of the heavens to 20" read as an item: a skill's name is a skill, unless an item has that name
        if isinstance(self.cat.skill(cmd["item"], self._class_id(who)), tuple) and not (
            self._on_merc(cmd["item"]) or self._mine(who, cmd["item"])
        ):
            pts = (
                [s["value"] for s in cmd.get("set", [])]
                or [n for n in itemwords.numbers(self._said) if n <= 99]
                or ([20] if cmd.get("rolls") == "perfect" else [])
            )
            if len(pts) == 1 and 0 <= pts[0] <= 99:
                return self._c_skills(
                    {
                        "do": "skills",
                        "skills": [{"skill": cmd["item"], "points": pts[0]}],
                        **(
                            {"character": cmd["character"]}
                            if "character" in cmd
                            else {}
                        ),
                    },
                    selected,
                )
        it = self._edit_item(cmd, who)
        if isinstance(
            it, Ask
        ):  # "the shako in the shared stash", a corpse/golem item, or a choice of copies: never a new one instead
            return (
                it
                if self._says_shared()
                or "no item matching" not in it.question
                or self._on_merc(cmd["item"])
                else (self._as_new(cmd, selected) or it)
            )
        pv = self.mgr.run(
            "item_edit_preview",
            {"owner": it["owner"], "key": it["key"], "merc": it["merc"]},
        )
        rolls = [r for r in pv.get("rolls") or [] if r.get("editable")]
        opt = pv.get("options") or {}
        undone = self._undone(cmd, it, pv["before"]["code"])
        if undone:
            return self._undone_ask(cmd, selected, it, opt, undone)
        changes: dict = {}
        said: list[str] = []
        mode = cmd.get("rolls")
        if mode and not rolls:
            return Ask(f"{it['name']} has no rolls that can change.")
        if mode == "perfect":
            changes["perfect"] = True
            said.append("every roll perfect")
        elif mode == "random":
            changes["reroll"] = True
            said.append("every roll rolled again")
        elif mode == "low":
            low = [
                r for r in rolls if not self._choice(r)
            ]  # the skill or class a roll picks stays
            if not low and not cmd.keys() & {"set", "sockets", "fill", "ethereal"}:
                return Ask(
                    f"{it['name']} only has rolls that pick a skill or a class: none of them has a "
                    "lowest value."
                )
            if low:
                changes["rolls"] = {
                    r["key"]: (
                        r["min"] if r.get("perfect_value") == r["max"] else r["max"]
                    )
                    for r in low
                }
                said.append("every roll at its lowest")
        wide: list = []  # rolls asked outside their range: one question for all of them
        # a number the player gives is the one the item shows, which for some rolls is not the stored one
        shows: dict = {}
        if cmd.get("set"):
            eth = bool((opt.get("ethereal") or {}).get("current"))
            level = self._level_shown(who, it)
            for r in rolls:
                to = self._shown_values(r, eth, cmd.get("ethereal", eth), level)
                if to:
                    shows[r["key"]] = to
        for s in cmd.get("set", []):
            pin = _ROLL_PIN.search(s["stat"])
            ids = (
                [rolls[int(pin.group(1))]["key"]]
                if pin and int(pin.group(1)) < len(rolls)
                else itemwords.pick(
                    s["stat"], [(r["key"], [r.get("line") or ""]) for r in rolls]
                )
            )
            if not ids:
                has = ", ".join(
                    f"{r['line']} ({_span(min(to.values()), max(to.values()))})"
                    if (to := shows.get(r["key"]))
                    else f"{r['line']} ({min(r['min'], r['max'])} to {max(r['min'], r['max'])})"
                    for r in rolls
                )
                return Ask(
                    f'{it["name"]} has no roll like "{s["stat"]}".'
                    + (f" It rolled: {has}." if has else " Nothing on it can change.")
                )
            if len(ids) > 1:
                # each choice: the command with that roll pinned by its place among the item's rolls, and the
                # item pinned too when its key is known, so the click changes that roll of that item
                item = _click_item(it)
                opts = []
                for k, r in enumerate(rolls):
                    if r["key"] in ids:
                        stat = f"{r['line'][:50]} @{k}"
                        c = dict(
                            cmd,
                            set=[
                                dict(x, stat=stat) if x is s else x for x in cmd["set"]
                            ],
                        )
                        opts.append((r["line"], dict(c, item=item) if item else c))
                return self._ask(f'Which stat of {it["name"]} is "{s["stat"]}"?', opts)
            r = next(r for r in rolls if r["key"] == ids[0])
            to = shows.get(r["key"])
            if to:
                lo, hi = min(to.values()), max(to.values())
                # the sign is read against the numbers of the line, so against the shown ones
                now = _shown(self.t, r, r["value"], eth, level)
                as_shown = dict(r, min=lo, max=hi, value=now)
            else:
                lo, hi = sorted((r["min"], r["max"]))
                as_shown = r
            val = _coerce_roll_sign(as_shown, s["value"])
            if val != s["value"]:
                s["value"] = val
            stored, near = _stored(r, to, val) if to else (val, None)
            if near is not None:
                wide.append((r["line"], lo, hi, s, near))
            elif stored is None or not (to or lo <= val <= hi):
                wide.append((r["line"], lo, hi, s))
            changes.setdefault("rolls", {})[r["key"]] = stored
            said.append(f"{r['line']} -> {to[stored] if stored in (to or ()) else val}")
        if wide:
            return self._to_range(
                it["name"],
                wide,
                cmd,
                _click_item(it),
            )
        if "sockets" in cmd:
            so = opt.get("sockets") or {}
            if not so.get("changeable"):
                return Ask(
                    f"The sockets of {it['name']} cannot change: {so.get('why') or 'this item has none'}."
                )
            most = cmd["sockets"] == MAX_SOCKETS
            want = so.get("max", 0) if most else cmd["sockets"]
            if want > so.get("max", 0):
                return self._to_sockets(
                    it["name"],
                    so.get("max", 0),
                    cmd,
                    _click_item(it),
                )
            if want != so.get("current"):
                changes["sockets"] = want
                said.append(
                    f"sockets {so.get('current', 0)} -> {want}"
                    + (", the most it can have" if most else "")
                )
            elif most and len(cmd.keys() - {"do", "item", "character", "sockets"}) == 0:
                return Ask(
                    f"{it['name']} already has the most sockets it can have ({want})."
                )
        if cmd.get("fill"):
            names: list[str] = []
            for x in cmd["fill"]:
                got = (
                    []
                    if _PIN.search(x)
                    else self._filler_piece(catalog.normalize_apostrophes(x).lower())
                )
                if len(got) > 1 or (len(got) == 1 and (got[0][1] or 1) > 1):
                    names += [n for n, k in got for _ in range(min(k or 1, 6))]
                else:
                    names.append(x)
            f = self._fill(
                it["owner"],
                dict(it, said=cmd["item"]),
                names,
                opt,
                changes.get("sockets"),
                (pv.get("before") or {}).get("socketed"),
                dict(cmd, fill=names),
            )
            if isinstance(f, Ask):
                return f
            changes["fillers"], words = f
            said.append(words)
        if "ethereal" in cmd:
            eo = opt.get("ethereal") or {}
            if cmd["ethereal"] != bool(eo.get("current")):
                if not eo.get("can_set" if cmd["ethereal"] else "can_clear"):
                    return Ask(
                        f"{it['name']} cannot be made {'ethereal' if cmd['ethereal'] else 'not ethereal'}"
                        + (f": {eo['why']}." if eo.get("why") else ".")
                    )
                changes["ethereal"] = cmd["ethereal"]
                said.append("ethereal" if cmd["ethereal"] else "not ethereal")
        if not changes:
            return Ask(
                f'What should change on {it["name"]}? I can set a stat it rolled ("mf to 40"), make its '
                "rolls perfect, random or low, change its sockets, fill them, or make it ethereal."
            )
        # the preview fixes a re-roll's values, so "Do it" writes what this plan shows
        p2 = self.mgr.run(
            "item_edit_preview",
            {
                "owner": it["owner"],
                "key": it["key"],
                "changes": changes,
                "merc": it["merc"],
            },
        )
        if not p2.get("changes"):
            return Ask(f"{it['name']}{_SAME}")
        line = f"Change {it['name']} ({self._at(who, it)}): " + ", ".join(said)
        if not (p2.get("before") or {}).get("runeword") and (p2.get("after") or {}).get(
            "runeword"
        ):
            line += f" -> {tooltip.clean(p2['after']['name'])}"
        return self._edit_step(who, it, p2["changes"], line)

    def _as_new(self, cmd: dict, selected):
        """An edit of an item the character does not have, in a request that does not say "my": the new item
        the words describe. "max roll shako" is a new Harlequin Crest, "insight in a giant thresher" the
        runeword made in that base, "put cta on phasing" a Call to Arms worn by Phasinghydravid. None when the
        request is about an item the player says is theirs: then the answer is that they do not have it."""
        who_cmd = {k: cmd[k] for k in ("character",) if k in cmd}
        names = [x["stat"] for x in cmd.get("set", [])] + list(cmd.get("fill", []))
        wearer = catalog.character(cmd["item"], self.characters())
        if isinstance(wearer, str) and len(names) == 1:
            m = self.cat.find(names[0])
            if m.ok and m.how in ("exact", "alias"):
                return self._c_equip(
                    {"do": "equip", "item": names[0], "character": wearer}, selected
                )
        if re.search(r"\b(?:my|his|her|their)\b", self._said):
            return None
        more = {
            k: cmd[k]
            for k in ("ethereal", "sockets")
            if k in cmd and cmd[k] is not False
        }
        if re.search(r"\beth(?:ereal)?\b", self._said):
            more["ethereal"] = True
        if cmd.get("set") and not cmd.get(
            "fill"
        ):  # "shako with 141 defense" read as an edit: a new one with it
            m = self.cat.find(self._mend({"do": "give", "item": cmd["item"]})["item"])
            if (
                m.ok
                and m.how in ("exact", "alias")
                and m.entry.kind in ("unique", "set", "runeword")
            ):
                rolls = (
                    {"rolls": cmd["rolls"]}
                    if cmd.get("rolls") in ("random", "low")
                    else {}
                )
                return self._c_give(
                    {
                        "do": "give",
                        "item": cmd["item"],
                        "set": cmd["set"],
                        **who_cmd,
                        **more,
                        **rolls,
                    },
                    selected,
                )
            return None
        if len(names) == 1:
            m = self.cat.find(names[0], ("runeword",))
            if m.ok and m.how in ("exact", "alias") and self.cat.base(cmd["item"]).ok:
                more.pop("sockets", None)
                return self._c_give(
                    {
                        "do": "give",
                        "item": names[0],
                        "base": cmd["item"],
                        **who_cmd,
                        **more,
                    },
                    selected,
                )
        if names:
            return None
        m = self.cat.find(self._mend({"do": "give", "item": cmd["item"]})["item"])
        if m.ok and m.how != "close":
            rolls = (
                {"rolls": cmd["rolls"]} if cmd.get("rolls") in ("random", "low") else {}
            )
            return self._c_give(
                {"do": "give", "item": cmd["item"], **who_cmd, **more, **rolls},
                selected,
            )
        return None

    def _fill(
        self,
        who: str,
        it: dict,
        names: list[str],
        opt: dict,
        sockets: int | None,
        in_now: list | None,
        cmd: dict | None = None,
    ):
        """The fillers for "put a ber in my shako": what is in the sockets now stays, and each name goes in the
        next empty socket: a gem, rune or jewel of the game's tables, the owner's own one where it holds one
        (taken from its inventory, stash or cube), else a new one. (fillers, words for the plan) or an Ask."""
        so = opt.get("sockets") or {}
        now = list(opt.get("fillers") or [])
        n = so.get("current", 0) if sockets is None else sockets
        holder = charview._of(
            who
        )  # the fillers come from the item's owner: a character or a shared stash
        holder = holder[:1].upper() + holder[1:]
        if not so.get("changeable") and so.get("why") and "runeword" in so["why"]:
            return Ask(
                f"{it['name']} is a runeword: its sockets hold its runes and do not change."
            )
        if it.get("unidentified") or opt.get("identify") or opt.get("identify_why"):
            return Ask(
                f"{it['name']} is not identified"
                + (f" ({opt['identify_why']})" if opt.get("identify_why") else "")
                + ", and the game puts items in sockets only on identified items."
            )
        free = n - len(now)
        if free <= 0 or len(names) > free:
            held = ", ".join(
                catalog.clean(x) for x in in_now or [self.t.item_name(c) for c in now]
            )
            if not n:
                why = "has no sockets" + (
                    f' (it can have up to {so["max"]}: "add 1 socket to my {it.get("said") or it["name"]}" '
                    "gives it one)"
                    if so.get("changeable") and so.get("max")
                    else ""
                )
            elif free <= 0:
                why = f"has no free socket: its {n} socket{'s' if n > 1 else ''} hold{'s' if n == 1 else ''} {held}"
            else:
                why = (
                    f"has {free} free socket{'s' if free > 1 else ''}, not {len(names)}"
                    + (f" (the others hold {held})" if held else "")
                )
            return Ask(f"{it['name']} {why}.")
        held = [
            i
            for i in self.mgr.run("items", {"owner": who})["items"]
            if i.get("mode") == 0
            and not i.get("socketed")
            and not i.get("unidentified")
            and i.get("key")
            and i["key"] != it["key"]
        ]
        stacks = {
            s["key"]: s for s in (charview._stack(self.t, i) for i in held) if s
        }  # one off a stack per rune or gem
        mine = [
            i
            for i in held
            if i["key"] not in stacks
            and (i["code"].strip() in self.t.gems or self.t.is_type(i["code"], "jewl"))
        ]
        fillers: list = [{"from": j} for j in range(len(now))]
        words: list[str] = []

        def fill_pick(ni: int, name: str, i: dict) -> dict | None:
            """`cmd` with the jewel `i` pinned in its fill (and the item pinned when its key is known)."""
            pin = _pin_of(i.get("key"))
            if not cmd or not pin or len(name) + len(pin) + 2 > 60:
                return None
            c = dict(
                cmd,
                fill=[
                    f"{name} @{pin}" if k == ni else x
                    for k, x in enumerate(cmd["fill"])
                ],
            )
            item = _click_item(it)
            return dict(c, item=item) if item else c

        def fill_name(ni: int, name: str) -> dict | None:
            """`cmd` with fill entry `ni` swapped for the chosen name ("perfect" -> "Perfect Ruby"): the click
            plans the same socketing of the same item."""
            if not cmd:
                return None
            c = dict(
                cmd, fill=[name if k == ni else x for k, x in enumerate(cmd["fill"])]
            )
            item = _click_item(it)
            c = dict(c, item=item) if item and len(item) <= 60 else c
            return None if check(c) else c

        for ni, name in enumerate(names):
            jpin = _PIN.search(name)  # a jewel the player clicked: that one of theirs
            if jpin:
                name = name[: jpin.start()]
            e = self._item(name, make=lambda n, ni=ni: fill_name(ni, n))
            if isinstance(e, Ask):
                return e
            code = e.code
            if e.kind == "runeword":
                return Ask(
                    f"{e.name} is a runeword, not something that goes in a socket. Ask for it on a new item: "
                    f'"give me {e.name} in a ...".'
                )
            if (
                e.kind == "item"
                and code in self.t.gems
                and self.t.item(code) is not None
            ):
                cands = [i for i in mine if i["code"].strip() == code]
                new, label = code, catalog.clean(self.t.item_name(code))
            elif self.t.is_type(code, "jewl") and e.kind in ("item", "unique"):
                if e.kind == "unique":
                    # a held one of the same UniqueItems row, not only the same name: the eight Rainbow Facets
                    # (and Arm of King Leoric, Cyclopean Roar, Akarat's Devotion) share a name across rows
                    cands = [
                        i
                        for i in mine
                        if self.t.is_type(i["code"], "jewl")
                        and i.get("unique_id") == e.id
                    ]
                    new, label = {"quality": "unique", "id": e.id}, e.name
                    rows = [
                        x
                        for x in self.cat.by_name.get(catalog.fold(e.name), [])
                        if x.kind == "unique"
                    ]
                    tell = (
                        (self._variant_lines(rows).get(e.id) or [""])[0]
                        if len(rows) > 1
                        else ""
                    )
                    label += (
                        f" [{tell}]" if tell else ""
                    )  # which of its rows: the plan says what the click chose
                else:
                    cands = [i for i in mine if self.t.is_type(i["code"], "jewl")]
                    if jpin:
                        cands = [
                            i for i in cands if _pin_of(i["key"]) == jpin.group(1)
                        ] or cands
                    names_held = sorted(
                        {catalog.clean(i.get("name") or "") for i in cands}
                    )
                    if len(names_held) > 1:
                        return self._ask(
                            f"{holder} holds {len(cands)} jewels. Which one goes in {it['name']}?",
                            [
                                (
                                    f"{catalog.clean(i.get('name') or '')} ({i.get('where') or 'grids'})",
                                    fill_pick(ni, name, i),
                                )
                                for i in cands
                            ],
                        )
                    new, label = None, "jewel"
            else:
                return Ask(
                    f"{e.name} cannot go in a socket: only gems, runes and jewels do."
                )
            st = (
                next(
                    (x for x in stacks.values() if x["code"] == code and x["most"] > 0),
                    None,
                )
                if not cands and e.kind == "item"
                else None
            )
            if st:
                st["most"] -= 1
                fillers.append({"key": st["key"]})
                words.append(
                    f"{label} (one off your stack of {st['quantity']}, {st['where'] or 'grids'})"
                )
            elif cands:
                h = cands[0]
                mine.remove(h)
                fillers.append({"key": h["key"]})
                mark = (
                    label
                    if e.kind == "unique"
                    else catalog.clean(h.get("name") or label)
                )  # which row's
                words.append(f"{mark} (yours, from the {h.get('where') or 'grids'})")
            elif new is None:
                return Ask(
                    f"{holder} holds no jewel to put in {it['name']}. Name a unique jewel to have a new "
                    "one made, or put a jewel in its inventory, stash or cube first."
                )
            else:
                fillers.append(new)
                words.append(f"{label} (new)")
        start = len(now) + 1
        socks = (
            f"socket {start}"
            if len(words) == 1
            else f"sockets {start}-{start + len(words) - 1}"
        )
        return fillers, f"{socks}: " + ", ".join(words)

    @staticmethod
    def _last_copy_first(hits: list[dict]) -> list[dict]:
        """The hits in an order that is safe to delete in, highest copy number first. `pd2save.ops.item_keys`
        numbers identical items K, K-2, K-3 by list order on every load, so deleting K first renumbers the
        rest; highest number first keeps every later key valid. Hits of one number keep their order."""

        def copy_number(h: dict) -> int:
            m = re.search(r"-(\d+)$", h["key"])
            return int(m.group(1)) if m else 1

        return sorted(hits, key=copy_number, reverse=True)

    def _is_person(self, text: str, who: str) -> bool:
        """Is `text` a character ("my sorc", "bob", "my level 90 paladin") and not an item, as the runeword Mosaic
        is?"""
        q = catalog.fold(text)
        names = [catalog.fold(c["name"]) for c in self.characters()]
        if q in names:
            return True
        described = re.sub(r" (?:(?:level|lvl) )?\d+$", "", q).split()
        if not set(described) & {*_PREPOSITIONS, "off", "out", "my", "the"}:
            for i in range(len(described)):  # not "the helm on my sorc": an item
                end = " ".join(described[i:])
                if end in names or any(
                    end in ws for ws in catalog.CLASS_WORDS.values()
                ):
                    m = self.cat.find(end)
                    return not (m.ok and m.how in ("exact", "alias"))
        start = len(q) >= 4 and any(n.startswith(q) for n in names)
        return start and not self._mine(who, q, stash=True)

    def _part_removed(self, cmd: dict, who: str) -> PartOff | None:
        """The part of an item the request removes, when this delete was written for it: the command names that item
        ("lore" for "remove the runes from my lore") or the part itself ("runes")."""

        def words(x: str) -> set[str]:
            return {catalog._singular(w) for w in catalog.fold(x).split()} - _FILLER

        item = words(cmd["item"]) - {"all", "both", "every", "each"}
        kinds = {"rune", "gem", "jewel", "filler"}
        key = None
        for p in read_part_removals(self._raw, self._is_filler):
            of = words(p.item)
            if self._is_person(p.item, who):
                continue  # "the ber from my sorc": hers, not in an item
            if p.item in ("it", "them") or (of and (of <= item or item <= of)):
                return p
            part = words(p.part)
            if item <= part or (part <= item and item - part <= kinds):
                return p
            if of:  # "my helm" for the Lore on the head
                if key is None:
                    it = self._own_item(cmd, who, stash=True)
                    key = "" if isinstance(it, Ask) else it["key"]
                it = self._own_item(dict(cmd, item=p.item), who, stash=True)
                if key and not isinstance(it, Ask) and it["key"] == key:
                    return p
        return None

    def _keep_item(self, cmd: dict, who: str, p: PartOff, selected):
        """The answer to a request that takes a part from an item: never a delete."""
        named = p.item if p.item not in ("", "it", "them") else ""
        text = named or (cmd["item"] if p.item else "")
        c = {k: v for k, v in cmd.items() if k in ("do", "item", "character")}
        c["item"] = text
        if p.kind == "ethereal" and text:
            c.update(do="edit", ethereal=False)
            it = self._edit_item(c, who)
            # an item the character does not have is not made new, as an edit would
            return it if isinstance(it, Ask) else self._c_edit(c, selected)
        it = self._own_item(c, who, stash=True) if text else None
        name = it["name"] if isinstance(it, dict) else text or "the item it is in"
        how = {
            "corruption": "The editor cannot take a corruption off an item. The item's edit options in the "
            "Character tab are where its sockets and rolls are changed.",
            "name": "I cannot take a personalized name off from here. Click the item in the Character tab: its "
            "edit options have Clear under Personalize, and are where sockets and rolls are changed.",
        }.get(
            p.kind,
            "I cannot do that from here. Click the item in the Character tab: its edit options are where "
            "sockets and rolls are changed.",
        )
        return Ask(
            f"Nothing is deleted. You asked to take something ({p.part}) from {name}, not to delete it. {how}"
        )

    def _c_remove(self, cmd, selected):
        who = self._who(cmd, selected)
        if isinstance(who, Ask):
            return who
        part = self._part_removed(cmd, who)
        if part:
            return self._keep_item(cmd, who, part, selected)
        words = self._said.split()
        mine = []
        if not self._on_merc(cmd["item"]):  # the mercenary's: _own_item, below
            # the shared stash's items too (_mine); "my helm" is not the mercenary's
            mine = [
                h
                for h in self._mine(who, cmd["item"], stash=True)
                if h.get("container") != "mercenary" and h.get("key")
            ]
        places = {_container(m) for m in OWNED_PLACE.finditer(self._said)} - {"shared"}
        there = [h for h in mine if h.get("container") in places]
        if there:  # "remove the shako in my cube": that one
            mine = there
        placed = bool(there) or self._says_shared()  # the place words picked a copy
        if not mine:  # "the lore helm", "the anni": the name's start, a short name, the item worn in a slot
            it = self._own_item(cmd, who, stash=True)
            if isinstance(it, Ask):
                return it
            if it["merc"]:
                return Ask(
                    f"{it['name']} is on {who}'s mercenary. I can only delete items the character holds."
                )
            if it["owner"] != who:
                return Step(
                    "item_remove",
                    {"owner": it["owner"], "key": it["key"]},
                    f"Delete {it['name']} from {it['from']} (a backup is kept)",
                )
            worn = self._only_pinned(
                [
                    h
                    for h in self.mgr.run("items", {"owner": who})["items"]
                    if h.get("name") == it["name"]
                    and str(h.get("where", "")).startswith("equipped")
                    and h.get("key")
                ]
            )
            if len(worn) > 1 and any(
                w in words for w in ("both", "all", "every", "each")
            ):
                return [
                    Step(
                        "item_remove",
                        {"owner": who, "key": h["key"]},
                        f"Delete {h['name']} from {who}'s {h['where'].replace('equipped ', 'equipped, ')} "
                        "(a backup is kept)",
                    )
                    for h in self._last_copy_first(worn)
                ]  # "delete both sojs"
            if len(worn) > 1 and not any(
                w in self._said.split() for w in ("left", "right")
            ):
                # two rings of one name and no side said: which?
                return self._ask(
                    f"{who} wears {len(worn)} of {it['name']}. Which one should go?",
                    [
                        (
                            h["where"].replace("equipped ", "the one on the "),
                            self._pin_cmd(cmd, h),
                        )
                        for h in worn
                    ],
                )
            alike = self._worn_and_spare(
                who,
                self._mine(who, re.sub(r" [(][^)]*[)]$", "", it["name"]), stash=True),
                it["name"],
                placed,
            )
            if alike:
                return self._which_copy(
                    f"{who} has {len(alike)} of {it['name']}. Which one should go?",
                    alike,
                    cmd,
                    who,
                )
            return Step(
                "item_remove",
                {"owner": who, "key": it["key"]},
                f"Delete {it['name']} from {who}'s {it['place']} (a backup is kept)",
            )
        if any(not h.get("key") for h in mine):
            no_key = next(h for h in mine if not h.get("key"))
            return self._tail_ask(who, no_key) or Ask(
                f"{no_key['name']} is on {who}'s mercenary. I can only delete items the character holds."
            )
        if len(mine) > 1 and any(w in words for w in ("both", "all", "every", "each")):
            # "delete both my rings", "delete all my charms": every one of them, each on its own line
            return [
                Step(
                    "item_remove",
                    {"owner": h["owner"], "key": h["key"]},
                    f"Delete {h['name']} from {self._from(who, h)}"
                    + (f" ({h['slot']})" if h.get("slot") else "")
                    + " (a backup is kept)",
                )
                for h in self._last_copy_first(mine[:40])
            ]
        alike = (
            self._worn_and_spare(who, mine, mine[0]["name"], placed)
            if len({h["name"] for h in mine}) == 1
            else []
        )
        if alike:
            return self._which_copy(
                f"{who} has {len(alike)} of {mine[0]['name']}. Which one should go?",
                alike,
                cmd,
                who,
            )
        if len({h["name"] for h in mine}) == 1 and self._alike(
            mine
        ):  # "remove a ber rune" with three alike: any one
            mine = mine[:1]
        if (
            len(mine) > 1 and len({h["name"] for h in mine}) == 1
        ):  # one name, copies that differ: which one goes
            return self._which_copy(
                f"{who} has {len(mine)} of {mine[0]['name']}, and they differ (rolls, sockets or "
                "ethereal). Which one should go?",
                mine,
                cmd,
                who,
            )
        if len(mine) > 1:
            return self._which_copy(
                f'{who} has {len(mine)} items matching "{cmd["item"]}". Which one?',
                mine,
                cmd,
                who,
            )
        h = mine[0]
        return Step(
            "item_remove",
            {"owner": h["owner"], "key": h["key"]},
            f"Delete {h['name']} from {self._from(who, h)} (a backup is kept)",
        )

    def _names_row(self, text: str, row: dict, typos: bool = True) -> bool:
        """Do the words `text` name the item `row` (an items listing row), every one of them: its name, base, kind,
        slot or short name (also misspelt, with `typos`), with words that tell copies apart? "torch stats" does not
        name the torch."""
        ws = catalog.fold(_SOCKETS_SAID.sub(" ", text)).split()
        called = set(catalog.fold(f"{row['name']} {row.get('base') or ''}").split())
        if ws[1:] and ws[-1] in ("eth", "ethereal") and ws[-1] not in called:
            return False  # "enigma's ethereal": a property of it
        ws = [w for w in ws if w not in _FILLER | _WHICH]
        own = called | {str(row.get("quality") or "")}
        own |= {"runeword"} if row.get("runeword") else set()
        slot = str(row.get("where") or "").removeprefix("equipped ")
        own |= set(SLOT_WORDS.get(slot, ())) - _NOT_A_SLOT

        def has(w: str) -> bool:
            one = catalog._singular(w)
            kinds = catalog.KIND_WORDS.get(w) or catalog.KIND_WORDS.get(one) or ()
            return (
                bool({w, one} & own)
                or any(self.t.is_type(row["code"], k) for k in kinds)
                or (len(w) > 3 and any(o.startswith(one) for o in called))
            )

        def short(q: str) -> bool:
            if typos:  # slow for words no table name has: once a phrase
                if q not in self._found:
                    m = self.cat.find(q)
                    self._found[q] = [m.entry] if m.ok else m.choices
                got = self._found[q]
            else:
                got = self.cat._named(q, list)
            name = catalog.fold(re.sub(r" [(][^)]*[)]$", "", row["name"]))
            # "gc": the base it is made on
            return any(
                catalog.fold(e.name) in (name, catalog.fold(row.get("base") or ""))
                for e in got
            )

        rest = [w for w in ws if not has(w)]
        return bool(ws) and (not rest or short(" ".join(ws)) or short(" ".join(rest)))

    def unasked_delete(
        self, cmd: dict, res: Result, selected, request: str, gone: list[str]
    ) -> Ask | None:
        """The one check every delete of a chat request passes: the question to ask instead of `res`, what `cmd` (a
        remove) came to, when the request has no delete clause for an item of it (places.delete_licence). A question
        which copy goes is checked too, as its buttons are run without the request. `gone`: the names of the items
        this request's earlier commands delete; those of `res` are added when it stands."""
        steps = [s for s in res.steps if s.op == "item_remove"]
        pins = {
            _pin_of(s.args["key"]): s.line.removesuffix(" (a backup is kept)")
            for s in steps
        }
        for a in res.asks:
            for c in (c for p in a.picks for c in p["commands"]):
                m = _PIN.search(str(c.get("item") or ""))
                if m and c.get("do") == "remove":
                    pins.setdefault(m.group(1), f"Delete {c['item'][: m.start()]}")
        who = self._who(cmd, selected)
        if not pins or isinstance(who, Ask):
            return None
        self._found: dict[str, list] = {}  # _names_row: what a phrase names
        held = []
        for o in (who, self._shared(who)):
            try:
                held += self.mgr.run("items", {"owner": o})["items"]
            except Refused:  # no shared stash file
                continue
        rows = [r for r in held if _pin_of(r.get("key")) in pins]
        raw = catalog.normalize_apostrophes(request).lower()

        def before(text: str, pronoun: str, row: dict) -> bool:
            """Is `row` the item a pronoun after `text` stands for: for "it", the last item named there."""
            ws = text.replace(",", " ").split()
            for end in range(len(ws), 0, -1):
                for n in range(min(4, end), 0, -1):
                    q = " ".join(ws[end - n : end])
                    if self._names_row(q, row, typos=False):
                        return True
                    if pronoun in ("it", "this", "that") and any(
                        self._names_row(q, r, typos=False) for r in held
                    ):
                        return False
            return False

        names = [re.sub(r" [(][^)]*[)]$", "", r["name"]) for r in rows]
        why = None
        for r, name in zip(rows, names):
            # with "all my charms" each name is counted with the others the command deletes
            n = len(steps) + gone.count(name) if steps else None
            no = delete_licence(
                raw,
                lambda x, r=r: self._names_row(x, r),
                lambda x: any(self._names_row(x, h, typos=False) for h in held),
                lambda x: self._is_person(x, who),
                lambda t, p, r=r: before(t, p, r),
                n,
            )
            why = why or no
            if not steps and no is None:
                return None  # a question which one: one of them is asked for
        if rows and why is None:
            gone += names
            return None
        names = list(dict.fromkeys(names)) or [str(cmd["item"])]
        lines = [x.removeprefix("Delete ") for x in dict.fromkeys(pins.values())]
        more = f" and {len(lines) - 3} more" if len(lines) > 3 else ""
        why = why or "I could not find that item again"
        return Ask(
            f"{f'{names[0]} is' if len(names) == 1 else 'These items are'} not deleted. I read this as deleting {', '.join(lines[:3])}{more}, but your message does not "
            f'say to delete {"that many" if why.startswith("It asks for") else "it"}. {why}. To delete it, say '
            f'"delete {names[0]}".',
            [f"delete {names[0]}"],
        )

    def _worn_and_spare(
        self, who: str, hits: list[dict], name: str, placed: bool
    ) -> list[dict]:
        """For a delete: the copies of `name` when one is worn and another is not ("remove my shako" with one on
        the head and one in the stash), so the player says which goes; empty when the request names the place of
        a copy (`placed`; a place none lies in says nothing), when a choice was clicked, or when the copies are
        all alike in that (three Ber Runes: any one)."""
        words = self._said.split()
        if (
            self._pin
            or placed
            or any(
                w in words
                for w in (
                    "worn",
                    "wearing",
                    "wears",
                    "equipped",
                    "spare",
                    "left",
                    "right",
                    "both",
                    "all",
                    "every",
                    "each",
                )
            )
        ):
            return []
        got = [
            h
            for h in hits
            if h.get("key")
            and h.get("container") != "mercenary"
            and h.get("name") == name
        ]
        worn = [h for h in got if h.get("container") == "equipped"]
        return got if worn and len(worn) < len(got) else []

    # Where an item lies and how worn it is: not what tells two copies apart.
    _PLACE_FIELDS = frozenset(
        (
            "where",
            "mode",
            "page",
            "x",
            "y",
            "location",
            "key",
            "index",
            "owner",
            "container",
            "tab",
            "slot",
            "durability",
            "ilvl",
        )
    )

    def _alike(self, hits: list[dict]) -> bool:
        """Are these copies the same item in all a player sees on them (lines, defense, ethereal, sockets and
        what fills them), only lying in other places? Then any one of them will do (three Ber Runes). Copies
        whose rolls, sockets or ethereal state differ are not: the player says which."""
        if len(hits) < 2:
            return True
        rows: dict[str, dict] = {}
        for owner in {h.get("owner") for h in hits}:
            try:
                for r in self.mgr.run("items", {"owner": owner})["items"]:
                    if r.get("key"):
                        rows[f"{owner}\0{r['key']}"] = r
            except (
                Exception
            ):  # an owner the listing cannot read: do not call the copies alike
                return False
        seen = set()
        for h in hits:
            r = rows.get(f"{h.get('owner')}\0{h.get('key')}")
            if r is None:
                return False
            r = {k: v for k, v in r.items() if k not in self._PLACE_FIELDS}
            # A per-level line reads "+75 to Life (Based on Character Level)" on a character and "+1 to Life per
            # character level" in the shared stash: the same roll, so compare it by its place in the list only.
            r["lines"] = [
                "per level" if _PER_LEVEL.search(ln) else ln
                for ln in r.get("lines") or []
            ]
            seen.add(json.dumps(r, sort_keys=True, default=str))
        return len(seen) == 1

    def _worn_many(self, cmd: dict, who: str) -> list[dict]:
        """The worn items a command means when it names several ("my rings", "both sojs", "all my charms" is not
        worn): empty when it means one."""
        if self._pin or self._on_merc(cmd["item"]):
            return []
        words = self._said.split()
        name = catalog.fold(cmd["item"])
        one = catalog._singular(name)
        if one == name and not any(
            w in words for w in ("both", "all", "every", "each")
        ):
            return []
        worn = [
            h
            for h in self.mgr.run("items", {"owner": who})["items"]
            if h.get("key") and str(h.get("where") or "").startswith("equipped ")
        ]
        slots = [sl for sl, ws in SLOT_WORDS.items() if one in ws or name in ws]
        if len(slots) > 1:
            got = [h for h in worn if any(_worn_in(h, sl) for sl in slots)]
        else:
            m = self.cat.find(one)
            full = (
                catalog.fold(m.entry.name)
                if m.ok and m.how in ("exact", "alias")
                else None
            )
            got = [h for h in worn if full and catalog.fold(h["name"]).startswith(full)]
        return got if len(got) > 1 else []

    def _c_move(self, cmd, selected):
        """An item the character has, to its inventory, stash or cube or to the shared stash ("unequip my
        helm", "move my amulet to my stash"). Nothing is made and nothing is deleted."""
        who = self._who(cmd, selected)
        if isinstance(who, Ask):
            return who
        where = cmd["where"]
        to = who
        if cmd.get("to"):
            to = self._who(cmd, None, "to")
            if isinstance(to, Ask):
                return to
        many = self._worn_many(cmd, who)
        if many:
            # "take off my rings", "put both sojs in the stash": each of them
            shared = self._shared(who) if where == "shared stash" else None
            dest = charview._of(shared) if shared else f"{to}'s {where}"
            out = []
            for h in many:
                args = {"owner": who, "key": h["key"], "where": _PLACE[where]}
                if where == "shared stash" or to != who:
                    args["to_owner"] = shared or to
                out.append(
                    Step(
                        "item_move",
                        args,
                        f"Move {h['name']} from {who}'s "
                        f"{h['where'].replace('equipped ', 'equipped, ')} to {dest}",
                    )
                )
            return out
        source = None if self._pin or to != who else self._move_source(cmd["item"])
        it = self._own_item(cmd, who, stash=True, source=source)
        if isinstance(it, Ask):
            if (
                "no item matching" in it.question
                and where != "shared stash"
                and to == who
                and not self._on_merc(cmd["item"])
            ):
                return self._off_counter(who, cmd["item"], where) or it
            return it
        if it["merc"]:
            return Ask(
                f"{it['name']} is on {who}'s mercenary. Drag it off in the Character tab; from here I move "
                "only what the character holds."
            )
        src = it["owner"]  # the character, or the shared stash the item is in
        shared = self._shared(who) if where == "shared stash" else None
        if (it["place"].split(",")[0] == where and to == who and src == who) or (
            shared and src == shared
        ):
            return Ask(f"{it['name']} is already in {it['from'].split(' (tab')[0]}.")
        args = {"owner": src, "key": it["key"], "where": _PLACE[where]}
        if shared:
            args["to_owner"] = shared
        elif to != src:
            args["to_owner"] = to
        dest = charview._of(shared) if shared else f"{to}'s {where}"
        return Step("item_move", args, f"Move {it['name']} from {it['from']} to {dest}")

    def _c_copy(self, cmd, selected):
        """A copy of an item the character has ("duplicate my shako"), the same item with a new id, into the
        `where` named, else the grid the item is in, else (worn) the inventory. One item_copy step per copy."""
        who = self._who(cmd, selected)
        if isinstance(who, Ask):
            return who
        it = self._own_item(cmd, who, stash=True)
        if isinstance(it, Ask):
            return it
        if it["merc"]:
            return Ask(
                f"{it['name']} is on {who}'s mercenary. Drag it off in the Character tab first; from here I "
                "copy only what the character holds."
            )
        src = it["owner"]  # the character, or the shared stash the item is in
        here = it["place"].split(",")[0]
        where = cmd.get("where") or (
            "shared stash" if src != who else here if here in _PLACE else "inventory"
        )
        shared = self._shared(who) if where == "shared stash" else None
        to = shared or who
        args = {"owner": src, "key": it["key"], "where": _PLACE[where]}
        if to != src:
            args["to_owner"] = to
        dest = charview._of(shared) if shared else f"{who}'s {where}"
        n = cmd.get("count", 1)
        return [
            Step(
                "item_copy",
                dict(args),
                f"Copy {it['name']} ({it['from']}) into {dest}"
                + (f" ({i + 1} of {n})" if n > 1 else ""),
            )
            for i in range(n)
        ]

    def _off_counter(self, who: str, name: str, where: str):
        """A move of an item no grid holds, when the shared stash `who` opens in the game (the hardcore one for a
        hardcore character) keeps it on a counter ("move the ber from the shared stash to my inventory"): one
        off that counter into `who`'s `where`. None when the name is no counted item or its counter is 0."""
        m = self.cat.find(name)
        if not (
            m.ok
            and m.how in ("exact", "alias", "words")
            and m.entry.kind == "item"
            and m.entry.code
        ):
            return None
        hc = self._shared(who) == HC_SHARED
        try:
            _, st = self.mgr.load_stash(hc)
        except Refused:
            return None
        code = m.entry.code
        old = st.currency().get(code, 0) if st.has_counter(code) else 0
        if old < 1:
            return None
        stash = charview._of(HC_SHARED if hc else "shared")
        label = charview._counter_name(self.t, code)
        return Step(
            "stash_take",
            {"owner": who, "code": code, "where": _PLACE[where], "hardcore": hc},
            f"Move 1 {label} from {stash}'s counter ({old:,} -> {old - 1:,}) to {who}'s {where}",
        )

    def _c_merc(self, cmd, selected):
        who = self._who(cmd, selected)
        if isinstance(who, Ask):
            return who
        args = {"name": who, **{k: cmd[k] for k in ("level", "revive") if k in cmd}}
        if len(args) == 1:
            return Ask("What should change on the mercenary (level, revive)?")
        said = ([f"level {cmd['level']}"] if "level" in cmd else []) + (
            ["revived"] if cmd.get("revive") else []
        )
        return Step("set_mercenary", args, f"{who}'s mercenary: " + ", ".join(said))

    def _c_minmax(self, cmd, selected):
        who = self._who(cmd, selected)
        if isinstance(who, Ask):
            return who
        one = self._one_item(who)
        if one:  # "make my shako perfect": that item, not everything worn
            return self._c_edit(
                {
                    "do": "edit",
                    "item": one,
                    "rolls": "perfect",
                    **({"character": cmd["character"]} if "character" in cmd else {}),
                },
                selected,
            )
        plan = self.mgr.run(
            "minmax_plan",
            {"name": who, "merc": cmd.get("merc", True), "goal": "mapping"},
        )
        apply = plan.get("apply")
        if not apply or not apply.get("args", {}).get("steps"):
            return Ask(
                f"{who}'s items are already as good as the min-max planner can make them."
            )
        n = len(apply["args"]["steps"])
        return Step(
            "minmax_apply",
            apply["args"],
            f"{who}: min-max {n} item{'s' if n != 1 else ''} (perfect rolls, best corruptions and "
            f"sockets{', mercenary included' if cmd.get('merc', True) else ''})",
        )

    def _one_item(self, who: str) -> str | None:
        """The one item of `who` a "perfect" request is about ("make my shako perfect"), when it names no gear as
        a whole and is not a min-max by name."""
        ws = self._said.split()
        if (
            any(
                w in ws
                for w in (
                    "gear",
                    "items",
                    "everything",
                    "all",
                    "equipment",
                    "stuff",
                    "min",
                    "minmax",
                    "bis",
                    "character",
                    "build",
                    "equips",
                    "everyone",
                )
            )
            or "my" not in ws
        ):
            return None
        rest = [
            w
            for w in ws[ws.index("my") + 1 :]
            if w not in ("merc", "mercs", "mercenary", "mercenarys", "hireling")
        ]
        chars = {catalog.fold(c["name"]) for c in self.characters()}
        for n in (3, 2, 1):
            text = " ".join(rest[:n])
            if (
                len(rest) >= n
                and text
                and text not in chars
                and not any(text in v for v in catalog.CLASS_WORDS.values())
                and self._mine(who, text)
            ):
                return text
        return None

    def _c_import(self, cmd, selected):
        """An online character from the PD2 armory as a new single-player character, never over one that
        exists. The armory's answer is converted on this Save folder without writing (import_preview); the
        step writes the same input, so "Do it" makes the file the preview showed."""
        src = str(cmd["from"]).strip()[:300]
        try:
            data, pt = self.fetch(src)
        except armory.ArmoryError as e:
            return Ask(e.message)
        # an import arrives finished: every quest and waypoint done in all three difficulties, unless the
        # request names less ("import X with nightmare unlocked")
        diff = cmd.get("difficulty") or "done"
        args = {"armory": data, "difficulty": diff, "pd2tools": pt}
        want = str(cmd.get("name") or "").strip()
        pv = self.mgr.run(
            "import_preview", {**args, **({"name": want} if want else {})}
        )
        name = pv["name"]
        if want and pv.get("name_taken"):
            free = pv.get("suggested_name") or ""
            more = {
                "nightmare": " with nightmare unlocked",
                "hell": " with hell unlocked",
                "normal": " with nothing unlocked",
            }.get(diff, "")
            return Ask(
                f"There is already a character called {name}."
                + (f" A free name is {free}." if free else ""),
                [f"import {src} as {free}{more}"] if free else [],
            )
        ch = data["character"]
        cls = (ch.get("class") or {}).get("name") or "character"
        self._info += _import_info(pv)
        return Step(
            "import_character",
            {**args, "name": name},
            f"Import {ch['name']} from the PD2 armory as a new single-player character, {name}: "
            f"level {ch['level']} {cls}, {armory.PROGRESS_WORDS[diff]}",
        )

    # ------------------------------------------------------------ a magic or rare item with named affixes
    def _forge_base(self, said: str, quality: str, cmd: dict | None = None):
        """The base a forge request names ("amulet", "ammy", "grand charm"): an item code, or a question."""
        said = affixes.BASE_WORDS.get(catalog.fold(said), said)
        m = self.cat.find(said, ("item",))
        if (
            m.entry is not None
            and m.entry.code
            and forge.forgeable_base(self.t, m.entry.code)
        ):
            return m.entry.code
        m = self.cat.find(said)  # "rare shako": the base of the unique the word names
        if (
            m.entry is not None
            and m.entry.kind in ("unique", "set")
            and m.entry.code
            and forge.forgeable_base(self.t, m.entry.code)
        ):
            return m.entry.code
        bases = charview.build_bases(self.mgr, said, quality)
        if len(bases) == 1 or (
            bases and catalog.fold(bases[0]["name"]) == catalog.fold(said)
        ):
            return bases[0]["code"]
        if bases:
            # each choice is the forge command with that base, so the click keeps the affixes and the character
            return self._ask(
                f"Which base for the {quality} item?",
                [
                    (b["name"], dict(cmd, base=b["name"]) if cmd else None)
                    for b in bases
                ],
            )
        if quality != "magic" and cmd and charview.build_bases(self.mgr, said, "magic"):
            # "rare charm": the word names bases that are only ever magic; the button sends the same request as
            # magic, so it keeps the affixes and the character and goes on to "Which base?" like "magic charm"
            return self._ask(
                f"A {said} can only be magic, not {quality}.",
                [("Make it magic", dict(cmd, quality="magic"))],
            )
        return Ask(
            f'I don\'t know a base called "{said}" that can be {quality}. Name its base the way the game '
            "does (Amulet, Ring, Jewel, Grand Charm, Shako...)."
        )

    def _forge_affix_windows(
        self, code: str, qid: int, top_lv: int
    ) -> dict[tuple[bool, int], tuple[int, int]]:
        """Exact legal item-level window (first_ilvl, last_ilvl) in 1..top_lv for every prefix/suffix
        that satisfies forge.affix_ok on `code` at `qid`."""
        t = self.t
        alvls = [forge.affix_level(t, code, lv) for lv in range(1, top_lv + 1)]
        code_types = set(forge._types_of(t, code))
        itypes = (
            "itype1",
            "itype2",
            "itype3",
            "itype4",
            "itype5",
            "itype6",
            "itype7",
        )
        sock_ok: list[bool] | None = None
        windows: dict[tuple[bool, int], tuple[int, int]] = {}
        for suffix in (False, True):
            rows = t.magic_suffixes if suffix else t.magic_prefixes
            for idx in range(1, len(rows) + 1):
                row = t.magic_affix(suffix, idx)
                if row is None or not any(
                    row.get(col, "").strip() in code_types for col in itypes
                ):
                    continue
                lvl = forge._i(row.get("level"))
                maxlvl = forge._i(row.get("maxlevel"))
                first = bisect.bisect_left(alvls, lvl) + 1
                last = bisect.bisect_right(alvls, maxlvl) if maxlvl else top_lv
                if first > last:
                    continue
                first_prop = t.properties.get(
                    row.get("mod1code", "").strip().lower(), {}
                )
                if first_prop.get("stat1", "").strip() == "item_numsockets":
                    if sock_ok is None:
                        sock_ok = [
                            forge.max_sockets(t, code, lv) > 0
                            for lv in range(1, top_lv + 1)
                        ]
                    while first <= last and not sock_ok[first - 1]:
                        first += 1
                    while last >= first and not sock_ok[last - 1]:
                        last -= 1
                    if first > last:
                        continue
                if forge.affix_ok(t, suffix, idx, code, first, qid) is None:
                    windows[(suffix, idx)] = (first, last)
        return windows

    def _forge_spec(self, cmd: dict, cls: str | None):
        """(spec, the affixes picked) for a "forge" command, or an Ask that says why it can't be made as asked.
        The affixes are those the Character tab's builder offers for that base (charview.build_options); the
        item level is the highest at which PD2 rolls that many affixes and every one of them can roll."""
        quality = cmd["quality"]
        code = self._forge_base(cmd["base"], quality, cmd)
        if isinstance(code, Ask):
            return code
        t = self.t
        try:
            top = charview.build_options(self.mgr, quality, code)
        except Refused as e:
            alt = dict(cmd, quality="magic")
            ok = quality == "rare" and not isinstance(self._forge_spec(alt, cls), Ask)
            return self._ask(
                f"I can't make that: {e}." + (" It can be magic." if ok else ""),
                [("Make it magic", alt)] if ok else [],
            )
        base = top["base_name"]
        a_or_an = "an" if quality[0] in "aeiou" else "a"
        what = f"{a_or_an} {quality} {base}"
        qid = forge.QUALITY_IDS[quality]
        top_lv = top["ilvl_max"]
        ok_levels = self._forge_affix_windows(code, qid, top_lv)
        # Cover every legal affix across 1..top_lv from highest item level down so low-maxlevel tiers are
        # included while preserving highest-ilvl precedence.
        pool: dict = {}

        def add_options(o: dict) -> None:
            for side in ("prefixes", "suffixes"):
                sfx = side == "suffixes"
                for a in o[side]:
                    pool.setdefault((sfx, a["id"]), dict(a, suffix=sfx))

        add_options(top)
        tried = {top_lv}
        while True:
            missing = [
                hi
                for k, (_, hi) in ok_levels.items()
                if k not in pool and hi not in tried
            ]
            if not missing:
                break
            lv = max(missing)
            tried.add(lv)
            add_options(charview.build_options(self.mgr, quality, code, None, lv))
        pool_l = list(pool.values())
        wants = [affixes.read(s, cls) for s in cmd["affixes"]]
        cands = []
        sockets = None  # the socket count asked for
        for w in wants:
            reach, hit = affixes.candidates(pool_l, w)
            if not hit:
                near = sorted(
                    {
                        ln
                        for a in pool_l
                        for ln in a["lines"]
                        if (w.words - {"level"}) & affixes.line_words(ln)
                    },
                    key=affixes.value,
                    reverse=True,
                )
                kinds: dict = {}
                for ln in near:
                    kinds.setdefault(re.sub(r"\d+", "#", ln), ln)
                more = (
                    (
                        " Close ones it can have: "
                        + "; ".join(list(kinds.values())[:4])
                        + "."
                    )
                    if kinds
                    else ""
                )
                return Ask(f'No affix that rolls on {what} gives "{w.said}".{more}')
            if not reach:
                best = max(hit, key=lambda c: c.value)
                fixed = [best.line if x is w else x.said for x in wants]
                return self._ask(
                    f"The most {what} can roll is {best.line} ({best.name}), not {w.number}. "
                    f"Make it with {best.line}?",
                    [(f"Yes, with {best.line}", dict(cmd, affixes=fixed))],
                )
            if w.number is not None and reach[0].line.startswith("Sockets ("):
                # a socket count is the count made, not the least: each socket affix only at the item levels
                # where its own roll makes that count
                if sockets not in (None, w.number):
                    keep = [x.said for x in wants if x.words != w.words]
                    return self._ask(
                        f"{sockets} or {w.number} sockets?",
                        [
                            (_socks(k), dict(cmd, affixes=[*keep, _socks(k)]))
                            for k in (sockets, w.number)
                        ],
                    )
                sockets = w.number
                can: set = set()
                for c in hit:
                    key = (c.suffix, c.id)
                    if key not in ok_levels:
                        continue
                    first, last = ok_levels[key]
                    at = []
                    for lv in range(first, last + 1):
                        made = forge.affix_sockets(t, c.suffix, c.id, code, lv)
                        can.update(made)
                        if sockets in made:
                            at.append(lv)
                    if at:
                        ok_levels[key] = (at[0], at[-1])
                    else:
                        del ok_levels[key]
                reach = [c for c in reach if (c.suffix, c.id) in ok_levels]
                if not reach:
                    return self._ask(
                        f"No affix gives {what} {_socks(sockets)}. How many sockets?",
                        [
                            (
                                _socks(k),
                                dict(
                                    cmd,
                                    affixes=[
                                        _socks(k) if x is w else x.said for x in wants
                                    ],
                                ),
                            )
                            for k in sorted(can)
                        ],
                    )
            cands.append(reach)
        each = top["each"]
        hi_any = max(
            charview.affix_count(t, quality, code, lv)[1] for lv in range(1, top_lv + 1)
        )
        lo_any = min(
            charview.affix_count(t, quality, code, lv)[0] for lv in range(1, top_lv + 1)
        )

        def ok_at(lv: int, c: affixes.Cand) -> bool:
            win = ok_levels.get((c.suffix, c.id))
            return win is not None and win[0] <= lv <= win[1]

        got = affixes.solve(
            cands,
            range(top_lv, 0, -1),
            lambda lv: charview.affix_count(t, quality, code, lv),
            each,
            ok_at,
        )
        if got is None:
            return self._forge_why(
                cmd,
                what,
                quality,
                code,
                cls,
                wants,
                cands,
                each,
                lo_any,
                hi_any,
                top_lv,
                ok_levels,
            )
        lv, picked = got
        pre = [c for c in picked if not c.suffix]
        suf = [c for c in picked if c.suffix]
        spec = {
            "quality": quality,
            "base": code,
            "ilvl": lv,
            "prefixes": [c.id for c in pre],
            "suffixes": [c.id for c in suf],
        }
        if quality == "rare":
            a, b = forge.rare_names(t, code)
            if a and b:
                spec["rare_name"] = [random.choice(a), random.choice(b)]
        picked = pre + suf
        for i, c in enumerate(picked):
            made = forge.affix_sockets(t, c.suffix, c.id, code, lv)
            if not made:
                continue
            n = made[-1] if sockets is None else sockets
            if n != made[-1]:  # not the perfect roll
                try:
                    rolls = self.mgr.run("forge_preview", {"spec": spec})["rolls"]
                except (Refused, forge.ForgeError, ValueError) as e:
                    return Ask(f"I can't make that: {e}.")
                key = next((x["key"] for x in rolls if x["property"] == "sock"), None)
                if key is None:
                    return Ask(f"{c.name} can't give {what} {_socks(n)}.")
                spec["rolls"] = {key: n}
            # the pool's line is of another item level, where the base can have another number of sockets
            lines = [
                f"Sockets ({n})" if ln.startswith("Sockets (") else ln for ln in c.lines
            ]
            picked[i] = replace(c, lines=lines)
        return spec, picked

    def _forge_why(
        self,
        cmd,
        what,
        quality,
        code,
        cls,
        wants,
        cands,
        each,
        lo_any,
        hi_any,
        top,
        ok_levels,
    ):
        """Why no item level fits the named affixes, and what can be made instead (as the tab's card says it)."""
        t = self.t
        n = len(wants)
        other = "magic" if quality == "rare" else "rare"
        offer = []
        if (quality == "rare" and n <= 2) or (quality == "magic" and n >= 3):
            alt = dict(cmd, quality=other)
            if not isinstance(self._forge_spec(alt, cls), Ask):
                offer = [(f"Make it {other}", alt)]
        tail = f" Or make it {other}." if offer else ""

        def fits_distinct(cand_lists: list[list[affixes.Cand]], limit: int) -> bool:
            """Whether some assignment picking one candidate per wish uses at most `limit` distinct affixes."""
            m = len(cand_lists)
            if m <= limit:
                return True
            wish_keys = [{(c.suffix, c.id) for c in cs} for cs in cand_lists]
            freq: dict[tuple[bool, int], int] = {}
            for ks in wish_keys:
                for k in ks:
                    freq[k] = freq.get(k, 0) + 1
            opts = [
                [k for k in ks if freq[k] > 1]
                + ([None] if any(freq[k] == 1 for k in ks) else [])
                for ks in wish_keys
            ]

            def go(i: int, used: set[tuple[bool, int]], fresh: int) -> bool:
                if len(used) + fresh > limit:
                    return False
                if i == m:
                    return True
                for k in opts[i]:
                    if k is None:
                        if len(used) + fresh < limit and go(i + 1, used, fresh + 1):
                            return True
                    elif k in used:
                        if go(i + 1, used, fresh):
                            return True
                    elif len(used) + fresh < limit:
                        used.add(k)
                        if go(i + 1, used, fresh):
                            return True
                        used.remove(k)
                return False

            return go(0, set(), 0)

        if n > hi_any and not fits_distinct(cands, hi_any):
            return self._ask(
                f"{what[0].upper() + what[1:]} has at most {hi_any} affixes ({each} prefix"
                f"{'es' if each > 1 else ''} and {each} suffix{'es' if each > 1 else ''}); you named "
                f"{n}.{tail}",
                offer,
            )
        for i in range(
            n
        ):  # two wishes of one kind (one group), or more prefixes or suffixes than fit
            for j in range(i + 1, n):
                if all(
                    a.group
                    and a.group == b.group
                    and (a.suffix, a.id) != (b.suffix, b.id)
                    for a in cands[i]
                    for b in cands[j]
                ):
                    return Ask(
                        f'"{wants[i].said}" and "{wants[j].said}" can\'t roll together on one item: '
                        f"the game rolls one affix of that kind ({cands[i][0].line}, {cands[j][0].line})."
                    )
        for sfx, side in ((False, "prefix"), (True, "suffix")):
            only_pairs = [
                (w.said, cs)
                for w, cs in zip(wants, cands)
                if all(c.suffix == sfx for c in cs)
            ]
            if len(only_pairs) > each and not fits_distinct(
                [cs for _, cs in only_pairs], each
            ):
                return self._ask(
                    f"{what[0].upper() + what[1:]} has at most {each} {side}"
                    f"{'es' if each > 1 else ''}, and "
                    + ", ".join(f'"{x}"' for x, _ in only_pairs)
                    + f" are all {side}es.{tail}",
                    offer,
                )

        def win_of(c: affixes.Cand) -> tuple[int, int]:
            return ok_levels[(c.suffix, c.id)]

        spans = [
            (
                w,
                cs,
                min(win_of(c)[0] for c in cs),
                max(win_of(c)[1] for c in cs),
            )
            for w, cs in zip(wants, cands)
        ]
        late_w, late_cs, span_need, _ = max(spans, key=lambda x: x[2])
        early_w, early_cs, _, span_cap = min(spans, key=lambda x: x[3])
        if span_cap < span_need:
            late_c = min(late_cs, key=lambda c: win_of(c)[0])
            early_c = max(early_cs, key=lambda c: win_of(c)[1])
            return self._ask(
                f'"{late_w.said}" ({late_c.line}) rolls only from item level {span_need}, '
                f'while "{early_w.said}" ({early_c.line}) rolls only up to item level {span_cap}, '
                f"so no item level rolls both on {what}.{tail}",
                offer,
            )

        def ok_at(lv: int, c: affixes.Cand) -> bool:
            lo_lv, hi_lv = ok_levels[(c.suffix, c.id)]
            return lo_lv <= lv <= hi_lv

        cap_k = min(n, hi_any)
        sig_k: dict[tuple, int | None] = {}
        coexist: list[tuple[int, int]] = []
        for lv in range(span_cap, span_need - 1, -1):
            here_sig = tuple(
                tuple((c.suffix, c.id) for c in cs if ok_at(lv, c)) for cs in cands
            )
            if any(not h for h in here_sig):
                continue
            hi_lv = charview.affix_count(t, quality, code, lv)[1]
            cache_key = (here_sig, hi_lv)
            if cache_key not in sig_k:
                got = affixes.solve(cands, [lv], lambda _: (1, hi_lv), each, ok_at)
                if got is None:
                    sig_k[cache_key] = None
                else:
                    k = len(got[1])
                    for k2 in range(min(cap_k, hi_lv), k, -1):
                        if (
                            affixes.solve(cands, [lv], lambda _: (k2, k2), each, ok_at)
                            is not None
                        ):
                            k = k2
                            break
                    sig_k[cache_key] = k
            k = sig_k[cache_key]
            if k is not None:
                coexist.append((lv, k))

        if not coexist:
            if n > hi_any and any(
                affixes.solve(cands, [lv], lambda _: (1, n), each, ok_at) is not None
                for lv in range(span_cap, span_need - 1, -1)
            ):
                return self._ask(
                    f"{what[0].upper() + what[1:]} has at most {hi_any} affixes ({each} prefix"
                    f"{'es' if each > 1 else ''} and {each} suffix{'es' if each > 1 else ''}); "
                    f"those affixes cannot fit in {hi_any} at the same item level.{tail}",
                    offer,
                )
            return self._ask(
                f"Those affixes can't roll together at the same item level on {what}.{tail}",
                offer,
            )

        best_k = max(k for _, k in coexist)
        need = min(lv for lv, k in coexist if k == best_k)
        lo, hi = charview.affix_count(t, quality, code, need)
        rng = f"{lo}" if lo == hi else f"{lo} to {hi}"
        if best_k < n:
            aff_word = "affix" if best_k == 1 else "affixes"
            if lo == lo_any:
                return self._ask(
                    f"Those {n} stats come from {best_k} {aff_word} on {what}, "
                    f"and PD2 rolls {what} with at least {lo} affixes, more at higher item levels. "
                    f"Name {lo - best_k} more.{tail}",
                    offer,
                )
            roll_phrase = "it rolls" if best_k == 1 else "they roll together"
            return self._ask(
                f"Those {n} stats come from {best_k} {aff_word} on {what}, "
                f"and {roll_phrase} only from item level {need}, where PD2 rolls {what} "
                f"with {rng} affixes. Name {lo - best_k} more.{tail}",
                offer,
            )
        if lo == lo_any:
            return self._ask(
                f"PD2 rolls {what} with at least {lo} affixes, more at higher item levels; you named "
                f"{n}. Name {lo - n} more.{tail}",
                offer,
            )
        if span_need == need:
            late_c = min(late_cs, key=lambda c: win_of(c)[0])
            return self._ask(
                f'"{late_w.said}" ({late_c.line}) rolls only from item level {need}, and PD2 rolls '
                f"{what} at that level with {rng} affixes; you named {n}. Name {lo - n} more.{tail}",
                offer,
            )
        return self._ask(
            f"Those affixes roll together only from item level {need}, and PD2 rolls "
            f"{what} at that level with {rng} affixes; you named {n}. Name {lo - n} more.{tail}",
            offer,
        )

    def _c_forge(self, cmd, selected):
        """A magic or rare item with the affixes the player named, perfect rolls (affixes.py reads the request).
        One forge_item step with the spec the Character tab's builder sends."""
        who = self._who(cmd, selected)
        if isinstance(who, Ask):
            return who
        self._forge_class = self._summary(who)["summary"]["class"]
        got = self._forge_spec(cmd, self._forge_class)
        if isinstance(got, Ask):
            return got
        spec, picked = got
        try:
            item = self.mgr.run("forge_preview", {"spec": spec})["item"]
        except (Refused, forge.ForgeError, ValueError) as e:
            return Ask(f"I can't make that: {e}.")
        where = cmd.get("where", "inventory")
        owner = self._shared(who) if where == "shared stash" else who
        place = charview._of(owner) if owner != who else f"{who}'s {where}"
        lines = "; ".join(f"{c.name}: {', '.join(c.lines)}" for c in picked)
        name = charview._name(item)
        return Step(
            "forge_item",
            {"owner": owner, "spec": spec, "where": _PLACE[where]},
            f"Make {name} ({cmd['quality']}: {lines}; item level {spec['ilvl']}, perfect rolls) in {place}",
        )

    def _c_new_character(self, cmd, selected):
        lvl, hc = (
            cmd.get("level", 1),
            cmd.get("hardcore") is True,
        )  # only the page's tick sends it
        line = f"New {'hardcore ' if hc else ''}{cmd['class']} called {cmd['name']}, level {lvl}"
        try:
            if (
                newchar.plan(self.t, lvl)[0] >= 2
            ):  # Normal Act II done: new_character adds the cube
                line += " (with a Horadric Cube)"
        except Exception:
            pass
        return Step(
            "new_character",
            {
                "name": cmd["name"],
                "char_class": cmd["class"],
                "level": lvl,
                **({"hardcore": True} if hc else {}),
            },
            line,
        )


def _flat(r):
    return r if isinstance(r, list) else [r]


def _socks(n: int) -> str:
    return f"{n} socket{'s' if n != 1 else ''}"


_NOTE_ID = re.compile(r"\s*\(D\d+\.\d+(?:, `[^`]*`)?\)")
_SITE_WORDS = "(unlock difficulties with the progress editor or the difficulty option)"
_APP_WORDS = '(say "unlock hell" or "finish all quests" afterwards)'


def _import_info(pv: dict) -> list[dict]:
    """The import's report in sections for the plan's card: what was converted, what was left out and why,
    what was converted with a caveat, and what an armory import cannot hold."""
    c = pv.get("counts") or {}
    out = [
        {
            "head": "Converted",
            "lines": [
                f"{c.get('equipped', 0)} worn, {c.get('inventory', 0)} in the inventory, {c.get('socketed', 0)} socketed, "
                f"{c.get('mercenary', 0)} on the mercenary"
            ],
        }
    ]
    gaps = pv.get("gaps") or []
    if gaps:
        out.append(
            {
                "head": f"Not converted, left out of the save ({len(gaps)})",
                "bad": True,
                "lines": [
                    f"{g.get('item')} ({g.get('where')}): {g.get('reason')}"
                    for g in gaps
                ],
            }
        )
    else:
        out[0]["lines"].append("Every item was converted.")
    changed = pv.get("changed") or []
    if changed:
        out.append(
            {
                "head": f"Converted with a caveat ({len(changed)})",
                "lines": [
                    f"{x.get('item')} ({x.get('where')}): {x.get('note')}"
                    for x in changed
                ],
            }
        )
    notes = [
        _NOTE_ID.sub("", str(n)).replace(_SITE_WORDS, _APP_WORDS)
        for n in pv.get("notes") or []
    ]
    if notes:
        out.append({"head": "Notes", "lines": notes})
    return out


def left_out(every: list | None) -> tuple[float, str]:
    """(chance in %, what happens) of the corruption outcomes that replace the item, which are not made here.
    One that is `blocked` (its stats do not fit in the item's save) keeps the item, so it is not counted."""
    gone = [o for o in every or [] if not o.get("forgeable") and not o.get("blocked")]
    what = (
        "turn it into a random rare"
        if any("random rare" in (o.get("result") or "") for o in gone)
        else "turn it into another item"
    )
    return round(sum(float(o.get("chance") or 0) for o in gone), 2), what


def _fixed_ask(
    said: str, lines: list[str], c: dict, outs: list[dict], name: str, short: str, own
) -> Ask | None:
    """The question for a number that a fixed line of corruption `c` does not have ("2 sockets" on an item whose
    corruptions give 3 to 6), or None when the number fits. `said`: the player's words for that line, `lines`:
    the lines of `c` they fit equally well, `outs`: the item's outcomes, `own`: offer each value as a request."""
    has = [{abs(n) for n in itemwords.numbers(ln)} for ln in lines]
    asked = itemwords.numbers(said)
    if not asked or not all(has) or any(abs(n) in h for n in asked for h in has):
        return None
    if not itemwords.pick(said, [(0, lines[:1])]):
        # the words are about other lines of `c` too ("fcr 5 cold skill damage"): a number of those is not wrong
        fits = {abs(n) for ln in c["lines"] for n in itemwords.numbers(ln)}
        spans = [sorted((abs(r["min"]), abs(r["max"]))) for r in c.get("rolls") or []]
        asked = [
            n
            for n in asked
            if abs(n) not in fits and not any(lo <= abs(n) <= hi for lo, hi in spans)
        ]
        if not asked:
            return None
    n, line = asked[0], lines[0]
    stat = set(itemwords.words(line))

    def same(ln: str) -> bool:
        return set(itemwords.words(ln)) == stat

    def value(ln: str) -> str:
        nums = itemwords.numbers(ln)
        return str(nums[0]) if len(nums) == 1 else f'"{ln}"'

    # (lowest, highest, both without a sign, how it is written) -> the outcomes that give it
    can: dict[tuple[int, int, str], list[dict]] = {}
    for o in outs:
        rolled = set()
        for r in o.get("rolls") or []:
            for part in tooltip.clean(r.get("line") or "").split("; "):
                if same(part):
                    rolled.add(part)
                    lo, hi = sorted((r["min"], r["max"]))
                    a, b = sorted((abs(lo), abs(hi)))
                    can.setdefault((a, b, _span(lo, hi)), []).append(o)
        for ln in map(tooltip.clean, o.get("lines") or []):
            nums = itemwords.numbers(ln)
            if ln not in rolled and nums and same(ln):
                can.setdefault((abs(nums[0]), abs(nums[0]), value(ln)), []).append(o)
    spans = [k for k in can if k[0] < k[1]]
    keys = sorted(
        k for k in can if k in spans or not any(a <= k[0] <= b for a, b, _ in spans)
    )
    texts = [k[2] for k in keys]
    where = ""
    if any(a <= abs(n) <= b for a, b, _ in keys):
        # another corruption has that number, but not together with the rest of this one
        rest = [ln for ln in map(tooltip.clean, c["lines"]) if not same(ln)]
        where = f" with {'; '.join(rest)}" if rest else ""
        texts = [value(tooltip.clean(line))]
    values = (
        f"can be {', '.join(texts[:-1])} or {texts[-1]}"
        if len(texts) > 1
        else f"can be {texts[0]}"
        if " to " in texts[0] and not texts[0].startswith('"')
        else f"can only be {texts[0]}"
    )
    cands = [(o["id"], o.get("lines") or []) for o in outs]
    opts = []
    # also the asked corruption itself when its own value lies in another one's range
    mine = [k for k in sorted(can) if k not in keys and c in can[k]]
    for k in mine + keys if own else []:
        # this corruption when it has the value, else the one that adds the least beside it
        for o in sorted(
            can[k], key=lambda o: (o["id"] != c["id"], len(o.get("lines") or []))
        ):
            text = "; ".join(o["lines"])
            if itemwords.pick(text, cands) == [o["id"]]:
                opts.append(f"corrupt my {short} with {text}")
                break
    sname = re.sub(r"\s*[(]\s*[)]", "", _stat_name(tooltip.clean(line)))
    return Ask(f"{sname} on {name}'s corruption{where} {values}, not {n}.", opts[:8])


def _outcome_lines(c: dict, rolls: dict, pv_rolls: list[dict] | None = None) -> str:
    """A corruption outcome's own lines (what it adds, not the item's new totals), with the values it rolled."""
    pv_map = {
        r["key"]: r
        for r in (pv_rolls or [])
        if isinstance(r, dict) and r.get("key") and r.get("line")
    }
    base = (
        charview._rolled_outcome_lines(c, pv_map)
        if pv_map
        else [tooltip.clean(y) for y in c.get("lines") or []]
    )
    fallback = [
        r
        for r in c.get("rolls") or []
        if r.get("key") in rolls and r["key"] not in pv_map
    ]
    if not fallback:
        return "; ".join(base) or "no change"
    out = []
    for line in base:
        for r in fallback:
            if r.get("line") and tooltip.clean(r["line"]) == line:
                # the value the line shows: pd2save's perfect roll (a drawback's smaller magnitude, Vitality
                # -20 of -30..-20); the larger magnitude only for an outcome listed without it
                perfect = (
                    r["perfect_value"]
                    if r.get("perfect_value") is not None
                    else (r["max"] if abs(r["max"]) >= abs(r["min"]) else r["min"])
                )
                line = line.replace(str(abs(perfect)), str(abs(rolls[r["key"]])), 1)
        out.append(line)
    return "; ".join(out) or "no change"


def merc_can_use(t, act: int, code: str) -> bool:
    """Can a mercenary of `act` wear a base of this code (pd2save.merc's gear rules: armour slots, its act's
    weapon types, two-handed or not, class items)."""
    from pd2save import merc as mercmod

    rule = mercmod.GEAR_RULES.get(act)
    d = t.item(code)
    if rule is None or d is None:
        return False
    cls = (t.type_row.get(d.type, {}).get("Class", "") or "").strip()
    if cls and cls not in rule["classes"]:
        return False
    if any(t.is_type(code, ty) for ty in mercmod.ARMOR_SLOTS):
        return True
    if any(t.is_type(code, ty) for ty in rule["weapon"]):
        return not d.twohanded or rule["two_handed"]
    return any(t.is_type(code, ty) for ty in rule["left"])


# The game's class ids (pd2save.tables.CLASSES, CharStats.txt order); the command list names the same seven.
CLASSES_IDX = {c: i for i, c in enumerate(TABLE_CLASSES)}
assert set(CLASSES_IDX) == set(CLASSES)
