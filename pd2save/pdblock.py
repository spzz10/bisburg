"""PD2's own block at the end of a .d2s: "pd", its version, then six tagged blocks (D515.1-D515.9).

Read from ProjectDiablo.dll (build d966904eb5022c2e, brain entries `character-save-pd2-block`,
`character-save-summons-block`, `character-save-marks-block`, `character-save-stats-block`,
`character-save-home-town-block`, `character-save-noexp-block`, `character-save-hotkeys-block` and
`character-save-old-pd-version-converts-stacks`). The layout is the one PD2's reader 1039D130 reads, block by
block, with the same version gates; the names are what PD2's own code does with each field (its chat commands
.played, .kills, .deaths, .set-home and .noexp, the states of the marks, the summons it re-casts).

Read only: `Character` keeps the block as raw bytes (`pd_tail`) and writes it back unchanged (DECISIONS 6),
so nothing here can change a save. Stdlib only.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field

MIN_VERSION = 0x0900       # the reader takes the last "pd" followed by a version of at least this (1039D090)
VERSION = 0x0A82           # what the builder writes and the reader sets after a load; below it, the stacks
                           # conversion runs on load (1039D0D0)
HOME_NOEXP_FROM = 0x0901   # "ht" and "xp" are read from this version on; older blocks have neither
LUCION_FROM = 0x0A00       # "st" holds Lucion's two counters from this version on
HOTKEYS_FROM = 0x0A80      # "hc" is read from this version on
ST_TAIL_FROM = 0x0A81      # "st" ends in five more dwords from this version on
MAX_SUMMONS = 128          # "su" holds at most this many records (the reader refuses more)
HOTKEYS = 16               # "hc" holds this many records of 8 bytes
NO_ITEM = 0xFFFFFFFF       # an "hc" record's item id for a skill no item gives (D564.2)
                           # a real id is the item's unit id in the game the key was set in (D621.1)

# "su": a record's low byte is a summon code, PD2's own numbering of 18 summoning skills; the code -> the
# Skills.txt Id it re-casts (PD2's map 10380480; the builder's 103802B0 is its inverse). Game code, not a table.
SUMMON_SKILL = {1: 70, 2: 80, 3: 89, 4: 32, 5: 75, 6: 85, 7: 94, 8: 227, 9: 237, 10: 247, 11: 236,
                12: 246, 13: 226, 14: 222, 15: 231, 16: 241, 17: 268, 18: 279}

# "bk": the bits PD2 sets, with the mark each gives on load (the bit of player data +0x1B0, 1039DA60) and the
# state that mark shows (10380A80). Game code: the state ids are read there, their names come from States.txt.
MARKS = (
    (0x01, "dclone", 209),       # a solo Diablo Clone kill at uber tier 2
    (0x02, "rathma", 218),       # a solo Rathma kill at uber tier 2
    (0x04, "max_level", 210),    # reaching level 99 (level-99-marks-the-character)
    (0x08, "lucion", 239),       # a solo Lucion kill at uber tier 2
    (0x10, "holy_grail", 242),   # the item collection complete, on an item discovery
)
MARK_LABELS = {"dclone": "Diablo Clone (solo, tier 2)", "rathma": "Rathma (solo, tier 2)", "max_level": "Level 99",
               "lucion": "Lucion (solo, tier 2)", "holy_grail": "Item collection complete"}

# "st": the character's own counters, in file order. The labels are the ones PD2's .allstats prints.
ST_HEAD = (("played_seconds", "Time Played (seconds)"), ("monster_kills", "Monster Kills"))
ST_UBERS = (("dclone_solo", "Solo Diablo Clone Kills"), ("dclone_tier2", "Diablo Clone, Tier 2"),
            ("rathma_solo", "Solo Rathma Kills"), ("rathma_tier2", "Rathma, Tier 2"))
ST_LUCION = (("lucion_solo", "Solo Lucion Kills"), ("lucion_tier2", "Lucion, Tier 2"))
ST_REST = (("uber_tristram", "Uber Tristram Kills"), ("uber_ancients", "Uber Ancients Kills"),
           ("andariel", "Andariel"), ("duriel", "Duriel"), ("mephisto", "Mephisto"), ("diablo", "Diablo"),
           ("baal", "Baal"), ("deaths", "Deaths"), ("map_bosses", "Map Boss Kills"),
           ("dungeon_bosses", "Dungeon Boss Kills"), ("player_kills", "Player Kills"))
ST_LABELS = dict(ST_HEAD + ST_UBERS + ST_LUCION + ST_REST)


# The account totals (.accountstats): the shared stash file's 'st' block, file bytes 0x12-0x4F, which PD2's stash
# loader copies to player data +0x3F5 (1039E7B2) and its writer writes back (1039E203), in a version 2 and a
# version 3 stash alike. The set is the twin of the character's own (each counter is raised with the one 0x7C on,
# 1037653D), so it has the full layout of a 0x0A81+ character block: Lucion's words and the five tail dwords
# (account-stats-kept-in-the-shared-stash-head, D605.1).
ACCOUNT_ST_OFF = 0x12
ACCOUNT_ST_SIZE = 62


def account_stats(head: bytes) -> tuple[dict[str, int], list[int]]:
    """The account counters and the five tail dwords from a shared stash file's first bytes (its head).
    Read only: nothing here writes them back."""
    names = [k for k, _ in ST_HEAD + ST_UBERS + ST_LUCION + ST_REST]
    n_words = len(names) - len(ST_HEAD)
    if len(head) < ACCOUNT_ST_OFF + ACCOUNT_ST_SIZE or bytes(head[ACCOUNT_ST_OFF - 2:ACCOUNT_ST_OFF]) != b"st":
        raise PdBlockError("no 'st' block at the shared stash's offset 0x10")
    values = struct.unpack_from(f"<2I{n_words}H5I", head, ACCOUNT_ST_OFF)
    return dict(zip(names, values[:len(names)])), list(values[len(names):])


class PdBlockError(ValueError):
    """The bytes after the stock sections are not a block PD2's reader would take."""


