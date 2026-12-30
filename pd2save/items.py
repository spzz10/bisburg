"""Item lists for save version 0x60 (PD2).

Items are kept as their original bytes. They are parsed only to find where each
item ends and to show what it is. Edits patch fixed-position bits (where the
item sits), so an item that is not touched is written back byte for byte.
Layout follows D2SLib / PD2Smithy (GPL-3.0), which this module was ported from.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace

from .bits import BitReader, BitWriter, get_bits, set_bits
from .tables import CLASS_CODES, Tables
from . import tooltip

ITEM_HEADER = b"JM"

# bit offsets inside an item (from the start of its "JM")
OFF_FLAGS = 16
OFF_VERSION = 48
OFF_MODE = 58
OFF_LOCATION = 61
OFF_X = 65
OFF_Y = 69
OFF_PAGE = 73
OFF_CODE = 76

FLAG_QUEST, FLAG_IDENTIFIED, FLAG_SOCKETED, FLAG_NEW = 0, 4, 11, 13
FLAG_BROKEN = 8  # D2Items.h IFLAG_BROKEN 0x100
FLAG_EAR, FLAG_STARTER, FLAG_COMPACT, FLAG_ETHEREAL = 16, 17, 21, 22
FLAG_PERSONALIZED, FLAG_RUNEWORD = 24, 26
# An ethereal armour's base defense is saved raised x num/den (vanilla x3/2, D2MOO
# ITEMS_DecodeItemBitstreamComplete; PD2 x5/4: wiki.projectdiablo2.com/wiki/General_Changes > Item Bases
# "Ethereal bonus reduced from 50% to 25%", the base defense of every ethereal armour in the PD2 armory and in
# real saves, DECISIONS 68). Same factor as the weapon damage (sheet.ETHEREAL_DAMAGE, DECISIONS 51).
ETHEREAL_DEFENSE = (5, 4)
# A low-quality (quality 1, "inferior") weapon's base damage x num/den, as its armour's base defense
# (itemedit._Def): the game's rule for low-quality items.
INFERIOR_DAMAGE = (3, 4)


def ethereal_defense(base: int) -> int:
    """The saved defense of an ethereal armour whose base defense is `base`."""
    num, den = ETHEREAL_DEFENSE
    return num * base // den


def defense_before_ethereal(saved: int) -> int:
    """The base defense of an ethereal armour that saves `saved` (inverse of ethereal_defense)."""
    num, den = ETHEREAL_DEFENSE
    return (den * saved + num - 1) // num


def weapon_base(lo: int, hi: int, *, ethereal: bool, inferior: bool) -> tuple[int, int]:
    """The base damage pair an item has of its base's Weapons.txt pair `lo`-`hi`, before enhanced and flat
    damage: x 3/4 when low quality (the low end at least 1), then x 5/4 when ethereal, each rounded down.
    A pair the base does not have (`hi` 0) stays as it is."""
    from .sheet import ETHEREAL_DAMAGE  # sheet imports this module

    if inferior and hi > 0:
        num, den = INFERIOR_DAMAGE
        lo, hi = max(lo * num // den, 1), hi * num // den
    if ethereal:
        num, den = ETHEREAL_DAMAGE
        lo, hi = lo * num // den, hi * num // den
    return lo, hi


def base_max_durability(d, ethereal: bool = False) -> int:
    """The saved max durability of a new item on base `d` (0 for a base without durability; the save field
    holds at most 255). Ethereal does not change it in PD2: vanilla halves it (/2 + 1, D2MOO
    ITEMMODS_ApplyEthereality), but PD2's wiki (General Changes > Item Bases: "Ethereal items no longer have
    half durability"), all 236 ethereal items in the recorded armory and the ethereal items of real saves keep
    their base's full max durability (D296.1). `ethereal` is taken so every caller states it."""
    del ethereal  # same either way in PD2 (D296.1)
    return 0 if d.nodurability else min(d.durability, 255)


def _merc_wears(t: Tables, act: int, code: str) -> bool:
    """Whether an act `act` mercenary can wear an item of base `code` (pd2save.merc rules)."""
    from . import merc

    d = t.item(code)
    rule = merc.GEAR_RULES.get(act)
    if d is None or rule is None:
        return False
    cls = (t.type_row.get(d.type, {}).get("Class", "") or "").strip()
    if cls and cls not in rule["classes"]:
        return False
    if any(t.is_type(code, ty) for ty in merc.ARMOR_SLOTS):
        return True
    if any(t.is_type(code, ty) for ty in rule["weapon"]):
        return rule["two_handed"] or not d.twohanded
    return any(t.is_type(code, ty) for ty in rule["left"])


MODE_STORED, MODE_EQUIPPED, MODE_BELT, MODE_CURSOR, MODE_SOCKET = 0, 1, 2, 4, 6
# Page values as PD2 writes them (checked against real saves: the personal stash is
# page 6 in PD2, not vanilla's 5). Shared-stash items use page 6 too, with the
# shared tab number (1-9) in the location field.
PAGE_NONE, PAGE_INVENTORY, PAGE_CUBE, PAGE_STASH = 0, 1, 4, 6
PAGE_NAMES = {PAGE_INVENTORY: "inventory", PAGE_CUBE: "cube", PAGE_STASH: "stash"}
MODE_NAMES = {
    MODE_STORED: "stored",
    MODE_EQUIPPED: "equipped",
    MODE_BELT: "belt",
    MODE_CURSOR: "cursor",
    MODE_SOCKET: "socketed",
}
EQUIP_SLOTS = [
    "none",
    "head",
    "neck",
    "torso",
    "right hand",
    "left hand",
    "right ring",
    "left ring",
    "belt",
    "feet",
    "gloves",
    "swap right",
    "swap left",
]
QUALITY = {
    1: "inferior",
    2: "normal",
    3: "superior",
    4: "magic",
    5: "set",
    6: "rare",
    7: "unique",
    8: "crafted",
    9: "tempered",
}


# Stats that are saved as a group: reading the first id is followed by the others
# without their own id. "G" = read the param (if the stat has one) and the value,
# "V" = value only. From hiimpd2.com's Season 14 save reader, which mirrors the game.
_GROUPS = {
    17: ((17, "G"), (18, "G")),
    48: ((48, "V"), (49, "V")),
    50: ((50, "G"), (51, "V")),
    52: ((52, "G"), (53, "G")),
    54: ((54, "G"), (55, "V"), (56, "G")),
    57: ((57, "V"), (58, "V"), (59, "G")),
}
# PD2's table of shiny uniques (map 105DB588, built from constants by 100CDC60, build d966904eb5022c2e; brain
# worn-item-dye-and-shiny-unique-colors, D1196.5): its 23 UniqueItems rows. PD2's item color 102FB080 gives a unique
# item with item_shiny_appearance above 0 whose row is here the row's color for the trans type, and every row's color
# for trans type 1 (the item picture) is -1, so such a picture has no tint at all.
SHINY_UNIQUE_ROWS = frozenset(
    {
        104,
        184,
        198,
        209,
        215,
        218,
        232,
        240,
        242,
        248,
        253,
        254,
        261,
        264,
        285,
        304,
        322,
        349,
        358,
        379,
        385,
        390,
        450,
    }
)
DYE_TOP_COLOUR = (
    20  # 102FB070: transform_dye's Colors.txt row is value - 1, 0 when that is above 20
)
FLAG_SIMPLE = 25  # item stops right after its code (hiimpd2 reader: "flag_bit25")
SAVE_VERSION = 0x60
CUBE_CODE = "box"  # the Horadric Cube: the one quest item build_item makes (a character needs it to cube)
STAT_ARMORCLASS, STAT_DURABILITY, STAT_MAXDURABILITY = 31, 72, 73
# the flat min / max damage stats of each way of using a weapon (sheet.weapon_damage)
_FLAT_DAMAGE = {
    "one": ("mindamage", "maxdamage"),
    "two": ("secondary_mindamage", "secondary_maxdamage"),
    "throw": ("item_throw_mindamage", "item_throw_maxdamage"),
}
STAT_NUMSOCKETS, STAT_QUESTDIFF = 194, 356
# Item format 105 (the Season 14 game, D444.1): an unidentified set or unique item carries, right after
# the realm data, a 4-bit count and that many (the game reads at most 8) 32-bit values, kept in the
# item's data at +0x80. ProjectDiablo.dll e7eec256...e903b: reader at 0x103879ff, writer at 0x10386729.
UNID_ROLLS_VERSION, UNID_ROLLS_MAX = 105, 8


