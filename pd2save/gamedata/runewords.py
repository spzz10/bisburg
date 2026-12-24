"""The runeword reference (Forge #847, D847.1-D847.5): every runeword the installed build makes, the runes it
takes in order, the item types it can be made in, its level requirement and every property with its roll range,
and the bases it fits, sorted best first by `SORT_RULE`.

From the installed build's tables only: Runes.txt (a row is made only when its `complete` is 1, the forge's rule),
Gems.txt (what the socketed runes add by the base's kind), Armor/Weapons/Misc.txt and ItemTypes.txt (the bases,
their numbers and their sockets). The property lines and ranges are pd2save.gamedata.items' (the tooltip's
words, rendered at the lowest and highest roll). Which row a base takes is the game's own pick: the first enabled
row with the same runes whose types take the base (forge.game_runeword_id, D2Common
ITEMS_GetRunesTxtRecordFromItem), so a name with several rows (Spirit in swords and shields, Spirit in staves)
shows each row with the bases the game gives it.

Pure: works on a loaded Tables and opens nothing else.
"""

from __future__ import annotations

import re

from .. import forge
from ..tables import Tables
from ..tooltip import GEM_SLOTS, clean
from . import dropfinder
from . import items as I
from . import stock_runes
from .common import num

# Socket brackets of ITEMS_GetMaxSockets (forge.max_sockets): MaxSock1 up to item level 25, MaxSock25 for
# 26-40, MaxSock40 from 41. The lowest item level of each bracket.
SOCKET_LEVELS = (1, 26, 41)
# Ethereal (brain entry ethereal-roll-set-items-and-plus-25-percent, verified-test, D847.4): PD2 sets an ethereal
# item's base defence or damage to 5 x base // 4 and keeps the base's full durability. A vendor never repairs an
# ethereal item (brain entry vendor-repair-refuses-ethereal, D863.1). Rep-dur gives a broken item no point, ethereal
# or not (brain entry rep-dur-restores-ethereal-durability, D869.2), so the rule says so (D877.1).
ETHEREAL = (5, 4)
SELF_REPAIR = (
    "indestruct",
    "rep-dur",
)  # Properties.txt: Indestructible (func 20), regenerates durability

SORT_RULE = (
    "Weapons first, by average base damage (two-handed damage for a weapon that has it, else one-handed), "
    "highest first; then armour, helms and shields by highest base defence. Equal ones: less strength plus "
    "dexterity needed first, then a lower level needed, then the name."
)
ETHEREAL_RULE = (
    "Ethereal raises a base's defence or damage by a quarter (5/4, PD2's code) and keeps its full "
    "durability. “Yes”: the item can be ethereal and the runeword or its runes make it indestructible "
    "or repair it, so the quarter comes free; but repair (rep-dur) never mends a broken item, so one that "
    "wears faster than it repairs breaks for good. “Wears”: it can be ethereal but nothing on it repairs it, "
    "and no vendor repairs an ethereal item (PD2's code), so it wears out and breaks. “No”: this base "
    "can never be ethereal."
)
SOCKET_RULE = (
    "Sockets: the most a base of each item level can have (ItemTypes MaxSock1 up to level 25, "
    "MaxSock25 for 26-40, MaxSock40 from 41, never more than the base's own gemsockets or its size). "
    "“Item level” is the lowest at which the base can have the runeword's sockets."
)
BASE_FIELDS = ("code", "item_level", "ethereal")
_SLUG = re.compile(r"[^a-z0-9]+")


def slug(name: str) -> str:
    """The page address of a runeword name: "Ancient's Pledge" -> "ancients-pledge"."""
    return _SLUG.sub("-", clean(name).lower().replace("'", "").replace("’", "")).strip(
        "-"
    )


def enabled(r: dict) -> bool:
    return r.get("complete", "").strip() == "1" and bool(forge.runes_of(r))


def _types(r: dict, col: str, n: int) -> list[str]:
    return [
        r.get(f"{col}{i}", "").strip()
        for i in range(1, n + 1)
        if r.get(f"{col}{i}", "").strip()
    ]


def sockets_by_level(t: Tables, code: str) -> list[int]:
    return [forge.max_sockets(t, code, lv) for lv in SOCKET_LEVELS]


def socket_level(t: Tables, code: str, n: int) -> int | None:
    """The lowest item level at which `code` can have `n` sockets; None if never."""
    for lv in SOCKET_LEVELS:
        if forge.max_sockets(t, code, lv) >= n:
            return lv
    return None


def by_runes(t: Tables) -> dict:
    """The enabled Runes.txt rows by their runes, each list in row order: what `game_row` walks (D976.2). Made once
    by a caller that asks `game_row` for many bases."""
    out: dict = {}
    for i, r in enumerate(t.runes):
        if enabled(r):
            out.setdefault(tuple(forge.runes_of(r)), []).append(i)
    return out


