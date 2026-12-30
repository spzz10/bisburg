"""Players' words for an item's stats and corruption outcomes ("mf", "all res", "+1 skills", "2os"), matched
against the lines pd2save gives for that very item (its rolls, the corruption outcomes it can get).

Nothing here knows a stat by itself: a word only ever chooses among the lines the item really has, so a wrong
match is still a legal change, and the player sees it before anything is written. Pure functions.
"""

from __future__ import annotations

import re

from pd2save.tooltip import clean

from .catalog import normalize_apostrophes

# one spelling per word, on both sides (the player's words and the game's lines)
_NORM = {
    "res": "resist",
    "resi": "resist",
    "resists": "resist",
    "resistance": "resist",
    "resistances": "resist",
    "skills": "skill",
    "sockets": "socket",
    "socketed": "socket",
    "os": "socket",
    "sox": "socket",
    "soc": "socket",
    "socks": "socket",
    "sock": "socket",
    "max": "maximum",
    "dmg": "damage",
    "def": "defense",
    "defence": "defense",
    "str": "strength",
    "dex": "dexterity",
    "vit": "vitality",
    "nrg": "energy",
    "light": "lightning",
    "ltng": "lightning",
    "lite": "lightning",
    "psn": "poison",
    "pois": "poison",
    "attributes": "attribute",
    "stats": "attribute",
    "reduction": "reduced",
    "reduce": "reduced",
    "kills": "kill",
    "item": "items",
    "phys": "physical",
    "resistall": "resist",
    "hp": "life",
    "leech": "stolen",
    "steal": "stolen",
}
# shorthand that stands for several words of a line
_ALIAS = {
    "mf": ("magic", "items"),
    "gf": ("gold",),
    "fcr": ("faster", "cast", "rate"),
    "fhr": ("faster", "hit", "recovery"),
    "frw": ("faster", "run", "walk"),
    "fbr": ("faster", "block", "rate"),
    "ias": ("increased", "attack", "speed"),
    "dr": ("physical", "damage", "taken", "reduced"),
    "pdr": ("physical", "damage", "taken", "reduced"),
    "mdr": ("magic", "damage", "taken", "reduced"),
    "ll": ("life", "stolen"),
    "ml": ("mana", "stolen"),
    "lifesteal": ("life", "stolen"),
    "manasteal": ("mana", "stolen"),
    "cbf": ("cannot", "frozen"),
    "cb": ("crushing", "blow"),
    "ds": ("deadly", "strike"),
    "ow": ("open", "wounds"),
    "ar": ("attack", "rating"),
    "ed": ("enhanced",),
    "allres": ("all", "resist"),
    "allskills": ("all", "skill"),
    "regen": ("replenish", "life"),
    "bo": ("battle", "orders"),
    "bc": ("battle", "command"),
    "bcry": ("battle", "cry"),
    "maek": ("mana", "kill"),
    "laek": ("life", "kill"),
    "edef": ("enhanced", "defense"),
    "edmg": ("enhanced", "damage"),
}
# phrases read as the game's words only when the player's own words match no line: a map's "Magic and Gold Find"
# must be found as said, so these are not in _NORM or _ALIAS
_PHRASES = {
    "magic find": "magic items",
    "gold find": "extra gold",
    "fr": "fire resist",
    "cr": "cold resist",
    "lr": "lightning resist",
    "pr": "poison resist",
    "xp": "experience",
    "exp": "experience",
}
_PHRASE = re.compile(r"\b(?:" + "|".join(_PHRASES) + r")\b")
_FILLER = frozenset(
    (
        "to",
        "of",
        "the",
        "a",
        "an",
        "per",
        "each",
        "after",
        "by",
        "for",
        "with",
        "and",
        "my",
        "on",
        "in",
        "it",
        "me",
        "be",
        "is",
        "its",
        "please",
        "chance",
        "getting",
        "better",
        "increase",
        "plus",
        "corruption",
        "corrupt",
        "corrupted",
        "corrupting",
        "slam",
        "slammed",
        "slamming",
        "random",
        "randomly",
        "mod",
        "roll",
        "rolls",
        "stat",
        "set",
        "make",
        "change",
        "give",
        "put",
        "want",
        "get",
        "that",
        "this",
        "s",
        "merc",
        "mercs",
        "mercenary",
        "into",
        "at",
        "so",
        "has",
        "have",
        "as",
        "from",
        "then",
        "also",
        "one",
        "new",
        "some",
        "can",
        "you",
        "i",
        "wss",
        "worldstone",
        "shard",
        "equip",
        "wear",
        "add",
        "up",
        "value",
        "edit",
        "reroll",
        "rerolled",
        "perfect",
        "low",
        "lowest",
        "seconds",
        "outcome",
        "result",
    )
)


