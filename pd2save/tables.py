"""PD2 data tables (the game's own excel .txt files), loaded from a directory.

The directory is filled from the PD2 install's MPQs by `extract_tables` (see
`tables_from_install`), so the editor always uses the tables of the PD2 build
that is installed, never vanilla 1.13c ones.
"""

from __future__ import annotations

import copy
import hashlib
import json
import marshal
import os
import struct
from dataclasses import dataclass, field, fields
from pathlib import Path

EXCEL_FILES = [
    "ItemStatCost.txt",
    "Armor.txt",
    "Weapons.txt",
    "Misc.txt",
    "Skills.txt",
    "UniqueItems.txt",
    "SetItems.txt",
    "Runes.txt",
    "MagicPrefix.txt",
    "MagicSuffix.txt",
    "RarePrefix.txt",
    "RareSuffix.txt",
    "CharStats.txt",
    "Experience.txt",
    "ItemTypes.txt",
    "Levels.txt",
    "Inventory.txt",
    "SkillDesc.txt",
    "Gems.txt",
    "Properties.txt",
    "MonType.txt",
    "MonStats.txt",
    "Colors.txt",
    "Hireling.txt",
    # read only by the game-data lookups (pd2save/gamedata), on first use
    "CubeMain.txt",
    "TreasureClassEx.txt",
    "ItemRatio.txt",
    "MonLvl.txt",
    "SuperUniques.txt",
    "Sets.txt",
    "DifficultyLevels.txt",
    "WeaponClass.txt",
    "MonProp.txt",
    "MonUMod.txt",
    "PlrMode.txt",
    "PlrType.txt",
    "States.txt",
    "MonStats2.txt",
    "MonSeq.txt",
    # the items a summon wears (pd2save/summons, Forge #345), on first use
    "MonEquip.txt",
    # read only by the skill details' missile lines (pd2save/skillinfo), on first use
    "Missiles.txt",
    # superior items' bonus and the bases' automagic affix (item reader, editor and forge)
    "QualityItems.txt",
    "AutoMagic.txt",
    # how many potions a belt holds (item_add into a belt, D444.3), on first use
    "Belts.txt",
    # read only by the skill details' missile lines (pd2save/skillinfo), on first use
    "Missiles.txt",
    # the objects' OperateFn and classes, for checking the game code against (D606.1); no tool reads it yet
    "Objects.txt",
    # the element types, whose row order is the number a Skills.txt EType parses to (sheet.ELEM_TYPES is
    # tested against it, D793.1); no tool reads it
    "ElemTypes.txt",
    # the bases a gamble window picks from (D2Common 6FDC2C50), read only by the gambling odds (pd2save/gamedata/gamble,
    # D1030.1), on first use
    "Gamble.txt",
    # PD2's sounds with its added Sound Group column, which sets a sound's volume (D1074.2); no tool reads it
    "Sounds.txt",
]
# Other game files extracted with the tables: (path in the MPQs, file name in the table folder).
# AnimData.d2 holds every player/monster animation's frames per direction and speed
# (breakpoints); PD2's own copy is in pd2assets.mpq.
OTHER_FILES = [("data\\global\\AnimData.d2", "AnimData.d2")]
REQUIRED = [
    "ItemStatCost.txt",
    "Armor.txt",
    "Weapons.txt",
    "Misc.txt",
    "Skills.txt",
    "ItemTypes.txt",
]
TBL_FILES = ["string.tbl", "expansionstring.tbl", "patchstring.tbl"]

CLASSES = [
    "Amazon",
    "Sorceress",
    "Necromancer",
    "Paladin",
    "Barbarian",
    "Druid",
    "Assassin",
]
CLASS_CODES = ["ama", "sor", "nec", "pal", "bar", "dru", "ass"]


def copied(x):
    """A deep copy of a kept answer made of plain values (dicts, lists, strings, numbers): marshal's round
    trip, several times faster than copy.deepcopy, which the planner paid on every candidate (D890.1);
    deepcopy when it holds anything else."""
    try:
        return marshal.loads(marshal.dumps(x))
    except ValueError:
        return copy.deepcopy(x)


def read_txt(
    path: Path, keep_blank: bool = False
) -> tuple[list[str], list[dict[str, str]]]:
    """Rows of an excel .txt. keep_blank keeps empty rows (except trailing ones) so that
    row numbers stay what the game indexes; otherwise empty lines are dropped."""
    text = path.read_bytes().decode("latin-1")
    lines = text.splitlines()
    if keep_blank:
        while len(lines) > 1 and lines[-1].strip("\t ") == "":
            lines.pop()
    else:
        lines = [ln for ln in lines if ln.strip("\t ") != ""]
    header = lines[0].split("\t")
    # a header named twice (Armor.txt's mindam/maxdam: the boots' kick and shields' smite damage,
    # then an unused pair left 0) keeps its first column, as the game's data is there
    first = [i for i, h in enumerate(header) if h and h not in header[:i]]
    rows = []
    for ln in lines[1:]:
        cells = ln.split("\t")
        rows.append({header[i]: (cells[i] if i < len(cells) else "") for i in first})
    return header, rows


def _int(v: str, default: int = 0) -> int:
    try:
        return int(v.strip()) if v and v.strip() else default
    except ValueError:
        return default


def read_tbl(data: bytes) -> dict[str, str]:
    """Parse a D2 .tbl string table (key -> string)."""
    out: dict[str, str] = {}
    if len(data) < 21:
        return out
    _crc, num_idx, _hash_size = struct.unpack_from("<HHI", data, 0)
    hash_size = _hash_size
    base = 21
    hash_start = base + num_idx * 2
    for h in range(hash_size):
        off = hash_start + h * 17
        if off + 17 > len(data):
            break
        used, _idx, _hv, key_off, val_off, _vlen = struct.unpack_from(
            "<BHIIIH", data, off
        )
        if not used:
            continue
        try:
            k_end = data.index(b"\0", key_off)
            v_end = data.index(b"\0", val_off)
        except ValueError:
            continue
        key = data[key_off:k_end].decode("latin-1")
        val = data[val_off:v_end].decode("latin-1")
        out.setdefault(key, val)
    return out


def read_tbl_texts(data: bytes) -> list[str]:
    """The texts of a .tbl in string-index order, as the game reads a string by its index (D2Lang 10003,
    the index list after the 21-byte header points at hash slots). A key that repeats ('x', 'X', merca239)
    has one hash slot per index, each with its own text, so this keeps every one; `read_tbl` keeps one
    text per key (D1212.1). An index whose slot is unused or out of the file reads ""."""
    if len(data) < 21:
        return []
    _crc, num_idx, hash_size = struct.unpack_from("<HHI", data, 0)
    base = 21
    hash_start = base + num_idx * 2
    texts = []
    for i in range(num_idx):
        if base + 2 * i + 2 > len(data):
            break
        slot = struct.unpack_from("<H", data, base + 2 * i)[0]
        off = hash_start + slot * 17
        if slot >= hash_size or off + 17 > len(data):
            texts.append("")
            continue
        used, _idx, _hv, _key_off, val_off, _vlen = struct.unpack_from(
            "<BHIIIH", data, off
        )
        try:
            texts.append(
                data[val_off : data.index(b"\0", val_off)].decode("latin-1")
                if used
                else ""
            )
        except ValueError:
            texts.append("")
    return texts


