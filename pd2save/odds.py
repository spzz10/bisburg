"""The odds calculator (Forge #937, D937.1-D937.5): the chance of an outcome per try, the average number of tries
and the tries for a 50% and a 90% chance, for a Worldstone Shard corruption, a desecration, a cube socket recipe
and a craft.

No chance is made here. Each one is a tool's answer that rests on a brain entry, taken as whole numbers so that
chances add up without rounding:
- a corruption outcome: the share of the cube's roll its row covers, `forge.corruption_outcomes` (weight / of;
  corruption-outcome-roll-ops-16-18);
- how many sockets a `sock` mod gives: any whole value from min to max, each as likely (property-roll-min-max-
  swapped), at least 1 and at most what the base can have (property-func-14-socket-count);
- a desecration: the altar's success chance by Lucion tier and PD2's roll over the amulet pool
  (`forge.desecration_success`, `forge.desecration_chances`; orifice-and-object-621);
- an affix on a crafted item: the affix lookup's pools and slot loops (pd2save/gamedata/affixes.py;
  affix-pick-by-weight-and-group, rare-and-crafted-affix-counts, affix-slots-of-rare-and-crafted-items).

What this module adds is the arithmetic of trying again: with chance p a try, the tries needed are geometric, so
the average is 1 / p and the fewest tries n with 1 - (1 - p)^n >= c are those for a chance c of at least one hit.
The page's own sum over the outcomes a visitor ticks (webui/static/app.js oddsTries) is the same arithmetic on the
same whole numbers, and a test holds the two together.

Pure: works on a loaded Tables and opens nothing else.
"""

from __future__ import annotations

from fractions import Fraction
from math import ceil, log, log1p
import re

from . import forge
from .gamedata import cube as gd_cube
from .tables import Tables

HALF, NINETY = Fraction(1, 2), Fraction(9, 10)
SOCK = "sock"            # CubeMain's socket mod (Properties func 14)
NO_SOCKETS = "nos"       # CubeMain input modifier: the item has no sockets


def _i(v) -> int:
    return forge._i(v)


def tries_for(p: Fraction, share: Fraction) -> int | None:
    """The fewest tries with at least `share` chance of one hit or more, when a try hits with chance p; None when
    p is 0. Exact: the first n with (1 - p)^n <= 1 - share. That n is worked out in floating point, and tested
    in whole numbers only where the float stands too close to a whole number to be trusted (an affix's chance has
    a denominator of ninety digits, and its powers are costly)."""
    if p <= 0:
        return None
    if p >= share:
        return 1
    q, miss = 1 - p, 1 - share
    x = log(float(miss)) / log1p(-float(p))
    n = max(2, ceil(x))
    if abs(x - round(x)) > max(1e-9, x * 1e-12):
        return n
    still_short = lambda k: q.numerator ** k * miss.denominator > miss.numerator * q.denominator ** k
    n = max(2, round(x))
    while n > 2 and not still_short(n - 1):
        n -= 1
    while still_short(n):
        n += 1
    return n


def tries(p: Fraction) -> dict:
    """{"chance": percent, "average": tries, "half": tries for 50%, "ninety": tries for 90%} of a chance p a try."""
    if p <= 0:
        return {"chance": 0.0, "average": None, "half": None, "ninety": None}
    return {"chance": float(f"{float(p) * 100:.4g}"), "average": float(f"{float(1 / p):.4g}"),
            "half": tries_for(p, HALF), "ninety": tries_for(p, NINETY)}


def _common(parts: list[Fraction]) -> int:
    d = 1
    for x in parts:
        d = d * x.denominator // _gcd(d, x.denominator)
    return d


def _gcd(a: int, b: int) -> int:
    while b:
        a, b = b, a % b
    return a


# ---------------------------------------------------------------------------------- sockets

def socket_split(lo: int, hi: int, cap: int) -> dict[int, Fraction]:
    """Sockets -> chance, for a `sock` mod of min `lo` and max `hi` on a base that can have `cap` sockets: the roll
    is any whole value from the smaller to the larger (property-roll-min-max-swapped), and the item gets it, at
    least 1 and at most `cap` (property-func-14-socket-count)."""
    lo, hi = sorted((lo, hi))
    out: dict[int, Fraction] = {}
    for v in range(lo, hi + 1):
        n = min(max(v, 1), cap)
        out[n] = out.get(n, Fraction(0)) + Fraction(1, hi - lo + 1)
    return out


