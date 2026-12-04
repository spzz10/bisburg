"""Gambling odds (Forge #1023, D1023.1-D1023.6): for a character level and a gamble base, the item levels a gamble
window slot holding that base has, its exceptional and elite upgrade chances, and per tier the chance the item is
magic, rare, set or unique, with every unique and set item it can be and the chance of each.

Every rule is the stock gamble fill, which PD2 runs unchanged outside Gheed's map event 18 (brain entry
gamble-window-fill-rolls, D1023.1), and the unique and set rolls every made item goes through, PD2's changes in
(the drop finder's own pools, unique-pick-weighs-rarity-as-is, unique-and-set-row-level-gates-item-level,
treasure-class-unique-and-set-candidates):
- a window has 14 slots: the first a ring, the second an amulet, then 12 random bases;
- each slot rolls its own item level, the character level - 5 + a roll of 0-9, at least 5 and at most 99;
- a random slot picks one of the Gamble.txt bases whose Items level is at most that item level, each as likely;
- the base becomes its exceptional with chance ((item level - exceptional's level) x GambleUber + 1) / 10000, and
  else its elite with ((item level - elite's level) x GambleUltra + 1) / 10000; no elite try when the exceptional
  chance is 0 or less;
- the quality is a roll of 100000: below GambleUnique unique, then GambleSet set, then GambleRare rare, else magic
  (DifficultyLevels, of the game's difficulty);
- a unique takes an enabled, non-ladder UniqueItems row of its base with lvl at most the item level, by rarity, and
  with none becomes rare; a set item a SetItems row of its base the same way (rarity 0 counts 1), with none magic.
- a unique roll whose pick already dropped in the game fails, and the item becomes rare (brain entry
  unique-roll-already-dropped-row-becomes-rare, D1031.1, D1040.1): the fill makes every unique it shows, bought or
  not, so a row an earlier slot of the same fill picked, or a slot of an earlier window of the game
  (`windows_before`), is already marked. A slot picks a row whether or not it is marked, independently of every
  other slot, so the chance the row is still free at slot j is the product of (1 - each earlier slot's chance of
  picking it). A quest base and a row with the UniqueItems nolimit column are never refused.
The buy hands over that very item (the fill makes it whole: quality, row, affixes), so the window's tier is what is
bought; the other numbers stay hidden until then.

Pure: works on a loaded Tables. Chances are exact fractions until the answer is written.
"""

from __future__ import annotations

from fractions import Fraction

from ..tables import Tables
from .brain_values import VALUES as _BRAIN
from .common import DIFFICULTIES, num
from . import basepages as BP
from . import dropfinder as DF
from . import drops as DR
from . import gamble_list as GL

ENTRY = "gamble-window-fill-rolls"
DROPPED_ENTRY = "unique-roll-already-dropped-row-becomes-rare"
WINDOWS_BEFORE_MAX = 100
_V = _BRAIN[ENTRY]
SLOTS = _V["slots"]                       # 14: the fill's loop
FIXED = tuple(_V["fixed_slots"])          # ("rin", "amu"): slot 0 a ring, slot 1 an amulet
SPREAD = tuple(_V["level_spread"])        # (-5, 4): character level - 5 + rand(10)
CLAMP = tuple(_V["level_clamp"])          # (5, 99)
QUALITY_ROLL = _V["quality_roll"]         # 100000
UPGRADE_ROLL = _V["upgrade_roll"]         # 10000
TIERS = ("normal", "exceptional", "elite")
QUALITIES = ("magic", "rare", "set", "unique")
CLVL_MIN, CLVL_MAX = 1, 99

NOTES = (
    "Each slot of a gamble window is made when the window fills: its item level, its base and whether it is "
    "exceptional or elite, its quality and its unique or set item. Buying hands over that item; you see its base, "
    "the rest shows when it is bought. Refreshing the window (PD2 lets the client ask for a new one for free) rolls "
    "every slot again.",
    "The first slot is always a ring and the second an amulet; the other twelve are random bases. A ring or amulet "
    "can also come up in those.",
    "A unique roll with no unique of that base at the item level becomes rare, and a set roll with no set item "
    "becomes magic: those shares are counted under rare and magic.",
    "Ladder-only uniques are left out, as in the drop finder.",
    "Each unique drops once per game, and the window counts as dropping every unique it shows when it fills, "
    "bought or not. A unique roll that picks one of those (from an earlier slot of the same window, or from an "
    "earlier window or drop of the same game) fails, and the item becomes rare instead: three times the "
    "durability and a rare roll at the same item level (magic only if that fails). The chances count the earlier "
    "slots of the window; they are those of the first window of a game, and each refresh makes the uniques less "
    "likely and rares more likely.",
)
LEFT_OUT = (
    "Uniques that dropped earlier in the game from monsters, chests or the cube: the chances assume none has.",
    "Gheed's window in map event 18 (up to five uniques at item level 99, one list for the game) is not this "
    "list and is not counted.",
    "The magic and rare affixes a gamble rolls, and its price.",
)


