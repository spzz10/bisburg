"""Every magic prefix and suffix as one table (Forge #1217, D1217.1-D1217.3): the rows of MagicPrefix.txt and
MagicSuffix.txt that PD2's roll can pick, each with its name, its lines at the lowest and highest roll, its affix
level and max level, the level it asks for, the item types it rolls on and is kept off, its group, whether a rare or a
crafted item can have it, and the item levels at which it can roll on each item type of the affix lookup's bases.

Nothing new is ruled here. Which rows can roll and on which base is the affix lookup's (gamedata.affixes `_facts` and
`_legal`, forge.affix_ok: magic-affix-roll-pd2-weights-and-filters, affix-level-from-item-level); the lines are
gamedata.items' (the tooltip's words); the rare column is forge._rare_column_ok; a row's stat search key is the stat
search's own (gamedata.statsearch `_Stats.of`, D992.1). The item levels are worked out per base and item level with
forge.affix_ok's own tests (affixmatch.affix_pieces asks forge.affix_ok the same), and a test checks them against
forge.affix_ok itself.

Pure: works on a loaded Tables and opens nothing else.
"""

from __future__ import annotations

from .. import forge
from ..tables import CLASS_CODES, CLASSES, Tables
from ..tooltip import clean
from . import affixes as A
from . import basepages as BP
from . import items as I
from .statsearch import _Stats

KINDS = ("prefix", "suffix")
QUALITY_CODES = {"magic": 4, "rare": 6, "crafted": 8}


def _mask_spans(mask: int) -> list[list[int]]:
    """The item levels of a bit mask (bit k: item level k + 1) as [first, last] spans, lowest first."""
    out: list[list[int]] = []
    il = 1
    while mask:
        if mask & 1:
            if out and out[-1][1] == il - 1:
                out[-1][1] = il
            else:
                out.append([il, il])
        mask >>= 1
        il += 1
    return out


def _window(alvls: list[int], lvl: int, mx: int) -> int:
    """The item levels (bit mask) at which a base of these affix levels passes the affix's level window, as
    forge._affix_row_ok tests it: level <= affix level, and affix level <= maxlevel when maxlevel is set."""
    m = 0
    for k, al in enumerate(alvls):
        if lvl <= al and not (mx and al > mx):
            m |= 1 << k
    return m


def _socket_mask(t: Tables, code: str) -> int:
    """The item levels at which the base can have a socket (forge.max_sockets > 0): a socket affix's own test."""
    m = 0
    for il in range(1, forge.MAX_LEVEL + 1):
        if forge.max_sockets(t, code, il) > 0:
            m |= 1 << (il - 1)
    return m


def _group_key(t: Tables, code: str) -> tuple:
    """What forge.affix_ok looks at on a base, apart from the affix: its types (Equiv walked), the class only it is
    for, its quality level and magic lvl (the affix level), the item levels it can have a socket at and the qualities
    the affix lookup offers on it. Every base of a key passes the same affixes at every item level."""
    d = t.item(code)
    return (tuple(sorted(A._types(t, code))), forge.wear_class(t, code), d.qlvl, d.magiclvl,
            _socket_mask(t, code), tuple(A._qualities(t, code)))


def _type_link(t: Tables, ty: str, headings: set, base_codes: list[str]) -> str:
    """Where an item type links on /bases: its own heading there, else the page when one of its bases is of the type,
    else nowhere."""
    if ty in headings:
        return f"/bases#type-{ty}"
    return "/bases" if any(t.is_type(c, ty) for c in base_codes) else ""


