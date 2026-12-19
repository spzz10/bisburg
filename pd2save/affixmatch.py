"""Rare and crafted item affix ids from an armory item's stats (Forge card #250, DECISIONS 61).

The armory gives a rare or crafted item's stats but not the MagicPrefix/MagicSuffix rows that made
them, and the game takes the item's level requirement from those rows (D2MOO D2Common Items.cpp
`ITEMS_GetRequiredLevel`): the highest `levelreq` of its affixes (`classlevelreq` when the affix's
class is the player's), then at least the base's, its socketed items' and its +single-skill's, plus
its `item_levelreq` stat. Vanilla adds 10 and 3 per affix for a crafted item; PD2 does not ("Crafted
items no longer have higher level requirements than their rare equivalents", wiki.projectdiablo2.com
Crafting, 2026-10-27), and the armory's requirements agree (critBarb's crafted Greaves: Sturdy 1 and
Coral 13 = 13). So the rows are worked out here:

- candidates are the affixes that can roll on the base at the item's quality (`forge.affix_ok`:
  spawnable, frequency, `rare`, class, itype/etype), and whose every stat the item has. The affix
  level window (`level`/`maxlevel`) is only a preference: real armory items break it (that Greaves,
  item level 83, has Sturdy, maxlevel 41; critBarb's rare ring has +1-5 life at item level 85);
- a crafted item also has its recipe's fixed mods (CubeMain rows whose output is crafted and that take
  the base): every recipe whose mods the item has is tried;
- a selection is at most 3 prefixes and 3 suffixes, no two of one `group`, at most as many as the
  game rolls (`forge.rare_affix_range` / `forge.crafted_affix_range`; each one short of its minimum
  counts as an unexplained stat), and the stats it gives (min-max per stat, summed) should hold every
  value the item shows. A stat the armory marks `corrupted` may be higher (the corruption adds to it)
  and needs no affix;
- of the selections, the one whose level requirement is the armory's own wins (that is what the ids
  are for), then the one that explains the most stats (a stat outside the summed ranges counts as
  not explained: the armory may be on another patch than the installed tables), then the one whose
  rows have the ranges the armory shows (`min`/`max` of a modifier are its affix's range), then the one
  with fewest affixes outside their level window, then the fewest affixes, then the lowest row ids.

Everything is read from the installed tables; nothing is guessed. `match` returns None when nothing
fits, and the caller reports that. When the search reaches its step cap it keeps the best selection
found until then.
"""

from __future__ import annotations

from . import forge
from .forge import ForgeError
from .tables import Tables

#: stats that are never an affix's (corruption and desecration markers)
_MARKERS = ("corrupted", "corruptor", "desecrated", "desecrator")

#: forge.affix_ok's reasons that are only the affix level window
_LEVEL_REASONS = ("needs affix level", "only up to affix level")

#: give up on an item after this many search steps (no fixture comes near it)
_MAX_STEPS = 300_000


class Piece:
    """One affix row or recipe: the stat ranges it gives {(stat id, param): (lo, hi)}."""

    def __init__(
        self,
        kind: str,
        idx: int,
        ranges: dict,
        levelreq: int = 0,
        group: int | None = None,
        cls: str = "",
        classlevelreq: int = 0,
        label: str = "",
        off_level: bool = False,
    ):
        self.kind, self.idx, self.ranges = kind, idx, ranges
        self.off_level = off_level
        self.levelreq, self.group, self.cls, self.classlevelreq = (
            levelreq,
            group,
            cls,
            classlevelreq,
        )
        self.label = label

    def req(self, player_class: str) -> int:
        """Its level requirement for a player of this class code ("ama", ...)."""
        if self.cls and player_class and self.cls == player_class:
            return self.classlevelreq
        return self.levelreq


def _ranges(t: Tables, props: list, bdef, is_weapon: bool, ilvl: int) -> dict:
    lo_out: dict = {}
    hi_out: dict = {}
    for p in props:
        p.stats(t, bdef, is_weapon, p.lo, ilvl, lo_out, {})
        p.stats(t, bdef, is_weapon, p.hi, ilvl, hi_out, {})
    out = {}
    for k in set(lo_out) | set(hi_out):
        a, b = lo_out.get(k, 0), hi_out.get(k, 0)
        out[k] = (min(a, b), max(a, b))
    return {k: v for k, v in out.items() if v != (0, 0)}


