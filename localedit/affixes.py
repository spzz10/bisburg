"""A magic or rare item with the affixes the player names ("rare amulet with +2 skills and 20 strength").

Read in code, like an import: the model is not asked. `spot` turns the request into the page command "forge"
(commands.PAGE_COMMANDS); the resolver (Resolver._c_forge) matches each named affix against the affixes the
Character tab's builder offers for that base (charview.build_options, the same forge spec) and makes one
forge_item step with perfect rolls. Nothing here knows the game: the lines it matches are the tables' own.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from . import catalog

QUALITY_WORDS = {"magic": "magic", "blue": "magic", "rare": "rare", "yellow": "rare"}
# players' names for magic-only and jewellery bases
BASE_WORDS = {
    "ammy": "amulet",
    "ammies": "amulet",
    "ammi": "amulet",
    "amu": "amulet",
    "ammu": "amulet",
    "amulets": "amulet",
    "rings": "ring",
    "gc": "grand charm",
    "sc": "small charm",
    "lc": "large charm",
    "jewels": "jewel",
    "jew": "jewel",
    "grand": "grand charm",
    "small": "small charm",
    "large": "large charm",
}
_PLACES = {
    "inventory": "inventory",
    "inv": "inventory",
    "stash": "stash",
    "cube": "cube",
    "shared stash": "shared stash",
}
# words around the item that say nothing about it ("can you make me a ...", "i want a ...")
_FILLER = {
    "please",
    "pls",
    "plz",
    "can",
    "could",
    "would",
    "will",
    "you",
    "u",
    "i",
    "id",
    "want",
    "need",
    "like",
    "give",
    "gimme",
    "make",
    "create",
    "craft",
    "forge",
    "get",
    "add",
    "spawn",
    "put",
    "me",
    "to",
    "a",
    "an",
    "one",
    "new",
    "some",
    "just",
    "now",
    "hey",
    "yo",
    "lets",
    "let",
    "us",
    "for",
    "have",
    "wanna",
    "also",
}
_Q = r"(?P<q>magic|blue|rare|yellow)"
_REQ = re.compile(
    r"^(?P<lead>.*?)\b"
    + _Q
    + r"\s+(?P<base>[a-z0-9' -]+?)\s+(?:with|w/|w|having|that has|that have)\s+"
    r"(?P<aff>.+?)(?:\s+(?:in|into|to|inside)\s+(?:my|the|his|her)\s+(?P<where>shared stash|stash|"
    r"inventory|inv|cube))?(?:\s+for\s+(?P<who>[a-z0-9' _-]{2,40}))?$"
)
_SPLIT = re.compile(r"\s*(?:,|;|&|\band\b|\bplus\b|\balso\b)\s*")

# the player's short words, written out as the tables' lines say them
_PHRASES = (
    (r"\bmagic find\b|\bmf\b", "better chance getting magic items"),
    (r"\bgold find\b|\bgf\b", "extra gold"),
    (r"\bfcr\b", "faster cast rate"),
    (r"\bfhr\b", "faster hit recovery"),
    (r"\bfrw\b", "faster run walk"),
    (r"\bfbr\b", "faster block rate"),
    (r"\bias\b", "increased attack speed"),
    (r"\bll\b|\blife ?leech\b|\blifesteal\b", "life stolen"),
    (r"\bml\b|\bmana ?leech\b", "mana stolen"),
    (r"\bar\b", "attack rating"),
    (r"\bcb\b", "crushing blow"),
    (r"\bds\b", "deadly strike"),
    (r"\bow\b", "open wounds"),
    (r"\bdr\b", "damage reduced"),
    (r"\bmdr\b", "magic damage reduced"),
    (r"\bed\b", "enhanced"),
    # resist shorthand ("30 fr", "20 cr"): lr is lightning resist, as players write it; light radius is spelled out
    (r"\bfr\b", "fire resist"),
    (r"\bcr\b", "cold resist"),
    (r"\bpr\b", "poison resist"),
    (r"\blr\b", "lightning resist"),
    (r"\bpsn\b", "poison"),
    (r"\blite\b|\blight\b(?! radius)", "lightning"),
    (r"\bmax dmg\b|\bmax damage\b", "maximum damage"),
    (r"\bmin dmg\b|\bmin damage\b", "minimum damage"),
    (r"\bhp\b", "life"),
    (r"\bmp\b", "mana"),
    (r"\bregen\b", "replenish"),
    (
        r"\bmax(?:imum)? (?=life\b|mana\b)",
        "",
    ),  # "20 max life" is the "+20 to Life" line
)
_WORD = {
    "str": "strength",
    "dex": "dexterity",
    "vit": "vitality",
    "vita": "vitality",
    "ene": "energy",
    "enr": "energy",
    "nrg": "energy",
    "dmg": "damage",
    "def": "defense",
    "res": "resist",
    "resists": "resist",
    "resistance": "resist",
    "resistances": "resist",
    "resistance's": "resist",
    "allres": "all resist",
    "lvl": "level",
    "lvls": "level",
    "levels": "level",
    "skills": "skill",
    "items": "item",
    "kills": "kill",
    "regenerate": "replenish",
    "os": "socket",
    "soc": "socket",
    "socs": "socket",
    "socketed": "socket",
}
_STOP = {
    "to",
    "of",
    "the",
    "a",
    "an",
    "and",
    "with",
    "on",
    "per",
    "by",
    "x",
    "plus",
    "+",
    "pts",
    "points",
    "point",
}
_QUESTION = {
    "what",
    "whats",
    "how",
    "why",
    "where",
    "which",
    "who",
    "is",
    "are",
    "does",
    "do",
    "did",
    "should",
    "was",
    "were",
    "whens",
    "when",
    "if",
    "find",
    "drop",
    "drops",
    "sell",
    "trade",
    "worth",
}
_CLASS = {w: c for c, ws in catalog.CLASS_WORDS.items() for w in ws if " " not in w}


def spot(text: str) -> dict | None:
    """The "forge" command when the whole request is one magic or rare item with named affixes, else None."""
    low = catalog.normalize_apostrophes(str(text or "")).lower()
    low = " ".join(low.split()).strip(" .!?")
    low = re.sub(r"(?:\s+(?:please|pls|plz|thanks|thank you|thx|ty))+$", "", low)
    m = _REQ.match(low)
    if not m:
        return None
    lead = [
        w
        for w in re.findall(r"[a-z0-9']+", m.group("lead"))
        if w.replace("'", "") not in _FILLER
    ]
    who = m.group("who")
    base = m.group("base").strip()
    if len(base.split()) > 4 or re.search(r"\b(?:and|or|with|an?|the|my|of)\b", base):
        return None  # "a soj with mf and a rare ring with life": more than one item, the model reads it
    if lead:  # "give my sorc a rare ring with ...": the character; anything else is not this request
        if lead[0] in _QUESTION or not (
            len(lead) == 1 or (lead[0] == "my" and len(lead) <= 3)
        ):
            return None
        if lead[0] in ("him", "her"):
            lead = []
        if lead and who:
            return None
        who = " ".join(lead) or who
    parts = [p.strip(" .") for p in _SPLIT.split(m.group("aff")) if p.strip(" .")]
    if not parts or len(parts) > 8:
        return None
    cmd: dict = {
        "do": "forge",
        "quality": QUALITY_WORDS[m.group("q")],
        "base": base[:60],
        "affixes": [p[:60] for p in parts],
    }
    if m.group("where"):
        cmd["where"] = _PLACES[m.group("where")]
    if who and who.strip() not in ("me", "myself", "my character", "my char"):
        cmd["character"] = who.strip()[:40]
    return cmd


def _stem(w: str) -> str:
    w = _WORD.get(w, w)
    if w.startswith("resist"):
        return "resist"
    if w.startswith("lightn"):
        return "lightning"
    return w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w


def line_words(line: str) -> set[str]:
    """A line's words as the matcher compares them ('+2 to Sorceress Skill Levels' -> sorceress, skill, level)."""
    return {
        _stem(w) for w in re.findall(r"[a-z]+", catalog.fold(line)) if w not in _STOP
    }