def has_unid_rolls(version: int, quality: int, flags: int) -> bool:
    """Whether the item carries the format-105 block of an unidentified set or unique (D444.1)."""
    return (
        version >= UNID_ROLLS_VERSION
        and quality in (5, 7)
        and not flags >> FLAG_IDENTIFIED & 1
    )


def read_unid_rolls(r) -> list[int]:
    """Read the block has_unid_rolls() says is there: the count, then min(count, 8) values."""
    n = r.read(4)
    return [r.read(32) for _ in range(min(n, UNID_ROLLS_MAX))]


def column_set(item_version: int) -> int:
    """Which ItemStatCost save-width columns an item uses, from its format version.

    PD2 changed stat widths between seasons and kept the old widths in its own
    ItemStatCost.txt ("Save Bits S12", "Save Bits S13"), so the game can still read
    old items. As PD2's item writer and reader pick them (brain entry
    item-format-picks-stat-width-columns, D632.1): version <= 102 uses the S12
    columns, 103 the S13 columns, 104 and above the current columns.
    """
    if item_version >= 104:
        return 0
    if item_version <= 102:
        return 2
    return 3


def stat_id_bits(item_version: int) -> int:
    return 10 if item_version >= 102 else 9


class ItemParseError(ValueError):
    pass


@dataclass
class Item:
    raw: bytearray
    children: list["Item"] = field(default_factory=list)
    # decoded fields (read-only views; edits go through the setters below)
    code: str = ""
    flags: int = 0
    version: int = 0
    quality: int = 0
    ilvl: int = 0
    unique_id: int = -1
    set_id: int = -1
    runeword_id: int = -1
    personalized: str = ""
    unid_rolls: list[int] | None = None  # format 105, unidentified set/unique (D444.1)
    # The column set its stats were read with: column_set(version), except for a format-103 item
    # pd2save wrote with the current widths before D632.1 (0 there; D632.4).
    cols: int | None = None
    sockets: int = 0
    quantity: int | None = None
    defense: int | None = None
    durability: tuple[int, int] | None = None
    stats: list[dict] = field(default_factory=list)
    ear: dict | None = None
    # affix ids (read only, for names): magic = MagicPrefix/MagicSuffix row numbers;
    # rare/crafted = two rare name ids and up to three prefixes and three suffixes
    magic_prefix: int = 0
    magic_suffix: int = 0
    rare_names: tuple[int, int] | None = None
    rare_prefixes: list[int] = field(default_factory=list)
    rare_suffixes: list[int] = field(default_factory=list)
    # stats of a set item's own partial-set bonus lists (also included in `stats`)
    set_bonus_stats: list[list[dict]] = field(default_factory=list)
    # the save's set-mask bit of each list in set_bonus_stats (the game gives list n the item-set
    # state n, D2MOO Items.cpp ITEMS_ReadStats; which are on is ITEMS sub_6FDA4380)
    set_bonus_slots: list[int] = field(default_factory=list)
    # picture id of a variable-graphics item (rings, amulets, charms, jewels), None if absent
    gfx: int | None = None
    # saved automagic id (AutoMagic.txt row id - 1, Tables.automagic_row; 0 = none) and the 3-bit
    # QualityItems.txt (superior) / LowQualityItems.txt (inferior) row index (-1 = none)
    automagic: int = 0
    quality_row: int = -1
    # a gem or rune (its code has a Gems.txt row), set by parse_item; such a socketed item is keyed and written
    # in its compact form (compact_raw, D-owner-2026-12-04-socketed-runes-compact.4)
    gem: bool = False

    # --- position fields (patched in place) -------------------------------
    def _get(self, off: int, n: int) -> int:
        return get_bits(self.raw, off, n)

    @property
    def mode(self) -> int:
        return self._get(OFF_MODE, 3)

    @property
    def location(self) -> int:
        return self._get(OFF_LOCATION, 4)

    @property
    def x(self) -> int:
        return self._get(OFF_X, 4)

    @property
    def y(self) -> int:
        return self._get(OFF_Y, 4)

    @property
    def page(self) -> int:
        return self._get(OFF_PAGE, 3)

    def set_position(self, mode: int, location: int, x: int, y: int, page: int) -> None:
        set_bits(self.raw, OFF_MODE, 3, mode)
        set_bits(self.raw, OFF_LOCATION, 4, location)
        set_bits(self.raw, OFF_X, 4, x)
        set_bits(self.raw, OFF_Y, 4, y)
        set_bits(self.raw, OFF_PAGE, 3, page)

    def flag(self, bit: int) -> bool:
        return bool((self.flags >> bit) & 1)

    @property
    def compact(self) -> bool:
        return self.flag(FLAG_COMPACT)

    def copy(self, children: bool = False) -> Item:
        """A new item with its own `raw` and every decoded field of this one (a field added later
        is copied too). Only `raw`, which set_position and the GUID patch write to, is the copy's
        own; the decoded lists (stats, set_bonus_stats ...) are shared with the original, as before.
        With children=True each socketed child is copied the same way; otherwise the copy refers
        to the same children list."""
        dup = replace(self, raw=bytearray(self.raw))
        if children:
            dup.children = [c.copy(children=True) for c in self.children]
        return dup

    def to_bytes(self) -> bytes:
        return bytes(self.raw) + b"".join(c.to_bytes() for c in self.children)

    def total_count(self) -> int:
        return 1 + sum(c.total_count() for c in self.children)

    def where(self) -> str:
        m = self.mode
        if m == MODE_STORED:
            return (
                f"{PAGE_NAMES.get(self.page, f'page {self.page}')} ({self.x},{self.y})"
            )
        if m == MODE_EQUIPPED:
            loc = self.location
            return "equipped " + (
                EQUIP_SLOTS[loc] if loc < len(EQUIP_SLOTS) else str(loc)
            )
        if m == MODE_BELT:
            return f"belt slot {self.x}"
        return MODE_NAMES.get(m, f"mode {m}")

    def runeword_row(self, t: Tables) -> dict | None:
        """The Runes.txt row of a runeword item, found as the game finds it: by the socketed runes and
        the base (forge.runeword_row_of_runes; D2Common ITEMS_GetRunesTxtRecordFromItem), so a
        planner export that saved another id is named and rolled as the game shows it. The saved id's
        row when the sockets spell no complete row for this base (a runeword disabled in this build,
        gems or jewels in the sockets, no parsed children)."""
        if not self.flag(FLAG_RUNEWORD):
            return None
        from . import forge  # forge imports this module

        runes = [c.code.strip() for c in self.children]
        row = forge.runeword_row_of_runes(t, runes, self.code) if runes else None
        return row if row is not None else t.runeword_row(self.runeword_id)

    def _name(self, t: Tables, base: str) -> str:
        c = tooltip.clean
        if self.ear:
            return f"Ear of {self.ear['name']} (lvl {self.ear['level']})"
        if self.quality == 7 and self.unique_id >= 0:
            return f"{c(t.unique_name(self.unique_id))} ({base})"
        if self.quality == 5 and self.set_id >= 0:
            return f"{c(t.set_name(self.set_id))} ({base})"
        if self.flag(FLAG_RUNEWORD) and self.runeword_id >= 0:
            r = self.runeword_row(t)
            if r is None:
                return f"{c(t.runeword_name(self.runeword_id))} ({base})"
            n = r.get("Name", "")
            return (
                f"{c(t.strings.get(n) or r.get('Rune Name', '').strip() or n)} ({base})"
            )
        if self.compact:
            return base
        if self.quality == 4:
            parts = [
                c(t.magic_affix_name(False, self.magic_prefix)),
                base,
                c(t.magic_affix_name(True, self.magic_suffix)),
            ]
            return " ".join(p for p in parts if p)
        if self.quality in (6, 8) and self.rare_names:
            words = [c(t.rare_name(i)) for i in self.rare_names]
            words = [w for w in words if w]
            if words:
                return f"{' '.join(words)} ({base})"
        return base

    def requirements(self, t: Tables, class_id: int | None = None) -> dict:
        """Level / strength / dexterity needed, zero entries left out, as the game checks them.

        Level (D2Common 6FD76190, ITEMS_GetLevelRequirement): the highest of the base's, the
        unique/set row's "lvl req", the magic, rare or crafted affixes' (with the automagic affix's)
        "levelreq", or "classlevelreq" when the affix's "class" is `class_id`'s (of Teleportation on
        an amulet: 18 for a Sorceress, 48 for any other class and for None), the socketed items',
        and each own +single-skill's Skills.txt reqlevel and +non-class-skill's reqlevel + 6 (+0
        when `class_id` is given and the skill is that class's); None is the game's non-player case
        (a mercenary, the shared stash). Then the item_levelreq stats are added, floored at 0. A
        crafted item gets no bonus: vanilla's +10 and +3 per affix is gone in PD2 (DECISIONS 61,
        D272.1).
        Strength/dexterity (D2Common 6FD76DB0): base + DATATBLS_ApplyRatio(base, percent, 100)
        (6FD511E0, truncated toward zero, so -25% of 125 is -31, not -32), the percent being the item's
        requirement-percent stat (its own and its socketed runes', e.g. Hel), then -10 when ethereal."""
        from .sheet import _ratio  # sheet imports this module

        d = t.item(self.code)
        lvl = d.levelreq if d else 0
        if self.quality == 7 and 0 <= self.unique_id < len(t.uniques):
            lvl = max(lvl, _int0(t.uniques[self.unique_id].get("lvl req", "")))
        elif self.quality == 5 and 0 <= self.set_id < len(t.sets):
            lvl = max(lvl, _int0(t.sets[self.set_id].get("lvl req", "")))
        affixes = []
        if self.quality == 4:
            affixes = [
                t.magic_affix(False, self.magic_prefix),
                t.magic_affix(True, self.magic_suffix),
            ]
        elif self.quality in (6, 8):
            affixes = [t.magic_affix(False, i) for i in self.rare_prefixes]
            affixes += [t.magic_affix(True, i) for i in self.rare_suffixes]
        if self.quality in (
            4,
            6,
        ):  # the automagic affix counts for magic and rare items only (D2MOO
            affixes.append(
                t.automagic_row(self.automagic)
            )  # D2Common ITEMS_GetLevelRequirement)
        code = (
            CLASS_CODES[class_id]
            if class_id is not None and 0 <= class_id < len(CLASS_CODES)
            else None
        )
        for row in affixes:
            if row:
                own_class = code is not None and row.get("class", "").strip() == code
                lvl = max(
                    lvl,
                    _int0(row.get("classlevelreq" if own_class else "levelreq", "")),
                )
        for ch in self.children:
            lvl = max(lvl, ch.requirements(t, class_id).get("level", 0))
        own = self.own_stats()
        for s in own:
            if s["stat"] in ("item_singleskill", "item_nonclassskill"):
                row = t.skills.get(s.get("param"), {}) or {}
                req = _int0(row.get("reqlevel", "") or "")
                if s["stat"] == "item_nonclassskill" and not (
                    code and row.get("charclass", "").strip() == code
                ):
                    req += 6
                lvl = max(lvl, req)
        lvl = max(lvl + sum(s["value"] for s in own if s["stat"] == "item_levelreq"), 0)
        out = {"level": lvl}
        if d:
            # socketed runes count too (Hel: -15% requirements), as the game sums the stat on the item
            pct = sum(
                s["value"]
                for s in self.stats + self.socket_stats(t)
                if s["stat"] == "item_req_percent"
            )
            for key, base in (("str", d.reqstr), ("dex", d.reqdex)):
                v = base + _ratio(base, pct, 100) if base else 0
                if v and self.flag(FLAG_ETHEREAL):
                    v -= 10
                out[key] = max(v, 0)
        return {k: v for k, v in out.items() if v}

    def inv_file(self, t: Tables) -> str:
        """Name of the item's inventory graphic (a DC6 in data/global/items), lower case.

        A unique or set item uses its UniqueItems/SetItems row's invfile, else the base's
        uniqueinvfile/setinvfile. Otherwise an item whose type has VarInvGfx uses the
        type's InvGfx<id+1> for its saved picture id, clamped to the type's count as the
        game does (D2MOO D2Common ITEMS_GetVarInvGfxString: szInvGfx[id], type = the
        base's first type). Else, or if that column is empty, the base's invfile.
        """
        d = t.item(self.code) if self.code else None
        if d is None:
            return ""
        name = ""
        if self.quality == 7 and 0 <= self.unique_id < len(t.uniques):
            name = (
                t.uniques[self.unique_id].get("invfile", "").strip() or d.uniqueinvfile
            )
        elif self.quality == 5 and 0 <= self.set_id < len(t.sets):
            name = t.sets[self.set_id].get("invfile", "").strip() or d.setinvfile
        if not name:
            row = t.type_row.get(d.type.strip(), {})
            n = _int0(row.get("VarInvGfx", ""))
            if n > 0:  # an item saved without a picture id has id 0, as in the game
                name = row.get(
                    f"InvGfx{min(max(self.gfx or 0, 0), n - 1) + 1}", ""
                ).strip()
        return (name or d.invfile).lower()

    def inv_tint(self, t: Tables) -> tuple[int, int] | None:
        """(InvTrans colour-map file 1-8, Colors.txt row) the game redraws the inventory
        picture with, or None. PD2's 102FB080 with trans type 1 (D1196.5, D1201.1): a unique with
        item_shiny_appearance (270) above 0 whose row is in PD2's shiny table (SHINY_UNIQUE_ROWS) has
        no tint; otherwise an item with transform_dye (477) above 0 gets Colors.txt row dye - 1 (0 past
        20); otherwise the stock color, as D2MOO D2Common ITEMS_GetColor with nTransType 1: a unique or
        set item uses its row's invtransform; a magic or rare item the first affix with a
        transformcolor (suffixes first); any other socketed item whose first
        socketed item is a gem uses its Gems.txt transform. Only when the base's InvTrans is
        a map file (1-8) and the colour one of Colors.txt's 21 rows."""
        d = t.item(self.code) if self.code else None
        if d is None or self.compact or not 1 <= d.invtrans <= 8:
            return None
        if (
            self.quality == 7
            and self.unique_id in SHINY_UNIQUE_ROWS
            and self._stat("item_shiny_appearance") > 0
        ):
            return None
        colour = -1
        dye = self._stat("transform_dye")
        if dye > 0:
            colour = dye - 1 if dye - 1 <= DYE_TOP_COLOUR else 0
        elif self.quality == 7:
            if 0 <= self.unique_id < len(t.uniques):
                colour = t.color_index(
                    t.uniques[self.unique_id].get("invtransform", "")
                )
        elif self.quality == 5:
            if 0 <= self.set_id < len(t.sets):
                colour = t.color_index(t.sets[self.set_id].get("invtransform", ""))
        elif self.quality in (4, 6):  # crafted (8) is not in the game's magic/rare case
            if self.quality == 4:
                order = [(True, self.magic_suffix), (False, self.magic_prefix)]
            else:
                order = [(True, i) for i in self.rare_suffixes] + [
                    (False, i) for i in self.rare_prefixes
                ]
            for suffix, idx in order:
                row = t.magic_affix(suffix, idx) if idx else None
                c = t.color_index(row.get("transformcolor", "")) if row else -1
                if c >= 0:
                    colour = c
                    break
        elif self.children and t.is_type(self.children[0].code, "gem"):
            colour = _int0(
                t.gems.get(self.children[0].code.strip(), {}).get("transform", ""), -1
            )
        if not 0 <= colour < min(len(t.colors) or 21, 21):
            return None
        return d.invtrans, colour

    def _stat(self, name: str) -> int:
        """The item's own saved value of stat `name` (0 when it has none)."""
        return sum(st["value"] for st in self.stats if st.get("stat") == name)

    def picture(self, t: Tables) -> str:
        """The `inv` name the picture is asked for by: the graphic, plus "__<file>_<colour>"
        when the game tints it (see inv_tint)."""
        name = self.inv_file(t)
        tint = self.inv_tint(t) if name else None
        return f"{name}__{tint[0]}_{tint[1]}" if tint else name

    def socket_stats_each(self, t: Tables) -> list[list[dict]]:
        """What each socketed item adds, in socket order: a gem's or rune's Gems.txt mods for this
        item's gemapplytype, a jewel's own saved stats."""
        d = t.item(self.code) if self.code else None
        if d is None:
            return [[] for _ in self.children]
        weapon = t.is_type(self.code, "weap")
        return [
            tooltip.gem_stats(t, ch.code, d.gemapplytype, d, weapon)
            if ch.code and ch.code.strip() in t.gems
            else ch.stats
            for ch in self.children
        ]

    def socket_stats(self, t: Tables) -> list[dict]:
        """Stats the socketed items add, all together (socket_stats_each, flattened)."""
        return [s for each in self.socket_stats_each(t) for s in each]

    def own_stats(self) -> list[dict]:
        """The item's own lists without its set-bonus lists (shown apart) and without what its sockets add."""
        if not self.set_bonus_stats:
            return self.stats
        ids = {id(s) for lst in self.set_bonus_stats for s in lst}
        return [s for s in self.stats if id(s) not in ids]

    def tooltip_stats(self, t: Tables) -> list[dict]:
        """The stats the tooltip's property lines show, as the game merges them: the item's own
        (own_stats) plus what its socketed gems, runes and jewels give."""
        return self.own_stats() + self.socket_stats(t)

    def line_context(self, missing_life: int | None = None) -> dict:
        """What PD2's own property lines need of the item beyond its stats (tooltip.stat_line_info): its
        unique or set row (the item data's file index the Anniversary Edition line looks up, D1191.1) and
        its owner's missing life % (the missing-life radius line; None for no owner)."""
        row = (
            self.unique_id
            if self.quality == 7
            else self.set_id
            if self.quality == 5
            else None
        )
        return {
            "row": row if row is not None and row >= 0 else None,
            "missing_life": missing_life,
        }

    def roll_ranges(
        self,
        t: Tables,
        level: int | None = None,
        own: list[dict] | None = None,
        missing_life: int | None = None,
    ) -> dict | None:
        """Each variable roll's legal range per tooltip line, and the roll quality behind the scenes
        (rollquality.item_rolls); None for items without a roll that can be read, or unidentified."""
        if self.compact or not self.flag(FLAG_IDENTIFIED):
            return None
        from . import rollquality  # imports itemedit, which imports this module

        try:
            return rollquality.item_rolls(
                t,
                self,
                self.tooltip_stats(t) if own is None else own,
                self.set_bonus_stats,
                level,
                **self.line_context(missing_life),
            )
        except Exception:  # noqa: BLE001 - a roll reading must never stop a tooltip
            return None

    def name(self, t: Tables) -> str:
        """The item's name alone, as describe() gives it, without working out its tooltip lines."""
        return self._name(t, tooltip.clean(t.item_name(self.code)) if self.code else "")

    def describe(
        self,
        t: Tables,
        level: int | None = None,
        rolls: bool = True,
        missing_life: int | None = None,
        class_id: int | None = None,
        active_set_lists: list[list[dict]] | None = None,
    ) -> dict:
        """Display data. `level`: the owning character's level, for per-level stats (None
        for the shared stash and the mercenary). `class_id`: the owning character's class, for
        the level requirement only (None for the shared stash and the mercenary). `rolls`: add each variable roll's legal range
        (rollquality.item_rolls; False when only the name is wanted). `missing_life`: the owner's
        missing life %, for the missing-life radius line (None: the stored value, as for no owner).
        `active_set_lists`: the item's partial-set bonus lists that are on where it is worn
        (sheet.item_set_lists), counted in the header values; None for an item nobody wears, where
        only a set row without `add func` has its lists on (_active_set_lists)."""
        base = tooltip.clean(t.item_name(self.code)) if self.code else ""
        name = self._name(t, base)
        bdef = t.item(self.code) if self.code else None
        d = {
            "code": self.code.strip(),
            "name": name,
            "quality": QUALITY.get(self.quality, "") if not self.compact else "normal",
            "where": self.where(),
            "mode": self.mode,
            "page": self.page,
            "x": self.x,
            "y": self.y,
            "location": self.location,
        }
        if self.quality == 7 and self.unique_id >= 0:
            d["unique_id"] = (
                self.unique_id
            )  # the UniqueItems row: names with several rows (Rainbow Facet) tell apart
        if not self.compact:
            d["ilvl"] = self.ilvl
        if self.flag(FLAG_ETHEREAL):
            d["ethereal"] = True
        if not self.flag(FLAG_IDENTIFIED) and not self.compact:
            d["unidentified"] = True
        if not self.compact and (
            self.flag(FLAG_BROKEN)
            or (
                self.durability is not None
                and self.durability[1] > 0
                and self.durability[0] <= 0
            )
        ):
            d["broken"] = True
        if self.sockets:
            d["sockets"] = self.sockets
        if self.quantity is not None:
            d["quantity"] = self.quantity
        if self.defense is not None:
            d["defense"] = self.defense
        if self.personalized:
            d["personalized"] = self.personalized
        if self.children:
            d["socketed"] = [c.describe(t, rolls=False)["name"] for c in self.children]
        d["w"], d["h"] = (bdef.width, bdef.height) if bdef else (1, 1)
        d["base"] = base
        d["inv"] = self.picture(t)
        if bdef:
            d["kind"], d["type"] = bdef.kind, bdef.type
        if self.code and t.beltable(self.code):
            d["beltable"] = True
        if self.flag(FLAG_RUNEWORD):
            d["runeword"] = True
        if self.quality == 3 and not self.compact:
            row = t.quality_item(self.quality_row)
            if row:  # the QualityItems row's effect names ("improved damage, improved durability")
                d["superior"] = ", ".join(
                    e
                    for e in (
                        row.get("effect1", "").strip(),
                        row.get("effect2", "").strip(),
                    )
                    if e
                )
        if self.automagic:
            d["automagic"] = (
                tooltip.clean(t.automagic_name(self.automagic)) or f"#{self.automagic}"
            )
        own = self.tooltip_stats(t)
        active = (
            self._active_set_lists(t) if active_set_lists is None else active_set_lists
        )
        d.update(self._header(t, bdef, own, active))
        ctx = self.line_context(missing_life)
        if self.set_bonus_stats:
            d["set_lines"] = [
                tooltip.stat_lines(t, lst, level, **ctx) for lst in self.set_bonus_stats
            ]
            d["set_requires"] = self._set_requires(t)
        d["lines"] = tooltip.stat_lines(t, own, level, **ctx)
        marks = tooltip.line_marks(
            t, own, level, **ctx
        )  # the game's red "Corrupted" and BH's stars (D843.1)
        if marks:
            d["line_marks"] = marks
        if rolls:
            d.update(self.roll_ranges(t, level, own, missing_life) or {})
        if self.children and not self.flag(FLAG_RUNEWORD) and not self.compact:
            d.update(self._socket_apart(t, level, ctx, rolls, missing_life))
        if (
            self.code and self.code.strip() in t.gems
        ):  # a gem or rune: what it gives where
            gl = {
                slot: tooltip.stat_lines(t, tooltip.gem_stats(t, self.code, i))
                for i, slot in enumerate(tooltip.GEM_SLOTS)
            }
            d["gem_lines"] = {k: v for k, v in gl.items() if v}
        d["req"] = self.requirements(t, class_id)
        # the tables decide, not flag bit 0: it is also set on gear a hireling wore (merc.check_item)
        if bdef is not None and not bdef.quest:
            from . import sheet

            slots = [s for s in sheet.slot_choices(t, self) if s != "charm"]
            if slots:
                d["slots"] = slots
                d["merc_acts"] = [
                    act for act in range(1, 6) if _merc_wears(t, act, self.code)
                ]
        return d

    def _active_set_lists(self, t: Tables) -> list[list[dict]]:
        """The partial-set bonus lists of a set item nobody wears that are on anyway: all of them for a
        SetItems.txt row without `add func` (D2MOO ItemMods.cpp PROPMODE_SET, as sheet.item_set_lists
        reads it), none otherwise (an `add func` 1 or 2 list needs other pieces of the set worn)."""
        if (
            self.quality != 5
            or not self.set_bonus_stats
            or not 0 <= self.set_id < len(t.sets)
        ):
            return []
        if _int0(t.sets[self.set_id].get("add func", "")) != 0:
            return []
        return list(self.set_bonus_stats)

    def _header(self, t: Tables, bdef, own: list[dict], active_set=()) -> dict:
        """The tooltip's header values with the item's stats counted in (`own`: tooltip_stats,
        its own lists and what its sockets add; `active_set`: its partial-set bonus lists that are
        on, as describe works them out), as the game draws them.

        `damage`, per way of using a weapon ("one", "two", "throw"): the base (x 3/4 when
        low quality, x 5/4 when ethereal: weapon_base), plus enhanced damage of that base
        (truncated toward zero), plus the flat damage, as
        sheet.weapon_damage; a min above the max shows as min-min (damage.py).
        `total_defense`: the saved defense plus its enhanced and flat defense, as
        sheet.item_defense, only when they change it (`defense` stays the saved value).
        `durability`: the current value against STATLIST_GetMaxDurabilityFromUnit, as
        itemedit._effective_maxdur reads it, the sockets counted in (a Superior item's 69/69,
        not 69/60) and of the partial-set bonus lists only those that are on; the saved pair
        stays on the item. `indestructible`: the item has the stat (the game then draws no
        durability). Every value counts the partial-set bonus lists that are on (`active_set`)."""
        from .sheet import _ratio  # sheet imports this module

        counted = own + [s for lst in active_set for s in lst]
        agg: dict[str, int] = {}
        for x in counted:
            if not x.get("param"):
                agg[x["stat"]] = agg.get(x["stat"], 0) + x["value"]
        out: dict = {}
        if bdef is not None and (bdef.kind == "weapon" or t.is_type(self.code, "weap")):
            ed_min = agg.get("item_mindamage_percent", 0)
            ed_max = agg.get("item_maxdamage_percent", 0)
            dmg = {}
            for key, lo, hi in (
                ("one", bdef.mindam, bdef.maxdam),
                ("two", bdef.twohandmindam, bdef.twohandmaxdam),
                ("throw", bdef.minmisdam, bdef.maxmisdam),
            ):
                if hi <= 0:
                    continue
                flo, fhi = _FLAT_DAMAGE[key]
                blo, bhi = weapon_base(
                    lo,
                    hi,
                    ethereal=self.flag(FLAG_ETHEREAL),
                    inferior=self.quality == 1,
                )
                mn = blo + _ratio(blo, ed_min, 100) + agg.get(flo, 0)
                mx = bhi + _ratio(bhi, ed_max, 100) + agg.get(fhi, 0)
                dmg[key] = [mn, max(mx, mn)]
            if dmg:
                out["damage"] = dmg
        if self.defense is not None:
            base = self.defense
            ed = agg.get("item_armor_percent", 0)
            total = base + _ratio(base, ed, 100) + agg.get("armorclass", 0)
            if total != base:
                out["total_defense"] = total
        if self.durability:
            # the lists STATLIST_GetMaxDurabilityFromUnit reads: main, runeword, the partial-set
            # bonus lists that are on, and what the sockets add
            flat = pct = 0
            for x in counted:
                if x["stat"] == "maxdurability":
                    flat += x["value"]
                elif x["stat"] == "item_maxdurability_percent":
                    pct += x["value"]
            cur, saved = self.durability
            cols = self.cols if self.cols is not None else column_set(self.version)
            top = (1 << _widths(t, STAT_DURABILITY, cols)[0]) - 1
            eff = max(1, min(saved + flat + _ratio(saved, pct, 100), top))
            out["durability"] = f"{cur}/{eff}"
        if agg.get("item_indesctructible", 0) > 0:
            out["indestructible"] = True
        return out

    def _set_requires(self, t: Tables) -> list[str]:
        """What turns each set-bonus list on, one label per list of set_bonus_stats, as sheet.set_lists reads
        SetItems.txt `add func`: 2 "(n Items)" worn of the set, 1 "(<the other set item>)" worn, else "" (always
        on, or a row the tables do not have)."""
        row = t.sets[self.set_id] if 0 <= self.set_id < len(t.sets) else {}
        func = _int0(row.get("add func", ""))
        members = []
        if func == 1:
            key = row.get("set", "").strip()
            members = (
                [i for i, r in enumerate(t.sets) if r.get("set", "").strip() == key]
                if key
                else []
            )
        out = []
        for k in range(len(self.set_bonus_stats)):
            slot = self.set_bonus_slots[k] if k < len(self.set_bonus_slots) else -1
            if slot < 0:
                out.append("")
            elif func == 2:
                out.append(f"({slot + 2} Items)")
            elif func == 1 and self.set_id in members:
                mine = members.index(self.set_id)
                oi = (
                    slot if slot < mine else slot + 1
                )  # the list's bit skips the item's own place in the set
                out.append(
                    f"({tooltip.clean(t.set_name(members[oi]))})"
                    if 0 <= oi < len(members)
                    else ""
                )
            else:
                out.append("")
        return out

    def _socket_apart(
        self,
        t: Tables,
        level: int | None,
        ctx: dict,
        rolls: bool,
        missing_life: int | None,
    ) -> dict:
        """A socketed item's lines with its sockets apart (owner 2026-12-03: "display socketed items stats
        seperately from the items stats so i can tell what stats the socketed jewels have"): `own_lines`
        (with `own_line_rolls` / `own_line_marks`, as `lines` has them) are the item's own, and
        `socket_lines` gives each socketed gem, rune or jewel, in socket order, as {"name", "quality",
        "lines"}: what it adds to this item. `lines` stays the game's merged view for every other reader.
        Not for runewords: their runes are part of the runeword (D-owner-2026-12-03-socket-lines.2)."""
        bare = self.own_stats()
        out: dict = {"own_lines": tooltip.stat_lines(t, bare, level, **ctx)}
        marks = tooltip.line_marks(t, bare, level, **ctx)
        if marks:
            out["own_line_marks"] = marks
        if rolls:
            rr = self.roll_ranges(t, level, bare, missing_life) or {}
            if rr.get("line_rolls"):
                out["own_line_rolls"] = rr["line_rolls"]
        socks = []
        for ch, stats in zip(self.children, self.socket_stats_each(t)):
            gem = bool(ch.code) and ch.code.strip() in t.gems
            socks.append(
                {
                    "name": ch.name(t),
                    "quality": "normal"
                    if gem or ch.compact
                    else QUALITY.get(ch.quality, ""),
                    "lines": tooltip.stat_lines(
                        t,
                        stats,
                        level,
                        **({} if gem else ch.line_context(missing_life)),
                    ),
                }
            )
        out["socket_lines"] = socks
        return out


