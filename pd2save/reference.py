"""Reference tables for the site's Tables pages (Forge #859, D859.1): speed breakpoints per class and mercenary,
every cube recipe of the installed tables, and every corruption outcome per item kind.

Nothing here works a number out. Each value is an answer of an existing tool, asked for every case a player can
pick: `gamedata.breakpoints` (breakpoints, merc_breakpoints, merc_skill_breakpoints), `gamedata.cube` (the
recipe reader `cube_recipes` uses) and `forge.corruption_outcomes` (the forge's corruption outcomes and their
chances). This module only chooses what to ask, groups equal answers and names them; where a tool refuses a
case, its refusal is passed on as a gap (`not_worked_out`).

Tables only, no save: the answers are the same for every visitor, so the site keeps them (webui ReferenceCache).
"""

from __future__ import annotations

import json
import re

from . import forge, odds
from .gamedata import affixes as gd_affixes
from .gamedata import breakpoints as bp
from .gamedata import cube as gd_cube
from .gamedata.dropfinder import slug
from .sheet import aura_kind, attack_skill
from .skillinfo import SkillCalc, Unevaluable
from .tables import CLASSES, CLASS_CODES, Tables
from .tooltip import clean

SLUG_MAX = 80   # webui's SLUG_RE allows 80 characters


def _slugs(names: list[str], fallback: str) -> list[str]:
    """One slug per name, unique: a later name with the same slug adds -2, -3... (the order is the tables')."""
    seen: dict[str, int] = {}
    out = []
    for i, n in enumerate(names):
        s = slug(n)[:SLUG_MAX].strip("-") or f"{fallback}-{i + 1}"
        if s in seen:
            seen[s] += 1
            s = f"{s[:SLUG_MAX - 4].strip('-')}-{seen[s]}"
        seen.setdefault(s, 1)
        out.append(s)
    return out


# ---------------------------------------------------------------------------------- cube recipes

def _norm(v: str) -> str:
    return (v or "").strip().strip('"').replace(" ", "").lower()


def stock_key(r: dict) -> tuple:
    """A CubeMain row's inputs, as a key that does not depend on their order or spacing; () for a header row."""
    return tuple(sorted(_norm(r.get(c, "")) for c in gd_cube.INPUTS if _norm(r.get(c, ""))))


_NOT_COMPARED = {"description", "*eol", "enabled", ""}


def stock_row(r: dict) -> dict:
    """What is compared with the stock row: every non-empty column but the comment, `enabled` and *eol."""
    return {k: _norm(v) for k, v in r.items() if k not in _NOT_COMPARED and _norm(v)}


def _change_word(col: str) -> str:
    c = re.sub(r"^[bc] ", "", col)
    if col in ("output", "output b", "output c"):
        return "output"
    if c in ("lvl", "plvl", "ilvl"):
        return "output item level"
    if c.startswith("mod "):
        return "output properties"
    if col in ("op", "param", "value"):
        return "condition"
    return {"numinputs": "items in the cube", "min diff": "difficulty", "version": "game version"}.get(col, col)


def _origin(r: dict, rows: dict) -> tuple[str, list[str]]:
    """'stock' (the 1.13c row as it is), 'changed' (a 1.13c row with these inputs, other columns changed: what)
    or 'pd2' (no 1.13c row has these inputs)."""
    s = rows.get(stock_key(r))
    if s is None:
        return "pd2", []
    mine = stock_row(r)
    diff = sorted({_change_word(k) for k in set(mine) | set(s) if mine.get(k) != s.get(k)})
    return ("changed", diff) if diff else ("stock", [])


# ---------------------------------------------------------------------------------- cube recipe finder (D1067.1)

QUALITY_FLAGS = ("low", "nor", "hiq", "mag", "set", "rar", "uni", "crf", "tmp")   # brain cube-input-modifiers
TIER_FLAGS = {"bas": 0, "exc": 1, "eli": 2}   # the base's place in its tiers (normal, exceptional, elite)
OTHER_QUALITY = "oth"   # the finder's own: a quality no recipe that takes the item names
FINDER_GROUPS = (("rune", "Runes"), ("gem", "Gems"), ("jewel", "Jewels"), ("charm", "Charms"),
                 ("jewelry", "Rings and amulets"), ("uber", "Keys, organs and essences"), ("map", "Maps"),
                 ("other", "Other cube inputs"), ("gear", "Weapons, armor and quivers"))
_GROUP_TYPES = (("rune", ("rune",)), ("gem", ("gem",)), ("jewel", ("jewl",)), ("charm", ("char",)),
                ("jewelry", ("ring", "amul")), ("map", ("map",)), ("uber", ("ubr", "ubor", "key", "body")))


def _group(t: Tables, code: str) -> str:
    for g, types in _GROUP_TYPES:
        if any(t.is_type(code, x) for x in types):
            return g
    d = t.item(code)
    return "gear" if d is not None and d.kind in ("weapon", "armor") else "other"


