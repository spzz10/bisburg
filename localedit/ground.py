"""Keep only what the player said (D-owner-2026-12-04-localedit.7).

A 4B model fills optional fields it was not asked for: "ethereal": true, "add": true, "merc": false, a base,
"stash_gold": 0, a character. The grammar cannot stop that (the fields are legal), so this pass checks each one
against the request's own words and drops what has no word behind it. An item the request does not name
becomes a question. It also does the two things the model gets wrong most: it fills the character in from the
request when exactly one is named ("give my barb..."), and it sets "merc" on the one equip of a request that
talks about the mercenary.

Pure functions over the request text and the command list; nothing here reads a save.
"""

from __future__ import annotations

import difflib
import re

from pd2save.d2s import QUEST_NAMES

from .catalog import (
    ALIASES,
    CLASS_WORDS,
    Catalog,
    SKILL_ALIASES,
    _WORDS as NAME_WORDS,
    _singular,
    fold,
    normalize_apostrophes,
    skill_nicknames,
)
from .commands import GIVE_MAX, MAX_GOLD, MAX_SOCKETS
from .places import (
    OWNER,
    names_items,
    read_move,
    read_own_moves,
    read_stashes,
    read_take_off,
    read_delete_beside_move,
    read_take_offs,
    read_take_outs,
    split_source,
    takes_off,
)

MERC_WORDS = (
    "merc",
    "mercs",
    "mercenary",
    "mercenaries",
    "hireling",
    "hirelings",
    "hire",
    "minion",
)
NEG_WORDS = (
    "not",
    "no",
    "without",
    "leave",
    "except",
    "skip",
    "dont",
    "don't",
    "but",
    "exclude",
    "excluding",
)
ADD_WORDS = (
    "add",
    "plus",
    "more",
    "increase",
    "raise",
    "extra",
    "another",
    "bump",
    "up",
    "pump",
    "boost",
    "additional",
)
# "put 100 points into vit": points put in are added to what is there
POINTS_INTO = re.compile(
    r"\d+\s+(?:more\s+|extra\s+)?(?:points?|pts)\s+(?:in|into|to)\b"
    r"|\b(?:put|dump|throw|invest|spend|drop|pump|sink|stick)\s+\d+\s+(?:more\s+|extra\s+)?(?:in|into)\b"
)
# "1 point in everything", "one point in every skill": every skill, not the four attributes
POINT_IN_ALL = re.compile(
    r"\b(\d{1,2}|one|a|two|three)\s+(?:points?|pts?)\s+(?:in|into|to|on)\s+(?:every|each|all)"
    r"(?:thing|\s+(?:of\s+)?(?:my\s+|the\s+)?skills?)?\b"
)
GOLD_TALK = (
    "gold",
    "gp",
    "money",
    "cash",
    "coin",
    "coins",
    "rich",
    "broke",
    "stash",
    "bank",
    "wealth",
)
LOWER_WORDS = (
    "lower",
    "reduce",
    "minus",
    "decrease",
    "subtract",
    "less",
    "down",
    "remove",
    "take",
    "drop",
    "cut",
)
RESPEC_WORDS = (
    "respec",
    "respecs",
    "respecced",
    "respeccing",
    "reset",
    "redo",
    "unspend",
    "refund",
)
SKILL_WORDS = ("skill", "skills", "skillpoints", "tree", "trees")
# words around a skill tree's name that are not the name ("my cold tree", "all lightning skills", "fire spells")
TREE_FILLER = {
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
}
STAT_WORDS = ("stat", "stats", "statpoints", "attribute", "attributes")
ALL_WORDS = ("all", "every", "each", "everything", "everyone")
FINISH_WORDS = (
    "finish",
    "finished",
    "beat",
    "complete",
    "completed",
    "done",
    "clear",
    "cleared",
)
SLOT_WORDS = {
    "head": ("head", "helm", "helmet", "hat", "circlet"),
    "neck": ("neck", "amulet", "ammy", "amu"),
    "torso": ("torso", "armor", "armour", "chest", "body"),
    "right hand": ("right", "main", "weapon", "mainhand"),
    "left hand": ("left", "off", "offhand", "shield"),
    "right ring": ("ring", "rings", "right"),
    "left ring": ("ring", "rings", "left"),
    "belt": ("belt", "waist"),
    "feet": ("feet", "boots", "boot", "foot"),
    "gloves": ("gloves", "glove", "hands", "gauntlets"),
    "weapon swap": ("swap", "switch", "set", "second", "ii", "2nd"),
}
# whose something is: "whirly's", "bone-lord's", "Bess'" (the text's apostrophes made plain before)
_POSS_OWNER = r"(?:[\w-]+'s|[\w-]*s')"
# weapon set II, the one the switch key brings up: "a cta on my swap", "spirit on weapon switch", "weapon set 2",
# "my second set"; not the verb ("swap my cta for a hoto", "i want to switch my weapon")
SWAP_SET = re.compile(
    rf"\b(?:on|in|into|onto|for)\s+(?:(?:my|the|his|her|their|{_POSS_OWNER})\s+)?(?:weapons?\s+)?(?:swap|switch)\b"
    rf"|\bto\s+(?:(?:my|the|his|her|their|{_POSS_OWNER})\s+(?:weapons?\s+)?|weapons?\s+)(?:swap|switch)\b"
    r"|\bweapons?\s+(?:swap|switch)\b|\b(?:swap|switch)\s+(?:set|slot|hand|side|weapons?)\b"
    r"|\b(?:weapons?\s+)?set\s+(?:2|two|ii)\b|\b(?:second|2nd|other)\s+(?:weapons?\s+)?set\b",
    re.I,
)
# "a torch with 20 all res", "an amulet with +3 to all skills": an item with stats the player picks. The resolver
# reads them from the request and sets a unique's, set item's or runeword's own rolls to them; a plain or magic
# item has none to choose. "with perfect rolls and 4 sockets" chooses none.
CUSTOM_STATS = re.compile(
    r"\bwith\s+(\+|\d+(?!\s*(?:os|soc|sox|sockets?|socketed)\b)|perfect\s+(?!rolls?\b|roll(?:ed|s)?\b)\w+\s+and"
    r"|max\s+res|all\s+res|life\b|fcr\b|ias\b|mf\b)"
)
# a corruption on a new item ("a slammed shako", "corrupted with +1 skills") or of one the character has
CORRUPT_WORDS = (
    "slam",
    "slams",
    "slammed",
    "slamming",
    "corrupt",
    "corrupts",
    "corrupted",
    "corrupting",
    "corruption",
    "wss",
    "brick",
    "bricked",
)
ROLL_WORDS = {
    "perfect": ("perfect", "perfectly", "max", "maxed", "best", "highest"),
    "random": (
        "random",
        "randomly",
        "randomize",
        "randomise",
        "reroll",
        "rerolled",
        "rerolls",
        "roll",
        "rolled",
    ),
    "low": ("low", "lowest", "worst", "bad", "minimum", "min", "trash", "terrible"),
}
# What players call a quest besides its name: its boss, the NPC who gives or rewards it, its reward. (act, quest)
# 1-based as the quest log counts; the names themselves come from pd2save (the game's quest names).
QUEST_NICKNAMES = {
    (1, 1): ("den",),
    (1, 2): ("blood raven", "burial grounds"),
    (1, 3): ("charsi", "imbue", "horadric malus", "malus"),
    (1, 4): ("cain", "tristram"),
    (1, 5): ("countess", "forgotten tower"),
    (1, 6): ("andariel", "andy"),
    (2, 1): ("radament", "rada", "book of skill", "skill book"),
    (2, 2): ("horadric staff",),
    (2, 3): ("claw viper", "tainted sun"),
    (2, 4): ("arcane sanctuary",),
    (2, 5): ("summoner",),
    (2, 6): ("duriel", "tal rasha", "tal rashas tomb"),
    (3, 1): ("lam esen", "lam essen", "alkor"),
    (3, 2): ("khalim",),
    (3, 3): ("gidbinn",),
    (3, 4): ("golden bird", "jade figurine", "potion of life"),
    (3, 5): ("council", "blackened temple", "trav", "travincal"),
    (3, 6): ("mephisto", "meph"),
    (4, 1): ("izual",),
    (4, 2): ("diablo", "dia", "chaos", "chaos sanctuary"),
    (4, 3): ("hellforge", "hell forge"),
    (5, 1): ("shenk", "larzuk", "socket quest"),
    (5, 2): ("qual kehk", "rescue the barbarians"),
    (5, 3): ("anya", "malah", "resistance scroll", "scroll of resistance"),
    (5, 4): ("nihlathak", "nihl", "nith"),
    (5, 5): ("ancients", "rite of passage"),
    (5, 6): ("baal",),
}
# a nickname that is also an item's name (Chaos is a runeword): a quest only beside quest talk ("do chaos on hell")
QUEST_ITEM_NICKNAMES = ("chaos",)
QUEST_WORDS = {
    (a, q): tuple(
        dict.fromkeys(
            [
                fold(QUEST_NAMES[a - 1][q - 1]),
                fold(QUEST_NAMES[a - 1][q - 1]).removeprefix("the "),
                *nicks,
            ]
        )
    )
    for (a, q), nicks in QUEST_NICKNAMES.items()
}
DIFF_WORDS = ("normal", "norm", "nightmare", "nm", "hell", "difficulty", "difficulties")
# wearing, as against having: without one of these a new item goes to the inventory
EQUIP_RE = re.compile(
    r"\b(?:equip\w*|wear\w*|wield\w*|don|dress\w*|gear\w*|outfit\w*|kit\s+out|swap\w*|replac\w*"
    r"|switch\w*|upgrad\w*"
    r"|(?:put|throw|slap|stick|toss|chuck)\b.*\bon"
    r"|on\s+(?:me|him|her|them|it|my|his|their|our|the)\b|\bwearing)\b"
)
# "max gold", "fill my stash with gold", "gold to the cap": as much as the game allows
GOLD_MOST = re.compile(
    r"\b(?:max(?:ed|imum)?|full|most|cap(?:ped)?|limit)\s+(?:out\s+)?(?:(?:my|the|his|her|on)\s+)?"
    r"(?:(?:shared\s+)?stash\s+)?(?:gold|gp)\b"
    r"|\b(?:gold|gp)\s+(?:(?:to|at|up\s+to)\s+)?(?:the\s+|its\s+)?(?:max(?:ed|imum)?|cap(?:ped)?|limit)\b"
    r"|\bas\s+much\s+gold\b|\bmax\s+out\s+(?:my\s+|the\s+)?(?:(?:shared\s+)?stash\s+)?gold\b"
    r"|\b(?:fill|top)\s+(?:up\s+|off\s+)?(?:my\s+|the\s+|his\s+|her\s+)?(?:(?:shared\s+)?stash\s+"
    r"(?:with\s+)?)?(?:gold|gp)\b|\b(?:gold|gp)\s+(?:is\s+)?full\b"
    r"|\b(?:infinite|unlimited|endless|limitless)\s+(?:gold|gp)\b"
)
# "remove all my gold", "clear my stash gold": none left
_GOLD_NONE = re.compile(
    r"\b(?:remove|delete|clear|drain|empty|wipe|zero|take\s+away|get\s+rid\s+of)\s+(?:out\s+)?"
    r"(?:all\s+)?(?:of\s+)?(?:my\s+|the\s+|his\s+|her\s+)?(?:(?:shared\s+)?stash\s+)?(?:gold|gp)\b"
)
# "give my torch to whirly", "send my anni to bonelord": an item the character has goes to another character
_GIVE_TO = re.compile(
    rf"\b(?:give|send|pass|hand|transfer|move|mail|ship)\s+(?:my|his|her|their|{_POSS_OWNER})\s+"
    r"(?P<x>.+?)\s+(?:over\s+)?to\s+(?:my\s+|the\s+)?(?P<c>[\w'-]+)$"
    r"|\b(?:give|send|pass|hand)\s+(?:my\s+)?(?P<c2>[\w-]+)\s+(?:my|his|her)\s+(?P<x2>.+)$",
    re.I,
)
# players' one-word names for an ethereal runeword: "ebotd" is an eth Breath of the Dying
_SLANG = re.compile(
    r"\be(botd|death|oath|doom|fort|fortitude|infinity|obedience|pride|insight|beast)\b",
    re.I,
)


def slang(request: str) -> str:
    """The request with a one-word "ethereal X" written out ("ebotd zerker" -> "eth botd zerker")."""
    return _SLANG.sub(lambda m: "eth " + m.group(1), normalize_apostrophes(request))


# "a soj on each ring finger", "bk rings on both fingers": one for each ring slot
EACH_RING = re.compile(
    r"\b(?:on|in|for)\s+(?:each|both|either)\s+(?:of\s+)?(?:my\s+|his\s+|her\s+)?(?:ring\s+)?"
    r"(?:fingers?|rings?|ring\s+slots?)\b"
)
# "everyone", "all my chars": the change is for every character in the Save folder
EVERYONE = re.compile(
    r"\b(?:everyone|everybody|all\s+(?:(?:two|three|four|five|six|seven|eight|\d+)\s+)?(?:of\s+)?"
    r"(?:my\s+|the\s+|our\s+)?(?:chars?|characters?|toons?|heroes)"
    r"|every\s+(?:single\s+)?(?:char|character|toon)|each\s+(?:char|character|toon)"
    r"|each\s+of\s+(?:my|the|our)\s+(?:chars?|characters?|toons?)|(?:whole|entire)\s+(?:account|roster))\b"
)
# a new character is made only when the request says so ("necro: level 90" is the necromancer there is)
CREATE = re.compile(
    r"\b(?:new|create\w*|make|making|made|build|start\w*|roll|another|fresh|spawn\w*|generate\w*|named"
    r"|called|name\s+(?:it|him|her))\b"
)
# "i just made a new pally and want him at 80": the character is there already, nothing is made
_MADE = re.compile(
    r"\b(?:just|already|recently)\s+(?:made|created|started|rolled|built)\b"
    r"|\bi(?:'ve|\s+have)?\s+(?:made|created|started|rolled|got)\s+a\s+new\b"
)
# "everyone except bonelord", "all my chars but not whirly": who is left out
_EXCEPT = re.compile(
    r"\b(?:except|but\s+not|besides|other\s+than|apart\s+from|excluding|minus|not|(?<=everyone\s)but"
    r"|(?<=everybody\s)but|(?<=chars\s)but|(?<=characters\s)but|(?<=toons\s)but)\s+(?:for\s+)?(.+)$"
)
# "i haven't done the den yet, do it": says what is missing, not that it should be taken back
_NOT_YET = re.compile(
    r"\b(?:haven'?t|have\s+not|didn'?t|never)\s+(?:done|did|do|finished|finish|completed|complete|beat"
    r"|beaten|killed|kill)\b"
)
QUESTION_WORDS = (
    "what",
    "whats",
    "how",
    "why",
    "where",
    "when",
    "which",
    "who",
    "does",
)
# a bare word for a number on the character sheet is not an item ("add 500 life", "max resists")
STAT_NOUNS = (
    "life",
    "mana",
    "hp",
    "health",
    "resist",
    "resists",
    "resistance",
    "resistances",
    "res",
    "fcr",
    "ias",
    "fhr",
    "frw",
    "mf",
    "damage",
    "dmg",
    "defense",
    "defence",
    "def",
    "ar",
    "stamina",
    "speed",
)
# a quest or waypoint taken back, not given
UNDO = re.compile(
    r"\b(?:undo|undone|redo|re-do|reset|uncomplete\w*|incomplete|unfinish\w*|not\s+(?:done|complete\w*|finished)"
    r"|again|restart|revert|take\s+back|back)\b"
)
QUEST_TALK = ("quest", "quests", "q", "act", "acts", "questline")
# "replace my metalgrid with a maras", "swap my cta for a hoto": the new one is worn, the old one comes off
# (to the inventory); nothing is deleted unless the request says so
REPLACE = re.compile(
    r"\b(?:replac\w*|swap\w*|switch\w*|exchang\w*|chang\w*|trade\w*)\b.*\b(?:with|for|to|into)\b"
)
DELETE_WORDS = ("delete", "deletes", "destroy", "trash", "rid", "away", "erase", "nuke")
_OWNER = re.compile(rf"^(?:my\s+|the\s+)?({_POSS_OWNER})\s+(.+)$", re.I)
NUMBER_WORDS = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "twenty": 20,
    "thirty": 30,
    "forty": 40,
    "fifty": 50,
    "hundred": 100,
    "couple": 2,
    "pair": 2,
    "dozen": 12,
    "dual": 2,
    "twin": 2,
}
_COUNT_WORDS = (
    "two",
    "three",
    "four",
    "five",
    "six",
    "seven",
    "eight",
    "nine",
    "ten",
    "twenty",
    "thirty",
    "forty",
    "fifty",
    "couple",
    "dozen",
)  # not "pair": "a pair of gore riders" is one pair of boots
_COUNT_SKIP = (
    "eth",
    "ethereal",
    "perfect",
    "flawless",
    "full",
    "more",
    "extra",
    "x",
    "of",
    "the",
    "each",
    "every",
    "new",
    "fresh",
)
_AMOUNT = r"(\d+(?:[.,]\d+)?)\s*(k|m|mil|mill|million|thousand|grand)?\b"
_COMMA = r"(?<!\d),|,(?!\d{3}(?!\d))"  # a comma that splits a request (not one inside "1,000,000")
_UNITS = r"(?:k|m|mil|mill|million|millions|thousand|grand)"
# a number written in groups of three digits, one style of separator throughout (see plain_numbers)
_GROUPED = re.compile(
    r"(?<![\d.,'\u2019_])[1-9]\d{0,2}(?:"
    r"(?:,\d{3})+"
    r"|(?:['\u2019]\d{3})+"
    r"|(?:\.\d{3}){2,}"
    rf"|\.\d{{3}}(?!\.?\d|\s*{_UNITS}\b)"
    r"|(?:[ \u00a0\u2009\u202f]\d{3})*[ \u00a0\u2009\u202f]000"
    r")(?!\d)"
)
_WORD_AMOUNT = re.compile(
    r"\b(half\s+an?|quarter\s+of\s+an?|a\s+quarter|an?|one|two|three|four|five|six|seven|eight|nine|ten"
    r"|twenty|thirty|forty|fifty|hundred|(?:one|two|three|four|five|six|seven|eight|nine)\s+hundred"
    rf")\s+(?={_UNITS}\b)"
)
_WORD_VALUE = {
    "a": 1,
    "an": 1,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "twenty": 20,
    "thirty": 30,
    "forty": 40,
    "fifty": 50,
    "hundred": 100,
}


_ROLL_GROUP = re.compile(r"\d+(?:\s*/\s*\d+)+")


def without_rolls(text: str) -> str:
    """The text without its slash-joined numbers ("a 20/20 torch", "3 5/5 facets"): they are an item's rolls, never
    how many to make. Only for reading a count; every other reading takes the request as it was written."""
    return _ROLL_GROUP.sub(" ", text)