def read_tbl_keys(data: bytes) -> list[str]:
    """The keys of a .tbl in string-index order (the index list after the 21-byte header points
    at hash slots). The game numbers strings this way: a Hireling.txt NameFirst key names the
    first of a run of consecutive indexes (D2MOO SUnitNpc.cpp, wNameFirst + i)."""
    if len(data) < 21:
        return []
    _crc, num_idx, hash_size = struct.unpack_from("<HHI", data, 0)
    base = 21
    hash_start = base + num_idx * 2
    keys = []
    for i in range(num_idx):
        if base + 2 * i + 2 > len(data):
            break
        slot = struct.unpack_from("<H", data, base + 2 * i)[0]
        off = hash_start + slot * 17
        if slot >= hash_size or off + 17 > len(data):
            keys.append("")
            continue
        used, _idx, _hv, key_off, _val_off, _vlen = struct.unpack_from(
            "<BHIIIH", data, off
        )
        try:
            keys.append(
                data[key_off : data.index(b"\0", key_off)].decode("latin-1")
                if used
                else ""
            )
        except ValueError:
            keys.append("")
    return keys


@dataclass
class StatDef:
    id: int
    name: str
    csv_bits: int
    val_shift: int
    save_bits: int
    save_add: int
    param_bits: int
    encode: int
    descfunc: int
    # Item save widths per column set: {set: (bits, add, param bits)}. Set 0 = the current
    # "Save Bits" columns; 2 = the "... S12" columns; 3 = the "... S13" columns of PD2's
    # own ItemStatCost.txt. Which set an item uses depends on its format version
    # (see items.column_set).
    sets: dict = field(default_factory=dict)
    # Tooltip columns of ItemStatCost.txt (how the game describes the stat on an item).
    descpriority: int = 0
    descval: int = 0
    descstrpos: str = ""
    descstrneg: str = ""
    descstr2: str = ""
    dgrp: int = 0
    dgrpfunc: int = 0
    dgrpval: int = 0
    dgrpstrpos: str = ""
    dgrpstrneg: str = ""
    dgrpstr2: str = ""
    op: int = 0
    op_param: int = 0
    op_base: str = ""


@dataclass
class ItemDef:
    code: str
    name: str
    kind: str  # armor | weapon | misc
    type: str
    type2: str
    width: int
    height: int
    stackable: bool
    maxstack: int
    compactsave: bool
    minac: int
    maxac: int
    durability: int
    nodurability: bool
    gemsockets: int
    namestr: str
    levelreq: int
    quest: bool = False
    questdiffcheck: bool = False
    reqstr: int = 0
    reqdex: int = 0
    twohanded: bool = (
        False  # Weapons.txt "2handed" (D2MOO ITEMS_CheckWeaponIfTwoHanded)
    )
    mindam: int = 0
    maxdam: int = 0
    # Armor.txt mindam/maxdam: a boot's kick damage, a shield's smite damage (Forge #282)
    armor_mindam: int = 0
    armor_maxdam: int = 0
    armor_strbonus: int = 0  # Armor.txt StrBonus/DexBonus (a boot's kick damage bonus)
    armor_dexbonus: int = 0
    twohandmindam: int = 0
    twohandmaxdam: int = 0
    # Inventory graphics (DC6 files in data/global/items, no extension): the plain one,
    # and the base's graphics for its unique and set versions (used when the
    # UniqueItems/SetItems row has no invfile of its own).
    invfile: str = ""
    uniqueinvfile: str = ""
    setinvfile: str = ""
    # Which Gems.txt mods a socketed gem or rune gives this item (0 weapon, 1 helm/armor,
    # 2 shield), the item's inventory colour-map file (InvTrans, 1-8; 0 = none) and its
    # missile damage (throwing weapons).
    gemapplytype: int = 0
    invtrans: int = 0
    minmisdam: int = 0
    maxmisdam: int = 0
    # The base's normal / exceptional / elite codes (normcode, ubercode, ultracode): an upgraded
    # unique or set item keeps its row, whose code is the base it was before the upgrade.
    tiers: tuple = ()
    # Quality level ("level") and "magic lvl" of the base: the affix level of a magic, rare or
    # crafted item is worked out from them and the item level (item forge, DECISIONS 44).
    qlvl: int = 0
    magiclvl: int = 0
    # Armor/Weapons/Misc "nameable": Anya can personalize the base (D2MOO D2Common Items.cpp
    # ITEMS_IsPersonalizable reads it as nNameable).
    nameable: bool = False
    # Armor/Weapons/Misc "auto prefix": the AutoMagic.txt group the base's automagic affix is rolled
    # from (D2MOO ItemsTbls.cpp reads it as wAutoPrefix; 0 = none).
    auto_prefix: int = 0
    # Armor/Weapons/Misc "spawnstack": how many a freshly made stack holds (1 for runes, gems,
    # shards and Uber keys; a full quiver or tome otherwise). 0 = unknown (a full stack).
    spawnstack: int = 0