def _need(t: Tables, cell: str) -> dict | None:
    """An input cell as the finder matches it: what it takes (head and base tier), how many, the quality it must
    have. The modifiers are read as brain cube-input-modifiers says: an unknown one ends the list."""
    parts = gd_cube._split(cell)
    if not parts or not parts[0]:
        return None
    head = parts[0]
    kind, _ = gd_cube._ref(t, head, output=False)
    qty, q, tier = 1, "", ""
    for p in parts[1:]:
        key, _, val = p.partition("=")
        key = key.strip()
        if key == "qty":
            qty = max(1, gd_cube.num(val, 1))
        elif key in QUALITY_FLAGS:
            q = q or key
        elif key in TIER_FLAGS:
            tier = tier or key
        elif key not in gd_cube.IN_WORDS:
            break
    return {"kind": kind, "head": head, "qty": qty, "q": q, "tier": tier}


def _unique_key(name: str) -> str:
    return "u-" + slug(name)[:40].strip("-")


def cube_finder(t: Tables, recipes: list[dict]) -> dict:
    """What the cube tab's finder needs (D1067.1): each recipe's inputs as `need` ([accepts key, quantity, quality
    or ""], in the order of its `inputs`), every item an input takes (`items`, by key, with its group and the
    qualities the recipes name for it) and, per accepts key, the item keys it takes (`accepts`; "*" is "any", which
    takes whatever is held). Sets rec["need"] on each recipe of `recipes`."""
    rows = {row: r for row, r in gd_cube._all(t)}
    accepts: dict[str, list[str]] = {}
    items: dict[str, dict] = {}
    named_q: dict[str, set] = {}
    type_of: dict[str, list[str]] = {}

    def item_entry(code: str) -> None:
        if code not in items:
            items[code] = {"name": clean(t.item_name(code)), "group": _group(t, code)}

    def takes(n: dict) -> str:
        if n["kind"] == "any":
            return "*"
        key = n["head"] + (f".{n['tier']}" if n["tier"] else "")
        if key in accepts:
            return key
        if n["kind"] == "unique":
            u = gd_cube._unique_row(t, n["head"])
            code = (u or {}).get("code", "").strip()
            k = _unique_key(n["head"])
            items[k] = {"name": clean(gd_cube.text(t, n["head"])), "base": code, "q": "uni",
                        "group": _group(t, code) if code else "other"}
            got = [k]
        elif n["kind"] == "set":
            got = []   # S14's inputs name no set item; the finder offers none
        elif n["kind"] == "item":
            got = [n["head"]] if t.item(n["head"]) else []
        elif n["kind"] == "type":
            if n["head"] not in type_of:
                type_of[n["head"]] = [c for c in t.items if t.is_type(c, n["head"])]
            got = list(type_of[n["head"]])
        else:
            got = []
        if n["tier"]:
            i = TIER_FLAGS[n["tier"]]
            got = [c for c in got if (t.item(c) and len(t.item(c).tiers) > i and t.item(c).tiers[i] == c)]
        for c in got:
            if not c.startswith("u-"):
                item_entry(c)
        accepts[key] = got
        return key

    for g in recipes:
        for rec in g["rows"]:
            r = rows.get(rec["row"]) or {}
            need = []
            for c in gd_cube.INPUTS:
                n = _need(t, r.get(c, ""))
                if n is None:
                    continue
                k = takes(n)
                need.append([k, n["qty"], n["q"]])
                if n["q"] and k != "*":
                    for c2 in accepts[k]:
                        named_q.setdefault(c2, set()).add(n["q"])
            rec["need"] = need
            if r.get("op", "").strip() == "30":
                rec["blocks"] = True   # PD2's BLOCK rows: the transmute ends with nothing made (brain
                                       # pd2-transmute-replaces-stock-cube); the finder leaves them out
    for code, e in items.items():
        if "q" in e:
            continue
        qs = named_q.get(code)
        if qs:
            e["qualities"] = [q for q in QUALITY_FLAGS if q in qs] + [OTHER_QUALITY]
            if e["group"] == "other":
                e["group"] = "gear"   # a quiver: added by name with a quality, as weapons and armour
        elif e["group"] not in ("gear", "jewel", "charm", "jewelry"):
            e["q"] = "nor"   # a rune, gem, key or other misc item is always normal quality
    for code, e in items.items():   # a gem's grade, by its ItemTypes grade type (Chipped Gem ... Perfect Gem)
        if e["group"] == "gem":
            g = next((i for i in range(5) if t.is_type(code, f"gem{i}")), None)
            if g is not None:
                e["grade"] = clean(t.type_row[f"gem{g}"].get("ItemType", "")).replace(" Gem", "")
                e["_g"] = g
    gi = {g: i for i, (g, _) in enumerate(FINDER_GROUPS)}
    order = sorted(items, key=lambda k: (gi[items[k]["group"]], items[k].get("_g", 9),
                                         k if items[k]["group"] == "rune" else items[k]["name"].lower(), k))
    for e in items.values():
        e.pop("_g", None)
    words = {q: gd_cube.IN_WORDS[q] for q in QUALITY_FLAGS}
    words[OTHER_QUALITY] = "another quality"
    return {"items": items, "order": order, "accepts": accepts, "groups": [list(g) for g in FINDER_GROUPS], "quality_words": words}