# "level 30", "ilvl: 6", "item level 8", "tier 3": a label and the number that belongs to it, with only spaces or
# one of ":=-" between them. `max` is set for "max level 2 sojs": that level has its value, the number is another's
_NUM_WORD = r"(?:one|two|three|four|five|six|seven|eight|nine)"
_LABELLED = re.compile(
    r"\b(?P<max>(?:max(?:ed|imum)?|top|full|highest)[\s-]+)?(?:(?:item|character)[\s-]+)?"
    r"(?:level|lvl|lv|ilvl|clvl|tier)[^\S\n]*[:=-]?[^\S\n]*"
    r"(?:\d+\b(?!\s*/\s*\d)|(?:(?:twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety)"
    rf"(?:[ -]{_NUM_WORD})?|{_NUM_WORD}|ten)\b)",
    re.I,
)


def _label_parts(text: str) -> list[tuple[str, bool]]:
    """The text cut at its labelled numbers: (part, the part is a label with its number)."""
    out, at = [], 0
    for m in _LABELLED.finditer(text):
        if not m["max"]:
            out += [(text[at : m.start()], False), (m[0], True)]
            at = m.end()
    return out + [(text[at:], False)]


def _only_labelled(n: int, request: str) -> bool:
    """The number is in the request, and only as a level's or a tier's ("a level 30 stone of jordan")."""
    rest = tokens(" ".join(p for p, label in _label_parts(request) if not label))
    return count_said_exact(n, tokens(request)) and not (
        count_said_exact(n, rest) or f"{n}x" in rest or f"x{n}" in rest
    )


def plain_numbers(text: str) -> str:
    """The text with every number written in groups of three digits as its bare digits: "1,000,000", "1'000'000",
    "1.000.000" and "1 000 000" are all "1000000", whatever follows them. One ".ddd" group before a unit is a
    decimal and stays ("1.250m"). Groups set apart by spaces are one number only when the last one is "000":
    "2 500 gold" is left as it is on purpose, because terse requests write two numbers side by side ("lvl 90 200
    vit")."""
    return _GROUPED.sub(lambda m: re.sub(r"\D", "", m.group(0)), text)


def number_words(text: str) -> str:
    """ "ten million" -> "10 million", "half a mil" -> "0.5 mil", "a million" -> "1 million": amounts written in
    words, as digits (only before a word for thousands or millions), and grouped numbers as bare digits
    (plain_numbers)."""

    def digits(m):
        ws = m.group(1).split()
        if ws[0] == "half":
            return "0.5 "
        if "quarter" in ws:
            return "0.25 "
        if len(ws) == 2 and ws[1] == "hundred":
            return f"{_WORD_VALUE[ws[0]] * 100} "
        return f"{_WORD_VALUE[ws[0]]} "

    return _WORD_AMOUNT.sub(digits, plain_numbers(text).lower()).replace(
        "millions", "million"
    )


WAYPOINT_WORDS = ("waypoint", "waypoints", "wp", "wps")


# a min-max is asked for by name, or as the whole gear made perfect
_MINMAX = re.compile(
    r"\bmin\s*-?\s*max\w*|\b(?:gear|items?|equipment|everything|stuff|kit|loadout|build|all|bis)\b"
    r"|\boptimi[sz]e\w*|\bperfect\w*|\bbest\b|\bupgrade\w*"
)


def quests_named(text: str, as_quest: bool = False) -> list[tuple[int, int]]:
    """The quests `text` names by name or nickname, whole words ("den of evil", "radaments", "anya"),
    as (act 1-5, quest 1-6). A nickname that is an item's name too ("chaos") counts when `text` is a quest's
    name already (`as_quest`) or talks of quests ("do chaos on hell"), not in "give me a chaos"."""
    toks = fold(text).split()
    quest_talk = as_quest or _any(
        toks, QUEST_TALK + FINISH_WORDS + DIFF_WORDS + ("do", "kill", "run")
    )
    hits = []
    for key, phrases in QUEST_WORDS.items():
        for ph in phrases:
            if ph in QUEST_ITEM_NICKNAMES and not quest_talk:
                continue
            ws = ph.split()
            if any(
                all(toks[i + j] in (w, w + "s") for j, w in enumerate(ws))
                for i in range(len(toks) - len(ws) + 1)
            ):
                hits.append(key)
                break
    return hits


def acts_said(raw: str) -> set:
    """Every act the request names ("act 1 and act 2", "a3")."""
    found = {
        int(m) if m.isdigit() else ("i", "ii", "iii", "iv", "v").index(m) + 1
        for m in re.findall(
            r"\bacts?\s*([1-5]|iv|v|i{1,3})\b|\ba([1-5])\b", raw.lower()
        )
        for m in m
        if m
    }
    # "acts 1 2 and 3", "act 1 and 2", "acts 1-3": a list or a range after the word, when quests follow it
    for m in re.finditer(
        r"\bacts?\s+([1-5](?:\s*(?:,|and|&|\+|-|to|through)?\s*[1-5]\b)+)(?=\s*(?:$|quests?\b|on\b|in\b"
        r"|for\b|done\b|complete|finished|normal\b|norm\b|nm\b|nightmare\b|hell\b|[.,!?]))",
        raw.lower(),
    ):
        nums = [int(x) for x in re.findall(r"[1-5]", m.group(1))]
        found |= (
            set(range(nums[0], nums[1] + 1))
            if len(nums) == 2 and re.search(r"-|to|through", m.group(1))
            else set(nums)
        )
    return found


def act_said(raw: str) -> int | None:
    """ "act 2", "act ii", "a2": the one act the request names."""
    found = {
        int(m) if m.isdigit() else ("i", "ii", "iii", "iv", "v").index(m) + 1
        for m in re.findall(r"\bact\s*([1-5]|iv|v|i{1,3})\b|\ba([1-5])\b", raw.lower())
        for m in m
        if m
    }
    return found.pop() if len(found) == 1 else None


def diff_said(toks: list[str]) -> str | None:
    """The one difficulty the request names ("nm" is nightmare), else None."""
    found = {
        "nightmare" if t == "nm" else "normal" if t == "norm" else t
        for t in toks
        if t in ("normal", "norm", "nightmare", "nm", "hell")
    }
    return found.pop() if len(found) == 1 else None


_SOCK = r"(?:os|soc|sox|socks?|sockets?|socketed)"
# "max sockets", "fully socketed", "as many sockets as it can have": the most the item can have
MAX_SOCK = re.compile(
    rf"\b(?:max(?:ed|imum)?|most|full|fully|all)\s+(?:(?:out|number|amount|possible|the|open|of)\s+)*{_SOCK}\b"
    rf"|\b{_SOCK}\s+max(?:ed)?\b|\bas\s+many\s+{_SOCK}\b|\bmax\s*os\b"
)
SOCK_COUNT = re.compile(rf"\b[0-6]\s*{_SOCK}\b")
# what a player says about an item beside its name: these words are not part of the name
_ITEM_MODS = re.compile(
    rf"\b(?:max(?:ed|imum)?|perfect(?:ly)?|best|highest|godly)\s+(?:roll(?:s|ed)?|stats?)\b"
    rf"|\b(?:max(?:ed|imum)?|most|full|fully)\s+{_SOCK}\b|\b[0-6]\s*{_SOCK}\b"
    rf"|\b{_SOCK}\s+max(?:ed)?\b"
)
_EDGE_WORDS = ("with", "and", "a", "an", "the", "that", "has", "having", "plus")


def bare_item(text: str) -> str:
    """An item's name without what the player said about it ("max roll max sockets trang armor" -> "trang
    armor", "shako with perfect rolls" -> "shako"); `text` itself when nothing of a name would be left."""
    ws = _ITEM_MODS.sub(" ", text.lower()).split()
    while ws and ws[0] in ("with", "and", "plus"):
        ws.pop(0)
    while ws and ws[-1] in _EDGE_WORDS:
        ws.pop()
    out = " ".join(ws)
    return out if out and out != " ".join(text.lower().split()) else text


_LEAD = re.compile(
    r"^(?:(?:hey|hi|yo|ok|okay|please|pls|plz)[,\s]+)*"
    r"(?:(?:can|could|may|would|will)\s+(?:i|you|u|we)\s+(?:please\s+|pls\s+)?(?:get|have|give|make|spawn|add|hook)"
    r"(?:\s+(?:me|him|her|us))?(?:\s+up\s+with)?"
    r"|i\s+(?:want|need|would\s+like|wanna\s+(?:get|have)|could\s+use)|i'?d\s+like|gimme|gib|give\s+(?:me|him|her|us)"
    r"|get\s+(?:me|him|her|us)|make\s+(?:me|him|her|us)|spawn(?:\s+(?:me|him|her|us))?|drop\s+(?:me|him|her|us)"
    r"|hook\s+(?:me|him|her|us)\s+up\s+with|lemme\s+(?:get|have)|let\s+me\s+(?:get|have)|need|want|add|create)\s+",
    re.I,
)
_MERC_LEAD = re.compile(
    r"^(?:(?:my|the|his|her)\s+)?(?:merc|mercenary|hireling)\s+(?:needs?|wants?|gets?|should\s+"
    r"(?:have|get|wear|use))\s+",
    re.I,
)
_TAIL = re.compile(
    r"(?:[\s,]+(?:please|pls|plz|thanks|thx|ty|now|asap|too|as\s+well))+[\s.!?]*$|[\s.!?]+$",
    re.I,
)
_PLACE_TAIL = re.compile(
    r"\s+(?:in|into|to|for)\s+(?:my|the|his|her)\s+(?:shared\s+)?(?:stash|cube|inventory|inv|bag"
    r"|merc|mercenary|hireling)\s*$",
    re.I,
)
_LOW_ROLL = re.compile(
    r"\b(?:low(?:est)?|worst|bad|trash|garbage|terrible|min(?:imum)?)(?:\s+possible)?"
    r"(?:\s+roll(?:s|ed)?)?\b|\bpoorly\s+rolled\b",
    re.I,
)
_GOOD_ROLL = re.compile(
    r"\b(?:perfect(?:ly)?|godly|gg|bis|best(?:\s+possible)?|max(?:ed)?)\s+(?:roll(?:s|ed)?\s+)?(?=\S)"
    r"(?!(?:amethyst|topaz|sapphire|emerald|ruby|rubies|diamond|skull|gem)s?\b)",
    re.I,
)
_REMOVE = re.compile(
    r"^(?:please\s+|pls\s+|can\s+you\s+|could\s+you\s+)?(?:delete|remove|destroy|trash|get\s+rid\s+of"
    r"|throw\s+away|toss\s+out)\s+(?:my|the|that|this|his|her|a|an)?\s*(.+)$",
    re.I,
)


def plain_requests(request: str, cat: Catalog | None = None) -> list[list[dict]]:
    """The request read without the model, as the one plain thing it may be: an item's name with a count
    ("20 full rejuvs", "i want hoto", "ik armor pls", "make me a grief pb"), or an item to delete ("delete the
    anni"). The engine tries these when the model's reading gives no step; whether the name is an item, or the
    character has it, is the resolver's to say. "high runes: ber, jah, cham, zod": also what follows the
    colon of a heading. With `cat`, "ethereal" in a table name spelled in full is the name's."""
    request = normalize_apostrophes(request)
    out = _plain(request, cat)
    head = re.match(r"^\s*[\w' -]{1,30}:\s*(\S.*)$", request)
    return out + (_plain(head.group(1), cat) if head else [])


def _eth_in_name(words: list[str], cat: Catalog | None, names=None) -> set[int]:
    """Where in `words` an eth/ethereal belongs to a table name spelled in full there (one of `names`, when
    given): the first word of "ethereal edge"."""
    if cat is None:
        return set()
    free = cat.outside_names(" ".join(words), names).split()
    if len(free) != len(words):
        return set()
    return {
        k
        for k, w in enumerate(words)
        if w.lower() in ("eth", "ethereal") and free[k] != w
    }


def _plain(request: str, cat: Catalog | None = None) -> list[list[dict]]:
    text = _TAIL.sub("", request.strip())
    m = _REMOVE.match(text)
    if m:
        return [[{"do": "remove", "item": m.group(1).strip()}]]
    cs = CUSTOM_STATS.search(text.lower())
    if cs:  # "a torch with 20 all res": the item; the resolver reads its stats from the request
        text = text[: cs.start()].strip()
    ring = EACH_RING.search(text.lower())
    if (
        ring
    ):  # "put a soj on each ring finger": ground() makes it one for each ring slot
        name = re.sub(
            r"^(?:(?:please|pls)\s+)?(?:put|wear|equip|stick|slap|throw|give\s+me|i\s+want|i\s+need)\s+",
            "",
            text[: ring.start()].strip(),
            flags=re.I,
        )
        ws = [
            w
            for w in bare_item(name).split()
            if w.lower() not in ("a", "an", "the", "one", "two", "2")
        ]
        return [[{"do": "equip", "item": " ".join(ws)}]] if ws and len(ws) <= 5 else []
    merc = _MERC_LEAD.match(text)
    text = _MERC_LEAD.sub("", text) if merc else _LEAD.sub("", text)
    text = _TAIL.sub("", _PLACE_TAIL.sub("", text))
    cmd: dict = {"do": "give"}
    text = bare_item(
        without_rolls(text)
    )  # first: "max socket thresher" is about sockets, not rolls
    low = _LOW_ROLL.search(text)
    if low:  # "worst possible soj", "low roll shako"
        cmd["rolls"] = "low"
        text = (text[: low.start()] + " " + text[low.end() :]).strip()
    ws = _GOOD_ROLL.sub(" ", text).split()
    if (
        len(ws) > 1
        and ws[-1].lower() in ("eth", "ethereal")
        and len(ws) - 1 not in _eth_in_name(ws, cat)
    ):  # "4os archon plate eth"
        ws.pop()
        cmd["ethereal"] = True
    while len(ws) > 1 and (
        ws[0].isdigit()
        or ws[0].lower()
        in ("a", "an", "the", "some", "one", "eth", "ethereal", "new", "another")
        + _COUNT_WORDS
    ):
        if 0 in _eth_in_name(ws, cat):
            break  # the unique Ethereal Edge, not an ethereal edge
        w = ws.pop(0).lower()
        if w.isdigit() and 1 <= int(w) <= GIVE_MAX:
            cmd["count"] = int(w)
        elif w in _COUNT_WORDS:  # "two 4os monarchs"
            cmd["count"] = NUMBER_WORDS[w]
        elif w in ("eth", "ethereal"):
            cmd["ethereal"] = True
    if not ws or len(ws) > 6 or all(w.lower() in STAT_NOUNS or w.isdigit() for w in ws):
        return []
    cmd["item"] = " ".join(ws)
    return [[cmd]]


def _nearest(cmds: list[dict], raw: str, at: int) -> list[dict]:
    """The one command whose item is written closest to position `at` of the request."""
    if len(cmds) < 2:
        return cmds

    def far(c):
        i = raw.find(str(c.get("item", "")).lower())
        return abs(i - at) if i >= 0 else len(raw)

    return [min(cmds, key=far)]


WHERE_WORDS = {
    "inventory": ("inventory", "inv", "bag", "bags", "backpack"),
    "stash": ("stash",),
    "cube": ("cube",),
    "shared stash": ("shared",),
}


def amount(text: str) -> int | None:
    """The first amount in the request: "1m" 1000000, "2.5 million" 2500000, "300k" 300000, "990000"."""
    a = amounts(text)
    return a[0] if a else None


def amounts(text: str) -> list[int]:
    """Every amount in the request, in its order."""
    mult = {
        "k": 1e3,
        "thousand": 1e3,
        "grand": 1e3,
        "m": 1e6,
        "mil": 1e6,
        "mill": 1e6,
        "million": 1e6,
    }
    return [
        int(float(n.replace(",", ".")) * mult.get(u or "", 1))
        for n, u in re.findall(_AMOUNT, number_words(text))
    ]


def _clause_text(request: str) -> str:
    """The request as `places` reads it: lower-cased, single spaces, no "please" at the end."""
    return _TAIL.sub("", " ".join(normalize_apostrophes(request).lower().split()))


def move_request(request: str) -> tuple[str, str] | None:
    """(the item, the place) when the request moves an item the character has: "unequip my helm" and "take off
    my boots" (to the inventory), "move my amulet to my stash", "stash my torch", "put the shako in my stash in
    the cube" (the shako), "take the shako out of my stash" (to the inventory). None for a new item ("put a shako
    in my stash") and for wearing one ("put my shako on")."""
    text = _clause_text(request)
    if off := read_take_off(text):
        x, where = off
    elif outs := read_take_outs(text):
        x, where = outs[0].item, outs[0].dest
    elif mv := read_move(text, owned=True):
        x, where = mv.item, mv.dest  # the resolver reads the source, for the copy there
    elif stashes := read_stashes(text):
        x, where = stashes[0].item, stashes[0].dest
    else:
        return None
    x = x.strip()
    return (x, where) if names_items(x) else None


def name_tokens(toks: list[str]) -> list[str]:
    """The request's words and those its short names stand for ("ptopaz" is perfect topaz, "amys" amethyst):
    a name the model wrote out in full is still the player's."""
    out = list(toks)
    for t in toks:
        for cand in (t, _singular(t)):
            for w in fold(ALIASES.get(cand) or NAME_WORDS.get(cand) or "").split():
                if w not in out:
                    out.append(w)
    return out


def count_said(n: int, toks: list[str]) -> bool:
    """The count the model wrote is the player's: the number itself, or a word for some ("a few bers")."""
    return (
        str(n) in toks
        or any(NUMBER_WORDS.get(t) == n for t in toks)
        or any(re.fullmatch(rf"{n}x|x{n}", t) for t in toks)
        or _any(
            toks,
            (
                "few",
                "some",
                "several",
                "bunch",
                "stack",
                "lots",
                "many",
                "handful",
                "both",
            ),
        )
    )


def _attr_said(field: str, toks: list[str]) -> bool:
    """The request names the attribute: one of its short forms, or its name a letter or two off ("strenth")."""
    return _any(toks, _FIELD_WORDS[field]) or any(
        len(t) >= 5 and difflib.SequenceMatcher(None, t, field).ratio() >= 0.8
        for t in toks
    )