@dataclass
class Tables:
    stats_by_id: dict[int, StatDef] = field(default_factory=dict)
    stats_by_name: dict[str, StatDef] = field(default_factory=dict)
    items: dict[str, ItemDef] = field(default_factory=dict)
    skills: dict[int, dict[str, str]] = field(default_factory=dict)
    skilldesc: dict[str, dict[str, str]] = field(
        default_factory=dict
    )  # SkillDesc.txt by its skilldesc key
    uniques: list[dict[str, str]] = field(default_factory=list)
    sets: list[dict[str, str]] = field(default_factory=list)
    runes: list[dict[str, str]] = field(default_factory=list)
    charstats: list[dict[str, str]] = field(default_factory=list)
    experience: list[int] = field(
        default_factory=list
    )  # experience[L-1] = exp at the start of level L
    max_lvl: int = 99
    strings: dict[str, str] = field(default_factory=dict)
    tbl_keys: dict[str, list[str]] = field(
        default_factory=dict
    )  # .tbl file -> keys by string index
    tbl_texts: dict[str, list[str]] = field(
        default_factory=dict
    )  # .tbl file -> texts by string index (D1212.1)
    type_equiv: dict[str, tuple[str, ...]] = field(
        default_factory=dict
    )  # ItemTypes.txt Code -> Equiv1/2
    type_row: dict[str, dict[str, str]] = field(default_factory=dict)
    waypoints: list[tuple[int, int, str]] = field(
        default_factory=list
    )  # (waypoint no, act 0-4, name)
    inventory: dict[str, tuple[int, int]] = field(
        default_factory=dict
    )  # Inventory.txt class -> grid
    inventory_rows: dict[str, dict[str, str]] = field(
        default_factory=dict
    )  # Inventory.txt class -> row
    # Affix tables, one entry per row in file order, the "Expansion" row included. A saved magic
    # prefix or suffix id n is record n - 1 of the table as the game compiles it, without that
    # row (D683.1): use magic_affix(), which maps it, rather than indexing these lists by id.
    magic_prefixes: list[dict[str, str]] = field(default_factory=list)
    magic_suffixes: list[dict[str, str]] = field(default_factory=list)
    rare_prefixes: list[dict[str, str]] = field(default_factory=list)
    rare_suffixes: list[dict[str, str]] = field(default_factory=list)
    gems: dict[str, dict[str, str]] = field(
        default_factory=dict
    )  # Gems.txt by item code
    properties: dict[str, dict[str, str]] = field(
        default_factory=dict
    )  # Properties.txt by code
    montypes: list[dict[str, str]] = field(
        default_factory=list
    )  # MonType.txt rows (row = id)
    colors: list[str] = field(default_factory=list)  # Colors.txt codes (row = id)
    hirelings: list[dict[str, str]] = field(
        default_factory=list
    )  # Hireling.txt rows (empty if absent)
    # QualityItems.txt rows (row = the 3-bit index a superior item saves) and AutoMagic.txt rows,
    # blank rows kept (a saved automagic id n is row n - 1, see `automagic_row`)
    quality_items: list[dict[str, str]] = field(default_factory=list)
    automagic: list[dict[str, str]] = field(default_factory=list)
    monstats_path: str = ""  # MonStats.txt, read on first use
    _monstats: dict | None = None
    _extra: dict = field(default_factory=dict)  # extra() cache
    source: str = ""
    label: str = ""
    # The process-wide table set this one shares its parsed data with (`shared_tables`, D983.1), None for a
    # set of its own (`load_tables`, what every service loads). The base never refers back to a set made from it.
    _base: "Tables | None" = field(default=None, repr=False, compare=False)

    # ---- lookups -------------------------------------------------------
    def extra(self, fname: str, keep_blank: bool = False) -> list[dict[str, str]]:
        """Rows of another table of the same folder (CubeMain.txt, TreasureClassEx.txt ...), read
        on first use and kept. keep_blank as read_txt. [] when the folder has no such file."""
        if self._base is not None:
            return self._base.extra(fname, keep_blank)
        key = (fname, keep_blank)
        if key not in self._extra:
            p = Path(self.source) / fname if self.source else None
            self._extra[key] = read_txt(p, keep_blank)[1] if p and p.exists() else []
        return self._extra[key]

    def extra_bytes(self, fname: str) -> bytes | None:
        """A non-table file of the same folder (AnimData.d2), None when it is not there."""
        p = Path(self.source) / fname if self.source else None
        return p.read_bytes() if p and p.exists() else None

    def item(self, code: str) -> ItemDef | None:
        return self.items.get(code.strip())

    def belt_boxes(self, belt_code: str | None) -> int | None:
        """How many potions fit in the belt slots with belt `belt_code` worn (None: no belt): Belts.txt
        numboxes of the row the belt's Armor.txt "belt" column numbers ("Expansion" rows are not counted,
        as the game's loader skips them), the "default" row with no belt. None when Belts.txt is not in
        the folder (D444.3)."""
        rows = [
            r
            for r in self.extra("Belts.txt")
            if r.get("name", "").strip().lower() != "expansion"
        ]
        if not rows:
            return None
        if belt_code:
            arm = self._index("Armor.txt", "code").get(belt_code.strip().lower())
            try:
                row = rows[int((arm or {}).get("belt", "").strip())]
            except (ValueError, IndexError):
                return None
        else:
            row = next(
                (r for r in rows if r.get("name", "").strip().lower() == "default"),
                None,
            )
        try:
            return int(row["numboxes"]) if row else None
        except (KeyError, ValueError):
            return None

    def beltable(self, code: str) -> bool:
        """ItemTypes.txt Beltable of the item's own type: whether it can go in the belt slots."""
        d = self.item(code)
        row = (
            self._index("ItemTypes.txt", "Code").get(d.type.strip().lower())
            if d
            else None
        )
        return bool(row) and row.get("Beltable", "").strip() == "1"

    def is_type(self, code: str, target: str) -> bool:
        """True if item `code` is of ItemTypes type `target`, following Equiv1/Equiv2
        the way the game does (so a helm is 'armo', a small charm is 'char')."""
        memo = self._extra.get(
            "_is_type"
        )  # kept per Tables: asked many thousand times a sheet (D357.1)
        if memo is None:
            memo = self._extra["_is_type"] = {}
        hit = memo.get((code, target))
        if hit is None:
            hit = memo[(code, target)] = self._is_type(code, target)
        return hit

    def _is_type(self, code: str, target: str) -> bool:
        d = self.item(code)
        if d is None:
            return False
        todo, seen = [d.type, d.type2], set()
        while todo:
            ty = todo.pop()
            if not ty or ty in seen:
                continue
            if ty == target:
                return True
            seen.add(ty)
            todo.extend(self.type_equiv.get(ty, ()))
        return False

    def color_index(self, code: str) -> int:
        """Row of a Colors.txt code ("dgld" -> 16), -1 when empty or unknown."""
        code = (code or "").strip()
        return self.colors.index(code) if code in self.colors else -1

    def monster_type_name(self, idx: int) -> str:
        """MonType.txt row `idx` as the game names it (strplur string), else its type key."""
        if not 0 <= idx < len(self.montypes):
            return f"monster type #{idx}"
        r = self.montypes[idx]
        key = r.get("strplur", "").strip()
        text = self.strings.get(key) if key else None
        return (text or r.get("type", "").strip() or f"monster type #{idx}").rstrip(
            "\n"
        )

    def monster_name(self, hc_idx: int) -> str:
        """The MonStats.txt row of monster class `hc_idx` (the row number without the "Expansion" divider, not
        hcIdx, D1257.1), by its NameStr string (else its Id)."""
        if self._monstats is None and self._base is not None:
            self._base.monster_name(0)
            self._monstats = self._base._monstats
        if self._monstats is None:
            self._monstats = {}
            if self.monstats_path and Path(self.monstats_path).exists():
                _, rows = read_txt(Path(self.monstats_path))
                rows = [
                    r for r in rows if r.get("Id", "").strip() != "Expansion"
                ]  # class ids (D1257.1)
                for i, r in enumerate(rows):
                    self._monstats[i] = (
                        r.get("NameStr", "").strip(),
                        r.get("Id", "").strip(),
                    )
        name_key, ident = self._monstats.get(hc_idx, ("", ""))
        text = self.strings.get(name_key) if name_key else None
        return (text or ident or f"monster #{hc_idx}").rstrip("\n")

    def _index(self, fname: str, column: str) -> dict[str, dict[str, str]]:
        """Rows of an extra() table by one column (lower case, first row wins), built once."""
        if self._base is not None:
            return self._base._index(fname, column)
        key = ("index", fname, column)
        if key not in self._extra:
            idx: dict[str, dict[str, str]] = {}
            for r in self.extra(fname):
                idx.setdefault(r.get(column, "").strip().lower(), r)
            self._extra[key] = idx
        return self._extra[key]

    def missile(self, name: str) -> dict[str, str] | None:
        """The Missiles.txt row named `name` (its Missile column, as SkillDesc.txt descmissile1-3
        and the miss('name'.code) calc name it; case is ignored), None if there is none."""
        return (
            self._index("Missiles.txt", "Missile").get((name or "").strip().lower())
            if name
            else None
        )

    def monster(self, ident: str) -> dict[str, str] | None:
        """The MonStats.txt row whose Id is `ident` (as Skills.txt `summon` names it: "ClayGolem"
        for the row "claygolem", so case is ignored), None if there is none."""
        return (
            self._index("MonStats.txt", "Id").get((ident or "").strip().lower())
            if ident
            else None
        )

    def monster_rows(self) -> list[dict[str, str]]:
        """MonStats.txt's rows as the game numbers its monster classes: in file order without the "Expansion"
        divider, so a row's place here is its class id. Not hcIdx, which on build d966904eb5022c2e leaves the row
        number from class 1198 fallen1Nakrul on (D1253.2, D1257.1)."""
        if self._base is not None:
            return self._base.monster_rows()
        key = ("monster_rows",)
        if key not in self._extra:
            rows = [
                r
                for r in self.extra("MonStats.txt")
                if r.get("Id", "").strip() != "Expansion"
            ]
            self._extra[key] = rows
            self._extra[("monster_class",)] = {id(r): i for i, r in enumerate(rows)}
            by_id: dict[str, int] = {}
            for i, r in enumerate(rows):
                by_id.setdefault(r.get("Id", "").strip().lower(), i)
            self._extra[("monster_class_id",)] = by_id
        return self._extra[key]

    def monster_class(self, row: dict[str, str] | None) -> int:
        """The game's class id of a MonStats.txt row (its place in monster_rows): the row itself, else a copy of
        one by its Id (first row with that Id); -1 for none."""
        if self._base is not None:
            return self._base.monster_class(row)
        if row is None:
            return -1
        self.monster_rows()
        cid = self._extra[("monster_class",)].get(id(row))
        if cid is None:
            ident = str(row.get("Id", "")).strip().lower()
            cid = (
                self._extra[("monster_class_id",)].get(ident, -1)
                if ident and ident != "expansion"
                else -1
            )
        return cid

    def monster_by_class(self, class_id: int) -> dict[str, str] | None:
        """The MonStats.txt row of the game's monster class `class_id`, None past the table."""
        rows = self.monster_rows()
        return (
            rows[class_id]
            if isinstance(class_id, int) and 0 <= class_id < len(rows)
            else None
        )

    def string_run(self, first: str, last: str) -> list[str] | None:
        """The strings from key `first` to key `last` by string index, as the game reads a run such
        as a Hireling.txt NameFirst..NameLast. The game looks a key up in patchstring, then
        expansionstring, then string.tbl, so the first of those files holding both keys in order
        is used. None if no loaded file has the run. Each name is the text at its index, not its key's
        text: S14's Act 2 run holds merca239 at patchstring 12804 "Lharhad", a key also at 11021 "Jarulf"
        (D1212.2)."""
        for tbl in reversed(TBL_FILES):
            keys = self.tbl_keys.get(tbl) or []
            try:
                i, j = keys.index(first), keys.index(last)
            except ValueError:
                continue
            if i <= j:
                texts = self.tbl_texts.get(tbl) or []
                if len(texts) > j:
                    return texts[i : j + 1]
                return [self.strings.get(k, k) for k in keys[i : j + 1]]
        return None

    def item_name(self, code: str) -> str:
        d = self.item(code)
        if not d:
            return code.strip()
        return self.strings.get(d.namestr) or self.strings.get(d.code) or d.name

    def stat(self, ident: int | str) -> StatDef | None:
        if isinstance(ident, int):
            return self.stats_by_id.get(ident)
        return self.stats_by_name.get(ident)

    def unique_name(self, idx: int) -> str:
        if 0 <= idx < len(self.uniques):
            n = self.uniques[idx].get("index", "")
            return self.strings.get(n, n)
        return f"unique #{idx}"

    def set_name(self, idx: int) -> str:
        if 0 <= idx < len(self.sets):
            n = self.sets[idx].get("index", "")
            return self.strings.get(n, n)
        return f"set item #{idx}"

    def magic_affix_row(self, suffix: bool, idx: int) -> int | None:
        """The row of magic_suffixes / magic_prefixes that a saved affix id names, None for 0 or an id
        past the table. D2Common looks an id up 1-based in the table as Fog compiles it, which drops
        the "Expansion" row (D683.1, brain entry saved-magic-affix-ids-name-compiled-rows): id n is
        record n - 1, so raw row n - 1 before the Expansion row and raw row n after it."""
        rows = self.magic_suffixes if suffix else self.magic_prefixes
        key = "_affix_expansion_row_" + ("suf" if suffix else "pre")
        exp = self.__dict__.get(key)
        if exp is None or exp[0] is not rows:
            at = next(
                (
                    i
                    for i, r in enumerate(rows)
                    if r.get("Name", "").strip() == "Expansion"
                ),
                len(rows),
            )
            exp = self.__dict__[key] = (rows, at)
        if idx < 1:
            return None
        row = idx - 1 if idx - 1 < exp[1] else idx
        return row if row < len(rows) else None

    def magic_affix(self, suffix: bool, idx: int) -> dict[str, str] | None:
        """The MagicSuffix or MagicPrefix row of a saved affix id (magic_affix_row), None when there is
        none or it has no name."""
        row = self.magic_affix_row(suffix, idx)
        rows = self.magic_suffixes if suffix else self.magic_prefixes
        if row is not None and rows[row].get("Name", "").strip():
            return rows[row]
        return None

    def magic_affix_name(self, suffix: bool, idx: int) -> str:
        row = self.magic_affix(suffix, idx)
        if row is None:
            return ""
        n = row["Name"].strip()
        return self.strings.get(n, n)

    def quality_item(self, idx: int) -> dict[str, str] | None:
        """QualityItems.txt row of a superior item's saved index (D2MOO DATATBLS_GetQualityItemsTxtRecord)."""
        if (
            0 <= idx < len(self.quality_items)
            and self.quality_items[idx].get("mod1code", "").strip()
        ):
            return self.quality_items[idx]
        return None

    def automagic_row(self, aid: int) -> dict[str, str] | None:
        """AutoMagic.txt row of a saved automagic id. The game reads the 11 bits, adds the offset of
        the automagic part of its one affix table (suffixes, prefixes, automagic) and looks the result
        up 1-based (D2MOO D2Common Items.cpp ITEMS_DecodeItemBitstreamComplete, ItemsTbls.cpp
        DATATBLS_GetMagicAffixTxtRecord), so id n is AutoMagic.txt row n - 1 (for every save file of
        version 90 or later, which is all of 1.10+). Checked on real items: 39 = Splashing on melee
        weapons, 41 = Stabbing."""
        if (
            0 < aid <= len(self.automagic)
            and self.automagic[aid - 1].get("Name", "").strip()
        ):
            return self.automagic[aid - 1]
        return None

    def automagic_name(self, aid: int) -> str:
        row = self.automagic_row(aid)
        if row is None:
            return ""
        n = row["Name"].strip()
        return self.strings.get(n, n)

    def rare_name_row(self, idx: int) -> dict[str, str] | None:
        """Row for a rare/crafted name id. The ids index one list: [none] + RareSuffix rows +
        RarePrefix rows (checked on the fixture items: (156, 1) reads "Beast Bite")."""
        both = self.rare_suffixes + self.rare_prefixes
        if 0 < idx <= len(both):
            return both[idx - 1]
        return None

    def rare_name(self, idx: int) -> str:
        row = self.rare_name_row(idx)
        if row is None:
            return ""
        n = row.get("name", "").strip()
        if n in self.strings:
            return self.strings[n]
        return n[:1].upper() + n[1:]

    @staticmethod
    def runeword_number(row: dict[str, str]) -> int | None:
        """N of a Runes.txt row named "RunewordN"; None for PD2's rows with other names."""
        n = row.get("Name", "").strip()
        if n.startswith("Runeword") and n[8:].isdigit():
            return int(n[8:])
        return None

    @staticmethod
    def runeword_save_id_vanilla(number: int) -> int:
        """The 16-bit id the game saves for "Runeword<number>" when that key is not in patchstring.tbl:
        0x5000 + number + 26, or + 25 above 75 (expansionstring.tbl index 20000 + 506 + number).
        Checked on the fixtures: the Season 14 game re-saved hiimpd2's exports with exactly these ids
        (Runeword13 Call to Arms = 20519, 27 Dragon = 20533, 60 Infinity = 20566, 62 Insight = 20568,
        75 Lore = 20581, 130 Spirit = 20635, 133 Stealth = 20638); the low 12 bits are dschu012/d2s's
        rule (src/data/parser.ts, _readRunewords)."""
        return 0x5000 + (number + 26 if number <= 75 else number + 25)

    def string_at(self, index: int) -> str | None:
        """The text the game reads by string `index` (D2Lang 10003): string.tbl from 0, patchstring.tbl from
        10000, expansionstring.tbl from 20000, as `string_index` numbers them. The text stored at that index,
        not the text of its key: a repeated key ('X' at expansionstring 22745 is "Ethereal (Cannot be
        Repaired)", while `strings['X']` is "Game Queue") keeps each of its texts (D1212.1). None when the
        file is not loaded or has no such index."""
        if index is None or index < 0:
            return None
        tbl, base = (
            ("string.tbl", 0)
            if index < 10000
            else ("patchstring.tbl", 10000)
            if index < 20000
            else ("expansionstring.tbl", 20000)
        )
        texts = self.tbl_texts.get(tbl) or []
        return texts[index - base] if index - base < len(texts) else None

    def string_index(self, key: str) -> int | None:
        """D2Lang's index of a string key: patchstring.tbl 10000 + i, then expansionstring.tbl 20000 + i,
        then string.tbl i (the game looks a key up in that order; d2s's Delirium special case 2718 is
        10910 & 0xFFF, and "Runeword22" is patchstring index 910). None if no loaded file has it."""
        if not key:
            return None
        idx = self.__dict__.get("_string_index")
        if idx is None:
            idx = {}
            for tbl, base in (
                ("string.tbl", 0),
                ("expansionstring.tbl", 20000),
                ("patchstring.tbl", 10000),
            ):
                for i, k in enumerate(self.tbl_keys.get(tbl) or []):
                    if k:
                        idx.setdefault((tbl, k), base + i)
            self.__dict__["_string_index"] = idx
        for tbl in ("patchstring.tbl", "expansionstring.tbl", "string.tbl"):
            if (tbl, key) in idx:
                return idx[(tbl, key)]
        return None

    def runeword_save_id(self, row: dict[str, str] | int) -> int | None:
        """The 16-bit runeword id the game saves for a Runes.txt row: the row's wStringId, D2LANG_GetTblIndex
        of its Name key (D2MOO D2Common DataTbls/ItemsTbls.cpp DATATBLS_LoadRunesTxt; Items.cpp writes
        ITEMS_GetRunesTxtRecordFromItem(pItem)->wStringId in 16 bits). PD2's own rows ("Ferocity",
        "Loyalty Spear") and the vanilla keys PD2 re-declares (Runeword22 Delirium, 40, 97, 171) are in
        patchstring.tbl, so they save as 10000 + their index there; the other "RunewordN" rows as
        `runeword_save_id_vanilla` (checked on game-saved items; expansionstring.tbl is not needed).
        An int is read as N of "RunewordN". None when the key is in no loaded string table."""
        key = f"Runeword{row}" if isinstance(row, int) else row.get("Name", "").strip()
        si = self.string_index(key)
        if si is not None and 10000 <= si < 20000:
            return si
        n = key[8:] if key.startswith("Runeword") else ""
        if n.isdigit():
            return self.runeword_save_id_vanilla(int(n))
        return self.string_index(key)

    def runeword_row(self, rid: int) -> dict[str, str] | None:
        """The Runes.txt row of a saved runeword id (the first, for PD2's repeated rows). An id written
        before ids were taken from the string tables (0x5000 + the vanilla rule for a key that is in
        patchstring.tbl) is still found. Kept per Tables (D894.3)."""
        memo = self._extra.setdefault("_runeword_row", {})
        if rid not in memo:
            memo[rid] = self._runeword_row(rid)
        return memo[rid]

    def _runeword_row(self, rid: int) -> dict[str, str] | None:
        for r in self.runes:
            if self.runeword_save_id(r) == rid:
                return r
        for r in self.runes:
            n = self.runeword_number(r)
            if n is not None and self.runeword_save_id_vanilla(n) == rid:
                return r
        return None

    def runeword_name(self, rid: int) -> str:
        r = self.runeword_row(rid)
        if r is not None:
            n = r.get("Name", "")
            return self.strings.get(n) or r.get("Rune Name", "").strip() or n
        return f"runeword #{rid}"

    def class_skills(self, class_id: int) -> list[tuple[int, str]]:
        """The class's skill ids in save order (ascending id within charclass). Kept per Tables (D890.1)."""
        key = ("_class_skills", class_id)
        if key not in self._extra:
            code = CLASS_CODES[class_id]
            ids = sorted(
                i for i, r in self.skills.items() if r.get("charclass", "") == code
            )
            self._extra[key] = tuple((i, self.skill_name(i)) for i in ids)
        return list(self._extra[key])

    def skill_desc(self, sid: int) -> dict[str, str]:
        """The skill's SkillDesc.txt row (empty if it has none). The key is matched without case
        when it has no exact match: PD2's Skills.txt names Blade Dance's row "blade dance" and
        SkillDesc.txt "Blade Dance", the only row it can mean (pd2.tools links them the same way;
        D319.1)."""
        r = self.skills.get(sid) or {}
        key = r.get("skilldesc", "").strip()
        row = self.skilldesc.get(key)
        if row is None and key:
            low = key.lower()
            row = next((v for k, v in self.skilldesc.items() if k.lower() == low), None)
        return row or {}

    def skill_on_tree(self, sid: int) -> bool:
        d = self.skill_desc(sid)
        return (
            1 <= _int(d.get("SkillPage", "")) <= 3
            and _int(d.get("SkillRow", "")) >= 1
            and _int(d.get("SkillColumn", "")) >= 1
        )

    def skill_name(self, sid: int) -> str:
        """The name the game shows: SkillDesc.txt `str name` for a skill on the tree (Skills.txt
        `skill` is an internal name: "Wearwolf", "AmpDmg", "Fire Trauma" for Fire Blast). Skills
        off the tree keep the internal one, since PD2 points their `str name` at other skills'
        strings (Shattering Arrow -> "Freezing Arrow", helper skills -> "Attack").

        The strings are the game's three tables, patchstring.tbl over expansionstring.tbl over string.tbl
        (`load_tables`): a table set made by `extract_tables` holds all three, so "Wearbear" reads
        "Werebear" and "Fire Trauma" "Fire Blast" (D438.1). Where a set has only patchstring.tbl (the test
        fixture), a vanilla skill's name string is not in it and the
        name falls back to Skills.txt `skill`. For most that is the game's name ("Fire Arrow"); where a
        class skill on the tree falls back and its SkillDesc.txt row key is another word than that name, the
        key with capitals is the game's name: "amplify damage" -> "Amplify Damage" for AmpDmg,
        "lower resist" -> "Lower Resist" for LowRes (D426.1, D395.2's rule moved here). Display only:
        lookups stay on the Skills.txt name. A skill of no class
        (monster and mercenary copies sharing the row: "Baal Lowres", "A4 AmpDmg") is not named by that
        rule. On the tree it reads its row's `str name` string where the tables have one, like any skill
        (an item's BattleOrdersCTA is "Battle Orders" on a full set), else keeps its own name; off the
        tree it keeps its own name ("AmpDmg Proc" for row 442). The lines of an item name such a skill
        through `item_skill_name`."""
        r = self.skills.get(sid)
        if not r:
            return f"skill #{sid}"
        on_tree = self.skill_on_tree(sid)
        if on_tree:
            n = self.strings.get(self.skill_desc(sid).get("str name", "").strip())
            if n:
                return n
        key = r.get("skilldesc", "")
        n = self.strings.get("skillname" + str(sid))
        if n:
            return n
        name, desc = r.get("skill", "").strip(), key.strip()
        if (
            on_tree
            and r.get("charclass", "").strip()
            and name
            and desc
            and name.lower() != desc.lower()
        ):
            return " ".join(w.capitalize() for w in desc.split())
        return r.get("skill", key)

    def item_skill_name(self, sid: int) -> str:
        """The name an item's property line shows for a skill. A skill of no class that is off the
        tree reads its SkillDesc.txt row's `str name` string where the tables have one: "AmpDmg Proc"
        is Amplify Damage, "LowRes Proc" Lower Resist, "Iron Maiden Proc" Iron Maiden, "Phasing
        SelfAura" Phasing. Every other skill keeps `skill_name`."""
        r = self.skills.get(sid)
        if r and not r.get("charclass", "").strip() and not self.skill_on_tree(sid):
            n = self.strings.get(self.skill_desc(sid).get("str name", "").strip())
            if n:
                return n
        return self.skill_name(sid)

    def skill_tree(self, class_id: int) -> dict:
        """Where the game draws each of the class's skills on its skill tree.

        From SkillDesc.txt (row named by the skill's Skills.txt `skilldesc`): SkillPage 1-3 is
        the tab, SkillRow/SkillColumn the slot, IconCel the frame in the class's icon file.
        Prerequisites are Skills.txt reqskill1-3 (skill names, the `skill` column). Tab names
        are CharStats.txt StrSkillTab<page> strings ("+%d to Bow and Crossbow Skills") without
        the "+%d to " part. Skills with page or row 0 are not on the tree (PD2 keeps removed
        and helper skills that way, e.g. the Barbarian's old weapon masteries)."""
        by_name = {r.get("skill", "").strip(): i for i, r in self.skills.items()}
        try:
            cs = self.charstat(class_id)
        except KeyError:
            cs = {}
        tabs = []
        for page in (1, 2, 3):
            raw = self.strings.get(cs.get(f"StrSkillTab{page}", "").strip(), "")
            name = (
                raw.replace("+%d to ", "").replace("+%d ", "").strip()
                or f"Skill tab {page}"
            )
            tabs.append({"page": page, "name": name})
        skills = {}
        for sid, _name in self.class_skills(class_id):
            r, d = self.skills[sid], self.skill_desc(sid)
            page, row, col = (
                _int(d.get(k, "")) for k in ("SkillPage", "SkillRow", "SkillColumn")
            )
            on_tree = self.skill_on_tree(sid)
            reqs = []
            for k in ("reqskill1", "reqskill2", "reqskill3"):
                rid = by_name.get(r.get(k, "").strip())
                if r.get(k, "").strip() and rid is not None:
                    reqs.append(rid)
            skills[sid] = {
                "page": page if on_tree else 0,
                "row": row if on_tree else 0,
                "col": col if on_tree else 0,
                "icon": _int(d.get("IconCel", ""), -1) if d else -1,
                "reqs": reqs,
                "reqlevel": _int(r.get("reqlevel", ""), 1),
            }
        return {"tabs": tabs, "icon_file": skill_icon_file(class_id), "skills": skills}

    def tree_skills(self, class_id: int) -> list[tuple[int, str]]:
        """The class skills on its skill tree (`skill_tree` page non-zero), as `class_skills` gives
        them. PD2 keeps removed skills off the tree (the Barbarian's old weapon masteries): "every
        skill" and skill names in the chat reach only these. A table set without a tree (no skill
        of the class has a page) counts every class skill."""
        key = ("_tree_skills", class_id)
        if key not in self._extra:
            pages = self.skill_tree(class_id)["skills"]
            every = self.class_skills(class_id)
            on = tuple(s for s in every if pages[s[0]]["page"])
            self._extra[key] = on or tuple(every)
        return list(self._extra[key])

    def exp_for_level(self, level: int) -> int:
        if not self.experience:
            raise ValueError("Experience.txt is not loaded; cannot compute experience")
        if not 1 <= level <= self.max_level():
            raise ValueError(f"level must be 1-{self.max_level()}")
        return self.experience[level - 1]

    def max_level(self) -> int:
        return (
            min(self.max_lvl, len(self.experience)) if self.experience else self.max_lvl
        )

    def grid(self, page: int, class_id: int = 0) -> tuple[int, int]:
        """Grid (width, height) of a page, from the game's Inventory.txt."""
        key = {
            1: CLASSES[class_id],
            4: "Transmogrify Box Page 1",
            6: "Big Bank Page 1",
        }.get(page)
        if key is None or key not in self.inventory:
            raise ValueError(f"no Inventory.txt grid for page {page}")
        return self.inventory[key]

    # Inventory.txt column prefix of each equipment slot -> the slot names items use
    # (items.EQUIP_SLOTS). rArm/lArm = right/left hand (the weapon swap shows in the same
    # boxes), rHand/lHand = right/left ring.
    EQUIP_BOXES = (
        ("head", "head"),
        ("neck", "neck"),
        ("rArm", "right hand"),
        ("torso", "torso"),
        ("lArm", "left hand"),
        ("rHand", "right ring"),
        ("lHand", "left ring"),
        ("belt", "belt"),
        ("feet", "feet"),
        ("gloves", "gloves"),
    )

    def equip_layout(self, class_id: int) -> dict | None:
        """Where the game draws the equipment slots on the character's inventory panel, from
        Inventory.txt: the class's 800x600 row ("<Class>2", the panel PD2 uses), else its
        640x480 row. Boxes are game pixels relative to the top-left slot corner, with the
        grid's cell size (gridBoxWidth/Height) so a page can scale them like its grids.
        None when the tables lack the row or its slot columns."""
        name = CLASSES[class_id]
        row = self.inventory_rows.get(name + "2") or self.inventory_rows.get(name)
        if not row:
            return None
        boxes = {}
        for col, slot in self.EQUIP_BOXES:
            left, top = (
                _int(row.get(col + "Left", ""), -1),
                _int(row.get(col + "Top", ""), -(10**6)),
            )
            w, h = _int(row.get(col + "Width", "")), _int(row.get(col + "Height", ""))
            if left < 0 or top == -(10**6) or w <= 0 or h <= 0:
                return None
            boxes[slot] = [left, top, w, h]
        x0 = min(b[0] for b in boxes.values())
        y0 = min(b[1] for b in boxes.values())
        for b in boxes.values():
            b[0] -= x0
            b[1] -= y0
        return {
            "slots": boxes,
            "width": max(b[0] + b[2] for b in boxes.values()),
            "height": max(b[1] + b[3] for b in boxes.values()),
            "cell": [
                _int(row.get("gridBoxWidth", ""), 29),
                _int(row.get("gridBoxHeight", ""), 29),
            ],
        }

    def charstat(self, class_id: int) -> dict[str, str]:
        name = CLASSES[class_id]
        for r in self.charstats:
            if r.get("class", "").lower() == name.lower():
                return r
        raise KeyError(name)