def _int0(v: str, default: int = 0) -> int:
    try:
        return int(v.strip()) if v and v.strip() else default
    except ValueError:
        return default


def _read_name(r: BitReader) -> str:
    chars = []
    while True:
        c = r.read(7)
        if c == 0:
            return "".join(chars)
        chars.append(chr(c))
        if len(chars) > 32:
            raise ItemParseError("unterminated name in item")


def _widths(t: Tables, sid: int, cols: int) -> tuple[int, int, int]:
    sd = t.stat(sid)
    if sd is None:
        raise ItemParseError(f"stat id {sid} is not in ItemStatCost.txt")
    if cols not in sd.sets:
        raise ItemParseError(
            f"ItemStatCost.txt has no width columns for item format set {cols}"
        )
    return sd.sets[cols]


def _read_stat_list(r: BitReader, t: Tables, cols: int, id_bits: int) -> list[dict]:
    out = []
    end = (1 << id_bits) - 1
    while True:
        sid = r.read(id_bits)
        if sid == end:
            return out
        for cur, how in _GROUPS.get(sid, ((sid, "G"),)):
            bits, add, param_bits = _widths(t, cur, cols)
            if bits <= 0:
                raise ItemParseError(
                    f"stat {cur} has no save width (bit {r.pos}): out of step"
                )
            entry: dict = {"id": cur, "stat": t.stat(cur).name}
            if how == "G" and param_bits > 0:
                entry["param"] = r.read(param_bits)
            entry["value"] = r.read(bits) - add
            out.append(entry)


