"""Find anywhere: one index of every item on every character and in the shared stash.

Read-only. Builds a flat list of entries (one per item, socketed gems/runes/jewels included,
plus one per non-zero shared-stash currency counter) and matches a query against item names.
Nothing here opens or writes a file; `SaveManager.op_find` feeds it parsed saves.

Matching: every word of the query must start a word of the entry's name, base name, code or
quality ("ist" finds the Ist Rune but not Wristguards; "shako" finds Harlequin Crest (Shako)). A plural
of a whole word matches it too ("runes" finds the Ist Rune but not a Runner).

Roll quality (DECISIONS 49): each matched item gets its variable rolls' lines with their legal ranges
(`roll_lines`) and, behind the scenes, its mean position in range (`roll_quality`, 0 worst .. 1
perfect). Results can be sorted by it (`sort`: "best" or "worst" rolls first) and filtered (`rolls`:
"variable" = has a variable roll, "perfect" = every roll perfect, "worst" = a roll at its worst end).
With a roll filter the query may be empty: every item that passes.
"""

from __future__ import annotations

import re

from .items import (
    EQUIP_SLOTS,
    FLAG_ETHEREAL,
    FLAG_RUNEWORD,
    MODE_BELT,
    MODE_EQUIPPED,
    MODE_STORED,
    PAGE_CUBE,
    PAGE_INVENTORY,
    PAGE_STASH,
    QUALITY,
    Item,
)
from .tooltip import clean

MAX_RESULTS = 300
SORTS = ("match", "best", "worst")
_APOSTROPHES = re.compile("[\u2018\u2019\u02bc\u2032]")  # typed or pasted for a plain '
ROLL_FILTERS = ("any", "variable", "perfect", "worst")
_CONTAINERS = {PAGE_INVENTORY: "inventory", PAGE_CUBE: "cube", PAGE_STASH: "stash"}


def _words(s: str) -> list[str]:
    out, cur = [], []
    for ch in _APOSTROPHES.sub("'", s.lower()):
        if ch.isalnum() or ch == "'":
            cur.append(ch)
        elif cur:
            out.append("".join(cur))
            cur = []
    if cur:
        out.append("".join(cur))
    return [w.replace("'", "") for w in out]


def _singulars(w: str) -> tuple[str, ...]:
    """The singular forms a lower-cased query word may have ("runes": "run" and "rune")."""
    out = []
    if len(w) > 4 and w.endswith("ies"):
        out.append(w[:-3] + "y")
    if len(w) > 4 and w.endswith("es"):
        out.append(w[:-2])
    if len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
        out.append(w[:-1])
    return tuple(out)


def _all_match(q: list[str], hay: list[str]) -> bool:
    """Every query word starts a word of `hay`, or is the plural of a whole one."""
    return all(
        any(h.startswith(w) for h in hay) or any(s in hay for s in _singulars(w))
        for w in q
    )


def _place(it: Item, shared: bool, section: str) -> dict:
    """Where an item is: container, tab (shared stash), x/y or equipment slot."""
    if section != "items":  # mercenary, corpse or golem: shown by name, not on a grid
        loc: dict = {"container": section}
        if (
            section != "golem"
            and it.mode == MODE_EQUIPPED
            and it.location < len(EQUIP_SLOTS)
        ):
            loc["slot"] = EQUIP_SLOTS[it.location]
        return loc
    if it.mode == MODE_STORED:
        if shared:
            return {"container": "shared", "tab": it.location, "x": it.x, "y": it.y}
        return {
            "container": _CONTAINERS.get(it.page, f"page {it.page}"),
            "x": it.x,
            "y": it.y,
        }
    if it.mode == MODE_EQUIPPED:
        return {
            "container": "equipped",
            "slot": EQUIP_SLOTS[it.location]
            if it.location < len(EQUIP_SLOTS)
            else str(it.location),
        }
    if it.mode == MODE_BELT:
        return {"container": "belt", "x": it.x}
    return {"container": f"mode {it.mode}"}


def _entry(t, it: Item) -> dict:
    base = clean(t.item_name(it.code)) if it.code else ""
    name = clean(it._name(t, base))
    bdef = t.item(it.code) if it.code else None
    e = {
        "code": it.code.strip(),
        "name": name,
        "base": base,
        "quality": "normal" if it.compact else QUALITY.get(it.quality, ""),
    }
    if it.flag(FLAG_RUNEWORD):
        e["quality"] = "runeword"
    if it.flag(FLAG_ETHEREAL):
        e["ethereal"] = True
    if it.quantity is not None:
        e["quantity"] = it.quantity
    e["w"], e["h"] = (bdef.width, bdef.height) if bdef else (1, 1)
    e["inv"] = it.picture(t)
    return e


