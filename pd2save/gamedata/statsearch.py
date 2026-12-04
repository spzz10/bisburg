"""The stat search (Forge #992, D992.1-D992.5): every unique, set item, runeword and set bonus with each stat it
gives, as a number per stat, so a page can filter them by a stat, an item type and a lowest value and sort them.

From the installed build's tables only, through pd2save.gamedata.items' renderer (the one item_lookup and
set_lookup use): a property becomes stats through its Properties.txt funcs, rendered at its lowest and its highest
roll, so each stat has a range [lowest, highest]. A stat is named as the game's tooltip words it (pd2save.tooltip,
ItemStatCost.txt's strings), with its number as "#": "+#% Faster Cast Rate", "+# to Teleport (Sorceress Only)".

- A stat's number is the one the tooltip shows (descfunc 5 and 10 scaled to percent, a per-level stat as its rate
  per level); a stat the tooltip shows as a minus ("-#% to Enemy Fire Resistance", descfunc 20 and 21) counts by the
  size it shows. A negative value of any other stat is its own stat ("Requirements -#%"), counted by its size, so
  "at least 20" means 20 or more of it either way.
- Three stats the tooltip makes of several: "+#% Enhanced Damage" (the lower of the two percents, when an item has
  both), a group line such as "All Resistances +#" (ItemStatCost dgrp: the lowest of its members, when an item has
  every member) and poison damage in total over its duration (the tooltip's own sum). Each member still counts
  under its own name too.
- Chance-to-cast and charged skills (descfunc 15 and 24: a level and a chance or charges, not one number) are no
  stat: each row lists them as `c` ([skill, level, "c" or "q", chance or charges, line], D1002.1), the page finds
  them by skill and level, and the answer's `skills` lists every skill cast or charged.
- Left out, and the page says so (`LEFT_OUT`): durability repair (descfunc 11: seconds, where less is more), stats the tooltip does not
  show (descfunc 0), lines that are not a stat (a random skill, sockets, ethereal), and a property whose
  Properties.txt func this tool does not read (`unread`, named item by item).
- A runeword gives one row per kind of base it can be made in (weapon, armour or helm, shield), its own properties
  plus what its socketed runes add in that kind (Gems.txt), with the bases the game makes it in (the runeword
  reference, D847.1). A set gives a row per partial bonus (with n items worn) and one for its full set bonus
  (Sets.txt), and a set item one per partial bonus of its own (SetItems.txt aprops); each says which it is.
- A unique's or set item's row has `o`, its own damage and defense on its base as it drops at the worst rolls and
  the best (baserank.own_numbers, D1486.1): `d` [[hands, [min, max], [min, max]]], `a` [defense, defense]; per-level
  stats are left out of them.
- Uniques and set items are the drop finder's (its slugs are their pages, D854.3): a unique the tables switch off
  is not there.

Pure: works on a loaded Tables and opens nothing else.
"""

from __future__ import annotations

import re

from .. import forge
from ..tables import CLASS_CODES, CLASSES, Tables
from ..tooltip import _ENHANCED, _per_level, _s, _skill, clean, gem_stats, stat_line, stat_lines
from . import basepages as BP
from . import baserank as BR
from . import dropfinder
from . import items as I
from . import runewords as RW
from .common import num

# The slots, first in the item type list: ItemTypes.txt codes (their names are the table's).
SLOTS = ("helm", "tors", "shld", "weap", "glov", "boot", "belt", "amul", "ring", "char", "jewl")
SKIPPED_FUNCS = frozenset({0, 11, 15, 24})
CAST_FUNCS = {15: "c", 24: "q"}   # descfunc 15 chance to cast, 24 charged skill (D1002.1)
SENTINEL = 97   # the number a stat's label is rendered with, then shown as "#"
GEM_KIND = {0: "weapons", 1: "armour and helms", 2: "shields"}   # Gems.txt weaponMod / helmMod / shieldMod
RW_KIND = {0: "weapon", 1: "armor", 2: "shield"}   # a runeword row's kind in the item compare's address, and
# "-2", "-3" after it for the runeword's second or third version (Runes.txt row of the same name), D1018.2
POISON = ("poisonmindam", "poisonmaxdam", "poisonlength")
SECONDARY = (("mindamage", "secondary_mindamage"), ("maxdamage", "secondary_maxdamage"))