@dataclass
class Want:
    said: str  # the player's words for this affix
    words: set  # what a line must have
    number: int | None  # the least the player asked for, None when no number was named


def read(said: str, char_class: str | None) -> Want:
    """One named affix: its words and its number. "skills" or "all skills" without a class or a tree is the
    receiving character's class skill levels (PD2 has no +all skills affix)."""
    low = catalog.fold(said.replace("%", " "))
    num = re.search(r"\d+", low)
    for pat, rep in _PHRASES:
        low = re.sub(pat, rep, low)
    ws = [w for w in re.findall(r"[a-z]+", low) if w not in _STOP]
    words = set()
    for w in ws:
        if w in _CLASS:
            words.add(catalog.fold(_CLASS[w]))
        elif w in _WORD and " " in _WORD[w]:
            words |= {_stem(x) for x in _WORD[w].split()}
        else:
            words.add(_stem(w))
    if words in ({"skill"}, {"all", "skill"}) and char_class:
        words = {catalog.fold(char_class), "skill", "level"}
    if words == {"resist"}:  # bare "res" is all resistances
        words = {"all", "resist"}
    return Want(said, words, int(num.group()) if num else None)


def value(line: str) -> int:
    """A line's first number (its size), 0 when it has none."""
    m = re.search(r"\d+", line)
    return int(m.group()) if m else 0