def _clamp(x: int) -> int:
    return min(max(x, CLAMP[0]), CLAMP[1])


def row_codes(rows: list[dict]) -> list[str]:
    """Gamble.txt's codes in row order, without the "Expansion" divider (a row the game's reader skips) or a row
    with no code."""
    return [c for c in ((r.get("code") or "").strip() for r in rows
                        if (r.get("name") or "").strip().lower() != "expansion") if c]


def gamble_codes(t: Tables) -> tuple[list[str], str]:
    """The Gamble.txt codes the tables know, in row order, and where the list comes from: the table folder's own
    Gamble.txt (extracted with the tables since D1030.1), else, in a folder extracted before that, the kept copy of
    build d966904eb5022c2e's (gamble_list.py, D1023.2)."""
    rows = t.extra("Gamble.txt")
    if rows:
        codes = row_codes(rows)
        src = "Gamble.txt of these tables"
    else:
        codes, src = list(GL.CODES), f"Gamble.txt of build {GL.BUILD}"
    return [c for c in codes if c and t.item(c)], src


class _Pools:
    """The drop finder's unique and set candidates (drops._Calc's own rules and caches), at one item level."""
    unique_pool = DR._Calc.unique_pool
    set_pool = DR._Calc.set_pool
    share = staticmethod(DR._Calc._share)

    def __init__(self, d, ilvl: int):
        self.d, self.ilvl, self.hellbovine = d, ilvl, False


def _diff_row(t: Tables, difficulty: int) -> dict:
    rows = [r for r in t.extra("DifficultyLevels.txt") if (r.get("Name") or "").strip()]
    if not 0 <= difficulty < len(rows):
        raise ValueError(f"no DifficultyLevels row {difficulty}")
    return rows[difficulty]


def _rates(t: Tables, difficulty: int) -> dict:
    r = _diff_row(t, difficulty)
    return {k: num(r.get("Gamble" + k.capitalize(), "")) for k in ("rare", "set", "unique", "uber", "ultra")}


def _levels(clvl: int) -> dict[int, Fraction]:
    """Item level -> its share in one slot: clvl - 5 + a roll of 0-9, clamped to 5-99."""
    n = SPREAD[1] - SPREAD[0] + 1
    out: dict[int, Fraction] = {}
    for r in range(n):
        L = _clamp(clvl + SPREAD[0] + r)
        out[L] = out.get(L, Fraction(0)) + Fraction(1, n)
    return out


def _upgrade(d, code: str, ilvl: int, rates: dict) -> dict[str, Fraction]:
    """The chance the base `code` turns exceptional or elite in a slot of item level `ilvl` (stock D2Game
    6FCDD040): each a roll of 10000 below (ilvl - that tier's Items level) x GambleUber/Ultra + 1."""
    it = d.items[code]
    exc, eli = it["uber"], it["ultra"]
    out = {"normal": Fraction(1), "exceptional": Fraction(0), "elite": Fraction(0)}
    if not exc or exc not in d.items:
        return out
    raw = (ilvl - d.items[exc]["level"]) * rates["uber"] + 1
    if raw <= 0:
        return out
    pe = min(Fraction(raw, UPGRADE_ROLL), Fraction(1))
    pl = Fraction(0)
    if eli and eli in d.items:
        raw2 = (ilvl - d.items[eli]["level"]) * rates["ultra"] + 1
        if raw2 > 0:
            pl = (1 - pe) * min(Fraction(raw2, UPGRADE_ROLL), Fraction(1))
    out.update(normal=1 - pe - pl, exceptional=pe, elite=pl)
    return out