@dataclass
class PdBlock:
    version: int
    summons: list[tuple[int, int]]           # (summon code, skill level), file order
    marks: int                               # the "bk" dword
    stats: dict[str, int]                    # "st" counters by name (Lucion's only from LUCION_FROM)
    st_tail: list[int] | None = None         # "st"'s last five dwords (ST_TAIL_FROM on); no code reads them
    home_act: int | None = None              # "ht": 0 none, 1-5 the act (.set-home); None: block too old
    no_exp: int | None = None                # "xp": 0 gains experience, else .noexp is on; None: too old
    hotkeys: list[tuple[int, int, int]] | None = None   # "hc": (skill or 0xFFFF, aura word, item id)
    size: int = 0                            # bytes the block takes, "pd" included
    raw: bytes = field(default=b"", repr=False)

    @property
    def converted_on_load(self) -> bool:
        """The game converts the gem and rune stacks of a block below VERSION when it loads it."""
        return self.version < VERSION


def _need(data: bytes, p: int, n: int, what: str) -> None:
    if p + n > len(data):
        raise PdBlockError(f"the PD2 block ends inside {what} ({len(data)} bytes)")


def _tag(data: bytes, p: int, tag: bytes) -> int:
    _need(data, p, 2, f"the {tag.decode()!r} tag")
    if data[p:p + 2] != tag:
        raise PdBlockError(f"the PD2 block has {bytes(data[p:p + 2])!r} where PD2 reads {tag.decode()!r}")
    return p + 2