def _ways_marks(t: Tables, r: dict, rec: dict) -> None:
    """What an item page's "every way to get it" reads of a recipe (Forge #1076, D1076.3), from the row's own
    output cells as the cube tool reads them (gamedata.cube): `upgrade` "exceptional" or "elite" when the output is
    the first input itself with the exc or eli qualifier (OUT_WORDS), and `makes` [[kind, UniqueItems or SetItems
    name], ...] when an output names a unique or set item (the output parser's order, cube._ref)."""
    out = gd_cube._split(r.get("output", ""))
    if out and out[0] == "useitem":
        up = next((f for f in out[1:] if f in ("exc", "eli")), None)
        if up:
            rec["upgrade"] = {"exc": "exceptional", "eli": "elite"}[up]
    for col, _prefix in gd_cube.OUTPUTS:
        head = gd_cube._split(r.get(col, ""))[0]
        if head and head not in gd_cube.OUT_SPECIAL:
            kind, _ = gd_cube._ref(t, head, output=True)
            if kind in ("unique", "set"):
                rec.setdefault("makes", []).append([kind, head])


def recipe_slugs(t: Tables) -> dict[int, str]:
    """CubeMain row (1 = the first data row, gamedata.cube._all) -> the slug of its group on the cube page
    (`/cube/<slug>`), as cube_reference groups and names them, without working the recipes out (D1240.3): the
    enabled rows that are not corruption outcomes, grouped by their description in table order."""
    titles: list[str] = []
    of_row: dict[int, str] = {}
    for row, r in gd_cube._all(t):
        if r.get("enabled", "").strip() != "1" or forge._is_corruption_row(t, r):
            continue
        title = r.get("description", "").strip().strip('"').strip() or f"Recipe on row {row}"
        if title not in titles:
            titles.append(title)
        of_row[row] = title
    slugs = dict(zip(titles, _slugs(titles, "recipe")))
    return {row: slugs[title] for row, title in of_row.items()}


def cube_reference(t: Tables) -> dict:
    """Every enabled recipe of CubeMain.txt as the cube tool words it (gamedata.cube), grouped by the table's own
    description, each marked stock, changed by PD2 or PD2's own against the stock 1.13c table (D859.3). The
    corruption outcome rows are not recipes a player makes: they are on the corruptions page."""
    from .gamedata import crafting as gd_crafting
    from .gamedata import stock_cube
    rows = gd_cube._all(t)
    if not rows:
        raise ValueError("this build's tables have no CubeMain.txt")
    groups: dict[str, dict] = {}
    order: list[str] = []
    off = outcomes = 0
    crafts, craft_bases = odds.craft_rows(t)
    rerolls, reroll_items = odds.rerolls(t)   # the Demonic Cube's reroll (D989.4)
    for row, r in rows:
        if r.get("enabled", "").strip() != "1":
            off += 1
            continue
        if forge._is_corruption_row(t, r):
            outcomes += 1
            continue
        rec = gd_cube._recipe(t, r, row)
        rec["origin"], changed = _origin(r, stock_cube.ROWS)
        if changed:
            rec["changed"] = changed
        if r.get("op", "").strip() == "18" and forge._is_shard_row(r) \
                and r.get("param", "").strip() == str(forge._corruptor_id(t)):
            rec["corrupts"] = True   # a Worldstone Shard recipe: its outcomes are on the corruptions page
        socks = odds.recipe_sockets(t, r)   # the odds calculator (D937.3): a rolled number of sockets
        if socks:
            rec["sockets"] = socks
        craft = crafts.get(row - 1)         # and a craft's random affixes, on the affix lookup (D937.4)
        if craft:
            calc = gd_crafting.recipe_of_row(t, row - 1)   # and the crafting calculator's own id (D1126.3)
            rec["craft"] = {**craft, **({"calc": calc} if calc is not None else {})}
        if row - 1 in rerolls:
            rec["reroll"] = rerolls[row - 1]
        _ways_marks(t, r, rec)
        title = rec.get("description") or f"Recipe on row {row}"
        if title not in groups:
            groups[title] = {"title": title, "rows": []}
            order.append(title)
        groups[title]["rows"].append(rec)
    out = [groups[k] for k in order]
    for g, s in zip(out, _slugs([g["title"] for g in out], "recipe")):
        g["slug"] = s
        g["title"] = " ".join(g["title"].split())   # D1323.3: CubeMain's double spaces, after the slug and group
    counts = {"recipes": sum(len(g["rows"]) for g in out), "pd2": 0, "changed": 0, "stock": 0}
    for g in out:
        for rec in g["rows"]:
            counts[rec["origin"]] += 1
    finder = cube_finder(t, out)
    return {"recipes": out, "counts": counts, "stock_source": stock_cube.SOURCE, "craft_bases": craft_bases,
            "finder": finder,
            "odds_notes": odds.CUBE_NOTES, "rerolls": reroll_items, "reroll_why": odds.REROLL_WHY,
            "reroll_notes": odds.REROLL_NOTES,
            "notes": gd_cube.NOTES + [
                f"Not listed: {off} rows the table switches off (enabled 0) and {outcomes} corruption outcome rows "
                "(what a Worldstone Shard gives is on the corruptions page).",
                "The headings are the table's own descriptions (written by its authors, not shown in the game); "
                "the inputs and outputs are the item names the game's string tables give.",
                "PD2's own: no stock 1.13c recipe has these inputs. Changed by PD2: a stock recipe has these "
                "inputs and PD2 changed what is named.",
            ]}