def count_before(item: str, request: str) -> int | None:
    """ "3 perfect skulls" for the item "skulls": the number written before the item's words; "dusk shroud x2":
    or the times written after them. The number of a level or a tier is stepped over ("3 level 5 monarchs")."""
    ws = fold(without_rolls(item)).split()
    rs: list[str] = []
    labelled: set[int] = set()  # where in rs a label and its number stand
    for part, label in _label_parts(request):
        words = fold(without_rolls(part)).split()
        if label:
            labelled.update(range(len(rs), len(rs) + len(words)))
        rs += words
    one = [_singular(w) for w in ws]
    for i in range(
        len(rs) - len(ws) + 1
    ):  # "50 ber runes" for the item "ber rune": a plural is the same words
        if (
            rs[i : i + len(ws)] == ws
            or [_singular(w) for w in rs[i : i + len(ws)]] == one
        ):
            after = rs[i + len(ws) : i + len(ws) + 2]
            m = re.fullmatch(r"x(\d{1,4})|(\d{1,4})x", after[0]) if after else None
            if (
                not m
                and len(after) == 2
                and after[0] in ("x", "times")
                and after[1].isdigit()
            ):
                m = re.fullmatch(r"(\d{1,4})()", after[1])
            if m and 2 <= int(m.group(1) or m.group(2)) <= GIVE_MAX:
                return int(m.group(1) or m.group(2))
            j = i - 1
            while j >= 0 and (
                j in labelled
                or rs[j] in _COUNT_SKIP
                or re.fullmatch(rf"\d{_SOCK}", rs[j])
            ):  # "two 4os monarchs"
                j -= 1
            if j >= 0 and rs[j].isdigit() and 2 <= int(rs[j]) <= GIVE_MAX:
                return int(rs[j])
            if j >= 0 and rs[j] in _COUNT_WORDS:
                return NUMBER_WORDS[rs[j]]
            m = (
                re.fullmatch(r"x(\d{1,4})|(\d{1,4})x", rs[j]) if j >= 0 else None
            )  # "2x ber"
            if m and 2 <= int(m.group(1) or m.group(2)) <= GIVE_MAX:
                return int(m.group(1) or m.group(2))
            return None
    return None


_TWO = re.compile(
    r"(?<!\ba )\b(?:2|two|both|dual|twin)\s+(?!sockets?\b|os\b|sox\b|soc\b|open\b|levels?\b|points?\b"
    r"|hand(?:ed)?\b)((?:(?!with\b)[\w']+\s+){0,3}?[\w']+s)\b"
)


def _two_said(item: str, raw: str, cat: Catalog | None) -> bool:
    """The request asks for two of the item it equips ("2 sojs", "my barb with two grandfathers"), and does not
    count what goes in it ("a shako with 2 perfect topazes", "... and put 2 bers in it")."""
    own = {_singular(w) for w in fold(item).split()} - {"of", "the"}
    mine = cat.find(item).entry if cat else None
    for m in _TWO.finditer(raw):
        ws = fold(m.group(1)).split()
        found = [cat.find(" ".join(ws[i:])) for i in range(len(ws))] if cat else []
        es = [f.entry for f in found if f.ok and f.how != "close"]
        if mine and mine in es:
            return True
        if any(
            e.kind == "item" and (e.code in cat.t.gems or cat.t.is_type(e.code, "jewl"))
            for e in es
        ):
            continue
        # after "with" the count is of the item only when the words name it
        clause = re.split(r"[;.!?]", raw[: m.start()])[-1]
        if not re.search(r"\bwith\b", clause) or own & {_singular(w) for w in ws}:
            return True
    return False


def points_said(raw: str) -> dict:
    """ "10 skill points", "set unspent stat points to 50": the points to spend the request gives a number.
    Not "20 skill points in whirlwind": those are spent on a skill."""
    out = {}
    for f, w in (("skill_points", "skill"), ("stat_points", "(?:stat|attribute)")):
        m = re.search(
            rf"(\d+)\s+(?:(?:more|extra|additional|free|unspent|unused|spare)\s+)*{w}\s*(?:points?|pts)\b"
            rf"(?!\s+(?:in|into|on)\b)",
            raw,
        ) or re.search(rf"\b{w}\s*(?:points?|pts)\s+(?:to|at|of|=|:)?\s*(\d+)", raw)
        if m:
            out[f] = int(m.group(1))
    return out


def stats_said(raw: str) -> dict:
    """The number the request gives each attribute it names ("500 str", "vitality by 100"), where it gives
    exactly one."""
    out = {}
    for f, words in _FIELD_WORDS.items():
        w = "|".join(words)
        nums = set(
            re.findall(
                rf"(\d+)\s*(?:(?:more|extra)\s+|(?:points?|pts)\s+(?:of|in|into|to)\s+|in\s+|into\s+"
                rf"|to\s+|of\s+)?(?:{w})\b",
                raw,
            )
        )
        nums |= set(re.findall(rf"\b(?:{w})\s*(?:to|at|by|of|=|:)?\s*(\d+)", raw))
        if len(nums) == 1:
            out[f] = int(nums.pop())
    return out


def diffs_said(toks: list[str]) -> list[str]:
    """The difficulties the request names, in the game's order."""
    found = {
        "nightmare" if t == "nm" else "normal" if t == "norm" else t
        for t in toks
        if t in ("normal", "norm", "nightmare", "nm", "hell")
    }
    return [d for d in ("normal", "nightmare", "hell") if d in found]


def classes_said(toks: list[str]) -> list[str]:
    return [cls for cls, words in CLASS_WORDS.items() if any(t in words for t in toks)]


def tokens(text: str) -> list[str]:
    """The request's words, a possessive also as its plain word ("sorc's" -> "sorcs" and "sorc"). A contraction
    is one word ("don't" -> "dont")."""
    norm = normalize_apostrophes(text)
    plain = re.sub(r"(?i)(?<=\w)'s\b|(?<=s)'(?!\w)", "", norm)
    out = []
    for t in fold(plain + " " + norm).split():
        if t not in out:
            out.append(t)
    return out


def _word_in(w: str, toks: list[str]) -> bool:
    """A word of a value the model wrote is in the request: the same word, one starting the other
    ("phasing" for Phasinghydravid, "griffs" for griffon), or a close spelling ("shaco")."""
    for t in toks:
        if (
            t == w
            or (len(t) >= 3 and w.startswith(t))
            or (len(w) >= 3 and t.startswith(w))
        ):
            return True
        if len(w) >= 4 and difflib.SequenceMatcher(None, t, w).ratio() >= 0.8:
            return True
    return False


def said(value: str, toks: list[str]) -> bool:
    """Every word of `value` (but small filler words) comes from the request."""
    ws = [w for w in fold(value).split() if w not in ("a", "an", "the", "of", "s")]
    return bool(ws) and all(_word_in(w, toks) for w in ws)


def _any(toks: list[str], words) -> bool:
    return any(t in words for t in toks)


def _named_characters(
    toks: list[str], chars: list[dict], ctoks: list[str] | None = None
) -> list[str]:
    """The characters the request names: by name (or its start, 4 letters at least) or by a class word that
    only one of them has. `ctoks`: the words a class is read from, when those are not all of `toks`."""
    ctoks = toks if ctoks is None else ctoks
    out = []
    for c in chars:
        n = fold(c["name"])
        if any(
            t == n or t == n + "s" or (len(t) >= 4 and n.startswith(t)) for t in toks
        ):
            out.append(c["name"])
    for cls, words in CLASS_WORDS.items():
        if any(t in words for t in ctoks):
            of = [c["name"] for c in chars if c.get("class") == cls]
            if len(of) == 1 and of[0] not in out:
                out.append(of[0])
    return out


def _item_word_only(
    cmd: dict, who: str, toks: list[str], chars: list[dict], ctoks: list[str]
) -> bool:
    """True when the request names `who` only by the start of the name, and that word is part of the item this
    command makes ("dream in a bone visage" is not for Bonelord). `ctoks`: see _named_characters."""
    ch = next((c for c in chars if c["name"] == who), {})
    n = fold(who)
    if any(t in (n, n + "s") for t in toks) or any(
        t in CLASS_WORDS.get(ch.get("class"), ()) for t in ctoks
    ):
        return False
    part = [t for t in toks if len(t) >= 4 and n.startswith(t)]
    own = set(fold(f"{cmd.get('item', '')} {cmd.get('base', '')}").split())
    return bool(part) and all(t in own for t in part)


def _owner_off(x: str, chars: list[dict]) -> tuple[str, str | None]:
    """("torch", the sorceress) for "sorc's torch": an item's text without the character it is said to be of."""
    x = normalize_apostrophes(x)
    m = _OWNER.match(x.strip())
    owner = re.sub(r"(?i)'s?$", "", m.group(1)) if m else ""
    who = _named_characters([fold(owner)], chars) if m else []
    return (m.group(2).strip(), who[0]) if len(who) == 1 else (x, None)


def _char_one(
    value: str, toks: list[str], chars: list[dict], ctoks: list[str]
) -> str | None:
    """The one character `value` stands for (its name, a word for its class, the class's start) when the
    request names that character, by name or class."""
    v = fold(value)
    cands = [
        c["name"]
        for c in chars
        if fold(c["name"]) == v
        or v in CLASS_WORDS.get(c.get("class"), ())
        or (len(v) >= 3 and fold(str(c.get("class", ""))).startswith(v))
    ]
    return (
        cands[0]
        if len(cands) == 1 and cands[0] in _named_characters(toks, chars, ctoks)
        else None
    )


# "a sorc torch", "a paladin hellfire torch": the class word right before "torch" is the class of the Hellfire
# Torch (its +3 to one class's skills), not the character who gets it ("give my sorc a torch" is still the
# sorceress's). Not after "my"/"his"/"her" or with "'s" ("my sorc's torch" is one the sorceress has).
_CLASS_WORD_RE = "|".join(
    sorted(
        {re.escape(w) for ws in CLASS_WORDS.values() for w in ws if " " not in w},
        key=len,
        reverse=True,
    )
)
_TORCH_CLASS = re.compile(
    rf"(?<!\bmy )(?<!\bhis )(?<!\bher )(?<!\bour )\b({_CLASS_WORD_RE})\s+(?=(?:hellfire\s+)?torch(?:es)?\b)",
    re.I,
)
TORCH_ITEM = re.compile(r"\b(?:hellfire|torch(?:es)?)\b", re.I)


def torch_class(request: str) -> tuple[str | None, str]:
    """(the class a "<class> torch" in the request names, the request without that word); (None, request)
    when it names none."""
    m = _TORCH_CLASS.search(request)
    if not m:
        return None, request
    w = m.group(1).lower()
    cls = next(c for c, ws in CLASS_WORDS.items() if w in ws)
    return cls, request[: m.start()] + request[m.end() :]


def _gold_pairs(raw: str, chars: list[dict]) -> list[tuple[str, int]]:
    """(character, amount) for a request that gives each character it names an amount of its own, the name
    first ("my sorc 2m and my barb 1m") or the amount first ("2m for my sorc, 1m for my barb"). `raw` has been
    through number_words. An amount is a word of its own, without the period that ends a sentence."""
    ws = re.findall(r"\d+(?:[.,]\d+)?\w*|[\w'.]+", normalize_apostrophes(raw))

    def read(order):
        got, cur = {}, None
        for w in order:
            who = _named_characters(tokens(w), chars)
            amt = amounts(w) if re.fullmatch(rf"\d+(?:[.,]\d+)?{_UNITS}?", w) else []
            if len(who) == 1:
                cur = who[0]
            elif amt and (amt[0] >= 1000) and cur and cur not in got:
                got[cur] = amt[0]
        return got

    fwd, rev = read(ws), read(ws[::-1])
    named = _named_characters(tokens(raw), chars)
    for got in (fwd, rev):
        if len(got) >= 2 and len(got) == len(named):
            return [(n, got[n]) for n in named]
    return []


def _joined_characters(raw: str, chars: list[dict]) -> list[str]:
    """The characters a request names side by side ("whirly and bonelord", "my barb, my necro and my sorc"), two
    at least; else []."""
    ws = re.findall(r"[\w']+|[,&+/]", normalize_apostrophes(raw).lower())
    at = [
        (i, hit[0])
        for i, w in enumerate(ws)
        if len(hit := _named_characters(tokens(w), chars)) == 1
    ]
    best: list[str] = []
    run: list[tuple[int, str]] = []
    for i, n in at + [(len(ws) + 9, "")]:
        between = ws[run[-1][0] + 1 : i] if run else []
        if (
            run
            and n
            and between
            and all(
                w
                in ("and", "my", "the", "n", "plus", "also", "both", ",", "&", "+", "/")
                for w in between
            )
            and any(w in ("and", "n", "plus", ",", "&", "+", "/") for w in between)
        ):
            run.append((i, n))
            continue
        names = list(dict.fromkeys(x[1] for x in run))
        if len(names) > len(best):
            best = names
        run = [(i, n)]
    return best if len(best) >= 2 else []


def _place_free(item: str, place: str, words: list[str]) -> bool:
    """The request has a word for `place` that is not a word of the item's own name ("a horadric cube in the
    cube" has, "horadric cube" has not)."""
    pw = WHERE_WORDS.get(place, ())
    return sum(1 for w in words if w in pw) > sum(
        1 for w in fold(str(item)).split() if w in pw
    )


_PART_FILL = (
    "possible",
    "like",
    "just",
    "some",
    "maybe",
    "about",
    "around",
    "so",
    "um",
    "uh",
    "ok",
    "okay",
    "hey",
    "hi",
    "yo",
    "now",
    "really",
    "actually",
    "lol",
    "thx",
    "thanks",
    "kill",
    "do",
    "finish",
    "beat",
    "clear",
    "quest",
    "that",
    "this",
    "there",
    "if",
    "its",
    "it's",
    "can",
    "could",
    "would",
    "will",
    "may",
    "i",
    "you",
    "u",
    "we",
    "my",
    "the",
    "get",
    "have",
    "be",
    "is",
    "to",
    "at",
    "on",
    "for",
    "please",
    "pls",
    "plz",
    "want",
    "need",
    "like",
    "id",
    "set",
    "make",
    "give",
    "put",
    "me",
    "him",
    "her",
    "it",
    "them",
    "with",
    "a",
    "an",
    "too",
    "up",
    "done",
    "unlocked",
    "active",
    "activated",
    "completed",
    "complete",
    "finished",
    "of",
    "in",
    "s",
    "difficulty",
    "difficulties",
)
_P_LEVEL = re.compile(
    r"\b(?:level|lvl|lv)\s*:?\s*(\d{1,2})\b|\b(\d{1,2})\s*(?:level|lvl)\b"
)
_P_WPS = re.compile(
    r"\b(?:all|every)\s+(?:of\s+)?(?:the\s+|my\s+)?(?:(?:normal|norm|nightmare|nm|hell)\s+)?(?:wps?|waypoints?)\b"
)
_P_QUESTS = re.compile(
    r"\b(?:all|every)\s+(?:of\s+)?(?:the\s+|my\s+)?(?:(?:normal|norm|nightmare|nm|hell)\s+)?quests?\b"
)
_P_GOLD = re.compile(rf"\b{_AMOUNT}\s*(?:in\s+|of\s+)?(?:gold|gp)\b")


def simple_parts(request: str, chars: list[dict]) -> list[dict]:
    """The request read without the model, when every part of it is one plain thing: a level ("lvl 95"), every
    waypoint or quest ("all wps", "all hell quests"), an amount of gold. For a request the model answered with a
    question though each part is something the app does. Empty when any part is something else."""
    raw = number_words(_TAIL.sub("", request.lower()))
    if _any(tokens(raw), QUESTION_WORDS):
        return []
    out: list[dict] = []
    for part in re.split(
        rf"{_COMMA}|;|\band\b|\bn\b|&|\+|\bplus\b|\bthen\b|\balso\b", raw
    ):
        if not part.strip():
            continue
        ptoks = tokens(part)
        d = (
            diff_said(ptoks) or diff_said(tokens(raw)) or "all"
        )  # one difficulty said once is for every part
        cmd = None
        for rx, make in (
            (
                _P_LEVEL,
                lambda m: {"do": "level", "level": int(m.group(1) or m.group(2))},
            ),
            (_P_WPS, lambda m: {"do": "waypoints", "difficulty": d, "on": True}),
            (_P_QUESTS, lambda m: {"do": "quests", "difficulty": d, "done": True}),
            (_P_GOLD, lambda m: {"do": "gold", "gold": amount(m.group(0))}),
        ):
            m = rx.search(part)
            if m:
                cmd, rest = make(m), part[: m.start()] + " " + part[m.end() :]
                break
        qn = quests_named(part) if cmd is None else []
        if len(qn) == 1:  # "kill baal for me on hell"
            every = re.search(
                r"\b(?:all|every|each)\s+(?:the\s+)?(?:difficult\w*|diffs?)\b", raw
            )  # "on all difficulties"
            cmd, rest = (
                {
                    "do": "quests",
                    "difficulty": "all"
                    if every
                    else diff_said(ptoks) or diff_said(tokens(raw)) or "normal",
                    "done": UNDO.search(part) is None,
                    "quest": QUEST_NAMES[qn[0][0] - 1][qn[0][1] - 1],
                },
                "",
            )
        if (
            cmd is None
        ):  # an item by its name: the engine keeps it only when the tables know it
            lead = part.split()
            while lead and (
                fold(lead[0]) in _PART_FILL or _named_characters([fold(lead[0])], chars)
            ):
                lead.pop(0)  # "so um can whirly have a grief in a phase blade"
            alts = plain_requests(" ".join(lead)) if lead else []
            if not alts or alts[0][0].get("do") != "give":
                return []
            cmd, rest = alts[0][0], ""
        if cmd["do"] == "level" and not 1 <= cmd["level"] <= 99:
            return []
        if [
            w
            for w in fold(rest).split()
            if w not in _PART_FILL
            and w not in DIFF_WORDS
            and not _named_characters([w], chars)
        ]:
            return []
        out.append(cmd)
    return out


def _char_ok(value: str, toks: list[str], chars: list[dict], ctoks: list[str]) -> bool:
    """The request names the character `value`: by name in `toks`, or by a class word in `ctoks`."""
    v = fold(value)
    q = re.sub(r"^(?:my|the|our) ", "", v)
    by_class = not any(fold(c["name"]).startswith(q) for c in chars) and any(
        q in words or (len(q) >= 3 and fold(cls).startswith(q))
        for cls, words in CLASS_WORDS.items()
    )
    if said(value, ctoks if by_class else toks):
        return True
    for c in chars:  # "Bonelord" for "my necro": the request names its class
        if fold(c["name"]) == v and any(
            t in CLASS_WORDS.get(c.get("class"), ()) for t in ctoks
        ):
            return True
    return any(
        v in words and any(t in words for t in ctoks) for words in CLASS_WORDS.values()
    )


_FIELD_WORDS = {
    "strength": ("str", "strength", "strenght"),
    "dexterity": ("dex", "dexterity"),
    "vitality": ("vit", "vitality", "vita"),
    "energy": ("ene", "eng", "energy", "nrg"),
}


# "put everything into vitality", "dump the rest in str", "all my stat points into energy"
_ALL_INTO = re.compile(
    r"\b(?:all|everything|every\s+(?:stat\s+)?point|(?:the\s+)?rest|remaining|leftover|what(?:ever)?"
    r"(?:'s|\s+is)\s+left)\b(?:\s+(?:of\s+)?(?:my\s+|the\s+|his\s+|her\s+)?(?:stat\s+|attribute\s+"
    r"|unspent\s+|free\s+|remaining\s+|other\s+)*(?:points?|pts)?)?\s+(?:goes\s+|go\s+)?(?:in|into|to|on)\s+"
    r"(?:my\s+|his\s+|her\s+)?(?P<a>[a-z]+)\b"
)