def _lacks(t: Tables, rng: dict, stats: dict) -> list:
    """The stats of `rng` the item does not have. A throw-damage copy (159/160) of min/max damage is not
    required: the armory and older writers leave it out (D691.7), the game's funcs add it (D804.2)."""
    throw = {
        sd.id
        for sd in (t.stat("item_throw_mindamage"), t.stat("item_throw_maxdamage"))
        if sd is not None
    }
    return [k for k in rng if k not in stats and k[0] not in throw]


def _int(v) -> int:
    try:
        return int(str(v).strip())
    except (TypeError, ValueError):
        return 0


def affix_pieces(
    t: Tables, code: str, ilvl: int, quality: int, stats: dict
) -> list[Piece]:
    """Every affix that can roll on this item and whose stats the item all has."""
    bdef, is_weapon = t.item(code), t.is_type(code, "weap")
    out = []
    for suffix in (False, True):
        rows = t.magic_suffixes if suffix else t.magic_prefixes
        for idx in range(1, len(rows)):
            why = forge.affix_ok(t, suffix, idx, code, ilvl, quality)
            off = why is not None and why.startswith(_LEVEL_REASONS)
            if why is not None and not off:
                continue
            row = t.magic_affix(suffix, idx) or {}
            try:
                props = forge._affix_props(t, row, "m", "affix")
            except ForgeError:
                continue
            rng = _ranges(t, props, bdef, is_weapon, ilvl)
            if not rng or _lacks(t, rng, stats):
                continue
            grp = row.get("group", "").strip()
            out.append(
                Piece(
                    "suffix" if suffix else "prefix",
                    idx,
                    rng,
                    _int(row.get("levelreq")),
                    _int(grp) if grp else None,
                    row.get("class", "").strip(),
                    _int(row.get("classlevelreq")),
                    row.get("Name", "").strip(),
                    off,
                )
            )
    return out


def recipe_pieces(
    t: Tables, code: str, ilvl: int, ethereal: bool, stats: dict
) -> list[Piece]:
    """The crafting recipes that take this base and whose every fixed mod the item has."""
    bdef, is_weapon = t.item(code), t.is_type(code, "weap")
    cube = forge._cube(t)
    out = []
    for r in forge.craft_recipes(t, code, ethereal):
        try:
            props = forge._cube_props(t, cube[r["id"]], "r", "recipe")
        except ForgeError:
            continue
        rng = _ranges(t, props, bdef, is_weapon, ilvl)
        if rng and not _lacks(t, rng, stats):
            out.append(Piece("recipe", r["id"], rng, label=r["label"]))
    return out


def automagic_piece(t: Tables, auto: int, code: str, ilvl: int) -> Piece | None:
    """The saved automagic affix (AutoMagic.txt, `Tables.automagic_row`) as a fixed piece: its stats
    are not the rare/crafted affixes' (critBarb's and Nuknooob's melee weapons: 39 = Splashing)."""
    row = t.automagic_row(auto) if auto else None
    if not row:
        return None
    try:
        props = forge.automagic_props(t, row)
    except ForgeError:
        return None
    rng = _ranges(t, props, t.item(code), t.is_type(code, "weap"), ilvl)
    return Piece(
        "automagic",
        auto,
        rng,
        _int(row.get("levelreq")),
        cls=row.get("class", "").strip(),
        classlevelreq=_int(row.get("classlevelreq")),
        label=row.get("Name", "").strip(),
    )


def corruption_piece(
    t: Tables,
    code: str,
    quality: int,
    ilvl: int,
    ethereal: bool,
    stats: dict,
    sockets: int = 0,
) -> Piece | None:
    """The corruption outcome the item's `corrupted` stat names (CubeMain's Worldstone Shard rows that
    set it and take the item, the first in file order) as a fixed piece. The armory marks a modifier
    `corrupted` only where the corruption adds to an affix's stat; a stat only the corruption gives
    (outcome 68's +10% faster cast rate on a ring) is unmarked, and no affix explains it."""
    sd = t.stat("corrupted")
    want = stats.get((sd.id, 0)) if sd is not None else None
    r = corruption_row(t, code, quality, ilvl, ethereal, want, sockets)
    if r is None:
        return None
    try:
        props = forge._cube_props(t, r, "x", "corruption")
    except ForgeError:
        return None
    rng = _ranges(t, props, t.item(code), t.is_type(code, "weap"), ilvl)
    return Piece("corruption", want, rng, label="corruption")