# ---------------------------------------------------------------------------------- corruptions

QUALITIES = ((2, "normal"), (3, "superior"), (1, "low quality"), (4, "magic"), (6, "rare"), (8, "crafted"),
             (5, "set"), (7, "unique"))
PROBE_ILVL = forge.MAX_LEVEL


def _corruption_rows(t: Tables) -> list[dict]:
    """The Worldstone Shard rows: the start rows (op 18, which take the item) and the outcome rows (op 16)."""
    cid = str(forge._corruptor_id(t))
    return [r for r in forge._cube(t) if forge._is_corruption_row(t, r) or (
        r.get("enabled", "").strip() == "1" and r.get("op", "").strip() == "18" and forge._is_shard_row(r)
        and r.get("param", "").strip() == cid)]


def _head(r: dict) -> str:
    return r.get("input 1", "").strip().strip('"').split(",")[0].strip()


def _takes(t: Tables, head: str, code: str) -> bool:
    if head in t.type_row:
        return t.is_type(code, head)
    return t.item(head) is not None and code == head


def _strip_ids(x):
    if isinstance(x, dict):
        return {k: _strip_ids(v) for k, v in x.items() if k != "id"}
    if isinstance(x, list):
        return [_strip_ids(v) for v in x]
    return x


def _kind_name(t: Tables, sig: tuple, counts: dict) -> str:
    h = min(sig, key=lambda x: (counts.get(x, 0), sig.index(x)))   # the head that takes the fewest bases
    if h in t.type_row:
        return t.type_row[h].get("ItemType", "").strip() or h
    return t.item_name(h)


def _qualities(t: Tables, code: str, codes: list[str]) -> list[tuple[int, str]]:
    """The qualities a kind's items can have, by the forge's base rules and the unique and set tables."""
    out = []
    uniq = any(r.get("code", "").strip() in codes and r.get("enabled", "").strip() == "1" for r in t.uniques)
    sets = any(r.get("item", "").strip() in codes for r in t.sets)
    for q, name in QUALITIES:
        ok = {1: forge.gear(t, code), 2: forge.normal_allowed(t, code), 3: forge.gear(t, code), 4: True,
              6: forge.can_be_rare(t, code), 8: forge.can_be_rare(t, code), 5: sets, 7: uniq}[q]
        if ok:
            out.append((q, name))
    return out


def _variants(t: Tables, kind: dict, probes: list[tuple[str, dict]]) -> None:
    groups: dict[str, dict] = {}
    none: list[str] = []
    for label, p in probes:
        outs = forge.corruption_outcomes(t, p)
        if not outs:
            none.append(label)
            continue
        k = json.dumps(_strip_ids(outs), sort_keys=True)
        if k not in groups:
            groups[k] = {"applies": [], "outcomes": outs}
        groups[k]["applies"].append(label)
    kind["groups"] = list(groups.values())
    if none:
        kind["no_row"] = none
    # the odds calculator (D937.1): each case's whole-number weights, the socket counts of every base of the kind
    # and what a try uses up; an amulet's desecration beside them
    kind["sockets_of"] = {c: forge.max_sockets(t, c, PROBE_ILVL) for c, _ in kind["bases"]}
    caps = sorted(set(kind["sockets_of"].values()) - {0})
    for g in kind["groups"]:
        g["odds"] = odds.corruption(t, g["outcomes"], caps)
    des = odds.desecration(t, kind["base"]["code"])
    if des:
        kind["desecration"] = des
    kind["odds_notes"] = odds.CORRUPTION_NOTES


def _is_start(t: Tables, r: dict) -> bool:
    """One of _corruption_rows' start rows (op 18 takes the item; op 16 rows are the outcomes)."""
    return r.get("op", "").strip() == "18"


