"""Item editor: change an existing item within the installed build's legal limits (Forge card #236,
DECISIONS 46).

Nothing here writes a file: `SaveManager.op_item_edit` puts the edited item back where it was and
writes it through `_commit` like every other change.

How an item is changed without losing anything:
  * `decode` reads the item once more, recording where each field sits; `encode` writes it back from
    those fields, copying every bit it does not change from the original (GUID, picture, automagic id
    and superior row, realm data, format version, the stat lists' own order). With no changes the result
    is the original bytes (tested on every fixture item).
  * Stat lists are rewritten entry by entry in their saved order: a changed stat keeps its place, a new
    one goes at the end (a group's partners with it), one that drops to 0 is left out.
  * The item keeps its own format version and therefore its own save widths (items.column_set).

Rolls: which table rows the item came from (its UniqueItems / SetItems / Runes / affix rows, a superior
item's QualityItems row, the base's AutoMagic row, the crafting recipe, the corruption outcome its
`corrupted` stat names) gives the properties and their ranges
(forge.Prop, the same code the forge rolls with). `solve` works out which value of each range gives the
saved stats. A roll is editable only when the saved stats are exactly explained; anything not explained
stays as it is.

Changes (plain JSON, all optional):
  rolls      {roll key: value}, each within its min-max
  perfect    true (every roll) or [roll keys]: the end of the range with the larger magnitude; with
             `upgrade`, true or naming "def" sets the upgraded base's defense to its top (maxac)
  reroll     true or [roll keys]: a random value in range (the preview fixes it; the write uses it)
  sockets    number of sockets, 0 up to the base's maximum (ItemTypes MaxSock by item level)
  fillers    what sits in the sockets, in order: a gem/rune code (made new), a jewel spec (a forge spec
             with a jewel base, made new as the forge makes it; D307.3), {"from": n} = the item's own n-th
             filler (0-based), {"key": item key} = a gem, rune or jewel from the same owner's grids. Left
             out: the current fillers stay. Filling every socket of an inferior, normal, or superior base
             with a valid runeword's runes forms the runeword in place (keeping the base's own stats and
             defense; its rolls default to perfect and may be set via `rolls` or `reroll`). A key that names a stack (quantity 2 or more, or an old
             rune or gem stack item, code ending in "s") gives one off it, as PD2's unstack does (brain
             unstack-one-to-a-place): a new item of quantity 1, the stack's quantity minus one; the same
             key may come again, once per item taken. An old stack (ItemTypes runs, gsm: no socket item
             itself) gives the item of its first three letters, as PD2's own conversion maps it
             (character-save-old-pd-version-converts-stacks), and keeps its last one (the game leaves a
             stack of one as it is); a socketable stack's last one goes in whole. Plan.unstacked holds
             {key: how many} for the caller to lower the quantities.
  clear_runeword  true: empty an existing runeword's sockets (like Hel + Scroll of Town Portal), destroying
             its runes and removing the runeword while keeping the socketed base intact.
  unsocket_to  where removed fillers go (inventory, stash, cube, shared:<tab>); left out: they are gone
  ethereal   true / false (weapons and armour with durability, set items too as in PD2; never inferior items)
  identify   true
  repair     true: durability to its maximum (as the NPC repair: identified, not ethereal)
  recharge   true: every charged skill to its maximum charges
  quantity   a number, or "max" (Misc/Weapons maxstack plus the item's item_extra_stack, at most 511)
  personalize  a character name, or null to remove it
  rare_name  a rare or crafted item's name: [prefix name id, suffix name id] as saves carry them (the forge's
             `rare_name`), or the shown name "Doom Gyre"; only names the base can have (RarePrefix/RareSuffix
             itype/etype, forge.rare_name_ok). An imported rare gets a default name (the armory does not give
             one, DECISIONS 70); this changes it.
  corrupt    CubeMain row of a corruption outcome the item can get (options.corruptions, forgeable ones):
             the item is corrupted in place, its own rolls kept (D288.3); the outcome's rolls are
             perfect unless set in `rolls` (their keys: options.corruptions[].rolls)
  desecrate  a corrupted amulet (or one corrupted in the same change): CubeMain row of a desecration
             outcome (options.desecrations; D288.1), rolls as for corrupt
  upgrade    a unique or set item: the base code to upgrade it to (options.upgrades), as the cube's
             upgrade recipes do (D308.1): one recipe per tier, the recipe's own mods added (a staff's
             +20% faster cast rate), every roll kept, the base defense at the same place of the new
             base's range as it had in the old one (D524.1; `perfect`, true or naming `def`, sets it to the
             new base's top; roll key `def` sets it), max durability the new
             base's and durability the cube's roll, maxdur // 2 plus a roll below it, its top unless roll key
             `dur` sets it (D762.1), a stack's quantity 1, a throwable's 50 (D762.2). Done before a
             `corrupt` in the same change, as the forge does it.
"""

from __future__ import annotations

import itertools
import random
from dataclasses import dataclass, field

from . import forge as fg
from . import tooltip
from .bits import BitReader, BitWriter, get_bits, set_bits
from .items import (
    FLAG_BROKEN,
    FLAG_EAR,
    FLAG_ETHEREAL,
    FLAG_IDENTIFIED,
    FLAG_PERSONALIZED,
    FLAG_RUNEWORD,
    FLAG_SIMPLE,
    FLAG_SOCKETED,
    ITEM_HEADER,
    ITEM_VERSION,
    MODE_SOCKET,
    STAT_ARMORCLASS,
    STAT_DURABILITY,
    STAT_MAXDURABILITY,
    STAT_NUMSOCKETS,
    _GROUPS,
    Item,
    ItemParseError,
    _widths,
    build_item,
    base_max_durability,
    column_set,
    defense_before_ethereal,
    ethereal_defense,
    parse_item,
    has_unid_rolls,
    read_unid_rolls,
    stat_id_bits,
)
from .tables import Tables

# Item flag bit from D2MOO D2Common/include/D2Items.h (IFLAG_NOSELL 0x1000; IFLAG_BROKEN 0x100 is items.FLAG_BROKEN).
FLAG_NOSELL = 12
OFF_CODE = 76  # the 4 x 8-bit item code, after the flags, version and position part
OFF_NSOCKETED = 108  # after the 76-bit position part and the 32-bit code
MAX_STACK = (
    511  # ITEMS_GetTotalMaxStack caps at 511 (and the quantity field has 9 bits)
)
MAX_BRUTE = 4000  # roll ranges up to this many values are searched value by value
MAX_PAIRS = 400_000  # two rolls sharing a stat: at most this many value pairs are tried
MAX_SPLITS = 20_000  # three or more rolls sharing a stat: at most this many legal splits are compared
CHANGE_KEYS = (
    "rolls",
    "perfect",
    "reroll",
    "sockets",
    "fillers",
    "clear_runeword",
    "unsocket_to",
    "ethereal",
    "identify",
    "repair",
    "recharge",
    "quantity",
    "personalize",
    "rare_name",
    "corrupt",
    "desecrate",
    "upgrade",
)


class EditError(ValueError):
    """The change asks for something the item or the installed build does not allow."""


# ---------------------------------------------------------------------------------- codec


@dataclass
class Record:
    """One saved stat: its id and the group partners read after it without their own id.
    members = [[stat id, param or None, value], ...] in save order."""

    members: list


@dataclass
class Decoded:
    raw: bytes
    end: int  # bit after the last stat list's end marker
    version: int
    flags: int
    code: str
    quality: int
    ilvl: int
    cols: int
    id_bits: int
    name: str | None  # personalized name (None: not personalized)
    name_at: tuple  # (start, end) bits of the name, or (pos, pos) where it would go
    defense_at: int | None  # bit of the defense field (armour)
    dur_at: int | None  # bit of max durability (armour, weapons)
    maxdur: int = 0
    dur: int | None = None
    gold_after_dur: tuple = ()  # (start, end) of a gold item's count after durability, kept raw
    qty_at: int | None = None
    quantity: int | None = None
    sockets_at: int = 0  # where the socket count is, or would go
    sockets: int = 0
    lists_at: int = 0  # first bit of the set mask / first stat list
    set_mask: int = 0
    main: list = field(default_factory=list)
    bonus: list = field(
        default_factory=list
    )  # one list per set bit of the mask, in bit order
    rw: list | None = None
    unique_id: int = -1
    set_id: int = -1
    runeword_id: int = -1
    runes: tuple = ()  # the socketed items' codes, the runes the game names a runeword by
    rw_at: tuple = (
        0,
        0,
    )  # (start, end) bits of the 16-bit runeword id, or (pos, pos) where it would go
    magic: tuple = (0, 0)
    rare_prefixes: list = field(default_factory=list)
    rare_suffixes: list = field(default_factory=list)
    rare_name: tuple = ()  # rare / crafted: (prefix name id, suffix name id), 8 bits each
    rare_name_at: int = 0  # bit of the rare name ids
    automagic: int = 0  # saved automagic id (Tables.automagic_row), 0 = none
    quality_row: int = (
        -1
    )  # superior: QualityItems.txt row; inferior: LowQualityItems.txt row
    defense: int | None = None
    unid_at: tuple = ()  # (start, end) bits of the format-105 unidentified set/unique block (D444.1)


def _read_name(r: BitReader) -> str:
    out = []
    while True:
        c = r.read(7)
        if c == 0:
            return "".join(out)
        out.append(chr(c))
        if len(out) > 32:
            raise ItemParseError("unterminated name in item")


def _read_records(r: BitReader, t: Tables, cols: int, id_bits: int) -> list:
    out = []
    end = (1 << id_bits) - 1
    while True:
        sid = r.read(id_bits)
        if sid == end:
            return out
        members = []
        for cur, how in _GROUPS.get(sid, ((sid, "G"),)):
            bits, add, pbits = _widths(t, cur, cols)
            if bits <= 0:
                raise ItemParseError(f"stat {cur} has no save width: out of step")
            param = r.read(pbits) if how == "G" and pbits > 0 else None
            members.append([cur, param, r.read(bits) - add])
        out.append(Record(members))


def decode(it: Item, t: Tables) -> Decoded:
    """Every field of a full (not compact) item and where it sits."""
    raw = bytes(it.raw)
    if it.compact or it.flag(FLAG_SIMPLE):
        raise EditError(
            "a simple item (rune, gem, potion, key...) has nothing to change"
        )
    if it.flag(FLAG_EAR):
        raise EditError("ears are not changed")
    r = BitReader(raw, 16)
    flags = r.read(32)
    version = r.read(10)
    r.skip(18)
    code = bytes(r.read(8) for _ in range(4)).decode("latin-1")
    d = t.item(code)
    if d is None:
        raise EditError(f"unknown item code {code.strip()!r}")
    cols, id_bits = (
        column_set(version) if it.cols is None else it.cols,
        stat_id_bits(version),
    )
    r.skip(3 + 32)
    ilvl = r.read(7)
    q = r.read(4)
    dec = Decoded(
        raw=raw,
        end=0,
        version=version,
        flags=flags,
        code=code.strip(),
        quality=q,
        ilvl=ilvl,
        cols=cols,
        id_bits=id_bits,
        name=None,
        name_at=(0, 0),
        defense_at=None,
        dur_at=None,
    )
    if r.read_bit():
        r.skip(3)
    if r.read_bit():
        dec.automagic = r.read(11)
    if q in (1, 3):
        dec.quality_row = r.read(3)
    elif q == 2:
        if t.is_type(code, "char"):
            r.skip(12)
        if t.is_type(code, "body") and not t.is_type(code, "play"):
            r.skip(10)
        if t.is_type(code, "scro") or t.is_type(code, "book"):
            r.skip(5)
    elif q == 4:
        dec.magic = (r.read(11), r.read(11))
    elif q in (6, 8):
        dec.rare_name_at = r.pos
        dec.rare_name = (r.read(8), r.read(8))
        for _ in range(3):
            if r.read_bit():
                dec.rare_prefixes.append(r.read(11))
            if r.read_bit():
                dec.rare_suffixes.append(r.read(11))
    elif q == 5:
        dec.set_id = r.read(12)
    elif q == 7:
        dec.unique_id = r.read(12)
    elif q == 9:
        r.skip(16)
    else:
        raise ItemParseError(f"invalid item quality {q}")
    rw0 = r.pos
    if flags >> FLAG_RUNEWORD & 1:
        dec.runeword_id = r.read(16)
    dec.rw_at = (rw0, r.pos)
    dec.runes = tuple(c.code.strip() for c in it.children)
    start = r.pos
    if flags >> FLAG_PERSONALIZED & 1:
        dec.name = _read_name(r)
    dec.name_at = (start, r.pos)
    if r.read_bit():
        r.skip(96)
    if has_unid_rolls(version, q, flags):
        u0 = r.pos
        read_unid_rolls(r)
        dec.unid_at = (u0, r.pos)
    if t.is_type(code, "armo") or t.is_type(code, "weap"):
        if t.is_type(code, "armo"):
            dec.defense_at = r.pos
            bits, add, _ = _widths(t, STAT_ARMORCLASS, cols)
            dec.defense = r.read(bits) - add
        dec.dur_at = r.pos
        bits, add, _ = _widths(t, STAT_MAXDURABILITY, cols)
        dec.maxdur = r.read(bits) - add
        if dec.maxdur:
            bits, add, _ = _widths(t, STAT_DURABILITY, cols)
            dec.dur = r.read(bits) - add
    elif t.is_type(code, "gold"):
        g0 = r.pos
        r.skip(32 if r.read(1) else 12)
        dec.gold_after_dur = (g0, r.pos)
    if d.stackable:
        dec.qty_at = r.pos
        dec.quantity = r.read(9)
    dec.sockets_at = r.pos
    if flags >> FLAG_SOCKETED & 1:
        dec.sockets = r.read(_widths(t, STAT_NUMSOCKETS, cols)[0])
    dec.lists_at = r.pos
    if q == 5:
        dec.set_mask = r.read(5)
    dec.main = _read_records(r, t, cols, id_bits)
    for n in range(5):
        if dec.set_mask >> n & 1:
            dec.bonus.append(_read_records(r, t, cols, id_bits))
    if flags >> FLAG_RUNEWORD & 1:
        dec.rw = _read_records(r, t, cols, id_bits)
    dec.end = r.pos
    return dec