def _quality(d, code: str, ilvl: int, rates: dict, kind_ix: dict, free=None, only=None) -> dict[str, Fraction]:
    """The shares of magic, rare, set and unique for `code` made at `ilvl`, the failed unique and set rolls counted
    where they end; puts each unique's and set item's share in kind_ix[(kind, row)]. free(row): the chance the
    row has not dropped yet in the game when this slot rolls (1 when not given); a picked row that has fails the
    roll and the item becomes rare (D1031.1), counted in out["dropped_rare"] too. only: one (kind, row) whose share
    is wanted (D1139.2): free() is asked for that row alone, so the quality shares are not the slot's and are not
    to be shown; the row's own share is the same as without it."""
    pu = Fraction(rates["unique"], QUALITY_ROLL)
    ps = Fraction(rates["set"], QUALITY_ROLL)
    pr = Fraction(rates["rare"], QUALITY_ROLL)
    out = {"magic": 1 - pu - ps - pr, "rare": pr, "set": Fraction(0), "unique": Fraction(0),
           "dropped_rare": Fraction(0)}
    pools = _Pools(d, ilvl)
    up = pools.unique_pool(code)
    if up:
        for i, _w in up:
            s = pools.share(up, i)
            if s:
                if only is not None:   # that row's share alone; out is not shown (D1139.2)
                    if only == ("unique", i):
                        f = Fraction(1) if free is None else free(i)
                        if f:
                            kind_ix[only] = kind_ix.get(only, Fraction(0)) + pu * s * f
                    continue
                f = Fraction(1) if free is None else free(i)
                out["unique"] += pu * s * f
                out["rare"] += pu * s * (1 - f)
                out["dropped_rare"] += pu * s * (1 - f)
                if f:
                    kind_ix[("unique", i)] = kind_ix.get(("unique", i), Fraction(0)) + pu * s * f
    elif d.items[code]["unique"]:
        out["unique"] += pu   # stays a unique with no row (unique-and-set-row-level-gates-item-level)
    else:
        out["rare"] += pu
    sp = pools.set_pool(code)
    if sp:
        out["set"] += ps
        for i, _w in sp:
            s = pools.share(sp, i)
            if s:
                kind_ix[("set", i)] = kind_ix.get(("set", i), Fraction(0)) + ps * s
    else:
        out["magic"] += ps
    return out


def _limited(d, code: str, row: int) -> bool:
    """Whether a unique roll of base `code` that picks `row` can be refused as already dropped: not for a quest
    base (Items +0x12A, D2Game 6FC2F658) and not for a row with the nolimit column (6FC2EE19)."""
    return not d.items[code]["quest"] and not num(d.unique_rows[row].get("nolimit", ""))