def _sock_range(r: dict) -> tuple[int, int] | None:
    for n in range(1, 6):
        if r.get(f"mod {n}", "").strip() == SOCK:
            return _i(r.get(f"mod {n} min")), _i(r.get(f"mod {n} max"))
    return None


def _materials(t: Tables, r: dict) -> list[str]:
    """What a row's transmute uses up besides its first input: its other inputs, in the cube tool's words, less
    those an output hands back."""
    rec = gd_cube._recipe(t, r, 0)
    back = [o.get("item") for o in rec.get("outputs") or []][1:]
    out = []
    for x in (rec.get("inputs") or [])[1:]:
        if x in back:
            back.remove(x)
        else:
            out.append(x)
    return out


# ---------------------------------------------------------------------------------- corruptions

def corruption(t: Tables, outs: list[dict], caps: list[int]) -> dict:
    """The calculator's numbers for one corruption case (the forge's outcomes `outs` of one item): every outcome
    alone and the whole-number weights the page adds up when a visitor would take several.

    {"of": the common denominator, "weights": {outcome id: weight}, "tries": {outcome id: `tries` of that outcome
    alone}, "ranges": {outcome id: `roll_ranges` of its mods} for the outcomes with a mod that rolls, "brick": the
    weight of the outcomes that do
    not keep the item (it turns into another), "sockets": {cap: [[sockets, weight], ...]} for each of `caps`
    (what a base that can have that many sockets gets from the rows that only add sockets), "socket_rows": their
    ids, "uses": what each try uses up besides the item}."""
    rows = forge._cube(t)
    chance = {o["id"]: Fraction(o["weight"], o["of"]) for o in outs}
    only_sockets = [o for o in outs if o.get("mods") == [SOCK] and _sock_range(rows[o["id"]])]
    by_cap: dict[int, dict[int, Fraction]] = {}
    for cap in caps if only_sockets else []:
        got: dict[int, Fraction] = {}
        for o in only_sockets:
            for n, p in socket_split(*_sock_range(rows[o["id"]]), cap).items():
                got[n] = got.get(n, Fraction(0)) + chance[o["id"]] * p
        by_cap[cap] = got
    of = _common(list(chance.values()) + [p for got in by_cap.values() for p in got.values()])
    whole = lambda p: int(p * of)
    uses: list[list[str]] = []
    for o in outs:
        m = _materials(t, rows[o["id"]])
        if m not in uses:
            uses.append(m)
    ranges: dict[str, list[dict]] = {}   # a wanted roll inside an outcome's range (D989.1)
    for o in outs:
        if o.get("output") != "useitem" or not o.get("forgeable") or o in only_sockets:
            continue
        try:
            props = [p for p in forge._cube_props(t, rows[o["id"]], "x", "corruption")
                     if p.code not in ("corrupt", "corruptnum")]
        except forge.ForgeError:
            continue
        got = roll_ranges(t, props, {x["key"]: x["line"] for x in o.get("rolls") or []})
        if got:
            ranges[str(o["id"])] = got
    return {"of": of, "weights": {str(o["id"]): whole(chance[o["id"]]) for o in outs}, "ranges": ranges,
            "tries": {str(o["id"]): tries(chance[o["id"]]) for o in outs},
            "brick": whole(sum((chance[o["id"]] for o in outs if o.get("output") != "useitem"), Fraction(0))),
            "sockets": {str(cap): [[n, whole(p)] for n, p in sorted(got.items())] for cap, got in by_cap.items()},
            "socket_rows": [o["id"] for o in only_sockets],
            "uses": uses[0] if len(uses) == 1 else [" or ".join("; ".join(m) for m in uses)]}


# ---------------------------------------------------------------------------------- the desecration

def desecration(t: Tables, code: str) -> dict | None:
    """The Sacrifice Altar's odds for an amulet base (orifice-and-object-621), or None when `code` is not
    desecrated or the tables have no pool: the success chance by Lucion tier and each outcome of the pool with its
    weight of the roll and the tries it takes at each tier (a try hits when the altar succeeds and gives it)."""
    it = {"code": code, "quality": forge.QUALITY_IDS["rare"], "ilvl": forge.MAX_LEVEL, "sockets": 0,
          "ethereal": False, "runeword": False, "unique_id": None, "set_id": None, "corrupted": True}
    if forge.desecration_why(t, it) is not None:
        return None
    chances = forge.desecration_chances(t, it)
    outs = [o for o in forge.desecration_outcomes(t, it) if chances.get(o["id"])]
    if not outs:
        return None
    of = _common([chances[o["id"]] for o in outs])
    success = forge.desecration_success()
    tiers = [{"tier": x["tier"], "percent": x["percent"]} for x in success["by_tier"]]
    for o in outs:
        o["weight"], o["of"] = int(chances[o["id"]] * of), of
        o["tries"] = {str(x["tier"]): tries(Fraction(x["percent"], 100) * chances[o["id"]]) for x in tiers}
    return {"tiers": tiers, "of": of, "outcomes": outs, "success": success["text"],
            "uses": ["a corrupted amulet that is not desecrated yet, and one game's Sacrifice Altar (the altar "
                     "takes one amulet a game)"],
            "notes": ["When the altar fails, the amulet is lost: a new item level 99 rare amulet comes in its "
                      "place, already corrupted and desecrated, so every try uses up the amulet put in.",
                      "The desecration can give the same mod the amulet's corruption gave.",
                      "Read from ProjectDiablo.dll's code, not checked in the game."]}