RULES = (
    "Each item counts a stat by its highest roll; the lowest roll is shown beside it. A fixed stat has one number.",
    "A stat is named as the game's item tooltip words it, with its number as #. Several properties that give the "
    "same stat are added up, as the game adds them.",
    "Enhanced Damage counts the lower of an item's enhanced minimum and maximum damage, and a line such as All "
    "Resistances the lowest of its members; each member is also found under its own name.",
    "A stat given per character level counts by its rate per level.",
    "A runeword has a row per kind of base it can be made in, with what its runes add in that kind. Set bonuses are "
    "rows of their own: a partial bonus comes on with that many items of the set worn, the full set bonus with every "
    "item.",
    "Chance to cast and charged skills are found by the skill and its level instead of a stat: the level is the "
    "skill level the item casts it at, and each line shows its chance or its charges.",
)
LEFT_OUT = (
    "Durability repair, sockets, ethereal, and a random skill or class: not one stat with a number.",
    "Stats the game's tooltip does not show.",
)
UNREAD_NOTE = "Properties whose game rule this tool does not read are left out of the search:"

# The site search's kept words for a stat or a slot (Forge #1181, D1181.2): the short forms players type, beside the
# stats' own labels and the item types' own names, which the site search reads from this answer too. A stat by its
# ItemStatCost name, "group:<stat>" for the ItemStatCost dgrp line that stat belongs to (All Resistances), or
# "combo:<key>" for a key this module makes of several stats; a slot by its ItemTypes code. A word for a stat or a
# type this answer does not have is left out (sockets: not a stat here, LEFT_OUT), so it finds nothing.
STAT_WORDS = (
    ("item_fastercastrate", ("fcr", "faster cast rate", "cast rate")),
    ("item_fastergethitrate", ("fhr", "faster hit recovery", "hit recovery")),
    ("item_fasterblockrate", ("fbr", "faster block rate")),
    ("item_fasterattackrate", ("ias", "increased attack speed", "attack speed")),
    ("item_fastermovevelocity", ("frw", "faster run walk", "run walk")),
    ("item_magicbonus", ("mf", "magic find")),
    ("item_cannotbefrozen", ("cbf", "cannot be frozen")),
    ("item_allskills", ("+skills", "all skills")),
    ("item_numsockets", ("sockets",)),
    ("group:fireresist", ("all res", "all resist", "all resistances", "res all")),
    ("combo:ed", ("ed", "enhanced damage")),
)
TYPE_WORDS = (
    ("helm", ("helmet",)),
    ("tors", ("armour", "body armor", "body armour", "chest")),
    ("shld", ("shield",)),
    ("glov", ("gauntlets",)),
    ("amul", ("amu", "ammy")),
)


def _slug_paths(t: Tables) -> dict:
    """(kind, row) -> the drop finder page of each unique and set item (D854.3)."""
    return {(e["kind"], e["row"]): "/drops/item/" + e["slug"] for e in dropfinder.index(t)["items"]
            if e.get("kind") in ("unique", "set") and isinstance(e.get("row"), int)}


def _types_of(t: Tables, code: str) -> set:
    """Every ItemTypes code item `code` is of (its type and type2 and their Equiv1/Equiv2, as Tables.is_type)."""
    d = t.item(code)
    out: set = set()
    if d is None:
        return out
    todo = [d.type, d.type2]
    while todo:
        ty = (todo.pop() or "").strip()
        if ty and ty not in out:
            out.add(ty)
            todo.extend(t.type_equiv.get(ty, ()))
    return out


def _merged(stats: list[dict]) -> dict:
    """(id, param) -> value, summed as the game sums a stat over an item's properties."""
    out: dict = {}
    for s in stats:
        k = (s["id"], s.get("param"))
        out[k] = out.get(k, 0) + s["value"]
    return out


def _num_text(v) -> str:
    return str(int(v)) if float(v).is_integer() else f"{v:g}"


def _hash(text: str, n) -> str:
    """`text` with the number `n` (as the tooltip writes it) as "#"; unchanged when the number is not in it."""
    return re.sub(rf"(?<![\d.]){re.escape(_num_text(n))}(?![\d.])", "#", clean(text), count=1)