def corruption_row(
    t: Tables,
    code: str,
    quality: int,
    ilvl: int,
    ethereal: bool,
    want,
    sockets: int = 0,
) -> dict | None:
    """The CubeMain row of corruption outcome `want` (the `corrupted` stat's value) that takes this item as
    it was before the corruption (no runeword, with no sockets or the ones it has), the first in file order.
    A runeword's base is looked up so too: no corruption row takes a finished runeword (D1143.7)."""
    if not want:
        return None
    for r in forge._cube(t):
        if (
            r.get("enabled", "").strip() != "1"
            or r.get("op", "").strip() != "16"
            or not forge._is_shard_row(r)
        ):
            continue
        ids = [
            forge._i(r.get(f"mod {n} min"))
            for n in range(1, 6)
            if r.get(f"mod {n}", "").strip() == "corrupt"
        ]
        if want not in ids:
            continue
        probes = [
            {
                "code": code,
                "quality": quality,
                "ilvl": ilvl,
                "sockets": n,
                "ethereal": ethereal,
                "runeword": False,
                "unique_id": None,
                "set_id": None,
            }
            for n in sorted({0, sockets})
        ]
        if any(forge._input_matches(t, r.get("input 1", ""), p) for p in probes):
            return r
    return None


def desecration_piece(t: Tables, code: str, ilvl: int, stats: dict) -> Piece | None:
    """The desecration outcome the item's `desecrated` stat names (forge.desecration_rows, D288.1) as a
    fixed piece: like the corruption's, its stats are no affix's (a desecrated rare amulet's +1 to All
    Skills or +30-40% ED)."""
    sd = t.stat("desecrated")
    want = stats.get((sd.id, 0)) if sd is not None else None
    if not want:
        return None
    for i in forge.desecration_rows(t):
        if forge._corrupt_value(forge._cube(t)[i]) != want:
            continue
        try:
            props = forge.desecration_props(t, i)
        except ForgeError:
            return None
        return Piece(
            "desecration",
            want,
            _ranges(t, props, t.item(code), t.is_type(code, "weap"), ilvl),
            label="desecration",
        )
    return None


def join(a: Piece | None, b: Piece) -> Piece:
    """A recipe (or none) and a fixed piece (automagic affix, corruption) as one fixed piece."""
    if a is None:
        return b
    rng = dict(a.ranges)
    for k, (lo, hi) in b.ranges.items():
        x = rng.get(k, (0, 0))
        rng[k] = (x[0] + lo, x[1] + hi)
    return Piece(a.kind, a.idx, rng, label=a.label)


def stat_hints(mods: list, keys_of) -> tuple[set, dict]:
    """From the armory's modifiers: the stat keys marked corrupted, and {key: (min, max)} of the
    modifiers that show their affix's range. keys_of(modifier) -> its stat keys."""
    corrupted, ranges = set(), {}
    for m in mods:
        if not isinstance(m, dict):
            continue
        try:
            keys = list(keys_of(m))
        except (
            Exception
        ):  # a modifier the converter cannot read is its own gap, reported there
            continue
        if m.get("corrupted"):
            corrupted.update(keys)
        lo, hi = m.get("min"), m.get("max")
        if (
            isinstance(lo, int)
            and isinstance(hi, int)
            and not isinstance(lo, bool)
            and keys
        ):
            ranges[keys[0]] = (min(lo, hi), max(lo, hi))
    return corrupted, ranges


class Result:
    def __init__(
        self,
        prefixes: list[int],
        suffixes: list[int],
        recipe: int | None,
        unexplained: list,
        levelreq: int,
        req_matches: bool | None,
        pieces: list[Piece],
        alternatives: int,
    ):
        self.prefixes, self.suffixes, self.recipe = prefixes, suffixes, recipe
        self.unexplained, self.levelreq, self.req_matches = (
            unexplained,
            levelreq,
            req_matches,
        )
        self.pieces, self.alternatives = pieces, alternatives


def level_requirement(
    pieces: list[Piece], player_class: str, other: tuple[int, int] = (0, 0)
) -> int:
    """ITEMS_GetRequiredLevel (D2MOO D2Common Items.cpp) for a rare or crafted item, PD2's rule (no
    crafted bonus): the highest affix requirement, at least other[0], plus other[1] (`other_requirement`)."""
    lvl = max(
        [0] + [p.req(player_class) for p in pieces if p.kind in ("prefix", "suffix")]
    )
    return max(0, max(lvl, other[0]) + other[1])