# ---------------------------------------------------------------------------------- cube socket recipes

def recipe_sockets(t: Tables, r: dict) -> dict | None:
    """A cube recipe that puts a rolled number of sockets on the item put in (a `sock` mod with a range, output
    the item itself, no Worldstone Shard), or None: {"min", "max", "of", "caps": {cap: [[sockets, weight,
    tries], ...]}, "uses", "once"} for every socket count the bases its first input takes can have at item level
    99. `once`: the recipe asks for an item without sockets, so an item gets one try."""
    rng = _sock_range(r)
    if rng is None or rng[0] == rng[1] or forge._is_shard_row(r) or r.get("enabled", "").strip() != "1":
        return None
    if r.get("output", "").strip().strip('"') != "useitem":
        return None
    parts = [p.strip() for p in r.get("input 1", "").strip().strip('"').split(",")]
    head = parts[0]
    codes = [c for c, d in t.items.items() if not d.quest
             and (t.is_type(c, head) if head in t.type_row else c == head)]
    caps = sorted({forge.max_sockets(t, c, forge.MAX_LEVEL) for c in codes} - {0})
    if not caps:
        return None
    lo, hi = sorted(rng)
    of = hi - lo + 1
    return {"min": lo, "max": hi, "of": of,
            "caps": {str(cap): [[n, int(p * of), tries(p)] for n, p in sorted(socket_split(lo, hi, cap).items())]
                     for cap in caps},
            "uses": _materials(t, r), "once": NO_SOCKETS in parts[1:]}


# ---------------------------------------------------------------------------------- crafts

def craft_rows(t: Tables) -> tuple[dict[int, dict], dict[str, list[list[str]]]]:
    """({CubeMain row index: {"recipe", "takes", "ethereal"}} for every enabled crafting row, {takes: [[slug,
    name], ...]}): the recipe the affix lookup knows the row by (forge.craft_recipes lists rows of one result once,
    under the first; the lookup lists no ethereal-only row, so such a row goes by its twin that is not) and the
    bases that can be crafted with it, by the lookup's own addresses."""
    from .gamedata import affixes as A
    cube = forge._cube(t)
    listed: dict[tuple, int] = {}       # (base type, mods) -> the row the lookup lists: the first that is not ethereal-only
    for rec in forge.craft_recipes(t):
        takes, eth, mods = _craft_sig(cube[rec["id"]])
        if not eth:
            listed.setdefault((takes, _lines_of(mods)), rec["id"])
    rows: dict[int, dict] = {}
    for i, r in enumerate(cube):
        if r.get("enabled", "").strip() != "1" or not r.get("output", "").strip().strip('"').endswith(",crf"):
            continue
        takes, eth, mods = _craft_sig(r)
        if (takes, _lines_of(mods)) in listed:
            rows[i] = {"recipe": listed[(takes, _lines_of(mods))], "takes": takes, "ethereal": eth}
    slugs = A.base_slugs(t)
    bases: dict[str, list[list[str]]] = {}
    for takes in sorted({c["takes"] for c in rows.values()}):
        bases[takes] = [[slugs[c], forge.tooltip.clean(t.item_name(c))] for c in A._bases(t)
                        if (t.is_type(c, takes) if takes in t.type_row else c == takes)
                        and "crafted" in A._qualities(t, c)]
    return rows, bases


def _lines_of(mods: tuple) -> tuple:
    """A craft row's mods without the `ethereal` one an ethereal-only row adds: the lines its twin gives too."""
    return tuple(m for m in mods if m[0] and m[0] != "ethereal")