class _Fill:
    """Each slot's chance of picking a unique row in its unique roll, whether or not the row is free (the pick at
    D2Game 6FC2F651 weighs every candidate, dropped ones too): fixed[k] for the fixed slot k, rand for each of the
    other slots, all alike. A row is still free at a slot when no earlier slot of this window and no slot of an
    earlier window picked it."""

    def __init__(self, d, codes: list, lv: dict, rates: dict, windows_before: int):
        self.d, self.codes, self.lv, self.rates, self.n = d, codes, lv, rates, windows_before
        self.level_of = {c: d.items[c]["level"] for c in codes}
        self.allowed = {L: sum(1 for c in codes if self.level_of[c] <= L) for L in lv}
        self.pu = Fraction(rates["unique"], QUALITY_ROLL)
        self.tier_of: dict[str, list] = {}   # a tier's code -> the (gamble base, tier) that make it
        for c in codes:
            it = d.items[c]
            for tier, tc in (("normal", c), ("exceptional", it["uber"]), ("elite", it["ultra"])):
                if tc and tc in d.items:
                    self.tier_of.setdefault(tc, []).append((c, tier))
        self._upg: dict = {}
        self._memo: dict = {}
        self._before: dict = {}

    def _up(self, c: str, L: int) -> dict:
        k = (c, L)
        if k not in self._upg:
            self._upg[k] = _upgrade(self.d, c, L, self.rates)
        return self._upg[k]

    def _pick(self, row: int, code: str, base: str, tier: str, L: int) -> Fraction:
        """One slot at item level L holding gamble base `base`: its chance of picking `row` (of tier code `code`)."""
        pool = _Pools(self.d, L).unique_pool(code)
        if row not in dict(pool):
            return Fraction(0)
        return self._up(base, L)[tier] * self.pu * _Pools.share(pool, row)

    def picks(self, row: int) -> tuple:
        """(fixed slots' chances, a random slot's chance) of picking `row`."""
        if row in self._memo:
            return self._memo[row]
        code = (self.d.unique_rows[row].get("code") or "").strip()
        fixed = []
        for fc in FIXED:
            fixed.append(sum((p * self._pick(row, code, fc, tier, L) for L, p in self.lv.items()
                              for b, tier in self.tier_of.get(code, ()) if b == fc), Fraction(0)))
        rand = Fraction(0)
        for L, p in self.lv.items():
            if not self.allowed[L]:
                continue
            for b, tier in self.tier_of.get(code, ()):
                if self.level_of[b] <= L:
                    rand += p * Fraction(1, self.allowed[L]) * self._pick(row, code, b, tier, L)
        self._memo[row] = (tuple(fixed), rand)
        return self._memo[row]

    def window_free(self, row: int) -> Fraction:
        """The chance a whole window leaves `row` unpicked."""
        fixed, rand = self.picks(row)
        out = (1 - rand) ** (SLOTS - len(FIXED))
        for a in fixed:
            out *= 1 - a
        return out

    def free(self, row: int, fixed_w: dict, rand_w: Fraction) -> Fraction:
        """The chance `row` is still free when a slot rolls, the slot being fixed slot k with weight fixed_w[k]
        and one of the random slots (each as likely) with weight rand_w."""
        fixed, rand = self.picks(row)
        before = self._before.get(row)
        if before is None:   # the same for every slot of this answer: worked out once (D1139.2)
            before = self._before[row] = self.window_free(row) ** self.n
        tot, acc = Fraction(0), Fraction(0)
        for k, w in fixed_w.items():
            f = Fraction(1)
            for a in fixed[:k]:
                f *= 1 - a
            acc += w * f
            tot += w
        if rand_w:
            lead = Fraction(1)
            for a in fixed:
                lead *= 1 - a
            m = SLOTS - len(FIXED)
            # mean over the random slots j = 0 .. m-1 of (1 - rand) ** j
            mean = Fraction(m) if not rand else (1 - (1 - rand) ** m) / rand
            acc += rand_w * lead * mean / m
            tot += rand_w
        return before * acc / tot if tot else before


def _type_name(t: Tables, code: str) -> str:
    row = t.type_row.get(code.strip().lower()) if code else None
    return (row or {}).get("ItemType", "").strip() or code


def _pct(p: Fraction) -> float:
    return float(f"{float(p) * 100:.4g}")


def _one_in(p: Fraction):
    return float(f"{float(1 / p):.4g}") if p > 0 else None


def _num(p: Fraction) -> dict:
    return {"pct": _pct(p), "one_in": _one_in(p)}


def _item_paths(t: Tables) -> dict:
    """(kind, row) -> the item page of each unique and set item (the drop finder's slugs, D854.3)."""
    return {(e["kind"], e["row"]): "/drops/item/" + e["slug"] for e in DF.index(t)["items"]
            if e.get("kind") in ("unique", "set") and isinstance(e.get("row"), int)}


def _base_path(slugs: dict, code: str):
    return f"/bases/{slugs[code]}" if code in slugs else None


def bases(t: Tables) -> dict:
    """The gamble bases for the page's picker: code, name, Items level, exceptional and elite codes and names; and
    the uniques and set items a window can show, for its item picker (`gambleable`, D1139.1)."""
    d = DR._data(t)
    codes, src = gamble_codes(t)
    slugs = BP.slugs(t)
    out = []
    for c in codes:
        it = d.items.get(c) or {}
        row = {"code": c, "name": DR._item_name(t, c), "level": it.get("level", 0), "type": it.get("type", ""),
               "type_name": _type_name(t, it.get("type", "")), "bp": _base_path(slugs, c)}
        for tier, key in (("exceptional", "uber"), ("elite", "ultra")):
            u = it.get(key) or ""
            if u and u in d.items:
                row[tier] = {"code": u, "name": DR._item_name(t, u), "level": d.items[u]["level"],
                             "bp": _base_path(slugs, u)}
        out.append(row)
    diffs = [_rates(t, i) for i in range(len(DIFFICULTIES))]
    return {"bases": out, "source": src, "difficulties": list(DIFFICULTIES),
            "same_in_every_difficulty": all(r == diffs[0] for r in diffs), "rates": diffs,
            "clvl": [CLVL_MIN, CLVL_MAX], "items": gambleable(t)}