@dataclass
class Cand:
    suffix: bool
    id: int
    name: str
    group: int
    level: int
    line: str  # the line the player's words matched
    value: int
    lines: list


def candidates(pool: list[dict], want: Want) -> tuple[list[Cand], list[Cand]]:
    """The affixes of `pool` (build_options rows with "suffix") whose line has all the player's words, the
    fewest other words first; returned as (those that reach the player's number, ordered for the pick, and all
    that match). Ordered for the pick: the smallest tier that gives the number asked, else the biggest."""
    best: list[tuple[int, Cand]] = []
    for a in pool:
        for ln in a["lines"]:
            lw = line_words(ln)
            if want.words and want.words <= lw:
                best.append(
                    (
                        len(lw - want.words),
                        Cand(
                            a["suffix"],
                            a["id"],
                            a["name"],
                            a["group"],
                            a["level"],
                            ln,
                            value(ln),
                            a["lines"],
                        ),
                    )
                )
                break
    if not best:
        return [], []
    low = min(x for x, _ in best)
    hit = [c for x, c in best if x == low]
    if want.number is None:
        return sorted(hit, key=lambda c: (-c.value, c.level)), hit
    reach = sorted(
        (c for c in hit if c.value >= want.number), key=lambda c: (c.value, c.level)
    )
    return reach, hit


def solve(
    cands: list[list[Cand]], levels, count, each: int, ok
) -> tuple[int, list[Cand]] | None:
    """The highest item level (of `levels`, highest first) at which one affix of each list can roll together:
    `ok(level, cand)` says it can roll there, `count(level)` is (fewest, most) affixes there, no two of one group,
    at most `each` prefixes and `each` suffixes. Two wishes one affix gives (its two lines) take it once. Each
    list's order is its preference."""
    for lv in levels:
        lo, hi = count(lv)
        here = [[c for c in cs if ok(lv, c)] for cs in cands]
        if any(not h for h in here):
            continue
        got = _pick(here, [], lo, hi, each)
        if got is not None:
            return lv, got
    return None


def _pick(here, chosen, lo, hi, each):
    if len(chosen) == len(here):
        uniq = {(c.suffix, c.id): c for c in chosen}
        return list(uniq.values()) if lo <= len(uniq) <= hi else None
    for c in here[len(chosen)]:
        same = next((x for x in chosen if (x.suffix, x.id) == (c.suffix, c.id)), None)
        if same is None:
            if c.group and any(x.group == c.group for x in chosen):
                continue
            side = {(x.suffix, x.id) for x in chosen if x.suffix == c.suffix}
            if len(side) >= each:
                continue
        got = _pick(here, chosen + [c], lo, hi, each)
        if got is not None:
            return got
    return None
