"""The item base pages (Forge #991, D991.1-D991.5): one page per weapon and armour base, under an index.

A page shows a base's numbers from Weapons.txt / Armor.txt (`items.item_lookup`'s own base entry), the same numbers
ethereal, the most sockets it can have at each item level, its normal -> exceptional -> elite tiers with the cube
recipes that move an item up, and the runewords, uniques and set items made on it.

Every number rests on the tables or on a verified brain entry (D991.2):

- Larzuk's socket quest by quality and item level, entry larzuk-socket-quest-count-by-quality (D1000.2);
- sockets by item level: forge.max_sockets (ItemTypes MaxSock1 / 25 / 40, gemsockets, the base's size), entry
  property-func-14-socket-count; a drop's sockets: at most 3 / 4 / 6 by difficulty, normal and superior items only,
  entry drop-sockets-only-normal-and-superior;
- ethereal: which bases can be (forge.can_be_ethereal), x 5/4 base damage and defense and the full durability, entry
  ethereal-roll-set-items-and-plus-25-percent; 10 less strength and dexterity needed (baserank._requirements, the
  sheet's rule), entry item-description-box-requirement-lines, pinned by this card's test;
- the upgrade: CubeMain's "useitem" rows with "exc" / "eli" whose first input takes the base; what an upgrade keeps,
  entry cube-upgrade-rerolls-base (unique and set items; for other qualities the page names the recipe only);
- runewords: the runeword reference's rule (D847.1): the Runes.txt row the game makes in the base, with the
  sockets the base can have; uniques and set items: UniqueItems `code`, SetItems `item`, as the drop finder lists them.

What is not read stays off the page and is said (`GAPS`). Pure: works on a loaded Tables and opens nothing else.
"""

from __future__ import annotations

from .. import forge
from ..items import ethereal_defense
from ..tables import CLASS_CODES, CLASSES, Tables
from ..tooltip import clean
from . import affixes as AF
from . import baserank as BR
from . import dropfinder as DF
from . import drops as D
from . import dropsockets as DS
from . import items as I
from . import runewords as RW
from .common import num

SLUG_MAX = 60
KINDS = ("weapon", "armor")
KIND_NAMES = {"weapon": "Weapons", "armor": "Armour"}
TIERS = ("normal", "exceptional", "elite")
# The item level brackets of ITEMS_GetMaxSockets (runewords.SOCKET_LEVELS: 1, 26, 41), shown as ranges.
BRACKETS = ((1, 25), (26, 40), (41, 99))
# A drop's random sockets: at most 3 in Normal, 4 in Nightmare, 6 in Hell, normal and superior items only
# (brain entry drop-sockets-only-normal-and-superior, verified-test; its values, through dropsockets).
DROP_SOCKET_CAP = tuple(zip(("Normal", "Nightmare", "Hell"), DS.DIFFICULTY_CAP))
# Larzuk's socket quest (brain entry larzuk-socket-quest-count-by-quality, verified-test): a normal or superior
# item gets its max sockets, a magic one 1 to at most LARZUK_MAGIC_MOST at random, any other quality LARZUK_OTHER.
LARZUK_MAGIC_MOST = 2
LARZUK_OTHER = 1
QUALITIES = ((2, "normal or superior"), (4, "magic"), (6, "rare"), (7, "unique"), (5, "set"))
ETHEREAL = RW.ETHEREAL    # (5, 4): brain entry ethereal-roll-set-items-and-plus-25-percent
ENTRIES = {
    "sockets": "property-func-14-socket-count",
    "drop_sockets": "drop-sockets-only-normal-and-superior",
    "larzuk": "larzuk-socket-quest-count-by-quality",
    "ethereal": "ethereal-roll-set-items-and-plus-25-percent",
    "ethereal_requirements": "item-description-box-requirement-lines",
    "upgrade": "cube-upgrade-rerolls-base",
}
GAPS = (
    "The defense an upgraded armour keeps is its place in the old range (the cube upgrade notes), so the upgrade "
    "tiers' defense on this page is each base's own range, not an upgraded item's.",
)