def odds(t: Tables, clvl: int, code: str, difficulty: int = 2, windows_before: int = 0, only=None) -> dict:
    """The odds of one gamble base for a character of level `clvl` (see the module's docstring), in the window
    that fills after `windows_before` earlier windows of the same game (0: the game's first). only: a (kind, row)
    whose chance alone is wanted (D1139.2): each tier lists that item only and has no quality shares, and the
    other rows' already-dropped chances are not worked out (with many refreshes they are most of the cost); the
    tiers' and that item's numbers are the same as without it."""
    if not isinstance(clvl, int) or not CLVL_MIN <= clvl <= CLVL_MAX:
        raise ValueError(f"character level must be {CLVL_MIN}-{CLVL_MAX}")
    if not isinstance(windows_before, int) or isinstance(windows_before, bool) \
            or not 0 <= windows_before <= WINDOWS_BEFORE_MAX:
        raise ValueError(f"windows_before must be 0-{WINDOWS_BEFORE_MAX}")
    codes, src = gamble_codes(t)
    if code not in codes:
        raise ValueError(f"{code!r} is not a gamble base")
    only = tuple(only) if only is not None else None
    d = DR._data(t)
    rates = _rates(t, difficulty)
    lv = _levels(clvl)
    level_of = {c: d.items[c]["level"] for c in codes}
    # Where a slot holding this base comes from: the fixed ring or amulet slot, or a random slot that picked it
    # among the bases its item level allows.
    weight: dict[int, Fraction] = {}
    fixed_w: dict[int, dict] = {}   # item level -> {fixed slot: its weight}
    rand_w: dict[int, Fraction] = {}
    for L, p in lv.items():
        w = Fraction(0)
        for k, fixed in enumerate(FIXED):
            if code == fixed:
                w += p
                fixed_w.setdefault(L, {})[k] = p
        allowed = sum(1 for c in codes if level_of[c] <= L)
        if allowed and level_of[code] <= L:
            rand_w[L] = (SLOTS - len(FIXED)) * p * Fraction(1, allowed)
            w += rand_w[L]
        if w:
            weight[L] = w
    per_window = sum(weight.values(), Fraction(0))
    if not per_window:
        return {"clvl": clvl, "code": code, "name": DR._item_name(t, code), "difficulty": difficulty,
                "windows_before": windows_before, "per_window": 0.0, "levels": [], "tiers": [], "source": src, "notes": list(NOTES),
                "left_out": list(LEFT_OUT), "never": f"a level {clvl} character never sees this base: its Items level "
                f"{level_of[code]} is above every item level a slot rolls"}
    p_level = {L: w / per_window for L, w in weight.items()}
    fill = _Fill(d, codes, lv, rates, windows_before)
    paths, slugs = _item_paths(t), BP.slugs(t)
    tiers = []
    upg = {L: _upgrade(d, code, L, rates) for L in p_level}
    it = d.items[code]
    for tier, tcode in (("normal", code), ("exceptional", it["uber"]), ("elite", it["ultra"])):
        pt = sum((p_level[L] * upg[L][tier] for L in p_level), Fraction(0))
        if pt <= 0:
            continue
        lvl_t = {L: p_level[L] * upg[L][tier] / pt for L in p_level if upg[L][tier]}
        q = {k: Fraction(0) for k in QUALITIES}
        dropped_rare = Fraction(0)
        rows: dict = {}
        for L, pl in lvl_t.items():
            here: dict = {}
            fw, rw = fixed_w.get(L, {}), rand_w.get(L, Fraction(0))

            def free(i, fw=fw, rw=rw):
                return fill.free(i, fw, rw) if _limited(d, tcode, i) else Fraction(1)
            qq = _quality(d, tcode, L, rates, here, free, only)
            if only is None:
                for k in QUALITIES:
                    q[k] += pl * qq[k]
                dropped_rare += pl * qq["dropped_rare"]
            for key, s in here.items():
                rows[key] = rows.get(key, Fraction(0)) + pl * s
        items = []
        for (kind, i), p in rows.items():
            if only is not None and (kind, i) != tuple(only):
                continue
            r = (d.unique_rows if kind == "unique" else d.set_rows)[i]
            items.append({"kind": kind, "row": i, "name": t.unique_name(i) if kind == "unique" else t.set_name(i),
                          "lvl": num(r.get("lvl", "")), "lvlreq": num(r.get("lvl req", "")),
                          "rarity": num(r.get("rarity", "")), "p": paths.get((kind, i)), **_num(p),
                          "of_quality": _pct(p / q[kind]) if q[kind] and only is None else None})
        items.sort(key=lambda e: (e["kind"] != "unique", -e["pct"], e["name"]))
        tiers.append({"tier": tier, "code": tcode, "name": DR._item_name(t, tcode), "level": d.items[tcode]["level"],
                      "bp": _base_path(slugs, tcode),
                      **_num(pt), "levels": [[L, _pct(p)] for L, p in sorted(lvl_t.items())],
                      **({} if only is not None else {"quality": {k: _num(v) for k, v in q.items()},
                                                      "unique_already_dropped": _num(dropped_rare)}),
                      "items": items})
    return {"clvl": clvl, "code": code, "name": DR._item_name(t, code), "difficulty": difficulty,
            "windows_before": windows_before, "bp": _base_path(slugs, code), "per_window": float(f"{float(per_window):.4g}"),
            "levels": [[L, _pct(p)] for L, p in sorted(p_level.items())],
            "upgrade": [[L, _pct(u["exceptional"]), _pct(u["elite"])] for L, u in sorted(upg.items())],
            "tiers": tiers, "rates": rates, "source": src, "notes": list(NOTES), "left_out": list(LEFT_OUT)}