def parse_item(data: bytes, byte_off: int, t: Tables) -> tuple[Item, int]:
    """Parse one item (and its socketed children) at byte_off; return (item, next_byte_off).

    Field order follows the game as mirrored by hiimpd2.com's Season 14 reader (and
    D2SLib/PD2Smithy for the older parts).
    """
    if data[byte_off : byte_off + 2] != ITEM_HEADER:
        raise ItemParseError(f"expected item header 'JM' at byte {byte_off}")
    r = BitReader(data, byte_off * 8 + 16)
    it = Item(raw=bytearray())
    it.flags = r.read(32)
    it.version = r.read(10)
    mode = r.read(3)
    if mode in (
        3,
        5,
    ):  # on the ground / being dropped: 16-bit coordinates, never in a save
        raise ItemParseError(
            f"item at byte {byte_off} has mode {mode}, not expected in a save file"
        )
    r.read(4 + 4 + 4 + 3)
    n_socketed = 0
    if it.compact:
        if it.flag(FLAG_EAR):
            it.ear = {"class": r.read(3), "level": r.read(7), "name": _read_name(r)}
        else:
            it.code = bytes(r.read(8) for _ in range(4)).decode("latin-1")
            d = _def(t, it.code)
            if t.is_type(it.code, "gold"):
                r.read(32 if r.read(1) else 12)
            if d.quest and d.questdiffcheck:
                r.read(_widths(t, STAT_QUESTDIFF, 0)[0])
        if r.read_bit():  # realm data
            r.skip(96)
    else:
        it.code = bytes(r.read(8) for _ in range(4)).decode("latin-1")
        _def(t, it.code)
        if not it.flag(FLAG_SIMPLE):
            start = r.pos
            try:
                n_socketed = _read_full(r, it, t, column_set(it.version))
                _padding(r, data, byte_off)
            except (ItemParseError, EOFError):
                if column_set(it.version) != 3:
                    raise
                # D632.4: a format-103 item pd2save itself wrote before D632.1, in the current widths
                # (a desecrated amulet: desecrator 1001 does not fit S13's 1 bit). Read it as written.
                it = Item(
                    raw=bytearray(), flags=it.flags, version=it.version, code=it.code
                )
                r.pos = start
                n_socketed = _read_full(r, it, t, 0)
    _padding(r, data, byte_off)
    end = r.byte_pos
    it.raw = bytearray(data[byte_off:end])
    it.gem = bool(it.code) and it.code.strip() in t.gems and not it.ear
    off = end
    for _ in range(n_socketed):
        child, off = parse_item(data, off, t)
        if child.mode != MODE_SOCKET:
            raise ItemParseError(
                f"socketed item at byte {off} is not marked as socketed"
            )
        it.children.append(child)
    return it, off


