"""What the bot's online item-find watch list may hold, read from the installed build's tables
(DECISIONS 54). Stdlib only, tables only, no save file is opened.

- `rune_list`: every rune (Misc.txt items of ItemTypes type `rune`, following Equiv as the game
  does) in Misc.txt order, which is the order of the runes' ranks (El r01 ... Zod r33; PD2 rows
  included as the build has them). The bot's default watch list is the runes after Ohm in it.
- `watch_resolve`: one watch-list entry from what the owner typed. The armory the bot reads
  gives each item its base code, its base's item type code and its name (the unique, set item,
  runeword or rare name), so an entry is one of
    {"kind": "code", "value": "<item code>"}       a rune, gem or any base ("Ber", "Monarch")
    {"kind": "name", "value": ["<name>", ...]}     a unique, set item or runeword, every variant
                                                   ("Rainbow Facet" matches all eight); a whole
                                                   set is the names of its items
    {"kind": "type", "value": ["<type code>", ...]}  an item type and every type under it
                                                   ("Jewel", "Charm")
  with a "label" and "what" for the owner. Only an exact name (case, colour codes and
  punctuation ignored; "any " in front and a plural "s" allowed) is taken; otherwise the closest
  names are given back so he can pick one.
"""

from __future__ import annotations

from ..tables import Tables
from ..tooltip import clean
from .common import best_matches, norm, text
from .items import _rw_name, _set_members, _sets_rows

MAX_SUGGESTIONS = 5


def _is_rune(t: Tables, code: str) -> bool:
    return t.is_type(code, "rune")


def rune_list(t: Tables) -> dict:
    runes = [{"code": code, "name": clean(t.item_name(code)), "rank": i}
             for i, code in enumerate(c for c in t.items if _is_rune(t, c))]
    if not runes:
        raise ValueError("the installed tables have no runes (ItemTypes type 'rune')")
    return {"runes": runes}


def _types_under(t: Tables, target: str) -> list[str]:
    """`target` and every ItemTypes code whose Equiv chain reaches it (the game's own rule)."""
    out = []
    for code in t.type_row:
        todo, seen = [code], set()
        while todo:
            ty = todo.pop()
            if not ty or ty in seen:
                continue
            if ty == target:
                out.append(code)
                break
            seen.add(ty)
            todo.extend(t.type_equiv.get(ty, ()))
    return sorted(out)


def _candidates(t: Tables) -> list[tuple[dict, tuple]]:
    """(entry, names it answers to) for everything a watch entry can name."""
    out: list[tuple[dict, tuple]] = []
    for code in t.items:
        name = clean(t.item_name(code))
        what = "rune" if _is_rune(t, code) else "item"
        names = (name, code)
        if what == "rune" and name.lower().endswith(" rune"):
            names += (name[:-5],)  # "Ber" for "Ber Rune"
        out.append(({"kind": "code", "value": code, "label": name, "what": what}, names))
    for kind, rows in (("unique", t.uniques), ("set item", t.sets)):
        for r in rows:
            if (r.get("code" if kind == "unique" else "item") or "").strip():
                name = text(t, r.get("index", ""))
                if name:
                    out.append(({"kind": "name", "value": [name], "label": name, "what": kind}, (name,)))
    for r in _sets_rows(t):
        key = r.get("index", "").strip()
        name = text(t, r.get("name", "")) or key
        pieces = sorted({text(t, t.sets[i].get("index", "")) for i in _set_members(t, key)} - {""})
        if name and pieces:
            out.append(({"kind": "name", "value": pieces, "label": name, "what": "set"}, (name, key)))
    for r in t.runes:
        name = _rw_name(t, r)
        if name:
            out.append(({"kind": "name", "value": [name], "label": name, "what": "runeword"}, (name,)))
    for code, row in t.type_row.items():
        name = (row.get("ItemType") or "").strip()
        if name and code:
            out.append(({"kind": "type", "value": _types_under(t, code), "label": name,
                         "what": "item type"}, (name, code)))
    return out


def _forms(query: str) -> list[str]:
    q = norm(query)
    for lead in ("any ", "all ", "a ", "an "):
        if q.startswith(lead):
            q = q[len(lead):]
            break
    forms = [q]
    if q.endswith("s") and len(q) > 3:
        forms.append(q[:-1])  # "rainbow facets", "jewels"
    return [f for f in forms if f]


def watch_resolve(t: Tables, query: str) -> dict:
    q = str(query or "").strip()
    if not norm(q):
        raise ValueError("give a rune, item, unique, set item, runeword or item type name")
    if len(q) > 80:
        raise ValueError("name too long (80 characters at most)")
    cands = _candidates(t)
    by_kind: dict[str, dict] = {}
    for form in _forms(q):
        for entry, names in cands:
            if any(norm(n) == form for n in names):
                key = entry["what"]
                by_kind.setdefault(key, entry)
        if by_kind:
            break
    if by_kind:
        # One name can be two things ("Jewel" is a base and an item type; a unique can share a
        # runeword's name): the most specific wins, and the others are said.
        order = ("rune", "unique", "set item", "runeword", "set", "item", "item type")
        found = [by_kind[k] for k in order if k in by_kind]
        out = dict(found[0])
        if len(found) > 1:
            out["also"] = [f"{e['label']} ({e['what']})" for e in found[1:]]
        return out
    near, _total = best_matches(q, cands, lambda c: c[1], MAX_SUGGESTIONS)
    seen, close = set(), []
    for entry, _names in near:
        label = f"{entry['label']} ({entry['what']})"
        if label not in seen:
            seen.add(label)
            close.append(label)
    raise ValueError(f"nothing in the installed game is called {q[:60]!r}"
                     + (f"; close: {'; '.join(close)}" if close else ""))