def load_tables(directory: str | os.PathLike) -> Tables:
    d = Path(directory)
    for f in REQUIRED:
        if not (d / f).exists():
            raise FileNotFoundError(f"table {f} missing in {d}")
    t = Tables(source=str(d))

    _, rows = read_txt(d / "ItemStatCost.txt")
    for r in rows:
        if r.get("ID", "").strip() == "":
            continue
        s = StatDef(
            id=_int(r["ID"]),
            name=r["Stat"],
            csv_bits=_int(r.get("CSvBits", "")),
            val_shift=_int(r.get("ValShift", "")),
            save_bits=_int(r.get("Save Bits", "")),
            save_add=_int(r.get("Save Add", "")),
            param_bits=_int(r.get("Save Param Bits", "")),
            encode=_int(r.get("Encode", "")),
            descfunc=_int(r.get("descfunc", "")),
            descpriority=_int(r.get("descpriority", "")),
            descval=_int(r.get("descval", "")),
            descstrpos=r.get("descstrpos", "").strip(),
            descstrneg=r.get("descstrneg", "").strip(),
            descstr2=r.get("descstr2", "").strip(),
            dgrp=_int(r.get("dgrp", "")),
            dgrpfunc=_int(r.get("dgrpfunc", "")),
            dgrpval=_int(r.get("dgrpval", "")),
            dgrpstrpos=r.get("dgrpstrpos", "").strip(),
            dgrpstrneg=r.get("dgrpstrneg", "").strip(),
            dgrpstr2=r.get("dgrpstr2", "").strip(),
            op=_int(r.get("op", "")),
            op_param=_int(r.get("op param", "")),
            op_base=r.get("op base", "").strip(),
        )
        s.sets[0] = (s.save_bits, s.save_add, s.param_bits)
        for n, cols in (
            (2, ("Save Bits S12", "Save Add S12", "Save Param Bits S12")),
            (3, ("Save Bits S13", "Save Adds S13", "Save Param Bits S13")),
        ):
            if cols[0] in r:
                s.sets[n] = tuple(_int(r.get(c, "")) for c in cols)
        t.stats_by_id[s.id] = s
        t.stats_by_name[s.name] = s

    for fname, kind in (
        ("Armor.txt", "armor"),
        ("Weapons.txt", "weapon"),
        ("Misc.txt", "misc"),
    ):
        _, rows = read_txt(d / fname)
        for r in rows:
            code = r.get("code", "").strip()
            if not code or code in t.items:
                continue
            t.items[code] = ItemDef(
                code=code,
                name=r.get("name", code),
                kind=kind,
                type=r.get("type", ""),
                type2=r.get("type2", ""),
                width=_int(r.get("invwidth", ""), 1),
                height=_int(r.get("invheight", ""), 1),
                stackable=_int(r.get("stackable", "")) == 1,
                maxstack=_int(r.get("maxstack", "")),
                compactsave=_int(r.get("compactsave", "")) == 1,
                minac=_int(r.get("minac", "")),
                maxac=_int(r.get("maxac", "")),
                durability=_int(r.get("durability", "")),
                nodurability=_int(r.get("nodurability", "")) == 1,
                gemsockets=_int(r.get("gemsockets", "")),
                namestr=r.get("namestr", "").strip(),
                levelreq=_int(r.get("levelreq", "")),
                quest=_int(r.get("quest", "")) > 0,
                questdiffcheck=_int(r.get("questdiffcheck", "")) > 0,
                reqstr=_int(r.get("reqstr", "")),
                reqdex=_int(r.get("reqdex", "")),
                twohanded=kind == "weapon" and _int(r.get("2handed", "")) == 1,
                mindam=_int(r.get("mindam", "")) if kind == "weapon" else 0,
                maxdam=_int(r.get("maxdam", "")) if kind == "weapon" else 0,
                armor_mindam=_int(r.get("mindam", "")) if kind == "armor" else 0,
                armor_maxdam=_int(r.get("maxdam", "")) if kind == "armor" else 0,
                armor_strbonus=_int(r.get("StrBonus", "")) if kind == "armor" else 0,
                armor_dexbonus=_int(r.get("DexBonus", "")) if kind == "armor" else 0,
                twohandmindam=_int(r.get("2handmindam", "")),
                twohandmaxdam=_int(r.get("2handmaxdam", "")),
                invfile=r.get("invfile", "").strip(),
                uniqueinvfile=r.get("uniqueinvfile", "").strip(),
                setinvfile=r.get("setinvfile", "").strip(),
                gemapplytype=_int(r.get("gemapplytype", "")),
                invtrans=_int(r.get("InvTrans", "")),
                minmisdam=_int(r.get("minmisdam", "")),
                maxmisdam=_int(r.get("maxmisdam", "")),
                tiers=tuple(
                    c
                    for c in (
                        r.get("normcode", "").strip(),
                        r.get("ubercode", "").strip(),
                        r.get("ultracode", "").strip(),
                    )
                    if c
                ),
                qlvl=_int(r.get("level", "")),
                magiclvl=_int(r.get("magic lvl", "")),
                nameable=_int(r.get("nameable", "")) != 0,
                auto_prefix=_int(r.get("auto prefix", "")),
                spawnstack=_int(r.get("spawnstack", "")),
            )

    _, rows = read_txt(d / "ItemTypes.txt")
    for r in rows:
        code = r.get("Code", "").strip()
        if code:
            t.type_equiv[code] = tuple(
                x.strip()
                for x in (r.get("Equiv1", ""), r.get("Equiv2", ""))
                if x.strip()
            )
            t.type_row[code] = r

    _, rows = read_txt(d / "Skills.txt")
    for r in rows:
        if r.get("Id", "").strip():
            t.skills[_int(r["Id"])] = r
    if (d / "SkillDesc.txt").exists():
        _, rows = read_txt(d / "SkillDesc.txt")
        for r in rows:
            key = r.get("skilldesc", "").strip()
            if key:
                t.skilldesc.setdefault(key, r)

    # Unique and set ids in saves index every row except the "Expansion" separator: PD2's
    # heading rows ("Armor", "Rings"...) and its emptied rows count. Checked on the
    # fixtures: so indexed, every unique/set item lands on a row with its own item code
    # (dropping the rows without a code matched 4 of 40).
    for fname, attr in (("UniqueItems.txt", "uniques"), ("SetItems.txt", "sets")):
        if (d / fname).exists():
            _, rows = read_txt(d / fname)
            setattr(
                t, attr, [r for r in rows if r.get("index", "").strip() != "Expansion"]
            )
    if (d / "Runes.txt").exists():
        _, rows = read_txt(d / "Runes.txt")
        t.runes = [
            r
            for r in rows
            if r.get("Name", "").strip() and r.get("Name") != "Expansion"
        ]

    for fname, attr in (
        ("MagicPrefix.txt", "magic_prefixes"),
        ("MagicSuffix.txt", "magic_suffixes"),
        ("RarePrefix.txt", "rare_prefixes"),
        ("RareSuffix.txt", "rare_suffixes"),
    ):
        if (d / fname).exists():
            setattr(t, attr, read_txt(d / fname, keep_blank=True)[1])

    if (d / "CharStats.txt").exists():
        _, t.charstats = read_txt(d / "CharStats.txt")
    if (d / "Experience.txt").exists():
        # Row "N" holds the total experience at which a character becomes level N+1
        # (row 0 = 0, row 1 = 500 ...), so a level-L character starts at row L-1.
        _, rows = read_txt(d / "Experience.txt")
        by_level = {}
        for r in rows:
            lvl = r.get("Level", "").strip()
            if lvl == "MaxLvl":
                t.max_lvl = _int(r.get("Amazon", ""), 99)
            elif lvl.isdigit():
                by_level[int(lvl)] = _int(r.get("Amazon", ""))
        t.experience = [by_level[i] for i in range(len(by_level)) if i in by_level]

    if (d / "Levels.txt").exists():
        _, rows = read_txt(d / "Levels.txt")
        wps = []
        for r in rows:
            wp = _int(r.get("Waypoint", ""), 255)
            if wp < 255:
                wps.append(
                    (
                        wp,
                        _int(r.get("Act", "")),
                        r.get("LevelName", "").strip() or r.get("Name", ""),
                    )
                )
        t.waypoints = sorted(wps)
    if (d / "Inventory.txt").exists():
        _, rows = read_txt(d / "Inventory.txt")
        for r in rows:
            t.inventory_rows.setdefault(r.get("class", ""), r)
            gx, gy = _int(r.get("gridX", ""), -1), _int(r.get("gridY", ""), -1)
            if gx > 0 and gy > 0:
                t.inventory.setdefault(r.get("class", ""), (gx, gy))

    if (d / "Gems.txt").exists():
        for r in read_txt(d / "Gems.txt")[1]:
            code = r.get("code", "").strip()
            if code:
                t.gems.setdefault(code, r)
    if (d / "Properties.txt").exists():
        for r in read_txt(d / "Properties.txt")[1]:
            code = r.get("code", "").strip()
            if code:  # the game links property codes without regard to case
                t.properties.setdefault(code.lower(), r)
    if (
        d / "MonType.txt"
    ).exists():  # the game numbers every row, the empty first one too
        t.montypes = read_txt(d / "MonType.txt", keep_blank=True)[1]
    if (d / "Colors.txt").exists():
        t.colors = [
            r.get("Code", "").strip()
            for r in read_txt(d / "Colors.txt", keep_blank=True)[1]
        ]
    if (d / "MonStats.txt").exists():
        t.monstats_path = str(d / "MonStats.txt")
    if (d / "Hireling.txt").exists():
        t.hirelings = read_txt(d / "Hireling.txt")[1]
    if (d / "QualityItems.txt").exists():
        t.quality_items = read_txt(d / "QualityItems.txt", keep_blank=True)[1]
    if (d / "AutoMagic.txt").exists():
        t.automagic = read_txt(d / "AutoMagic.txt", keep_blank=True)[1]

    for tbl in TBL_FILES:  # later files override earlier ones
        p = d / tbl
        if p.exists():
            raw = p.read_bytes()
            t.strings.update(read_tbl(raw))
            t.tbl_keys[tbl] = read_tbl_keys(raw)
            t.tbl_texts[tbl] = read_tbl_texts(raw)
    return t