def game_row(
    t: Tables, runes: list[str], code: str, rows: dict | None = None
) -> int | None:
    """The Runes.txt row the game makes from `runes` in base `code`: the first enabled row with those runes whose
    types take the base (forge.game_runeword_id's walk). rows: `by_runes(t)`, for a caller that asks often."""
    if not isinstance(
        runes, list
    ):  # the walk compares lists: anything else matches no row
        return None
    for i in (by_runes(t) if rows is None else rows).get(tuple(runes), ()):
        if forge.runeword_bases_ok(t, t.runes[i], code):
            return i
    return None


def candidate_bases(t: Tables) -> list[str]:
    """Bases a runeword can be made in at all: normal-quality gear or quivers the game drops (Armor/Weapons/Misc
    `spawnable` above 0, read as the game reads it: a blank cell counts as 0) that can have a socket. A table set
    without the `spawnable` column keeps every base."""
    out = []
    for code, d in t.items.items():
        if (
            not d.gemsockets
            or not forge.forgeable_base(t, code)
            or not forge.normal_allowed(t, code)
        ):
            continue
        row = I._raw_base(t, code)
        if "spawnable" in row and num(row["spawnable"]) <= 0:
            continue
        if forge.max_sockets(t, code, 99) < 1:
            continue
        out.append(code)
    return out


def _main_number(b: dict) -> float:
    if b["kind"] == "weapon":
        dmg = b.get("damage") or {}
        lo, hi = (
            dmg.get("two_hand") or dmg.get("one_hand") or dmg.get("throw") or (0, 0)
        )
        return (lo + hi) / 2
    return (b.get("defense") or (0, 0))[1]


def sort_key(b: dict) -> tuple:
    """SORT_RULE as a key: weapons, then the rest; the main number highest first; then str + dex, level, name."""
    return (
        0 if b["kind"] == "weapon" else 1,
        -_main_number(b),
        b.get("req_str", 0) + b.get("req_dex", 0),
        b.get("req_level", 0),
        b["name"],
    )


def base_entry(t: Tables, code: str) -> dict:
    """A base's numbers for the table: what makes it a good runeword base."""
    full = I._base(t, code)
    d = t.item(code)
    b: dict = {
        "code": code,
        "name": full["name"],
        "kind": d.kind,
        "type": full["type"],
        "tier": full.get("tier") or "",
        "req_level": d.levelreq,
        "req_str": d.reqstr,
        "req_dex": d.reqdex,
        "qlvl": full.get("qlvl", 0),
        "sockets": sockets_by_level(t, code),
        "gemsockets": d.gemsockets,
        "ethereal_ok": forge.can_be_ethereal(t, code),
        "type_code": d.type.strip(),
    }
    for k in ("damage", "defense", "block", "two_handed", "one_or_two_handed"):
        if k in full:
            b[k] = full[k]
    if d.kind == "weapon":
        b["speed"] = full.get("speed", 0)
    elif full.get("speed"):
        b["speed"] = full["speed"]
    b["class"] = forge.wear_class(t, code)
    return b


def _gem_slot(t: Tables, code: str) -> int:
    return t.item(code).gemapplytype


def _self_repairs(
    t: Tables, r: dict, runes: list[str], slots: set[int]
) -> dict[int, bool]:
    """By gemapplytype: whether the runeword's own properties, or its runes' Gems.txt mods there, make the item
    indestructible or repair it."""
    own = any(r.get(f"T1Code{i}", "").strip() in SELF_REPAIR for i in range(1, 8))
    out = {}
    for s in slots:
        col = ("weaponMod", "helmMod", "shieldMod")[s] if 0 <= s < 3 else ""
        gem = False
        for x in runes:
            g = t.gems.get(x) or {}
            gem = gem or any(
                g.get(f"{col}{i}Code", "").strip() in SELF_REPAIR for i in range(1, 4)
            )
        out[s] = own or gem
    return out


def is_rune(t: Tables, code: str) -> bool:
    d = t.item(code)
    return d is not None and d.type.strip() == "rune"