_ALL_STATS = re.compile(
    r"\b(?:all|every|each)\s+(?:of\s+)?(?:my\s+|the\s+|his\s+|her\s+)?(?:stats?|attributes?|attribs?)"
    r"\s+(?:to|at|=|:)?\s*(\d{1,4})\b(?!\s*(?:more|extra|points?))"
)


def rest_into(raw: str) -> str | None:
    """The attribute a request puts every stat point still to spend into, or None."""
    m = _ALL_INTO.search(raw)
    if not m:
        return None
    return next(
        (
            f
            for f, ws in _FIELD_WORDS.items()
            if m.group("a") in ws or m.group("a") == "life" and f == "vitality"
        ),
        None,
    )


def _lowered_fields(raw: str) -> set:
    """The attributes named in the request's lowering clauses ("lower dex by 5 and add 10 str" -> dexterity)."""
    out = set()
    for clause in re.split(r"\band\b|,|;|\bthen\b|\balso\b", raw):
        ws = tokens(clause)
        if _any(ws, LOWER_WORDS) or re.search(r"(?:^|\s)-\s*\d", clause):
            out |= {k for k, words in _FIELD_WORDS.items() if _any(ws, words)}
    return out


def _respec_what(toks: list[str]) -> str | None:
    """ "reset my skills" -> skills, "respec my stats" -> stats, "full respec" -> both; None when the request
    is not a respec ("reset my quests" is the quests command)."""
    if (
        _any(toks, STAT_WORDS)
        and _any(toks, ("base", "starting", "default", "original"))
        and len(toks) <= 5
        and not _any(
            toks, ("what", "whats", "how", "show", "tell", "list", "see", "are", "is")
        )
    ):
        return "stats"  # "base stats please": the attributes back to where the class starts
    if not _any(toks, RESPEC_WORDS):
        return None
    sk, st = _any(toks, SKILL_WORDS), _any(toks, STAT_WORDS)
    if (
        sk
        and st
        or not (sk or st)
        and _any(toks, ("respec", "respecs", "respecced", "respeccing"))
    ):
        return "both"
    return "skills" if sk else "stats" if st else None


# "put a ber in my shako", "socket 2 jahs into Wolfy's armor": X goes in the sockets of an item the character has
FILL_RE = re.compile(
    r"\b(?:put|insert|socket|stick|slap|throw|place|add)\s+(?P<x>.+?)\s+(?:in|into|inside)\s+"
    rf"(?P<own>my|his|her|their|its|the|{_POSS_OWNER})\s+(?P<y>.+)",
    re.I,
)
_FILL_END = re.compile(r"\s*(?:\b(?:and|then|for|on|please|pls|plz)\b|[,.;!?]).*$")
_ARTICLES = ("a", "an", "the", "one", "some", "my")


def _fill_names(text: str) -> list[str]:
    """ "a ber and 2 jahs" -> ["ber", "jahs", "jahs"]: one name per socket."""
    out = []
    text = re.sub(
        r"\s+(?:from|out of)\s+.*$", "", text.strip(), flags=re.I
    )  # "the ber from my stash"
    for part in re.split(r"\s*(?:,|\band\b|&|\+)\s*", text):
        ws = part.split()
        n = 1
        while ws and (ws[0].lower() in _ARTICLES or ws[0].isdigit()):
            w = ws.pop(0)
            if w.isdigit():
                n = max(1, min(int(w), 6))
        if ws:
            out += [" ".join(ws)] * n
    return out[:6]


def fill_request(request: str) -> tuple[str, list[str]] | None:
    """(the item, the names that go in its sockets) when the request puts something IN an item of the
    character's ("put a ber in my shako"); None when the place is a container ("put a ber in my stash") or
    the thing put in is sockets ("put 2 sockets in my shako")."""
    m = FILL_RE.search(normalize_apostrophes(request))
    if not m:
        return None
    y = _FILL_END.sub("", m.group("y")).strip()
    x = m.group("x")
    ytoks = tokens(y)
    if (
        not y
        or any(_any(ytoks, w) for w in WHERE_WORDS.values())
        or _any(ytoks, ("inv", "inventory", "bag", "belt"))
    ):
        return None
    if _any(
        ytoks,
        (
            "hand",
            "hands",
            "head",
            "finger",
            "fingers",
            "neck",
            "feet",
            "foot",
            "waist",
            "offhand",
            "mainhand",
            "slot",
            "slots",
        ),
    ):
        return None  # "put the oculus in my sorc's hand" is wearing it
    if re.search(
        r"\b(?:os|soc|sox|sockets?|holes?|points?|pts|skills?|stats?|gold)\b", x, re.I
    ):
        return None
    names = _fill_names(x)
    return (y, names) if names else None


# the words that make a model's "forge" or "copy" stand (else it is a give of the item it names)
_FORGE_SAID = re.compile(r"\b(?:magic|blue|rare|yellow)\b")
_COPY_SAID = re.compile(
    r"\b(?:cop(?:y|ies|ied)|duplicat\w*|dup(?:e|es|ed|ing)?|clone\w*|dupli)\b"
)


_LEVEL_TALK = ("level", "lvl", "lv", "levels", "lvls", "exp", "xp", "experience")


_STASH_WORDS = ("stash", "bank", "shared")


def _adds_to(raw: str, gold: bool, stash: bool | None = None) -> bool:
    """Whether the request's part about gold (gold=True) or about skills says to add to what is there: an add
    word, a "+" or points put in, and no "set" or "to <number>" (a new total) beside it. `stash` True or False:
    only the gold parts that name the stash, or only the ones that do not."""
    for part in re.split(rf"{_COMMA}|;|\band\b|\bthen\b|\balso\b", raw):
        toks = tokens(part)
        if _any(toks, GOLD_TALK) != gold or (not gold and _any(toks, _LEVEL_TALK)):
            continue
        if stash is not None and _any(toks, _STASH_WORDS) != stash:
            continue
        # "add 10 str and give me 20 blizzard": the add is the attribute's ("energy shield" is a skill)
        if not gold and (
            _any(toks, ("stat", "stats", "attribute", "attributes"))
            or (
                any(_any(toks, w) for w in _FIELD_WORDS.values())
                and "shield" not in toks
            )
        ):
            continue
        if "set" in toks or re.search(r"\bto\s+\d", part):
            continue
        if _any(toks, ADD_WORDS) or "+" in part or POINTS_INTO.search(part):
            return True
    return False


def _lowers_from(raw: str, gold: bool, stash: bool | None = None) -> bool:
    """Whether the request's part about gold (gold=True) or about skills says to take an amount off what is
    there: a lowering word ("take 3 out of blizzard", "remove 1m gold") or a "-N", and no "set" or "to <number>"
    (a new total) beside it. "spend" is left out: spending points is putting them in. `stash` as for _adds_to."""
    for part in re.split(rf"{_COMMA}|;|\band\b|\bthen\b|\balso\b", raw):
        toks = tokens(part)
        if _any(toks, GOLD_TALK) != gold or (not gold and _any(toks, _LEVEL_TALK)):
            continue
        if stash is not None and _any(toks, _STASH_WORDS) != stash:
            continue
        if not gold and (
            _any(toks, ("stat", "stats", "attribute", "attributes"))
            or (
                any(_any(toks, w) for w in _FIELD_WORDS.values())
                and "shield" not in toks
            )
        ):
            continue
        if (
            "set" in toks
            or (re.search(r"\bto\s+\d", part) and not re.search(r"\bby\s+\d", part))
            or POINTS_INTO.search(part)
            or _respec_what(toks)
        ):
            continue  # "drop 5 into blizzard" puts points in
        if _any(toks, LOWER_WORDS) or re.search(r"(?:^|\s)-\s*\d", part):
            return True
    return False


def _clause_mode(part: str) -> str | None:
    """What one clause of a request says its number is: "lower" (a lowering word or a "-N", read as
    _lowers_from reads it), "total" ("max", "maxed", "set", "= N", "to <number>"), "add" (an add word, a "+"
    or points put in), else None."""
    toks = tokens(part)
    to_n = re.search(r"\bto\s+\d", part) is not None
    if not (
        "set" in toks
        or (to_n and not re.search(r"\bby\s+\d", part))
        or POINTS_INTO.search(part)
        or _respec_what(toks)
    ) and (_any(toks, LOWER_WORDS) or re.search(r"(?:^|\s)-\s*\d", part)):
        return "lower"
    if _any(toks, ("max", "maxed", "set")) or to_n or re.search(r"=\s*\d", part):
        return "total"
    if _any(toks, ADD_WORDS) or "+" in part or POINTS_INTO.search(part):
        return "add"
    return None


def _has_run(ws: list[str], run: list[str]) -> bool:
    return bool(run) and any(
        ws[i : i + len(run)] == run for i in range(len(ws) - len(run) + 1)
    )


def _skill_forms(name: str) -> list[list[str]]:
    """The ways a request writes a skill: its words ("frozen orb"), its words as one ("frozenorb"), a nickname
    ("fo"). A short name the model wrote as it is ("bo") is its own words."""
    ws = fold(name).split()
    return [ws, ["".join(ws)], *[fold(n).split() for n in skill_nicknames(name)]]


def _modes_by_clause(raw: str, forms: list[list[list[str]]]) -> list[str] | None:
    """ "max blizzard, 1 point in teleport": the mode ("total", "add" or "lower") of each of a command's skills,
    trees or attributes (`forms`: the ways the request may write each one), read in the clause that names it. A
    clause that says none takes the mode of the nearest one before it that says one ("max smite and holy
    shield"), else of the one after it. None, to read the request as a whole as before: it says no total, or
    no add and no lowering, it puts the rest of the points somewhere, or a name is in no clause or in clauses
    that say different things."""
    if rest_into(raw):
        return None
    parts = [
        p
        for p in re.split(rf"{_COMMA}|;|\band\b|\bthen\b|\balso\b", raw)
        if p and p.strip()
    ]
    own = [_clause_mode(p) for p in parts]
    if "total" not in own or not ("add" in own or "lower" in own):
        return None
    mode = [
        m
        or next((own[j] for j in range(i - 1, -1, -1) if own[j]), None)
        or next((own[j] for j in range(i + 1, len(own)) if own[j]), None)
        for i, m in enumerate(own)
    ]
    words = [fold(p).split() for p in parts]
    out = []
    for fs in forms:
        ms = {mode[i] for i, ws in enumerate(words) if any(_has_run(ws, f) for f in fs)}
        if len(ms) != 1:
            return None
        out.append(ms.pop())
    return out


# the note of a new character whose name is in the folder already: the request is asked back (engine._read)
NAME_TAKEN = "new_character: the name is taken"
_NEW_NAMED = re.compile(
    r"\b(?:new|create|make|roll|start)\b.*?\b(?:called|named)\s+([A-Za-z][\w-]{1,15})\b",
    re.I,
)
_LEVEL_NUM = re.compile(
    r"\b(?:level|lvl|lv)\s*(?:to\s+|of\s+|at\s+|=\s*|:\s*)?(\d{1,2})\b|\b(\d{1,2})\s*(?:level|lvl|lv)\b"
    r"|\bto\s+(?:level\s+|lvl\s+)?(\d{1,2})\b(?!\s*(?:points?|pts|stat|skill|str|dex|vit|ene|k\b|m\b))"
)


def level_said(raw: str) -> int | None:
    """The one level number the request writes: "level 99", "lvl 95", "bonelord to 88", else None (none, or
    more than one)."""
    found = {
        int(next(g for g in m.groups() if g))
        for m in _LEVEL_NUM.finditer(number_words(raw))
    }
    found = {n for n in found if 1 <= n <= 99}
    return found.pop() if len(found) == 1 else None


def count_said_exact(n, toks: list[str]) -> bool:
    """The number itself is in the request, in digits or a word."""
    return n is not None and (
        str(n) in toks or any(NUMBER_WORDS.get(t) == n for t in toks)
    )


_TREE_AFTER = (
    "skill",
    "skills",
    "tree",
    "trees",
    "tab",
    "tabs",
    "spell",
    "spells",
    "page",
    "abilities",
)
_TREE_BEFORE = ("all", "every", "each", "whole", "entire", "full")


def tree_said(name: str, raw: str) -> bool:
    """The request names `name` as a skill tree: a tree word after it ("cold tree", "lightning skills") or an
    "all" before it ("all lightning", "every fire skill")."""
    ws = [w for w in fold(name).split() if w not in TREE_FILLER]
    rs = fold(raw).split()
    for i in range(len(rs) - len(ws) + 1):
        if ws and rs[i : i + len(ws)] == ws:
            if any(w in _TREE_AFTER for w in rs[i + len(ws) : i + len(ws) + 2]) or any(
                w in _TREE_BEFORE for w in rs[max(0, i - 3) : i]
            ):
                return True
    return False


def _points_said(n, raw: str) -> bool:
    """The request gives skill points: the number itself, "max" for 20, "a point" for 1."""
    toks = tokens(number_words(raw))
    return (
        count_said_exact(n, toks)
        or (
            n == 20 and re.search(r"\bmax\w*|\bfull\b|\bcap(?:ped)?\b", raw) is not None
        )
        or (n == 1 and re.search(r"\b(?:a|one)\s+(?:point|pt)\b", raw) is not None)
    )


def _occurs(item: str, request: str) -> int:
    """How many times the request writes an item's words (a plural is the same words)."""
    ws, rs = (
        [_singular(w) for w in fold(item).split()],
        [_singular(w) for w in fold(request).split()],
    )
    return sum(
        1 for i in range(len(rs) - len(ws) + 1) if ws and rs[i : i + len(ws)] == ws
    )


def _repeats_once(commands: list[dict], request: str) -> list[dict]:
    """A new item the model wrote word for word again ("3 of each key" as the same give three times, "the full
    trang set" six times) is one command; the copies stay only as often as the request names the item."""
    out: list[dict] = []
    for c in commands:
        if (
            isinstance(c, dict)
            and c.get("do") in ("give", "equip")
            and c in out
            and out.count(c) >= max(1, _occurs(str(c.get("item", "")), request))
        ):
            continue
        out.append(c)
    return out


def _eth_name(
    cmd: dict, names: list[str], folded: str, alone: bool, notes: list[str]
) -> None:
    """The item of a table name that has eth/ethereal in it ("ethereal edge"), when the request spells one of
    `names`: whole again where the model split it (item "edge", ethereal), and ethereal only by a word beside
    the name ("eth ethereal edge"). Another item's "eth" is not this one's: `alone` says there is no other."""
    one = _singular(fold(cmd["item"]))
    for name in names:
        n = _singular(fold(name))
        rest = re.sub(r"^eth(?:ereal)? ", "", n)
        if rest == n or one not in (n, rest):
            continue
        if one == rest:
            if not cmd.get("ethereal"):
                continue
            notes.append(f"{cmd['do']}: item {cmd['item']!r} -> {name!r} (its name)")
            cmd["item"] = name
        if cmd["do"] in ("give", "equip"):
            if re.search(rf" eth(?:ereal)? {re.escape(n)}", folded):
                cmd["ethereal"] = True
            elif cmd.get("ethereal") and not alone:
                notes.append(f"{cmd['do']}: dropped ethereal (the item's name has it)")
                del cmd["ethereal"]
        return