# D983.1: the parsed table sets `shared_tables` hands out copies of, one per folder and state of its files.
_SHARED: dict[tuple, Tables] = {}


def _folder_state(d: Path) -> tuple:
    return tuple(
        sorted(
            (e.name, e.stat().st_size, e.stat().st_mtime_ns)
            for e in os.scandir(d)
            if e.is_file()
        )
    )


def shared_tables(directory: str | os.PathLike) -> Tables:
    """A table set of its own, whose parsed data, file rows and drop and map indexes are those of one
    process-wide base set per folder (D983.1): for the tests, which build a sandbox and its tables in every
    test. Each call gives a new `Tables` (a sandbox's own, freed with it: test_harness_memory) that refers to
    the base; the base and what is built on it never refer to a set made from it. Nothing may change the
    parsed data (no code does; webui/tests/test_shared_tables.py checks it). A service loads its tables
    once with `load_tables` and never shares them."""
    d = Path(directory).resolve()
    key = (str(d), _folder_state(d))
    base = _SHARED.get(key)
    if base is None:
        if len(_SHARED) >= 4:
            _SHARED.clear()
        base = _SHARED[key] = load_tables(d)
    own = {
        f.name: getattr(base, f.name)
        for f in fields(Tables)
        if f.name not in ("_extra", "_monstats", "_base")
    }
    return Tables(**own, _base=base)