def _bases(t: Tables) -> list[str]:
    """Every weapon and armour base a drop can make (Items `spawnable` 1, as the affix lookup's bases, D905.2), not a
    quest item and not a throwing potion (ItemTypes tpot: a consumable, nothing to socket or upgrade),
    in the order of the index: kind, type, then tier and quality level."""
    key = "_base_pages"
    if key not in t._extra:
        codes = [c for c, d in t.items.items() if d.kind in KINDS and not d.quest and not t.is_type(c, "tpot")
                 and num(I._raw_base(t, c).get("spawnable", "")) > 0 and clean(t.item_name(c))]
        codes.sort(key=lambda c: (KINDS.index(t.item(c).kind), I._type_name(t, t.item(c).type),
                                  _tier_index(t, c), num(I._raw_base(t, c).get("level", "")), clean(t.item_name(c)),
                                  c))
        t._extra[key] = codes
    return list(t._extra[key])


def _tier_index(t: Tables, code: str) -> int:
    tier = I._tier(I._raw_base(t, code), code)
    return TIERS.index(tier) if tier in TIERS else 0


def slugs(t: Tables) -> dict[str, str]:
    """code -> the page's address part: its name's slug; a later base with the same name adds -2, -3 (index order)."""
    key = "_base_page_slugs"
    if key not in t._extra:
        seen: dict[str, int] = {}
        out = {}
        for c in _bases(t):
            s = DF.slug(t.item_name(c))[:SLUG_MAX].strip("-") or DF.slug(c) or "base"
            if s in seen:
                seen[s] += 1
                s = f"{s[:SLUG_MAX - 4].strip('-')}-{seen[s]}"
            seen.setdefault(s, 1)
            out[c] = s
        t._extra[key] = out
    return dict(t._extra[key])


def code_of(t: Tables, slug: str) -> str | None:
    return next((c for c, s in slugs(t).items() if s == slug), None)


def index(t: Tables) -> dict:
    """The bases by kind and type, each with its address, tier, level needed and most sockets."""
    sl = slugs(t)
    kinds = []
    for k in KINDS:
        types: dict[str, list] = {}
        codes: dict[str, str] = {}   # D1217.2: a type's code, its heading's anchor (the affix list links it)
        for c in _bases(t):
            d = t.item(c)
            if d.kind != k:
                continue
            codes.setdefault(I._type_name(t, d.type), d.type.strip())
            types.setdefault(I._type_name(t, d.type), []).append({
                "slug": sl[c], "name": clean(t.item_name(c)), "code": c,
                "tier": I._tier(I._raw_base(t, c), c) or "", "req_level": d.levelreq,
                "sockets": forge.max_sockets(t, c, 99), **_finder(t, c)})
        kinds.append({"kind": k, "name": KIND_NAMES[k],
                      "types": [{"name": n, "code": codes[n], "bases": bs} for n, bs in types.items()]})
    return {"kinds": kinds, "count": len(sl), **FINDER}


# The sockets finder (/bases/sockets, D1183.1): each base's most sockets in each of BRACKETS (forge.max_sockets at
# the bracket's first level, as runewords.sockets_by_level), its numbers for the finder's stats line, and the rules
# the finder applies to an area's drop: the drop's socket cap by difficulty and a champion's and a unique's item level
# over the area's (drops.LEVEL_BONUS, entry unique-and-champion-monster-level-bonus).
FINDER = {"brackets": [list(b) for b in BRACKETS], "drop_cap": {n.lower(): cap for n, cap in DROP_SOCKET_CAP},
          "pack_bonus": {k: D.LEVEL_BONUS[k] for k in ("champion", "unique")}}


def _finder(t: Tables, code: str) -> dict:
    d = t.item(code)
    full = I._base(t, code)
    out: dict = {"by_level": [forge.max_sockets(t, code, lo) for lo, _hi in BRACKETS]}
    rolled = [DS.rolled_max(t, code, lo) for lo, _hi in BRACKETS]
    if rolled != out["by_level"]:     # D1507.1: the drop roll's N where the base's size holds it lower
        out["rolled"] = rolled
    dmg = full.get("damage") or {}
    hand = next((h for h in ("two_hand", "one_hand", "throw") if h in dmg), None)
    if hand:
        out["damage"] = list(dmg[hand])
    if full.get("defense"):
        out["defense"] = list(full["defense"])
    if d.reqstr:
        out["req_str"] = d.reqstr
    if d.reqdex:
        out["req_dex"] = d.reqdex
    return out


# ---- one page ----------------------------------------------------------------------------------------------------

def _eth(v: int) -> int:
    n, d = ETHEREAL
    return v * n // d