def rune_upgrades(t: Tables) -> dict:
    """rune code -> the CubeMain rows that make it from items alone (D1024.3): each {"row", "inputs": [{code, name,
    qty}], "ladder"?}. A row counts when it is enabled, its output is the rune itself (no qualifier), and every input
    is an item code (the game's input parser tries an item type first, so a type code such as "gem0" is no item
    here and the row is left out). A row's `description` is only a comment; the inputs are what the game reads, so a
    description's "+ 1 chipped amethyst" that no input column names asks for nothing. Rows with an op or a class
    condition are left out. Repeats (the same inputs for the same rune) are kept once, the first."""
    from . import cube as C

    out: dict = {}
    for i, r in enumerate(t.extra("CubeMain.txt")):
        if (
            num(r.get("enabled", "")) == 0
            or r.get("op", "").strip()
            or r.get("class", "").strip()
        ):
            continue
        o = C._split(r.get("output", ""))
        if (
            len(o) != 1
            or not is_rune(t, o[0])
            or any(r.get(c, "").strip() for c in ("output b", "output c"))
        ):
            continue
        ins, ok = [], True
        for col in C.INPUTS:
            parts = C._split(r.get(col, ""))
            if not parts or not parts[0]:
                continue
            code, qty = parts[0], 1
            for q in parts[1:]:
                k, _, v = q.partition("=")
                if k.strip() == "qty":
                    qty = num(v, 1)
                elif k.strip():
                    ok = False
            if code in t.type_row or t.item(code) is None:
                ok = False
            ins.append(
                {
                    "code": code,
                    "name": clean(t.item_name(code)) if t.item(code) else code,
                    "qty": qty,
                }
            )
        if not ok or not ins:
            continue
        rec: dict = {"row": i + 1, "inputs": ins}
        if num(r.get("ladder", "")):
            rec["ladder"] = num(r.get("ladder", ""))
        got = out.setdefault(o[0], [])
        if all(x["inputs"] != ins for x in got):
            got.append(rec)
    return out


def pd2_only(r: dict) -> bool:
    """A row the stock 1.13c game does not make: no stock row of its Name has `complete` 1 (D1024.2)."""
    return r.get("Name", "").strip() not in stock_runes.ROWS


def runewords(t: Tables) -> dict:
    """Every enabled runeword, grouped by its name, each row with its bases (sorted by SORT_RULE), and the bases'
    numbers once. See the module doc."""
    cands = candidate_bases(t)
    bases: dict[str, dict] = {}
    groups: dict[str, dict] = {}
    order: list[str] = []
    rows = by_runes(t)
    for idx, r in enumerate(t.runes):
        if not enabled(r):
            continue
        rw = I._runeword(t, idx)
        runes = forge.runes_of(r)
        n = len(runes)
        fits = []
        for code in cands:
            if (
                not forge.runeword_bases_ok(t, r, code)
                or socket_level(t, code, n) is None
            ):
                continue
            if (
                game_row(t, runes, code, rows) != idx
            ):  # the game makes an earlier row of these runes in this base
                continue
            if code not in bases:
                bases[code] = base_entry(t, code)
            fits.append(code)
        fits.sort(key=lambda c: sort_key(bases[c]))
        repairs = _self_repairs(t, r, runes, {_gem_slot(t, c) for c in fits})
        version = {
            "row": idx,
            "key": rw["key"],
            "runes": [{"code": c, "name": nm} for c, nm in zip(runes, rw["runes"])],
            "sockets": n,
            "types": rw["allowed"],
            "type_codes": _types(r, "itype", 6),
            "excluded": rw.get("excluded", []),
            "req_level": rw["req_level"],
            "lines": rw.get("lines", []),
            "rune_bonuses": rw.get("rune_bonuses", {}),
            # [code, lowest item level for the sockets, ethereal "yes" / "wears" / "no"] (BASE_FIELDS)
            "bases": [
                [
                    c,
                    socket_level(t, c, n),
                    ("yes" if repairs.get(_gem_slot(t, c)) else "wears")
                    if bases[c]["ethereal_ok"]
                    else "no",
                ]
                for c in fits
            ],
        }
        for k in (
            "table_req_level",
            "req_level_skill",
        ):  # a skill it gives raises the level (D1099.1)
            if k in rw:
                version[k] = rw[k]
        for k in ("unrendered", "not_shown", "notes"):
            if rw.get(k):
                version[k] = rw[k]
        if pd2_only(r):  # D1024.2
            version["pd2_only"] = True
        if num(r.get("server", "")):  # the base game's ladder-only column (D1024.2)
            version["ladder_only"] = True
        why = forge._usable_runeword(t, r)
        if why:
            version["forge_unavailable"] = why
        s = slug(rw["name"])
        if s not in groups:
            groups[s] = {"slug": s, "name": rw["name"], "versions": []}
            order.append(s)
        groups[s]["versions"].append(version)
    out = [groups[s] for s in sorted(order, key=lambda s: groups[s]["name"].lower())]
    from . import basepages as BP  # basepages imports this module

    page_slugs = BP.slugs(t)
    for c, b in bases.items():  # each base's own page (D1024.4)
        if c in page_slugs:
            b["slug"] = page_slugs[c]
    from . import rollcheck  # rollcheck imports this module

    rolls = rollcheck.refs(t)
    for g in out:
        vs = g["versions"]
        g["rolls"] = (
            f"runeword:{g['slug']}" in rolls
        )  # D1323.1: the roll checker lists it: its page links there
        g["sockets"] = sorted({v["sockets"] for v in vs})
        g["req_level"] = min(v["req_level"] for v in vs)
        low = [v for v in vs if v["req_level"] == g["req_level"]]
        if all(
            "table_req_level" in v for v in low
        ):  # every version that asks least is raised by a skill (D1099.1)
            g["table_req_level"] = min(v["table_req_level"] for v in low)
        g["base_types"] = sorted({bases[b[0]]["type"] for v in vs for b in v["bases"]})
        if all(v.get("pd2_only") for v in vs):
            g["pd2_only"] = True
    runes_used = sorted(
        {
            (x["code"], x["name"])
            for g in out
            for v in g["versions"]
            for x in v["runes"]
        },
        key=lambda cn: (num(cn[0][1:]) if cn[0][1:].isdigit() else 999, cn[0]),
    )
    return {
        "runewords": out,
        "bases": bases,
        "count": len(out),
        "base_fields": list(BASE_FIELDS),
        # each rune's drop finder page (D854.4)
        "runes": [
            {"code": c, "name": nm, "drops": dropfinder.item_slug(t, c)}
            for c, nm in runes_used
        ],
        "rune_upgrades": rune_upgrades(t),
        "stock_source": stock_runes.SOURCE,  # the rune finder (D1024.2, D1024.3)
        "base_types": sorted({b["type"] for b in bases.values()}),
        "slots": [GEM_SLOTS[i] for i in range(len(GEM_SLOTS))],
        "sort_rule": SORT_RULE,
        "ethereal_rule": ETHEREAL_RULE,
        "socket_rule": SOCKET_RULE,
    }