def _copy(w: BitWriter, data: bytes, a: int, b: int) -> None:
    pos = a
    while pos < b:
        n = min(32, b - pos)
        w.write(get_bits(data, pos, n), n)
        pos += n


def _write_records(
    w: BitWriter, t: Tables, recs: list, cols: int, id_bits: int
) -> None:
    for rec in recs:
        w.write(rec.members[0][0], id_bits)
        for (sid, param, value), (_cur, how) in zip(
            rec.members, _GROUPS.get(rec.members[0][0], ((rec.members[0][0], "G"),))
        ):
            bits, add, pbits = _widths(t, sid, cols)
            name = t.stat(sid).name
            if how == "G" and pbits > 0:
                p = param or 0
                if not 0 <= p < (1 << pbits):
                    raise EditError(
                        f"{name}: parameter {p} does not fit this item's save format"
                    )
                w.write(p, pbits)
            if not 0 <= value + add < (1 << bits):
                raise EditError(f"{name} {value} does not fit this item's save format")
            w.write(value + add, bits)
    w.write((1 << id_bits) - 1, id_bits)


def encode(dec: Decoded, t: Tables) -> bytes:
    """The item's own bytes (no children) from `dec`; unchanged parts are copied bit for bit.

    An item of format 103 is written with the S13 widths the game reads it with (items.column_set),
    in which desecrated, desecrator and corruptor hold 0 to 3 or 0 to 1. When an edit gives it a value
    those widths cannot hold (a desecration), the item is written at ITEM_VERSION (104) instead, every
    stat in the current widths: the format pd2save builds its own items in (D632.3). So is a format-103
    item pd2save wrote in the current widths before D632.1 (D632.4), whatever the edit.
    """
    if dec.cols != column_set(dec.version) and dec.cols == column_set(ITEM_VERSION):
        return _encode(dec, t, ITEM_VERSION, dec.cols)
    try:
        return _encode(dec, t, dec.version, dec.cols)
    except EditError:
        if column_set(dec.version) != 3 or stat_id_bits(dec.version) != stat_id_bits(
            ITEM_VERSION
        ):
            raise
        return _encode(dec, t, ITEM_VERSION, column_set(ITEM_VERSION))


def _encode(dec: Decoded, t: Tables, version: int, cols: int) -> bytes:
    raw = dec.raw
    w = BitWriter()
    w.write_bytes(ITEM_HEADER)
    w.write(dec.flags, 32)
    w.write(version, 10)
    _copy(w, raw, 58, dec.rw_at[0])
    if dec.flags >> FLAG_RUNEWORD & 1:
        w.write(dec.runeword_id, 16)
    if dec.flags >> FLAG_PERSONALIZED & 1:
        for ch in dec.name or "":
            w.write(ord(ch), 7)
        w.write(0, 7)
    nxt = dec.defense_at if dec.defense_at is not None else dec.dur_at
    if nxt is None:
        nxt = (
            dec.gold_after_dur[0]
            if dec.gold_after_dur
            else (dec.qty_at if dec.qty_at is not None else dec.sockets_at)
        )
    if dec.unid_at:
        # the block goes only while the item stays unidentified: the game writes it for no other (D444.1)
        _copy(w, raw, dec.name_at[1], dec.unid_at[0])
        if has_unid_rolls(dec.version, dec.quality, dec.flags):
            _copy(w, raw, *dec.unid_at)
        _copy(w, raw, dec.unid_at[1], nxt)
    else:
        _copy(w, raw, dec.name_at[1], nxt)
    if dec.defense_at is not None:
        bits, add, _ = _widths(t, STAT_ARMORCLASS, cols)
        if not 0 <= dec.defense + add < (1 << bits):
            raise EditError(
                f"defense {dec.defense} does not fit this item's save format"
            )
        w.write(dec.defense + add, bits)
    if dec.dur_at is not None:
        bits, add, _ = _widths(t, STAT_MAXDURABILITY, cols)
        w.write(dec.maxdur + add, bits)
        if dec.maxdur:
            bits, add, _ = _widths(t, STAT_DURABILITY, cols)
            if not 0 <= (dec.dur or 0) + add < (1 << bits):
                raise EditError(
                    f"durability {dec.dur} does not fit this item's save format"
                )
            w.write((dec.dur or 0) + add, bits)
    if dec.gold_after_dur:
        _copy(w, raw, *dec.gold_after_dur)
    if dec.qty_at is not None:
        w.write(dec.quantity or 0, 9)
    if dec.flags >> FLAG_SOCKETED & 1:
        w.write(dec.sockets, _widths(t, STAT_NUMSOCKETS, cols)[0])
    if dec.quality == 5:
        w.write(dec.set_mask, 5)
    _write_records(w, t, dec.main, cols, dec.id_bits)
    for lst in dec.bonus:
        _write_records(w, t, lst, cols, dec.id_bits)
    if dec.flags >> FLAG_RUNEWORD & 1:
        _write_records(w, t, dec.rw or [], cols, dec.id_bits)
    w.align()
    return w.getvalue()


def stat_dict(recs: list) -> dict:
    out: dict = {}
    for rec in recs:
        for sid, param, value in rec.members:
            k = (sid, param or 0)
            out[k] = out.get(k, 0) + value
    return out


def set_stats(t: Tables, recs: list, new: dict, cols: int) -> list:
    """The records with their values replaced by `new` {(id, param): value}: saved order kept, a stat
    that is no longer there (or 0) left out (a group only when all its partners are 0), new stats at
    the end in id order (a group head with its partners, as items._GROUPS; a partner whose head is not
    there on its own, as the game reads it)."""
    pending = dict(new)
    out = []
    for rec in recs:
        members = [
            [sid, param, pending.pop((sid, param or 0), 0)]
            for sid, param, _ in rec.members
        ]
        if any(m[2] for m in members):
            out.append(Record(members))
    for k in sorted(pending):
        if k not in pending or not pending[k]:
            continue
        sid, param = k
        if sid in _GROUPS:
            members = []
            for cur, how in _GROUPS[sid]:
                p = param if cur == sid else 0
                pbits = _widths(t, cur, cols)[2]
                members.append(
                    [
                        cur,
                        p if how == "G" and pbits > 0 else None,
                        pending.pop((cur, p), 0),
                    ]
                )
            out.append(Record(members))
        else:
            pbits = _widths(t, sid, cols)[2]
            out.append(Record([[sid, param if pbits > 0 else None, pending.pop(k)]]))
    return out


# ---------------------------------------------------------------------------------- rolls


@dataclass
class Roll:
    key: str
    source: str
    prop: object  # forge.Prop or _DefenseProp
    list: str  # "main", "bonus<n>", "rw", "defense"
    value: int | None = None  # current value, None when it cannot be told
    why: str = ""  # why it cannot be changed
    split: bool = False  # the saved total can be split between rolls more than one way
    old: dict = field(default_factory=dict)  # what the roll adds to the stat list now
    outside: bool = (
        False  # saved outside its range; it can only be set to a value in range
    )
    shares: list = field(
        default_factory=list
    )  # other rolls' keys whose stats add up with this one's
    _lo: int | None = None
    _hi: int | None = None

    @property
    def choice(self) -> bool:
        """The roll picks a skill or a class (funcs 12, 25, 36), so no end of it is better."""
        return any(f in (12, 25, 36) for f, _, _ in getattr(self.prop, "funcs", ()))

    @property
    def editable(self) -> bool:
        return not self.why and (self.value is not None or self.outside)

    @property
    def lo(self) -> int:
        return self.prop.lo if self._lo is None else self._lo

    @property
    def hi(self) -> int:
        return self.prop.hi if self._hi is None else self._hi

    @property
    def perfect(self) -> int:
        return min(self.hi, max(self.lo, self.prop.perfect))


def below_best(r: Roll) -> bool:
    """Whether setting roll `r` to its best raises it: a roll in its range not at its best, or one saved outside it
    (an older season's, or an edited item) on the worse side of its best end. A roll that picks a skill or class has
    no best; one outside a one-value range has no worse side to tell, and one whose value cannot be told is never
    guessed: those stay as they are."""
    if r.choice:
        return False
    if not r.outside:
        return r.value is not None and r.value != r.perfect
    best = r.perfect
    return (
        r.value is not None
        and r.lo != r.hi
        and ((best == r.hi and r.value < best) or (best == r.lo and r.value > best))
    )


