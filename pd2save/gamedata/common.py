"""Shared helpers of the game-data lookups: name matching, difficulty names, small parsers.

Read-only and pure: everything here works on a loaded `Tables` and never opens a save file.
"""

from __future__ import annotations

import re
from typing import Callable, Iterable, TypeVar

from ..tables import Tables, _int
from ..tooltip import clean

T = TypeVar("T")

DIFFICULTIES = ("normal", "nightmare", "hell")
# Column suffixes the game's tables use per difficulty (MonStats "ResFi", "ResFi(N)", "ResFi(H)";
# MonLvl "HP", "HP(N)", "HP(H)").
DIFF_SUFFIX = ("", "(N)", "(H)")
MAX_RESULTS = 10


def norm(text: str) -> str:
    """Lowercase words only: colour codes, apostrophes and punctuation dropped ("Tal Rasha's
    Guardianship" -> "tal rashas guardianship")."""
    text = clean(text or "").lower().replace("'", "").replace("’", "")
    return " ".join(re.findall(r"[a-z0-9]+", text))


def score(query: str, *names: str) -> int:
    """How well `query` matches the best of `names` (0 = no match). 4 exact, 3 the name starts
    with the query, 2 every query word starts a word of the name, 1 the query is inside it."""
    q = norm(query)
    if not q:
        return 0
    words = q.split()
    best = 0
    for name in names:
        n = norm(name)
        if not n:
            continue
        if n == q:
            return 4
        if n.startswith(q):
            best = max(best, 3)
        elif all(any(w2.startswith(w) for w2 in n.split()) for w in words):
            best = max(best, 2)
        elif q in n:
            best = max(best, 1)
    return best


def best_matches(query: str, items: Iterable[T], names: Callable[[T], tuple],
                 limit: int = MAX_RESULTS) -> tuple[list[T], int]:
    """(best matches, how many matched in all). Only the best score level is kept when it is an
    exact match, so "shako" gives Harlequin Crest's base and not every item with "shako" in it."""
    scored = []
    for i, it in enumerate(items):
        s = score(query, *names(it))
        if s:
            scored.append((-s, i, it))
    scored.sort(key=lambda x: (x[0], x[1]))
    if scored and scored[0][0] == -4:
        scored = [x for x in scored if x[0] == -4]
    return [x[2] for x in scored[:limit]], len(scored)


def difficulty_index(name: str | None) -> int | None:
    """0-2 for normal/nightmare/hell (also n/nm/h, 0-2), None for no difficulty given.
    ValueError for anything else."""
    if name is None or name == "":
        return None
    s = str(name).strip().lower()
    alias = {"n": 0, "norm": 0, "nm": 1, "night": 1, "h": 2, "0": 0, "1": 1, "2": 2}
    if s in alias:
        return alias[s]
    if s in DIFFICULTIES:
        return DIFFICULTIES.index(s)
    raise ValueError(f"unknown difficulty {str(name)[:20]!r} (normal, nightmare or hell)")


def text(t: Tables, key: str) -> str:
    """The string for a table key, cleaned of colour codes; the key itself when the string
    tables lack it."""
    key = (key or "").strip()
    return clean(t.strings.get(key, key)) if key else ""


def num(v: str, default: int = 0) -> int:
    return _int(v, default)