def _numbers(t: Tables, code: str) -> dict:
    """The base's numbers plain and ethereal: damage per hand, defense, requirements, durability."""
    d = t.item(code)
    eth_ok = forge.can_be_ethereal(t, code)
    out: dict = {"ethereal_ok": eth_ok}
    dmg = I._damage(d) if d.kind == "weapon" else {}
    if dmg:
        out["damage"] = {h: {"plain": v, **({"ethereal": [_eth(x) for x in v]} if eth_ok else {})}
                         for h, v in dmg.items()}
    if d.maxac and d.kind == "armor":
        out["defense"] = {"plain": [d.minac, d.maxac],
                          **({"ethereal": [ethereal_defense(d.minac), ethereal_defense(d.maxac)]} if eth_ok else {})}
    plain = BR._requirements(t, code, {}, False, 0)
    out["requirements"] = {"plain": plain, **({"ethereal": BR._requirements(t, code, {}, True, 0)} if eth_ok else {})}
    if not d.nodurability and d.durability:
        out["durability"] = d.durability   # the same ethereal (the ethereal entry: full durability)
    return out


def _sockets(t: Tables, code: str) -> dict:
    d = t.item(code)
    by = [{"from": lo, "to": hi, "max": forge.max_sockets(t, code, lo)} for lo, hi in BRACKETS]
    top = max(b["max"] for b in by)
    return {"by_item_level": by, "gemsockets": d.gemsockets, "size": [d.width, d.height],
            "drop": [{"difficulty": n, "max": min(cap, top), "by_item_level": _drop_counts(t, code, i)}
                     for i, (n, cap) in enumerate(DROP_SOCKET_CAP)] if top else [],
            "larzuk": _larzuk(by)}


def _drop_counts(t: Tables, code: str, diff: int) -> list[dict]:
    """A normal or superior drop's sockets in difficulty `diff` at each item level bracket (D1507.1): the chance of
    none and of each count, as the tool's chances."""
    out = []
    for lo, hi in BRACKETS:
        got = DS.counts(t, code, lo, diff)
        out.append({"from": lo, "to": hi, "none": D._fmt(1 - sum(c for _, c in got)),
                    "counts": [{"sockets": k, **D._fmt(c)} for k, c in got]})
    return out


def _larzuk(by: list[dict]) -> list[dict]:
    """Larzuk's sockets for an unsocketed item of this base at each item level bracket, by quality (D1000.2): a
    normal or superior item its max, a magic one 1 to magic_most at random, a rare, set, unique or crafted one
    `other`. A max of 0: Larzuk refuses the item, every count 0."""
    return [{"from": b["from"], "to": b["to"], "normal": b["max"], "magic_most": min(LARZUK_MAGIC_MOST, b["max"]),
             "other": min(LARZUK_OTHER, b["max"])} for b in by]


def _recipes(t: Tables, code: str) -> list[dict]:
    """The CubeMain upgrade rows ("useitem" + exc / eli) that take this base, per quality, unsocketed and not
    ethereal: the first enabled row the cube takes (forge.upgrade_recipe's walk), with its ingredients."""
    d = t.item(code)
    tiers = list(d.tiers)
    out = []
    for q, qname in QUALITIES:
        it = {"code": code, "quality": q, "sockets": 0, "ethereal": False, "runeword": False,
              "unique_id": None, "set_id": None}
        for i, r in enumerate(forge._cube(t)):
            if r.get("enabled", "").strip() != "1":
                continue
            parts = forge._output_parts(r)
            if not parts or parts[0] != "useitem" or not any(p in forge.UPGRADE_TIERS for p in parts[1:]):
                continue
            if not forge._input_matches(t, r.get("input 1", ""), it):
                continue
            n = next(forge.UPGRADE_TIERS[p] for p in parts[1:] if p in forge.UPGRADE_TIERS)
            if code not in tiers or n >= len(tiers) or tiers.index(code) >= n:
                break   # the cube takes this row and makes nothing higher of this base
            ing = []
            for k in range(2, 8):
                inp = r.get(f"input {k}", "").strip().strip('"')
                if inp:
                    ps = [p.strip() for p in inp.split(",")]
                    qty = next((num(p.split("=")[1]) for p in ps[1:] if p.startswith("qty=")), 1)
                    ing.append({"name": forge._ingredient_name(t, ps[0]), "qty": qty or 1})
            out.append({"quality": qname, "to": tiers[n], "row": i, "ingredients": ing,
                        "condition": bool(r.get("op", "").strip())})
            break
    return out