def _is_num(t: str) -> bool:
    return bool(re.fullmatch(r"-?\d+", t))


def _split(text: str) -> list[str]:
    """The text's words and numbers, a number glued to a word apart ("2os" -> "2", "os"), keeping unary minus."""
    s = (
        normalize_apostrophes(clean(str(text or "")))
        .lower()
        .replace("'", "")
        .replace("\u2212", "-")
    )
    return re.findall(r"[a-z]+|(?<![a-z0-9-])-\d+|\d+", s)


def words(text: str) -> list[str]:
    """The stat words of `text`: shorthand written out, one spelling per word, numbers and small words left out."""
    out: list[str] = []
    for t in _split(text):
        if _is_num(t):
            continue
        for w in _ALIAS.get(t, (t,)):
            w = _NORM.get(w, w)
            if w not in _FILLER and w not in out:
                out.append(w)
    return out


def numbers(text: str) -> list[int]:
    return [int(t) for t in _split(text) if _is_num(t)]


def without(text: str, name: str) -> str:
    """`text` without the words of `name` (the request without the item's name: what is left may say a stat)."""
    drop = set(_split(name))
    return " ".join(t for t in _split(text) if t not in drop)


def _has(w: str, pool) -> bool:
    return any(
        p == w or (len(w) >= 4 and p.startswith(w)) or (len(p) >= 4 and w.startswith(p))
        for p in pool
    )


def pick(said: str, cands: list[tuple[object, list[str]]], strict: bool = True) -> list:
    """The ids of the candidates (id, its lines) that `said` names best. One id: that one. None: nothing fits.
    Several: a tie the player must settle.

    strict (the player's own few words for one stat): every word must be about the candidate. Not strict (a
    whole request, read for a stat it may mention): at least half of a candidate's words must be in it.
    Candidates that differ only in their numbers ("Sockets (1)", "Sockets (2)") are one stat: the number the
    player gave chooses, else the biggest.
    Words that fit nothing are tried once more with the phrases of _PHRASES written as the game does."""
    ids = _match(said, cands, strict)
    if ids:
        return ids
    plain = " ".join(_split(said))
    game = _PHRASE.sub(lambda m: _PHRASES[m[0]], plain)
    return _match(game, cands, strict) if game != plain else []


def _match(said: str, cands: list[tuple[object, list[str]]], strict: bool) -> list:
    """`pick` for the words exactly as given."""
    sw = words(said)
    if not sw:
        return []
    scored = []
    for cid, lines in cands:
        lw: list[str] = []
        for line in lines:
            lw += [w for w in words(line) if w not in lw]
        if not lw:
            continue
        hit = [w for w in sw if _has(w, lw)]
        got = sum(1 for w in lw if _has(w, sw))
        if not got or (strict and len(hit) != len(sw)):
            continue
        scored.append(
            (
                got / len(lw),
                len(hit),
                cid,
                tuple(sorted(lw)),
                [n for line in lines for n in numbers(line)],
            )
        )
    if not scored:
        return []
    best = max(s[:2] for s in scored)
    if not strict and best[0] < 0.5:
        return []
    top = [s for s in scored if s[:2] == best]
    if (
        len({s[3] for s in top}) == 1 and len(top) > 1
    ):  # the same stat with different numbers
        want = numbers(said)
        named = [s for s in top if any(n in s[4] or -n in s[4] for n in want)]
        top = (
            named[:1] if named else [max(top, key=lambda s: sum(abs(x) for x in s[4]))]
        )
    return [s[2] for s in top]