def _craft_sig(r: dict) -> tuple:
    """forge._craft_recipes_raw's test of "the same result": the base type, ethereal or not, and the mods."""
    parts = r.get("input 1", "").strip().strip('"').split(",")
    mods = tuple(sorted((r.get(f"mod {n}", ""), r.get(f"mod {n} param", ""), r.get(f"mod {n} min", ""),
                         r.get(f"mod {n} max", "")) for n in range(1, 6)))
    return parts[0], "eth" in parts, mods


def affixes(t: Tables, out: dict, chance: dict, combine: dict | None = None) -> None:
    """Put the calculator's numbers on an affix lookup (gamedata.affixes.lookup's answer `out`, with the exact
    chances `chance` it worked out): each affix's chance of being on the item as a number of 0-1 (`p`), the
    tries it takes alone (`tries`) and its ranges (`ranges`, D989.1); what the page needs for the chance of several
    ticked affixes on one item (`combine`, D989.2: `combine_view` of the lookup's own `combine`, None when that
    chance is left open); for a craft, what a try uses up: every input of the recipe."""
    out["combine"] = combine_view(combine)
    code, ilvl = out["base"]["code"], out["ilvl"]
    bdef, weapon = t.item(code), t.is_type(code, "weap")
    for key, suffix in (("prefixes", False), ("suffixes", True)):
        for e in out[key]:
            p = chance.get((suffix, e["id"]))
            if p is not None:
                e["p"], e["tries"] = float(p), tries(p)
            try:   # a wanted roll inside the affix's ranges (D989.1)
                props = forge._affix_props(t, t.magic_affix(suffix, e["id"]), "m", "affix")
                plan = forge.Plan()
                forge._apply(t, props, {}, bdef, weapon, ilvl, {}, plan)
            except forge.ForgeError:
                continue
            got = roll_ranges(t, props, {x["key"]: x["line"] for x in plan.rolls})
            if got:
                e["ranges"] = got
    rec = out.get("recipe")
    if rec:
        rec["uses"] = gd_cube._recipe(t, forge._cube(t)[rec["id"]], 0).get("inputs") or []
    out["odds_notes"] = ([CRAFT_USES, CRAFT_LEVEL] if rec else [ITEM_TRY]) + AFFIX_NOTES


# ---------------------------------------------------------------------------------- a wanted roll (D989.1)
#
# A property with a range rolls any whole value from its min to its max, each as likely, the two swapped when max
# is below min (property-roll-min-max-swapped). The funcs that roll the value a visitor would want are those whose
# value is the number the item shows (property-funcs-that-roll); a property row with more than one stat gives each
# later stat the first one's value only through funcs 3, 5, 6, 7, 8, 10 and 24, and only when that value is not 0.

ONE_ROLL = {1, 2, 3, 5, 6, 7, 8, 10, 13, 21, 22, 24}   # funcs whose rolled value is the stat's value
TAKES_VALUE = {3, 5, 6, 7, 8, 10, 24}                   # at a later place of the row: the first func's value
WHY_FUNC = ("its roll picks a skill, a charge count, a socket count or a per-level value, not one number the item "
            "shows")
WHY_SEVERAL = "its stats can roll more than one value, which is not offered"
WHY_SHOWN = "the item does not show the rolled number itself (a fraction, or a value per level or per second)"
_WHOLE = re.compile(r"(?<![\d.])(\d+)(?![\d.])")


def range_share(lo: int, hi: int, at: int, better: int = 1) -> Fraction:
    """The share of a roll of any whole value from lo to hi (either order, each as likely) that is at least `at`
    (better > 0) or at most `at` (better < 0)."""
    lo, hi = sorted((lo, hi))
    n = hi - lo + 1
    keep = hi - max(at, lo) + 1 if better > 0 else min(at, hi) - lo + 1
    return Fraction(max(0, min(n, keep)), n)


def _shown(t: Tables, p: "forge.Prop", v: int) -> str:
    one: dict = {}
    p.stats(t, None, False, v, forge.MAX_LEVEL, one, {}, throw=False)
    return " ".join(forge.tooltip.stat_lines(t, [{"id": k[0], "stat": t.stat(k[0]).name, "value": x,
                                                  "param": k[1] if t.stat(k[0]).param_bits else None}
                                                 for k, x in one.items()]))