def shared_base(t: Tables) -> Tables:
    """The set whose derived data `t` uses: its `shared_tables` base, else itself (D983.1)."""
    return t._base if t._base is not None else t


def skill_icon_file(class_id: int) -> str:
    """The class's skill icon file in data\\global\\ui\\SPELLS (no extension): the first two
    letters of the class name + "Skillicon". Checked on the Season 14 install's MPQ listfiles:
    AmSkillicon (d2data), So/Ne/Pa/Ba/Dr/AsSkillicon (pd2assets; d2data/d2exp have older ones)."""
    return CLASSES[class_id][:2] + "Skillicon"


def tables_fingerprint(mpq_paths: list[Path]) -> str:
    h = hashlib.sha256()
    for p in mpq_paths:
        st = p.stat()
        h.update(f"{p.name}:{st.st_size}:{int(st.st_mtime)}".encode())
    return h.hexdigest()[:16]


def install_mpqs(game_dir: Path) -> list[Path]:
    """The install's MPQs that hold game data, lowest priority first.

    pd2data.mpq wins over patch_d2.mpq wins over the base MPQs, which is how the
    game layers them. pd2assets.mpq holds PD2's own graphics (its new items' inventory
    pictures; no tables or strings, checked on the Season 14 install) and sits above
    patch_d2.mpq: its one base-game item graphic (invchn) is meant to replace that one.
    """
    game_dir = Path(game_dir)
    pd2 = game_dir / "ProjectD2"
    order = [  # lowest priority first
        game_dir / "d2data.mpq",
        game_dir / "d2exp.mpq",
        pd2 / "patch_d2.mpq",
        pd2 / "pd2assets.mpq",
        pd2 / "pd2data.mpq",
    ]
    existing = [p for p in order if p.exists()]
    if not any(p.name == "pd2data.mpq" for p in existing):
        raise FileNotFoundError(f"pd2data.mpq not found under {pd2}")
    return existing