class _Stats:
    """The stat keys of one table set: each key's label, made once."""

    def __init__(self, t: Tables):
        self.t = t
        self.labels: dict[str, str] = {}
        self.groups: dict[int, list] = {}
        for sd in t.stats_by_id.values():
            if sd.dgrp:
                self.groups.setdefault(sd.dgrp, []).append(sd)
        self.groups = {g: m for g, m in self.groups.items() if len(m) > 1}

    def _shown(self, sd, v):
        """The number the tooltip shows for stored value v, signed (a minus line's size is v itself)."""
        if sd.descfunc in (20, 21):
            return v
        pl = _per_level(sd, v)
        if pl is not None:
            return pl[0]
        if sd.descfunc in (5, 10):
            return v * 100 // 128
        return v

    def _label(self, sd, param, neg: bool) -> str:
        raw = -SENTINEL if neg else SENTINEL
        if _per_level(sd, raw) is not None and sd.op_param:
            raw = raw << sd.op_param if raw > 0 else -((-raw) << sd.op_param)
        elif sd.descfunc in (5, 10):
            raw = raw * 128
        line = stat_line(self.t, sd, raw, param)
        if not line:
            return ""
        shown = abs(self._shown(sd, raw))
        if sd.name in _ENHANCED[:2]:   # shown without its number on its own ("Enhanced Maximum Damage")
            return f"{'-' if neg else '+'}#% {clean(line)}"
        return _hash(line.split("\n")[0], shown)

    def key(self, sd, param, neg: bool) -> str | None:
        k = f"{sd.id}" + (f":{param}" if param is not None else "") + ("-" if neg else "")
        if k not in self.labels:
            self.labels[k] = self._label(sd, param, neg)
        return k if self.labels[k] else None

    def combo(self, key: str, stats: list[dict], value) -> str:
        """A key the tooltip makes of several stats (`stats` at the sentinel)."""
        if key not in self.labels:
            lines = stat_lines(self.t, stats)
            line = lines[0] if len(lines) == 1 else ""
            line = re.sub(r" over \d+ seconds?", " over its duration", line)
            self.labels[key] = _hash(line, value) if line else ""
        return key

    def of(self, lo: list[dict], hi: list[dict]) -> dict:
        """{key: [lowest, highest]} of one row's stats at its lowest and highest rolls."""
        t, a, b = self.t, _merged(lo), _merged(hi)
        out: dict = {}

        def put(key, x, y):
            if key is None:
                return
            x, y = sorted((x, y))
            if y <= 0:
                return
            out[key] = [max(x, 0), y]

        names = {}
        for (sid, p) in set(a) | set(b):
            sd = t.stat(sid)
            if sd is not None:
                names[sd.name] = (sid, p)
        skip = set()
        for prim, sec in SECONDARY:   # the tooltip shows a two-hand copy once when it agrees
            if prim in names and sec in names and a.get(names[prim]) == a.get(names[sec]) \
                    and b.get(names[prim]) == b.get(names[sec]):
                skip.add(names[sec])
        for k in set(a) | set(b):
            sd = t.stat(k[0])
            if sd is None or k in skip or sd.descfunc in SKIPPED_FUNCS or sd.name in POISON:
                continue
            x, y = self._shown(sd, a.get(k, 0)), self._shown(sd, b.get(k, 0))
            neg = sd.descfunc not in (20, 21) and max(x, y, key=abs) < 0
            if neg:
                x, y = -x, -y
            put(self.key(sd, k[1], neg), x, y)
        mx, mn = _ENHANCED[:2]
        if mx in names and mn in names:
            v = [min(d.get(names[mx], 0), d.get(names[mn], 0)) for d in (a, b)]
            smx, smn = t.stat(mx), t.stat(mn)
            put(self.combo("ed", [{"id": smx.id, "stat": mx, "value": SENTINEL},
                                  {"id": smn.id, "stat": mn, "value": SENTINEL}], SENTINEL), *v)
        for g, members in self.groups.items():
            if all(m.name in names for m in members):
                v = [min(d.get(names[m.name], 0) for m in members) for d in (a, b)]
                if min(v) >= 0 and all(m.descfunc not in SKIPPED_FUNCS for m in members):
                    put(self.combo(f"g{g}", [{"id": m.id, "stat": m.name, "value": SENTINEL} for m in members],
                                   SENTINEL), *v)
        if all(n in names for n in POISON[1:]):
            v = [d.get(names["poisonmaxdam"], 0) * d.get(names["poisonlength"], 0) // 256 for d in (a, b)]
            sds = [t.stat(n) for n in POISON]
            put(self.combo("poison", [{"id": sds[0].id, "stat": POISON[0], "value": 256},
                                      {"id": sds[1].id, "stat": POISON[1], "value": 256},
                                      {"id": sds[2].id, "stat": POISON[2], "value": SENTINEL}], SENTINEL), *v)
        return {k: v for k, v in out.items() if self.labels.get(k)}


def _casts(t: Tables, stats: list[dict]) -> list[list]:
    """The chance-to-cast and charged-skill lines of one row (D1002.1): [skill id, skill level, "c" or "q",
    chance in percent or charges, the tooltip's line], each as the game's stat holds it (param = level in its low
    6 bits, skill above them, tooltip descfunc 15 and 24). Several properties of one stat and param add up, as the
    game adds them (a charged skill's charges by their full count). A descfunc 15 stat whose string has no number
    (PD2's flags with a text of their own) is not a cast."""
    merged: dict = {}
    for st in stats:
        sd = t.stat(st["id"])
        if sd is None or sd.descfunc not in CAST_FUNCS or st.get("param") is None:
            continue
        if sd.descfunc == 15:
            s = _s(t, sd.descstrpos)
            if s and "%" not in s:
                continue
        k = (sd.id, st["param"])
        n = st["value"] if sd.descfunc == 15 else st["value"] >> 8
        merged[k] = merged.get(k, 0) + n
    out = []
    for (sid, p), n in merged.items():
        sd = t.stat(sid)
        lvl, skill = p & 0x3F, p >> 6
        if skill not in t.skills or lvl <= 0 or n <= 0:
            continue
        value = n if sd.descfunc == 15 else (min(n, 255) << 8) + min(n, 255)
        line = clean(stat_line(t, sd, value, p) or "")
        out.append([skill, lvl, CAST_FUNCS[sd.descfunc], n, line])
    return sorted(out, key=lambda c: (c[2], -c[1], c[0]))


def _unread(R, name: str, into: list) -> None:
    for code in R.unrendered:
        into.append({"name": name, "property": code})


def _rw_base(t: Tables, code: str, entry: dict) -> dict:
    """A runeword base as the leveling gear browser filters it (D1096.2): its name, its level requirement (Armor/
    Weapons levelreq), the slots it goes in (`SLOTS` it is of), its class (ItemTypes.txt Class, "" for everyone) and
    its page."""
    d = t.item(code)
    out = {"n": entry.get("name") or code, "l": d.levelreq if d else 0,
           "t": sorted(x for x in _types_of(t, code) if x in SLOTS)}
    cls = forge.wear_class(t, code)
    if cls:
        out["cl"] = cls
    if entry.get("slug"):
        out["bp"] = f"/bases/{entry['slug']}"
    return out


def _stat_word_key(t: Tables, ref: str) -> str | None:
    """The answer's key of a STAT_WORDS reference, or None when the tables have no such stat."""
    if ref.startswith("combo:"):
        return ref[6:]
    sd = t.stat(ref.split(":", 1)[1] if ref.startswith("group:") else ref)
    if sd is None:
        return None
    if ref.startswith("group:"):
        return f"g{sd.dgrp}" if sd.dgrp else None
    return str(sd.id)


def words(t: Tables, stat_keys, type_codes) -> dict:
    """STAT_WORDS and TYPE_WORDS for the stats and types this answer has: {"stats": [[key, word, ...]], "types":
    [[code, word, ...]]} (D1181.2)."""
    have, codes = set(stat_keys), set(type_codes)
    stats = []
    for ref, ws in STAT_WORDS:
        k = _stat_word_key(t, ref)
        if k is not None and k in have:
            stats.append([k, *ws])
    return {"stats": stats, "types": [[c, *ws] for c, ws in TYPE_WORDS if c in codes]}


def index(t: Tables) -> dict:
    """Every row the stat search filters, the stats they have, and the item types to filter by. See the module doc."""
    S = _Stats(t)
    paths = _slug_paths(t)
    base_slugs = BP.slugs(t)
    rows: list[dict] = []
    unread: list[dict] = []
    types_seen: set = set()

    def level(row: dict, rec: dict) -> dict:
        """`l` the table's level, `rl` the game's where a skill the item gives raises it (D1096.3): the item
        lookup's own (items.req_level, D1099.1)."""
        row["l"] = rec.get("table_req_level", rec["req_level"])
        if "table_req_level" in rec:
            row["rl"] = rec["req_level"]
        return row

    def add(row: dict, R_lo: list, R_hi: list, types: set) -> None:
        st = S.of(R_lo, R_hi)
        casts = _casts(t, R_hi)
        if not st and not casts:
            return
        row["t"] = sorted(types)
        row["s"] = st
        if casts:
            row["c"] = casts
        types_seen.update(types)
        rows.append(row)

    # uniques and set items, as the drop finder has them
    set_members: dict[str, list[int]] = {}
    for (kind, idx), path in sorted(paths.items(), key=lambda kv: (kv[0][0] != "unique", kv[0][1])):
        keep: dict = {}
        rec = I._unique(t, idx, keep) if kind == "unique" else I._set_item(t, idx, keep)
        R = keep["own"]
        code = rec["base"]["code"]
        types = _types_of(t, code)
        _unread(R, rec["name"], unread)
        lo, hi = list(R.lo), list(R.hi)
        bonuses = []
        for b, bR in keep.get("bonuses", []):
            if b.get("always"):   # add func 0: like the item's own properties (items._set_item)
                lo, hi = lo + bR.lo, hi + bR.hi
            else:
                bonuses.append((b, bR))
        row = level({"k": kind, "n": rec["name"], "d": rec["base"]["name"], "p": path}, rec)
        if code in base_slugs:   # D1017.3: the base's own page (and the item compare's base, D1018.3)
            row["bp"] = f"/bases/{base_slugs[code]}"
        own = BR.own_numbers(t, kind, idx)
        if own:   # its own damage and defense, worst and best rolls (the item compare and item pages, D1486.1)
            row["o"] = own
        cls = forge.wear_class(t, code)
        if cls:   # a class-only base (the leveling gear browser, D1096.2)
            row["cl"] = cls
        text = list(R.text) + [x for b, bR in keep.get("bonuses", []) if b.get("always") for x in bR.text]
        if text:   # the item lookup's lines that are no stat: "Socketed (2)", "Ethereal", a random skill (D1018.3)
            row["x"] = text
        if kind == "set":
            row["set"] = rec["set"]
            set_members.setdefault(t.sets[idx].get("set", "").strip(), []).append(idx)
        add(row, lo, hi, types)
        for b, bR in bonuses:
            _unread(bR, rec["name"], unread)
            when = (f"with {b['items_worn']} items of the set worn" if "items_worn" in b
                    else f"with {clean(b['with'])} worn")
            add({"k": "bonus", "n": rec["name"], "d": rec["set"], "b": f"Partial set bonus, {when}",
                 "l": rec.get("table_req_level", rec["req_level"]), "p": path}, bR.lo, bR.hi, types)

    # whole sets: partial bonuses by items worn and the full set bonus (Sets.txt)
    for r in I._sets_rows(t):
        key = r.get("index", "").strip()
        members = [i for i in I._set_members(t, key) if ("set", i) in paths]
        if not members:
            continue
        name = I._set_name(t, key)
        types = set().union(*(_types_of(t, t.sets[i].get("item", "").strip()) for i in members))
        c = I._Ctx(t, None, num(r.get("level", "")) or None)
        path = paths[("set", members[0])]
        req = max(num(t.sets[i].get("lvl req", "")) for i in members)
        for n in range(2, 6):
            props = I._props(r, I.set_partial_cols(n))
            if props:
                _b, R = I._block(t, c, props)
                _unread(R, name, unread)
                add({"k": "bonus", "n": name, "d": "Set", "b": f"Partial set bonus, {n} items worn", "l": req,
                     "p": path}, R.lo, R.hi, types)
        props = I._props(r, I.SET_FULL_COLS)
        if props:
            _b, R = I._block(t, c, props)
            _unread(R, name, unread)
            add({"k": "bonus", "n": name, "d": "Set", "b": f"Full set bonus, all {len(members)} items worn",
                 "l": req, "p": path}, R.lo, R.hi, types)

    # runewords: one row per kind of base the game makes each in (the runeword reference, D847.1)
    ref = RW.runewords(t)
    rw_bases: dict[str, dict] = {}
    for g in ref["runewords"]:
        for vi, v in enumerate(g["versions"]):
            by_kind: dict[int, set] = {}
            codes_of: dict[int, list] = {}
            for code, _lvl, _eth in v["bases"]:
                d = t.item(code)
                if d is not None and d.gemapplytype in GEM_KIND:
                    by_kind.setdefault(d.gemapplytype, set()).update(_types_of(t, code))
                    codes_of.setdefault(d.gemapplytype, []).append(code)
                    if code not in rw_bases:
                        rw_bases[code] = _rw_base(t, code, ref["bases"].get(code) or {})
            if not by_kind:
                continue
            r = t.runes[v["row"]]
            _b, R = I._block(t, I._Ctx(t, None, None), I._props(r, I.RW_COLS))
            _unread(R, g["name"], unread)
            runes = " ".join(x["name"] for x in v["runes"])
            for kind, types in sorted(by_kind.items()):
                gems = [s for x in v["runes"] for s in gem_stats(t, x["code"], kind)]
                row = {"k": "runeword", "n": g["name"], "d": f"{runes} · in {GEM_KIND[kind]}",
                       "p": f"/runewords/{g['slug']}", "rk": RW_KIND[kind] + (f"-{vi + 1}" if vi else ""), "so": v["sockets"],
                       "in": ", ".join(v["types"]),   # the item compare's kind, sockets and bases (D1018.2, D1018.3)
                       "bs": codes_of[kind]}   # the bases of this kind, in the runeword page's order (D1096.2)
                level(row, v)
                if R.text:
                    row["x"] = list(R.text)
                add(row, R.lo + gems, R.hi + gems, types)

    used: dict[str, int] = {}
    for row in rows:
        for k in row["s"]:
            used[k] = used.get(k, 0) + 1
    stats = sorted(([k, S.labels[k], used[k]] for k in used),
                   key=lambda s: (re.sub(r"^[^A-Za-z]+", "", s[1]).lower(), s[1]))
    cast_used: dict[int, int] = {}
    for row in rows:
        for sk in {c[0] for c in row.get("c", ())}:
            cast_used[sk] = cast_used.get(sk, 0) + 1
    skills = sorted(([sk, clean(_skill(t, sk)), n] for sk, n in cast_used.items()), key=lambda x: (x[1].lower(), x[0]))
    type_list = [[c, I._type_name(t, c), "slot"] for c in SLOTS if c in types_seen]
    type_list += sorted(([c, I._type_name(t, c), "type"] for c in types_seen if c not in SLOTS),
                        key=lambda x: x[1].lower())
    seen_unread, unread_out = set(), []
    for u in unread:
        k = (u["name"], u["property"])
        if k not in seen_unread:
            seen_unread.add(k)
            unread_out.append(u)
    return {"rows": rows, "stats": stats, "skills": skills, "types": type_list, "count": len(rows), "rules": list(RULES),
            "rw_bases": rw_bases, "classes": [[c, n] for c, n in zip(CLASS_CODES, CLASSES)],   # D1096.2
            "left_out": list(LEFT_OUT), "unread": unread_out, "unread_note": UNREAD_NOTE,
            "words": words(t, used, [x[0] for x in type_list])}   # the site search's (D1181.2)


def cached(t: Tables) -> dict:
    """index(t), made once per Tables (the class pages' and the skill pages' item lists read it, D1086.1, D1155.1)."""
    key = "_stat_search_index"
    if key not in t._extra:
        t._extra[key] = index(t)
    return t._extra[key]


def item_row(r: dict, v) -> dict:
    """One index row as another page lists it: its kind, name, what it is (`d`), level (`l`, and `rl` where a skill
    it gives raises it), page and set bonus (`b`), with `v` the number(s) that page lists it by."""
    out = {"k": r["k"], "n": r["n"], "d": r.get("d", ""), "l": r.get("l", 0), "p": r.get("p", ""), "v": list(v)}
    if "rl" in r:
        out["rl"] = r["rl"]
    if r.get("b"):
        out["b"] = r["b"]
    return out


def merged_rows(data: dict, values) -> list[dict]:
    """item_row of every index row for each value `values(row)` gives (a list of lists), unsorted. A runeword made
    in several kinds of base (one index row each) is one row when the value is the same in each, its kinds joined
    in `d` ("Jah Ith Ber · in weapons, armour and helms")."""
    out: list[dict] = []
    seen: dict[tuple, dict] = {}
    for r in data["rows"]:
        for v in values(r):
            if r["k"] != "runeword":
                out.append(item_row(r, v))
                continue
            k = (r.get("p"), tuple(v))
            runes, _, kind = str(r.get("d", "")).partition(" · in ")
            if k in seen:   # a second version of the runeword in the same kind adds nothing to `d`
                if kind and kind not in seen[k]["d"].partition(" · in ")[2].split(", "):
                    seen[k]["d"] += f", {kind}"
                continue
            row = item_row(r, v)
            row["d"] = f"{runes} · in {kind}" if kind else runes
            seen[k] = row
            out.append(row)
    return out