def _tiers_of(d, codes: list, code: str) -> list:
    """Every (gamble base, tier) whose window slot can show `code`: the base itself, or its exceptional or elite
    (a Coronet is a gamble base and a Circlet's exceptional, D1139.3)."""
    out = []
    for c in codes:
        it = d.items.get(c) or {}
        for tier, tcode in (("normal", c), ("exceptional", it.get("uber")), ("elite", it.get("ultra"))):
            if tcode and tcode == code:
                out.append((c, tier))
    return out


def _tier_of(d, codes: list, code: str):
    """The first (gamble base, tier) of `_tiers_of`, or (None, None)."""
    got = _tiers_of(d, codes, code)
    return got[0] if got else (None, None)


def _entry(t: Tables, item: str) -> dict:
    e = next((x for x in DF.index(t)["items"] if x.get("slug") == item), None)
    if e is None:
        raise ValueError(f"{item!r} is not an item of the drop finder")
    if e.get("kind") not in ("unique", "set") or not isinstance(e.get("row"), int):
        raise ValueError(f"{item!r} is not a unique or set item")
    return e


def _slot_lvls(clvl: int) -> tuple:
    lv = _levels(clvl)
    return min(lv), max(lv)


def _sig(x: float) -> float:
    return float(f"{x:.4g}")


def _scan(t: Tables, e: dict, pairs: list, difficulty: int, windows_before: int) -> list:
    """Each character level's best (gamble base, tier) for the item, from `odds` alone (with `only`, D1139.2):
    [clvl, slot %, base, tier, tier %, item %, [lowest, highest item level of the tier's slots]], slot % 0 where
    no pair shows the item (then base and tier are the first pair's and the numbers 0). A slot's chance is the
    tier's chance times the item's chance in that tier (D1023.6, D1076.2); a tie goes to the first pair."""
    kind, row = e["kind"], e["row"]
    out = []
    for clvl in range(CLVL_MIN, CLVL_MAX + 1):
        best = None
        for base, tier in pairs:
            a = odds(t, clvl, base, difficulty, windows_before, only=(kind, row))
            tr = next((x for x in a["tiers"] if x["tier"] == tier), None)
            it = next((x for x in (tr or {}).get("items", ()) if x["kind"] == kind and x["row"] == row), None)
            if it is None:
                continue
            slot = _sig(tr["pct"] * it["pct"] / 100)
            if best is None or slot > best[1]:
                ls = [L for L, _p in tr["levels"]]
                best = [clvl, slot, base, tier, tr["pct"], it["pct"], [min(ls), max(ls)], a["per_window"]]
        out.append(best or [clvl, 0.0, pairs[0][0], pairs[0][1], 0.0, 0.0, list(_slot_lvls(clvl)), 0.0])
    return out