def roll_why(t: Tables, p: "forge.Prop") -> str | None:
    """None when a wanted value of the rolling property `p` is offered, else why not (WHY_*)."""
    key = ("_odds_roll_why", p.code, p.par, p.lo, p.hi)
    if key in t._extra:
        return t._extra[key]
    funcs = [f for f, _s, _v in p.funcs]
    why = None
    if not funcs or funcs[0] not in ONE_ROLL:
        why = WHY_FUNC
    elif len(funcs) > 1 and (any(f not in TAKES_VALUE for f in funcs[1:]) or p.lo <= 0 <= p.hi):
        why = WHY_SEVERAL
    else:
        for v in (p.lo, p.hi):
            if str(abs(v)) not in _WHOLE.findall(_shown(t, p, v)):
                why = WHY_SHOWN
                break
    t._extra[key] = why
    return why


def roll_ranges(t: Tables, props: list, lines: dict[str, str]) -> list[dict]:
    """Every property of `props` that rolls, in order: {"key", "lo", "hi", "better", "line"} when a wanted value is
    offered (better: +1 a larger value is better, -1 a smaller one), else {"key", "lo", "hi", "line", "why"}."""
    out = []
    for p in props:
        if not p.rolls() or (p.funcs and p.funcs[0][0] == 14):
            continue
        e = {"key": p.key, "lo": p.lo, "hi": p.hi, "line": lines.get(p.key) or p.code}
        why = roll_why(t, p)
        if why:
            e["why"] = why
        else:
            e["better"] = forge.better_direction(t, p.code)
        out.append(e)
    return out


# ---------------------------------------------------------------------------------- several affixes (D989.2)
#
# The chance that one item gets an affix of each ticked group (any ticked affix of a group, ticks of one group being
# alternatives) worked out from the rules the affix lookup already follows: the prefix and suffix counts
# (magic-items-get-both-affixes-at-high-item-level; rare-affix-count-by-item-level, rare-and-crafted-affix-counts and
# affix-slots-of-rare-and-crafted-items, as `pairs`), and each pick by weight among the groups not yet on the item,
# the last candidate in table order one more (affix-pick-by-weight-and-group). A picked group leaves the next draw,
# so the draws are walked one by one, up to 3 a kind; with no group shared by a prefix and a suffix (else the lookup
# leaves the chance open) the prefixes and the suffixes of a rare or crafted item are drawn apart. The page does
# the same walk in floating point (app.js oddsCombined); this one is for the tests, exact when asked.

def combine_view(combine: dict | None) -> dict | None:
    """The lookup's `combine` as the page gets it: chances as numbers, pairs as [[prefixes, suffixes, chance]]."""
    if combine is None:
        return None
    if combine["kind"] == "magic":
        return {"kind": "magic", "p_try": float(combine["p_try"]), "s_after": float(combine["s_after"])}
    return {"kind": "slots", "pairs": [[p, s_, float(x)] for (p, s_), x in sorted(combine["pairs"].items()) if x]}


class _Draws:
    """One kind's candidates (rows {"id", "group", "weight"}; the ids' order is the table's) for the walk."""

    def __init__(self, rows: list[dict]):
        rows = sorted(rows, key=lambda e: e["id"])
        self.w = {e["id"]: e["weight"] for e in rows}
        self.gw: dict[int, int] = {}
        self.last_of: dict[int, int] = {}
        for e in rows:
            self.gw[e["group"]] = self.gw.get(e["group"], 0) + e["weight"]
            self.last_of[e["group"]] = e["id"]
        self.by_last = sorted(self.gw, key=lambda g: -self.last_of[g])
        self.total = sum(self.gw.values())
        self.last = rows[-1]["id"] if rows else None

    def all_of(self, want: dict[int, dict[int, object]], depth: int, gone0: tuple = (), div=Fraction) -> list:
        """[P(every group of `want` ({group: {affix id: share of its roll kept}}) is drawn within the first k picks,
        each with a kept affix) for k = 0..depth], with the groups `gone0` already on the item."""
        acc = [0] * (depth + 1)

        def walk(gone: tuple, total: int, prob, d: int, need: frozenset) -> None:
            if not need:
                for k in range(d, depth + 1):
                    acc[k] += prob
                return
            if depth - d < len(need):
                return
            b = next((g for g in self.by_last if g not in gone), None)
            if b is None:
                return
            for g, w in self.gw.items():
                if g in gone:
                    continue
                bonus = 1 if g == b else 0
                if g in need:
                    kept = sum((self.w[a] + (bonus if a == self.last_of[g] else 0)) * share
                               for a, share in want[g].items())
                    if kept:
                        walk(gone + (g,), total - w, prob * div(kept, total + 1), d + 1, need - {g})
                else:
                    walk(gone + (g,), total - w, prob * div(w + bonus, total + 1), d + 1, need)

        gone0 = tuple(g for g in gone0 if g in self.gw)
        walk(gone0, self.total - sum(self.gw[g] for g in gone0), Fraction(1) if div is Fraction else 1.0, 0,
             frozenset(want))
        return acc


