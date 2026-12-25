"""PD2 single-player character (.d2s, version 0x60) and shared stash (pd2_shared.stash).

Anything this module does not understand (realm data, corpse item lists, the golem,
the stash's PD2 header block) is kept as raw bytes and written back unchanged. So is
the PD2 'pd' tail, which pdblock reads for display only (D515.1). The mercenary's item list is replaced only through
Character.set_merc_items (its header fields: merc.py).
"""

from __future__ import annotations

import re
import struct
from collections.abc import Callable
from dataclasses import dataclass, field

from . import pdblock
from .bits import BitReader, BitWriter, get_bits, set_bits
from .items import Item, ItemList, parse_item, parse_item_list
from .tables import CLASSES, Tables

D2S_MAGIC = 0xAA55AA55
STASH_MAGIC = 0xBB55BB55
VERSION_D2S = 0x60

OFF_NAME, OFF_STATUS, OFF_PROGRESSION, OFF_CLASS, OFF_LEVEL = 20, 36, 37, 40, 43
OFF_SKILL_COUNT = 42
OFF_ASSIGNED, OFF_LEFT, OFF_RIGHT, OFF_LEFT_SWAP, OFF_RIGHT_SWAP = (
    56,
    120,
    124,
    128,
    132,
)
OFF_APPEARANCE, OFF_LOCATION, OFF_MERC = 136, 168, 177
OFF_QUESTS, OFF_WAYPOINTS, OFF_NPC, OFF_ATTRS = 335, 633, 714, 765
QUESTS_DATA = OFF_QUESTS + 10
QUESTS_PER_DIFF = 96
WP_DATA = OFF_WAYPOINTS + 8
WP_PER_DIFF = 24

DIFFICULTIES = ["normal", "nightmare", "hell"]

STAT_NAMES = {
    0: "strength",
    1: "energy",
    2: "dexterity",
    3: "vitality",
    4: "statpts",
    5: "newskills",
    6: "hitpoints",
    7: "maxhp",
    8: "mana",
    9: "maxmana",
    10: "stamina",
    11: "maxstamina",
    12: "level",
    13: "experience",
    14: "gold",
    15: "goldbank",
}

# Quest record layout, from the game code (D2MOO D2Game/include/QUESTS/Quests.h,
# enum D2QuestStateFlagIds): one 16-bit word per quest state, 48 words per
# difficulty. Acts 1-4 have an intro word and an "act completed" word (which is
# what lets you travel to the next act); act 5 has neither. Word 34 is unused and
# word 41 is Akara's respec, so neither is touched here.
ACTS = [
    {"intro": 0, "done": 7, "quests": list(range(1, 7))},
    {"intro": 8, "done": 15, "quests": list(range(9, 15))},
    {"intro": 16, "done": 23, "quests": list(range(17, 23))},
    {"intro": 24, "done": 28, "quests": [25, 26, 27]},
    {"intro": None, "done": None, "quests": list(range(35, 41))},
]
# The quest log (D2Client QuestLog.cpp, build d966904eb5022c2e, card #832, D832.1): its quest table 6FBA8188 gives
# each quest word the icon file it draws (data\\global\\ui\\menu\\<file>.dc6, the names at 6FBA7990) and the slot it
# sits in (0-2 the top row, 3-5 the bottom, left to right). Act IV's files cross its words: Terror's End (26) is
# a4q3, Hell's Forge (27) a4q2. Acts I and III are shown in another order than the save's.
QUEST_LOG = {
    1: ("a1q1", 0),
    2: ("a1q2", 1),
    3: ("a1q3", 4),
    4: ("a1q4", 2),
    5: ("a1q5", 3),
    6: ("a1q6", 5),
    9: ("a2q1", 0),
    10: ("a2q2", 1),
    11: ("a2q3", 2),
    12: ("a2q4", 3),
    13: ("a2q5", 4),
    14: ("a2q6", 5),
    17: ("a3q1", 3),
    18: ("a3q2", 2),
    19: ("a3q3", 1),
    20: ("a3q4", 0),
    21: ("a3q5", 4),
    22: ("a3q6", 5),
    25: ("a4q1", 0),
    26: ("a4q3", 2),
    27: ("a4q2", 1),
    35: ("a5q1", 0),
    36: ("a5q2", 1),
    37: ("a5q3", 2),
    38: ("a5q4", 3),
    39: ("a5q5", 4),
    40: ("a5q6", 5),
}
# Display names only (the game's own names live in string.tbl; this list never
# changes what is written).
QUEST_NAMES = [
    [
        "Den of Evil",
        "Sisters' Burial Grounds",
        "Tools of the Trade",
        "The Search for Cain",
        "The Forgotten Tower",
        "Sisters to the Slaughter",
    ],
    [
        "Radament's Lair",
        "The Horadric Staff",
        "Tainted Sun",
        "Arcane Sanctuary",
        "The Summoner",
        "The Seven Tombs",
    ],
    [
        "Lam Esen's Tome",
        "Khalim's Will",
        "Blade of the Old Religion",
        "The Golden Bird",
        "The Blackened Temple",
        "The Guardian",
    ],
    ["The Fallen Angel", "Terror's End", "Hell's Forge"],
    [
        "Siege on Harrogath",
        "Rescue on Mount Arreat",
        "Prison of Ice",
        "Betrayal of Harrogath",
        "Rite of Passage",
        "Eve of Destruction",
    ],
]
# Quest state bits (D2MOO D2CommonDefinitions/include/D2Constants.h): 0 REWARDGRANTED,
# 1 REWARDPENDING, 2 STARTED, 3 LEAVETOWN, 4 ENTERAREA, 5-11 CUSTOM1-7,
# 12 UPDATEQUESTLOG, 13 PRIMARYGOALDONE, 14 COMPLETEDNOW, 15 COMPLETEDBEFORE.
# A finished quest as the game saves it (it masks 13/14 on save) is 0x9005, which is
# exactly what the owner's Hell-finished character has in every quest word.
QUEST_DONE = 0x9005
QF_GRANTED, QF_PENDING, QF_STARTED = 1 << 0, 1 << 1, 1 << 2
QF_CUSTOM1, QF_CUSTOM3, QF_CUSTOM4 = 1 << 5, 1 << 7, 1 << 8
QF_PRIMARYGOALDONE, QF_COMPLETEDNOW, QF_COMPLETEDBEFORE = 1 << 13, 1 << 14, 1 << 15
# A quest done with its reward still waiting, as the game saves it: it loads REWARDPENDING
# words with COMPLETEDBEFORE set (D2MOO D2Common/src/D2QuestRecord.cpp,
# QUESTRECORD_CopyBufferToRecord); the owner's S14 saves hold 0x804a (imbue), 0x8022
# (socket), 0x8016 (personalize), all REWARDPENDING | COMPLETEDBEFORE plus quest steps.
QUEST_PENDING = QF_PENDING | QF_STARTED | QF_COMPLETEDBEFORE