def index_items(
    t,
    owner: str,
    items: list[Item],
    keys: list[str] | None,
    shared: bool = False,
    section: str = "items",
    level: int | None = None,
) -> list[dict]:
    """Entries for one item list. `keys` are the web/bot item keys (ops.item_keys) for the
    main list, None for the mercenary and corpse lists (not selectable). `level`: the owner's
    level, for per-level lines (None for the shared stash and the mercenary)."""
    out = []
    for i, it in enumerate(items):
        e = dict(
            _entry(t, it),
            owner=owner,
            **_place(it, shared, section),
            _item=it,
            _level=level,
        )
        if keys is not None:
            e["key"] = keys[i]
        out.append(e)
        for child in it.children:
            c = dict(
                _entry(t, child),
                owner=owner,
                **_place(it, shared, section),
                socketed_in=e["name"],
                _item=child,
                _level=None,
            )
            if keys is not None:
                c["key"] = keys[i]  # the parent: that is what the grid can select
            out.append(c)
    return out


def index_currency(t, counts: dict[str, int], owner: str = "shared") -> list[dict]:
    """Shared-stash currency counters (runes, gems, keys, maps...) that are not zero; `owner` "shared" or
    "hc shared" (the hardcore stash's)."""
    out = []
    for code, n in counts.items():
        if n:
            d = t.item(code)
            out.append(
                {
                    "code": code,
                    "name": clean(t.item_name(code)),
                    "quality": "normal",
                    "owner": owner,
                    "container": "currency",
                    "count": n,
                    "w": d.width if d else 1,
                    "h": d.height if d else 1,
                    "inv": d.invfile if d else "",
                }
            )
    return out


def _score(e: dict, q: list[str], qs: str) -> int | None:
    """None = no match; lower = better: exact name, name starts with the query, all words in the
    name, words found in base/code/quality only."""
    name_words = _words(e["name"])
    hay = (
        name_words
        + _words(e.get("base", ""))
        + [e["code"].lower(), e.get("quality", "")]
    )
    if not _all_match(q, hay):
        return None
    name = e["name"].lower()
    if name == qs or e["code"].lower() == qs:
        return 0
    if name.startswith(qs):
        return 1
    if _all_match(q, name_words):
        return 2
    return 3


def _rolls(t, e: dict) -> None:
    """Add the entry's roll lines and roll quality (once), from its item."""
    if "_done" in e:
        return
    e["_done"] = True
    it = e.get("_item")
    rq = it.roll_ranges(t, e.get("_level")) if it is not None else None
    if not rq:
        return
    lines = []
    shown = it.describe(t, e.get("_level"), rolls=False)
    for ln, r in zip(shown.get("lines") or [], rq.get("line_rolls") or []):
        if r:
            lines.append(dict(r, line=ln))
    for n, (grp, rr) in enumerate(
        zip(shown.get("set_lines") or [], rq.get("set_line_rolls") or []), 1
    ):
        for ln, r in zip(grp, rr):
            if r:
                lines.append(dict(r, line=f"Set bonus {n}: {ln}"))
    if rq.get("defense_roll"):
        lines.insert(0, dict(rq["defense_roll"], line=f"Defense {it.defense}"))
    e["roll_lines"] = lines
    for k in ("roll_quality", "rolls_variable", "rolls_perfect", "rolls_worst"):
        e[k] = rq[k]


def _passes(e: dict, rolls: str) -> bool:
    n = e.get("rolls_variable", 0)
    if rolls == "variable":
        return n > 0
    if rolls == "perfect":
        return n > 0 and e.get("rolls_perfect") == n
    if rolls == "worst":
        return e.get("rolls_worst", 0) > 0
    return True


def _public(e: dict) -> dict:
    return {k: v for k, v in e.items() if not k.startswith("_")}


def search(
    entries: list[dict],
    query: str,
    limit: int = MAX_RESULTS,
    t=None,
    sort: str = "match",
    rolls: str = "any",
    owners=None,
) -> dict:
    """Matches, best first; equal scores keep owner, then the order the items are stored in. With
    tables `t` the matches carry their roll lines; `sort` "best"/"worst" orders by roll quality (items
    without a variable roll last), `rolls` filters (see the module doc). `owners`: only these owners'
    items, chosen before the sort, and up to `limit` of each owner (a character's own charms are not
    crowded out by the dozens its mules or the shared stash hold)."""
    q = _words(query)
    if not q and rolls == "any":
        return {"query": query, "results": [], "total": 0}
    qs = " ".join(q)
    hits = []
    for n, e in enumerate(entries):
        if owners is not None and e["owner"] not in owners:
            continue
        s = _score(e, q, qs) if q else 3
        if s is None:
            continue
        if t is not None and (rolls != "any" or sort != "match"):
            _rolls(t, e)
            if not _passes(e, rolls):
                continue
        hits.append((s, e["owner"].lower(), n, e))
    if sort in ("best", "worst"):
        sign = -1 if sort == "best" else 1
        hits.sort(
            key=lambda h: (
                ("roll_quality" not in h[3], sign * h[3].get("roll_quality", 0)) + h[:3]
            )
        )
    else:
        hits.sort(key=lambda h: h[:3])
    if owners is None:
        top = [h[3] for h in hits[:limit]]
    else:
        kept: dict[str, int] = {}
        top = []
        for h in hits:
            o = h[3]["owner"]
            if kept.get(o, 0) < limit:
                kept[o] = kept.get(o, 0) + 1
                top.append(h[3])
    if t is not None:
        for e in top:
            _rolls(t, e)
    return {"query": query, "results": [_public(e) for e in top], "total": len(hits)}