def ground(
    request: str,
    commands: list[dict],
    chars: list[dict],
    cat: Catalog | None = None,
) -> tuple[list[dict], list[str]]:
    """(commands with every unsaid field dropped, notes on what was dropped or added). With `cat`, a word inside
    a table name the request spells in full ("minion skull", "vidala's barb") is the name's: it says nothing of
    the mercenary, a character's class, a corruption or ethereal."""
    request = normalize_apostrophes(request)
    torch_cls, request = torch_class(
        request
    )  # "a sorc torch": the item's class, not who gets it
    toks = tokens(request)
    # the request outside the table names it spells, for those four readings only
    free = cat.outside_names(request) if cat else request
    ctoks = tokens(free)
    names = cat.names_in(request) if cat else []
    count_toks = tokens(without_rolls(request))  # "a 20/20 torch" says no count
    itoks = name_tokens(toks)
    raw = request.lower()
    folded = f" {fold(request)} "
    notes: list[str] = []
    out: list[dict] = []
    taken: dict[
        str, tuple[str, str]
    ] = {}  # the name question of a new character -> (its name, its class)
    add_said = (
        _any(toks, ADD_WORDS) or "+" in raw or POINTS_INTO.search(raw) is not None
    )
    points, attrs = points_said(raw), stats_said(raw)
    words_on = fold(request).split()
    equip_said = (
        EQUIP_RE.search(raw) is not None
        or EACH_RING.search(raw) is not None
        or any(
            a == "on" and (f in MERC_WORDS or _named_characters([b], chars))
            for a, b, f in zip(words_on, words_on[1:], fold(free).split()[1:])
        )
        or re.search(
            r"\b(?:in|on)\s+(?:my|his|her|the|\w+s)\s+(?:[\w']+\s+)?(?:hands?|head|fingers?|neck|feet|offhand"
            r"|mainhand)\b",
            raw,
        )
        is not None
        or SWAP_SET.search(raw) is not None
    )
    merc_said = _any(ctoks, MERC_WORDS) or (
        "act" in toks and any(t in ("guy", "girl", "dude") for t in toks)
    )
    respec = _respec_what(toks)
    lower_said = (
        _any(toks, LOWER_WORDS) or re.search(r"(?:^|\s)-\s*\d", raw) is not None
    ) and not respec
    if (
        lower_said
        and re.search(r"\bto\s+\d", raw)
        and not re.search(r"\bby\s+\d|\d+\s+(?:off|from)\b", raw)
    ):
        lower_said = False  # "lower vit to 200" is a new total: resolve gives back what comes off
    commands = _repeats_once(commands, request)
    tree_made: list[
        dict
    ] = []  # skills commands made from a skill the model wrote as a tree
    emptied: list[
        dict
    ] = []  # skills commands whose every skill the request does not name
    # "give me 5m gold and 1m more in the stash": the model wrote both amounts, each is read in its own clauses
    # ("max gold" and "remove all my gold" are rewritten after the loop, as before)
    gold_both = (
        _any(toks, _STASH_WORDS)
        and not GOLD_MOST.search(raw)
        and not _GOLD_NONE.search(raw)
        and all(
            any(
                isinstance(c, dict) and c.get("do") == "gold" and k in c
                for c in commands
            )
            for k in ("gold", "stash_gold")
        )
    )
    for cmd in commands:
        cmd = dict(cmd)
        more: list[dict] = []  # the commands this one is split into, after it
        do = cmd.get("do")
        who_k = {"character": cmd["character"]} if cmd.get("character") else {}
        if do == "forge" and not _FORGE_SAID.search(raw):
            # no magic or rare word: the model's forge of a named item ("give me a shako") is that item
            cmd = {
                "do": "give",
                "item": str(cmd.get("base") or "")[:60] or "?",
                **who_k,
            }
            do = "give"
            notes.append("forge -> give (no magic or rare in the request)")
        if do == "copy" and not _COPY_SAID.search(raw):
            cmd = {"do": "give", "item": cmd["item"], **who_k}
            do = "give"
            notes.append("copy -> give (no copy word in the request)")
        if (
            do == "copy"
            and cmd.get("count", 1) > 1
            and not count_said(cmd["count"], count_toks)
        ):
            notes.append(
                f"copy: dropped count={cmd.pop('count')!r} (that number is not in the request)"
            )
        if do == "new_character" and not classes_said(toks):
            # the grammar makes the model name a class; one the player did not is a guess ("make me a spirit
            # monarch" is not a necromancer called Spirit Monarch)
            cmd = {
                "do": "ask",
                "question": f"Which class should the new character be? ({', '.join(CLASS_WORDS)})",
            }
            notes.append("new_character: no class in the request")
        if cmd.get("do") == "new_character" and (
            not CREATE.search(raw) or _MADE.search(raw)
        ):
            # "necro: level 90, 2m gold": no word makes a new character, and the folder has one of that class
            cs1 = classes_said(toks)
            of = [
                c["name"] for c in chars if len(cs1) == 1 and c.get("class") == cs1[0]
            ]
            if len(of) == 1:
                notes.append(
                    f"new_character -> {of[0]} (nothing in the request makes a new character)"
                )
                if "level" in cmd:
                    out.append(
                        {"do": "level", "level": cmd["level"], "character": of[0]}
                    )
                continue
        if cmd.get("do") == "new_character" and any(
            fold(c["name"]) == fold(str(cmd.get("name", ""))) for c in chars
        ):
            # "another sorc" named after the one there is: a save is never written over
            name_cls = (str(cmd.get("name", "")), str(cmd.get("class") or ""))
            cmd = {
                "do": "ask",
                "question": f"What should the new {cmd.get('class') or 'character'} be called? "
                f"There already is a {cmd.get('name')}.",
            }
            taken[cmd["question"]] = name_cls
            notes.append(NAME_TAKEN)
        if cmd.get("do") in ("ask", "new_character"):
            out.append(cmd)
            continue
        if do == "respec" and not respec:
            qn = quests_named(request)
            if len(qn) == 1 and not _any(toks, SKILL_WORDS + STAT_WORDS):
                # "reset larzuk on all difficulties": the one quest the request names, not a respec
                a, q = qn[0]
                d = (
                    "all"
                    if _any(toks, ALL_WORDS) or "difficulties" in toks
                    else diff_said(toks) or "normal"
                )
                out.append(
                    {
                        "do": "quests",
                        "difficulty": d,
                        "done": UNDO.search(raw) is None,
                        "quest": QUEST_NAMES[a - 1][q - 1],
                        **(
                            {"character": cmd["character"]}
                            if "character" in cmd
                            and _char_ok(str(cmd["character"]), toks, chars, ctoks)
                            else {}
                        ),
                    }
                )
                notes.append("respec -> the quest the request names")
                continue
            m = re.search(
                r"\b(?:all|every|each)\s+(?:of\s+)?(?:my\s+|the\s+)?skills?\s+(?:to|at|=)?\s*(\d{1,2})\b",
                raw,
            )
            if m:  # "set every skill to 0": what was asked, not the respec that gives the same points back
                cmd = {
                    "do": "skills",
                    "all_to": int(m.group(1)),
                    **({"character": cmd["character"]} if "character" in cmd else {}),
                }
                notes.append(
                    f"respec -> every skill to {cmd['all_to']} (the request's words)"
                )
                out.append(cmd)
                continue
            if len(commands) > 1:
                notes.append("respec: dropped (the request asks for none)")
                continue

        if do == "unlock" and not re.search(
            r"\b(?:unlock\w*|open\w*|access|reach)\b", raw
        ):
            qn = quests_named(request)
            if (
                len(qn) == 1
            ):  # "lam esen hell": the one quest the request names, not a difficulty opened
                a, q = qn[0]
                qw = {w for ph in QUEST_WORDS[qn[0]] for w in ph.split()}
                who = str(cmd.get("character", ""))
                d = (
                    "all"
                    if _any(toks, ALL_WORDS) or "difficulties" in toks
                    else diff_said(toks) or "normal"
                )
                out.append(
                    {
                        "do": "quests",
                        "difficulty": d,
                        "done": UNDO.search(raw) is None,
                        "quest": QUEST_NAMES[a - 1][q - 1],
                        **(
                            {"character": who}
                            if who
                            and _char_ok(who, toks, chars, ctoks)
                            and not set(fold(who).split()) <= qw
                            else {}
                        ),
                    }
                )
                notes.append("unlock -> the quest the request names")
                continue

        def drop(k, why):
            if k in cmd:
                notes.append(f"{do}: dropped {k}={cmd[k]!r} ({why})")
                del cmd[k]

        if (
            do == "skills"
            and "all_to" in cmd
            and not cmd.get("skills")
            and not re.search(r"skil|spell|abilit|tree", raw)
            and _any(toks, ("wp", "wps", "waypoint", "waypoints"))
            and not any(
                isinstance(c, dict) and c.get("do") == "waypoints" for c in commands
            )
        ):
            cmd = {
                "do": "waypoints",
                "difficulty": diff_said(toks) or "all",
                "on": True,
                **({"character": cmd["character"]} if "character" in cmd else {}),
            }
            do = "waypoints"  # "level 99, max gold, all wps" read as every skill to 20
            notes.append(
                "skills all -> waypoints (the request has waypoints and no skills)"
            )
        if (
            do == "skills"
            and cmd.get("skills")
            and all(
                isinstance(s, dict)
                and fold(str(s.get("skill", "")))
                in ("skill", "skills", "skill point", "skill points", "point", "points")
                for s in cmd["skills"]
            )
            and re.search(r"\bskill\s*(?:points?|pts)\b", raw)
            and not re.search(r"\b(?:every|each|all)\b", raw)
        ):
            notes.append("skills: dropped (skill points are not a skill)")
            continue
        if do == "waypoints" and fold(str(cmd.get("waypoint", ""))) in (
            "all",
            "every",
            "everything",
            "each",
            "all of them",
            "all waypoints",
            "all wps",
            "every waypoint",
        ):
            del cmd[
                "waypoint"
            ]  # "all waypoints in nightmare" written as a waypoint called "all"
        if (
            do == "unlock"
            and cmd.get("difficulty") == "all"
            and re.search(
                r"\b(?:leave|not|except|without|skip|skipping|but)\s+(?:for\s+)?hell\b|\bhell\s+alone\b",
                raw,
            )
        ):
            cmd["difficulty"] = (
                "hell"  # normal and nightmare finished = hell open, hell itself not played
            )
            notes.append("unlock: hell (the request leaves hell itself alone)")
        if do == "merc" and not merc_said and len(commands) > 1:
            notes.append("merc: dropped (no mercenary in the request)")
            continue
        if (
            do == "unlock"
            and re.search(r"\b(?:re-?lock|lock|close|seal)\b", raw)
            and not re.search(r"\b(?:unlock\w*|open\w*)\b", raw)
        ):
            out.append(
                {
                    "do": "ask",
                    "question": "I can unlock a difficulty, but I cannot lock one again.",
                }
            )
            notes.append(
                "unlock -> a question (the request locks, which the app cannot do)"
            )
            continue
        lv = (
            level_said(raw)
            if do == "level" and not count_said_exact(cmd.get("level"), toks)
            else None
        )
        if lv is not None and lv != cmd.get("level"):
            # "bonelord to 88" written as level 8: the level number the request writes
            notes.append(f"level: {cmd.get('level')} -> {lv} (the request's number)")
            cmd["level"] = lv
        if (
            do == "level"
            and len(commands) > 1
            and str(cmd.get("level")) not in toks
            and not re.search(r"\b(?:levels?|lvl?|lv)\b|\b(?:lvl?|lv|level)\d", raw)
        ):
            notes.append(
                "level: dropped (no level in the request)"
            )  # "max out frozen orb" is not level 99
            continue
        if "character" in cmd and not _char_ok(
            str(cmd["character"]), toks, chars, ctoks
        ):
            one = _char_one(str(cmd["character"]), toks, chars, ctoks)
            if one:  # "barb" written for Whirly, whom the request names
                notes.append(f"{do}: character {cmd['character']!r} -> {one}")
                cmd["character"] = one
            else:
                drop("character", "not in the request")
        if do in ("remove", "edit", "corrupt", "copy") and "item" in cmd:
            # "shako in my stash": the resolver reads the place in the request itself. Before the check below, as
            # the model may write "from my stash" for the request's "in my stash"
            item, place = split_source(str(cmd["item"]))
            if place:
                notes.append(f"{do}: item {cmd['item']!r} -> {item!r}")
                cmd["item"] = item
        for k in ("item", "base"):
            if k in cmd and not said(str(cmd[k]), itoks):
                # "giant thresher" written for "thresher": the words of it the player did write, if they
                # stand together in the request
                kept = " ".join(w for w in str(cmd[k]).split() if said(w, itoks))
                if kept and f" {fold(kept)} " in folded:
                    notes.append(
                        f"{do}: {k} {cmd[k]!r} -> {kept!r} (the player's words)"
                    )
                    cmd[k] = kept
                    continue
                if k == "item" or do == "forge":  # a forge's base is its item
                    cmd = {
                        "do": "ask",
                        "question": f'Which item do you mean? I read "{cmd[k]}", which is '
                        "not in your message.",
                    }
                    notes.append(f"{do}: item not in the request")
                    break
                drop(k, "not in the request")
        if cmd.get("do") == "ask":
            out.append(cmd)
            continue
        if (
            "base" in cmd
            and "item" in cmd
            and set(fold(cmd["base"]).split()) <= set(fold(cmd["item"]).split())
        ):
            drop("base", "the item's own name again")
        if (
            "item" in cmd
        ):  # "6 ohm runes", "eth insight", "a shako": count and ethereal belong in their fields
            words = bare_item(without_rolls(cmd["item"])).split() or cmd["item"].split()
            while len(words) > 1 and (
                words[0].isdigit()
                or words[0].lower() in ("eth", "ethereal", "a", "an", "the")
            ):
                if words[0].lower() == "eth" and words[1].lower() in ("rune", "runes"):
                    break  # the Eth Rune, not an ethereal rune
                if 0 in _eth_in_name(words, cat, names):
                    break  # the unique Ethereal Edge, not an ethereal edge
                w = words.pop(0)
                if (
                    w.isdigit()
                    and do == "give"
                    and "count" not in cmd
                    and 1 <= int(w) <= GIVE_MAX
                ):
                    cmd["count"] = int(w)
                elif w.lower() in ("eth", "ethereal"):
                    cmd["ethereal"] = True
            mid = [
                k
                for k, w in enumerate(words)
                if 0 < k < len(words) - 1
                and w.lower() in ("eth", "ethereal")
                and k not in _eth_in_name(words, cat, names)
            ]
            if (
                mid and do in ("give", "equip") and "base" not in cmd
            ):  # "insight eth thresher": an ethereal base
                words.pop(mid[0])
                cmd["ethereal"] = True
            if " ".join(words) != cmd["item"]:
                notes.append(f"{do}: item {cmd['item']!r} -> {' '.join(words)!r}")
                cmd["item"] = " ".join(words)
            _eth_name(cmd, names, folded, len(commands) == 1, notes)
        if (
            "base" in cmd
        ):  # "infinity in an eth thresher": the base is the thresher, ethereal is its own field
            words = bare_item(cmd["base"]).split()
            while len(words) > 1 and (
                words[0].isdigit()
                or words[0].lower() in ("eth", "ethereal", "a", "an", "the")
            ):
                if words.pop(0).lower() in ("eth", "ethereal"):
                    cmd["ethereal"] = True
            if " ".join(words) != cmd["base"]:
                notes.append(f"{do}: base {cmd['base']!r} -> {' '.join(words)!r}")
                cmd["base"] = " ".join(words)
        if do == "give" and "item" in cmd:
            if (
                "count" in cmd
                and cmd["count"] > 1
                and not count_said(cmd["count"], count_toks)
            ):
                drop("count", "that number is not in the request")
            elif cmd.get("count", 1) > 1 and _only_labelled(cmd["count"], request):
                drop("count", "that number is a level or a tier, not how many")
            n = count_before(cmd["item"], request)
            if n and cmd.get("count", 1) != n and "count" not in cmd:
                cmd["count"] = n
                notes.append(f"give: count {n} from the request")
        corrupt_said = _any(ctoks, CORRUPT_WORDS)
        if "item" in cmd and fold(_singular(fold(cmd["item"]))) in (
            "wss",
            "worldstone shard",
        ):
            corrupt_said = False  # the shard asked for as an item
        if do in ("give", "equip"):
            # "slam my shako" answered as a new item: the verb is about one the character has
            if re.search(r"\b(slam|corrupt)\s+(?!me\b)", raw) and not _any(
                toks,
                (
                    "give",
                    "gimme",
                    "make",
                    "new",
                    "another",
                    "spawn",
                    "create",
                    "need",
                    "want",
                ),
            ):
                cmd = {
                    "do": "corrupt",
                    "item": cmd["item"],
                    **{k: cmd[k] for k in ("character",) if k in cmd},
                    **({"outcome": cmd["corrupt"]} if cmd.get("corrupt") else {}),
                }
                do = "corrupt"
                notes.append(
                    "give/equip -> corrupt (the request slams an item the character has)"
                )
            elif "corrupt" in cmd and not corrupt_said:
                drop("corrupt", "no corruption in the request")
            elif corrupt_said and "corrupt" not in cmd:
                cmd["corrupt"] = "random"
                notes.append(f"{do}: corrupt from the request")
        for k in (
            "corrupt",
            "outcome",
        ):  # the corruption named must be the player's words
            if (
                k in cmd
                and fold(cmd[k]) not in ("random", "any")
                and not said(str(cmd[k]), toks)
            ):
                notes.append(f"{do}: {k}={cmd[k]!r} is not in the request")
                if k == "outcome":
                    del cmd[k]
                else:
                    cmd[k] = "random"
        if "rolls" in cmd and not _any(toks, ROLL_WORDS.get(cmd["rolls"], ())):
            drop("rolls", "the request does not say how it should roll")
        if do == "edit":
            keep = [s for s in cmd.get("set", []) if said(s["stat"], toks)]
            if len(keep) != len(cmd.get("set", [])):
                notes.append("edit: dropped stats not in the request")
                cmd["set"] = keep
            if not keep:
                cmd.pop("set", None)
            if cmd.get("ethereal") is False and not any(
                t.startswith("eth") for t in ctoks
            ):
                drop("ethereal", "no 'eth' in the request")
            if "fill" in cmd:
                fl = [n for f in cmd["fill"] for n in _fill_names(f) if said(n, toks)]
                if fl != cmd["fill"]:
                    notes.append(f"edit: fill {cmd['fill']!r} -> {fl!r}")
                if fl:
                    cmd["fill"] = fl
                else:
                    del cmd["fill"]
            m = re.search(rf"\b([0-6])\s*{_SOCK}\b", raw)
            if m and "sockets" not in cmd and "fill" not in cmd:
                cmd["sockets"] = int(m.group(1))
                notes.append("edit: sockets from the request")
        if (
            do in ("give", "equip")
            and "sockets" not in cmd
            and "corrupt" not in cmd
            and not corrupt_said
            and len(re.findall(rf"\b[0-6]\s*{_SOCK}\b", raw))
            > sum(1 for c in commands if isinstance(c, dict) and "sockets" in c)
        ):
            # "a monarch with 4 sockets": the count the request says, when the model left it out
            m = re.search(rf"\b([0-6])\s*{_SOCK}\b", raw)
            if m:
                cmd["sockets"] = int(m.group(1))
                notes.append(f"{do}: sockets from the request")
        if do == "stats":
            every = _any(
                toks, STAT_WORDS + ("everything",)
            )  # "50 to all my stats": the model's four stand
            m = _ALL_STATS.search(raw)
            if (
                m
                and int(m.group(1)) <= 1023
                and not any(_attr_said(f, toks) for f in _FIELD_WORDS)
                and not any(f in cmd for f in _FIELD_WORDS)
            ):
                # "all stats to 500" written as 500 stat points: each attribute at that number
                cmd.pop("stat_points", None)
                cmd.update({f: int(m.group(1)) for f in _FIELD_WORDS})
                notes.append(
                    f"stats: every attribute {m.group(1)} (the request says all stats)"
                )
            for f in _FIELD_WORDS:
                if f in cmd and not every and not _attr_said(f, toks):
                    drop(f, "that attribute is not in the request")
                elif (
                    f in cmd and f in attrs and attrs[f] != cmd[f] and attrs[f] <= 1023
                ):
                    notes.append(
                        f"stats: {f} {cmd[f]} -> {attrs[f]} (the request's number)"
                    )
                    cmd[f] = attrs[f]
            for f, other in (
                ("skill_points", "stat_points"),
                ("stat_points", "skill_points"),
            ):
                if (
                    f in cmd and f not in points
                ):  # "10 skill points" written as stat points, or not asked for
                    v = cmd.pop(f)
                    if other in points and other not in cmd:
                        cmd[other] = points[other]
                    notes.append(
                        f"stats: dropped {f}={v} (the request has no number for it)"
                    )
            for f, v in points.items():
                if v <= (255 if f == "skill_points" else 1023) and cmd.get(f) != v:
                    cmd[f] = v
                    notes.append(f"stats: {f} {v} from the request")
            if cmd.get("lower") is False:
                del cmd["lower"]
            had = [
                k
                for k in cmd
                if k in _FIELD_WORDS or k in ("stat_points", "skill_points")
            ]
            if (
                not had
                and len(commands) > 1
                and not any(_attr_said(f, toks) for f in _FIELD_WORDS)
            ):
                notes.append("stats: dropped (the request names no attribute)")
                continue
            fs = [f for f in _FIELD_WORDS if f in cmd]
            modes = (
                _modes_by_clause(raw, [[[w] for w in _FIELD_WORDS[f]] for f in fs])
                if fs and "stat_points" not in cmd and "skill_points" not in cmd
                else None
            )
            if modes:
                # "set str to 156, put 50 points into vit": each attribute is a total, an add or a lowering as
                # its own clause says, one command for each (a total has no add and no lower)
                groups: dict[str, list] = {}
                for f, m in zip(fs, modes):
                    groups.setdefault(m, []).append(f)
                base = {
                    k: v
                    for k, v in cmd.items()
                    if k not in fs and k not in ("add", "lower")
                }
                out += [
                    {
                        **base,
                        **{f: cmd[f] for f in gf},
                        **({m: True} if m != "total" else {}),
                    }
                    for m, gf in groups.items()
                ]
                notes.append(
                    f"stats: {', '.join(groups)} as each attribute's own clause says"
                )
                continue
        if (
            do == "stats"
            and lower_said
            and _any(toks, ADD_WORDS)
            and not cmd.get("lower")
        ):
            # "lower dex by 5 and add 10 str": the attributes a lowering clause names come off, the rest are added
            down = _lowered_fields(raw)
            part = {k: cmd.pop(k) for k in list(cmd) if k in down}
            if part and len(cmd) > 1 + ("character" in cmd) + ("add" in cmd):
                lo = {
                    "do": "stats",
                    **({"character": cmd["character"]} if "character" in cmd else {}),
                    **part,
                    "lower": True,
                }
                cmd["add"] = True
                out.append(lo)
                notes.append("stats: split into a lowering and an add")
                out.append(cmd)
                continue
            cmd.update(part)
        if do == "stats" and lower_said:
            # "lower vit by 50": the values are what comes off, never an add
            if not cmd.get("lower"):
                cmd["lower"] = True
                notes.append("stats: lower from the request")
            cmd.pop("add", None)
        elif cmd.get("lower") and do not in ("skills", "gold"):
            drop("lower", "no lowering by an amount in the request")
        if (
            do == "stats"
            and not cmd.get("add")
            and not cmd.get("lower")
            and (add_said or "by" in toks)
        ):
            cmd["add"] = True
            notes.append("stats: add from the request")
        stash = None  # gold: read only in the parts that name the stash (True), or only in the others (False)
        if do == "gold" and gold_both and ("gold" in cmd or "stash_gold" in cmd):
            # "give me 5m gold and 1m more in the stash": the stash's amount in the parts that name the stash, the
            # character's in the other gold parts, each command (one for each, if the two read differently)
            # from its own
            def gmode(st):
                return (
                    "lower"
                    if _lowers_from(raw, True, st)
                    else "add"
                    if _adds_to(raw, True, st)
                    else "total"
                )

            if "gold" in cmd and "stash_gold" in cmd and gmode(False) != gmode(True):
                m = gmode(True)
                more.append(
                    {
                        **{
                            k: v
                            for k, v in cmd.items()
                            if k not in ("gold", "add", "lower")
                        },
                        **({m: True} if m != "total" else {}),
                    }
                )
                del cmd["stash_gold"]
                notes.append(
                    f"gold: the stash's amount is a command of its own ({m}, as its clause says)"
                )
            if ("gold" in cmd) != ("stash_gold" in cmd):
                stash = "stash_gold" in cmd
        if do in ("skills", "gold"):
            # "+5 to blizzard", "1m more gold": the number goes on top of what the character has. Read in the
            # request's own part for it, so "level me up and give me 500k gold" stays a total
            if _lowers_from(raw, gold=do == "gold", stash=stash):
                # "take 3 out of blizzard", "remove 1m gold": the number comes off what the character has
                if not cmd.get("lower"):
                    cmd["lower"] = True
                    notes.append(f"{do}: lower from the request")
                cmd.pop("add", None)
            elif "lower" in cmd:
                drop("lower", f"no lowering word beside the {do} in the request")
            if cmd.get("lower"):
                pass
            elif _adds_to(raw, gold=do == "gold", stash=stash):
                if not cmd.get("add"):
                    cmd["add"] = True
                    notes.append(f"{do}: add from the request")
            elif "add" in cmd:
                drop("add", f"no add word beside the {do} in the request")
        if cmd.get("ethereal") and not any(t.startswith("eth") for t in ctoks):
            drop(
                "ethereal",
                "the word is in the item's name"
                if any(t.startswith("eth") for t in toks)
                else "no 'eth' in the request",
            )
        if "sockets" in cmd and not (
            any(
                t.startswith("sock")
                or t.startswith("soc")
                or re.fullmatch(rf"\d*{_SOCK}", t)
                for t in toks
            )
        ):
            drop("sockets", "no sockets in the request")
        if "add" in cmd and not (cmd["add"] and (add_said or "by" in toks)):
            drop("add", "no 'add' in the request")
        if "stash_gold" in cmd and not _any(toks, ("stash", "bank", "shared")):
            drop("stash_gold", "no stash in the request")
        if "all_to" in cmd and not _any(toks, ALL_WORDS):
            drop("all_to", "no 'all' in the request")
        if "where" in cmd and not _any(toks, WHERE_WORDS.get(cmd["where"], ())):
            drop("where", "the place is not in the request")
        if (
            "where" in cmd
            and "item" in cmd
            and not _place_free(cmd["item"], cmd["where"], words_on)
        ):
            drop(
                "where", "the word is in the item's name"
            )  # "horadric cube" is not "in the cube"
        if "slot" in cmd and not _any(toks, SLOT_WORDS.get(cmd["slot"], ())):
            drop("slot", "the slot is not in the request")
        elif cmd.get("slot") == "weapon swap" and not SWAP_SET.search(raw):
            drop(
                "slot",
                "no weapon swap in the request (a swap of one item for another is not it)",
            )
        if (
            do == "equip"
            and "slot" not in cmd
            and sum(
                1 for c in commands if isinstance(c, dict) and c.get("do") == "equip"
            )
            == 1
        ):
            hand = re.search(
                r"\b(?:(off|left)|main|right)\s*-?\s*hand\b|\b(off)hand\b|\bmainhand\b",
                raw,
            )
            if hand:  # "equip spirit in my off hand": the hand the request names
                cmd["slot"] = (
                    "left hand" if hand.group(1) or hand.group(2) else "right hand"
                )
                notes.append(f"equip: slot {cmd['slot']} from the request")
        if cmd.get("merc") is True and not merc_said:
            drop("merc", "no mercenary in the request")
        if cmd.get("merc") is False and not (merc_said and _any(toks, NEG_WORDS)):
            drop("merc", "the mercenary was not left out")
        if do == "minmax" and not _MINMAX.search(raw):
            notes.append("minmax: dropped (the request does not ask for it)")
            continue
        if (
            do == "quests"
            and len(commands) > 1
            and not (
                _any(toks, QUEST_TALK + FINISH_WORDS + DIFF_WORDS)
                or quests_named(request)
                or act_said(raw)
                or UNDO.search(raw)
            )
        ):
            notes.append("quests: dropped (no quest, act or difficulty in the request)")
            continue
        if (
            do == "waypoints"
            and len(commands) > 1
            and not (
                _any(toks, WAYPOINT_WORDS)
                or "way" in toks
                or ("waypoint" in cmd and said(str(cmd["waypoint"]), toks))
            )
        ):
            notes.append("waypoints: dropped (no waypoint in the request)")
            continue
        if (
            do == "quests"
            and cmd.get("done") is False
            and _NOT_YET.search(raw)
            and not UNDO.search(raw)
        ):
            cmd["done"] = True  # "i haven't done the den yet, do it"
            notes.append("quests: done (the request asks for it)")
        if (
            do == "quests"
            and cmd.get("done") is True
            and UNDO.search(raw)
            and not _any(tokens(UNDO.sub(" ", raw)), FINISH_WORDS)
        ):
            cmd["done"] = (
                False  # "redo izual", "reset the den": the quest is taken back
            )
            notes.append("quests: not done (the request takes it back)")
        if (
            do == "skills"
            and isinstance(cmd.get("tree"), dict)
            and not tree_said(str(cmd["tree"].get("tree", "")), raw)
            and said(str(cmd["tree"].get("tree", "")), toks)
        ):
            # "max zeal", "max frozen orb" written as a tree: the request names no tree ("cold tree", "all my
            # lightning skills"), so it is the skill the player wrote (the resolver takes a tree's bare name,
            # "max cold", as that tree)
            t = cmd.pop("tree")
            pts = t.get("points", 20)
            if len(commands) > 1 and not _points_said(pts, raw):
                notes.append(
                    f"skills: dropped tree {t.get('tree')!r} (no skill and no points for it in the request)"
                )
                continue  # "2 sojs" written as a tree called soj, maxed
            cmd["skills"] = [
                *cmd.get("skills", []),
                {"skill": str(t.get("tree")), "points": pts},
            ]
            tree_made.append(cmd)
            notes.append(
                f"skills: tree {t.get('tree')!r} -> the skill (the request names no tree)"
            )
        if do == "skills" and isinstance(cmd.get("tree"), dict):
            tw = [
                w
                for w in fold(str(cmd["tree"].get("tree", ""))).split()
                if w not in TREE_FILLER
            ]
            if not tw:  # "all skills" written as a tree: every skill, as when written as a skill
                cmd["skills"] = [
                    *cmd.get("skills", []),
                    {
                        "skill": str(cmd["tree"].get("tree")),
                        "points": cmd["tree"].get("points", 20),
                    },
                ]
                drop("tree", "it names no tree")
            elif not any(_word_in(w, toks) for w in tw):
                drop("tree", "the request names no such tree")
            else:
                # one tree is the whole request's "all": never every skill of the class, and the tree's own name
                # written again as a skill ("lightning skills") is the tree
                if "all_to" in cmd:
                    drop("all_to", "the request names one tree")
                left = [
                    x
                    for x in cmd.get("skills", [])
                    if not set(fold(x["skill"]).split()) <= TREE_FILLER | set(tw)
                ]
                if len(left) != len(cmd.get("skills", [])):
                    notes.append("skills: dropped the tree's name written as a skill")
                    cmd["skills"] = left
                    if not left:
                        cmd.pop("skills")
        if do == "skills":
            every = [
                x
                for x in cmd.get("skills", [])
                if set(fold(x["skill"]).split())
                <= {
                    "skill",
                    "skills",
                    "all",
                    "every",
                    "each",
                    "everything",
                    "my",
                    "the",
                    "of",
                }
            ]
            if every and "tree" in cmd:
                cmd["skills"] = [x for x in cmd["skills"] if x not in every]
            elif every and _any(toks, ALL_WORDS):
                cmd["all_to"] = every[0]["points"]
                cmd["skills"] = [x for x in cmd["skills"] if x not in every]
                notes.append(
                    f"skills: every skill to {cmd['all_to']} (the request says all)"
                )
            had_skills = bool(cmd.get("skills"))
            # "max bo": the model may write the full name, Battle Orders, which is the nickname the player said
            keep = [
                s
                for s in cmd.get("skills", [])
                if said(s["skill"], toks)
                or any(n in toks for n in skill_nicknames(s["skill"]))
            ]
            if len(keep) != len(cmd.get("skills", [])):
                notes.append("skills: dropped skills not in the request")
                # "20 into bo" written as a skill the player did not name: the short name they did write, with
                # the points the model gave the one dropped (the resolver says which skill it is, for the class)
                gone = [x for x in cmd["skills"] if x not in keep]
                covered = {n for x in keep for n in skill_nicknames(x["skill"])} | {
                    fold(x["skill"]) for x in keep
                }
                unread = [
                    t
                    for t in dict.fromkeys(fold(request).split())
                    if t not in covered
                    and any(t in nicks for nicks in SKILL_ALIASES.values())
                ]
                for t, x in zip(unread, gone):
                    keep.append({"skill": t, "points": x["points"]})
                    notes.append(f"skills: {t!r} from the request")
                cmd["skills"] = keep
            if not keep:
                if had_skills and "tree" not in cmd and "all_to" not in cmd:
                    emptied.append(cmd)
                cmd.pop("skills", None)
        tree = (
            cmd.get("tree")
            if do == "skills" and isinstance(cmd.get("tree"), dict)
            else None
        )
        forms = (
            [_skill_forms(s["skill"]) for s in cmd.get("skills", [])]
            if do == "skills"
            else []
        )
        if tree:  # a tree by its own words, as tree_said reads it
            forms.insert(
                0,
                [
                    [
                        w
                        for w in fold(str(tree.get("tree", ""))).split()
                        if w not in TREE_FILLER
                    ]
                ],
            )
        modes = _modes_by_clause(raw, forms) if forms and "all_to" not in cmd else None
        if modes:
            # "max smite and holy shield, 1 point in charge", "max fire tree, 1 point in teleport": each skill and
            # the tree is a total, an add or a lowering as its own clause says, one command for each (a total has
            # no add and no lower)
            groups: dict[str, dict] = {}
            if tree:
                groups[modes.pop(0)] = {"tree": tree}
            for s, m in zip(cmd.get("skills", []), modes):
                groups.setdefault(m, {}).setdefault("skills", []).append(s)
            was = "lower" if cmd.get("lower") else "add" if cmd.get("add") else "total"
            base = {
                k: v
                for k, v in cmd.items()
                if k not in ("skills", "tree", "add", "lower")
            }
            for n, (m, named) in enumerate(groups.items()):
                if n == 0 and len(groups) == 1 and m == was:
                    break  # read as before
                part = {**base, **named, **({m: True} if m != "total" else {})}
                if n:
                    more.append(part)
                else:  # the same command object: emptied and tree_made know it by identity
                    cmd.clear()
                    cmd.update(part)
            else:
                notes.append(
                    f"skills: {', '.join(groups)} as each {'tree or ' if tree else ''}skill's own clause says"
                )
            if more and any(cmd is t for t in tree_made):
                tree_made.extend(
                    more
                )  # each still joins a skill written as a tree, of its own mode
        out += [cmd, *more]

    # "roll me a new zon called Jabby" answered with a refusal: the request makes a character of one class with
    # the name it gives
    nc = _NEW_NAMED.search(request)
    if (
        nc
        and out
        and all(c.get("do") == "ask" for c in out)
        and len(classes_said(toks)) == 1
        and not _any(toks, QUESTION_WORDS)
        and not any(fold(c["name"]) == fold(nc.group(1)) for c in chars)
    ):
        out = [
            {
                "do": "new_character",
                "name": nc.group(1),
                "class": classes_said(toks)[0],
                **({"level": level_said(raw)} if level_said(raw) else {}),
            }
        ]
        notes.append(
            "ask -> new_character (the request makes a character of a class, with a name)"
        )
    # "max blizzard" written with cold mastery, lightning, fireball ... each a command of its own: the commands
    # whose every skill the request does not name are gone once another one names a skill
    if emptied and any(
        c.get("do") == "skills" and not any(c is e for e in emptied) for c in out
    ):
        out = [c for c in out if not any(c is e for e in emptied)]
        notes.append("skills: dropped commands for skills the request does not name")
    # "max zeal and fanaticism" written as two trees: one skills command, as a list of skills is
    if tree_made:
        merged: list[dict] = []
        for c in out:
            into = next(
                (
                    m
                    for m in merged
                    if m.get("do") == "skills"
                    and c.get("do") == "skills"
                    and (
                        any(m is t for t in tree_made) or any(c is t for t in tree_made)
                    )
                    and m.get("skills")
                    and c.get("skills")
                    and "tree" not in m
                    and "tree" not in c
                    and "all_to" not in m
                    and "all_to" not in c
                    and all(
                        fold(str(m.get(k, ""))) == fold(str(c.get(k, "")))
                        for k in ("character", "add", "lower")
                    )
                ),
                None,
            )
            if into is None:
                merged.append(c)
            else:
                into["skills"] = into["skills"] + [
                    s for s in c["skills"] if s not in into["skills"]
                ]
                tree_made.append(into)
        if len(merged) != len(out):
            notes.append("skills: one command for the skills the request names")
        out = merged

    pa = POINT_IN_ALL.search(raw)
    if (
        pa
        and not _any(toks, STAT_WORDS)
        and not any(_attr_said(f, toks) for f in _FIELD_WORDS)
        and out
        and all(
            c.get("do") in ("stats", "ask")
            or (
                c.get("do") == "skills"
                and not c.get("skills")
                and "all_to" not in c
                and "tree" not in c
            )
            for c in out
        )
    ):
        n = (
            int(pa.group(1))
            if pa.group(1).isdigit()
            else NUMBER_WORDS.get(pa.group(1), 1)
        )
        who = next((c["character"] for c in out if c.get("character")), None)
        out = [{"do": "skills", "all_to": n, **({"character": who} if who else {})}]
        notes.append(
            f"skills: every skill to {n} (a point in everything is about skills)"
        )

    # "a new sorc at 80" written as the new character and its level again: once
    made_lv = {
        fold(str(c.get("name", ""))): c.get("level")
        for c in out
        if c.get("do") == "new_character"
    }
    if made_lv:
        kept = [
            c
            for c in out
            if not (
                c.get("do") == "level"
                and any(
                    c.get("level") == lv and fold(str(c.get("character", n))) == n
                    for n, lv in made_lv.items()
                )
            )
        ]
        if len(kept) != len(out):
            notes.append("level: dropped (the new character is made at that level)")
        out = kept

    # "reset my skills", "respec my stats": the game's respec, not every skill set to 0 or a question back
    if respec:

        def replaced(c):
            d = c.get("do")
            return (
                d in ("respec", "ask")
                or (
                    d == "skills"
                    and not c.get("skills")
                    and c.get("all_to", 0) == 0
                    and "tree" not in c
                )
                or (
                    d == "stats"
                    and not any(
                        c.get(k)
                        for k in (
                            "strength",
                            "dexterity",
                            "vitality",
                            "energy",
                            "stat_points",
                            "skill_points",
                        )
                    )
                )
            )

        gone = [c for c in out if replaced(c)]
        r = {"do": "respec", "what": respec}
        who = next((c["character"] for c in gone if c.get("character")), None)
        if who:
            r["character"] = who
        at = out.index(gone[0]) if gone else 0
        out = [c for c in out if not replaced(c)]
        out.insert(at, r)
        notes.append(f"respec {respec} from the request")

    # "10 skill points to spend" answered with a question, or as skills without a skill: the request's number
    def _no_skill(c):
        return (
            c.get("do") == "skills"
            and not c.get("skills")
            and "all_to" not in c
            and "tree" not in c
        )

    if points and not respec:
        if not any(c.get("do") == "stats" for c in out) and all(
            c.get("do") == "ask" or _no_skill(c) for c in out
        ):
            out = [{"do": "stats", **points, **({"add": True} if add_said else {})}]
            notes.append("stats: points to spend from the request")
        elif any(c.get("do") == "stats" for c in out):
            out = [c for c in out if not _no_skill(c)]

    # "max sockets", "fully socketed": as many as the item can have (the resolver asks the tables how many), on
    # the item the model gave a socket count, else the one the words stand next to
    ms = MAX_SOCK.search(raw)
    if ms and not SOCK_COUNT.search(raw):
        its = [
            c
            for c in out
            if c.get("do") in ("give", "equip", "edit")
            and "item" in c
            and "fill" not in c
        ]
        for c in [c for c in its if "sockets" in c] or _nearest(its, raw, ms.start()):
            c["sockets"] = MAX_SOCKETS
            notes.append(f"{c['do']}: sockets max from the request")

    # "put a ber in my shako": the ber goes in the shako's sockets, not in a container as a new rune
    fr = fill_request(request)
    if fr:
        y, names = fr
        xtoks = tokens(" ".join(names))
        put = [
            c
            for c in out
            if c.get("do") in ("give", "equip")
            and "base" not in c
            and said(str(c.get("item", "")), xtoks)
            and not said(str(c.get("item", "")), tokens(y))
        ]
        edit = next(
            (
                c
                for c in out
                if c.get("do") == "edit" and said(str(c.get("item", "")), tokens(y))
            ),
            None,
        )
        if put or (edit is None and all(c.get("do") == "ask" for c in out)):
            who = next((c["character"] for c in put if c.get("character")), None)
            if edit is None:
                edit = {"do": "edit", "item": y, **({"character": who} if who else {})}
                at = out.index(put[0]) if put else 0
                out.insert(at, edit)
            if not put:
                out = [c for c in out if c.get("do") != "ask"]
            out = [c for c in out if not any(c is p for p in put)]
            edit["fill"] = names
            notes.append(
                f"put {names!r} in {y!r}: edit with fill (the item's sockets, not a new item)"
            )
        elif edit is not None and "fill" not in edit:
            edit["fill"] = names
            notes.append(f"edit: fill {names!r} from the request")

    # "unequip my helm", "take off my boots", "move my amulet to my stash": an item the character has is moved.
    # The model can only write "remove" (which deletes) or a new item for these.
    deleting = (
        _any(toks, DELETE_WORDS)
        or re.search(r"\b(?:delete|destroy|trash)\w*\b", raw) is not None
    )
    offs = [] if deleting else read_take_offs(_clause_text(request))
    # "take the lore out of my stash": alone it is read by move_request below, beside other changes one by one here
    outs = [] if deleting else read_take_outs(_clause_text(request))
    # "move my amulet to my stash and make me level 90": the moves (take-outs too) beside other clauses. One that
    # ends the request is read by move_request below.
    moves = []
    if not deleting:
        text = _clause_text(request)
        moves = [*read_own_moves(text), *read_stashes(text)]
        moves = [o for o in moves if names_items(o.item)]
    if len(moves) + len(offs) < 2 and not any(o.more for o in moves):
        moves = []
    # "take my lore off and delete the grim tread": the lore is moved, only the grim tread is deleted
    kept, gone = (
        read_delete_beside_move(_clause_text(request)) if deleting else ([], [])
    )
    if kept:
        offs = kept
    elif (
        offs
        or len(outs) > 1
        or any(o.more for o in outs)
        or any(c.get("do") == "move" for c in out)
    ):
        offs = [*offs, *outs]
    offs = [*offs, *moves]
    any_off = not deleting and takes_off(raw)
    if offs or any_off:
        for i, c in enumerate(out):
            if c.get("do") == "remove":
                it = str(c["item"])
                name = split_source(it)[0]
                where = next(
                    (o.dest for o in offs if said(name, name_tokens(tokens(o.item)))),
                    "inventory" if any_off else None,
                )
                if where is None:
                    continue  # "take the ethereal off my lore": not the item taken off
                if kept and (
                    any(said(name, name_tokens(tokens(g))) for g in gone)
                    or len(
                        {
                            o.dest
                            for o in kept
                            if said(name, name_tokens(tokens(o.item)))
                        }
                    )
                    > 1
                ):
                    continue  # a delete clause names it too, or two moves do: it stays as the model wrote it
                if (
                    fold(it) + "s" in fold(request).split()
                    and fold(it) not in fold(request).split()
                ):
                    it += "s"  # "take off my rings": both of them, as the request's plural says
                out[i] = {
                    "do": "move",
                    "item": it,
                    "where": where,
                    **({"character": c["character"]} if "character" in c else {}),
                }
                notes.append(
                    f"remove -> move to the {where} (the request takes it off or out, it does not delete it)"
                )
    mv = None if fr or deleting else move_request(request)
    # "take the lore off and level me to 80": the move alone is not the answer to all of it
    part = len(offs) > 1 or any(o.more for o in offs)
    # "take the shako out of my stash and equip it": wearing it is no move
    wears = outs and re.search(
        r"\b(?:equip|wear)\b|\bput\s+(?:it|them)\s+on\b", raw.lower()
    )
    if mv and not any(c.get("do") == "move" for c in out):
        x, where = mv
        xt = tokens(x)
        # "my torch and anni": each of them
        xs = [
            re.sub(rf"^(?:{OWNER}|the)\s+", "", p.strip())
            for p in re.split(r"\s*(?:,|\band\b|&|\+)\s*", x)
            if p.strip()
        ]
        hit = [
            c
            for c in out
            if c.get("do")
            in (("remove", "give") if wears else ("remove", "give", "equip"))
            and said(split_source(str(c.get("item", "")))[0], xt)
        ]
        if (
            (hit or (not part and all(c.get("do") == "ask" for c in out)))
            and xs
            and all(
                len(p.split()) <= 4
                and not _any(p.split(), ("on", "off", "in", "into", "to"))
                for p in xs
            )
        ):
            who = next((c["character"] for c in hit if c.get("character")), None)
            at = next((i for i, c in enumerate(out) if c is hit[0]), 0) if hit else 0
            out = [
                c
                for c in out
                if not any(c is h for h in hit) and (hit or c.get("do") != "ask")
            ]
            owned = [
                _owner_off(p, chars) for p in xs
            ]  # "my sorc's torch": the torch, of the sorceress
            out[at:at] = [
                {
                    "do": "move",
                    "item": p,
                    "where": where,
                    **({"character": o or who} if o or who else {}),
                }
                for p, o in owned
            ]
            notes.append(
                f"move {x!r} to the {where} (an item the character has, not a new one)"
            )
    gt = (
        None
        if fr or deleting or (mv and not part)
        else _GIVE_TO.search(_TAIL.sub("", " ".join(raw.split())))
    )
    if gt and not any(c.get("do") == "move" for c in out):
        to = _named_characters(tokens(gt.group("c") or gt.group("c2")), chars)
        x = (gt.group("x") or gt.group("x2")).strip()
        if (
            len(to) == 1
            and len(x.split()) <= 5
            and not re.search(r"\b(?:gold|points?|skills?|stats?|and|then)\b", x)
        ):
            xt = tokens(x)
            hit = [
                c
                for c in out
                if c.get("do") in ("remove", "give", "equip")
                and said(str(c.get("item", "")), xt)
            ]
            if hit or all(c.get("do") == "ask" for c in out):
                at = (
                    next((i for i, c in enumerate(out) if c is hit[0]), 0) if hit else 0
                )
                out = [
                    c
                    for c in out
                    if not any(c is h for h in hit) and (hit or c.get("do") != "ask")
                ]
                x, owner = _owner_off(x, chars)
                out.insert(
                    at,
                    {
                        "do": "move",
                        "item": x,
                        "where": "inventory",
                        "to": to[0],
                        **({"character": owner} if owner and owner != to[0] else {}),
                    },
                )
                notes.append(
                    f"move {x!r} to {to[0]} (an item the character has, not a new one)"
                )
    # "replace my metalgrid with a maras", "swap my cta for a hoto": the one new item is worn; the old one comes
    # off to the inventory (wearing does that), it is not deleted
    if REPLACE.search(raw) and not deleting:
        new = [c for c in out if c.get("do") in ("give", "equip") and "item" in c]
        if (
            len(new) == 1
            and "count" not in new[0]
            and "where" not in new[0]
            and all(c.get("do") in ("give", "equip", "remove") for c in out)
        ):
            if any(c.get("do") == "remove" for c in out):
                out = [c for c in out if c.get("do") != "remove"]
                notes.append(
                    "replace: the old item is not deleted (it goes to the inventory when the new one is worn)"
                )
            if new[0]["do"] == "give":
                new[0]["do"] = "equip"
                notes.append("give -> equip (the request replaces a worn item)")

    # "give me a shako and put it on": one new item worn, not a second one in the inventory
    worn = {fold(c["item"]) for c in out if c.get("do") == "equip" and "item" in c}
    for c in (
        out
    ):  # "give me a 4os monarch and put it on": the give's sockets go to the one worn
        if c.get("do") == "give" and "sockets" in c and fold(c.get("item", "")) in worn:
            for e in out:
                if e.get("do") == "equip" and fold(e.get("item", "")) == fold(
                    c["item"]
                ):
                    e.setdefault("sockets", c["sockets"])
    kept = [
        c
        for c in out
        if not (c.get("do") == "give" and fold(c.get("item", "")) in worn)
    ]
    if len(kept) != len(out):
        notes.append("give + equip of one item: kept the equip")
    out = kept

    # "a 3 socket archon plate in my stash": the one place the request names, for gives without one
    places = [w for w, words in WHERE_WORDS.items() if _any(toks, words)]
    if "shared stash" in places:
        places = ["shared stash"]
    if len(places) == 1:
        for c in out:
            if (
                c.get("do") == "give"
                and "where" not in c
                and _place_free(c.get("item", ""), places[0], words_on)
            ):
                c["where"] = places[0]
                notes.append(f"give: where {places[0]} from the request")

    # "merc needs insight": a mercenary has no inventory, so the request's one new item is worn by it
    items = [c for c in out if c.get("do") in ("give", "equip")]
    merc_first = (
        any(
            t in MERC_WORDS or t.rstrip("s") in MERC_WORDS
            for t in fold(free).split()[:3]
        )
        or re.search(
            r"\b(?:for|on|to)\s+(?:my|the|his|her|our)\s+(?:merc|mercenary|hireling|hire)\b(?!')",
            free.lower(),
        )
        is not None
    )
    if (
        merc_first
        and len(items) == 1
        and items[0]["do"] == "give"
        and "where" not in items[0]
        and not any(c.get("do") == "merc" for c in out)
    ):
        g = items[0]
        g["do"] = "equip"
        g["merc"] = True
        for k in ("count", "where"):
            g.pop(k, None)
        notes.append(
            "give -> equip on the mercenary (the request is about the mercenary)"
        )

    # "minmax my sorc but leave the merc alone"
    for c in out:
        if (
            c.get("do") == "minmax"
            and "merc" not in c
            and merc_said
            and _any(toks, NEG_WORDS)
        ):
            c["merc"] = False
            notes.append("minmax: merc left out (the request says so)")

    # one min-max, not two ("make X's gear perfect, merc too")
    mm = [c for c in out if c.get("do") == "minmax"]
    if len(mm) > 1:
        first = mm[0]
        if any(c.get("merc") is False for c in mm) and not any(
            c.get("merc") is True for c in mm
        ):
            first["merc"] = False
        else:
            first.pop("merc", None)
        for c in mm[1:]:
            first.setdefault("character", c.get("character")) if c.get(
                "character"
            ) else None
        out = [c for c in out if c.get("do") != "minmax" or c is first]
        notes.append("minmax: one plan")

    # "1m gold" written as an item called gold
    for i, c in enumerate(out):
        if c.get("do") == "give" and fold(c.get("item", "")) == "gold":
            amt = amount(request)
            out[i] = (
                {
                    "do": "gold",
                    "gold": amt,
                    **({"character": c["character"]} if "character" in c else {}),
                }
                if amt is not None
                else {"do": "ask", "question": "How much gold?"}
            )
            notes.append("give gold -> gold")

    # "unlock nightmare and hell" is hell, not every difficulty finished
    for c in out:
        if (
            c.get("do") == "unlock"
            and c["difficulty"] == "all"
            and not _any(toks, ALL_WORDS + FINISH_WORDS)
        ):
            for d in ("hell", "nightmare"):
                if d in toks:
                    c["difficulty"] = d
                    notes.append(
                        f"unlock: all -> {d} (nothing in the request finishes the game)"
                    )
                    break

    # "do den of evil on normal", "act 2 quests", "give me the durance waypoint": one quest, act or waypoint only
    # when the request names it; a quest the model translated ("anya" -> Prison of Ice) stays when the request
    # names a quest at all
    named_q = quests_named(request)
    for i, c in enumerate(out):
        do = c.get("do")
        if do == "quests":
            if "quest" in c and set(fold(str(c["quest"])).split()) <= {
                *ALL_WORDS,
                "quest",
                "quests",
                "the",
                "of",
            }:
                notes.append(f"quests: dropped quest={c.pop('quest')!r} (every quest)")
            if "quest" in c and not said(str(c["quest"]), toks) and not named_q:
                # words the request has for a quest the app does not know ("do trav" before trav was known):
                # ask, rather than drop the quest and finish every one; "do quests on nm" is every quest
                rest = [
                    w
                    for w in fold(request).split()
                    if w not in _PART_FILL
                    and w not in DIFF_WORDS
                    and w not in QUEST_TALK
                    and w not in FINISH_WORDS
                    and w not in ("run", "and", "not", "for")
                    and not UNDO.fullmatch(w)
                    and not _named_characters([w], chars)
                    and not w.isdigit()
                ]
                if (
                    rest
                    and not _any(toks, ALL_WORDS + ("quests", "acts"))
                    and not act_said(raw)
                ):
                    out[i] = {
                        "do": "ask",
                        "question": f'I don\'t know a quest called "{" ".join(rest)}". Which quest? '
                        "Say its name, like Den of Evil or Terror's End.",
                    }
                    notes.append(
                        f"quests: asked which quest ({' '.join(rest)!r} is no quest)"
                    )
                    continue
                notes.append(
                    f"quests: dropped quest={c.pop('quest')!r} (no quest named in the request)"
                )
            # "all waypoints in nightmare and the ancients quest": the "all" is the waypoints', not the quests'
            all_q = _any(toks, ALL_WORDS) and (
                not _any(toks, WAYPOINT_WORDS)
                or re.search(
                    r"\b(?:all|every|each)\s+(?:of\s+)?(?:\w+\s+){0,2}?(?:quests?|acts?|difficult\w*)\b",
                    raw,
                )
                is not None
            )
            if len(named_q) == 1 and (
                ("quest" not in c and not all_q)
                or (
                    "quest" in c
                    and fold(str(c["quest"])) not in QUEST_WORDS[named_q[0]]
                )
            ):
                # the one quest the request names, by its name or what players call it ("socket quest")
                a, q = named_q[0]
                c["quest"] = QUEST_NAMES[a - 1][q - 1]
                notes.append(f"quests: quest {c['quest']!r} from the request")
            if "act" in c and c["act"] in acts_said(raw):
                pass  # one of the acts the request names ("act 1 and act 2")
            elif "act" in c and act_said(raw) != c["act"]:
                if act_said(raw):
                    c["act"] = act_said(raw)
                    notes.append(f"quests: act {c['act']} from the request")
                else:
                    notes.append(
                        f"quests: dropped act={c.pop('act')!r} (no act in the request)"
                    )
            elif "act" not in c and "quest" not in c and act_said(raw):
                c["act"] = act_said(raw)
                notes.append(f"quests: act {c['act']} from the request")
        elif (
            do == "waypoints" and "waypoint" in c and not said(str(c["waypoint"]), toks)
        ):
            notes.append(
                f"waypoints: dropped waypoint={c.pop('waypoint')!r} (not in the request)"
            )
        elif (
            do in ("give", "equip")
            and _any(toks, WAYPOINT_WORDS)
            and "item" in c
            and not _any(fold(c["item"]).split(), WAYPOINT_WORDS)
            and re.search(
                rf"\b{re.escape(fold(re.sub(r'^(?:the|a)\s+', '', str(c['item']))))}\s+(?:waypoints?|wps?)\b",
                fold(request),
            )
        ):
            # "give me the durance waypoint" read as an item called durance
            w = re.sub(r"\b(?:the|a)\b", " ", str(c["item"])).strip()
            out[i] = {
                "do": "waypoints",
                "difficulty": diff_said(toks) or "normal",
                "on": True,
                "waypoint": w,
                **({"character": c["character"]} if "character" in c else {}),
            }
            notes.append(
                f"{do} {c['item']!r} -> waypoints (the request asks for a waypoint)"
            )

    acts = sorted(acts_said(raw))
    qs_all = [c for c in out if c.get("do") == "quests" and "quest" not in c]
    if len(acts) > 1 and qs_all and not any("act" in c for c in qs_all):
        # "act 1 and act 2 on normal" written as the whole difficulty: the acts the request names
        out = [
            x
            for c in out
            for x in (
                [dict(c, act=a) for a in acts] if any(c is q for q in qs_all) else [c]
            )
        ]
        notes.append(f"quests: acts {acts} from the request")

    # "throw a hoto on Phasinghydravid": put ... on (not in a container) is wearing it
    if re.search(r"\b(put|throw|slap|stick|toss)\b.*\bon\b", raw) and not any(
        _any(toks, w) for w in WHERE_WORDS.values()
    ):
        for c in out:
            if c.get("do") == "give" and "where" not in c and "count" not in c:
                c["do"] = "equip"
                notes.append("give -> equip ('put ... on')")

    # "every skill at 20" written as a list of skills the request does not name
    for c in out:
        if (
            c.get("do") == "skills"
            and "skills" not in c
            and "all_to" not in c
            and "tree" not in c
            and _any(toks, ALL_WORDS)
            and any(t.startswith("skill") for t in toks)
        ):
            pts = [
                s.get("points")
                for s in next((x for x in commands if x.get("do") == "skills"), {}).get(
                    "skills", []
                )
            ]
            if pts:
                c["all_to"] = max(set(pts), key=pts.count)
                notes.append(
                    f"skills: every skill to {c['all_to']} (the request says all)"
                )

    # gold: the request's own amount; one amount "in the stash" is the stash's alone
    amts = amounts(request)
    rawn = number_words(raw)
    most = GOLD_MOST.search(raw) is not None and not re.search(
        rf"{_AMOUNT}\s*(?:in\s+|of\s+)?(?:gold|gp)\b|\b(?:gold|gp)\s+(?:to|at|of|=|:)?\s*\d",
        rawn,
    )
    mosts = [m.group(0) for m in GOLD_MOST.finditer(raw)]
    none = _GOLD_NONE.search(raw) is not None and not amts and not most
    if (
        (most or none)
        and not any(c.get("do") == "gold" for c in out)
        and all(c.get("do") == "ask" for c in out)
    ):
        out = [
            {"do": "gold", "gold": 0}
        ]  # the model asked back: the request is plain enough
    if (
        not most
        and not none
        and not _any(toks, GOLD_TALK)
        and not re.search(rf"\d\s*{_UNITS}\b", rawn)
        and not any(a >= 1000 for a in amts)
        and any(c.get("do") == "gold" for c in out)
    ):
        out = [c for c in out if c.get("do") != "gold"]  # "5 tokens" is not 5,000 gold
        notes.append("gold: dropped (the request has no gold in it)")
    for i, c in enumerate(out):
        if c.get("do") != "gold":
            continue
        if most:  # which one: the stash's when the request says stash, else what the character carries
            keep = {k: v for k, v in c.items() if k not in ("gold", "stash_gold")}
            stash = _any(toks, ("stash", "bank", "shared"))
            # "max gold and max stash gold": said for each
            both = _any(toks, ("both", "everywhere")) or (
                any("stash" in g for g in mosts)
                and any("stash" not in g for g in mosts)
            )
            out[i] = {
                **keep,
                **({"gold": MAX_GOLD} if both or not stash else {}),
                **({"stash_gold": MAX_GOLD} if both or stash else {}),
            }
            notes.append("gold: the most the game allows (the request says max)")
            continue
        if (
            "gold" in c
            and "stash_gold" in c
            and c["gold"] == c["stash_gold"]
            and amts.count(c["gold"]) < 2
            and not _any(toks, ("both", "each") + WHERE_WORDS["inventory"])
        ):
            notes.append("gold: one amount, for the stash")
            del c["gold"]
        fields = [k for k in ("gold", "stash_gold") if k in c]
        one = sorted(set(amts))
        in_stash = _any(toks, ("stash", "bank", "shared")) and not _any(
            toks, ("both", "each", "everywhere") + WHERE_WORDS["inventory"]
        )
        if not most and not none and len(amts) == 1 and one[0] <= 2_000_000_000:
            if not fields:  # "give whirly 3m gold" written without the amount: the one the request writes
                c["stash_gold" if in_stash else "gold"] = one[0]
                fields = ["stash_gold" if in_stash else "gold"]
                notes.append(f"gold: {one[0]} from the request")
            elif (
                fields == ["gold"] and in_stash
            ):  # "put 20m in my stash": the stash's gold
                c["stash_gold"] = c.pop("gold")
                fields = ["stash_gold"]
                notes.append("gold: the stash's (the request puts it in the stash)")
        if (
            none
        ):  # "remove all my gold": none left, the stash's when the request says stash
            st = _any(toks, ("stash", "bank", "shared"))
            out[i] = {
                **{k: v for k, v in c.items() if k not in ("gold", "stash_gold")},
                **({"stash_gold": 0} if st else {"gold": 0}),
            }
            notes.append("gold: none (the request takes it away)")
            continue
        if not amts and not _any(toks, ("max", "maximum", "full", "cap", "capped")):
            out[i] = {"do": "ask", "question": "How much gold?"}
            notes.append("gold: no amount in the request")
        else:  # the one amount written beside the word gold ("level 90 and 50k gold")
            beside = amounts(
                " ".join(
                    m.group(0)
                    for m in re.finditer(
                        rf"{_AMOUNT}\s*(?:in\s+|of\s+)?(?:gold|gp)\b|\b(?:gold|gp)\s+(?:to|at|of|=|:)?\s*{_AMOUNT}",
                        rawn,
                    )
                )
            )
            if (
                len(beside) == 1
                and len(fields) == 1
                and c[fields[0]] != beside[0]
                and beside[0] <= 2_000_000_000
                and c[fields[0]] not in amts
            ):  # "5m gold in my inventory and 20m in the stash": both are said
                notes.append(
                    f"gold: {c[fields[0]]} -> {beside[0]} (the request's amount)"
                )
                c[fields[0]] = beside[0]

    # "give my sorc 2m and my barb 1m": each character named with an amount of its own
    pairs = [] if _any(toks, ("stash", "bank", "shared")) else _gold_pairs(rawn, chars)
    if (
        len(pairs) >= 2
        and any(c.get("do") == "gold" for c in out)
        and all(c.get("do") in ("gold", "ask") for c in out)
    ):
        out = [{"do": "gold", "gold": a, "character": n} for n, a in pairs]
        notes.append("gold: an amount for each character named")

    # "finish the game": every difficulty done; several unlocks for one character: the highest
    game_done = re.search(
        r"\b(?:finish|beat|complete|clear|win)\w*\s+(?:the\s+)?(?:whole\s+|entire\s+)?game\b",
        raw,
    )
    order = {"nightmare": 1, "hell": 2, "all": 3}
    top: dict = {}
    for c in out:
        if c.get("do") == "unlock":
            if game_done and c["difficulty"] != "all":
                c["difficulty"] = "all"
                notes.append("unlock: all (the request finishes the game)")
            who = fold(str(c.get("character", "")))
            if who not in top or order[c["difficulty"]] > order[top[who]["difficulty"]]:
                top[who] = c
    if sum(1 for c in out if c.get("do") == "unlock") > len(top):
        out = [
            c
            for c in out
            if c.get("do") != "unlock" or any(c is t for t in top.values())
        ]
        notes.append("unlock: one per character, the highest")

    def whole(kind):
        return [
            c
            for c in out
            if c.get("do") == kind
            and not any(k in c for k in ("quest", "act", "waypoint"))
        ]

    def regroup(kind, want, why):
        nonlocal out
        ws = whole(kind)
        new = [
            dict(ws[0], difficulty=d)
            for d in ("normal", "nightmare", "hell")
            if d in want
        ]
        out = [
            x
            for c in out
            for x in (new if c is ws[0] else [] if any(c is w for w in ws) else [c])
        ]
        notes.append(f"{kind}: {' and '.join(want)} ({why})")

    # "all hell waypoints and all nm quests": each has the difficulty written with it
    bound = {}
    segs = [
        tokens(p)
        for p in re.split(r",|;|\band\b|&|\+|\bplus\b|\bthen\b", raw)
        if p.strip()
    ]
    for kind, mine, other in (
        ("waypoints", WAYPOINT_WORDS, ("quest", "quests")),
        ("quests", ("quest", "quests"), WAYPOINT_WORDS),
    ):
        dk = [
            d
            for p in segs
            if _any(p, mine) and not _any(p, other)
            for d in diffs_said(p)
        ]
        if dk:
            bound[kind] = set(dk)
    orphan = any(
        diffs_said(p) and not _any(p, WAYPOINT_WORDS + ("quest", "quests"))
        for p in segs
    )
    if len(bound) == 2 and bound["waypoints"] != bound["quests"] and not orphan:
        for kind, want in bound.items():
            if whole(kind) and {c["difficulty"] for c in whole(kind)} != want:
                regroup(kind, want, "the difficulty written with it")

    # "nm+hell quests": both, when the model wrote one of them
    if (
        len(diffs_said(toks)) >= 2
        and re.search(
            r"\b(?:normal|norm|nightmare|nm|hell)\s*(?:[,+&/]|\band\b|\bn\b)\s*(?:normal|norm|nightmare|nm|hell)\b",
            raw,
        )
        and len(bound) < 2
    ):
        for kind in ("quests", "waypoints"):
            have = {c["difficulty"] for c in whole(kind)}
            if have and "all" not in have and have < set(diffs_said(toks)):
                regroup(
                    kind,
                    set(diffs_said(toks)),
                    "the difficulties the request names together",
                )

    # "all quests in nightmare and hell" written as every difficulty: the two the request names
    ds = diffs_said(toks)
    if len(ds) == 2 and any(
        c.get("do") in ("quests", "waypoints") and c.get("difficulty") == "all"
        for c in out
    ):
        out = [
            d2
            for c in out
            for d2 in (
                [dict(c, difficulty=d) for d in ds]
                if c.get("do") in ("quests", "waypoints")
                and c.get("difficulty") == "all"
                else [c]
            )
        ]
        notes.append(
            f"quests/waypoints: all -> {' and '.join(ds)} (the difficulties the request names)"
        )

    # a new character's class is the one class the request names ("a new zon")
    cs = classes_said(toks)
    for c in out:
        if c.get("do") == "new_character" and len(cs) == 1 and c.get("class") != cs[0]:
            notes.append(
                f"new_character: class {c.get('class')} -> {cs[0]} (the request's word)"
            )
            c["class"] = cs[0]

    # the same command twice ("all hell quests" written once per act) is one
    seen: list[dict] = []
    for c in out:
        if c.get("do") in ("give", "equip") or c not in seen:
            seen.append(c)
    if len(seen) != len(out):
        notes.append("repeats of one command dropped")
    out = seen

    # "for my zon" with no Amazon in the Save folder: not the selected character's
    if not any(c.get("do") in ("new_character", "quests", "waypoints") for c in out):
        for cls, words in CLASS_WORDS.items():
            if not any(c.get("class") == cls for c in chars) and any(
                re.search(rf"\b(?:my|our)\s+{re.escape(w)}\b", raw) for w in words
            ):
                out = [
                    {
                        "do": "ask",
                        "question": f"There is no {cls} in your Save folder. Which character do you mean?",
                    }
                ]
                notes.append(f"no {cls} among the characters")
                break

    # "give everyone 1m gold", "all my chars to 99": one of the command for every character in the Save folder
    if EVERYONE.search(raw) and len(chars) > 1:
        ex = _EXCEPT.search(raw)
        left_out = _named_characters(tokens(ex.group(1)), chars) if ex else []
        uniq: list[dict] = []
        for c in out:
            if c not in uniq:
                uniq.append(c)
        spread: list[dict] = []
        for c in uniq:
            own = (
                c.get("do")
                in (
                    "level",
                    "stats",
                    "gold",
                    "unlock",
                    "quests",
                    "waypoints",
                    "skills",
                    "give",
                    "respec",
                    "minmax",
                    "merc",
                )
                and "character" not in c
            )
            if (
                own
                and not (c.get("do") == "gold" and "gold" not in c)
                and c.get("where") != "shared stash"
            ):
                spread += [
                    dict(c, character=ch["name"])
                    for ch in chars
                    if ch["name"] not in left_out
                ]
            else:
                spread.append(c)
        if len(spread) != len(out):
            notes.append("everyone: one for each character")
        out = spread

    # "give whirly and bonelord a shako each", "both my barb and my necro need 2m gold": each of the characters
    # the request names side by side
    group = [] if EVERYONE.search(raw) else _joined_characters(raw, chars)
    spreadable = (
        "level",
        "stats",
        "gold",
        "unlock",
        "quests",
        "waypoints",
        "skills",
        "give",
        "respec",
        "minmax",
    )
    if (
        len(group) >= 2
        and out
        and all(
            c.get("do") in spreadable
            and c.get("character") in (None, *group)
            and c.get("where") != "shared stash"
            and not (c.get("do") == "gold" and "gold" not in c)
            for c in out
        )
    ):
        bare: list[dict] = []
        for c in out:
            b = {k: v for k, v in c.items() if k != "character"}
            if b not in bare:
                bare.append(b)
        new = [dict(b, character=n) for b in bare for n in group]
        if new != out:
            notes.append(f"each of {', '.join(group)} (named side by side)")
        out = new

    # "max gold, max level": the level the request asks for by that word, when the reading has none
    if (
        re.search(
            r"\bmax(?:ed|imum)?\s+(?:level|lvl|lv)\b|\b(?:level|lvl|lv)\s+(?:to\s+)?(?:the\s+)?max\b",
            raw,
        )
        and not merc_said
        and out
        and not any(c.get("do") in ("level", "new_character", "ask") for c in out)
    ):
        out.append({"do": "level", "level": 99})
        notes.append("level: 99 (the request says max level)")
    # "merc level 90 and a new insight for him": the one new item of a request about the mercenary is his
    gives = [c for c in out if c.get("do") == "give"]
    if (
        len(gives) == 1
        and any(c.get("do") == "merc" for c in out)
        and _any(toks, ("him", "her", "he", "she"))
        and "where" not in gives[0]
        and gives[0].get("count", 1) == 1
    ):
        at = next(i for i, c in enumerate(out) if c is gives[0])
        out[at] = {
            **{k: v for k, v in gives[0].items() if k not in ("count", "where")},
            "do": "equip",
            "merc": True,
        }
        notes.append("give -> equip on the mercenary (the request is about him)")

    # the character the request names, for commands the model left without one; after a new_character, the
    # character the request makes ("a new paladin called Hammy ... put an enigma on him": not the folder's
    # paladin, whom the class word would name)
    named = _named_characters(toks, chars, ctoks)
    if len(named) >= 2 and not any(c.get("do") == "new_character" for c in out):
        # "strength 200 and dex 150 on bonelord, vit 300 on whirly": each attribute is for the one character
        # its own part of the request names
        clauses = [
            tokens(p) for p in re.split(rf"{_COMMA}|;|\bthen\b|\.\s", raw) if p.strip()
        ]
        split: list[dict] = []
        for c in out:
            fs = [f for f in _FIELD_WORDS if f in c]
            if (
                c.get("do") == "stats"
                and "character" not in c
                and fs
                and not any(k in c for k in ("stat_points", "skill_points"))
            ):
                owners = [
                    {
                        n
                        for p in clauses
                        if _attr_said(f, p)
                        for n in _named_characters(p, chars)
                    }
                    for f in fs
                ]
                if all(len(o) == 1 for o in owners):
                    rest = {k: v for k, v in c.items() if k not in _FIELD_WORDS}
                    split += [
                        {**rest, f: c[f], "character": next(iter(o))}
                        for f, o in zip(fs, owners)
                    ]
                    notes.append(
                        "stats: each attribute for the character its part of the request names"
                    )
                    continue
            split.append(c)
        out = split
    made, made_class = None, None
    unmade: tuple = ()  # what names the new character whose name is taken: it is asked, what was for it is dropped
    staying: list[dict] = []
    for c in out:
        if c.get("do") == "ask" and c.get("question") in taken:
            tn, tk = taken[c["question"]]
            made, unmade = (
                None,
                (
                    fold(tn),
                    *CLASS_WORDS.get(tk, ()),
                    "him",
                    "her",
                    "it",
                    "them",
                    "the new character",
                ),
            )
        elif (
            unmade
            and c.get("do") != "ask"
            and (not c.get("character") or fold(str(c["character"])) in unmade)
        ):
            notes.append(
                f"{c.get('do')}: dropped (it was for the new character, whose name is taken)"
            )
            continue
        staying.append(c)
        if c.get("do") == "new_character":
            made, made_class, unmade = c.get("name"), c.get("class"), ()
        elif made and fold(str(c.get("character", ""))) in (
            CLASS_WORDS.get(made_class, ())
            + ("him", "her", "it", "them", "the new character")
        ):
            notes.append(
                f"{c['do']}: character {made} for {c['character']!r}, made by this request"
            )
            c["character"] = made
        elif c.get("do") != "ask" and "character" not in c:
            if made:
                c["character"] = made
                notes.append(f"{c['do']}: character {made}, made by this request")
            elif c.get("do") == "move" and c.get(
                "to"
            ):  # the one it goes to is not the one who has it
                rest = [n for n in named if n != c["to"]]
                if len(rest) == 1:
                    c["character"] = rest[0]
            elif len(named) == 1 and not _item_word_only(
                c, named[0], toks, chars, ctoks
            ):
                c["character"] = named[0]
                notes.append(f"{c['do']}: character {named[0]} from the request")
    out = staying

    # "reset my stats and put everything into vitality": every point still to spend, after what comes before it
    rest = rest_into(raw)
    if rest and not any(c.get("do") in ("ask", "new_character") for c in out):
        for c in out:
            if c.get("do") == "stats":
                c.pop(rest, None)
        out = [
            c
            for c in out
            if c.get("do") != "stats"
            or any(
                k in c
                for k in (
                    "strength",
                    "dexterity",
                    "vitality",
                    "energy",
                    "stat_points",
                    "skill_points",
                )
            )
        ]
        who = next((c["character"] for c in out if c.get("character")), None)
        out.append({"do": "stats", rest: "rest", **({"character": who} if who else {})})
        notes.append(f"stats: every stat point still to spend into {rest}")

    # "equip 2 sojs": one for each hand
    equips = [c for c in out if c.get("do") == "equip"]
    if (
        len(equips) == 1
        and not equips[0].get("merc")
        and "slot" not in equips[0]
        and _two_said(str(equips[0].get("item", "")), raw, cat)
    ):
        out.insert(
            next(i for i, c in enumerate(out) if c is equips[0]) + 1, dict(equips[0])
        )
        notes.append("equip: two of them, as the request says")

    # "put an eth reapers toll on my hireling": the request's one equip is the mercenary's
    equips = [c for c in out if c.get("do") == "equip"]
    if (
        merc_said
        and len(equips) == 1
        and "merc" not in equips[0]
        and not any(c.get("do") == "merc" for c in out)
    ):
        equips[0]["merc"] = True
        notes.append("equip: merc from the request")
    # "revive my merc and give him an insight": the one new item is the mercenary's, when no character is named
    its = [c for c in out if c.get("do") in ("give", "equip") and "item" in c]
    if (
        merc_said
        and len(its) == 1
        and not its[0].get("merc")
        and "where" not in its[0]
        and not named
        and any(c.get("do") == "merc" for c in out)
        and re.search(
            r"\b(?:give|get|hand|buy|make)\s+(?:him|her|it)\b|\b(?:him|her|it)\s+(?:an?|the|some)\b",
            raw,
        )
    ):
        its[0].update(do="equip", merc=True)
        its[0].pop("count", None)
        notes.append("give -> equip on the mercenary ('give him' after the mercenary)")
    # "a soj on each ring finger": two of it, one in each ring slot
    if (
        EACH_RING.search(raw)
        and len(its) == 1
        and not its[0].get("merc")
        and "base" not in its[0]
    ):
        i = next(k for k, c in enumerate(out) if c is its[0])
        one = {k: v for k, v in its[0].items() if k not in ("count", "where", "slot")}
        out[i : i + 1] = [
            dict(one, do="equip", slot="right ring"),
            dict(one, do="equip", slot="left ring"),
        ]
        notes.append("one for each ring slot")
    # "put a cta on my swap", "spirit on weapon switch": worn on weapon set II, whichever hand the item takes
    if SWAP_SET.search(raw):
        for c in out:
            if (
                c.get("do") in ("equip", "give")
                and "item" in c
                and not c.get("merc")
                and "where" not in c
                and c.get("slot") in (None, "right hand", "left hand", "weapon swap")
            ):
                if c.get("slot") != "weapon swap" or c["do"] != "equip":
                    notes.append(
                        f"{c['do']} -> equip on weapon set II (the request says swap)"
                    )
                c.update(do="equip", slot="weapon swap")
                c.pop("count", None)
    # a new item is worn only when the request says so ("wear", "put on", "on my sorc", the mercenary's, a new
    # character's "with ..."); "give my sorc a shako", "enigma in a dusk shroud please" go to the inventory
    if not equip_said and not any(c.get("do") == "new_character" for c in out):
        for c in out:
            if c.get("do") == "equip" and not c.get("merc"):
                c["do"] = "give"
                c.pop("slot", None)
                notes.append("equip -> give (nothing in the request says to wear it)")
    # the class a Hellfire Torch is made for: only one the request names right before "torch" ("a sorc torch")
    for c in out:
        if c.get("do") in ("give", "equip") and "item" in c:
            if torch_cls and TORCH_ITEM.search(str(c["item"])):
                item = (
                    " ".join(
                        w
                        for w in str(c["item"]).split()
                        if fold(w) not in CLASS_WORDS[torch_cls]
                        and fold(w).rstrip("s") not in CLASS_WORDS[torch_cls]
                    )
                    or c["item"]
                )
                c.update(item=item, **{"class": torch_cls})
                notes.append(
                    f"{c['do']}: a {torch_cls} torch (the class word is the item's, not who gets it)"
                )
            elif "class" in c:
                notes.append(
                    f"{c['do']}: dropped class={c.pop('class')!r} (no class word before the item)"
                )
    return out, notes