def other_requirement(
    t: Tables, code: str, stats: dict, children_req: int, player_class: str
) -> tuple[int, int]:
    """The parts of ITEMS_GetRequiredLevel that are not the affixes: (the highest of the base's
    `levelreq`, the socketed items' and each +single-skill's / +non-class-skill's Skills.txt `reqlevel`,
    the latter +6 unless the skill is the player's class; the `item_levelreq` stat to add)."""
    d = t.item(code)
    lvl = max(d.levelreq if d else 0, children_req)
    add = 0
    for (sid, par), v in stats.items():
        sd = t.stat(sid)
        name = sd.name if sd else ""
        if name in ("item_singleskill", "item_nonclassskill"):
            row = t.skills.get(par) or {}
            req = _int(row.get("reqlevel"))
            # +6 unless the skill is the player's own class: a mercenary (no class) and a
            # classless skill always take it (Item.requirements)
            if name == "item_nonclassskill" and not (
                player_class and row.get("charclass", "").strip() == player_class
            ):
                req += 6
            lvl = max(lvl, req)
        elif name == "item_levelreq":
            add += v
    return lvl, add


def match(
    t: Tables,
    code: str,
    ilvl: int,
    quality: int,
    stats: dict,
    *,
    ethereal: bool = False,
    corrupted: set = frozenset(),
    hints: dict | None = None,
    armory_req: int | None = None,
    other_req: tuple[int, int] = (0, 0),
    player_class: str = "",
    fixed: Piece | None = None,
) -> Result | None:
    """The affix ids (and for a crafted item the recipe) that best explain `stats`
    {(stat id, param): value}. other_req: `other_requirement`, so that a selection's level
    requirement can be compared with armory_req, the armory's own. fixed: stats the item has from
    elsewhere (its automagic affix, `automagic_piece`), added to every selection; its requirement is
    the caller's to put in other_req."""
    hints = hints or {}
    affixes = affix_pieces(t, code, ilvl, quality, stats)
    if quality == 8:
        recipes = recipe_pieces(t, code, ilvl, ethereal, stats) or [None]
        lo_n, hi_n = forge.crafted_affix_range(ilvl)
    else:
        recipes = [None]
        lo_n, hi_n = forge.rare_affix_range(t, code, ilvl)
    if fixed is not None:
        recipes = [join(r, fixed) for r in recipes]
    targets = {
        k: v
        for k, v in stats.items()
        if t.stat(k[0]) is None or t.stat(k[0]).name not in _MARKERS
    }
    order = sorted(targets, key=lambda k: (sum(1 for p in affixes if k in p.ranges), k))
    by_key = {k: [i for i, p in enumerate(affixes) if k in p.ranges] for k in order}
    best: list = []  # [(rank, prefixes, suffixes, recipe, unexplained, req, pieces)]
    steps = [0]

    def fits(k, lo, hi) -> bool:
        v = targets[k]
        if k in corrupted:
            return lo <= v or lo <= 0
        return lo <= v <= hi

    def finish(chosen: list[Piece], recipe: Piece | None):
        pre = [p for p in chosen if p.kind == "prefix"]
        suf = [p for p in chosen if p.kind == "suffix"]
        if len(chosen) > hi_n or len(pre) > 3 or len(suf) > 3:
            return
        short = max(
            0, lo_n - len(chosen)
        )  # fewer affixes than the game rolls: rows of another patch
        pieces = chosen + ([recipe] if recipe else [])
        sums: dict = {}
        for p in pieces:
            for k, (a, b) in p.ranges.items():
                s = sums.get(k, (0, 0))
                sums[k] = (s[0] + a, s[1] + b)
        unexplained = []
        for k in order:
            a, b = sums.get(k, (0, 0))
            if (a, b) == (0, 0):
                if k not in corrupted:
                    unexplained.append(k)
            elif not fits(k, a, b):
                unexplained.append(
                    k
                )  # another patch's ranges, or a stat the pieces cannot reach
        req = level_requirement(pieces, player_class, other_req)
        req_ok = None if armory_req is None else req == armory_req
        hint_hits = 0
        for k, rng in hints.items():
            if any(p.ranges.get(k) == rng for p in chosen):
                hint_hits += 1
        rank = (
            0 if req_ok in (None, True) else 1,
            len(unexplained) + short,
            -hint_hits,
            sum(1 for p in chosen if p.off_level),
            len(chosen),
            sorted((p.kind, p.idx) for p in chosen),
        )
        best.append(
            (
                rank,
                [p.idx for p in pre],
                [p.idx for p in suf],
                recipe,
                unexplained,
                req,
                pieces,
            )
        )

    def over(chosen: list[Piece], recipe, p: Piece) -> bool:
        """True if adding p puts a stat's smallest sum above what the item shows (no corruption on it)."""
        for k, (a, _) in p.ranges.items():
            if k in corrupted or a <= 0:
                continue
            lo = a + sum(c.ranges.get(k, (0, 0))[0] for c in chosen)
            if recipe is not None:
                lo += recipe.ranges.get(k, (0, 0))[0]
            if lo > targets.get(k, 0) > 0:
                return True
        return False

    seen: set = set()

    def need(chosen: list[Piece], recipe, k) -> bool:
        """True if stat k still wants an affix: below what the item shows (a corrupted stat: none yet)."""
        lo = hi = 0
        for c in chosen + ([recipe] if recipe else []):
            r = c.ranges.get(k)
            if r:
                lo, hi = lo + r[0], hi + r[1]
        if k in corrupted:
            return (lo, hi) == (0, 0)
        return hi < targets[k]

    def walk(i: int, chosen: list[Piece], groups: set, recipe, last: int, skips: int):
        """Decide stat order[i]: go on (it is covered, or stays unexplained while `skips` allows), or add
        one more piece that gives it (pieces for one stat in rising index order)."""
        steps[0] += 1
        if steps[0] > _MAX_STEPS:
            raise _TooMany
        if i == len(order):
            key = (frozenset(id(c) for c in chosen), id(recipe))
            if key not in seen:
                seen.add(key)
                finish(list(chosen), recipe)
            return
        k = order[i]
        wants = need(chosen, recipe, k)
        if not wants or k in corrupted or not by_key[k]:
            walk(i + 1, chosen, groups, recipe, -1, skips)
        elif skips > 0:
            walk(i + 1, chosen, groups, recipe, -1, skips - 1)
        if len(chosen) >= hi_n or not wants:
            return
        for j in by_key[k]:
            if j <= last:
                continue
            p = affixes[j]
            if p in chosen or (p.group is not None and p.group in groups):
                continue
            if sum(1 for c in chosen if c.kind == p.kind) >= 3 or over(
                chosen, recipe, p
            ):
                continue
            chosen.append(p)
            if p.group is not None:
                groups.add(p.group)
            walk(i, chosen, groups, recipe, j, skips)
            chosen.pop()
            if p.group is not None:
                groups.discard(p.group)

    # Fewest unexplained stats first: allow one more each round, until a selection has the armory's
    # level requirement (or every stat may stay unexplained).
    try:
        for skips in range(len(order) + 1):
            for rec in recipes:
                walk(0, [], set(), rec, -1, skips)
            if any(b[0][0] == 0 for b in best):
                break
    except (
        _TooMany
    ):  # keep the best selection found so far (a stat no row of this build explains
        pass  # makes every round search wider; the earlier rounds' answers still hold)
    if not best:
        return None
    best.sort(key=lambda b: b[0])
    rank, pre, suf, rec, unexplained, req, pieces = best[0]
    if not pre and not suf:
        return None
    return Result(
        pre,
        suf,
        rec.idx if rec is not None and rec.kind == "recipe" else None,
        unexplained,
        req,
        None if armory_req is None else req == armory_req,
        pieces,
        sum(1 for b in best if b[0][:3] == rank[:3]) - 1,
    )