def combined(pre: list[dict], suf: list[dict], combine: dict | None, picks: dict, exact: bool = False):
    """The chance that one item gets, for every group with a ticked affix, one of its ticked affixes with a kept roll:
    `pre`, `suf` the lookup's rows, `combine` the lookup's (exact) or `combine_view`'s, `picks` {(suffix, affix id):
    share of its roll kept (1: any)}. None when nothing is ticked or the chance on the item is left open."""
    if combine is None or not picks:
        return None
    div = Fraction if exact else (lambda a, b: a / b)
    one = Fraction(1) if exact else 1.0
    num = (lambda x: Fraction(x)) if exact else float
    sides = {False: _Draws(pre), True: _Draws(suf)}
    want: dict[bool, dict[int, dict[int, object]]] = {False: {}, True: {}}
    for (suffix, idx), share in picks.items():
        side = sides[suffix]
        g = next(e["group"] for e in (suf if suffix else pre) if e["id"] == idx)
        want[suffix].setdefault(g, {})[idx] = num(share)
    if combine["kind"] == "slots":
        depth = {k: max([pair[i] for pair in _pairs(combine)] + [0]) for k, i in ((False, 0), (True, 1))}
        f = {k: sides[k].all_of(want[k], depth[k], div=div) for k in (False, True)}
        return sum((num(x) * f[False][p] * f[True][s_] for p, s_, x in _pairs(combine)), 0 * one)
    # a magic item: at most one prefix and one suffix (D2Game 6FC303C0, magic-items-get-both-affixes-at-high-item-level)
    if len(want[False]) > 1 or len(want[True]) > 1:
        return 0 * one
    p_try, s_after = num(combine["p_try"]), num(combine["s_after"])
    pre_s, suf_s = sides[False], sides[True]
    first = lambda a: div(pre_s.w[a] + (1 if a == pre_s.last else 0), pre_s.total + 1)
    if want[False]:
        (g, kept), = want[False].items()
        total = 0 * one
        for a, share in kept.items():
            x = p_try * first(a) * share
            if want[True]:
                x *= s_after * suf_s.all_of(want[True], 1, (g,), div)[1]
            total += x
        return total
    # only a suffix ticked: with no prefix (none rolled, or none can) it is always rolled, else on s_after
    total = ((one - p_try) if pre_s.gw else one) * suf_s.all_of(want[True], 1, (), div)[1]
    for g, w in pre_s.gw.items():
        pg = p_try * div(w + (1 if pre_s.last_of[g] == pre_s.last else 0), pre_s.total + 1)
        total += pg * s_after * suf_s.all_of(want[True], 1, (g,), div)[1]
    return total


def _pairs(combine: dict) -> list:
    pairs = combine["pairs"]
    return [(p, s_, x) for (p, s_), x in pairs.items()] if isinstance(pairs, dict) else [tuple(x) for x in pairs]


# ---------------------------------------------------------------------------------- the Demonic Cube (D989.4)
#
# CubeMain op 31 (demonic-cube-rerolls-unique-or-set-item): one Demonic Cube remakes each unique or set item in the
# cube from its own UniqueItems or SetItems row at its own item level, and every property of the row rolls again on
# its own, any whole value of its range as likely (set bonuses too); the base's defense, durability, quantity and
# sockets and the ethereal flag are the old item's. Stat 91 (item_req_percent) is read off the old item whole and
# set on the new item's own stat list, which the item writer never sends, so the saved item carries only the new
# roll's requirement change (D995.1): it is offered like any other roll (D995.4).

REROLL_OP = "31"
WHY_KEPT = ("the reroll keeps the old item's own value of this stat, so the new roll is not what the item shows")
_KEPT_STATS = ("quantity",)   # read whole off the old item, kept as a fixed field of the item writer (D995.1)
REROLL_WHY = [WHY_FUNC, WHY_SEVERAL, WHY_SHOWN, WHY_KEPT]


def _reroll_ranges(t: Tables, props: list, code: str, ilvl: int) -> list[dict]:
    props = [p for p in props if p.rolls()]
    if not props:
        return []
    plan = forge.Plan()
    forge._apply(t, props, {}, t.item(code), t.is_type(code, "weap"), ilvl, {}, plan)
    got = roll_ranges(t, props, {x["key"]: x["line"] for x in plan.rolls})
    by_key = {p.key: p for p in props}
    for r in got:
        stats = {st for _f, st, _v in by_key[r["key"]].funcs}
        if "why" not in r and stats & set(_KEPT_STATS):
            r.pop("better", None)
            r["why"] = WHY_KEPT
    return got