def _kinds(t: Tables) -> list[tuple[dict, list]]:
    """(kind, its probes) for every item kind a Worldstone Shard start row takes, kept per Tables. A kind is the
    set of corruption rows whose first input takes a base (D859.4); a unique a row names by itself is its own."""
    key = ("_reference_corruption_kinds", None)
    if key in t._extra:
        return t._extra[key]
    rows = _corruption_rows(t)
    if not rows:
        raise ValueError("this build's tables have no Worldstone Shard corruption rows")
    heads: list[str] = []
    for r in rows:
        h = _head(r)
        if h and h not in heads:
            heads.append(h)
    starts = {_head(r) for r in rows if _is_start(t, r)}
    type_heads = [h for h in heads if h in t.type_row or t.item(h) is not None]
    sigs: dict[tuple, list[str]] = {}
    counts: dict[str, int] = {}
    for code, d in t.items.items():
        if d.quest:
            continue
        sig = tuple(h for h in type_heads if _takes(t, h, code))
        if not sig:
            continue
        sigs.setdefault(sig, []).append(code)
        for h in sig:
            counts[h] = counts.get(h, 0) + 1
    out = []
    for sig, codes in sigs.items():
        if not starts & set(sig):
            continue   # no start row takes these bases: the cube never corrupts them
        rep = max(codes, key=lambda c: (forge.max_sockets(t, c, PROBE_ILVL), -codes.index(c)))
        others = sorted({_kind_name(t, s, counts) for s in sigs if s != sig and set(sig) < set(s)})
        kind = {"name": _kind_name(t, sig, counts), "not": others, "base": {"code": rep, "name": t.item_name(rep)},
                "bases": [[c, t.item_name(c)] for c in codes], "max_sockets": forge.max_sockets(t, rep, PROBE_ILVL)}
        probes = []
        socks = [0, 1] if kind["max_sockets"] else [0]
        for q, qn in _qualities(t, rep, codes):
            for s in socks:
                probes.append((f"{qn}, {'socketed' if s else 'no sockets'}" if len(socks) > 1 else qn,
                               {"code": rep, "quality": q, "ilvl": PROBE_ILVL, "sockets": s, "ethereal": False,
                                "runeword": False, "unique_id": None, "set_id": None}))
        out.append((kind, probes))
    for h in heads:   # a unique item a row names by itself (Annihilus)
        if h in type_heads or h not in starts:
            continue
        u = next((i for i, r in enumerate(t.uniques) if r.get("index", "").strip() == h), None)
        code = t.uniques[u].get("code", "").strip() if u is not None else ""
        if not code or t.item(code) is None:
            continue
        kind = {"name": forge._name_of(t, h), "not": [], "unique": True, "base": {"code": code, "name": t.item_name(code)},
                "bases": [[code, t.item_name(code)]], "max_sockets": forge.max_sockets(t, code, PROBE_ILVL)}
        out.append((kind, [("unique", {"code": code, "quality": 7, "ilvl": PROBE_ILVL, "sockets": 0,
                                       "ethereal": False, "runeword": False, "unique_id": u, "set_id": None})]))
    for (k, _), s in zip(out, _slugs([k["name"] for k, _ in out], "kind")):
        k["slug"] = s
    t._extra[key] = out
    return out


def corruption_reference(t: Tables, kind: str | None = None) -> dict:
    """No `kind`: the item kinds a Worldstone Shard corruption takes (names, slugs, bases). A kind's slug: that
    kind with every outcome, its chance and roll range, as forge.corruption_outcomes gives them for each quality
    and with or without sockets; equal answers are one group (D859.4). One kind at a time: the outcomes are the
    costly part (about 0.1 s a kind on the dev server), and bisburg.com runs each read in a capped process."""
    kinds = _kinds(t)
    rows = _corruption_rows(t)
    eth = any(m.split("=")[0] in ("eth", "noe") for r in rows
              for m in r.get("input 1", "").strip().strip('"').split(",")[1:])
    notes = [
        "Each chance is the part of the corruption roll the outcome's row covers (the forge's reading of the "
        "cube's op 16 rows); a range is the lowest and highest roll of the outcome's property.",
        f"Shown on one base per kind at item level {PROBE_ILVL}: the one that can have the most sockets, so a "
        "socket outcome is not cut short by the base. A base that can have fewer sockets gets fewer.",
        "Failed (the item turns into a random rare): the rare then gets one of the listed outcomes by PD2's own "
        "roll in ProjectDiablo.dll, with the chance given.",
    ]
    if not eth:
        notes.append("No corruption row looks at ethereal: an ethereal item has the same outcomes.")
    out: dict = {"kinds": [{**{k: v for k, v in kd.items() if k != "bases"}, "bases": len(kd["bases"])}
                           for kd, _ in kinds], "notes": notes}
    if not kind:
        return out
    hit = next(((kd, pr) for kd, pr in kinds if kd["slug"] == kind), None)
    if hit is None:
        raise ValueError(f"no corruption kind {str(kind)[:30]!r}")
    page = dict(hit[0])
    _variants(t, page, hit[1])
    out["page"] = page
    return out