def best_base(
    t: Tables, row: int, cls: str, level: int, strength: int, dexterity: int
) -> dict:
    """The base a "Try it on" puts runeword row `row` in (Forge #935, D935.1): the first of the row's bases in the
    runeword page's own order (SORT_RULE) that a character of class code `cls` ("ama", ...), `level`, `strength`
    and `dexterity` can use: the base's class, its level requirement or the runeword's (the higher), its strength
    and its dexterity (plain, not ethereal). When none is, the first the class can use (the what-if then says
    which requirement it misses). {"code", "name", "kind", "type", "qlvl", "levelreq", "gemsockets",
    "ethereal_ok", "met", "why"}; ValueError for a row that is not an enabled runeword or has no base."""
    if (
        not isinstance(row, int)
        or isinstance(row, bool)
        or not 0 <= row < len(t.runes)
        or not enabled(t.runes[row])
    ):
        raise ValueError(f"no runeword row {row}")
    r = t.runes[row]
    runes = forge.runes_of(r)
    n = len(runes)
    rows = by_runes(t)
    fits = [
        c
        for c in candidate_bases(t)
        if forge.runeword_bases_ok(t, r, c)
        and socket_level(t, c, n) is not None
        and game_row(t, runes, c, rows) == row
    ]
    entries = {c: base_entry(t, c) for c in fits}
    fits.sort(key=lambda c: sort_key(entries[c]))
    rwi = I._runeword(t, row)
    rw_level = rwi["req_level"]
    mine = [c for c in fits if forge.wear_class(t, c) in ("", cls)]
    if not mine:
        raise ValueError(f"{rwi['name']} has no base a {cls} character can use")

    def needs(c: str) -> dict:
        b = entries[c]
        return {
            "level": max(b["req_level"], rw_level),
            "strength": b["req_str"],
            "dexterity": b["req_dex"],
        }

    have = {"level": level, "strength": strength, "dexterity": dexterity}
    ok = [c for c in mine if all(v <= have[k] for k, v in needs(c).items())]
    code = (ok or mine)[0]
    b = entries[code]
    out = {
        "code": code,
        "name": b["name"],
        "kind": b["kind"],
        "type": b["type_code"],
        "qlvl": b["qlvl"],
        "levelreq": b["req_level"],
        "gemsockets": b["gemsockets"],
        "ethereal_ok": b["ethereal_ok"],
        "met": bool(ok),
    }
    if ok:
        out["why"] = (
            f"the best of the runeword's {len(fits)} bases, in the runeword page's order, that the character "
            "can use (class, level, strength, dexterity)"
        )
    else:
        miss = [f"{k} {v}" for k, v in needs(code).items() if v > have[k]]
        out["why"] = (
            f"no base of the runeword's {len(fits)} is usable yet; the best the class can use, which needs "
            + ", ".join(miss)
        )
    return out