# Per-quest reward state, from the game code (D2MOO D2Game/src/QUESTS/ACTn/AnQm.cpp, keyed
# (act index, quest index) like ACTS/QUEST_NAMES). "pending": the quest's own code sets
# REWARDPENDING and hands the reward out when you talk to the NPC (or use the service); the
# text is for display only. Quests not listed here never set REWARDPENDING themselves, so they
# are only "not started" or "done".
QUEST_PENDING_REWARD = {
    (
        0,
        0,
    ): "+1 skill point from Akara",  # A1Q1.cpp: STAT_SKILLPTS +1, then REWARDGRANTED
    (0, 1): "mercenary from Kashya",  # A1Q2.cpp
    (0, 2): "imbue at Charsi",  # SUnitNpc.cpp: imbue needs A1Q3 REWARDPENDING
    (0, 3): "reward from Akara",  # A1Q4.cpp
    (0, 5): "talk to Warriv or Cain",  # A1Q6.cpp
    (1, 0): "talk to Atma",  # A2Q1.cpp (the skill point is the book, below)
    (1, 2): "talk to Drognan",  # A2Q3.cpp
    (1, 3): "reward waiting",  # A2Q4.cpp
    (1, 4): "reward waiting",  # A2Q5.cpp
    (
        2,
        0,
    ): "+5 stat points from Alkor",  # A3Q1.cpp: STAT_STATPTS +5, then REWARDGRANTED
    (
        2,
        3,
    ): "Potion of Life from Alkor",  # A3Q4.cpp: REWARDGRANTED + CUSTOM1, creates 'xyz'
    (
        3,
        0,
    ): "+2 skill points from Tyrael",  # A4Q1.cpp: STAT_SKILLPTS +2, then REWARDGRANTED
    (3, 2): "reward waiting",  # A4Q3.cpp
    (4, 0): "socket at Larzuk",  # SUnitNpc.cpp: socketing needs A5Q1 REWARDPENDING
    (4, 1): "runes from Qual-Kehk",  # A5Q2.cpp
    (4, 2): "scroll from Malah",  # A5Q3.cpp: creates 'tr2', sets CUSTOM4
    (4, 3): "personalize at Anya",  # SUnitNpc.cpp: needs A5Q4 REWARDPENDING
}
# Reward items the game tracks with their own bits after the quest is done. Only the ones the
# game repairs by itself when the item is missing are writable:
#   book (Radament, A2Q1 CUSTOM1 = Book of Skill not read yet): reading it clears CUSTOM1 and
#     adds 1 skill point (ItemMode.cpp, 'ass'); with CUSTOM1 set and no book, the game re-opens
#     the quest at load and Radament drops the book again (A2Q1.cpp, PlayerStartedGame and
#     DetermineSkillBookDropCount).
#   scroll (Prison of Ice, A5Q3 CUSTOM4 = Malah gave the scroll, CUSTOM3 = it was read): the
#     game adds 10 to every resistance for each difficulty with CUSTOM3 (A5Q3.cpp,
#     ApplyResistanceReward); with CUSTOM4 set, CUSTOM3 clear and no scroll, Malah gives
#     another (A5Q3.cpp).
#   potion (Golden Bird, A3Q4 CUSTOM1 = Potion of Life not drunk yet): read-only. The game makes
#     the potion only when it grants the quest, so set the quest to "pending" to get one again.
QUEST_EXTRAS = {
    (1, 0): {
        "book": {
            "mask": QF_CUSTOM1,
            "values": {"read": 0, "unread": QF_CUSTOM1},
            "writable": True,
        }
    },
    (2, 3): {
        "potion": {
            "mask": QF_CUSTOM1,
            "values": {"drunk": 0, "undrunk": QF_CUSTOM1},
            "writable": False,
        }
    },
    (4, 2): {
        "scroll": {
            "mask": QF_CUSTOM4 | QF_CUSTOM3,
            "values": {
                "none": 0,
                "unread": QF_CUSTOM4,
                "read": QF_CUSTOM4 | QF_CUSTOM3,
            },
            "writable": True,
        }
    },
}
QUEST_STATES = ("not_started", "pending", "done")

# The rewards the game adds to the character when a quest is finished (Den of Evil, Radament, Lam Esen,
# the Golden Bird, Izual, Prison of Ice): (act, quest) -> (kind, amount), the amounts from the PD2 brain
# values the quest rewards page uses (gamedata/quests.py POINTS). Read once, on first use.
_REWARDS: dict | None = None


def quest_rewards() -> dict:
    global _REWARDS
    if _REWARDS is None:
        from .gamedata.brain_values import VALUES
        from .gamedata.quests import POINTS

        _REWARDS = {}
        for _key, act, quest, _who, entry, unit, _how in POINTS:
            _REWARDS[(act - 1, QUEST_NAMES[act - 1].index(quest))] = (
                unit,
                int(VALUES[entry][unit]),
            )
    return _REWARDS


SCROLL_READ = (
    QF_CUSTOM4 | QF_CUSTOM3
)  # Prison of Ice: Malah's Scroll of Resistance read (QUEST_EXTRAS)

NAME_RE = re.compile(r"^[A-Za-z]+([-_][A-Za-z]+)?$")


class SaveFormatError(ValueError):
    pass


def checksum(data: bytes | bytearray) -> int:
    """D2 / PD2 checksum over the file with the checksum field (bytes 12-15) as zero."""
    c = 0
    for i, b in enumerate(data):
        if 12 <= i < 16:
            b = 0
        c = (((c << 1) | (c >> 31)) + b) & 0xFFFFFFFF
    return c


def finalize(buf: bytearray) -> bytes:
    struct.pack_into("<I", buf, 8, len(buf))
    struct.pack_into("<I", buf, 12, 0)
    struct.pack_into("<I", buf, 12, checksum(buf))
    return bytes(buf)


def validate_name(name: str) -> str:
    if (
        not isinstance(name, str)
        or not (2 <= len(name) <= 15)
        or not NAME_RE.fullmatch(name)
    ):
        raise ValueError(
            "name must be 2-15 letters, with at most one '-' or '_' in the middle"
        )
    return name


def header_check(data: bytes, magic: int) -> dict:
    if len(data) < 16:
        raise SaveFormatError("file too short")
    m, ver, size, chk = struct.unpack_from("<IIII", data, 0)
    if m != magic:
        raise SaveFormatError(f"bad magic {m:#x}")
    problems = []
    if size != len(data):
        problems.append(f"size field {size} != file size {len(data)}")
    if chk != checksum(data):
        problems.append("checksum mismatch")
    return {"version": ver, "size": size, "checksum": chk, "problems": problems}