def _padding(r: BitReader, data: bytes, byte_off: int) -> None:
    """Align to the item's end (once; a second call is a no-op): the padding must be zero."""
    used = r.pos
    r.align()
    if get_bits(data, used, r.pos - used):
        raise ItemParseError(f"item at byte {byte_off}: non-zero padding (out of step)")


def _def(t: Tables, code: str):
    d = t.item(code)
    if d is None:
        raise ItemParseError(f"unknown item code {code.strip()!r} (tables: {t.source})")
    return d


def _read_durability(r: BitReader, it: Item, t: Tables, cols: int) -> None:
    bits, add, _ = _widths(t, STAT_MAXDURABILITY, cols)
    maxd = r.read(bits) - add
    if maxd != 0:
        bits, add, _ = _widths(t, STAT_DURABILITY, cols)
        it.durability = (r.read(bits) - add, maxd)


def _read_full(r: BitReader, it: Item, t: Tables, cols: int) -> int:
    it.cols = cols
    id_bits = stat_id_bits(it.version)
    code = it.code
    d = _def(t, code)
    n_socketed = r.read(3)
    r.read(32)  # GUID
    it.ilvl = r.read(7)
    it.quality = q = r.read(4)
    if r.read_bit():  # multiple graphics
        it.gfx = r.read(3)
    if r.read_bit():  # automagic affix (the base's "auto prefix" group)
        it.automagic = r.read(11)
    if q in (1, 3):
        it.quality_row = r.read(3)
    elif q == 2:
        if t.is_type(code, "char"):
            r.read(1)
            r.read(11)
        if t.is_type(code, "body") and not t.is_type(code, "play"):
            r.read(10)
        if t.is_type(code, "scro") or t.is_type(code, "book"):
            r.read(5)
    elif q == 4:
        it.magic_prefix = r.read(11)
        it.magic_suffix = r.read(11)
    elif q in (6, 8):
        it.rare_names = (r.read(8), r.read(8))
        for _ in range(3):
            if r.read_bit():
                it.rare_prefixes.append(r.read(11))
            if r.read_bit():
                it.rare_suffixes.append(r.read(11))
    elif q == 5:
        it.set_id = r.read(12)
    elif q == 7:
        it.unique_id = r.read(12)
    elif q == 9:  # tempered
        r.read(16)
    else:
        raise ItemParseError(f"invalid item quality {q}")
    if it.flag(FLAG_RUNEWORD):
        it.runeword_id = r.read(16)
    if it.flag(FLAG_EAR):
        it.ear = {"class": r.read(3), "level": r.read(7), "name": _read_name(r)}
    elif it.flag(FLAG_PERSONALIZED):
        it.personalized = _read_name(r)
    if r.read_bit():  # realm data
        r.skip(96)
    if has_unid_rolls(it.version, q, it.flags):
        it.unid_rolls = read_unid_rolls(r)
    if t.is_type(code, "armo"):
        bits, add, _ = _widths(t, STAT_ARMORCLASS, cols)
        it.defense = r.read(bits) - add
        _read_durability(r, it, t, cols)
    elif t.is_type(code, "weap"):
        _read_durability(r, it, t, cols)
    elif t.is_type(code, "gold"):
        r.read(32 if r.read(1) else 12)
    if d.stackable:
        it.quantity = r.read(9)
    if it.flag(FLAG_SOCKETED):
        it.sockets = r.read(_widths(t, STAT_NUMSOCKETS, cols)[0])
    set_mask = r.read(5) if q == 5 else 0
    it.stats = _read_stat_list(r, t, cols, id_bits)
    for n in range(5):
        if set_mask & (1 << n):
            bonus = _read_stat_list(r, t, cols, id_bits)
            it.set_bonus_stats.append(bonus)
            it.set_bonus_slots.append(n)
            it.stats.extend(bonus)
    if it.flag(FLAG_RUNEWORD):
        it.stats.extend(_read_stat_list(r, t, cols, id_bits))
    return n_socketed