def table(t: Tables) -> dict:
    """See the module doc. `rows` in table order, prefixes first; `types` the item types of the filter (the affix
    lookup's, gamedata.affixes.index); a row's `ilvls` maps "" (any of them) and each type code it can roll on to the
    item levels it can roll at, as [first, last] spans."""
    key = "_affix_table"
    if key in t._extra:
        return t._extra[key]
    bases = A._bases(t)
    groups: dict[tuple, list[str]] = {}
    for c in bases:
        groups.setdefault(_group_key(t, c), []).append(c)
    # per group: the affix ids of each kind that pass every test but the level window, at some quality of the group
    masks: dict[tuple[bool, int], dict[str, int]] = {}
    for gk, codes in groups.items():
        c = codes[0]
        alvls = A._alvls(t, c)
        types_of = {t.item(x).type.strip() for x in codes}
        sock = gk[4]
        for suffix in (False, True):
            ok: dict[int, tuple] = {}
            for q in gk[5]:
                for f in A._legal(t, suffix, c, None, QUALITY_CODES[q]):
                    ok.setdefault(f[0], f)
            for idx, f in ok.items():
                m = _window(alvls, f[2], f[3])
                if f[6]:   # a socket affix needs a socket at that item level (forge.max_sockets)
                    m &= sock
                if not m:
                    continue
                per = masks.setdefault((suffix, idx), {})
                per[""] = per.get("", 0) | m
                for ty in types_of:
                    per[ty] = per.get(ty, 0) | m
    stats = _Stats(t)
    page_bases = BP._bases(t)
    first: dict[tuple, str] = {}   # the /bases index's headings: per kind, the first type of each name (basepages.index)
    for k in BP.KINDS:
        for c in page_bases:
            d = t.item(c)
            if d.kind == k:
                first.setdefault((k, I._type_name(t, d.type)), d.type.strip())
    headings = set(first.values())
    links: dict[str, str] = {}
    names: dict[str, str] = {}

    def ty_entry(ty: str) -> list[str]:
        if ty not in links:
            links[ty] = _type_link(t, ty, headings, page_bases)
            names[ty] = I._type_name(t, ty)
        return [ty, names[ty], links[ty]]

    rows = []
    counts = {}
    for suffix in (False, True):
        kind = KINDS[suffix]
        facts = A._facts(t, suffix)
        counts[kind] = {"rows": sum(1 for i in range(1, len(t.magic_suffixes if suffix else t.magic_prefixes))
                                    if t.magic_affix(suffix, i) is not None),
                        "listed": len(facts)}
        for f in facts:
            idx, row, lvl, mx, rare, cls, _sock, _inc, _exc = f
            props = I._props(row, A.AFFIX_COLS)
            blk, R = I._block(t, I._Ctx(t, None, None), props)
            e = {"id": idx, "kind": kind, "name": clean(t.magic_affix_name(suffix, idx)),
                 "lines": blk["lines"] or ["(no property the game shows)"],
                 "level": lvl, "maxlevel": mx, "levelreq": A._i(row.get("levelreq")), "group": A._i(row.get("group")),
                 "rare": forge._rare_column_ok(rare, 6) is None, "crafted": forge._rare_column_ok(rare, 8) is None,
                 "magic": forge._rare_column_ok(rare, 4) is None,
                 "itypes": [ty_entry(x) for k in range(1, 8) for x in [row.get(f"itype{k}", "").strip()] if x],
                 "etypes": [ty_entry(x) for k in range(1, 6) for x in [row.get(f"etype{k}", "").strip()] if x]}
            if cls:
                e["class"] = cls
                e["classlevelreq"] = A._i(row.get("classlevelreq"))
            v = A._i(row.get("version"))
            if A.TIER_VERSIONS[0] <= v <= A.TIER_VERSIONS[1]:
                e["map_tier"] = v - 100
            keys = stats.of(R.lo, R.hi)
            if keys:   # the stat search's key of its first line's stat: the combined one first (D1217.2)
                e["stats"] = sorted(keys, key=lambda k: (k[:1].isdigit(), _key_order(k)))
            e["ilvls"] = {ty: _mask_spans(m) for ty, m in sorted(masks.get((suffix, idx), {}).items())}
            rows.append(e)
    ix = A.index(t)
    out = {"rows": rows, "counts": counts,
           "types": [{"code": x["code"], "name": x["name"], "kind": x["kind"], "link": ty_entry(x["code"])[2]}
                     for x in ix["types"]],
           "classes": dict(zip(CLASS_CODES, CLASSES)), "max_ilvl": forge.MAX_LEVEL}
    t._extra[key] = out
    return out


def _key_order(k: str) -> int:
    try:
        return int(k.split(":")[0].rstrip("-"))
    except ValueError:
        return 0