@dataclass
class Character:
    prefix: bytearray  # bytes 0..765 (header .. NPC section)
    attrs: list[list[int]]  # [[stat_id, raw_value], ...] in file order
    attrs_header: bytes
    skills_header: bytes
    skills: bytearray
    items: ItemList
    after_items: bytes  # corpses, mercenary, golem, PD2 tail: kept raw
    corpses: ItemList | None = None
    corpse_lists: list[list[Item]] = field(default_factory=list)
    merc_items: ItemList | None = None
    tables: Tables | None = field(default=None, repr=False)
    golem: bool = False  # a golem item follows "kf"
    golem_item: Item | None = None
    pd_tail: bytes = b""  # the PD2 "pd" block at the end (kept raw)
    # where the merc item list sits in after_items ([start, end); start == end: no list)
    merc_span: tuple[int, int] | None = None
    # the corpse block, at offset 0 of after_items: each corpse's 12 header bytes, and where the block ends
    corpse_heads: list[bytes] = field(default_factory=list)
    corpse_end: int = 4

    # ---------------------------------------------------------------- parse
    @classmethod
    def parse(cls, data: bytes, t: Tables) -> "Character":
        info = header_check(data, D2S_MAGIC)
        if info["version"] != VERSION_D2S:
            raise SaveFormatError(f"unsupported save version {info['version']:#x}")
        if info["problems"]:
            raise SaveFormatError("; ".join(info["problems"]))
        if (
            data[OFF_QUESTS : OFF_QUESTS + 4] != b"Woo!"
            or data[OFF_WAYPOINTS : OFF_WAYPOINTS + 2] != b"WS"
            or data[OFF_NPC : OFF_NPC + 2] != b"w4"
            or data[OFF_ATTRS : OFF_ATTRS + 2] != b"gf"
        ):
            raise SaveFormatError("section markers not where a 0x60 save has them")
        r = BitReader(data, (OFF_ATTRS + 2) * 8)
        attrs = []
        while True:
            sid = r.read(9)
            if sid == 0x1FF:
                break
            s = t.stat(sid)
            if s is None or s.csv_bits == 0:
                raise SaveFormatError(f"unknown character stat id {sid}")
            attrs.append([sid, r.read(s.csv_bits)])
        r.align()
        off = r.byte_pos
        if data[off : off + 2] != b"if":
            raise SaveFormatError(f"skills marker 'if' not found at {off}")
        # Header byte 42 is the number of class skill bytes (33 in PD2; hiimpd2's S14
        # planner writes it from the class skill list, and the real saves agree).
        if data[OFF_CLASS] >= len(CLASSES):
            raise SaveFormatError(f"unknown class id {data[OFF_CLASS]}")
        n_skills = data[OFF_SKILL_COUNT]
        if n_skills != len(t.class_skills(data[OFF_CLASS])):
            raise SaveFormatError(
                f"save has {n_skills} class skills, the installed tables have "
                f"{len(t.class_skills(data[OFF_CLASS]))}"
            )
        if data[off + 2 + n_skills : off + 4 + n_skills] != b"JM":
            raise SaveFormatError("item list not found after the skills section")
        skills = bytearray(data[off + 2 : off + 2 + n_skills])
        off += 2 + n_skills
        items, off = parse_item_list(data, off, t)
        ch = cls(
            prefix=bytearray(data[:OFF_ATTRS]),
            attrs=attrs,
            attrs_header=b"gf",
            skills_header=b"if",
            skills=skills,
            items=items,
            after_items=bytes(data[off:]),
            tables=t,
        )
        ch._parse_tail(data, off, t)
        return ch

    def _parse_tail(self, data: bytes, off: int, t: Tables) -> None:
        """Parse corpse + mercenary lists. They stay in after_items as bytes; the merc list is
        replaced only through set_merc_items."""
        self.corpses = None
        self.corpse_lists = []
        self.merc_items = None
        self.merc_span = None
        self.golem = False
        self.golem_item = None
        if data[off : off + 2] != b"JM":
            raise SaveFormatError("corpse list header missing")
        n = int.from_bytes(data[off + 2 : off + 4], "little")
        p = off + 4
        corpse_items: list[Item] = []
        self.corpse_heads = []
        for _ in range(n):
            self.corpse_heads.append(bytes(data[p : p + 12]))
            p += 12
            lst, p = parse_item_list(data, p, t)
            self.corpse_lists.append(list(lst.items))
            corpse_items.extend(lst.items)
        self.corpses = ItemList(b"JM", corpse_items)
        self.corpse_end = p - off
        if self.expansion:
            if data[p : p + 2] != b"jf":
                raise SaveFormatError("mercenary section 'jf' missing")
            p += 2
            start = p
            if self.merc_id:
                self.merc_items, p = parse_item_list(data, p, t)
            self.merc_span = (start - off, p - off)
            if data[p : p + 2] != b"kf":
                raise SaveFormatError("golem section 'kf' missing")
            p += 2
            self.golem = bool(data[p])
            if data[p]:
                self.golem_item, p = parse_item(data, p + 1, t)
            else:
                self.golem_item = None
                p += 1
        rest = data[p:]
        self.pd_tail = bytes(rest)
        if rest and rest[:2] != b"pd":
            raise SaveFormatError(
                f"unexpected {len(rest)} trailing bytes (no 'pd' block)"
            )

    # ------------------------------------------------------------- serialize
    def to_bytes(self) -> bytes:
        t = self.tables
        w = BitWriter()
        w.write_bytes(bytes(self.prefix))
        w.write_bytes(self.attrs_header)
        for sid, val in self.attrs:
            w.write(sid, 9)
            w.write(val, t.stat(sid).csv_bits)
        w.write(0x1FF, 9)
        w.align()
        w.write_bytes(self.skills_header + bytes(self.skills))
        w.write_bytes(self.items.to_bytes())
        w.write_bytes(self.after_items)
        return finalize(bytearray(w.getvalue()))

    @property
    def pd_block(self) -> "pdblock.PdBlock | None":
        """The PD2 block at the end, read (pdblock.parse); None when the file has none. PdBlockError when
        the game would not read it. Read only: pd_tail is what is written back."""
        return pdblock.parse(self.pd_tail) if self.pd_tail else None

    def pd2_view(self) -> dict:
        """The PD2 block for display (`show` section "pd2", D515.9)."""
        return pdblock.view(self.pd_tail, self.tables)

    # ------------------------------------------------------------ header bits
    @property
    def name(self) -> str:
        return (
            bytes(self.prefix[OFF_NAME : OFF_NAME + 16])
            .split(b"\0", 1)[0]
            .decode("latin-1")
        )

    @name.setter
    def name(self, value: str) -> None:
        validate_name(value)
        self.prefix[OFF_NAME : OFF_NAME + 16] = value.encode("latin-1").ljust(16, b"\0")

    @property
    def class_id(self) -> int:
        return self.prefix[OFF_CLASS]

    @property
    def class_name(self) -> str:
        c = self.class_id
        return CLASSES[c] if c < len(CLASSES) else f"class {c}"

    @property
    def level(self) -> int:
        return self.prefix[OFF_LEVEL]

    @property
    def status(self) -> int:
        return self.prefix[OFF_STATUS]

    @property
    def expansion(self) -> bool:
        return bool(self.status & 0x20)

    @property
    def hardcore(self) -> bool:
        return bool(self.status & 0x04)

    @hardcore.setter
    def hardcore(self, v: bool) -> None:
        """Set or clear only the 'hardcore' bit (0x04) of the status byte."""
        if v:
            self.prefix[OFF_STATUS] |= 0x04
        else:
            self.prefix[OFF_STATUS] &= ~0x04 & 0xFF

    @property
    def died(self) -> bool:
        return bool(self.status & 0x08)

    @died.setter
    def died(self, v: bool) -> None:
        """Set or clear only the 'died' bit (0x08) of the status byte."""
        if v:
            self.prefix[OFF_STATUS] |= 0x08
        else:
            self.prefix[OFF_STATUS] &= ~0x08 & 0xFF

    @property
    def progression(self) -> int:
        return self.prefix[OFF_PROGRESSION]

    @progression.setter
    def progression(self, v: int) -> None:
        if not 0 <= v <= 15:
            raise ValueError("progression must be 0-15")
        self.prefix[OFF_PROGRESSION] = v

    @property
    def merc_id(self) -> int:
        return struct.unpack_from("<I", self.prefix, OFF_MERC + 2)[0]

    def set_merc_items(self, items: list[Item] | None) -> None:
        """Replace the merc item list in the file (None = no list: the character has no merc)."""
        if self.merc_span is None:
            raise ValueError(
                "this character has no mercenary section (not an expansion character)"
            )
        a, b = self.merc_span
        new = ItemList(b"JM", list(items)).to_bytes() if items is not None else b""
        self.after_items = self.after_items[:a] + new + self.after_items[b:]
        self.merc_span = (a, a + len(new))
        self.merc_items = ItemList(b"JM", list(items)) if items is not None else None

    def set_corpse_items(self, items: list[Item]) -> None:
        """Replace the corpse block: no corpse when `items` is empty, else the one corpse with these items (its
        12 header bytes kept). The mercenary list lies after the block, so its span moves by the length change."""
        items = list(items)
        if items and len(self.corpse_heads) != 1:
            raise ValueError(
                "corpse items can be rewritten only in a save with exactly one corpse"
            )
        new = (
            b"JM\x01\x00" + self.corpse_heads[0] + ItemList(b"JM", items).to_bytes()
            if items
            else b"JM\x00\x00"
        )
        by = len(new) - self.corpse_end
        self.after_items = new + self.after_items[self.corpse_end :]
        self.corpse_end = len(new)
        self.corpse_heads = self.corpse_heads[:1] if items else []
        self.corpse_lists = [items] if items else []
        self.corpses = ItemList(b"JM", items)
        if self.merc_span is not None:
            self.merc_span = (self.merc_span[0] + by, self.merc_span[1] + by)

    def rewrite_tail_items(self, fn: Callable[[Item], None]) -> None:
        """Run `fn` on every item kept raw after the character's own list (each corpse's items, and the item
        an Iron Golem was made from) and write them back in place; Clone gives them new ids this way. A save
        with no corpse and no golem keeps every byte. The corpse block is written again from what was read, so
        a length change moves the mercenary span and the golem section with it."""
        t = self.tables
        data = self.after_items
        n = int.from_bytes(data[2:4], "little")
        if n:
            block = bytearray(data[:4])
            p = 4
            items: list[Item] = []
            corpse_lists: list[list[Item]] = []
            for _ in range(n):
                block += data[p : p + 12]
                p += 12
                lst, p = parse_item_list(data, p, t)
                for it in lst.items:
                    fn(it)
                block += lst.to_bytes()
                corpse_lists.append(list(lst.items))
                items.extend(lst.items)
            by = len(block) - p
            self.after_items = bytes(block) + data[p:]
            self.corpse_end = len(block)
            self.corpse_lists = corpse_lists
            self.corpses = ItemList(b"JM", items)
            if self.merc_span is not None:
                self.merc_span = (self.merc_span[0] + by, self.merc_span[1] + by)
        if not self.expansion or self.merc_span is None:
            return
        data = self.after_items
        g_off = self.merc_span[1]
        if data[g_off : g_off + 2] != b"kf":
            raise SaveFormatError("golem section 'kf' missing")
        if not data[g_off + 2]:
            return
        golem_it, g_end = parse_item(data, g_off + 3, t)
        fn(golem_it)
        self.golem_item = golem_it
        self.after_items = data[: g_off + 3] + golem_it.to_bytes() + data[g_end:]

    # ------------------------------------------------------------- stats
    def get_stat(self, ident: int | str) -> int:
        sid = self._sid(ident)
        for s, v in self.attrs:
            if s == sid:
                return v >> self.tables.stat(sid).val_shift
        return 0

    def set_stat(self, ident: int | str, value: int) -> None:
        sid = self._sid(ident)
        sdef = self.tables.stat(sid)
        raw = int(value) << sdef.val_shift
        if raw < 0 or raw >= (1 << sdef.csv_bits):
            raise ValueError(f"{sdef.name}={value} out of range")
        for entry in self.attrs:
            if entry[0] == sid:
                if raw == 0 and sid not in (12, 13):  # the game drops zero stats
                    self.attrs.remove(entry)
                else:
                    entry[1] = raw
                return
        if raw == 0:
            return
        self.attrs.append([sid, raw])
        self.attrs.sort(key=lambda e: e[0])

    def _sid(self, ident: int | str) -> int:
        if isinstance(ident, int):
            return ident
        for k, v in STAT_NAMES.items():
            if v == ident:
                return k
        s = self.tables.stat(ident)
        if s is None:
            raise ValueError(f"unknown stat {ident!r}")
        return s.id

    def stats_view(self) -> dict:
        return {
            STAT_NAMES.get(sid, self.tables.stat(sid).name): self.get_stat(sid)
            for sid, _ in self.attrs
        }

    def set_level(self, level: int, grant_points: bool = True) -> None:
        t = self.tables
        if not 1 <= level <= t.max_level():
            raise ValueError(f"level must be 1-{t.max_level()}")
        old = self.level
        if grant_points and level > old:
            gained = level - old
            cs = t.charstat(self.class_id)
            for mx, col, word in (
                ("maxhp", "LifePerLevel", "life"),
                ("maxmana", "ManaPerLevel", "mana"),
                ("maxstamina", "StaminaPerLevel", "stamina"),
            ):
                sdef = t.stat(mx)
                if self._raw(mx) + ((gained * int(cs[col])) << 6) >= (
                    1 << sdef.csv_bits
                ):
                    top = ((1 << sdef.csv_bits) - 1) >> sdef.val_shift
                    raise ValueError(
                        f"Level {level} would give more max {word} than a save can hold ({top:,})"
                    )
        self.prefix[OFF_LEVEL] = level
        self.set_stat("level", level)
        start, exp = t.exp_for_level(level), self.get_stat("experience")
        # the level it already has keeps the progress made inside it (the highest level has no next one)
        if not (
            level == old
            and exp >= start
            and (level == t.max_level() or exp < t.exp_for_level(level + 1))
        ):
            self.set_stat("experience", start)
        if grant_points and level > old:
            # Same arithmetic as the game's level-up (D2MOO D2Game/src/PLAYER/PlayerStats.cpp):
            # max life/mana/stamina += levels * CharStats.<X>PerLevel << 6 on the raw value,
            # stat points += levels * CharStats.StatPerLevel, skill points += levels.
            top_st = (1 << t.stat("statpts").csv_bits) - 1
            top_sk = (1 << t.stat("newskills").csv_bits) - 1
            self.set_stat(
                "statpts",
                min(
                    self.get_stat("statpts") + int(cs["StatPerLevel"]) * gained, top_st
                ),
            )
            self.set_stat("newskills", min(self.get_stat("newskills") + gained, top_sk))
            for cur, mx, col in (
                ("hitpoints", "maxhp", "LifePerLevel"),
                ("mana", "maxmana", "ManaPerLevel"),
                ("stamina", "maxstamina", "StaminaPerLevel"),
            ):
                delta = (gained * int(cs[col])) << 6
                self._set_raw(mx, self._raw(mx) + delta)
                cur_raw = self._raw(cur)
                self._set_raw(
                    cur,
                    max(cur_raw, min(cur_raw + delta, (1 << t.stat(cur).csv_bits) - 1)),
                )

    def _raw(self, ident: int | str) -> int:
        sid = self._sid(ident)
        return next((v for s, v in self.attrs if s == sid), 0)

    def _set_raw(self, ident: int | str, raw: int) -> None:
        sid = self._sid(ident)
        if raw < 0 or raw >= (1 << self.tables.stat(sid).csv_bits):
            raise ValueError(f"{self.tables.stat(sid).name} out of range")
        for entry in self.attrs:
            if entry[0] == sid:
                entry[1] = raw
                return
        self.attrs.append([sid, raw])
        self.attrs.sort(key=lambda e: e[0])

    # ------------------------------------------------------------- skills
    def skills_view(self) -> list[dict]:
        """The class's skills in save order with their points and their place on the game's
        skill tree (page/row/col 0 = not on the tree; see Tables.skill_tree)."""
        tree = self.tables.skill_tree(self.class_id)["skills"]
        out = []
        for i, (sid, name) in enumerate(self.tables.class_skills(self.class_id)):
            if i < len(self.skills):
                out.append(
                    {"id": sid, "name": name, "points": self.skills[i], **tree[sid]}
                )
        return out

    def set_skill(self, ident: int | str, points: int) -> None:
        """Set one skill by id, by the name the game shows, or by its Skills.txt name (the
        name this tool used before it read SkillDesc.txt, e.g. "Wearwolf")."""
        if not 0 <= points <= 99:
            raise ValueError("skill points must be 0-99")
        known = self.tables.class_skills(self.class_id)[: len(self.skills)]
        if isinstance(ident, int):
            tests = [lambda sid, name: sid == ident]
        else:
            low = ident.lower()
            tests = [
                lambda sid, name: name.lower() == low,
                lambda sid, name: (
                    self.tables.skills.get(sid, {}).get("skill", "").strip().lower()
                    == low
                ),
            ]
        for test in tests:  # the shown name wins over another skill's internal name
            for i, (sid, name) in enumerate(known):
                if test(sid, name):
                    self.skills[i] = points
                    return
        raise ValueError(f"{self.class_name} has no skill {ident!r}")

    # ------------------------------------------------------------- quests
    def _qword(self, diff: int, word: int) -> int:
        return QUESTS_DATA + diff * QUESTS_PER_DIFF + 2 * word

    def quests_view(self) -> dict:
        out = {}
        for d, dname in enumerate(DIFFICULTIES):
            acts = []
            for ai, a in enumerate(ACTS):
                qs = []
                for qi, word in enumerate(a["quests"]):
                    v = struct.unpack_from("<H", self.prefix, self._qword(d, word))[0]
                    qs.append(self._quest_entry(ai, qi, v))
                acts.append({"act": ai + 1, "quests": qs})
            out[dname] = acts
        return out

    @staticmethod
    def _quest_entry(ai: int, qi: int, v: int) -> dict:
        """One quest as the quest log sees it: state, the reward that waits, reward items."""
        if v & QF_GRANTED:
            state = "done"
        elif v & QF_PENDING:
            state = "pending"
        elif v:
            state = "started"
        else:
            state = "not_started"
        extras = {}
        for key, ex in QUEST_EXTRAS.get((ai, qi), {}).items():
            cur = next(
                (n for n, b in ex["values"].items() if v & ex["mask"] == b), "other"
            )
            extras[key] = {
                "value": cur,
                "options": list(ex["values"]),
                "writable": ex["writable"],
            }
        return {
            "name": QUEST_NAMES[ai][qi],
            "quest": qi + 1,
            "done": bool(v & 1),
            "flags": v,
            "state": state,
            "log_slot": QUEST_LOG[ACTS[ai]["quests"][qi]][1],
            "pending_reward": QUEST_PENDING_REWARD.get((ai, qi)),
            "extras": extras,
        }

    def set_quest_state(
        self, diff: int, act: int, quest: int, state: str, extras: dict | None = None
    ) -> int:
        """Set one quest (act 0-4, quest index 0-5) to not_started, pending or done.

        not_started clears the word. pending writes what the game saves for a quest whose
        reward waits (only for quests whose own code uses REWARDPENDING). done keeps a word the
        game already finished, otherwise writes QUEST_DONE, as set_quests does. The reward-item
        bits of QUEST_EXTRAS survive pending/done unless `extras` names a new value. Act intro
        and act-completed words are not touched (the game sets those itself when you talk to
        the act's first NPC or travel). Returns the new word.
        """
        self._check_diff(diff)
        if not isinstance(act, int) or isinstance(act, bool) or not 0 <= act <= 4:
            raise ValueError("act must be 1-5")
        if (
            not isinstance(quest, int)
            or isinstance(quest, bool)
            or not 0 <= quest < len(ACTS[act]["quests"])
        ):
            raise ValueError(f"act {act + 1} has quests 1-{len(ACTS[act]['quests'])}")
        if state not in QUEST_STATES:
            raise ValueError("quest state must be not_started, pending or done")
        name = QUEST_NAMES[act][quest]
        if state == "pending" and (act, quest) not in QUEST_PENDING_REWARD:
            raise ValueError(
                f"{name} has no reward that can wait (it is not started or done)"
            )
        known = QUEST_EXTRAS.get((act, quest), {})
        if extras is None:
            extras = {}
        if not isinstance(extras, dict):
            raise ValueError("extras must be an object")
        for key, val in extras.items():
            if key not in known:
                raise ValueError(f"{name} has no reward item {key!r}")
            if not known[key]["writable"]:
                raise ValueError(
                    f"{name}: {key} cannot be set (set the quest to pending instead)"
                )
            if val not in known[key]["values"]:
                raise ValueError(
                    f"{name}: {key} must be one of {', '.join(known[key]['values'])}"
                )
            if state == "not_started":
                raise ValueError(f"{name}: a quest that is not started has no {key}")
        off = self._qword(diff, ACTS[act]["quests"][quest])
        cur = struct.unpack_from("<H", self.prefix, off)[0]
        keep = 0
        for ex in known.values():
            keep |= ex["mask"]
        if state == "not_started":
            new = 0
        elif state == "pending":
            new = QUEST_PENDING | (cur & keep)
        elif cur & QF_GRANTED and not cur & QF_PENDING:
            new = cur  # keep what the game already wrote
        else:
            new = QUEST_DONE | (cur & keep)
        for key, val in extras.items():
            ex = known[key]
            new = (new & ~ex["mask"]) | ex["values"][val]
        struct.pack_into("<H", self.prefix, off, new)
        return new

    @staticmethod
    def _check_diff(diff: int) -> None:
        if not isinstance(diff, int) or isinstance(diff, bool) or not 0 <= diff <= 2:
            raise ValueError("difficulty must be normal, nightmare or hell")

    def _quest_reward(
        self, ai: int, qi: int, word: int, sign: int, tally: dict
    ) -> None:
        """Add (sign 1) or take back (sign -1) what finishing quest (ai, qi) gave the character, as the game
        leaves it: skill and stat points to spend, the Potion of Life drunk (+20 base life), Malah's scroll
        read (the resistances follow from the quest word itself). `word` is the quest word with the reward:
        an unread book or undrunk potion gave nothing yet. Points taken back stop at 0 (spent ones stay)."""
        r = quest_rewards().get((ai, qi))
        if r is None:
            return
        kind, amount = r
        if kind in ("skill_points", "stat_points"):
            if (ai, qi) == (1, 0) and word & QF_CUSTOM1:
                return  # Radament's book not read yet
            stat = "newskills" if kind == "skill_points" else "statpts"
            have = self.get_stat(stat)
            top = (1 << self.tables.stat(stat).csv_bits) - 1
            got = min(amount, max(top - have, 0)) if sign > 0 else -min(amount, have)
            self.set_stat(stat, have + got)
        elif kind == "life":
            if word & QF_CUSTOM1:
                return  # the potion not drunk
            mx = self._raw("maxhp")
            top_raw = (1 << self.tables.stat("maxhp").csv_bits) - 1
            got = (
                min(amount, max((top_raw - mx) >> 8, 0))
                if sign > 0
                else -min(amount, max((mx >> 8) - 1, 0))
            )
            new_mx = mx + (got << 8)
            self._set_raw("maxhp", new_mx)
            cur_hp = self._raw("hitpoints")
            if sign > 0:
                hp_top = (1 << self.tables.stat("hitpoints").csv_bits) - 1
                self._set_raw(
                    "hitpoints", max(cur_hp, min(cur_hp + (got << 8), hp_top))
                )
            else:
                self._set_raw("hitpoints", max(min(cur_hp + (got << 8), new_mx), 0))
        else:
            if word & SCROLL_READ != SCROLL_READ:
                return
            got = amount * sign
        tally[kind] = tally.get(kind, 0) + got

    def set_quests(
        self,
        diff: int,
        acts: list[int],
        done: bool,
        only: list[tuple[int, int]] | None = None,
    ) -> dict:
        """Every quest of `acts` done or not done in difficulty `diff`; with `only` ((act 0-4, quest index)
        pairs), just those quests, and the act's intro and completed words are left as they are. A quest this
        finishes gets its reward as the game leaves it (points to spend, the Potion of Life drunk, Malah's
        scroll read); a finished quest this clears loses it again, so clearing and finishing never pays twice.
        A quest the game already finished keeps its word and adds nothing. Returns what changed:
        {kind: amount}, the kinds of gamedata/quests.py (skill_points, stat_points, life, resistance)."""
        self._check_diff(diff)
        if only is not None:
            for ai, qi in only:
                if not isinstance(ai, int) or isinstance(ai, bool) or not 0 <= ai <= 4:
                    raise ValueError("acts are 1-5")
                if (
                    not isinstance(qi, int)
                    or isinstance(qi, bool)
                    or not 0 <= qi < len(ACTS[ai]["quests"])
                ):
                    raise ValueError(
                        f"act {ai + 1} has quests 1-{len(ACTS[ai]['quests'])}"
                    )
            acts = sorted({ai for ai, _ in only})
        if any(not isinstance(a, int) or not 0 <= a <= 4 for a in acts):
            raise ValueError("acts are 1-5")
        tally: dict = {}
        for ai in acts:
            a = ACTS[ai]
            for qi, word in enumerate(a["quests"]):
                if only is not None and (ai, qi) not in only:
                    continue
                off = self._qword(diff, word)
                cur = struct.unpack_from("<H", self.prefix, off)[0]
                if done:
                    if cur & QF_GRANTED:
                        new = cur  # keep what the game already wrote
                    else:
                        new = QUEST_DONE | (SCROLL_READ if (ai, qi) == (4, 2) else 0)
                        self._quest_reward(ai, qi, new, 1, tally)
                else:
                    new = 0
                    if cur & QF_GRANTED:
                        self._quest_reward(ai, qi, cur, -1, tally)
                struct.pack_into("<H", self.prefix, off, new)
            if done and only is None:
                for key in ("intro", "done"):
                    if a[key] is not None:
                        off = self._qword(diff, a[key])
                        cur = struct.unpack_from("<H", self.prefix, off)[0]
                        struct.pack_into("<H", self.prefix, off, cur | 1)
                if (
                    ai > 0 and ACTS[ai - 1]["done"] is not None
                ):  # reaching an act = previous act completed
                    off = self._qword(diff, ACTS[ai - 1]["done"])
                    cur = struct.unpack_from("<H", self.prefix, off)[0]
                    struct.pack_into("<H", self.prefix, off, cur | 1)
        return {k: v for k, v in tally.items() if v}

    # ---------------------------------------------------------- waypoints
    # Layout from the game code (D2MOO D2Common/src/D2Waypoints.cpp): per difficulty a
    # 0x102 header word, then one bit per waypoint number; waypoint numbers and names
    # come from the Waypoint column of the game's Levels.txt.
    def _wp_bit(self, diff: int, wp: int) -> int:
        return (WP_DATA + diff * WP_PER_DIFF + 2) * 8 + wp

    def waypoints_view(self) -> dict:
        out = {}
        for d, dname in enumerate(DIFFICULTIES):
            out[dname] = [
                {
                    "no": no,
                    "act": act + 1,
                    "name": self.tables.strings.get(name) or name,
                    "on": bool(get_bits(self.prefix, self._wp_bit(d, no), 1)),
                }
                for no, act, name in self.tables.waypoints
            ]
        return out

    def waypoint_numbers(self) -> list[int]:
        return [no for no, _, _ in self.tables.waypoints]

    def set_waypoints(self, diff: int, numbers: list[int], on: bool) -> None:
        self._check_diff(diff)
        valid = set(self.waypoint_numbers())
        for no in numbers:
            if no not in valid:
                raise ValueError(f"waypoint {no} is not in Levels.txt")
            if no == 0 and not on:
                continue  # the game always keeps the town waypoint
            set_bits(self.prefix, self._wp_bit(diff, no), 1, 1 if on else 0)

    def set_progress(self, difficulty: str) -> dict:
        """Unlock a difficulty: finish every quest and waypoint below it, set the title byte. Returns the
        quest rewards it added, as set_quests."""
        order = DIFFICULTIES + ["done"]
        target = order.index(difficulty)
        tally: dict = {}
        for d in range(min(target, 3)):
            for k, v in self.set_quests(d, list(range(5)), True).items():
                tally[k] = tally.get(k, 0) + v
            self.set_waypoints(d, self.waypoint_numbers(), True)
        if self.expansion:
            self.progression = (
                max(self.progression, [0, 5, 10, 15][target])
                if target
                else self.progression
            )
        else:
            self.progression = (
                max(self.progression, [0, 4, 8, 12][target])
                if target
                else self.progression
            )
        return {k: v for k, v in tally.items() if v}

    # -------------------------------------------------------------- views
    def summary(self) -> dict:
        return {
            "name": self.name,
            "class": self.class_name,
            "level": self.level,
            "expansion": self.expansion,
            "hardcore": self.hardcore,
            "died": self.died,
            "progression": self.progression,
            "difficulty_unlocked": self.difficulty_unlocked(),
            "gold": self.get_stat("gold"),
            "stash_gold": self.get_stat("goldbank"),
            "items": len(self.items.items),
            "mercenary": bool(self.merc_id),
        }

    def difficulty_unlocked(self) -> str:
        p = self.progression
        step = 5 if self.expansion else 4
        if p >= 3 * step:
            return "all (hell finished)"
        return DIFFICULTIES[min(p // step, 2)]


# --------------------------------------------------------------------- stash
STASH_CURRENCY_OFF = 82
STASH_CURRENCY_COUNT = 98
STASH_GOLD_OFF = STASH_CURRENCY_OFF + STASH_CURRENCY_COUNT * 2 + 20  # 298
STASH_ITEMS_OFF = STASH_GOLD_OFF + 4  # 302

CURRENCY_CODES = [f"r{i:02d}" for i in range(1, 34)] + [
    "gly",
    "glw",
    "gzv",
    "glb",
    "glg",
    "glr",
    "skl",
    "gpy",
    "gpw",
    "gpv",
    "gpb",
    "gpg",
    "gpr",
    "skz",
    "crfu",
    "crfp",
    "crfc",
    "crfh",
    "crfs",
    "crfb",
    "crfv",
    "pk1",
    "pk2",
    "pk3",
    "mbr",
    "bey",
    "dhn",
    "ubaa",
    "ubab",
    "ubac",
    "dcbl",
    "dcso",
    "dcho",
    "rtmo",
    "rtmv",
    "cm2f",
    "lucb",
    "lucc",
    "lucd",
    "rvs",
    "rvl",
    "imrn",
    "jewf",
    "cwss",
    "wss",
    "lbox",
    "lpp",
    "tes",
    "ceh",
    "bet",
    "fed",
    "std",
    "iwss",
    "upmp",
    "imma",
    "urma",
    "irra",
    "rrra",
    "scrb",
    "fort",
    "scou",
    "irma",
    "upma",
    "imra",
    "rera",
]
assert len(CURRENCY_CODES) == STASH_CURRENCY_COUNT


STASH_V3_GH_OFF = 474  # Season 14 stash (version 3): a new "gh" block after "cu"
STASH_V3_ITEMS_OFF = 860
# Version 3 "cu" block (82-474), mapped from the owner's Season 14 stash (DECISIONS 23): the same 98 counters as
# version 2 at 82, 30 bytes not understood (kept as they are), gold as a u32 at 308, then one u16 counter per
# map in the order of the game's own 29-entry map list (ProjectDiablo.dll, S14 build of 2026-11-13, .rdata file
# offset 0x433ad0). The rest of the block (370-474) and the "gh" block are kept as they are.
STASH_V3_GOLD_OFF = 308
STASH_V3_MAPS_OFF = 312
STASH_V3_MAP_CODES = [
    "t11",
    "t21",
    "t22",
    "t24",
    "t33",
    "t34",
    "t36",
    "t26",
    "t12",
    "t25",
    "t32",
    "t37",
    "t38",
    "t14",
    "t16",
    "t3a",
    "t17",
    "t13",
    "t23",
    "t31",
    "t35",
    "t39",
    "t15",
    "t28",
    "t27",
    "t3b",
    "t29",
    "t18",
    "t2a",
]
assert STASH_V3_MAPS_OFF + 2 * len(STASH_V3_MAP_CODES) <= STASH_V3_GH_OFF
# Version 3 counters (D444.2), as the Season 14 game itself numbers them: the u16 at 82 + 2 * index holds the
# count of that Misc.txt code. Read from the game's own "item -> stash counter" switch (ProjectDiablo.dll
# e7eec256...e903b, the function at 0x1037e6a0 and its jump table at 0x1037ecb0 / index bytes at 0x1037eed0,
# switched on the Misc.txt row), and the same offsets in the stash page's drawing code (0x102a7927 ...). It is
# not version 2's list: Season 14 put five map counters (ubtm, uba, dcma, rtma, luca) after lucd, so every
# counter from the Rejuvenation Potions on is five later, and it added essences, tokens and lesser gems.
_V3_RUN = [f"r{i:02d}" for i in range(1, 34)] + [
    "gly",
    "glw",
    "gzv",
    "glb",
    "glg",
    "glr",
    "skl",
    "gpy",
    "gpw",
    "gpv",
    "gpb",
    "gpg",
    "gpr",
    "skz",
    "crfu",
    "crfp",
    "crfc",
    "crfh",
    "crfs",
    "crfb",
    "crfv",
    "pk1",
    "pk2",
    "pk3",
    "mbr",
    "bey",
    "dhn",
    "ubaa",
    "ubab",
    "ubac",
    "dcbl",
    "dcso",
    "dcho",
    "rtmo",
    "rtmv",
    "cm2f",
    "lucb",
    "lucc",
    "lucd",
    "ubtm",
    "uba",
    "dcma",
    "rtma",
    "luca",
    "rvs",
    "rvl",
    "imrn",
    "jewf",
    "cwss",
    "wss",
    "lbox",
    "lpp",
    "tes",
    "ceh",
    "bet",
    "fed",
    "std",
    "iwss",
    "upmp",
    "irma",
    "urma",
    "irra",
    "rrra",
    "scrb",
    "fort",
    "scou",
    "imma",
    "upma",
    "imra",
    "rera",
    "ivea",
    "ivez",
    "iveb",
    "ived",
    "iven",
    "ivep",
    "ives",
    "toa",
    "llmr",
    "lsvl",
]
_V3_GEMS = [
    "gcy",
    "gcw",
    "gcv",
    "gcb",
    "gcg",
    "gcr",
    "skc",
    "gfy",
    "gfw",
    "gfv",
    "gfb",
    "gfg",
    "gfr",
    "skf",
    "gsy",
    "gsw",
    "gsv",
    "gsb",
    "gsg",
    "gsr",
    "sku",
]  # indexes 175-195
STASH_V3_COUNTERS = {c: i for i, c in enumerate(_V3_RUN)}
STASH_V3_COUNTERS.update({c: 175 + i for i, c in enumerate(_V3_GEMS)})
assert (
    len(_V3_RUN) == 113 and STASH_CURRENCY_OFF + 2 * len(_V3_RUN) == STASH_V3_GOLD_OFF
)
assert STASH_CURRENCY_OFF + 2 * 196 == STASH_V3_GH_OFF
# The most the game keeps in one counter: its deposit adds to a counter only up to 9999 (ProjectDiablo.dll,
# 0x1037e4c1 and 0x1037e5b1: cmp 0x270f), and its 3-into-1 potion upgrade stops there too (0x10395d65).
STASH_COUNTER_MAX = 9999


@dataclass
class SharedStash:
    """pd2_shared.stash.

    Version 2 (before Season 14) is mapped from PD2Smithy, confirmed by hiimpd2's reader: gold, 98 currency
    counters, items. Version 3 (written by the Season 14 game) keeps those 98 counters, moves gold to 308 and
    adds 29 map counters; see STASH_V3_*. Bytes not understood are written back unchanged.
    """

    head: bytearray  # everything before the item list, kept as is
    items: ItemList
    version: int = 2
    tables: Tables | None = field(default=None, repr=False)

    @classmethod
    def parse(cls, data: bytes, t: Tables) -> "SharedStash":
        info = header_check(data, STASH_MAGIC)
        if info["problems"]:
            raise SaveFormatError("; ".join(info["problems"]))
        ver = info["version"]
        if data[16:18] != b"st" or data[80:82] != b"cu":
            raise SaveFormatError("shared stash blocks 'st'/'cu' not where expected")
        if ver == 2:
            items_off = STASH_ITEMS_OFF
        elif ver == 3:
            if data[STASH_V3_GH_OFF : STASH_V3_GH_OFF + 2] != b"gh":
                raise SaveFormatError(
                    "version-3 shared stash without the 'gh' block at 474"
                )
            items_off = STASH_V3_ITEMS_OFF
        else:
            raise SaveFormatError(f"unsupported shared stash version {ver}")
        if len(data) < items_off + 4 or data[items_off : items_off + 2] != b"JM":
            raise SaveFormatError("shared stash item list not at the expected offset")
        items, end = parse_item_list(data, items_off, t)
        if end != len(data):
            raise SaveFormatError(
                f"{len(data) - end} unparsed bytes after shared stash items"
            )
        return cls(head=bytearray(data[:items_off]), items=items, version=ver, tables=t)

    def to_bytes(self) -> bytes:
        return finalize(bytearray(bytes(self.head) + self.items.to_bytes()))

    @property
    def mapped(self) -> bool:
        """True when gold, currency and item placement are known for this version."""
        return self.version in (2, 3)

    def require_mapped(self) -> None:
        if not self.mapped:
            raise ValueError(
                f"shared stash format {self.version} is not mapped; it is read-only"
            )

    def _gold_off(self) -> int:
        return STASH_V3_GOLD_OFF if self.version == 3 else STASH_GOLD_OFF

    def _counters(self) -> dict[str, int]:
        """Currency code -> byte offset of its u16 counter in this version."""
        if self.version == 3:
            offs = {c: STASH_CURRENCY_OFF + 2 * i for c, i in STASH_V3_COUNTERS.items()}
            offs.update(
                {c: STASH_V3_MAPS_OFF + 2 * i for i, c in enumerate(STASH_V3_MAP_CODES)}
            )
            return offs
        return {c: STASH_CURRENCY_OFF + 2 * i for i, c in enumerate(CURRENCY_CODES)}

    def has_counter(self, code: str) -> bool:
        """The item is kept as a number in this stash (runes, gems, skulls, keys, essences...), not as items."""
        return self.mapped and code in self._counters()

    def counter_max(self) -> int:
        """The most one counter may hold: the game's own cap in version 3 (D444.2), the u16's in version 2."""
        return STASH_COUNTER_MAX if self.version == 3 else 65535

    @property
    def gold(self) -> int | None:
        if not self.mapped:
            return None
        return struct.unpack_from("<i", self.head, self._gold_off())[0]

    @gold.setter
    def gold(self, v: int) -> None:
        self.require_mapped()
        if not 0 <= v <= 2_147_483_647:
            raise ValueError("gold out of range")
        struct.pack_into("<i", self.head, self._gold_off(), v)

    def currency(self) -> dict[str, int]:
        if not self.mapped:
            return {}
        return {
            c: struct.unpack_from("<H", self.head, o)[0]
            for c, o in self._counters().items()
        }

    def set_currency(self, code: str, count: int) -> None:
        self.require_mapped()
        offs = self._counters()
        if code not in offs:
            raise ValueError(f"{code!r} is not a shared-stash currency item")
        top = self.counter_max()
        if not 0 <= count <= top:
            raise ValueError(
                f"count must be 0-{top}"
                + (
                    " (the game keeps at most 9999 of one item in the stash)"
                    if top == STASH_COUNTER_MAX
                    else ""
                )
            )
        struct.pack_into("<H", self.head, offs[code], count)

    def summary(self) -> dict:
        out = {
            "format": self.version,
            "items": len(self.items.items),
            "writable": self.mapped,
        }
        if self.mapped:
            out["gold"] = self.gold
            out["currency"] = {k: v for k, v in self.currency().items() if v}
        else:
            out["note"] = f"stash format {self.version}: readable, not editable"
        return out