@dataclass
class ItemList:
    header: bytes
    items: list[Item]

    def to_bytes(self) -> bytes:
        return (
            self.header
            + len(self.items).to_bytes(2, "little")
            + b"".join(i.to_bytes() for i in self.items)
        )


def parse_item_list(data: bytes, byte_off: int, t: Tables) -> tuple[ItemList, int]:
    header = data[byte_off : byte_off + 2]
    if header != ITEM_HEADER:
        raise ItemParseError(
            f"expected item list header 'JM' at byte {byte_off}, got {header!r}"
        )
    count = int.from_bytes(data[byte_off + 2 : byte_off + 4], "little")
    off = byte_off + 4
    items = []
    for _ in range(count):
        it, off = parse_item(data, off, t)
        items.append(it)
    return ItemList(header=bytes(header), items=items), off


# ---- building new items ---------------------------------------------------

# Format version given to items this library builds: 104, the lowest format PD2's item reader
# takes with the current Save Bits columns (item-format-picks-stat-width-columns; 103 is read with
# the S13 columns, in which desecrator and corruptor are 1 bit) and below 105, so no item it builds
# carries the format-105 block of an unidentified set or unique (D632.2). Until D632.2 it was 103,
# hiimpd2.com's Season 14 exporter's format.
ITEM_VERSION = 104