def _roll_bounds(
    t: Tables,
    prop,
    held: dict,
    code: str,
    ilvl: int,
    cols: int,
    throw: bool = True,
) -> tuple[int, int] | None:
    """Contiguous [lo, hi] subrange of prop.lo..prop.hi whose contribution fits `cols` on top of
    `held`, or None if no value in prop.lo..prop.hi fits."""
    bdef = t.item(code)
    weapon = t.is_type(code, "weap")

    def ok(v: int) -> bool:
        return fg._adds_fit(
            t, held, _contrib(t, prop, bdef, weapon, v, ilvl, throw), cols
        )

    c_lo = _contrib(t, prop, bdef, weapon, prop.lo, ilvl, throw)
    c_hi = _contrib(t, prop, bdef, weapon, prop.hi, ilvl, throw)
    lo_ok = fg._adds_fit(t, held, c_lo, cols)
    hi_ok = fg._adds_fit(t, held, c_hi, cols)
    if lo_ok and hi_ok:
        return (prop.lo, prop.hi)
    if prop.hi - prop.lo + 1 <= MAX_BRUTE:
        fit_lo = None
        fit_hi = None
        for v in range(prop.lo, prop.hi + 1):
            if ok(v):
                if fit_lo is None:
                    fit_lo = v
                fit_hi = v
        return None if fit_lo is None else (fit_lo, fit_hi)
    if lo_ok:
        pivot = prop.lo
    elif hi_ok:
        pivot = prop.hi
    else:
        iv_lo, iv_hi = prop.lo, prop.hi
        span = prop.hi - prop.lo
        for k in set(c_lo) | set(c_hi):
            a, b = c_lo.get(k, 0), c_hi.get(k, 0)
            bits, add, _ = _widths(t, k[0], cols)
            h = held.get(k, 0)
            min_need, max_need = -add - h, (1 << bits) - 1 - add - h
            if a == b:
                if h + a != 0 and not (min_need <= a <= max_need):
                    return None
                continue
            d = b - a
            if d > 0:
                s_lo = prop.lo + ((min_need - a) * span) // d - 1
                s_hi = prop.lo + ((max_need - a) * span + d - 1) // d + 1
            else:
                pos_d = -d
                s_lo = prop.lo + ((a - max_need) * span) // pos_d - 1
                s_hi = prop.lo + ((a - min_need) * span + pos_d - 1) // pos_d + 1
            iv_lo = max(iv_lo, s_lo)
            iv_hi = min(iv_hi, s_hi)
        if iv_lo > iv_hi:
            return None
        pivot = None
        for cand in ((iv_lo + iv_hi) // 2, iv_lo, iv_hi):
            if ok(cand):
                pivot = cand
                break
        if pivot is None:
            if iv_hi - iv_lo + 1 <= MAX_BRUTE:
                for cand in range(iv_lo, iv_hi + 1):
                    if ok(cand):
                        pivot = cand
                        break
            if pivot is None:
                return None
    if lo_ok:
        fit_lo = prop.lo
    else:
        lo, hi = prop.lo, pivot
        while lo < hi:
            mid = (lo + hi) // 2
            if ok(mid):
                hi = mid
            else:
                lo = mid + 1
        fit_lo = lo
    if hi_ok:
        fit_hi = prop.hi
    else:
        lo, hi = pivot, prop.hi
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if ok(mid):
                lo = mid
            else:
                hi = mid - 1
        fit_hi = lo
    return (fit_lo, fit_hi)


def _bound_rolls(
    t: Tables,
    rolls: list[Roll],
    dec: Decoded,
    lists: dict[str, dict],
    throw: bool,
    code_by_key: dict[str, str] | None = None,
) -> None:
    """Restrict each editable non-choice stat roll's [lo, hi] to values that fit `dec.cols` on top of
    the item's other stats in the same list."""
    for r in rolls:
        if r.list not in lists or r.why or r.choice or not hasattr(r.prop, "stats"):
            continue
        held = dict(lists[r.list])
        for k, v in r.old.items():
            held[k] = held.get(k, 0) - v
        bounds = _roll_bounds(
            t,
            r.prop,
            held,
            (code_by_key or {}).get(r.key, dec.code),
            dec.ilvl,
            dec.cols,
            throw,
        )
        if bounds is None:
            r.outside = False
            r.why = "no value in this roll's range fits this item's save format"
        else:
            r._lo, r._hi = bounds


class _Def:
    code, funcs = "defense", ()

    def __init__(self, bdef):
        self.lo, self.hi = min(bdef.minac, bdef.maxac), max(bdef.minac, bdef.maxac)
        self.min, self.max = self.lo, self.hi
        self.perfect = self.hi  # more base defense is better


class _Dur:
    """An upgraded item's durability roll (forge.upgrade_durability, D762.1)."""

    code, funcs = "durability", ()

    def __init__(self, lo: int, hi: int):
        self.lo, self.hi = self.min, self.max = lo, hi
        self.perfect = hi


def _contrib(
    t: Tables, p, bdef, weapon: bool, v, ilvl: int, throw: bool = True
) -> dict:
    out: dict = {}
    p.stats(t, bdef, weapon, v, ilvl, out, {}, throw)
    return {k: x for k, x in out.items() if x}


def _over_width_line(t: Tables, stats: dict, cols: int) -> str | None:
    """The item lines of the stats in `stats` that do not fit their save field, or None when all fit."""
    over = {k[0] for k, v in stats.items() if not fg._adds_fit(t, {}, {k: v}, cols)}
    if not over:
        return None
    lines = (
        tooltip.stat_line_info(  # all the stats, so min and max damage stay one line
            t,
            [
                {
                    "id": sid,
                    "stat": t.stat(sid).name,
                    "value": v,
                    "param": param if t.stat(sid).param_bits else None,
                }
                for (sid, param), v in stats.items()
            ],
        )
    )
    return "; ".join(s for s, ids, _ in lines if ids & over) or "what it adds"


def _throw(dec: "Decoded", t: Tables) -> bool:
    """Whether the item's min/max damage rolls come with their throw-damage copies 159/160, as the game's
    funcs 5 and 6 add them (D804.2), or were saved without them (forge.throw_saved, D691.7)."""
    ids = {sid for sid, _ in stat_dict(dec.main)}
    for lst in dec.bonus:
        ids |= {sid for sid, _ in stat_dict(lst)}
    if dec.rw is not None:
        ids |= {sid for sid, _ in stat_dict(dec.rw)}
    return fg.throw_saved(t, ids)


def _state_only(p) -> bool:
    """A property that only sets sockets (func 14) or ethereal (func 23): no stat to solve for."""
    return all(f in (14, 23) for f, _, _ in p.funcs)


@dataclass
class Source:
    """Where an item's stats come from: the props of each stat list, and what is not explained."""

    lists: dict  # "main" | "bonus<k>" | "rw" -> [Prop]
    label: str = ""
    unknown: str = (
        ""  # a part of the item the tables here do not describe (locks "main")
    )
    refused: str = (
        ""  # the props cannot be read at all (a func the forge does not port)
    )


def _corruption_rows(t: Tables, dec: Decoded, stats: dict) -> list:
    """CubeMain rows whose outcome matches the item's `corrupted` value and that take the item."""
    sd = t.stat("corrupted")
    if sd is None or (sd.id, 0) not in stats:
        return []
    want = stats[(sd.id, 0)]
    eth = bool(dec.flags >> FLAG_ETHEREAL & 1)
    key = (
        "_ie_corruption_rows",
        want,
        dec.code,
        dec.runeword_id >= 0,
        dec.quality,
        dec.ilvl,
        dec.sockets,
        eth,
        dec.unique_id,
        dec.set_id,
    )  # kept per Tables: everything the scan below reads (D357.1)
    if key not in t._extra:
        t._extra[key] = _corruption_rows_scan(t, dec, want, eth)
    return list(t._extra[key])


def _corruption_rows_scan(t: Tables, dec: Decoded, want: int, eth: bool) -> list:
    out = []
    for i, r in enumerate(fg._cube(t)):
        if (
            r.get("enabled", "").strip() != "1"
            or r.get("op", "").strip() != "16"
            or not fg._is_shard_row(r)
        ):
            continue
        ids = [
            fg._i(r.get(f"mod {n} min"))
            for n in range(1, 6)
            if r.get(f"mod {n}", "").strip() == "corrupt"
        ]
        if want not in ids:
            continue
        q = dec.quality  # a runeword is its base's quality, normal or superior (D656.3)
        for socks in (0, dec.sockets):
            probe = {
                "code": dec.code,
                "quality": q,
                "ilvl": dec.ilvl,
                "sockets": socks,
                "ethereal": eth,
                "runeword": False,
                "unique_id": dec.unique_id,
                "set_id": dec.set_id,
            }
            if fg._input_matches(t, r.get("input 1", ""), probe):
                out.append(i)
                break
    return out


def _desecration_rows(t: Tables, stats: dict) -> list:
    """Desecration outcome rows (forge.desecration_rows) whose `corrupt` value is the item's `desecrated`."""
    sd = t.stat("desecrated")
    if sd is None or (sd.id, 0) not in stats:
        return []
    want = stats[(sd.id, 0)]
    return [
        i for i in fg.desecration_rows(t) if fg._corrupt_value(fg._cube(t)[i]) == want
    ]


def _has(t: Tables, stats: dict, name: str) -> bool:
    sd = t.stat(name)
    return sd is not None and any(k[0] == sd.id and v for k, v in stats.items())


def corruption_probe(t: Tables, dec: Decoded) -> dict:
    """The item as forge.corruption_outcomes and the cube's inputs see it: its own quality, a runeword's
    normal or superior as its base was made (PD2's input test 10364840 has no runeword case, D656.3)."""
    return {
        "code": dec.code,
        "quality": dec.quality,
        "ilvl": dec.ilvl,
        "sockets": dec.sockets,
        "ethereal": bool(dec.flags >> FLAG_ETHEREAL & 1),
        "runeword": dec.runeword_id >= 0,
        "unique_id": dec.unique_id,
        "set_id": dec.set_id,
    }


def sources(t: Tables, dec: Decoded, stats: dict) -> list[Source]:
    """Every reading of where the item's stats come from, most likely first (several when the
    crafting recipe, a repeated runeword row or the corruption row must be told apart by the stats)."""
    q = dec.quality
    eth = bool(dec.flags >> FLAG_ETHEREAL & 1)
    if not fg.forgeable_base(t, dec.code):
        return [
            Source(
                {},
                refused="only weapons, armour, quivers, rings, amulets, charms and jewels have rolls to "
                "change here (a PD2 map's values also come from the game's own code)",
            )
        ]
    try:
        main: list = []
        extra_lists: dict = {}
        label = ""
        unknown = ""
        alternatives: list[list] = [[]]
        if q == 7:
            if not 0 <= dec.unique_id < len(t.uniques):
                return [
                    Source({}, refused="its unique row is not in the installed tables")
                ]
            row = t.uniques[dec.unique_id]
            label = fg._name_of(t, row.get("index", "").strip())
            main = fg._row_props(t, row, ("prop", "par", "min", "max"), 12, "u", label)
        elif q == 5:
            if not 0 <= dec.set_id < len(t.sets):
                return [
                    Source({}, refused="its set row is not in the installed tables")
                ]
            row = t.sets[dec.set_id]
            label = fg._name_of(t, row.get("index", "").strip())
            main = fg._row_props(t, row, ("prop", "par", "min", "max"), 9, "s", label)
            k = 0
            for n in range(1, 6):
                if not dec.set_mask >> (n - 1) & 1:
                    continue
                lst = []
                for ab in ("a", "b"):
                    pc = row.get(f"aprop{n}{ab}", "").strip()
                    if pc:
                        lst.append(
                            fg.Prop(
                                t,
                                pc,
                                row.get(f"apar{n}{ab}", ""),
                                row.get(f"amin{n}{ab}"),
                                row.get(f"amax{n}{ab}"),
                                f"b{n}{ab}",
                                f"{label} (set bonus {n})",
                            )
                        )
                extra_lists[f"bonus{k}"] = lst
                k += 1
        elif q == 4:
            for suffix, idx, slot in (
                (False, dec.magic[0], "p0"),
                (True, dec.magic[1], "s0"),
            ):
                row = t.magic_affix(suffix, idx) if idx else None
                if row:
                    name = tooltip.clean(t.magic_affix_name(suffix, idx)) or f"#{idx}"
                    main += fg._affix_props(
                        t, row, slot + ":", f"{'suffix' if suffix else 'prefix'} {name}"
                    )
        elif q in (6, 8):
            for suffix, ids in ((False, dec.rare_prefixes), (True, dec.rare_suffixes)):
                for n, idx in enumerate(ids):
                    row = t.magic_affix(suffix, idx)
                    if row:
                        name = (
                            tooltip.clean(t.magic_affix_name(suffix, idx)) or f"#{idx}"
                        )
                        main += fg._affix_props(
                            t,
                            row,
                            f"{'s' if suffix else 'p'}{n}:",
                            f"{'suffix' if suffix else 'prefix'} {name}",
                        )
            if q == 8:
                alts = []
                for rec in fg.craft_recipes(t, dec.code, eth):
                    r = fg._cube(t)[rec["id"]]
                    try:
                        alts.append(
                            [
                                p
                                for p in fg._cube_props(
                                    t, r, "c", f"recipe {rec['label']}"
                                )
                                if not any(f == 23 for f, _, _ in p.funcs)
                            ]
                        )
                    except fg.ForgeError:
                        continue
                alternatives = alts + [[]] if alts else [[]]
        elif q == 3:
            row = t.quality_item(dec.quality_row)
            why = fg.superior_ok(t, dec.quality_row, dec.code)
            if row is None:
                unknown = "its superior bonus (its QualityItems.txt row is not in the installed tables)"
            elif why:  # e.g. "improved to hit" on a shield: not made by the game (hiimpd2 writes row 0)
                unknown = f"a superior bonus the game never gives it ({fg.superior_label(t, dec.quality_row)}: {why})"
            else:
                main += fg.superior_props(t, row)
        elif q == 9:
            unknown = "its tempered bonus (not read here)"
        if dec.automagic:
            row = t.automagic_row(dec.automagic)
            if row is None:
                unknown = (
                    unknown
                    or "its automagic affix (its AutoMagic.txt row is not in the installed tables)"
                )
            else:
                main += fg.automagic_props(t, row)
        rw_alts: list = [None]
        if dec.runeword_id >= 0:
            rw_alts = []
            # the row the game reads: by the socketed runes and the base, the saved id's when they spell
            # no complete row (forge.runeword_row_of_runes; a planner export saves another row's id)
            want = (
                fg.runeword_row_of_runes(t, list(dec.runes), dec.code)
                if dec.runes
                else None
            )
            want = want if want is not None else t.runeword_row(dec.runeword_id)
            key = want.get("Name", "").strip() if want else None
            for r in (
                t.runes
            ):  # rows with one Name key share its id (Spirit's sword and staff rows)
                if key is None or r.get("Name", "").strip() != key:
                    continue
                if not fg.runeword_bases_ok(t, r, dec.code):
                    continue
                rw_alts.append(
                    fg._row_props(
                        t,
                        r,
                        ("T1Code", "T1Param", "T1Min", "T1Max"),
                        7,
                        "r",
                        fg.runeword_label(t, r),
                    )
                )
                label = label or fg.runeword_label(t, r)
            if not rw_alts:
                rw_alts = [[]]
                unknown = unknown or "its runeword row is not in the installed tables"
        own = fg.upgraded_from(t, q, dec.unique_id, dec.set_id, dec.code)
        if own and alternatives == [[]]:
            # an upgraded item: the cube recipes' own mods (a staff's +20% FCR), or none (an item
            # upgraded before the build gave the recipe its mods)
            try:
                probe = dict(corruption_probe(t, dec), code=own, sockets=0)
                up = [
                    p
                    for st in fg.upgrade_steps(t, probe, dec.code)
                    for p in st["props"]
                ]
            except fg.ForgeError:
                up = []
            if up:
                alternatives = [up, []]
        corr = _corruption_rows(t, dec, stats)
        corr_alts = [
            fg._cube_props(t, fg._cube(t)[i], "x", "corruption") for i in corr
        ] or [[]]
        des = _desecration_rows(t, stats)
        des_props = fg.desecration_props(t, des[0]) if des else []
    except fg.ForgeError as e:
        return [Source({}, refused=str(e))]
    out = []
    for alt in alternatives:
        for c in corr_alts:
            for rwp in rw_alts:
                lists = {"main": main + alt + c + des_props, **extra_lists}
                if rwp is not None:
                    lists["rw"] = rwp
                out.append(Source(lists, label, unknown))
    return out


def _solve_list(
    t: Tables,
    props: list,
    have: dict,
    bdef,
    weapon: bool,
    ilvl: int,
    lname: str,
    locked: str,
    throw: bool = True,
    left: set | None = None,
) -> tuple[list[Roll], int]:
    """Rolls of one stat list and a score of how badly the reading fits: 1000 per roll that cannot be
    told at all, 10 per roll saved outside its range, 1 per stat the item has that a fixed property
    gives with another value (0 = fully explained). `left`, when given, receives the stats of the list
    that neither the fixed properties nor the solved rolls explain and that the score does not count as
    a fixed property's other value. The save drops a stat whose total is 0, so a missing stat can also mean
    that a roll exactly cancels a fixed property: a group with no other solution is tried that way."""
    rest = dict(have)
    gone: dict = {}  # what the fixed properties give of stats the item does not carry
    rolls: list[Roll] = []
    rolling = []
    fixed_keys: set = set()
    for p in props:
        if _state_only(p):
            continue
        if p.rolls():
            rolling.append(p)
        else:
            for k, v in _contrib(t, p, bdef, weapon, None, ilvl, throw).items():
                fixed_keys.add(k)
                if (
                    k in rest
                ):  # a fixed stat the item does not carry is not taken off (corruptor)
                    rest[k] -= v
                else:
                    gone[k] = gone.get(k, 0) + v
    tables = {}
    for p in rolling:
        n = p.hi - p.lo + 1
        vals = range(p.lo, p.hi + 1) if n <= MAX_BRUTE else None
        if vals is None:  # a huge range: the value is read off the stats and checked
            a, b = (
                _contrib(t, p, bdef, weapon, p.lo, ilvl, throw),
                _contrib(t, p, bdef, weapon, p.hi, ilvl, throw),
            )
            cands = set()
            for k in set(a) | set(b):
                da, db = a.get(k, 0), b.get(k, 0)
                if db != da:
                    num = (rest.get(k, 0) - da) * (p.hi - p.lo)
                    if num % (db - da) == 0:
                        cands.add(p.lo + num // (db - da))
            vals = sorted(v for v in cands if p.lo <= v <= p.hi)
            keys = set(a) | set(b)
        else:
            keys = set()
        tab = {}
        for v in vals:
            c = _contrib(t, p, bdef, weapon, v, ilvl, throw)
            tab[v] = c
            keys |= set(c)
        tables[p.key] = (p, tab, keys)
    # props that share a stat are solved together
    groups: list[list] = []
    for p in rolling:
        keys = tables[p.key][2]
        hit = [g for g in groups if any(keys & tables[q.key][2] for q in g)]
        merged = [p] + [q for g in hit for q in g]
        groups = [g for g in groups if g not in hit] + [merged]
    score = 0
    rolling_keys = (
        set().union(*(tables[p.key][2] for p in rolling)) if rolling else set()
    )
    mismatched = {
        k for k in (fixed_keys - rolling_keys) & set(have) if rest.get(k, 0) != 0
    }
    score += len(mismatched)
    unsolved = []
    for g in groups:
        keys = set().union(*(tables[p.key][2] for p in g))
        mine = [
            Roll(p.key, p.source, p, lname) for p in sorted(g, key=rolling.index)
        ]  # in the item's order
        rolls += mine
        if locked:
            score += 1000 * len(g)
            for r in mine:
                r.why = f"the item also has {locked}, which may share these stats"
            continue
        sols = _group_solutions(g, tables, rest, keys)
        if not sols and keys & set(gone):
            zero = {**rest, **{k: -gone[k] for k in keys & set(gone)}}
            sols = _group_solutions(g, tables, zero, keys)
            if sols:
                rest = zero
        if not sols:
            unsolved.append((g, mine, keys))
            continue
        for r in mine:
            r.value = sols[0][r.key]
            r.split = len(sols) > 1
            r.shares = [x.key for x in mine if x is not r]
            r.old = tables[r.key][1][r.value]
            for k, v in r.old.items():
                rest[k] = rest.get(k, 0) - v
    # a roll saved outside its range can still be set into it when nothing else gives its stats
    for g, mine, keys in unsolved:
        others = fixed_keys | set().union(
            *(tables[p.key][2] for p in rolling if p not in g)
        )
        if len(g) == 1 and not keys & others:
            r, p = mine[0], g[0]
            r.outside = True
            r.old = {k: rest[k] for k in keys if rest.get(k)}
            lo, hi = tables[p.key][1].get(p.lo, {}), tables[p.key][1].get(p.hi, {})
            seen = {rest.get(k, 0) for k in keys}
            if (
                keys
                and len(seen) == 1
                and all(lo.get(k) == p.lo and hi.get(k) == p.hi for k in keys)
            ):
                r.value = (
                    seen.pop()
                )  # every stat of the roll is the roll itself (+x%, +x to all res)
            for k in r.old:
                rest[k] = 0
            score += 10
        else:
            score += 1000 * len(g)
            for r in mine:
                r.why = (
                    "the saved stats do not match this roll's range"
                    if len(g) == 1
                    else "the saved stats do not match these rolls' ranges"
                )
    if left is not None:
        left |= {k for k in have if rest.get(k, 0) != 0} - mismatched
    return rolls, score


def _group_solutions(g: list, tables: dict, rest: dict, keys: set) -> list[dict]:
    def fits(total: dict) -> bool:
        return all(total.get(k, 0) == rest.get(k, 0) for k in keys)

    if len(g) == 1:
        p = g[0]
        return [{p.key: v} for v, c in tables[p.key][1].items() if fits(c)][:2]
    if len(g) == 2:
        a, b = g
        ta, tb = tables[a.key][1], tables[b.key][1]
        if len(ta) * len(tb) > MAX_PAIRS:
            return []
        out = []
        for va, ca in ta.items():
            for vb, cb in tb.items():
                tot = dict(ca)
                for k, v in cb.items():
                    tot[k] = tot.get(k, 0) + v
                if fits(tot):
                    out.append({a.key: va, b.key: vb})
                    if len(out) > 1:
                        return out
        return out
    return _many_solutions(g, tables, rest, keys)


def _many_solutions(g: list, tables: dict, rest: dict, keys: set) -> list[dict]:
    """Three or more rolls on one stat (e.g. Mara's own all res, an all-res corruption and an all-res
    desecration, D309.1). The save keeps only their total, so every legal split is found and the most even
    one comes first (each roll as far toward its perfect end as the others); a second one, if any, marks
    the reading as split."""
    order = sorted(g, key=lambda p: len(tables[p.key][1]))
    *head, last = order
    size = 1
    for p in head:
        size *= len(tables[p.key][1])
    if size > MAX_PAIRS:
        return []
    ks = sorted(keys, key=repr)
    want = tuple(rest.get(k, 0) for k in ks)
    by_total: dict = {}
    for v, c in tables[last.key][1].items():
        by_total.setdefault(tuple(c.get(k, 0) for k in ks), []).append(v)
    found = []
    for vals in itertools.product(*(list(tables[p.key][1].items()) for p in head)):
        need = list(want)
        for _, c in vals:
            for i, k in enumerate(ks):
                need[i] -= c.get(k, 0)
        for v in by_total.get(tuple(need), ()):
            found.append({**{p.key: x for p, (x, _) in zip(head, vals)}, last.key: v})
            if len(found) > MAX_SPLITS:
                break
        if len(found) > MAX_SPLITS:
            break

    def toward_perfect(p, v) -> float:
        worse = p.lo if p.perfect == p.hi else p.hi
        return 0.0 if p.perfect == worse else (v - worse) / (p.perfect - worse)

    def unevenness(s: dict) -> tuple:
        f = [toward_perfect(p, s[p.key]) for p in g]
        mean = sum(f) / len(f)
        return (round(sum((x - mean) ** 2 for x in f), 9), [s[p.key] for p in g])

    found.sort(key=unevenness)
    return found[:2]


@dataclass
class Reading:
    source: Source
    rolls: list
    unknown: int


def read_rolls(t: Tables, dec: Decoded) -> Reading:
    """The item's rolls, from the reading of its sources that explains the most: the lowest score of
    _solve_list, then the fewest stats left without a source, then the first one."""
    bdef = t.item(dec.code)
    weapon = t.is_type(dec.code, "weap")
    throw = _throw(dec, t)
    lists = {"main": stat_dict(dec.main)}
    for k, lst in enumerate(dec.bonus):
        lists[f"bonus{k}"] = stat_dict(lst)
    if dec.rw is not None:
        lists["rw"] = stat_dict(dec.rw)
    # the item's state, not what a recipe or an affix gave it: never counted as left over
    markers = {
        sd.id for n in ("corrupted", "desecrated", "mirrored") if (sd := t.stat(n))
    }
    best, best_left = None, 0
    for src in sources(t, dec, lists["main"]):
        if src.refused:
            best = best or Reading(src, [], 0)
            continue
        rolls, unknown, unexplained = [], 0, 0
        for lname, have in lists.items():
            left: set = set()
            r, u = _solve_list(
                t,
                src.lists.get(lname, []),
                have,
                bdef,
                weapon,
                dec.ilvl,
                lname,
                src.unknown if lname == "main" else "",
                throw,
                left,
            )
            rolls += r
            unknown += u
            unexplained += sum(1 for sid, _ in left if sid not in markers)
        cand = Reading(src, rolls, unknown)
        if (
            best is None
            or best.source.refused
            or (unknown, unexplained) < (best.unknown, best_left)
        ):
            best, best_left = cand, unexplained
        if unknown == 0 and unexplained == 0:
            break
    if best is None:
        best = Reading(Source({}), [], 0)
    for r in best.rolls:
        # a superior bonus or automagic affix whose stats are not in the item's own list at all: the game
        # saves them there, so it is an older season's bonus (other stats) or the item was made elsewhere
        # (an armory import that could not split them off a runeword's list); setting it could add the
        # bonus a second time
        if (
            r.list == "main"
            and r.outside
            and not r.old
            and r.key.startswith(("q", "am"))
        ):
            r.outside = False
            r.why = (
                "its stats are not in the item's own list (an older season's bonus, or an item made "
                "elsewhere); not changed"
            )
    _bound_rolls(t, best.rolls, dec, lists, throw)
    main_props = best.source.lists.get("main", [])
    upgraded = fg.upgraded_from(t, dec.quality, dec.unique_id, dec.set_id, dec.code)
    if upgraded:
        # an upgrade applied no property again: only a later corruption or desecration raised its defense
        main_props = [p for p in main_props if p.key.startswith(("x", "d"))]
    bumps = fg.defense_bumps(t, dec.code, main_props)
    # each of these properties sets the base defense above maxac. The item's own may not have raised its saved
    # defense before a corruption did, so it can be fewer than `bumps` above
    fixed_def = (
        dec.defense is not None
        and bumps
        and bdef.maxac < _base_defense(dec) <= bdef.maxac + bumps
    )
    if (
        upgraded
        and dec.defense is not None
        and bdef
        and _base_defense(dec) > max(bdef.minac, bdef.maxac)
    ):
        fixed_def = True  # the cube mapped an enhanced-defense armour above the new range: no roll (D595.1)
    if dec.defense is not None and bdef and bdef.minac != bdef.maxac and not fixed_def:
        # (an armour whose enhanced defense set its base defense, as the game does, has no defense roll)
        dp = _Def(bdef)
        base = _base_defense(dec)
        r = Roll("def", "base", dp, "defense", base)
        r.outside = not dp.lo <= base <= dp.hi
        best.rolls.append(r)
    return best


def _base_defense(dec: Decoded) -> int:
    """Base defense before ethereal (the save holds floor(base * 5 / 4) for an ethereal item in PD2)."""
    if dec.flags >> FLAG_ETHEREAL & 1:
        return defense_before_ethereal(dec.defense)
    return dec.defense


def roll_view(t: Tables, rolls: list, dec: Decoded, level: int | None) -> list[dict]:
    bdef = t.item(dec.code)
    weapon = t.is_type(dec.code, "weap")
    out = []
    for r in rolls:
        e = {
            "key": r.key,
            "list": r.list,
            "source": r.source,
            "property": r.prop.code,
            "min": r.lo,
            "max": r.hi,
            "value": r.value,
            "perfect_value": r.perfect,
            "editable": r.editable,
        }
        if r.choice:
            e["choice"] = True
            e["note"] = (
                "this roll picks "
                + (
                    "a skill"
                    if any(f in (12, 25) for f, _, _ in r.prop.funcs)
                    else "a class"
                )
                + "; no value is better than another"
            )
            e.pop("perfect_value")
        else:
            e["below_best"] = below_best(r)
        if r.outside:
            e["outside"] = True
            e["note"] = (
                f"saved {'as ' + str(r.value) if r.value is not None else 'with a value'} outside its "
                f"range {r.lo}-{r.hi} (an older season's roll, or an edited item); it can be set to "
                "any value in range"
            )
        elif r.value is not None and not r.choice:
            e["perfect"] = r.value == e["perfect_value"]
            span = r.hi - r.lo
            best = e["perfect_value"]
            e["percent"] = (
                100 if span == 0 else round(100 * (span - abs(best - r.value)) / span)
            )
        if r.list == "durability":
            e["line"] = f"Durability {r.value} of {dec.maxdur} (the cube's roll)"
        elif r.list == "defense":
            shown = r.value if r.value is not None else _base_defense(dec)
            eth = bool(dec.flags >> FLAG_ETHEREAL & 1)
            e["line"] = f"Defense {ethereal_defense(shown) if eth else shown}" + (
                " (ethereal x5/4)" if eth else ""
            )
        else:
            c = (
                r.old
                if r.outside or r.value is None
                else _contrib(
                    t, r.prop, bdef, weapon, r.value, dec.ilvl, _throw(dec, t)
                )
            )
            lines = tooltip.stat_lines(
                t,
                [
                    {
                        "id": k[0],
                        "stat": t.stat(k[0]).name,
                        "value": x,
                        "param": k[1] if t.stat(k[0]).param_bits else None,
                    }
                    for k, x in c.items()
                ],
                level,
            )
            e["line"] = "; ".join(lines) or r.prop.code
        if r.why:
            e["why"] = r.why
        if r.shares:
            e["shares"] = list(r.shares)
        if r.split:
            e["note"] = (
                "the save keeps only the total of this roll and "
                + (
                    "the other roll"
                    if len(r.shares) == 1
                    else f"the other {len(r.shares)} rolls"
                )
                + " on the same stat; this is one legal split, and each can be set in its own range"
            )
        if not r.editable and not r.why:
            e["why"] = "its value cannot be told"
        out.append(e)
    return out


# ---------------------------------------------------------------------------------- legality


def _effective_maxdur(t: Tables, dec: Decoded) -> int:
    """STATLIST_GetMaxDurabilityFromUnit: the saved max plus the item's flat maxdurability stats plus
    op 13 item_maxdurability_percent of the saved max (D2MOO D2StatList.cpp); 0 if the item has none."""
    if not dec.maxdur:
        return 0
    lists = [dec.main] + dec.bonus + ([dec.rw] if dec.rw is not None else [])
    flat = pct = 0
    for lst in lists:
        for (sid, _p), v in stat_dict(lst).items():
            name = t.stat(sid).name
            if name == "maxdurability":
                flat += v
            elif name == "item_maxdurability_percent":
                pct += v
    bits = _widths(t, STAT_DURABILITY, dec.cols)[0]
    return max(1, min(dec.maxdur + flat + dec.maxdur * pct // 100, (1 << bits) - 1))


def _always_ethereal(t: Tables, src: Source, *, ignore_rw: bool = False) -> bool:
    return any(
        any(f == 23 for f, _, _ in p.funcs)
        for name, lst in src.lists.items()
        if not (ignore_rw and name == "rw")
        for p in lst
    )


def _total_max_stack(t: Tables, dec: Decoded) -> int:
    """ITEMS_GetTotalMaxStack: maxstack plus item_extra_stack, at most 511."""
    d = t.item(dec.code)
    extra = sum(
        v
        for (sid, _), v in stat_dict(dec.main).items()
        if t.stat(sid).name == "item_extra_stack"
    )
    return min(MAX_STACK, max(0, d.maxstack + extra))


def _charged(t: Tables, dec: Decoded) -> list:
    sd = t.stat("item_charged_skill")
    return [
        m
        for lst in [dec.main] + dec.bonus + ([dec.rw] if dec.rw is not None else [])
        for rec in lst
        for m in rec.members
        if sd and m[0] == sd.id
    ]


def personalize_why(t: Tables, dec: Decoded) -> str | None:
    """ITEMS_IsPersonalizable (D2MOO D2Common Items.cpp), except that a personalized item may be renamed:
    not gold, quivers or body parts, not no-sell or broken, not a compact item, and the base nameable."""
    d = t.item(dec.code)
    if d.type.strip() in ("gold", "bowq", "xboq", "play"):
        return "this kind of item cannot be personalized"
    if dec.flags >> FLAG_NOSELL & 1 or dec.flags >> FLAG_BROKEN & 1:
        return "a broken or no-sell item cannot be personalized"
    if not d.nameable:
        return "the base is not nameable (Armor/Weapons/Misc 'nameable')"
    return None


def ethereal_why(
    t: Tables, dec: Decoded, src: Source, want: bool, *, clear_rw: bool = False
) -> str | None:
    """Why ethereal cannot be turned on (`want`) or off, or None. Set items may be ethereal: PD2 removes the stock
    quality-5 skip of the ethereal roll (D2Game 6FC2EBF7, brain ethereal-roll-set-items-and-plus-25-percent,
    D583.1), so the base and cube upgrade path decide, as in the forge (set rings and amulets have no durability)."""
    if dec.quality == 1:
        return "inferior items are never ethereal"
    if want:
        if not fg.can_be_ethereal_at_quality(
            t,
            dec.code,
            dec.quality,
            dec.unique_id,
            dec.set_id,
            runeword=dec.runeword_id >= 0,
        ):
            return "only weapons and armour with durability can be ethereal"
    else:
        if not fg.gear(t, dec.code):
            return "only weapons and armour with durability can be ethereal"
        if _always_ethereal(t, src, ignore_rw=clear_rw):
            return "this item is always ethereal (its own ethereal property)"
    return None


# ---------------------------------------------------------------------------------- planning


def _keys_arg(v, known: list, what: str) -> list:
    if v is True:
        return list(known)
    if v in (None, False):
        return []
    if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
        raise EditError(f"{what} is true or a list of roll keys")
    bad = [x for x in v if x not in known]
    if bad:
        raise EditError(f"{what}: no editable roll {', '.join(bad)}")
    return list(v)


@dataclass
class Plan:
    dec: Decoded  # the changed fields (decode of the original, then changed)
    children: list  # the new socketed items
    removed: list  # fillers taken out
    taken: list  # keys of stored items that went into a socket
    changes: dict  # normalised changes: replaying them gives the same item
    rolls: list  # roll views after the change
    notes: list
    options: dict
    unstacked: dict = field(
        default_factory=dict
    )  # {stack key: items taken off it} (fillers by key)


def stack_of(t: Tables, s: Item) -> tuple[str | None, int]:
    """(the code of the one a stored item gives per filler, how many it gives) when `s` is a stack of gems or
    runes, else (None, 0). A stack: a normal-quality gem or rune holding 2 or more (all of them can go: the
    last one is itself a socket item), or an old rune or gem stack item (ItemTypes runs, gsm; PD2 maps it to
    its code's first three letters, 1037F100) holding 2 or more, which gives all but its last one."""
    code = s.code.strip()
    if s.children or not t.item(code) or not t.item(code).stackable:
        return None, 0
    try:
        d = decode(s, t)
    except Exception:
        return None, 0
    if not (d.flags >> FLAG_IDENTIFIED & 1):
        return None, 0
    q = d.quantity or 0
    if (
        d.quality != 2 or q < 2
    ):  # quality 2 = normal (PD2's unstack splits normal quality only)
        return None, 0
    if code in t.gems:
        return code, q
    if (
        (t.is_type(code, "runs") or t.is_type(code, "gsm"))
        and code.endswith("s")
        and code[:3] in t.gems
    ):
        return code[:3], q - 1
    return None, 0


def plan(
    t: Tables,
    it: Item,
    changes: dict | None,
    level: int | None = None,
    stored: dict | None = None,
    rnd: random.Random | None = None,
    view: bool = True,
    reading: Reading | None = None,
) -> Plan:
    """Check `changes` against the item and the tables and work out the edited item.
    stored: {key: Item} of the owner's stored items a {"key": ...} filler may take.
    view=False: the edited item and its normalised changes only, the same checks made; the Plan's `rolls` and
    `options` (what forms and the chat show) are left empty (the min-max planner's candidates, D894.2).
    reading: read_rolls of `it`, when the caller kept it (it is read, never changed, here; D894.2)."""
    changes = dict(changes or {})
    bad = set(changes) - set(CHANGE_KEYS)
    if bad:
        raise EditError(f"unknown change(s): {', '.join(sorted(bad))}")
    rnd = rnd or random.Random(
        random.getrandbits(64)
    )  # from the module's generator: a seeded run repeats
    dec = decode(it, t)
    had_maxdur = bool(dec.maxdur)  # before an upgrade to a base without durability
    orig_code = dec.code
    orig_bdef = bdef = t.item(dec.code)
    weapon = t.is_type(dec.code, "weap")
    throw = _throw(dec, t)  # new props follow the item's saved style too
    reading = reading if reading is not None else read_rolls(t, dec)
    src = reading.source
    editable = [r for r in reading.rolls if r.editable]
    keys = [r.key for r in editable]
    norm: dict = {}
    notes: list = []
    if src.refused:
        notes.append(f"rolls cannot be changed: {src.refused}")

    # ---- clear an existing runeword's sockets in place (Hel + Scroll of Town Portal)
    was_runeword = dec.runeword_id >= 0
    clear_rw = False
    if changes.get("clear_runeword") is not None:
        if changes["clear_runeword"] is not True:
            raise EditError("clear_runeword is true")
        if not was_runeword:
            raise EditError("this item is not a runeword")
        if "sockets" in changes or "fillers" in changes:
            raise EditError("clear the runeword first, then change its sockets")
        clear_rw = True
        editable = [r for r in editable if r.list != "rw"]
        keys = [r.key for r in editable]
        dec.flags &= ~(1 << FLAG_RUNEWORD)
        dec.runeword_id = -1
        dec.runes = ()
        dec.rw = None
        if dec.maxdur and dec.dur is not None:
            dec.dur = min(dec.dur, _effective_maxdur(t, dec))
        norm["clear_runeword"] = True

    # ---- ethereal (before upgrade / corrupt so base upgrades see the toggled defense and durability)
    eth_now = bool(dec.flags >> FLAG_ETHEREAL & 1)
    if "ethereal" in changes:
        want = changes["ethereal"]
        if not isinstance(want, bool):
            raise EditError("ethereal is true or false")
        if want != eth_now:
            why = ethereal_why(t, dec, src, want, clear_rw=clear_rw)
            if why:
                raise EditError(why)
            base = _base_defense(dec) if dec.defense is not None else None
            dec.flags ^= 1 << FLAG_ETHEREAL
            if base is not None:
                dec.defense = ethereal_defense(base) if want else base
            mx = base_max_durability(bdef, want)
            if dec.dur_at is not None and mx and dec.maxdur:
                dec.maxdur = mx  # the base's full max either way in PD2 (D296.1)
                dec.dur = _effective_maxdur(t, dec)
                if dec.dur:
                    dec.flags &= ~(1 << FLAG_BROKEN)
            norm["ethereal"] = want
            eth_now = want

    # ---- validate roll-argument types up front
    given = changes.get("rolls")
    if given is None:
        given = {}
    elif not isinstance(given, dict):
        raise EditError("rolls is an object {roll key: value}")
    else:
        given = dict(given)
    pf = changes.get("perfect")
    if not (
        pf is None
        or isinstance(pf, bool)
        or (isinstance(pf, list) and all(isinstance(x, str) for x in pf))
    ):
        raise EditError("perfect is true or a list of roll keys")
    rr = changes.get("reroll")
    if not (
        rr is None
        or isinstance(rr, bool)
        or (isinstance(rr, list) and all(isinstance(x, str) for x in rr))
    ):
        raise EditError("reroll is true or a list of roll keys")

    probe = corruption_probe(t, dec)
    upgrades = (
        fg.upgrade_view(t, probe)
        if view and dec.quality in (5, 7) and dec.runeword_id < 0
        else []
    )

    # ---- upgrade target (resolved early so existing-roll edits and upgrade mods precede corrupt / desecrate)
    up = changes.get("upgrade")
    up_steps: list = []
    new_bdef = None
    if up is not None:
        if not isinstance(up, str) or not up.strip():
            raise EditError(
                "upgrade is the base code to upgrade to (see options.upgrades)"
            )
        if dec.quality not in (5, 7):
            raise EditError(
                "only unique and set items are upgraded here (the cube's upgrade recipes)"
            )
        try:
            up_steps = fg.upgrade_steps(t, probe, up.strip())
        except fg.ForgeError as e:
            raise EditError(str(e)) from None
        new_bdef = t.item(up_steps[-1]["to"])
        probe = dict(probe, code=up_steps[-1]["to"])
        editable = [
            r for r in editable if r.key != "def"
        ]  # the old base's defense roll is gone
        keys = [r.key for r in editable]

    # ---- existing stat-list rolls (before upgrade mods, corrupt and desecrate see stats_now)
    up_props = [p for st in up_steps for p in st["props"]]
    up_roll_keys = {p.key for p in up_props if p.rolls()}
    editable_stats = [r for r in editable if r.list != "defense"]
    by_key = {r.key: r for r in editable_stats}
    if isinstance(pf, list):
        for r in editable_stats:
            if r.key in pf and r.key not in up_roll_keys and r.choice:
                raise EditError(
                    f"roll {r.key} picks a skill or class; it has no perfect value"
                )
    stat_lists = {
        "main": dec.main,
        **{f"bonus{k}": b for k, b in enumerate(dec.bonus)},
    }
    if dec.rw is not None:
        stat_lists["rw"] = dec.rw
    cur_stats = {lname: stat_dict(recs) for lname, recs in stat_lists.items()}
    cur_old = {r.key: dict(r.old) for r in editable_stats}

    def _held_for(r: Roll) -> dict:
        held = dict(cur_stats[r.list])
        for sk, sv in cur_old[r.key].items():
            held[sk] = held.get(sk, 0) - sv
        return held

    def _set_stat_roll(r: Roll, v: int) -> None:
        c = _contrib(t, r.prop, orig_bdef, weapon, v, dec.ilvl, throw)
        st = cur_stats[r.list]
        for sk, sv in cur_old[r.key].items():
            st[sk] = st.get(sk, 0) - sv
        for sk, sv in c.items():
            st[sk] = st.get(sk, 0) + sv
        cur_old[r.key] = c

    new_vals = {r.key: r.value for r in editable_stats}
    asked: set = set()
    parsed_given: list[tuple[Roll, int]] = []
    for r in editable_stats:
        if r.key not in given or r.key in up_roll_keys:
            continue
        parsed_given.append((r, fg._int_arg(given[r.key], f"roll {r.key}")))
    for r, v in parsed_given:
        if not r.choice and r.prop.lo <= v <= r.prop.hi:
            _set_stat_roll(r, v)
    for r, v in parsed_given:
        if r.choice:
            if not r.lo <= v <= r.hi:
                raise EditError(
                    f"roll {r.key} ({r.prop.code}): {v} is outside its range {r.lo}-{r.hi}"
                )
            _set_stat_roll(r, v)
        else:
            bounds = _roll_bounds(
                t, r.prop, _held_for(r), orig_code, dec.ilvl, dec.cols, throw
            )
            if bounds is None:
                raise EditError(
                    f"roll {r.key} ({r.prop.code}): no value in its range fits this item's save format"
                )
            lo, hi = bounds
            if not lo <= v <= hi:
                raise EditError(
                    f"roll {r.key} ({r.prop.code}): {v} is outside its range {lo}-{hi}"
                )
        new_vals[r.key] = v
        asked.add(r.key)
    given_stat_keys = {r.key for r, _ in parsed_given}
    rerolled: set = set()
    for r in editable_stats:
        if r.key in given_stat_keys:
            continue
        if not (
            rr is True
            or (isinstance(rr, list) and r.key in rr and r.key not in up_roll_keys)
        ):
            continue
        if r.choice:
            lo, hi = r.lo, r.hi
        else:
            bounds = _roll_bounds(
                t, r.prop, _held_for(r), orig_code, dec.ilvl, dec.cols, throw
            )
            if bounds is None:
                if rr is True:
                    continue
                raise EditError(
                    f"roll {r.key} ({r.prop.code}): no value in its range fits this item's save format"
                )
            lo, hi = bounds
        v = rnd.randint(lo, hi)
        new_vals[r.key] = v
        asked.add(r.key)
        rerolled.add(r.key)
        if r.shares:
            _set_stat_roll(r, v)
    for r in editable_stats:
        if r.key in given_stat_keys or r.key in rerolled or r.choice:
            continue
        if not (
            pf is True
            or (isinstance(pf, list) and r.key in pf and r.key not in up_roll_keys)
        ):
            continue
        bounds = _roll_bounds(
            t, r.prop, _held_for(r), orig_code, dec.ilvl, dec.cols, throw
        )
        if bounds is None:
            if pf is True:
                continue
            raise EditError(
                f"roll {r.key} ({r.prop.code}): no value in its range fits this item's save format"
            )
        lo, hi = bounds
        best = min(hi, max(lo, r.prop.perfect))
        if pf is True:
            live_below = (
                (r.value is not None and r.value != best)
                if not r.outside
                else (
                    r.value is not None
                    and lo != hi
                    and (
                        (best == hi and r.value < best)
                        or (best == lo and r.value > best)
                    )
                )
            )
            if not live_below:
                continue
        new_vals[r.key] = best
        asked.add(r.key)
        if r.shares:
            _set_stat_roll(r, best)
    changed = {
        k: new_vals[k]
        for k in sorted(asked)
        if new_vals[k] != by_key[k].value or by_key[k].outside
    }
    for lname, recs in stat_lists.items():
        delta: dict = {}
        for r in editable_stats:
            if r.list != lname or r.key not in changed:
                continue
            for sk, sv in r.old.items():
                delta[sk] = delta.get(sk, 0) - sv
            for sk, sv in _contrib(
                t, r.prop, orig_bdef, weapon, changed[r.key], dec.ilvl, throw
            ).items():
                delta[sk] = delta.get(sk, 0) + sv
        if not any(delta.values()):
            continue
        have = stat_dict(recs)
        for sk, sv in delta.items():
            have[sk] = have.get(sk, 0) + sv
        new = set_stats(t, recs, have, dec.cols)
        if lname == "main":
            dec.main = new
        elif lname == "rw":
            dec.rw = new
        else:
            dec.bonus[int(lname[5:])] = new
    if (
        dec.maxdur
        and dec.dur is not None
        and any(
            f == 13
            for r in editable_stats
            if r.key in changed
            for f, _, _ in getattr(r.prop, "funcs", ())
        )
    ):
        dec.dur = _effective_maxdur(
            t, dec
        )  # a durability percent sets the durability to the new max
        if dec.dur:
            dec.flags &= ~(1 << FLAG_BROKEN)  # durability left: no longer broken

    # ---- upgrade mods, then corrupt / desecrate in place (D288.3)
    stats_now = stat_dict(dec.main)
    corrupted_now, desecrated_now = (
        _has(t, stats_now, "corrupted"),
        _has(t, stats_now, "desecrated"),
    )
    new_props: list = []
    new_rolls: dict = {}
    if up_props:
        up_bdef = t.item(probe["code"])
        up_held = dict(stats_now)
        uadd: dict = {}
        for p in up_props:
            if p.rolls():
                is_choice = any(f in (12, 25, 36) for f, _, _ in p.funcs)
                if isinstance(pf, list) and p.key in pf and is_choice:
                    raise EditError(
                        f"roll {p.key} picks a skill or class; it has no perfect value"
                    )
                if is_choice:
                    lo, hi = p.lo, p.hi
                else:
                    bounds = _roll_bounds(
                        t, p, up_held, probe["code"], dec.ilvl, dec.cols, throw
                    )
                    if bounds is None:
                        c = _contrib(t, p, up_bdef, weapon, p.perfect, dec.ilvl, throw)
                        why = fg.outcome_block(t, up_held, (c, c), dec.cols)
                        raise EditError(
                            f"that upgrade cannot be applied: {why or "what it adds on top of what the item has is more than an item's save can hold"}"
                        )
                    lo, hi = bounds
                v = min(hi, max(lo, p.perfect))
                if rr is True or (isinstance(rr, list) and p.key in rr):
                    v = rnd.randint(lo, hi)
                if p.key in given:
                    v = fg._int_arg(given[p.key], f"roll {p.key}")
                    if not lo <= v <= hi:
                        raise EditError(
                            f"roll {p.key} ({p.code}): {v} is outside its range {lo}-{hi}"
                        )
                new_rolls[p.key] = v
            c = _contrib(t, p, up_bdef, weapon, new_rolls.get(p.key), dec.ilvl, throw)
            uadd = fg._stat_dict_merge(uadd, c)
            up_held = fg._stat_dict_merge(up_held, c)
        if not fg._adds_fit(t, stats_now, uadd, dec.cols):
            why = fg.outcome_block(t, stats_now, (uadd, uadd), dec.cols)
            raise EditError(
                f"that upgrade cannot be applied: {why or "what it adds on top of what the item has is more than an item's save can hold"}"
            )
        new_props.extend(up_props)
        stats_now = fg._stat_dict_merge(stats_now, uadd)

    # a candidate's plan (no view) only looks its outcome up, so it reads the kept list, not a copy (D976.7)
    corr_outs = (
        []
        if corrupted_now or (not view and changes.get("corrupt") is None)
        else fg.corruption_outcomes(t, probe)
        if view
        else fg.kept_corruption_outcomes(t, probe)
    )

    def fits(o: dict, stats: dict) -> dict:  # blocked, or its rolls cut to what fits
        return fg.fit_outcome(t, o, stats, probe["code"], dec.ilvl, dec.cols, throw)

    if view:
        corr_outs = [fits(o, stats_now) for o in corr_outs]

    def add_props(props: list, hit: dict | None = None, what: str = "") -> None:
        """Add properties to the item with their rolls: asked, rolled again, or the best. `hit`: the picked
        outcome they are of (from `fits`), whose rolls stop at what the item's save holds."""
        shown = {r["key"]: r for r in (hit or {}).get("rolls") or []}
        picked: dict = {}
        for p in props:
            if not p.rolls():
                continue
            if (
                isinstance(pf, list)
                and p.key in pf
                and any(f in (12, 25, 36) for f, _, _ in p.funcs)
            ):
                raise EditError(
                    f"roll {p.key} picks a skill or class; it has no perfect value"
                )
            if rr is True or (isinstance(rr, list) and p.key in rr):
                r = shown.get(p.key) or {"min": p.lo, "max": p.hi}
                picked[p.key] = rnd.randint(r["min"], r["max"])
            if p.key in given:
                v = fg._int_arg(given[p.key], f"roll {p.key}")
                if not p.lo <= v <= p.hi:
                    raise EditError(
                        f"roll {p.key} ({p.code}): {v} is outside its range {p.lo}-{p.hi}"
                    )
                picked[p.key] = v
        if hit is not None:
            try:
                auto, said = fg.fit_rolls(
                    t, hit, props, picked, what, probe["code"], dec.ilvl, throw
                )
            except fg.ForgeError as e:
                raise EditError(str(e)) from None
            picked.update(auto)
            notes.extend(said)
        new_props.extend(props)
        new_rolls.update(
            {p.key: picked.get(p.key, p.perfect) for p in props if p.rolls()}
        )

    stats_then = stats_now  # the item's stats with the picked corruption's
    cid, did = changes.get("corrupt"), changes.get("desecrate")
    if cid is not None:
        cid = fg._int_arg(cid, "corrupt")
        if corrupted_now:
            raise EditError("the item is already corrupted (an item is corrupted once)")
        hit = next((o for o in corr_outs if o["id"] == cid), None)
        if hit is None:
            raise EditError(
                "that corruption outcome is not one this item can get (see options.corruptions)"
                if corr_outs
                else "no corruption outcome takes this item (CubeMain.txt)"
            )
        if not view:
            hit = fits(hit, stats_now)
        if not hit["forgeable"]:
            if hit.get("blocked"):
                raise EditError(f"that corruption cannot be added: {hit['result']}")
            raise EditError(
                f"that corruption outcome is not made here: {hit.get('result')}"
            )
        cprops = [
            p
            for p in fg._cube_props(t, fg._cube(t)[cid], "x", "corruption")
            if p.code != "corruptnum"
        ]
        add_props(cprops, hit, "corruption")
        cadd: dict = {}
        for p in cprops:
            p.stats(
                t,
                t.item(probe["code"]),
                weapon,
                new_rolls.get(p.key),
                dec.ilvl,
                cadd,
                {},
                throw,
            )
        stats_then = fg._stat_dict_merge(stats_now, cadd)
    des_why = fg.desecration_why(
        t,
        {
            "code": probe["code"],
            "corrupted": corrupted_now or cid is not None,
            "desecrated": desecrated_now,
            "mirrored": _has(t, stats_now, "mirrored"),
        },
    )
    if did is not None:
        did = fg._int_arg(did, "desecrate")
        if des_why:
            raise EditError(des_why)
        dprops = fg.desecration_props(t, did)
        hit = next(o for o in fg.desecration_outcomes(t, probe) if o["id"] == did)
        hit = fits(hit, stats_then)
        if hit.get("blocked"):
            raise EditError(f"that desecration cannot be added: {hit['result']}")
        add_props(dprops, hit, "desecration")
    eff_code = up_steps[-1]["to"] if up_steps else dec.code
    # an enhanced-defense property the edit adds sets the base defense to max(defense + 1, maxac + 1)
    # (sub_6FD92CF0, see forge.defense_bumps): every roll in the base's range ends the same, so none is kept
    def_bumped = bool(
        dec.defense is not None and fg.defense_bumps(t, eff_code, new_props)
    )
    new_keys = [p.key for p in new_props if p.rolls()]
    up_def = None
    if (
        up_steps and dec.defense is not None
    ):  # the defense keeps its place in the new base's range (D524.1)
        dp = _Def(new_bdef)
        up_def = fg.upgrade_defense(t, up_steps, dec.defense, eth_now)  # D633.1
        has_up_def_roll = dp.lo != dp.hi and up_def <= dp.hi
        if not has_up_def_roll:
            if "def" in given:
                raise EditError("no roll def on this item (see the rolls list)")
        elif def_bumped:
            # the enhanced defense fixes the new base's defense: a roll asked for is checked, not kept
            # (above the new range, D595.1, the cube's mapped defense is what the bump raises)
            if "def" in given:
                v = fg._int_arg(given["def"], "roll def")
                if not dp.lo <= v <= dp.hi:
                    raise EditError(
                        f"roll def (defense): {v} is outside the new base's range {dp.lo}-{dp.hi}"
                    )
            new_keys.append("def")
        else:
            if pf is True or (isinstance(pf, list) and "def" in pf):
                up_def = dp.perfect  # perfect reaches the new base's defense roll; above its range is no roll (D595.1)
            if rr is True or (isinstance(rr, list) and "def" in rr):
                up_def = rnd.randint(dp.lo, dp.hi)
            if "def" in given:
                up_def = fg._int_arg(given["def"], "roll def")
                if not dp.lo <= up_def <= dp.hi:
                    raise EditError(
                        f"roll def (defense): {up_def} is outside the new base's range {dp.lo}-{dp.hi}"
                    )
            new_keys.append("def")
    elif not up_steps:
        def_roll = next((r for r in editable if r.key == "def"), None)
        if def_roll is not None:
            def_val = def_roll.value
            def_asked = False
            if (
                pf is True or (isinstance(pf, list) and "def" in pf)
            ) and not def_bumped:
                if pf is not True or below_best(def_roll):
                    def_val = def_roll.perfect
                    def_asked = True
            if (
                rr is True or (isinstance(rr, list) and "def" in rr)
            ) and not def_bumped:
                def_val = rnd.randint(def_roll.lo, def_roll.hi)
                def_asked = True
            if "def" in given:
                v = fg._int_arg(given["def"], "roll def")
                if not def_roll.lo <= v <= def_roll.hi:
                    raise EditError(
                        f"roll def (defense): {v} is outside its range {def_roll.lo}-{def_roll.hi}"
                    )
                if not def_bumped:
                    def_val = v
                    def_asked = True
            if def_asked and (def_val != def_roll.value or def_roll.outside):
                changed["def"] = def_val
                dec.defense = ethereal_defense(def_val) if eth_now else def_val
    up_dur = None
    if (
        up_steps and dec.dur_at is not None
    ):  # the cube's durability roll on the new base, its top (D762.1)
        dr = fg.upgrade_durability(base_max_durability(new_bdef, eth_now))
        if dr:
            up_dur = dr[1]
            if rr is True or (isinstance(rr, list) and "dur" in rr):
                up_dur = rnd.randint(*dr)
            if "dur" in given:
                up_dur = fg._int_arg(given["dur"], "roll dur")
                if not dr[0] <= up_dur <= dr[1]:
                    raise EditError(
                        f"roll dur (durability): {up_dur} is outside the cube's range {dr[0]}-{dr[1]}"
                    )
            new_keys.append("dur")

    # ---- identify
    if changes.get("identify") is not None:
        if changes["identify"] is not True:
            raise EditError("identify is true (an item is not unidentified again)")
        if not dec.flags >> FLAG_IDENTIFIED & 1:
            if dec.unid_at and dec.unid_at[1] - dec.unid_at[0] > 4:
                # values the game keeps for this unidentified set/unique; what it does with them when it
                # identifies the item is not known, so it does that itself (D444.1)
                raise EditError(
                    "identify this item in the game (Cain or a scroll): it holds values the game "
                    "uses when it identifies it"
                )
            dec.flags |= 1 << FLAG_IDENTIFIED
            norm["identify"] = True

    # ---- sockets, fillers and in-place runeword formation
    mxs = fg.max_sockets(t, eff_code, dec.ilvl)
    # an un-upgraded item that already has more sockets than its item level allows (a low-ilvl base an older
    # build or another tool made) keeps them and their runewords; a corruption still rolls by the game's cap
    eff_mxs = max(mxs, dec.sockets) if not up_steps else mxs
    cor_sockets = None
    if new_props:
        st_sock: dict = {}
        for p in new_props:
            if any(f == 14 for f, _, _ in p.funcs):
                p.stats(
                    t,
                    new_bdef or bdef,
                    weapon,
                    new_rolls.get(p.key),
                    dec.ilvl,
                    {},
                    st_sock,
                    throw,
                )
        if "sockets" in st_sock:
            if "sockets" in changes:
                raise EditError(
                    "this corruption sets the sockets itself; leave sockets out"
                )
            cor_sockets = min(max(st_sock["sockets"], 1), mxs) if mxs else 0
            dec.sockets = cor_sockets
    kids = [] if clear_rw else list(it.children)
    removed: list = []
    taken: list = []
    unstacked: dict = {}
    if "sockets" in changes or "fillers" in changes:
        if dec.runeword_id >= 0:
            raise EditError(
                "a runeword's sockets and runes make the runeword; they are not changed"
            )
    if "sockets" in changes:
        n = fg._int_arg(changes["sockets"], "sockets")
        if not 0 <= n <= eff_mxs:
            raise EditError(
                f"a {tooltip.clean(t.item_name(eff_code))} of item level {dec.ilvl} can have "
                f"0-{eff_mxs} sockets (asked: {n})"
            )
        if n != dec.sockets:
            norm["sockets"] = n
        dec.sockets = n
    if "fillers" in changes:
        fl = changes["fillers"]
        if not isinstance(fl, list):
            raise EditError("fillers is a list")
        inserting = any(not (isinstance(f, dict) and set(f) == {"from"}) for f in fl)
        if inserting and not (dec.flags >> FLAG_IDENTIFIED & 1):
            raise EditError(
                "the game puts items in sockets only on identified items (identify it too)"
            )
        new_kids, used_from, norm_fl = [], set(), list(fl)
        for i, f in enumerate(fl):
            if isinstance(f, str):
                code = f.strip()
                if code not in t.gems or t.item(code) is None:
                    raise EditError(
                        f"socket filler {code!r} is not a gem or rune of this build"
                    )
                new_kids.append(build_item(t, code, guid=rnd.getrandbits(32)))
            elif isinstance(f, dict) and "quality" in f:
                # a jewel made new from a forge spec, as the forge's own fillers take it (D307.3)
                try:
                    sub = fg.plan(t, f, 1)
                except fg.ForgeError as e:
                    raise EditError(f"socket filler {i + 1}: {e}") from e
                if not t.is_type(sub["spec"]["base"], "jewl"):
                    raise EditError("only gems, runes and jewels go in sockets")
                if sub["spec"].get("sockets"):
                    raise EditError("a jewel in a socket has no sockets")
                norm_fl[i] = sub["spec"]
                new_kids.append(fg._encode(t, sub["fields"], rnd))
            elif isinstance(f, dict) and set(f) == {"from"}:
                j = fg._int_arg(f["from"], "filler from")
                if not 0 <= j < len(kids) or j in used_from:
                    raise EditError(f"the item has no filler {j} to keep")
                used_from.add(j)
                new_kids.append(kids[j])
            elif isinstance(f, dict) and set(f) == {"key"}:
                k = f["key"]
                if (
                    not isinstance(k, str)
                    or not stored
                    or k not in stored
                    or k in taken
                ):
                    raise EditError(
                        f"item {k} is not stored on this owner (list items again)"
                    )
                s = stored[k]
                if not s.compact and not s.flag(FLAG_IDENTIFIED):
                    raise EditError("only identified items go in sockets")
                one, most = stack_of(t, s)
                if one is not None:
                    if unstacked.get(k, 0) >= most:
                        raise EditError(
                            f"the stack of {tooltip.clean(t.item_name(one))} gives at most {most} "
                            f"(it holds {decode(s, t).quantity}"
                            + (
                                "; the game keeps a stack's last one"
                                if most < decode(s, t).quantity
                                else ""
                            )
                            + ")"
                        )
                    unstacked[k] = unstacked.get(k, 0) + 1
                    new_kids.append(
                        build_item(t, one, quantity=1, guid=rnd.getrandbits(32))
                    )
                    continue
                if not (s.code.strip() in t.gems or t.is_type(s.code, "jewl")):
                    raise EditError("only gems, runes and jewels go in sockets")
                if s.children:
                    raise EditError("a socketed item cannot go in a socket")
                taken.append(k)
                new_kids.append(Item(raw=bytearray(s.raw), code=s.code, flags=s.flags))
            else:
                raise EditError(
                    'a filler is a gem/rune code, a jewel spec, {"from": n} or {"key": item key}'
                )
        removed = [c for j, c in enumerate(kids) if j not in used_from]
        if [id(c) for c in new_kids] != [id(c) for c in kids]:
            norm["fillers"] = norm_fl
        kids = new_kids
    if len(kids) > dec.sockets:
        raise EditError(
            f"{len(kids)} socketed items for {dec.sockets} sockets: take fillers out first "
            "(fillers) or keep more sockets"
        )
    if dec.sockets:
        dec.flags |= 1 << FLAG_SOCKETED
    else:
        dec.flags &= ~(1 << FLAG_SOCKETED)
    if "unsocket_to" in changes and changes["unsocket_to"] is not None:
        if not isinstance(changes["unsocket_to"], str):
            raise EditError(
                "unsocket_to is a place (inventory, stash, cube, shared:<tab>)"
            )
        if removed:
            norm["unsocket_to"] = changes["unsocket_to"]
    for i, c in enumerate(kids):
        if c.mode != MODE_SOCKET or c.x != i:
            c = Item(
                raw=bytearray(c.raw), children=c.children, code=c.code, flags=c.flags
            )
            c.set_position(MODE_SOCKET, 0, i, 0, 0)
            kids[i] = c

    rw_row = None
    rw_id = None
    rw_props: list = []
    rw_rolls: dict = {}
    if (
        not was_runeword
        and dec.quality in (1, 2, 3)
        and ("sockets" in norm or "fillers" in norm)
        and dec.sockets > 0
        and len(kids) == dec.sockets
    ):
        have_runes = [c.code.strip() for c in kids]
        for r in t.runes:
            if (
                r.get("complete", "").strip() == "1"
                and fg.runes_of(r) == have_runes
                and fg.runeword_bases_ok(t, r, dec.code)
                and fg._usable_runeword(t, r) is None
            ):
                rw_id = fg.game_runeword_id(t, r, dec.code)
                if rw_id is not None:
                    rw_row = r
                break
    if rw_row is not None:
        rw_name = fg.runeword_label(t, rw_row)
        try:
            rw_props = fg._row_props(
                t, rw_row, ("T1Code", "T1Param", "T1Min", "T1Max"), 7, "r", rw_name
            )
        except fg.ForgeError as e:
            raise EditError(str(e)) from None
        rw_held: dict = {}
        for p in rw_props:
            if not p.rolls():
                rw_held = fg._stat_dict_merge(
                    rw_held, _contrib(t, p, bdef, weapon, None, dec.ilvl, throw)
                )
        for p in rw_props:
            if not p.rolls():
                continue
            is_choice = any(f in (12, 25, 36) for f, _, _ in p.funcs)
            if isinstance(pf, list) and p.key in pf and is_choice:
                raise EditError(
                    f"roll {p.key} picks a skill or class; it has no perfect value"
                )
            if is_choice:
                lo, hi = p.lo, p.hi
            else:
                bounds = _roll_bounds(
                    t, p, rw_held, dec.code, dec.ilvl, dec.cols, throw
                )
                if bounds is None:
                    raise EditError(
                        f"roll {p.key} ({p.code}): no value in its range fits this item's save format"
                    )
                lo, hi = bounds
            v = min(hi, max(lo, p.perfect))
            if rr is True or (isinstance(rr, list) and p.key in rr):
                v = rnd.randint(lo, hi)
            if p.key in given:
                v = fg._int_arg(given[p.key], f"roll {p.key}")
                if not lo <= v <= hi:
                    raise EditError(
                        f"roll {p.key} ({p.code}): {v} is outside its range {lo}-{hi}"
                    )
            rw_rolls[p.key] = v
            rw_held = fg._stat_dict_merge(
                rw_held, _contrib(t, p, bdef, weapon, v, dec.ilvl, throw)
            )
        line = _over_width_line(t, rw_held, dec.cols)
        if line is not None:
            raise EditError(
                f"{rw_name} cannot be made in this item: {line} is more than this item's save format can hold"
            )
        new_keys += [p.key for p in rw_props if p.rolls()]

    def _old_keys(arg):  # perfect / reroll lists may name the new outcome's rolls too
        return [k for k in arg if k not in new_keys] if isinstance(arg, list) else arg

    # ---- validate remaining roll keys
    _keys_arg(_old_keys(pf), keys, "perfect")
    _keys_arg(_old_keys(rr), keys, "reroll")
    for k in given:
        if k in new_keys or k in keys:
            continue
        r = next((x for x in reading.rolls if x.key == k), None)
        if r is None:
            raise EditError(f"no roll {k} on this item (see the rolls list)")
        if clear_rw and r.list == "rw":
            raise EditError(f"roll {k} cannot be changed when clearing the runeword")
        if not r.editable:
            raise EditError(
                f"roll {k} cannot be changed: {r.why or 'its value cannot be told'}"
            )
    if changed:
        norm["rolls"] = {k: changed[k] for k in sorted(changed)}
    added_rolls: list = []
    if up_steps:
        dec.code = up_steps[-1]["to"]
        bdef = new_bdef
        if up_def is not None:
            dec.defense = ethereal_defense(up_def) if eth_now else up_def
            if (
                new_bdef.minac != new_bdef.maxac
                and up_def <= _Def(new_bdef).hi
                and not def_bumped
            ):
                added_rolls.append(
                    Roll("def", "base", _Def(new_bdef), "defense", up_def)
                )
        if (
            dec.dur_at is not None
        ):  # the new base's max durability, the cube's roll below it (D762.1)
            dec.maxdur = base_max_durability(bdef, eth_now)
            dec.dur = up_dur if dec.maxdur else None
            if not dec.maxdur or dec.dur:
                # a fresh durability, or a base without any (nodurability): no longer broken
                dec.flags &= ~(1 << FLAG_BROKEN)
            if up_dur is not None:
                lo, hi = fg.upgrade_durability(dec.maxdur)
                if lo != hi:
                    added_rolls.append(
                        Roll("dur", "base", _Dur(lo, hi), "durability", up_dur)
                    )
        if (
            dec.qty_at is not None
        ):  # what the cube gives a stackable unique or set item (D762.2)
            dec.quantity = fg.upgrade_quantity(t, dec.code)
        norm["upgrade"] = dec.code
        for st in up_steps:
            notes.append(
                f"upgraded {st['from']} -> {st['to']} by cube recipe {st['row']} ("
                + ", ".join(
                    f"{g['qty']} x {g['name']}" if g["qty"] > 1 else g["name"]
                    for g in st["ingredients"]
                )
                + ")"
            )
    if new_props:
        add: dict = {}
        state: dict = {}
        for p in new_props:
            p.stats(t, bdef, weapon, new_rolls.get(p.key), dec.ilvl, add, state, throw)
            if p.rolls():
                added_rolls.append(
                    Roll(
                        p.key,
                        p.source,
                        p,
                        "main",
                        new_rolls[p.key],
                        old=_contrib(
                            t, p, bdef, weapon, new_rolls[p.key], dec.ilvl, throw
                        ),
                    )
                )
        if state.get("ethereal"):
            raise EditError(
                "a corruption that makes the item ethereal is not made here"
            )
        have = stat_dict(dec.main)
        for k, v in add.items():
            have[k] = have.get(k, 0) + v
        dec.main = set_stats(t, dec.main, have, dec.cols)
        bumps = fg.defense_bumps(t, dec.code, new_props)
        if bumps and dec.defense is not None:
            # each enhanced-defense property sets the base defense to max(defense + 1, maxac + 1)
            # (sub_6FD92CF0, see forge.defense_bumps), on the base before ethereal as the forge does
            base = _base_defense(dec)
            for _ in range(bumps):
                base = max(base + 1, bdef.maxac + 1)
            dec.defense = ethereal_defense(base) if eth_now else base
        if (
            dec.maxdur
            and dec.dur is not None
            and any(f == 13 for p in new_props for f, _, _ in p.funcs)
        ):
            dec.dur = _effective_maxdur(t, dec)
            if dec.dur:
                dec.flags &= ~(1 << FLAG_BROKEN)
        if cid is not None:
            norm["corrupt"] = cid
        if did is not None:
            norm["desecrate"] = did
        if new_rolls:
            norm.setdefault("rolls", {}).update(new_rolls)
    if up_dur is not None and "dur" in new_keys:
        dr = fg.upgrade_durability(dec.maxdur)
        if dr and up_dur != dr[1]:  # the top is the default, as the forge's
            norm.setdefault("rolls", {})["dur"] = up_dur
    if (
        up_def is not None
        and new_bdef.minac != new_bdef.maxac
        and up_def <= _Def(new_bdef).hi
        and not def_bumped
    ):
        # (above the new range: an enhanced-defense armour's place mapped by the cube, not a roll, D595.1;
        # an enhanced defense the edit adds fixes it, not a roll either)
        norm.setdefault("rolls", {})["def"] = up_def

    if rw_row is not None:
        rw_add: dict = {}
        rw_state: dict = {}
        for p in rw_props:
            p.stats(
                t, bdef, weapon, rw_rolls.get(p.key), dec.ilvl, rw_add, rw_state, throw
            )
            if p.rolls():
                added_rolls.append(
                    Roll(
                        p.key,
                        p.source,
                        p,
                        "rw",
                        rw_rolls[p.key],
                        old=_contrib(
                            t, p, bdef, weapon, rw_rolls[p.key], dec.ilvl, throw
                        ),
                    )
                )
        dec.rw = set_stats(t, [], rw_add, dec.cols)
        dec.flags |= 1 << FLAG_RUNEWORD
        dec.runeword_id = rw_id
        dec.runes = ()  # the id written is the game's; never the old fillers
        if (
            dec.maxdur
            and dec.dur is not None
            and any(f == 13 for p in rw_props for f, _, _ in p.funcs)
        ):
            dec.dur = _effective_maxdur(t, dec)
            if dec.dur:
                dec.flags &= ~(1 << FLAG_BROKEN)
        if rw_rolls:
            norm.setdefault("rolls", {}).update(rw_rolls)

    # ---- repair, recharge, quantity, personalize
    if changes.get("repair") is not None:
        if changes["repair"] is not True:
            raise EditError("repair is true")
        # an item this edit upgrades to a base without durability (e.g. Phase Blade) has nothing left
        # to repair: the upgrade cleared its durability and broken flag, so the repair is already done
        upgraded_away = bool(up_steps) and had_maxdur and not dec.maxdur
        if not dec.maxdur and not upgraded_away:
            raise EditError("this item has no durability to repair")
        if not dec.flags >> FLAG_IDENTIFIED & 1:
            raise EditError("the game repairs only identified items (identify it too)")
        if eth_now:
            raise EditError(
                "the game never repairs ethereal items (D2MOO ITEMS_IsRepairable)"
            )
        full = _effective_maxdur(t, dec) if dec.maxdur else None
        if dec.maxdur and (dec.dur != full or dec.flags >> FLAG_BROKEN & 1):
            dec.dur = full
            dec.flags &= ~(1 << FLAG_BROKEN)
            norm["repair"] = True
    if changes.get("recharge") is not None:
        if changes["recharge"] is not True:
            raise EditError("recharge is true")
        ch = _charged(t, dec)
        if not ch:
            raise EditError("this item has no charged skills")
        hit = False
        for m in ch:
            mx = m[2] >> 8 & 0xFF
            if m[2] & 0xFF != mx:
                m[2] = (mx << 8) | mx
                hit = True
        if hit:
            norm["recharge"] = True
    if changes.get("quantity") is not None:
        if dec.qty_at is None:
            raise EditError("this item has no quantity")
        mx = _total_max_stack(t, dec)
        v = changes["quantity"]
        v = mx if v == "max" else fg._int_arg(v, "quantity")
        if not 1 <= v <= mx:
            raise EditError(f"quantity must be 1-{mx} for this item")
        if v != dec.quantity:
            dec.quantity = v
            norm["quantity"] = v
    if "personalize" in changes:
        name = changes["personalize"]
        if name is None:
            if dec.name is not None:
                dec.flags &= ~(1 << FLAG_PERSONALIZED)
                dec.name = None
                norm["personalize"] = None
        else:
            from .d2s import validate_name

            if not isinstance(name, str):
                raise EditError("personalize is a character name or null")
            try:
                validate_name(name)
            except ValueError as e:
                raise EditError(f"personalized name: {e}") from None
            why = personalize_why(t, dec)
            if why:
                raise EditError(why)
            if name != dec.name:
                dec.flags |= 1 << FLAG_PERSONALIZED
                dec.name = name
                norm["personalize"] = name
    if changes.get("rare_name") is not None:
        if dec.quality not in (6, 8):
            raise EditError("only a rare or crafted item has a rare name")
        ids = _rare_name_arg(t, dec.code, changes["rare_name"])
        if ids != dec.rare_name:
            dec.rare_name = ids
            norm["rare_name"] = list(ids)
    if norm.get("unsocket_to") and not removed:
        norm.pop("unsocket_to")

    if not view:
        return Plan(dec, kids, removed, taken, norm, [], notes, {}, unstacked)
    # ---- what can be changed (for forms and the chat)
    runeword = dec.runeword_id >= 0
    unid = not dec.flags >> FLAG_IDENTIFIED & 1
    unid_locked = unid and bool(dec.unid_at and dec.unid_at[1] - dec.unid_at[0] > 4)
    broken = bool(dec.flags >> FLAG_BROKEN & 1)
    options = {
        "sockets": {
            "current": dec.sockets,
            "max": 0 if runeword else eff_mxs,
            "changeable": not runeword and eff_mxs > 0,
            **(
                {"why": "a runeword's sockets make the runeword"}
                if runeword
                else {}
                if eff_mxs > 0
                else {"why": "this base cannot have sockets"}
            ),
        },
        "clear_runeword": runeword,
        "ethereal": {
            "current": eth_now,
            "can_set": ethereal_why(t, dec, src, True, clear_rw=clear_rw) is None
            and not eth_now,
            "can_clear": eth_now
            and ethereal_why(t, dec, src, False, clear_rw=clear_rw) is None,
        },
        "identify": unid and not unid_locked,
        "repair": bool(dec.maxdur) and not eth_now and not unid,
        "recharge": bool(_charged(t, dec)),
        "needs_recharge": any(
            (m[2] & 0xFF) != (m[2] >> 8 & 0xFF) for m in _charged(t, dec)
        ),
        "personalize": personalize_why(t, dec) is None,
        "fillers": [c.code.strip() for c in kids],
    }
    if unid_locked:
        options["identify_why"] = (
            "identify this item in the game (Cain or a scroll): it holds values the game uses "
            "when it identifies it"
        )
    if dec.maxdur:
        options["durability"] = {
            "current": dec.dur,
            "max": _effective_maxdur(t, dec),
            **({"broken": True} if broken else {}),
        }
        options["needs_repair"] = options["repair"] and (
            dec.dur != options["durability"]["max"] or broken
        )
    if dec.qty_at is not None:
        options["quantity"] = {"current": dec.quantity, "max": _total_max_stack(t, dec)}
    if not options["ethereal"]["can_set"] and not eth_now:
        options["ethereal"]["why"] = ethereal_why(t, dec, src, True, clear_rw=clear_rw)
    if dec.name is not None:
        options["personalized"] = dec.name
    if dec.quality in (6, 8):
        pre, suf = fg.rare_names(t, dec.code)
        options["rare_name"] = {
            "current": list(dec.rare_name),
            "name": _rare_label(t, dec.rare_name),
            "prefixes": [[i, tooltip.clean(t.rare_name(i))] for i in pre],
            "suffixes": [[i, tooltip.clean(t.rare_name(i))] for i in suf],
        }
    if not corrupted_now:
        options["corruptions"] = corr_outs
        if not corr_outs:
            options["corruption_why"] = (
                "no corruption outcome in CubeMain.txt takes this item"
            )
    else:
        options["corruption_why"] = "it is already corrupted"
    if dec.quality in (5, 7) and dec.runeword_id < 0:
        options["upgrades"] = upgrades
        if not upgrades:
            tiers = list(t.item(it.code.strip()).tiers or ())
            options["upgrade_why"] = (
                "it is on its highest base"
                if not tiers or tiers[-1] == it.code.strip()
                else "no cube recipe of the installed build upgrades this item"
            )
    if t.is_type(dec.code, fg.DESECRATION_TYPE):
        options["desecration"] = {
            "can": des_why is None,
            **({"why": des_why} if des_why else {}),
        }
        if not desecrated_now:
            options["desecrations"] = [
                fits(o, stats_then) for o in fg.desecration_outcomes(t, probe)
            ]
            options["desecration_odds"] = fg.DESECRATION_ODDS
            options["desecration_success"] = fg.desecration_success()
    # roll views after the change
    after = []
    for r in reading.rolls:
        if (up_steps or def_bumped) and r.key == "def":
            continue
        if clear_rw and r.list == "rw":
            continue
        if r.key in changed:
            old = (
                _contrib(t, r.prop, orig_bdef, weapon, changed[r.key], dec.ilvl, throw)
                if hasattr(r.prop, "stats")
                else {}
            )
            nr = Roll(
                r.key,
                r.source,
                r.prop,
                r.list,
                changed[r.key],
                r.why,
                False,
                old,
                shares=list(r.shares),
            )
        else:
            nr = Roll(
                r.key,
                r.source,
                r.prop,
                r.list,
                r.value,
                r.why,
                r.split,
                dict(r.old),
                r.outside,
                list(r.shares),
            )
        after.append(nr)
    code_by_key = {nr.key: orig_code for nr in after}
    after += added_rolls
    final_lists = {"main": stat_dict(dec.main)}
    for k, lst in enumerate(dec.bonus):
        final_lists[f"bonus{k}"] = stat_dict(lst)
    if dec.rw is not None:
        final_lists["rw"] = stat_dict(dec.rw)
    _bound_rolls(t, after, dec, final_lists, throw, code_by_key)
    return Plan(
        dec,
        kids,
        removed,
        taken,
        norm,
        roll_view(t, after, dec, level),
        notes,
        options,
        unstacked,
    )


def _rare_label(t: Tables, ids) -> str:
    return " ".join(tooltip.clean(t.rare_name(i)) for i in ids)


def _rare_name_arg(t: Tables, code: str, v) -> tuple:
    """(prefix id, suffix id) from [ids] or a shown name, each a name the base can have."""
    pre, suf = fg.rare_names(t, code)
    if isinstance(v, str):
        want = " ".join(v.split()).lower()
        hits = [
            (a, b) for a in pre for b in suf if _rare_label(t, (a, b)).lower() == want
        ]
        if not hits:
            raise EditError(f"{v!r} is not a rare name this item can have")
        return hits[0]
    if not isinstance(v, (list, tuple)) or len(v) != 2:
        raise EditError(
            'rare_name is [prefix name id, suffix name id] or a name like "Doom Gyre"'
        )
    a, b = (fg._int_arg(x, "rare name id") for x in v)
    if a not in pre or b not in suf:
        raise EditError(
            "that rare name is not one this item can have (see forge_options kind rare_name)"
        )
    return (a, b)


def build(t: Tables, it: Item, p: Plan) -> Item:
    """The edited Item, in the original's position; reads back to its own bytes."""
    head = bytearray(encode(p.dec, t))
    for k, ch in enumerate(
        p.dec.code.ljust(4)[:4].encode("latin-1")
    ):  # copied bit for bit, so patched
        set_bits(head, OFF_CODE + 8 * k, 8, ch)
    if (
        p.dec.rare_name
    ):  # inside the part encode copies bit for bit, so patched in place
        set_bits(head, p.dec.rare_name_at, 8, p.dec.rare_name[0])
        set_bits(head, p.dec.rare_name_at + 8, 8, p.dec.rare_name[1])
    set_bits(
        head, OFF_NSOCKETED, 3, len(p.children)
    )  # number of socketed items, after the code
    data = bytes(head) + b"".join(c.to_bytes() for c in p.children)
    try:
        new, end = parse_item(data, 0, t)
    except (ItemParseError, EOFError) as e:
        raise EditError(f"the edited item does not read back ({e})") from None
    if end != len(data) or new.to_bytes() != data:
        raise EditError("the edited item does not read back to its own bytes")
    return new