# ---------------------------------------------------------------------------------- breakpoints

KINDS = ("fcr", "fhr", "fbr", "ias")
MERC_KINDS = ("fcr", "fhr", "ias")


def _weapons(t: Tables, cid: int | None) -> list[dict]:
    """Weapons.txt rows a class may use (no other class's own type; ItemTypes Class of the base's type)."""
    out = []
    code = CLASS_CODES[cid] if cid is not None else None
    for r in t.extra("Weapons.txt"):
        c = r.get("code", "").strip()
        d = t.item(c) if c else None
        if d is None or d.quest:
            continue
        own = t.type_row.get(d.type.strip(), {}).get("Class", "").strip()
        if own and code is not None and own != code:
            continue
        out.append(r)
    return out


def _wclass_names(t: Tables) -> dict[str, str]:
    return {r.get("Code", "").strip().lower(): r.get("Weapon Class", "").strip()
            for r in t.extra("WeaponClass.txt") if r.get("Code", "").strip()}


def _table_of(r: dict) -> list[dict]:
    return [{k: b[k] for k in ("from", "frames", "per_hit", "tas") if k in b} for b in r.get("breakpoints") or []]


def _merge(entries: list[dict]) -> list[dict]:
    """Equal tables (same frames at the same values, same notes) are one, with every label they cover."""
    out: dict[str, dict] = {}
    for e in entries:
        k = json.dumps([e["breakpoints"], e.get("notes"), e.get("formula"), e.get("form"), e.get("skill")])
        if k in out:
            out[k]["for"] += [x for x in e["for"] if x not in out[k]["for"]]
            out[k]["weapons"] += [w for w in e.get("weapons", []) if w not in out[k]["weapons"]]
        else:
            out[k] = dict(e)
    return list(out.values())


def _ask(gaps: list[str], what: str, fn, *a, **kw) -> dict | None:
    try:
        r = fn(*a, **kw)
    except (ValueError, KeyError) as e:
        gaps.append(f"{what}: {e}")
        return None
    return r


def _entry(r: dict, label: str, weapons: list[str] | None = None) -> dict:
    e = {"for": [label], "breakpoints": _table_of(r)}
    for k in ("formula", "notes", "form", "skill", "weapon_class", "frames_of", "source", "anim"):
        if r.get(k):
            e[k] = r[k]
    # the plain attack's hint to the chat ("Give `skill` for Zeal, ...") names a tool argument: the page has a skill pick
    if e.get("notes"):
        e["notes"] = [n for n in e["notes"] if "Give `skill`" not in n] or None
        if not e["notes"]:
            del e["notes"]
    if weapons is not None:
        e["weapons"] = weapons
    return e


def _class_skills(t: Tables, cid: int) -> list[tuple[int, dict]]:
    """The class's skills on its skill tree (a player can have them), in the tables' order."""
    return [(sid, t.skills[sid]) for sid, _ in t.class_skills(cid) if t.skill_on_tree(sid)]


SPEED_LEVELS = 60          # the levels a speed skill's attack rate is listed at (card #1504, D1504.1)
SELF_STATE = "temp_skill_buff"   # a state an attack puts on for its own swing (Double Swing): not a speed pick


def _speed_skills(t: Tables, cid: int) -> list[dict]:
    """The skills that give attack rate (`attackrate`, the IAS from skills the attack tables add, D1504.1): an aura
    that reaches allies (sheet.aura_kind "ally") from any class's tree, a buff on the caster ("buff") from this
    class's own; with its Skills.txt aurastatcalc at levels 1-SPEED_LEVELS (the party value of an aura, which its caster gets
    too, D1511.1; synergies counted at no hard points). One that slows (Dragon Tail) or speeds only its own swing (temp_skill_buff) is
    left out."""
    calc, out = SkillCalc(t, {}), []
    for c in range(len(CLASSES)):
        for sid, r in _class_skills(t, c):
            kind = aura_kind(t, sid)
            if kind not in ("ally", "buff") or (kind == "buff" and c != cid):
                continue
            if r.get("aurastate", "").strip().lower() == SELF_STATE:
                continue
            cols = [(f"aurastat{i}", f"aurastatcalc{i}") for i in range(1, 7)]
            col = next((cc for sc, cc in cols if r.get(sc, "").strip() == "attackrate"), None)
            if col is None:
                continue
            try:
                values = [calc.formula(sid, col, lv) for lv in range(1, SPEED_LEVELS + 1)]
            except (Unevaluable, ZeroDivisionError):
                continue
            if max(values) <= 0:
                continue
            out.append({"name": t.skill_name(sid), "skill": r.get("skill", "").strip(), "values": values,
                        "party": kind == "ally"})
    return sorted(out, key=lambda x: (x["party"], x["name"]))