class _TooMany(Exception):
    pass


def check(
    t: Tables,
    code: str,
    ilvl: int,
    quality: int,
    stats: dict,
    prefixes: list[int],
    suffixes: list[int],
    *,
    ethereal: bool = False,
    corrupted: set = frozenset(),
    armory_req: int | None = None,
    other_req: tuple[int, int] = (0, 0),
    player_class: str = "",
    fixed: Piece | None = None,
) -> tuple[Result | None, str]:
    """Given affix ids (pd2.tools' copy of an older armory answer, D320.1): (Result, "") if the installed
    rows confirm them, else (None, why not). Confirmed means every row exists and can roll on this base at
    this quality (the affix level window aside, as in `affix_pieces`: real items break it), no two share a
    `group`, there are no more than the game rolls, every stat a row gives is on the item, the rows (with
    the fixed pieces and, for a crafted item, one of its recipes) explain every stat the item shows, and
    their level requirement is the armory's. Nothing is searched: the ids are taken or refused."""
    if not prefixes and not suffixes:
        return None, "no affix ids"
    if len(prefixes) > 3 or len(suffixes) > 3:
        return None, "more than 3 prefixes or suffixes"
    lo_n, hi_n = (
        forge.crafted_affix_range(ilvl)
        if quality == 8
        else forge.rare_affix_range(t, code, ilvl)
    )
    if len(prefixes) + len(suffixes) > hi_n:
        return (
            None,
            f"{len(prefixes) + len(suffixes)} affixes, more than the game rolls",
        )
    bdef, is_weapon = t.item(code), t.is_type(code, "weap")
    chosen: list[Piece] = []
    groups: set = set()
    for suffix, ids in ((False, prefixes), (True, suffixes)):
        kind = "suffix" if suffix else "prefix"
        for idx in ids:
            why = forge.affix_ok(t, suffix, idx, code, ilvl, quality)
            if why is not None and not why.startswith(_LEVEL_REASONS):
                return None, f"{kind} {idx}: {why}"
            row = t.magic_affix(suffix, idx) or {}
            try:
                props = forge._affix_props(t, row, "m", "affix")
            except ForgeError as e:
                return None, f"{kind} {idx}: {e}"
            rng = _ranges(t, props, bdef, is_weapon, ilvl)
            missing = _lacks(t, rng, stats)
            if missing:
                return (
                    None,
                    f"{kind} {idx} ({row.get('Name', '').strip()}) gives a stat the item does not have",
                )
            grp = row.get("group", "").strip()
            if grp and grp in groups:
                return None, f"{kind} {idx}: two affixes of group {grp}"
            if grp:
                groups.add(grp)
            chosen.append(
                Piece(
                    kind,
                    idx,
                    rng,
                    _int(row.get("levelreq")),
                    _int(grp) if grp else None,
                    row.get("class", "").strip(),
                    _int(row.get("classlevelreq")),
                    row.get("Name", "").strip(),
                    why is not None,
                )
            )
    recipes = (
        (recipe_pieces(t, code, ilvl, ethereal, stats) or [None])
        if quality == 8
        else [None]
    )
    if fixed is not None:
        recipes = [join(r, fixed) for r in recipes]
    # a stat no affix that can roll here gives (Feral Claws' +2 to one skill) is not the ids' to explain:
    # `match` leaves it unexplained too, whatever ids it picks
    can = {k for p in affix_pieces(t, code, ilvl, quality, stats) for k in p.ranges}
    for r in recipes:
        can |= set(r.ranges) if r is not None else set()
    targets = {
        k: v
        for k, v in stats.items()
        if (t.stat(k[0]) is None or t.stat(k[0]).name not in _MARKERS) and k in can
    }
    why = "its rows do not explain its stats"
    for recipe in recipes:
        pieces = chosen + ([recipe] if recipe else [])
        sums: dict = {}
        for p in pieces:
            for k, (a, b) in p.ranges.items():
                s = sums.get(k, (0, 0))
                sums[k] = (s[0] + a, s[1] + b)
        bad = []
        for k, v in targets.items():
            a, b = sums.get(k, (0, 0))
            if (a, b) == (0, 0):
                if k not in corrupted:
                    bad.append(k)
            elif not (a <= v or a <= 0 if k in corrupted else a <= v <= b):
                bad.append(k)
        if bad:
            continue
        req = level_requirement(pieces, player_class, other_req)
        if armory_req is not None and req != armory_req:
            why = (
                f"its rows give level requirement {req}, the armory shows {armory_req}"
            )
            continue
        pre = [p.idx for p in chosen if p.kind == "prefix"]
        suf = [p.idx for p in chosen if p.kind == "suffix"]
        return Result(
            pre,
            suf,
            recipe.idx if recipe is not None and recipe.kind == "recipe" else None,
            [],
            req,
            None if armory_req is None else True,
            pieces,
            0,
        ), ""
    return None, why