def _template_flags(
    compact: bool, socketed: bool = False, starter: bool = False
) -> int:
    # identified + bits 23 and 27: what every item has in characters exported by
    # hiimpd2.com's Season 14 planner and kept by the Season 14 game when it re-saved them
    flags = (1 << FLAG_IDENTIFIED) | (1 << 23) | (1 << 27)
    if (
        starter
    ):  # starting gear in a game-made level-1 character has "new" and "starter" set
        flags |= (1 << FLAG_NEW) | (1 << FLAG_STARTER)
    if compact:
        flags |= 1 << FLAG_COMPACT
    if socketed:
        flags |= 1 << FLAG_SOCKETED
    return flags


def max_sockets(t: Tables, code: str, ilvl: int) -> int:
    """ITEMS_GetMaxSockets: ItemTypes MaxSock1 / 25 / 40 by item level, at most gemsockets; and at most
    the base's size (PropertyFunc14). 0 for a code the tables do not know."""
    d = t.item(code)
    if not d:
        return 0
    row = t.type_row.get(d.type.strip(), {})
    col = "MaxSock1" if ilvl <= 25 else "MaxSock25" if ilvl <= 40 else "MaxSock40"
    v = row.get(col)
    return max(
        0, min(_int0(str(v) if v is not None else ""), d.gemsockets, d.width * d.height)
    )