def _upgrades(t: Tables, code: str) -> dict:
    sl = slugs(t)
    d = t.item(code)
    path = []
    for c in d.tiers:
        if t.item(c) is None:
            continue
        x = {"code": c, "name": clean(t.item_name(c)), "tier": I._tier(I._raw_base(t, c), c) or "",
             "req_level": t.item(c).levelreq, "this": c == code}
        if c in sl:
            x["slug"] = sl[c]
        path.append(x)
    recipes = _recipes(t, code)
    for r in recipes:
        r["to_name"] = clean(t.item_name(r["to"]))
        if r["to"] in sl:
            r["to_slug"] = sl[r["to"]]
    return {"path": path if len(path) > 1 else [], "recipes": recipes}


def _runewords(t: Tables, code: str) -> list[dict]:
    """The runewords the game makes in this base (the runeword reference's rule, D847.1), with the item level its
    sockets need."""
    if code not in set(RW.candidate_bases(t)):
        return []
    rows = RW.by_runes(t)
    out, seen = [], set()
    for i, r in enumerate(t.runes):
        if not RW.enabled(r) or not forge.runeword_bases_ok(t, r, code):
            continue
        runes = forge.runes_of(r)
        lv = RW.socket_level(t, code, len(runes))
        if lv is None or RW.game_row(t, runes, code, rows) != i:
            continue
        name = I._rw_name(t, r)
        s = RW.slug(name)
        if s in seen:
            continue
        seen.add(s)
        out.append({"name": name, "slug": s, "sockets": len(runes), "item_level": lv,
                    "runes": [clean(t.item_name(x)) for x in runes]})
    out.sort(key=lambda x: (x["sockets"], x["name"].lower()))
    return out


def _named(t: Tables, code: str) -> dict:
    """The uniques and set items on this base, with their drop finder pages (D854.3)."""
    out: dict = {"unique": [], "set": []}
    for e in DF._index(t).items:
        if e["kind"] in out and e["code"] == code:
            out[e["kind"]].append({"name": e["name"], "slug": e["slug"], "level": e["level"]})
    for k in out:
        out[k].sort(key=lambda x: (x["level"], x["name"]))
    return out


def page(t: Tables, slug: str) -> dict:
    code = code_of(t, slug)
    if code is None:
        raise ValueError(f"no item base page {str(slug)[:40]!r}")
    d = t.item(code)
    raw = I._raw_base(t, code)
    base = I._base(t, code)
    cls = forge.wear_class(t, code)   # who may wear it, as the game checks (D1096.6)
    out: dict = {
        "slug": slug, "code": code, "name": base["name"], "kind": d.kind, "type": base["type"],
        "tier": base.get("tier") or "", "qlvl": base.get("qlvl", 0), "class": CLASSES[CLASS_CODES.index(cls)]
        if cls in CLASS_CODES else "", "numbers": _numbers(t, code), "sockets": _sockets(t, code),
        "upgrades": _upgrades(t, code), "runewords": _runewords(t, code), **_named(t, code),
        "gaps": list(GAPS), "entries": dict(ENTRIES)}
    for k in ("type2", "speed", "block", "two_handed", "one_or_two_handed", "str_bonus", "dex_bonus"):
        if k in base:
            out[k] = base[k]
    if d.kind == "weapon" and "speed" not in out:
        out["speed"] = num(raw.get("speed", ""))
    aff = AF.base_slugs(t).get(code)
    if aff:
        out["affixes"] = aff
    drops = DF.item_slug(t, code)
    if drops:
        out["drops"] = drops
    slot = stat_slot(t, code)
    if slot:
        out["stat_search"] = {"type": slot, "name": I._type_name(t, slot)}
    return out


def stat_slot(t: Tables, code: str) -> str | None:
    """The stat search's slot (statsearch.SLOTS) a base counts as, for the page's "stat search for its slot" link
    (D1017.2): the first slot of the search's own list among the types the base is of."""
    from . import statsearch as SS   # statsearch links back to the base pages (D1017.3)
    types = SS._types_of(t, code)
    return next((c for c in SS.SLOTS if c in types), None)