def _why_zero(t: Tables, d, e: dict, pairs: list, clvl: int, rates: dict) -> tuple:
    """Why no slot at character level `clvl` is the item, as (key, words), from the rules `odds` follows:
    "base" no slot rolls the gamble base's Items level, "tier" the base never comes in the item's tier at these item
    levels, "ilvl" the item's lvl is above every item level of these slots, "rarity" it weighs 0 in its roll."""
    lo, hi = _slot_lvls(clvl)
    row = (d.unique_rows if e["kind"] == "unique" else d.set_rows)[e["row"]]
    need = num(row.get("lvl", ""))
    name = e.get("name") or ""
    if need > hi:
        return "ilvl", (f"{name} needs item level {need}; a level {clvl} character's slots roll item levels "
                        f"{lo}-{hi}")
    reasons = []
    for base, tier in pairs:
        bl = d.items[base]["level"]
        if base not in FIXED and bl > hi:
            reasons.append(("base", f"the {DR._item_name(t, base)} (Items level {bl}) never shows in a slot of item "
                                    f"level {lo}-{hi}"))
            continue
        if not any(_upgrade(d, base, L, rates)[tier] for L in range(max(lo, bl if base not in FIXED else lo), hi + 1)):
            reasons.append(("tier", f"a {DR._item_name(t, base)} never comes {tier} at item levels {lo}-{hi}"
                                    + (f" (its {tier} needs item level {d.items[e['code']]['level']} and up)"
                                       if tier != "normal" else "")))
            continue
        reasons.append(("rarity", f"{name} weighs 0 in the {e['kind']} roll of its base"))
    key = reasons[0][0]
    return key, "; ".join(w for _k, w in reasons)


def _possible(d, codes: list, e: dict, rates: dict) -> list:
    """The (gamble base, tier) pairs of `_tiers_of` that some slot of some window can show as the item: an item
    level 5-99 at which the base can be in the slot, comes in the tier and the item has a share of its roll (the
    same pools and upgrade chances `odds` uses; every item level 5-99 is some character level's)."""
    out = []
    lvl = num(((d.unique_rows if e["kind"] == "unique" else d.set_rows)[e["row"]]).get("lvl", ""))
    for base, tier in _tiers_of(d, codes, str(e.get("code") or "")):
        start = max(CLAMP[0], lvl, 0 if base in FIXED else d.items[base]["level"])
        for L in range(start, CLAMP[1] + 1):
            if not _upgrade(d, base, L, rates)[tier]:
                continue
            p = _Pools(d, L)
            pool = p.unique_pool(e["code"]) if e["kind"] == "unique" else p.set_pool(e["code"])
            if e["row"] in dict(pool) and _Pools.share(pool, e["row"]):
                out.append((base, tier))
                break
    return out


def gambleable(t: Tables) -> list:
    """The uniques and set items a gamble window can show, in some difficulty, for the gambling page's item picker
    (D1139.1): [{slug, name, kind, base, tier}], uniques first, each kind by name."""
    d = DR._data(t)
    codes, _src = gamble_codes(t)
    rates = [_rates(t, i) for i in range(len(DIFFICULTIES))]
    out = []
    for e in DF.index(t)["items"]:
        if e.get("kind") not in ("unique", "set") or not isinstance(e.get("row"), int):
            continue
        for r in rates:
            pairs = _possible(d, codes, e, r)
            if pairs:
                out.append({"slug": e["slug"], "name": e.get("name"), "kind": e["kind"], "base": pairs[0][0],
                            "tier": pairs[0][1]})
                break
    out.sort(key=lambda x: (x["kind"] != "unique", str(x["name"]).lower()))
    return out


RANK_TOP = 10