def build_item(
    t: Tables,
    code: str,
    *,
    quantity: int | None = None,
    sockets: int = 0,
    ilvl: int | None = None,
    ethereal: bool = False,
    guid: int = 0,
    starter: bool = False,
) -> Item:
    """Build a plain (normal quality, no stats) item of `code` in the current item format.

    Runes, gems, potions, keys and other simple items, and normal weapons/armour with
    an optional socket count. Types the game only makes magic (rings, amulets, charms,
    jewels) are refused, as are options the base cannot have. Magic, rare, set, unique
    and runeword items are made by copying an existing item instead.

    `ilvl` defaults to 99 (1 for a level-1 character's starting gear): a base made at item level 1 caps its
    sockets at ItemTypes MaxSock1 and its corruptions at the low-level pool, so a new plain Monarch could
    not hold Spirit. Sockets are capped as the game caps them (ITEMS_GetMaxSockets: MaxSock1/25/40 by item
    level, gemsockets; PropertyFunc14: the base's size). An ethereal armour saves its defense raised
    (ethereal_defense), as the game writes it.
    """
    code = code.strip()
    d = t.item(code)
    if d is None:
        raise ValueError(f"unknown item code {code!r}")
    gear = t.is_type(code, "armo") or t.is_type(code, "weap")
    for ty in (d.type, d.type2):
        row = t.type_row.get(ty, {})
        if row.get("Magic", "").strip() == "1" or t.is_type(code, "char"):
            raise ValueError(
                f"{t.item_name(code)} only exists as a magic item; copy an existing one"
            )
    if d.quest and code != CUBE_CODE:
        raise ValueError("quest items are not created")
    eff_ilvl = (1 if starter else 99) if ilvl is None else max(1, min(int(ilvl), 99))
    max_sock = max_sockets(t, code, eff_ilvl) if gear else 0
    if sockets < 0 or (sockets and sockets > max_sock):
        raise ValueError(
            f"{t.item_name(code)} of item level {eff_ilvl} can have at most {max_sock} sockets"
        )
    if ethereal and (not gear or d.nodurability):
        raise ValueError("only weapons and armour with durability can be ethereal")
    if quantity is not None and (
        not d.stackable or not 1 <= quantity <= min(d.maxstack or 511, 511)
    ):
        raise ValueError(f"{t.item_name(code)} does not stack to {quantity}")
    compact = d.compactsave
    if compact and (sockets or ethereal or quantity is not None or gear):
        raise ValueError(f"{t.item_name(code)} is a simple item and takes no options")
    cols = column_set(ITEM_VERSION)
    w = BitWriter()
    w.write_bytes(ITEM_HEADER)
    flags = _template_flags(compact, socketed=sockets > 0, starter=starter)
    if ethereal:
        flags |= 1 << FLAG_ETHEREAL
    w.write(flags, 32)
    w.write(ITEM_VERSION, 10)
    w.write(0, 3)
    w.write(0, 4)
    w.write(0, 4)
    w.write(0, 4)
    w.write(PAGE_INVENTORY, 3)
    w.write_bytes(code.ljust(4).encode("latin-1")[:4])
    if compact:
        w.write(0, 1)  # no realm data
    else:
        w.write(0, 3)  # nothing socketed
        w.write(guid & 0xFFFFFFFF, 32)
        w.write(eff_ilvl, 7)
        w.write(2, 4)  # normal quality
        w.write(0, 1)  # one graphic
        w.write(0, 1)  # no automagic affix
        if t.is_type(code, "body") and not t.is_type(code, "play"):
            w.write(0, 10)
        if t.is_type(code, "scro") or t.is_type(code, "book"):
            w.write(0, 5)
        w.write(0, 1)  # no realm data
        if t.is_type(code, "armo") or t.is_type(code, "weap"):
            if t.is_type(code, "armo"):
                ac = max(d.maxac, 0)
                if ethereal:
                    ac = ethereal_defense(ac)
                bits, add, _ = _widths(t, STAT_ARMORCLASS, cols)
                w.write(ac + add, bits)
            maxd = base_max_durability(d, ethereal)
            bits, add, _ = _widths(t, STAT_MAXDURABILITY, cols)
            w.write(maxd + add, bits)
            if maxd != 0:
                bits, add, _ = _widths(t, STAT_DURABILITY, cols)
                w.write(maxd + add, bits)
        if d.stackable:
            if (
                quantity is None
            ):  # a rune, gem or shard is made as 1; a quiver or tome full
                quantity = 1 if d.spawnstack == 1 else d.maxstack
            w.write(quantity, 9)
        if sockets:
            w.write(sockets, _widths(t, STAT_NUMSOCKETS, cols)[0])
        w.write((1 << stat_id_bits(ITEM_VERSION)) - 1, stat_id_bits(ITEM_VERSION))
    w.align()
    raw = w.getvalue()
    it, end = parse_item(raw, 0, t)
    if end != len(raw):
        raise ItemParseError("built item does not re-parse to its own length")
    return it


def is_gem_or_rune(t: Tables, it: Item) -> bool:
    """A gem or rune: an item with a Gems.txt row (jewels have none; they keep their own stats)."""
    return bool(it.code) and it.code.strip() in t.gems and not it.ear


def compact_raw(it: Item) -> bytes:
    """The bytes of `it` (a gem or rune, full or compact) in the compact form: flags with the compact bit, its
    format, position and code, no realm data. No tables needed, so item keys can use it (ops.item_key)."""
    w = BitWriter()
    w.write_bytes(ITEM_HEADER)
    w.write(it.flags | (1 << FLAG_COMPACT), 32)
    for off, n in (
        (OFF_VERSION, 10),
        (OFF_MODE, 3),
        (OFF_LOCATION, 4),
        (OFF_X, 4),
        (OFF_Y, 4),
        (OFF_PAGE, 3),
    ):
        w.write(get_bits(it.raw, off, n), n)
    w.write_bytes(it.code.encode("latin-1"))
    w.write(0, 1)  # no realm data
    w.align()
    return w.getvalue()


def compact_gem(t: Tables, it: Item) -> Item:
    """`it`, a gem or rune, in the compact form: its flags with the compact bit, its format, position and code,
    then no realm data. A compact item has no stat list, so nothing the game adds to a socketed gem or rune
    can be saved with it (D-owner-2026-12-04-socketed-runes-compact.1). Same layout as the compact runes
    hiimpd2.com's Season 14 exporter wrote, which the game loads and keeps compact when it re-saves."""
    if not is_gem_or_rune(t, it) or it.children:
        raise ValueError(f"{it.code.strip()!r} is not a gem or rune")
    raw = compact_raw(it)
    out, end = parse_item(raw, 0, t)
    if end != len(raw) or out.code != it.code or not out.compact:
        raise ItemParseError("compact gem does not re-parse to itself")
    return out


def compact_socketed_gems(t: Tables, items: list[Item]) -> int:
    """Rewrite every gem and rune sitting in a socket of `items` in the compact form; return how many changed.

    A full (non-compact) gem or rune in a socket keeps a stat list in the save, and the game adds the parent's
    Gems.txt mods to it again each time it loads the character and writes the sum back: measured on
    spizzink_II (2026-12-03), each Shael Rune in a Tomb Reaver saved 0, 40, 60, 100, then 155 (the most
    item_fasterattackrate's Save Bits hold), and the axe showed 760, 860, 935% attack speed instead of 160
    (D-owner-2026-12-04-socketed-runes-compact.1). A compact one saves no stats, so it stays as Gems.txt gives it."""
    n = 0
    for it in items:
        for i, ch in enumerate(it.children):
            if not ch.compact and is_gem_or_rune(t, ch):
                it.children[i] = compact_gem(t, ch)
                n += 1
    return n