def _row_rerolls(t: Tables, kind: str, i: int, r: dict) -> dict | None:
    """What a reroll gives one UniqueItems ("u") or SetItems ("s") row: its name, base, the ranges of its own
    properties and (a set item) of its set bonuses, and the count of lines that do not roll."""
    code = r.get("code" if kind == "u" else "item", "").strip()
    if not code or t.item(code) is None or (kind == "u" and r.get("enabled", "").strip() != "1"):
        return None
    name = forge._name_of(t, r.get("index", "").strip())
    ilvl = min(max(1, _i(r.get("lvl"))), forge.MAX_LEVEL)
    groups = [("", [(f"prop{n}", f"par{n}", f"min{n}", f"max{n}", f"{kind}{n}") for n in range(1, 13 if kind == "u" else 10)])]
    if kind == "s":
        groups += [(f"set bonus {n}", [(f"aprop{n}{ab}", f"apar{n}{ab}", f"amin{n}{ab}", f"amax{n}{ab}",
                                                       f"b{n}{ab}") for ab in "ab"]) for n in range(1, 6)]
    rolls, fixed, unread, sockets = [], 0, 0, False
    for label, cols in groups:
        props = []
        for c, par, lo, hi, key in cols:
            pc = r.get(c, "").strip()
            if not pc or pc.startswith("*"):
                continue
            try:
                props.append(forge.Prop(t, pc, r.get(par, ""), r.get(lo), r.get(hi), key, name))
            except forge.ForgeError:
                unread += 1
        for p in props:
            sockets |= bool(p.funcs) and p.funcs[0][0] == 14
        got = _reroll_ranges(t, props, code, ilvl)
        for x in got:   # [lo, hi, better, line] or [lo, hi, 0, line, why]: compact, for 580 items
            line = f"{label}: {x['line']}" if label else x["line"]
            rolls.append([x["lo"], x["hi"], x["better"], line] if "why" not in x else
                         [x["lo"], x["hi"], 0, line, REROLL_WHY.index(x["why"])])
        fixed += len(props) - len(got)
    out = {"name": name, "base": forge.tooltip.clean(t.item_name(code)), "rolls": rolls, "fixed": fixed}
    if unread:
        out["unread"] = unread
    if sockets:
        out["sockets"] = True
    return out


def rerolls(t: Tables) -> tuple[dict[int, dict], dict[str, dict]]:
    """({CubeMain row index: {"items": [item keys], "upgrade_mods": bool}} for every enabled op 31 row, {item key:
    `_row_rerolls`: {"name", "base", "rolls": [[lo, hi, better, line] or [lo, hi, 0, line, REROLL_WHY index]], "fixed":
    lines that do not roll, "unread": properties the forge does not reproduce, "sockets": its sockets are the old
    item's}): which unique or set items each Demonic Cube row takes (its first input's type and quality)
    and what a reroll can give each. `upgrade_mods`: the row has output mods, which an item upgraded to a higher
    tier also gets (not counted)."""
    key = "_odds_rerolls"
    if key in t._extra:
        return t._extra[key]
    items: dict[str, dict] = {}
    codes: dict[str, str] = {}
    for kind, table in (("u", t.uniques), ("s", t.sets)):
        for i, r in enumerate(table):
            got = _row_rerolls(t, kind, i, r)
            if got:
                items[f"{kind}{i}"] = got
                codes[f"{kind}{i}"] = r.get("code" if kind == "u" else "item", "").strip()
    rows: dict[int, dict] = {}
    for i, r in enumerate(forge._cube(t)):
        if r.get("enabled", "").strip() != "1" or r.get("op", "").strip() != REROLL_OP:
            continue
        parts = [x.strip() for x in r.get("input 1", "").strip().strip('"').split(",")]
        kind = {"uni": "u", "set": "s"}.get(next((x for x in parts[1:] if x in ("uni", "set")), ""))
        if not kind:
            continue
        head = parts[0]
        takes = lambda c: t.is_type(c, head) if head in t.type_row else c == head
        keys = sorted((k for k, x in items.items() if k[0] == kind and takes(codes[k])),
                      key=lambda k: (items[k]["name"].lower(), k))
        mods = any(r.get(f"{ab} mod {n}", "").strip() for ab in "bc" for n in range(1, 6))
        rows[i] = {"items": keys, "upgrade_mods": mods}
    used = {k for x in rows.values() for k in x["items"]}
    t._extra[key] = (rows, {k: v for k, v in items.items() if k in used})
    return t._extra[key]