def parse(tail: bytes) -> PdBlock:
    """The block `tail` holds, which must be the whole of it: PD2's reader refuses a save whose read does not
    end at the end of the file. PdBlockError when PD2 would not read it this way."""
    data = bytes(tail)
    if len(data) < 4 or data[:2] != b"pd":
        raise PdBlockError("no 'pd' block")
    version = struct.unpack_from("<H", data, 2)[0]
    if version < MIN_VERSION:
        raise PdBlockError(f"PD2 block version {version:#06x}: the game takes {MIN_VERSION:#06x} and above only")
    p = _tag(data, 4, b"su")
    _need(data, p, 1, "the summons count")
    n = data[p]
    p += 1
    if n > MAX_SUMMONS:
        raise PdBlockError(f"{n} summons in the PD2 block; the game reads at most {MAX_SUMMONS}")
    _need(data, p, 2 * n, "the summons")
    summons = [(data[p + 2 * i], data[p + 2 * i + 1]) for i in range(n)]
    p = _tag(data, p + 2 * n, b"bk")
    _need(data, p, 4, "the marks")
    marks = struct.unpack_from("<I", data, p)[0]
    p = _tag(data, p + 4, b"st")
    names = [k for k, _ in ST_HEAD + ST_UBERS + (ST_LUCION if version >= LUCION_FROM else ()) + ST_REST]
    n_words = len(names) - len(ST_HEAD)
    _need(data, p, 8 + 2 * n_words, "the stats")
    values = list(struct.unpack_from(f"<2I{n_words}H", data, p))
    stats = dict(zip(names, values))
    p += 8 + 2 * n_words
    st_tail = None
    if version >= ST_TAIL_FROM:
        _need(data, p, 20, "the stats")
        st_tail = list(struct.unpack_from("<5I", data, p))
        p += 20
    home = no_exp = None
    if version >= HOME_NOEXP_FROM:
        p = _tag(data, p, b"ht")
        _need(data, p, 1, "the home town")
        home = data[p]
        p = _tag(data, p + 1, b"xp")
        _need(data, p, 1, "the experience switch")
        no_exp = data[p]
        p += 1
    hotkeys = None
    if version >= HOTKEYS_FROM:
        p = _tag(data, p, b"hc")
        _need(data, p, 8 * HOTKEYS, "the hotkeys")
        hotkeys = [struct.unpack_from("<HHI", data, p + 8 * i) for i in range(HOTKEYS)]
        p += 8 * HOTKEYS
    if p != len(data):
        raise PdBlockError(f"{len(data) - p} extra bytes after the PD2 block; the game refuses such a file")
    return PdBlock(version=version, summons=summons, marks=marks, stats=stats, st_tail=st_tail,
                   home_act=home, no_exp=no_exp, hotkeys=hotkeys, size=p, raw=data)


def _has_skill(t, sid: int) -> bool:
    return t is not None and sid in t.skills


def _state_name(t, sid: int) -> str | None:
    rows = t.extra("States.txt") if t is not None else []
    return (rows[sid].get("state") or "").strip() or None if 0 <= sid < len(rows) else None


def view(tail: bytes, t=None) -> dict:
    """What the block says, for `show` (section "pd2"). `t`: the tables, for skill and state names."""
    if not tail:
        return {"present": False,
                "note": "No PD2 block (a planner export or an old save). The game loads it as version 0: it "
                        "converts the gem and rune stacks it then finds in the inventory, and writes the block "
                        "on its next save."}
    try:
        b = parse(tail)
    except PdBlockError as e:
        return {"present": True, "size": len(tail), "problem": str(e)}
    out: dict = {"present": True, "version": f"{b.version:#06x}", "size": b.size,
                 "converted_on_load": b.converted_on_load}
    summons = []
    for code, level in b.summons:
        sid = SUMMON_SKILL.get(code)
        s = {"code": code, "level": level, "skill": sid}
        if sid is not None and _has_skill(t, sid):
            s["name"] = t.skill_name(sid)
        summons.append(s)
    out["summons"] = summons
    earned = []
    for bit, name, state in MARKS:
        if b.marks & bit:
            m = {"mark": name, "label": MARK_LABELS[name], "state": state}
            sn = _state_name(t, state)
            if sn:
                m["state_name"] = sn
            earned.append(m)
    out["marks"] = {"value": b.marks, "earned": earned,
                    "other_bits": b.marks & ~sum(bit for bit, _, _ in MARKS)}
    out["stats"] = dict(b.stats)
    out["stat_labels"] = ST_LABELS
    if b.home_act is not None:
        out["home_act"] = b.home_act
        out["no_exp"] = bool(b.no_exp)
    if b.hotkeys is not None:
        # the last dword is the unit id of the item whose charges gave the skill when the key was set,
        # NO_ITEM for the character's own skill (D564.2); unit ids last one game and PD2 keeps the saved
        # one as it is, re-linking by skill id only when the key is used, so it may name an older game's
        # item (D621.1)
        out["hotkeys"] = [{"slot": i, "skill": sk, "aura": fl,
                           "item_id": None if v == NO_ITEM else v,
                           **({"name": t.skill_name(sk)} if _has_skill(t, sk) else {})}
                          for i, (sk, fl, v) in enumerate(b.hotkeys) if sk != 0xFFFF]
    not_read = []
    if b.st_tail is not None:
        out["st_tail"] = b.st_tail
        not_read.append("st_tail: the last five dwords of 'st'; no code of this build reads them")
    out["not_read"] = not_read
    return out