def _grips(t: Tables, cid: int, weapons: list[dict]) -> dict[str, list[tuple[dict | None, bool]]]:
    """Weapon class -> the (weapon, other hand holds a shield) grips that play it (breakpoints._wclass)."""
    out: dict[str, list] = {}
    unarmed = bp._wclass(t, cid, None, False)
    out.setdefault(unarmed, []).append((None, False))
    for w in weapons:
        for shield in (False, True):
            try:
                wc = bp._wclass(t, cid, w, shield)
            except ValueError:
                continue
            if (w, shield) not in out.setdefault(wc, []):
                out[wc].append((w, shield))
    return out


def _shield_hand(t: Tables, cid: int, w: dict | None, shield: bool) -> bool:
    """The grip leaves the other hand for a shield: unarmed, a one-handed weapon, or a barbarian's 1-or-2-handed
    weapon held with one (breakpoints._wclass reads the same Weapons.txt columns)."""
    if w is None:
        return True
    if cid == bp.BARBARIAN and bp._int(w.get("1or2handed", "")) == 1:
        return shield
    return bp._int(w.get("2handed", "")) != 1


def _class_reference(t: Tables, cid: int) -> dict:
    cls = CLASSES[cid]
    weapons = _weapons(t, cid)
    names = _wclass_names(t)
    gaps: list[str] = []
    grips = _grips(t, cid, weapons)
    wnames = {w["code"].strip(): bp._weapon_name(t, w) for w in weapons}
    tables: dict[str, list] = {k: [] for k in KINDS}

    def label(wc: str) -> str:
        return f"{names.get(wc, wc)} ({wc})"

    def codes(wc: str) -> list[str]:
        return list(dict.fromkeys(w["code"].strip() for w, _ in grips[wc] if w is not None))

    for k in ("fcr", "fhr", "fbr"):
        for wc in grips:
            gl = [g for g in grips[wc] if k != "fbr" or _shield_hand(t, cid, g[0], g[1])]
            if not gl:
                continue   # block needs a shield: a grip that leaves no hand for one has no block table
            w, shield = gl[0]
            r = _ask(gaps, f"{k.upper()} with {label(wc)}", bp.breakpoints, t, cls, k,
                     weapon=w["code"].strip() if w else None, shield=shield)
            if r is not None:
                tables[k].append(_entry(r, label(wc), codes(wc)))
        tables[k] = _merge(tables[k])
    # Holy Shield's block (breakpoints.BLOCK_BASE_HOLY_SHIELD): for the class whose skill sets its state
    holy = [s for s, r in _class_skills(t, cid) if r.get("aurastate", "").strip().lower() == "holyshield"]
    if holy:
        r = _ask(gaps, "FBR with Holy Shield", bp.breakpoints, t, cls, "fbr", holy_shield=True)
        if r is not None:
            e = _entry(r, f"with {t.skill_name(holy[0])}")
            e["holy_shield"] = True
            tables["fbr"].append(e)
    # cast sequences: a spell whose own frames FCR speeds up (breakpoints.CAST_SEQUENCE_FRAMES)
    for sid, r in _class_skills(t, cid):
        if r.get("anim", "").strip().upper() != bp.SEQUENCE or r.get("seqtrans", "").strip().upper() != bp.CAST:
            continue
        res = _ask(gaps, f"FCR of {t.skill_name(sid)}", bp.breakpoints, t, cls, "fcr", skill=r.get("skill", "").strip())
        if res is not None:
            tables["fcr"].append(_entry(res, t.skill_name(sid)))
    # shapeshift forms of the class
    forms = []
    for sid, r, st in bp._forms(t):
        if r.get("charclass", "").strip() != CLASS_CODES[cid]:
            continue
        fname = t.skill_name(sid)
        forms.append({"name": fname, "skill": r.get("skill", "").strip()})
        for k in ("fcr", "fhr", "fbr"):
            res = _ask(gaps, f"{k.upper()} in {fname}", bp.breakpoints, t, cls, k, form=r.get("skill", "").strip())
            if res is not None:
                tables[k].append(_entry(res, fname))
    # IAS: a plain attack with each weapon (weapon class and speed), unarmed included
    plain = []
    for wc, gl in grips.items():
        by_speed: dict[int, list] = {}
        for w, shield in gl:
            by_speed.setdefault(bp._int(w.get("speed", "")) if w else 0, []).append((w, shield))
        for wsm, g in sorted(by_speed.items()):
            w, shield = g[0]
            res = _ask(gaps, f"IAS with {label(wc)}", bp.breakpoints, t, cls, "ias",
                       weapon=w["code"].strip() if w else None, shield=shield)
            if res is not None:
                e = _entry(res, label(wc), list(dict.fromkeys(x["code"].strip() for x, _ in g if x)))
                e["wsm"] = wsm
                e["shield"] = shield
                plain.append(e)
    tables["ias"] = plain
    skills = [{"name": t.skill_name(sid), "skill": r.get("skill", "").strip()} for sid, r in _class_skills(t, cid)
              if attack_skill(t, sid) or bp.own_skill_timing(r)]   # D933.3, D943.1
    return {"kind": "class", "name": cls, "tables": tables, "forms": forms, "skills": skills,
            "speed_skills": _speed_skills(t, cid), "dual_wield": cid in bp.DUAL_WIELDERS,
            "weapons": [{"code": c, "name": n} for c, n in wnames.items()],
            "not_worked_out": gaps}