# ---------------------------------------------------------------------------------- what the pages say

TRY_AGAIN = ("Tries: with a chance p a try, the average number of tries is 1 / p, and the tries for 50% or 90% "
             "are the fewest after which at least one hit is that likely. Luck has no memory: after any number of "
             "misses the next try has the same chance.")
CORRUPTION_NOTES = [
    "Odds calculator: a corrupted item is never taken by a Worldstone Shard again, so every try uses up one item "
    "and one shard, whatever it gives; a try that misses needs a new item.",
    "Tick every outcome you would keep: their chances add up, because a corruption gives exactly one outcome.",
    "A socket outcome gives a number of sockets held to what the base can have, so the base matters: the bases "
    "are taken at item level 41 and up (below that the game can hold a base to fewer sockets).",
    "A range rolls any whole value from its min to its max, each as likely (the two swapped when the table has "
    "max below min): set the lowest roll you would keep beside it (the highest, for a mod where smaller is "
    "better) and the chance counts only those values. Rolls of two mods are counted apart.",
    "Not offered: a range whose roll picks a skill, a charge count or a per-level value, a mod whose stats can "
    "roll more than one value, or one the item does not show as the rolled number (those say \"any roll\"); and "
    "what the random rare of a failed corruption is worth.",
    TRY_AGAIN,
]
CUBE_NOTES = [
    "Odds calculator, socket recipes: the recipe rolls a whole number of sockets, each as likely, and the item "
    "gets it held to what the base can have (at item level 41 and up; below that the game can hold a base to "
    "fewer).",
    "Crafts: the fixed lines of a recipe are always on the crafted item; the chance and the tries of each random "
    "prefix and suffix are on the base's affix page.",
    "Not offered, because the rule is not read from the game's code yet: which base a recipe gives when its "
    "output names an item type and not an item (which map a map recipe makes).",
    TRY_AGAIN,
]
REROLL_NOTES = [
    "Odds calculator, Demonic Cube: the reroll makes the item again from its own unique or set row at its own item "
    "level, and every stat with a range rolls again on its own, any whole value as likely (a set item's set "
    "bonuses too). It keeps the old item's base defense, durability, quantity, sockets and their fillers, and its "
    "ethereal flag; the item comes out identified. Each try uses up one Demonic Cube and keeps the item.",
    "Set the lowest roll you would keep of each stat you care about (the highest where smaller is better): the "
    "chance a try is the product of the shares kept, since the stats roll apart.",
    "The requirement change rolls again like the other stats: the old item's own change is not kept once the "
    "item is saved. Not offered (\"any roll\"): the quantity, which is the old item's; a roll that picks a skill, "
    "a charge count or a per-level value; and a number the item does not show as rolled. An item upgraded to exceptional or elite also gets the "
    "mods of a row that has its own (the row says so); those are not counted here.",
    "Read from ProjectDiablo.dll's code (brain entry demonic-cube-rerolls-unique-or-set-item), not checked in the "
    "game.",
    TRY_AGAIN,
]
CRAFT_USES = ("Odds calculator: each try uses up every input of the recipe, the base item included (the craft makes "
              "a new item).")
CRAFT_LEVEL = ("The item level above is the crafted item's own. Which input's item level the recipe takes when "
               "several inputs have one (the base, the jewel) is not fully read from the game's code yet, so "
               "the crafted item's level is asked for and not worked out from the inputs.")
ITEM_TRY = ("Odds calculator: a try is one new item of this base, quality and item level, however it is made (a "
            "drop, a gamble, a cube reroll).")
AFFIX_NOTES = [
    "Tick the affixes you would keep. Ticks of one group are alternatives (an item never has two affixes of a "
    "group); ticks of different groups must all be on one item: the chance plays out the game's roll, the number "
    "of prefixes and suffixes and each pick by weight among the groups not yet on the item, a picked group leaving "
    "the next draw.",
    "A range rolls any whole value from its min to its max, each as likely: set the lowest roll you would keep "
    "beside a ticked affix (the highest where smaller is better). Not offered (\"any roll\"): a roll that picks a "
    "skill, a charge count or a per-level value, stats that can roll more than one value, or a number the item "
    "does not show as rolled.",
    TRY_AGAIN,
]