def extract_tables(game_dir: Path, out_dir: Path) -> Path:
    """Extract the excel tables + string tables from a PD2 install into out_dir/<fingerprint>
    (MPQ order: see install_mpqs)."""
    from .mpq import MpqArchive

    existing = install_mpqs(game_dir)
    target = out_dir / tables_fingerprint(existing)
    names = [("data\\global\\excel\\" + f, f) for f in EXCEL_FILES]
    names += [("data\\local\\LNG\\ENG\\" + f, f) for f in TBL_FILES]
    names += OTHER_FILES
    wanted = sorted(flat for _, flat in names)
    manifest = target / "manifest.json"
    if (target / "ItemStatCost.txt").exists() and manifest.exists():
        # A cache made when fewer files were extracted (e.g. before SkillDesc.txt was added)
        # is filled in again; "looked_for" records files that no MPQ has, so they are not
        # looked for on every load.
        try:
            m = json.loads(manifest.read_text())
        except ValueError:
            m = {}
        if set(wanted) <= set(m.get("looked_for") or m.get("from") or ()):
            return target
    target.mkdir(parents=True, exist_ok=True)
    found: dict[str, str] = {}
    for mpq_path in existing:
        with MpqArchive(str(mpq_path)) as mpq:
            for inner, flat in names:
                data = mpq.read_file(inner)
                if data:  # written whole, then renamed: a reader never sees half a file
                    tmp = target / f".{flat}.{os.getpid()}.tmp"
                    tmp.write_bytes(data)
                    os.replace(tmp, target / flat)
                    found[flat] = mpq_path.name
    manifest.write_text(json.dumps({"from": found, "looked_for": wanted}, indent=1))
    return target