def mercs(t: Tables) -> list[dict]:
    """Every mercenary type: Hireling.txt Class and Act, its name, the weapon types and attack skills it has."""
    out: dict[tuple, dict] = {}
    for r in t.hirelings:
        try:
            hc, act = int(r.get("Class", "").strip()), int(r.get("Act", "").strip())
        except ValueError:
            continue
        m = out.setdefault((hc, act), {"hire_class": hc, "act": act, "name": r.get("Hireling", "").strip(),
                                       "wtypes": [], "skills": []})
        for c in ("WType1", "WType2"):
            v = r.get(c, "").strip()
            if v and v not in m["wtypes"]:
                m["wtypes"].append(v)
        for n in range(1, 7):
            s = r.get(f"Skill{n}", "").strip()
            if s in bp.MERC_SKILL_SPEEDS and s not in m["skills"]:
                m["skills"].append(s)
    return sorted(out.values(), key=lambda m: m["act"])


def _merc_reference(t: Tables, m: dict) -> dict:
    gaps: list[str] = []
    tables: dict[str, list] = {k: [] for k in MERC_KINDS}
    weapons = [w for w in _weapons(t, None) if any(t.is_type(w["code"].strip(), ty) for ty in m["wtypes"])]
    by_speed: dict[int, list] = {}
    for w in weapons:
        by_speed.setdefault(bp._int(w.get("speed", "")), []).append(w)
    if not by_speed:
        by_speed[0] = []
    for k in MERC_KINDS:
        groups = sorted(by_speed.items()) if k == "ias" else [(0, [])]
        for wsm, g in groups:
            r = _ask(gaps, k.upper(), bp.merc_breakpoints, t, m["hire_class"], m["act"], k,
                     weapon=g[0]["code"].strip() if g else None)
            if r is None:
                continue
            if r.get("none"):
                tables[k].append({"for": ["any weapon"], "none": r["none"], "breakpoints": []})
                break
            e = _entry(r, "plain attack" if k == "ias" else "any weapon",
                       [w["code"].strip() for w in g] if k == "ias" else None)
            if k == "ias":
                e["wsm"] = wsm
            tables[k].append(e)
        for s in m["skills"] if k == "ias" else []:
            for wsm, g in sorted(by_speed.items()):
                r = _ask(gaps, f"IAS of {s}", bp.merc_skill_breakpoints, t, m["hire_class"], m["act"], s,
                         weapon=g[0]["code"].strip() if g else None)
                if r is None:
                    continue
                if r.get("none"):
                    e = {"for": [r.get("skill") or s], "none": r["none"], "breakpoints": [], "skill": r.get("skill") or s}
                    for x in ("hit_every_frames", "strikes", "notes", "source"):
                        if r.get(x):
                            e[x] = r[x]
                    tables[k].append(e)
                    break
                e = _entry(r, r.get("skill") or s, [w["code"].strip() for w in g])
                e["wsm"] = wsm
                tables[k].append(e)
    return {"kind": "merc", "name": m["name"], "act": m["act"], "hire_class": m["hire_class"], "tables": tables,
            "weapons": [{"code": w["code"].strip(), "name": bp._weapon_name(t, w)} for w in weapons],
            "not_worked_out": gaps}


def breakpoint_index(t: Tables) -> list[dict]:
    """The pages: each class, then each mercenary (by act), with its slug."""
    out = [{"slug": slug(c), "name": c, "kind": "class"} for c in CLASSES]
    ms = mercs(t)
    for m, s in zip(ms, _slugs([f"{m['name']} act {m['act']}" for m in ms], "merc")):
        out.append({"slug": s, "name": m["name"], "kind": "merc", "act": m["act"]})
    return out


def breakpoint_reference(t: Tables, who: str | None = None) -> dict:
    """No `who`: the index of pages. A class or mercenary slug (from the index): its whole reference, every
    table the breakpoints tool gives without a character (D859.2)."""
    index = breakpoint_index(t)
    out: dict = {"index": index, "stats": dict(bp.STAT)}
    if not who:
        return out
    hit = next((e for e in index if e["slug"] == who), None)
    if hit is None:
        raise ValueError(f"no class or mercenary {str(who)[:30]!r}")
    if hit["kind"] == "class":
        out["page"] = _class_reference(t, CLASSES.index(hit["name"]))
    else:
        m = next(m for m in mercs(t) if m["name"] == hit["name"] and m["act"] == hit["act"])
        out["page"] = _merc_reference(t, m)
    out["page"]["slug"] = who
    return out