def rank(t: Tables, item: str, difficulty: int = 2, windows_before: int = 0) -> dict:
    """Every character level 1-99 ranked by a unique's or set item's chance per gamble (Forge #1139, D1139.1): per
    level the gamble base to buy and its slot chance (`_scan`, `odds` alone), the best RANK_TOP levels, and each
    run of levels with no chance and why. windows_before as `odds` takes it (D1040.1, D1050.1)."""
    if not isinstance(windows_before, int) or isinstance(windows_before, bool) \
            or not 0 <= windows_before <= WINDOWS_BEFORE_MAX:
        raise ValueError(f"windows_before must be 0-{WINDOWS_BEFORE_MAX}")
    e = _entry(t, item)
    d = DR._data(t)
    codes, src = gamble_codes(t)
    code = str(e.get("code") or "")
    out = {"item": item, "kind": e["kind"], "row": e["row"], "name": e.get("name"), "code": code,
           "code_name": DR._item_name(t, code), "difficulty": difficulty, "windows_before": windows_before,
           "source": src, "p": _item_paths(t).get((e["kind"], e["row"])), "left_out": list(LEFT_OUT)}
    row = (d.unique_rows if e["kind"] == "unique" else d.set_rows)[e["row"]]
    out["lvl"] = num(row.get("lvl", ""))
    pairs = _tiers_of(d, codes, code)
    if not pairs:
        return {**out, "never": f"{DR._item_name(t, code)} is not on the gamble list, in any tier"}
    rates = _rates(t, difficulty)
    slugs = BP.slugs(t)
    out["bases"] = [{"base": b, "base_name": DR._item_name(t, b), "tier": tr, "level": d.items[b]["level"],
                     "fixed": b in FIXED, "bp": _base_path(slugs, b)} for b, tr in pairs]
    levels = _scan(t, e, pairs, difficulty, windows_before)
    rows = [{"clvl": c, "slot_pct": s, "slot_one_in": _sig(100 / s) if s > 0 else None, "base": b, "tier": tr,
             "tier_pct": tp, "item_pct": ip, "item_levels": il, "per_window": pw}
            for c, s, b, tr, tp, ip, il, pw in levels]
    zero, run = [], None
    for r in rows:
        if r["slot_pct"] > 0:
            run = None
            continue
        key, words = _why_zero(t, d, e, pairs, r["clvl"], rates)
        if run is not None and run["why"] == key and run["to"] == r["clvl"] - 1:
            run["to"], run["text"] = r["clvl"], words   # the words of the run's last (highest) level
        else:
            run = {"from": r["clvl"], "to": r["clvl"], "why": key, "text": words}
            zero.append(run)
    out.update(levels=rows, zero=zero)
    some = [r for r in rows if r["slot_pct"] > 0]
    if not some:
        return {**out, "never": f"no {DR._item_name(t, code)} slot of a gamble window is ever {e.get('name')} "
                                f"(at every character level {CLVL_MIN}-{CLVL_MAX})"}
    top = sorted(some, key=lambda r: (-r["slot_pct"], r["clvl"]))
    out.update(best=top[:RANK_TOP], first_clvl=some[0]["clvl"], last_clvl=some[-1]["clvl"],
               same_levels=[r["clvl"] for r in some if r["slot_pct"] == top[0]["slot_pct"]])
    return out


def best_level(t: Tables, item: str, difficulty: int = 2) -> dict:
    """Where a unique or set item (a drop finder slug, D854.3) is likeliest in a gamble window (Forge #1076,
    D1076.2): `odds` at every character level for the gamble base whose window slot can show the item's base, and
    the level at which a slot showing that base is the item most often. A slot's chance is the tier's chance
    times the item's chance in that tier, both as `odds` gives them (D1023.6); a tie goes to the lowest level.
    Nothing here is a new rule: every number is one `odds` answer's; the levels are `rank`'s (D1139.3)."""
    r = rank(t, item, difficulty)
    out = {k: r[k] for k in ("item", "kind", "row", "name", "code", "difficulty", "source")}
    if "bases" not in r:
        return {**out, "never": r["never"]}
    if r.get("never"):
        b0 = r["bases"][0]
        return {**out, "base": b0["base"], "base_name": b0["base_name"], "tier": b0["tier"],
                "tier_name": r["code_name"], "never": r["never"]}
    b = r["best"][0]
    a = odds(t, b["clvl"], b["base"], difficulty)
    tr = next(x for x in a["tiers"] if x["tier"] == b["tier"])
    it = next(x for x in tr["items"] if x["kind"] == r["kind"] and x["row"] == r["row"])
    same = r["same_levels"]
    return {**out, "base": b["base"], "base_name": DR._item_name(t, b["base"]), "tier": b["tier"],
            "tier_name": r["code_name"], "clvl": b["clvl"], "tier_pct": b["tier_pct"], "item_pct": b["item_pct"],
            "of_quality": it["of_quality"], "slot_pct": b["slot_pct"],
            "slot_one_in": float(f"{100 / b['slot_pct']:.4g}") if b["slot_pct"] > 0 else None,
            "item_levels": b["item_levels"], "per_window": b["per_window"], "same_levels": [same[0], same[-1]],
            "first_clvl": r["first_clvl"], "address": f"/gambling?clvl={b['clvl']}&base={b['base']}",
            "rank_address": f"/gambling?item={item}"}
